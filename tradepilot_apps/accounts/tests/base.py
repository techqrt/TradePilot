from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.models import User

# Obviously synthetic credentials for tests only.
PASSWORD = "correct-horse-battery-9"
WRONG_PASSWORD = "not-the-password-1"
GENERIC_FAILURE = "Invalid credentials"
AUTH_LOGGER = "tradepilot_apps.accounts.views.auth"
HIGH_LIMITS = {"login_ip": "1000/min", "login_email": "1000/min", "password_change": "1000/min", "register_ip": "1000/hour",
               "admin_login_ip": "1000/min", "admin_login_account": "1000/min",
               "password_forgot_ip": "1000/hour", "password_forgot_email": "1000/hour", "password_reset_ip": "1000/hour"}


class AuthTestCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user("sales@example.com", PASSWORD, name="Example Sales")

    def setUp(self) -> None:
        cache.clear()
        limits = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, HIGH_LIMITS)
        limits.start()
        self.addCleanup(limits.stop)
        self.client = APIClient()

    def login(self, email: str = "sales@example.com", password: str = PASSWORD, **extra):
        return self.client.post(reverse("auth-login"), {"email": email, "password": password}, format="json", **extra)

    def sign_in(self) -> dict:
        response = self.login()
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['accessToken']}")
        return data

    def post(self, name: str, payload: dict):
        return self.client.post(reverse(name), payload, format="json")
