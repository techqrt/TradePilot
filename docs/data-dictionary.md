# Data dictionary, design locks and sign-offs

Design lock (slice S1). Status: **proposed, not built, nothing approved.** Companion files: [erd.md](erd.md), [tables.md](tables.md), [traceability.md](traceability.md), and the draft at `tradepilot_apps/dictionary/data/field_dictionary_draft.csv`.

## 1. How the profile fields live

The profile fields are rows, never columns.

| Layer | Table | Role |
|---|---|---|
| Dictionary | `field_definition` | What a field is: key, label, module, type, cardinality, owner, thresholds. Adding, renaming or regrouping a field is a data change, not a migration. |
| Observations | `evidence_claim` | Every value ever seen, with source, evidence, confidence and status. Append-only. |
| Current view | `profile_field` | One row per company and field, rebuildable from claims. An absent row means not researched. |

**Ownership** (`owner_type`) decides who may write:

| Owner | Who writes | Stored in `profile_field`? |
|---|---|---|
| `RESEARCH` | the system (evidence intake) or a person; a person's write becomes a `USER_PROVIDED` claim | yes |
| `SALES` | people only; any system or AI writer is rejected | yes |
| `DERIVED` | nobody; computed on read from actions, notes, scores or runs | no |
| `SYSTEM` | the system only (identifiers) | no |

**Cardinality rule (lock L10).** `ONE`: if non-superseded claims hold different normalised values, they share an `OPEN` `conflict_set`, the profile field is `CONFLICTING`, and a human resolves it. `MANY`: each claim carries one element and the profile value is the union of non-superseded claims; there is no conflict, and a wrong element is removed by superseding its claim.

**Field keys.** `<namespace>.<snake_case_label>`, for example `identity.website_domain`. The namespace is a naming prefix chosen at draft time from the proposed module. It is **not** updated when a field is later moved to another module, so keys stay stable (otherwise regrouping would rename keys, which would break the "data change only" promise).

## 2. The draft dictionary

`tradepilot_apps/dictionary/data/field_dictionary_draft.csv` has **177 rows**: the 144 fields of the UI schema screen (`reference-html/js/app.js`, the `groups` object: 10 groups) plus `events.recent_trade_fairs` (2026-11-24, the TRADE_FAIR research step) and `people.public_staff_contacts` (2026-11-24, staff lists on the company's own site; personal data) plus five GLEIF fields (2026-12-03: `identity.legal_name`, `identity.lei`, `identity.legal_entity_candidates`, `identity.direct_parent_company`, `identity.ultimate_parent_company`) and fourteen more for the GLEIF record (`identity.legal_address` to `identity.subsidiaries`) and twelve Apollo fields (`company.industry` to `people.apollo_contacts`; the last is personal data). Every row in the file is `dictionary_status = DRAFT`. Nothing is approved and nothing here is a business decision.

Columns: `field_key`, `label`, `module`, `ui_group`, `data_type`, `cardinality`, `enum_values`, `owner_type`, `allow_user_entry`, `dictionary_status`, `notes`. The prompt's Section 8.4 lists the same columns without `enum_values`; it is added because an `ENUM` row is meaningless without its values, and the loader would otherwise have to guess.

`notes` tags: `typed:` the value also lives in a typed column; `backed by Contact` the value overlaps the `contact` table; `derived:` how it is computed; `recommendation` system-written and shown as a suggestion; `rule:` an evidence rule applies; `flag:` the UI label or value list is unclear and needs a business answer (19 rows).

### Ownership by UI group

| UI group | Fields | RESEARCH | SALES | DERIVED | SYSTEM |
|---|---|---|---|---|---|
| Basic Company Details | 45 | 44 | 0 | 0 | 1 |
| Contact & Decision Makers | 24 | 23 | 0 | 1 | 0 |
| Market, Products & Commercial Profile | 20 | 20 | 0 | 0 | 0 |
| Research & Intelligence | 13 | 8 | 0 | 5 | 0 |
| Opportunity & Product Fit | 14 | 14 | 0 | 0 | 0 |
| Sales Strategy & Recommendations | 20 | 13 | 0 | 7 | 0 |
| Outreach & Engagement | 15 | 6 | 0 | 9 | 0 |
| Meetings, Samples & Quotation | 12 | 0 | 1 | 11 | 0 |
| Opportunity Pipeline & Order | 9 | 0 | 9 | 0 | 0 |
| Overall Account & Buying Scores | 3 | 0 | 0 | 3 | 0 |
| **Total** | **177** | **130** | **10** | **36** | **1** |

How this follows the prompt (Section 8.4 and 14.2):

- The ten `SALES` fields are the pipeline group (Sales Owner, Opportunity Stage, Opportunity Value, Opportunity Probability, Expected Order Date, PO Status, First Order Value, Repeat Order Potential, Customer Status) and Negotiation Status.
- The engagement values that can be computed from actions and notes (first and last contact, attempts, channel statuses, response, meeting, requirement, samples, quotation, objection, next follow-up and next action) are `DERIVED`. This is what makes "sales-owned follow-up fields stay manual" hold: a person logs an action, the profile never stores a second copy.
- Best email and WhatsApp day and time and the outreach templates are `RESEARCH` recommendations (not `SALES`, although the UI labels them "Team / CRM" through a keyword regex), and surface as `ActionSuggestion` rows.
- The three overall scores are `DERIVED`.
- **Beyond the prompt's rule** (the agent's proposal, needs sign-off S-2): the six score fields in "Sales Strategy", Lead Score, Prospect Potential, Sales Priority, Research Confidence, Last Researched Date and Research Status are also `DERIVED`, because they are computed from scores or runs rather than researched; Decision-Maker Verification is `DERIVED` because it duplicates the five verification statuses; Client ID is `SYSTEM`.
- 76 fields allow user entry. Recommendation and estimate fields do not, because those are system output that a person would rather write as a note or action.

### Modules (proposal)

Counts per proposed module: Identity 2, Company profile 9, Geographic footprint 1, Product category 4, **Product assortment (deep) 0**, Sourcing 4, Import and trade 1, Sales channels 7, Brand and marketing 5, People 25, Digital presence 3, Events and triggers 4, Competition 2, Internal relationship 31, Opportunity and recommendation 46.

The 144 fields barely cover Product assortment (none), Import and trade, Geographic footprint, Competition and Digital presence. That is expected: the scope calls for 180 to 200 fields, and the missing 36 to 56 are not in any source document we have. They are **not invented here.** Module 14 (Internal relationship) holds 31 mostly derived fields; Module 15 (Opportunity and recommendation) holds 46 mostly recommendations and scores.

## 3. Design locks (decisions found while specifying the tables)

L16 and L17 are decisions the owner made after the first draft; the others are findings.

These change or complete Section 8 of the master prompt. Each has a recommendation; "needs OK" means the slice that builds it waits for the owner.

| # | Finding | Recommendation | Slice | Needs OK |
|---|---|---|---|---|
| L1 | `evidence_claim.source_type` must equal `source.source_type`, but a CHECK cannot look at another table. | Enforce in `EvidenceIntake.add_claim` and `EvidenceClaim.save`, with a test. A database trigger is optional later. | S4 | **confirmed by owner** |
| L2 | Several "constraints" in Section 8.5 span rows or tables and cannot be CHECKs (list in section 4). | Enforce in named services and model `clean`, one test each. Everything that can be a CHECK or partial unique is one. | S3 to S7 | no |
| L3 | `field_key` is "unique", yet "an approved row is not edited; a change creates a new version". Both cannot hold. | Unique `(field_key, version)`, plus at most one `APPROVED` and at most one `DRAFT` row per key (two partial uniques, refined in S4 so the approved version keeps serving while its next version is a draft). Approving the new version deprecates the old, moves the profile rows and open conflicts, and leaves claims pinned to their version. | S4 | **confirmed by owner** |
| L4 | A partial unique that includes a nullable column does not stop duplicates when it is NULL (PostgreSQL treats NULLs as distinct). This hits `research_gap` (`field_definition` null) and `product_opportunity` (`research_run` null). | Two partial uniques for each, as written in tables.md. Avoids needing PostgreSQL 15 `nulls_distinct`. | S5, S6 | no |
| L5 | `action.assigned_to` is shown as required, but `suggestion/accept` creates a `DRAFT` when no assignee is given, and `DRAFT`→`CANCELLED` needs none. | `assigned_to` nullable, with checks: required unless `DRAFT` or `CANCELLED`; `OPEN` needs `due_at`. | S7 | **built in S7** (checks `action_assignee_when_active`, `action_open_has_due_date`) |
| L6 | `contact` unique `(company, email)` would let a soft-deleted contact block re-adding the same address; emails differ by case. | Partial unique on `(company, Lower(email))` where email is set and the contact is active. | S3 | no |
| L7 | Section 8.5 names an access path "company by normalized name", but `company` has no such column (only `company_alias.normalized_value`). | Add `company.normalized_name`, indexed, system-set. This relaxes "only these typed columns live on Company" by one derived column. | S3 | **decided: add it** (owner, 2026-10-29) |
| L8 | Claims are "append-only" yet must gain `superseded_by` and `conflict_set` after insertion. A claim with no source cannot be `CONFLICTING` (status cap). | Only those two columns may change after insert (enforced in `save`). A claim never carries status `CONFLICTING`; conflict lives on the set and on `profile_field`. | S4 | **confirmed by owner** |
| L9 | Section 5.2 says `VERIFIED` needs "supporting evidence **or** a source URL plus a verified date"; Section 8.3 needs evidence **and** date **and** a source (or `INTERNAL_CRM`). | Use the stricter 8.3 rule. It is a CHECK and implies the 5.2 rule. | S4 | no |
| L10 | Competing values for a `MANY` field (a list) are not conflicts. | Rule in section 1 above. | S4 | **confirmed by owner** |
| L11 | Section 5.9 and the test list say users "without access to the company" are blocked; Section 9.5 says any authenticated user reads all active companies. No per-company access model exists. | Treat "no access" as unauthenticated, inactive user, or inactive company until the owner defines per-company access (for example by `Company.owner`). See sign-off S-13. | S9, S11 | **decided: all signed-in users see all companies** (owner, 2026-10-29) |
| L12 | Small gaps: five tables have no named primary key; `action_suggestion` needs `override_reason` (Section 9.2 says it "is stored" but gives no column); three shared enums are missing; `activity_log` needs the request id. | Names in tables.md: `company_legal_entity_id`, `legal_entity_relationship_id`, `opportunity_score_component_id`, `provider_config_id`; `action_suggestion.override_reason`; enums `ProviderCode`, `QueryOutcome`, `Priority`; `activity_log.request_id`. | S3 to S7 | no |
| L13 | Django admin needs `is_staff`; a full `PermissionsMixin` adds group and permission tables that roles replace. | `AbstractBaseUser` only; `is_staff` is a property for `ADMIN`. | S2 | no |
| L14 | PMS's activity log writes full old and new values on update (it only applies `include_fields` to create and delete snapshots). That would put note bodies and contact emails in `details`, against Section 5.9. Also `model` is 20 characters and `log_id` 32-bit. | Log field names and ids only, never values for the sensitive columns listed in tables.md; widen the columns; add `request_id`. Needs a proper allow-list per model, not PMS's snapshot code. | S7 | **built in S7**: `details` holds only the row id and field names, by construction (no value is ever read into it), so no per-model allow-list is needed; tests prove it for note bodies, contact emails and phones, passwords |
| L15 | `Sales Owner` appears both as a `SALES` dictionary field (Section 8.4 item 4) and as `Company.owner` (Section 8.3). Two stores would drift. | The dictionary row exists for UI parity, owner `SALES`, and is served from `Company.owner`; no `profile_field` row is ever written for it. | S4, S10 | **built as recommended (guard in `evidence/services/guards.py`); confirmed by owner; `profile/get` serves it from `Company.owner` (S10)** |
| L16 | Owner request: every table must track its dates. The prompt put timestamps on only some tables (`ProfileField` had `updated_at` only, claims and logs had `created_at` only). | `created_at` and `updated_at` on **every** table via `TimestampedModel`; a guard test fails when a model lacks them. `evidence_claim.updated_at` moves only when `superseded_by` or `conflict_set` is set; immutable tables keep both equal. `activity_log.created_on` is renamed `created_at`. Bulk `update()` must set `updated_at`. | S2 to S7 | decided by owner |
| L17 | Owner request: develop on SQLite 3, run PostgreSQL on the server, switch by environment. This reverses the S0 note "never SQLite". | `DB_ENGINE` (default `sqlite3`) selects the engine; the five `DB_*` values are required only for `postgresql`. Portability rules are in tables.md. The constructs in this design were run on SQLite 3.45 (31 cases pass); PostgreSQL is untested until a server exists, so the first deploy must run `migrate` and the full suite on an empty PostgreSQL database. | S0 done; every slice | decided by owner |
| L18 | Built in S2. Section 7 forbids storing a token in the database, but simplejwt's blacklist app stores the whole refresh token string (`OutstandingToken.token`). | Own table `refresh_token` that stores only the token id (`jti`) and revocation time; `TrackedRefreshToken` checks it. Refresh tokens are single use (rotation) and logout revokes one. Access tokens are stateless and live 15 to 60 minutes (default 30), so a logged-out access token works until it expires; a deactivated user is cut off at once because every request loads the user. | S2 | done |
| L19 | Built in S2. Rate limits and proxy handling are not in the brief. | Login is limited to 10 a minute per address and 5 a minute per account (assumption, in `settings.py`). `NUM_PROXIES = 0` so a forged `X-Forwarded-For` cannot dodge the address limit; behind a reverse proxy it must be set to the proxy count. Limits live in the process cache (local memory), so with several server processes they are per process until a shared cache is configured. | S2, deployment | yes, with S-12 |
| L20 | Owner request after S2: the API list in the prompt had no way to create users or change a password. | Added `POST auth/user/create/` (ADMIN only, role defaults to SALES, initial password checked by the four validators, 409 on a duplicate email) and `PUT auth/user/update_password/` (self only, needs the current password, throttled 5 a minute per user, signs out every session and returns a fresh pair for the current one). `CHECK_REVOKE_TOKEN` makes access tokens issued before a password change stop working at once; the cost is that each token carries a hash of the stored password hash. Not built: an admin reset of another user's password (use the admin site), user list/update/deactivate endpoints, forgot-password by email (no email sending exists). | S2 | done |
| L21 | The prompt builds `companies` (S3) before `evidence` (S4), but every evidence-backed table links to `evidence_claim`, which itself needs the dictionary, intake and research tables (S4, S5). | **Decided by owner (2026-10-29): defer the link.** S3 builds the company tables with `EvidenceBackedModel` minus its `evidence_claims` field; S4 adds the field to the base and an `AddField` migration for each affected table. The slice order is unchanged. S3 tests therefore do not cover claim links; S4 adds those tests. | S3, S4 | decided |
| L22 | Owner request: a public register endpoint where the person picks any role. Letting an anonymous caller become ADMIN at once would expose every company, contact and note (personal data) and the ADMIN-only approvals. | **Decided by owner (2026-10-29): any role may be requested, but the account is created inactive and cannot sign in until an ADMIN activates it** (admin site, action "Activate selected users"; the requested role is kept and can be edited first). `POST auth/register/` returns the same 202 and message whether or not the email already exists and never changes an existing account (no account enumeration; the password is hashed in both paths so timing does not leak it either). Limited to 5 registrations an hour per address (assumption). A pending account is indistinguishable from a wrong password at login. Not built: an API to list or activate pending registrations (admin site only), email confirmation (nothing here sends email). | S2 | done; rate is an assumption **Changed by owner 2026-12-04:** any role may still be requested, but the account is stored as SALES; the requested role is only logged and the activating ADMIN chooses the role. |
| L23 | Found in S3. Only notes and company relationships had a stated rule for `VERIFIED`, yet every evidence-backed table could be saved as `VERIFIED` by a flag. | Generic guard in `EvidenceBackedModel`: a row can be saved as `VERIFIED` only if it has a linked claim that is itself `VERIFIED` (`linked_claims()`); `clean()` turns the refusal into a form error. Before S4 there is no claim link, so nothing can be `VERIFIED`; to promote a row, create it, link claims, then set the status. `CompanyRelationship` adds the physical-store rule on top. Bulk `update()` bypasses it, as it bypasses all model rules. | S3, S4 | done |
| L24 | Found in S4. "Never mark the draft dictionary APPROVED yourself" needs proof that a person did: the first design had no column for it. | `field_definition.approved_by` and `approved_at`, with a CHECK that `APPROVED` has both. `FieldDefinition.approve` accepts only an active ADMIN. The loader has no user, so it cannot approve. | S4 | done |
| L25 | Found in S4. A `USER_ENTRY` claim had no author, so "this person said so" and "a different person said something else" could not be told apart; and a person clearing a field had no way to leave an empty value. | `evidence_claim.entered_by` (required for `USER_ENTRY`, by CHECK); `evidence_claim.value` is nullable, only allowed for a `USER_ENTRY` claim (a person clearing a sales-owned field). Claims never carry status `CONFLICTING` (CHECK, lock L8). | S4 | done |
| L26 | Decisions the prompt left open, taken in S4 (rules in section 7 below). | Supersession rules, conflict grouping, what counts as an independent source category, how a profile status is derived, what the "VERIFIED needs N categories" fallback is. | S4 | **confirmed by owner** |
| L27 | S4 needed the targets of three claim links. | Built the minimal `import_batch`, `intake_record`, `research_run`, `research_question` (owner decision, 2026-10-29). `source_query`, `research_gap`, `provider_config`, `provider_call_log` were built in S5. | S4, S5 | decided |

## 4. Rules a CHECK cannot express (service-enforced, each needs a test)

| Rule | Where it is enforced |
|---|---|
| `evidence_claim.source_type` equals `source.source_type` (L1) | `EvidenceClaim.save` (**built in S4**) |
| Only `superseded_by` and `conflict_set` change after a claim is inserted (L8) | `EvidenceClaim.save` (**built in S4**) |
| `ProfileField` status is `CONFLICTING` while an `OPEN` conflict exists; `VERIFIED` needs the field's `min_source_categories` distinct source categories | `ProfileService.refresh` (**built in S4**) |
| `SALES` definitions reject non-human writers; `DERIVED` definitions reject all writes | `evidence/services/guards.assert_writable`, used by `EvidenceIntake.add_claim` and `ProfileService` (**built in S4**) |
| A `PHYSICAL_STORE` or `BOTH` company relationship is `VERIFIED` only with a linked `VERIFIED` `PHYSICAL_STORE` claim | `CompanyRelationship.check_verified_has_evidence` (built in S3, tested with a stand-in claim relation; live from S4) |
| Any evidence-backed row is `VERIFIED` only with a linked `VERIFIED` claim (L23) | `EvidenceBackedModel.check_verified_has_evidence` (built in S3) |
| A note is `VERIFIED` only with a linked `VERIFIED` claim; replies go one level deep | `NoteService` (S11) |
| A contact belongs to the same company as the note, action or suggestion that uses it | note, action and suggestion services |
| An action's status transitions, reopen reason, `completed_at` handling | `ActionService.update_status` (S12) |
| Identity gate and the stored `override_reason` | `SuggestionIntake` (S13) |
| `ScoringConfig.weights` has one entry per dimension and sums to 100 before `ACTIVE` | `ScoringConfig.clean` |
| An overall score has at least one component row | `OpportunityScore` creation service |
| `OpportunityScore` is immutable; research question parent is in the same run | `save()` guards |
| A research run cannot start without a configured budget | orchestrator (later phase), `max_source_queries` has no default |
| `updated_at` is refreshed on every write, including bulk updates | model `save()`, static `update` methods; guard test on every model |

## 5. Sign-offs the business must give

Nothing below has an answer in the documents. The build does not guess; each has a safe default of "unset, so the feature refuses to act".

| # | Sign-off | Why it matters | Blocks |
|---|---|---|---|
| S-1 | **Dictionary approval**: the module mapping of all 144 fields, the open 144 vs 180 to 200 question, and any new fields (Product assortment has none). | `APPROVED` is set by a person only. | profile reads in production | **Status: closed 2026-11-24: all 146 rows approved as drafted; the 180 to 200 gap is filled later by new rows.**
| S-2 | **Ownership per field**, especially the 36 `DERIVED` rows, the 10 `SALES` rows, and the beyond-the-prompt proposals in section 2. | A wrong `SALES` or `DERIVED` mark changes who may write. | S4 loader review | **Status: closed 2026-11-24: ownership accepted as drafted.**
| S-3 | **`required_confidence` and `is_required_for_stop` per field.** Only identity at 95 is defined. | Research stop rules. | orchestrator | **Status: closed 2026-11-24: `required_confidence` empty, `is_required_for_stop` false.**
| S-4 | **`min_source_categories`**: business model is 3 "where available"; every other field is undefined. | `VERIFIED` is refused below it. | S4 values | **Status: closed 2026-11-24: 1 everywhere, 3 for business model.**
| S-5 | **Scoring**: weights, formula, minimum data per component, priority-tier thresholds; and the dimension mismatch (the UI's six scores and three overall scores are not the 11 mandated dimensions). | No `ScoringConfig` is ever seeded `ACTIVE`; no score exists until this is agreed. | scoring engine | **Status 2026-11-24: dimension set decided (the 11); a placeholder DRAFT config v1 exists, see `docs/scoring-review.md`; weights, minimum and tiers still need real business numbers.**
| S-6 | **People fields**: 16 dictionary fields (executive, buying roles, seniority, influence, other decision makers and similar) overlap the `contact` table. Keep both, or make them `DERIVED` from `contact`? | Two stores for the same fact drift. | S4, S10 |
| S-7 | Phone 1 to 3 and Email 1 to 3: keep six fields or one `MANY` field each? | Shape of the contact points. | S4 |
| S-8 | Buying Trigger overlaps Evidence of Buying Trigger and `business_event.is_buying_trigger`. Which is the source? | Duplicate facts. | S4 |
| S-9 | Sales Owner: confirm it is served from `Company.owner` only (L15). | | S4, S9 |
| S-10 | **Value lists** for the 19 `flag:` rows (business type, distribution model, e-commerce presence, opportunity stage, PO status, customer status, negotiation status and others), and the banding for company size and revenue. | `ENUM` rows need their values. | S4 |
| S-11 | **Provider access, quotas and capabilities** for the LLM with web search, Apollo and GLEIF. | `provider_config` ships all disabled and unverified. | connectors |
| S-12 | **Performance targets, coverage targets, deployment, SLOs, `MAX_SOURCE_QUERIES_PER_RUN`, the target PostgreSQL version and the date the server arrives.** | Undefined in the brief; none assumed. | orchestrator, deployment |
| S-13 | ~~Access model~~ **Decided (L11):** all signed-in active users see all active companies (Section 9.5). "No access" means signed out, inactive user or inactive company. Revisit only if the business asks for per-company access. | | closed |
| S-14 | **Draft ambiguities**: what "Status" and "Existing Prospect LinkedIn" mean; whether Prospect Potential is a score or a rating. | Labels are unclear in the UI. | S4 |

## 6. Not decided here

- The 36 to 56 fields beyond the UI's 144.
- Any score, weight, threshold or enum value list that is not stated in a source document.
- Whether any field is `APPROVED`. The loader (S4) refuses to mark rows `APPROVED` and refuses to alter an `APPROVED` row without `--new-version`.

## 7. How a profile value is built (decided in S4, lock L26)

These rules are implemented in `evidence/services/` and tested. They are choices the prompt did not make; each is easy to change in one place.

**Who may write a field** (`guards.assert_writable`): `SALES` only a person; `DERIVED` and `SYSTEM` nobody; the one column-backed field (`internal.sales_owner`, lock L15) nobody, because it lives on `Company.owner`; a `DEPRECATED` version nobody; a person only where `allow_user_entry` is true. Writes by AI code go through the same path as the system's and are refused the same way.

**Values are checked first** (`dictionary/value_validation.py`): text length, numbers, decimals, booleans, ISO dates and timezone-aware datetimes, `ENUM` against `enum_values` (the error lists the allowed values), URL, email, phone, ISO country and currency codes, lists. `None` is never a value.

**What counts as the same answer** (`comparison.py`): case, extra spaces, list order and `5` versus `5.0` are ignored.

**Supersession** (a correction replaces, it never overwrites; the old claim stays):
- `supersedes=<claim>` names the claim being corrected (it must be a current claim of the same company and field).
- A new claim from the **same source** replaces that source's earlier claim on a one-value field.
- A person's new answer replaces **their own** earlier answer on a researched field; another person's different answer is a conflict.
- On a sales-owned field the **latest manual entry is the value** (history stays).
- On a list field only the same element from the same source is replaced; to remove a wrong element, add the right one with `supersedes=`.

**Conflicts** (one-value fields only): when the current claims hold more than one distinct answer, all of them join the field's single `OPEN` conflict set (created if needed). The profile shows `CONFLICTING` with no value. A conflict ends only when a person resolves it (choose a claim, with a note) or accepts it as unresolved (with a note); it does not close by itself, even if a later correction removes the difference. A claim that lost a resolved conflict stays visible but no longer speaks for the field. New evidence that disagrees with a resolved or accepted answer opens a fresh conflict. List fields never conflict.

**Profile status** from the claims that speak for the field: the strongest claim wins (`VERIFIED` over `USER_PROVIDED` over `INFERRED` over `UNVERIFIED`, then higher confidence, then newest). A list is as strong as its **weakest** element. `VERIFIED` additionally needs `min_source_categories` distinct source categories among the `VERIFIED` claims, **not counting** a person's own entry (`USER_ENTRY`) or the internal CRM, which are not independent sources. Short of that the field falls back to the best other status among its claims, or `UNVERIFIED` if every claim is verified but too narrow. A listing alone therefore never concludes what a company is.

**Rebuild:** `ProfileService.rebuild(company)` recreates every profile row from the claims and gives the same result (tested). A row with no claim behind it is removed: absent means not researched.

**Who resolves (owner decision, S4 review):** only a MANAGER or an ADMIN, enforced in `ConflictSet._decide`; SALES users can see conflicts but not decide them. **Where:** the admin site now (`Conflict sets` list, `Decide` link, a form with a claim choice or 'accept as unresolved' plus a required note; the admin site itself is ADMIN-only) and an API endpoint in S10 (not built; it must call the same two service methods).

**Not built:** the conflict-resolution API endpoint and the read APIs (S10).

## 8. Change after approval: version 2 of 27 rows (L4, 2026-12-09, owner approved the plan)

Approved rows never change, so this is a new DRAFT version of 27 rows, loaded with `load_field_dictionary --new-version`. **It takes effect only when an ADMIN approves the rows in the admin site.** Until then the approved version 1 applies.

- **21 `opportunity.*` recommendation fields move from RESEARCH to SALES** (people write them through `profile/field/update`; research never filled them and no cited source exists for them). Moved: likely buying need, product selection, sales thesis, why us, sales angle, objections, offer, MOQ, sample strategy, outreach channel and sequence, next best action, best email and WhatsApp days and times, both outreach templates, and the opportunity-fit fields that no agent reads. The exact list is the SALES rows of `opportunity.*` in the CSV.
- **Ten opportunity fields stay RESEARCH on purpose.** Six are filled by the news step from cited pages (timing, pain point, MOQ, order size, private label, OEM). Four are score inputs (annual purchase potential, product-customer fit, products we can supply, price position), and the scoring engine only reads researched fields (`test_no_input_is_a_derived_score_or_a_sales_field`).
- **Six fields now need 2 source categories** to become VERIFIED: business type, estimated annual revenue, legal name, LEI, registration number, decision-maker public email. **Side effect to know:** GLEIF is one category, so legal name, LEI and registration number stay below VERIFIED until a second category agrees (the value itself is still stored). There is no employee-count field in the dictionary, so none was changed.
- No claims existed on the 21 moved fields in the local database.

## 9. Change after approval: version 3 of 3 rows (pending #5, 2026-12-10, owner chose the recommended answer)

`identity.legal_name`, `identity.lei` and `identity.registration_number` go back to **1 source category**. GLEIF is the official LEI registry and usually the only source of these facts, so with 2 a manager confirming a GLEIF claim (`evidence/claim/verify/`) could never make the field VERIFIED. Business type, estimated annual revenue and decision-maker public email keep 2; business model keeps 3. Loaded with `load_field_dictionary --new-version` as DRAFT version 3; it takes effect when an ADMIN approves the three rows.

## 10. Score fields follow the 11 mandated dimensions (pending #10, 2026-12-10, owner approved)

- **Filled on the profile, never stored** (`ProfileRead._derived_values`, `verificationStatus` INFERRED, null when unknown): `opportunity.opportunity_score` (overall), `opportunity.sales_priority` (tier), `opportunity.account_fit_score` (COMPANY_FIT), `opportunity.product_fit_score` (PRODUCT_FIT), `opportunity.buying_signal_score` (GROWTH_TRIGGER), `opportunity.decision_maker_accessibility_score` (DECISION_MAKER_ACCESS), `opportunity.research_confidence` (DATA_EVIDENCE_CONFIDENCE), all from the current score (latest manual, else latest system); `opportunity.last_researched_date` and `opportunity.research_status` from the latest research run that was not cancelled.
- **Retired** (no mandated dimension, or a duplicate): `opportunity.volume_potential_score`, `strategic_value_score`, `buying_intent_score`, `lead_score`, `ideal_customer_fit_score`, `prospect_potential`. Their CSV rows stay in place with `dictionary_status = DEPRECATED` (the loader skips such rows; every other row keeps its line number, which is its `sort_order`). An ADMIN retires the approved rows with the admin action "Retire selected APPROVED rows".
- The other six dimensions have no profile field; read them as score components on `scoring/score/get/`.

