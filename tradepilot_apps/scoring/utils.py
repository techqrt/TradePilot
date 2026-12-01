from tradepilot_apps.common.mapper import ColumnMapper


class ConfigUtils(ColumnMapper):
    mapped_columns_name = {
        "config_id": "configId",
        "version": "version",
        "status": "status",
        "weights": "weights",
        "formula_description": "formulaDescription",
        "priority_thresholds": "priorityThresholds",
        "minimum_data_rules": "minimumDataRules",
        "approved_by_id": "approvedById",
        "approved_by__name": "approvedByName",
        "approved_at": "approvedAt",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class ScoreUtils(ColumnMapper):
    mapped_columns_name = {
        "score_id": "scoreId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "config_id": "configId",
        "config__version": "configVersion",
        "research_run_id": "researchRunId",
        "overall_score": "overallScore",
        "priority_tier": "priorityTier",
        "explanation": "explanation",
        "scored_by_type": "scoredByType",
        "computed_at": "computedAt",
        "created_at": "createdAt",
    }
