"""The dashboard: totals worked out from records at the moment they are asked for, nothing stored. It reuses the pipeline rows
(so a figure here is the figure on the pipeline screen) and adds counts of people, follow-ups and waiting suggestions.
Unknown is null, never zero. The pipeline value counts only open stages (everything except Won and Lost)."""

from datetime import datetime, timedelta

from django.utils import timezone

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.services.pipeline import Pipeline, profile_values
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.services import sales_rules as rules
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, SuggestionState
from tradepilot_apps.notes_actions.models.action import ACTIVE_STATUSES
from tradepilot_apps.scoring.models import ScoringConfig

CLOSED_STAGES = ("Won", "Lost")
OPEN_STAGES = tuple(stage for stage in rules.PIPELINE_STAGES if stage not in CLOSED_STAGES)
LEAD_SOURCE_KEY = "internal.lead_source"
SOURCE_DAYS = 30


def _percent(now: int, before: int) -> float | None:
    """The change since `before` in percent; null when there was nothing to compare with."""
    return None if before == 0 else round((now - before) * 100 / before, 1)


def _month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class Dashboard:
    @staticmethod
    def get(top: int) -> dict:
        rows = Pipeline.rows()
        pipeline = Pipeline.summary_of(rows)
        open_rows = [row for row in rows if row["stage"] in OPEN_STAGES]
        return {
            "currency": pipeline["currency"],
            "prospects": Dashboard._prospects(len(rows)),
            "prospectsBySource": Dashboard._by_source(),
            "highIntent": Dashboard._high_intent(rows),
            "pipeline": {"open": Pipeline._totals(open_rows), "stages": pipeline["stages"], "noStage": pipeline["noStage"],
                         "unrecognised": pipeline["unrecognised"]},
            "priorityAccounts": [Dashboard._brief(row) for row in Dashboard._priority(rows)[:top]],
            "recentProspects": Dashboard._recent(rows, top),
            "contacts": Contact.objects.filter(is_active=True, company__is_active=True).count(),
            "followUps": Dashboard._follow_ups(),
            "waitingSuggestions": ActionSuggestion.objects.filter(state=SuggestionState.SUGGESTED, company__is_active=True).count(),
        }

    @staticmethod
    def _prospects(total: int) -> dict:
        before = Company.objects.filter(is_active=True, created_at__lt=_month_start(timezone.now())).count()
        return {"total": total, "atStartOfMonth": before, "changePercent": _percent(total, before)}

    @staticmethod
    def _by_source() -> dict:
        """Active companies created in the last 30 days, counted by their lead source. Every allowed value of the live
        dictionary row is listed (0 included); no value, a value resting only on RESTRICTED sources, or a value no longer
        allowed counts as not set."""
        since = timezone.now() - timedelta(days=SOURCE_DAYS)
        ids = list(Company.objects.filter(is_active=True, created_at__gte=since).values_list("company_id", flat=True))
        definition = FieldDefinition.get_live(LEAD_SOURCE_KEY)
        allowed = list(definition.enum_values or []) if definition else []
        values = profile_values(ids, {"lead_source": LEAD_SOURCE_KEY})
        counts = dict.fromkeys(allowed, 0)
        for found in values.values():
            value = found["lead_source"][0]
            if value in counts:
                counts[value] += 1
        return {"days": SOURCE_DAYS, "since": since, "total": len(ids),
                "bySource": [{"value": value, "count": count} for value, count in counts.items()],
                "notSet": len(ids) - sum(counts.values())}

    @staticmethod
    def _high_intent(rows: list[dict]) -> dict:
        """Companies whose current score is at or above the HIGH threshold of the ACTIVE scoring configuration. Without an
        active configuration, or one with no HIGH threshold, nothing is counted and the figures are null."""
        config = ScoringConfig.get_active()
        threshold = (config.priority_thresholds or {}).get("HIGH") if config else None
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
            return {"threshold": None, "count": None, "shareOfProspects": None}
        count = sum(1 for row in rows if row["latest_score"] is not None and row["latest_score"] >= threshold)
        return {"threshold": threshold, "count": count, "shareOfProspects": round(count * 100 / len(rows), 1) if rows else None}

    @staticmethod
    def _priority(rows: list[dict]) -> list[dict]:
        scored = [row for row in rows if row["latest_score"] is not None]
        return sorted(scored, key=lambda row: (-row["latest_score"], row["display_name"].casefold(), row["company_id"]))

    @staticmethod
    def _recent(rows: list[dict], top: int) -> list[dict]:
        by_id = {row["company_id"]: row for row in rows}
        newest = (Company.objects.filter(is_active=True).order_by("-created_at", "-company_id").values_list("company_id", "created_at")[:top])
        return [{**Dashboard._brief(by_id[pk]), "createdAt": created} for pk, created in newest if pk in by_id]

    @staticmethod
    def _brief(row: dict) -> dict:
        return {
            "companyId": row["company_id"], "displayName": row["display_name"], "countryCode": row["country_code"],
            "ownerName": row["owner__name"], "stage": row["stage"], "score": row["latest_score"],
            "scoreType": row["latest_score_type"], "priorityTier": row["priority_tier"],
        }

    @staticmethod
    def _follow_ups() -> dict:
        counts = Action.count()
        return {"open": sum(counts["byStatus"][status.value] for status in ACTIVE_STATUSES), "overdue": counts["overdue"]}
