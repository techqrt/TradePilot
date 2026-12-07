"""Who a company is in relation to others: its confirmed legal entity with parents and subsidiaries, its other names, its
corporate links to other companies, merges, and companies that look like the same one. Reads only; nothing is decided here."""

from django.db.models import Q

from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.companies.models import Company, CompanyLegalEntity, LegalEntityRelationship
from tradepilot_apps.companies.models.company_legal_entity import LinkType
from tradepilot_apps.companies.models.company_relationship import RelationshipType
from tradepilot_apps.companies.services import company_links
from tradepilot_apps.intake.services.row_check import SAME_NAME_AND_COUNTRY, SAME_WEBSITE

CORPORATE_TYPES = {RelationshipType.PARENT_OF, RelationshipType.SUBSIDIARY_OF, RelationshipType.BRAND_OF,
                   RelationshipType.DUPLICATE_OF}
MAX_DUPLICATES = 10


def _entity(entity) -> dict:
    return {"legalEntityId": entity.pk, "lei": entity.lei, "legalName": entity.legal_name, "jurisdiction": entity.jurisdiction}


class CompanyIdentity:
    @staticmethod
    def for_company(company_id: int) -> dict:
        """A company that was merged away still answers, so an old link leads to the record that replaced it."""
        company = Company.objects.filter(pk=company_id).select_related("merged_into").first()
        if company is None or not (company.is_active or company.merged_into_id):
            raise NotFoundError("Company not found")
        merged = company.merged_into
        data = {
            "companyId": company.pk, "companyName": company.display_name, "entityKind": company.entity_kind,
            "primaryDomain": company.primary_domain, "countryCode": company.country_code,
            "identityConfidence": company.identity_confidence, "identityResolvedAt": company.identity_resolved_at,
            "mergedInto": {"companyId": merged.pk, "companyName": merged.display_name} if merged else None,
            "legalEntity": None, "candidateCount": 0, "parents": [], "subsidiaries": [], "names": [], "links": [],
            "mergedFrom": [], "possibleDuplicates": [], "possibleDuplicateCount": 0,
        }
        if not company.is_active:
            return data
        CompanyIdentity._add_legal(data, company.pk)
        data["names"] = CompanyIdentity._names(company.pk)
        data["links"] = CompanyIdentity._links(company.pk)
        data["mergedFrom"] = [{"companyId": pk, "companyName": name} for pk, name in Company.objects.filter(
            merged_into_id=company.pk).order_by("pk").values_list("pk", "display_name")]
        CompanyIdentity._add_duplicates(data, company)
        return data

    @staticmethod
    def _add_legal(data: dict, company_id: int) -> None:
        """Parents and subsidiaries are read only from the entity a person confirmed (PRIMARY): a candidate may not be
        this company at all."""
        links = CompanyLegalEntity.objects.filter(company_id=company_id)
        data["candidateCount"] = links.filter(link_type=LinkType.CANDIDATE).count()
        primary = links.filter(link_type=LinkType.PRIMARY).select_related("legal_entity").first()
        if primary is None:
            return
        data["legalEntity"] = _entity(primary.legal_entity)
        above = LegalEntityRelationship.objects.filter(child_id=primary.legal_entity_id).select_related("parent")
        below = LegalEntityRelationship.objects.filter(parent_id=primary.legal_entity_id).select_related("child")
        data["parents"] = [{"relationshipType": row.relationship_type, **_entity(row.parent)}
                           for row in above.order_by("relationship_type", "pk")]
        data["subsidiaries"] = [{"relationshipType": row.relationship_type, **_entity(row.child)}
                                for row in below.order_by("child__legal_name", "pk")]

    @staticmethod
    def _names(company_id: int) -> list[dict]:
        rows = company_links.aliases(company_id, ["alias_id", "alias_type", "value", "verification_status"])
        return [{"aliasId": r["alias_id"], "aliasType": r["alias_type"], "value": r["value"],
                 "verificationStatus": r["verification_status"]} for r in rows]

    @staticmethod
    def _links(company_id: int) -> list[dict]:
        rows = company_links.relationships(company_id, [
            "company_relationship_id", "relationship_type", "company_id", "company__display_name", "related_company_id",
            "related_company__display_name", "related_name", "verification_status"])
        found = []
        for row in rows:
            if row["relationship_type"] not in CORPORATE_TYPES:
                continue
            outgoing = row["direction"] == company_links.OUTGOING
            found.append({
                "relationshipId": row["company_relationship_id"], "relationshipType": row["relationship_type"],
                "direction": row["direction"],
                "otherCompanyId": row["related_company_id"] if outgoing else row["company_id"],
                "otherName": (row["related_company__display_name"] or row["related_name"]) if outgoing
                else row["company__display_name"],
                "verificationStatus": row["verification_status"],
            })
        return found

    @staticmethod
    def _add_duplicates(data: dict, company: Company) -> None:
        """The same rule the import uses: the same website, or the same name in the same country. A hint, not a decision."""
        same_website = Q(primary_domain=company.primary_domain) if company.primary_domain else Q(pk__in=[])
        same_name = Q(normalized_name=company.normalized_name, country_code=company.country_code)
        rows = Company.objects.filter(same_website | same_name, is_active=True).exclude(pk=company.pk)
        data["possibleDuplicateCount"] = rows.count()
        data["possibleDuplicates"] = [{
            "companyId": other.pk, "companyName": other.display_name, "primaryDomain": other.primary_domain,
            "countryCode": other.country_code,
            "reason": SAME_WEBSITE if company.primary_domain and other.primary_domain == company.primary_domain
            else SAME_NAME_AND_COUNTRY,
        } for other in rows.order_by("pk")[:MAX_DUPLICATES]]
