from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase

CONTACT_LOGGER = "tradepilot_apps.companies.views.contact"
PRIVATE_NAME = "Priya Privatename"
PRIVATE_EMAIL = "priya.private@example.com"
PRIVATE_PHONE = "+44 7700 900123"
ENDPOINTS = [
    ("post", "companies-contact-create"), ("put", "companies-contact-update"), ("delete", "companies-contact-delete"),
    ("get", "companies-contact-get"), ("get", "companies-contact-get-all"),
]


class ContactApiTestCase(CompaniesApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = Company.create("Example Co", cls.admin.pk)
        cls.other_company = Company.create("Other Co", cls.admin.pk)

    def create(self, **fields):
        return self.post("companies-contact-create", {"company_id": self.company.pk, "full_name": "Pat Example", **fields})

    def update(self, contact: Contact, **fields):
        return self.put("companies-contact-update", {"contact_id": contact.pk, **fields})

    def contact(self, name: str = "Pat Example", company: Company | None = None, **fields) -> Contact:
        return self.make_contact(company or self.company, name, **fields)


class ContactAuthenticationTests(ContactApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for method, name in ENDPOINTS:
            with self.subTest(endpoint=name):
                response = getattr(self.client, method)(reverse(name))
                self.assertEqual(response.status_code, 401, response.content)


class CreateContactApiTests(ContactApiTestCase):
    def test_only_a_company_and_a_name_are_needed(self) -> None:
        with self.assertLogs(CONTACT_LOGGER, level="INFO"):
            response = self.create()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(response.json()["message"], "Contact created")
        self.assertEqual((data["companyId"], data["companyName"], data["fullName"]), (self.company.pk, "Example Co", "Pat Example"))
        self.assertEqual((data["dataOrigin"], data["verificationStatus"], data["doNotContact"]), ("USER_ENTERED", "USER_PROVIDED", False))
        self.assertEqual(data["createdById"], self.user.pk)
        for unset in ("email", "phone", "jobTitle", "seniority", "buyingRole", "preferredChannel", "confidence"):
            self.assertIsNone(data[unset], unset)

    def test_every_field_can_be_set(self) -> None:
        response = self.create(
            job_title="Head of Buying", seniority="DIRECTOR", department="PROCUREMENT", buying_role="ECONOMIC_BUYER",
            influence_level="HIGH", email=" Pat@Example.COM ", phone="+44 20 7946 0000",
            linkedin_url="https://www.linkedin.com/in/pat-example", preferred_channel="EMAIL", do_not_contact=True,
            external_ref="crm-9")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["jobTitle"], data["seniority"], data["department"], data["buyingRole"], data["influenceLevel"]),
                         ("Head of Buying", "DIRECTOR", "PROCUREMENT", "ECONOMIC_BUYER", "HIGH"))
        self.assertEqual((data["email"], data["preferredChannel"], data["doNotContact"], data["externalRef"]),
                         ("pat@example.com", "EMAIL", True, "crm-9"))

    def test_bad_input_is_a_400_that_names_the_field(self) -> None:
        cases = [
            ({"full_name": None}, "full_name"), ({"full_name": "  "}, "full_name"), ({"full_name": "x" * 256}, "full_name"),
            ({"email": "not-an-email"}, "email"), ({"phone": "1" * 51}, "phone"), ({"linkedin_url": "linkedin"}, "linkedin_url"),
            ({"seniority": "BOSS"}, "seniority"), ({"department": "X"}, "department"), ({"buying_role": "X"}, "buying_role"),
            ({"influence_level": "X"}, "influence_level"), ({"preferred_channel": "FAX"}, "preferred_channel"),
            ({"do_not_contact": "maybe"}, "do_not_contact"), ({"company_id": 0}, "company_id"), ({"company_id": None}, "company_id"),
        ]
        for fields, field in cases:
            with self.subTest(fields=fields):
                response = self.create(**fields)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, self.errors(response))
        self.assertFalse(Contact.objects.exists())

    def test_the_company_must_exist_and_be_active(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id):
                response = self.post("companies-contact-create", {"company_id": company_id, "full_name": "Pat"})
                self.assertEqual(response.status_code, 404, response.content)
        self.assertFalse(Contact.objects.exists())

    def test_the_same_email_cannot_be_added_twice_to_a_company(self) -> None:
        self.assertEqual(self.create(email="pat@example.com").status_code, 201)
        response = self.create(full_name="Someone Else", email="  PAT@example.com ")
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["message"], "A contact with this email already exists for this company")
        self.assertEqual(Contact.objects.count(), 1)

    def test_the_same_email_is_fine_in_another_company_or_after_the_first_is_removed(self) -> None:
        first = self.create(email="pat@example.com").json()["data"]
        other = self.post("companies-contact-create", {"company_id": self.other_company.pk, "full_name": "Pat", "email": "pat@example.com"})
        self.assertEqual(other.status_code, 201, other.content)
        self.delete("companies-contact-delete", contact_id=first["contactId"])
        self.assertEqual(self.create(email="pat@example.com").status_code, 201)

    def test_origin_status_and_creator_cannot_be_set_by_a_client(self) -> None:
        response = self.create(data_origin="APOLLO", verification_status="VERIFIED", confidence=100, created_by_id=self.manager.pk,
                               is_active=False, last_verified_at="2026-01-01T00:00:00Z")
        self.assertEqual(response.status_code, 201, response.content)
        contact = Contact.objects.get(pk=response.json()["data"]["contactId"])
        self.assertEqual((contact.data_origin, contact.verification_status, contact.confidence, contact.last_verified_at),
                         ("USER_ENTERED", "USER_PROVIDED", None, None))
        self.assertEqual((contact.created_by_id, contact.is_active), (self.user.pk, True))

    def test_blank_optional_text_is_stored_as_unknown(self) -> None:
        data = self.create(job_title="", phone="  ", email="", linkedin_url="").json()["data"]
        for unset in ("jobTitle", "phone", "email", "linkedinUrl"):
            self.assertIsNone(data[unset], unset)

    def test_personal_data_never_reaches_the_log(self) -> None:
        with self.assertLogs(CONTACT_LOGGER, level="INFO") as logs:
            self.create(full_name=PRIVATE_NAME, email=PRIVATE_EMAIL, phone=PRIVATE_PHONE)
        text = " ".join(logs.output)
        self.assertIn("contact_id=", text)
        for private in (PRIVATE_NAME, PRIVATE_EMAIL, PRIVATE_PHONE, "Priya"):
            self.assertNotIn(private, text)

    def test_the_activity_log_has_field_names_and_no_values(self) -> None:
        response = self.create(full_name=PRIVATE_NAME, email=PRIVATE_EMAIL, phone=PRIVATE_PHONE)
        entry = ActivityLog.objects.get(model="Contact", action="Create")
        self.assertEqual((entry.user_id, entry.end_point), (self.user.pk, "/api/v1/companies/contact/create/"))
        self.assertEqual(entry.details["id"], response.json()["data"]["contactId"])
        for private in (PRIVATE_NAME, PRIVATE_EMAIL, PRIVATE_PHONE):
            self.assertNotIn(private, str(entry.details))


class GetContactApiTests(ContactApiTestCase):
    def test_a_contact_is_returned_in_camel_case(self) -> None:
        contact = self.contact(email="pat@example.com", seniority="DIRECTOR")
        response = self.get("companies-contact-get", contact_id=contact.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["contactId"], data["fullName"], data["email"], data["seniority"]),
                         (contact.pk, "Pat Example", "pat@example.com", "DIRECTOR"))
        self.assertEqual(data["companyName"], "Example Co")
        self.assertEqual(response.json()["message"], "Contact fetched")

    def test_values_selects_the_fields(self) -> None:
        contact = self.contact(email="pat@example.com")
        response = self.get("companies-contact-get", contact_id=contact.pk, values="fullName,email")
        self.assertEqual(response.json()["data"], {"fullName": "Pat Example", "email": "pat@example.com"})
        for values in ("isActive", "created_by", "full_name"):
            with self.subTest(values=values):
                self.assertEqual(self.get("companies-contact-get", contact_id=contact.pk, values=values).status_code, 400)

    def test_an_unknown_or_deactivated_contact_is_a_404(self) -> None:
        gone = self.contact("Gone")
        Contact.remove(gone.pk)
        for contact_id in (999999, gone.pk):
            with self.subTest(contact_id=contact_id):
                response = self.get("companies-contact-get", contact_id=contact_id)
                self.assertEqual(response.status_code, 404, response.content)
                self.assertEqual(response.json()["message"], "Contact not found")

    def test_the_id_is_required(self) -> None:
        for params in ({}, {"contact_id": "abc"}, {"contact_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("companies-contact-get", **params).status_code, 400)


class ListContactsApiTests(ContactApiTestCase):
    def names(self, response) -> list[str]:
        return [row["fullName"] for row in response.json()["data"]["data"]]

    def test_an_empty_list_is_one_empty_page(self) -> None:
        response = self.get("companies-contact-get-all")
        self.assertEqual(response.json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_contacts_come_back_alphabetically_with_paging(self) -> None:
        for name in ("Charlie", "alpha", "Bravo"):
            self.contact(name)
        first = self.get("companies-contact-get-all", limit=2)
        self.assertEqual(self.names(first), ["alpha", "Bravo"])
        self.assertEqual((first.json()["data"]["totalPage"], first.json()["data"]["totalCount"]), (2, 3))
        self.assertIn("page_num=2", first.json()["data"]["nextPageUrl"])
        self.assertEqual(self.names(self.get("companies-contact-get-all", limit=2, page_num=2)), ["Charlie"])
        self.assertEqual(self.get("companies-contact-get-all", limit=2, page_num=3).status_code, 400)

    def test_a_company_page_lists_only_its_own_contacts(self) -> None:
        self.contact("Ours")
        self.contact("Theirs", company=self.other_company)
        self.assertEqual(self.names(self.get("companies-contact-get-all", company_id=self.company.pk)), ["Ours"])
        self.assertEqual(self.get("companies-contact-get-all", company_id="").status_code, 400)
        self.assertEqual(self.names(self.get("companies-contact-get-all")), ["Ours", "Theirs"])
        self.assertEqual(self.get("companies-contact-get-all", company_id=999999).status_code, 404)
        self.assertEqual(self.get("companies-contact-get-all", company_id="x").status_code, 400)

    def test_search_filter_and_sort(self) -> None:
        self.contact("Anna Buyer", seniority="DIRECTOR", buying_role="ECONOMIC_BUYER")
        self.contact("Ben Buyer", seniority="MANAGER")
        self.contact("Cara Other", seniority="DIRECTOR")
        self.assertEqual(self.names(self.get("companies-contact-get-all", search_key="BUYER")), ["Anna Buyer", "Ben Buyer"])
        self.assertEqual(self.names(self.get("companies-contact-get-all", filter_key="seniority", filter_value="DIRECTOR")),
                         ["Anna Buyer", "Cara Other"])
        self.assertEqual(self.names(self.get("companies-contact-get-all", filter_key="buyingRole", filter_value="ECONOMIC_BUYER")), ["Anna Buyer"])
        self.assertEqual(self.names(self.get("companies-contact-get-all", sort_by="fullName", sort_order="desc")),
                         ["Cara Other", "Ben Buyer", "Anna Buyer"])
        for key in ("isActive", "createdById", "password", "companyName"):
            with self.subTest(key=key):
                self.assertEqual(self.get("companies-contact-get-all", filter_key=key, filter_value="x").status_code, 400)
        self.assertEqual(self.get("companies-contact-get-all", sort_by="nope").status_code, 400)

    def test_a_deactivated_contact_is_never_listed(self) -> None:
        self.contact("Kept")
        Contact.remove(self.contact("Gone").pk)
        response = self.get("companies-contact-get-all")
        self.assertEqual((self.names(response), response.json()["data"]["totalCount"]), (["Kept"], 1))

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        for number in range(3):
            self.contact(f"Small {number}")
        with CaptureQueriesContext(connection) as small:
            self.get("companies-contact-get-all")
        for number in range(12):
            self.contact(f"Large {number}")
        with CaptureQueriesContext(connection) as large:
            self.get("companies-contact-get-all", limit=50)
        self.assertEqual(len(small), len(large))


class UpdateContactApiTests(ContactApiTestCase):
    def test_only_the_sent_fields_change(self) -> None:
        contact = self.contact(email="pat@example.com", job_title="Buyer")
        with self.assertLogs(CONTACT_LOGGER, level="INFO") as logs:
            response = self.update(contact, full_name="Patricia Example", seniority="VP")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["fullName"], data["seniority"], data["email"], data["jobTitle"]),
                         ("Patricia Example", "VP", "pat@example.com", "Buyer"))
        self.assertNotIn("Patricia", " ".join(logs.output))

    def test_a_field_sent_as_null_or_blank_is_cleared(self) -> None:
        contact = self.contact(email="pat@example.com", phone="123", job_title="Buyer", seniority="VP")
        data = self.update(contact, email=None, phone="", job_title=None, seniority=None).json()["data"]
        for cleared in ("email", "phone", "jobTitle", "seniority"):
            self.assertIsNone(data[cleared], cleared)

    def test_the_name_cannot_be_cleared(self) -> None:
        contact = self.contact()
        for name in (None, "", "  "):
            with self.subTest(name=name):
                self.assertEqual(self.update(contact, full_name=name).status_code, 400)

    def test_an_update_that_changes_nothing_is_refused(self) -> None:
        self.assertEqual(self.update(self.contact()).status_code, 400)

    def test_a_contact_cannot_move_to_another_company(self) -> None:
        contact = self.contact()
        response = self.update(contact, full_name="Pat", company_id=self.other_company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Contact.objects.get(pk=contact.pk).company_id, self.company.pk)

    def test_origin_and_status_are_ignored(self) -> None:
        contact = self.contact()
        self.update(contact, full_name="Pat 2", data_origin="APOLLO", verification_status="VERIFIED", confidence=100, is_active=False)
        contact.refresh_from_db()
        self.assertEqual((contact.data_origin, contact.verification_status, contact.confidence, contact.is_active),
                         ("USER_ENTERED", "USER_PROVIDED", None, True))

    def test_the_email_stays_unique_within_the_company(self) -> None:
        self.contact("First", email="first@example.com")
        second = self.contact("Second", email="second@example.com")
        clash = self.update(second, email="FIRST@example.com")
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.json()["message"], "A contact with this email already exists for this company")
        self.assertEqual(self.update(second, email="second@example.com").status_code, 200)  # its own address is fine
        self.assertEqual(self.update(second, email="third@example.com").status_code, 200)

    def test_an_unknown_or_deactivated_contact_is_a_404(self) -> None:
        gone = self.contact("Gone")
        Contact.remove(gone.pk)
        self.assertEqual(self.put("companies-contact-update", {"contact_id": 999999, "full_name": "x"}).status_code, 404)
        self.assertEqual(self.update(gone, full_name="x").status_code, 404)

    def test_only_the_creator_the_companys_sales_owner_a_manager_or_an_admin_can_update(self) -> None:
        contact = self.contact()  # added by self.user; the company has no owner
        self.sign_in_as("other.sales@example.com")
        response = self.update(contact, full_name="Renamed")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(Contact.objects.get(pk=contact.pk).full_name, "Pat Example")
        for email in ("manager@example.com", "admin@example.com", "sales@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                self.assertEqual(self.update(contact, full_name=f"By {email}").status_code, 200)

    def test_the_sales_owner_of_the_company_can_update_its_contacts(self) -> None:
        company = self.make_company("Owned", owner_id=self.other_sales.pk)
        contact = self.make_contact(company)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(contact, job_title="Buyer").status_code, 200)

    def test_a_stranger_learns_nothing_about_other_contacts_email_addresses(self) -> None:
        self.contact("First", email="first@example.com")
        second = self.contact("Second", email="second@example.com")
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(second, email="first@example.com").status_code, 403)

    def test_a_missing_contact_is_a_404_for_everyone(self) -> None:
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.put("companies-contact-update", {"contact_id": 999999, "full_name": "x"}).status_code, 404)

    def test_the_activity_log_has_field_names_and_no_values(self) -> None:
        contact = self.contact()
        self.update(contact, email=PRIVATE_EMAIL, phone=PRIVATE_PHONE)
        entry = ActivityLog.objects.get(model="Contact", action="Update")
        self.assertEqual(sorted(entry.details["fields"]), ["email", "phone"])
        for private in (PRIVATE_EMAIL, PRIVATE_PHONE):
            self.assertNotIn(private, str(entry.details))


class DeleteContactApiTests(ContactApiTestCase):
    def test_the_person_who_added_a_contact_can_remove_it(self) -> None:
        contact = self.contact()
        with self.assertLogs(CONTACT_LOGGER, level="INFO"):
            response = self.delete("companies-contact-delete", contact_id=contact.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"status": True, "message": "Contact deleted"})
        self.assertFalse(Contact.objects.get(pk=contact.pk).is_active)
        self.assertEqual(self.get("companies-contact-get", contact_id=contact.pk).status_code, 404)

    def test_the_log_names_the_ids_and_never_the_person(self) -> None:
        contact = self.contact(PRIVATE_NAME, email=PRIVATE_EMAIL, phone=PRIVATE_PHONE)
        with self.assertLogs(CONTACT_LOGGER, level="INFO") as logs:
            self.delete("companies-contact-delete", contact_id=contact.pk)
        text = " ".join(logs.output)
        self.assertIn(f"contact_id={contact.pk}", text)
        for private in (PRIVATE_NAME, PRIVATE_EMAIL, PRIVATE_PHONE, "email="):
            self.assertNotIn(private, text)

    def test_someone_else_cannot_but_a_manager_or_admin_can(self) -> None:
        contact = self.contact()
        self.sign_in_as("other.sales@example.com")
        response = self.delete("companies-contact-delete", contact_id=contact.pk)
        self.assertEqual(response.status_code, 403, response.content)
        self.assertTrue(Contact.objects.get(pk=contact.pk).is_active)
        for email in ("manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                again = self.contact(f"Another {email}")
                self.sign_in_as(email)
                self.assertEqual(self.delete("companies-contact-delete", contact_id=again.pk).status_code, 200)

    def test_deleting_twice_or_deleting_nothing(self) -> None:
        contact = self.contact()
        self.assertEqual(self.delete("companies-contact-delete", contact_id=contact.pk).status_code, 200)
        self.assertEqual(self.delete("companies-contact-delete", contact_id=contact.pk).status_code, 404)
        self.assertEqual(self.delete("companies-contact-delete", contact_id=999999).status_code, 404)
        self.assertEqual(self.delete("companies-contact-delete").status_code, 400)
