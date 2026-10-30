from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import SourceType
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.test_evidence_intake import IntakeTestCase


class NewVersionOfAFieldTests(IntakeTestCase):
    """L3: claims stay pinned to the version they were written under; the live profile follows the new version."""

    def setUp(self) -> None:
        self.v1 = FieldDefinition.approve(self.model_field.pk, self.admin)
        self.claim_v1 = self.add(self.v1, "Importer", verified=True, confidence=90)
        self.v2 = FieldDefinition.new_draft_version("company.business_model", {"min_source_categories": 1})

    def test_the_profile_keeps_following_the_approved_version_until_the_new_one_is_approved(self) -> None:
        self.assertEqual(self.profile(self.model_field).field_definition, self.v1)
        self.assertEqual(FieldDefinition.get_live("company.business_model"), self.v1)

    def test_approving_the_new_version_moves_the_profile_and_leaves_claims_where_they_were(self) -> None:
        FieldDefinition.approve(self.v2.pk, self.admin)
        row = self.profile(self.model_field)
        self.assertEqual(row.field_definition, self.v2)
        self.claim_v1.refresh_from_db()
        self.assertEqual(self.claim_v1.field_definition, self.v1)
        self.assertEqual(row.selected_claims.get(), self.claim_v1)

    def test_a_new_threshold_applies_to_the_old_claims_after_a_rebuild(self) -> None:
        self.assertEqual(self.profile(self.model_field).verification_status, "UNVERIFIED")  # v1 needs three categories
        FieldDefinition.approve(self.v2.pk, self.admin)
        ProfileService.refresh(self.company, self.v2)
        self.assertEqual(self.profile(self.model_field).verification_status, "VERIFIED")  # v2 needs one

    def test_new_claims_are_written_against_the_new_version_and_join_the_old_ones(self) -> None:
        FieldDefinition.approve(self.v2.pk, self.admin)
        new = self.add(FieldDefinition.get_live("company.business_model"), "importer", SourceType.NEWS_PRESS)
        self.assertEqual(new.field_definition, self.v2)
        self.assertEqual(self.profile(self.model_field).selected_claims.count(), 2)
        self.assertEqual(ConflictSet.objects.count(), 0)

    def test_the_old_version_can_no_longer_be_written(self) -> None:
        FieldDefinition.approve(self.v2.pk, self.admin)
        self.v1.refresh_from_db()
        with self.assertRaises(BusinessRuleError):
            self.add(self.v1, "Importer")

    def test_an_open_conflict_follows_the_field_to_the_new_version(self) -> None:
        self.add(self.v1, "Retailer", SourceType.NEWS_PRESS)
        [conflict] = ConflictSet.objects.filter(status="OPEN")
        FieldDefinition.approve(self.v2.pk, self.admin)
        conflict.refresh_from_db()
        self.assertEqual(conflict.field_definition, self.v2)
        self.add(FieldDefinition.get_live("company.business_model"), "Distributor", SourceType.B2B_DIRECTORY)
        self.assertEqual(ConflictSet.objects.filter(status="OPEN").count(), 1)  # joined, not duplicated

    def test_history_is_not_lost(self) -> None:
        FieldDefinition.approve(self.v2.pk, self.admin)
        self.assertEqual(EvidenceClaim.objects.filter(field_definition=self.v1).count(), 1)
        self.assertEqual(FieldDefinition.objects.filter(field_key="company.business_model").count(), 2)
