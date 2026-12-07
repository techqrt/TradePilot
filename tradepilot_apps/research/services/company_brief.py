from django.db.models import Case, Count, IntegerField, Q, Value, When

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import ConflictSet
from tradepilot_apps.evidence.models.conflict_set import ConflictStatus
from tradepilot_apps.evidence.services.profile_read import ProfileRead
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionState
from tradepilot_apps.research.models import GapStatus, ResearchGap
from tradepilot_apps.scoring.models import OpportunityScore, ProductOpportunity

# The profile fields the brief quotes. Their values are shown as stored, with their own status and confidence.
FACT_KEYS = [
    "company.business_model", "product.primary_product_category", "company.country", "events.buying_trigger",
    "opportunity.recommended_sales_angle", "opportunity.key_customer_pain_point",
]
MAX_OPPORTUNITIES, MAX_SUGGESTIONS, MAX_CONTACTS = 3, 3, 5
# Who comes first among key contacts (first = most important); a value not listed, or not set, comes last.
BUYING_ROLE_ORDER = ["ECONOMIC_BUYER", "FINAL_APPROVER", "PROCUREMENT_BUYER", "CATEGORY_BUYER", "EXECUTIVE", "TECHNICAL_INFLUENCER"]
SENIORITY_ORDER = ["C_LEVEL", "VP", "DIRECTOR", "MANAGER"]
INFLUENCE_ORDER = ["HIGH", "MEDIUM", "LOW"]


def _rank(column: str, order: list[str]) -> Case:
    return Case(*[When(**{column: value}, then=Value(place)) for place, value in enumerate(order)],
                default=Value(len(order)), output_field=IntegerField())
NOTE = ("Assembled from stored evidence, the latest score and open recommendations. No model wrote this text, and nothing here "
        "is confirmed buyer intent. A missing item means nothing is stored for it.")


class CompanyBrief:
    """The company page's 'AI opportunity brief': what is known, what is recommended and what is missing, as data.
    Reads only. It never calls a model, never writes, and never names a claim from a RESTRICTED source."""

    @staticmethod
    def for_company(company_id: int) -> dict:
        company = Company.get(company_id, ["company_id", "display_name", "identity_confidence", "country_code"])
        if company is None:
            raise NotFoundError("Company not found")
        profile = ProfileRead.for_company(company_id)
        by_key = {field["fieldKey"]: field for module in profile["modules"] for field in module["fields"]}
        return {
            "companyId": company["company_id"],
            "companyName": company["display_name"],
            "identityConfidence": company["identity_confidence"],
            "facts": [CompanyBrief._fact(by_key[key]) for key in FACT_KEYS if key in by_key],
            "score": CompanyBrief._score(company_id),
            "opportunities": CompanyBrief._opportunities(company_id),
            "suggestions": CompanyBrief._suggestions(company_id),
            "keyContacts": CompanyBrief._contacts(company_id),
            "openConflicts": ConflictSet.objects.filter(company_id=company_id, status=ConflictStatus.OPEN).count(),
            "openGaps": ResearchGap.objects.filter(company_id=company_id, status=GapStatus.OPEN).count(),
            "note": NOTE,
        }

    @staticmethod
    def _fact(field: dict) -> dict:
        return {key: field[key] for key in ("fieldKey", "label", "value", "verificationStatus", "confidence", "claimCount")}

    @staticmethod
    def _score(company_id: int) -> dict | None:
        found = OpportunityScore.current_for([company_id], ["score_id", "overall_score", "priority_tier", "config__version", "computed_at"])
        if company_id not in found:
            return None
        score, system = found[company_id]
        return {"scoreId": score["score_id"], "overallScore": score["overall_score"], "priorityTier": score["priority_tier"],
                "configVersion": score["config__version"], "computedAt": score["computed_at"], "scoredByType": score["scored_by_type"],
                "systemScore": system["overall_score"] if system else None}

    @staticmethod
    def _opportunities(company_id: int) -> list[dict]:
        restricted = Q(evidence_claims__source__compliance_status=ComplianceStatus.RESTRICTED)
        rows = ProductOpportunity.objects.filter(company_id=company_id)
        newest = rows.order_by("-created_at", "-product_opportunity_id").values_list("research_run_id", flat=True).first()
        if newest is None and not rows.exists():
            return []
        rows = rows.filter(research_run_id=newest)  # the newest run's recommendations only
        rows = (rows.annotate(claim_count=Count("evidence_claims", filter=~restricted, distinct=True))
                .order_by("opportunity_kind", "rank", "product_opportunity_id")
                .values("opportunity_kind", "rank", "title", "rationale", "gap_description", "verification_status", "claim_count"))
        return [{"kind": r["opportunity_kind"], "rank": r["rank"], "title": r["title"], "rationale": r["rationale"],
                 "gapDescription": r["gap_description"], "verificationStatus": r["verification_status"],
                 "claimCount": r["claim_count"], "label": "Recommendation"}
                for r in rows[:MAX_OPPORTUNITIES + MAX_OPPORTUNITIES]]  # up to three top opportunities and three white spaces

    @staticmethod
    def _suggestions(company_id: int) -> list[dict]:
        rows = (ActionSuggestion.objects.filter(company_id=company_id, state=SuggestionState.SUGGESTED)
                .order_by("-generated_at", "-suggestion_id")
                .values("suggestion_id", "suggestion_type", "title", "priority_hint", "confidence", "verification_status")[:MAX_SUGGESTIONS])
        return [{"suggestionId": r["suggestion_id"], "suggestionType": r["suggestion_type"], "title": r["title"],
                 "priorityHint": r["priority_hint"], "confidence": r["confidence"],
                 "verificationStatus": r["verification_status"], "label": "Recommendation"} for r in rows]

    @staticmethod
    def _contacts(company_id: int) -> list[dict]:
        """Names and roles only (no email, phone or LinkedIn address); a person marked do-not-contact is left out.
        Ranked by who matters most to a sale: buying role, then seniority, then influence, then name."""
        rows = (Contact.objects.filter(company_id=company_id, is_active=True, do_not_contact=False)
                .annotate(role_rank=_rank("buying_role", BUYING_ROLE_ORDER), seniority_rank=_rank("seniority", SENIORITY_ORDER),
                          influence_rank=_rank("influence_level", INFLUENCE_ORDER))
                .order_by("role_rank", "seniority_rank", "influence_rank", "full_name", "contact_id")
                .values("contact_id", "full_name", "job_title", "buying_role")[:MAX_CONTACTS])
        return [{"contactId": r["contact_id"], "fullName": r["full_name"], "jobTitle": r["job_title"], "buyingRole": r["buying_role"]}
                for r in rows]
