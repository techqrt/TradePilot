import logging
import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.throttling import SimpleRateThrottle

from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.tests.base import HIGH_LIMITS, PASSWORD, AuthTestCase

# Obviously synthetic credentials for tests only.
NEW_PASSWORD = "brand-new-passphrase-42"
RESET_PAGE = "https://app.example.com/reset-password"
VIEW_LOGGER = "tradepilot_apps.accounts.views.password_reset"
SAME_ANSWER = "If an active account uses this email, a link to reset its password has been sent."
LINK = re.compile(r"https://app\.example\.com/reset-password\?uid=(?P<uid>[\w-]+)&token=(?P<token>[\w-]+)")


@override_settings(EMAIL_READY=True, PASSWORD_RESET_URL=RESET_PAGE, PASSWORD_RESET_TIMEOUT=3600)
class PasswordResetTestCase(AuthTestCase):
    def forgot(self, email: str = "sales@example.com", **headers):
        return self.client.post(reverse("auth-password-forgot"), {"email": email}, format="json", **headers)

    def reset(self, uid: str, token: str, new_password: str = NEW_PASSWORD, **headers):
        payload = {"uid": uid, "token": token, "new_password": new_password}
        return self.client.post(reverse("auth-password-reset"), payload, format="json", **headers)

    def link(self) -> dict:
        self.assertEqual(self.forgot().status_code, 202)
        self.assertEqual(len(mail.outbox), 1)
        match = LINK.search(mail.outbox[0].body)
        self.assertIsNotNone(match, mail.outbox[0].body)
        return match.groupdict()


class ForgotPasswordTests(PasswordResetTestCase):
    def test_an_active_account_gets_one_email_with_a_link_to_the_reset_page(self) -> None:
        response = self.forgot(email="  Sales@Example.com ")
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json(), {"status": True, "message": SAME_ANSWER})
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ["sales@example.com"])
        self.assertEqual(sent.subject, "Reset your TradePilot password")
        self.assertIn("Hello Example Sales", sent.body)
        self.assertIn("within 60 minutes", sent.body)
        self.assertTrue(sent.body.rstrip().endswith("TradePilot"))
        self.assertIsNotNone(LINK.search(sent.body))

    def test_unknown_and_inactive_emails_get_the_same_answer_and_no_email(self) -> None:
        User.objects.create_user("gone@example.com", PASSWORD, name="Gone", is_active=False)
        known = self.forgot().json()
        mail.outbox.clear()
        for email in ("nobody@example.com", "gone@example.com"):
            with self.subTest(email=email):
                response = self.forgot(email=email)
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json(), known)
        self.assertEqual(mail.outbox, [])

    def test_a_reset_page_with_its_own_query_keeps_it(self) -> None:
        with override_settings(PASSWORD_RESET_URL=RESET_PAGE + "?lang=en"):
            self.forgot()
        self.assertIn(RESET_PAGE + "?lang=en&uid=", mail.outbox[0].body)

    def test_the_minutes_in_the_email_follow_the_setting(self) -> None:
        with override_settings(PASSWORD_RESET_TIMEOUT=30 * 60):
            self.forgot()
        self.assertIn("within 30 minutes", mail.outbox[0].body)

    def test_without_email_set_up_nothing_is_sent_the_answer_is_the_same_and_the_log_says_why(self) -> None:
        for changes in ({"EMAIL_READY": False}, {"PASSWORD_RESET_URL": ""}):
            with self.subTest(changes=changes), override_settings(**changes):
                with self.assertLogs(VIEW_LOGGER, level="WARNING") as logged:
                    response = self.forgot()
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json()["message"], SAME_ANSWER)
                self.assertIn("email is not set up", "\n".join(logged.output))
        self.assertEqual(mail.outbox, [])

    def test_a_mail_server_failure_keeps_the_answer_and_logs_only_the_kind_of_failure(self) -> None:
        with mock.patch("tradepilot_apps.accounts.views.password_reset.send_mail", side_effect=ConnectionRefusedError("smtp.example.com refused")):
            with self.assertLogs(VIEW_LOGGER, level="ERROR") as logged:
                response = self.forgot()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["message"], SAME_ANSWER)
        text = "\n".join(logged.output)
        self.assertIn("ConnectionRefusedError", text)
        self.assertIn(f"user_id={self.user.pk}", text)
        self.assertNotIn("smtp.example.com", text)

    def test_bad_input_is_400(self) -> None:
        for email in ("", "not-an-email", "a" * 250 + "@example.com"):
            with self.subTest(email=email):
                self.assertEqual(self.forgot(email=email).status_code, 400)
        self.assertEqual(self.client.post(reverse("auth-password-forgot"), {}, format="json").status_code, 400)

    def test_a_bad_bearer_header_is_ignored(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Bearer garbage")
        self.assertEqual(self.forgot().status_code, 202)

    def test_the_email_is_read_from_the_body_only(self) -> None:
        response = self.client.post(reverse("auth-password-forgot") + "?email=sales@example.com", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(mail.outbox, [])


class ResetPasswordTests(PasswordResetTestCase):
    def test_the_link_sets_the_new_password_once_and_ends_every_session(self) -> None:
        session = self.sign_in()
        link = self.link()
        response = self.reset(**link)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(set(response.json()), {"status", "message"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertTrue(self.user.password.startswith("argon2$"))
        self.assertFalse(IssuedRefreshToken.objects.filter(user=self.user, revoked_at__isnull=True).exists())
        refused = self.client.post(reverse("auth-refresh"), {"refresh": session["refreshToken"]}, format="json")
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)  # the old access token stops too
        self.client.credentials()
        self.assertEqual(self.login(password=NEW_PASSWORD).status_code, 200)
        again = self.reset(**link, new_password="yet-another-passphrase-8")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(again.json()["message"], "This reset link is invalid or has expired")

    def test_a_link_stops_working_after_a_sign_in(self) -> None:
        link = self.link()
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.reset(**link).status_code, 400)

    def test_an_expired_link_is_refused(self) -> None:
        link = self.link()
        later = timezone.now() + timedelta(minutes=61)
        with mock.patch.object(default_token_generator, "_now", return_value=later.replace(tzinfo=None)):
            self.assertEqual(self.reset(**link).status_code, 400)
        just_in_time = timezone.now() + timedelta(minutes=59)
        with mock.patch.object(default_token_generator, "_now", return_value=just_in_time.replace(tzinfo=None)):
            self.assertEqual(self.reset(**link).status_code, 200)

    def test_wrong_tampered_and_foreign_links_get_one_message(self) -> None:
        other = User.objects.create_user("other@example.com", PASSWORD, name="Other", role=UserRole.MANAGER)
        link = self.link()
        other_uid = LINK.search(self._link_for(other)).group("uid")
        cases = {
            "tampered token": {"uid": link["uid"], "token": link["token"][:-1] + ("a" if link["token"][-1] != "a" else "b")},
            "token of another person": {"uid": other_uid, "token": link["token"]},
            "uid that is no number": {"uid": "bm90LWEtbnVtYmVy", "token": link["token"]},
            "uid that is no base64": {"uid": "%%%", "token": link["token"]},
            "unknown user": {"uid": "OTk5OTk", "token": link["token"]},
        }
        for name, case in cases.items():
            with self.subTest(case=name):
                response = self.reset(**case)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["message"], "This reset link is invalid or has expired")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def _link_for(self, user: User) -> str:
        mail.outbox.clear()
        self.forgot(email=user.email)
        return mail.outbox[0].body

    def test_a_deactivated_account_cannot_use_its_link(self) -> None:
        link = self.link()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.reset(**link).status_code, 400)

    def test_the_password_rules_apply_and_a_refused_password_keeps_the_link(self) -> None:
        link = self.link()
        for weak in ("short1", "12345678901234", "password123", "sales@example.com"):
            with self.subTest(password=weak):
                response = self.reset(**link, new_password=weak)
                self.assertEqual(response.status_code, 400)
                self.assertIn("new_password", response.json()["error"][0])
        self.assertEqual(self.reset(**link).status_code, 200)

    def test_a_bad_link_is_refused_before_the_password_is_judged(self) -> None:
        response = self.reset(uid="OTk5OTk", token="x-y", new_password="short1")
        self.assertEqual(response.json()["message"], "This reset link is invalid or has expired")

    def test_the_link_is_read_from_the_body_only(self) -> None:
        link = self.link()
        query = f"?uid={link['uid']}&token={link['token']}&new_password={NEW_PASSWORD}"
        self.assertEqual(self.client.post(reverse("auth-password-reset") + query, {}, format="json").status_code, 400)


class NothingPrivateIsLoggedTests(PasswordResetTestCase):
    def test_no_log_line_holds_the_email_the_token_the_link_or_the_password(self) -> None:
        root = logging.getLogger()
        with self.assertLogs(root, level="DEBUG") as logged:
            link = self.link()
            self.forgot(email="nobody@example.com")
            self.reset(uid=link["uid"], token="wrong-token")
            self.reset(**link, new_password="short1")
            self.reset(**link)
        text = "\n".join(logged.output)
        for private in ("sales@example.com", "nobody@example.com", link["token"], link["uid"], RESET_PAGE, NEW_PASSWORD, "Example Sales"):
            self.assertNotIn(private, text)
        self.assertIn(f"Password reset by link for user_id={self.user.pk}", text)


class ThrottleTests(PasswordResetTestCase):
    def limits(self, **rates):
        patch = mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {**HIGH_LIMITS, **rates})
        patch.start()
        self.addCleanup(patch.stop)

    def test_one_address_may_ask_five_times_an_hour(self) -> None:
        self.limits(password_forgot_ip="5/hour")
        for number in range(5):
            self.assertEqual(self.forgot(email=f"person{number}@example.com").status_code, 202)
        response = self.forgot(email="person9@example.com")
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)
        self.assertEqual(self.forgot(email="person9@example.com", REMOTE_ADDR="10.0.0.9").status_code, 202)

    def test_a_wrong_verb_is_not_counted(self) -> None:
        self.limits(password_forgot_ip="2/hour")
        url = reverse("auth-password-forgot")
        for _ in range(4):
            self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.forgot(email="a@example.com").status_code, 202)

    def test_one_email_may_be_asked_for_three_times_an_hour_from_anywhere(self) -> None:
        self.limits(password_forgot_email="3/hour")
        for number in range(3):
            self.assertEqual(self.forgot(REMOTE_ADDR=f"10.0.0.{number}").status_code, 202)
        self.assertEqual(self.forgot(email="SALES@example.com", REMOTE_ADDR="10.0.0.50").status_code, 429)
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(self.forgot(email="other@example.com", REMOTE_ADDR="10.0.0.50").status_code, 202)

    def test_one_address_may_try_ten_links_an_hour(self) -> None:
        self.limits(password_reset_ip="10/hour")
        for _ in range(10):
            self.assertEqual(self.reset(uid="OTk5OTk", token="x-y").status_code, 400)
        self.assertEqual(self.reset(uid="OTk5OTk", token="x-y").status_code, 429)



class ConfiguredRateTests(SimpleTestCase):
    """Outside the test cases above, which swap the limits, so the real settings can be read."""

    def test_the_configured_rates_are_the_agreed_ones(self) -> None:
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        self.assertEqual((rates["password_forgot_ip"], rates["password_forgot_email"], rates["password_reset_ip"]), ("5/hour", "3/hour", "10/hour"))
