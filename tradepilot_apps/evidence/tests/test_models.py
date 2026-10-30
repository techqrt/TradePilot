import time

from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import ComplianceStatus, SourceType, VerificationStatus
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField, Source
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import NOW, make_claim, make_source


class SourceTests(EvidenceTestCase):
    def test_a_new_source_has_to_be_reviewed(self) -> None:
        source = make_source(url="  ", publisher="")
        self.assertEqual(source.compliance_status, ComplianceStatus.REVIEW_REQUIRED)
        self.assertIsNone(source.url)
        self.assertIsNone(source.publisher)
        self.assertIsNotNone(source.retrieved_at)
        self.assertIsNotNone(source.created_at)
        self.assertIn("OFFICIAL_COMPANY", str(source))

    def test_one_source_backs_many_claims(self) -> None:
        source = make_source()
        make_claim(self.company, self.status_field, "a", source=source)
        make_claim(self.company, self.model_field, "b", source=source)
        self.assertEqual(source.claims.count(), 2)


class ClaimConstraintTests(EvidenceTestCase):
    def create(self, **fields) -> EvidenceClaim:
        values = {"company": self.company, "field_definition": self.status_field, "value": "x",
                  "source_type": SourceType.OFFICIAL_COMPANY, "verification_status": "UNVERIFIED", **fields}
        return EvidenceClaim.objects.create(**values)

    def refused(self, **fields) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create(**fields)

    def test_verified_needs_evidence_a_date_and_a_source(self) -> None:
        source = make_source()
        proof = {"verification_status": "VERIFIED", "source": source, "supporting_evidence": "quote", "last_verified_at": NOW}
        self.create(**proof)
        for missing in ("source", "supporting_evidence", "last_verified_at"):
            with self.subTest(missing=missing):
                self.refused(**{**proof, missing: None if missing != "supporting_evidence" else ""})

    def test_verified_without_a_source_is_allowed_only_for_the_internal_crm(self) -> None:
        proof = {"verification_status": "VERIFIED", "supporting_evidence": "CRM record 12", "last_verified_at": NOW}
        self.create(source_type=SourceType.INTERNAL_CRM, **proof)
        self.refused(source_type=SourceType.OFFICIAL_COMPANY, **proof)
        self.refused(source_type=SourceType.USER_ENTRY, entered_by=self.sales, **proof)

    def test_a_claim_without_a_source_can_only_be_inferred_or_unverified(self) -> None:
        for status in ("INFERRED", "UNVERIFIED"):
            self.create(source_type=SourceType.NEWS_PRESS, verification_status=status)
        for status in ("VERIFIED", "USER_PROVIDED"):
            self.refused(source_type=SourceType.NEWS_PRESS, verification_status=status)

    def test_a_person_s_own_statement_and_the_crm_need_no_source(self) -> None:
        self.create(source_type=SourceType.USER_ENTRY, entered_by=self.sales, verification_status="USER_PROVIDED")
        self.create(source_type=SourceType.INTERNAL_CRM, verification_status="USER_PROVIDED")

    def test_a_user_entry_must_say_who_entered_it(self) -> None:
        self.refused(source_type=SourceType.USER_ENTRY, verification_status="USER_PROVIDED")

    def test_an_ai_claim_must_name_what_extracted_it(self) -> None:
        self.refused(is_ai_generated=True, extracted_by="")
        self.create(is_ai_generated=True, extracted_by="model-name", source=make_source(), verification_status="UNVERIFIED")

    def test_an_ai_claim_cannot_be_verified_without_a_real_source(self) -> None:
        self.refused(is_ai_generated=True, extracted_by="model-name", verification_status="VERIFIED",
                     supporting_evidence="quote", last_verified_at=NOW)

    def test_a_claim_is_never_conflicting(self) -> None:
        self.refused(verification_status="CONFLICTING", source=make_source())

    def test_confidence_is_at_most_100(self) -> None:
        self.create(confidence=100)
        self.refused(confidence=101)

    def test_the_source_type_must_match_the_source(self) -> None:
        source = make_source(SourceType.GOVERNMENT_REGISTRY)
        with self.assertRaises(BusinessRuleError):
            self.create(source_type=SourceType.OFFICIAL_COMPANY, source=source)
        self.create(source_type=SourceType.GOVERNMENT_REGISTRY, source=source)

    def test_a_typed_in_claim_starts_user_provided(self) -> None:
        claim = self.create(source_type=SourceType.USER_ENTRY, entered_by=self.sales)
        self.assertEqual(claim.verification_status, VerificationStatus.USER_PROVIDED)

    def test_timestamps_are_set(self) -> None:
        claim = self.create()
        self.assertIsNotNone(claim.created_at)
        self.assertIsNotNone(claim.updated_at)


class AppendOnlyTests(EvidenceTestCase):
    def setUp(self) -> None:
        self.claim = make_claim(self.company, self.status_field, "Active", confidence=50)
        self.newer = make_claim(self.company, self.status_field, "Closed")

    def test_the_content_of_a_claim_cannot_be_changed(self) -> None:
        for column, value in (("value", "Other"), ("confidence", 99), ("verification_status", "INFERRED"),
                              ("supporting_evidence", "edited"), ("source_type", SourceType.NEWS_PRESS),
                              ("is_ai_generated", True), ("evidence_scope", "PHYSICAL_STORE"), ("extracted_by", "x")):
            with self.subTest(column=column):
                setattr(self.claim, column, value)
                with self.assertRaises(BusinessRuleError):
                    self.claim.save()
                self.claim.refresh_from_db()

    def test_the_company_and_field_of_a_claim_cannot_be_moved(self) -> None:
        self.claim.field_definition = self.model_field
        with self.assertRaises(BusinessRuleError):
            self.claim.save()

    def test_a_claim_is_never_deleted(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.claim.delete()
        self.assertTrue(EvidenceClaim.objects.filter(pk=self.claim.pk).exists())

    def test_a_later_claim_can_supersede_it_once(self) -> None:
        before = self.claim.updated_at
        time.sleep(0.01)
        self.claim.superseded_by = self.newer
        self.claim.save()
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.superseded_by, self.newer)
        self.assertGreater(self.claim.updated_at, before)
        third = make_claim(self.company, self.status_field, "Third")
        self.claim.superseded_by = third
        with self.assertRaises(BusinessRuleError):
            self.claim.save()

    def test_a_claim_cannot_supersede_itself(self) -> None:
        self.claim.superseded_by = self.claim
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.claim.save()

    def test_a_claim_can_join_a_conflict_and_move_to_a_newer_one_but_not_leave(self) -> None:
        first = ConflictSet.objects.create(company=self.company, field_definition=self.status_field)
        self.claim.conflict_set = first
        self.claim.save()
        first_status_change = ConflictSet.objects.filter(pk=first.pk)
        first_status_change.update(status="ACCEPTED_AS_UNRESOLVED", resolved_by=self.admin, resolved_at=NOW, resolution_note="ok")
        second = ConflictSet.objects.create(company=self.company, field_definition=self.status_field)
        self.claim.conflict_set = second
        self.claim.save()
        self.claim.conflict_set = None
        with self.assertRaises(BusinessRuleError):
            self.claim.save()


class ConflictSetConstraintTests(EvidenceTestCase):
    def conflict(self, **fields) -> ConflictSet:
        return ConflictSet.objects.create(**{"company": self.company, "field_definition": self.status_field, **fields})

    def test_only_one_open_conflict_per_company_and_field(self) -> None:
        self.conflict()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.conflict()
        self.conflict(field_definition=self.model_field)  # another field is fine

    def test_decided_conflicts_do_not_block_a_new_open_one(self) -> None:
        claim = make_claim(self.company, self.status_field)
        self.conflict(status="ACCEPTED_AS_UNRESOLVED", resolved_by=self.admin, resolved_at=NOW, resolution_note="accepted")
        self.conflict(status="RESOLVED", selected_claim=claim, resolved_by=self.admin, resolved_at=NOW, resolution_note="chosen")
        self.conflict()

    def test_an_open_conflict_has_no_decision_yet(self) -> None:
        claim = make_claim(self.company, self.status_field)
        for extra in ({"selected_claim": claim}, {"resolved_by": self.admin}, {"resolved_at": NOW}):
            with self.subTest(extra=list(extra)), self.assertRaises(IntegrityError), transaction.atomic():
                self.conflict(**extra)

    def test_a_resolution_needs_a_person_a_time_a_chosen_claim_and_a_note(self) -> None:
        claim = make_claim(self.company, self.status_field)
        decided = {"status": "RESOLVED", "selected_claim": claim, "resolved_by": self.admin, "resolved_at": NOW, "resolution_note": "n"}
        ConflictSet.objects.create(company=self.company, field_definition=self.model_field, **decided)
        for column, bad in (("selected_claim", None), ("resolved_by", None), ("resolved_at", None), ("resolution_note", "")):
            with self.subTest(missing=column), self.assertRaises(IntegrityError), transaction.atomic():
                self.conflict(**{**decided, column: bad})

    def test_accepting_a_conflict_as_unresolved_needs_a_person_and_a_note(self) -> None:
        decided = {"status": "ACCEPTED_AS_UNRESOLVED", "resolved_by": self.admin, "resolved_at": NOW, "resolution_note": "n"}
        self.conflict(**decided)
        for column, bad in (("resolved_by", None), ("resolved_at", None), ("resolution_note", "")):
            with self.subTest(missing=column), self.assertRaises(IntegrityError), transaction.atomic():
                ConflictSet.objects.create(company=self.company, field_definition=self.model_field, **{**decided, column: bad})


class ProfileFieldTests(EvidenceTestCase):
    def test_one_row_per_company_and_field(self) -> None:
        ProfileField.objects.create(company=self.company, field_definition=self.status_field, value="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfileField.objects.create(company=self.company, field_definition=self.status_field, value="y")

    def test_defaults_are_unknowns(self) -> None:
        row = ProfileField.objects.create(company=self.company, field_definition=self.status_field)
        self.assertIsNone(row.value)
        self.assertIsNone(row.confidence)
        self.assertEqual(row.verification_status, VerificationStatus.UNVERIFIED)
        self.assertIsNotNone(row.created_at)
        self.assertIsNotNone(row.updated_at)

    def test_confidence_is_at_most_100(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfileField.objects.create(company=self.company, field_definition=self.status_field, confidence=101)
