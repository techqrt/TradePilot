# Table specification

Design lock (slice S1). Status: **proposed, not built**. This is Section 8.3 of the master prompt made concrete: every column, constraint, index and `on_delete`. Items marked **(lock Ln)** change or complete the original design; they are explained in [data-dictionary.md](data-dictionary.md) under "Design locks" and need owner confirmation before the slice that builds them.

## Conventions

- Primary key `<entity>_id`, `BigAutoField`. `db_table` is the singular snake_case model name; the exceptions are `users` (`user` is reserved in PostgreSQL) and the names fixed by the prompt (`note`, `action`, `action_suggestion`, `activity_log`, `archive_log`).
- `text` means `CharField(max_length=255)`. `enum` means `CharField(max_length=30)` with `TextChoices`. `long` means `TextField`. `json` means `JSONField`. All datetimes are timezone-aware.
- Nullable means unknown. Blank strings are normalised to NULL for optional columns that carry a uniqueness rule.
- **Every table has `created_at` and `updated_at`** (lock L16): all models inherit `TimestampedModel` (`created_at` set once on insert, `updated_at` refreshed on every save), so the "T" tag is not repeated below. They are in addition to the columns listed per table, and a business date such as `computed_at`, `retrieved_at` or `due_at` is a different column. Because `updated_at` is set in `save()`, code must never use `QuerySet.update()` or `bulk_update()` on these tables without also setting `updated_at`; the static `update` methods use `save(update_fields=[..., "updated_at"])`. Append-only and immutable tables still carry both columns: for them `updated_at` stays equal to `created_at`, except `evidence_claim`, where it moves when `superseded_by` or `conflict_set` is set.
- Other base classes: **S** = `SoftDeleteModel` (adds `is_active`; `remove` clears it, rows are never deleted), **EB** = `EvidenceBackedModel` (adds `verification_status` default `UNVERIFIED`, `confidence` smallint 0..100 null, `last_verified_at` null, M2M `evidence_claims`, and the check `<table>_confidence_range`).
- Constraint names are `<table>_<rule>`. "Service" means a rule a CHECK cannot express (it spans tables or rows); it is enforced in the named service or model method and has a test. These are listed once more in [data-dictionary.md](data-dictionary.md) so none is forgotten.
- `on_delete` is `PROTECT` everywhere except where stated.
- **Portability rules (SQLite now, PostgreSQL on the server)** are in the last section of this file. The schema below uses only constructs verified on SQLite and standard on PostgreSQL.
- Per-model enums (the values shown in the column notes) live in the app that owns the model. Shared ones live in `common/models/enums.py`; this design adds three to build later: `ProviderCode` (`LLM_WEB_SEARCH`, `APOLLO`, `GLEIF`, `WEBSITE_FETCH`, `OTHER`), `QueryOutcome` (`PENDING`, `FOUND`, `NO_MATCH`, `AMBIGUOUS`, `UNAVAILABLE`, `RATE_LIMITED`, `RESTRICTED`, `ERROR`), `Priority` (`LOW`, `MEDIUM`, `HIGH`).

---

## accounts

### `users` , User (S2)
Custom email-login user (`AbstractBaseUser`, no `PermissionsMixin`; **lock L13**).

| Column | Type | Notes |
|---|---|---|
| user_id | pk | |
| email | text | stored lowercase |
| name | text | |
| password | text | Argon2 hash (from `AbstractBaseUser`) |
| role | enum | `ADMIN`, `MANAGER`, `SALES` |
| is_active | bool | default true |
| last_login | datetime null | |

Constraints: unique `email` and unique `users_email_lower_unique` on `Lower(email)` (built in S2). The plain unique satisfies Django's requirement that the login field is unique; the `Lower` one stops a case-variant duplicate even from a write that skips `save()` (`bulk_create`). `save()` trims and lowercases the email. Ordering: `email`. `is_staff` is a property (active and `role == ADMIN`); `has_perm` and `has_module_perms` follow it. No raw token is stored anywhere.

### `refresh_token` , IssuedRefreshToken (S2, added; lock L18)
Bookkeeping for refresh tokens so they can be rotated and revoked without storing them.

| Column | Type | Notes |
|---|---|---|
| refresh_token_id | pk | |
| user | FK users | `PROTECT` |
| jti | char(64) | the token's random id (unique); **the token itself is never stored** |
| expires_at | datetime | |
| revoked_at | datetime null | set once, on use or logout |

Indexes: unique `jti`; `(user, revoked_at)`; `expires_at`. Revoking is a conditional update (`WHERE jti = ? AND revoked_at IS NULL`) whose row count says whether this caller won, so two requests racing to use one refresh token cannot both succeed. Expired rows are not purged yet (a later maintenance task).

---

## companies

**Built in S3** (models, migration `companies/0001_initial`, admin, static data-access methods, constraint tests; no controllers yet). Differences from the first draft of this file, all decided with the owner or found while building:
- `evidence_claims` is **not** on these tables yet (lock L21); S4 adds it with `AddField` migrations. Until then the generic guard (lock L23) refuses `VERIFIED` on every evidence-backed table.
- Shared normalizers live in `common/normalizers.py`: domain (lowercase, no scheme, credentials, port, path, query or leading `www.`), name (accents removed, lowercase, punctuation collapsed, legal suffixes kept), email, handle, country code.
- Data-access methods (`create`, `update`, `remove`, `get`, `get_all`) exist for `Company` and `Contact`. `update` takes a dict of only the provided columns, so a key set to `None` clears a nullable column; unknown or protected columns are rejected. `get_all` accepts only column names (`values`, `ordering`, `filter_key` are whitelisted) and lists active rows only; a blank search is no search.
- `Company.record_identity` is the only writer of `identity_confidence`; `merged_into` has no writer yet (merging is entity resolution, a later phase).
- **Added in S9 (API):** a contact must belong to an *active* company: `Contact.create` refuses a missing or deactivated company, and `get`, `get_all`, `update` and `remove` no longer see contacts of a deactivated company (the rows are kept). `Contact.email_in_use` finds a duplicate address before the database does. `Company.get_all` and `Contact.get_all` accept `named_filters` (several equality filters at once) and sort `display_name` / `full_name` without regard to letter case (the default text order differs between SQLite and PostgreSQL).

### `company` , Company (S)
| Column | Type | Notes |
|---|---|---|
| company_id | pk | |
| display_name | text | |
| normalized_name | text | **lock L7** (proposed addition): lowercase, punctuation-stripped, system-set; powers name search and duplicate hints |
| entity_kind | enum | `COMPANY`, `BRAND`, `BOTH`, `UNRESOLVED`; default `UNRESOLVED` |
| primary_domain | text null | normalised: lowercase, no scheme, no path; not unique |
| country_code | char(2) null | ISO 3166-1 alpha-2, uppercase |
| identity_confidence | smallint null | 0..100; written only by the system |
| identity_resolved_at | datetime null | |
| owner | FK users null | the "Sales Owner" |
| external_ref | text null | import row id |
| merged_into | FK self null | set only when a human confirms a duplicate |
| created_by | FK users | |

Checks: `company_identity_confidence_range`; `company_country_code_format` (`char_length = 2` when set); `company_not_merged_into_self`; `company_resolved_needs_confidence` (`identity_resolved_at IS NULL OR identity_confidence IS NOT NULL`).
Indexes: `primary_domain`; `normalized_name`; `owner`; `(is_active, display_name)`.
Service: only a human-confirmed merge sets `merged_into`; nothing hard-deletes a company.

### `company_alias` , CompanyAlias (EB)
Columns: `alias_id`, `company` FK **CASCADE**, `alias_type` enum (`LEGAL_NAME`, `TRADING_NAME`, `BRAND`, `FORMER_NAME`, `DOMAIN`, `WEBSITE_URL`, `SOCIAL_HANDLE`), `value` text, `normalized_value` text.
Constraints: unique `(company, alias_type, normalized_value)`.
Indexes: `normalized_value`.

### `legal_entity` , LegalEntity (EB)
Columns: `legal_entity_id`, `lei` char(20) null, `legal_name` text, `jurisdiction` text, `registration_number` text null, `registry_name` text null, `legal_form` text null, `entity_status` enum (`ACTIVE`, `INACTIVE`, `UNKNOWN`), `registered_address` long null.
Constraints: unique `lei` (NULLs allowed, many); `legal_entity_lei_length` (`char_length(lei) = 20` when set).
Indexes: `(jurisdiction, registration_number)` (non-unique: registries reuse numbers across jurisdictions and we do not assume otherwise).

### `company_legal_entity` , CompanyLegalEntity (EB)
Columns: `company_legal_entity_id`, `company` FK, `legal_entity` FK, `link_type` enum (`PRIMARY`, `CANDIDATE`, `REJECTED`), `decided_by` FK users null, `decided_at` null, `decision_note` text (500, blank allowed).
Constraints: unique `(company, legal_entity)`; partial unique on `company` where `link_type = 'PRIMARY'`.
Service (`EntityDecisions`): a person confirms (PRIMARY, `USER_PROVIDED`; identity confidence raised to the threshold and marked resolved; a previous PRIMARY returns to CANDIDATE with its decision cleared) or rejects (REJECTED; rejecting the PRIMARY clears the identity). Only the company's creator, its sales owner, MANAGER, ADMIN.

### `legal_entity_relationship` , LegalEntityRelationship (EB)
Columns: `legal_entity_relationship_id`, `child` FK `legal_entity`, `parent` FK `legal_entity`, `relationship_type` enum (`DIRECT_PARENT`, `ULTIMATE_PARENT`).
Constraints: `legal_entity_relationship_child_not_parent`; unique `(child, parent, relationship_type)`.

### `company_relationship` , CompanyRelationship (EB)
Columns: `company_relationship_id`, `company` FK, `related_company` FK null, `related_name` text (blank allowed), `relationship_type` enum (`PARENT_OF`, `SUBSIDIARY_OF`, `BRAND_OF`, `DUPLICATE_OF`, `CUSTOMER_OF`, `SUPPLIER_OF`, `RETAIL_PARTNER`, `DISTRIBUTOR_OF`, `COMPETITOR_OF`, `PARTNER_OF`), `channel_scope` enum null (`ONLINE_LISTING`, `PHYSICAL_STORE`, `BOTH`, `UNKNOWN`), `geography` text null.
Checks: `company_relationship_has_counterparty` (`related_company IS NOT NULL OR related_name <> ''`); `company_relationship_not_self` (`related_company_id <> company_id`).
Indexes: `(company, relationship_type)`; `related_company`.
Service (`CompanyRelationship.clean` and the S3 services): with `channel_scope` `PHYSICAL_STORE` or `BOTH`, status `VERIFIED` requires a linked claim with `evidence_scope = PHYSICAL_STORE`. User-stated retailer relationships stay `USER_PROVIDED`.
Note: duplicate rows for the same pair are allowed (different geography or scope); no unique key is invented.

Merge (`CompanyMerge`, no new column): a manager or admin merges a duplicate into a survivor. Contacts, follow-ups and notes move; a contact whose email the survivor already has stays behind (its follow-ups and notes go to the survivor's contact; a `do_not_contact` flag is carried onto it); notes tied to evidence stay with their whole thread; the duplicate's name becomes a `TRADING_NAME` alias (`USER_PROVIDED`); the duplicate gets `is_active = false` and `merged_into`, and `restore` refuses it. Moves are bulk updates in one transaction; the activity log records the duplicate's change and that the survivor gained contacts, actions and notes.

### `contact` , Contact (EB, S)
Columns: `contact_id`, `company` FK, `full_name`, `job_title` text null, `seniority` enum null (`C_LEVEL`, `VP`, `DIRECTOR`, `MANAGER`, `OTHER`), `department` enum null (`EXECUTIVE`, `PROCUREMENT`, `SOURCING`, `PRODUCT`, `CATEGORY`, `QUALITY`, `OTHER`), `buying_role` enum null (`ECONOMIC_BUYER`, `PROCUREMENT_BUYER`, `CATEGORY_BUYER`, `TECHNICAL_INFLUENCER`, `FINAL_APPROVER`, `EXECUTIVE`, `OTHER`), `influence_level` enum null (`LOW`, `MEDIUM`, `HIGH`), `email` null, `phone` text null, `linkedin_url` null, `preferred_channel` enum null (`Channel`), `data_origin` enum (`USER_ENTERED`, `APOLLO`, `PUBLIC_WEB`), `external_ref` text null, `do_not_contact` bool default false, `created_by` FK users.
Constraints: partial unique `(company, Lower(email))` where `email IS NOT NULL AND is_active` (**lock L6**: a deactivated contact must not block re-adding the same address).
Indexes: `(company, is_active)`; `external_ref`.
Service: rows with `data_origin = USER_ENTERED` start as `USER_PROVIDED`; `APOLLO` and `PUBLIC_WEB` rows start as `UNVERIFIED`. `do_not_contact` is respected by every suggestion and action path.
Privacy: `email`, `phone` and `full_name` never appear in logs or in activity-log `details`.

---

## dictionary

### `field_definition` , FieldDefinition
Columns: `field_definition_id`, `field_key` text, `label` text, `module` enum (`FieldModule`), `ui_group` text null, `data_type` enum (`TEXT`, `LONG_TEXT`, `NUMBER`, `DECIMAL`, `BOOLEAN`, `DATE`, `DATETIME`, `ENUM`, `URL`, `EMAIL`, `PHONE`, `COUNTRY`, `CURRENCY`, `LIST`, `JSON`), `cardinality` enum (`ONE`, `MANY`), `enum_values` json null (list of strings), `owner_type` enum (`RESEARCH`, `SALES`, `DERIVED`, `SYSTEM`), `allow_user_entry` bool, `is_required_for_stop` bool default false, `required_confidence` smallint null, `min_source_categories` smallint default 1, `description` long, `dictionary_status` enum (`DRAFT`, `APPROVED`, `DEPRECATED`), `version` int default 1, `sort_order` int default 0, `approved_by` FK users null, `approved_at` datetime null (**lock L24**, built in S4).
Constraints (**lock L3**, built in S4): unique `(field_key, version)`; at most one `APPROVED` row and at most one `DRAFT` row per `field_key` (two partial uniques, so an approved field keeps serving while its next version is a draft); `required_confidence` 0..100 or null; `min_source_categories >= 1`; `version >= 1`; `field_definition_enum_has_values` (an `APPROVED` `ENUM` needs `enum_values`); `field_definition_approved_by_a_person` (`APPROVED` needs `approved_by` and `approved_at`); `field_definition_derived_no_user_entry` (`DERIVED` and `SYSTEM` rows have `allow_user_entry = false`).
Indexes: `(module, sort_order)`; `owner_type`; `dictionary_status`.
Service (built in S4): an `APPROVED` row is never edited in place (`save()` refuses any content change; it may only move to `DEPRECATED`). `FieldDefinition.new_draft_version` starts `version + 1` as a `DRAFT` beside the approved one. `FieldDefinition.approve` (active `ADMIN` only, `DRAFT` only) deprecates the previous approved version and moves that field's `profile_field` rows and `OPEN` conflicts to the new row; claims stay pinned to the version they were written under. The loader (`manage.py load_field_dictionary`) never approves and never changes an approved row without `--new-version`; the admin action "Approve selected" is the way a person approves.

---

## evidence

### `source` , Source
Columns: `source_id`, `source_type` enum (`SourceType`), `url` text null (URLField, length 2000), `title` text, `publisher` text null, `provider` enum null (`ProviderCode`), `source_date` date null, `retrieved_at` datetime, `content_hash` text null, `snapshot_ref` text null, `compliance_status` enum default `REVIEW_REQUIRED`, `access_note` long null.
Indexes: `url`; `(source_type, compliance_status)`. One source backs many claims. `RESTRICTED` sources are excluded from default evidence responses.

### `evidence_claim` , EvidenceClaim (the shared evidence object)
Columns: `claim_id`, `company` FK, `field_definition` FK, `value` json **null** (NULL = a person cleared a sales-owned field; lock L25), `source_type` enum, `source` FK null, `intake` FK `intake_record` null, `research_run` FK null, `research_question` FK null, `supporting_evidence` long (blank allowed), `evidence_scope` enum null (`ONLINE_LISTING`, `PHYSICAL_STORE`, `NOT_APPLICABLE`), `confidence` smallint null, `last_verified_at` datetime null, `verification_status` enum, `conflict_set` FK null, `superseded_by` FK self null, `is_ai_generated` bool, `extracted_by` text (blank allowed), `entered_by` FK users null (**lock L25**: who typed it in; required for `USER_ENTRY`).
Checks:
- `evidence_claim_confidence_range` (0..100 or null).
- `evidence_claim_verified_needs_proof`: `verification_status <> 'VERIFIED' OR (supporting_evidence <> '' AND last_verified_at IS NOT NULL AND (source IS NOT NULL OR source_type = 'INTERNAL_CRM'))` (**lock L9**).
- `evidence_claim_unsourced_status_cap`: `source IS NOT NULL OR source_type IN ('USER_ENTRY','INTERNAL_CRM') OR verification_status IN ('INFERRED','UNVERIFIED')`.
- `evidence_claim_ai_has_extractor`: `NOT is_ai_generated OR extracted_by <> ''`.
- `evidence_claim_user_entry_has_author`: `source_type <> 'USER_ENTRY' OR entered_by IS NOT NULL`.
- `evidence_claim_empty_value_is_a_person_clearing`: `value IS NOT NULL OR source_type = 'USER_ENTRY'`.
- `evidence_claim_never_conflicting`: `verification_status <> 'CONFLICTING'` (lock L8).
- `evidence_claim_not_own_successor`.
Indexes: `(company, field_definition)`; `(conflict_set)`; `source`; `research_run`; partial `(company, field_definition)` where `superseded_by IS NULL` (the hot path: current claims).
Append-only (**lock L8**): never deleted. After insert only `superseded_by` and `conflict_set` may change (both set when a later claim arrives); everything else is read-only in `save()`. A claim never carries status `CONFLICTING`; the conflict lives on the set and on `profile_field`.
Built in S4: `EvidenceClaim.save` refuses a source type that differs from its source's (**lock L1**, cannot be a CHECK), refuses to change anything but `superseded_by` and `conflict_set` after insert (a claim can be superseded once, can move to a newer conflict set, can never leave one), and `delete()` is refused. A `USER_ENTRY` claim defaults to `USER_PROVIDED`.

### `conflict_set` , ConflictSet
Columns: `conflict_id`, `company` FK, `field_definition` FK, `status` enum (`OPEN`, `RESOLVED`, `ACCEPTED_AS_UNRESOLVED`), `selected_claim` FK null, `resolution_note` long (blank allowed), `resolved_by` FK users null, `resolved_at` datetime null.
Constraints: partial unique `(company, field_definition)` where `status = 'OPEN'`; `conflict_set_open_has_no_resolution` (`status <> 'OPEN' OR (selected_claim IS NULL AND resolved_by IS NULL AND resolved_at IS NULL)`); `conflict_set_resolved_needs_human` (`status <> 'RESOLVED' OR (selected_claim IS NOT NULL AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL AND resolution_note <> '')`); `conflict_set_accepted_needs_human` (`status <> 'ACCEPTED_AS_UNRESOLVED' OR (resolved_by IS NOT NULL AND resolved_at IS NOT NULL AND resolution_note <> '')`).
Every competing claim stays visible after resolution.

**Reopening (added 2026-12-08):** `ConflictSet.reopen` (MANAGER or ADMIN, with a reason) sets a decided conflict back to `OPEN`. Only the latest conflict of a field, and only while the current claims still disagree.

### `conflict_decision` , ConflictDecision (added 2026-12-08)
The decision a reopened conflict had. Columns: `decision_id`, `conflict` FK PROTECT, `outcome` (`RESOLVED` or `ACCEPTED_AS_UNRESOLVED`), `selected_claim` FK null PROTECT, `resolution_note`, `resolved_by` FK users, `resolved_at`, `reopened_by` FK users, `reopen_note`; `created_at` is when it was reopened.
Constraints: `conflict_decision_was_decided`, `conflict_decision_reopen_has_reason`. `erase_person` scrubs its notes, unlinks a removed claim and deletes the rows of a conflict it deletes.

### `profile_field` , ProfileField (current view)
Columns: `profile_field_id`, `company` FK, `field_definition` FK, `value` json null, `verification_status` enum, `confidence` smallint null, `last_verified_at` null, `conflict_set` FK null, `updated_by` FK users null; M2M `selected_claims` to `evidence_claim`.
Constraints: unique `(company, field_definition)`; `profile_field_confidence_range`.
Indexes: `field_definition`; `(company, verification_status)`.
Built in S4: only `ProfileService` writes (`set_value`, `clear_value`, `refresh`, `rebuild`; see data-dictionary.md section 7 for the exact rules). It creates a claim first; `SALES` definitions reject non-human writers; `DERIVED` definitions reject all writes; an `OPEN` conflict forces `CONFLICTING`; `VERIFIED` is refused when distinct source categories among selected claims are below `min_source_categories`. An absent row means not researched.

---

## intake

**Built in S4** (needed because claims point at them): `import_batch`, `intake_record`, and the upload validator (allow-listed extensions `.pdf .png .jpg .jpeg .csv .xlsx .txt`, size cap from `UPLOAD_MAX_MB`; no content-type sniffing yet). The CSV/XLSX import API (`intake/import/...`, step G) uses both: only `.csv` and `.xlsx`, at most 1,000 rows and 100 columns, a workbook at most 50 MB unpacked, parsed with `openpyxl` and `defusedxml`.

### `import_batch` , ImportBatch
Columns: `batch_id`, `file_name` text, `row_count` int, `status` enum (`PENDING`, `PROCESSED`, `FAILED`; the import never sets `FAILED`: a failed row is counted instead), `columns` json (column names in file order) and `mapping` json (import field to column name), `imported_count`, `skipped_count`, `failed_count` int (all added in `intake/0002`), `created_by` FK users.
Checks: `row_count >= 0`.
An upload nothing was imported from can be deleted, rows included.

### `intake_record` , IntakeRecord
Columns: `intake_id`, `company` FK null, `batch` FK null, `input_type` enum (`COMPANY_NAME`, `BRAND_NAME`, `WEBSITE`, `EMAIL_ADDRESS`, `CONTACT_PERSON`, `SALES_NOTES`, `ENQUIRY`, `EMAIL_THREAD`, `WHATSAPP_THREAD`, `MEETING_NOTES`, `BUSINESS_CARD_IMAGE`, `PDF_DOCUMENT`, `CRM_HISTORY`, `IMPORT_ROW`), `raw_text` long null, `file` FileField null, `extracted` json null, `extraction_status` enum (`PENDING`, `DONE`, `FAILED`), `research_objective` long null, `submitted_by` FK users.
Checks: `intake_record_has_input` (`raw_text IS NOT NULL OR file IS NOT NULL`).
Indexes: `company`; `batch`; `extraction_status`.
Raw input is preserved untouched (the one exception is `erase_person`, which scans every text and JSON column). For an import row, `input_type` is `IMPORT_ROW`, `raw_text` is the row's cells as a JSON list in column order, `extracted` holds `rowNumber` and, once run, `outcome`, `errors` and `duplicate`; `extraction_status` `PENDING` means not yet run, `DONE` imported or skipped as a duplicate, `FAILED` not imported because of errors. The uploaded file itself is not kept. Upload type and size validation: allow-listed extensions and size from `UPLOAD_MAX_MB`; MIME and image checks are not built (they need Pillow, for file intake).

---

## research

**Partly built in S4**: `research_run` and `research_question` (claims point at them), with all their checks. `source_query`, `research_gap`, `provider_config` and `provider_call_log` were built in S5 (notes under each table).

### `research_run` , ResearchRun
Columns: `run_id`, `company` FK, `objective` long, `lane` enum (`INTERACTIVE`, `BULK`; added in R2, picks the queue), `status` enum (`PLANNED`, `RUNNING`, `STOPPED_THRESHOLDS_MET`, `STOPPED_BUDGET`, `STOPPED_NO_PROGRESS`, `FAILED`, `CANCELLED`), `stop_reason` text null, `identity_confidence_at_start` smallint null, `identity_confidence_at_end` smallint null, `max_source_queries` int, `queries_used` int default 0, `identity_override_reason` text null (added in R4: a person's reason for letting the run go on below the identity threshold), `max_grounded_queries` int default 4 and `grounded_queries_used` int default 0 (added in R3: the paid searches have their own budget inside the total; checks `research_run_grounded_within_budget` and `research_run_grounded_part_of_total`), `requested_by` FK users, `started_at` null, `finished_at` null.
Checks: `research_run_budget_positive` (`max_source_queries >= 1`); `research_run_within_budget` (`queries_used >= 0 AND queries_used <= max_source_queries`, the stored "no indefinite search" rule); `research_run_finish_after_start`; `research_run_stopped_has_finish` (status in the stopped, failed or cancelled set implies `finished_at` set); confidence columns 0..100 or null.
Indexes: `(company, created_at)`; `status`.
R2 added the partial unique `research_run_one_active_per_company` (one run with status `PLANNED` or `RUNNING` per company, so a company is never researched twice at once). `max_source_queries` has no default in the table: it comes from `MAX_SOURCE_QUERIES_PER_RUN` (owner decision: 20).

### `research_step` , ResearchStep
Built in R2. The item the queue carries: one unit of work in a run. Columns: `step_id`, `run` FK, `agent_type` enum (`AgentType`), `position` smallint (1, 2, ...), `status` enum (`PENDING`, `READY`, `RUNNING`, `DONE`, `FAILED`, `SKIPPED`), `attempts` smallint, `enqueued_at` null, `locked_until` null (the lease), `started_at` null, `finished_at` null, `queries_used` int, `added_evidence` bool, `failure_code` text (a short code such as `UNAVAILABLE`, never provider text).
Checks: `research_step_unique_position` (unique `(run, position)`), `position >= 1`, `research_step_running_has_lease`, `research_step_finished_has_time` (DONE, FAILED, SKIPPED have `finished_at`), `research_step_finish_after_start`. Indexes: `(status, locked_until)`; `(status, enqueued_at)`.
Steps of a run go one after another; a worker claims a READY step with a conditional update (see [research-queue.md](research-queue.md)).

### `research_question` , ResearchQuestion
Columns: `question_id`, `run` FK, `parent` FK self null, `text` long, `agent_type` enum (`AgentType`), M2M `target_fields` to `field_definition`, `status` enum (`PENDING`, `ANSWERED`, `UNANSWERED`, `SKIPPED`), `answer_confidence` smallint null, `sort_order` int.
Checks: `answer_confidence` 0..100 or null. Index: `(run, sort_order)`. Service: a parent belongs to the same run.

### `source_query` , SourceQuery
Columns: `source_query_id`, `question` FK, `source_type` enum (the 12 categories plus provider origins as in `SourceType`), `provider` enum null (`ProviderCode`), `selection_reason` long, `query_text` long, `outcome` enum (`QueryOutcome`) default `PENDING`, `result_count` int default 0, `error_code` text null, `duration_ms` int null, `executed_at` datetime null.
Checks: `result_count >= 0`; `duration_ms >= 0`; `source_query_executed_has_time` (`outcome = 'PENDING' OR executed_at IS NOT NULL`). Indexes: `question`; `outcome`.
**Built in S5.** `QueryOutcome` is in `common`. Nothing increments `research_run.queries_used` yet: that is the orchestrator's job (Later).

### `research_gap` , ResearchGap
Columns: `gap_id`, `company` FK, `field_definition` FK null, `description` long, `reason` enum (`UNKNOWN`, `AMBIGUOUS`, `RESTRICTED`, `CONFLICTING`, `UNAVAILABLE`, `BELOW_THRESHOLD`, `NEEDS_VERIFICATION`), `recommended_research` long, `status` enum (`OPEN`, `RESOLVED`, `WONT_RESOLVE`), `run` FK null, `resolved_by_claim` FK null.
Constraints (**lock L4**): because `field_definition` is nullable and PostgreSQL treats NULLs as distinct, "one open gap per (company, field, reason)" is two partial uniques: `(company, field_definition, reason)` where `status = 'OPEN' AND field_definition IS NOT NULL`, and `(company, reason)` where `status = 'OPEN' AND field_definition IS NULL`.
Indexes: `(company, status)`; `run`.
**Built in S5**, with two additions to the spec: check `research_gap_claim_only_when_resolved` (a closing claim only on a `RESOLVED` gap) and a service rule in `save`/`clean` (the closing claim is about the same company, and the same field when the gap names one). `GapReason` and `GapStatus` live in the research app.
**Added 2026-12-08:** `decided_by` FK users null, `decided_at` null, `decision_note` (blank): the last decision a person made (close, set aside, reopen); empty when research moved the gap. Check `research_gap_decision_is_complete` (all three or none). Research does not raise a `WONT_RESOLVE` gap again for the same company, field and reason.

### `provider_config` , ProviderConfig
Columns: `provider_config_id`, `provider_code` enum (`ProviderCode`), `is_enabled` bool default false, `access_verified` bool default false, `access_verified_at` datetime null, `rate_limit_per_minute` int null, `license_notes` long, `terms_url` text null.
Constraints: unique `provider_code`; `rate_limit_per_minute >= 1` when set; `provider_config_verified_has_time`. **No keys, ever.** Defaults are all "off/unverified" because access is not confirmed by the documents.
**Built in S5.** `save` stamps `access_verified_at` when access is first marked verified and clears it when unmarked, so the time always means "verified on this date". No rows are seeded. Not enforced: that an enabled provider is verified (decision for the owner).

### `provider_call_log` , ProviderCallLog
Columns: `call_id`, `provider_code` enum (`ProviderCode`, not a FK), `research_question` FK null, `endpoint_name` text, `status_code` int null, `outcome` enum (`QueryOutcome`), `duration_ms` int, `request_summary` long (redacted: never keys, never contact data), and from R3 the cost columns: `run` FK null, `step` FK null, `kind` (`SEARCH`, `TEXT`, `FETCH`), `prompt_label` (a fixed word naming the prompt, max 60), `tokens_in`, `tokens_out` null, `searches` smallint default 0, `cost_micros` bigint default 0 (micro-dollars), `is_priced` bool (the model's price was known). Check `provider_call_cost_needs_a_price` (`cost_micros = 0 OR is_priced`). Index `run`.
Checks: `duration_ms >= 0`. Indexes: `(provider_code, created_at)`; `research_question`.
**Built in S5**, with one addition: `provider_call_status_code_range` (HTTP status 100 to 599 or null).

---

## events

**Built in S6.**

### `business_event` , BusinessEvent (EB)
Columns: `event_id`, `company` FK, `event_type` enum (`PRODUCT_LAUNCH`, `EXPANSION`, `NEW_STORES`, `ACQUISITION`, `PARTNERSHIP`, `HIRING`, `TRADE_FAIR`, `FUNDING`, `LEADERSHIP_CHANGE`, `SOURCING_CHANGE`, `OTHER`), `title` text, `description` long, `event_date` date null, `is_buying_trigger` bool default false.
Indexes: `(company, event_date)`.

---

## tanshu

### `tanshu_capability` , TanshuCapability (S)
Columns: `capability_id`, `category` text, `product_name` text, `description` long, `materials` json (list), `moq_min` int null, `moq_max` int null, `price_min` decimal(14,4) null, `price_max` decimal(14,4) null, `price_currency` char(3) null, `target_markets` json (list), `certifications` json (list), `differentiators` long, `lead_time_days` int null, `created_by` FK users.
Checks: `moq_min <= moq_max` when both set; `price_min <= price_max` when both set; price set implies `price_currency` set; `lead_time_days >= 0`. Index: `category`.
Starts empty. Nothing is invented.
**Built in S6.** Beyond the spec: price bounds must not be negative, the currency must be exactly three letters (upper-cased on save), and the three JSON lists are trimmed, de-duplicated and must be lists of text (service rule in `save`).

---

## scoring (structure only)

**Built in S6.** Additions to the spec are listed under each table.

### `scoring_config` , ScoringConfig
Columns: `config_id`, `version` int, `status` enum (`DRAFT`, `ACTIVE`, `RETIRED`), `weights` json, `formula_description` long, `priority_thresholds` json null, `minimum_data_rules` json null, `approved_by` FK users null, `approved_at` null.
Constraints: unique `version`; partial unique on `status` where `status = 'ACTIVE'` (at most one active row); `scoring_config_active_is_approved` (`status <> 'ACTIVE' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)`).
Service: `weights` has exactly one entry per `ScoreDimension` and sums to 100 before a config can become `ACTIVE`. **Nothing is seeded `ACTIVE`.**
**Built in S6**, with these choices of mine (owner to confirm): `ScoringConfig.activate` is ADMIN-only and retires the previous ACTIVE config; an ACTIVE config also needs a non-empty `formula_description`; once a config leaves DRAFT its content is frozen (it can only go ACTIVE to RETIRED); `priority_thresholds` and `minimum_data_rules` only have to be an object or empty because their shape is undecided. The admin shows `status` read-only and activates through an action.

### `opportunity_score` , OpportunityScore (immutable)
Columns: `score_id`, `company` FK, `config` FK, `research_run` FK null, `overall_score` smallint null, `priority_tier` enum null (`HIGH`, `MEDIUM`, `LOW`), `explanation` long (blank allowed), `scored_by_type` enum (`SYSTEM`, `MANUAL`), `scored_by` FK users null, `computed_at` datetime.
Checks: `overall_score` 0..100 or null; `opportunity_score_has_explanation` (`overall_score IS NULL OR explanation <> ''`); `opportunity_score_tier_needs_score` (`priority_tier IS NULL OR overall_score IS NOT NULL`); `opportunity_score_manual_has_scorer` (`scored_by_type <> 'MANUAL' OR scored_by IS NOT NULL`).
Index: `(company, computed_at)`. `save()` refuses updates. Service: an overall score needs its components (at least one `opportunity_score_component` row) at creation time.
**Built in S6** as `OpportunityScore.record(...)`: one transaction for the score and its components; the config must be ACTIVE (no score without an approved config); a manual score needs an active person, a system score stores none; dimensions are known and unique; every component claim exists and belongs to the same company; the research run belongs to the same company. Deleting a score is refused too. No calculation exists.

### `opportunity_score_component` , OpportunityScoreComponent
Columns: `opportunity_score_component_id`, `score` FK **CASCADE**, `dimension` enum (`ScoreDimension`), `value` smallint null, `insufficient_data_reason` long (blank allowed), `rationale` long (blank allowed), `weight_used` decimal(5,2) null; M2M `evidence_claims`.
Constraints: unique `(score, dimension)`; `value` 0..100 or null; `weight_used` 0..100 or null; `component_null_needs_reason` (`value IS NOT NULL OR insufficient_data_reason <> ''`); `component_value_needs_rationale` (`value IS NULL OR rationale <> ''`).
**Built in S6.** Components are never edited after they are stored.

### `fit_config` , FitConfig (C6)
Columns: `fit_config_id`, `version` unique, `status` (`ConfigStatus`), `weights` JSON (one per `FitCriterion`: MARKET, CATEGORY, CUSTOMER_TYPE, SIZE, PRICE; add up to 100), `wanted_bands` JSON (employee bands), `wanted_price_positions` JSON, `minimum_known_criteria` 1..5 (default 3), `description`, `approved_by` FK null, `approved_at` null.
Constraints: partial unique `status = ACTIVE` (`fit_config_one_active`); `fit_config_active_is_approved`; `fit_config_minimum_range`. Same life cycle as `scoring_config`: made as DRAFT in the admin site, activated only by an ADMIN, frozen after activation, never seeded ACTIVE. Wanted countries, categories and customer types are not here: they come from `tanshu_profile` and `tanshu_capability`.

### `fit_score` , FitScore (immutable) and `fit_score_component` , FitScoreComponent
`fit_score`: `fit_score_id`, `company` FK, `fit_config` FK, `overall_score` smallint null (0..100), `explanation`, `scored_by` FK (who asked), `computed_at`; index `(company, computed_at)`. `fit_score_component`: `score` FK CASCADE, `criterion`, `value` 100 / 0 / null, `insufficient_data_reason`, `rationale`, `weight_used`; M2M `evidence_claims`; unique `(score, criterion)`; null needs a reason, a value needs a rationale. Never edited or deleted; separate from `opportunity_score` and never merged into it.

### `product_opportunity` , ProductOpportunity (EB)
Columns: `product_opportunity_id`, `company` FK, `capability` FK null, `opportunity_kind` enum (`TOP_OPPORTUNITY`, `WHITE_SPACE`), `rank` smallint null, `title` text, `rationale` long, `gap_description` long null, `generated_by` text, `research_run` FK null. Default `verification_status = INFERRED`.
Constraints (**lock L4**): `rank` 1..3 or null; `product_opportunity_rank_matches_kind` (`(opportunity_kind = 'TOP_OPPORTUNITY') = (rank IS NOT NULL)`); partial unique `(company, research_run, rank)` where `kind = TOP_OPPORTUNITY AND research_run IS NOT NULL`; partial unique `(company, rank)` where `kind = TOP_OPPORTUNITY AND research_run IS NULL`.
Always presented as a recommendation, never as buyer intent.
**Built in S6.** The status default is overridden to `INFERRED` on the model. The index is named `product_opp_company_kind` (Django limits index names to 30 characters).

---

## notes_actions

**Built in S7** (all three tables). Choices that go beyond the text below are listed under each table.

### `note` , Note (EB, S)
Columns: `note_id`, `company` FK, `contact` FK null, `action` FK null, `about_claim` FK `evidence_claim` null, `parent_note` FK self null, `note_type` enum (`CALL`, `MEETING`, `EMAIL`, `WHATSAPP`, `REQUIREMENT`, `OBJECTION`, `SAMPLE_FEEDBACK`, `GENERAL`), `content` long, `created_by` FK users. Default `verification_status = USER_PROVIDED`.
Checks: `note_content_not_empty`; `note_not_own_parent`.
Indexes: `(company, created_at)`; `parent_note`.
Service (S11): `VERIFIED` only when at least one linked claim is `VERIFIED`; contact and action belong to the same company; replies go one level deep; writing a note never creates or edits a claim.
**Added in S11 (API):** `Note.get` / `get_all` return active notes of active companies with `reply_count` and `evidence_claim_count`; `create` / `update` take `evidence_claim_ids` (linked claims, replaced as a set on update) and an optional `verification_status` that is re-checked after the links change; a missing contact, action, parent or claim is a field error; `remove` is refused while the note has active replies; `verification_status` is now updatable (the VERIFIED guard still applies).
**Built in S7** as save-time rules on the model, plus `Note.create/update/remove/get`: only the author edits or removes a note (decision D2, admins included); related contact, action, claim and parent note must belong to the same company; replies go one level deep; the body is trimmed and never empty (also a CHECK); `str(note)` never shows the body. `NoteType` lives with the model.

### `action` , Action (S)
**Added in S12 (API):** `Action.get` / `get_all` / `count` return active actions of active companies with a computed `is_overdue` (never a column); filters include `due` (overdue, today, this_week for open and in-progress actions) and an inclusive `due_from` / `due_to` range for every status; `create` / `update` / `transition` check in words what the database CHECKs also hold (an open, in-progress or finished action needs an assignee, DONE needs an outcome, a quotation value needs a currency and belongs only to SEND_QUOTATION) and report a wrong contact or assignee id as a field error; `_get_active` requires an active company.
Columns: `action_id`, `company` FK, `contact` FK null, `action_type` enum (`EMAIL`, `CALL`, `SEND_SAMPLE`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `MEETING`, `FOLLOW_UP`, `RESEARCH_GAP`, `OTHER`), `channel` enum null (`Channel`), `title` text, `subject` text null, `message` long null, `status` enum (`DRAFT`, `OPEN`, `IN_PROGRESS`, `DONE`, `CANCELLED`), `priority` enum (`Priority`), `due_at` datetime null, `assigned_to` FK users **null** (**lock L5**), `outcome` enum null (`NO_RESPONSE`, `INTERESTED`, `REQUESTED_PRICING`, `REQUESTED_SAMPLE`, `REQUIREMENT_RECEIVED`, `MEETING_BOOKED`, `NOT_INTERESTED`, `OTHER`, `NOT_APPLICABLE`), `response_sentiment` enum null (`POSITIVE`, `NEUTRAL`, `NEGATIVE`), `outcome_note` long null, `quotation_value` decimal(14,2) null, `quotation_currency` char(3) null, `completed_at` null, `origin` enum (`MANUAL`, `ACCEPTED_SUGGESTION`), `source_suggestion` OneToOne `action_suggestion` null, `created_by` FK users.
Checks:
- `action_done_is_complete`: `status <> 'DONE' OR (completed_at IS NOT NULL AND outcome IS NOT NULL)`.
- `action_assignee_when_active`: `status IN ('DRAFT','CANCELLED') OR assigned_to IS NOT NULL` (**lock L5**).
- `action_open_has_due_date`: `status <> 'OPEN' OR due_at IS NOT NULL`.
- `action_quotation_only_for_quotation`: `action_type = 'SEND_QUOTATION' OR (quotation_value IS NULL AND quotation_currency IS NULL)`.
- `action_quotation_value_has_currency`: `quotation_value IS NULL OR quotation_currency IS NOT NULL`.
- `action_origin_matches_suggestion`: `(origin = 'ACCEPTED_SUGGESTION') = (source_suggestion IS NOT NULL)`.
Indexes: `(assigned_to, status, due_at)`; `(company, status)`.
Service (S12): the transition table (`DRAFT`→`OPEN`/`CANCELLED`, `OPEN`→`IN_PROGRESS`/`DONE`/`CANCELLED`, `IN_PROGRESS`→`DONE`/`CANCELLED`, `DONE`/`CANCELLED`→`OPEN` with a reason in `outcome_note`, which clears `completed_at`); "Log activity" creates a `DONE` action directly; contact belongs to the same company; "overdue" is derived, never stored. Nothing here sends or tracks a real message.
**Built in S7** (the transition table and log-activity are model methods now, ahead of the S12 endpoints): `Action.create` (DRAFT or OPEN only), `update`, `transition`, `log_activity`, `remove`, `get`. Who may change an action is the creator, the assignee, or a MANAGER/ADMIN (decision D2). The status moves only through `transition`; scheduling needs an assignee and a due time; DONE needs an outcome and stamps `completed_at`; reopening needs a reason in `outcome_note`, the completion time is cleared, and the outcome stays as history. Only an active user can be assigned. `channel` defaults from the type for EMAIL, CALL and MEETING. `is_overdue` is a property. Beyond the spec: `action_quotation_not_negative` and `action_currency_is_three_letters` checks.

### `action_suggestion` , ActionSuggestion (EB)
**Built in S13:** written only by `SuggestionIntake` (identity gate, evidence rule, dedupe; see traceability section 10); `get` / `get_all` return `evidence_claim_count` and `source_category_count` (distinct source types among the cited claims); `accept` creates one `Action` through `Action.create_from_suggestion` and `dismiss` records the reason; both refuse a suggestion that was already decided. Suggestion types map to action types: NEXT_ACTION, APPROACH, TIMING and CONTACT_TO_APPROACH to FOLLOW_UP, OPENING_MESSAGE to EMAIL, RESEARCH_GAP to RESEARCH_GAP.
Columns: `suggestion_id`, `company` FK, `contact` FK null, `suggestion_type` enum (`NEXT_ACTION`, `OPENING_MESSAGE`, `APPROACH`, `TIMING`, `CONTACT_TO_APPROACH`, `RESEARCH_GAP`), `title` text, `body` long, `rationale` long, `missing_information` long (blank allowed), `suggested_window` text null, `priority_hint` enum null (`Priority`), `generated_by` text, `research_run` FK null, `dedupe_key` text, `generated_at` datetime, `state` enum (`SUGGESTED`, `ACCEPTED`, `DISMISSED`), `decided_by` FK users null, `decided_at` null, `decision_reason` long null. Default `verification_status = INFERRED`. `confidence` comes from `EvidenceBackedModel`.
Constraints: unique `(company, dedupe_key)`; `action_suggestion_rationale_required` (`rationale <> ''`); `action_suggestion_gap_needs_missing_info` (`suggestion_type <> 'RESEARCH_GAP' OR missing_information <> ''`); `action_suggestion_decided_has_decider` (`state = 'SUGGESTED' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)`); `action_suggestion_dismissed_has_reason` (`state <> 'DISMISSED' OR decision_reason <> ''`); `action_suggestion_undecided_is_blank` (`state <> 'SUGGESTED' OR (decided_by IS NULL AND decided_at IS NULL)`).
Index: `(company, state)`.
Service (S13): created only by `SuggestionIntake`, which writes only this table; the identity gate converts non-gap suggestions to `RESEARCH_GAP` below the threshold unless an `override_reason` is stored; a suggestion that cannot cite evidence is stored as `RESEARCH_GAP`; `accept` creates exactly one action (the OneToOne makes a second accept fail in the database).
**Built in S7: the table and every constraint only.** `accept`, `dismiss` and `SuggestionIntake` are S13 (they need decisions of their own, such as how a suggestion type maps to an action type), so they are not built. The index is named `action_sugg_company_state` (30-character limit). The `override_reason` needs a column: **lock L12** adds `override_reason` long null to this table.

---

## activity_log

### `activity_log` , ActivityLog and `archive_log` , ArchiveLog
Same shape; `archive_log` receives rows moved by a later archival job.

| Column | Type | Notes |
|---|---|---|
| log_id | pk (BigAutoField; PMS used a 32-bit id) | |
| user | FK users null, `SET_NULL` | the row outlives the user |
| ip_address | text (45) | PMS used 25, too short for IPv6 |
| user_agent | long | |
| action | enum | `Create`, `Update`, `Delete` |
| model | text (64) | PMS used 20, too short for `OpportunityScoreComponent` |
| method | enum | `POST`, `PUT`, `PATCH`, `DELETE` |
| end_point | text (255) | |
| details | json | field names and ids only (**lock L14**) |
| request_id | text (64) | the correlation id, new in this project |
| created_at, updated_at | datetime | renamed from PMS `created_on`. On `activity_log` they are automatic. `archive_log` stores copies of the source row's values, so its two fields are plain (no auto-set) and the archival job fills them |

Index: `(model, created_at)`; `(user, created_at)`. Ordering: newest first.
**Built in S7.** Registered for every business model through the PMS `ready()` loop with unique `dispatch_uid`s. Unlike PMS, `details` stores changed field **names** and the row id, never old or new values for `note.content`, `contact.email`, `contact.phone`, `contact.full_name`, `intake_record.raw_text` or `action.message`.

**How the activity log works (S7).** `ActivityRequestMiddleware` keeps the current request for the length of the request; the user is read only when a row is written, because token authentication happens inside the view. Model signals write one entry per create (the names of the fields that hold a value), per update (the names of the changed fields, found by comparing with the stored row; `updated_at` and `last_login` are ignored, and a save that changes nothing writes nothing), per delete (the id only) and per change to a many-to-many link (the field name, for example `evidence_claims`). The IP address is `REMOTE_ADDR`, never `X-Forwarded-For` (lock L19). The write is in its own savepoint and a failure is logged and never stops the change.
**Known limits:** nothing is logged outside a web request (management commands, future background jobs); `QuerySet.update()` and `bulk_create()` send no signals, so code that needs an entry must save rows one by one (the admin "activate users" action now does); a link made from the claim's side of a many-to-many is not logged; `IssuedRefreshToken` is excluded on purpose. `ArchiveLog` exists but no archival job moves rows yet.

---

## Many-to-many tables (created by Django)

| Owner | Field | Target |
|---|---|---|
| each EB table (10: `company_alias`, `legal_entity`, `company_legal_entity`, `legal_entity_relationship`, `company_relationship`, `contact`, `business_event`, `product_opportunity`, `note`, `action_suggestion`) | `evidence_claims` | `evidence_claim` |
| `profile_field` | `selected_claims` | `evidence_claim` |
| `research_question` | `target_fields` | `field_definition` |
| `opportunity_score_component` | `evidence_claims` | `evidence_claim` |
| `fit_score_component` | `evidence_claims` | `evidence_claim` |

---

## Portability rules (SQLite now, PostgreSQL on the server)

Development runs on SQLite 3 (`DB_ENGINE=sqlite3`, the default). The server will run PostgreSQL; moving is `DB_ENGINE=postgresql` plus the five `DB_*` values, with no code change. These rules keep that true. They were checked on SQLite 3.45 through Django 5.2 (31 constraint cases, all behaving as designed); **nothing has been run on PostgreSQL yet** because none is available here, so the first server deploy must run `migrate` and the whole test suite against an empty PostgreSQL database before it counts as portable.

1. **No database-specific features.** No `django.contrib.postgres` (ArrayField, SearchVector, trigram, HStore), no raw SQL, no `nulls_distinct`, no trigger or `RunSQL` migrations. If one is ever needed it must be guarded by `schema_editor.connection.vendor` and reported.
2. **Constraints only in shapes verified on both engines:**
   - `CheckConstraint(condition=Q(...))`. Length checks use `Exact(Length("field"), n)` (the `__length` lookup is not registered by default and fails). A rule of the form "A if and only if B" is written as two OR-ed `Q` groups, never as a comparison of two booleans.
   - Partial `UniqueConstraint(..., condition=Q(...))`. A partial unique over a nullable column becomes two partials (lock L4), because both engines treat NULLs as distinct.
   - Expression unique `UniqueConstraint(Lower("email"), "company", condition=...)`.
3. **Text and case.** `max_length` is not enforced by SQLite, so lengths are validated in serializers and, where a rule matters, by a CHECK (`lei`, `country_code`). Searches use `icontains` and uniqueness uses `Lower(...)`; tests never depend on how an engine orders or compares case.
4. **Ordering.** Every list sets an explicit ordering with the primary key as tie-break. Where NULL placement matters (for example `due_at`) use `F("due_at").asc(nulls_last=True)`, because SQLite and PostgreSQL sort NULLs differently by default.
5. **Money and numbers.** `DecimalField` only. SQLite stores decimals as floating point, so tests compare quantised `Decimal` values and money is never summed in the database until it has been checked on PostgreSQL.
6. **Locking and concurrency.** SQLite ignores `select_for_update()` and has one writer. Correctness therefore rests on database constraints (the `OneToOne` on `action.source_suggestion`, the partial uniques), not on row locks. Concurrency tests are not meaningful on SQLite and are not written.
7. **JSON.** `JSONField` values are stored and read whole. No JSON key lookups, ordering or aggregation in queries until checked on PostgreSQL.
8. **Time.** `USE_TZ = True`, all datetimes timezone-aware, no database-side `NOW()` defaults. `created_at` and `updated_at` are set by Django, not by the database.
9. **Migrations.** Plain Django operations only. SQLite rebuilds a table to add or change a constraint; that is fine for development data, which is disposable.
10. **Moving to the server.** Set `DB_ENGINE=postgresql` and the connection values, run `migrate` on an empty database, run the test suite, then load any data. Development data does not move automatically; if some must, use `dumpdata` and `loaddata` after `migrate`.

## legal_entity_registry_page (companies, added 2026-12-03)

One page of one GLEIF dataset about a legal entity, stored as received. `registry_page_id` PK; `legal_entity` FK CASCADE; `dataset` (80); `page_number`; `source_url`; `payload` JSON null; `row_count`; `total_rows` null; `next_url`; `failed_attempts` (0 = read); `created_at`, `updated_at`. Unique (`legal_entity`, `dataset`, `page_number`). A cache of public data, replaced on re-reading.

## company_provider_record (companies, added 2026-12-03)

What a data provider returned about a company, as received. `provider_record_id` PK; `company` FK CASCADE; `provider_code`; `dataset` (40); `payload` JSON null; `created_at`, `updated_at`. Unique (`company`, `provider_code`, `dataset`). No records about individual people.

## erased_person (evidence, added 2026-12-03)

That someone was erased. `erased_person_id` PK; `name_hash` (SHA-256 of the normalized name); `email_hash` null; `erased_by` FK user PROTECT; `claims_removed`; `rows_scrubbed`; `created_at`, `updated_at`.

## tanshu_profile (tanshu, added 2026-12-04)

What Tanshu says about itself, one record. `profile_id` PK, always 1 (check); `company_name` null; `website` null; `overview`, `sales_strengths`, `sourcing_strengths` text; `target_customer_types`, `target_markets` JSON lists; `updated_by` FK user PROTECT; `created_at`, `updated_at`. Internal master data, never sent to a model.

## research_criteria (research, added 2026-12-07)

A saved set of research choices, shared by everyone. `criteria_id` PK; `name` (150, unique among active rows ignoring letter case: partial unique `research_criteria_name_unique_active` on `Lower(name)` where `is_active`); `questions` JSON list of the twelve question keys; `depth` (`STANDARD`, `COMPREHENSIVE`, `DEEP_DIVE`); `evidence_threshold` (`ANY_SOURCE`, `PREFER_CORROBORATED`, `TWO_INDEPENDENT`; applied when a run ends by `ResearchRuns._apply_evidence_threshold`: a `NEEDS_VERIFICATION` gap per field on one independent source category, no new column); `recency` (`DAYS_90`, `MONTHS_12`, `MONTHS_24`); `sources` JSON list of `LLM_WEB_SEARCH`, `WEBSITE_FETCH`, `GLEIF`, `APOLLO`; `created_by` FK user PROTECT; `is_active`; `created_at`, `updated_at`. Service rules: known, unique questions and sources, at least one of web search or website reader; changed by the creator, a MANAGER or an ADMIN.

`research_run` gained `criteria` FK null PROTECT and a copy of what the run used: `criteria_questions` JSON null, `criteria_depth` null, `criteria_evidence_threshold` null, `criteria_recency_days` int null, `criteria_sources` JSON null (migration `research/0007`). All null for a run without criteria, which behaves as before.
