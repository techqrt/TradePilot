from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.companies.models import ChannelScope, CompanyRelationship, RelationshipType
from tradepilot_apps.companies.tests.base import CompaniesTestCase
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_definition, make_verified_claim


class CompanyRelationshipTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Park Life Designs")
        cls.retailer = cls.make_company("Example Retailer")
        cls.field = make_definition("channels.key_retail_customers")

    def make(self, **fields) -> CompanyRelationship:
        values = {"company": self.company, "relationship_type": RelationshipType.RETAIL_PARTNER,
                  "related_company": self.retailer, **fields}
        return CompanyRelationship.objects.create(**values)

    def promote(self, relationship: CompanyRelationship) -> CompanyRelationship:
        relationship.verification_status = "VERIFIED"
        relationship.save()
        relationship.refresh_from_db()
        return relationship

    def test_needs_a_counterparty_by_record_or_by_name(self) -> None:
        self.make()
        self.make(related_company=None, related_name="Counterparty Not Yet In The Master")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(related_company=None, related_name="")

    def test_a_blank_name_is_cleaned_before_the_counterparty_check(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(related_company=None, related_name="   ")

    def test_a_company_cannot_be_related_to_itself(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(related_company=self.company)

    def test_a_user_stated_relationship_stays_user_provided(self) -> None:
        relationship = self.make(verification_status="USER_PROVIDED", channel_scope=ChannelScope.BOTH)
        self.assertEqual(relationship.verification_status, "USER_PROVIDED")

    def test_geography_blank_becomes_null_and_defaults_are_unknowns(self) -> None:
        relationship = self.make(geography="  ")
        self.assertIsNone(relationship.geography)
        self.assertIsNone(relationship.channel_scope)
        self.assertEqual(relationship.verification_status, "UNVERIFIED")

    def test_verified_needs_a_verified_claim_for_any_scope(self) -> None:
        for scope in (None, ChannelScope.ONLINE_LISTING, ChannelScope.UNKNOWN):
            with self.subTest(scope=scope), self.assertRaises(BusinessRuleError):
                self.make(verification_status="VERIFIED", channel_scope=scope)
        relationship = self.make(channel_scope=ChannelScope.ONLINE_LISTING)
        with self.assertRaises(BusinessRuleError):
            self.promote(relationship)
        link(relationship, make_verified_claim(self.company))
        self.assertEqual(self.promote(relationship).verification_status, "VERIFIED")

    def test_an_online_listing_never_verifies_a_physical_store(self) -> None:
        for scope in (ChannelScope.PHYSICAL_STORE, ChannelScope.BOTH):
            with self.subTest(scope=scope):
                relationship = self.make(channel_scope=scope, verification_status="USER_PROVIDED")
                link(relationship, make_verified_claim(self.company, scope="ONLINE_LISTING"),
                     make_verified_claim(self.company, scope="NOT_APPLICABLE"))
                with self.assertRaises(BusinessRuleError):
                    self.promote(relationship)
                relationship.refresh_from_db()
                self.assertEqual(relationship.verification_status, "USER_PROVIDED")

    def test_an_unverified_physical_store_claim_does_not_count(self) -> None:
        relationship = self.make(channel_scope=ChannelScope.PHYSICAL_STORE)
        link(relationship, make_claim(self.company, self.field, "store", status="INFERRED", source_type="NEWS_PRESS", scope="PHYSICAL_STORE"),
             make_verified_claim(self.company, scope="ONLINE_LISTING"))
        with self.assertRaises(BusinessRuleError):
            self.promote(relationship)

    def test_only_a_verified_physical_store_claim_verifies_a_physical_store(self) -> None:
        for scope in (ChannelScope.PHYSICAL_STORE, ChannelScope.BOTH):
            with self.subTest(scope=scope):
                relationship = self.make(channel_scope=scope)
                link(relationship, make_verified_claim(self.company, scope="ONLINE_LISTING"),
                     make_verified_claim(self.company, scope="PHYSICAL_STORE"))
                self.assertEqual(self.promote(relationship).verification_status, "VERIFIED")

    def test_the_rule_also_covers_a_new_row_built_with_the_status_already_set(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.make(verification_status="VERIFIED", channel_scope=ChannelScope.PHYSICAL_STORE)
