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
        "decided_by_id": "decidedById",
        "decided_by__name": "decidedByName",
        "decided_at": "decidedAt",
        "decision_note": "decisionNote",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class CriteriaUtils(ColumnMapper):
    """`is_active` is not mapped: only active sets are ever shown."""

    mapped_columns_name = {
        "criteria_id": "criteriaId", "name": "name", "questions": "questions", "depth": "depth",
        "evidence_threshold": "evidenceThreshold", "recency": "recency", "sources": "sources", "created_by_id": "createdById",
        "created_by__name": "createdByName", "created_at": "createdAt", "updated_at": "updatedAt",
    }


class RunUtils(ColumnMapper):
    mapped_columns_name = {
        "run_id": "runId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "status": "status",
        "stop_reason": "stopReason",
        "lane": "lane",
        "identity_confidence_at_start": "identityConfidenceAtStart",
        "identity_confidence_at_end": "identityConfidenceAtEnd",
        "identity_override_reason": "identityOverrideReason",
        "max_source_queries": "maxSourceQueries",
        "queries_used": "queriesUsed",
        "max_grounded_queries": "maxGroundedQueries",
        "grounded_queries_used": "groundedQueriesUsed",
        "criteria_id": "criteriaId",
        "criteria__name": "criteriaName",
        "criteria_questions": "criteriaQuestions",
        "criteria_depth": "criteriaDepth",
        "criteria_evidence_threshold": "criteriaEvidenceThreshold",
        "criteria_recency_days": "criteriaRecencyDays",
        "criteria_sources": "criteriaSources",
        "requested_by_id": "requestedById",
        "requested_by__name": "requestedByName",
        "started_at": "startedAt",
        "finished_at": "finishedAt",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class StepUtils(ColumnMapper):
    mapped_columns_name = {
        "step_id": "stepId",
        "agent_type": "agentType",
        "position": "position",
        "status": "status",
        "attempts": "attempts",
        "queries_used": "queriesUsed",
        "added_evidence": "addedEvidence",
        "failure_code": "failureCode",
        "started_at": "startedAt",
        "finished_at": "finishedAt",
    }


class SourceUtils(ColumnMapper):
    mapped_columns_name = {
        "source_key": "sourceKey", "name": "name", "description": "description", "state": "state", "provider_code": "providerCode",
        "is_enabled": "isEnabled", "access_verified": "accessVerified", "access_verified_at": "accessVerifiedAt",
        "rate_limit_per_minute": "rateLimitPerMinute", "terms_url": "termsUrl", "license_notes": "licenseNotes",
        "calls_last_30_days": "callsLast30Days", "last_call_at": "lastCallAt",
    }
