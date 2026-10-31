from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.common.models import SourceType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion
from tradepilot_apps.notes_actions.models.action import SUGGESTION_ACTION_TYPE
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.tests.test_suggestion_intake import IntakeTestCase

SUGGESTION_LOGGER = "tradepilot_apps.notes_actions.views.suggestion"
SECRET = "Priya Privatename prefers WhatsApp on +44 7700 900123"
ENDPOINTS = [("get", "notes-suggestion-get"), ("get", "notes-suggestion-get-all"), ("put", "notes-suggestion-accept"), ("put", "notes-suggestion-dismiss")]


class SuggestionApiTestCase(IntakeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.confirm_identity()

    def suggest(self, key: str = "key-1", **fields) -> ActionSuggestion:
        """A stored suggestion, made the only way suggestions are made: through the intake service."""
        return SuggestionIntake.store(self.draft(dedupe_key=key, **fields)).suggestion

    def accept(self, suggestion_id: int, **overrides):
        return self.put("notes-suggestion-accept", {"suggestion_id": suggestion_id, **overrides})

    def dismiss(self, suggestion_id: int, reason: str | None = "Not relevant now"):
        payload = {"suggestion_id": suggestion_id, **({"decision_reason": reason} if reason is not None else {})}
        return self.put("notes-suggestion-dismiss", payload)

    def titles(self, response) -> list[str]:
        return [row["title"] for row in response.json()["data"]["data"]]


class SuggestionAccessTests(SuggestionApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for method, name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401)

    def test_each_endpoint_answers_only_its_own_verb(self) -> None:
        for method, name in ENDPOINTS:
            for verb in [m for m in ("get", "post", "put", "patch", "delete") if m != method]:
                with self.subTest(endpoint=name, verb=verb):
                    self.assertEqual(getattr(self.client, verb)(reverse(name)).status_code, 405)

    def test_suggestions_cannot_be_created_edited_or_deleted_over_http(self) -> None:
        for name in ("notes-suggestion-create", "notes-suggestion-update", "notes-suggestion-delete"):
            with self.subTest(endpoint=name), self.assertRaises(NoReverseMatch):
                reverse(name)
        suggestion = self.suggest()
        for verb in ("post", "put", "patch", "delete"):
            response = getattr(self.client, verb)(reverse("notes-suggestion-get"), {"suggestion_id": suggestion.pk, "title": "Changed"}, format="json")
            self.assertEqual(response.status_code, 405)
        self.assertEqual(ActionSuggestion.objects.get().title, "Send the autumn catalogue")


class GetSuggestionApiTests(SuggestionApiTestCase):
    def test_a_suggestion_is_labelled_a_recommendation_and_never_confirmed_intent(self) -> None:
        claim_ids = self.claims(3)
        suggestion = self.suggest(body="Mention the new throws", contact_id=self.contact.pk, confidence=72, priority_hint="HIGH",
                                  suggested_window="Tue-Thu 09:00-11:00 UTC", evidence_claim_ids=claim_ids)
        response = self.get("notes-suggestion-get", suggestion_id=suggestion.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(response.json()["message"], "Suggestion fetched")
        self.assertEqual((data["label"], data["verificationStatus"], data["state"], data["confidence"]), ("Recommendation", "INFERRED", "SUGGESTED", 72))
        self.assertEqual((data["suggestionType"], data["title"], data["body"], data["priorityHint"]), ("NEXT_ACTION", "Send the autumn catalogue", "Mention the new throws", "HIGH"))
        self.assertEqual((data["rationale"], data["generatedBy"], data["contactName"], data["companyName"]),
                         ("They asked for a catalogue last week", "test-generator", "Pat Example", "Example Co"))
        self.assertEqual((data["evidenceClaimCount"], data["evidenceSourceCategoryCount"], sorted(data["evidenceClaimIds"])), (3, 3, sorted(claim_ids)))
        for unset in ("decidedById", "decidedAt", "decisionReason", "overrideReason", "acceptedActionId"):
            self.assertIsNone(data[unset], unset)
        self.assertNotIn("dedupeKey", data)

    def test_the_source_category_count_counts_types_not_claims(self) -> None:
        same_type = tuple(self.research(self.status_field, f"v{n}", source_type=SourceType.NEWS_PRESS).pk for n in range(3))
        data = self.get("notes-suggestion-get", suggestion_id=self.suggest(evidence_claim_ids=same_type).pk).json()["data"]
        self.assertEqual((data["evidenceClaimCount"], data["evidenceSourceCategoryCount"]), (3, 1))

    def test_a_held_back_recommendation_reads_as_a_research_gap(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=None, identity_resolved_at=None)
        data = self.get("notes-suggestion-get", suggestion_id=self.suggest(title="Pitch the buyer", body="Pitch them").pk).json()["data"]
        self.assertEqual((data["suggestionType"], data["title"], data["body"], data["label"]), ("RESEARCH_GAP", "Resolve identity first: Pitch the buyer", "", "Recommendation"))
        self.assertIn("Resolve identity first", data["missingInformation"])

    def test_an_overridden_gate_shows_its_reason(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=40, identity_resolved_at=None)
        data = self.get("notes-suggestion-get", suggestion_id=self.suggest(override_reason="Confirmed by phone").pk).json()["data"]
        self.assertEqual((data["suggestionType"], data["overrideReason"]), ("NEXT_ACTION", "Confirmed by phone"))

    def test_values_selects_fields_including_the_label_and_claim_ids(self) -> None:
        suggestion = self.suggest()
        self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion.pk, values="suggestionId,state").json()["data"],
                         {"suggestionId": suggestion.pk, "state": "SUGGESTED"})
        self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion.pk, values="label").json()["data"], {"label": "Recommendation"})
        self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion.pk, values="evidenceClaimIds").json()["data"]["evidenceClaimIds"], list(suggestion.evidence_claims.values_list("pk", flat=True)))
        for values in ("dedupeKey", "dedupe_key", "password", "isActive"):
            with self.subTest(values=values):
                self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion.pk, values=values).status_code, 400)

    def test_missing_and_hidden_suggestions_are_a_404(self) -> None:
        self.confirm_identity(self.other_company)
        hidden = self.suggest("elsewhere", company_id=self.other_company.pk, evidence_claim_ids=self.claims(company=self.other_company))
        Company.remove(self.other_company.pk)
        for suggestion_id in (999999, hidden.pk):
            with self.subTest(suggestion_id=suggestion_id):
                self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion_id).status_code, 404)

    def test_the_id_is_required(self) -> None:
        for params in ({}, {"suggestion_id": "x"}, {"suggestion_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-suggestion-get", **params).status_code, 400)

    def test_any_signed_in_user_can_read_any_active_suggestion(self) -> None:
        suggestion = self.suggest()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.get("notes-suggestion-get", suggestion_id=suggestion.pk).status_code, 200)


class ListSuggestionsApiTests(SuggestionApiTestCase):
    def test_an_empty_list_is_one_empty_page(self) -> None:
        self.assertEqual(self.get("notes-suggestion-get-all").json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_newest_first_with_paging_and_a_label_on_every_row(self) -> None:
        for number in range(5):
            self.suggest(f"key-{number}", title=f"Suggestion {number}")
        first = self.get("notes-suggestion-get-all", limit=2)
        data = first.json()["data"]
        self.assertEqual(self.titles(first), ["Suggestion 4", "Suggestion 3"])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertEqual({row["label"] for row in data["data"]}, {"Recommendation"})
        self.assertEqual(self.get("notes-suggestion-get-all", limit=2, page_num=4).status_code, 400)

    def test_every_row_has_its_confidence_state_and_counts(self) -> None:
        self.suggest(confidence=55, evidence_claim_ids=self.claims(2))
        row = self.get("notes-suggestion-get-all").json()["data"]["data"][0]
        self.assertEqual((row["confidence"], row["state"], row["verificationStatus"], row["evidenceClaimCount"], row["evidenceSourceCategoryCount"]),
                         (55, "SUGGESTED", "INFERRED", 2, 2))
        self.assertNotIn("evidenceClaimIds", row)

    def test_low_confidence_and_unscored_suggestions_are_never_hidden_by_default(self) -> None:
        self.suggest("low", title="Low", confidence=3)
        self.suggest("none", title="Unscored", confidence=None)
        self.suggest("high", title="High", confidence=90)
        self.assertEqual(sorted(self.titles(self.get("notes-suggestion-get-all"))), ["High", "Low", "Unscored"])
        self.assertEqual(sorted(self.titles(self.get("notes-suggestion-get-all", min_confidence=50))), ["High"])
        self.assertEqual(sorted(self.titles(self.get("notes-suggestion-get-all", min_confidence=0))), ["High", "Low"])  # unscored has no confidence to compare

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        accepted = self.suggest("a", title="Accepted one")
        self.suggest("b", title="Timing", suggestion_type="TIMING", contact_id=self.contact.pk)
        self.suggest("c", title="Gap", suggestion_type="RESEARCH_GAP", missing_information="Who buys?", evidence_claim_ids=())
        self.accept(accepted.pk)
        cases = [({"state": "ACCEPTED"}, ["Accepted one"]), ({"state": "SUGGESTED"}, ["Gap", "Timing"]), ({"suggestion_type": "TIMING"}, ["Timing"]),
                 ({"suggestion_type": "RESEARCH_GAP"}, ["Gap"]), ({"contact_id": self.contact.pk}, ["Timing"]), ({"verification_status": "INFERRED"}, ["Accepted one", "Gap", "Timing"]),
                 ({"verification_status": "VERIFIED"}, []), ({"company_id": self.company.pk, "state": "SUGGESTED", "suggestion_type": "TIMING"}, ["Timing"]),
                 ({"state": "", "suggestion_type": "", "company_id": "", "min_confidence": "", "verification_status": ""}, ["Accepted one", "Gap", "Timing"])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(sorted(self.titles(self.get("notes-suggestion-get-all", **params))), expected)

    def test_bad_filters_are_refused(self) -> None:
        for params in ({"state": "DONE"}, {"suggestion_type": "ADVICE"}, {"verification_status": "MAYBE"}, {"min_confidence": 101}, {"min_confidence": -1},
                       {"min_confidence": "x"}, {"company_id": 0}, {"filter_key": "dedupeKey", "filter_value": "x"}, {"filter_key": "password", "filter_value": "x"},
                       {"filter_key": "title", "filter_value": "x"}, {"sort_by": "dedupeKey"}, {"sort_by": "nope"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-suggestion-get-all", **params).status_code, 400)

    def test_search_sort_and_values(self) -> None:
        self.suggest("a", title="Send the AUTUMN catalogue", confidence=10)
        self.suggest("b", title="Chase", rationale="Because they went quiet", confidence=90)
        self.assertEqual(self.titles(self.get("notes-suggestion-get-all", search_key="autumn")), ["Send the AUTUMN catalogue"])
        self.assertEqual(self.titles(self.get("notes-suggestion-get-all", search_key="WENT QUIET")), ["Chase"])
        self.assertEqual(self.titles(self.get("notes-suggestion-get-all", sort_by="confidence", sort_order="desc")), ["Chase", "Send the AUTUMN catalogue"])
        row = self.get("notes-suggestion-get-all", values="suggestionId,confidence").json()["data"]["data"][0]
        self.assertEqual(set(row), {"suggestionId", "confidence"})

    def test_dates_bound_the_list_by_when_it_was_generated(self) -> None:
        self.suggest()
        today = timezone.now().strftime("%d-%m-%y")
        yesterday = (timezone.now() - timedelta(days=1)).strftime("%d-%m-%y")
        self.assertEqual(self.get("notes-suggestion-get-all", from_date=today).json()["data"]["totalCount"], 1)
        self.assertEqual(self.get("notes-suggestion-get-all", to_date=yesterday).json()["data"]["totalCount"], 0)

    def test_a_deactivated_companys_suggestions_never_appear(self) -> None:
        self.confirm_identity(self.other_company)
        self.suggest("elsewhere", title="Hidden", company_id=self.other_company.pk, evidence_claim_ids=self.claims(company=self.other_company))
        self.suggest("here", title="Kept")
        self.assertEqual(self.get("notes-suggestion-get-all", company_id=999999).status_code, 404)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.get("notes-suggestion-get-all", company_id=self.other_company.pk).status_code, 404)
        self.assertEqual(self.titles(self.get("notes-suggestion-get-all")), ["Kept"])

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        for number in range(3):
            self.suggest(f"small-{number}", evidence_claim_ids=self.claims(2), contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as small:
            self.get("notes-suggestion-get-all")
        for number in range(12):
            self.suggest(f"large-{number}", evidence_claim_ids=self.claims(3), contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as large:
            self.get("notes-suggestion-get-all", limit=50)
        self.assertEqual(len(small), len(large))


class AcceptSuggestionApiTests(SuggestionApiTestCase):
    def test_accepting_creates_exactly_one_action_owned_by_the_person_who_accepted(self) -> None:
        suggestion = self.suggest(body="Mention the new throws", contact_id=self.contact.pk, priority_hint="HIGH")
        with self.assertLogs(SUGGESTION_LOGGER, level="INFO"):
            response = self.accept(suggestion.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Suggestion accepted")
        data = response.json()["data"]
        action, decided = data["action"], data["suggestion"]
        self.assertEqual(Action.objects.count(), 1)
        self.assertEqual((action["status"], action["actionType"], action["title"], action["message"], action["priority"]),
                         ("DRAFT", "FOLLOW_UP", "Send the autumn catalogue", "Mention the new throws", "HIGH"))
        self.assertEqual((action["origin"], action["sourceSuggestionId"], action["createdById"], action["contactName"]),
                         ("ACCEPTED_SUGGESTION", suggestion.pk, self.user.pk, "Pat Example"))
        self.assertIsNone(action["assignedToId"])
        self.assertEqual((decided["state"], decided["decidedById"], decided["decidedByName"], decided["acceptedActionId"]),
                         ("ACCEPTED", self.user.pk, "Example Sales", action["actionId"]))
        self.assertIsNotNone(decided["decidedAt"])
        self.assertEqual(decided["verificationStatus"], "INFERRED")  # accepting does not make it a fact

    def test_each_suggestion_type_becomes_its_action_type(self) -> None:
        expected = {"NEXT_ACTION": "FOLLOW_UP", "OPENING_MESSAGE": "EMAIL", "APPROACH": "FOLLOW_UP", "TIMING": "FOLLOW_UP",
                    "CONTACT_TO_APPROACH": "FOLLOW_UP", "RESEARCH_GAP": "RESEARCH_GAP"}
        self.assertEqual(set(expected), set(SUGGESTION_ACTION_TYPE))  # a new suggestion type must get a deliberate mapping here
        for number, (suggestion_type, action_type) in enumerate(expected.items()):
            with self.subTest(suggestion_type=suggestion_type):
                extra = {"missing_information": "What is missing"} if suggestion_type == "RESEARCH_GAP" else {}
                suggestion = self.suggest(f"type-{number}", suggestion_type=suggestion_type, **extra)
                action = self.accept(suggestion.pk).json()["data"]["action"]
                self.assertEqual(action["actionType"], action_type)
        email = Action.objects.get(action_type="EMAIL")
        self.assertEqual(email.channel, "EMAIL")  # the channel follows the type

    def test_a_draft_unless_both_an_assignee_and_a_due_time_are_known(self) -> None:
        due = (timezone.now() + timedelta(days=3)).isoformat()
        cases = [({}, "DRAFT"), ({"assigned_to_id": self.manager.pk}, "DRAFT"), ({"due_at": due}, "DRAFT"),
                 ({"assigned_to_id": self.manager.pk, "due_at": due}, "OPEN")]
        for number, (overrides, status) in enumerate(cases):
            with self.subTest(overrides=list(overrides)):
                suggestion = self.suggest(f"status-{number}")
                action = self.accept(suggestion.pk, **overrides).json()["data"]["action"]
                self.assertEqual(action["status"], status)
                if "assigned_to_id" in overrides:
                    self.assertEqual(action["assignedToName"], "Manager")
                if "due_at" in overrides:
                    self.assertIsNotNone(action["dueAt"])

    def test_the_overrides_replace_what_the_suggestion_proposed(self) -> None:
        suggestion = self.suggest(body="Original body", priority_hint="LOW")
        action = self.accept(suggestion.pk, title="My own title", message="My own talking points", priority="HIGH").json()["data"]["action"]
        self.assertEqual((action["title"], action["message"], action["priority"]), ("My own title", "My own talking points", "HIGH"))
        stored = ActionSuggestion.objects.get(pk=suggestion.pk)
        self.assertEqual((stored.title, stored.body, stored.priority_hint), ("Send the autumn catalogue", "Original body", "LOW"))

    def test_without_a_priority_hint_the_action_is_medium(self) -> None:
        self.assertEqual(self.accept(self.suggest().pk).json()["data"]["action"]["priority"], "MEDIUM")

    def test_a_suggestion_can_be_accepted_only_once(self) -> None:
        suggestion = self.suggest()
        self.assertEqual(self.accept(suggestion.pk).status_code, 200)
        again = self.accept(suggestion.pk)
        self.assertEqual(again.status_code, 409, again.content)
        self.assertIn("already been accepted", again.json()["message"])
        self.assertEqual(Action.objects.count(), 1)

    def test_a_dismissed_suggestion_cannot_be_accepted_and_an_accepted_one_cannot_be_dismissed(self) -> None:
        dismissed, accepted = self.suggest("d"), self.suggest("a")
        self.dismiss(dismissed.pk)
        self.accept(accepted.pk)
        self.assertEqual(self.accept(dismissed.pk).status_code, 409)
        self.assertEqual(self.dismiss(accepted.pk).status_code, 409)
        self.assertEqual(Action.objects.count(), 1)
        self.assertEqual(ActionSuggestion.objects.get(pk=dismissed.pk).state, "DISMISSED")

    def test_the_database_itself_refuses_a_second_action_for_one_suggestion(self) -> None:
        suggestion = self.suggest()
        self.accept(suggestion.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Action.objects.create(company=self.company, title="Second", action_type="CALL", created_by=self.user,
                                  origin="ACCEPTED_SUGGESTION", source_suggestion=suggestion)

    def test_a_bad_override_changes_nothing_at_all(self) -> None:
        self.other_sales.is_active = False
        self.other_sales.save()
        suggestion = self.suggest()
        for overrides in ({"assigned_to_id": 999999}, {"assigned_to_id": self.other_sales.pk}, {"due_at": "soon"}, {"priority": "URGENT"},
                          {"title": "   "}, {"title": "x" * 256}, {"assigned_to_id": 0}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.accept(suggestion.pk, **overrides).status_code, 400)
        stored = ActionSuggestion.objects.get(pk=suggestion.pk)
        self.assertEqual((stored.state, stored.decided_by), ("SUGGESTED", None))
        self.assertFalse(Action.objects.exists())

    def test_the_decision_columns_cannot_be_sent(self) -> None:
        suggestion = self.suggest()
        response = self.accept(suggestion.pk, state="DISMISSED", decided_by_id=self.manager.pk, origin="MANUAL", source_suggestion_id=1,
                               created_by_id=self.manager.pk, action_type="CALL", status="DONE", verification_status="VERIFIED")
        self.assertEqual(response.status_code, 200, response.content)
        action = Action.objects.get()
        self.assertEqual((action.action_type, action.status, action.created_by_id, action.origin), ("FOLLOW_UP", "DRAFT", self.user.pk, "ACCEPTED_SUGGESTION"))
        stored = ActionSuggestion.objects.get(pk=suggestion.pk)
        self.assertEqual((stored.state, stored.decided_by_id, stored.verification_status), ("ACCEPTED", self.user.pk, "INFERRED"))

    def test_any_signed_in_person_can_accept_and_the_action_is_theirs(self) -> None:
        suggestion = self.suggest()
        self.sign_in_as("other.sales@example.com")
        data = self.accept(suggestion.pk).json()["data"]
        self.assertEqual((data["action"]["createdById"], data["suggestion"]["decidedById"]), (self.other_sales.pk, self.other_sales.pk))

    def test_unknown_and_hidden_suggestions_are_a_404(self) -> None:
        self.confirm_identity(self.other_company)
        hidden = self.suggest("elsewhere", company_id=self.other_company.pk, evidence_claim_ids=self.claims(company=self.other_company))
        Company.remove(self.other_company.pk)
        for suggestion_id in (999999, hidden.pk):
            with self.subTest(suggestion_id=suggestion_id):
                self.assertEqual(self.accept(suggestion_id).status_code, 404)
        self.assertEqual(ActionSuggestion.objects.get(pk=hidden.pk).state, "SUGGESTED")

    def test_a_held_back_gap_becomes_a_research_action(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=None, identity_resolved_at=None)
        suggestion = self.suggest(title="Pitch the buyer")
        action = self.accept(suggestion.pk).json()["data"]["action"]
        self.assertEqual((action["actionType"], action["title"]), ("RESEARCH_GAP", "Resolve identity first: Pitch the buyer"))

    def test_editing_the_action_later_never_touches_the_suggestion(self) -> None:
        suggestion = self.suggest()
        action_id = self.accept(suggestion.pk).json()["data"]["action"]["actionId"]
        before = ActionSuggestion.objects.filter(pk=suggestion.pk).values().get()
        self.assertEqual(self.put("notes-action-update", {"action_id": action_id, "title": "Renamed", "priority": "HIGH"}).status_code, 200)
        self.assertEqual(self.put("notes-action-update-status", {"action_id": action_id, "status": "CANCELLED"}).status_code, 200)
        self.assertEqual(ActionSuggestion.objects.filter(pk=suggestion.pk).values().get(), before)

    def test_the_action_can_then_be_worked_like_any_other(self) -> None:
        suggestion = self.suggest()
        action_id = self.accept(suggestion.pk, assigned_to_id=self.user.pk, due_at=(timezone.now() + timedelta(days=2)).isoformat()).json()["data"]["action"]["actionId"]
        self.assertEqual(self.put("notes-action-update-status", {"action_id": action_id, "status": "DONE", "outcome": "INTERESTED"}).status_code, 200)

    def test_the_log_and_the_activity_log_have_ids_and_no_text(self) -> None:
        suggestion = self.suggest(title="Ring Priya Privatename", body=SECRET, rationale=SECRET)
        with self.assertLogs(SUGGESTION_LOGGER, level="INFO") as logs:
            self.accept(suggestion.pk, message=SECRET)
        text = " ".join(logs.output)
        self.assertIn(f"suggestion_id={suggestion.pk}", text)
        for private in (SECRET, "Priya", "+44 7700"):
            self.assertNotIn(private, text)
        for entry in ActivityLog.objects.filter(model__in=["Action", "ActionSuggestion"]):
            self.assertNotIn("Priya", str(entry.details))
        decision = ActivityLog.objects.filter(model="ActionSuggestion", action="Update").first()
        self.assertEqual((decision.user_id, decision.method), (self.user.pk, "PUT"))
        self.assertIn("state", decision.details["fields"])


class DismissSuggestionApiTests(SuggestionApiTestCase):
    def test_dismissing_records_who_when_and_why(self) -> None:
        suggestion = self.suggest()
        with self.assertLogs(SUGGESTION_LOGGER, level="INFO"):
            response = self.dismiss(suggestion.pk, "  They already have a catalogue  ")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Suggestion dismissed")
        data = response.json()["data"]
        self.assertEqual((data["state"], data["decidedById"], data["decidedByName"], data["decisionReason"]),
                         ("DISMISSED", self.user.pk, "Example Sales", "They already have a catalogue"))
        self.assertIsNotNone(data["decidedAt"])
        self.assertFalse(Action.objects.exists())

    def test_a_reason_is_required(self) -> None:
        suggestion = self.suggest()
        for reason in (None, "", "   "):
            with self.subTest(reason=reason):
                response = self.dismiss(suggestion.pk, reason)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("decision_reason", self.errors(response))
        self.assertEqual(self.dismiss(suggestion.pk, "x" * 5001).status_code, 400)
        self.assertEqual(ActionSuggestion.objects.get(pk=suggestion.pk).state, "SUGGESTED")

    def test_a_suggestion_is_dismissed_only_once(self) -> None:
        suggestion = self.suggest()
        self.assertEqual(self.dismiss(suggestion.pk).status_code, 200)
        again = self.dismiss(suggestion.pk, "Second thoughts")
        self.assertEqual(again.status_code, 409, again.content)
        self.assertEqual(ActionSuggestion.objects.get(pk=suggestion.pk).decision_reason, "Not relevant now")

    def test_the_model_refuses_a_blank_reason_on_its_own(self) -> None:
        from tradepilot_apps.common.exceptions import ValidationErrors

        suggestion = self.suggest()
        for reason in (None, "", "   "):
            with self.subTest(reason=reason), self.assertRaises(ValidationErrors):
                ActionSuggestion.dismiss(suggestion.pk, self.user, reason)
        self.assertEqual(ActionSuggestion.objects.get(pk=suggestion.pk).state, "SUGGESTED")

    def test_only_a_signed_in_active_person_can_decide_at_all(self) -> None:
        from tradepilot_apps.common.exceptions import ForbiddenError

        suggestion = self.suggest()
        self.other_sales.is_active = False
        self.other_sales.save()
        for actor in (None, self.other_sales):
            with self.subTest(actor=actor):
                with self.assertRaises(ForbiddenError):
                    ActionSuggestion.accept(suggestion.pk, actor)
                with self.assertRaises(ForbiddenError):
                    ActionSuggestion.dismiss(suggestion.pk, actor, "Why not")
        self.assertEqual((ActionSuggestion.objects.get(pk=suggestion.pk).state, Action.objects.count()), ("SUGGESTED", 0))

    def test_any_signed_in_person_can_dismiss(self) -> None:
        suggestion = self.suggest()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.dismiss(suggestion.pk).json()["data"]["decidedById"], self.other_sales.pk)

    def test_unknown_and_hidden_suggestions_are_a_404(self) -> None:
        suggestion = self.suggest()
        self.assertEqual(self.dismiss(999999).status_code, 404)
        Company.remove(self.company.pk)
        self.assertEqual(self.dismiss(suggestion.pk).status_code, 404)
        self.assertEqual(ActionSuggestion.objects.get(pk=suggestion.pk).state, "SUGGESTED")

    def test_the_reason_is_never_logged(self) -> None:
        suggestion = self.suggest()
        with self.assertLogs(SUGGESTION_LOGGER, level="INFO") as logs:
            self.dismiss(suggestion.pk, SECRET)
        text = " ".join(logs.output)
        self.assertIn("suggestion_id=", text)
        self.assertNotIn("Priya", text)
        for entry in ActivityLog.objects.filter(model="ActionSuggestion"):
            self.assertNotIn("Priya", str(entry.details))

    def test_the_other_decision_columns_cannot_be_sent(self) -> None:
        suggestion = self.suggest()
        response = self.put("notes-suggestion-dismiss", {"suggestion_id": suggestion.pk, "decision_reason": "No", "decided_by_id": self.manager.pk,
                                                         "state": "ACCEPTED", "title": "Changed", "verification_status": "VERIFIED"})
        self.assertEqual(response.status_code, 200, response.content)
        stored = ActionSuggestion.objects.get(pk=suggestion.pk)
        self.assertEqual((stored.state, stored.decided_by_id, stored.title, stored.verification_status), ("DISMISSED", self.user.pk, "Send the autumn catalogue", "INFERRED"))


class NothingAutomaticTests(SuggestionApiTestCase):
    def test_reading_and_running_a_source_never_accept_anything(self) -> None:
        drafts = [self.draft(dedupe_key=f"auto-{n}") for n in range(3)]
        for draft in drafts:
            SuggestionIntake.store(draft)
        self.get("notes-suggestion-get-all")
        self.assertEqual(set(ActionSuggestion.objects.values_list("state", flat=True)), {"SUGGESTED"})
        self.assertFalse(Action.objects.exists())

    def test_there_is_no_way_to_make_an_action_with_a_suggestion_origin_by_hand(self) -> None:
        suggestion = self.suggest()
        for payload in ({"origin": "ACCEPTED_SUGGESTION", "source_suggestion_id": suggestion.pk},):
            response = self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "CALL", "title": "x", **payload})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(Action.objects.get().origin, "MANUAL")
        self.assertEqual(ActionSuggestion.objects.get().state, "SUGGESTED")
