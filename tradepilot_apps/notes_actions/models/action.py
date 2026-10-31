from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import apply_fields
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
        Action._check_assignee(action)
        Action._check_ready_for(action, status)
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
            outcome=outcome, completed_at=completed_at or timezone.now(), title=title,
        )
        apply_fields(action, optional, Action.UPDATABLE)
        Action._check_assignee(action)
        action.save()
        return action

    @staticmethod
    def update(action_id: int, fields: dict, actor) -> "Action":
        """The creator, the assignee, or a manager or admin may change an action. A key set to None clears that
        column where it may be empty. The status changes only through `transition`."""
        action = Action._get_active(action_id)
        Action._assert_can_change(action, actor)
        apply_fields(action, fields, Action.UPDATABLE)
        Action._check_assignee(action)
        if action.status == ActionStatus.OPEN:
            Action._check_ready_for(action, ActionStatus.OPEN)
        action.save()
        return action

    @staticmethod
    def transition(
        action_id: int, to_status: str, actor, *, outcome: str | None = None, outcome_note: str | None = None,
        response_sentiment: str | None = None, assigned_to_id: int | None = None, due_at=None,
    ) -> "Action":
        """Moves an action along the allowed table. Scheduling (to OPEN) needs an assignee and a due time;
        finishing (to DONE) needs an outcome (`NOT_APPLICABLE` for tasks with no touchpoint) and stamps the
        time; reopening a finished or cancelled action needs a reason, given as `outcome_note`."""
        with transaction.atomic():
            action = Action._get_active(action_id)
            Action._assert_can_change(action, actor)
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
            action.status = to_status
            action.save()
            return action

    @staticmethod
    def remove(action_id: int, actor) -> None:
        action = Action._get_active(action_id)
        Action._assert_can_change(action, actor)
        action.is_active = False
        action.save()

    @staticmethod
    def get(action_id: int, values: list[str]) -> dict | None:
        return Action.objects.filter(action_id=action_id, is_active=True).values(*values).first()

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
            raise BusinessRuleError("An action can only be assigned to an active user")

    @staticmethod
    def _check_ready_for(action: "Action", status: str) -> None:
        if status == ActionStatus.OPEN and (action.assigned_to_id is None or action.due_at is None):
            raise BusinessRuleError("A scheduled action needs an assignee and a due time")

    @staticmethod
    def _get_active(action_id: int) -> "Action":
        action = Action.objects.filter(action_id=action_id, is_active=True).first()
        if action is None:
            raise NotFoundError("Action not found")
        return action

