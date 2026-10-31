from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.notes_actions.models import Action, ActionStatus
from tradepilot_apps.notes_actions.tests.base import DUE, EARLIER, NotesActionsTestCase


class ActionCreationTests(NotesActionsTestCase):
    def make(self, **fields) -> Action:
        return Action.create(**{"company_id": self.company.pk, "title": "Send catalogue", "action_type": "SEND_CATALOGUE",
                                "created_by_id": self.sales.pk, **fields})

    def test_a_new_action_is_a_draft_without_an_assignee(self) -> None:
        action = self.make()
        self.assertEqual((action.status, action.priority, action.origin, action.is_active), ("DRAFT", "MEDIUM", "MANUAL", True))
        for column in ("assigned_to", "due_at", "outcome", "completed_at", "source_suggestion", "channel", "contact"):
            self.assertIsNone(getattr(action, column), column)

    def test_the_channel_follows_the_type_for_email_call_and_meeting(self) -> None:
        for kind, channel in (("EMAIL", "EMAIL"), ("CALL", "CALL"), ("MEETING", "MEETING"), ("FOLLOW_UP", None)):
            self.assertEqual(self.make(action_type=kind).channel, channel, kind)
        self.assertEqual(self.make(action_type="EMAIL", channel="LINKEDIN").channel, "LINKEDIN")

    def test_scheduling_needs_an_assignee_and_a_due_time(self) -> None:
        for fields in ({}, {"assigned_to_id": self.sales.pk}, {"due_at": DUE}):
            with self.subTest(fields=fields), self.assertRaises(BusinessRuleError):
                self.make(status="OPEN", **fields)
        self.assertEqual(self.make(status="OPEN", assigned_to_id=self.sales.pk, due_at=DUE).status, "OPEN")

    def test_a_new_action_cannot_start_in_progress_or_done(self) -> None:
        for status in ("IN_PROGRESS", "DONE", "CANCELLED"):
            with self.subTest(status=status), self.assertRaises(BusinessRuleError):
                self.make(status=status)

    def test_text_is_cleaned_and_the_title_is_required(self) -> None:
        action = self.make(title="  Call back ", subject=" ", message="  talk about MOQ  ")
        self.assertEqual((action.title, action.subject, action.message), ("Call back", None, "talk about MOQ"))
        with self.assertRaises(BusinessRuleError):
            self.make(title="  ")

    def test_the_contact_must_belong_to_the_same_company(self) -> None:
        self.assertEqual(self.make(contact_id=self.contact.pk).contact, self.contact)
        with self.assertRaises(BusinessRuleError):
            self.make(contact_id=self.other_contact.pk)
        action = Action(company=self.company, title="x", action_type="CALL", created_by=self.sales, contact=self.other_contact)
        with self.assertRaises(ValidationError):
            action.clean()

    def test_only_an_active_user_can_be_assigned(self) -> None:
        gone = User.objects.create_user("gone@example.com", "correct-horse-battery-9", name="Gone", is_active=False)
        for user_id in (gone.pk, 99999):
            with self.subTest(user_id=user_id), self.assertRaises(ValidationErrors) as caught:
                self.make(assigned_to_id=user_id)
            self.assertIn("assigned_to_id", str(caught.exception.errors))

    def test_system_written_columns_cannot_be_given(self) -> None:
        for column in ("origin", "source_suggestion_id", "completed_at", "is_active"):
            with self.subTest(column=column), self.assertRaises(ValidationErrors):
                self.make(**{column: "x"})

    def test_a_quotation_belongs_only_to_a_quotation_action(self) -> None:
        action = self.make(action_type="SEND_QUOTATION", quotation_value=Decimal("1250.50"), quotation_currency=" eur ")
        self.assertEqual((action.quotation_value, action.quotation_currency), (Decimal("1250.50"), "EUR"))
        for fields in ({"quotation_value": Decimal("1")}, {"quotation_currency": "EUR"}):
            with self.subTest(fields=fields):
                with self.assertRaises(BusinessRuleError):  # said in words by the method ...
                    self.make(action_type="CALL", **fields)
                with self.assertRaises(IntegrityError), transaction.atomic():  # ... and still refused by the database
                    Action.objects.create(company=self.company, title="x", action_type="CALL", created_by=self.sales, **fields)
        with self.assertRaises(BusinessRuleError):  # a value needs a currency
            self.make(action_type="SEND_QUOTATION", quotation_value=Decimal("1"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Action.objects.create(company=self.company, title="x", action_type="SEND_QUOTATION", created_by=self.sales,
                                  quotation_value=Decimal("1"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(action_type="SEND_QUOTATION", quotation_value=Decimal("-1"), quotation_currency="EUR")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(action_type="SEND_QUOTATION", quotation_currency="EURO")

    def test_enums_are_restricted(self) -> None:
        for column, bad in (("action_type", "TELEPATHY"), ("priority", "URGENT"), ("outcome", "WON"), ("response_sentiment", "ANGRY")):
            with self.subTest(column=column), self.assertRaises(ValidationError):
                Action(company=self.company, title="x", created_by=self.sales, **{"action_type": "CALL", column: bad}).full_clean()


class ActionRuleTests(NotesActionsTestCase):
    """The database says no even when the service is bypassed."""

    def raw(self, **fields) -> Action:
        return Action.objects.create(**{"company": self.company, "title": "x", "action_type": "CALL", "created_by": self.sales, **fields})

    def test_done_needs_a_completion_time_and_an_outcome(self) -> None:
        self.raw(status="DONE", assigned_to=self.sales, completed_at=DUE, outcome="INTERESTED")
        for fields in ({}, {"completed_at": DUE}, {"outcome": "INTERESTED"}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.raw(status="DONE", assigned_to=self.sales, **fields)

    def test_an_active_action_needs_an_assignee_but_a_draft_or_cancelled_one_does_not(self) -> None:
        self.raw(status="DRAFT")
        self.raw(status="CANCELLED")
        for status in ("OPEN", "IN_PROGRESS"):
            with self.subTest(status=status), self.assertRaises(IntegrityError), transaction.atomic():
                self.raw(status=status, due_at=DUE)

    def test_an_open_action_needs_a_due_time(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(status="OPEN", assigned_to=self.sales)
        self.raw(status="IN_PROGRESS", assigned_to=self.sales)

    def test_origin_and_source_suggestion_go_together(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(origin="ACCEPTED_SUGGESTION")
        suggestion = make_suggestion(self.company, "k1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(origin="MANUAL", source_suggestion=suggestion)
        self.raw(origin="ACCEPTED_SUGGESTION", source_suggestion=suggestion)

    def test_a_suggestion_can_become_only_one_action(self) -> None:
        suggestion = make_suggestion(self.company, "k2")
        self.raw(origin="ACCEPTED_SUGGESTION", source_suggestion=suggestion)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.raw(origin="ACCEPTED_SUGGESTION", source_suggestion=suggestion)


class ActionTransitionTests(NotesActionsTestCase):
    def make(self, status: str = "DRAFT", **fields) -> Action:
        extra = {"assigned_to_id": self.sales.pk, "due_at": DUE} if status != "DRAFT" else {}
        return Action.create(self.company.pk, "Follow up", "FOLLOW_UP", self.sales.pk, status=status, **{**extra, **fields})

    def move(self, action: Action, to: str, actor=None, **fields) -> Action:
        return Action.transition(action.pk, to, actor or self.sales, **fields)

    def test_the_whole_happy_path(self) -> None:
        action = self.make()
        action = self.move(action, "OPEN", assigned_to_id=self.sales.pk, due_at=DUE)
        action = self.move(action, "IN_PROGRESS")
        done = self.move(action, "DONE", outcome="INTERESTED", response_sentiment="POSITIVE", outcome_note="Wants samples")
        self.assertEqual((done.status, done.outcome, done.response_sentiment), ("DONE", "INTERESTED", "POSITIVE"))
        self.assertIsNotNone(done.completed_at)

    def test_every_allowed_move_works_and_every_other_is_refused(self) -> None:
        allowed = {("DRAFT", "OPEN"), ("DRAFT", "CANCELLED"), ("OPEN", "IN_PROGRESS"), ("OPEN", "DONE"), ("OPEN", "CANCELLED"),
                   ("IN_PROGRESS", "DONE"), ("IN_PROGRESS", "CANCELLED"), ("DONE", "OPEN"), ("CANCELLED", "OPEN")}
        statuses = [s.value for s in ActionStatus]
        for source in statuses:
            for target in statuses:
                with self.subTest(move=f"{source}->{target}"):
                    action = self.arrive_at(source)
                    kwargs = {"outcome": "OTHER", "outcome_note": "reason", "assigned_to_id": self.sales.pk, "due_at": DUE}
                    if (source, target) in allowed:
                        self.assertEqual(self.move(action, target, **kwargs).status, target)
                    else:
                        with self.assertRaises(BusinessRuleError):
                            self.move(action, target, **kwargs)

    def arrive_at(self, status: str) -> Action:
        action = self.make()
        if status == "DRAFT":
            return action
        if status == "CANCELLED":
            return self.move(action, "CANCELLED")
        action = self.move(action, "OPEN", assigned_to_id=self.sales.pk, due_at=DUE)
        if status == "IN_PROGRESS":
            return self.move(action, "IN_PROGRESS")
        if status == "DONE":
            return self.move(action, "DONE", outcome="OTHER")
        return action

    def test_scheduling_a_draft_needs_an_assignee_and_a_due_time(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.move(self.make(), "OPEN")
        with self.assertRaises(BusinessRuleError):
            self.move(self.make(), "OPEN", assigned_to_id=self.sales.pk)
        self.assertEqual(Action.objects.filter(status="OPEN").count(), 0)

    def test_done_needs_an_outcome_and_not_applicable_is_allowed(self) -> None:
        action = self.make("OPEN")
        with self.assertRaises(BusinessRuleError):
            self.move(action, "DONE")
        self.assertEqual(Action.objects.get(pk=action.pk).status, "OPEN")
        done = self.move(action, "DONE", outcome="NOT_APPLICABLE")
        self.assertEqual(done.outcome, "NOT_APPLICABLE")

    def test_reopening_needs_a_reason_and_clears_the_completion_time(self) -> None:
        done = self.move(self.make("OPEN"), "DONE", outcome="NO_RESPONSE")
        with self.assertRaises(BusinessRuleError):
            self.move(done, "OPEN")
        with self.assertRaises(BusinessRuleError):
            self.move(done, "OPEN", outcome_note="   ")
        reopened = self.move(done, "OPEN", outcome_note="Customer replied late")
        self.assertEqual((reopened.status, reopened.completed_at, reopened.outcome_note), ("OPEN", None, "Customer replied late"))

    def test_a_cancelled_draft_without_a_due_time_cannot_be_reopened_blind(self) -> None:
        cancelled = self.move(self.make(), "CANCELLED")
        with self.assertRaises(BusinessRuleError):
            self.move(cancelled, "OPEN", outcome_note="Revived")
        self.assertEqual(self.move(cancelled, "OPEN", outcome_note="Revived", assigned_to_id=self.sales.pk, due_at=DUE).status, "OPEN")

    def test_a_failed_move_changes_nothing(self) -> None:
        action = self.make("OPEN")
        with self.assertRaises(BusinessRuleError):
            self.move(action, "DONE", response_sentiment="NEGATIVE", outcome_note="draft thought")
        stored = Action.objects.get(pk=action.pk)
        self.assertEqual((stored.status, stored.response_sentiment, stored.outcome_note), ("OPEN", None, None))

    def test_who_may_change_an_action(self) -> None:
        action = Action.create(self.company.pk, "x", "CALL", self.sales.pk, status="OPEN", assigned_to_id=self.other_sales.pk, due_at=DUE)
        for person in (self.sales, self.other_sales, self.manager, self.admin):  # creator, assignee, manager, admin
            self.assertEqual(Action.update(action.pk, {"title": f"by {person.name}"}, person).title, f"by {person.name}")
        stranger = User.objects.create_user("stranger@example.com", "correct-horse-battery-9", name="Stranger")
        for person in (stranger, None):
            with self.assertRaises(ForbiddenError):
                Action.update(action.pk, {"title": "no"}, person)
            with self.assertRaises(ForbiddenError):
                Action.transition(action.pk, "IN_PROGRESS", person)
            with self.assertRaises(ForbiddenError):
                Action.remove(action.pk, person)
        self.admin.is_active = False
        with self.assertRaises(ForbiddenError):
            Action.update(action.pk, {"title": "no"}, self.admin)

    def test_update_cannot_move_the_status_or_break_the_scheduling_rule(self) -> None:
        action = self.make("OPEN")
        with self.assertRaises(ValidationErrors):
            Action.update(action.pk, {"status": "DONE"}, self.sales)
        with self.assertRaises(BusinessRuleError):
            Action.update(action.pk, {"due_at": None}, self.sales)
        with self.assertRaises(BusinessRuleError):
            Action.update(action.pk, {"assigned_to_id": None}, self.sales)
        draft = self.make()
        self.assertIsNone(Action.update(draft.pk, {"assigned_to_id": None, "due_at": None}, self.sales).due_at)

    def test_removed_actions_disappear(self) -> None:
        action = self.make()
        Action.remove(action.pk, self.sales)
        self.assertIsNone(Action.get(action.pk, ["action_id"]))
        with self.assertRaises(NotFoundError):
            Action.transition(action.pk, "CANCELLED", self.sales)

    def test_overdue_is_derived_never_stored(self) -> None:
        late = self.make("OPEN", due_at=EARLIER)
        soon = self.make("OPEN", due_at=timezone.now() + timedelta(days=1))
        draft = self.make(due_at=EARLIER)
        done = self.move(self.make("OPEN", due_at=EARLIER), "DONE", outcome="OTHER")
        self.assertEqual([a.is_overdue for a in (late, soon, draft, done)], [True, False, False, False])
        self.assertNotIn("is_overdue", {f.name for f in Action._meta.get_fields()})
        self.assertTrue(self.move(late, "IN_PROGRESS").is_overdue)


class LogActivityTests(NotesActionsTestCase):
    def test_logging_activity_creates_one_done_action(self) -> None:
        before = Action.objects.count()
        action = Action.log_activity(self.company.pk, "CALL", "INTERESTED", self.sales.pk, contact_id=self.contact.pk,
                                     outcome_note="Spoke for 10 minutes")
        self.assertEqual(Action.objects.count(), before + 1)
        self.assertEqual((action.status, action.outcome, action.origin, action.assigned_to, action.channel),
                         ("DONE", "INTERESTED", "MANUAL", self.sales, "CALL"))
        self.assertEqual((action.title, action.contact), ("Call", self.contact))
        self.assertLessEqual(abs(timezone.now() - action.completed_at), timedelta(minutes=1))

    def test_a_title_time_and_assignee_can_be_given(self) -> None:
        action = Action.log_activity(self.company.pk, "MEETING", "MEETING_BOOKED", self.sales.pk, title="Trade fair chat",
                                     completed_at=EARLIER, assigned_to_id=self.other_sales.pk)
        self.assertEqual((action.title, action.completed_at, action.assigned_to), ("Trade fair chat", EARLIER, self.other_sales))

    def test_logging_needs_an_outcome_and_a_contact_from_the_same_company(self) -> None:
        with self.assertRaises(BusinessRuleError):  # said in words by the method ...
            Action.log_activity(self.company.pk, "CALL", None, self.sales.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():  # ... and still refused by the database
            Action.objects.create(company=self.company, title="x", action_type="CALL", created_by=self.sales, status="DONE",
                                  completed_at=timezone.now(), assigned_to=self.sales)
        with self.assertRaises(BusinessRuleError):
            Action.log_activity(self.company.pk, "CALL", "OTHER", self.sales.pk, contact_id=self.other_contact.pk)


def make_suggestion(company, key: str):
    from tradepilot_apps.notes_actions.models import ActionSuggestion

    return ActionSuggestion.objects.create(
        company=company, suggestion_type="NEXT_ACTION", title="Call the buyer", rationale="They asked for pricing",
        generated_by="test-generator", dedupe_key=key)
