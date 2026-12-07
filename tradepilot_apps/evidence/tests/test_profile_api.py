from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import ConflictSet, ProfileField
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition, make_source
from tradepilot_apps.research.models import ResearchGap


class ProfileApiTestCase(EvidenceApiTestCase):
    def profile(self, company: Company | None = None):
        return self.get("evidence-profile-get", company_id=(company or self.company).pk)

    def fields(self, response=None) -> dict[str, dict]:
        """Every field of the profile by key."""
        response = response or self.profile()
        self.assertEqual(response.status_code, 200, response.content)
        return {field["fieldKey"]: field for module in response.json()["data"]["modules"] for field in module["fields"]}


class ProfileAccessTests(ProfileApiTestCase):
    def test_it_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        self.assertEqual(self.client.get(reverse("evidence-profile-get")).status_code, 401)

    def test_the_company_id_is_required(self) -> None:
        for params in ({}, {"company_id": "x"}, {"company_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-profile-get", **params).status_code, 400)

    def test_a_missing_or_deactivated_company_is_a_404(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id):
                self.assertEqual(self.get("evidence-profile-get", company_id=company_id).status_code, 404)

    def test_it_is_read_only(self) -> None:
        for method in ("post", "put", "delete"):
            self.assertEqual(getattr(self.client, method)(reverse("evidence-profile-get"), {}, format="json").status_code, 405)


class ProfileShapeTests(ProfileApiTestCase):
    def test_every_live_field_is_there_and_unresearched_ones_are_unknown(self) -> None:
        response = self.profile()
        data = response.json()["data"]
        self.assertEqual((data["companyId"], data["companyName"], data["companyGaps"]), (self.company.pk, "Example Co", []))
        fields = self.fields(response)
        self.assertEqual(set(fields), {"company.business_model", "company.status", "internal.opportunity_stage", "channels.marketplaces"})
        for field in fields.values():
            self.assertIsNone(field["verificationStatus"], field["fieldKey"])
            self.assertEqual((field["value"], field["claimCount"], field["hasConflict"], field["openGaps"]), (None, 0, False, []))
        self.assertFalse(ProfileField.objects.exists())  # reading wrote nothing

    def test_fields_are_grouped_by_module_in_the_modules_own_order(self) -> None:
        modules = [module["module"] for module in self.profile().json()["data"]["modules"]]
        self.assertEqual(modules, ["COMPANY_PROFILE", "SALES_CHANNELS_DISTRIBUTION", "INTERNAL_RELATIONSHIP"])
        in_module = {m["module"]: [f["fieldKey"] for f in m["fields"]] for m in self.profile().json()["data"]["modules"]}
        self.assertEqual(sorted(in_module["COMPANY_PROFILE"]), ["company.business_model", "company.status"])

    def test_the_dictionary_description_travels_with_each_field(self) -> None:
        field = self.fields()["company.business_model"]
        self.assertEqual((field["label"], field["dataType"], field["cardinality"], field["ownerType"], field["dictionaryStatus"]),
                         ("Business model", "TEXT", "ONE", "RESEARCH", "DRAFT"))
        self.assertTrue(self.fields()["internal.opportunity_stage"]["allowUserEntry"])

    def test_a_deprecated_version_is_not_shown_and_the_approved_one_wins_over_a_draft(self) -> None:
        old = FieldDefinition.approve(self.status_field.pk, self.admin)
        newer = FieldDefinition.new_draft_version("company.status", {"label": "Status v2"})
        shown = self.fields()["company.status"]
        self.assertEqual((shown["fieldDefinitionId"], shown["dictionaryStatus"], shown["label"]), (old.pk, "APPROVED", "Status"))
        FieldDefinition.approve(newer.pk, self.admin)
        shown = self.fields()["company.status"]
        self.assertEqual((shown["dictionaryStatus"], shown["label"]), ("APPROVED", "Status v2"))
        self.assertEqual(len([k for k in self.fields() if k == "company.status"]), 1)

    def test_a_field_whose_only_version_is_deprecated_is_gone(self) -> None:
        FieldDefinition.approve(self.status_field.pk, self.admin)
        FieldDefinition.objects.filter(pk=self.status_field.pk).update(dictionary_status="DEPRECATED")
        self.assertNotIn("company.status", self.fields())
        self.assertIn("company.business_model", self.fields())

    def test_a_derived_field_has_no_stored_value(self) -> None:
        make_definition("opportunity.sales_priority", owner_type=OwnerType.DERIVED, allow_user_entry=False)
        field = self.fields()["opportunity.sales_priority"]
        self.assertEqual((field["ownerType"], field["value"], field["verificationStatus"]), ("DERIVED", None, None))

    def test_the_engagement_facts_are_not_listed_because_they_are_worked_out_elsewhere(self) -> None:
        for key in ("internal.last_contact_date", "internal.next_action"):
            make_definition(key, module="INTERNAL_RELATIONSHIP", owner_type=OwnerType.DERIVED, allow_user_entry=False)
        keys = set(self.fields())
        self.assertNotIn("internal.last_contact_date", keys)
        self.assertNotIn("internal.next_action", keys)
        self.assertIn("company.business_model", keys)
        self.assertIn("internal.opportunity_stage", keys)          # a sales field of the same module is still listed


class ProfileValuesTests(ProfileApiTestCase):
    def test_a_researched_value_shows_its_status_confidence_and_claim(self) -> None:
        self.research(self.status_field, "Active", confidence=70)
        field = self.fields()["company.status"]
        self.assertEqual((field["value"], field["verificationStatus"], field["confidence"], field["claimCount"]), ("Active", "UNVERIFIED", 70, 1))
        self.assertFalse(field["hasConflict"])

    def test_a_persons_entry_is_user_provided(self) -> None:
        self.person_sets(self.stage, "Qualified")
        field = self.fields()["internal.opportunity_stage"]
        self.assertEqual((field["value"], field["verificationStatus"], field["claimCount"]), ("Qualified", "USER_PROVIDED", 1))

    def test_a_list_field_shows_the_union_of_its_claims(self) -> None:
        self.research(self.tags, ["Amazon"], source_type=SourceType.OFFICIAL_COMPANY)
        self.research(self.tags, ["Etsy"], source_type=SourceType.NEWS_PRESS)
        field = self.fields()["channels.marketplaces"]
        self.assertEqual((sorted(field["value"]), field["claimCount"], field["hasConflict"]), (["Amazon", "Etsy"], 2, False))

    def test_verified_needs_the_minimum_number_of_source_categories(self) -> None:
        self.research(self.model_field, "Retailer", status=VerificationStatus.VERIFIED)
        one = self.fields()["company.business_model"]
        self.assertNotEqual(one["verificationStatus"], "VERIFIED")  # one category is short of the three this field needs
        self.research(self.model_field, "Retailer", source_type=SourceType.GOVERNMENT_REGISTRY, status=VerificationStatus.VERIFIED)
        self.research(self.model_field, "Retailer", source_type=SourceType.NEWS_PRESS, status=VerificationStatus.VERIFIED)
        three = self.fields()["company.business_model"]
        self.assertEqual((three["verificationStatus"], three["claimCount"]), ("VERIFIED", 3))
        self.assertIsNotNone(three["lastVerifiedAt"])

    def test_a_correction_from_the_same_person_replaces_the_value_but_history_stays(self) -> None:
        self.person_sets(self.stage, "Lead")
        self.person_sets(self.stage, "Qualified")
        field = self.fields()["internal.opportunity_stage"]
        self.assertEqual((field["value"], field["claimCount"]), ("Qualified", 1))
        listed = self.get("evidence-claim-get-all", company_id=self.company.pk, field_key="internal.opportunity_stage")
        self.assertEqual(listed.json()["data"]["totalCount"], 2)

    def test_values_of_other_companies_never_leak(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.research(self.status_field, "Secret elsewhere", company=other)
        self.assertIsNone(self.fields()["company.status"]["value"])
        self.assertEqual(self.fields(self.profile(other))["company.status"]["value"], "Secret elsewhere")


class ProfileConflictTests(ProfileApiTestCase):
    def test_disagreeing_sources_make_the_field_conflicting_and_nothing_is_chosen(self) -> None:
        first, second = self.conflict()
        field = self.fields()["company.status"]
        self.assertEqual((field["verificationStatus"], field["hasConflict"], field["value"], field["confidence"]), ("CONFLICTING", True, None, None))
        self.assertEqual((field["claimCount"], field["conflictSetId"]), (2, ConflictSet.objects.get().pk))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual({first.conflict_set_id, second.conflict_set_id}, {field["conflictSetId"]})

    def test_a_decision_changes_the_profile_and_keeps_every_claim(self) -> None:
        first, _ = self.conflict()
        conflict = ConflictSet.objects.get()
        ConflictSet.resolve(conflict.pk, first.pk, self.manager, "The registry is right")
        field = self.fields()["company.status"]
        self.assertEqual((field["value"], field["hasConflict"]), ("Retailer", False))
        self.assertEqual(self.get("evidence-claim-get-all", company_id=self.company.pk, field_key="company.status").json()["data"]["totalCount"], 2)

    def test_accepting_the_disagreement_leaves_the_field_conflicting(self) -> None:
        self.conflict()
        ConflictSet.accept_as_unresolved(ConflictSet.objects.get().pk, self.manager, "Cannot tell yet")
        field = self.fields()["company.status"]
        self.assertEqual((field["verificationStatus"], field["hasConflict"], field["value"]), ("CONFLICTING", True, None))


class ProfileGapTests(ProfileApiTestCase):
    def test_open_gaps_sit_beside_their_field_and_company_wide_ones_beside_the_company(self) -> None:
        ResearchGap.objects.create(company=self.company, field_definition=self.status_field, description="Who is the owner?",
                                   reason="UNKNOWN", status="OPEN")
        ResearchGap.objects.create(company=self.company, description="Identity is unclear", reason="AMBIGUOUS", status="OPEN")
        ResearchGap.objects.create(company=self.company, field_definition=self.model_field, description="Done", reason="UNKNOWN",
                                   status="WONT_RESOLVE")
        response = self.profile()
        fields = self.fields(response)
        self.assertEqual([(g["reason"], g["description"]) for g in fields["company.status"]["openGaps"]], [("UNKNOWN", "Who is the owner?")])
        self.assertEqual(fields["company.business_model"]["openGaps"], [])  # a closed gap is not shown
        self.assertEqual([g["description"] for g in response.json()["data"]["companyGaps"]], ["Identity is unclear"])

    def test_another_companys_gaps_are_not_shown(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        ResearchGap.objects.create(company=other, field_definition=self.status_field, description="x", reason="UNKNOWN")
        self.assertEqual(self.fields()["company.status"]["openGaps"], [])


class ProfileSalesOwnerTests(ProfileApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sales_owner = make_definition("internal.sales_owner", label="Sales Owner", owner_type=OwnerType.SALES, module="INTERNAL_RELATIONSHIP")

    def test_it_is_served_from_the_companys_owner(self) -> None:
        self.assertIsNone(self.fields()["internal.sales_owner"]["value"])
        Company.update(self.company.pk, {"owner_id": self.manager.pk})
        field = self.fields()["internal.sales_owner"]
        self.assertEqual((field["value"], field["verificationStatus"], field["claimCount"]), ("Manager", "USER_PROVIDED", 0))
        self.assertFalse(ProfileField.objects.filter(field_definition=self.sales_owner).exists())

    def test_the_owners_email_is_never_in_the_profile(self) -> None:
        Company.update(self.company.pk, {"owner_id": self.manager.pk})
        self.assertNotIn("manager@example.com", self.profile().content.decode())


class ProfileRestrictedEvidenceTests(ProfileApiTestCase):
    def test_a_value_resting_only_on_restricted_evidence_is_withheld(self) -> None:
        self.research(self.status_field, "Secret", source=self.restricted_source(), confidence=90)
        field = self.fields()["company.status"]
        self.assertEqual((field["value"], field["confidence"], field["claimCount"], field["hasRestrictedEvidence"]), (None, None, 0, True))
        self.assertNotIn("Secret", self.profile().content.decode())

    def test_a_value_with_other_support_is_shown_and_the_restricted_claim_is_not_counted(self) -> None:
        self.research(self.status_field, "Active", source=self.restricted_source())
        self.research(self.status_field, "Active", source_type=SourceType.GOVERNMENT_REGISTRY)
        field = self.fields()["company.status"]
        self.assertEqual((field["value"], field["claimCount"], field["hasRestrictedEvidence"]), ("Active", 1, True))

    def test_without_restricted_evidence_the_flag_is_false(self) -> None:
        self.research(self.status_field, "Active")
        self.assertFalse(self.fields()["company.status"]["hasRestrictedEvidence"])


class ProfileQueryCountTests(ProfileApiTestCase):
    def test_the_number_of_queries_does_not_grow_with_the_fields_or_claims(self) -> None:
        self.research(self.status_field, "Active")
        with CaptureQueriesContext(connection) as small:
            self.profile()
        for number in range(25):
            definition = make_definition(f"extra.field_{number}", module="DIGITAL_PRESENCE")
            self.research(definition, f"value {number}", source=make_source(SourceType.NEWS_PRESS))
            ResearchGap.objects.create(company=self.company, field_definition=definition, description="gap", reason="UNKNOWN")
        with CaptureQueriesContext(connection) as large:
            response = self.profile()
        self.assertEqual(len(self.fields(response)), 29)
        self.assertEqual(len(small), len(large))
