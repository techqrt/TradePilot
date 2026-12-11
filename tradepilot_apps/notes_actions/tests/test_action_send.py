import logging
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from tradepilot_apps.accounts.models import User
from tradepilot_apps.companies.models import Contact
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.notes_actions.tests.test_action_api import ActionApiTestCase

SUBJECT = "Your sample order"
MESSAGE = "Hello Pat,\n\nThe samples left today.\n\nRegards"
CONTACT_EMAIL = "pat.buyer@example.com"
DELIVER = "tradepilot_apps.notes_actions.services.follow_up_email.EmailMessage.send"


@override_settings(EMAIL_READY=True, DEFAULT_FROM_EMAIL="TradePilot <no-reply@example.com>")
class SendTestCase(ActionApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        Contact.objects.filter(pk=self.contact.pk).update(email=CONTACT_EMAIL, do_not_contact=False, is_active=True)

    def email_action(self, action_type: str = "EMAIL", **fields) -> Action:
        values = {"channel": "EMAIL", "contact_id": self.contact.pk, "subject": SUBJECT, "message": MESSAGE, **fields}
        return self.make("Email Pat", action_type, status="OPEN", **values)

    def send(self, action_id: int, **fields):
        return self.put("notes-action-send", {"action_id": action_id, **fields})

    def refused(self, action: Action, text: str, status: int = 409) -> None:
        action.refresh_from_db()
        response = self.send(action.pk)
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn(text, response.json()["message"])
        self.assertEqual(mail.outbox, [])
        before = action.status
        action.refresh_from_db()
        self.assertEqual((action.status, action.sent_at), (before, None))


class SendTests(SendTestCase):
    def test_an_open_email_follow_up_is_sent_to_the_contact_and_marked_done(self) -> None:
        action = self.email_action()
        response = self.send(action.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Follow-up sent")
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual((sent.to, sent.reply_to, sent.from_email), ([CONTACT_EMAIL], ["sales@example.com"], "TradePilot <no-reply@example.com>"))
        self.assertEqual((sent.subject, sent.body), (SUBJECT, MESSAGE))
        self.assertEqual((sent.cc, sent.bcc, sent.attachments), ([], [], []))
        data = response.json()["data"]
        self.assertEqual((data["status"], data["outcome"], data["closedById"]), ("DONE", "NO_RESPONSE", self.user.pk))
        self.assertIsNotNone(data["sentAt"])
        self.assertEqual(data["sentAt"], data["completedAt"])

    def test_in_progress_also_sends_and_the_reply_goes_to_whoever_pressed_send(self) -> None:
        action = self.email_action(assigned_to_id=self.other_sales.pk)
        self.move(action.pk, "IN_PROGRESS")
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.send(action.pk).status_code, 200)
        self.assertEqual(mail.outbox[0].reply_to, ["manager@example.com"])
        action.refresh_from_db()
        self.assertEqual(action.closed_by_id, self.manager.pk)

    def test_the_email_carries_the_subject_and_message_as_stored(self) -> None:  # the model trims both when it saves them
        self.send(self.email_action(subject="  Your sample order  ", message="  Line one\n  line two\n").pk)
        self.assertEqual((mail.outbox[0].subject, mail.outbox[0].body), (SUBJECT, "Line one\n  line two"))

    def test_sending_twice_sends_once(self) -> None:
        action = self.email_action()
        self.assertEqual(self.send(action.pk).status_code, 200)
        self.assertEqual(self.send(action.pk).status_code, 409)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_reopened_sent_follow_up_keeps_when_it_was_sent(self) -> None:
        action = self.email_action()
        sent_at = self.send(action.pk).json()["data"]["sentAt"]
        self.assertEqual(self.move(action.pk, "OPEN", outcome_note="Wrong attachment, resend").status_code, 200)
        row = self.get("notes-action-get", action_id=action.pk).json()["data"]
        self.assertEqual((row["status"], row["sentAt"]), ("OPEN", sent_at))

    def test_a_follow_up_done_by_hand_has_no_sent_time(self) -> None:
        action = self.email_action()
        self.move(action.pk, "DONE", outcome="INTERESTED")
        self.assertIsNone(self.get("notes-action-get", action_id=action.pk).json()["data"]["sentAt"])

    def test_the_list_carries_the_sent_time(self) -> None:
        self.send(self.email_action().pk)
        rows = self.get("notes-action-get-all", values="actionId,sentAt").json()["data"]["data"]
        self.assertTrue(any(row["sentAt"] for row in rows))
        self.assertEqual(set(rows[0]), {"actionId", "sentAt"})

    def test_the_engagement_summary_counts_the_sent_email(self) -> None:
        action = self.email_action()
        self.send(action.pk)
        data = self.get("notes-engagement-get", company_id=self.company.pk).json()["data"]["fields"]
        self.assertEqual(data["outreachAttempts"]["value"], 1)
        self.assertEqual((data["lastContactChannel"]["value"], data["emailStatus"]["value"]), ("EMAIL", "NO_RESPONSE"))
        self.assertEqual(data["emailStatus"]["sourceActionIds"], [action.pk])

    def test_the_sent_time_cannot_be_written_by_a_client(self) -> None:
        action = self.email_action()
        self.edit(action.pk, title="Email Pat again", sent_at="2027-01-01T00:00:00Z")
        action.refresh_from_db()
        self.assertIsNone(action.sent_at)


class RefusalTests(SendTestCase):
    def test_only_open_or_in_progress_follow_ups_can_be_sent(self) -> None:
        draft = self.make("Draft", "EMAIL", channel="EMAIL", contact_id=self.contact.pk, subject=SUBJECT, message=MESSAGE)
        self.refused(draft, "Only an open or in-progress follow-up can be sent")
        cancelled = self.email_action()
        self.move(cancelled.pk, "CANCELLED")
        self.refused(cancelled, "Only an open or in-progress follow-up can be sent")

    def test_only_email_follow_ups_can_be_sent(self) -> None:
        for channel in ("CALL", "WHATSAPP", "LINKEDIN", "MEETING", None):
            with self.subTest(channel=channel):
                self.refused(self.email_action("FOLLOW_UP", channel=channel), "Only email follow-ups can be sent")

    def test_it_needs_an_active_contact_with_an_email(self) -> None:
        self.refused(self.email_action(contact_id=None), "Choose an active contact")
        action = self.email_action()
        Contact.objects.filter(pk=self.contact.pk).update(email=None)
        self.refused(action, "This contact has no email address")
        Contact.objects.filter(pk=self.contact.pk).update(email=CONTACT_EMAIL, is_active=False)
        self.refused(action, "Choose an active contact")

    def test_a_contact_marked_do_not_contact_is_never_emailed(self) -> None:
        action = self.email_action()
        Contact.objects.filter(pk=self.contact.pk).update(do_not_contact=True)
        self.refused(action, "do not contact")

    def test_it_needs_a_one_line_subject_and_a_message(self) -> None:
        for fields, text in (({"subject": None}, "Write a subject"), ({"subject": "   "}, "Write a subject"),
                             ({"message": None}, "Write a subject and a message"), ({"message": " \n "}, "Write a subject and a message"),
                             ({"subject": "Hi\nBcc: x@example.com"}, "one line"), ({"subject": "Hi\rthere"}, "one line")):
            with self.subTest(fields=fields):
                self.refused(self.email_action(**fields), text)

    def test_only_the_creator_the_assignee_a_manager_or_an_admin_may_send(self) -> None:
        action = self.email_action()
        self.sign_in_as("other.sales@example.com")
        self.refused(action, "Only the creator, the assignee", status=403)

    def test_an_unknown_or_deleted_follow_up_is_404(self) -> None:
        self.assertEqual(self.send(999999).status_code, 404)
        action = self.email_action()
        Action.objects.filter(pk=action.pk).update(is_active=False)
        self.assertEqual(self.send(action.pk).status_code, 404)

    def test_a_stale_version_is_refused_and_nothing_is_sent(self) -> None:
        action = self.email_action()
        old = (action.updated_at - timedelta(seconds=5)).isoformat()
        response = self.send(action.pk, expected_updated_at=old)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(mail.outbox, [])
        current = self.get("notes-action-get", action_id=action.pk).json()["data"]["updatedAt"]
        self.assertEqual(self.send(action.pk, expected_updated_at=current).status_code, 200)

    def test_the_action_id_is_read_from_the_body_only(self) -> None:
        action = self.email_action()
        from django.urls import reverse
        self.assertEqual(self.client.put(reverse("notes-action-send") + f"?action_id={action.pk}", {}, format="json").status_code, 400)
        self.assertEqual(mail.outbox, [])


class MailServerTests(SendTestCase):
    def test_without_email_set_up_nothing_changes_and_the_answer_is_503(self) -> None:
        action = self.email_action()
        with override_settings(EMAIL_READY=False), self.assertLogs("tradepilot_apps.notes_actions.services.follow_up_email", level="WARNING"):
            self.refused(action, "Email is not set up", status=503)

    def test_a_refusing_mail_server_leaves_the_follow_up_to_send_again(self) -> None:
        action = self.email_action()
        with mock.patch(DELIVER, side_effect=ConnectionRefusedError(f"{CONTACT_EMAIL} refused")), \
                self.assertLogs("tradepilot_apps.notes_actions.services.follow_up_email", level="ERROR") as logged:
            self.refused(action, "The mail server did not accept the email", status=503)
        self.assertIn("ConnectionRefusedError", "\n".join(logged.output))
        self.assertNotIn(CONTACT_EMAIL, "\n".join(logged.output))
        self.assertEqual(self.send(action.pk).status_code, 200)

    def test_no_log_line_holds_the_address_the_subject_or_the_message(self) -> None:
        action = self.email_action()
        with self.assertLogs(logging.getLogger(), level="DEBUG") as logged:
            self.send(action.pk)
        text = "\n".join(logged.output)
        for private in (CONTACT_EMAIL, SUBJECT, "The samples left today", "Pat Example", "sales@example.com"):
            self.assertNotIn(private, text)
        self.assertIn(f"Follow-up sent by email: action_id={action.pk} by user_id={self.user.pk}", text)
