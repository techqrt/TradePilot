from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.notes_actions.models.action import TRANSITIONS, ActionStatus

ACTION_LOGGER = "tradepilot_apps.notes_actions.views.action"
SECRET = "Priya Privatename prefers WhatsApp on +44 7700 900123"
ENDPOINTS = [("post", "notes-action-create"), ("put", "notes-action-update"), ("put", "notes-action-update-status"),
             ("delete", "notes-action-delete"), ("get", "notes-action-get"), ("get", "notes-action-get-all"), ("get", "notes-action-count")]


def iso(moment) -> str:
    return moment.isoformat()


def noon(days: int = 0):
    """Noon, local time, `days` from today."""
    return timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=days)


class ActionApiTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other_company = Company.create("Other Co", cls.admin.pk)
        cls.contact = Contact.create(cls.company.pk, "Pat Example", cls.admin.pk)
        cls.other_contact = Contact.create(cls.other_company.pk, "Sam Example", cls.admin.pk)

    def make(self, title: str = "Send catalogue", action_type: str = "SEND_CATALOGUE", *, status: str = "DRAFT", author=None,
             company=None, **fields) -> Action:
        if status == "OPEN":
            fields = {"assigned_to_id": self.user.pk, "due_at": noon(5), **fields}
        return Action.create((company or self.company).pk, title, action_type, (author or self.user).pk, status=status, **fields)

    def add(self, **fields):
        return self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "SEND_CATALOGUE", "title": "Send catalogue", **fields})

    def edit(self, action_id: int, **fields):
        return self.put("notes-action-update", {"action_id": action_id, **fields})

    def move(self, action_id: int, status: str, **fields):
        return self.put("notes-action-update-status", {"action_id": action_id, "status": status, **fields})

    def titles(self, response) -> list[str]:
        return [row["title"] for row in response.json()["data"]["data"]]


class ActionAccessTests(ActionApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for method, name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401)

    def test_each_endpoint_answers_only_its_own_verb(self) -> None:
        for method, name in ENDPOINTS:
            wrong = [m for m in ("get", "post", "put", "delete") if m != method]
            for verb in wrong:
                with self.subTest(endpoint=name, verb=verb):
                    self.assertEqual(getattr(self.client, verb)(reverse(name)).status_code, 405)


class CreateActionApiTests(ActionApiTestCase):
    def test_a_draft_needs_only_a_company_a_type_and_a_title(self) -> None:
        with self.assertLogs(ACTION_LOGGER, level="INFO"):
            response = self.add()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(response.json()["message"], "Action created")
        self.assertEqual((data["status"], data["priority"], data["origin"], data["isOverdue"]), ("DRAFT", "MEDIUM", "MANUAL", False))
        self.assertEqual((data["companyName"], data["createdById"], data["createdByName"]), ("Example Co", self.user.pk, "Example Sales"))
        for unset in ("assignedToId", "dueAt", "completedAt", "outcome", "contactId", "channel", "sourceSuggestionId", "quotationValue"):
            self.assertIsNone(data[unset], unset)

    def test_the_channel_follows_the_type_for_email_call_and_meeting(self) -> None:
        for action_type, channel in (("EMAIL", "EMAIL"), ("CALL", "CALL"), ("MEETING", "MEETING"), ("SEND_SAMPLE", None), ("OTHER", None)):
            with self.subTest(action_type=action_type):
                self.assertEqual(self.add(action_type=action_type).json()["data"]["channel"], channel)
        self.assertEqual(self.add(action_type="FOLLOW_UP", channel="WHATSAPP").json()["data"]["channel"], "WHATSAPP")

    def test_scheduling_needs_someone_assigned_and_a_due_time(self) -> None:
        for fields in ({}, {"assigned_to_id": self.user.pk}, {"due_at": iso(noon(3))}):
            with self.subTest(fields=list(fields)):
                response = self.add(status="OPEN", **fields)
                self.assertEqual(response.status_code, 409, response.content)
                self.assertIn("assignee and a due time", response.json()["message"])
        response = self.add(status="OPEN", assigned_to_id=self.manager.pk, due_at=iso(noon(3)), priority="HIGH")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["assignedToName"], data["priority"]), ("OPEN", "Manager", "HIGH"))
        self.assertFalse(Action.objects.filter(title="Send catalogue", status="DRAFT").exists())

    def test_logging_an_activity_creates_one_finished_action(self) -> None:
        with self.assertLogs(ACTION_LOGGER, level="INFO"):
            response = self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "CALL", "status": "DONE",
                                                         "outcome": "INTERESTED", "contact_id": self.contact.pk})
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(response.json()["message"], "Activity logged")
        self.assertEqual((data["status"], data["outcome"], data["title"], data["channel"]), ("DONE", "INTERESTED", "Call", "CALL"))
        self.assertEqual((data["assignedToId"], data["contactName"], data["isOverdue"]), (self.user.pk, "Pat Example", False))
        self.assertIsNotNone(data["completedAt"])
        self.assertEqual(Action.objects.count(), 1)  # one table, no second activity record

    def test_a_logged_activity_may_name_when_it_happened_and_who_did_it(self) -> None:
        when = timezone.now() - timedelta(days=2)
        data = self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "MEETING", "status": "DONE",
                                                 "outcome": "MEETING_BOOKED", "title": "Trade fair chat", "completed_at": iso(when),
                                                 "assigned_to_id": self.manager.pk}).json()["data"]
        self.assertEqual((data["title"], data["assignedToId"]), ("Trade fair chat", self.manager.pk))
        self.assertEqual(data["completedAt"][:16], when.isoformat()[:16])

    def test_what_logging_and_drafting_each_require(self) -> None:
        base = {"company_id": self.company.pk, "action_type": "CALL"}
        cases = [({"title": "x", "status": "DONE"}, "outcome"),
                 ({"title": "x", "status": "DONE", "outcome": "OTHER", "completed_at": iso(timezone.now() + timedelta(days=1))}, "completed_at"),
                 ({"title": "x", "completed_at": iso(timezone.now())}, "completed_at"), ({}, "title"), ({"title": "   "}, "title")]
        for fields, field in cases:
            with self.subTest(fields=list(fields)):
                response = self.post("notes-action-create", {**base, **fields})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, self.errors(response))

    def test_bad_input_is_a_400_that_names_the_field(self) -> None:
        cases = [({"action_type": "TELEPATHY"}, "action_type"), ({"priority": "URGENT"}, "priority"), ({"channel": "FAX"}, "channel"),
                 ({"outcome": "WON"}, "outcome"), ({"response_sentiment": "ANGRY"}, "response_sentiment"), ({"due_at": "tomorrow"}, "due_at"),
                 ({"status": "IN_PROGRESS"}, "status"), ({"status": "CANCELLED"}, "status"), ({"contact_id": 0}, "contact_id"),
                 ({"quotation_value": "-1"}, "quotation_value"), ({"quotation_value": "1.234"}, "quotation_value"),
                 ({"quotation_currency": "EURO"}, "quotation_currency"), ({"title": "x" * 256}, "title"), ({"subject": "x" * 501}, "subject"),
                 ({"company_id": 0}, "company_id")]
        for fields, field in cases:
            with self.subTest(fields=list(fields)):
                response = self.add(**fields)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, self.errors(response))
        self.assertFalse(Action.objects.exists())

    def test_a_quotation_belongs_only_to_a_quotation_action(self) -> None:
        data = self.add(action_type="SEND_QUOTATION", quotation_value="1250.50", quotation_currency="eur").json()["data"]
        self.assertEqual((Decimal(str(data["quotationValue"])), data["quotationCurrency"]), (Decimal("1250.50"), "EUR"))
        for fields in ({"quotation_value": "10", "quotation_currency": "EUR"}, {"quotation_currency": "EUR"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.add(action_type="CALL", **fields).status_code, 409)
        self.assertEqual(self.add(action_type="SEND_QUOTATION", quotation_value="10").status_code, 409)  # a value needs a currency

    def test_the_company_the_contact_and_the_assignee_must_be_valid(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            self.assertEqual(self.post("notes-action-create", {"company_id": company_id, "action_type": "CALL", "title": "x"}).status_code, 404)
        self.assertEqual(self.add(contact_id=self.other_contact.pk).status_code, 409)
        self.assertEqual(self.add(contact_id=999999).status_code, 400)
        self.other_sales.is_active = False
        self.other_sales.save()
        for user_id in (999999, self.other_sales.pk):
            response = self.add(assigned_to_id=user_id)
            self.assertEqual(response.status_code, 400, response.content)
            self.assertIn("assigned_to_id", self.errors(response))
        self.assertFalse(Action.objects.exists())

    def test_origin_suggestion_creator_and_state_cannot_be_set_by_a_client(self) -> None:
        response = self.add(origin="ACCEPTED_SUGGESTION", source_suggestion_id=1, created_by_id=self.manager.pk, is_active=False,
                            status="DRAFT")
        self.assertEqual(response.status_code, 201, response.content)
        action = Action.objects.get()
        self.assertEqual((action.origin, action.source_suggestion_id, action.created_by_id, action.is_active), ("MANUAL", None, self.user.pk, True))

    def test_personal_data_never_reaches_the_logs(self) -> None:
        with self.assertLogs(ACTION_LOGGER, level="INFO") as logs:
            self.add(title="Ring Priya Privatename", subject=SECRET, message=SECRET, action_type="CALL")
        text = " ".join(logs.output)
        self.assertIn("action_id=", text)
        for private in (SECRET, "Priya", "+44 7700"):
            self.assertNotIn(private, text)
        for entry in ActivityLog.objects.filter(model="Action"):
            self.assertNotIn("Priya", str(entry.details))
        self.assertEqual(ActivityLog.objects.get(model="Action", action="Create").user_id, self.user.pk)


class UpdateActionApiTests(ActionApiTestCase):
    def test_who_may_change_an_action(self) -> None:
        action = self.make(status="OPEN", assigned_to_id=self.other_sales.pk)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.edit(action.pk, title="By the manager").status_code, 200)
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.edit(action.pk, title="By the admin").status_code, 200)
        self.sign_in_as("other.sales@example.com")  # the assignee
        self.assertEqual(self.edit(action.pk, title="By the assignee").status_code, 200)
        self.sign_in_as("sales@example.com")  # the creator
        self.assertEqual(self.edit(action.pk, title="By the creator").json()["data"]["title"], "By the creator")

    def test_a_stranger_cannot_change_anything(self) -> None:
        action = self.make()
        self.sign_in_as("other.sales@example.com")
        response = self.edit(action.pk, title="Hijacked")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertIn("creator, the assignee", response.json()["message"])
        self.assertEqual(Action.objects.get(pk=action.pk).title, "Send catalogue")

    def test_only_the_sent_fields_change_and_the_log_names_no_values(self) -> None:
        action = self.make(priority="LOW", message="old talking points")
        with self.assertLogs(ACTION_LOGGER, level="INFO") as logs:
            response = self.edit(action.pk, priority="HIGH", message=SECRET)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["priority"], data["message"], data["title"]), ("HIGH", SECRET, "Send catalogue"))
        self.assertNotIn("Priya", " ".join(logs.output))
        self.assertIn("priority", " ".join(logs.output))
        entry = ActivityLog.objects.filter(model="Action", action="Update").first()
        self.assertEqual((entry.user_id, entry.method), (self.user.pk, "PUT"))
        self.assertNotIn("Priya", str(entry.details))

    def test_optional_fields_can_be_cleared_with_null_but_not_the_title(self) -> None:
        action = self.make(contact_id=self.contact.pk, subject="Hello", message="Body", due_at=noon(3))
        data = self.edit(action.pk, contact_id=None, subject=None, message=None, due_at=None, channel=None).json()["data"]
        for cleared in ("contactId", "contactName", "subject", "message", "dueAt"):
            self.assertIsNone(data[cleared], cleared)
        for fields in ({"title": None}, {"title": "  "}, {"action_type": None}, {"priority": None}):
            with self.subTest(fields=fields):
                self.assertEqual(self.edit(action.pk, **fields).status_code, 400)

    def test_the_status_cannot_be_changed_here(self) -> None:
        action = self.make()
        self.assertEqual(self.edit(action.pk, title="Renamed", status="DONE", completed_at=iso(timezone.now())).status_code, 200)
        action.refresh_from_db()
        self.assertEqual((action.status, action.completed_at), ("DRAFT", None))

    def test_an_edit_that_would_break_the_state_is_refused_in_words(self) -> None:
        scheduled = self.make(status="OPEN")
        for fields in ({"assigned_to_id": None}, {"due_at": None}):
            with self.subTest(fields=fields):
                self.assertEqual(self.edit(scheduled.pk, **fields).status_code, 409)
        done = Action.log_activity(self.company.pk, "CALL", "INTERESTED", self.user.pk)
        self.assertEqual(self.edit(done.pk, outcome=None).status_code, 409)
        quote = self.make(action_type="SEND_QUOTATION", quotation_value="10", quotation_currency="USD")
        self.assertEqual(self.edit(quote.pk, action_type="CALL").status_code, 409)
        self.assertEqual(self.edit(self.make().pk, quotation_value="10").status_code, 409)
        self.assertEqual(Action.objects.get(pk=scheduled.pk).assigned_to_id, self.user.pk)

    def test_an_action_can_be_handed_to_someone_else(self) -> None:
        action = self.make(status="OPEN")
        self.assertEqual(self.edit(action.pk, assigned_to_id=self.other_sales.pk).json()["data"]["assignedToName"], "Other Sales")
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.edit(action.pk, title="Mine now").status_code, 200)

    def test_contacts_and_assignees_are_checked(self) -> None:
        action = self.make()
        self.assertEqual(self.edit(action.pk, contact_id=self.other_contact.pk).status_code, 409)
        self.assertEqual(self.edit(action.pk, contact_id=999999).status_code, 400)
        self.assertEqual(self.edit(action.pk, assigned_to_id=999999).status_code, 400)

    def test_a_stranger_learns_nothing_about_users_or_contacts(self) -> None:
        action = self.make()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.edit(action.pk, assigned_to_id=999999).status_code, 403)
        self.assertEqual(self.edit(action.pk, contact_id=999999).status_code, 403)

    def test_an_update_that_changes_nothing_is_refused(self) -> None:
        self.assertEqual(self.edit(self.make().pk).status_code, 400)

    def test_missing_and_deactivated_actions_are_a_404(self) -> None:
        gone = self.make()
        Action.remove(gone.pk, self.user)
        elsewhere = self.make(company=self.other_company)
        Company.remove(self.other_company.pk)
        for action_id in (999999, gone.pk, elsewhere.pk):
            with self.subTest(action_id=action_id):
                self.assertEqual(self.edit(action_id, title="x").status_code, 404)
                self.assertEqual(self.move(action_id, "CANCELLED").status_code, 404)
                self.assertEqual(self.delete("notes-action-delete", action_id=action_id).status_code, 404)
        self.assertEqual(Action.objects.get(pk=elsewhere.pk).title, "Send catalogue")
        self.assertEqual(Action.objects.get(pk=elsewhere.pk).status, "DRAFT")
        self.assertTrue(Action.objects.get(pk=elsewhere.pk).is_active)


class StatusTransitionApiTests(ActionApiTestCase):
    def action_in(self, status: str) -> Action:
        """An action in the given status, reached the way a person would."""
        action = self.make(status="OPEN") if status != "DRAFT" else self.make()
        if status == "IN_PROGRESS":
            Action.transition(action.pk, "IN_PROGRESS", self.user)
        elif status == "DONE":
            Action.transition(action.pk, "DONE", self.user, outcome="INTERESTED")
        elif status == "CANCELLED":
            Action.transition(action.pk, "CANCELLED", self.user)
        return Action.objects.get(pk=action.pk)

    def test_every_allowed_and_every_disallowed_move(self) -> None:
        for source in ActionStatus.values:
            for target in ("OPEN", "IN_PROGRESS", "DONE", "CANCELLED"):
                with self.subTest(source=source, target=target):
                    action = self.action_in(source)
                    extra = {"outcome": "OTHER"} if target == "DONE" else ({"outcome_note": "Reopened because ..."} if target == "OPEN" and source in ("DONE", "CANCELLED") else {})
                    if source == "DRAFT" and target == "OPEN":
                        extra = {"assigned_to_id": self.user.pk, "due_at": iso(noon(4))}
                    response = self.move(action.pk, target, **extra)
                    if ActionStatus(target) in TRANSITIONS[ActionStatus(source)]:
                        self.assertEqual(response.status_code, 200, response.content)
                        self.assertEqual(response.json()["data"]["status"], target)
                    else:
                        self.assertEqual(response.status_code, 409, response.content)
                        self.assertIn(f"from {source} to {target}", response.json()["message"])
                        self.assertEqual(Action.objects.get(pk=action.pk).status, source)

    def test_draft_is_never_a_destination(self) -> None:
        self.assertEqual(self.move(self.make().pk, "DRAFT").status_code, 400)

    def test_scheduling_a_draft_can_bring_its_assignee_and_due_time(self) -> None:
        draft = self.make()
        self.assertEqual(self.move(draft.pk, "OPEN").status_code, 409)
        data = self.move(draft.pk, "OPEN", assigned_to_id=self.manager.pk, due_at=iso(noon(2))).json()["data"]
        self.assertEqual((data["status"], data["assignedToName"]), ("OPEN", "Manager"))
        self.assertIsNotNone(data["dueAt"])

    def test_finishing_needs_an_outcome_and_stamps_the_time(self) -> None:
        action = self.make(status="OPEN")
        self.assertEqual(self.move(action.pk, "DONE").status_code, 409)
        data = self.move(action.pk, "DONE", outcome="REQUESTED_PRICING", response_sentiment="POSITIVE", outcome_note="Wants prices by Friday").json()["data"]
        self.assertEqual((data["status"], data["outcome"], data["responseSentiment"], data["isOverdue"]), ("DONE", "REQUESTED_PRICING", "POSITIVE", False))
        self.assertIsNotNone(data["completedAt"])

    def test_a_task_with_no_touchpoint_finishes_as_not_applicable(self) -> None:
        action = self.make("Research the buyer", "RESEARCH_GAP", status="OPEN")
        self.assertEqual(self.move(action.pk, "DONE", outcome="NOT_APPLICABLE").json()["data"]["outcome"], "NOT_APPLICABLE")

    def test_reopening_needs_a_reason_and_clears_the_completion_time_but_keeps_the_outcome(self) -> None:
        done = self.action_in("DONE")
        for note in (None, "", "   "):
            with self.subTest(note=note):
                self.assertEqual(self.move(done.pk, "OPEN", **({"outcome_note": note} if note is not None else {})).status_code, 409)
        data = self.move(done.pk, "OPEN", outcome_note="Buyer came back with a question").json()["data"]
        self.assertEqual((data["status"], data["completedAt"], data["outcome"], data["outcomeNote"]), ("OPEN", None, "INTERESTED", "Buyer came back with a question"))

    def test_a_cancelled_action_can_be_reopened_with_a_reason(self) -> None:
        cancelled = self.action_in("CANCELLED")
        self.assertEqual(self.move(cancelled.pk, "OPEN").status_code, 409)
        self.assertEqual(self.move(cancelled.pk, "OPEN", outcome_note="Plan is back on").json()["data"]["status"], "OPEN")

    def test_who_may_move_an_action(self) -> None:
        action = self.make(status="OPEN", assigned_to_id=self.other_sales.pk)
        self.sign_in_as("other.sales@example.com")  # the assignee
        self.assertEqual(self.move(action.pk, "IN_PROGRESS").status_code, 200)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.move(action.pk, "DONE", outcome="OTHER").status_code, 200)
        stranger = self.make(status="OPEN")
        self.sign_in_as("other.sales@example.com")
        response = self.move(stranger.pk, "IN_PROGRESS")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(Action.objects.get(pk=stranger.pk).status, "OPEN")

    def test_overdue_follows_the_status_and_is_never_stored(self) -> None:
        late = self.make(status="OPEN", due_at=timezone.now() - timedelta(days=2))
        self.assertTrue(self.get("notes-action-get", action_id=late.pk).json()["data"]["isOverdue"])
        self.assertFalse(self.move(late.pk, "DONE", outcome="OTHER").json()["data"]["isOverdue"])
        self.assertNotIn("is_overdue", [field.name for field in Action._meta.get_fields()])

    def test_the_move_is_logged_by_field_names_and_the_note_is_not_logged(self) -> None:
        action = self.make(status="OPEN")
        with self.assertLogs(ACTION_LOGGER, level="INFO") as logs:
            self.move(action.pk, "DONE", outcome="OTHER", outcome_note=SECRET)
        self.assertNotIn("Priya", " ".join(logs.output))
        self.assertIn("to=DONE", " ".join(logs.output))
        for entry in ActivityLog.objects.filter(model="Action"):
            self.assertNotIn("Priya", str(entry.details))

    def test_missing_ids_and_bad_values(self) -> None:
        action = self.make(status="OPEN")
        self.assertEqual(self.move(999999, "DONE", outcome="OTHER").status_code, 404)
        for fields in ({"status": "FINISHED"}, {"status": "DONE", "outcome": "WON"}, {"status": "OPEN", "due_at": "soon"},
                       {"status": "IN_PROGRESS", "assigned_to_id": 0}, {"status": "DONE", "response_sentiment": "ANGRY"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.put("notes-action-update-status", {"action_id": action.pk, **fields}).status_code, 400)
        self.assertEqual(self.move(action.pk, "IN_PROGRESS", assigned_to_id=999999).status_code, 400)


class GetActionApiTests(ActionApiTestCase):
    def test_an_action_comes_back_in_camel_case(self) -> None:
        action = self.make("Quote", "SEND_QUOTATION", contact_id=self.contact.pk, quotation_value="99.90", quotation_currency="GBP")
        response = self.get("notes-action-get", action_id=action.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["actionId"], data["title"], data["actionType"], data["contactName"]), (action.pk, "Quote", "SEND_QUOTATION", "Pat Example"))
        self.assertEqual((Decimal(str(data["quotationValue"])), data["quotationCurrency"]), (Decimal("99.90"), "GBP"))
        self.assertEqual(response.json()["message"], "Action fetched")

    def test_values_selects_fields_and_refuses_unknown_names(self) -> None:
        action = self.make()
        self.assertEqual(self.get("notes-action-get", action_id=action.pk, values="actionId,status").json()["data"], {"actionId": action.pk, "status": "DRAFT"})
        for values in ("password", "created_by", "isActive", "is_overdue"):
            with self.subTest(values=values):
                self.assertEqual(self.get("notes-action-get", action_id=action.pk, values=values).status_code, 400)

    def test_missing_deactivated_and_hidden_actions_are_a_404(self) -> None:
        gone = self.make()
        Action.remove(gone.pk, self.user)
        elsewhere = self.make(company=self.other_company)
        Company.remove(self.other_company.pk)
        for action_id in (999999, gone.pk, elsewhere.pk):
            with self.subTest(action_id=action_id):
                self.assertEqual(self.get("notes-action-get", action_id=action_id).status_code, 404)

    def test_any_signed_in_user_can_read_any_active_action(self) -> None:
        action = self.make(author=self.other_sales)
        self.assertEqual(self.get("notes-action-get", action_id=action.pk).status_code, 200)

    def test_the_id_is_required(self) -> None:
        for params in ({}, {"action_id": "x"}, {"action_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-action-get", **params).status_code, 400)


class ListActionsApiTests(ActionApiTestCase):
    def test_an_empty_list_is_one_empty_page(self) -> None:
        self.assertEqual(self.get("notes-action-get-all").json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_newest_first_with_paging_and_a_due_order(self) -> None:
        for number, due in enumerate((noon(3), noon(1), noon(2), noon(5), noon(4))):
            self.make(f"Action {number}", status="OPEN", due_at=due)
        first = self.get("notes-action-get-all", limit=2)
        data = first.json()["data"]
        self.assertEqual(self.titles(first), ["Action 4", "Action 3"])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertEqual(self.get("notes-action-get-all", limit=2, page_num=4).status_code, 400)
        self.assertEqual(self.titles(self.get("notes-action-get-all", sort_by="dueAt")), ["Action 1", "Action 2", "Action 0", "Action 4", "Action 3"])

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        self.make("Call Pat", "CALL", priority="HIGH", contact_id=self.contact.pk)
        self.make("Email", "EMAIL", status="OPEN", assigned_to_id=self.manager.pk)
        self.make("Elsewhere", "CALL", company=self.other_company)
        done = Action.log_activity(self.company.pk, "MEETING", "MEETING_BOOKED", self.user.pk, title="Met")
        cases = [({"company_id": self.company.pk}, ["Met", "Email", "Call Pat"]), ({"status": "DRAFT"}, ["Elsewhere", "Call Pat"]),
                 ({"status": "DONE"}, ["Met"]), ({"priority": "HIGH"}, ["Call Pat"]), ({"action_type": "CALL"}, ["Elsewhere", "Call Pat"]),
                 ({"channel": "EMAIL"}, ["Email"]), ({"outcome": "MEETING_BOOKED"}, ["Met"]), ({"contact_id": self.contact.pk}, ["Call Pat"]),
                 ({"assigned_to": self.manager.pk}, ["Email"]), ({"assigned_to": "me"}, ["Met"]),
                 ({"company_id": self.company.pk, "action_type": "CALL"}, ["Call Pat"]),
                 ({"status": "", "priority": "", "assigned_to": "", "company_id": "", "due": "", "due_from": "", "due_to": ""}, ["Met", "Elsewhere", "Email", "Call Pat"])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.titles(self.get("notes-action-get-all", **params)), expected)
        self.assertTrue(done.pk)

    def test_assigned_to_me_means_the_signed_in_user(self) -> None:
        self.make("Mine", status="OPEN")
        self.make("Theirs", status="OPEN", assigned_to_id=self.manager.pk)
        self.assertEqual(self.titles(self.get("notes-action-get-all", assigned_to="me")), ["Mine"])
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.titles(self.get("notes-action-get-all", assigned_to="me")), ["Theirs"])

    def test_bad_filters_are_refused(self) -> None:
        for params in ({"status": "FINISHED"}, {"priority": "URGENT"}, {"action_type": "TELEPATHY"}, {"channel": "FAX"}, {"outcome": "WON"},
                       {"assigned_to": "someone"}, {"assigned_to": "-1"}, {"due": "yesterday"}, {"due_from": "soon"}, {"due_to": "31/12/2026"},
                       {"company_id": "x"}, {"filter_key": "password", "filter_value": "x"}, {"filter_key": "message", "filter_value": "x"},
                       {"filter_key": "isOverdue", "filter_value": "true"}, {"sort_by": "nope"}, {"sort_by": "isOverdue"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-action-get-all", **params).status_code, 400)

    def test_the_common_filter_uses_response_field_names(self) -> None:
        self.make("A", priority="HIGH")
        self.make("B")
        self.assertEqual(self.titles(self.get("notes-action-get-all", filter_key="priority", filter_value="HIGH")), ["A"])
        self.assertEqual(self.titles(self.get("notes-action-get-all", filter_key="assignedToId", filter_value=str(self.user.pk))), [])

    def test_due_overdue_today_and_this_week(self) -> None:
        late = self.make("Late", status="OPEN", due_at=timezone.now() - timedelta(days=2))
        later = self.make("Later today", status="OPEN", due_at=timezone.localtime().replace(hour=23, minute=59, second=0, microsecond=0))
        far = self.make("Far away", status="OPEN", due_at=timezone.now() + timedelta(days=10))
        draft = self.make("A draft", due_at=timezone.now() - timedelta(days=2))
        finished = Action.log_activity(self.company.pk, "CALL", "OTHER", self.user.pk, title="Finished", due_at=timezone.now() - timedelta(days=2))
        self.assertEqual(self.titles(self.get("notes-action-get-all", due="overdue")), ["Late"])
        self.assertEqual(self.titles(self.get("notes-action-get-all", due="today")), ["Later today"])
        week = self.titles(self.get("notes-action-get-all", due="this_week"))
        self.assertIn("Later today", week)
        for left_out in ("Far away", "A draft", "Finished"):  # not this week, or not open
            self.assertNotIn(left_out, week)
        rows = {r["title"]: r for r in self.get("notes-action-get-all").json()["data"]["data"]}
        self.assertEqual({t: r["isOverdue"] for t, r in rows.items()},
                         {"Late": True, "Later today": False, "Far away": False, "A draft": False, "Finished": False})
        self.assertTrue(late.pk and later.pk and far.pk and draft.pk and finished.pk)

    def test_the_calendar_range_takes_iso_times_and_covers_every_status(self) -> None:
        self.make("In range open", status="OPEN", due_at=noon(3))
        self.make("In range draft", due_at=noon(3))
        self.make("Too early", status="OPEN", due_at=noon(-10))
        self.make("Too late", status="OPEN", due_at=noon(20))
        start, end = iso(noon(1)), iso(noon(5))
        self.assertEqual(sorted(self.titles(self.get("notes-action-get-all", due_from=start, due_to=end))), ["In range draft", "In range open"])
        self.assertEqual(self.titles(self.get("notes-action-get-all", due_from=iso(noon(10)))), ["Too late"])
        self.assertEqual(self.titles(self.get("notes-action-get-all", due_to=iso(noon(-5)))), ["Too early"])
        z = noon(3).astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(sorted(self.titles(self.get("notes-action-get-all", due_from=z, due_to=z))), ["In range draft", "In range open"])  # both ends included
        self.assertEqual(self.get("notes-action-get-all", due_from=end, due_to=start).status_code, 400)

    def test_search_looks_in_the_title_and_the_subject(self) -> None:
        self.make("Send the AUTUMN catalogue")
        self.make("Chase", subject="About the autumn range")
        self.make("Unrelated")
        self.assertEqual(sorted(self.titles(self.get("notes-action-get-all", search_key="autumn"))), ["Chase", "Send the AUTUMN catalogue"])

    def test_creation_dates_bound_the_list(self) -> None:
        self.make("Today")
        yesterday = (timezone.now() - timedelta(days=1)).strftime("%d-%m-%y")
        self.assertEqual(self.get("notes-action-get-all", from_date=timezone.now().strftime("%d-%m-%y")).json()["data"]["totalCount"], 1)
        self.assertEqual(self.get("notes-action-get-all", to_date=yesterday).json()["data"]["totalCount"], 0)

    def test_values_trims_each_row(self) -> None:
        self.make("A")
        self.assertEqual(set(self.get("notes-action-get-all", values="actionId,isOverdue").json()["data"]["data"][0]), {"actionId", "isOverdue"})

    def test_deleted_actions_and_those_of_deactivated_companies_are_not_listed(self) -> None:
        gone = self.make("Gone")
        self.make("Kept")
        self.make("Hidden", company=self.other_company)
        Action.remove(gone.pk, self.user)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.titles(self.get("notes-action-get-all")), ["Kept"])
        self.assertEqual(self.get("notes-action-get-all", company_id=self.other_company.pk).status_code, 404)
        self.assertEqual(self.get("notes-action-get-all", company_id=999999).status_code, 404)
        self.assertTrue(Action.objects.filter(pk=gone.pk, is_active=False).exists())  # kept for audit

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        for number in range(3):
            self.make(f"Small {number}", status="OPEN", contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as small:
            self.get("notes-action-get-all")
        for number in range(12):
            self.make(f"Large {number}", status="OPEN", contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as large:
            self.get("notes-action-get-all", limit=50)
        self.assertEqual(len(small), len(large))


class CountActionsApiTests(ActionApiTestCase):
    def test_it_counts_per_status_and_overdue(self) -> None:
        self.make("Draft")
        self.make("Open", status="OPEN")
        self.make("Late", status="OPEN", due_at=timezone.now() - timedelta(days=1))
        Action.log_activity(self.company.pk, "CALL", "OTHER", self.user.pk, title="Done")
        response = self.get("notes-action-count")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Actions counted")
        self.assertEqual(response.json()["data"], {"total": 4, "overdue": 1, "byStatus": {"DRAFT": 1, "OPEN": 2, "IN_PROGRESS": 0, "DONE": 1, "CANCELLED": 0}})

    def test_an_empty_count_has_every_status_at_zero(self) -> None:
        self.assertEqual(self.get("notes-action-count").json()["data"],
                         {"total": 0, "overdue": 0, "byStatus": {"DRAFT": 0, "OPEN": 0, "IN_PROGRESS": 0, "DONE": 0, "CANCELLED": 0}})

    def test_it_takes_the_same_filters_as_the_list(self) -> None:
        self.make("Mine", status="OPEN")
        self.make("Theirs", status="OPEN", assigned_to_id=self.manager.pk, due_at=timezone.now() - timedelta(days=3))
        self.make("Elsewhere", company=self.other_company)
        for params, total, overdue in (({"assigned_to": "me"}, 1, 0), ({"assigned_to": self.manager.pk}, 1, 1), ({"company_id": self.company.pk}, 2, 1),
                                       ({"due": "overdue"}, 1, 1), ({"status": "DRAFT"}, 1, 0), ({"search_key": "mine"}, 1, 0)):
            with self.subTest(params=params):
                data = self.get("notes-action-count", **params).json()["data"]
                self.assertEqual((data["total"], data["overdue"]), (total, overdue))

    def test_hidden_actions_and_bad_filters(self) -> None:
        self.make("Hidden", company=self.other_company)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.get("notes-action-count").json()["data"]["total"], 0)
        self.assertEqual(self.get("notes-action-count", company_id=self.other_company.pk).status_code, 404)
        self.assertEqual(self.get("notes-action-count", status="NOPE").status_code, 400)


class DeleteActionApiTests(ActionApiTestCase):
    def test_who_may_delete(self) -> None:
        for email in ("sales@example.com", "other.sales@example.com", "manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                action = self.make(status="OPEN", assigned_to_id=self.other_sales.pk)
                self.sign_in_as(email)
                with self.assertLogs(ACTION_LOGGER, level="INFO"):
                    response = self.delete("notes-action-delete", action_id=action.pk)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json(), {"status": True, "message": "Action deleted"})
                self.assertFalse(Action.objects.get(pk=action.pk).is_active)

    def test_a_stranger_cannot_delete(self) -> None:
        action = self.make()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.delete("notes-action-delete", action_id=action.pk).status_code, 403)
        self.assertTrue(Action.objects.get(pk=action.pk).is_active)

    def test_deleting_twice_or_deleting_nothing(self) -> None:
        action = self.make()
        self.assertEqual(self.delete("notes-action-delete", action_id=action.pk).status_code, 200)
        self.assertEqual(self.delete("notes-action-delete", action_id=action.pk).status_code, 404)
        self.assertEqual(self.delete("notes-action-delete", action_id=999999).status_code, 404)
        self.assertEqual(self.delete("notes-action-delete").status_code, 400)
        self.assertEqual(self.get("notes-action-get", action_id=action.pk).status_code, 404)


class DueWindowBoundaryTests(ActionApiTestCase):
    """`today` and `this_week` with the clock frozen on Wednesday 4 November 2026, 15:00 UTC, so the edges are exact.
    Today is 4 November; the week is Monday 2 November to Sunday 8 November (Monday 9 November 00:00 is next week)."""

    NOW = datetime(2026, 11, 4, 15, 0, tzinfo=dt_timezone.utc)

    def at(self, day: int, hour: int = 0, minute: int = 0, month: int = 11):
        return datetime(2026, month, day, hour, minute, tzinfo=dt_timezone.utc)

    def listed(self, due: str) -> list[str]:
        from unittest import mock

        with mock.patch("django.utils.timezone.now", return_value=self.NOW):
            return sorted(row["title"] for row in Action.get_all(["title"], due=due))

    def test_today_runs_from_midnight_to_the_next_midnight(self) -> None:
        for title, when in (("Yesterday 23:59", self.at(3, 23, 59)), ("Today 00:00", self.at(4)), ("Today 23:59", self.at(4, 23, 59)),
                            ("Tomorrow 00:00", self.at(5))):
            self.make(title, status="OPEN", due_at=when)
        self.assertEqual(self.listed("today"), ["Today 00:00", "Today 23:59"])

    def test_the_week_runs_from_monday_midnight_to_the_next_monday_midnight(self) -> None:
        for title, when in (("Sunday before", self.at(1, 23, 59)), ("Monday 00:00", self.at(2)), ("Sunday 23:59", self.at(8, 23, 59)),
                            ("Next Monday 00:00", self.at(9)), ("Next Monday noon", self.at(9, 12))):
            self.make(title, status="OPEN", due_at=when)
        self.assertEqual(self.listed("this_week"), ["Monday 00:00", "Sunday 23:59"])

    def test_overdue_is_relative_to_now(self) -> None:
        self.make("Two hours ago", status="OPEN", due_at=self.at(4, 13))
        self.make("In an hour", status="OPEN", due_at=self.at(4, 16))
        self.assertEqual(self.listed("overdue"), ["Two hours ago"])
