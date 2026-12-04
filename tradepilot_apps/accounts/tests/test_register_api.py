import json
from unittest import mock

from django.contrib.auth.hashers import make_password
from django.db import IntegrityError
from django.urls import reverse
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.accounts.tests.base import AUTH_LOGGER, PASSWORD, AuthTestCase

# Obviously synthetic credentials for tests only.
NEW_PASSWORD = "another-long-passphrase-7"
USER_LOGGER = "tradepilot_apps.accounts.views.user"
RESPONSES_LOGGER = "tradepilot_apps.common.exceptions.responses"


class RegisterTestCase(AuthTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)

    def register(self, **overrides):
        """Keyword arguments named REMOTE_ADDR or HTTP_* are request headers; the rest are body fields."""
        headers = {key: overrides.pop(key) for key in list(overrides) if key == "REMOTE_ADDR" or key.startswith("HTTP_")}
        payload = {"email": "new.person@example.com", "name": "New Person", "password": NEW_PASSWORD, **overrides}
        return self.client.post(reverse("auth-register"), payload, format="json", **headers)


class RegisterTests(RegisterTestCase):
    def test_anyone_can_register_and_the_account_waits_for_approval(self) -> None:
        with self.assertLogs(USER_LOGGER, level="INFO"):
            response = self.register(email="  New.Person@Example.com ")
        self.assertEqual(response.status_code, 202, response.content)
        self.assertTrue(response.json()["status"])
        created = User.objects.get(email="new.person@example.com")
        self.assertFalse(created.is_active)
        self.assertEqual(created.role, UserRole.SALES)
        self.assertTrue(created.password.startswith("argon2$"))

    def test_any_role_can_be_asked_for_but_every_account_is_stored_as_sales(self) -> None:
        for role in ("SALES", "MANAGER", "ADMIN"):
            with self.subTest(role=role):
                email = f"requested.{role.lower()}@example.com"
                self.assertEqual(self.register(email=email, role=role).status_code, 202)
                created = User.objects.get(email=email)
                self.assertEqual(created.role, UserRole.SALES)
                self.assertFalse(created.is_active)
                self.assertFalse(created.is_staff)

    def test_a_pending_account_cannot_sign_in_and_looks_like_a_wrong_password(self) -> None:
        self.register(role="ADMIN")
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            pending = self.login(email="new.person@example.com", password=NEW_PASSWORD)
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            wrong = self.login(email="sales@example.com", password="wrong-password-1")
        self.assertEqual(pending.status_code, 401)
        self.assertEqual(pending.json(), wrong.json())

    def test_activating_a_request_for_admin_grants_no_admin(self) -> None:
        self.register(role="ADMIN")
        User.objects.filter(email="new.person@example.com").update(is_active=True)
        response = self.login(email="new.person@example.com", password=NEW_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["user"]["role"], "SALES")

    def test_response_has_no_account_data_and_no_password(self) -> None:
        body = self.register().content.decode()
        self.assertNotIn(NEW_PASSWORD, body)
        self.assertNotIn("new.person@example.com", body)
        self.assertEqual(set(self.register(email="other@example.com").json()), {"status", "message"})

    def test_registration_needs_no_authentication_and_ignores_a_bad_header(self) -> None:
        self.assertEqual(self.register().status_code, 202)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(self.register(email="b@example.com").status_code, 202)

    def test_weak_passwords_and_bad_input_are_rejected(self) -> None:
        for weak in ("short1", "12345678901234", "password123", "new.person@example"):
            with self.subTest(password=weak):
                self.assertEqual(self.register(password=weak).status_code, 400)
        for payload in ({}, {"email": "x@example.com"}, {"email": "no-at", "name": "N", "password": NEW_PASSWORD}):
            with self.subTest(payload=list(payload)):
                self.assertEqual(self.client.post(reverse("auth-register"), payload, format="json").status_code, 400)
        self.assertFalse(User.objects.filter(email="new.person@example.com").exists())

    def test_unknown_role_error_lists_the_allowed_values(self) -> None:
        response = self.register(role="SUPERHERO")
        self.assertEqual(response.status_code, 400)
        for allowed in ("ADMIN", "MANAGER", "SALES"):
            self.assertIn(allowed, str(response.json()["error"]))

    def test_logs_have_ids_but_no_email_or_password(self) -> None:
        with self.assertLogs(USER_LOGGER, level="INFO") as logged:
            self.register()
        text = "\n".join(logged.output)
        self.assertNotIn("new.person@example.com", text)
        self.assertNotIn(NEW_PASSWORD, text)


class DuplicateRegistrationTests(RegisterTestCase):
    def test_existing_and_pending_emails_get_the_same_answer_as_new_ones(self) -> None:
        fresh = self.register(email="fresh@example.com")
        self.register(email="pending@example.com")
        with self.assertLogs(USER_LOGGER, level="WARNING"):
            active = self.register(email="SALES@example.com")  # exists, active, other case
        with self.assertLogs(USER_LOGGER, level="WARNING"):
            pending = self.register(email="pending@example.com")
        for duplicate in (active, pending):
            self.assertEqual(duplicate.status_code, fresh.status_code)
            self.assertEqual(duplicate.json(), fresh.json())

    def test_an_existing_account_is_never_changed_by_a_later_registration(self) -> None:
        before = User.objects.get(pk=self.user.pk)
        with self.assertLogs(USER_LOGGER, level="WARNING") as logged:
            self.register(email="sales@example.com", name="Hijacker", role="ADMIN", password=NEW_PASSWORD)
        after = User.objects.get(pk=self.user.pk)
        self.assertEqual((after.name, after.role, after.password, after.is_active),
                         (before.name, before.role, before.password, True))
        self.assertTrue(after.check_password(PASSWORD))
        self.assertEqual(User.objects.filter(email__iexact="sales@example.com").count(), 1)
        text = "\n".join(logged.output)
        self.assertNotIn("sales@example.com", text)
        self.assertNotIn(NEW_PASSWORD, text)

    def test_the_password_is_hashed_for_new_and_existing_emails_alike(self) -> None:
        with mock.patch("tradepilot_apps.accounts.views.user.make_password", wraps=make_password) as hasher:
            self.register(email="fresh@example.com")
            with self.assertLogs(USER_LOGGER, level="WARNING"):
                self.register(email="sales@example.com")
        self.assertEqual(hasher.call_count, 2)

    def test_two_requests_racing_for_one_email_still_get_the_same_answer(self) -> None:
        with mock.patch.object(User, "save", side_effect=IntegrityError("duplicate")):
            with self.assertLogs(USER_LOGGER, level="WARNING"):
                response = self.register(email="race@example.com")
        self.assertEqual(response.status_code, 202)
        self.assertFalse(User.objects.filter(email="race@example.com").exists())


class RegisterThrottleTests(RegisterTestCase):
    def limit(self, rate: str) -> None:
        patcher = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"register_ip": rate})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_registrations_are_limited_per_address(self) -> None:
        self.limit("2/hour")
        self.assertEqual(self.register(email="a@example.com").status_code, 202)
        self.assertEqual(self.register(email="b@example.com").status_code, 202)
        with self.assertLogs(RESPONSES_LOGGER, level="WARNING"):
            blocked = self.register(email="c@example.com")
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked["Retry-After"]), 1)
        self.assertFalse(User.objects.filter(email="c@example.com").exists())

    def test_another_address_has_its_own_allowance(self) -> None:
        self.limit("1/hour")
        self.assertEqual(self.register(email="a@example.com", REMOTE_ADDR="10.0.0.1").status_code, 202)
        self.assertEqual(self.register(email="b@example.com", REMOTE_ADDR="10.0.0.2").status_code, 202)

    def test_a_forged_forwarded_for_header_does_not_dodge_the_limit(self) -> None:
        self.limit("1/hour")
        self.register(email="a@example.com", HTTP_X_FORWARDED_FOR="203.0.113.1")
        with self.assertLogs(RESPONSES_LOGGER, level="WARNING"):
            blocked = self.register(email="b@example.com", HTTP_X_FORWARDED_FOR="203.0.113.2")
        self.assertEqual(blocked.status_code, 429)


class ApprovalInAdminTests(RegisterTestCase):
    def test_admin_activates_selected_registrations(self) -> None:
        self.register(email="one@example.com")
        self.register(email="two@example.com", role="MANAGER")
        pending = list(User.objects.filter(is_active=False).values_list("pk", flat=True))
        self.assertEqual(len(pending), 2)
        before = User.objects.get(email="one@example.com").updated_at
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:accounts_user_changelist"),
            {"action": "activate_users", "_selected_action": pending},
            follow=True,
        )
        self.assertContains(response, "2 user(s) activated.")
        self.assertFalse(User.objects.filter(is_active=False).exists())
        self.assertGreater(User.objects.get(email="one@example.com").updated_at, before)
        self.client.logout()
        self.assertEqual(self.login(email="two@example.com", password=NEW_PASSWORD).json()["data"]["user"]["role"], "SALES")

    def test_non_admins_cannot_use_the_admin_action(self) -> None:
        self.register(email="one@example.com")
        self.client.force_login(self.user)
        pending = list(User.objects.filter(is_active=False).values_list("pk", flat=True))
        self.client.post(reverse("admin:accounts_user_changelist"), {"action": "activate_users", "_selected_action": pending})
        self.assertTrue(User.objects.filter(email="one@example.com", is_active=False).exists())


class RegisterSchemaTests(RegisterTestCase):
    def test_register_is_documented(self) -> None:
        self.client.force_authenticate(self.user)
        paths = json.loads(self.client.get("/api/schema/", {"format": "json"}).content)["paths"]
        self.assertIn("post", paths["/api/v1/auth/register/"])
