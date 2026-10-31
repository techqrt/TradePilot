from tradepilot_apps.common.mapper import ColumnMapper


class GapUtils(ColumnMapper):
    mapped_columns_name = {
        "gap_id": "gapId",
        "company_id": "companyId",
        "field_definition_id": "fieldDefinitionId",
        "field_definition__field_key": "fieldKey",
        "field_definition__label": "fieldLabel",
        "description": "description",
        "reason": "reason",
        "recommended_research": "recommendedResearch",
        "status": "status",
        "run_id": "runId",
        "resolved_by_claim_id": "resolvedByClaimId",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
