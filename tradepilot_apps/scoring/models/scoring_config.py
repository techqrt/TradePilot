from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import ScoreDimension, TimestampedModel


class ConfigStatus(models.TextChoices):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


# Once a config has been activated it is what scores were computed with, so its content never changes.
CONTENT_COLUMNS = ("version", "weights", "formula_description", "priority_thresholds", "minimum_data_rules")


def validate_weights(weights) -> dict[str, Decimal]:
    """Exactly one weight per score dimension, each between 0 and 100, adding up to 100."""
    if not isinstance(weights, dict):
        raise BusinessRuleError("Weights must be an object with one entry per score dimension")
    expected = set(ScoreDimension.values)
    given = set(weights)
    if given != expected:
        missing, extra = sorted(expected - given), sorted(given - expected)
        raise BusinessRuleError(f"Weights need exactly one entry per dimension (missing: {missing or 'none'}; unknown: {extra or 'none'})")
    parsed: dict[str, Decimal] = {}
    for dimension, raw in weights.items():
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise BusinessRuleError(f"The weight for {dimension} must be a number")
        try:
            weight = Decimal(str(raw))
        except InvalidOperation as error:
            raise BusinessRuleError(f"The weight for {dimension} must be a number") from error
        if not weight.is_finite() or weight < 0 or weight > 100:
            raise BusinessRuleError(f"The weight for {dimension} must be between 0 and 100")
        parsed[dimension] = weight
    if sum(parsed.values()) != 100:
        raise BusinessRuleError("The weights must add up to 100")
    return parsed


class ScoringConfig(TimestampedModel):
    """Weights, formula, minimum data and priority thresholds for opportunity scoring. These are undefined in the
    brief and need business agreement, so **no row is ever seeded ACTIVE**; a score cannot exist without one."""

    config_id = models.BigAutoField(primary_key=True)
    version = models.PositiveIntegerField(unique=True, verbose_name="Version")
    status = models.CharField(max_length=10, choices=ConfigStatus.choices, default=ConfigStatus.DRAFT, verbose_name="Status")
    weights = models.JSONField(default=dict, blank=True, verbose_name="Weights")
    formula_description = models.TextField(blank=True, default="", verbose_name="Formula description")
    priority_thresholds = models.JSONField(null=True, blank=True, verbose_name="Priority thresholds")
    minimum_data_rules = models.JSONField(null=True, blank=True, verbose_name="Minimum data rules")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_scoring_configs",
        verbose_name="Approved by",
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name="Approved at")

    class Meta:
        db_table = "scoring_config"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["status"], condition=Q(status="ACTIVE"), name="scoring_config_one_active"),
            models.CheckConstraint(
                condition=~Q(status="ACTIVE") | (Q(approved_by__isnull=False) & Q(approved_at__isnull=False)),
                name="scoring_config_active_is_approved",
            ),
        ]

    def __str__(self) -> str:
        return f"Scoring config v{self.version} ({self.status})"

    def save(self, *args, **kwargs) -> None:
        self.formula_description = (self.formula_description or "").strip()
        for name in ("priority_thresholds", "minimum_data_rules"):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), dict):
                raise BusinessRuleError(f"{name} must be an object or empty")
        self._refuse_to_edit_after_activation()
        if self.status == ConfigStatus.ACTIVE:
            self._check_ready_to_be_active()
        super().save(*args, **kwargs)

    def _check_ready_to_be_active(self) -> None:
        validate_weights(self.weights)
        if not self.formula_description:
            raise BusinessRuleError("A scoring config needs a formula description before it can be active")
        approver = self.approved_by
        if approver is None or self.approved_at is None or not approver.is_active or approver.role != "ADMIN":
            raise BusinessRuleError("An active scoring config must be approved by an ADMIN")

    def _refuse_to_edit_after_activation(self) -> None:
        if self._state.adding:
            return
        stored = ScoringConfig.objects.filter(pk=self.pk).values().first()
        if stored is None or stored["status"] == ConfigStatus.DRAFT:
            return
        allowed = {ConfigStatus.ACTIVE: (ConfigStatus.ACTIVE, ConfigStatus.RETIRED), ConfigStatus.RETIRED: (ConfigStatus.RETIRED,)}
        if self.status not in allowed[stored["status"]]:
            raise BusinessRuleError(f"A {stored['status']} scoring config cannot become {self.status}")
        changed = [
            name for name in (*CONTENT_COLUMNS, "approved_by_id", "approved_at")
            if stored[name] != getattr(self, name)
        ]
        if changed:
            raise BusinessRuleError(
                "A scoring config that has been activated is not edited; create a new version "
                f"(would change: {', '.join(changed)})"
            )

    @staticmethod
    def activate(config_id: int, approved_by) -> "ScoringConfig":
        """Only an active ADMIN may activate, and only a DRAFT. The previously active config is retired."""
        if not (approved_by and approved_by.is_active and approved_by.role == "ADMIN"):
            raise ForbiddenError("Only an ADMIN can activate a scoring config")
        with transaction.atomic():
            config = ScoringConfig.objects.filter(pk=config_id).first()
            if config is None:
                raise NotFoundError("Scoring config not found")
            if config.status != ConfigStatus.DRAFT:
                raise BusinessRuleError("Only a DRAFT scoring config can be activated")
            # Fail early, before touching the current config (the transaction would also roll it back).
            config.status, config.approved_by, config.approved_at = ConfigStatus.ACTIVE, approved_by, timezone.now()
            config._check_ready_to_be_active()
            for current in ScoringConfig.objects.filter(status=ConfigStatus.ACTIVE):
                current.status = ConfigStatus.RETIRED
                current.save()
            config.save()
            return config

    @staticmethod
    def get_active() -> "ScoringConfig | None":
        return ScoringConfig.objects.filter(status=ConfigStatus.ACTIVE).first()

    FILTERABLE = {"status"}

    @staticmethod
    def get(config_id: int, values: list[str]) -> dict | None:
        return ScoringConfig.objects.filter(pk=config_id).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        named_filters: dict | None = None,
    ) -> list[dict]:
        """Every config, newest version first. A config is read-only over HTTP except for `activate`."""
        filters = validated_filter(filter_key, filter_value, ScoringConfig.FILTERABLE, ScoringConfig)
        filters.update(validated_named_filters(named_filters, ScoringConfig.FILTERABLE))
        configs = ScoringConfig.objects.filter(**filters)
        return list(configs.order_by(*validated_ordering(ScoringConfig, ordering)).values(*values))
