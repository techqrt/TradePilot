import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.dataclasses.request.create.login import Login
from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.tokens import TrackedRefreshToken

# Obviously synthetic credentials for tests only.
PASSWORD = "correct-horse-battery-9"
WRONG_PASSWORD = "not-the-password-1"
GENERIC_FAILURE = "Invalid credentials"
AUTH_LOGGER = "tradepilot_apps.accounts.views.auth"
HIGH_LIMITS = {"login_ip": "1000/min", "login_email": "1000/min"}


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


class LoginTests(AuthTestCase):
    def test_login_returns_tokens_and_the_user_in_camel_case(self) -> None:
        response = self.login(email="  SALES@Example.com ")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["status"])
        data = body["data"]
        self.assertEqual(data["tokenType"], "Bearer")
        self.assertTrue(data["accessToken"] and data["refreshToken"])
        self.assertEqual(data["expiresIn"], 30 * 60)
        self.assertEqual(data["user"]["email"], "sales@example.com")
        self.assertEqual(data["user"]["role"], "SALES")
        self.assertTrue(data["user"]["isActive"])

    def test_response_never_contains_password_or_hash(self) -> None:
        text = self.login().content.decode()
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("argon2", text)
        self.assertNotIn("password", text.lower())

    def test_login_records_last_login(self) -> None:
        self.assertIsNone(User.objects.get(pk=self.user.pk).last_login)
        self.login()
        self.assertIsNotNone(User.objects.get(pk=self.user.pk).last_login)

    def test_failures_are_identical_for_wrong_password_unknown_email_and_inactive_user(self) -> None:
        User.objects.create_user("inactive@example.com", PASSWORD, name="Off", is_active=False)
        attempts = [
            ("sales@example.com", WRONG_PASSWORD),
            ("nobody@example.com", PASSWORD),
            ("inactive@example.com", PASSWORD),
        ]
        bodies = []
        for email, password in attempts:
            with self.assertLogs(AUTH_LOGGER, level="WARNING"):
                response = self.login(email=email, password=password)
            self.assertEqual(response.status_code, 401)
            self.assertIn("Bearer", response["WWW-Authenticate"])
            bodies.append(response.json())
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[1], bodies[2])
        self.assertFalse(bodies[0]["status"])
        self.assertEqual(bodies[0]["error"], [GENERIC_FAILURE])

    def test_failed_login_logs_neither_email_nor_password(self) -> None:
        with self.assertLogs(AUTH_LOGGER, level="WARNING") as logged:
            self.login(password=WRONG_PASSWORD)
        text = "\n".join(logged.output)
        self.assertNotIn(WRONG_PASSWORD, text)
        self.assertNotIn("sales@example.com", text)

    def test_invalid_input_is_a_400_validation_error(self) -> None:
        bad_payloads = [{}, {"email": "sales@example.com"}, {"email": "not-an-email", "password": "x"},
                        {"email": "sales@example.com", "password": "x" * 129}]
        for payload in bad_payloads:
            with self.subTest(payload=list(payload)):
                response = self.client.post(reverse("auth-login"), payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["message"], "Validation Error")

    def test_a_bad_authorization_header_does_not_block_login(self) -> None:
        response = self.login(HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(response.status_code, 200)

    def test_login_dataclass_hides_the_password_in_its_repr(self) -> None:
        self.assertNotIn(PASSWORD, repr(Login(email="sales@example.com", password=PASSWORD)))

    def test_only_a_token_id_is_stored_never_the_token(self) -> None:
        data = self.login().json()["data"]
        jti = TrackedRefreshToken(data["refreshToken"])["jti"]
        self.assertTrue(IssuedRefreshToken.objects.filter(jti=jti, user=self.user).exists())
        stored = repr(list(IssuedRefreshToken.objects.values()))
        self.assertNotIn(data["refreshToken"], stored)
        self.assertNotIn(data["accessToken"], stored)


class ThrottleTests(AuthTestCase):
    def limits(self, **rates: str):
        patcher = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, rates)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_account_is_limited_whatever_the_address(self) -> None:
        self.limits(login_email="2/min")
        for attempt in range(2):
            response = self.login(password=WRONG_PASSWORD, REMOTE_ADDR=f"10.0.0.{attempt + 1}")
            self.assertEqual(response.status_code, 401)
        blocked = self.login(password=WRONG_PASSWORD, REMOTE_ADDR="10.0.0.99")
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked["Retry-After"]), 1)
        self.assertEqual(blocked.json()["message"], "Too many requests, please try again later")
        self.assertFalse(blocked.json()["status"])

    def test_even_the_correct_password_is_blocked_while_throttled(self) -> None:
        self.limits(login_email="1/min")
        self.login(password=WRONG_PASSWORD)
        self.assertEqual(self.login().status_code, 429)

    def test_one_address_is_limited_across_accounts(self) -> None:
        self.limits(login_ip="2/min")
        self.assertEqual(self.login(email="a@example.com", password="x").status_code, 401)
        self.assertEqual(self.login(email="b@example.com", password="x").status_code, 401)
        self.assertEqual(self.login(email="c@example.com", password="x").status_code, 429)

    def test_a_forged_forwarded_for_header_does_not_dodge_the_address_limit(self) -> None:
        self.limits(login_ip="2/min")
        for number in range(2):
            self.login(email=f"u{number}@example.com", password="x", HTTP_X_FORWARDED_FOR=f"203.0.113.{number}")
        blocked = self.login(email="z@example.com", password="x", HTTP_X_FORWARDED_FOR="203.0.113.77")
        self.assertEqual(blocked.status_code, 429)

    def test_other_accounts_are_not_affected_by_one_account_being_limited(self) -> None:
        self.limits(login_email="1/min")
        self.login(password=WRONG_PASSWORD)
        self.assertEqual(self.login(email="other@example.com", password=WRONG_PASSWORD).status_code, 401)


class MeTests(AuthTestCase):
    def test_me_requires_authentication_with_the_error_envelope(self) -> None:
        response = self.client.get(reverse("auth-me"))
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()["status"])
        self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_me_returns_the_signed_in_user_without_secrets(self) -> None:
        self.sign_in()
        response = self.client.get(reverse("auth-me"))
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["email"], "sales@example.com")
        self.assertEqual(data["userId"], self.user.user_id)
        self.assertEqual(set(data), {"userId", "email", "name", "role", "isActive", "lastLogin", "createdAt", "updatedAt"})
        self.assertNotIn("password", response.content.decode().lower())

    def test_values_selects_columns_and_rejects_unknown_ones(self) -> None:
        self.sign_in()
        selected = self.client.get(reverse("auth-me"), {"values": "email,role"})
        self.assertEqual(selected.json()["data"], {"email": "sales@example.com", "role": "SALES"})
        for forbidden in ("password", "is_active", "emailx"):
            with self.subTest(column=forbidden):
                self.assertEqual(self.client.get(reverse("auth-me"), {"values": forbidden}).status_code, 400)

    def test_garbage_token_is_rejected(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not.a.token")
        response = self.client.get(reverse("auth-me"))
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("not.a.token", response.content.decode())

    def test_a_refresh_token_cannot_be_used_as_an_access_token(self) -> None:
        data = self.login().json()["data"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['refreshToken']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)

    def test_deactivating_a_user_cuts_off_a_still_valid_access_token(self) -> None:
        self.sign_in()
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)

    def test_me_uses_a_fixed_number_of_queries(self) -> None:
        self.sign_in()
        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse("auth-me"))
        self.assertLessEqual(len(queries), 3)


class RefreshTests(AuthTestCase):
    def test_refresh_issues_a_new_pair_and_revokes_the_old_refresh_token(self) -> None:
        first = self.login().json()["data"]
        response = self.post("auth-refresh", {"refresh": first["refreshToken"]})
        self.assertEqual(response.status_code, 200)
        second = response.json()["data"]
        self.assertNotEqual(second["refreshToken"], first["refreshToken"])
        self.assertEqual(set(second), {"tokenType", "accessToken", "refreshToken", "expiresIn"})
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {second['accessToken']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)

    def test_a_refresh_token_can_be_used_only_once(self) -> None:
        first = self.login().json()["data"]
        self.assertEqual(self.post("auth-refresh", {"refresh": first["refreshToken"]}).status_code, 200)
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            reused = self.post("auth-refresh", {"refresh": first["refreshToken"]})
        self.assertEqual(reused.status_code, 401)
        self.assertEqual(reused.json()["error"], ["Invalid or expired refresh token"])

    def test_bad_tokens_get_the_same_generic_failure(self) -> None:
        access = self.login().json()["data"]["accessToken"]
        expired = TrackedRefreshToken.for_user(self.user)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        for label, token in [("garbage", "abc.def.ghi"), ("access token", access), ("expired", str(expired))]:
            with self.subTest(token=label), self.assertLogs(AUTH_LOGGER, level="WARNING"):
                response = self.post("auth-refresh", {"refresh": token})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["error"], ["Invalid or expired refresh token"])

    def test_a_token_the_server_never_issued_is_rejected(self) -> None:
        forged = TrackedRefreshToken()
        forged["user_id"] = str(self.user.user_id)
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.post("auth-refresh", {"refresh": str(forged)}).status_code, 401)

    def test_a_token_past_its_recorded_expiry_is_rejected(self) -> None:
        data = self.login().json()["data"]
        IssuedRefreshToken.objects.filter(user=self.user).update(expires_at=timezone.now() - timedelta(days=1))
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.post("auth-refresh", {"refresh": data["refreshToken"]}).status_code, 401)

    def test_inactive_user_cannot_refresh_and_the_token_stays_unused(self) -> None:
        data = self.login().json()["data"]
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.post("auth-refresh", {"refresh": data["refreshToken"]}).status_code, 401)

    def test_missing_refresh_field_is_a_400(self) -> None:
        self.assertEqual(self.post("auth-refresh", {}).status_code, 400)


class LogoutTests(AuthTestCase):
    def test_logout_requires_authentication(self) -> None:
        data = self.login().json()["data"]
        self.assertEqual(self.post("auth-logout", {"refresh": data["refreshToken"]}).status_code, 401)

    def test_logout_revokes_the_refresh_token(self) -> None:
        data = self.sign_in()
        response = self.post("auth-logout", {"refresh": data["refreshToken"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": True, "message": "Logged out"})
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.post("auth-refresh", {"refresh": data["refreshToken"]}).status_code, 401)

    def test_logging_out_twice_is_refused_the_second_time(self) -> None:
        data = self.sign_in()
        self.post("auth-logout", {"refresh": data["refreshToken"]})
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.post("auth-logout", {"refresh": data["refreshToken"]}).status_code, 401)

    def test_a_user_cannot_revoke_someone_elses_token(self) -> None:
        other = User.objects.create_user("manager@example.com", PASSWORD, name="Manager", role=UserRole.MANAGER)
        other_token = str(TrackedRefreshToken.for_user(other))
        self.sign_in()
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            response = self.post("auth-logout", {"refresh": other_token})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(IssuedRefreshToken.objects.filter(user=other, revoked_at__isnull=True).exists())

    def test_the_access_token_stays_valid_until_it_expires(self) -> None:
        data = self.sign_in()
        self.post("auth-logout", {"refresh": data["refreshToken"]})
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)


class SchemaTests(AuthTestCase):
    def test_every_auth_endpoint_is_documented(self) -> None:
        self.client.force_authenticate(self.user)
        schema = self.client.get("/api/schema/", {"format": "json"})
        self.assertEqual(schema.status_code, 200)
        paths = json.loads(schema.content)["paths"]
        for route in ("login", "refresh", "logout", "me"):
            self.assertIn(f"/api/v1/auth/{route}/", paths)
