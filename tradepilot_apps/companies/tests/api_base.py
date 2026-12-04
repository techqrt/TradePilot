from urllib.parse import urlencode

from django.urls import reverse

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.accounts.tests.base import PASSWORD, AuthTestCase
from tradepilot_apps.companies.models import Company, Contact


class CompaniesApiTestCase(AuthTestCase):
    """Signed-in API tests for companies and contacts. `self.user` (SALES) is signed in by default."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.manager = User.objects.create_user("manager@example.com", PASSWORD, name="Manager", role=UserRole.MANAGER)
        cls.other_sales = User.objects.create_user("other.sales@example.com", PASSWORD, name="Other Sales")

    def setUp(self) -> None:
        super().setUp()
        self.sign_in()

    def sign_in_as(self, email: str) -> None:
        response = self.login(email=email)
        self.assertEqual(response.status_code, 200, response.content)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['data']['accessToken']}")

    def sign_out(self) -> None:
        self.client.credentials()

    # ---- requests ----

    def get(self, name: str, **params):
        return self.client.get(reverse(name), params)

    def post(self, name: str, payload: dict | None = None):
        return self.client.post(reverse(name), payload or {}, format="json")

    def put(self, name: str, payload: dict | None = None):
        return self.client.put(reverse(name), payload or {}, format="json")

    def delete(self, name: str, **params):
        return self.client.delete(f"{reverse(name)}?{urlencode(params)}")  # a DELETE takes its parameters from the address

    # ---- rows ----

    def make_company(self, name: str = "Example Co", **fields) -> Company:
        return Company.create(name, self.user.pk, **fields)

    def make_contact(self, company: Company, name: str = "Pat Example", created_by: User | None = None, **fields) -> Contact:
        return Contact.create(company.pk, name, (created_by or self.user).pk, **fields)

    def errors(self, response) -> str:
        """The error part of a 400 as text, to look for a field name in."""
        return str(response.json().get("error"))
