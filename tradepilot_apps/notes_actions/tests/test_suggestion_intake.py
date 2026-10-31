from dataclasses import replace
from unittest import mock

from tradepilot.config import configurations
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ValidationErrors
from tradepilot_apps.common.models import SourceType
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_source
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.notes_actions.services import suggestion_intake
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft, SuggestionSource


class FakeSource(SuggestionSource):
    def __init__(self, drafts: list[SuggestionDraft]) -> None:
        self.drafts = drafts

    @property
    def name(self) -> str:
        return "fake-source-v1"

    def suggest(self, company_id: int) -> list[SuggestionDraft]:
        return self.drafts


class IntakeTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other_company = Company.create("Other Co", cls.admin.pk)
        cls.contact = Contact.create(cls.company.pk, "Pat Example", cls.admin.pk)
        cls.other_contact = Contact.create(cls.other_company.pk, "Sam Example", cls.admin.pk)

    def confirm_identity(self, company: Company | None = None, confidence: int = 100) -> None:
        Company.record_identity((company or self.company).pk, confidence, resolved=True)

    def claims(self, count: int = 1, company: Company | None = None) -> tuple[int, ...]:
        types = (SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY, SourceType.NEWS_PRESS)[:count]
        return tuple(self.research(self.status_field, f"value {n}", source_type=t, company=company).pk for n, t in enumerate(types))

    def draft(self, **fields) -> SuggestionDraft:
        values = {"company_id": self.company.pk, "suggestion_type": "NEXT_ACTION", "title": "Send the autumn catalogue",
                  "rationale": "They asked for a catalogue last week", "dedupe_key": "next-action-1", "generated_by": "test-generator",
                  "evidence_claim_ids": self.claims(), **fields}
        return SuggestionDraft(**values)


class WhatIsStoredTests(IntakeTestCase):
    def test_a_recommendation_is_stored_as_an_inference_with_its_evidence(self) -> None:
        self.confirm_identity()
        claim_ids = self.claims(3)
        result = SuggestionIntake.store(self.draft(
            body="Mention the new throws", contact_id=self.contact.pk, confidence=72, priority_hint="HIGH", suggested_window="Tue-Thu 09:00-11:00 UTC",
            evidence_claim_ids=claim_ids))
        suggestion = result.suggestion
        self.assertEqual((result.created, result.held_back), (True, False))
        self.assertEqual((suggestion.suggestion_type, suggestion.verification_status, suggestion.state), ("NEXT_ACTION", "INFERRED", "SUGGESTED"))
        self.assertEqual((suggestion.title, suggestion.body, suggestion.confidence, suggestion.priority_hint), ("Send the autumn catalogue", "Mention the new throws", 72, "HIGH"))
        self.assertEqual((suggestion.contact_id, suggestion.generated_by, suggestion.override_reason), (self.contact.pk, "test-generator", None))
        self.assertEqual(sorted(suggestion.evidence_claims.values_list("pk", flat=True)), sorted(claim_ids))
        self.assertIsNone(suggestion.decided_by)

    def test_nothing_is_ever_stored_as_verified_or_accepted(self) -> None:
        self.confirm_identity()
        suggestion = SuggestionIntake.store(self.draft()).suggestion
        self.assertEqual((suggestion.verification_status, suggestion.state), ("INFERRED", "SUGGESTED"))
        self.assertFalse(Action.objects.exists())  # a suggestion is never turned into an action by the system

    def test_a_source_names_who_generated_a_draft_that_does_not(self) -> None:
        self.confirm_identity()
        stored = SuggestionIntake.run(FakeSource([self.draft(generated_by="")]), self.company.pk)
        self.assertEqual(stored[0].suggestion.generated_by, "fake-source-v1")

    def test_a_source_may_only_suggest_for_the_company_it_was_asked_about(self) -> None:
        self.confirm_identity(self.other_company)
        with self.assertRaises(BusinessRuleError):
            SuggestionIntake.run(FakeSource([self.draft(company_id=self.other_company.pk)]), self.company.pk)
        self.assertFalse(ActionSuggestion.objects.exists())

    def test_a_run_stores_every_draft(self) -> None:
        self.confirm_identity()
        stored = SuggestionIntake.run(FakeSource([self.draft(dedupe_key="a"), self.draft(dedupe_key="b", suggestion_type="TIMING")]), self.company.pk)
        self.assertEqual([s.created for s in stored], [True, True])
        self.assertEqual(ActionSuggestion.objects.count(), 2)


class IdentityGateTests(IntakeTestCase):
    def test_an_unconfirmed_identity_turns_a_recommendation_into_a_research_gap(self) -> None:
        self.assertIsNone(self.company.identity_confidence)
        result = SuggestionIntake.store(self.draft(body="Pitch the throws", title="Pitch the buyer"))
        suggestion = result.suggestion
        self.assertEqual((result.created, result.held_back), (True, True))
        self.assertEqual(suggestion.suggestion_type, "RESEARCH_GAP")
        self.assertEqual(suggestion.title, "Resolve identity first: Pitch the buyer")
        self.assertEqual(suggestion.body, "")  # the held-back recommendation is not kept as text
        self.assertIn("Resolve identity first", suggestion.missing_information)
        self.assertIn("not confirmed", suggestion.missing_information)
        self.assertEqual((suggestion.verification_status, suggestion.override_reason), ("INFERRED", None))

    def test_the_gate_is_at_the_threshold(self) -> None:
        self.assertEqual(configurations.identity_confidence_threshold, 95)
        for confidence, expected in ((0, "RESEARCH_GAP"), (94, "RESEARCH_GAP"), (95, "NEXT_ACTION"), (100, "NEXT_ACTION")):
            with self.subTest(confidence=confidence):
                company = Company.create(f"Gate {confidence}", self.admin.pk)
                self.confirm_identity(company, confidence)
                result = SuggestionIntake.store(self.draft(company_id=company.pk, evidence_claim_ids=self.claims(company=company)))
                self.assertEqual(result.suggestion.suggestion_type, expected)

    def test_the_threshold_comes_from_the_configuration(self) -> None:
        self.confirm_identity(confidence=85)
        self.assertEqual(SuggestionIntake.store(self.draft(dedupe_key="strict")).suggestion.suggestion_type, "RESEARCH_GAP")
        relaxed = replace(configurations, identity_confidence_threshold=80)
        with mock.patch.object(suggestion_intake, "configurations", relaxed):
            self.assertEqual(SuggestionIntake.store(self.draft(dedupe_key="relaxed")).suggestion.suggestion_type, "NEXT_ACTION")

    def test_the_message_says_how_far_the_identity_is_from_the_threshold(self) -> None:
        self.confirm_identity(confidence=60)
        text = SuggestionIntake.store(self.draft()).suggestion.missing_information
        self.assertIn("60", text)
        self.assertIn("95", text)

    def test_an_explicit_override_keeps_the_original_type_and_stores_the_reason(self) -> None:
        result = SuggestionIntake.store(self.draft(suggestion_type="CONTACT_TO_APPROACH", override_reason="  The buyer confirmed by phone who they are  "))
        suggestion = result.suggestion
        self.assertEqual((result.held_back, suggestion.suggestion_type), (False, "CONTACT_TO_APPROACH"))
        self.assertEqual(suggestion.override_reason, "The buyer confirmed by phone who they are")
        self.assertEqual(suggestion.title, "Send the autumn catalogue")

    def test_a_blank_override_does_not_open_the_gate(self) -> None:
        for reason in ("", "   ", None):
            with self.subTest(reason=reason):
                result = SuggestionIntake.store(self.draft(dedupe_key=f"blank-{reason}", override_reason=reason))
                self.assertEqual((result.held_back, result.suggestion.suggestion_type), (True, "RESEARCH_GAP"))

    def test_an_override_on_a_confirmed_identity_is_not_stored(self) -> None:
        self.confirm_identity()
        suggestion = SuggestionIntake.store(self.draft(override_reason="not needed")).suggestion
        self.assertIsNone(suggestion.override_reason)

    def test_a_research_gap_passes_the_gate_unchanged(self) -> None:
        result = SuggestionIntake.store(self.draft(suggestion_type="RESEARCH_GAP", title="Find the legal entity", missing_information="Who is the legal entity?",
                                                   evidence_claim_ids=()))
        suggestion = result.suggestion
        self.assertEqual((result.held_back, suggestion.suggestion_type, suggestion.title, suggestion.missing_information),
                         (False, "RESEARCH_GAP", "Find the legal entity", "Who is the legal entity?"))


class EvidenceRuleTests(IntakeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.confirm_identity()

    def test_a_recommendation_that_cites_no_evidence_is_a_research_gap(self) -> None:
        result = SuggestionIntake.store(self.draft(evidence_claim_ids=(), body="Call them"))
        suggestion = result.suggestion
        self.assertEqual((result.held_back, suggestion.suggestion_type, suggestion.body), (True, "RESEARCH_GAP", ""))
        self.assertEqual(suggestion.title, "Needs evidence: Send the autumn catalogue")
        self.assertIn("No evidence", suggestion.missing_information)

    def test_both_reasons_are_stated_when_both_apply(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=None, identity_resolved_at=None)
        suggestion = SuggestionIntake.store(self.draft(evidence_claim_ids=())).suggestion
        self.assertIn("Resolve identity first", suggestion.missing_information)
        self.assertIn("No evidence", suggestion.missing_information)
        self.assertTrue(suggestion.title.startswith("Resolve identity first"))

    def test_an_identity_override_does_not_excuse_missing_evidence(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=50)
        suggestion = SuggestionIntake.store(self.draft(evidence_claim_ids=(), override_reason="I know them")).suggestion
        self.assertEqual(suggestion.suggestion_type, "RESEARCH_GAP")
        self.assertEqual(suggestion.override_reason, "I know them")
        self.assertNotIn("Resolve identity", suggestion.missing_information)

    def test_only_claims_of_the_company_that_are_available_can_be_cited(self) -> None:
        elsewhere = self.research(self.status_field, "Elsewhere", company=self.other_company)
        hidden = self.research(self.model_field, "Secret", source=self.restricted_source())
        for claim_id in (elsewhere.pk, hidden.pk, 999999):
            with self.subTest(claim_id=claim_id), self.assertRaises(ValidationErrors):
                SuggestionIntake.store(self.draft(evidence_claim_ids=(claim_id,), dedupe_key=f"bad-{claim_id}"))
        self.assertFalse(ActionSuggestion.objects.exists())

    def test_the_category_count_is_the_number_of_distinct_source_types(self) -> None:
        suggestion = SuggestionIntake.store(self.draft(evidence_claim_ids=self.claims(3))).suggestion
        row = ActionSuggestion.get(suggestion.pk, ["evidence_claim_count", "source_category_count"])
        self.assertEqual(row, {"evidence_claim_count": 3, "source_category_count": 3})
        twice = [self.research(self.model_field, "again", source=make_source(SourceType.NEWS_PRESS)).pk for _ in range(2)]
        same_type = SuggestionIntake.store(self.draft(dedupe_key="same-type", evidence_claim_ids=tuple(twice))).suggestion
        self.assertEqual(ActionSuggestion.get(same_type.pk, ["evidence_claim_count", "source_category_count"]),
                         {"evidence_claim_count": 2, "source_category_count": 1})


class DedupeTests(IntakeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.confirm_identity()

    def test_the_same_key_is_stored_once_and_the_first_version_stays(self) -> None:
        first = SuggestionIntake.store(self.draft())
        again = SuggestionIntake.store(self.draft(title="A different title", rationale="Different reasoning", confidence=10))
        self.assertEqual((first.created, again.created), (True, False))
        self.assertEqual(again.suggestion.pk, first.suggestion.pk)
        self.assertEqual(ActionSuggestion.objects.count(), 1)
        stored = ActionSuggestion.objects.get()
        self.assertEqual((stored.title, stored.confidence), ("Send the autumn catalogue", None))

    def test_running_a_source_twice_does_not_duplicate(self) -> None:
        source = FakeSource([self.draft(dedupe_key="a"), self.draft(dedupe_key="b")])
        SuggestionIntake.run(source, self.company.pk)
        second = SuggestionIntake.run(source, self.company.pk)
        self.assertEqual([s.created for s in second], [False, False])
        self.assertEqual(ActionSuggestion.objects.count(), 2)

    def test_a_decided_suggestion_is_not_brought_back(self) -> None:
        stored = SuggestionIntake.store(self.draft()).suggestion
        ActionSuggestion.dismiss(stored.pk, self.manager, "Not relevant")
        again = SuggestionIntake.store(self.draft())
        self.assertEqual((again.created, again.suggestion.state), (False, "DISMISSED"))
        self.assertEqual(ActionSuggestion.objects.count(), 1)

    def test_the_same_key_for_another_company_is_a_different_suggestion(self) -> None:
        self.confirm_identity(self.other_company)
        SuggestionIntake.store(self.draft())
        other = SuggestionIntake.store(self.draft(company_id=self.other_company.pk, evidence_claim_ids=self.claims(company=self.other_company)))
        self.assertTrue(other.created)
        self.assertEqual(ActionSuggestion.objects.count(), 2)

    def test_a_held_back_suggestion_is_deduplicated_too(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(identity_confidence=None, identity_resolved_at=None)
        first = SuggestionIntake.store(self.draft())
        self.confirm_identity()
        again = SuggestionIntake.store(self.draft())  # identity is confirmed now, but the key is already used
        self.assertEqual((first.suggestion.pk, again.created), (again.suggestion.pk, False))


class WhatIsRefusedTests(IntakeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.confirm_identity()

    def test_a_malformed_draft_is_a_validation_error_and_nothing_is_stored(self) -> None:
        cases = [{"suggestion_type": "ADVICE"}, {"title": "  "}, {"rationale": ""}, {"dedupe_key": " "}, {"generated_by": ""},
                 {"confidence": 101}, {"confidence": -1}, {"priority_hint": "URGENT"},
                 {"suggestion_type": "RESEARCH_GAP", "missing_information": ""}]
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(ValidationErrors):
                SuggestionIntake.store(self.draft(**fields))
        self.assertFalse(ActionSuggestion.objects.exists())

    def test_a_contact_of_another_company_cannot_be_attached(self) -> None:
        with self.assertRaises(BusinessRuleError):
            SuggestionIntake.store(self.draft(contact_id=self.other_contact.pk))
        with self.assertRaises(ValidationErrors):
            SuggestionIntake.store(self.draft(contact_id=999999))
        Contact.remove(self.contact.pk)
        with self.assertRaises(ValidationErrors):
            SuggestionIntake.store(self.draft(contact_id=self.contact.pk))
        self.assertFalse(ActionSuggestion.objects.exists())

    def test_a_missing_or_deactivated_company_is_not_found(self) -> None:
        Company.remove(self.other_company.pk)
        for company_id in (999999, self.other_company.pk):
            with self.subTest(company_id=company_id), self.assertRaises(NotFoundError):
                SuggestionIntake.store(self.draft(company_id=company_id))

    def test_a_failed_store_leaves_no_half_written_suggestion(self) -> None:
        with mock.patch("django.db.models.query.QuerySet.bulk_create", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            SuggestionIntake.store(self.draft())
        self.assertFalse(ActionSuggestion.objects.exists())


class IntakeWritesOnlySuggestionsTests(IntakeTestCase):
    """Nothing in this module may create or change an action, a note, a claim, a profile field, a conflict or a company."""

    def test_storing_suggestions_changes_nothing_else(self) -> None:
        self.confirm_identity()
        note = Note.create(self.company.pk, "Internal note", self.user.pk)
        action = Action.create(self.company.pk, "Existing", "CALL", self.user.pk)
        claim_ids = self.claims(3)
        company_before = Company.objects.filter(pk=self.company.pk).values().get()
        counts = lambda: (Action.objects.count(), Note.objects.count(), EvidenceClaim.objects.count(), ProfileField.objects.count(), ConflictSet.objects.count())  # noqa: E731
        guard = AssertionError("suggestion intake must not write this table")
        drafts = [self.draft(evidence_claim_ids=claim_ids), self.draft(dedupe_key="held", suggestion_type="TIMING", evidence_claim_ids=())]
        before = counts()  # the claims the drafts cite exist now; from here on nothing but suggestions may change
        claims_before = list(EvidenceClaim.objects.values_list("pk", "updated_at", "verification_status"))
        with mock.patch.object(Action, "save", side_effect=guard), mock.patch.object(Note, "save", side_effect=guard), \
                mock.patch.object(EvidenceClaim, "save", side_effect=guard), mock.patch.object(ProfileField, "save", side_effect=guard):
            SuggestionIntake.run(FakeSource(drafts), self.company.pk)
        self.assertEqual(counts(), before)
        self.assertEqual(list(EvidenceClaim.objects.values_list("pk", "updated_at", "verification_status")), claims_before)
        self.assertEqual(Company.objects.filter(pk=self.company.pk).values().get(), company_before)
        self.assertEqual((Note.objects.get().content, Action.objects.get().title), ("Internal note", "Existing"))
        self.assertTrue(note.pk and action.pk)

    def test_the_intake_code_does_not_import_the_models_it_must_not_write(self) -> None:
        from pathlib import Path

        source = Path(suggestion_intake.__file__).read_text()
        for forbidden in ("import Action\n", "Action,", "import Note", "Note,", "ProfileService", "EvidenceIntake", "ProfileField"):
            self.assertNotIn(forbidden, source)
