from django.urls import reverse

from tradepilot_apps.companies.models import Company, Contact, DataOrigin
from tradepilot_apps.companies.tests.base import CompaniesTestCase

ADMIN_PAGES = (
    "company", "companyalias", "legalentity", "companylegalentity", "legalentityrelationship",
    "companyrelationship", "contact",
)


class CompaniesAdminTests(CompaniesTestCase):
    def test_admin_can_open_every_list_and_add_page(self) -> None:
        self.client.force_login(self.admin)
        for model in ADMIN_PAGES:
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:companies_{model}_changelist")).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:companies_{model}_add")).status_code, 200)

    def test_non_admin_users_are_sent_to_the_login_page(self) -> None:
        self.client.force_login(self.sales)
        response = self.client.get(reverse("admin:companies_company_changelist"))
        self.assertEqual(response.status_code, 302)

    def test_adding_a_company_records_who_created_it_and_normalizes_it(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:companies_company_add"),
            {"display_name": "Café Müller", "entity_kind": "UNRESOLVED", "primary_domain": "https://WWW.Example.com/x",
             "country_code": "de", "is_active": "on"},
        )
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        company = Company.objects.get(display_name="Café Müller")
        self.assertEqual(company.created_by, self.admin)
        self.assertEqual((company.normalized_name, company.primary_domain, company.country_code), ("cafe muller", "example.com", "DE"))

    def test_system_written_company_columns_cannot_be_set_in_the_admin(self) -> None:
        self.client.force_login(self.admin)
        self.client.post(
            reverse("admin:companies_company_add"),
            {"display_name": "Sneaky", "entity_kind": "UNRESOLVED", "identity_confidence": "99",
             "merged_into": str(self.make_company("Target").pk), "is_active": "on"},
        )
        company = Company.objects.get(display_name="Sneaky")
        self.assertIsNone(company.identity_confidence)
        self.assertIsNone(company.merged_into)

    def test_an_invalid_domain_is_rejected_with_a_form_error(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:companies_company_add"),
            {"display_name": "Bad Domain", "entity_kind": "UNRESOLVED", "primary_domain": "not a domain", "is_active": "on"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Company.objects.filter(display_name="Bad Domain").exists())

    def test_companies_and_contacts_cannot_be_deleted_in_the_admin(self) -> None:
        company = self.make_company()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:companies_company_delete", args=[company.pk])).status_code, 403)
        self.assertTrue(Company.objects.filter(pk=company.pk).exists())

    def test_the_admin_cannot_mark_a_contact_verified_without_evidence(self) -> None:
        company = self.make_company()
        self.client.force_login(self.admin)
        payload = {"company": str(company.pk), "full_name": "Example Buyer", "data_origin": DataOrigin.USER_ENTERED,
                   "verification_status": "VERIFIED", "is_active": "on"}
        response = self.client.post(reverse("admin:companies_contact_add"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Contact.objects.exists())
        payload["verification_status"] = "USER_PROVIDED"
        self.assertEqual(self.client.post(reverse("admin:companies_contact_add"), payload).status_code, 302)
        self.assertEqual(Contact.objects.get().created_by, self.admin)

    def test_the_contact_list_does_not_show_email_or_phone(self) -> None:
        company = self.make_company()
        Contact.create(company.pk, "Example Buyer", self.admin.pk, email="buyer@example.com", phone="+10000000000")
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin:companies_contact_changelist")).content.decode()
        self.assertIn("Example Buyer", page)
        self.assertNotIn("buyer@example.com", page)
        self.assertNotIn("+10000000000", page)
