from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import ScoreDimension, TimestampedModel
from tradepilot_apps.common.normalizers import blank_to_none
from tradepilot_apps.scoring.models.scoring_config import ConfigStatus, ScoringConfig


class PriorityTier(models.TextChoices):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ScoredByType(models.TextChoices):
    SYSTEM = "SYSTEM"
    MANUAL = "MANUAL"


class RecommendedNextAction(models.TextChoices):
    """What the person who scored a company proposes to do next. A note on the score: it creates no follow-up."""

    EMAIL = "EMAIL"
    CALL = "CALL"
    SEND_SAMPLE = "SEND_SAMPLE"
    SEND_CATALOGUE = "SEND_CATALOGUE"
    MEETING = "MEETING"
    RESEARCH_GAP = "RESEARCH_GAP"
    FOLLOW_UP = "FOLLOW_UP"


class OpportunityScore(TimestampedModel):
    """One scoring of one company, with its components. Never edited: a new computation is a new row.
    Null means "not enough data" and is a valid result."""

    score_id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="opportunity_scores", verbose_name="Company")
    config = models.ForeignKey("scoring.ScoringConfig", on_delete=models.PROTECT, related_name="scores", verbose_name="Scoring config")
    research_run = models.ForeignKey(
        "research.ResearchRun", null=True, blank=True, on_delete=models.PROTECT, related_name="opportunity_scores",
        verbose_name="Research run",
    )
    overall_score = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Overall score (0 to 100)")
    priority_tier = models.CharField(max_length=6, choices=PriorityTier.choices, null=True, blank=True, verbose_name="Priority tier")
    explanation = models.TextField(blank=True, default="", verbose_name="Explanation")
    scored_by_type = models.CharField(max_length=6, choices=ScoredByType.choices, verbose_name="Scored by")
    scored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="opportunity_scores",
        verbose_name="Scorer",
    )
    computed_at = models.DateTimeField(default=timezone.now, verbose_name="Computed at")
    recommended_product = models.CharField(max_length=255, null=True, blank=True, verbose_name="Recommended product or category")
    recommended_next_action = models.CharField(
        max_length=20, choices=RecommendedNextAction.choices, null=True, blank=True, verbose_name="Recommended next action"
    )
    pitch_angle = models.TextField(null=True, blank=True, verbose_name="Pitch angle")

    class Meta:
        db_table = "opportunity_score"
        ordering = ["-computed_at", "-score_id"]
        indexes = [models.Index(fields=["company", "computed_at"], name="opportunity_score_company_time")]
        constraints = [
            models.CheckConstraint(
                condition=Q(overall_score__isnull=True) | Q(overall_score__lte=100), name="opportunity_score_range"
            ),
            models.CheckConstraint(
                condition=Q(overall_score__isnull=True) | ~Q(explanation=""), name="opportunity_score_has_explanation"
            ),
            models.CheckConstraint(
                condition=Q(priority_tier__isnull=True) | Q(overall_score__isnull=False), name="opportunity_score_tier_needs_score"
            ),
            models.CheckConstraint(
                condition=~Q(scored_by_type="MANUAL") | Q(scored_by__isnull=False), name="opportunity_score_manual_has_scorer"
            ),
        ]

    def __str__(self) -> str:
        return f"Score {self.pk} ({self.overall_score if self.overall_score is not None else 'insufficient data'})"

    def save(self, *args, **kwargs) -> None:
        if not self._state.adding:
            raise BusinessRuleError("Opportunity scores are never edited; record a new score instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BusinessRuleError("Opportunity scores are never deleted")

    FILTERABLE = {"company_id", "config_id", "priority_tier", "scored_by_type"}

    @staticmethod
    def get(score_id: int, values: list[str]) -> dict | None:
        """One score as a row. A score of a deactivated company is not returned."""
        return OpportunityScore.objects.filter(pk=score_id, company__is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        named_filters: dict | None = None,
    ) -> list[dict]:
        """The score history, newest first. Scores of inactive companies are never returned."""
        filters = validated_filter(filter_key, filter_value, OpportunityScore.FILTERABLE, OpportunityScore)
        filters.update(validated_named_filters(named_filters, OpportunityScore.FILTERABLE))
        scores = OpportunityScore.objects.filter(company__is_active=True, **filters)
        return list(scores.order_by(*validated_ordering(OpportunityScore, ordering)).values(*values))

    @staticmethod
    def current_for(company_ids: list[int], values: list[str]) -> dict[int, tuple[dict, dict | None]]:
        """company id -> (current score, latest system score or None), as rows holding `values`. The current score is the
        latest MANUAL one; a company nobody has scored by hand shows its latest SYSTEM one. A later computation never
        replaces a person's score."""
        columns = list({*values, "company_id", "scored_by_type"})
        rows = (OpportunityScore.objects.filter(company_id__in=company_ids)
                .order_by("company_id", "-computed_at", "-score_id").values(*columns))
        manual: dict[int, dict] = {}
        system: dict[int, dict] = {}
        for row in rows:
            (manual if row["scored_by_type"] == ScoredByType.MANUAL else system).setdefault(row["company_id"], row)
        return {pk: (manual.get(pk) or system[pk], system.get(pk)) for pk in {*manual, *system}}

    @staticmethod
    def record(
        *,
        company_id: int,
        config_id: int,
        scored_by_type: str,
        components: list[dict],
        scored_by=None,
        overall_score: int | None = None,
        priority_tier: str | None = None,
        explanation: str = "",
        research_run_id: int | None = None,
        recommended_product: str | None = None,
        recommended_next_action: str | None = None,
        pitch_angle: str | None = None,
    ) -> "OpportunityScore":
        """Stores a score together with its components, atomically. A score needs an ACTIVE (approved) config, an
        overall score needs an explanation and at least one component, and every component must say why it has
        no value or why it has one. A component dict holds: dimension, value, insufficient_data_reason, rationale,
        weight_used, evidence_claim_ids."""
        from tradepilot_apps.companies.models import Company
        from tradepilot_apps.evidence.models import EvidenceClaim
        from tradepilot_apps.research.models import ResearchRun

        company = Company.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFoundError("Company not found")
        config = ScoringConfig.objects.filter(pk=config_id).first()
        if config is None:
            raise NotFoundError("Scoring config not found")
        if config.status != ConfigStatus.ACTIVE:
            raise BusinessRuleError("A score needs an approved (ACTIVE) scoring config")
        if scored_by_type not in ScoredByType.values:
            raise BusinessRuleError("Unknown scorer type")
        if scored_by_type == ScoredByType.MANUAL and not (scored_by and scored_by.is_active):
            raise BusinessRuleError("A manual score needs the person who scored it")
        if research_run_id is not None:
            run = ResearchRun.objects.filter(pk=research_run_id).first()
            if run is None or run.company_id != company_id:
                raise BusinessRuleError("The research run must belong to the same company")
        if overall_score is not None:
            if not (explanation or "").strip():
                raise BusinessRuleError("An overall score needs an explanation")
            if not components:
                raise BusinessRuleError("An overall score needs its components")
        if recommended_next_action and recommended_next_action not in RecommendedNextAction.values:
            raise BusinessRuleError("Unknown next action")
        dimensions = [component.get("dimension") for component in components]
        unknown = [dimension for dimension in dimensions if dimension not in ScoreDimension.values]
        if unknown:
            raise BusinessRuleError(f"Unknown score dimension: {unknown[0]}")
        if len(set(dimensions)) != len(dimensions):
            raise BusinessRuleError("Each dimension can appear once in a score")
        claim_ids = {pk for component in components for pk in component.get("evidence_claim_ids", [])}
        if claim_ids:
            matching = EvidenceClaim.objects.filter(pk__in=claim_ids, company_id=company_id).count()
            if matching != len(claim_ids):
                raise BusinessRuleError("Every evidence claim of a component must exist and belong to the same company")

        with transaction.atomic():
            score = OpportunityScore.objects.create(
                company=company, config=config, research_run_id=research_run_id, overall_score=overall_score,
                priority_tier=priority_tier, explanation=(explanation or "").strip(), scored_by_type=scored_by_type,
                scored_by=scored_by if scored_by_type == ScoredByType.MANUAL else None,
                recommended_product=blank_to_none(recommended_product), recommended_next_action=recommended_next_action or None,
                pitch_angle=blank_to_none(pitch_angle),
            )
            for component in components:
                row = OpportunityScoreComponent.objects.create(
                    score=score, dimension=component["dimension"], value=component.get("value"),
                    insufficient_data_reason=component.get("insufficient_data_reason", ""),
                    rationale=component.get("rationale", ""), weight_used=component.get("weight_used"),
                )
                if component.get("evidence_claim_ids"):
                    row.evidence_claims.add(*component["evidence_claim_ids"])
            return score


class OpportunityScoreComponent(TimestampedModel):
    """One dimension of a score. A null value means insufficient data and must say why; a value must say how."""

    opportunity_score_component_id = models.BigAutoField(primary_key=True)
    score = models.ForeignKey("scoring.OpportunityScore", on_delete=models.CASCADE, related_name="components", verbose_name="Score")
    dimension = models.CharField(max_length=40, choices=ScoreDimension.choices, verbose_name="Dimension")
    value = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Value (0 to 100)")
    insufficient_data_reason = models.TextField(blank=True, default="", verbose_name="Why there is not enough data")
    rationale = models.TextField(blank=True, default="", verbose_name="Rationale")
    weight_used = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="Weight used")
    evidence_claims = models.ManyToManyField(
        "evidence.EvidenceClaim", blank=True, related_name="score_components", verbose_name="Evidence claims"
    )

    class Meta:
        db_table = "opportunity_score_component"
        ordering = ["score", "dimension"]
        constraints = [
            models.UniqueConstraint(fields=["score", "dimension"], name="opportunity_score_component_unique_dimension"),
            models.CheckConstraint(condition=Q(value__isnull=True) | Q(value__lte=100), name="opportunity_score_component_value_range"),
            models.CheckConstraint(
                condition=Q(weight_used__isnull=True) | Q(weight_used__gte=0, weight_used__lte=100),
                name="opportunity_score_component_weight_range",
            ),
            models.CheckConstraint(
                condition=Q(value__isnull=False) | ~Q(insufficient_data_reason=""), name="opportunity_score_component_null_needs_reason"
            ),
            models.CheckConstraint(
                condition=Q(value__isnull=True) | ~Q(rationale=""), name="opportunity_score_component_value_needs_rationale"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.dimension}: {self.value if self.value is not None else 'insufficient data'}"

    def save(self, *args, **kwargs) -> None:
        if not self._state.adding:
            raise BusinessRuleError("Score components are never edited; record a new score instead")
        super().save(*args, **kwargs)
