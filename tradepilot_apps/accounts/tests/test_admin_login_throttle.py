from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.tests.base import HIGH_LIMITS, PASSWORD, WRONG_PASSWORD

LIMITS = {**HIGH_LIMITS, "admin_login_ip": "4/min", "admin_login_account": "3/min"}
THROTTLE_LOGGER = "tradepilot_apps.accounts.middleware"


class AdminLoginThrottleTests(TestCase):
    """The admin site signs people in with the same passwords as the API, so it needs the same brake on guessing."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser("admin@example.com", PASSWORD, name="Admin")
        User.objects.create_user("sales@example.com", PASSWORD, name="Sales")

    def setUp(self) -> None:
        cache.clear()
        limits = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, LIMITS)
        limits.start()
        self.addCleanup(limits.stop)
        self.client = Client()
        self.url = reverse("admin:login")

    def attempt(self, email: str, password: str = WRONG_PASSWORD, address: str = "10.0.0.1"):
        return self.client.post(self.url, {"username": email, "password": password, "next": "/admin/"}, REMOTE_ADDR=address)

    def test_repeated_guesses_against_one_account_are_stopped_even_from_new_addresses(self) -> None:
        for number in range(3):
            self.assertEqual(self.attempt("admin@example.com", address=f"10.0.1.{number}").status_code, 200)  # the form again
        blocked = self.attempt("admin@example.com", address="10.0.1.99")
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked["Retry-After"]), 0)

    def test_the_right_password_is_refused_while_the_account_is_throttled(self) -> None:
        for _ in range(3):
            self.attempt("admin@example.com")
        self.assertEqual(self.attempt("admin@example.com", PASSWORD, address="10.0.2.1").status_code, 429)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)  # still signed out

    def test_repeated_guesses_from_one_address_are_stopped_whichever_account_they_name(self) -> None:
        for number in range(4):
            self.assertEqual(self.attempt(f"nobody{number}@example.com", address="10.0.3.1").status_code, 200)
        self.assertEqual(self.attempt("someone.else@example.com", address="10.0.3.1").status_code, 429)
        self.assertEqual(self.attempt("someone.else@example.com", address="10.0.3.2").status_code, 200)  # another address is fine

    def test_the_account_is_counted_whatever_the_case_or_spaces(self) -> None:
        for email in ("admin@example.com", "ADMIN@example.com", "  Admin@Example.com "):
            self.attempt(email)
        self.assertEqual(self.attempt("admin@example.com", address="10.0.4.1").status_code, 429)

    def test_a_forwarded_for_header_does_not_buy_more_attempts(self) -> None:
        for number in range(4):
            self.client.post(self.url, {"username": f"x{number}@example.com", "password": "p"}, REMOTE_ADDR="10.0.5.1", HTTP_X_FORWARDED_FOR=f"1.2.3.{number}")
        response = self.client.post(self.url, {"username": "y@example.com", "password": "p"}, REMOTE_ADDR="10.0.5.1", HTTP_X_FORWARDED_FOR="9.9.9.9")
        self.assertEqual(response.status_code, 429)

    def test_a_normal_sign_in_works_and_looking_at_the_form_is_never_counted(self) -> None:
        for _ in range(10):
            self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.attempt("admin@example.com", PASSWORD)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)

    def test_other_admin_pages_are_not_counted(self) -> None:
        self.client.force_login(self.admin)
        for _ in range(10):
            self.assertEqual(self.client.post(reverse("admin:accounts_user_changelist"), {}, REMOTE_ADDR="10.0.6.1").status_code, 200)

    def test_a_throttled_attempt_is_logged_without_the_account_name(self) -> None:
        for _ in range(3):
            self.attempt("admin@example.com")
        with self.assertLogs(THROTTLE_LOGGER, level="WARNING") as logged:
            self.attempt("admin@example.com")
        self.assertNotIn("admin@example.com", " ".join(logged.output))


class AdminLoginConfiguredLimitTests(SimpleTestCase):
    """Apart from the class above, which swaps the limits for small ones, so the real settings can be read."""

    def test_the_configured_limits_are_the_same_as_the_apis(self) -> None:
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        self.assertEqual((rates["admin_login_ip"], rates["admin_login_account"]), (rates["login_ip"], rates["login_email"]))
        self.assertEqual((rates["admin_login_ip"], rates["admin_login_account"]), ("10/min", "5/min"))
