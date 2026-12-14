"""The workflow page: counts for each of its eight stages, worked out from the records when asked, nothing stored. Each count
reuses the code behind the screen the stage links to, so the number here is the number there. Counts only: a stage has no
'done' state because every stage is judged per company."""

from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.services.dashboard import OPEN_STAGES, Dashboard
from tradepilot_apps.companies.services.pipeline import Pipeline
from tradepilot_apps.companies.services.resolution import NEEDS_REVIEW, NO_CANDIDATES, RESOLVED, ResolutionQueue
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus
from tradepilot_apps.intake.models import BatchStatus, ImportBatch
from tradepilot_apps.notes_actions.models import ActionSuggestion, SuggestionState
from tradepilot_apps.research.models import ACTIVE_STATUSES, FINISHED_STATUSES, GapStatus, ResearchCriteria, ResearchGap, ResearchRun, RunStatus
from tradepilot_apps.scoring.services.queue import ScoringQueue
from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile

FINISHED_DAYS = 30


class Workflow:
    @staticmethod
    def get(user_id: int) -> dict:
        return {
            "tanshuSetup": Workflow._setup(),
            "userImport": Workflow._import(),
            "entityResolution": Workflow._resolution(user_id),
            "researchCriteria": {"saved": ResearchCriteria.objects.filter(is_active=True).count()},
            "sourceEnrichment": Workflow._enrichment(),
            "evidence": Workflow._evidence(),
            "scoring": ScoringQueue.summary(),
            "salesAction": Workflow._sales(),
        }

    @staticmethod
    def _setup() -> dict:
        return {"capabilities": TanshuCapability.objects.filter(is_active=True).count(), "profileSaved": TanshuProfile.objects.exists()}

    @staticmethod
    def _import() -> dict:
        batches = ImportBatch.objects.all()
        by_status = dict(batches.order_by().values_list("status").annotate(total=Count("pk")))
        return {
            "batches": batches.count(), "processed": by_status.get(BatchStatus.PROCESSED, 0), "failed": by_status.get(BatchStatus.FAILED, 0),
            "rowsImported": sum(batches.values_list("imported_count", flat=True)),
            "lastImportAt": batches.order_by("-created_at").values_list("created_at", flat=True).first(),
        }

    @staticmethod
    def _resolution(user_id: int) -> dict:
        states = [row["state"] for row in ResolutionQueue.rows(user_id=user_id)]
        return {"resolved": states.count(RESOLVED), "needsReview": states.count(NEEDS_REVIEW), "noCandidates": states.count(NO_CANDIDATES)}

    @staticmethod
    def _enrichment() -> dict:
        companies = Company.objects.filter(is_active=True)
        runs = ResearchRun.objects.filter(company__is_active=True)
        researched = runs.filter(status__in=FINISHED_STATUSES).exclude(status=RunStatus.CANCELLED).values("company").distinct().count()
        since = timezone.now() - timedelta(days=FINISHED_DAYS)
        return {
            "activeRuns": runs.filter(status__in=ACTIVE_STATUSES).count(), "companiesResearched": researched,
            "companiesNeverResearched": companies.count() - researched,
            "runsFinished": {"days": FINISHED_DAYS, "count": runs.filter(status__in=FINISHED_STATUSES, finished_at__gte=since).count()},
        }

    @staticmethod
    def _evidence() -> dict:
        return {
            "openConflicts": ConflictSet.objects.filter(status=ConflictStatus.OPEN, company__is_active=True).count(),
            "openGaps": ResearchGap.objects.filter(status=GapStatus.OPEN, company__is_active=True).count(),
        }

    @staticmethod
    def _sales() -> dict:
        follow_ups = Dashboard._follow_ups()
        return {
            "openFollowUps": follow_ups["open"], "overdueFollowUps": follow_ups["overdue"],
            "waitingSuggestions": ActionSuggestion.objects.filter(state=SuggestionState.SUGGESTED, company__is_active=True).count(),
            "openPipeline": sum(1 for row in Pipeline.rows() if row["stage"] in OPEN_STAGES),
        }
