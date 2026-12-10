import logging
from datetime import datetime, timezone as dt_timezone

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import ProviderCode
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.models import (
    ACTIVE_STATUSES,
    RECENCY_DAYS,
    ResearchRun,
    ResearchStep,
    RunLane,
    RunStatus,
    StepStatus,
)
from tradepilot_apps.research.services.criteria_options import search_budget
from tradepilot_apps.research.services.handlers import planned_agents
from tradepilot_apps.research.services.queue import enqueue_step

logger = logging.getLogger(__name__)


class ResearchRuns:
    """Creating, advancing, finishing and cancelling runs. Every state change is a conditional update ('only if it is still
    in the state I read'), so two workers or a worker and the sweeper can never both win."""

    @staticmethod
    def start(
        company_id: int, requested_by_id: int, lane: str = RunLane.INTERACTIVE, identity_override_reason: str | None = None,
        criteria=None,
    ) -> ResearchRun | None:
        """One run for a company, or None when it must not run: the company is gone, a daily cap is reached, or there is
        nothing to do. Asking again while a run is active returns that run. Never raises for those cases."""
        if not Company.objects.filter(pk=company_id, is_active=True).exists():
            return None
        existing = ResearchRun.objects.filter(company_id=company_id, status__in=ACTIVE_STATUSES).first()
        if existing is not None:
            return existing
        if ResearchRuns._over_daily_cap(requested_by_id):
            return None
        agents = planned_agents(criteria.questions, criteria.sources) if criteria else planned_agents()
        if not agents:
            logger.info("No research run started for company_id=%s: no research steps exist yet", company_id)
            return None
        try:
            with transaction.atomic():
                budgets = {"max_source_queries": configurations.max_source_queries_per_run, "max_grounded_queries": ResearchRuns._grounded_cap()}
                run = ResearchRun.objects.create(
                    company_id=company_id, objective="First research pass on a new company", lane=lane,
                    requested_by_id=requested_by_id, identity_override_reason=(identity_override_reason or "").strip() or None,
                    **{**budgets, **(ResearchRuns._criteria_columns(criteria) if criteria else {})},
                )
                ResearchStep.objects.bulk_create(
                    [ResearchStep(run=run, agent_type=agent, position=index) for index, agent in enumerate(agents, start=1)]
                )
        except IntegrityError:  # another request started a run for this company a moment earlier
            return ResearchRun.objects.filter(company_id=company_id, status__in=ACTIVE_STATUSES).first()
        logger.info("Research run started: run_id=%s company_id=%s steps=%s lane=%s", run.run_id, company_id, len(agents), lane)
        ResearchRuns.advance(run.run_id)
        return run

    @staticmethod
    def _criteria_columns(criteria) -> dict:
        """The run's own copy of the criteria, and the budgets they set: depth scales the server's total call budget (standard half,
        comprehensive as set, deep dive one and a half times); web search left out means no paid searches at all."""
        total = search_budget(criteria.depth, configurations.max_source_queries_per_run)
        grounded = ResearchRuns._grounded_cap()
        return {
            "criteria": criteria, "criteria_questions": list(criteria.questions), "criteria_depth": criteria.depth,
            "criteria_evidence_threshold": criteria.evidence_threshold, "criteria_recency_days": RECENCY_DAYS[criteria.recency],
            "criteria_sources": list(criteria.sources), "max_source_queries": total,
            "max_grounded_queries": min(grounded, total) if ProviderCode.LLM_WEB_SEARCH in criteria.sources else 0,
        }

    @staticmethod
    def _grounded_cap() -> int:
        """Paid searches one run may make. Unset means no separate limit (owner decision): they may use the whole call budget, and
        that budget is then the only ceiling (the database also requires searches to be part of it)."""
        configured = configurations.max_grounded_calls_per_run
        return configurations.max_source_queries_per_run if configured is None else configured

    @staticmethod
    def _over_daily_cap(user_id: int) -> bool:
        now = timezone.now()
        midnight = datetime(now.year, now.month, now.day, tzinfo=dt_timezone.utc)
        today = ResearchRun.objects.filter(created_at__gte=midnight)
        if today.count() >= configurations.research_max_runs_per_day:
            logger.warning("Daily research cap reached for everyone; no run started")
            return True
        if today.filter(requested_by_id=user_id).count() >= configurations.research_max_runs_per_user_per_day:
            logger.warning("Daily research cap reached for user_id=%s; no run started", user_id)
            return True
        return False

    @staticmethod
    def advance(run_id: int) -> None:
        """Decides what comes next: end the run (budget spent, nothing left) or make the next step READY and
        send it. Safe to call again at any time; it does nothing while a step is READY or RUNNING."""
        run = ResearchRun.objects.filter(pk=run_id).first()
        if run is None or run.status not in ACTIVE_STATUSES:
            return
        steps = list(run.steps.order_by("position"))
        if any(step.status in (StepStatus.READY, StepStatus.RUNNING) for step in steps):
            return
        if run.queries_used >= run.max_source_queries and any(step.status == StepStatus.PENDING for step in steps):
            ResearchRuns.finish(run_id, RunStatus.STOPPED_BUDGET, "the run used all of its provider calls")
            return
        following = next((step for step in steps if step.status == StepStatus.PENDING), None)
        if following is None:  # nothing left to do: finished, whatever the last steps found
            ResearchRuns.finish(run_id, RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished")
            return
        made_ready = ResearchStep.objects.filter(pk=following.pk, status=StepStatus.PENDING).update(
            status=StepStatus.READY, updated_at=timezone.now()
        )
        if made_ready:
            enqueue_step(following, run.lane)

    @staticmethod
    def finish(run_id: int, status: str, reason: str) -> bool:
        """Ends an active run once. Steps that never started are SKIPPED. Returns False if it had already ended."""
        now = timezone.now()
        confidence = Company.objects.filter(research_runs__pk=run_id).values_list("identity_confidence", flat=True).first()
        changed = ResearchRun.objects.filter(pk=run_id, status__in=ACTIVE_STATUSES).update(
            status=status, stop_reason=reason[:255], finished_at=now, updated_at=now, identity_confidence_at_end=confidence,
        )
        if changed:
            ResearchStep.objects.filter(run_id=run_id, status__in=(StepStatus.PENDING, StepStatus.READY)).update(
                status=StepStatus.SKIPPED, finished_at=now, updated_at=now
            )
            logger.info("Research run ended: run_id=%s status=%s", run_id, status)
            if status != RunStatus.CANCELLED:  # a person who stopped it does not want more work made from it
                ResearchRuns._apply_evidence_threshold(run_id)  # first, so its gaps can become suggestions
                ResearchRuns._propose_suggestions(run_id)
                ResearchRuns._score_company(run_id)
        return bool(changed)

    @staticmethod
    def _score_company(run_id: int) -> None:
        """Stores a new score for the run's company under the ACTIVE config, linked to the run. Does nothing when no config
        is ACTIVE (only an ADMIN makes one) or the company is deactivated. Never raises and never changes how the run ended.
        Reads stored data only: no model, no network, no cost."""
        try:
            from tradepilot_apps.scoring.models import ScoringConfig
            from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine

            company_id = ResearchRun.objects.filter(pk=run_id, company__is_active=True).values_list("company_id", flat=True).first()
            if company_id is None:
                return
            if ScoringConfig.get_active() is None:
                logger.info("No score after research run_id=%s: no scoring config is ACTIVE", run_id)
                return
            score = ScoringEngine.score_company(company_id, research_run_id=run_id)
            logger.info("Company scored after research run: run_id=%s score_id=%s", run_id, score.pk)
        except Exception:  # noqa: BLE001 - the score can be asked for again; the run has already ended
            logger.exception("Could not score the company after research run_id=%s", run_id)

    @staticmethod
    def _apply_evidence_threshold(run_id: int) -> None:
        """Applies the run's evidence threshold to what the run found: a NEEDS_VERIFICATION gap for each researched field
        whose current values rest on one independent source category only. PREFER_CORROBORATED checks the fields the
        dictionary already wants corroborated (minimum 2 or more), TWO_INDEPENDENT every field; ANY_SOURCE or no criteria
        does nothing. Restricted sources and a person's or our own entries do not count; a field in an open conflict is
        left to the conflict. Never raises and never changes how the run ended. Rules only, no provider call."""
        try:
            from tradepilot_apps.common.models import ComplianceStatus, SourceType
            from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
            from tradepilot_apps.evidence.models import ConflictStatus, EvidenceClaim
            from tradepilot_apps.evidence.services.profile_service import NOT_INDEPENDENT_SOURCES
            from tradepilot_apps.research.agents.common import open_gap
            from tradepilot_apps.research.models import EvidenceThreshold, GapReason

            run = ResearchRun.objects.select_related("company").filter(pk=run_id, company__is_active=True).first()
            if run is None or run.criteria_evidence_threshold not in (EvidenceThreshold.PREFER_CORROBORATED, EvidenceThreshold.TWO_INDEPENDENT):
                return
            definitions = FieldDefinition.objects.filter(
                pk__in=EvidenceClaim.objects.filter(research_run=run).values("field_definition_id"), owner_type=OwnerType.RESEARCH
            )
            if run.criteria_evidence_threshold == EvidenceThreshold.PREFER_CORROBORATED:
                definitions = definitions.filter(min_source_categories__gte=2)
            opened = 0
            for definition in definitions:
                current = EvidenceClaim.objects.filter(company=run.company, field_definition=definition, superseded_by__isnull=True)
                if current.filter(conflict_set__status=ConflictStatus.OPEN).exists():
                    continue
                categories = set(
                    current.exclude(source__compliance_status=ComplianceStatus.RESTRICTED)
                    .exclude(source_type__in=NOT_INDEPENDENT_SOURCES).values_list("source_type", flat=True)
                )
                if len(categories) != 1:
                    continue
                found = SourceType(next(iter(categories))).label
                open_gap(run.company, definition, GapReason.NEEDS_VERIFICATION,
                         f"Only one kind of source so far ({found}); the research criteria ask for a second independent source.", run)
                opened += 1
            logger.info("Evidence threshold applied: run_id=%s threshold=%s fields_short=%s", run_id, run.criteria_evidence_threshold, opened)
        except Exception:  # noqa: BLE001 - the gaps are a bonus; the run has already ended
            logger.exception("Could not apply the evidence threshold after research run_id=%s", run_id)

    @staticmethod
    def _propose_suggestions(run_id: int) -> None:
        """Turns what the run found (and what is still missing) into suggestions. Never raises and never changes how the run
        ended: a failure here is logged and the run stays finished. Rules only, no provider call."""
        try:
            from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
            from tradepilot_apps.research.services.suggestion_source import ResearchSuggestionSource

            company_id = ResearchRun.objects.filter(pk=run_id).values_list("company_id", flat=True).first()
            stored = SuggestionIntake.run(ResearchSuggestionSource(), company_id)
            logger.info("Suggestions after research run: run_id=%s proposed=%s new=%s", run_id, len(stored), sum(1 for item in stored if item.created))
        except Exception:  # noqa: BLE001 - the suggestions are a bonus; the run has already ended
            logger.exception("Could not propose suggestions after research run_id=%s", run_id)

    @staticmethod
    def cancel(run_id: int) -> bool:
        return ResearchRuns.finish(run_id, RunStatus.CANCELLED, "cancelled by a person")

    @staticmethod
    def spend_query(run_id: int, grounded: bool = False) -> str:
        """Takes one call from the run's budget: 'OK', or 'TOTAL' / 'GROUNDED' for the budget that is used up. One
        conditional update, so two workers cannot spend the same last call; the database checks are the last line of defence."""
        conditions = {"pk": run_id, "queries_used__lt": F("max_source_queries")}
        changes = {"queries_used": F("queries_used") + 1, "updated_at": timezone.now()}
        if grounded:
            conditions["grounded_queries_used__lt"] = F("max_grounded_queries")
            changes["grounded_queries_used"] = F("grounded_queries_used") + 1
        if ResearchRun.objects.filter(**conditions).update(**changes):
            return "OK"
        run = ResearchRun.objects.get(pk=run_id)
        return "TOTAL" if run.queries_used >= run.max_source_queries else "GROUNDED"

    @staticmethod
    def spend_one_query(run_id: int) -> bool:
        return ResearchRuns.spend_query(run_id, grounded=False) == "OK"
