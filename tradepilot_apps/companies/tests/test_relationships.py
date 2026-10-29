from unittest import mock

from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.companies.models import ChannelScope, CompanyRelationship, RelationshipType
from tradepilot_apps.companies.tests.base import (
    INFERRED_PHYSICAL_CLAIM,
    VERIFIED_CLAIM,
    VERIFIED_ONLINE_CLAIM,
    VERIFIED_PHYSICAL_CLAIM,
    CompaniesTestCase,
    StubClaims,
)


class CompanyRelationshipTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Park Life Designs")
        cls.retailer = cls.make_company("Example Retailer")

    def make(self, **fields) -> CompanyRelationship:
        values = {"company": self.company, "relationship_type": RelationshipType.RETAIL_PARTNER,
                  "related_company": self.retailer, **fields}
        return CompanyRelationship.objects.create(**values)

    def with_claims(self, rows: list[dict]):
        return mock.patch.object(CompanyRelationship, "linked_claims", lambda instance: StubClaims(rows))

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
        with self.with_claims([VERIFIED_CLAIM]):
            self.make(verification_status="VERIFIED", channel_scope=ChannelScope.ONLINE_LISTING)

    def test_an_online_listing_never_verifies_a_physical_store(self) -> None:
        for scope in (ChannelScope.PHYSICAL_STORE, ChannelScope.BOTH):
            with self.subTest(scope=scope):
                with self.with_claims([VERIFIED_ONLINE_CLAIM, VERIFIED_CLAIM]), self.assertRaises(BusinessRuleError):
                    self.make(verification_status="VERIFIED", channel_scope=scope)
                with self.with_claims([INFERRED_PHYSICAL_CLAIM]), self.assertRaises(BusinessRuleError):
                    self.make(verification_status="VERIFIED", channel_scope=scope)

    def test_only_a_verified_physical_store_claim_verifies_a_physical_store(self) -> None:
        for scope in (ChannelScope.PHYSICAL_STORE, ChannelScope.BOTH):
            with self.subTest(scope=scope), self.with_claims([VERIFIED_ONLINE_CLAIM, VERIFIED_PHYSICAL_CLAIM]):
                relationship = self.make(verification_status="VERIFIED", channel_scope=scope)
                self.assertEqual(relationship.verification_status, "VERIFIED")

    def test_the_rule_also_stops_promoting_an_existing_row(self) -> None:
        relationship = self.make(channel_scope=ChannelScope.PHYSICAL_STORE, verification_status="USER_PROVIDED")
        relationship.verification_status = "VERIFIED"
        with self.with_claims([VERIFIED_ONLINE_CLAIM]), self.assertRaises(BusinessRuleError):
            relationship.save()
        relationship.refresh_from_db()
        self.assertEqual(relationship.verification_status, "USER_PROVIDED")
