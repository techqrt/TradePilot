from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.scoring.models.scoring_config import ConfigStatus


class FitCriterion(models.TextChoices):
    MARKET = "MARKET"
    CATEGORY = "CATEGORY"
    CUSTOMER_TYPE = "CUSTOMER_TYPE"
    SIZE = "SIZE"
    PRICE = "PRICE"


CONTENT_COLUMNS = ("version", "weights", "wanted_bands", "wanted_price_positions", "minimum_known_criteria", "description")


def validate_fit_weights(weights) -> dict[str, Decimal]:
    """Exactly one weight per fit criterion, each between 0 and 100, adding up to 100."""
    if not isinstance(weights, dict):
        raise BusinessRuleError("Weights must be an object with one entry per fit criterion")
    expected, given = set(FitCriterion.values), set(weights)
    if given != expected:
        raise BusinessRuleError(
            f"Weights need exactly one entry per criterion (missing: {sorted(expected - given) or 'none'}; unknown: {sorted(given - expected) or 'none'})"
        )
    parsed: dict[str, Decimal] = {}
    for criterion, raw in weights.items():
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise BusinessRuleError(f"The weight for {criterion} must be a number")
        try:
            weight = Decimal(str(raw))
        except InvalidOperation as error:
            raise BusinessRuleError(f"The weight for {criterion} must be a number") from error
        if not weight.is_finite() or weight < 0 or weight > 100:
            raise BusinessRuleError(f"The weight for {criterion} must be between 0 and 100")
        parsed[criterion] = weight
    if sum(parsed.values()) != 100:
        raise BusinessRuleError("The weights must add up to 100")
    return parsed


def _text_list(name: str, value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise BusinessRuleError(f"{name} must be a list of text values")
    return [item.strip() for item in value]


class FitConfig(TimestampedModel):
    """The rules of the commercial-fit score: how much each criterion counts, which employee bands and price positions
    Tanshu wants, and how many criteria must be known before a score is shown. Wanted countries, categories and customer
    types are not here: they come from Tanshu's own profile and capability list. **No row is ever seeded ACTIVE.**"""

    fit_config_id = models.BigAutoField(primary_key=True)
    version = models.PositiveIntegerField(unique=True, verbose_name="Version")
    status = models.CharField(max_length=10, choices=ConfigStatus.choices, default=ConfigStatus.DRAFT, verbose_name="Status")
    weights = models.JSONField(default=dict, blank=True, verbose_name="Weights")
    wanted_bands = models.JSONField(default=list, blank=True, verbose_name="Wanted employee bands")
    wanted_price_positions = models.JSONField(default=list, blank=True, verbose_name="Wanted price positions")
    minimum_known_criteria = models.PositiveSmallIntegerField(default=3, verbose_name="Minimum known criteria")
    description = models.TextField(blank=True, default="", verbose_name="Description of the rules")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_fit_configs",
        verbose_name="Approved by",
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name="Approved at")

    class Meta:
        db_table = "fit_config"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["status"], condition=Q(status="ACTIVE"), name="fit_config_one_active"),
            models.CheckConstraint(
                condition=~Q(status="ACTIVE") | (Q(approved_by__isnull=False) & Q(approved_at__isnull=False)),
                name="fit_config_active_is_approved",
            ),
            models.CheckConstraint(
                condition=Q(minimum_known_criteria__gte=1, minimum_known_criteria__lte=5), name="fit_config_minimum_range"
            ),
        ]

    def __str__(self) -> str:
        return f"Fit config v{self.version} ({self.status})"

    def save(self, *args, **kwargs) -> None:
        from tradepilot_apps.research.agents.size_band import BANDS

        self.description = (self.description or "").strip()
        self.wanted_bands = _text_list("wanted_bands", self.wanted_bands)
        self.wanted_price_positions = _text_list("wanted_price_positions", self.wanted_price_positions)
        unknown = [band for band in self.wanted_bands if band not in {name for *_, name in BANDS}]
        if unknown:
            raise BusinessRuleError(f"Unknown employee band: {unknown[0]}")
        self._refuse_to_edit_after_activation()
        if self.status == ConfigStatus.ACTIVE:
            self._check_ready_to_be_active()
        super().save(*args, **kwargs)

    def _check_ready_to_be_active(self) -> None:
        validate_fit_weights(self.weights)
        if not self.description:
            raise BusinessRuleError("A fit config needs a description of its rules before it can be active")
        approver = self.approved_by
        if approver is None or self.approved_at is None or not approver.is_active or approver.role != "ADMIN":
            raise BusinessRuleError("An active fit config must be approved by an ADMIN")

    def _refuse_to_edit_after_activation(self) -> None:
        if self._state.adding:
            return
        stored = FitConfig.objects.filter(pk=self.pk).values().first()
        if stored is None or stored["status"] == ConfigStatus.DRAFT:
            return
        allowed = {ConfigStatus.ACTIVE: (ConfigStatus.ACTIVE, ConfigStatus.RETIRED), ConfigStatus.RETIRED: (ConfigStatus.RETIRED,)}
        if self.status not in allowed[stored["status"]]:
            raise BusinessRuleError(f"A {stored['status']} fit config cannot become {self.status}")
        changed = [name for name in (*CONTENT_COLUMNS, "approved_by_id", "approved_at") if stored[name] != getattr(self, name)]
        if changed:
            raise BusinessRuleError(
                f"A fit config that has been activated is not edited; create a new version (would change: {', '.join(changed)})"
            )

    @staticmethod
    def activate(fit_config_id: int, approved_by) -> "FitConfig":
        """Only an active ADMIN may activate, and only a DRAFT. The previously active config is retired."""
        if not (approved_by and approved_by.is_active and approved_by.role == "ADMIN"):
            raise ForbiddenError("Only an ADMIN can activate a fit config")
        with transaction.atomic():
            config = FitConfig.objects.filter(pk=fit_config_id).first()
            if config is None:
                raise NotFoundError("Fit config not found")
            if config.status != ConfigStatus.DRAFT:
                raise BusinessRuleError("Only a DRAFT fit config can be activated")
            config.status, config.approved_by, config.approved_at = ConfigStatus.ACTIVE, approved_by, timezone.now()
            config._check_ready_to_be_active()
            for current in FitConfig.objects.filter(status=ConfigStatus.ACTIVE):
                current.status = ConfigStatus.RETIRED
                current.save()
            config.save()
            return config

    @staticmethod
    def get_active() -> "FitConfig | None":
        return FitConfig.objects.filter(status=ConfigStatus.ACTIVE).first()

    @staticmethod
    def get(fit_config_id: int, values: list[str]) -> dict | None:
        return FitConfig.objects.filter(pk=fit_config_id).values(*values).first()


class FitScore(TimestampedModel):
    """One commercial-fit scoring of one company, with its criteria. Never edited: a new computation is a new row. It sits
    beside the opportunity score and is never merged into it. Null means "not enough data" and is a valid result."""

    fit_score_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="fit_scores", verbose_name="Company")
    fit_config = models.ForeignKey("scoring.FitConfig", on_delete=models.PROTECT, related_name="scores", verbose_name="Fit config")
    overall_score = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Fit score (0 to 100)")
    explanation = models.TextField(blank=True, default="", verbose_name="Explanation")
    scored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="fit_scores", verbose_name="Asked by"
    )
    computed_at = models.DateTimeField(default=timezone.now, verbose_name="Computed at")

    class Meta:
        db_table = "fit_score"
        ordering = ["-computed_at", "-fit_score_id"]
        indexes = [models.Index(fields=["company", "computed_at"], name="fit_score_company_time")]
        constraints = [
            models.CheckConstraint(condition=Q(overall_score__isnull=True) | Q(overall_score__lte=100), name="fit_score_range"),
            models.CheckConstraint(condition=~Q(explanation=""), name="fit_score_has_explanation"),
        ]

    def __str__(self) -> str:
        return f"Fit score {self.pk} ({self.overall_score if self.overall_score is not None else 'insufficient data'})"

    def save(self, *args, **kwargs) -> None:
        if not self._state.adding:
            raise BusinessRuleError("Fit scores are never edited; record a new score instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BusinessRuleError("Fit scores are never deleted")

    FILTERABLE = {"company_id", "fit_config_id"}

    @staticmethod
    def get(fit_score_id: int, values: list[str]) -> dict | None:
        return FitScore.objects.filter(pk=fit_score_id, company__is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str], ordering: str | None = None, filter_key: str = "", filter_value: str = "", named_filters: dict | None = None,
    ) -> list[dict]:
        """The fit history, newest first. Scores of inactive companies are never returned."""
        filters = validated_filter(filter_key, filter_value, FitScore.FILTERABLE, FitScore)
        filters.update(validated_named_filters(named_filters, FitScore.FILTERABLE))
        scores = FitScore.objects.filter(company__is_active=True, **filters)
        return list(scores.order_by(*validated_ordering(FitScore, ordering)).values(*values))

    @staticmethod
    def record(*, company_id: int, fit_config_id: int, scored_by, components: list[dict], overall_score: int | None, explanation: str) -> "FitScore":
        """Stores a score with its criteria, atomically. It needs an ACTIVE fit config, an asking person, an explanation, and
        every criterion once, each saying why it has no value or why it has one. A component dict holds: criterion, value,
        insufficient_data_reason, rationale, weight_used, evidence_claim_ids."""
        from tradepilot_apps.companies.models import Company
        from tradepilot_apps.evidence.models import EvidenceClaim

        company = Company.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFoundError("Company not found")
        config = FitConfig.objects.filter(pk=fit_config_id).first()
        if config is None:
            raise NotFoundError("Fit config not found")
        if config.status != ConfigStatus.ACTIVE:
            raise BusinessRuleError("A fit score needs an approved (ACTIVE) fit config")
        if not (scored_by and scored_by.is_active):
            raise BusinessRuleError("A fit score needs the person who asked for it")
        if not (explanation or "").strip():
            raise BusinessRuleError("A fit score needs an explanation")
        criteria = [component.get("criterion") for component in components]
        if any(criterion not in FitCriterion.values for criterion in criteria):
            raise BusinessRuleError("Unknown fit criterion")
        if len(set(criteria)) != len(criteria):
            raise BusinessRuleError("Each criterion can appear once in a fit score")
        claim_ids = {pk for component in components for pk in component.get("evidence_claim_ids", [])}
        if claim_ids and EvidenceClaim.objects.filter(pk__in=claim_ids, company_id=company_id).count() != len(claim_ids):
            raise BusinessRuleError("Every evidence claim of a criterion must exist and belong to the same company")
        with transaction.atomic():
            score = FitScore.objects.create(
                company=company, fit_config=config, overall_score=overall_score, explanation=explanation.strip(), scored_by=scored_by
            )
            for component in components:
                row = FitScoreComponent.objects.create(
                    score=score, criterion=component["criterion"], value=component.get("value"),
                    insufficient_data_reason=component.get("insufficient_data_reason", ""),
                    rationale=component.get("rationale", ""), weight_used=component.get("weight_used"),
                )
                if component.get("evidence_claim_ids"):
                    row.evidence_claims.add(*component["evidence_claim_ids"])
            return score


class FitScoreComponent(TimestampedModel):
    """One criterion of a fit score: 100 = matches what Tanshu wants, 0 = does not, null = not known (and must say why)."""

    fit_score_component_id = models.BigAutoField(primary_key=True)
    score = models.ForeignKey("scoring.FitScore", on_delete=models.CASCADE, related_name="components", verbose_name="Fit score")
    criterion = models.CharField(max_length=20, choices=FitCriterion.choices, verbose_name="Criterion")
    value = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Value (0 or 100)")
    insufficient_data_reason = models.TextField(blank=True, default="", verbose_name="Why it is not known")
    rationale = models.TextField(blank=True, default="", verbose_name="Rationale")
    weight_used = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="Weight used")
    evidence_claims = models.ManyToManyField(
        "evidence.EvidenceClaim", blank=True, related_name="fit_components", verbose_name="Evidence claims"
    )

    class Meta:
        db_table = "fit_score_component"
        ordering = ["score", "criterion"]
        constraints = [
            models.UniqueConstraint(fields=["score", "criterion"], name="fit_score_component_unique_criterion"),
            models.CheckConstraint(condition=Q(value__isnull=True) | Q(value__lte=100), name="fit_score_component_value_range"),
            models.CheckConstraint(
                condition=Q(weight_used__isnull=True) | Q(weight_used__gte=0, weight_used__lte=100), name="fit_score_component_weight_range"
            ),
            models.CheckConstraint(
                condition=Q(value__isnull=False) | ~Q(insufficient_data_reason=""), name="fit_score_component_null_needs_reason"
            ),
            models.CheckConstraint(condition=Q(value__isnull=True) | ~Q(rationale=""), name="fit_score_component_value_needs_rationale"),
        ]

    def __str__(self) -> str:
        return f"{self.criterion}: {self.value if self.value is not None else 'not known'}"

    def save(self, *args, **kwargs) -> None:
        if not self._state.adding:
            raise BusinessRuleError("Fit score components are never edited; record a new score instead")
        super().save(*args, **kwargs)
