import json
from datetime import datetime, timezone

from django.db import IntegrityError, transaction
from django.test import RequestFactory
from django.urls import reverse

from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.tests.test_users_api import NEW_PASSWORD, UserApiTestCase
from tradepilot_apps.activity_log import signals
from tradepilot_apps.activity_log.context import current_request
from tradepilot_apps.activity_log.models import ActivityLog, ArchiveLog
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.evidence.tests.factories import make_claim
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.notes_actions.models import Note

SECRET_BODY = "The buyer's mobile is +49 170 0000000"
SECRET_EMAIL = "pat.private@example.com"


class InRequest:
    """Runs code as if inside a request from a signed-in person, the way the middleware would."""

    def __init__(self, user=None, method="POST", path="/api/v1/example/", **meta) -> None:
        meta = {"HTTP_USER_AGENT": "test-agent/1.0", "REMOTE_ADDR": "203.0.113.7", **meta}
        request = RequestFactory().generic(method, path, **meta)
        request.user = user
        request.request_id = "req-1234567890"
        self.request = request

    def __enter__(self) -> "InRequest":
        self.token = current_request.set(self.request)
        return self

    def __exit__(self, *exc) -> None:
        current_request.reset(self.token)


class ActivityLogTests(EvidenceTestCase):
    def last(self, **filters) -> ActivityLog:
        return ActivityLog.objects.filter(**filters).first()

    def test_nothing_is_logged_outside_a_request(self) -> None:
        Company.create("Quiet Co", self.admin.pk)
        self.assertEqual(ActivityLog.objects.count(), 0)

    def test_a_create_records_who_where_and_which_fields(self) -> None:
        with InRequest(self.sales):
            company = Company.create("Loud Co", self.sales.pk, primary_domain="loud.example.com")
        entry = self.last(model="Company")
        self.assertEqual((entry.action, entry.user, entry.method, entry.end_point), ("Create", self.sales, "POST", "/api/v1/example/"))
        self.assertEqual((entry.ip_address, entry.user_agent, entry.request_id), ("203.0.113.7", "test-agent/1.0", "req-1234567890"))
        self.assertEqual(entry.details["id"], company.pk)
        self.assertIn("display_name", entry.details["fields"])
        self.assertIn("primary_domain", entry.details["fields"])
        self.assertNotIn("updated_at", entry.details["fields"])
        self.assertIsNotNone(entry.created_at)

    def test_an_update_records_only_the_changed_field_names(self) -> None:
        company = Company.create("Before Co", self.admin.pk)
        with InRequest(self.admin, "PATCH"):
            Company.update(company.pk, {"display_name": "After Co"})
        entry = self.last(model="Company", action="Update")
        self.assertEqual(entry.method, "PATCH")
        self.assertEqual(set(entry.details), {"id", "fields"})
        self.assertIn("display_name", entry.details["fields"])
        self.assertNotIn("primary_domain", entry.details["fields"])

    def test_a_save_that_changes_nothing_logs_nothing(self) -> None:
        company = Company.create("Same Co", self.admin.pk)
        with InRequest(self.admin):
            company.save()
        self.assertEqual(ActivityLog.objects.filter(action="Update").count(), 0)

    def test_update_fields_limits_what_is_compared(self) -> None:
        company = Company.create("Narrow Co", self.admin.pk)
        company.display_name = "Changed But Not Saved"
        company.primary_domain = "saved.example.com"
        with InRequest(self.admin):
            company.save(update_fields=["primary_domain"])
        self.assertEqual(self.last(model="Company", action="Update").details["fields"], ["primary_domain"])

    def test_a_delete_records_only_the_id(self) -> None:
        source = make_claim(self.company, self.status_field, "x")
        with InRequest(self.admin, "DELETE"):
            ProfileField.objects.create(company=self.company, field_definition=self.status_field, value="x", verification_status="UNVERIFIED").delete()
        entry = self.last(model="ProfileField", action="Delete")
        self.assertEqual(set(entry.details), {"id"})
        self.assertIsNotNone(source.pk)

    def test_values_never_reach_the_log(self) -> None:
        with InRequest(self.sales):
            note = Note.create(self.company.pk, SECRET_BODY, self.sales.pk)
            Note.update(note.pk, {"content": SECRET_BODY + " (edited)"}, self.sales)
            contact = Contact.create(self.company.pk, "Pat Private", self.sales.pk, email=SECRET_EMAIL, phone="+49 170 1111111")
            Contact.update(contact.pk, {"email": "other.private@example.com"})
        dump = json.dumps(list(ActivityLog.objects.values()), default=str)
        for secret in (SECRET_BODY, SECRET_EMAIL, "other.private", "Pat Private", "+49 170"):
            self.assertNotIn(secret, dump)
        self.assertIn("content", self.last(model="Note", action="Update").details["fields"])
        self.assertIn("email", self.last(model="Contact", action="Update").details["fields"])

    def test_every_entry_has_only_an_id_and_field_names(self) -> None:
        with InRequest(self.sales):
            Note.create(self.company.pk, SECRET_BODY, self.sales.pk)
            Contact.create(self.company.pk, "Pat Private", self.sales.pk, email=SECRET_EMAIL)
        for entry in ActivityLog.objects.all():
            self.assertLessEqual(set(entry.details), {"id", "fields"})
            self.assertIsInstance(entry.details["id"], int)
            self.assertTrue(all(isinstance(name, str) and name.isidentifier() for name in entry.details.get("fields", [])))

    def test_linking_claims_is_logged_by_field_name(self) -> None:
        note = Note.create(self.company.pk, "text", self.sales.pk)
        claim = make_claim(self.company, self.status_field, "x")
        with InRequest(self.sales):
            note.evidence_claims.add(claim)
        entry = self.last(model="Note", action="Update")
        self.assertEqual((entry.details["id"], entry.details["fields"]), (note.pk, ["evidence_claims"]))
        other = Note.create(self.company.pk, "more text", self.sales.pk)
        with InRequest(self.sales):
            claim.notes_actions_note_set.add(other)  # known limit: a link made from the claim's side is not logged
        self.assertEqual(ActivityLog.objects.filter(model__in=["Note", "EvidenceClaim"], action="Update").count(), 1)

    def test_an_anonymous_request_is_logged_without_a_user(self) -> None:
        from django.contrib.auth.models import AnonymousUser

        with InRequest(AnonymousUser()):
            Company.create("Anon Co", self.admin.pk)
        self.assertIsNone(self.last(model="Company").user)

    def test_the_forwarded_for_header_is_never_trusted(self) -> None:
        with InRequest(self.admin, HTTP_X_FORWARDED_FOR="198.51.100.99"):
            Company.create("Spoof Co", self.admin.pk)
        self.assertEqual(self.last(model="Company").ip_address, "203.0.113.7")

    def test_long_headers_are_cut_not_rejected(self) -> None:
        with InRequest(self.admin, "POST", "/api/v1/" + "x" * 400, HTTP_USER_AGENT="u" * 5000):
            Company.create("Long Co", self.admin.pk)
        entry = self.last(model="Company")
        self.assertEqual((len(entry.end_point), len(entry.user_agent)), (255, 1000))

    def test_a_failing_log_write_never_stops_the_change(self) -> None:
        from unittest import mock

        with InRequest(self.admin), mock.patch.object(ActivityLog.objects, "create", side_effect=RuntimeError("log is down")), \
                self.assertLogs("tradepilot_apps.activity_log.signals", "ERROR"):
            company = Company.create("Resilient Co", self.admin.pk)
        self.assertTrue(Company.objects.filter(pk=company.pk).exists())

    def test_a_failing_log_write_does_not_poison_the_surrounding_transaction(self) -> None:
        from unittest import mock

        with InRequest(self.admin), transaction.atomic(), mock.patch.object(
            ActivityLog.objects, "create", side_effect=IntegrityError("log is down")
        ), self.assertLogs("tradepilot_apps.activity_log.signals", "ERROR"):
            Company.create("Still Fine Co", self.admin.pk)
            Company.create("Also Fine Co", self.admin.pk)
        self.assertEqual(Company.objects.filter(display_name__in=["Still Fine Co", "Also Fine Co"]).count(), 2)

    def test_the_log_is_written_inside_a_savepoint(self) -> None:
        """SQLite carries on after a failed insert but PostgreSQL aborts the whole transaction, so the log insert
        must sit in its own savepoint. Checked by structure because SQLite cannot show the difference."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with InRequest(self.admin), CaptureQueriesContext(connection) as queries:
            Company.create("Savepoint Co", self.admin.pk)
        statements = [q["sql"] for q in queries.captured_queries]
        position = next(i for i, sql in enumerate(statements) if sql.startswith('INSERT INTO "activity_log"'))
        self.assertTrue(statements[position - 1].startswith("SAVEPOINT"), statements[position - 1])
        self.assertTrue(statements[position + 1].startswith("RELEASE SAVEPOINT"), statements[position + 1])

    def test_the_log_and_token_bookkeeping_do_not_log_themselves(self) -> None:
        with InRequest(self.admin):
            ActivityLog.objects.create(action="Create", model="Probe", details={"id": 1})
            from tradepilot_apps.accounts.models import IssuedRefreshToken  # noqa: F401
        self.assertEqual(ActivityLog.objects.filter(model="ActivityLog").count(), 0)
        self.assertEqual(ActivityLog.objects.filter(model="IssuedRefreshToken").count(), 0)

    def test_handlers_are_registered_once_per_model(self) -> None:
        from django.db.models.signals import post_save

        before = len(post_save.receivers)
        signals.register_all()
        signals.register_all()
        self.assertEqual(len(post_save.receivers), before)

    def test_every_business_model_is_covered_and_the_log_is_not(self) -> None:
        from django.apps import apps
        from django.db.models.signals import post_save

        covered = {
            model._meta.label for model in apps.get_models()
            if any(r[0][0] == f"activity_log_post_save_{model._meta.label}" for r in post_save.receivers)
        }
        project = {m._meta.label for m in apps.get_models() if m.__module__.startswith("tradepilot_apps.")}
        self.assertEqual(covered, project - signals.EXCLUDED)
        self.assertIn("notes_actions.Note", covered)
        self.assertIn("evidence.EvidenceClaim", covered)
        self.assertNotIn("activity_log.ActivityLog", covered)


class ActivityLogModelTests(EvidenceTestCase):
    def test_the_log_is_newest_first_with_wide_enough_columns(self) -> None:
        first = ActivityLog.objects.create(action="Create", model="OpportunityScoreComponent", details={"id": 1})
        second = ActivityLog.objects.create(action="Update", model="X" * 64, ip_address="2001:db8:85a3:0:0:8a2e:370:7334", details={"id": 2})
        self.assertEqual(list(ActivityLog.objects.all()), [second, first])
        self.assertEqual(first.details, {"id": 1})

    def test_the_log_outlives_the_user(self) -> None:
        person = User.objects.create_user("leaver@example.com", "correct-horse-battery-9", name="Leaver")
        entry = ActivityLog.objects.create(user=person, action="Create", model="Company", details={"id": 1})
        person.delete()
        entry.refresh_from_db()
        self.assertIsNone(entry.user)

    def test_the_archive_keeps_the_dates_of_the_row_it_received(self) -> None:
        then = datetime(2024, 1, 2, 3, 4, tzinfo=timezone.utc)
        row = ArchiveLog.objects.create(action="Create", model="Company", details={"id": 1}, created_at=then, updated_at=then)
        row.refresh_from_db()
        self.assertEqual((row.created_at, row.updated_at), (then, then))
        with self.assertRaises(IntegrityError), transaction.atomic():
            ArchiveLog.objects.create(action="Create", model="Company")  # the dates are not set for it

    def test_the_admin_shows_the_logs_read_only(self) -> None:
        entry = ActivityLog.objects.create(action="Create", model="Company", details={"id": 1})
        self.client.force_login(self.admin)
        for model in ("activitylog", "archivelog"):
            self.assertEqual(self.client.get(reverse(f"admin:activity_log_{model}_changelist")).status_code, 200)
            self.assertEqual(self.client.get(reverse(f"admin:activity_log_{model}_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:activity_log_activitylog_delete", args=[entry.pk])).status_code, 403)
        self.client.post(reverse("admin:activity_log_activitylog_change", args=[entry.pk]), {"model": "Tampered"})
        self.assertEqual(ActivityLog.objects.get(pk=entry.pk).model, "Company")


class ActivityLogThroughRequestsTests(UserApiTestCase):
    def test_a_token_authenticated_api_write_is_attributed_to_the_signed_in_user(self) -> None:
        self.sign_in_as("admin@example.com")
        response = self.create_user(email="made.by.api@example.com", name="Made By Api")
        self.assertEqual(response.status_code, 201, response.content)
        entry = ActivityLog.objects.get(model="User", action="Create")
        self.assertEqual((entry.user, entry.method, entry.end_point), (self.admin, "POST", "/api/v1/auth/user/create/"))
        self.assertTrue(entry.request_id)
        self.assertEqual(entry.request_id, response["X-Request-ID"])
        dump = json.dumps(entry.details)
        for private in ("made.by.api@example.com", "Made By Api", NEW_PASSWORD, "argon2"):
            self.assertNotIn(private, dump)

    def test_a_password_change_logs_the_field_name_and_not_the_hash(self) -> None:
        self.sign_in_as("manager@example.com")
        self.client.put(reverse("auth-user-update-password"), {"current_password": "correct-horse-battery-9", "new_password": NEW_PASSWORD}, format="json")
        entry = ActivityLog.objects.filter(model="User", action="Update", user=self.manager).first()
        self.assertIsNotNone(entry)
        self.assertIn("password", entry.details["fields"])
        self.assertNotIn("argon2", json.dumps(entry.details))

    def test_signing_in_does_not_fill_the_log(self) -> None:
        self.login()
        self.assertEqual(ActivityLog.objects.filter(model__in=["User", "IssuedRefreshToken"]).count(), 0)

    def test_an_admin_site_change_is_logged_with_the_session_user(self) -> None:
        self.client.force_login(self.admin)
        pending = User.objects.create_user("pending@example.com", "correct-horse-battery-9", name="Pending", is_active=False)
        response = self.client.post(reverse("admin:accounts_user_changelist"), {"action": "activate_users", "_selected_action": [pending.pk]})
        self.assertEqual(response.status_code, 302)
        entry = ActivityLog.objects.get(model="User", action="Update")
        self.assertEqual((entry.user, entry.details["id"], entry.details["fields"]), (self.admin, pending.pk, ["is_active"]))
        self.assertTrue(entry.end_point.startswith("/admin/"))
