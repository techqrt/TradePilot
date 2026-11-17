# Entity relationship diagram

Design lock (slice S1). Status: **34 tables built (S2 to S7, plus `research_step` in R2)**; S8 checked this file against the models (every table drawn, every drawn column exists). Column lists, constraints and indexes are in [tables.md](tables.md). Decisions that change the original design are in [data-dictionary.md](data-dictionary.md) under "Design locks".

Conventions: primary keys are `<entity>_id` (BigAutoField). Every foreign key is `PROTECT` except `company_alias.company` and `opportunity_score_component.score` (`CASCADE`, pure child rows) and `activity_log.user` / `archive_log.user` (`SET_NULL`, the audit row outlives the user). Only key columns and status columns are drawn; the full columns are in tables.md. **Every table also has `created_at` and `updated_at`** (lock L16), not drawn.

Evidence-backed tables (abstract `EvidenceBackedModel`: `verification_status`, `confidence`, `last_verified_at`, M2M `evidence_claims`) are marked `EB`.

```mermaid
erDiagram
    USERS {
        bigint user_id PK
        string email UK
        string role "ADMIN MANAGER SALES"
        bool is_active
    }

    REFRESH_TOKEN {
        bigint refresh_token_id PK
        bigint user_id FK
        string jti UK "token id only, never the token"
        datetime expires_at
        datetime revoked_at
    }

    COMPANY {
        bigint company_id PK
        string display_name
        string entity_kind "UNRESOLVED by default"
        string primary_domain
        string country_code
        smallint identity_confidence "system written"
        bigint owner_id FK
        bigint merged_into_id FK
        bool is_active
    }
    COMPANY_ALIAS {
        bigint alias_id PK
        bigint company_id FK
        string alias_type
        string normalized_value
    }
    LEGAL_ENTITY {
        bigint legal_entity_id PK
        string lei UK
        string legal_name
        string entity_status
    }
    COMPANY_LEGAL_ENTITY {
        bigint company_legal_entity_id PK
        bigint company_id FK
        bigint legal_entity_id FK
        string link_type "PRIMARY CANDIDATE REJECTED"
    }
    LEGAL_ENTITY_RELATIONSHIP {
        bigint legal_entity_relationship_id PK
        bigint child_id FK
        bigint parent_id FK
        string relationship_type
    }
    COMPANY_RELATIONSHIP {
        bigint company_relationship_id PK
        bigint company_id FK
        bigint related_company_id FK
        string related_name
        string relationship_type
        string channel_scope
    }
    CONTACT {
        bigint contact_id PK
        bigint company_id FK
        string full_name
        string email
        bool do_not_contact
        bool is_active
    }

    FIELD_DEFINITION {
        bigint field_definition_id PK
        string field_key
        int version
        string module
        string owner_type "RESEARCH SALES DERIVED SYSTEM"
        string dictionary_status "DRAFT APPROVED DEPRECATED"
        bigint approved_by_id FK
    }

    SOURCE {
        bigint source_id PK
        string source_type
        string url
        string compliance_status
        datetime retrieved_at
    }
    EVIDENCE_CLAIM {
        bigint claim_id PK
        bigint company_id FK
        bigint field_definition_id FK
        bigint source_id FK
        bigint intake_id FK
        bigint research_run_id FK
        bigint research_question_id FK
        bigint conflict_set_id FK
        bigint superseded_by_id FK
        bigint entered_by_id FK "who typed it in"
        json value
        string verification_status
        string evidence_scope
        bool is_ai_generated
    }
    CONFLICT_SET {
        bigint conflict_id PK
        bigint company_id FK
        bigint field_definition_id FK
        bigint selected_claim_id FK "human only"
        string status "OPEN RESOLVED ACCEPTED_AS_UNRESOLVED"
    }
    PROFILE_FIELD {
        bigint profile_field_id PK
        bigint company_id FK
        bigint field_definition_id FK
        bigint conflict_set_id FK
        json value
        string verification_status
    }

    IMPORT_BATCH {
        bigint batch_id PK
        string status
        bigint created_by_id FK
    }
    INTAKE_RECORD {
        bigint intake_id PK
        bigint company_id FK
        bigint batch_id FK
        string input_type
        string extraction_status
        bigint submitted_by_id FK
    }

    RESEARCH_RUN {
        bigint run_id PK
        bigint company_id FK
        string status
        int max_source_queries
        int queries_used
        string lane "INTERACTIVE BULK"
        int max_grounded_queries
        int grounded_queries_used
    }
    RESEARCH_STEP {
        bigint step_id PK
        bigint run_id FK
        string agent_type
        int position
        string status "PENDING READY RUNNING DONE FAILED SKIPPED"
        int attempts
        datetime locked_until
    }
    RESEARCH_QUESTION {
        bigint question_id PK
        bigint run_id FK
        bigint parent_id FK
        string agent_type
        string status
    }
    SOURCE_QUERY {
        bigint source_query_id PK
        bigint question_id FK
        string source_type
        string outcome
    }
    RESEARCH_GAP {
        bigint gap_id PK
        bigint company_id FK
        bigint field_definition_id FK
        bigint run_id FK
        bigint resolved_by_claim_id FK
        string reason
        string status
    }
    PROVIDER_CONFIG {
        bigint provider_config_id PK
        string provider_code UK
        bool is_enabled
        bool access_verified
    }
    PROVIDER_CALL_LOG {
        bigint call_id PK
        string provider_code
        bigint research_question_id FK
        string outcome
    }

    BUSINESS_EVENT {
        bigint event_id PK
        bigint company_id FK
        string event_type
        date event_date
        bool is_buying_trigger
    }

    TANSHU_CAPABILITY {
        bigint capability_id PK
        string category
        string product_name
        bool is_active
    }

    SCORING_CONFIG {
        bigint config_id PK
        int version UK
        string status "DRAFT ACTIVE RETIRED"
        json weights
    }
    OPPORTUNITY_SCORE {
        bigint score_id PK
        bigint company_id FK
        bigint config_id FK
        bigint research_run_id FK
        smallint overall_score
        string scored_by_type
    }
    OPPORTUNITY_SCORE_COMPONENT {
        bigint opportunity_score_component_id PK
        bigint score_id FK
        string dimension
        smallint value
    }
    PRODUCT_OPPORTUNITY {
        bigint product_opportunity_id PK
        bigint company_id FK
        bigint capability_id FK
        bigint research_run_id FK
        string opportunity_kind
        smallint rank
    }

    NOTE {
        bigint note_id PK
        bigint company_id FK
        bigint contact_id FK
        bigint action_id FK
        bigint about_claim_id FK
        bigint parent_note_id FK
        string note_type
        string verification_status "default USER_PROVIDED"
    }
    ACTION {
        bigint action_id PK
        bigint company_id FK
        bigint contact_id FK
        bigint assigned_to_id FK
        bigint source_suggestion_id FK
        string action_type
        string status
        datetime due_at
    }
    ACTION_SUGGESTION {
        bigint suggestion_id PK
        bigint company_id FK
        bigint contact_id FK
        bigint research_run_id FK
        string suggestion_type
        string state "SUGGESTED ACCEPTED DISMISSED"
        string dedupe_key
    }

    ACTIVITY_LOG {
        bigint log_id PK
        bigint user_id FK
        string action
        string model
    }
    ARCHIVE_LOG {
        bigint log_id PK
        bigint user_id FK
    }

    %% ---------- users ----------
    USERS ||--o{ REFRESH_TOKEN : "issued"
    USERS |o--o{ EVIDENCE_CLAIM : "entered_by"
    USERS |o--o{ FIELD_DEFINITION : "approved_by"
    USERS |o--o{ COMPANY : "owner"
    USERS ||--o{ CONTACT : "created_by"
    USERS |o--o{ ACTIVITY_LOG : "acted"
    USERS |o--o{ ARCHIVE_LOG : "acted"
    USERS ||--o{ INTAKE_RECORD : "submitted_by"
    USERS ||--o{ IMPORT_BATCH : "created_by"
    USERS |o--o{ ACTION : "assigned_to"
    USERS ||--o{ NOTE : "created_by"
    USERS |o--o{ CONFLICT_SET : "resolved_by"
    USERS |o--o{ PROFILE_FIELD : "updated_by"
    USERS ||--o{ RESEARCH_RUN : "requested_by"
    USERS |o--o{ SCORING_CONFIG : "approved_by"
    USERS |o--o{ OPPORTUNITY_SCORE : "scored_by"
    USERS ||--o{ TANSHU_CAPABILITY : "created_by"
    USERS |o--o{ ACTION_SUGGESTION : "decided_by"
    USERS ||--o{ COMPANY : "created_by"
    USERS ||--o{ ACTION : "created_by"

    %% ---------- companies ----------
    COMPANY |o--o{ COMPANY : "merged_into"
    COMPANY ||--o{ COMPANY_ALIAS : "has"
    COMPANY ||--o{ COMPANY_LEGAL_ENTITY : "linked"
    LEGAL_ENTITY ||--o{ COMPANY_LEGAL_ENTITY : "linked"
    LEGAL_ENTITY ||--o{ LEGAL_ENTITY_RELATIONSHIP : "child"
    LEGAL_ENTITY ||--o{ LEGAL_ENTITY_RELATIONSHIP : "parent"
    COMPANY ||--o{ COMPANY_RELATIONSHIP : "company"
    COMPANY |o--o{ COMPANY_RELATIONSHIP : "related_company"
    COMPANY ||--o{ CONTACT : "has"

    %% ---------- dictionary and evidence ----------
    FIELD_DEFINITION ||--o{ EVIDENCE_CLAIM : "describes"
    FIELD_DEFINITION ||--o{ PROFILE_FIELD : "describes"
    FIELD_DEFINITION ||--o{ CONFLICT_SET : "about"
    FIELD_DEFINITION |o--o{ RESEARCH_GAP : "about"
    FIELD_DEFINITION }o--o{ RESEARCH_QUESTION : "target_fields"
    COMPANY ||--o{ EVIDENCE_CLAIM : "about"
    COMPANY ||--o{ CONFLICT_SET : "about"
    COMPANY ||--o{ PROFILE_FIELD : "profile"
    SOURCE |o--o{ EVIDENCE_CLAIM : "backs"
    INTAKE_RECORD |o--o{ EVIDENCE_CLAIM : "user input"
    RESEARCH_RUN |o--o{ EVIDENCE_CLAIM : "found in"
    RESEARCH_QUESTION |o--o{ EVIDENCE_CLAIM : "answers"
    CONFLICT_SET |o--o{ EVIDENCE_CLAIM : "members"
    CONFLICT_SET |o--o| EVIDENCE_CLAIM : "selected_claim"
    EVIDENCE_CLAIM |o--o| EVIDENCE_CLAIM : "superseded_by"
    CONFLICT_SET |o--o{ PROFILE_FIELD : "open conflict"
    PROFILE_FIELD }o--o{ EVIDENCE_CLAIM : "selected_claims"

    %% ---------- intake and research ----------
    IMPORT_BATCH |o--o{ INTAKE_RECORD : "rows"
    COMPANY |o--o{ INTAKE_RECORD : "resolved to"
    COMPANY ||--o{ RESEARCH_RUN : "researched by"
    RESEARCH_RUN ||--o{ RESEARCH_QUESTION : "plans"
    RESEARCH_RUN ||--o{ RESEARCH_STEP : "is worked in"
    RESEARCH_QUESTION |o--o{ RESEARCH_QUESTION : "parent"
    RESEARCH_QUESTION ||--o{ SOURCE_QUERY : "queries"
    COMPANY ||--o{ RESEARCH_GAP : "gaps"
    RESEARCH_RUN |o--o{ RESEARCH_GAP : "raised in"
    EVIDENCE_CLAIM |o--o{ RESEARCH_GAP : "resolved_by_claim"
    RESEARCH_QUESTION |o--o{ PROVIDER_CALL_LOG : "calls"

    %% ---------- events, tanshu, scoring ----------
    COMPANY ||--o{ BUSINESS_EVENT : "has"
    COMPANY ||--o{ OPPORTUNITY_SCORE : "scored"
    SCORING_CONFIG ||--o{ OPPORTUNITY_SCORE : "config"
    RESEARCH_RUN |o--o{ OPPORTUNITY_SCORE : "from"
    OPPORTUNITY_SCORE ||--o{ OPPORTUNITY_SCORE_COMPONENT : "components"
    COMPANY ||--o{ PRODUCT_OPPORTUNITY : "recommended"
    TANSHU_CAPABILITY |o--o{ PRODUCT_OPPORTUNITY : "matches"
    RESEARCH_RUN |o--o{ PRODUCT_OPPORTUNITY : "from"

    %% ---------- notes and actions ----------
    COMPANY ||--o{ NOTE : "has"
    CONTACT |o--o{ NOTE : "about"
    ACTION |o--o{ NOTE : "linked"
    EVIDENCE_CLAIM |o--o{ NOTE : "about_claim"
    NOTE |o--o{ NOTE : "parent_note"
    COMPANY ||--o{ ACTION : "has"
    CONTACT |o--o{ ACTION : "with"
    ACTION_SUGGESTION |o--o| ACTION : "source_suggestion"
    COMPANY ||--o{ ACTION_SUGGESTION : "has"
    CONTACT |o--o{ ACTION_SUGGESTION : "for"
    RESEARCH_RUN |o--o{ ACTION_SUGGESTION : "from"

    %% ---------- evidence links from evidence-backed (EB) tables, M2M evidence_claims ----------
    EVIDENCE_CLAIM }o--o{ COMPANY_ALIAS : "supports EB"
    EVIDENCE_CLAIM }o--o{ LEGAL_ENTITY : "supports EB"
    EVIDENCE_CLAIM }o--o{ COMPANY_LEGAL_ENTITY : "supports EB"
    EVIDENCE_CLAIM }o--o{ LEGAL_ENTITY_RELATIONSHIP : "supports EB"
    EVIDENCE_CLAIM }o--o{ COMPANY_RELATIONSHIP : "supports EB"
    EVIDENCE_CLAIM }o--o{ CONTACT : "supports EB"
    EVIDENCE_CLAIM }o--o{ BUSINESS_EVENT : "supports EB"
    EVIDENCE_CLAIM }o--o{ PRODUCT_OPPORTUNITY : "supports EB"
    EVIDENCE_CLAIM }o--o{ NOTE : "supports EB"
    EVIDENCE_CLAIM }o--o{ ACTION_SUGGESTION : "supports EB"
    EVIDENCE_CLAIM }o--o{ OPPORTUNITY_SCORE_COMPONENT : "supports"
```

## Reading notes

- **Company is the master record.** There is no prospect table. Brands, legal entities, aliases, parents and duplicates (`merged_into`) hang off `COMPANY`.
- **Profile fields are rows, not columns.** `FIELD_DEFINITION` is the dictionary, `EVIDENCE_CLAIM` holds every observation, `PROFILE_FIELD` is the rebuildable current view.
- **Circular references** exist by design and are all nullable: `EVIDENCE_CLAIM.conflict_set` and `CONFLICT_SET.selected_claim`; `PROFILE_FIELD.conflict_set`. Django resolves them with string references inside the `evidence` app.
- **Internal records stay internal.** `NOTE`, `ACTION` and `ACTION_SUGGESTION` point at claims; nothing in `notes_actions` ever creates or edits a claim.
- `ARCHIVE_LOG` has the same columns as `ACTIVITY_LOG` and no relations between the two; rows move from one to the other by an archival job (a later phase).
- `PROVIDER_CALL_LOG.provider_code` is a plain coded column, not a foreign key, so call history survives provider config changes.
