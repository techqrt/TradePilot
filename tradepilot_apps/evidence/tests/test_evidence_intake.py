from django.db import IntegrityError, transaction

from tradepilot_apps.accounts.models import User
from tradepilot_apps.companies.models import Company
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.profile_service import ProfileService, live_claims
from tradepilot_apps.evidence.tests.base import PASSWORD, EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import NOW, make_definition, make_source


class IntakeTestCase(EvidenceTestCase):
    def add(self, definition, value, source_type=SourceType.OFFICIAL_COMPANY, *, source=None, verified=False, **fields) -> EvidenceClaim:
        if source is None and source_type not in (SourceType.USER_ENTRY, SourceType.INTERNAL_CRM):
            source = make_source(source_type)
        if verified:
            fields.update(verification_status="VERIFIED", supporting_evidence="quote", last_verified_at=NOW)
        company = fields.pop("company", self.company)
        return EvidenceIntake.add_claim(company=company, definition=definition, value=value, source_type=source_type, source=source, **fields)

    def profile(self, definition) -> ProfileField | None:
        return ProfileField.objects.filter(company=self.company, field_definition__field_key=definition.field_key).first()

    def open_conflicts(self, definition=None) -> list[ConflictSet]:
        definition = definition or self.status_field
        return list(ConflictSet.objects.filter(company=self.company, field_definition=definition, status=ConflictStatus.OPEN))


class AddClaimTests(IntakeTestCase):
    def test_a_claim_builds_the_profile_row_from_it(self) -> None:
        claim = self.add(self.status_field, "Active", confidence=70)
        row = self.profile(self.status_field)
        self.assertEqual((row.value, row.verification_status, row.confidence), ("Active", "UNVERIFIED", 70))
        self.assertEqual(list(row.selected_claims.all()), [claim])
        self.assertEqual(claim.company, self.company)

    def test_values_are_checked_against_the_data_type_and_nothing_is_stored_on_failure(self) -> None:
        with self.assertRaises(ValidationErrors):
            self.add(self.size, "HUGE")
        with self.assertRaises(ValidationErrors):
            self.add(self.status_field, "   ")
        self.assertEqual(EvidenceClaim.objects.count(), 0)
        self.assertIsNone(self.profile(self.status_field))

    def test_a_clean_value_is_stored(self) -> None:
        self.add(self.status_field, "  Active  ")
        self.add(self.size, "LARGE")
        self.assertEqual(self.profile(self.status_field).value, "Active")
        self.assertEqual(self.profile(self.size).value, "LARGE")

    def test_none_is_not_a_value(self) -> None:
        with self.assertRaises(ValidationErrors):
            self.add(self.status_field, None)

    def test_an_ai_claim_is_flagged_and_defaults_to_unverified(self) -> None:
        claim = self.add(self.status_field, "Active", is_ai_generated=True, extracted_by="model-name")
        self.assertTrue(claim.is_ai_generated)
        self.assertEqual(claim.extracted_by, "model-name")
        self.assertEqual(claim.verification_status, VerificationStatus.UNVERIFIED)

    def test_an_ai_claim_without_a_name_is_refused_by_the_database(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add(self.status_field, "Active", is_ai_generated=True)

    def test_a_claim_is_never_created_as_conflicting(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.add(self.status_field, "Active", verification_status="CONFLICTING")

    def test_a_claim_cannot_be_added_to_an_inactive_company(self) -> None:
        gone = Company.create("Gone Co", self.admin.pk)
        Company.remove(gone.pk)
        gone.refresh_from_db()
        with self.assertRaises(BusinessRuleError):
            self.add(self.status_field, "Active", company=gone)

    def test_provenance_links_are_kept(self) -> None:
        source = make_source(SourceType.NEWS_PRESS)
        claim = self.add(self.status_field, "Active", SourceType.NEWS_PRESS, source=source, evidence_scope="ONLINE_LISTING",
                         supporting_evidence="Article says so.")
        self.assertEqual((claim.source, claim.evidence_scope, claim.supporting_evidence), (source, "ONLINE_LISTING", "Article says so."))


class OwnershipTests(IntakeTestCase):
    def test_a_sales_owned_field_rejects_the_system(self) -> None:
        with self.assertRaises(ForbiddenError):
            self.add(self.stage, "Qualified")
        self.assertEqual(EvidenceClaim.objects.count(), 0)

    def test_a_sales_owned_field_rejects_ai_output_too(self) -> None:
        with self.assertRaises(ForbiddenError):
            self.add(self.stage, "Qualified", is_ai_generated=True, extracted_by="model-name")

    def test_a_person_can_write_a_sales_owned_field(self) -> None:
        ProfileService.set_value(self.company, self.stage, "Qualified", actor=self.sales)
        self.assertEqual(self.profile(self.stage).value, "Qualified")

    def test_derived_fields_reject_every_writer(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.add(self.last_contact, "2026-01-01")
        with self.assertRaises(BusinessRuleError):
            ProfileService.set_value(self.company, self.last_contact, "2026-01-01", actor=self.admin)
        with self.assertRaises(BusinessRuleError):
            ProfileService.set_value(self.company, self.last_contact, "2026-01-01", source_type=SourceType.INTERNAL_CRM)

    def test_system_identifier_fields_are_not_profile_values(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.add(self.client_id, "C-1")
        with self.assertRaises(BusinessRuleError):
            ProfileService.set_value(self.company, self.client_id, "C-1", actor=self.admin)

    def test_sales_owner_lives_on_the_company_not_in_the_profile(self) -> None:
        for writer in ({"actor": self.admin}, {"source_type": SourceType.INTERNAL_CRM}):
            with self.subTest(writer=list(writer)), self.assertRaisesMessage(BusinessRuleError, "Company.owner"):
                ProfileService.set_value(self.company, self.sales_owner, "sales@example.com", **writer)

    def test_a_field_that_does_not_take_user_entry_rejects_a_person(self) -> None:
        with self.assertRaises(ForbiddenError):
            ProfileService.set_value(self.company, self.employees, 50, actor=self.sales)
        self.add(self.employees, 50)  # the system may

    def test_a_deprecated_definition_cannot_be_written(self) -> None:
        old = make_definition("company.old_field", dictionary_status="DEPRECATED")
        with self.assertRaises(BusinessRuleError):
            self.add(old, "x")

    def test_an_inactive_person_cannot_write(self) -> None:
        gone = User.objects.create_user("gone@example.com", PASSWORD, name="Gone", is_active=False)
        with self.assertRaises(ForbiddenError):
            ProfileService.set_value(self.company, self.status_field, "x", actor=gone)

    def test_the_real_dictionary_keeps_its_promises(self) -> None:
        """Section 5.4: no system or AI path writes sales-owned fields, and nothing writes derived ones."""
        from django.core.management import call_command
        from tradepilot_apps.dictionary.tests.test_loader import DRAFT_CSV

        call_command("load_field_dictionary", str(DRAFT_CSV), stdout=__import__("io").StringIO())
        sales_fields = list(FieldDefinition.objects.filter(owner_type="SALES"))
        locked_fields = list(FieldDefinition.objects.filter(owner_type__in=["DERIVED", "SYSTEM"]))
        self.assertEqual((len(sales_fields), len(locked_fields)), (32, 37))
        for definition in sales_fields:
            with self.subTest(sales=definition.field_key), self.assertRaises((ForbiddenError, BusinessRuleError)):
                EvidenceIntake.add_claim(company=self.company, definition=definition, value="x", source_type=SourceType.INTERNAL_CRM,
                                         is_ai_generated=True, extracted_by="model-name")
        for definition in locked_fields:
            for writer in ({}, {"entered_by": self.admin}):
                with self.subTest(locked=definition.field_key, human=bool(writer)), self.assertRaises(BusinessRuleError):
                    EvidenceIntake.add_claim(company=self.company, definition=definition, value="x", source_type=SourceType.USER_ENTRY, **writer)
        self.assertEqual(EvidenceClaim.objects.count(), 0)


class ConflictTests(IntakeTestCase):
    def test_a_different_value_from_another_source_starts_a_conflict_and_nothing_is_chosen(self) -> None:
        first = self.add(self.status_field, "Retailer")
        second = self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS)
        [conflict] = self.open_conflicts()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.conflict_set, second.conflict_set), (conflict, conflict))
        self.assertIsNone(first.superseded_by)
        self.assertIsNone(second.superseded_by)
        row = self.profile(self.status_field)
        self.assertEqual((row.value, row.verification_status, row.conflict_set), (None, "CONFLICTING", conflict))
        self.assertEqual(set(row.selected_claims.all()), {first, second})

    def test_more_competing_claims_join_the_same_open_conflict(self) -> None:
        self.add(self.status_field, "Retailer")
        self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS)
        third = self.add(self.status_field, "Distributor", SourceType.B2B_DIRECTORY)
        [conflict] = self.open_conflicts()
        self.assertEqual(conflict.claims.count(), 3)
        third.refresh_from_db()
        self.assertEqual(third.conflict_set, conflict)

    def test_the_same_answer_from_another_source_is_agreement_not_conflict(self) -> None:
        self.add(self.status_field, "Retailer")
        self.add(self.status_field, "  retailer ", SourceType.NEWS_PRESS)
        self.assertEqual(self.open_conflicts(), [])
        row = self.profile(self.status_field)
        # Equal on status and confidence, so the newest claim supplies the wording.
        self.assertEqual((row.value, row.verification_status), ("retailer", "UNVERIFIED"))
        self.assertEqual(row.selected_claims.count(), 2)

    def test_a_correction_from_the_same_source_supersedes_and_does_not_conflict(self) -> None:
        source = make_source()
        old = self.add(self.status_field, "Retailer", source=source)
        new = self.add(self.status_field, "Wholesaler", source=source)
        old.refresh_from_db()
        self.assertEqual(old.superseded_by, new)
        self.assertEqual(self.open_conflicts(), [])
        self.assertEqual(self.profile(self.status_field).value, "Wholesaler")
        self.assertTrue(EvidenceClaim.objects.filter(pk=old.pk).exists())  # history stays

    def test_an_explicit_correction_supersedes_the_named_claim(self) -> None:
        old = self.add(self.status_field, "Retailer")
        new = self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS, supersedes=old)
        old.refresh_from_db()
        self.assertEqual(old.superseded_by, new)
        self.assertEqual(self.open_conflicts(), [])

    def test_only_a_current_claim_of_the_same_field_can_be_superseded(self) -> None:
        old = self.add(self.status_field, "Retailer")
        self.add(self.status_field, "Retailer", SourceType.NEWS_PRESS, supersedes=old)
        with self.assertRaises(BusinessRuleError):  # already superseded
            self.add(self.status_field, "X", SourceType.B2B_DIRECTORY, supersedes=old)
        other_field = self.add(self.model_field, "Retailer")
        with self.assertRaises(BusinessRuleError):  # a different field
            self.add(self.status_field, "X", SourceType.B2B_DIRECTORY, supersedes=other_field)

    def test_two_people_with_different_answers_on_a_researched_field_conflict(self) -> None:
        ProfileService.set_value(self.company, self.status_field, "Active", actor=self.sales)
        ProfileService.set_value(self.company, self.status_field, "Closed", actor=self.other_sales)
        self.assertEqual(len(self.open_conflicts()), 1)
        self.assertEqual(self.profile(self.status_field).verification_status, "CONFLICTING")

    def test_a_person_correcting_their_own_answer_supersedes_it(self) -> None:
        ProfileService.set_value(self.company, self.status_field, "Active", actor=self.sales)
        ProfileService.set_value(self.company, self.status_field, "Closed", actor=self.sales)
        self.assertEqual(self.open_conflicts(), [])
        row = self.profile(self.status_field)
        self.assertEqual((row.value, row.verification_status, row.updated_by), ("Closed", "USER_PROVIDED", self.sales))
        self.assertEqual(EvidenceClaim.objects.filter(entered_by=self.sales).count(), 2)

    def test_conflicts_are_per_company_and_per_field(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.add(self.status_field, "Retailer")
        self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS, company=other)
        self.add(self.model_field, "Wholesaler", SourceType.NEWS_PRESS)
        self.assertEqual(ConflictSet.objects.count(), 0)


class ResolutionTests(IntakeTestCase):
    def setUp(self) -> None:
        self.retailer = self.add(self.status_field, "Retailer")
        self.wholesaler = self.add(self.status_field, "Wholesaler", SourceType.NEWS_PRESS)
        [self.conflict] = self.open_conflicts()

    def test_a_person_resolves_it_with_a_note_and_the_profile_takes_the_chosen_value(self) -> None:
        resolved = ConflictSet.resolve(self.conflict.pk, self.wholesaler.pk, self.admin, "  Checked the filing.  ")
        self.assertEqual((resolved.status, resolved.selected_claim, resolved.resolved_by, resolved.resolution_note),
                         ("RESOLVED", self.wholesaler, self.admin, "Checked the filing."))
        self.assertIsNotNone(resolved.resolved_at)
        row = self.profile(self.status_field)
        self.assertEqual((row.value, row.verification_status, row.conflict_set), ("Wholesaler", "UNVERIFIED", None))
        self.assertEqual(list(row.selected_claims.all()), [self.wholesaler])

    def test_all_competing_claims_stay_visible_after_resolution(self) -> None:
        ConflictSet.resolve(self.conflict.pk, self.wholesaler.pk, self.admin, "note")
        self.assertEqual(self.conflict.claims.count(), 2)
        self.assertEqual(live_claims(self.company, "company.status"), [self.wholesaler])

    def test_a_resolution_needs_a_person_and_a_note_and_a_member_claim(self) -> None:
        stranger = self.add(self.model_field, "Retailer")
        gone = User.objects.create_user("gone@example.com", PASSWORD, name="Gone", is_active=False)
        for person, note, claim, error in (
            (None, "n", self.retailer, ForbiddenError), (gone, "n", self.retailer, ForbiddenError),
            (self.admin, "", self.retailer, BusinessRuleError), (self.admin, "   ", self.retailer, BusinessRuleError),
            (self.admin, "n", stranger, BusinessRuleError),
        ):
            with self.subTest(person=person, note=note), self.assertRaises(error):
                ConflictSet.resolve(self.conflict.pk, claim.pk, person, note)
        self.conflict.refresh_from_db()
        self.assertEqual(self.conflict.status, ConflictStatus.OPEN)

    def test_only_a_manager_or_an_admin_can_decide(self) -> None:
        for person in (self.sales, self.other_sales):
            with self.subTest(person=person.email):
                with self.assertRaises(ForbiddenError):
                    ConflictSet.resolve(self.conflict.pk, self.retailer.pk, person, "note")
                with self.assertRaises(ForbiddenError):
                    ConflictSet.accept_as_unresolved(self.conflict.pk, person, "note")
        self.conflict.refresh_from_db()
        self.assertEqual(self.conflict.status, ConflictStatus.OPEN)
        decided = ConflictSet.resolve(self.conflict.pk, self.retailer.pk, self.manager, "Checked the filing.")
        self.assertEqual((decided.status, decided.resolved_by), ("RESOLVED", self.manager))

    def test_a_decided_conflict_cannot_be_decided_again(self) -> None:
        ConflictSet.resolve(self.conflict.pk, self.retailer.pk, self.admin, "note")
        with self.assertRaises(BusinessRuleError):
            ConflictSet.resolve(self.conflict.pk, self.wholesaler.pk, self.admin, "second thoughts")
        with self.assertRaises(BusinessRuleError):
            ConflictSet.accept_as_unresolved(self.conflict.pk, self.admin, "note")
        with self.assertRaises(NotFoundError):
            ConflictSet.resolve(99999, self.retailer.pk, self.admin, "note")

    def test_accepting_a_conflict_as_unresolved_keeps_the_field_conflicting(self) -> None:
        accepted = ConflictSet.accept_as_unresolved(self.conflict.pk, self.admin, "Business accepts both for now.")
        self.assertEqual((accepted.status, accepted.selected_claim), ("ACCEPTED_AS_UNRESOLVED", None))
        row = self.profile(self.status_field)
        self.assertEqual((row.value, row.verification_status, row.conflict_set), (None, "CONFLICTING", accepted))

    def test_new_evidence_after_an_acceptance_reopens_the_question(self) -> None:
        accepted = ConflictSet.accept_as_unresolved(self.conflict.pk, self.admin, "note")
        self.add(self.status_field, "Distributor", SourceType.B2B_DIRECTORY)
        [reopened] = self.open_conflicts()
        self.assertNotEqual(reopened.pk, accepted.pk)
        self.assertEqual(reopened.claims.count(), 3)

    def test_a_new_different_claim_after_a_resolution_opens_a_fresh_conflict(self) -> None:
        ConflictSet.resolve(self.conflict.pk, self.wholesaler.pk, self.admin, "note")
        newcomer = self.add(self.status_field, "Distributor", SourceType.B2B_DIRECTORY)
        [fresh] = self.open_conflicts()
        self.assertNotEqual(fresh.pk, self.conflict.pk)
        self.assertEqual(set(fresh.claims.all()), {self.wholesaler, newcomer})
        self.retailer.refresh_from_db()
        self.assertEqual(self.retailer.conflict_set, self.conflict)  # the loser keeps its history
        self.assertEqual(self.profile(self.status_field).verification_status, "CONFLICTING")

    def test_a_conflict_stays_open_until_a_person_decides_even_if_a_correction_removes_the_difference(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.status_field, value="Retailer", source_type=SourceType.NEWS_PRESS,
                                 source=self.wholesaler.source, supersedes=self.wholesaler)
        self.assertEqual(len(self.open_conflicts()), 1)
        self.assertEqual(self.profile(self.status_field).verification_status, "CONFLICTING")
        ConflictSet.resolve(self.open_conflicts()[0].pk, self.retailer.pk, self.admin, "agreed now")
        self.assertEqual(self.profile(self.status_field).value, "Retailer")


class SalesFieldTests(IntakeTestCase):
    def test_the_latest_manual_entry_is_the_value_and_the_history_stays(self) -> None:
        first = ProfileService.set_value(self.company, self.stage, "Contacted", actor=self.sales)
        self.assertEqual(first.value, "Contacted")
        ProfileService.set_value(self.company, self.stage, "Qualified", actor=self.other_sales)
        row = self.profile(self.stage)
        self.assertEqual((row.value, row.verification_status, row.updated_by), ("Qualified", "USER_PROVIDED", self.other_sales))
        self.assertEqual(ConflictSet.objects.count(), 0)
        self.assertEqual(EvidenceClaim.objects.filter(field_definition=self.stage).count(), 2)
        self.assertEqual(len(live_claims(self.company, "internal.opportunity_stage")), 1)

    def test_a_person_can_clear_a_sales_field_and_set_it_again(self) -> None:
        ProfileService.set_value(self.company, self.stage, "Contacted", actor=self.sales)
        row = ProfileService.clear_value(self.company, self.stage, self.sales)
        self.assertEqual((row.value, row.verification_status), (None, "USER_PROVIDED"))
        self.assertEqual(EvidenceClaim.objects.filter(field_definition=self.stage).count(), 2)
        self.assertEqual(ProfileService.set_value(self.company, self.stage, "Won", actor=self.sales).value, "Won")

    def test_only_sales_owned_fields_can_be_cleared(self) -> None:
        self.add(self.status_field, "Active")
        with self.assertRaises(BusinessRuleError):
            ProfileService.clear_value(self.company, self.status_field, self.sales)
        self.assertEqual(self.profile(self.status_field).value, "Active")

    def test_clearing_needs_a_person(self) -> None:
        with self.assertRaises(Exception):
            ProfileService.clear_value(self.company, self.stage, None)


class ListFieldTests(IntakeTestCase):
    def test_elements_from_several_claims_are_combined_without_conflict(self) -> None:
        source = make_source(SourceType.RETAILER_WEBSITE)
        self.add(self.marketplaces, "Amazon", source=source, source_type=SourceType.RETAILER_WEBSITE)
        self.add(self.marketplaces, ["eBay", "Walmart"], source=source, source_type=SourceType.RETAILER_WEBSITE)
        self.add(self.marketplaces, "Etsy", SourceType.NEWS_PRESS)
        self.assertEqual(ConflictSet.objects.count(), 0)
        self.assertEqual(self.profile(self.marketplaces).value, ["Amazon", "eBay", "Walmart", "Etsy"])

    def test_the_same_element_read_again_from_the_same_source_replaces_the_older_claim(self) -> None:
        source = make_source(SourceType.RETAILER_WEBSITE)
        old = self.add(self.marketplaces, "Amazon", source=source, source_type=SourceType.RETAILER_WEBSITE)
        self.add(self.marketplaces, " amazon ", source=source, source_type=SourceType.RETAILER_WEBSITE)
        old.refresh_from_db()
        self.assertIsNotNone(old.superseded_by)
        self.assertEqual(self.profile(self.marketplaces).value, ["amazon"])

    def test_a_duplicate_element_from_another_source_is_listed_once(self) -> None:
        self.add(self.marketplaces, "Amazon")
        self.add(self.marketplaces, "AMAZON", SourceType.NEWS_PRESS)
        self.assertEqual(len(self.profile(self.marketplaces).value), 1)

    def test_a_wrong_element_is_corrected_by_naming_it(self) -> None:
        wrong = self.add(self.marketplaces, "Amzon")
        self.add(self.marketplaces, "Amazon", supersedes=wrong)
        self.assertEqual(self.profile(self.marketplaces).value, ["Amazon"])

    def test_the_list_is_only_as_strong_as_its_weakest_element(self) -> None:
        self.add(self.marketplaces, "Amazon", verified=True)
        self.assertEqual(self.profile(self.marketplaces).verification_status, "VERIFIED")
        self.add(self.marketplaces, "eBay", SourceType.NEWS_PRESS)
        self.assertEqual(self.profile(self.marketplaces).verification_status, "UNVERIFIED")
