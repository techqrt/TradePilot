from tradepilot.config import configurations
from tradepilot_apps.research.models import QUESTIONS, RECENCY_DAYS, SELECTABLE_SOURCES, EvidenceThreshold, Recency, ResearchDepth
from tradepilot_apps.research.services.sources import SourceList

DEPTH_LABELS = {ResearchDepth.STANDARD: "Standard", ResearchDepth.COMPREHENSIVE: "Comprehensive", ResearchDepth.DEEP_DIVE: "Deep dive"}
THRESHOLD_LABELS = {
    EvidenceThreshold.ANY_SOURCE: "Any source", EvidenceThreshold.PREFER_CORROBORATED: "Prefer corroborated",
    EvidenceThreshold.TWO_INDEPENDENT: "Two independent sources",
}
RECENCY_LABELS = {Recency.DAYS_90: "Last 90 days", Recency.MONTHS_12: "Last 12 months", Recency.MONTHS_24: "Last 24 months"}


def search_budget(depth: str, total: int) -> int:
    """Calls a run may make at this depth, from the server's setting `total`: halved for standard, one and a half times for a deep dive."""
    return {ResearchDepth.STANDARD: max(1, total // 2), ResearchDepth.DEEP_DIVE: total * 3 // 2}.get(depth, total)


class CriteriaOptions:
    @staticmethod
    def get() -> dict:
        """Everything a criteria form offers. The evidence threshold is recorded but not applied by a run yet (`enforced` false)."""
        sources = [row for row in SourceList.rows() if row["source_key"] in SELECTABLE_SOURCES]
        return {
            "questions": [{"value": key, "label": label} for key, (label, _) in QUESTIONS.items()],
            "depths": [{"value": value, "label": DEPTH_LABELS[value], "searchBudget": search_budget(value, configurations.max_source_queries_per_run)} for value in ResearchDepth.values],
            "evidenceThresholds": [{"value": value, "label": THRESHOLD_LABELS[value], "enforced": False} for value in EvidenceThreshold.values],
            "recencies": [{"value": value, "label": RECENCY_LABELS[value], "days": RECENCY_DAYS[value]} for value in Recency.values],
            "sources": [{"sourceKey": row["source_key"], "name": row["name"], "state": row["state"]} for row in sources],
        }
