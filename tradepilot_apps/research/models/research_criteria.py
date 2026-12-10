from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.common.model_helpers import apply_fields, case_insensitive, validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import AgentType, ProviderCode, SoftDeleteModel, TimestampedModel

MANAGER_ROLES = ("MANAGER", "ADMIN")


class ResearchDepth(models.TextChoices):
    STANDARD = "STANDARD"
    COMPREHENSIVE = "COMPREHENSIVE"
    DEEP_DIVE = "DEEP_DIVE"


class EvidenceThreshold(models.TextChoices):
    """Applied when a run ends (`ResearchRuns._apply_evidence_threshold`): PREFER_CORROBORATED asks a second source for the
    fields the dictionary wants corroborated, TWO_INDEPENDENT for every field the run found; ANY_SOURCE asks nothing."""

    ANY_SOURCE = "ANY_SOURCE"
    PREFER_CORROBORATED = "PREFER_CORROBORATED"
    TWO_INDEPENDENT = "TWO_INDEPENDENT"


class Recency(models.TextChoices):
    DAYS_90 = "DAYS_90"
    MONTHS_12 = "MONTHS_12"
    MONTHS_24 = "MONTHS_24"


RECENCY_DAYS = {Recency.DAYS_90: 90, Recency.MONTHS_12: 365, Recency.MONTHS_24: 730}

# The twelve questions a person can tick, with the research steps each one needs (the identity step always runs).
QUESTIONS = {
    "WHAT_IT_SELLS": ("What it sells", (AgentType.PRODUCT,)),
    "WHO_IT_SELLS_TO": ("Who it sells to and where", (AgentType.BUSINESS_MODEL,)),
    "HOW_IT_SELLS": ("How it sells", (AgentType.BUSINESS_MODEL,)),
    "OWN_BRANDS": ("Own brands or private label", (AgentType.BUSINESS_MODEL,)),
    "PRICE_POSITIONING": ("Price and positioning", (AgentType.BUSINESS_MODEL,)),
    "BUSINESS_MODEL_EVIDENCE": ("Evidence for the business model", (AgentType.BUSINESS_MODEL,)),
    "COMPANY_TYPE": ("Manufacturer, importer or other company type", (AgentType.COMPANY,)),
    "CHANNELS": ("Sales channels and retail partners", (AgentType.RETAIL_CHANNEL,)),
    "SOURCING": ("Sourcing model and geography", (AgentType.SOURCING,)),
    "DECISION_MAKERS": ("Relevant decision makers", (AgentType.PEOPLE,)),
    "EVENTS_TRIGGERS": ("Recent events and buying triggers", (AgentType.NEWS_TRIGGER, AgentType.TRADE_FAIR)),
    "PRODUCT_GAP": ("Potential product gap, growth or sourcing need", (AgentType.TANSHU_FIT, AgentType.COMPETITION)),
}

SELECTABLE_SOURCES = (ProviderCode.LLM_WEB_SEARCH, ProviderCode.WEBSITE_FETCH, ProviderCode.GLEIF, ProviderCode.APOLLO)
# A run needs at least one of these to read anything about a company.
READING_SOURCES = (ProviderCode.LLM_WEB_SEARCH, ProviderCode.WEBSITE_FETCH)


class ResearchCriteria(TimestampedModel, SoftDeleteModel):
    """A saved set of research choices (which questions, how deep, how recent, which sources). Sets are shared:
    everyone signed in can read and use them; the creator, a manager or an admin changes them. A run keeps its own
    copy of what it used, so editing a set never changes a run that already happened."""

    criteria_id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=150, verbose_name="Name")
    questions = models.JSONField(default=list, verbose_name="Questions")
    depth = models.CharField(max_length=20, choices=ResearchDepth.choices, default=ResearchDepth.COMPREHENSIVE, verbose_name="Depth")
    evidence_threshold = models.CharField(
        max_length=25, choices=EvidenceThreshold.choices, default=EvidenceThreshold.ANY_SOURCE, verbose_name="Evidence threshold"
    )
    recency = models.CharField(max_length=12, choices=Recency.choices, default=Recency.MONTHS_24, verbose_name="Recency")
    sources = models.JSONField(default=list, verbose_name="Sources")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="research_criteria", editable=False, verbose_name="Created by"
    )

    class Meta:
        db_table = "research_criteria"
        ordering = ["name", "criteria_id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), condition=models.Q(is_active=True), name="research_criteria_name_unique_active"),
        ]

    UPDATABLE = {"name", "questions", "depth", "evidence_threshold", "recency", "sources"}
    FILTERABLE = {"depth", "recency", "created_by_id"}

    @staticmethod
    def create(name: str, created_by_id: int, **optional) -> "ResearchCriteria":
        criteria = ResearchCriteria(name=name, created_by_id=created_by_id)
        apply_fields(criteria, optional, ResearchCriteria.UPDATABLE)
        criteria._check_values()
        criteria.save()
        return criteria

    @staticmethod
    def update(criteria_id: int, fields: dict, actor) -> "ResearchCriteria":
        criteria = ResearchCriteria._get_active(criteria_id)
        ResearchCriteria._assert_can_change(criteria, actor)
        apply_fields(criteria, fields, ResearchCriteria.UPDATABLE)
        criteria._check_values()
        criteria.save()
        return criteria

    @staticmethod
    def remove(criteria_id: int, actor) -> None:
        criteria = ResearchCriteria._get_active(criteria_id)
        ResearchCriteria._assert_can_change(criteria, actor)
        criteria.is_active = False
        criteria.save()

    @staticmethod
    def get(criteria_id: int, values: list[str]) -> dict | None:
        return ResearchCriteria.objects.filter(criteria_id=criteria_id, is_active=True).values(*values).first()

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date=None,
        to_date=None,
        named_filters: dict | None = None,
    ) -> list[dict]:
        """Active sets, by name. `search_key` looks at the name."""
        filters = validated_filter(filter_key, filter_value, ResearchCriteria.FILTERABLE, ResearchCriteria)
        named = validated_named_filters(named_filters, ResearchCriteria.FILTERABLE)
        rows = ResearchCriteria.objects.filter(is_active=True, **filters, **named)
        if search_key.strip():
            rows = rows.filter(name__icontains=search_key.strip())
        if from_date:
            rows = rows.filter(created_at__gte=from_date)
        if to_date:
            rows = rows.filter(created_at__lte=to_date)
        order = validated_ordering(ResearchCriteria, ordering) if ordering else ["name", "criteria_id"]
        return list(rows.order_by(*case_insensitive(order, {"name"})).values(*values))

    @staticmethod
    def _get_active(criteria_id: int) -> "ResearchCriteria":
        criteria = ResearchCriteria.objects.filter(criteria_id=criteria_id, is_active=True).first()
        if criteria is None:
            raise NotFoundError(Constants.criteria_not_found)
        return criteria

    @staticmethod
    def _assert_can_change(criteria: "ResearchCriteria", actor) -> None:
        allowed = actor is not None and actor.is_active and (actor.pk == criteria.created_by_id or actor.role in MANAGER_ROLES)
        if not allowed:
            raise ForbiddenError(Constants.criteria_creator_only)

    def _check_values(self) -> None:
        """What a run can act on, said in words: known unique questions and sources, and at least one way to read."""
        self.name = (self.name or "").strip()
        problems = []
        if not self.name:
            problems.append({"name": [Constants.criteria_name_required]})
        questions = self.questions if isinstance(self.questions, list) else None
        if not questions or any(item not in QUESTIONS for item in questions) or len(set(questions)) != len(questions):
            problems.append({"questions": [Constants.criteria_bad_questions]})
        sources = self.sources if isinstance(self.sources, list) else None
        if not sources or any(item not in SELECTABLE_SOURCES for item in sources) or len(set(sources)) != len(sources):
            problems.append({"sources": [Constants.criteria_bad_sources]})
        elif not any(item in READING_SOURCES for item in sources):
            problems.append({"sources": [Constants.criteria_needs_reading_source]})
        if problems:
            raise ValidationErrors(problems)
        clash = ResearchCriteria.objects.filter(is_active=True, name__iexact=self.name).exclude(pk=self.pk)
        if clash.exists():
            raise ConflictError(Constants.criteria_name_taken)

    def __str__(self) -> str:
        return self.name
