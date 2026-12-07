from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft

BASE = datetime(2026, 3, 10, 12, tzinfo=dt_timezone.utc)
ENDPOINT = "notes-timeline-get-all"


def at(offset_hours: int) -> datetime:
    return BASE + timedelta(hours=offset_hours)


class TimelineTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other_company = Company.create("Other Co", cls.admin.pk)
        cls.contact = Contact.create(cls.company.pk, "Pat Example", cls.admin.pk)
        cls.other_contact = Contact.create(cls.company.pk, "Sam Example", cls.admin.pk)
        cls.elsewhere_contact = Contact.create(cls.other_company.pk, "Alex Elsewhere", cls.admin.pk)

    def note(self, when: datetime, content: str = "A note", company=None, author=None, **related) -> Note:
        note = Note.create((company or self.company).pk, content, (author or self.user).pk, **related)
        Note.objects.filter(pk=note.pk).update(created_at=when)
        return note

    def action(self, when: datetime, title: str = "An action", done: bool = True, company=None, **fields) -> Action:
        company = company or self.company
        if done:
            return Action.log_activity(company.pk, "CALL", "INTERESTED", self.user.pk, title=title, completed_at=when, **fields)
        action = Action.create(company.pk, title, "FOLLOW_UP", self.user.pk, **fields)
        Action.objects.filter(pk=action.pk).update(created_at=when)
        return action

    def decision(self, when: datetime, state: str = "DISMISSED", title: str = "A suggestion", company=None, **fields) -> ActionSuggestion:
        company = company or self.company
        Company.record_identity(company.pk, 100, resolved=True)
        claim = self.research(self.status_field, f"fact for {title}", company=company)
        draft = SuggestionDraft(company_id=company.pk, suggestion_type="NEXT_ACTION", title=title, rationale="Because", dedupe_key=title,
                                generated_by="test-generator", evidence_claim_ids=(claim.pk,), **fields)
        suggestion = SuggestionIntake.store(draft).suggestion
        if state == "DISMISSED":
            ActionSuggestion.dismiss(suggestion.pk, self.manager, "Not relevant")
        elif state == "ACCEPTED":
            ActionSuggestion.accept(suggestion.pk, self.manager)
            Action.objects.filter(source_suggestion=suggestion).update(created_at=when)  # the action it created happens then too
        ActionSuggestion.objects.filter(pk=suggestion.pk).update(decided_at=when if state != "SUGGESTED" else None)
        return ActionSuggestion.objects.get(pk=suggestion.pk)

    def timeline(self, **params):
        return self.get(ENDPOINT, **{"company_id": self.company.pk, **params})

    def items(self, response) -> list[dict]:
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def labels(self, response) -> list[str]:
        return [f'{item["kind"][0]}:{item["title"]}' for item in self.items(response)]


class AccessAndScopeTests(TimelineTestCase):
    def test_it_needs_a_signed_in_user_and_only_reads(self) -> None:
        self.sign_out()
        self.assertEqual(self.client.get(reverse(ENDPOINT)).status_code, 401)
        self.sign_in()
        for verb in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.client, verb)(reverse(ENDPOINT), {"company_id": self.company.pk}, format="json").status_code, 405)

    def test_a_company_or_a_contact_is_needed(self) -> None:
        response = self.get(ENDPOINT)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("company_id or a contact_id", self.errors(response))
        self.assertEqual(self.get(ENDPOINT, company_id="", contact_id="").status_code, 400)

    def test_bad_values_are_refused(self) -> None:
        for params in ({"company_id": 0}, {"company_id": "x"}, {"kind": "EMAIL"}, {"sort_order": "sideways"}, {"page_num": 0}, {"limit": 0},
                       {"limit": 101}, {"from_date": "2026-03-01"}, {"to_date": "soon"}, {"from_date": "10-03-26", "to_date": "09-03-26"}):
            with self.subTest(params=params):
                self.assertEqual(self.timeline(**params).status_code, 400)

    def test_missing_and_deactivated_companies_and_contacts_are_a_404(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        removed = Contact.create(self.company.pk, "Removed", self.admin.pk)
        Contact.remove(removed.pk)
        for params in ({"company_id": 999999}, {"company_id": gone.pk}, {"contact_id": 999999}, {"contact_id": removed.pk}):
            with self.subTest(params=params):
                self.assertEqual(self.get(ENDPOINT, **params).status_code, 404)

    def test_the_service_itself_refuses_a_history_with_no_owner(self) -> None:
        from tradepilot_apps.common.exceptions import ValidationErrors
        from tradepilot_apps.notes_actions.services.timeline import Timeline

        with self.assertRaises(ValidationErrors):
            Timeline.page(company_id=None, contact_id=None, kind=None, from_date=None, to_date=None, descending=True, page_num=1, limit=10)

    def test_a_contact_must_belong_to_the_company(self) -> None:
        response = self.get(ENDPOINT, company_id=self.company.pk, contact_id=self.elsewhere_contact.pk)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("contact_id", self.errors(response))

    def test_a_deactivated_company_hides_its_history(self) -> None:
        self.note(at(0), company=self.other_company)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.timeline(company_id=self.other_company.pk).status_code, 404)

    def test_an_empty_history_is_one_empty_page(self) -> None:
        self.assertEqual(self.timeline().json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_any_signed_in_user_can_read_any_history(self) -> None:
        self.note(at(0), author=self.other_sales)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(len(self.items(self.timeline())), 1)


class MergeTests(TimelineTestCase):
    def test_notes_actions_and_decisions_are_merged_in_time_order(self) -> None:
        self.note(at(1), "first note")
        self.action(at(2), "call made")
        self.decision(at(3), "DISMISSED", "idea dismissed")
        self.note(at(4), "second note")
        self.decision(at(5), "DISMISSED", "idea dropped")
        self.assertEqual(self.labels(self.timeline()),
                         ["S:idea dropped", "N:GENERAL", "S:idea dismissed", "A:call made", "N:GENERAL"])
        self.assertEqual(self.labels(self.timeline(sort_order="asc")),
                         ["N:GENERAL", "A:call made", "S:idea dismissed", "N:GENERAL", "S:idea dropped"])

    def test_an_accepted_suggestion_shows_both_the_decision_and_the_action_it_created(self) -> None:
        decision = self.decision(at(3), "ACCEPTED", "Chase Pat")
        items = self.items(self.timeline(sort_order="asc"))
        self.assertEqual([(i["kind"], i["title"]) for i in items], [("ACTION", "Chase Pat"), ("SUGGESTION_DECISION", "Chase Pat")])
        self.assertEqual((items[0]["id"], items[1]["acceptedActionId"], items[1]["state"]), (decision.accepted_action.pk, decision.accepted_action.pk, "ACCEPTED"))

    def test_every_item_has_its_kind_time_actor_and_the_fields_of_its_own_kind_only(self) -> None:
        note = self.note(at(1), "Asked for a catalogue", contact_id=self.contact.pk)
        action = self.action(at(2), "Sent the catalogue", contact_id=self.contact.pk)
        decision = self.decision(at(3), "ACCEPTED", "Chase Pat")
        items = self.items(self.timeline())
        n = next(i for i in items if i["kind"] == "NOTE")
        a = next(i for i in items if i["kind"] == "ACTION" and i["id"] == action.pk)
        s = next(i for i in items if i["kind"] == "SUGGESTION_DECISION")
        self.assertEqual((n["id"], n["occurredAt"], n["actorName"], n["contactName"], n["content"], n["noteType"], n["verificationStatus"]),
                         (note.pk, "2026-03-10T13:00:00Z", "Example Sales", "Pat Example", "Asked for a catalogue", "GENERAL", "USER_PROVIDED"))
        self.assertEqual((a["id"], a["occurredAt"], a["actorName"], a["actionType"], a["channel"], a["status"], a["outcome"], a["isOverdue"]),
                         (action.pk, "2026-03-10T14:00:00Z", "Example Sales", "CALL", "CALL", "DONE", "INTERESTED", False))
        self.assertEqual((s["id"], s["occurredAt"], s["actorName"], s["state"], s["suggestionType"], s["acceptedActionId"], s["title"]),
                         (decision.pk, "2026-03-10T15:00:00Z", "Manager", "ACCEPTED", "NEXT_ACTION", decision.accepted_action.pk, "Chase Pat"))
        for item, own in ((n, {"noteType", "content", "verificationStatus", "parentNoteId", "replyCount"}),
                          (a, {"actionType", "channel", "status", "priority", "outcome", "dueAt", "isOverdue", "assignedToName", "closedByName"}),
                          (s, {"suggestionType", "state", "decisionReason", "acceptedActionId"})):
            others = {"noteType", "content", "verificationStatus", "parentNoteId", "replyCount", "actionType", "channel", "status", "priority", "outcome",
                      "dueAt", "isOverdue", "assignedToName", "closedByName", "suggestionType", "state", "decisionReason", "acceptedActionId"} - own
            for name in others:
                self.assertIsNone(item[name], f'{item["kind"]}.{name}')

    def test_an_action_happens_when_it_was_finished_otherwise_when_it_was_created(self) -> None:
        planned = self.action(at(-48), "Planned only", done=False)
        finished = self.action(at(10), "Finished later")
        Action.objects.filter(pk=finished.pk).update(created_at=at(-100))
        by_title = {item["title"]: item for item in self.items(self.timeline())}
        self.assertEqual(by_title["Planned only"]["occurredAt"], "2026-03-08T12:00:00Z")
        self.assertEqual(by_title["Finished later"]["occurredAt"], "2026-03-10T22:00:00Z")
        self.assertEqual((by_title["Planned only"]["status"], by_title["Planned only"]["id"]), ("DRAFT", planned.pk))

    def test_an_undecided_suggestion_is_not_history(self) -> None:
        self.decision(at(1), "SUGGESTED", "Still open")
        self.decision(at(2), "DISMISSED", "Decided")
        self.assertEqual(self.labels(self.timeline()), ["S:Decided"])

    def test_deleted_notes_and_actions_are_not_listed(self) -> None:
        gone_note = self.note(at(1), "gone")
        gone_action = self.action(at(2), "gone")
        self.note(at(3), "kept")
        Note.remove(gone_note.pk, self.user)
        Action.remove(gone_action.pk, self.user)
        self.assertEqual([item["content"] for item in self.items(self.timeline())], ["kept"])

    def test_replies_are_listed_with_their_parent(self) -> None:
        parent = self.note(at(1), "question")
        self.note(at(2), "answer", parent_note_id=parent.pk)
        items = self.items(self.timeline(sort_order="asc"))
        self.assertEqual([(item["content"], item["parentNoteId"]) for item in items], [("question", None), ("answer", parent.pk)])

    def test_the_same_moment_is_ordered_the_same_way_every_time(self) -> None:
        self.decision(at(1), "DISMISSED", "decision")
        self.action(at(1), "action")
        self.note(at(1), "note")
        self.assertEqual([item["kind"] for item in self.items(self.timeline(sort_order="asc"))], ["NOTE", "ACTION", "SUGGESTION_DECISION"])
        self.assertEqual([item["kind"] for item in self.items(self.timeline(sort_order="desc"))], ["SUGGESTION_DECISION", "ACTION", "NOTE"])

    def test_other_companies_never_leak_in(self) -> None:
        self.note(at(1), "mine")
        self.note(at(2), "theirs", company=self.other_company)
        self.action(at(3), "theirs too", company=self.other_company)
        self.assertEqual([item["content"] for item in self.items(self.timeline())], ["mine"])

    def test_the_overdue_flag_and_the_assignee_come_with_an_open_action(self) -> None:
        late = Action.create(self.company.pk, "Chase", "FOLLOW_UP", self.user.pk, status="OPEN", assigned_to_id=self.manager.pk,
                             due_at=datetime(2020, 1, 1, tzinfo=dt_timezone.utc))
        item = self.items(self.timeline())[0]
        self.assertEqual((item["id"], item["isOverdue"], item["assignedToName"], item["status"]), (late.pk, True, "Manager", "OPEN"))


class FilterTests(TimelineTestCase):
    def test_the_kind_narrows_the_list(self) -> None:
        self.note(at(1), "n")
        self.action(at(2), "a")
        self.decision(at(3), "DISMISSED", "s")
        for kind, expected in (("NOTE", ["N:GENERAL"]), ("ACTION", ["A:a"]), ("SUGGESTION_DECISION", ["S:s"])):
            with self.subTest(kind=kind):
                self.assertEqual(self.labels(self.timeline(kind=kind)), expected)
        self.assertEqual(len(self.items(self.timeline(kind=""))), 3)

    def test_a_contacts_history_is_only_what_is_about_that_contact(self) -> None:
        self.note(at(1), "about Pat", contact_id=self.contact.pk)
        self.note(at(2), "about Sam", contact_id=self.other_contact.pk)
        self.note(at(3), "about nobody")
        self.action(at(4), "call Pat", contact_id=self.contact.pk)
        self.action(at(5), "call Sam", contact_id=self.other_contact.pk)
        self.decision(at(6), "DISMISSED", "for Pat", contact_id=self.contact.pk)
        self.decision(at(7), "DISMISSED", "for nobody")
        response = self.get(ENDPOINT, contact_id=self.contact.pk)
        self.assertEqual(self.labels(response), ["S:for Pat", "A:call Pat", "N:GENERAL"])
        self.assertEqual({item["contactName"] for item in self.items(response)}, {"Pat Example"})
        self.assertEqual(self.labels(self.get(ENDPOINT, company_id=self.company.pk, contact_id=self.contact.pk)), ["S:for Pat", "A:call Pat", "N:GENERAL"])

    def test_the_dates_bound_when_things_happened_and_include_both_days(self) -> None:
        self.note(datetime(2026, 3, 9, 23, 59, tzinfo=dt_timezone.utc), "before")
        self.note(datetime(2026, 3, 10, 0, 0, tzinfo=dt_timezone.utc), "first moment")
        self.action(datetime(2026, 3, 11, 23, 59, 59, tzinfo=dt_timezone.utc), "last moment")
        self.decision(datetime(2026, 3, 12, 0, 0, tzinfo=dt_timezone.utc), "DISMISSED", "after")
        self.note(datetime(2026, 3, 11, 23, 59, 59, 999999, tzinfo=dt_timezone.utc), "very last instant")
        self.assertEqual(sorted(self.labels(self.timeline(from_date="10-03-26", to_date="11-03-26"))), ["A:last moment", "N:GENERAL", "N:GENERAL"])
        self.assertIn("very last instant", [i["content"] for i in self.items(self.timeline(to_date="11-03-26"))])
        self.assertEqual(self.labels(self.timeline(to_date="09-03-26")), ["N:GENERAL"])
        self.assertEqual(self.labels(self.timeline(from_date="12-03-26")), ["S:after"])
        self.assertEqual(len(self.items(self.timeline(from_date="01-01-30"))), 0)


class PagingTests(TimelineTestCase):
    def build(self) -> list[str]:
        """Eleven events from the three sources, interleaved, oldest first by hour."""
        order = []
        for hour in range(11):
            kind = hour % 3
            if kind == 0:
                self.note(at(hour), f"note {hour}")
                order.append(f"note {hour}")
            elif kind == 1:
                self.action(at(hour), f"action {hour}")
                order.append(f"action {hour}")
            else:
                self.decision(at(hour), "DISMISSED", f"decision {hour}")
                order.append(f"decision {hour}")
        return order

    def names(self, response) -> list[str]:
        return [item["content"] or item["title"] for item in self.items(response)]

    def test_pages_cover_the_whole_history_once_in_order_whichever_way_it_is_read(self) -> None:
        oldest_first = self.build()
        for sort_order, expected in (("asc", oldest_first), ("desc", list(reversed(oldest_first)))):
            seen = []
            for page_num in range(1, 5):
                response = self.timeline(sort_order=sort_order, limit=3, page_num=page_num)
                data = response.json()["data"]
                self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (page_num, 4, 11))
                seen += self.names(response)
            self.assertEqual(seen, expected, sort_order)

    def test_links_to_the_next_and_previous_pages(self) -> None:
        self.build()
        first = self.timeline(limit=4).json()["data"]
        middle = self.timeline(limit=4, page_num=2).json()["data"]
        last = self.timeline(limit=4, page_num=3).json()["data"]
        self.assertIn("page_num=2", first["nextPageUrl"])
        self.assertNotIn("previousPageUrl", first)
        self.assertEqual(("page_num=3" in middle["nextPageUrl"], "page_num=1" in middle["previousPageUrl"]), (True, True))
        self.assertNotIn("nextPageUrl", last)
        self.assertEqual(len(last["data"]), 3)

    def test_a_page_past_the_last_is_a_400(self) -> None:
        self.build()
        self.assertEqual(self.timeline(limit=4, page_num=4).status_code, 400)
        self.assertEqual(self.timeline(limit=100, page_num=2).status_code, 400)

    def test_the_count_follows_the_filters(self) -> None:
        self.build()
        self.assertEqual(self.timeline(kind="NOTE", limit=1).json()["data"]["totalCount"], 4)
        self.assertEqual(self.timeline(kind="ACTION", limit=1).json()["data"]["totalPage"], 4)

    def test_an_item_never_appears_on_two_pages(self) -> None:
        self.build()
        ids = []
        for page_num in range(1, 7):
            ids += [(item["kind"], item["id"]) for item in self.items(self.timeline(limit=2, page_num=page_num))]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 11)


class QueryCountTests(TimelineTestCase):
    def test_the_number_of_queries_does_not_grow_with_the_history(self) -> None:
        self.note(at(0))
        self.action(at(1))
        self.decision(at(2), "DISMISSED", "first")
        with CaptureQueriesContext(connection) as small:
            self.timeline()
        for number in range(25):
            self.note(at(number + 10), f"n{number}", contact_id=self.contact.pk)
            self.action(at(number + 10), f"a{number}", contact_id=self.contact.pk)
            self.decision(at(number + 10), "ACCEPTED" if number % 2 else "DISMISSED", f"s{number}", contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as large:
            response = self.timeline(limit=50)
        self.assertEqual(len(self.items(response)), 50)
        self.assertEqual(len(small), len(large))
        self.assertLessEqual(len(large), 12)

    def test_a_deep_page_costs_no_more_queries_than_the_first(self) -> None:
        for number in range(30):
            self.note(at(number), f"n{number}")
            self.action(at(number), f"a{number}")
        with CaptureQueriesContext(connection) as first:
            self.timeline(limit=10)
        with CaptureQueriesContext(connection) as deep:
            self.timeline(limit=10, page_num=6)
        self.assertEqual(len(first), len(deep))
