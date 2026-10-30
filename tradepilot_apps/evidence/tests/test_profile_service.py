from tradepilot_apps.common.models import SourceType
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import NOW
from tradepilot_apps.evidence.tests.test_evidence_intake import IntakeTestCase


class HumanWritesTests(IntakeTestCase):
    def test_a_person_s_write_becomes_a_user_provided_claim_by_that_person(self) -> None:
        row = ProfileService.set_value(self.company, self.status_field, "Active", actor=self.sales)
        [claim] = EvidenceClaim.objects.all()
        self.assertEqual((claim.source_type, claim.verification_status, claim.entered_by, claim.value),
                         (SourceType.USER_ENTRY, "USER_PROVIDED", self.sales, "Active"))
        self.assertEqual((row.value, row.verification_status, row.updated_by), ("Active", "USER_PROVIDED", self.sales))
        self.assertFalse(claim.is_ai_generated)

    def test_a_user_provided_value_is_never_promoted_by_itself(self) -> None:
        ProfileService.set_value(self.company, self.model_field, "Retailer", actor=self.sales)
        self.assertEqual(self.profile(self.model_field).verification_status, "USER_PROVIDED")

    def test_a_system_write_must_say_where_the_value_came_from(self) -> None:
        source = self.add(self.status_field, "seed").source
        row = ProfileService.set_value(self.company, self.size, "LARGE", source_type=SourceType.OFFICIAL_COMPANY, source=source)
        self.assertEqual((row.value, row.updated_by), ("LARGE", None))

    def test_a_person_cannot_pass_their_own_source_type(self) -> None:
        # whatever the caller passes, a person's write is recorded as a USER_ENTRY by that person
        ProfileService.set_value(self.company, self.status_field, "Active", actor=self.sales, source_type=SourceType.OFFICIAL_COMPANY)
        self.assertEqual(EvidenceClaim.objects.get().source_type, SourceType.USER_ENTRY)


class VerifiedNeedsBreadthTests(IntakeTestCase):
    """The business-model rule: VERIFIED needs three independent source categories where the field asks for it."""

    def verified(self, value: str, source_type: str):
        return self.add(self.model_field, value, source_type, verified=True, confidence=90)

    def test_one_verified_source_is_not_enough_for_a_field_that_needs_three(self) -> None:
        self.verified("Importer", SourceType.OFFICIAL_COMPANY)
        row = self.profile(self.model_field)
        self.assertEqual((row.value, row.verification_status), ("Importer", "UNVERIFIED"))
        self.assertEqual(row.confidence, 90)

    def test_two_sources_of_the_same_category_count_once(self) -> None:
        self.verified("Importer", SourceType.OFFICIAL_COMPANY)
        self.verified("Importer", SourceType.OFFICIAL_COMPANY)
        self.verified("Importer", SourceType.NEWS_PRESS)
        self.assertEqual(self.profile(self.model_field).verification_status, "UNVERIFIED")

    def test_three_independent_categories_reach_verified(self) -> None:
        for source_type in (SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY, SourceType.NEWS_PRESS):
            self.verified("Importer", source_type)
        row = self.profile(self.model_field)
        self.assertEqual((row.value, row.verification_status, row.last_verified_at), ("Importer", "VERIFIED", NOW))
        self.assertEqual(row.selected_claims.count(), 3)

    def test_a_persons_statement_and_the_internal_crm_are_not_independent_sources(self) -> None:
        self.verified("Importer", SourceType.OFFICIAL_COMPANY)
        self.verified("Importer", SourceType.GOVERNMENT_REGISTRY)
        ProfileService.set_value(self.company, self.model_field, "Importer", actor=self.sales)
        crm_claim = self.add(self.model_field, "Importer", SourceType.INTERNAL_CRM, verified=True)
        self.assertEqual(crm_claim.source_type, SourceType.INTERNAL_CRM)
        self.assertNotEqual(self.profile(self.model_field).verification_status, "VERIFIED")

    def test_a_field_asking_for_one_category_is_verified_by_one(self) -> None:
        self.add(self.status_field, "Active", verified=True, confidence=80)
        row = self.profile(self.status_field)
        self.assertEqual((row.verification_status, row.confidence, row.last_verified_at), ("VERIFIED", 80, NOW))

    def test_too_few_categories_fall_back_to_the_best_honest_status(self) -> None:
        self.verified("Importer", SourceType.OFFICIAL_COMPANY)
        ProfileService.set_value(self.company, self.model_field, "Importer", actor=self.sales)
        self.assertEqual(self.profile(self.model_field).verification_status, "USER_PROVIDED")

    def test_a_listing_alone_never_concludes_what_a_company_is(self) -> None:
        self.add(self.model_field, "Importer", SourceType.RETAILER_WEBSITE, verified=True, evidence_scope="ONLINE_LISTING")
        self.assertNotEqual(self.profile(self.model_field).verification_status, "VERIFIED")


class StatusChoiceTests(IntakeTestCase):
    def test_the_strongest_claim_speaks_for_the_value(self) -> None:
        self.add(self.status_field, "Active", confidence=90)
        self.add(self.status_field, "active", SourceType.NEWS_PRESS, confidence=30, verification_status="INFERRED")
        row = self.profile(self.status_field)
        self.assertEqual((row.verification_status, row.confidence), ("INFERRED", 30))

    def test_the_higher_confidence_wins_between_equal_statuses(self) -> None:
        self.add(self.status_field, "Active", confidence=40)
        self.add(self.status_field, "Active", SourceType.NEWS_PRESS, confidence=85)
        self.assertEqual(self.profile(self.status_field).confidence, 85)

    def test_verified_beats_everything_for_a_field_that_needs_one_category(self) -> None:
        ProfileService.set_value(self.company, self.status_field, "Active", actor=self.sales)
        self.add(self.status_field, "Active", SourceType.GOVERNMENT_REGISTRY, verified=True)
        self.assertEqual(self.profile(self.status_field).verification_status, "VERIFIED")


class RebuildTests(IntakeTestCase):
    def snapshot(self) -> dict:
        return {
            row.field_definition.field_key: (row.value, row.verification_status, row.confidence, row.last_verified_at,
                                             row.conflict_set_id, sorted(row.selected_claims.values_list("pk", flat=True)))
            for row in ProfileField.objects.filter(company=self.company).select_related("field_definition")
        }

    def build_a_busy_profile(self) -> None:
        self.add(self.status_field, "Retailer")
        self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS)       # an open conflict
        self.add(self.marketplaces, ["Amazon", "eBay"])
        ProfileService.set_value(self.company, self.stage, "Qualified", actor=self.sales)
        for source_type in (SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY, SourceType.NEWS_PRESS):
            self.add(self.model_field, "Importer", source_type, verified=True, confidence=90)

    def test_the_profile_is_always_rebuildable_from_claims(self) -> None:
        self.build_a_busy_profile()
        before = self.snapshot()
        self.assertEqual(len(before), 4)
        ProfileField.objects.filter(company=self.company).delete()
        self.assertEqual(ProfileService.rebuild(self.company), 4)
        self.assertEqual(self.snapshot(), before)

    def test_rebuilding_twice_changes_nothing(self) -> None:
        self.build_a_busy_profile()
        ProfileService.rebuild(self.company)
        first = self.snapshot()
        ProfileService.rebuild(self.company)
        self.assertEqual(self.snapshot(), first)

    def test_a_row_with_no_claims_behind_it_is_removed(self) -> None:
        ProfileField.objects.create(company=self.company, field_definition=self.status_field, value="stray")
        self.assertIsNone(ProfileService.refresh(self.company, self.status_field))
        self.assertIsNone(self.profile(self.status_field))

    def test_an_unresearched_field_has_no_row(self) -> None:
        self.add(self.status_field, "Active")
        self.assertIsNone(self.profile(self.model_field))
        self.assertEqual(ProfileField.objects.filter(company=self.company).count(), 1)

    def test_a_conflict_set_is_not_needed_to_rebuild_an_agreeing_field(self) -> None:
        self.add(self.status_field, "Active")
        self.add(self.status_field, "Active", SourceType.NEWS_PRESS)
        ProfileField.objects.all().delete()
        ProfileService.rebuild(self.company)
        self.assertEqual(ConflictSet.objects.count(), 0)
        self.assertEqual(self.profile(self.status_field).value, "Active")
