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


class QueueUtils(ColumnMapper):
    mapped_columns_name = {
        "company_id": "companyId", "display_name": "displayName", "primary_domain": "primaryDomain", "country_code": "countryCode",
        "owner_id": "ownerId", "owner__name": "ownerName", "product_category": "productCategory",
        "product_category_status": "productCategoryStatus", "state": "state", "current_score_id": "currentScoreId",
        "current_score": "currentScore", "current_score_type": "currentScoreType", "priority_tier": "priorityTier",
        "scored_at": "scoredAt", "score_config_version": "scoreConfigVersion", "scored_by_name": "scoredByName",
        "system_score_id": "systemScoreId", "system_score": "systemScore", "system_scored_at": "systemScoredAt",
        "recommended_product": "recommendedProduct", "recommended_next_action": "recommendedNextAction", "pitch_angle": "pitchAngle",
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
        "scored_by__name": "scoredByName",
        "recommended_product": "recommendedProduct",
        "recommended_next_action": "recommendedNextAction",
        "pitch_angle": "pitchAngle",
        "computed_at": "computedAt",
        "created_at": "createdAt",
    }


class FitConfigUtils(ColumnMapper):
    mapped_columns_name = {
        "fit_config_id": "fitConfigId",
        "version": "version",
        "status": "status",
        "weights": "weights",
        "wanted_bands": "wantedBands",
        "wanted_price_positions": "wantedPricePositions",
        "minimum_known_criteria": "minimumKnownCriteria",
        "description": "description",
        "approved_by_id": "approvedById",
        "approved_by__name": "approvedByName",
        "approved_at": "approvedAt",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class FitScoreUtils(ColumnMapper):
    mapped_columns_name = {
        "fit_score_id": "fitScoreId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "fit_config_id": "fitConfigId",
        "fit_config__version": "fitConfigVersion",
        "overall_score": "overallScore",
        "explanation": "explanation",
        "scored_by_id": "scoredById",
        "scored_by__name": "scoredByName",
        "computed_at": "computedAt",
        "created_at": "createdAt",
    }
