import time
from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ValidationErrors
from tradepilot_apps.companies.models import Contact, DataOrigin
from tradepilot_apps.companies.tests.base import CompaniesTestCase, at
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_definition, make_verified_claim


class ContactModelTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Acme")
        cls.other = cls.make_company("Other")

    def make(self, name: str = "Example Buyer", **fields) -> Contact:
        return Contact.create(self.company.pk, name, self.admin.pk, **fields)

    def test_defaults_and_timestamps(self) -> None:
        contact = self.make()
        self.assertTrue(contact.is_active)
        self.assertFalse(contact.do_not_contact)
        self.assertEqual(contact.data_origin, DataOrigin.USER_ENTERED)
        for column in ("email", "phone", "linkedin_url", "seniority", "buying_role", "preferred_channel"):
            self.assertIsNone(getattr(contact, column), column)
        self.assertIsNotNone(contact.created_at)
        self.assertIsNotNone(contact.updated_at)

    def test_a_typed_in_contact_is_user_provided_and_found_ones_start_unverified(self) -> None:
        self.assertEqual(self.make("Typed").verification_status, "USER_PROVIDED")
        for origin in (DataOrigin.APOLLO, DataOrigin.PUBLIC_WEB):
            self.assertEqual(self.make(origin, data_origin=origin).verification_status, "UNVERIFIED")

    def test_values_are_cleaned_on_save(self) -> None:
        contact = self.make("  Example Buyer ", email="  Buyer@Example.COM ", phone="  ", job_title="", linkedin_url=" ")
        self.assertEqual(contact.full_name, "Example Buyer")
        self.assertEqual(contact.email, "buyer@example.com")
        self.assertIsNone(contact.phone)
        self.assertIsNone(contact.job_title)
        self.assertIsNone(contact.linkedin_url)

    def test_str_shows_the_name_only(self) -> None:
        contact = self.make(email="buyer@example.com", phone="+10000000000")
        self.assertEqual(str(contact), "Example Buyer")
        self.assertNotIn("buyer@example.com", repr(str(contact)) + str(contact))

    def test_one_email_per_company_whatever_the_case(self) -> None:
        self.make(email="buyer@example.com")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make("Someone Else", email="BUYER@example.com")

    def test_same_email_is_fine_in_another_company(self) -> None:
        self.make(email="buyer@example.com")
        Contact.create(self.other.pk, "Example Buyer", self.admin.pk, email="buyer@example.com")

    def test_many_contacts_may_have_no_email(self) -> None:
        for number in range(3):
            self.make(f"No Email {number}")
            self.make(f"Blank Email {number}", email="")
        self.assertEqual(Contact.objects.filter(email__isnull=True).count(), 6)

    def test_a_deactivated_contact_does_not_block_the_same_email(self) -> None:
        first = self.make(email="buyer@example.com")
        Contact.remove(first.pk)
        replacement = self.make("Replacement", email="buyer@example.com")
        self.assertTrue(replacement.is_active)
        with self.assertRaises(IntegrityError), transaction.atomic():  # bringing the old one back would clash
            first.is_active = True
            first.save()

    def test_confidence_is_bounded(self) -> None:
        contact = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Contact.objects.filter(pk=contact.pk).update(confidence=101)

    def test_verified_needs_a_linked_verified_claim(self) -> None:
        contact = self.make()
        contact.verification_status = "VERIFIED"
        with self.assertRaises(BusinessRuleError):
            contact.save()
        link(contact, make_claim(self.company, FieldDefinition.get_live("people.contact_person") or make_definition("people.contact_person"),
                                 "x", status="INFERRED", source_type="NEWS_PRESS"))
        with self.assertRaises(BusinessRuleError):  # an inferred claim is not enough
            contact.save()
        link(contact, make_verified_claim(self.company))
        contact.save()
        contact.refresh_from_db()
        self.assertEqual(contact.verification_status, "VERIFIED")


class ContactDataAccessTests(CompaniesTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = cls.make_company("Acme")
        cls.other = cls.make_company("Other")
        cls.alice = Contact.create(cls.company.pk, "Alice Buyer", cls.admin.pk, buying_role="ECONOMIC_BUYER", email="alice@example.com")
        cls.bob = Contact.create(cls.company.pk, "Bob Sourcing", cls.admin.pk, department="SOURCING", do_not_contact=True)
        cls.carol = Contact.create(cls.other.pk, "Carol Elsewhere", cls.admin.pk)

    def names(self, **kwargs) -> list[str]:
        return [row["full_name"] for row in Contact.get_all(["full_name"], **kwargs)]

    def test_create_refuses_system_and_unknown_columns(self) -> None:
        for column in ("is_active", "verification_status", "confidence", "created_by_id", "bogus"):
            with self.subTest(column=column), self.assertRaises((ValidationErrors, TypeError)):
                Contact.create(self.company.pk, "X", self.admin.pk, **{column: 1})

    def test_update_changes_only_given_columns_and_can_clear_optional_ones(self) -> None:
        updated = Contact.update(self.alice.pk, {"job_title": "Head of Buying"})
        self.assertEqual((updated.job_title, updated.email), ("Head of Buying", "alice@example.com"))
        cleared = Contact.update(self.alice.pk, {"email": None, "buying_role": None})
        self.assertIsNone(cleared.email)
        self.assertIsNone(Contact.objects.get(pk=self.alice.pk).buying_role)

    def test_update_cannot_clear_the_name_or_move_the_contact(self) -> None:
        with self.assertRaises(ValidationErrors):
            Contact.update(self.alice.pk, {"full_name": None})
        for column in ("company_id", "is_active", "data_origin", "verification_status"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                Contact.update(self.alice.pk, {column: 1})

    def test_update_refreshes_updated_at(self) -> None:
        before = Contact.objects.get(pk=self.bob.pk).updated_at
        time.sleep(0.01)
        Contact.update(self.bob.pk, {"job_title": "Buyer"})
        self.assertGreater(Contact.objects.get(pk=self.bob.pk).updated_at, before)

    def test_remove_is_a_soft_delete_and_the_row_stays(self) -> None:
        Contact.remove(self.bob.pk)
        self.assertTrue(Contact.objects.filter(pk=self.bob.pk, is_active=False).exists())
        self.assertIsNone(Contact.get(self.bob.pk, ["full_name"]))
        self.assertNotIn("Bob Sourcing", self.names())
        with self.assertRaises(NotFoundError):
            Contact.remove(self.bob.pk)
        with self.assertRaises(NotFoundError):
            Contact.update(self.bob.pk, {"job_title": "x"})

    def test_listing_by_company(self) -> None:
        self.assertEqual(self.names(company_id=self.company.pk), ["Alice Buyer", "Bob Sourcing"])
        self.assertEqual(self.names(company_id=self.other.pk), ["Carol Elsewhere"])

    def test_search_and_filters(self) -> None:
        self.assertEqual(self.names(search_key="  ALICE "), ["Alice Buyer"])
        self.assertEqual(self.names(filter_key="department", filter_value="SOURCING"), ["Bob Sourcing"])
        self.assertEqual(self.names(filter_key="do_not_contact", filter_value="true"), ["Bob Sourcing"])
        self.assertEqual(self.names(filter_key="buying_role", filter_value="ECONOMIC_BUYER"), ["Alice Buyer"])

    def test_filter_and_order_columns_are_whitelisted(self) -> None:
        for key in ("email", "full_name", "phone", "company__display_name"):
            with self.subTest(key=key), self.assertRaises(ValidationErrors):
                Contact.get_all(["full_name"], filter_key=key, filter_value="x")
        with self.assertRaises(ValidationErrors):
            Contact.get_all(["full_name"], ordering="password")
        self.assertEqual(self.names(ordering="-full_name"), ["Carol Elsewhere", "Bob Sourcing", "Alice Buyer"])

    def test_creation_date_range(self) -> None:
        Contact.objects.filter(pk=self.alice.pk).update(created_at=at(2026, 1, 5))
        Contact.objects.filter(pk=self.bob.pk).update(created_at=at(2026, 2, 5))
        Contact.objects.filter(pk=self.carol.pk).update(created_at=at(2026, 3, 5))
        self.assertEqual(self.names(from_date=at(2026, 2, 1), to_date=at(2026, 2, 28)), ["Bob Sourcing"])

    def test_listing_is_one_query(self) -> None:
        with self.assertNumQueries(1):
            Contact.get_all(["contact_id", "full_name", "company_id"], company_id=self.company.pk, search_key="a")
