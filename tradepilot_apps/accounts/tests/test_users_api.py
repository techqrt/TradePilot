from unittest import mock

from django.urls import reverse
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.tests.base import AUTH_LOGGER, PASSWORD, WRONG_PASSWORD, AuthTestCase

# Obviously synthetic credentials for tests only.
NEW_PASSWORD = "another-long-passphrase-7"
USER_LOGGER = "tradepilot_apps.accounts.views.user"


class UserApiTestCase(AuthTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.manager = User.objects.create_user("manager@example.com", PASSWORD, name="Manager", role=UserRole.MANAGER)

    def sign_in_as(self, email: str) -> dict:
        response = self.login(email=email)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['accessToken']}")
        return data

    def create_user(self, **overrides):
        payload = {"email": "new.user@example.com", "name": "New User", "password": NEW_PASSWORD, **overrides}
        return self.client.post(reverse("auth-user-create"), payload, format="json")

    def change_password(self, current: str = PASSWORD, new: str = NEW_PASSWORD):
        return self.client.put(
            reverse("auth-user-update-password"), {"current_password": current, "new_password": new}, format="json"
        )


class CreateUserTests(UserApiTestCase):
    def test_admin_creates_a_user_who_can_then_sign_in(self) -> None:
        self.sign_in_as("admin@example.com")
        with self.assertLogs(USER_LOGGER, level="INFO"):
            response = self.create_user(email="  New.User@Example.com ")
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertTrue(body["status"])
        self.assertEqual(body["data"]["email"], "new.user@example.com")
        self.assertEqual(body["data"]["role"], "SALES")
        self.assertTrue(body["data"]["isActive"])
        self.client.credentials()
        self.assertEqual(self.login(email="new.user@example.com", password=NEW_PASSWORD).status_code, 200)

    def test_password_is_hashed_and_never_returned(self) -> None:
        self.sign_in_as("admin@example.com")
        response = self.create_user()
        self.assertNotIn(NEW_PASSWORD, response.content.decode())
        self.assertNotIn("password", response.content.decode().lower())
        self.assertTrue(User.objects.get(email="new.user@example.com").password.startswith("argon2$"))

    def test_role_can_be_chosen(self) -> None:
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.create_user(role="MANAGER").json()["data"]["role"], "MANAGER")
        self.assertEqual(self.create_user(email="boss@example.com", role="ADMIN").json()["data"]["role"], "ADMIN")

    def test_only_admins_may_create_users(self) -> None:
        for email in ("sales@example.com", "manager@example.com"):
            with self.subTest(user=email):
                self.sign_in_as(email)
                with self.assertLogs("tradepilot_apps.common.exceptions.responses", level="WARNING"):
                    response = self.create_user()
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["message"], "Forbidden access")
        self.assertFalse(User.objects.filter(email="new.user@example.com").exists())

    def test_creating_a_user_requires_authentication(self) -> None:
        self.assertEqual(self.create_user().status_code, 401)

    def test_duplicate_email_is_a_409_whatever_the_case(self) -> None:
        self.sign_in_as("admin@example.com")
        with self.assertLogs("tradepilot_apps.common.exceptions.responses", level="WARNING"):
            response = self.create_user(email="SALES@example.com")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], ["A user with this email already exists"])

    def test_weak_passwords_are_rejected_with_the_reasons(self) -> None:
        self.sign_in_as("admin@example.com")
        cases = {"short1": "too short", "12345678901234": "entirely numeric", "password123": "too common",
                 "new.user@example": "too similar"}
        for weak, reason in cases.items():
            with self.subTest(reason=reason):
                response = self.create_user(password=weak)
                self.assertEqual(response.status_code, 400)
                self.assertIn("password", response.json()["error"][0])
        self.assertFalse(User.objects.filter(email="new.user@example.com").exists())

    def test_unknown_role_error_lists_the_allowed_values(self) -> None:
        self.sign_in_as("admin@example.com")
        response = self.create_user(role="SUPERHERO")
        self.assertEqual(response.status_code, 400)
        message = str(response.json()["error"])
        for allowed in ("ADMIN", "MANAGER", "SALES"):
            self.assertIn(allowed, message)

    def test_missing_and_malformed_fields_are_400(self) -> None:
        self.sign_in_as("admin@example.com")
        for payload in ({}, {"email": "x@example.com"}, {"email": "no-at-sign", "name": "N", "password": NEW_PASSWORD},
                        {"email": "x@example.com", "name": "", "password": NEW_PASSWORD}):
            with self.subTest(payload=list(payload)):
                response = self.client.post(reverse("auth-user-create"), payload, format="json")
                self.assertEqual(response.status_code, 400)

    def test_creation_log_has_ids_but_no_email_or_password(self) -> None:
        self.sign_in_as("admin@example.com")
        with self.assertLogs(USER_LOGGER, level="INFO") as logged:
            self.create_user()
        text = "\n".join(logged.output)
        self.assertNotIn(NEW_PASSWORD, text)
        self.assertNotIn("new.user@example.com", text)


class ChangePasswordTests(UserApiTestCase):
    def test_password_is_changed_and_the_new_one_works(self) -> None:
        data = self.sign_in_as("sales@example.com")
        response = self.change_password()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Password changed")
        self.assertEqual(set(response.json()["data"]), {"tokenType", "accessToken", "refreshToken", "expiresIn"})
        self.client.credentials()
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            self.assertEqual(self.login(password=PASSWORD).status_code, 401)
        self.assertEqual(self.login(password=NEW_PASSWORD).status_code, 200)
        self.assertTrue(User.objects.get(pk=self.user.pk).password.startswith("argon2$"))
        self.assertNotEqual(data["refreshToken"], response.json()["data"]["refreshToken"])

    def test_the_session_that_changed_it_stays_signed_in_with_the_new_tokens(self) -> None:
        self.sign_in_as("sales@example.com")
        fresh = self.change_password().json()["data"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {fresh['accessToken']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)
        refreshed = self.client.post(reverse("auth-refresh"), {"refresh": fresh["refreshToken"]}, format="json")
        self.assertEqual(refreshed.status_code, 200)

    def test_every_other_session_is_signed_out(self) -> None:
        other_session = self.login().json()["data"]
        self.sign_in_as("sales@example.com")
        self.change_password()
        # The other session's refresh token is revoked...
        self.client.credentials()
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            refresh = self.client.post(reverse("auth-refresh"), {"refresh": other_session["refreshToken"]}, format="json")
        self.assertEqual(refresh.status_code, 401)
        # ...and its access token stops working immediately, not at expiry.
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {other_session['accessToken']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)

    def test_old_tokens_of_the_changing_session_are_dead_too(self) -> None:
        session = self.sign_in_as("sales@example.com")
        self.change_password()
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)  # old access token
        self.client.credentials()
        with self.assertLogs(AUTH_LOGGER, level="WARNING"):
            old = self.client.post(reverse("auth-refresh"), {"refresh": session["refreshToken"]}, format="json")
        self.assertEqual(old.status_code, 401)
        self.assertEqual(IssuedRefreshToken.objects.filter(user=self.user, revoked_at__isnull=True).count(), 1)

    def test_other_users_sessions_are_not_touched(self) -> None:
        manager_session = self.login(email="manager@example.com").json()["data"]
        self.sign_in_as("sales@example.com")
        self.change_password()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {manager_session['accessToken']}")
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)

    def test_wrong_current_password_changes_nothing(self) -> None:
        self.sign_in_as("sales@example.com")
        before = User.objects.get(pk=self.user.pk).password
        with self.assertLogs(USER_LOGGER, level="WARNING") as logged:
            response = self.change_password(current=WRONG_PASSWORD)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], [{"current_password": ["Current password is incorrect"]}])
        self.assertEqual(User.objects.get(pk=self.user.pk).password, before)
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 200)  # session untouched
        self.assertNotIn(WRONG_PASSWORD, "\n".join(logged.output))

    def test_the_new_password_must_differ_and_be_strong(self) -> None:
        self.sign_in_as("sales@example.com")
        same = self.change_password(new=PASSWORD)
        self.assertEqual(same.status_code, 400)
        self.assertIn("different", str(same.json()["error"]))
        for weak in ("short1", "12345678901234", "password123", "sales@example.com"):
            with self.subTest(password=weak):
                self.assertEqual(self.change_password(new=weak).status_code, 400)
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(PASSWORD))

    def test_changing_a_password_requires_authentication(self) -> None:
        self.assertEqual(self.change_password().status_code, 401)

    def test_changing_a_password_refreshes_updated_at(self) -> None:
        self.sign_in_as("sales@example.com")
        before = User.objects.get(pk=self.user.pk).updated_at
        self.change_password()
        self.assertGreater(User.objects.get(pk=self.user.pk).updated_at, before)

    def test_guessing_the_current_password_is_throttled(self) -> None:
        patcher = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"password_change": "2/min"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sign_in_as("sales@example.com")
        for _ in range(2):
            self.assertEqual(self.change_password(current=WRONG_PASSWORD).status_code, 400)
        blocked = self.change_password()  # even the right password waits
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked["Retry-After"]), 1)
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(PASSWORD))

    def test_missing_fields_are_400(self) -> None:
        self.sign_in_as("sales@example.com")
        response = self.client.put(reverse("auth-user-update-password"), {"new_password": NEW_PASSWORD}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_no_password_appears_in_responses_or_logs(self) -> None:
        self.sign_in_as("sales@example.com")
        with self.assertLogs(USER_LOGGER, level="INFO") as logged:
            response = self.change_password()
        for secret in (PASSWORD, NEW_PASSWORD):
            self.assertNotIn(secret, response.content.decode())
            self.assertNotIn(secret, "\n".join(logged.output))


class SchemaCoverageTests(UserApiTestCase):
    def test_new_endpoints_are_documented(self) -> None:
        import json

        self.client.force_authenticate(self.user)
        paths = json.loads(self.client.get("/api/schema/", {"format": "json"}).content)["paths"]
        self.assertIn("post", paths["/api/v1/auth/user/create/"])
        self.assertIn("put", paths["/api/v1/auth/user/update_password/"])
