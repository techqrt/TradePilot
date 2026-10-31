from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_verified_claim
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.notes_actions.tests.base import NotesActionsTestCase


class ActionSuggestionTests(NotesActionsTestCase):
    def make(self, **fields) -> ActionSuggestion:
        return ActionSuggestion.objects.create(**{
            "company": self.company, "suggestion_type": "NEXT_ACTION", "title": "Call the buyer",
            "rationale": "They asked for pricing", "generated_by": "test-generator", "dedupe_key": f"key-{ActionSuggestion.objects.count()}",
            **fields})

    def test_a_new_suggestion_is_an_undecided_inference(self) -> None:
        row = self.make()
        self.assertEqual((row.verification_status, row.state, row.body, row.missing_information), ("INFERRED", "SUGGESTED", "", ""))
        for column in ("decided_by", "decided_at", "decision_reason", "override_reason", "priority_hint", "suggested_window"):
            self.assertIsNone(getattr(row, column), column)
        self.assertIsNotNone(row.generated_at)

    def test_it_cannot_be_verified_without_a_verified_claim(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.make(verification_status="VERIFIED")
        row = self.make()
        link(row, make_claim(self.company, self.status_field, "x"), make_verified_claim(self.company))
        row.verification_status = "VERIFIED"
        row.save()

    def test_a_suggestion_must_give_its_reason(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(rationale="")

    def test_a_gap_must_say_what_is_missing(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(suggestion_type="RESEARCH_GAP")
        self.make(suggestion_type="RESEARCH_GAP", missing_information="Who buys the products?")

    def test_the_same_idea_is_stored_once_per_company(self) -> None:
        self.make(dedupe_key="same")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(dedupe_key="same")
        self.make(dedupe_key="same", company=self.other_company)

    def test_a_decision_is_always_a_person_with_a_time(self) -> None:
        now = timezone.now()
        self.make(state="ACCEPTED", decided_by=self.sales, decided_at=now)
        self.make(state="DISMISSED", decided_by=self.sales, decided_at=now, decision_reason="Not relevant")
        for fields in ({"state": "ACCEPTED"}, {"state": "ACCEPTED", "decided_by": self.sales}, {"state": "ACCEPTED", "decided_at": now}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**fields)

    def test_a_dismissal_needs_a_reason(self) -> None:
        for reason in (None, ""):
            with self.subTest(reason=reason), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(state="DISMISSED", decided_by=self.sales, decided_at=timezone.now(), decision_reason=reason)

    def test_an_undecided_suggestion_has_no_decision(self) -> None:
        for fields in ({"decided_by": self.sales}, {"decided_at": timezone.now()}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**fields)

    def test_enums_are_restricted(self) -> None:
        for column, bad in (("suggestion_type", "PROPHECY"), ("state", "MAYBE"), ("priority_hint", "URGENT")):
            with self.subTest(column=column), self.assertRaises(ValidationError):
                ActionSuggestion(company=self.company, title="t", rationale="r", generated_by="g", dedupe_key="k",
                                 **{"suggestion_type": "NEXT_ACTION", column: bad}).full_clean()
