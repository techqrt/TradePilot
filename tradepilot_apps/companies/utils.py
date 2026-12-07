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


class CompanyListUtils(CompanyUtils):
    """The company list also carries two worked-out columns. They are not database columns, so they are left out of the query
    (`query_columns`) and added to each row afterwards. The model refuses them as a sort or filter column."""

    mapped_columns_name = {**CompanyUtils.mapped_columns_name, "contact_count": "contactCount", "current_score": "currentScore"}
    COMPUTED = ("contact_count", "current_score")

    @property
    def query_columns(self) -> list[str]:
        columns = [column for column in self.db_columns if column not in self.COMPUTED]
        return columns if "company_id" in columns else [*columns, "company_id"]


class ContactUtils(ColumnMapper):
    mapped_columns_name = {
        "contact_id": "contactId",
        "company_id": "companyId",
        "company__display_name": "companyName",
        "company__country_code": "companyCountryCode",
        "company__owner__name": "companyOwnerName",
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


class ResolutionUtils(ColumnMapper):
    mapped_columns_name = {
        "company_id": "companyId", "display_name": "displayName", "primary_domain": "primaryDomain", "country_code": "countryCode",
        "owner_id": "ownerId", "owner__name": "ownerName", "identity_confidence": "identityConfidence", "state": "state",
        "candidate_count": "candidateCount", "confirmed_legal_entity_id": "confirmedLegalEntityId",
        "confirmed_legal_name": "confirmedLegalName", "confirmed_lei": "confirmedLei", "import_file_name": "importFileName",
        "import_row_number": "importRowNumber", "created_at": "createdAt",
    }


class AliasUtils(ColumnMapper):
    mapped_columns_name = {
        "alias_id": "aliasId", "alias_type": "aliasType", "value": "value", "verification_status": "verificationStatus",
        "confidence": "confidence", "evidence_claim_count": "evidenceClaimCount", "created_at": "createdAt",
    }


class RelationshipUtils(ColumnMapper):
    """`direction` is worked out per row, not a column, so it cannot be sorted or filtered on."""

    mapped_columns_name = {
        "company_relationship_id": "relationshipId", "direction": "direction", "relationship_type": "relationshipType",
        "company_id": "companyId", "company__display_name": "companyName", "related_company_id": "relatedCompanyId",
        "related_company__display_name": "relatedCompanyName", "related_name": "relatedName", "channel_scope": "channelScope",
        "geography": "geography", "verification_status": "verificationStatus", "confidence": "confidence",
        "evidence_claim_count": "evidenceClaimCount", "created_at": "createdAt",
    }


class MergeUtils(ColumnMapper):
    mapped_columns_name = {
        "survivor_id": "survivorId", "survivor_name": "survivorName", "duplicate_id": "duplicateId", "duplicate_name": "duplicateName",
        "contacts_moving": "contactsMoving", "contacts_staying_behind": "contactsStayingBehind",
        "do_not_contact_carried": "doNotContactCarried", "notes_moving": "notesMoving", "notes_staying_behind": "notesStayingBehind",
        "follow_ups_moving": "followUpsMoving", "name_becomes_alias": "nameBecomesAlias", "blockers": "blockers",
    }
