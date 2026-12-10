from django.db.models import Count, Q

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.models import ComplianceStatus, FieldModule
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.notes_actions.services.engagement import FIELD_KEYS as ENGAGEMENT_KEYS
from tradepilot_apps.research.models import GapStatus, ResearchGap, ResearchRun, RunStatus
from tradepilot_apps.scoring.models import OpportunityScore, OpportunityScoreComponent

# The one dictionary field that lives on a column, not in a profile row (lock L15).
SALES_OWNER_KEY = "internal.sales_owner"

ENGAGEMENT_KEY_SET = set(ENGAGEMENT_KEYS.values())

# Derived fields shown from the company's current score (the 11 mandated dimensions; no other score fields exist).
SCORE_FIELDS = {
    "opportunity.opportunity_score": "overall_score",
    "opportunity.sales_priority": "priority_tier",
    "opportunity.account_fit_score": "COMPANY_FIT",
    "opportunity.product_fit_score": "PRODUCT_FIT",
    "opportunity.buying_signal_score": "GROWTH_TRIGGER",
    "opportunity.decision_maker_accessibility_score": "DECISION_MAKER_ACCESS",
    "opportunity.research_confidence": "DATA_EVIDENCE_CONFIDENCE",
}
# Derived fields shown from the latest research run that was not cancelled.
RUN_FIELDS = {"opportunity.last_researched_date": "finished_at", "opportunity.research_status": "status"}

DEFINITION_COLUMNS = [
    "field_definition_id", "field_key", "label", "module", "ui_group", "data_type", "cardinality", "owner_type",
    "enum_values", "allow_user_entry", "dictionary_status", "sort_order",
]


class ProfileRead:
    """The CRM-ready company profile: every live dictionary field with its current value, so a field nobody has
    researched yet still shows up, as unknown. Reads only; ProfileService is the writer.

    The 20 engagement facts are worked out from follow-ups and notes, never stored, so they are not listed here:
    read them at `notes-actions/engagement/get/`. The score and research fields (SCORE_FIELDS, RUN_FIELDS) are filled
    from the current score and the latest run, as INFERRED.

    Takes seven queries whatever the number of fields: the company, the live dictionary, the profile rows (with
    their claim counts), the open gaps, the current score, its components and the latest run."""

    @staticmethod
    def for_company(company_id: int) -> dict:
        company = Company.get(company_id, ["company_id", "display_name", "owner__name"])
        if company is None:
            raise NotFoundError("Company not found")
        definitions = FieldDefinition.get_all_live(DEFINITION_COLUMNS)
        rows = ProfileRead._profile_rows(company_id)
        gaps, company_gaps = ProfileRead._open_gaps(company_id)
        derived = ProfileRead._derived_values(company_id)
        fields_by_module: dict[str, list[dict]] = {}
        for definition in definitions:
            key = definition["field_key"]
            if key in ENGAGEMENT_KEY_SET:
                continue
            field = ProfileRead._field(definition, rows.get(key), gaps.get(key, []))
            if key == SALES_OWNER_KEY:
                ProfileRead._serve_from_company(field, company)
            elif key in derived and derived[key] is not None:
                field.update({"value": derived[key], "verificationStatus": "INFERRED"})  # worked out, never entered
            fields_by_module.setdefault(definition["module"], []).append(field)
        return {
            "companyId": company["company_id"],
            "companyName": company["display_name"],
            "companyGaps": company_gaps,
            "modules": [
                {"module": module.value, "fields": fields_by_module[module.value]}
                for module in FieldModule if module.value in fields_by_module
            ],
        }

    @staticmethod
    def field_for_company(company_id: int, field_key: str) -> dict:
        """One field exactly as `for_company` shows it (used by the sales-field writes to answer with the new state)."""
        company = Company.get(company_id, ["company_id", "owner__name"])
        definition = FieldDefinition.get_by_key(field_key, DEFINITION_COLUMNS)
        if company is None:
            raise NotFoundError("Company not found")
        if definition is None:
            raise NotFoundError("Field not found")
        rows = ProfileRead._profile_rows(company_id, field_key)
        gaps, _ = ProfileRead._open_gaps(company_id, field_key)
        field = ProfileRead._field(definition, rows.get(field_key), gaps.get(field_key, []))
        if field_key == SALES_OWNER_KEY:
            ProfileRead._serve_from_company(field, company)
        return field

    @staticmethod
    def _profile_rows(company_id: int, field_key: str | None = None) -> dict[str, dict]:
        restricted = Q(selected_claims__source__compliance_status=ComplianceStatus.RESTRICTED)
        profile = ProfileField.objects.filter(company_id=company_id)
        if field_key is not None:
            profile = profile.filter(field_definition__field_key=field_key)
        rows = (
            profile
            .annotate(claim_count=Count("selected_claims"), restricted_count=Count("selected_claims", filter=restricted))
            .values("field_definition__field_key", "value", "verification_status", "confidence", "last_verified_at",
                    "conflict_set_id", "claim_count", "restricted_count")
        )
        return {row["field_definition__field_key"]: row for row in rows}

    @staticmethod
    def _open_gaps(company_id: int, field_key: str | None = None) -> tuple[dict[str, list[dict]], list[dict]]:
        by_field: dict[str, list[dict]] = {}
        general: list[dict] = []
        rows = ResearchGap.objects.filter(company_id=company_id, status=GapStatus.OPEN).order_by("created_at", "gap_id")
        if field_key is not None:
            rows = rows.filter(field_definition__field_key=field_key)
        for gap in rows.values("gap_id", "field_definition__field_key", "reason", "description"):
            item = {"gapId": gap["gap_id"], "reason": gap["reason"], "description": gap["description"]}
            key = gap["field_definition__field_key"]
            (by_field.setdefault(key, []) if key else general).append(item)
        return by_field, general

    @staticmethod
    def _field(definition: dict, row: dict | None, gaps: list[dict]) -> dict:
        field = {
            "fieldDefinitionId": definition["field_definition_id"],
            "fieldKey": definition["field_key"],
            "label": definition["label"],
            "uiGroup": definition["ui_group"],
            "dataType": definition["data_type"],
            "cardinality": definition["cardinality"],
            "ownerType": definition["owner_type"],
            "enumValues": definition["enum_values"],
            "allowUserEntry": definition["allow_user_entry"],
            "dictionaryStatus": definition["dictionary_status"],
            "value": None, "verificationStatus": None, "confidence": None, "lastVerifiedAt": None,
            "hasConflict": False, "conflictSetId": None, "claimCount": 0, "hasRestrictedEvidence": False,
            "openGaps": gaps,
        }
        if row is None:  # nothing speaks for this field: not researched (or computed elsewhere)
            return field
        all_restricted = row["claim_count"] > 0 and row["restricted_count"] == row["claim_count"]
        field.update({
            "value": None if all_restricted else row["value"],  # a value resting only on restricted evidence is withheld
            "verificationStatus": row["verification_status"],
            "confidence": None if all_restricted else row["confidence"],
            "lastVerifiedAt": row["last_verified_at"],
            "hasConflict": row["verification_status"] == "CONFLICTING",
            "conflictSetId": row["conflict_set_id"],
            "claimCount": row["claim_count"] - row["restricted_count"],
            "hasRestrictedEvidence": row["restricted_count"] > 0,
        })
        return field

    @staticmethod
    def _derived_values(company_id: int) -> dict:
        """field key -> value for the score and research fields, from the current score (latest manual, else latest
        system) and the latest run that was not cancelled. Unknown stays None, never 0. Three queries."""
        values: dict = dict.fromkeys([*SCORE_FIELDS, *RUN_FIELDS])
        current = OpportunityScore.current_for([company_id], ["score_id", "overall_score", "priority_tier"]).get(company_id)
        if current is not None:
            score = current[0]
            dimensions = dict(OpportunityScoreComponent.objects.filter(score_id=score["score_id"]).values_list("dimension", "value"))
            for key, source in SCORE_FIELDS.items():
                values[key] = score[source] if source in score else dimensions.get(source)
        run = (ResearchRun.objects.filter(company_id=company_id).exclude(status=RunStatus.CANCELLED)
               .order_by("-created_at", "-run_id").values("status", "finished_at").first())
        if run is not None:
            values["opportunity.research_status"] = run["status"]
            values["opportunity.last_researched_date"] = run["finished_at"].isoformat() if run["finished_at"] else None
        return values

    @staticmethod
    def _serve_from_company(field: dict, company: dict) -> None:
        """Sales Owner is `Company.owner`; no profile row exists for it, so the value comes from the company."""
        if company["owner__name"]:
            field.update({"value": company["owner__name"], "verificationStatus": "USER_PROVIDED"})
