from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.companies.models import (
    AliasType,
    CompanyAlias,
    CompanyLegalEntity,
    EntityStatus,
    LegalEntity,
    LegalEntityRelationship,
    LegalRelationshipType,
    LinkType,
    normalize_alias,
)
from tradepilot_apps.companies.tests.base import CompaniesTestCase
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_definition, make_verified_claim

LEI = "5493001KJTIIGC8Y1R12"  # synthetic: the right shape, not a real entity


class CompanyAliasTests(CompaniesTestCase):
    def test_normalization_depends_on_the_alias_type(self) -> None:
        self.assertEqual(normalize_alias(AliasType.TRADING_NAME, "Acme, Inc."), "acme inc")
        self.assertEqual(normalize_alias(AliasType.DOMAIN, "https://www.Acme.com/"), "acme.com")
        self.assertEqual(normalize_alias(AliasType.WEBSITE_URL, "http://acme.com/shop"), "acme.com")
        self.assertEqual(normalize_alias(AliasType.SOCIAL_HANDLE, "@AcmeHome"), "acmehome")

    def test_the_same_alias_cannot_be_added_twice_to_a_company(self) -> None:
        company = self.make_company()
        CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value="Acme Inc.")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value="ACME INC")

    def test_same_value_is_fine_under_another_type_or_on_another_company(self) -> None:
        company, other = self.make_company("One"), self.make_company("Two")
        CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value="Acme")
        CompanyAlias.objects.create(company=company, alias_type=AliasType.TRADING_NAME, value="Acme")
        CompanyAlias.objects.create(company=other, alias_type=AliasType.BRAND, value="Acme")
        self.assertEqual(CompanyAlias.objects.count(), 3)

    def test_a_new_alias_is_unverified_and_confidence_is_bounded(self) -> None:
        alias = CompanyAlias.objects.create(company=self.make_company(), alias_type=AliasType.BRAND, value="Acme")
        self.assertEqual(alias.verification_status, "UNVERIFIED")
        self.assertIsNone(alias.confidence)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CompanyAlias.objects.filter(pk=alias.pk).update(confidence=101)


class LegalEntityTests(CompaniesTestCase):
    def make(self, **fields) -> LegalEntity:
        return LegalEntity.objects.create(**{"legal_name": "Example Holdings Ltd", "jurisdiction": "GB", **fields})

    def test_defaults_and_normalization(self) -> None:
        entity = self.make(lei=f" {LEI.lower()} ", registration_number="  ", legal_form="")
        self.assertEqual(entity.lei, LEI)
        self.assertIsNone(entity.registration_number)
        self.assertIsNone(entity.legal_form)
        self.assertEqual(entity.entity_status, EntityStatus.UNKNOWN)
        self.assertEqual(entity.verification_status, "UNVERIFIED")
        self.assertIsNotNone(entity.updated_at)

    def test_lei_is_unique_but_many_entities_may_have_none(self) -> None:
        self.make(lei=LEI)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(lei=LEI.lower())
        self.make(lei=None)
        self.make(lei="")
        self.assertEqual(LegalEntity.objects.filter(lei__isnull=True).count(), 2)

    def test_lei_must_be_twenty_characters(self) -> None:
        for bad in (LEI[:19], LEI + "X"):
            with self.subTest(length=len(bad)), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(lei=bad)


class CompanyLegalEntityTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Acme")
        cls.entities = [LegalEntity.objects.create(legal_name=f"Entity {n}", jurisdiction="GB") for n in range(3)]

    def link(self, entity, link_type=LinkType.CANDIDATE, company=None) -> CompanyLegalEntity:
        return CompanyLegalEntity.objects.create(company=company or self.company, legal_entity=entity, link_type=link_type)

    def test_a_company_links_to_an_entity_once(self) -> None:
        self.link(self.entities[0])
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.link(self.entities[0], LinkType.REJECTED)

    def test_at_most_one_primary_legal_entity_per_company(self) -> None:
        self.link(self.entities[0], LinkType.PRIMARY)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.link(self.entities[1], LinkType.PRIMARY)
        self.link(self.entities[1], LinkType.CANDIDATE)
        self.link(self.entities[2], LinkType.REJECTED)

    def test_another_company_can_have_its_own_primary_even_for_the_same_entity(self) -> None:
        self.link(self.entities[0], LinkType.PRIMARY)
        self.link(self.entities[0], LinkType.PRIMARY, company=self.make_company("Other"))

    def test_a_primary_can_be_replaced_after_demoting_the_old_one(self) -> None:
        first = self.link(self.entities[0], LinkType.PRIMARY)
        first.link_type = LinkType.CANDIDATE
        first.save()
        self.link(self.entities[1], LinkType.PRIMARY)


class LegalEntityRelationshipTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.child, cls.parent = (LegalEntity.objects.create(legal_name=name, jurisdiction="GB") for name in ("Child", "Parent"))

    def test_an_entity_cannot_be_its_own_parent(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            LegalEntityRelationship.objects.create(child=self.child, parent=self.child, relationship_type=LegalRelationshipType.DIRECT_PARENT)

    def test_the_same_link_cannot_be_recorded_twice_but_two_kinds_can(self) -> None:
        LegalEntityRelationship.objects.create(child=self.child, parent=self.parent, relationship_type=LegalRelationshipType.DIRECT_PARENT)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LegalEntityRelationship.objects.create(child=self.child, parent=self.parent, relationship_type=LegalRelationshipType.DIRECT_PARENT)
        LegalEntityRelationship.objects.create(child=self.child, parent=self.parent, relationship_type=LegalRelationshipType.ULTIMATE_PARENT)


class VerifiedNeedsEvidenceTests(CompaniesTestCase):
    """VERIFIED is never a flag: it needs a linked VERIFIED claim."""

    def test_verified_is_refused_on_every_evidence_backed_table(self) -> None:
        company = self.make_company()
        entity = LegalEntity.objects.create(legal_name="E", jurisdiction="GB")
        builders = {
            "alias": lambda: CompanyAlias(company=company, alias_type=AliasType.BRAND, value="X"),
            "legal entity": lambda: LegalEntity(legal_name="V", jurisdiction="GB"),
            "company legal entity": lambda: CompanyLegalEntity(company=company, legal_entity=entity),
        }
        for label, build in builders.items():
            with self.subTest(table=label):
                instance = build()
                instance.verification_status = "VERIFIED"
                with self.assertRaises(BusinessRuleError):
                    instance.save()
                self.assertIsNone(instance.pk)

    def test_a_row_becomes_verified_only_after_a_verified_claim_is_linked(self) -> None:
        alias = CompanyAlias.objects.create(company=self.make_company(), alias_type=AliasType.BRAND, value="X")
        alias.verification_status = "VERIFIED"
        with self.assertRaises(BusinessRuleError):
            alias.save()
        link(alias, make_claim(alias.company, make_definition("company.example_field"), "x", status="INFERRED", source_type="NEWS_PRESS"))
        with self.assertRaises(BusinessRuleError):
            alias.save()
        link(alias, make_verified_claim(alias.company))
        alias.save()
        alias.refresh_from_db()
        self.assertEqual(alias.verification_status, "VERIFIED")

    def test_the_other_four_statuses_save_normally(self) -> None:
        company = self.make_company()
        for status in ("USER_PROVIDED", "INFERRED", "UNVERIFIED", "CONFLICTING"):
            CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value=status, verification_status=status)
        self.assertEqual(CompanyAlias.objects.count(), 4)
