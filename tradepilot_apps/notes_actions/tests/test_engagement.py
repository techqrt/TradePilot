from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.notes_actions.services.engagement import FIELD_KEYS, EngagementSummary

BASE = datetime(2026, 3, 1, 12, tzinfo=dt_timezone.utc)
ENDPOINT = "notes-engagement-get"


def day(offset: int, hour: int = 12) -> datetime:
    return BASE.replace(hour=hour) + timedelta(days=offset)


def stamp(moment: datetime) -> str:
    """How the API writes a time."""
    return moment.isoformat().replace("+00:00", "Z")


class EngagementTestCase(EvidenceApiTestCase):
    def done(self, action_type: str = "EMAIL", when: datetime = None, outcome: str = "INTERESTED", company=None, **fields) -> Action:
        return Action.log_activity((company or self.company).pk, action_type, outcome, self.user.pk, completed_at=when or day(0), **fields)

    def planned(self, title: str = "Follow up", due: datetime = None, status: str = "OPEN", action_type: str = "FOLLOW_UP", **fields) -> Action:
        extra = {"assigned_to_id": self.user.pk, "due_at": due or day(5)} if status == "OPEN" else {"due_at": due or day(5)}
        return Action.create(self.company.pk, title, action_type, self.user.pk, status=status, **{**extra, **fields})

    def note(self, note_type: str, content: str, when: datetime = None, company=None) -> Note:
        note = Note.create((company or self.company).pk, content, self.user.pk, note_type)
        if when:
            Note.objects.filter(pk=note.pk).update(created_at=when)
        return note

    def summary(self, company=None) -> dict:
        response = self.get(ENDPOINT, company_id=(company or self.company).pk)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["fields"]


class ShapeAndAccessTests(EngagementTestCase):
    def test_it_needs_a_signed_in_user_and_only_reads(self) -> None:
        self.sign_out()
        self.assertEqual(self.client.get(reverse(ENDPOINT)).status_code, 401)
        self.sign_in()
        for verb in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.client, verb)(reverse(ENDPOINT), {"company_id": self.company.pk}, format="json").status_code, 405)

    def test_the_company_id_is_required_and_the_company_must_be_active(self) -> None:
        for params in ({}, {"company_id": "x"}, {"company_id": 0}):
            self.assertEqual(self.get(ENDPOINT, **params).status_code, 400)
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            self.assertEqual(self.get(ENDPOINT, company_id=company_id).status_code, 404)

    def test_a_company_with_no_history_has_every_field_empty(self) -> None:
        response = self.get(ENDPOINT, company_id=self.company.pk)
        data = response.json()["data"]
        self.assertEqual((response.json()["message"], data["companyId"], data["companyName"]), ("Engagement summary fetched", self.company.pk, "Example Co"))
        self.assertEqual(list(data["fields"]), list(FIELD_KEYS))  # the 20 fields, in the order of the prompt
        for name, field in data["fields"].items():
            with self.subTest(field=name):
                self.assertEqual((field["sourceActionIds"], field["sourceNoteIds"]), ([], []))
                self.assertIsNone(field["fieldKey"])
        empty = {name: field["value"] for name, field in data["fields"].items()}
        self.assertEqual(empty["outreachAttempts"], 0)
        for name in ("sampleRequested", "sampleSent", "quotationSent"):
            self.assertIs(empty[name], False)
        self.assertEqual([name for name, value in empty.items() if value is None], [n for n in FIELD_KEYS if n not in ("outreachAttempts", "sampleRequested", "sampleSent", "quotationSent")])

    def test_the_dictionary_key_is_shown_only_once_the_dictionary_row_is_approved(self) -> None:
        derived = {"owner_type": OwnerType.DERIVED, "allow_user_entry": False}
        approved = make_definition("internal.last_contact_date", **derived)
        make_definition("internal.outreach_attempts", **derived)  # a draft: no tag
        FieldDefinition.approve(approved.pk, self.admin)
        fields = self.summary()
        self.assertEqual(fields["lastContactDate"]["fieldKey"], "internal.last_contact_date")
        self.assertIsNone(fields["outreachAttempts"]["fieldKey"])
        self.assertIsNone(fields["firstOutreachDate"]["fieldKey"])  # no dictionary row at all

    def test_every_field_names_a_derived_dictionary_key(self) -> None:
        import csv
        from pathlib import Path

        path = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "field_dictionary_draft.csv"
        derived = {row["field_key"] for row in csv.DictReader(path.open()) if row["owner_type"] == "DERIVED"}
        self.assertEqual(set(FIELD_KEYS.values()) - derived, set())


class OutreachTests(EngagementTestCase):
    def test_first_last_and_attempts_come_from_done_actions_with_a_channel(self) -> None:
        first = self.done("EMAIL", day(-10))
        middle = self.done("CALL", day(-5))
        last = self.done("FOLLOW_UP", day(-1), channel="WHATSAPP")
        fields = self.summary()
        self.assertEqual((fields["firstOutreachDate"]["value"], fields["firstOutreachDate"]["sourceActionIds"]), (stamp(day(-10)), [first.pk]))
        self.assertEqual((fields["lastContactDate"]["value"], fields["lastContactDate"]["sourceActionIds"]), (stamp(day(-1)), [last.pk]))
        self.assertEqual((fields["lastContactChannel"]["value"], fields["lastContactChannel"]["sourceActionIds"]), ("WHATSAPP", [last.pk]))
        self.assertEqual((fields["outreachAttempts"]["value"], sorted(fields["outreachAttempts"]["sourceActionIds"])), (3, sorted([first.pk, middle.pk, last.pk])))

    def test_only_a_done_action_with_a_channel_is_outreach(self) -> None:
        counted = self.done("EMAIL", day(-3))
        self.done("RESEARCH_GAP", day(-2), outcome="NOT_APPLICABLE")  # done, but no channel
        self.planned("Planned call", action_type="CALL")  # open, not done
        self.planned("Draft email", status="DRAFT", action_type="EMAIL")
        cancelled = self.planned("Cancelled", action_type="EMAIL")
        Action.transition(cancelled.pk, "CANCELLED", self.user)
        fields = self.summary()
        self.assertEqual((fields["outreachAttempts"]["value"], fields["outreachAttempts"]["sourceActionIds"]), (1, [counted.pk]))

    def test_the_latest_one_wins_and_a_tie_goes_to_the_later_action(self) -> None:
        self.done("EMAIL", day(-4))
        a = self.done("CALL", day(-2))
        b = self.done("EMAIL", day(-2))
        self.assertEqual(self.summary()["lastContactDate"]["sourceActionIds"], [b.pk])
        self.assertTrue(a.pk < b.pk)

    def test_response_status_and_sentiment_come_from_the_latest_answered_touchpoint(self) -> None:
        self.done("EMAIL", day(-6), outcome="NO_RESPONSE")
        latest = self.done("CALL", day(-3), outcome="REQUESTED_PRICING", response_sentiment="POSITIVE")
        self.done("EMAIL", day(-1), outcome="NOT_APPLICABLE")  # nobody was reached: not a response
        fields = self.summary()
        self.assertEqual((fields["responseStatus"]["value"], fields["responseStatus"]["sourceActionIds"]), ("REQUESTED_PRICING", [latest.pk]))
        self.assertEqual((fields["responseSentiment"]["value"], fields["responseSentiment"]["sourceActionIds"]), ("POSITIVE", [latest.pk]))
        self.assertEqual(fields["lastContactDate"]["value"], stamp(day(-1)))  # but it is still the last contact

    def test_the_sentiment_belongs_to_the_same_touchpoint_as_the_response(self) -> None:
        self.done("CALL", day(-6), outcome="INTERESTED", response_sentiment="POSITIVE")
        latest = self.done("EMAIL", day(-2), outcome="NOT_INTERESTED")  # newer, and nobody recorded a sentiment
        fields = self.summary()
        self.assertEqual((fields["responseStatus"]["sourceActionIds"], fields["responseSentiment"]["value"], fields["responseSentiment"]["sourceActionIds"]),
                         ([latest.pk], None, [latest.pk]))

    def test_a_response_without_a_sentiment_has_none(self) -> None:
        self.done("CALL", day(-3), outcome="INTERESTED")
        fields = self.summary()
        self.assertEqual((fields["responseStatus"]["value"], fields["responseSentiment"]["value"]), ("INTERESTED", None))

    def test_each_channel_has_its_own_latest_status(self) -> None:
        self.done("EMAIL", day(-9), outcome="NO_RESPONSE")
        email = self.done("EMAIL", day(-4), outcome="INTERESTED")
        whatsapp = self.done("FOLLOW_UP", day(-2), outcome="MEETING_BOOKED", channel="WHATSAPP")
        fields = self.summary()
        self.assertEqual((fields["emailStatus"]["value"], fields["emailStatus"]["sourceActionIds"]), ("INTERESTED", [email.pk]))
        self.assertEqual((fields["whatsappStatus"]["value"], fields["whatsappStatus"]["sourceActionIds"]), ("MEETING_BOOKED", [whatsapp.pk]))
        self.assertEqual((fields["linkedinStatus"]["value"], fields["linkedinStatus"]["sourceActionIds"]), (None, []))

    def test_other_companies_and_deleted_actions_do_not_count(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.done("EMAIL", day(-3), company=other)
        gone = self.done("CALL", day(-2))
        Action.remove(gone.pk, self.user)
        self.assertEqual(self.summary()["outreachAttempts"]["value"], 0)
        self.assertEqual(self.summary(other)["outreachAttempts"]["value"], 1)


class MeetingSampleQuotationTests(EngagementTestCase):
    def test_the_meeting_is_the_one_with_the_latest_date(self) -> None:
        held = self.done("MEETING", day(-7), outcome="INTERESTED")
        upcoming = self.planned("Next meeting", due=day(6), action_type="MEETING")
        fields = self.summary()
        self.assertEqual((fields["meetingStatus"]["value"], fields["meetingDate"]["value"], fields["meetingDate"]["sourceActionIds"]), ("OPEN", stamp(day(6)), [upcoming.pk]))
        Action.transition(upcoming.pk, "CANCELLED", self.user)
        fields = self.summary()
        self.assertEqual((fields["meetingStatus"]["value"], fields["meetingDate"]["value"], fields["meetingStatus"]["sourceActionIds"]), ("DONE", stamp(day(-7)), [held.pk]))

    def test_a_meeting_that_was_held_is_dated_when_it_was_held_not_when_it_was_planned(self) -> None:
        meeting = Action.create(self.company.pk, "Trade fair meeting", "MEETING", self.user.pk, status="OPEN", assigned_to_id=self.user.pk, due_at=day(-9))
        Action.transition(meeting.pk, "DONE", self.user, outcome="INTERESTED")
        Action.objects.filter(pk=meeting.pk).update(completed_at=day(-7))
        fields = self.summary()
        self.assertEqual((fields["meetingStatus"]["value"], fields["meetingDate"]["value"]), ("DONE", stamp(day(-7))))

    def test_drafts_and_cancelled_meetings_do_not_count(self) -> None:
        self.planned("Draft", status="DRAFT", action_type="MEETING")
        fields = self.summary()
        self.assertEqual((fields["meetingStatus"]["value"], fields["meetingDate"]["value"]), (None, None))

    def test_notes_give_the_requirement_the_objection_and_the_sample_feedback(self) -> None:
        self.note("REQUIREMENT", "500 units of cotton throws", day(-5))
        newest = self.note("REQUIREMENT", "Now 800 units", day(-2))
        objection = self.note("OBJECTION", "Price is too high", day(-3))
        feedback = self.note("SAMPLE_FEEDBACK", "The weave is lovely", day(-1))
        self.note("GENERAL", "Ignored", day(0))
        fields = self.summary()
        self.assertEqual((fields["requirementReceived"]["value"], fields["requirementReceived"]["sourceNoteIds"]), ("Now 800 units", [newest.pk]))
        self.assertEqual((fields["objection"]["value"], fields["objection"]["sourceNoteIds"]), ("Price is too high", [objection.pk]))
        self.assertEqual((fields["sampleFeedback"]["value"], fields["sampleFeedback"]["sourceNoteIds"]), ("The weave is lovely", [feedback.pk]))
        self.assertEqual(fields["requirementReceived"]["sourceActionIds"], [])

    def test_notes_of_other_companies_do_not_count(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.note("OBJECTION", "Not ours", day(-1), company=other)
        self.note("REQUIREMENT", "Not ours either", day(-1), company=other)
        fields = self.summary()
        self.assertEqual((fields["objection"]["value"], fields["requirementReceived"]["value"], fields["objection"]["sourceNoteIds"]), (None, None, []))
        self.assertEqual(self.summary(other)["objection"]["value"], "Not ours")

    def test_a_deleted_note_stops_counting_and_an_older_one_takes_over(self) -> None:
        older = self.note("OBJECTION", "Delivery is slow", day(-6))
        newer = self.note("OBJECTION", "Price is too high", day(-1))
        Note.remove(newer.pk, self.user)
        fields = self.summary()
        self.assertEqual((fields["objection"]["value"], fields["objection"]["sourceNoteIds"]), ("Delivery is slow", [older.pk]))

    def test_samples(self) -> None:
        self.assertEqual((self.summary()["sampleRequested"]["value"], self.summary()["sampleSent"]["value"]), (False, False))
        self.planned("Send sample", action_type="SEND_SAMPLE")  # planned only
        self.assertEqual((self.summary()["sampleRequested"]["value"], self.summary()["sampleSent"]["value"]), (False, False))
        asked = self.done("CALL", day(-4), outcome="REQUESTED_SAMPLE")
        fields = self.summary()
        self.assertEqual((fields["sampleRequested"]["value"], fields["sampleRequested"]["sourceActionIds"], fields["sampleSent"]["value"]), (True, [asked.pk], False))
        sent = self.done("SEND_SAMPLE", day(-2), outcome="OTHER")
        fields = self.summary()
        self.assertEqual((fields["sampleSent"]["value"], fields["sampleSent"]["sourceActionIds"]), (True, [sent.pk]))
        self.assertEqual((fields["sampleRequested"]["value"], sorted(fields["sampleRequested"]["sourceActionIds"])), (True, sorted([asked.pk, sent.pk])))

    def test_a_sample_that_was_sent_was_also_requested(self) -> None:
        sent = self.done("SEND_SAMPLE", day(-2), outcome="OTHER")
        fields = self.summary()
        self.assertEqual((fields["sampleRequested"]["value"], fields["sampleRequested"]["sourceActionIds"]), (True, [sent.pk]))

    def test_quotations(self) -> None:
        self.assertEqual((self.summary()["quotationSent"]["value"], self.summary()["quotationValue"]["value"]), (False, None))
        self.planned("Quote", action_type="SEND_QUOTATION")
        self.assertIs(self.summary()["quotationSent"]["value"], False)  # planned is not sent
        old = self.done("SEND_QUOTATION", day(-8), quotation_value=Decimal("900.00"), quotation_currency="EUR")
        new = self.done("SEND_QUOTATION", day(-2), quotation_value=Decimal("1250.50"), quotation_currency="GBP")
        fields = self.summary()
        self.assertEqual((fields["quotationSent"]["value"], sorted(fields["quotationSent"]["sourceActionIds"])), (True, sorted([old.pk, new.pk])))
        self.assertEqual((fields["quotationValue"]["value"], fields["quotationValue"]["sourceActionIds"]), ({"amount": "1250.50", "currency": "GBP"}, [new.pk]))

    def test_a_quotation_sent_without_a_value_has_no_value(self) -> None:
        sent = self.done("SEND_QUOTATION", day(-2))
        fields = self.summary()
        self.assertEqual((fields["quotationSent"]["value"], fields["quotationSent"]["sourceActionIds"], fields["quotationValue"]["value"]), (True, [sent.pk], None))


class NextFollowUpTests(EngagementTestCase):
    def test_the_next_follow_up_is_the_earliest_open_action(self) -> None:
        self.planned("Later", due=day(9))
        soonest = self.planned("Soonest", due=day(3))
        started = self.planned("Started", due=day(5))
        Action.transition(started.pk, "IN_PROGRESS", self.user)
        fields = self.summary()
        self.assertEqual((fields["nextAction"]["value"], fields["nextAction"]["sourceActionIds"], fields["nextFollowUpDate"]["value"]), ("Soonest", [soonest.pk], stamp(day(3))))

    def test_only_open_and_in_progress_actions_count(self) -> None:
        self.planned("Draft", status="DRAFT", due=day(1))
        self.done("EMAIL", day(-1))
        cancelled = self.planned("Cancelled", due=day(2))
        Action.transition(cancelled.pk, "CANCELLED", self.user)
        fields = self.summary()
        self.assertEqual((fields["nextAction"]["value"], fields["nextFollowUpDate"]["value"]), (None, None))

    def test_an_overdue_action_is_still_the_next_thing_to_do(self) -> None:
        late = self.planned("Overdue", due=datetime(2020, 1, 1, tzinfo=dt_timezone.utc))
        self.planned("Future", due=day(3))
        self.assertEqual(self.summary()["nextAction"]["sourceActionIds"], [late.pk])


class FollowsTheRecordsTests(EngagementTestCase):
    """Nothing is stored: every read starts again from the actions and notes."""

    def test_the_values_change_when_the_underlying_records_change(self) -> None:
        action = self.planned("Chase Pat", due=day(2))
        before = self.summary()
        self.assertEqual((before["nextAction"]["value"], before["outreachAttempts"]["value"], before["lastContactChannel"]["value"]), ("Chase Pat", 0, None))
        Action.update(action.pk, {"channel": "CALL"}, self.user)
        Action.transition(action.pk, "DONE", self.user, outcome="REQUESTED_PRICING")
        after = self.summary()
        self.assertEqual((after["nextAction"]["value"], after["outreachAttempts"]["value"], after["lastContactChannel"]["value"], after["responseStatus"]["value"]),
                         (None, 1, "CALL", "REQUESTED_PRICING"))
        Action.update(action.pk, {"outcome": "NOT_INTERESTED"}, self.user)
        self.assertEqual(self.summary()["responseStatus"]["value"], "NOT_INTERESTED")
        Action.transition(action.pk, "OPEN", self.user, outcome_note="Reopened after a call back")
        reopened = self.summary()
        self.assertEqual((reopened["outreachAttempts"]["value"], reopened["nextAction"]["value"]), (0, "Chase Pat"))
        Action.remove(action.pk, self.user)
        removed = self.summary()
        self.assertEqual((removed["nextAction"]["value"], removed["outreachAttempts"]["value"]), (None, 0))

    def test_reading_writes_nothing(self) -> None:
        self.done("EMAIL", day(-1))
        self.note("OBJECTION", "Too dear", day(-1))
        counts = lambda: (Action.objects.count(), Note.objects.count(), EvidenceClaim.objects.count(), ProfileField.objects.count())  # noqa: E731
        before = counts()
        stored = list(Action.objects.values_list("pk", "updated_at")) + list(Note.objects.values_list("pk", "updated_at"))
        for _ in range(3):
            self.summary()
        self.assertEqual(counts(), before)
        self.assertEqual(list(Action.objects.values_list("pk", "updated_at")) + list(Note.objects.values_list("pk", "updated_at")), stored)

    def test_no_model_stores_engagement_values(self) -> None:
        from django.apps import apps

        names = [model._meta.db_table for model in apps.get_models() if model.__module__.startswith("tradepilot_apps")]
        self.assertEqual([name for name in names if "engagement" in name], [])

    def test_the_values_cannot_be_written_through_any_endpoint(self) -> None:
        derived = {"owner_type": OwnerType.DERIVED, "allow_user_entry": False}
        for key in FIELD_KEYS.values():
            make_definition(key, **derived)
        Company.update(self.company.pk, {"owner_id": self.user.pk})
        before = self.summary()
        for key in (FIELD_KEYS["lastContactDate"], FIELD_KEYS["outreachAttempts"], FIELD_KEYS["nextAction"]):
            response = self.put("evidence-profile-field-update", {"company_id": self.company.pk, "field_key": key, "value": "x"})
            self.assertEqual(response.status_code, 403, response.content)
            self.assertEqual(self.put("evidence-profile-field-clear", {"company_id": self.company.pk, "field_key": key}).status_code, 403)
        self.assertEqual(self.summary(), before)
        self.assertFalse(EvidenceClaim.objects.exists())


class QueryCountTests(EngagementTestCase):
    def test_the_number_of_queries_does_not_grow_with_the_history(self) -> None:
        self.done("EMAIL", day(-3))
        self.note("OBJECTION", "Too dear", day(-3))
        with CaptureQueriesContext(connection) as small:
            self.get(ENDPOINT, company_id=self.company.pk)
        for number in range(30):
            self.done(("EMAIL", "CALL", "MEETING", "SEND_SAMPLE", "SEND_QUOTATION")[number % 5], day(-number - 5))
            self.planned(f"Open {number}", due=day(number + 1))
            self.note(("REQUIREMENT", "OBJECTION", "SAMPLE_FEEDBACK", "GENERAL")[number % 4], f"Note {number}", day(-number - 5))
        with CaptureQueriesContext(connection) as large:
            self.get(ENDPOINT, company_id=self.company.pk)
        self.assertEqual(len(small), len(large))
        self.assertLessEqual(len(large), 8)


class ComputeIsPureTests(EngagementTestCase):
    def test_compute_only_reads_the_rows_it_is_given(self) -> None:
        values = EngagementSummary.compute([], [])
        self.assertEqual(list(values), list(FIELD_KEYS))
        self.assertEqual(values["outreachAttempts"], {"value": 0, "sourceActionIds": [], "sourceNoteIds": []})
