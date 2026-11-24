# Traceability: requirement to design to build slice

Design lock (slice S1). Sources compared: the scope brief (SCOPE), the handover document (HANDOVER), the one-page workflow (PDF) and the React reference UI (UI).

**Status vocabulary.** *Designed* = specified in [tables.md](tables.md) and [erd.md](erd.md), not built. *Built* = exists in code (S0 to S5 so far). *Open* = needs a business decision, see sign-offs S-1 to S-14 in [data-dictionary.md](data-dictionary.md). "Later" = a phase after the current prompt; its tables are designed now.

## 1. Requirements

| Requirement | Source | Where | Build slice | Status after S1 |
|---|---|---|---|---|
| Sales-owned follow-up fields stay manual | PDF, SCOPE | `field_definition.owner_type`; engagement fields `DERIVED`; guard in `ProfileService`; manual-only `note` and `action` | S4, S11, S12 | Designed (10 `SALES`, 36 `DERIVED`) |
| Five verification statuses | HANDOVER 7, PDF, SCOPE | `VerificationStatus` | S0 | **Built** (enum); columns Designed |
| Evidence object (field, value, source, type, date, claim, confidence, last verified, status) | HANDOVER 7 | `evidence_claim` + `source` | S4 | **Built (models and intake)** |
| Retrieved date; flag conflicting or uncertain matches | PDF | `source.retrieved_at`, `conflict_set` | S4 | **Built** |
| Compliance, licensing, restricted data | UI, SCOPE | `ComplianceStatus` (Built), `source.compliance_status`, `RESTRICTED` hidden by default | S4, S10 | Designed |
| User-provided stays USER PROVIDED until verified | SCOPE | claim and note defaults; no auto-promotion | S4, S11 | **Built for fields** (S4); notes in S11 |
| Never silently choose between conflicts | HANDOVER 3F, SCOPE | `conflict_set` resolution checks (human, note) | S4 | **Built** (resolution by a person, with a note; no API yet) |
| Every important field keeps value and provenance | SCOPE, HANDOVER 8 | dictionary + `evidence_claim` + `profile_field` | S4 | **Built** |
| 180 to 200 fields, 15 modules; do not assume all are populated | SCOPE, HANDOVER 8 | `field_definition`; draft of 144 rows | S4 | **Built** (table, loader, 144 draft rows loadable); dictionary **APPROVED 2026-11-24** (S-1 closed) |
| Flexible input; user data distinct from discovered | HANDOVER 3A, 2 | `intake_record`, `import_batch` | S4, S5 | **Tables built in S4**; extraction Later |
| Legal entity, trading names, brands, domains, parents, subsidiaries, duplicates | HANDOVER 3B | `company`, `company_alias`, `legal_entity`, `company_legal_entity`, `legal_entity_relationship`, `company_relationship`, `merged_into` | S3 | **Built (models)**; resolution logic Later; API in S9 |
| GLEIF for LEI and parent-child; Apollo for organisation and contact enrichment; neither overrides official evidence | SCOPE, PDF | `legal_entity.lei`, `ENRICHMENT_APOLLO`, `REGISTRY_GLEIF`, unsourced-claim status cap | S3, S4 | Designed; connectors Later; access **Open** (S-11) |
| Question-aware planning; sources chosen per question | HANDOVER 3C, 5 | `research_question` tree, `source_query.selection_reason` | S5 | **Built** (model); orchestrator Later |
| 12 source categories | HANDOVER 4 | `SourceType` | S0 | **Built** |
| 15 specialist agents, shared evidence model | HANDOVER 6 | `AgentType` (Built); claims carry `extracted_by` | S0, S4 | Built (enum); agents Later |
| Identity confidence of at least 95 before deep results | HANDOVER 12 | `company.identity_confidence`, `IDENTITY_CONFIDENCE_THRESHOLD` (Built), suggestion identity gate | S3, S13 | Designed |
| At least 3 independent source categories for business-model conclusions where available | HANDOVER 12 | `field_definition.min_source_categories`, `profile_field` rule, `evidenceSourceCategoryCount` | S4, S13 | **Built in S4** (profile rule); values **Decided** (S-4): 1, business model 3 |
| Stop rules; no indefinite search | HANDOVER 12 | `research_run` budget checks, `is_required_for_stop`, `required_confidence` | S5 | Budget **Built** (database check); enforcement Later; `required_confidence` left empty (S-3 decided); S-12 **Open** |
| Research gap list | HANDOVER 13 | `research_gap`, `RESEARCH_GAP` suggestion and action type | S5, S10 | `research_gap` **Built**; suggestion and action type Designed |
| Unavailable, ambiguous, rate-limited, restricted results become gaps, not facts | SCOPE | `source_query.outcome`, `provider_call_log` | S5 | **Built** (models); connectors Later |
| Provider access, quotas, capabilities unconfirmed | SCOPE | `provider_config` (all off, unverified) | S5 | **Built** (no rows seeded); **Open** (S-11) |
| Providers and models replaceable | SCOPE | `provider` as data, interfaces `SuggestionSource` and later `ResearchProvider`, no keys in the database | S5, S13 | Designed |
| Online listing is not physical-store evidence | SCOPE, HANDOVER 8 | `evidence_scope`, `company_relationship.channel_scope`, `CompanyRelationship.check_verified_has_evidence` | S3, S4 | **Rule built and tested in S3** (stand-in claims); live with real claims in S4 |
| No conclusion of manufacturer, importer, distributor or brand owner from a listing alone | SCOPE | no typed column for it; `min_source_categories`; unsourced status cap | S4 | Designed |
| 11 transparent scoring dimensions, overall score with components and explanation, data confidence shown | HANDOVER 10, SCOPE | `ScoreDimension` (Built), `opportunity_score`, `opportunity_score_component` | S6 | **Built** (models); calculation Later |
| Weights, formula, minimum data, thresholds undefined | SCOPE | `scoring_config`, nothing seeded `ACTIVE` | S6 | **Built** (model, activation rules); **Open** (S-5) |
| Top 3 product opportunities and white spaces, as recommendations | HANDOVER 9, 14 | `product_opportunity` | S6 | **Built** (model); generation Later |
| Compare against Tanshu products and capabilities | SCOPE, UI | `tanshu_capability` (starts empty) | S6 | **Built** (model); Tanshu Setup UI Later |
| Who, what, why, whom, when, how, next action, opening message | HANDOVER 9, 14 | `action_suggestion` types; `business_event` for timing | S6, S13 | Designed |
| Business events and buying triggers | HANDOVER 8 module 12 | `business_event` | S6 | **Built** (model) |
| Internal history distinct from public research | HANDOVER 8 module 14 | `notes_actions` never writes claims; `engagement/get` | S7, S11 to S14 | Tables and rules **Built** (S7); `engagement/get` Designed |
| Follow-up list, log activity, draft vs schedule, outcome, owner, priority, channel, timeline | UI | `action`, `timeline/get_all` | S7, S12, S14 | `action` model, transitions and log-activity **Built** (S7); endpoints Designed |
| Buying role, influence, LinkedIn, preferred channel | UI | `contact` | S3, S9 | **Built (model)**; API in S9 |
| Team-owned engagement and pipeline fields | UI | CSV: 36 `DERIVED`, 10 `SALES` | S4, S14 | Designed |
| Structured, CRM-ready output with evidence, confidence, status, conflicts, gaps | SCOPE | `profile/get` | S10 | Designed |
| Dashboard fields | HANDOVER 14, SCOPE | section 2 below | Later | Designed; aggregation Later |
| Respect API terms, licensing, privacy, access | SCOPE | `source.compliance_status`, `provider_config`, `contact.do_not_contact`, activity-log value redaction (L14) | S3, S7, S15 | Activity log **Built** (S7); access model **Open** (S-13) |
| Do not invent facts; fixtures synthetic | SCOPE | tests use `Example Co`, `example.com` | all | In force |
| No CRM write-back, no automated outreach | SCOPE | not built; actions are drafts | none | Out of scope |
| Park Life Designs acceptance scenario | SCOPE QA | `notes_actions/tests/test_acceptance_park_life.py` (6 tests) | S16 | **Built** (the dashboard line of the scenario is checked as 'no score exists'; no dashboard exists yet) |
| Performance targets, coverage targets, deployment, SLOs | SCOPE QA | none assumed | none | **Open** (S-12) |
| Engineering checklist (design, API, validation, errors, passwords, secrets, env, folders, names, logging, git, libraries) | brief | S0 foundation, then each slice | S0 to S15 | **Built**, verified item by item in `hardening.md` (S15); API contract in `api-contract.md` (S16) |
| Secure password handling: Argon2, validators, generic login failure, throttling, short-lived access token, rotated and revocable refresh token, no token stored | brief | `accounts`: `User`, `refresh_token`, `auth/{login,refresh,logout,me}/` | S2 | **Built** (lock L18, L19) |
| Create users and change password through the API (owner request) | brief addition | `auth/user/create/` (ADMIN), `auth/user/update_password/` | S2 | **Built** (lock L20) |
| Public registration with a chosen role, activated by an ADMIN (owner request) | brief addition | `auth/register/`, admin action "Activate selected users" | S2 | **Built** (lock L22) |

## 2. Handover dashboard output to source

| Dashboard item | Source |
|---|---|
| Customer or brand name, country | `company.display_name`, `entity_kind`, `country_code` |
| Business model | `profile_field` for `company.business_model` (3-category rule) |
| Opportunity score, component scores, explanation | `opportunity_score` and components |
| Identity confidence | `company.identity_confidence` |
| Data confidence | `DATA_EVIDENCE_CONFIDENCE` component |
| Why target this customer | score explanation and suggestions |
| Top 3 product opportunities, white spaces | `product_opportunity` |
| Retail and distribution channels | `company_relationship` (`RETAIL_PARTNER`, `channel_scope`) and profile fields |
| Sourcing and import signals | `profile_field` in the sourcing and trade modules |
| Buying triggers | `business_event.is_buying_trigger` |
| Recommended decision maker | `contact` and a `CONTACT_TO_APPROACH` suggestion |
| Recommended approach, timing, opening message, next action | `action_suggestion` (`APPROACH`, `TIMING`, `OPENING_MESSAGE`, `NEXT_ACTION`) |
| Evidence and view sources | `evidence_claim` to `source` |
| Research gaps | `research_gap` |

## 3. Conflicts and quirks in the sources (flagged, not silently resolved)

1. **Field count:** the UI has 144 fields in 10 groups (counted); SCOPE and HANDOVER say about 180 to 200 in 15 modules. Unresolved (S-1).
2. **Scoring dimensions:** the UI scoring detail screen uses the 11 mandated dimensions, but the schema screen lists a different set (Ideal Customer Fit, Volume Potential, Buying Signal, Strategic Value, Account Fit, Buying Intent). Six draft rows carry a `flag:` for this (S-5).
3. **Status vocabulary:** the UI shows confidence labels and stage pills, never the five statuses.
4. **Demo data as fact:** the UI shows invented samples (shipment counts, named contacts, "Verified" tags). None is used as data or in fixtures.
5. **Duplicate screens:** `followup-new` and `start-followup`, `add-contact` and `contact-new`, `add-company` and `company-new`, `add-prospect` and `prospect-new`, `add-deal` and `opportunity-new`. One endpoint each; "prospect" screens map to `company`.
6. **Ownership by regex:** the UI labels "Team / CRM" or "Research" by keyword, so recommendations look manual. Ownership here follows `owner_type`.
7. **Auth:** the UI login is a client-side demo, email based; PMS uses phone and OTP. This project uses email login.
8. **UI state is client-only:** `localStorage` and static fragments. No frontend work is planned.
9. **Date formats:** PMS list endpoints parse `DD-MM-YY`; the UI uses ISO dates. New range filters use ISO 8601.
10. **PMS leftovers and defects:** see the S0 notes in CLAUDE.md (constants from another project, a broken app generator, 7-day tokens, committed secrets, blanket 400s, an activity log that records values).
11. **UI README:** ImportGenius and ImportYeti are intentionally excluded; registry, trade, GLEIF, Apollo, LinkedIn, OCR and LLM sources need backend adapters, credentials, permitted access, provenance, rate limiting and compliance review.
12. **Found in S1 (new):** the prompt's own tension between "unique `field_key`" and "versioned approved rows" (L3), between "users without access" and "any authenticated user" (L11), and between Section 5.2 and 8.3 on `VERIFIED` claims (L9). See [data-dictionary.md](data-dictionary.md).
| Sales-owned fields stay manual; derived fields never written | brief | `evidence/services/guards.assert_writable` | S4 | **Built and tested over all 144 draft fields** |
| Dictionary rows approved only by a person, never edited once approved | brief | `FieldDefinition.approve`, loader refuses to approve | S4 | **Built** (locks L3, L24) |

## 4. S8 foundation acceptance gate (2026-10-31)

Prompt Section 11 asks that migrations apply from an empty database, `makemigrations --check` is clean, every constraint has a passing test, the ERD and dictionary docs match the code, and the dictionary draft loads. Result:

| Check | Result |
|---|---|
| `manage.py check`, `makemigrations --check` | Clean. |
| Migrations from an empty SQLite database | All apply, none left unapplied. 33 project tables. |
| Full suite (also with `DEBUG=true`) | 614 tests pass. |
| Every table has `created_at` and `updated_at` | Yes (also a guard test). |
| Foreign keys not `PROTECT` | Only the four documented: `company_alias.company`, `opportunity_score_component.score` (`CASCADE`); `activity_log.user`, `archive_log.user` (`SET_NULL`). |
| Nothing seeded | 0 scoring configs, 0 field definitions on an empty database; the dictionary loads only on request and every row is `DRAFT`. |
| Dictionary draft | 144 rows (97 `RESEARCH`, 36 `DERIVED`, 10 `SALES`, 1 `SYSTEM`) load as `DRAFT`; a second run changes nothing. 14 of the 15 modules have fields; `PRODUCT_ASSORTMENT_DEEP` has none (sign-off S-1). |
| ERD against the models | All 33 tables drawn, every drawn column exists, every foreign key has a drawn relationship with the right optionality. Nine user relationships and a stale header were corrected. |
| `tables.md` against the models | Every column is listed (apart from the convention-level `is_active` and `evidence_claims`). |
| Secret search over tracked files | Clean; no env or database file is tracked. |
| **Every database constraint has a test** | **100 of 101, and the 101st is redundant (see below).** Method: each constraint was left out of an in-memory test database, one at a time, and the whole suite run (a constraint counts as tested when at least one test then fails). 90 were caught by existing tests. 10 had no test and now have one in `evidence/tests/test_foundation_gate.py`: seven `*_confidence_range` checks (every evidence-backed table that was not covered), `field_definition_one_approved` and `evidence_claim_empty_value_is_a_person_clearing`. |

**Redundant constraint, kept:** `import_batch_row_count_not_negative`. `row_count` is a `PositiveIntegerField`, whose own column check already rejects negatives, so removing the explicit constraint changes nothing and the existing test (`test_row_count_cannot_be_negative`) proves the database rule. It was left in place so the gate adds no migration; it can be dropped with a future `intake` migration.

**Not verified:** PostgreSQL (none available). The first deploy to a PostgreSQL server must run `migrate` and the full suite on an empty database before the foundation is trusted there.

## 5. S9 companies and contacts API (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Company and contact CRUD with whitelisted filters, `values=`, paging | `companies/{controllers,views,serializers,dataclasses}`, `companies/utils.py`, `common/pagination.py` | **Built**, 103 new tests |
| Any signed-in user reads active companies and contacts (9.5) | `IsAuthenticated`; deactivated companies and their contacts are never returned | **Built** |
| Identity confidence, merge target, creator, contact origin and verification status are never set by a client | request serializers do not declare them; tests send them and check they are ignored | **Built** |
| Personal data never in logs | views log ids and field names only; tests check the log text and the activity log | **Built** |
| Owner decision (2026-10-31): create by any signed-in user; **edit** a company only by its creator, its sales owner, a MANAGER or an ADMIN; edit a contact only by its creator, the sales owner of its company, a MANAGER or an ADMIN (403 before any other check, so a stranger learns nothing) | `companies/access.py::assert_can_edit` | **Built** |
| Company delete: MANAGER or ADMIN. Contact delete: its creator, MANAGER or ADMIN | `IsManagerOrAdminRole`, `ContactView.delete_extract` | **Built** (owner confirmed 2026-10-31) |

## 6. S10 dictionary, profile, evidence, conflict and gap APIs (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Dictionary read API (`?module=&owner_type=&dictionary_status=`) | `dictionary/{controllers,views}/field.py` | **Built**; deprecated versions hidden unless asked for |
| `profile/get`: every field with value, status, confidence, last verified, conflict flag, claim count and gaps; unknowns distinct | `evidence/services/profile_read.py` (4 queries whatever the number of fields) | **Built**; an unresearched field has `verificationStatus: null` |
| Sales Owner served from `Company.owner` (lock L15) | `ProfileRead._serve_from_company` | **Built**, no profile row is ever written for it |
| Evidence claim read API (`?company_id=&field_key=&verification_status=&conflict_set_id=`) | `evidence/{controllers,views}/claim.py` | **Built**; the evidence object plus retrieved date; raw intake text never exposed |
| `RESTRICTED` evidence absent from default responses | `EvidenceClaim._visible`; profile withholds a value that rests only on restricted claims | **Built** (full compliance filtering is S15); `include_restricted` needs MANAGER/ADMIN |
| Internal notes never appear in evidence endpoints | notes are a separate table, test asserts it | **Built** |
| Conflict list; decision by MANAGER/ADMIN only, with a note, every claim stays visible | `evidence/conflict/get_all/`, `evidence/conflict/resolve/` calling `ConflictSet.resolve` / `accept_as_unresolved` | **Built** (owner decision from the S4 follow-up) |
| Research gap list (`?company_id=&status=`) | `research/{controllers,views}/gap.py` | **Built** |
| `EvidenceIntake` and `ProfileService` exercised through tests | API tests create all data through them (`evidence/tests/api_base.py`) | **Built** |
| Deactivated companies: their claims, conflicts and gaps are never returned | `company__is_active` in every read | **Built** |

## 7. S10b sales-owned profile field writes (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Sales-owned fields are written by people only, manually (sales-owned fields stay manual) | `profile/field/{update,clear}/` -> `ProfileService.set_value` / `clear_value` with the signed-in person as actor; never a direct claim or profile write | **Built** |
| One pair of endpoints serves every `SALES` field (fields are data, D6) | `evidence/{controllers,views}/profile_field.py`, by `field_key` | **Built** |
| Researched, derived and system fields cannot be written here; Sales Owner stays `Company.owner` (L15) | 403 for any non-`SALES` field, 409 pointing to `companies/company/update` for `internal.sales_owner` | **Built** |
| Values validated against the dictionary row; null is not a value | `validate_field_value` (400), serializer refuses null | **Built** |
| History kept: a new value supersedes, a clear is recorded, nothing is deleted | `EvidenceIntake` supersession; `evidence/claim/get_all` shows every entry with its author | **Built** |
| Edit right: the company's creator, its sales owner, a MANAGER or an ADMIN (same as S9 company edits) | `companies/access.assert_can_edit`, checked before any hint about the field or value | **Built** (my reading of the S9 owner decision; owner to confirm) |
| The value is never logged | view logs ids and the field key only; activity log has field names | **Built**, tested |

## 8. S11 notes API (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Notes CRUD: `notes-actions/note/{create,update,delete,get,get_all}/`, filters `company_id`, `note_type`, `verification_status`, `contact_id` | `notes_actions/{controllers,views}/note.py`, `Note.get/get_all` | **Built**; also `action_id`, `about_claim_id`, `parent_note_id`, `created_by_id`, `top_level_only` |
| A note is `USER_PROVIDED` by default; `VERIFIED` only with a linked `VERIFIED` claim, never by a flag; `CONFLICTING` allowed and visible | `Note.create/update` (guard re-checked after the links change); a person may choose USER_PROVIDED, CONFLICTING or VERIFIED, never INFERRED or UNVERIFIED | **Built**, tested |
| Writing a note never creates or edits a claim | claims are only linked (`evidence_claim_ids`, `about_claim_id`); a test compares the claim before and after | **Built** |
| Threads: one level of replies | `parent_note_id`, `replyCount`, `top_level_only`; a note with replies cannot be deleted (409) | **Built** (the delete rule is my choice) |
| Claim linking: same company, only claims the author may see | `Note._link_claims`; restricted claims and claims of deactivated companies cannot be linked | **Built** |
| A note is editable only by its author (D2); admins included | `Note._assert_author` | **Built** |
| A contact or action from another company cannot be attached | `Note.check_relations` (409); missing ids are field errors (400) | **Built** |
| The body is personal data: never in logs or the activity log | views log ids and field names; tests check both | **Built** |
| Soft-deleted notes disappear from lists but remain for audit; notes of deactivated companies are hidden | `Note._visible` | **Built** |
| Internal notes never appear in evidence endpoints | a test reads claims, profile, conflicts and the company with a note present | **Built** |

## 9. S12 actions API (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Actions CRUD: `notes-actions/action/{create,update,delete,get,get_all,count}/` and `action/update_status/` | `notes_actions/{controllers,views}/action.py`, `Action.get/get_all/count` | **Built** |
| Filters: `assigned_to` (`me` allowed), `status`, `priority`, `action_type`, `channel`, `outcome`, `company_id`, `contact_id`, `due` (`overdue`, `today`, `this_week`), `due_from` / `due_to` as ISO 8601 | `GetAllActionsSerializer`; `due` looks at open and in-progress actions, the range at every status | **Built**, boundaries tested with a frozen clock |
| Allowed transitions only; DRAFT to OPEN needs assignee and due time; DONE needs an outcome and stamps `completed_at`; reopen needs a reason | `Action.transition` behind `update_status`; every source-target pair tested | **Built** |
| "Log activity" creates an Action directly in DONE (one table) | `create` with `status: DONE` calls `Action.log_activity` | **Built** |
| "Overdue" is derived, never stored | annotation on read (`isOverdue`), the `count` endpoint returns the overdue total | **Built**, no column |
| An action is editable by its creator, its assignee, a MANAGER or an ADMIN (D2) | `Action._assert_can_change` on update, status change and delete | **Built** |
| The contact must belong to the same company; a wrong id is a field error | `Action.check_contact_belongs_to_company`, `_check_related_exist` | **Built** |
| Nothing is sent and no replies are tracked; an action with a message is a draft | no sending code exists; the description says so | **Built** |
| Personal data (subject, message, outcome note) never in logs or the activity log | views log ids, types and field names; tests check both | **Built** |
| Origin, source suggestion and creator are never set by a client | request serializers do not declare them | **Built** |

**Bug found while testing S12 and fixed (in the S11 notes API too):** a note or action whose company had been deactivated could still be changed (the write went through, then the re-read failed with a 500) or deleted. `Note._get_active` and `Action._get_active` now require an active company, so those requests are a 404; regression tests cover notes and actions.

## 10. S13 suggestions (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| Suggestions are created only by an internal `SuggestionIntake` behind a `SuggestionSource` interface, writing only `ActionSuggestion`; no create or update over HTTP | `notes_actions/services/{suggestion_source,suggestion_intake}.py`; the API has `get`, `get_all`, `accept`, `dismiss` only | **Built**; no real source exists yet (providers and agents are a later phase) |
| Identity gate: `identity_confidence` null or below `IDENTITY_CONFIDENCE_THRESHOLD` (95) turns a non-gap suggestion into a `RESEARCH_GAP` ("resolve identity first"); an explicit `override_reason` keeps the original type and stores the reason | `SuggestionIntake._apply_rules`, threshold from `Configurations` | **Built**, boundary tested at 94/95 |
| A suggestion that cannot cite evidence is stored as a `RESEARCH_GAP`; an identity override does not excuse missing evidence | same | **Built** |
| Dedupe on `(company, dedupe_key)`: re-running does not duplicate and does not change the stored one | early return, DB unique constraint and race handler | **Built** |
| Everything stored is `INFERRED`; never presented as confirmed buyer intent; responses are labelled "Recommendation" and carry `evidenceSourceCategoryCount` | `SuggestionUtils`, view | **Built** |
| Low-confidence suggestions are never hidden; `min_confidence` is the user's filter; filters `company_id`, `state`, `suggestion_type`, `verification_status` | `ActionSuggestion.get_all` | **Built** |
| Accept ("Use suggestion") creates exactly one Action in one transaction (DRAFT unless an assignee and a due time are known), sets provenance, owned by the accepting user; cannot be done twice (state check, DB OneToOne); later edits never touch the suggestion | `ActionSuggestion.accept`, `Action.create_from_suggestion` | **Built** |
| Dismiss records who, when and why; a reason is required | `ActionSuggestion.dismiss` | **Built** |
| No code path lets system or AI input create or modify an Action or a Note | the intake test blocks `save` on Action, Note, EvidenceClaim and ProfileField while it runs, and checks the module imports none of them | **Built** |
| A contact from another company cannot be attached to a suggestion | `SuggestionIntake._check_contact` | **Built** |
| Suggestion text and decision reasons never in logs or the activity log | views log ids only; tests check both | **Built** |

**Bug fixed on the way (shared code):** the list serializers treated a filter value of `0` as "not sent", so `min_confidence=0` was ignored; zero is now a real value.

## 11. S14 timeline and engagement summary (2026-10-31)

| Requirement | Where | Status |
|---|---|---|
| `timeline/get_all?company_id=&contact_id=`: merged, time-ordered notes, actions and suggestion decisions | `notes_actions/services/timeline.py`, `TimelineView` | **Built**; needs a company or a contact; also `kind`, `from_date` / `to_date`, `sort_order` |
| `engagement/get?company_id=`: computed from manual records, never stored, returns the source row ids, tagged with the dictionary key once approved | `notes_actions/services/engagement.py` (`EngagementSummary`) | **Built**: the 20 `internal.*` DERIVED fields |
| No endpoint can write the engagement values | GET only; profile writes for the DERIVED keys are refused (S10b); no table stores them; tests prove all three | **Built** |
| The values change when the underlying actions and notes change | recomputed on every read; a test edits, finishes, reopens and deletes an action | **Built** |
| Query-count checks, no N+1 | engagement: 4 queries whatever the history; timeline: 3 counts + 3 page reads whatever the history or the page; tests compare small and large histories and first and deep pages | **Built** |
| Derived, not duplicated: engagement fields are computed from actions and notes | no column or table holds them | **Built** |

Rules chosen for each engagement field (my reading of Section 9.3, owner to confirm): outreach is a DONE action with a channel; first and last contact, the attempts, and the response, sentiment and per-channel status come from those (an outcome of NOT_APPLICABLE is not a response; the sentiment is the one recorded on the same action as the response); the meeting is the OPEN, IN_PROGRESS or DONE meeting action with the latest date (held date if done, due date otherwise); requirement, objection and sample feedback are the latest note of that type; a sample counts as requested after a REQUESTED_SAMPLE outcome or a sent sample, and as sent after a DONE SEND_SAMPLE action; a quotation is sent after a DONE SEND_QUOTATION action and its value is the latest one with a value; the next follow-up is the earliest OPEN or IN_PROGRESS action with a due time (overdue ones included).
