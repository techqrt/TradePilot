"""The scoring queue: every active company with its current score or none yet, and the totals. Reads only; rows are put
together from a fixed number of queries and filtered and sorted in Python, as the pipeline is."""

from decimal import ROUND_HALF_UP, Decimal

from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.services.pipeline import profile_values
from tradepilot_apps.scoring.models import OpportunityScore

SCORED, PENDING = "SCORED", "PENDING"
STATES = (SCORED, PENDING)
SORTABLE = ("display_name", "current_score", "scored_at")
CATEGORY = {"product_category": "product.primary_product_category"}
COMPANY_COLUMNS = ["company_id", "display_name", "primary_domain", "country_code", "owner_id", "owner__name"]
SCORE_COLUMNS = [
    "score_id", "overall_score", "priority_tier", "computed_at", "config__version", "scored_by__name", "recommended_product",
    "recommended_next_action", "pitch_angle",
]


class ScoringQueue:
    @staticmethod
    def rows(*, search_key: str = "", from_date=None, to_date=None, named_filters: dict | None = None, category: str = "",
             state: str | None = None, sort_column: str = "display_name", descending: bool = False) -> list[dict]:
        companies = Company.get_all(COMPANY_COLUMNS, search_key=search_key, from_date=from_date, to_date=to_date,
                                    named_filters=named_filters)
        ids = [company["company_id"] for company in companies]
        categories = profile_values(ids, CATEGORY)
        scores = OpportunityScore.current_for(ids, SCORE_COLUMNS)
        rows = [ScoringQueue._row(company, categories.get(company["company_id"], {}), scores.get(company["company_id"]))
                for company in companies]
        wanted = category.strip().casefold()
        if wanted:
            rows = [row for row in rows if wanted in str(row["product_category"] or "").casefold()]
        if state:
            rows = [row for row in rows if row["state"] == state]
        return ScoringQueue._sorted(rows, sort_column, descending)

    @staticmethod
    def summary(*, search_key: str = "", named_filters: dict | None = None, category: str = "") -> dict:
        rows = ScoringQueue.rows(search_key=search_key, named_filters=named_filters, category=category)
        known = [row["current_score"] for row in rows if row["current_score"] is not None]
        average = float((Decimal(sum(known)) / len(known)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if known else None
        return {"records": len(rows), "scored": len(known), "pending": len(rows) - len(known), "averageScore": average}

    @staticmethod
    def _row(company: dict, values: dict, scores: tuple[dict, dict | None] | None) -> dict:
        current, system = scores or ({}, None)
        category, category_status = values.get("product_category", (None, None))
        return {
            **{column: company[column] for column in COMPANY_COLUMNS},
            "product_category": category, "product_category_status": category_status,
            # A score without an overall number (too little data) leaves the company waiting to be scored.
            "state": PENDING if current.get("overall_score") is None else SCORED,
            "current_score_id": current.get("score_id"), "current_score": current.get("overall_score"),
            "current_score_type": current.get("scored_by_type"), "priority_tier": current.get("priority_tier"),
            "scored_at": current.get("computed_at"), "score_config_version": current.get("config__version"),
            "scored_by_name": current.get("scored_by__name"),
            "system_score_id": system["score_id"] if system else None,
            "system_score": system["overall_score"] if system else None,
            "system_scored_at": system["computed_at"] if system else None,
            "recommended_product": current.get("recommended_product"),
            "recommended_next_action": current.get("recommended_next_action"), "pitch_angle": current.get("pitch_angle"),
        }

    @staticmethod
    def _sorted(rows: list[dict], column: str, descending: bool) -> list[dict]:
        """Unknown values come last whichever way the list is sorted; equal values stay in name order."""
        rows = sorted(rows, key=lambda row: (row["display_name"].casefold(), row["company_id"]))
        if column == "display_name":
            return rows[::-1] if descending else rows
        known = [row for row in rows if row[column] is not None]
        known.sort(key=lambda row: row[column], reverse=descending)
        return known + [row for row in rows if row[column] is None]
