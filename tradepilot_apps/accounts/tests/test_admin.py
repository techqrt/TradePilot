from django.test import TestCase
from django.urls import reverse

from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole

# Obviously synthetic credentials for tests only.
PASSWORD = "correct-horse-battery-9"


class AdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser("admin@example.com", PASSWORD, name="Admin")
        cls.sales = User.objects.create_user("sales@example.com", PASSWORD, name="Sales")

    def test_only_admin_role_can_open_the_admin_site(self) -> None:
        self.client.force_login(self.sales)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

    def test_admin_can_list_and_open_users(self) -> None:
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("admin:accounts_user_changelist")), "sales@example.com")
        self.assertEqual(self.client.get(reverse("admin:accounts_user_change", args=[self.sales.pk])).status_code, 200)

    def add_user(self, email: str, password: str):
        return self.client.post(
            reverse("admin:accounts_user_add"),
            {"email": email, "name": "Created", "role": UserRole.MANAGER, "usable_password": "true",
             "password1": password, "password2": password},
        )

    def test_admin_creates_a_user_with_an_argon2_hash_and_lowercase_email(self) -> None:
        self.client.force_login(self.admin)
        response = self.add_user("New.Manager@Example.com", "another-long-passphrase-7")
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        created = User.objects.get(email="new.manager@example.com")
        self.assertEqual(created.role, UserRole.MANAGER)
        self.assertTrue(created.password.startswith("argon2$"))

    def test_admin_rejects_weak_passwords(self) -> None:
        self.client.force_login(self.admin)
        for weak in ("short1", "12345678901", "password123"):
            with self.subTest(password=weak):
                response = self.add_user("weak@example.com", weak)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="weak@example.com").exists())

    def test_token_bookkeeping_is_read_only_in_the_admin(self) -> None:
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:accounts_issuedrefreshtoken_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:accounts_issuedrefreshtoken_add")).status_code, 403)
        self.assertEqual(IssuedRefreshToken.objects.count(), 0)
