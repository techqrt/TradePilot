"""A company's other names and its relationships to other companies. Reads only. A row resting only on evidence from
RESTRICTED sources is left out, and such claims are not counted."""

from django.db.models import Count, Q

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_ordering
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.companies.models import Company, CompanyAlias, CompanyRelationship

OUTGOING, INCOMING = "OUTGOING", "INCOMING"
_OPEN_SOURCES = [status for status in ComplianceStatus.values if status != ComplianceStatus.RESTRICTED]
# Stated as what is allowed, not as "not restricted": a negation across a many-to-many would drop a row's open claims too.
_OPEN = Q(evidence_claims__source__isnull=True) | Q(evidence_claims__source__compliance_status__in=_OPEN_SOURCES)


def _company(company_id: int) -> None:
    if Company.get_active(company_id) is None:
        raise NotFoundError("Company not found")


def _visible(rows):
    counted = rows.annotate(
        linked=Count("evidence_claims", distinct=True),
        evidence_claim_count=Count("evidence_claims", filter=Q(evidence_claims__isnull=False) & _OPEN, distinct=True),
    )
    return counted.filter(Q(linked=0) | Q(evidence_claim_count__gt=0))


def _listed(rows, model, values, ordering, filter_key, filter_value, from_date, to_date) -> list[dict]:
    rows = rows.filter(**validated_filter(filter_key, filter_value, model.FILTERABLE, model))
    if from_date:
        rows = rows.filter(created_at__gte=from_date)
    if to_date:
        rows = rows.filter(created_at__lte=to_date)
    return list(_visible(rows).order_by(*validated_ordering(model, ordering)).values(*values))


def aliases(company_id: int, values: list[str], ordering: str | None = None, filter_key: str = "", filter_value: str = "",
            search_key: str = "", from_date=None, to_date=None) -> list[dict]:
    _company(company_id)
    rows = CompanyAlias.objects.filter(company_id=company_id)
    if search_key.strip():
        rows = rows.filter(value__icontains=search_key.strip())
    return _listed(rows, CompanyAlias, values, ordering, filter_key, filter_value, from_date, to_date)


def relationships(company_id: int, values: list[str], ordering: str | None = None, filter_key: str = "", filter_value: str = "",
                  search_key: str = "", from_date=None, to_date=None) -> list[dict]:
    """Both ways: rows recorded on this company (OUTGOING) and rows on another company that point at it (INCOMING). Rows
    involving a deleted company are left out. `direction` is added to each row."""
    _company(company_id)
    rows = CompanyRelationship.objects.filter(
        Q(company_id=company_id) | Q(related_company_id=company_id), company__is_active=True,
    ).filter(Q(related_company__isnull=True) | Q(related_company__is_active=True))
    if search_key.strip():
        text = search_key.strip()
        rows = rows.filter(Q(related_name__icontains=text) | Q(related_company__display_name__icontains=text)
                           | Q(company__display_name__icontains=text))
    wanted = list(dict.fromkeys([*values, "company_id"]))
    found = _listed(rows, CompanyRelationship, wanted, ordering, filter_key, filter_value, from_date, to_date)
    for row in found:
        row["direction"] = OUTGOING if row["company_id"] == company_id else INCOMING
        if "company_id" not in values:
            del row["company_id"]
    return found
