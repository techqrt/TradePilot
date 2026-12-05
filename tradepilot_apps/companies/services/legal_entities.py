from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.companies.services.resolution import MatchReasons
from tradepilot_apps.companies.models import Company, CompanyLegalEntity, LegalEntityRegistryPage, LegalEntityRelationship


class LegalEntityRead:
    """A company's registered entities and everything the registry returned about them. Reads only."""

    @staticmethod
    def _company(company_id: int) -> None:
        if Company.get_active(company_id) is None:
            raise NotFoundError("Company not found")

    @staticmethod
    def for_company(company_id: int) -> dict:
        LegalEntityRead._company(company_id)
        reasons = MatchReasons(Company.get_active(company_id))
        links = list(CompanyLegalEntity.objects.filter(company_id=company_id).select_related("legal_entity", "decided_by")
                     .prefetch_related("evidence_claims__source").order_by("company_legal_entity_id"))
        ids = [link.legal_entity_id for link in links]
        datasets: dict[int, dict[str, dict]] = {}
        for page in LegalEntityRegistryPage.objects.filter(legal_entity_id__in=ids).defer("payload").order_by("legal_entity_id", "dataset", "page_number"):
            entry = datasets.setdefault(page.legal_entity_id, {}).setdefault(page.dataset, {"dataset": page.dataset, "pages": 0, "rowsStored": 0})
            entry["pages"] += 1
            entry["rowsStored"] += page.row_count
            entry.update(totalRows=page.total_rows, isComplete=not page.next_url and not page.failed_attempts, fetchedAt=page.updated_at)
        parents: dict[int, list] = {}
        for row in LegalEntityRelationship.objects.filter(child_id__in=ids).select_related("parent").order_by("relationship_type", "pk"):
            parents.setdefault(row.child_id, []).append({
                "relationshipType": row.relationship_type, "legalEntityId": row.parent_id, "lei": row.parent.lei, "legalName": row.parent.legal_name})
        matches = {link.legal_entity_id: reasons.for_entity(link.legal_entity) for link in links}
        return {"companyId": company_id, "legalEntities": [{
            "otherNames": matches[link.legal_entity_id][0], "matchReasons": matches[link.legal_entity_id][1],
            "decidedById": link.decided_by_id, "decidedByName": link.decided_by.name if link.decided_by else None,
            "decidedAt": link.decided_at, "decisionNote": link.decision_note,
            "evidenceClaimIds": sorted(
                claim.pk for claim in link.evidence_claims.all()
                if claim.source is None or claim.source.compliance_status != ComplianceStatus.RESTRICTED),
            "legalEntityId": link.legal_entity_id, "linkType": link.link_type, "lei": link.legal_entity.lei,
            "legalName": link.legal_entity.legal_name, "jurisdiction": link.legal_entity.jurisdiction,
            "registrationNumber": link.legal_entity.registration_number, "registryName": link.legal_entity.registry_name,
            "legalForm": link.legal_entity.legal_form, "entityStatus": link.legal_entity.entity_status,
            "registeredAddress": link.legal_entity.registered_address, "verificationStatus": link.verification_status,
            "parents": parents.get(link.legal_entity_id, []), "datasets": list(datasets.get(link.legal_entity_id, {}).values()),
        } for link in links]}

    @staticmethod
    def page(company_id: int, legal_entity_id: int, dataset: str, number: int) -> dict | None:
        """One stored page, only for an entity linked to this company (or a parent of one)."""
        LegalEntityRead._company(company_id)
        linked = CompanyLegalEntity.objects.filter(company_id=company_id).values_list("legal_entity_id", flat=True)
        allowed = legal_entity_id in set(linked) or LegalEntityRelationship.objects.filter(child_id__in=linked, parent_id=legal_entity_id).exists()
        if not allowed:
            return None
        pages = LegalEntityRegistryPage.objects.filter(legal_entity_id=legal_entity_id, dataset=dataset)
        row = pages.filter(page_number=number).first()
        if row is None:
            return None
        return {"legalEntityId": legal_entity_id, "dataset": dataset, "page": number, "pages": pages.count(), "totalRows": row.total_rows,
                "sourceUrl": row.source_url, "fetchedAt": row.updated_at, "payload": row.payload}
