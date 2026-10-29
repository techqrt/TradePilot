import time

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.exceptions import NotFoundError, ValidationErrors
from tradepilot_apps.companies.models import AliasType, Company, CompanyAlias, EntityKind
from tradepilot_apps.companies.tests.base import PASSWORD, CompaniesTestCase, at



class CompanyModelTests(CompaniesTestCase):
    def test_a_new_company_is_unresolved_and_has_no_invented_facts(self) -> None:
        company = self.make_company("Park Life Designs")
        self.assertEqual(company.entity_kind, EntityKind.UNRESOLVED)
        self.assertIsNone(company.identity_confidence)
        self.assertIsNone(company.identity_resolved_at)
        for name in ("primary_domain", "country_code", "owner", "external_ref", "merged_into"):
            self.assertIsNone(getattr(company, name), name)
        self.assertTrue(company.is_active)
        self.assertIsNotNone(company.created_at)
        self.assertIsNotNone(company.updated_at)
        self.assertEqual(str(company), "Park Life Designs")

    def test_values_are_normalized_on_save(self) -> None:
        company = self.make_company(
            "  Café  Müller, Inc. ", primary_domain="https://WWW.Example.COM/about", country_code="in", external_ref="  "
        )
        self.assertEqual(company.display_name, "Café  Müller, Inc.")
        self.assertEqual(company.normalized_name, "cafe muller inc")
        self.assertEqual(company.primary_domain, "example.com")
        self.assertEqual(company.country_code, "IN")
        self.assertIsNone(company.external_ref)

    def test_blank_domain_and_country_become_null(self) -> None:
        company = self.make_company(primary_domain="   ", country_code="")
        self.assertIsNone(company.primary_domain)
        self.assertIsNone(company.country_code)

    def test_clean_rejects_a_value_that_is_not_a_domain(self) -> None:
        company = Company(display_name="X", primary_domain="not a domain", created_by=self.admin)
        with self.assertRaises(ValidationError):
            company.clean()
        Company(display_name="X", primary_domain="https://www.example.com/x", created_by=self.admin).clean()

    def test_identity_confidence_must_be_between_0_and_100(self) -> None:
        company = self.make_company()
        for good in (0, 100):
            Company.objects.filter(pk=company.pk).update(identity_confidence=good)
        for bad in (101, -1):
            with self.subTest(value=bad), self.assertRaises(IntegrityError), transaction.atomic():
                Company.objects.filter(pk=company.pk).update(identity_confidence=bad)

    def test_country_code_must_be_exactly_two_characters(self) -> None:
        company = self.make_company()
        Company.objects.filter(pk=company.pk).update(country_code="IN")
        for bad in ("I", "IND"):
            with self.subTest(value=bad), self.assertRaises(IntegrityError), transaction.atomic():
                Company.objects.filter(pk=company.pk).update(country_code=bad)

    def test_a_company_cannot_be_merged_into_itself(self) -> None:
        company, other = self.make_company("One"), self.make_company("Two")
        Company.objects.filter(pk=company.pk).update(merged_into=other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Company.objects.filter(pk=company.pk).update(merged_into=company)

    def test_resolved_time_needs_a_confidence(self) -> None:
        company = self.make_company()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Company.objects.filter(pk=company.pk).update(identity_resolved_at=timezone.now())
        Company.objects.filter(pk=company.pk).update(identity_resolved_at=timezone.now(), identity_confidence=96)

    def test_users_and_merge_targets_are_protected_from_deletion(self) -> None:
        owner = User.objects.create_user("owner@example.com", PASSWORD, name="Owner")
        company = self.make_company(owner_id=owner.pk)
        with self.assertRaises(ProtectedError):
            owner.delete()
        duplicate = self.make_company("Duplicate")
        Company.objects.filter(pk=duplicate.pk).update(merged_into=company)
        with self.assertRaises(ProtectedError):
            company.delete()

    def test_aliases_go_with_their_company_because_they_are_pure_child_rows(self) -> None:
        company = self.make_company()
        CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value="Example")
        Company.objects.filter(pk=company.pk).delete()
        self.assertFalse(CompanyAlias.objects.exists())


class CompanyDataAccessTests(CompaniesTestCase):
    def test_create_accepts_the_optional_columns_a_person_may_set(self) -> None:
        company = Company.create("Acme", self.admin.pk, entity_kind="BRAND", country_code="us", owner_id=self.sales.pk)
        self.assertEqual((company.entity_kind, company.country_code, company.owner_id), ("BRAND", "US", self.sales.pk))

    def test_create_refuses_system_written_columns(self) -> None:
        for column in ("identity_confidence", "merged_into", "identity_resolved_at", "is_active"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                Company.create("Acme", self.admin.pk, **{column: 1})

    def test_update_changes_only_the_given_columns(self) -> None:
        company = self.make_company("Acme", country_code="US", primary_domain="acme.com")
        updated = Company.update(company.pk, {"display_name": "Acme Global"})
        self.assertEqual((updated.display_name, updated.country_code, updated.primary_domain), ("Acme Global", "US", "acme.com"))
        self.assertEqual(updated.normalized_name, "acme global")

    def test_update_can_set_a_nullable_column_back_to_null(self) -> None:
        company = self.make_company("Acme", country_code="US", owner_id=self.sales.pk)
        updated = Company.update(company.pk, {"country_code": None, "owner_id": None})
        self.assertIsNone(updated.country_code)
        self.assertIsNone(updated.owner_id)
        self.assertIsNone(Company.objects.get(pk=company.pk).country_code)

    def test_update_refuses_to_clear_a_required_column_or_touch_protected_ones(self) -> None:
        company = self.make_company()
        with self.assertRaisesMessage(ValidationErrors, ""):
            Company.update(company.pk, {"display_name": None})
        for column in ("identity_confidence", "identity_resolved_at", "merged_into_id", "company_id", "is_active", "created_by_id", "bogus"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                Company.update(company.pk, {column: 5})

    def test_update_refreshes_updated_at(self) -> None:
        company = self.make_company()
        before = company.updated_at
        time.sleep(0.01)
        self.assertGreater(Company.update(company.pk, {"external_ref": "row-9"}).updated_at, before)

    def test_missing_and_inactive_companies_are_not_found(self) -> None:
        company = self.make_company()
        Company.remove(company.pk)
        for action in (lambda: Company.update(company.pk, {"external_ref": "x"}), lambda: Company.remove(company.pk),
                       lambda: Company.update(99999, {}), lambda: Company.record_identity(99999, 50)):
            with self.assertRaises(NotFoundError):
                action()

    def test_remove_is_a_soft_delete(self) -> None:
        company = self.make_company("Gone")
        Company.remove(company.pk)
        self.assertTrue(Company.objects.filter(pk=company.pk, is_active=False).exists())
        self.assertIsNone(Company.get(company.pk, ["company_id"]))
        self.assertEqual(Company.get_all(["company_id"]), [])

    def test_record_identity_is_the_only_way_to_set_confidence(self) -> None:
        company = self.make_company()
        self.assertEqual(Company.record_identity(company.pk, 80).identity_confidence, 80)
        self.assertIsNone(Company.objects.get(pk=company.pk).identity_resolved_at)
        resolved = Company.record_identity(company.pk, 97, resolved=True)
        self.assertEqual(resolved.identity_confidence, 97)
        self.assertIsNotNone(resolved.identity_resolved_at)
        for bad in (-1, 101):
            with self.assertRaises(ValidationErrors):
                Company.record_identity(company.pk, bad)

    def test_get_returns_only_the_requested_columns(self) -> None:
        company = self.make_company("Acme", country_code="US")
        self.assertEqual(Company.get(company.pk, ["display_name", "country_code"]), {"display_name": "Acme", "country_code": "US"})
        self.assertIsNone(Company.get(99999, ["display_name"]))


class CompanyListingTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.park = cls.make_company("Park Life Designs", primary_domain="parklife.example.com", country_code="US", entity_kind="BRAND", owner_id=cls.sales.pk)
        cls.cafe = cls.make_company("Café Müller GmbH", primary_domain="cafemuller.example.de", country_code="DE")
        cls.acme = cls.make_company("Acme Trading", country_code="US", owner_id=cls.sales.pk)
        CompanyAlias.objects.create(company=cls.acme, alias_type=AliasType.TRADING_NAME, value="Zephyr Home")
        CompanyAlias.objects.create(company=cls.acme, alias_type=AliasType.BRAND, value="Zephyr Home Goods")
        CompanyAlias.objects.create(company=cls.acme, alias_type=AliasType.DOMAIN, value="https://www.zephyr.example.org/")

    def names(self, **kwargs) -> list[str]:
        return [row["display_name"] for row in Company.get_all(["display_name"], **kwargs)]

    def test_default_order_is_by_name_and_inactive_companies_are_left_out(self) -> None:
        self.assertEqual(self.names(), ["Acme Trading", "Café Müller GmbH", "Park Life Designs"])
        gone = self.make_company("Zed Gone")
        Company.remove(gone.pk)
        self.assertNotIn("Zed Gone", self.names())

    def test_search_by_name_ignores_case_accents_and_punctuation(self) -> None:
        self.assertEqual(self.names(search_key="PARK life"), ["Park Life Designs"])
        self.assertEqual(self.names(search_key="cafe muller"), ["Café Müller GmbH"])
        self.assertEqual(self.names(search_key="Café, Müller!"), ["Café Müller GmbH"])

    def test_search_by_domain_accepts_a_pasted_url(self) -> None:
        self.assertEqual(self.names(search_key="https://WWW.ParkLife.example.com/shop"), ["Park Life Designs"])
        self.assertEqual(self.names(search_key="cafemuller"), ["Café Müller GmbH"])

    def test_search_also_looks_at_aliases_and_returns_each_company_once(self) -> None:
        self.assertEqual(self.names(search_key="zephyr"), ["Acme Trading"])
        self.assertEqual(self.names(search_key="zephyr.example.org"), ["Acme Trading"])

    def test_a_search_that_normalizes_to_nothing_matches_nothing(self) -> None:
        self.assertEqual(self.names(search_key="###"), [])
        self.assertEqual(self.names(search_key="  ###  "), [])

    def test_a_blank_search_means_no_search(self) -> None:
        self.assertEqual(len(self.names(search_key="   ")), 3)
        self.assertEqual(len(self.names(search_key="")), 3)

    def test_filters_use_whitelisted_columns_only(self) -> None:
        self.assertEqual(self.names(filter_key="country_code", filter_value="US"), ["Acme Trading", "Park Life Designs"])
        self.assertEqual(self.names(filter_key="entity_kind", filter_value="BRAND"), ["Park Life Designs"])
        self.assertEqual(self.names(filter_key="owner_id", filter_value=str(self.sales.pk)), ["Acme Trading", "Park Life Designs"])
        for bad in ("display_name", "created_by_id", "display_name__contains", "pk; DROP TABLE company"):
            with self.subTest(key=bad), self.assertRaises(ValidationErrors):
                Company.get_all(["display_name"], filter_key=bad, filter_value="x")

    def test_is_active_filter_can_list_deactivated_companies(self) -> None:
        gone = self.make_company("Zed Gone")
        Company.remove(gone.pk)
        self.assertEqual(self.names(filter_key="is_active", filter_value="false"), ["Zed Gone"])

    def test_ordering_is_checked_against_the_columns(self) -> None:
        self.assertEqual(self.names(ordering="-display_name")[0], "Park Life Designs")
        self.assertEqual(self.names(ordering="country_code")[0], "Café Müller GmbH")
        for bad in ("password", "aliases__value", "-bogus", "display_name; DROP"):
            with self.subTest(ordering=bad), self.assertRaises(ValidationErrors):
                Company.get_all(["display_name"], ordering=bad)

    def test_creation_date_range(self) -> None:
        Company.objects.filter(pk=self.park.pk).update(created_at=at(2026, 1, 10))
        Company.objects.filter(pk=self.cafe.pk).update(created_at=at(2026, 2, 10))
        Company.objects.filter(pk=self.acme.pk).update(created_at=at(2026, 3, 10))
        self.assertEqual(self.names(from_date=at(2026, 2, 1), to_date=at(2026, 2, 28)), ["Café Müller GmbH"])
        self.assertEqual(self.names(from_date=at(2026, 2, 1)), ["Acme Trading", "Café Müller GmbH"])
        self.assertEqual(self.names(to_date=at(2026, 1, 31)), ["Park Life Designs"])

    def test_listing_is_one_query_even_when_searching_aliases(self) -> None:
        with self.assertNumQueries(1):
            Company.get_all(["company_id", "display_name", "country_code"])
        with self.assertNumQueries(1):
            Company.get_all(["company_id", "display_name"], search_key="zephyr")
