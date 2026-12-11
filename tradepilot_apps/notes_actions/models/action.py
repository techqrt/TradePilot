from django.conf import settings
from django.core.exceptions import ValidationError
from datetime import datetime, timedelta

from django.db import models, transaction
from django.db.models import BooleanField, Count, ExpressionWrapper, F, Q, Value
from django.db.models.functions import Coalesce, Length
from django.db.models.lookups import Exact
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.common.model_helpers import (
    apply_fields,
    assert_unchanged,
    validated_filter,
    validated_named_filters,
    validated_ordering,
)
from tradepilot_apps.common.models import Channel, Priority, SoftDeleteModel, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none


class ActionType(models.TextChoices):
    EMAIL = "EMAIL"
    CALL = "CALL"
    SEND_SAMPLE = "SEND_SAMPLE"
    SEND_CATALOGUE = "SEND_CATALOGUE"
    SEND_QUOTATION = "SEND_QUOTATION"
    MEETING = "MEETING"
    FOLLOW_UP = "FOLLOW_UP"
    RESEARCH_GAP = "RESEARCH_GAP"
    OTHER = "OTHER"


class ActionStatus(models.TextChoices):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


class ActionOutcome(models.TextChoices):
    NO_RESPONSE = "NO_RESPONSE"
    INTERESTED = "INTERESTED"
    REQUESTED_PRICING = "REQUESTED_PRICING"
    REQUESTED_SAMPLE = "REQUESTED_SAMPLE"
    REQUIREMENT_RECEIVED = "REQUIREMENT_RECEIVED"
    MEETING_BOOKED = "MEETING_BOOKED"
    NOT_INTERESTED = "NOT_INTERESTED"
    OTHER = "OTHER"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ResponseSentiment(models.TextChoices):
    POSITIVE = "POSITIVE"
    NEUTRAL = "NEUTRAL"
    NEGATIVE = "NEGATIVE"


class ActionOrigin(models.TextChoices):
    MANUAL = "MANUAL"
    ACCEPTED_SUGGESTION = "ACCEPTED_SUGGESTION"


# The only moves an action can make. Anything else is refused.
TRANSITIONS = {
    ActionStatus.DRAFT: (ActionStatus.OPEN, ActionStatus.CANCELLED),
    ActionStatus.OPEN: (ActionStatus.IN_PROGRESS, ActionStatus.DONE, ActionStatus.CANCELLED),
    ActionStatus.IN_PROGRESS: (ActionStatus.DONE, ActionStatus.CANCELLED),
    ActionStatus.DONE: (ActionStatus.OPEN,),
    ActionStatus.CANCELLED: (ActionStatus.OPEN,),
}
# Channels that follow from the type of action.
DEFAULT_CHANNEL = {ActionType.EMAIL: Channel.EMAIL, ActionType.CALL: Channel.CALL, ActionType.MEETING: Channel.MEETING}
# What an accepted suggestion becomes. The type of the suggestion says what kind of follow-up it asks for.
SUGGESTION_ACTION_TYPE = {
    "NEXT_ACTION": ActionType.FOLLOW_UP, "OPENING_MESSAGE": ActionType.EMAIL, "APPROACH": ActionType.FOLLOW_UP,
    "TIMING": ActionType.FOLLOW_UP, "CONTACT_TO_APPROACH": ActionType.FOLLOW_UP, "RESEARCH_GAP": ActionType.RESEARCH_GAP,
}
MANAGER_ROLES = ("MANAGER", "ADMIN")
ACTIVE_STATUSES = (ActionStatus.OPEN, ActionStatus.IN_PROGRESS)


class Action(TimestampedModel, SoftDeleteModel):
    """A follow-up a person plans or has done (the UI's "Follow-up"). Entirely manual: the system never writes
    one, except by accepting a suggestion, which a person does. **Nothing here sends a message or tracks opens
    or replies**: an action with a message is a draft that a human sends elsewhere."""

    action_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="actions", verbose_name="Company")
    contact = models.ForeignKey(
        "companies.Contact", null=True, blank=True, on_delete=models.PROTECT, related_name="actions", verbose_name="Contact"
    )
    action_type = models.CharField(max_length=20, choices=ActionType.choices, verbose_name="Action type")
    channel = models.CharField(max_length=10, choices=Channel.choices, null=True, blank=True, verbose_name="Channel")
    title = models.CharField(max_length=255, verbose_name="Title")
    subject = models.CharField(max_length=500, null=True, blank=True, verbose_name="Subject")
    message = models.TextField(null=True, blank=True, verbose_name="Message / talking points")
    status = models.CharField(max_length=12, choices=ActionStatus.choices, default=ActionStatus.DRAFT, verbose_name="Status")
    priority = models.CharField(max_length=6, choices=Priority.choices, default=Priority.MEDIUM, verbose_name="Priority")
    due_at = models.DateTimeField(null=True, blank=True, verbose_name="Due at")
    # Nullable (design lock L5): a draft, or a cancelled action, may have nobody assigned.
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="assigned_actions",
        verbose_name="Assigned to",
    )
    outcome = models.CharField(max_length=25, choices=ActionOutcome.choices, null=True, blank=True, verbose_name="Outcome")
    response_sentiment = models.CharField(
        max_length=10, choices=ResponseSentiment.choices, null=True, blank=True, verbose_name="Response sentiment"
    )
    outcome_note = models.TextField(null=True, blank=True, verbose_name="Outcome note")
    quotation_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, verbose_name="Quotation value")
    quotation_currency = models.CharField(max_length=3, null=True, blank=True, verbose_name="Quotation currency")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Completed at")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="closed_actions", editable=False,
        verbose_name="Closed by",
    )
    sent_at = models.DateTimeField(
        null=True, blank=True, editable=False, verbose_name="Sent at",
        help_text="When TradePilot emailed it (`send`); stays set if the action is reopened, because the email went out",
    )
    origin = models.CharField(max_length=20, choices=ActionOrigin.choices, default=ActionOrigin.MANUAL, verbose_name="Origin")
    source_suggestion = models.OneToOneField(
        "notes_actions.ActionSuggestion", null=True, blank=True, on_delete=models.PROTECT, related_name="accepted_action",
        verbose_name="Source suggestion",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_actions", editable=False, verbose_name="Created by"
    )

    # Status moves only through `transition`; origin and source_suggestion are set only by accepting a suggestion.
    UPDATABLE = {
        "contact_id", "action_type", "channel", "title", "subject", "message", "priority", "due_at", "assigned_to_id",
        "outcome", "response_sentiment", "outcome_note", "quotation_value", "quotation_currency",
    }
    FILTERABLE = {"status", "priority", "action_type", "channel", "outcome", "company_id", "contact_id", "assigned_to_id",
                  "created_by_id", "origin"}
    DUE_FILTERS = ("overdue", "today", "this_week")

    class Meta:
        db_table = "action"
        ordering = ["-created_at", "-action_id"]
        indexes = [
            models.Index(fields=["assigned_to", "status", "due_at"], name="action_assignee_status_due"),
            models.Index(fields=["company", "status"], name="action_company_status"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(status="DONE") | (Q(completed_at__isnull=False) & Q(outcome__isnull=False)),
                name="action_done_is_complete",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["DRAFT", "CANCELLED"]) | Q(assigned_to__isnull=False), name="action_assignee_when_active"
            ),
            models.CheckConstraint(condition=~Q(status="OPEN") | Q(due_at__isnull=False), name="action_open_has_due_date"),
            models.CheckConstraint(
                condition=Q(status__in=["DONE", "CANCELLED"]) | Q(closed_by__isnull=True), name="action_closed_by_only_when_closed"
            ),
            models.CheckConstraint(
                condition=Q(action_type="SEND_QUOTATION") | (Q(quotation_value__isnull=True) & Q(quotation_currency__isnull=True)),
                name="action_quotation_only_for_quotation",
            ),
            models.CheckConstraint(
                condition=Q(quotation_value__isnull=True) | Q(quotation_currency__isnull=False),
                name="action_quotation_value_has_currency",
            ),
            models.CheckConstraint(
                condition=Q(quotation_value__isnull=True) | Q(quotation_value__gte=0), name="action_quotation_not_negative"
            ),
            models.CheckConstraint(
                condition=Q(quotation_currency__isnull=True) | Q(Exact(Length("quotation_currency"), 3)),
                name="action_currency_is_three_letters",
            ),
            models.CheckConstraint(
                condition=(Q(origin="ACCEPTED_SUGGESTION") & Q(source_suggestion__isnull=False))
                | (~Q(origin="ACCEPTED_SUGGESTION") & Q(source_suggestion__isnull=True)),
                name="action_origin_matches_suggestion",
            ),
        ]

    def __str__(self) -> str:
        return f"Action {self.pk} ({self.action_type}, {self.status})"

    @property
    def is_overdue(self) -> bool:
        """Derived, never stored: open or in progress, and past its due time."""
        return self.status in ACTIVE_STATUSES and self.due_at is not None and self.due_at < timezone.now()

    def save(self, *args, **kwargs) -> None:
        self.title = (self.title or "").strip()
        if not self.title:
            raise BusinessRuleError("An action needs a title")
        for name in ("subject", "message", "outcome_note"):
            setattr(self, name, blank_to_none(getattr(self, name)))
        self.quotation_currency = blank_to_none((self.quotation_currency or "").strip().upper())
        if self.channel is None:
            self.channel = DEFAULT_CHANNEL.get(self.action_type)
        self.check_contact_belongs_to_company()
        super().save(*args, **kwargs)

    def check_contact_belongs_to_company(self) -> None:
        if self.contact_id is not None and self.contact.company_id != self.company_id:
            raise BusinessRuleError("The contact must belong to the same company as the action")

    def clean(self) -> None:
        super().clean()
        try:
            self.check_contact_belongs_to_company()
        except BusinessRuleError as error:
            raise ValidationError({"contact": error.message}) from error

    # ---- data access ----

    @staticmethod
    def create(
        company_id: int, title: str, action_type: str, created_by_id: int, status: str = ActionStatus.DRAFT, **optional
    ) -> "Action":
        """A new action is a DRAFT ("save draft") or OPEN ("schedule", which needs an assignee and a due time).
        A finished one is recorded with `log_activity`."""
        if status not in (ActionStatus.DRAFT, ActionStatus.OPEN):
            raise BusinessRuleError("A new action starts as a draft or open; use log_activity for something already done")
        action = Action(company_id=company_id, title=title, action_type=action_type, created_by_id=created_by_id, status=status)
        apply_fields(action, optional, Action.UPDATABLE)
        Action._check_related_exist(optional)
        Action._check_assignee(action)
        Action._check_ready_for(action, status)
        Action._check_consistency(action)
        Action._check_may_plan(action)
        action.save()
        return action

    @staticmethod
    def log_activity(
        company_id: int, action_type: str, outcome: str, created_by_id: int, *, title: str | None = None,
        completed_at=None, **optional,
    ) -> "Action":
        """"Log activity": something that already happened, recorded as one DONE action (one table, not two).
        Whoever logs it is its assignee unless another person is named."""
        if "assigned_to_id" not in optional:
            optional = {**optional, "assigned_to_id": created_by_id}
        if not title:
            title = ActionType(action_type).label if action_type in ActionType.values else ""
        action = Action(
            company_id=company_id, action_type=action_type, created_by_id=created_by_id, status=ActionStatus.DONE,
            outcome=outcome, completed_at=completed_at or timezone.now(), title=title, closed_by_id=created_by_id,
        )
        apply_fields(action, optional, Action.UPDATABLE)
        Action._check_related_exist(optional)
        Action._check_assignee(action)
        Action._check_consistency(action)
        action.save()
        return action

    @staticmethod
    def create_from_suggestion(
        suggestion, created_by, *, title: str | None = None, message: str | None = None, priority: str | None = None,
        assigned_to_id: int | None = None, due_at=None,
    ) -> "Action":
        """What "Use suggestion" does: one action owned by the person who accepted, tied to the suggestion for good.
        It is a DRAFT unless both an assignee and a due time are known. The only place `origin` and `source_suggestion`
        are set; only `ActionSuggestion.accept` calls it, with a person."""
        action = Action(
            company_id=suggestion.company_id, contact_id=suggestion.contact_id,
            action_type=SUGGESTION_ACTION_TYPE[suggestion.suggestion_type], title=title or suggestion.title,
            message=message if message is not None else (suggestion.body or None),
            priority=priority or suggestion.priority_hint or Priority.MEDIUM, assigned_to_id=assigned_to_id, due_at=due_at,
            status=ActionStatus.OPEN if (assigned_to_id and due_at) else ActionStatus.DRAFT,
            created_by=created_by, origin=ActionOrigin.ACCEPTED_SUGGESTION, source_suggestion=suggestion,
        )
        Action._check_assignee(action)
        Action._check_consistency(action)
        Action._check_may_plan(action)
        action.save()
        return action

    @staticmethod
    def update(action_id: int, fields: dict, actor, *, expected_updated_at=None) -> "Action":
        """The creator, the assignee, or a manager or admin may change an action. A key set to None clears that
        column where it may be empty. The status changes only through `transition`."""
        action = Action._get_active(action_id)
        Action._assert_can_change(action, actor)
        assert_unchanged(action, expected_updated_at)  # the caller holds the transaction
        apply_fields(action, fields, Action.UPDATABLE)
        Action._check_related_exist(fields)
        Action._check_assignee(action)
        if action.status == ActionStatus.OPEN:
            Action._check_ready_for(action, ActionStatus.OPEN)
        Action._check_consistency(action)
        planned = action.status in (ActionStatus.DRAFT, *ACTIVE_STATUSES)
        if planned and any(fields.get(name) is not None for name in ("contact_id", "assigned_to_id", "due_at")):
            Action._check_may_plan(action)
        action.save()
        return action

    @staticmethod
    def transition(
        action_id: int, to_status: str, actor, *, outcome: str | None = None, outcome_note: str | None = None,
        response_sentiment: str | None = None, assigned_to_id: int | None = None, due_at=None, expected_updated_at=None,
    ) -> "Action":
        """Moves an action along the allowed table. Scheduling (to OPEN) needs an assignee and a due time;
        finishing (to DONE) needs an outcome (`NOT_APPLICABLE` for tasks with no touchpoint) and stamps the
        time; reopening a finished or cancelled action needs a reason, given as `outcome_note`. Finishing or cancelling
        records who did it (`closed_by`); any other move clears it."""
        with transaction.atomic():
            action = Action._get_active(action_id)
            Action._assert_can_change(action, actor)
            assert_unchanged(action, expected_updated_at)
            if to_status not in TRANSITIONS.get(action.status, ()):
                raise BusinessRuleError(f"An action cannot move from {action.status} to {to_status}")
            if assigned_to_id is not None:
                action.assigned_to_id = assigned_to_id
            if due_at is not None:
                action.due_at = due_at
            if response_sentiment is not None:
                action.response_sentiment = response_sentiment
            if outcome_note is not None:
                action.outcome_note = outcome_note
            Action._check_assignee(action)
            if to_status == ActionStatus.DONE:
                action.outcome = outcome or action.outcome
                if action.outcome is None:
                    raise BusinessRuleError("An action needs an outcome before it is done")
                action.completed_at = timezone.now()
            elif outcome is not None:
                action.outcome = outcome
            if to_status == ActionStatus.OPEN:
                if action.status in (ActionStatus.DONE, ActionStatus.CANCELLED):
                    if not (outcome_note or "").strip():
                        raise BusinessRuleError("Reopening an action needs a reason")
                    action.completed_at = None
                Action._check_ready_for(action, ActionStatus.OPEN)
            action.closed_by_id = actor.pk if to_status in (ActionStatus.DONE, ActionStatus.CANCELLED) else None
            action.status = to_status
            Action._check_consistency(action)
            if to_status in ACTIVE_STATUSES:
                Action._check_may_plan(action)
            action.save()
            return action

    @staticmethod
    def send(action_id: int, actor, deliver, *, expected_updated_at=None) -> "Action":
        """Emails an open or in-progress EMAIL action to its contact with `deliver(action, actor)`, then marks it DONE
        (outcome NO_RESPONSE: sent, waiting for a reply). `deliver` raises when nothing was sent, which leaves the action
        unchanged. One transaction, so a second click waits and then finds the action DONE."""
        with transaction.atomic():
            action = Action._get_active(action_id)
            Action._assert_can_change(action, actor)
            assert_unchanged(action, expected_updated_at)
            Action._check_sendable(action)
            deliver(action, actor)
            now = timezone.now()
            action.status, action.outcome, action.completed_at = ActionStatus.DONE, ActionOutcome.NO_RESPONSE, now
            action.closed_by_id, action.sent_at = actor.pk, now
            Action._check_consistency(action)
            action.save()
            return action

    @staticmethod
    def _check_sendable(action: "Action") -> None:
        if action.status not in ACTIVE_STATUSES:
            raise BusinessRuleError("Only an open or in-progress follow-up can be sent")
        if action.channel != Channel.EMAIL:
            raise BusinessRuleError("Only email follow-ups can be sent; calls, meetings, WhatsApp and LinkedIn are done outside and logged")
        contact = action.contact
        if contact is None or not contact.is_active or contact.company_id != action.company_id:
            raise BusinessRuleError("Choose an active contact of this company before sending")
        if not contact.email:
            raise BusinessRuleError("This contact has no email address")
        if contact.do_not_contact:
            raise BusinessRuleError(Constants.do_not_contact)
        subject = (action.subject or "").strip()
        if not subject or not (action.message or "").strip():
            raise BusinessRuleError("Write a subject and a message before sending")
        if "\n" in subject or "\r" in subject:
            raise BusinessRuleError("The subject must be one line")

    @staticmethod
    def remove(action_id: int, actor) -> None:
        action = Action._get_active(action_id)
        Action._assert_can_change(action, actor)
        action.is_active = False
        action.save()

    @staticmethod
    def count_live_for_assignee(user_id: int) -> int:
        return Action.objects.filter(assigned_to_id=user_id, is_active=True, company__is_active=True, status__in=ACTIVE_STATUSES).count()

    @staticmethod
    def has_live_for_contact(contact_id: int) -> bool:
        return Action.objects.filter(contact_id=contact_id, is_active=True, status__in=ACTIVE_STATUSES).exists()

    @staticmethod
    def get(action_id: int, values: list[str]) -> dict | None:
        return Action._visible().filter(action_id=action_id).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        named_filters: dict | None = None,
        due: str | None = None,
        due_from: datetime | None = None,
        due_to: datetime | None = None,
    ) -> list[dict]:
        """Active actions of active companies. `is_overdue` is computed on every row. `due` is one of overdue,
        today, this_week and looks at open and in-progress actions only; `due_from` / `due_to` bound the due time
        of every action (the calendar view)."""
        actions = Action._filtered(filter_key, filter_value, search_key, from_date, to_date, named_filters, due, due_from, due_to)
        return list(actions.order_by(*Action._undated_last(validated_ordering(Action, ordering))).values(*values))

    @staticmethod
    def _undated_last(order: list[str]) -> list:
        """Sorting by due time puts follow-ups with no due time last, ascending or descending."""
        return [(F("due_at").desc(nulls_last=True) if item.startswith("-") else F("due_at").asc(nulls_last=True))
                if item.lstrip("-") == "due_at" else item for item in order]

    @staticmethod
    def count(
        filter_key: str = "", filter_value: str = "", search_key: str = "", from_date: datetime | None = None,
        to_date: datetime | None = None, named_filters: dict | None = None, due: str | None = None,
        due_from: datetime | None = None, due_to: datetime | None = None,
    ) -> dict:
        """How many actions match the same filters as `get_all`: the total, per status, and how many are overdue."""
        actions = Action._filtered(filter_key, filter_value, search_key, from_date, to_date, named_filters, due, due_from, due_to)
        by_status = {status.value: 0 for status in ActionStatus}
        by_status.update(dict(actions.order_by().values_list("status").annotate(total=Count("pk"))))
        overdue = actions.filter(Action._overdue_condition()).count()
        return {"total": sum(by_status.values()), "overdue": overdue, "byStatus": by_status}

    @staticmethod
    def _visible():
        return Action.objects.filter(is_active=True, company__is_active=True).annotate(
            # no due time makes the condition unknown in SQL: that is 'not overdue'
            is_overdue=Coalesce(ExpressionWrapper(Action._overdue_condition(), output_field=BooleanField()), Value(False))
        )

    @staticmethod
    def _overdue_condition() -> Q:
        return Q(status__in=ACTIVE_STATUSES, due_at__lt=timezone.now())

    @staticmethod
    def _filtered(filter_key, filter_value, search_key, from_date, to_date, named_filters, due, due_from, due_to):
        filters = validated_filter(filter_key, filter_value, Action.FILTERABLE, Action)
        filters.update(validated_named_filters(named_filters, Action.FILTERABLE))
        actions = Action._visible().filter(**filters)
        if due:
            actions = actions.filter(Action._due_condition(due))
        if due_from:
            actions = actions.filter(due_at__gte=due_from)
        if due_to:
            actions = actions.filter(due_at__lte=due_to)
        if from_date:
            actions = actions.filter(created_at__gte=from_date)
        if to_date:
            actions = actions.filter(created_at__lte=to_date)
        if search_key.strip():
            term = search_key.strip()
            actions = actions.filter(
                Q(title__icontains=term) | Q(subject__icontains=term) | Q(message__icontains=term)
                | Q(contact__full_name__icontains=term) | Q(company__display_name__icontains=term)
            )
        return actions

    @staticmethod
    def _due_condition(due: str) -> Q:
        if due not in Action.DUE_FILTERS:
            raise ValidationErrors([{"due": [f"Allowed values: {', '.join(Action.DUE_FILTERS)}"]}])
        if due == "overdue":
            return Action._overdue_condition()
        today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        if due == "today":
            start, end = today_start, today_start + timedelta(days=1)
        else:  # this_week: Monday to Sunday of the current week
            start = today_start - timedelta(days=today_start.weekday())
            end = start + timedelta(days=7)
        return Q(status__in=ACTIVE_STATUSES, due_at__gte=start, due_at__lt=end)

    # ---- helpers ----

    @staticmethod
    def _assert_can_change(action: "Action", actor) -> None:
        allowed = actor is not None and actor.is_active and (
            actor.pk in (action.created_by_id, action.assigned_to_id) or actor.role in MANAGER_ROLES
        )
        if not allowed:
            raise ForbiddenError("Only the creator, the assignee, a manager or an admin can change an action")

    @staticmethod
    def _check_assignee(action: "Action") -> None:
        if action.assigned_to_id is None:
            return
        from tradepilot_apps.accounts.models import User

        if User.get_active(action.assigned_to_id) is None:
            raise ValidationErrors([{"assigned_to_id": ["An action can only be assigned to an active user"]}])

    @staticmethod
    def _check_related_exist(related: dict) -> None:
        """A contact must exist and be active; a wrong id is a field error, not a server error."""
        from tradepilot_apps.companies.models import Contact

        if related.get("contact_id") is not None and Contact.get(related["contact_id"], ["company_id"]) is None:
            raise ValidationErrors([{"contact_id": ["No active contact has this id"]}])

    @staticmethod
    def _check_may_plan(action: "Action") -> None:
        """Nothing new is planned for a person marked do not contact. Recording what already happened, cancelling and
        finishing stay possible."""
        if action.contact_id is not None and action.contact.do_not_contact:
            raise BusinessRuleError(Constants.do_not_contact)

    @staticmethod
    def _check_consistency(action: "Action") -> None:
        """The rules the database CHECKs also hold, said in words before the database has to refuse the row."""
        if action.status == ActionStatus.DONE and action.outcome is None:
            raise BusinessRuleError("A finished action needs an outcome")
        if action.status not in (ActionStatus.DRAFT, ActionStatus.CANCELLED) and action.assigned_to_id is None:
            raise BusinessRuleError("An open, in-progress or finished action needs someone assigned")
        has_quotation = action.quotation_value is not None or bool((action.quotation_currency or "").strip())
        if has_quotation and action.action_type != ActionType.SEND_QUOTATION:
            raise BusinessRuleError("A quotation value and currency belong only to a SEND_QUOTATION action")
        if action.quotation_value is not None and not (action.quotation_currency or "").strip():
            raise BusinessRuleError("A quotation value needs a currency")

    @staticmethod
    def _check_ready_for(action: "Action", status: str) -> None:
        if status == ActionStatus.OPEN and (action.assigned_to_id is None or action.due_at is None):
            raise BusinessRuleError("A scheduled action needs an assignee and a due time")

    @staticmethod
    def _get_active(action_id: int) -> "Action":
        action = Action.objects.filter(action_id=action_id, is_active=True, company__is_active=True).first()
        if action is None:
            raise NotFoundError("Action not found")
        return action

