from django.db.models import Count, Max, Q

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.research.models import GapStatus, ResearchGap

# The layer names the company page shows (UI: 'Research source coverage'), mapped to the source types that fill them.
# My proposal for the mapping; 'LLM & 144-Field Engine' is not a source (AI is never a source type), so it has no row.
LAYERS = [
    ("Government / Registries", [SourceType.GOVERNMENT_REGISTRY]),
    ("Trade Data", [SourceType.TRADE_IMPORT_DATA]),
    ("GLEIF", [SourceType.REGISTRY_GLEIF]),
    ("Apollo", [SourceType.ENRICHMENT_APOLLO]),
    ("Company Website", [SourceType.OFFICIAL_COMPANY, SourceType.BUSINESS_DOCUMENT]),
    ("B2B Directories", [SourceType.B2B_DIRECTORY, SourceType.INDUSTRY_ASSOCIATION]),
    ("LinkedIn", [SourceType.PROFESSIONAL_NETWORK]),
    ("Retailer / Ecommerce", [SourceType.RETAILER_WEBSITE]),
    ("Trade Fairs", [SourceType.TRADE_FAIR]),
    ("News & Hiring Signals", [SourceType.NEWS_PRESS, SourceType.JOB_LISTING]),
    ("Social / OSINT", [SourceType.SOCIAL_CONTENT]),
    ("Entered by people", [SourceType.USER_ENTRY, SourceType.INTERNAL_CRM]),
]


class CompanyCoverage:
    """Which source layers have evidence for one company, and which fields rest on too few source categories.
    Stored data only; claims from RESTRICTED sources are not counted (the same rule as the claim list)."""

    @staticmethod
    def for_company(company_id: int) -> dict:
        company = Company.get(company_id, ["company_id", "display_name"])
        if company is None:
            raise NotFoundError("Company not found")
        per_type = {
            row["source_type"]: row
            for row in EvidenceClaim.visible(False).filter(company_id=company_id, superseded_by__isnull=True)
            .values("source_type")
            .annotate(claims=Count("claim_id"), fields=Count("field_definition", distinct=True), latest=Max("created_at"))
        }
        layers = []
        for name, types in LAYERS:
            rows = [per_type[t] for t in types if t in per_type]
            claims = sum(r["claims"] for r in rows)
            layers.append({
                "layer": name,
                "sourceTypes": [t.value for t in types],
                "status": "FOUND" if claims else "NOT_FOUND",  # nothing stored is 'not found', never 'checked and empty'
                "claimCount": claims,
                "fieldCount": sum(r["fields"] for r in rows),  # a field backed by two types of one layer is counted twice
                "latestEvidenceAt": max((r["latest"] for r in rows), default=None),
            })
        below, with_evidence = CompanyCoverage._fields_below_minimum(company_id)
        open_gaps = list(
            ResearchGap.objects.filter(company_id=company_id, status=GapStatus.OPEN).values("reason").annotate(total=Count("gap_id")).order_by("reason")
        )
        return {
            "companyId": company["company_id"],
            "companyName": company["display_name"],
            "layers": layers,
            "layersFound": sum(1 for layer in layers if layer["claimCount"]),
            "layersTotal": len(layers),
            "fieldsWithEvidence": with_evidence,
            "fieldsBelowMinimumCategories": below,
            "openGapsByReason": [{"reason": g["reason"], "count": g["total"]} for g in open_gaps],
        }

    @staticmethod
    def _fields_below_minimum(company_id: int) -> tuple[list[dict], int]:
        restricted = Q(selected_claims__source__compliance_status=ComplianceStatus.RESTRICTED)
        rows = (
            ProfileField.objects.filter(company_id=company_id)
            .annotate(categories=Count("selected_claims__source_type", filter=~restricted, distinct=True),
                      claims=Count("selected_claims", filter=~restricted, distinct=True))
            .filter(claims__gt=0)
            .values("field_definition__field_key", "field_definition__label", "field_definition__min_source_categories", "categories")
            .order_by("field_definition__sort_order", "field_definition__field_key")
        )
        rows = list(rows)
        below = [
            {"fieldKey": r["field_definition__field_key"], "label": r["field_definition__label"],
             "categoriesFound": r["categories"], "categoriesNeeded": r["field_definition__min_source_categories"]}
            for r in rows if r["categories"] < r["field_definition__min_source_categories"]
        ]
        return below, len(rows)
