from tradepilot_apps.common.mapper import ColumnMapper


class CompanyUtils(ColumnMapper):
    """`is_active` is deliberately not mapped: the API only ever shows active companies, so a client can
    neither read it nor filter on it to reach deactivated ones."""

    mapped_columns_name = {
        "company_id": "companyId",
        "display_name": "displayName",
        "entity_kind": "entityKind",
        "primary_domain": "primaryDomain",
        "country_code": "countryCode",
        "identity_confidence": "identityConfidence",
        "identity_resolved_at": "identityResolvedAt",
        "owner_id": "ownerId",
        "owner__name": "ownerName",
        "external_ref": "externalRef",
        "merged_into_id": "mergedIntoId",
        "created_by_id": "createdById",
        "created_by__name": "createdByName",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class ContactUtils(ColumnMapper):
    mapped_columns_name = {
        "contact_id": "contactId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "full_name": "fullName",
        "job_title": "jobTitle",
        "seniority": "seniority",
        "department": "department",
        "buying_role": "buyingRole",
        "influence_level": "influenceLevel",
        "email": "email",
        "phone": "phone",
        "linkedin_url": "linkedinUrl",
        "preferred_channel": "preferredChannel",
        "data_origin": "dataOrigin",
        "external_ref": "externalRef",
        "do_not_contact": "doNotContact",
        "verification_status": "verificationStatus",
        "confidence": "confidence",
        "last_verified_at": "lastVerifiedAt",
        "created_by_id": "createdById",
        "created_by__name": "createdByName",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class PipelineUtils(ColumnMapper):
    mapped_columns_name = {
        "company_id": "companyId", "display_name": "displayName", "primary_domain": "primaryDomain", "country_code": "countryCode",
        "owner_id": "ownerId", "owner__name": "ownerName", "contact_count": "contactCount", "stage": "stage",
        "stage_recognised": "stageRecognised", "opportunity_value": "opportunityValue", "probability": "probability",
        "weighted_value": "weightedValue", "currency": "currency", "expected_order_date": "expectedOrderDate", "po_status": "poStatus",
        "customer_status": "customerStatus", "primary_product_category": "primaryProductCategory",
        "primary_product_category_status": "primaryProductCategoryStatus", "business_model": "businessModel",
        "business_model_status": "businessModelStatus", "latest_score": "latestScore", "priority_tier": "priorityTier",
        "latest_score_type": "latestScoreType", "system_score": "systemScore",
        "scored_at": "scoredAt", "score_config_version": "scoreConfigVersion",
    }
