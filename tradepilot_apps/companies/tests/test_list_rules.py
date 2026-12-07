"""Rules added with the S9 API: contacts belong to an active company, duplicate emails are found before the
database objects, and lists sort names without regard to letter case."""
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.exceptions import ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.tests.base import CompaniesTestCase

VALUES = ["display_name"]


class ContactsNeedAnActiveCompanyTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Acme")
        cls.contact = Contact.create(cls.company.pk, "Pat", cls.admin.pk)

    def test_a_contact_cannot_be_added_to_a_missing_or_deactivated_company(self) -> None:
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id), self.assertRaises(NotFoundError):
                Contact.create(company_id, "Sam", self.admin.pk)

    def test_deactivating_the_company_hides_its_contacts_everywhere(self) -> None:
        Company.remove(self.company.pk)
        self.assertIsNone(Contact.get(self.contact.pk, ["full_name"]))
        self.assertEqual(Contact.get_all(["full_name"]), [])
        with self.assertRaises(NotFoundError):
            Contact.update(self.contact.pk, {"full_name": "Pat 2"})
        with self.assertRaises(NotFoundError):
            Contact.remove(self.contact.pk)
        self.assertTrue(Contact.objects.get(pk=self.contact.pk).is_active)  # hidden, not deleted


class EmailInUseTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Acme")
        cls.other = cls.make_company("Other")
        cls.contact = Contact.create(cls.company.pk, "Pat", cls.admin.pk, email="pat@example.com")

    def test_found_in_any_letter_case_within_the_company(self) -> None:
        for email in ("pat@example.com", "  PAT@Example.COM "):
            with self.subTest(email=email):
                self.assertTrue(Contact.email_in_use(self.company.pk, email))

    def test_not_found_for_blank_other_company_other_address_or_itself(self) -> None:
        self.assertFalse(Contact.email_in_use(self.company.pk, None))
        self.assertFalse(Contact.email_in_use(self.company.pk, "  "))
        self.assertFalse(Contact.email_in_use(self.other.pk, "pat@example.com"))
        self.assertFalse(Contact.email_in_use(self.company.pk, "sam@example.com"))
        self.assertFalse(Contact.email_in_use(self.company.pk, "pat@example.com", exclude_id=self.contact.pk))

    def test_a_removed_contact_no_longer_holds_the_address(self) -> None:
        Contact.remove(self.contact.pk)
        self.assertFalse(Contact.email_in_use(self.company.pk, "pat@example.com"))


class ListOrderAndFilterTests(CompaniesTestCase):
    def test_company_names_sort_alphabetically_whatever_the_letter_case(self) -> None:
        for name in ("charlie", "Bravo", "alpha", "Delta"):
            self.make_company(name)
        names = lambda **kw: [row["display_name"] for row in Company.get_all(VALUES, **kw)]  # noqa: E731
        self.assertEqual(names(), ["alpha", "Bravo", "charlie", "Delta"])
        self.assertEqual(names(ordering="display_name"), ["alpha", "Bravo", "charlie", "Delta"])
        self.assertEqual(names(ordering="-display_name"), ["Delta", "charlie", "Bravo", "alpha"])

    def test_sorting_still_works_together_with_a_search(self) -> None:
        for name in ("beta home", "Alpha Home", "Gamma Other"):
            self.make_company(name)
        rows = Company.get_all(VALUES, search_key="home", ordering="-display_name")
        self.assertEqual([row["display_name"] for row in rows], ["beta home", "Alpha Home"])

    def test_contact_names_sort_alphabetically_whatever_the_letter_case(self) -> None:
        company = self.make_company("Acme")
        for name in ("charlie", "Bravo", "alpha"):
            Contact.create(company.pk, name, self.admin.pk)
        self.assertEqual([r["full_name"] for r in Contact.get_all(["full_name"])], ["alpha", "Bravo", "charlie"])

    def test_named_filters_combine_with_each_other_and_the_common_filter(self) -> None:
        self.make_company("UK One", country_code="GB", entity_kind="BRAND")
        self.make_company("UK Two", country_code="GB", entity_kind="COMPANY")
        self.make_company("US One", country_code="US", entity_kind="BRAND")
        both = Company.get_all(VALUES, named_filters={"country_code": "GB", "entity_kind": "BRAND"})
        self.assertEqual([r["display_name"] for r in both], ["UK One"])
        mixed = Company.get_all(VALUES, filter_key="entity_kind", filter_value="BRAND", named_filters={"country_code": None})
        self.assertEqual([r["display_name"] for r in mixed], ["UK One", "US One"])

    def test_a_named_filter_outside_the_allowed_columns_is_refused(self) -> None:
        for column in ("password", "merged_into_id", "created_at"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                Company.get_all(VALUES, named_filters={column: 1})
        with self.assertRaises(ValidationErrors):
            Contact.get_all(["full_name"], named_filters={"email": "a@example.com"})


class EditRightTests(CompaniesTestCase):
    """`assert_can_edit` on its own: the API also turns a deactivated user away at sign-in, this is the second layer."""

    def test_who_may_edit(self) -> None:
        other = User.objects.create_user("other@example.com", "correct-horse-battery-9", name="Other")
        manager = User.objects.create_user("mgr@example.com", "correct-horse-battery-9", name="Mgr", role=UserRole.MANAGER)
        for allowed in (self.sales.pk, other.pk, manager.pk, self.admin.pk):
            with self.subTest(allowed=allowed):
                assert_can_edit(allowed, created_by_id=self.sales.pk, owner_id=other.pk)
        for refused in (None, 999999):
            with self.subTest(refused=refused), self.assertRaises(ForbiddenError):
                assert_can_edit(refused, created_by_id=self.sales.pk, owner_id=other.pk)
        with self.assertRaises(ForbiddenError):
            assert_can_edit(other.pk, created_by_id=self.sales.pk, owner_id=None)

    def test_a_deactivated_user_loses_every_right_even_a_manager(self) -> None:
        gone = User.objects.create_user("gone@example.com", "correct-horse-battery-9", name="Gone", role=UserRole.ADMIN, is_active=False)
        with self.assertRaises(ForbiddenError):
            assert_can_edit(gone.pk, created_by_id=gone.pk, owner_id=gone.pk)
