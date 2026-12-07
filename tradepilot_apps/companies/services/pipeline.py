"""The pipeline: every active company with its sales fields, a few researched facts and its latest score, and the totals per
stage. Reads only. The values live in profile fields (there is no opportunity table: one opportunity per company), so the rows
are put together here from a fixed number of queries, and filtering and sorting happen in Python, the same on every database.
Unknown is null, never zero; a value resting only on RESTRICTED sources is unknown here, as on the profile."""

from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count

from tradepilot.config import configurations
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.evidence.services import sales_rules as rules
from tradepilot_apps.scoring.models import OpportunityScore

NO_STAGE, UNRECOGNISED = "NONE", "UNRECOGNISED"
STAGE_FILTERS = (*rules.PIPELINE_STAGES, NO_STAGE, UNRECOGNISED)
FIELDS = {
    "stage": rules.STAGE_KEY, "opportunity_value": rules.VALUE_KEY, "probability": rules.PROBABILITY_KEY,
    "expected_order_date": "internal.expected_order_date", "po_status": "internal.po_status",
    "customer_status": "internal.customer_status", "primary_product_category": "product.primary_product_category",
    "business_model": "company.business_model",
}
WITH_STATUS = ("primary_product_category", "business_model")  # researched, so the reader needs to know how sure it is
SORTABLE = ("display_name", "opportunity_value", "probability", "expected_order_date", "latest_score")
SCORE_COLUMNS = ["overall_score", "priority_tier", "computed_at", "config__version"]
COMPANY_COLUMNS = ["company_id", "display_name", "primary_domain", "country_code", "owner_id", "owner__name"]


def _amount(number: Decimal) -> float:
    return float(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def profile_values(company_ids: list[int], fields: dict[str, str]) -> dict[int, dict]:
    """company id -> {name: (value, verification status)} for `fields` ({name: field key}), in one read. A value resting only
    on RESTRICTED sources is left out, as on the profile."""
    names = {key: name for name, key in fields.items()}
    found: dict[int, dict] = {}
    queryset = (ProfileField.objects.filter(company_id__in=company_ids, field_definition__field_key__in=names)
                .select_related("field_definition").prefetch_related("selected_claims__source"))
    for field in queryset:
        claims = list(field.selected_claims.all())
        if claims and all(c.source is not None and c.source.compliance_status == ComplianceStatus.RESTRICTED for c in claims):
            continue
        found.setdefault(field.company_id, {})[names[field.field_definition.field_key]] = (field.value, field.verification_status)
    return found


class Pipeline:
    @staticmethod
    def rows(*, search_key: str = "", from_date=None, to_date=None, named_filters: dict | None = None, stage: str | None = None,
             sort_column: str = "display_name", descending: bool = False) -> list[dict]:
        companies = Company.get_all(COMPANY_COLUMNS, search_key=search_key, from_date=from_date, to_date=to_date,
                                    named_filters=named_filters)
        ids = [company["company_id"] for company in companies]
        values = profile_values(ids, FIELDS)
        scores = OpportunityScore.current_for(ids, SCORE_COLUMNS)
        contacts = dict(Contact.objects.filter(company_id__in=ids, is_active=True).order_by()
                        .values_list("company_id").annotate(total=Count("contact_id")))
        rows = [Pipeline._row(company, values.get(company["company_id"], {}), scores.get(company["company_id"]),
                              contacts.get(company["company_id"], 0)) for company in companies]
        if stage:
            rows = [row for row in rows if Pipeline._bucket(row) == stage]
        return Pipeline._sorted(rows, sort_column, descending)

    @staticmethod
    def summary(*, search_key: str = "", named_filters: dict | None = None) -> dict:
        return Pipeline.summary_of(Pipeline.rows(search_key=search_key, named_filters=named_filters))

    @staticmethod
    def summary_of(rows: list[dict]) -> dict:
        groups: dict[str, list[dict]] = {bucket: [] for bucket in STAGE_FILTERS}
        for row in rows:
            groups[Pipeline._bucket(row)].append(row)
        return {
            "currency": configurations.pipeline_currency, "totalCompanies": len(rows),
            "stages": [{"stage": stage, **Pipeline._totals(groups[stage])} for stage in rules.PIPELINE_STAGES],
            "noStage": Pipeline._totals(groups[NO_STAGE]), "unrecognised": Pipeline._totals(groups[UNRECOGNISED]),
        }

    # ---- reading ----

    @staticmethod
    def _row(company: dict, values: dict, scores: tuple[dict, dict | None] | None, contact_count: int) -> dict:
        score, system = scores or (None, None)
        value = {column: values.get(column, (None, None))[0] for column in FIELDS}
        amount = rules.money_of(value["opportunity_value"])
        chance = rules.probability_of(value["probability"])
        row = {
            **{column: company[column] for column in COMPANY_COLUMNS},
            "contact_count": contact_count,
            "stage": rules.stage_of(value["stage"]) or value["stage"],
            "stage_recognised": None if value["stage"] is None else rules.stage_of(value["stage"]) is not None,
            # Saved values are shown as they are, even ones the rules would refuse today; only good ones are calculated with.
            "opportunity_value": Pipeline._shown(value["opportunity_value"]),
            "probability": Pipeline._shown(value["probability"]),
            "weighted_value": None if amount is None or chance is None else _amount(amount * chance / 100),
            "currency": configurations.pipeline_currency,
            "expected_order_date": value["expected_order_date"], "po_status": value["po_status"],
            "customer_status": value["customer_status"],
            "latest_score": score["overall_score"] if score else None,
            "latest_score_type": score["scored_by_type"] if score else None,
            "system_score": system["overall_score"] if system else None,
            "priority_tier": score["priority_tier"] if score else None,
            "scored_at": score["computed_at"] if score else None,
            "score_config_version": score["config__version"] if score else None,
        }
        for column in WITH_STATUS:
            row[column], row[f"{column}_status"] = values.get(column, (None, None))
        return row

    @staticmethod
    def _shown(value) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _bucket(row: dict) -> str:
        if row["stage"] is None:
            return NO_STAGE
        return row["stage"] if row["stage_recognised"] else UNRECOGNISED

    @staticmethod
    def _sorted(rows: list[dict], column: str, descending: bool) -> list[dict]:
        """Unknown values come last whichever way the list is sorted; equal values stay in name order."""
        rows = sorted(rows, key=lambda row: (row["display_name"].casefold(), row["company_id"]))
        if column == "display_name":
            return rows[::-1] if descending else rows
        known = [row for row in rows if row[column] is not None]
        known.sort(key=lambda row: row[column], reverse=descending)
        return known + [row for row in rows if row[column] is None]

    @staticmethod
    def _totals(rows: list[dict]) -> dict:
        amounts = [amount for row in rows if (amount := rules.money_of(row["opportunity_value"])) is not None]
        weighted = [Decimal(str(row["weighted_value"])) for row in rows if row["weighted_value"] is not None]
        return {
            "count": len(rows), "countWithValue": len(amounts),
            "totalValue": _amount(sum(amounts, Decimal(0))) if amounts else None,
            "weightedValue": _amount(sum(weighted, Decimal(0))) if weighted else None,
        }
