from tradepilot_apps.common.mapper import ColumnMapper


class ClaimUtils(ColumnMapper):
    """The evidence object: field, value, source, source type, source date, evidence, confidence, last verified,
    status (handover section 7) plus the retrieved date (one-page workflow). The raw intake row is never exposed,
    only its id."""

    mapped_columns_name = {
        "claim_id": "claimId",
        "company_id": "companyId",
        "field_definition_id": "fieldDefinitionId",
        "field_definition__field_key": "fieldKey",
        "field_definition__label": "fieldLabel",
        "value": "value",
        "source_type": "sourceType",
        "source_id": "sourceId",
        "source__title": "sourceTitle",
        "source__url": "sourceUrl",
        "source__publisher": "sourcePublisher",
        "source__provider": "sourceProvider",
        "source__source_date": "sourceDate",
        "source__retrieved_at": "retrievedAt",
        "source__compliance_status": "complianceStatus",
        "supporting_evidence": "supportingEvidence",
        "evidence_scope": "evidenceScope",
        "confidence": "confidence",
        "last_verified_at": "lastVerifiedAt",
        "verification_status": "verificationStatus",
        "conflict_set_id": "conflictSetId",
        "superseded_by_id": "supersededById",
        "is_ai_generated": "isAiGenerated",
        "extracted_by": "extractedBy",
        "entered_by_id": "enteredById",
        "research_run_id": "researchRunId",
        "intake_id": "intakeId",
        "created_at": "createdAt",
    }


class ConflictUtils(ColumnMapper):
    mapped_columns_name = {
        "conflict_id": "conflictId",
        "company_id": "companyId",
        "field_definition_id": "fieldDefinitionId",
        "field_definition__field_key": "fieldKey",
        "field_definition__label": "fieldLabel",
        "status": "status",
        "selected_claim_id": "selectedClaimId",
        "resolution_note": "resolutionNote",
        "resolved_by_id": "resolvedById",
        "resolved_at": "resolvedAt",
        "claim_count": "claimCount",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
