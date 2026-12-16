# TradePilot API contract

Written for: front-end developers (and anyone else) who build a client against the TradePilot backend.

This is the S16 deliverable. The live source of truth is the OpenAPI schema served at `/api/schema/` (Swagger UI at `/api/schema/swagger-ui/`, ReDoc at `/api/schema/redoc/`); they are open when `DEBUG` is on and otherwise need a bearer token. The endpoint reference in section 6 is **generated from that schema**; a test fails when this file is out of date, so what you read here matches the running code. Everything outside the generated part is written by hand.

Status of the backend: the endpoints under `/api/v1/` listed in section 6. The frontend lives outside this repository; the React project in the repository root is a read-only reference.

## 1. Conventions

**Base URL.** `http://127.0.0.1:8000/api/v1/` in development. Every path in this document is relative to the site root and starts with `/api/v1/`.

**Verbs.** One verb per route, PMS style: `GET` reads (`get`, `get_all`, `count`), `POST` creates, `PUT` changes (`update`, `update_status`, `accept`, `dismiss`, `resolve`, `clear`, `update_mapping`, `run`, `confirm`, `reject`, `lookup`, `merge`), `DELETE` removes. Any other verb on a route is `405`. Resources are not nested; you pass ids as query parameters (reads and deletes) or in the JSON body (creates and updates). The one exception is the file upload, which is sent as multipart form data.

**Naming.** Requests use `snake_case` (query parameters and JSON bodies). Responses use `camelCase`. Dates and times in responses are ISO 8601 strings in UTC.

**Envelope.** Every answer, success or failure, is JSON:

```json
{ "status": true,  "message": "...",  "data": { } }
{ "status": false, "message": "Validation error",  "error": [ { "display_name": ["This field is required."] } ] }
```

`message` is a short fixed sentence you may show; `error` is a list (field errors are objects keyed by request field name). A raw exception text is never sent; an unexpected failure is `500` with the message `Server Error`.

**Authentication.** `POST auth/login/` with `email` and `password` returns an access token (30 minutes) and a single-use refresh token (7 days). Send `Authorization: Bearer <access token>` on every other call. `POST auth/refresh/` returns a new pair and invalidates the old refresh token (re-using it is a `401`). Only five routes need no token: `auth/login/`, `auth/refresh/`, `auth/register/`, `auth/password/forgot/`, `auth/password/reset/`. A deactivated person is refused with `401` on the next call even with a valid token. A `401` carries a `WWW-Authenticate: Bearer` header.

**Access model.** Any signed-in person reads all active companies, contacts, notes, actions, suggestions and profiles. Writes follow these rules (a refused write is `403`):

| What | Who may change it |
|---|---|
| Create a company, contact, note, action | any signed-in user |
| Update a company | its creator, its sales owner, a MANAGER or an ADMIN |
| Delete a company | MANAGER or ADMIN |
| Preview or do a merge of two companies | MANAGER or ADMIN |
| Update a contact | its creator, the sales owner of its company, MANAGER, ADMIN; delete: its creator, MANAGER, ADMIN |
| Update or delete a note | its author only (not even an ADMIN) |
| Update, move or delete an action | its creator, its assignee, MANAGER, ADMIN |
| Accept or dismiss a suggestion | any signed-in user |
| Confirm, reject or look up a company's legal entity | the company's creator, its sales owner, MANAGER, ADMIN |
| Set or clear a sales-owned profile field | the company's creator, its sales owner, MANAGER, ADMIN |
| Decide or reopen an evidence conflict, confirm a claim against its source, verify a contact | MANAGER or ADMIN |
| Add evidence about a company, or close or reopen one of its research gaps | the company's creator, its sales owner, MANAGER, ADMIN |
| Start a research run on a company | the company's creator, its sales owner, MANAGER, ADMIN |
| Cancel a research run | the person who started it, the company's sales owner, MANAGER, ADMIN |
| Create a user | ADMIN |
| Upload a file of companies | any signed-in user |
| See, map, run or cancel an upload | the person who uploaded it, MANAGER, ADMIN |

**Status codes.**

| Code | Meaning |
|---|---|
| 200 | Success (reads, updates, deletes) |
| 201 | A record was created |
| 202 | `auth/register/`: the request was received (identical answer for a new and an existing email); `auth/password/forgot/`: the same answer whether or not the email has an account |
| 400 | The request is malformed or a value is invalid; `error` names the fields. Includes a page number past the last page and a column name that is not an API field |
| 401 | No token, a bad or expired token, a deactivated user, or wrong login credentials |
| 403 | Signed in but not allowed |
| 404 | The record does not exist, was deleted, or belongs to a deactivated company |
| 405 | Wrong verb for the route |
| 409 | A business rule or conflict: duplicate email, a merge of a company into itself, into or from one already merged, or while a research run is in progress, a status move that is not allowed, a change sent with an `expected_updated_at` that is out of date, a second accept of a suggestion, a delete that is blocked, a research run asked for while one is active, or while research cannot start (the message says why) |
| 429 | Too many attempts (login, register, change password, forgot password, reset password). The `Retry-After` header says how many seconds to wait |
| 500 | Unexpected failure (logged on the server) |
| 503 | An outside registry could not be asked right now (`legal_entity/lookup/`); try again later |

**Throttles.** Login: 10 a minute per address and 5 a minute per account. Register: 5 an hour per address. Change password: 5 a minute per user. The same limits protect `/admin/login/` (a web form, not part of this API).

**Lists.** Every `get_all` takes the same paging, sorting and filtering parameters and returns the same shape:

```json
{ "status": true, "message": "...", "data": {
  "data": [ ], "presentPage": 2, "totalPage": 3, "totalCount": 27,
  "nextPageUrl": "http://.../?page_num=3", "previousPageUrl": "http://.../?page_num=1" } }
```

- `nextPageUrl` and `previousPageUrl` are left out when there is no such page.
- `page_num` (default 1) and `limit` (default 10, at most 100). A page past the last is a `400`.
- `sort_by` and `sort_order` (`asc`, `desc`), `filter_key` with `filter_value` (equality), `search_key` (text search; what it searches is in each endpoint), `from_date` and `to_date` (`DD-MM-YY`, creation date, both days included).
- `sort_by`, `filter_key` and `values` take the **response** field names (camelCase, for example `displayName`). A name that is not an API field is a `400` "Unsupported column name"; passwords or joins through other tables can never be reached.
- `values` (comma separated response fields) trims a read to the fields you ask for, on `get` and `get_all`.
- Each list also has named filters for its resource (listed per endpoint below).
- Calendar ranges on actions use ISO 8601 (`due_from`, `due_to`).
- Names sort case-insensitively.

**Personal data.** Contact names, emails, phones, note bodies and action messages are readable by every signed-in user, exactly as listed in the access table. They are never written to server logs or to the activity log, which records only ids and field names.

**Nothing is sent.** An action's message is a draft a person sends elsewhere; the API does not email, call or message anyone.

## 2. Evidence and status vocabulary

Every researched or entered fact carries one of five statuses, always the same five:

| Status | Meaning |
|---|---|
| `VERIFIED` | Backed by evidence (quote and date) and, for fields that ask for it, by enough independent source categories (for example the business model wants three where available) |
| `USER_PROVIDED` | A person typed it. Never promoted to `VERIFIED` by a flag |
| `INFERRED` | Concluded from other facts. AI output is always `INFERRED` and always labelled a recommendation |
| `UNVERIFIED` | Found but not confirmed |
| `CONFLICTING` | Two sources disagree and no human has decided |

Rules a client should reflect:

- A fact the system does not know is **absent** (value `null`, status `null` in the profile), never a placeholder. Unknowns appear on the research gap list.
- `profile/get` returns **every** live dictionary field, researched or not, grouped by module. `claimCount`, `hasConflict`, `openGaps` and `hasRestrictedEvidence` tell the screen what to show.
- Claims are append-only: a newer claim supersedes an older one and the old one stays listed (`current_only=true` hides superseded claims).
- A MANAGER or ADMIN confirms a researched claim with `evidence/claim/verify/` (a required note): it adds a new `VERIFIED` claim with the same value, source category, source and quote, and replaces the old one. A confirmation never adds a source category, so a field that needs two categories still needs a second source. A contact becomes `VERIFIED` only with `companies/contact/verify/`, which needs a `VERIFIED` profile value naming its email or phone; changing the contact's email or phone afterwards resets it to `USER_PROVIDED`.
- A person adds or corrects evidence with `evidence/claim/create/`: it is `USER_PROVIDED`, never `VERIFIED` by itself. A value that disagrees with research opens a conflict; it does not replace anything.
- Updating a company, contact, note or action: send back the `updatedAt` you read as `expected_updated_at`, exactly as received (a browser `Date` drops microseconds), and a change made by someone else in between answers 409 instead of being overwritten.
- Evidence from a source whose terms forbid showing it (`RESTRICTED`) is hidden from every read by default. A MANAGER or ADMIN can ask for it with `include_restricted=true`.
- An online listing is not physical-store evidence: only a claim whose `evidenceScope` is `PHYSICAL_STORE` supports a physical-store relationship.
- Notes, actions and contacts typed by people are **internal**. They never become evidence claims and never appear in the evidence endpoints.
- If a company's identity confidence is missing or below 95, the system stores an AI suggestion as a research gap titled "Resolve identity first: ..." instead of a recommendation.
- Opportunity scores exist only under a configuration an ADMIN activated; a score can be empty (not enough data) and must be shown as such, never as 0.
- The fit score (`scoring/fit/...`) says how well a company matches what Tanshu wants; it is separate from the opportunity score and never merged into it. It also needs a config an ADMIN activated, and a criterion with no data is `null`, never 0.
- Send parameters where the method expects them: GET and DELETE in the address, POST and PUT in the body. The other place is ignored.
- Times sent to the API must carry a time zone. An empty `company_id` is an error; leave it out to list every company.
- No new follow-up can be planned for a contact marked do not contact, and a contact with open or in-progress follow-ups cannot be deleted.

## 3. Typical flows

1. **Sign in:** `auth/login/` → keep the access token in memory; call `auth/me/` for the person's name and role; use `auth/refresh/` before the access token expires.
2. **Add a company:** `companies/company/create/` (only `display_name` is needed) → the company is `UNRESOLVED` with `identityConfidence: null`.
3. **Read the profile:** `profile/get/?company_id=` → modules and fields; `research/gap/get_all/?company_id=` for what is unknown; `evidence/claim/get_all/?company_id=&field_key=` for the evidence behind one field.
4. **Record what sales knows:** `notes-actions/note/create/`, `notes-actions/action/create/` (status `DONE` is "Log activity"), `profile/field/update/` for the sales-owned fields.
5. **Follow-ups:** `notes-actions/action/get_all/?assigned_to=me&due=today` and `action/count/`; move one with `action/update_status/`.
6. **Suggestions:** `notes-actions/suggestion/get_all/?company_id=` → `accept` (creates exactly one action; a draft unless you pass `assigned_to_id` and `due_at`) or `dismiss` (a reason is required).
7. **History:** `notes-actions/timeline/get_all/?company_id=` (or `contact_id=`) and `notes-actions/engagement/get/?company_id=`.
8. **Research a company:** `research/run/create/` (201, status `PLANNED`; the work runs in the background) → poll `research/run/get/?run_id=` for the step list, calls used against the budget, stop reason and estimated cost → `research/run/cancel/` to stop it. What it found shows up in `profile/get/`, `evidence/claim/get_all/` and `research/gap/get_all/` as `UNVERIFIED` claims with their page and quote. Research is off until the server has a key, a queue and an enabled provider; until then `run/create` answers 409 with the reason.
9. **Import a file of companies:** `intake/import/create/` (multipart, field `file`, `.csv` UTF-8 or `.xlsx`; the first row names the columns) → `import/update_mapping/` (start from `suggestedMapping`) → `import/row/get_all/?batch_id=` to show errors and likely duplicates → `import/run/` (`include_duplicate_rows` lists the duplicate rows to import anyway) → `row/get_all/` again for what happened to each row; `import/delete/` cancels an upload that was not run. Imported companies are not researched automatically.
10. **Say which legal entity a company is:** `companies/resolution/get_all/?state=NEEDS_REVIEW` → `companies/legal_entity/get/?company_id=` for the candidates and why each may match (`matchReasons`; null means nothing to compare, and there is no percentage) → `legal_entity/confirm/` or `legal_entity/reject/`. With no candidates, `legal_entity/lookup/` asks GLEIF (free, a few seconds). Confirming raises identity confidence to the threshold, so later suggestions are no longer held back; suggestions already stored as research gaps stay as they are.

11. **Merge duplicate companies (manager or admin):** pick the company that stays → `companies/company/merge_preview/?survivor_id=&duplicate_id=` for what moves and what is left behind (show it, with `blockers`, before asking) → `companies/company/merge/`. There is no undo: the old company is hidden and cannot be restored.

12. **Show the research sources:** `research/source/get_all/?limit=100` (the list has 11 rows, and the default page is smaller) → each row has `state` (`AVAILABLE`, `DISABLED`, `NEEDS_SETUP`, `NO_ADAPTER`) from the real configuration and settings. Switching a source on is done by an ADMIN in the admin site, not through the API.

13. **Research with saved criteria:** `research/criteria/options/get/` for the choices (twelve questions, depths with the calls a run may make, evidence thresholds, recency windows, the four sources with their state) → `research/criteria/create/` to save a set (shared by everyone; changed or deleted by its creator, a MANAGER or an ADMIN; the name must be new) → `research/run/create/` with `criteria_id` runs the pass with it. Questions choose the steps (identity always runs); depth scales the server's call budget (standard half, comprehensive as set, deep dive one and a half times); recency sets the window for news and trade-fair events; leaving a source out stops that source in the run (no web search means no paid searches). A run keeps its own copy (`criteria*` fields on `research/run/get/`), so editing or deleting a set never changes it. **The evidence threshold is recorded and shown but a run does not apply it yet** (`enforced` is false). A run without `criteria_id` behaves as before.

## 4. Screens of the reference UI and the endpoints behind them

The mapping is by the purpose of each screen in `tanshu-react-conversion/`. That project is a static prototype with demo data; the frontend connects its own copy of these screens to this API.

| Screen (file) | Endpoints | Notes |
|---|---|---|
| Login (`login`) | `auth/login/`, `auth/me/`, `auth/refresh/`, `auth/logout/`, `auth/register/`, `auth/password/forgot/`, `auth/password/reset/` | Registration creates an inactive SALES account; an ADMIN activates it and sets its role in the admin site. 'Forgot password' sends a link to `PASSWORD_RESET_URL?uid=&token=`; that page posts both with the new password to `auth/password/reset/` |
| Companies, Add company (`companies`, `company-new`, `add-company`) | `companies/company/get_all/`, `create/`, `update/`, `delete/` | Filters: `entity_kind`, `country_code`, `owner_id`; `search_key` looks at the name, domain and aliases |
| Prospects, Add prospect (`prospects`, `prospect-new`, `add-prospect`) | the same company endpoints | A prospect is a company in the funnel; there is no separate prospect resource |
| Company page (`company`) | `companies/company/get/`, `profile/get/`, `research/gap/get_all/`, `evidence/claim/get_all/`, `notes-actions/note/get_all/`, `action/get_all/`, `suggestion/get_all/`, `timeline/get_all/`, `engagement/get/` | The profile holds the 144 draft fields as dictionary rows |
| Contacts, Add contact (`contacts`, `contact-new`, `add-contact`) | `companies/contact/get_all/?company_id=`, `create/`, `update/`, `verify/`, `delete/` | The list is per company; there is no list across companies. `verify/` is MANAGER or ADMIN and needs verified evidence (409 otherwise) |
| Contact page (`contact-detail`) | `companies/contact/get/`, `notes-actions/timeline/get_all/?contact_id=`, `note/get_all/?contact_id=`, `action/get_all/?contact_id=` | |
| Follow-ups (`followups`) | `notes-actions/action/get_all/`, `action/count/`, `action/update_status/`, `action/update/`, `action/delete/`, `action/send/` | `action/send/` emails an open EMAIL follow-up to its contact through the server's mail server (Reply-To the sender) and marks it DONE / NO_RESPONSE with `sentAt`; other channels are done outside and logged. Filters: `assigned_to` (`me` allowed), `status`, `priority`, `action_type`, `channel`, `outcome`, `due` (`overdue`, `today`, `this_week`), `due_from`, `due_to` for the calendar |
| Start follow-up (`followup-new`, `start-followup`) | `notes-actions/action/create/`, `suggestion/get_all/`, `suggestion/accept/`, `suggestion/dismiss/` | One endpoint serves both duplicate screens |
| Pipeline, Create opportunity (`pipeline`, `add-deal`, `opportunity-new`) | `companies/pipeline/get_all/`, `companies/pipeline/summary/get/`, `profile/field/update/`, `profile/field/clear/` with the `internal.*` field keys | Stage, value, probability and PO status are sales-owned dictionary fields: one opportunity per company. Stages: Research, Contacted, Qualified, Quotation, Negotiation, Won, Lost. The Sales Owner is `owner_id` on the company |
| Evidence and confidence (`evidence-review`) | `evidence/claim/get_all/`, `get/`, `create/`, `verify/`, `evidence/conflict/get_all/`, `evidence/conflict/resolve/`, `reopen/`, `research/gap/get_all/`, `gap/close/`, `profile/get/` | Resolving or reopening a conflict is MANAGER or ADMIN and needs a note; `earlierDecisions` shows what was decided before |
| 144-field schema (`schema`) | `dictionary/field/get_all/`, `get/`, `profile/get/` | Fields are data. The dictionary is a draft until the business approves it; the 144 versus 180 to 200 question is open |
| Opportunity scoring, score detail (`opportunity-scoring`, `opportunity-score-detail`) | `scoring/queue/get_all/`, `scoring/queue/summary/get/`, `scoring/score/create/`, `create_manual/`, `get/`, `get_all/` | A manual score is the current one; the latest system score is shown beside it. Scoring needs a config an ADMIN activated. CSV export is built from the queue; imported companies appear in it as pending |
| Commercial fit (beside the opportunity score) | `scoring/fit/config/get/`, `scoring/fit/config/activate/` (ADMIN), `scoring/fit/score/create/`, `scoring/fit/score/get_all/` | Five criteria (MARKET, CATEGORY, CUSTOMER_TYPE, SIZE, PRICE), each 100, 0 or `null` (not known, with a reason). Wanted countries, categories and customer types come from the Tanshu profile and capabilities; wanted bands and price positions from the fit config. The latest fit of a company is `company_id` with `limit=1`. Show it next to the opportunity score, never merged |
| Import data (`import-data`) | `intake/import/create/`, `update_mapping/`, `row/get_all/`, `run/`, `delete/`, `get/`, `get_all/` | Companies, with an optional contact, pipeline values and a note per row. The upload limit is 10 MB (the screen says 25) and 1,000 rows. No trade records |
| Entity resolution (`entity-resolution`) | `companies/resolution/get_all/`, `companies/legal_entity/get/`, `data/get/`, `confirm/`, `reject/`, `lookup/`, `companies/alias/get_all/`, `companies/relationship/get_all/` | Candidates come from GLEIF only; a company GLEIF does not list cannot be confirmed. Merging duplicates: `companies/company/merge_preview/`, `merge/` (manager or admin) |
| Sources (`sources`, `source-enrichment`) | `research/source/get_all/` | Read-only, with real status. Ticking sources for a run is part of the saved criteria (`research/criteria/`) |
| Research criteria (`research-criteria`, `research-workspace` choices) | `research/criteria/options/get/`, `create/`, `update/`, `delete/`, `get/`, `get_all/`, `research/run/create/` with `criteria_id` | Shared sets; when a run ends, the evidence threshold opens a `NEEDS_VERIFICATION` gap for each field resting on one kind of independent source (Prefer corroborated: fields whose dictionary minimum is 2 or more; Two independent: every field the run found) |
| Dashboard (`dashboard`) | `companies/dashboard/get/` | Worked out when asked, nothing stored: prospects and the change since the first of the month, high-intent count (null without an active configuration with a HIGH threshold), open pipeline value (every stage except Won and Lost) and the stage totals, priority accounts, recent prospects, contacts, follow-ups, waiting suggestions, companies created in the last 30 days by lead source (`internal.lead_source`; imports set `IMPORT`). No trade figures (no data) |
| Workflow (`workflow`) | `companies/workflow/summary/get/` | Counts for the eight stage cards, worked out when asked and across all active companies: Tanshu setup, import, entity resolution, research criteria, source enrichment, evidence, scoring, sales action. Counts only: no stage done flag or percentage. The header figures on the page (8 stages, 11 factors, 10+ layers) are fixed text |
| Header search box | `companies/search/get/` | Companies (name, domain, aliases) and contacts (name, email, job title), up to `limit` rows each in alphabetical order with the full `totalCount`; at least 2 characters; the term is not logged. No HS codes, phone, notes or follow-ups |
| Company page: identity and group | `companies/company/identity/get/` | Confirmed legal entity with parents and subsidiaries (candidates are only counted), other names, corporate links, merges, possible duplicates (same website, or same name and country: a hint, not a decision) |
| Not served yet | none | Discover, trade search, saved searches, settings: later phases (provider connectors, OCR) |

## 5. Not available in this version

- No endpoint edits or deletes an evidence claim (a person can only add one), creates a research gap or changes a conflict's claims; none creates or edits scoring configurations, provider settings or dictionary versions, and no endpoint edits or deletes a score (a newer one is added). The research pipeline that fills them is a later phase; today they are filled by the system's services and the admin site (ADMIN).
- No list of contacts across companies, no way to undo a merge, no file attachments (the import reads a file and keeps its rows, not the file), no old `.xls`, no import of trade records or updates to existing companies, no search across companies' evidence.
- No real suggestion source exists: suggestions appear when a generator is plugged into `SuggestionIntake`.
- Aliases and relationships can only be read. No endpoint adds a legal entity by hand or confirms a company the registry does not list.
- Open business decisions that change what the API returns: dictionary approval and field ownership, confidence thresholds per field, scoring weights and tier thresholds, provider access and quotas. They are tracked in `docs/data-dictionary.md` section sign-offs.

## 6. Endpoint reference (generated)

<!-- BEGIN GENERATED: run `python manage.py export_api_contract` to refresh -->

### Enums (as they appear in requests and responses)

An enum named after one endpoint lists only the values that endpoint accepts (for example `CreateActionStatus`, `UpdateActionStatusStatus`, and `VerificationStatus` for notes, the three a person may set).

| Enum | Values |
| --- | --- |
| `ActionType` | `EMAIL`, `CALL`, `SEND_SAMPLE`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `MEETING`, `FOLLOW_UP`, `RESEARCH_GAP`, `OTHER` |
| `Blank` | `` |
| `BuyingRole` | `ECONOMIC_BUYER`, `PROCUREMENT_BUYER`, `CATEGORY_BUYER`, `TECHNICAL_INFLUENCER`, `FINAL_APPROVER`, `EXECUTIVE`, `OTHER` |
| `Channel` | `EMAIL`, `CALL`, `LINKEDIN`, `WHATSAPP`, `MEETING` |
| `CloseGapStatus` | `OPEN`, `RESOLVED`, `WONT_RESOLVE` |
| `CoverageLayerStatus` | `FOUND`, `NOT_FOUND` |
| `CreateActionStatus` | `DRAFT`, `OPEN`, `DONE` |
| `Department` | `EXECUTIVE`, `PROCUREMENT`, `SOURCING`, `PRODUCT`, `CATEGORY`, `QUALITY`, `OTHER` |
| `Depth` | `STANDARD`, `COMPREHENSIVE`, `DEEP_DIVE` |
| `Dimension` | `COMPANY_FIT`, `PRODUCT_FIT`, `MARKET_FIT`, `SOURCING_FIT`, `PRICE_FIT`, `CHANNEL_FIT`, `SUSTAINABILITY_FIT`, `GROWTH_TRIGGER`, `DECISION_MAKER_ACCESS`, `EXISTING_RELATIONSHIP_STRENGTH`, `DATA_EVIDENCE_CONFIDENCE` |
| `Direction` | `OUTGOING`, `INCOMING` |
| `EntityKind` | `COMPANY`, `BRAND`, `BOTH`, `UNRESOLVED` |
| `EvidenceThreshold` | `ANY_SOURCE`, `PREFER_CORROBORATED`, `TWO_INDEPENDENT` |
| `NoteType` | `CALL`, `MEETING`, `EMAIL`, `WHATSAPP`, `REQUIREMENT`, `OBJECTION`, `SAMPLE_FEEDBACK`, `GENERAL` |
| `NotesType` | `SALES_NOTES`, `ENQUIRY`, `EMAIL_THREAD`, `WHATSAPP_THREAD`, `MEETING_NOTES` |
| `Outcome` | `NO_RESPONSE`, `INTERESTED`, `REQUESTED_PRICING`, `REQUESTED_SAMPLE`, `REQUIREMENT_RECEIVED`, `MEETING_BOOKED`, `NOT_INTERESTED`, `OTHER`, `NOT_APPLICABLE` |
| `Priority` | `LOW`, `MEDIUM`, `HIGH` |
| `Reason` | `SAME_WEBSITE`, `SAME_NAME_AND_COUNTRY` |
| `Recency` | `DAYS_90`, `MONTHS_12`, `MONTHS_24` |
| `RecommendedNextAction` | `EMAIL`, `CALL`, `SEND_SAMPLE`, `SEND_CATALOGUE`, `MEETING`, `RESEARCH_GAP`, `FOLLOW_UP` |
| `ResolutionRowState` | `NEEDS_REVIEW`, `NO_CANDIDATES`, `RESOLVED` |
| `ResponseSentiment` | `POSITIVE`, `NEUTRAL`, `NEGATIVE` |
| `Role` | `ADMIN`, `MANAGER`, `SALES` |
| `Seniority` | `C_LEVEL`, `VP`, `DIRECTOR`, `MANAGER`, `OTHER` |
| `SourceRowState` | `AVAILABLE`, `DISABLED`, `NEEDS_SETUP`, `NO_ADAPTER` |
| `UpdateActionStatusStatus` | `OPEN`, `IN_PROGRESS`, `DONE`, `CANCELLED` |
| `VerificationStatus` | `USER_PROVIDED`, `CONFLICTING`, `VERIFIED` |

### Endpoints

### Group: auth

#### `POST /api/v1/auth/login/`

**Sign in with email and password**

- Access: Public (no token)
- Success: 200. Other answers: 400, 401, 403, 404, 409, 429.

Sign in with email and password. Returns a short-lived access token and a single-use refresh token. Wrong credentials, unknown emails and inactive accounts all return the same 401. Throttled per address and per account (429).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `email` | string (email) | yes | max length 254 |
| `password` | string | yes | max length 128 |

Response `data` (Tokens and the signed-in user; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `tokenType` | string |  |
| `accessToken` | string |  |
| `refreshToken` | string |  |
| `expiresIn` | integer | Seconds until the access token expires |
| `user` | object | The user as the API returns it. Every field is optional because callers may select columns with `values`. |
| `user.userId` | integer |  |
| `user.email` | string (email) |  |
| `user.name` | string |  |
| `user.role` | string |  |
| `user.isActive` | boolean |  |
| `user.lastLogin` | string (date-time), or null |  |
| `user.createdAt` | string (date-time) |  |
| `user.updatedAt` | string (date-time) |  |

#### `POST /api/v1/auth/logout/`

**Revoke a refresh token**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Revoke a refresh token of the signed-in user. The access token stays valid until it expires.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `refresh` | string | yes | max length 2000 |

Response `data` (Refresh token revoked; camelCase):

#### `GET /api/v1/auth/me/`

**Get the signed-in user**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `values` | string | no | Comma separated response fields to return |

Response `data` (Current user; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `userId` | integer |  |
| `email` | string (email) |  |
| `name` | string |  |
| `role` | string |  |
| `isActive` | boolean |  |
| `lastLogin` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `POST /api/v1/auth/password/forgot/`

**Ask for a password reset link**

- Access: Public (no token)
- Success: 202. Other answers: 400, 401, 403, 404, 409, 429.

Open to anyone. If an active account uses this email, it is sent a link to the frontend page (`PASSWORD_RESET_URL?uid=...&token=...`) that works once and for `PASSWORD_RESET_MINUTES` (default 60). The answer is the same (202) whether or not the email has an account, and also when email is not set up on the server. Limited to 5 requests an hour per address and 3 an hour per email (429).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `email` | string (email) | yes | max length 254 |

Response `data` (Request received; camelCase):

#### `POST /api/v1/auth/password/reset/`

**Set a new password with a reset link**

- Access: Public (no token)
- Success: 200. Other answers: 400, 401, 403, 404, 409, 429.

Open to anyone holding a link from `auth/password/forgot/`: send its `uid` and `token` with the new password, which must pass the password rules. A wrong, used or expired link (or a deactivated account) gets one message (400). On success every session of the account ends; the person signs in again. Limited to 10 tries an hour per address (429).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `uid` | string | yes | max length 64 |
| `token` | string | yes | max length 128 |
| `new_password` | string | yes | max length 128 |

Response `data` (Password reset; camelCase):

#### `POST /api/v1/auth/refresh/`

**Exchange a refresh token for a new token pair**

- Access: Public (no token)
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Exchange a refresh token for a new access token and a new refresh token. Each refresh token can be used once; the old one is revoked.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `refresh` | string | yes | max length 2000 |

Response `data` (New token pair; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `tokenType` | string |  |
| `accessToken` | string |  |
| `refreshToken` | string |  |
| `expiresIn` | integer | Seconds until the access token expires |

#### `POST /api/v1/auth/register/`

**Request an account (needs ADMIN activation)**

- Access: Public (no token)
- Success: 202. Other answers: 400, 401, 403, 404, 409, 429.

Register an account. Open to anyone. The account is created inactive and stored as SALES whatever role is asked for; an ADMIN activates it and chooses the role (`auth/user/update`). The response is the same whether or not the email is already registered (202), and an existing account is never changed. Limited to 5 registrations an hour per address (429).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `email` | string (email) | yes | max length 254 |
| `name` | string | yes | max length 255 |
| `role` | string enum | no | one of `ADMIN`, `MANAGER`, `SALES`; default `SALES`; * `ADMIN` - Admin * `MANAGER` - Manager * `SALES` - Sales |
| `password` | string | yes | max length 128 |

Response `data` (Registration received; camelCase):

#### `POST /api/v1/auth/user/create/`

**Create a user (ADMIN)**

- Access: ADMIN only
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Create a user. ADMIN only. The initial password must pass the password rules; the new user should change it at first sign-in. Role defaults to SALES.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `email` | string (email) | yes | max length 254 |
| `name` | string | yes | max length 255 |
| `role` | string enum | no | one of `ADMIN`, `MANAGER`, `SALES`; default `SALES`; * `ADMIN` - Admin * `MANAGER` - Manager * `SALES` - Sales |
| `password` | string | yes | max length 128 |

Response `data` (The created user; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `userId` | integer |  |
| `email` | string (email) |  |
| `name` | string |  |
| `role` | string |  |
| `isActive` | boolean |  |
| `lastLogin` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/auth/user/get_all/`

**List people**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Any signed-in user gets active people with `userId`, `name` and `role`, to choose an owner or an assignee. An ADMIN also gets email, active state, last sign-in and dates, and sees inactive accounts (pending registrations are `filter_key=isActive&filter_value=false`). Sorted by name; `search_key` looks at the name (and, for an ADMIN, the email). `role` filters by role.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `filter_key` | string enum | no | one of `isActive (ADMIN)`, `role`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `role` | string enum | no | one of `ADMIN`, `MANAGER`, `SALES` |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of people; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].userId` | integer |  |
| `data[].email` | string (email) |  |
| `data[].name` | string |  |
| `data[].role` | string |  |
| `data[].isActive` | boolean |  |
| `data[].lastLogin` | string (date-time), or null |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/auth/user/reset_password/`

**Set someone's password (ADMIN)**

- Access: ADMIN only
- Success: 200. Other answers: 400, 401, 403, 404, 409.

For a person who cannot sign in. ADMIN only; the new password must pass the password rules and is never returned. Signs the person out of every session. Your own password is changed with `update_password` (409 here).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `target_user_id` | integer | yes | min 1 |
| `new_password` | string | yes | max length 128 |

Response `data` (Password reset; camelCase):

#### `PUT /api/v1/auth/user/update/`

**Update an account**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

An ADMIN changes a person's name, role or active state (activating a registration included). Anyone may change their own name. Nobody changes their own role or deactivates themselves (409). Deactivating or changing a role ends the person's refresh tokens; a deactivated person is refused at once. The answer says how many companies they own and how many follow-ups are still assigned to them.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `target_user_id` | integer | yes | min 1 |
| `name` | string | no | max length 255 |
| `role` | string enum | no | one of `ADMIN`, `MANAGER`, `SALES`; * `ADMIN` - Admin * `MANAGER` - Manager * `SALES` - Sales |
| `is_active` | boolean | no |  |

Response `data` (The account; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `userId` | integer |  |
| `email` | string (email) |  |
| `name` | string |  |
| `role` | string |  |
| `isActive` | boolean |  |
| `lastLogin` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `ownedCompanies` | integer | Active companies this person is the sales owner of |
| `openFollowUps` | integer | Open or in-progress follow-ups assigned to this person |

#### `PUT /api/v1/auth/user/update_password/`

**Change your own password**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409, 429.

Change the signed-in user's own password. Needs the current password. Signs the user out of every other session and returns a fresh token pair for this one. Throttled (429).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `current_password` | string | yes | max length 128 |
| `new_password` | string | yes | max length 128 |

Response `data` (A fresh token pair; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `tokenType` | string |  |
| `accessToken` | string |  |
| `refreshToken` | string |  |
| `expiresIn` | integer | Seconds until the access token expires |

### Group: companies

#### `GET /api/v1/companies/alias/get_all/`

**List a company's other names**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Aliases: legal, trading, former and brand names, domains and handles. `search_key` looks in the value. Rows resting only on restricted evidence are left out. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |
| `filter_key` | string enum | no | one of `aliasType`, `verificationStatus`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of aliases; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].aliasId` | integer |  |
| `data[].aliasType` | string |  |
| `data[].value` | string |  |
| `data[].verificationStatus` | string |  |
| `data[].confidence` | integer, or null |  |
| `data[].evidenceClaimCount` | integer |  |
| `data[].createdAt` | string (date-time) |  |

#### `POST /api/v1/companies/company/create/`

**Create a company**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Create a company (the master record; a prospect is a company in the funnel). Only the display name is required. The identity confidence, the merge target and the creator are set by the system, never by this request. The owner, when given, must be an active user. Optional details are saved before research starts: `brand_name` (kept as a brand alias; research searches with it), `contact_name` with `contact_email` and `contact_phone` (a contact), `notes_text` with `notes_type` (a note), `research_objective` (recorded only) and `criteria_id` (which research steps run; 404 if unknown). Without a `primary_domain`, a domain in the contact email or the notes is used when it matches the company or brand name. Notes and contacts are never sent to a model.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `display_name` | string | yes | max length 255 |
| `entity_kind` | any, or null | no |  |
| `primary_domain` | string, or null | no | max length 255 |
| `country_code` | any, or null | no |  |
| `owner_id` | integer, or null | no | min 1 |
| `external_ref` | string, or null | no | max length 255 |
| `brand_name` | string, or null | no | max length 255 |
| `contact_name` | string, or null | no | max length 255 |
| `contact_email` | any, or null | no |  |
| `contact_phone` | string, or null | no | max length 50 |
| `notes_type` | any, or null | no |  |
| `notes_text` | string, or null | no | max length 5000 |
| `research_objective` | string, or null | no | max length 1000 |
| `criteria_id` | integer, or null | no | min 1 |

Response `data` (The created company; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `displayName` | string |  |
| `entityKind` | string |  |
| `primaryDomain` | string, or null |  |
| `countryCode` | string, or null |  |
| `identityConfidence` | integer, or null |  |
| `identityResolvedAt` | string (date-time), or null |  |
| `ownerId` | integer, or null |  |
| `ownerName` | string, or null |  |
| `externalRef` | string, or null |  |
| `mergedIntoId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/companies/company/delete/`

**Delete a company (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate a company (soft delete; its notes, actions, contacts and evidence are kept). MANAGER or ADMIN only. A deactivated company and its contacts disappear from every read; the answer counts the contacts (and do-not-contact people) and follow-ups hidden with it. `company/restore` brings it back.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (Company deactivated; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `hiddenContacts` | integer |  |
| `hiddenDoNotContact` | integer |  |
| `hiddenFollowUps` | integer |  |

#### `GET /api/v1/companies/company/get/`

**Get one company**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one active company. Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The company; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `displayName` | string |  |
| `entityKind` | string |  |
| `primaryDomain` | string, or null |  |
| `countryCode` | string, or null |  |
| `identityConfidence` | integer, or null |  |
| `identityResolvedAt` | string (date-time), or null |  |
| `ownerId` | integer, or null |  |
| `ownerName` | string, or null |  |
| `externalRef` | string, or null |  |
| `mergedIntoId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/companies/company/get_all/`

**List companies**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List active companies, a page at a time. `search_key` looks at the name, the domain and the aliases. Sort and filter with the response field names (sort_by: companyId, displayName, entityKind, primaryDomain, countryCode, ownerId, createdAt, updatedAt; filter_key: entityKind, countryCode, ownerId). Deactivated companies are never listed.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `country_code` | string | no | Only companies in this country (two letters) |
| `entity_kind` | string enum | no | one of `BOTH`, `BRAND`, `COMPANY`, `UNRESOLVED`; Only companies of this kind |
| `filter_key` | string enum | no | one of `countryCode`, `entityKind`, `ownerId`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `owner_id` | integer | no | Only companies owned by this user id |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of companies; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].companyId` | integer |  |
| `data[].displayName` | string |  |
| `data[].entityKind` | string |  |
| `data[].primaryDomain` | string, or null |  |
| `data[].countryCode` | string, or null |  |
| `data[].identityConfidence` | integer, or null |  |
| `data[].identityResolvedAt` | string (date-time), or null |  |
| `data[].ownerId` | integer, or null |  |
| `data[].ownerName` | string, or null |  |
| `data[].externalRef` | string, or null |  |
| `data[].mergedIntoId` | integer, or null |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |
| `data[].contactCount` | integer |  |
| `data[].currentScore` | integer, or null |  |

#### `GET /api/v1/companies/company/identity/get/`

**Get a company's identity and group links**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The company page's identity block, read-only: the legal entity a person confirmed with its parents and subsidiaries (nothing is taken from unconfirmed candidates, only counted), other names and brands, parent, subsidiary, brand and duplicate links to other companies, companies merged into this one, and up to ten possible duplicates (same website, or same name and country) with the full count. A company that was merged away answers with `mergedInto` and empty lists. Names and links resting only on RESTRICTED sources are left out.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The identity block; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `companyName` | string |  |
| `entityKind` | string |  |
| `primaryDomain` | string, or null |  |
| `countryCode` | string, or null |  |
| `identityConfidence` | integer, or null |  |
| `identityResolvedAt` | string (date-time), or null |  |
| `mergedInto` | object, or null |  |
| `mergedInto.companyId` | integer |  |
| `mergedInto.companyName` | string |  |
| `legalEntity` | object, or null |  |
| `legalEntity.legalEntityId` | integer |  |
| `legalEntity.lei` | string, or null |  |
| `legalEntity.legalName` | string |  |
| `legalEntity.jurisdiction` | string |  |
| `candidateCount` | integer |  |
| `parents` | array of object |  |
| `parents[].legalEntityId` | integer |  |
| `parents[].lei` | string, or null |  |
| `parents[].legalName` | string |  |
| `parents[].jurisdiction` | string |  |
| `parents[].relationshipType` | string |  |
| `subsidiaries` | array of object |  |
| `subsidiaries[].legalEntityId` | integer |  |
| `subsidiaries[].lei` | string, or null |  |
| `subsidiaries[].legalName` | string |  |
| `subsidiaries[].jurisdiction` | string |  |
| `subsidiaries[].relationshipType` | string |  |
| `names` | array of object |  |
| `names[].aliasId` | integer |  |
| `names[].aliasType` | string |  |
| `names[].value` | string |  |
| `names[].verificationStatus` | string |  |
| `links` | array of object |  |
| `links[].relationshipId` | integer |  |
| `links[].relationshipType` | string |  |
| `links[].direction` | string | OUTGOING: recorded on this company. INCOMING: recorded on the other one. |
| `links[].otherCompanyId` | integer, or null |  |
| `links[].otherName` | string |  |
| `links[].verificationStatus` | string |  |
| `mergedFrom` | array of object |  |
| `mergedFrom[].companyId` | integer |  |
| `mergedFrom[].companyName` | string |  |
| `possibleDuplicates` | array of object |  |
| `possibleDuplicates[].companyId` | integer |  |
| `possibleDuplicates[].companyName` | string |  |
| `possibleDuplicates[].primaryDomain` | string, or null |  |
| `possibleDuplicates[].countryCode` | string, or null |  |
| `possibleDuplicates[].reason` | string |  |
| `possibleDuplicateCount` | integer |  |

#### `PUT /api/v1/companies/company/merge/`

**Merge a duplicate company into another**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The duplicate is hidden and marked as merged into the survivor. It cannot be restored: there is no undo. Contacts, follow-ups and notes move to the survivor. A contact whose email the survivor already has stays behind (its follow-ups and notes go to the survivor's contact, and a do-not-contact flag is carried over). Notes tied to evidence stay behind, with their whole reply thread. The other name is saved as an alias. Everything resting on evidence stays with the hidden record. The survivor's own values are not changed. 409 when both ids are the same, either company was already merged, or a research run is in progress for either (cancel it first). MANAGER or ADMIN only.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `survivor_id` | integer | yes | min 1 |
| `duplicate_id` | integer | yes | min 1 |

Response `data` (What was moved; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `survivorId` | integer |  |
| `survivorName` | string |  |
| `duplicateId` | integer |  |
| `duplicateName` | string |  |
| `contactsMoving` | integer |  |
| `contactsStayingBehind` | integer |  |
| `doNotContactCarried` | integer |  |
| `notesMoving` | integer |  |
| `notesStayingBehind` | integer |  |
| `followUpsMoving` | integer |  |
| `nameBecomesAlias` | boolean |  |
| `blockers` | array of string |  |

#### `GET /api/v1/companies/company/merge_preview/`

**Preview merging two companies**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Shows what a merge would move or leave behind, and anything blocking it, without changing anything. Contacts, follow-ups and notes move to the survivor. A contact whose email the survivor already has stays behind (its follow-ups and notes go to the survivor's contact, and a do-not-contact flag is carried over). Notes tied to evidence stay behind, with their whole reply thread. The other name is saved as an alias. Everything resting on evidence stays with the hidden record. The survivor's own values are not changed. MANAGER or ADMIN only.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `duplicate_id` | integer | yes | The company that is hidden |
| `survivor_id` | integer | yes | The company that stays |

Response `data` (What a merge would do; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `survivorId` | integer |  |
| `survivorName` | string |  |
| `duplicateId` | integer |  |
| `duplicateName` | string |  |
| `contactsMoving` | integer |  |
| `contactsStayingBehind` | integer |  |
| `doNotContactCarried` | integer |  |
| `notesMoving` | integer |  |
| `notesStayingBehind` | integer |  |
| `followUpsMoving` | integer |  |
| `nameBecomesAlias` | boolean |  |
| `blockers` | array of string |  |

#### `PUT /api/v1/companies/company/restore/`

**Restore a deleted company (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Bring a deleted company back with its contacts, follow-ups, notes and evidence. MANAGER or ADMIN only. 404 for an unknown id, 409 when the company is not deleted or was merged into another.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |

Response `data` (The restored company; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `displayName` | string |  |
| `entityKind` | string |  |
| `primaryDomain` | string, or null |  |
| `countryCode` | string, or null |  |
| `identityConfidence` | integer, or null |  |
| `identityResolvedAt` | string (date-time), or null |  |
| `ownerId` | integer, or null |  |
| `ownerName` | string, or null |  |
| `externalRef` | string, or null |  |
| `mergedIntoId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/companies/company/update/`

**Update a company**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change a company. Send only the fields that change: a field set to null is cleared, a field left out is not touched. The display name cannot be cleared. Only the person who created the company, its sales owner, a MANAGER or an ADMIN can change it (403 otherwise). Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |
| `display_name` | string | no | max length 255 |
| `entity_kind` | string enum | no | one of `COMPANY`, `BRAND`, `BOTH`, `UNRESOLVED`; * `COMPANY` - Company * `BRAND` - Brand * `BOTH` - Both * `UNRESOLVED` - Unresolved |
| `primary_domain` | string, or null | no | max length 255 |
| `country_code` | any, or null | no |  |
| `owner_id` | integer, or null | no | min 1 |
| `external_ref` | string, or null | no | max length 255 |

Response `data` (The updated company; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `displayName` | string |  |
| `entityKind` | string |  |
| `primaryDomain` | string, or null |  |
| `countryCode` | string, or null |  |
| `identityConfidence` | integer, or null |  |
| `identityResolvedAt` | string (date-time), or null |  |
| `ownerId` | integer, or null |  |
| `ownerName` | string, or null |  |
| `externalRef` | string, or null |  |
| `mergedIntoId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `POST /api/v1/companies/contact/create/`

**Create a contact**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Add a contact to an active company. A contact typed in here is always user-entered and user-provided; the data origin, verification status and creator are set by the system. The email must be unused among the company's active contacts (409). Personal data: it is never written to logs.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `job_title` | string, or null | no | max length 255 |
| `seniority` | any, or null | no |  |
| `department` | any, or null | no |  |
| `buying_role` | any, or null | no |  |
| `influence_level` | any, or null | no |  |
| `email` | any, or null | no |  |
| `phone` | string, or null | no | max length 50 |
| `linkedin_url` | any, or null | no |  |
| `preferred_channel` | any, or null | no |  |
| `external_ref` | string, or null | no | max length 255 |
| `company_id` | integer | yes | min 1 |
| `full_name` | string | yes | max length 255 |
| `do_not_contact` | boolean | no |  |

Response `data` (The created contact; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `contactId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `companyCountryCode` | string, or null |  |
| `companyOwnerName` | string, or null |  |
| `fullName` | string |  |
| `jobTitle` | string, or null |  |
| `seniority` | string, or null |  |
| `department` | string, or null |  |
| `buyingRole` | string, or null |  |
| `influenceLevel` | string, or null |  |
| `email` | string, or null |  |
| `phone` | string, or null |  |
| `linkedinUrl` | string, or null |  |
| `preferredChannel` | string, or null |  |
| `dataOrigin` | string |  |
| `externalRef` | string, or null |  |
| `doNotContact` | boolean |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/companies/contact/delete/`

**Delete a contact**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate a contact (soft delete). Only the person who added it, a MANAGER or an ADMIN (403 otherwise).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `contact_id` | integer | yes | Contact id |

Response `data` (Contact deactivated; camelCase):

#### `GET /api/v1/companies/contact/get/`

**Get one contact**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one active contact of an active company. Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `contact_id` | integer | yes | Contact id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The contact; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `contactId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `companyCountryCode` | string, or null |  |
| `companyOwnerName` | string, or null |  |
| `fullName` | string |  |
| `jobTitle` | string, or null |  |
| `seniority` | string, or null |  |
| `department` | string, or null |  |
| `buyingRole` | string, or null |  |
| `influenceLevel` | string, or null |  |
| `email` | string, or null |  |
| `phone` | string, or null |  |
| `linkedinUrl` | string, or null |  |
| `preferredChannel` | string, or null |  |
| `dataOrigin` | string |  |
| `externalRef` | string, or null |  |
| `doNotContact` | boolean |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/companies/contact/get_all/`

**List contacts of a company**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List active contacts, a page at a time, optionally of one company. `search_key` looks at the name. Sort with the response field names (contactId, fullName, jobTitle, seniority, createdAt, updatedAt); filter_key: companyId, seniority, department, buyingRole, influenceLevel, preferredChannel, dataOrigin, doNotContact. Contacts of a deactivated company are never listed (404 when company_id points at one).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no | Only the contacts of this company |
| `filter_key` | string enum | no | one of `buyingRole`, `companyId`, `dataOrigin`, `department`, `doNotContact`, `influenceLevel`, `preferredChannel`, `seniority`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of contacts; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].contactId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].companyCountryCode` | string, or null |  |
| `data[].companyOwnerName` | string, or null |  |
| `data[].fullName` | string |  |
| `data[].jobTitle` | string, or null |  |
| `data[].seniority` | string, or null |  |
| `data[].department` | string, or null |  |
| `data[].buyingRole` | string, or null |  |
| `data[].influenceLevel` | string, or null |  |
| `data[].email` | string, or null |  |
| `data[].phone` | string, or null |  |
| `data[].linkedinUrl` | string, or null |  |
| `data[].preferredChannel` | string, or null |  |
| `data[].dataOrigin` | string |  |
| `data[].externalRef` | string, or null |  |
| `data[].doNotContact` | boolean |  |
| `data[].verificationStatus` | string |  |
| `data[].confidence` | integer, or null |  |
| `data[].lastVerifiedAt` | string (date-time), or null |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/companies/contact/update/`

**Update a contact**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change a contact. Send only the fields that change: a field set to null is cleared, a field left out is not touched. A contact cannot move to another company, and its name cannot be cleared. Only the person who added it, the sales owner of its company, a MANAGER or an ADMIN can change it (403 otherwise). Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `job_title` | string, or null | no | max length 255 |
| `seniority` | any, or null | no |  |
| `department` | any, or null | no |  |
| `buying_role` | any, or null | no |  |
| `influence_level` | any, or null | no |  |
| `email` | any, or null | no |  |
| `phone` | string, or null | no | max length 50 |
| `linkedin_url` | any, or null | no |  |
| `preferred_channel` | any, or null | no |  |
| `external_ref` | string, or null | no | max length 255 |
| `contact_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |
| `full_name` | string | no | max length 255 |
| `do_not_contact` | boolean | no |  |

Response `data` (The updated contact; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `contactId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `companyCountryCode` | string, or null |  |
| `companyOwnerName` | string, or null |  |
| `fullName` | string |  |
| `jobTitle` | string, or null |  |
| `seniority` | string, or null |  |
| `department` | string, or null |  |
| `buyingRole` | string, or null |  |
| `influenceLevel` | string, or null |  |
| `email` | string, or null |  |
| `phone` | string, or null |  |
| `linkedinUrl` | string, or null |  |
| `preferredChannel` | string, or null |  |
| `dataOrigin` | string |  |
| `externalRef` | string, or null |  |
| `doNotContact` | boolean |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/companies/contact/verify/`

**Verify a contact from evidence (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Mark a contact VERIFIED. It needs evidence: the company's profile must hold the contact's email or phone as a VERIFIED value (confirm the claim with `evidence/claim/verify/` and have enough source categories), and the VERIFIED claims behind it are linked to the contact, which also gets `lastVerifiedAt`. MANAGER or ADMIN only. 409 when no verified evidence names the contact's email or phone. Changing the contact's email or phone afterwards resets it to USER_PROVIDED. Calling it again renews the date.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `contact_id` | integer | yes | min 1 |

Response `data` (The verified contact; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `contactId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `companyCountryCode` | string, or null |  |
| `companyOwnerName` | string, or null |  |
| `fullName` | string |  |
| `jobTitle` | string, or null |  |
| `seniority` | string, or null |  |
| `department` | string, or null |  |
| `buyingRole` | string, or null |  |
| `influenceLevel` | string, or null |  |
| `email` | string, or null |  |
| `phone` | string, or null |  |
| `linkedinUrl` | string, or null |  |
| `preferredChannel` | string, or null |  |
| `dataOrigin` | string |  |
| `externalRef` | string, or null |  |
| `doNotContact` | boolean |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/companies/dashboard/get/`

**Dashboard totals**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Figures worked out from the records when asked, nothing stored. Any signed-in user. Prospects (active companies, and the change since the first of this month), high-intent buyers (current score at or above the HIGH threshold of the active scoring configuration; null without one), pipeline totals (`open` = every stage except Won and Lost, then each stage as on `pipeline/summary/get/`), the top `top` priority accounts by current score, the newest `top` prospects, contacts, open and overdue follow-ups, waiting suggestions, and companies created in the last 30 days by lead source (the `internal.lead_source` sales field). Unknown is null, never 0. Trade figures are not available.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `top` | integer | no | How many priority accounts and recent prospects (1 to 20, default 5) |

Response `data` (Dashboard totals; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `currency` | string |  |
| `prospects` | object |  |
| `prospects.total` | integer | Active companies |
| `prospects.atStartOfMonth` | integer | Active companies created before the first of this month (server time zone) |
| `prospects.changePercent` | number (double), or null | Change since the start of the month; null when there were none |
| `prospectsBySource` | object |  |
| `prospectsBySource.days` | integer | Always 30 |
| `prospectsBySource.since` | string (date-time) | Companies created at or after this moment are counted |
| `prospectsBySource.total` | integer | Active companies created in the last 30 days |
| `prospectsBySource.bySource` | array of object | Every allowed lead source in dictionary order, 0 included |
| `prospectsBySource.bySource[].value` | string | An allowed value of the internal.lead_source dictionary field |
| `prospectsBySource.bySource[].count` | integer |  |
| `prospectsBySource.notSet` | integer | Of `total`, those without a lead source |
| `highIntent` | object |  |
| `highIntent.threshold` | number (double), or null | The HIGH threshold of the active scoring configuration; null when there is none |
| `highIntent.count` | integer, or null | Companies whose current score is at or above the threshold; null without a threshold |
| `highIntent.shareOfProspects` | number (double), or null |  |
| `pipeline` | object |  |
| `pipeline.open` | object | Every stage except Won and Lost |
| `pipeline.open.count` | integer |  |
| `pipeline.open.countWithValue` | integer |  |
| `pipeline.open.totalValue` | number (double), or null | Null when no company here has a usable value |
| `pipeline.open.weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `pipeline.stages` | array of object |  |
| `pipeline.stages[].count` | integer |  |
| `pipeline.stages[].countWithValue` | integer |  |
| `pipeline.stages[].totalValue` | number (double), or null | Null when no company here has a usable value |
| `pipeline.stages[].weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `pipeline.stages[].stage` | string |  |
| `pipeline.noStage` | object |  |
| `pipeline.noStage.count` | integer |  |
| `pipeline.noStage.countWithValue` | integer |  |
| `pipeline.noStage.totalValue` | number (double), or null | Null when no company here has a usable value |
| `pipeline.noStage.weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `pipeline.unrecognised` | object |  |
| `pipeline.unrecognised.count` | integer |  |
| `pipeline.unrecognised.countWithValue` | integer |  |
| `pipeline.unrecognised.totalValue` | number (double), or null | Null when no company here has a usable value |
| `pipeline.unrecognised.weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `priorityAccounts` | array of object |  |
| `priorityAccounts[].companyId` | integer |  |
| `priorityAccounts[].displayName` | string |  |
| `priorityAccounts[].countryCode` | string, or null |  |
| `priorityAccounts[].ownerName` | string, or null |  |
| `priorityAccounts[].stage` | string, or null |  |
| `priorityAccounts[].score` | integer, or null | The current score: the latest manual one, else the latest system one |
| `priorityAccounts[].scoreType` | string, or null |  |
| `priorityAccounts[].priorityTier` | string, or null |  |
| `recentProspects` | array of object |  |
| `recentProspects[].companyId` | integer |  |
| `recentProspects[].displayName` | string |  |
| `recentProspects[].countryCode` | string, or null |  |
| `recentProspects[].ownerName` | string, or null |  |
| `recentProspects[].stage` | string, or null |  |
| `recentProspects[].score` | integer, or null | The current score: the latest manual one, else the latest system one |
| `recentProspects[].scoreType` | string, or null |  |
| `recentProspects[].priorityTier` | string, or null |  |
| `recentProspects[].createdAt` | string (date-time) |  |
| `contacts` | integer |  |
| `followUps` | object |  |
| `followUps.open` | integer | Open and in-progress follow-ups |
| `followUps.overdue` | integer |  |
| `waitingSuggestions` | integer |  |

#### `PUT /api/v1/companies/legal_entity/confirm/`

**Confirm a company's legal entity**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

A person says this entity is the company. It becomes the only PRIMARY link (a previous one returns to CANDIDATE), identity confidence rises to the threshold and is marked resolved. Nothing is copied into the profile: the next research run or lookup does that, and values already taken from another entity are not removed. The company's creator, its sales owner, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `legal_entity_id` | integer | yes | min 1 |
| `note` | string | no | max length 500 |

Response `data` (The company's legal entities; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `legalEntities` | array of object |  |
| `legalEntities[].otherNames` | array of string |  |
| `legalEntities[].matchReasons` | object | Null means there was nothing to compare. |
| `legalEntities[].matchReasons.nameMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.countryMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.entityActive` | boolean, or null |  |
| `legalEntities[].matchReasons.registrationIssued` | boolean, or null |  |
| `legalEntities[].decidedById` | integer, or null |  |
| `legalEntities[].decidedByName` | string, or null |  |
| `legalEntities[].decidedAt` | string (date-time), or null |  |
| `legalEntities[].decisionNote` | string |  |
| `legalEntities[].evidenceClaimIds` | array of integer |  |
| `legalEntities[].legalEntityId` | integer |  |
| `legalEntities[].linkType` | string |  |
| `legalEntities[].lei` | string, or null |  |
| `legalEntities[].legalName` | string |  |
| `legalEntities[].jurisdiction` | string |  |
| `legalEntities[].registrationNumber` | string, or null |  |
| `legalEntities[].registryName` | string, or null |  |
| `legalEntities[].legalForm` | string, or null |  |
| `legalEntities[].entityStatus` | string |  |
| `legalEntities[].registeredAddress` | string, or null |  |
| `legalEntities[].verificationStatus` | string |  |
| `legalEntities[].parents` | array of object |  |
| `legalEntities[].parents[].relationshipType` | string |  |
| `legalEntities[].parents[].legalEntityId` | integer |  |
| `legalEntities[].parents[].lei` | string, or null |  |
| `legalEntities[].parents[].legalName` | string |  |
| `legalEntities[].datasets` | array of object |  |
| `legalEntities[].datasets[].dataset` | string |  |
| `legalEntities[].datasets[].pages` | integer |  |
| `legalEntities[].datasets[].rowsStored` | integer |  |
| `legalEntities[].datasets[].totalRows` | integer, or null |  |
| `legalEntities[].datasets[].isComplete` | boolean |  |
| `legalEntities[].datasets[].fetchedAt` | string (date-time) |  |

#### `GET /api/v1/companies/legal_entity/data/get/`

**Read stored GLEIF data**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One stored page of one GLEIF dataset, exactly as GLEIF returned it (public data, CC0). The dataset names come from the legal entity list. 404 when the entity is not this company's or the page is not stored.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |
| `dataset` | string | yes | Dataset name |
| `legal_entity_id` | integer | yes | Legal entity id |
| `page` | integer | no | Page number, from 1 |

Response `data` (One page of registry data; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `legalEntityId` | integer |  |
| `dataset` | string |  |
| `page` | integer |  |
| `pages` | integer |  |
| `totalRows` | integer, or null |  |
| `sourceUrl` | string |  |
| `fetchedAt` | string (date-time) |  |
| `payload` | any, or null | GLEIF's response exactly as received |

#### `GET /api/v1/companies/legal_entity/get/`

**List a company's legal entities**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The registered entities linked to a company (candidates and a person's primary one), their parents, and which GLEIF datasets are stored for each, with how complete they are. Datasets arrive in the background, so isComplete can be false.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The company's legal entities; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `legalEntities` | array of object |  |
| `legalEntities[].otherNames` | array of string |  |
| `legalEntities[].matchReasons` | object | Null means there was nothing to compare. |
| `legalEntities[].matchReasons.nameMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.countryMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.entityActive` | boolean, or null |  |
| `legalEntities[].matchReasons.registrationIssued` | boolean, or null |  |
| `legalEntities[].decidedById` | integer, or null |  |
| `legalEntities[].decidedByName` | string, or null |  |
| `legalEntities[].decidedAt` | string (date-time), or null |  |
| `legalEntities[].decisionNote` | string |  |
| `legalEntities[].evidenceClaimIds` | array of integer |  |
| `legalEntities[].legalEntityId` | integer |  |
| `legalEntities[].linkType` | string |  |
| `legalEntities[].lei` | string, or null |  |
| `legalEntities[].legalName` | string |  |
| `legalEntities[].jurisdiction` | string |  |
| `legalEntities[].registrationNumber` | string, or null |  |
| `legalEntities[].registryName` | string, or null |  |
| `legalEntities[].legalForm` | string, or null |  |
| `legalEntities[].entityStatus` | string |  |
| `legalEntities[].registeredAddress` | string, or null |  |
| `legalEntities[].verificationStatus` | string |  |
| `legalEntities[].parents` | array of object |  |
| `legalEntities[].parents[].relationshipType` | string |  |
| `legalEntities[].parents[].legalEntityId` | integer |  |
| `legalEntities[].parents[].lei` | string, or null |  |
| `legalEntities[].parents[].legalName` | string |  |
| `legalEntities[].datasets` | array of object |  |
| `legalEntities[].datasets[].dataset` | string |  |
| `legalEntities[].datasets[].pages` | integer |  |
| `legalEntities[].datasets[].rowsStored` | integer |  |
| `legalEntities[].datasets[].totalRows` | integer, or null |  |
| `legalEntities[].datasets[].isComplete` | boolean |  |
| `legalEntities[].datasets[].fetchedAt` | string (date-time) |  |

#### `PUT /api/v1/companies/legal_entity/lookup/`

**Ask GLEIF about one company**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Searches GLEIF for the company's name without a research run: free, no AI. Matches are stored as candidates under the same rules as research (exactly one active match in the known country fills the legal name and LEI, still unconfirmed). 409 when GLEIF is switched off or the name is too short; 503 when GLEIF cannot be asked right now. Takes a few seconds. The company's creator, its sales owner, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |

Response `data` (The company's legal entities; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `legalEntities` | array of object |  |
| `legalEntities[].otherNames` | array of string |  |
| `legalEntities[].matchReasons` | object | Null means there was nothing to compare. |
| `legalEntities[].matchReasons.nameMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.countryMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.entityActive` | boolean, or null |  |
| `legalEntities[].matchReasons.registrationIssued` | boolean, or null |  |
| `legalEntities[].decidedById` | integer, or null |  |
| `legalEntities[].decidedByName` | string, or null |  |
| `legalEntities[].decidedAt` | string (date-time), or null |  |
| `legalEntities[].decisionNote` | string |  |
| `legalEntities[].evidenceClaimIds` | array of integer |  |
| `legalEntities[].legalEntityId` | integer |  |
| `legalEntities[].linkType` | string |  |
| `legalEntities[].lei` | string, or null |  |
| `legalEntities[].legalName` | string |  |
| `legalEntities[].jurisdiction` | string |  |
| `legalEntities[].registrationNumber` | string, or null |  |
| `legalEntities[].registryName` | string, or null |  |
| `legalEntities[].legalForm` | string, or null |  |
| `legalEntities[].entityStatus` | string |  |
| `legalEntities[].registeredAddress` | string, or null |  |
| `legalEntities[].verificationStatus` | string |  |
| `legalEntities[].parents` | array of object |  |
| `legalEntities[].parents[].relationshipType` | string |  |
| `legalEntities[].parents[].legalEntityId` | integer |  |
| `legalEntities[].parents[].lei` | string, or null |  |
| `legalEntities[].parents[].legalName` | string |  |
| `legalEntities[].datasets` | array of object |  |
| `legalEntities[].datasets[].dataset` | string |  |
| `legalEntities[].datasets[].pages` | integer |  |
| `legalEntities[].datasets[].rowsStored` | integer |  |
| `legalEntities[].datasets[].totalRows` | integer, or null |  |
| `legalEntities[].datasets[].isComplete` | boolean |  |
| `legalEntities[].datasets[].fetchedAt` | string (date-time) |  |

#### `PUT /api/v1/companies/legal_entity/reject/`

**Reject a legal entity candidate**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

A person says this entity is not the company; it is not proposed again. Rejecting the confirmed one also clears the identity confidence. Values already taken from it stay in the profile. The company's creator, its sales owner, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `legal_entity_id` | integer | yes | min 1 |
| `note` | string | no | max length 500 |

Response `data` (The company's legal entities; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `legalEntities` | array of object |  |
| `legalEntities[].otherNames` | array of string |  |
| `legalEntities[].matchReasons` | object | Null means there was nothing to compare. |
| `legalEntities[].matchReasons.nameMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.countryMatches` | boolean, or null |  |
| `legalEntities[].matchReasons.entityActive` | boolean, or null |  |
| `legalEntities[].matchReasons.registrationIssued` | boolean, or null |  |
| `legalEntities[].decidedById` | integer, or null |  |
| `legalEntities[].decidedByName` | string, or null |  |
| `legalEntities[].decidedAt` | string (date-time), or null |  |
| `legalEntities[].decisionNote` | string |  |
| `legalEntities[].evidenceClaimIds` | array of integer |  |
| `legalEntities[].legalEntityId` | integer |  |
| `legalEntities[].linkType` | string |  |
| `legalEntities[].lei` | string, or null |  |
| `legalEntities[].legalName` | string |  |
| `legalEntities[].jurisdiction` | string |  |
| `legalEntities[].registrationNumber` | string, or null |  |
| `legalEntities[].registryName` | string, or null |  |
| `legalEntities[].legalForm` | string, or null |  |
| `legalEntities[].entityStatus` | string |  |
| `legalEntities[].registeredAddress` | string, or null |  |
| `legalEntities[].verificationStatus` | string |  |
| `legalEntities[].parents` | array of object |  |
| `legalEntities[].parents[].relationshipType` | string |  |
| `legalEntities[].parents[].legalEntityId` | integer |  |
| `legalEntities[].parents[].lei` | string, or null |  |
| `legalEntities[].parents[].legalName` | string |  |
| `legalEntities[].datasets` | array of object |  |
| `legalEntities[].datasets[].dataset` | string |  |
| `legalEntities[].datasets[].pages` | integer |  |
| `legalEntities[].datasets[].rowsStored` | integer |  |
| `legalEntities[].datasets[].totalRows` | integer, or null |  |
| `legalEntities[].datasets[].isComplete` | boolean |  |
| `legalEntities[].datasets[].fetchedAt` | string (date-time) |  |

#### `GET /api/v1/companies/pipeline/get_all/`

**List companies with their pipeline values**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Every active company with its stage, value, probability, weighted value, dates and statuses, main product category, business model, contact count and current score (the latest manual one, else the latest system one; `systemScore` is shown beside it). Any signed-in user. `search_key` looks at the name, domain and aliases; `stage`, `owner_id` and `country_code` combine (`stage=NONE` has no stage, `UNRECOGNISED` an old value outside the list). `sort_by`: displayName, opportunityValue, probability, expectedOrderDate or latestScore; unknown values come last. `filter_key` is not used here. Amounts are in `currency`. Unknown is null, never 0. Stage and values are changed with `profile/field/update`.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `country_code` | string | no | Only this country (two letters) |
| `filter_key` | string | no | Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `owner_id` | integer | no | Only companies of this sales owner |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `stage` | string enum | no | one of `Contacted`, `Lost`, `NONE`, `Negotiation`, `Qualified`, `Quotation`, `Research`, `UNRECOGNISED`, `Won`; One stage |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of the pipeline; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].companyId` | integer |  |
| `data[].displayName` | string |  |
| `data[].primaryDomain` | string, or null |  |
| `data[].countryCode` | string, or null |  |
| `data[].ownerId` | integer, or null |  |
| `data[].ownerName` | string, or null |  |
| `data[].contactCount` | integer |  |
| `data[].stage` | string, or null |  |
| `data[].stageRecognised` | boolean, or null |  |
| `data[].opportunityValue` | number (double), or null |  |
| `data[].probability` | number (double), or null |  |
| `data[].weightedValue` | number (double), or null |  |
| `data[].currency` | string |  |
| `data[].expectedOrderDate` | string, or null |  |
| `data[].poStatus` | string, or null |  |
| `data[].customerStatus` | string, or null |  |
| `data[].primaryProductCategory` | string, or null |  |
| `data[].primaryProductCategoryStatus` | string, or null |  |
| `data[].businessModel` | string, or null |  |
| `data[].businessModelStatus` | string, or null |  |
| `data[].latestScore` | integer, or null | The current score: the latest manual one, else the latest system one |
| `data[].latestScoreType` | string, or null |  |
| `data[].systemScore` | integer, or null | The latest system score, whatever is current |
| `data[].priorityTier` | string, or null |  |
| `data[].scoredAt` | string (date-time), or null |  |
| `data[].scoreConfigVersion` | integer, or null |  |

#### `GET /api/v1/companies/pipeline/summary/get/`

**Totals per pipeline stage**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

How many companies are in each stage, their total and weighted value, those with no stage or an unrecognised one, and the number of companies altogether. Any signed-in user. A total is null when nothing there has a usable value; saved values outside the rules are counted as companies but not added up.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `country_code` | string | no | Only this country (two letters) |
| `owner_id` | integer | no | Only companies of this sales owner |
| `search_key` | string | no | Name, domain or alias |

Response `data` (Totals; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `currency` | string |  |
| `totalCompanies` | integer |  |
| `stages` | array of object |  |
| `stages[].count` | integer |  |
| `stages[].countWithValue` | integer |  |
| `stages[].totalValue` | number (double), or null | Null when no company here has a usable value |
| `stages[].weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `stages[].stage` | string |  |
| `noStage` | object |  |
| `noStage.count` | integer |  |
| `noStage.countWithValue` | integer |  |
| `noStage.totalValue` | number (double), or null | Null when no company here has a usable value |
| `noStage.weightedValue` | number (double), or null | Sum of value x probability, where both are known |
| `unrecognised` | object |  |
| `unrecognised.count` | integer |  |
| `unrecognised.countWithValue` | integer |  |
| `unrecognised.totalValue` | number (double), or null | Null when no company here has a usable value |
| `unrecognised.weightedValue` | number (double), or null | Sum of value x probability, where both are known |

#### `GET /api/v1/companies/provider_data/get/`

**Read stored provider data**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

What a data provider (Apollo) returned about the company, exactly as received. It holds company data and job postings; Apollo's records about individual people are not stored.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The stored records; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `records` | array of object |  |
| `records[].provider` | string |  |
| `records[].dataset` | string |  |
| `records[].fetchedAt` | string (date-time) |  |
| `records[].payload` | any, or null | The provider's response exactly as received |

#### `GET /api/v1/companies/relationship/get_all/`

**List a company's relationships**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Parents, brands, customers, suppliers, retail partners and so on, recorded on this company (OUTGOING) or on another that points at it (INCOMING). Read `relationshipType` from the side of `companyId`. Rows resting only on restricted evidence, or involving a deleted company, are left out. Registry parents are in `legal_entity/get`. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |
| `filter_key` | string enum | no | one of `channelScope`, `relationshipType`, `verificationStatus`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of relationships; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].relationshipId` | integer |  |
| `data[].direction` | string enum | one of `OUTGOING`, `INCOMING`; * `OUTGOING` - OUTGOING * `INCOMING` - INCOMING |
| `data[].relationshipType` | string |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].relatedCompanyId` | integer, or null |  |
| `data[].relatedCompanyName` | string, or null |  |
| `data[].relatedName` | string |  |
| `data[].channelScope` | string, or null |  |
| `data[].geography` | string, or null |  |
| `data[].verificationStatus` | string |  |
| `data[].confidence` | integer, or null |  |
| `data[].evidenceClaimCount` | integer |  |
| `data[].createdAt` | string (date-time) |  |

#### `GET /api/v1/companies/resolution/get_all/`

**List companies and where their identity stands**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Every active company. `state`: RESOLVED (a legal entity is confirmed, or identity confidence reached the threshold), NEEDS_REVIEW (there are candidates to look at) or NO_CANDIDATES. Imported companies show the row number, and the file name to the uploader, a MANAGER or an ADMIN. `search_key` looks at the name, domain and aliases. `sort_by`: displayName, createdAt, candidateCount or identityConfidence. `filter_key` is not used here. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `country_code` | string | no | Only this country (two letters) |
| `filter_key` | string | no | Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `owner_id` | integer | no | Only companies of this sales owner |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `state` | string enum | no | one of `NEEDS_REVIEW`, `NO_CANDIDATES`, `RESOLVED`; One state |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of companies; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].companyId` | integer |  |
| `data[].displayName` | string |  |
| `data[].primaryDomain` | string, or null |  |
| `data[].countryCode` | string, or null |  |
| `data[].ownerId` | integer, or null |  |
| `data[].ownerName` | string, or null |  |
| `data[].identityConfidence` | integer, or null |  |
| `data[].state` | string enum | one of `NEEDS_REVIEW`, `NO_CANDIDATES`, `RESOLVED`; * `NEEDS_REVIEW` - NEEDS_REVIEW * `NO_CANDIDATES` - NO_CANDIDATES * `RESOLVED` - RESOLVED |
| `data[].candidateCount` | integer |  |
| `data[].confirmedLegalEntityId` | integer, or null |  |
| `data[].confirmedLegalName` | string, or null |  |
| `data[].confirmedLei` | string, or null |  |
| `data[].importFileName` | string, or null |  |
| `data[].importRowNumber` | integer, or null |  |
| `data[].createdAt` | string (date-time) |  |

#### `GET /api/v1/companies/search/get/`

**Search companies and contacts**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The header search box. Any signed-in user. Companies match on name, domain and aliases; contacts on name, email and job title (any letter case). Each group returns up to `limit` rows in alphabetical order and `totalCount` for all matches, so the screen can offer 'see all' on the company or contact list with the same `search_key`. Deactivated companies and their contacts are not found. HS codes, phone numbers, notes and follow-ups are not searched. The term is not logged.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `limit` | integer | no | Rows per group (1 to 10, default 5) |
| `search_key` | string | yes | What to look for, at least 2 characters |

Response `data` (Matching companies and contacts; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companies` | object |  |
| `companies.totalCount` | integer | How many companies matched in all |
| `companies.items` | array of object |  |
| `companies.items[].companyId` | integer |  |
| `companies.items[].displayName` | string |  |
| `companies.items[].primaryDomain` | string, or null |  |
| `companies.items[].countryCode` | string, or null |  |
| `contacts` | object |  |
| `contacts.totalCount` | integer | How many contacts matched in all |
| `contacts.items` | array of object |  |
| `contacts.items[].contactId` | integer |  |
| `contacts.items[].fullName` | string |  |
| `contacts.items[].jobTitle` | string, or null |  |
| `contacts.items[].email` | string, or null |  |
| `contacts.items[].companyId` | integer |  |
| `contacts.items[].companyName` | string |  |

#### `GET /api/v1/companies/workflow/summary/get/`

**Workflow stage counts**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Counts for the eight stages of the lead intelligence workflow page, worked out from the records when asked, nothing stored. Any signed-in user; every count is across all active companies. Each count is the one the stage's own screen shows: Tanshu setup (capabilities, profile saved), user import (batches, rows imported), entity resolution (resolved, needs review, no candidates), research criteria (saved), source enrichment (active runs, companies researched or never researched, runs finished in the last 30 days), evidence (open conflicts and gaps), opportunity scoring (scored, pending, average) and sales action (open and overdue follow-ups, waiting suggestions, open pipeline). Counts only: there is no stage 'done' flag or percentage.

Response `data` (Workflow stage counts; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `tanshuSetup` | object |  |
| `tanshuSetup.capabilities` | integer | Active Tanshu capabilities |
| `tanshuSetup.profileSaved` | boolean | True once the Tanshu profile record exists; completeness is not judged |
| `userImport` | object |  |
| `userImport.batches` | integer | Uploaded files |
| `userImport.processed` | integer | Batches whose import finished |
| `userImport.failed` | integer | Batches that failed |
| `userImport.rowsImported` | integer | Rows turned into companies, all batches |
| `userImport.lastImportAt` | string (date-time), or null | When the newest file was uploaded; null without any |
| `entityResolution` | object |  |
| `entityResolution.resolved` | integer | Active companies with a confirmed legal entity or identity confidence at the threshold |
| `entityResolution.needsReview` | integer | Not resolved, with at least one candidate to decide on |
| `entityResolution.noCandidates` | integer | Not resolved and no candidate found |
| `researchCriteria` | object |  |
| `researchCriteria.saved` | integer | Saved research criteria |
| `sourceEnrichment` | object |  |
| `sourceEnrichment.activeRuns` | integer | Runs planned or running now |
| `sourceEnrichment.companiesResearched` | integer | Active companies with at least one run that ended other than by cancel |
| `sourceEnrichment.companiesNeverResearched` | integer | The other active companies |
| `sourceEnrichment.runsFinished` | object |  |
| `sourceEnrichment.runsFinished.days` | integer | Always 30 |
| `sourceEnrichment.runsFinished.count` | integer | Runs that ended (any way, cancelled included) in the last 30 days |
| `evidence` | object |  |
| `evidence.openConflicts` | integer | Conflicts on active companies still waiting for a decision |
| `evidence.openGaps` | integer | Open research gaps on active companies |
| `scoring` | object |  |
| `scoring.records` | integer | Active companies |
| `scoring.scored` | integer | With a current score |
| `scoring.pending` | integer | Without one |
| `scoring.averageScore` | number (double), or null | Average current score; null when nothing is scored |
| `salesAction` | object |  |
| `salesAction.openFollowUps` | integer | Open and in-progress follow-ups |
| `salesAction.overdueFollowUps` | integer |  |
| `salesAction.waitingSuggestions` | integer | Suggestions nobody has accepted or dismissed yet |
| `salesAction.openPipeline` | integer | Companies in a stage other than Won and Lost |

### Group: dictionary

#### `GET /api/v1/dictionary/field/get/`

**Get one field definition**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one dictionary field, by `field_definition_id` or by `field_key` (the key returns the live version: the APPROVED one, otherwise the DRAFT). Send exactly one of the two. The dictionary is read-only here; an ADMIN approves rows in the admin site.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `field_definition_id` | integer | no |  |
| `field_key` | string | no |  |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The field; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `label` | string |  |
| `module` | string |  |
| `uiGroup` | string, or null |  |
| `dataType` | string |  |
| `cardinality` | string |  |
| `enumValues` | any, or null |  |
| `ownerType` | string |  |
| `allowUserEntry` | boolean |  |
| `isRequiredForStop` | boolean |  |
| `requiredConfidence` | integer, or null |  |
| `minSourceCategories` | integer |  |
| `description` | string |  |
| `dictionaryStatus` | string |  |
| `version` | integer |  |
| `sortOrder` | integer |  |
| `approvedById` | integer, or null |  |
| `approvedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/dictionary/field/get_all/`

**List field definitions**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List dictionary fields. Deprecated versions are left out unless `dictionary_status=DEPRECATED` is asked for. `search_key` looks at the key and the label. Sort and filter with response field names (sort_by: sortOrder, fieldKey, label, module, ownerType, dictionaryStatus, version; filter_key: module, ownerType, dictionaryStatus, dataType, cardinality, fieldKey).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `dictionary_status` | string enum | no | one of `APPROVED`, `DEPRECATED`, `DRAFT`; Only fields with this status |
| `filter_key` | string enum | no | one of `cardinality`, `dataType`, `dictionaryStatus`, `fieldKey`, `module`, `ownerType`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `module` | string enum | no | one of `BRAND_MARKETING_INTELLIGENCE`, `BUSINESS_EVENTS_TRIGGERS`, `COMPANY_PROFILE`, `COMPETITION_INTELLIGENCE`, `DIGITAL_PRESENCE`, `GEOGRAPHIC_MARKET_FOOTPRINT`, `IDENTITY_ENTITY_RESOLUTION`, `IMPORT_TRADE_INTELLIGENCE`, `INTERNAL_RELATIONSHIP`, `OPPORTUNITY_SALES_RECOMMENDATION`, `PEOPLE_DECISION_MAKERS`, `PRODUCT_ASSORTMENT_DEEP`, `PRODUCT_CATEGORY_INTELLIGENCE`, `SALES_CHANNELS_DISTRIBUTION`, `SOURCING_PROCUREMENT`; Only fields of this module |
| `owner_type` | string enum | no | one of `DERIVED`, `RESEARCH`, `SALES`, `SYSTEM`; Only fields with this owner |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of fields; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].fieldDefinitionId` | integer |  |
| `data[].fieldKey` | string |  |
| `data[].label` | string |  |
| `data[].module` | string |  |
| `data[].uiGroup` | string, or null |  |
| `data[].dataType` | string |  |
| `data[].cardinality` | string |  |
| `data[].enumValues` | any, or null |  |
| `data[].ownerType` | string |  |
| `data[].allowUserEntry` | boolean |  |
| `data[].isRequiredForStop` | boolean |  |
| `data[].requiredConfidence` | integer, or null |  |
| `data[].minSourceCategories` | integer |  |
| `data[].description` | string |  |
| `data[].dictionaryStatus` | string |  |
| `data[].version` | integer |  |
| `data[].sortOrder` | integer |  |
| `data[].approvedById` | integer, or null |  |
| `data[].approvedAt` | string (date-time), or null |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

### Group: evidence

#### `POST /api/v1/evidence/claim/create/`

**Add evidence about a company**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

A person adds or corrects what is known about a researched field. The claim is USER_PROVIDED under their name, with an optional note; it never becomes VERIFIED by itself, and no earlier claim is edited. On a single-value field a value that disagrees with research opens a conflict for a MANAGER or ADMIN to decide; on a list field the value is added. The person's own earlier entry is superseded. It does not close research gaps. Company creator, sales owner, MANAGER or ADMIN. Sales fields use `profile/field/update/` (409); a field that does not accept user entry is a 403; a value naming an erased person is a 409.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `field_key` | string | yes | max length 255 |
| `value` | any | yes |  |
| `note` | string | no | max length 5000; default `` |

Response `data` (The new claim; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `claimId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `fieldLabel` | string |  |
| `value` | any, or null |  |
| `sourceType` | string |  |
| `sourceId` | integer, or null |  |
| `sourceTitle` | string, or null |  |
| `sourceUrl` | string, or null |  |
| `sourcePublisher` | string, or null |  |
| `sourceProvider` | string, or null |  |
| `sourceDate` | string (date), or null |  |
| `retrievedAt` | string (date-time), or null |  |
| `complianceStatus` | string, or null |  |
| `supportingEvidence` | string |  |
| `evidenceScope` | string, or null |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `verificationStatus` | string |  |
| `conflictSetId` | integer, or null |  |
| `supersededById` | integer, or null |  |
| `isAiGenerated` | boolean |  |
| `extractedBy` | string |  |
| `enteredById` | integer, or null |  |
| `researchRunId` | integer, or null |  |
| `intakeId` | integer, or null |  |
| `createdAt` | string (date-time) |  |

#### `GET /api/v1/evidence/claim/get/`

**Get one evidence claim**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one claim: the evidence object (field, value, source, source type, source date, supporting evidence, confidence, last verified, status, retrieved date). Read-only: claims are never edited or deleted. A claim from a RESTRICTED source is a 404 unless `include_restricted=true` (MANAGER or ADMIN).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `claim_id` | integer | yes |  |
| `include_restricted` | boolean | no | default `False`; Also return claims from RESTRICTED sources. MANAGER or ADMIN only (403 otherwise). |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The claim; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `claimId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `fieldLabel` | string |  |
| `value` | any, or null |  |
| `sourceType` | string |  |
| `sourceId` | integer, or null |  |
| `sourceTitle` | string, or null |  |
| `sourceUrl` | string, or null |  |
| `sourcePublisher` | string, or null |  |
| `sourceProvider` | string, or null |  |
| `sourceDate` | string (date), or null |  |
| `retrievedAt` | string (date-time), or null |  |
| `complianceStatus` | string, or null |  |
| `supportingEvidence` | string |  |
| `evidenceScope` | string, or null |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `verificationStatus` | string |  |
| `conflictSetId` | integer, or null |  |
| `supersededById` | integer, or null |  |
| `isAiGenerated` | boolean |  |
| `extractedBy` | string |  |
| `enteredById` | integer, or null |  |
| `researchRunId` | integer, or null |  |
| `intakeId` | integer, or null |  |
| `createdAt` | string (date-time) |  |

#### `GET /api/v1/evidence/claim/get_all/`

**List evidence claims**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List claims, a page at a time, oldest first. Superseded claims are included (with `supersededById`) unless `current_only=true`. Claims from RESTRICTED sources are left out unless `include_restricted=true` (MANAGER or ADMIN). Claims of a deactivated company are never returned (404 when company_id points at one). `search_key` looks in the supporting evidence. Sort with response field names (claimId, createdAt, confidence, lastVerifiedAt, verificationStatus, sourceType); filter_key: verificationStatus, sourceType, evidenceScope, isAiGenerated, companyId, conflictSetId.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `conflict_set_id` | integer | no |  |
| `current_only` | boolean | no | default `False`; Leave out claims that a later claim superseded |
| `field_key` | string | no |  |
| `filter_key` | string enum | no | one of `companyId`, `conflictSetId`, `evidenceScope`, `isAiGenerated`, `sourceType`, `verificationStatus`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `include_restricted` | boolean | no | default `False`; Also return claims from RESTRICTED sources. MANAGER or ADMIN only (403 otherwise). |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `source_type` | string enum | no | one of `B2B_DIRECTORY`, `BUSINESS_DOCUMENT`, `ENRICHMENT_APOLLO`, `GOVERNMENT_REGISTRY`, `INDUSTRY_ASSOCIATION`, `INTERNAL_CRM`, `JOB_LISTING`, `NEWS_PRESS`, `OFFICIAL_COMPANY`, `PROFESSIONAL_NETWORK`, `REGISTRY_GLEIF`, `RETAILER_WEBSITE`, `SOCIAL_CONTENT`, `TRADE_FAIR`, `TRADE_IMPORT_DATA`, `USER_ENTRY` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |
| `verification_status` | string enum | no | one of `CONFLICTING`, `INFERRED`, `UNVERIFIED`, `USER_PROVIDED`, `VERIFIED` |

Response `data` (A page of claims; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].claimId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].fieldDefinitionId` | integer |  |
| `data[].fieldKey` | string |  |
| `data[].fieldLabel` | string |  |
| `data[].value` | any, or null |  |
| `data[].sourceType` | string |  |
| `data[].sourceId` | integer, or null |  |
| `data[].sourceTitle` | string, or null |  |
| `data[].sourceUrl` | string, or null |  |
| `data[].sourcePublisher` | string, or null |  |
| `data[].sourceProvider` | string, or null |  |
| `data[].sourceDate` | string (date), or null |  |
| `data[].retrievedAt` | string (date-time), or null |  |
| `data[].complianceStatus` | string, or null |  |
| `data[].supportingEvidence` | string |  |
| `data[].evidenceScope` | string, or null |  |
| `data[].confidence` | integer, or null |  |
| `data[].lastVerifiedAt` | string (date-time), or null |  |
| `data[].verificationStatus` | string |  |
| `data[].conflictSetId` | integer, or null |  |
| `data[].supersededById` | integer, or null |  |
| `data[].isAiGenerated` | boolean |  |
| `data[].extractedBy` | string |  |
| `data[].enteredById` | integer, or null |  |
| `data[].researchRunId` | integer, or null |  |
| `data[].intakeId` | integer, or null |  |
| `data[].createdAt` | string (date-time) |  |

#### `POST /api/v1/evidence/claim/verify/`

**Confirm a claim against its source (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 201. Other answers: 400, 401, 403, 404, 409.

A MANAGER or ADMIN who has checked a researched claim against the source it cites confirms it, with a required `note`. This adds a new VERIFIED claim with the same value, source category, source and quoted line, the confirmer and the time, and replaces the old claim (which is kept). The source category does not change, so a field that needs two categories still needs a second one. 404 for an unknown or restricted claim; 409 when the claim is not current, is part of a conflict, is already verified, has no source, quote or value, the field does not take a person's entry, or the value names an erased person.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `claim_id` | integer | yes | min 1 |
| `note` | string | yes | max length 5000 |

Response `data` (The new VERIFIED claim; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `claimId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `fieldLabel` | string |  |
| `value` | any, or null |  |
| `sourceType` | string |  |
| `sourceId` | integer, or null |  |
| `sourceTitle` | string, or null |  |
| `sourceUrl` | string, or null |  |
| `sourcePublisher` | string, or null |  |
| `sourceProvider` | string, or null |  |
| `sourceDate` | string (date), or null |  |
| `retrievedAt` | string (date-time), or null |  |
| `complianceStatus` | string, or null |  |
| `supportingEvidence` | string |  |
| `evidenceScope` | string, or null |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `verificationStatus` | string |  |
| `conflictSetId` | integer, or null |  |
| `supersededById` | integer, or null |  |
| `isAiGenerated` | boolean |  |
| `extractedBy` | string |  |
| `enteredById` | integer, or null |  |
| `researchRunId` | integer, or null |  |
| `intakeId` | integer, or null |  |
| `createdAt` | string (date-time) |  |

#### `GET /api/v1/evidence/conflict/get_all/`

**List evidence conflicts**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List conflicts: competing claims about one field of a company, newest first. Every competing claim stays visible (`evidence/claim/get_all/?conflict_set_id=`). Sort with response field names (conflictId, createdAt, status, resolvedAt); filter_key: status, companyId, fieldKey.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `field_key` | string | no |  |
| `filter_key` | string enum | no | one of `companyId`, `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `status` | string enum | no | one of `ACCEPTED_AS_UNRESOLVED`, `OPEN`, `RESOLVED` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of conflicts; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].conflictId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].fieldDefinitionId` | integer |  |
| `data[].fieldKey` | string |  |
| `data[].fieldLabel` | string |  |
| `data[].status` | string |  |
| `data[].selectedClaimId` | integer, or null |  |
| `data[].resolutionNote` | string |  |
| `data[].resolvedById` | integer, or null |  |
| `data[].resolvedAt` | string (date-time), or null |  |
| `data[].claimCount` | integer |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |
| `data[].earlierDecisions` | array of object |  |
| `data[].earlierDecisions[].outcome` | string |  |
| `data[].earlierDecisions[].selectedClaimId` | integer, or null |  |
| `data[].earlierDecisions[].resolutionNote` | string |  |
| `data[].earlierDecisions[].resolvedById` | integer |  |
| `data[].earlierDecisions[].resolvedAt` | string (date-time) |  |
| `data[].earlierDecisions[].reopenedById` | integer |  |
| `data[].earlierDecisions[].reopenNote` | string |  |
| `data[].earlierDecisions[].reopenedAt` | string (date-time) |  |

#### `PUT /api/v1/evidence/conflict/reopen/`

**Reopen a decided conflict (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Open a RESOLVED or ACCEPTED_AS_UNRESOLVED conflict again, with a required `note`. MANAGER or ADMIN only. The decision it had stays in `earlierDecisions`; the profile field shows CONFLICTING until it is decided again. 409 when it is still open, when a newer conflict exists for the field, or when the current evidence no longer disagrees.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `conflict_id` | integer | yes | min 1 |
| `note` | string | yes | max length 5000 |

Response `data` (The reopened conflict; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `conflictId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `fieldLabel` | string |  |
| `status` | string |  |
| `selectedClaimId` | integer, or null |  |
| `resolutionNote` | string |  |
| `resolvedById` | integer, or null |  |
| `resolvedAt` | string (date-time), or null |  |
| `claimCount` | integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `earlierDecisions` | array of object |  |
| `earlierDecisions[].outcome` | string |  |
| `earlierDecisions[].selectedClaimId` | integer, or null |  |
| `earlierDecisions[].resolutionNote` | string |  |
| `earlierDecisions[].resolvedById` | integer |  |
| `earlierDecisions[].resolvedAt` | string (date-time) |  |
| `earlierDecisions[].reopenedById` | integer |  |
| `earlierDecisions[].reopenNote` | string |  |
| `earlierDecisions[].reopenedAt` | string (date-time) |  |

#### `PUT /api/v1/evidence/conflict/resolve/`

**Decide an evidence conflict (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Decide an OPEN conflict. MANAGER or ADMIN only (403 otherwise). Either choose one of the conflict's own claims (`claim_id`) or accept the disagreement as unresolved (`accept_as_unresolved: true`); a `note` is always required. The profile field is rebuilt. Every competing claim stays visible. An already decided conflict is a 409.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `conflict_id` | integer | yes | min 1 |
| `claim_id` | integer, or null | no | min 1 |
| `accept_as_unresolved` | boolean | no | default `False` |
| `note` | string | yes | max length 5000 |

Response `data` (The decided conflict; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `conflictId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `fieldLabel` | string |  |
| `status` | string |  |
| `selectedClaimId` | integer, or null |  |
| `resolutionNote` | string |  |
| `resolvedById` | integer, or null |  |
| `resolvedAt` | string (date-time), or null |  |
| `claimCount` | integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `earlierDecisions` | array of object |  |
| `earlierDecisions[].outcome` | string |  |
| `earlierDecisions[].selectedClaimId` | integer, or null |  |
| `earlierDecisions[].resolutionNote` | string |  |
| `earlierDecisions[].resolvedById` | integer |  |
| `earlierDecisions[].resolvedAt` | string (date-time) |  |
| `earlierDecisions[].reopenedById` | integer |  |
| `earlierDecisions[].reopenNote` | string |  |
| `earlierDecisions[].reopenedAt` | string (date-time) |  |

### Group: intake

#### `POST /api/v1/intake/import/create/`

**Upload a file of companies**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Send the file as multipart form data under `file`. The first sheet is read and its first row names the columns. At most 1,000 rows, 100 columns and the server's upload size (10 MB by default). Nothing is created yet. The answer lists the columns and a suggested mapping; nothing is mapped until it is saved.

Request body (multipart form data, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `file` | string (binary) | yes | A .csv (UTF-8) or .xlsx file; the first row names the columns |

Response `data` (The upload; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `batchId` | integer |  |
| `fileName` | string |  |
| `rowCount` | integer |  |
| `status` | string |  |
| `columns` | array of string |  |
| `mapping` | object |  |
| `suggestedMapping` | object |  |
| `importedCount` | integer |  |
| `skippedCount` | integer |  |
| `failedCount` | integer |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/intake/import/delete/`

**Cancel an upload that was not run**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Removes the upload and its stored rows for good. 409 once any row has been run. Only the person who uploaded the file, a MANAGER or an ADMIN.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `batch_id` | integer | yes | Import id |

Response `data` (Upload removed; camelCase):

#### `GET /api/v1/intake/import/get/`

**Get one import**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The upload, its columns, saved and suggested mapping, status and counts. Only the person who uploaded the file, a MANAGER or an ADMIN.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `batch_id` | integer | yes | Import id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The upload; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `batchId` | integer |  |
| `fileName` | string |  |
| `rowCount` | integer |  |
| `status` | string |  |
| `columns` | array of string |  |
| `mapping` | object |  |
| `suggestedMapping` | object |  |
| `importedCount` | integer |  |
| `skippedCount` | integer |  |
| `failedCount` | integer |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/intake/import/get_all/`

**List past imports**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Newest first. A SALES user sees their own uploads; a MANAGER or ADMIN sees all. `search_key` looks in the file name.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `filter_key` | string enum | no | one of `createdById`, `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of imports; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].batchId` | integer |  |
| `data[].fileName` | string |  |
| `data[].rowCount` | integer |  |
| `data[].status` | string |  |
| `data[].columns` | array of string |  |
| `data[].mapping` | object |  |
| `data[].suggestedMapping` | object |  |
| `data[].importedCount` | integer |  |
| `data[].skippedCount` | integer |  |
| `data[].failedCount` | integer |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `GET /api/v1/intake/import/row/get_all/`

**Review the rows of an import**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Every row in file order with where it stands. Before the run: READY, ERROR or DUPLICATE (same website, or same name and country, as an existing company or an earlier row). After it: IMPORTED, SKIPPED_ERROR, SKIPPED_DUPLICATE or FAILED. 409 until a mapping is saved. Only `state`, paging, `sort_order` and `values` apply. Only the person who uploaded the file, a MANAGER or an ADMIN.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `batch_id` | integer | yes | Import id |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `state` | string enum | no | one of `DUPLICATE`, `ERROR`, `FAILED`, `IMPORTED`, `READY`, `SKIPPED_DUPLICATE`, `SKIPPED_ERROR`; Only rows in this state |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of rows; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].rowId` | integer |  |
| `data[].rowNumber` | integer, or null |  |
| `data[].state` | string |  |
| `data[].values` | object |  |
| `data[].errors` | array of object |  |
| `data[].errors[].field` | string, or null |  |
| `data[].errors[].message` | string |  |
| `data[].duplicate` | object, or null |  |
| `data[].duplicate.reason` | string enum | one of `SAME_WEBSITE`, `SAME_NAME_AND_COUNTRY`; * `SAME_WEBSITE` - SAME_WEBSITE * `SAME_NAME_AND_COUNTRY` - SAME_NAME_AND_COUNTRY |
| `data[].duplicate.companyId` | integer, or null |  |
| `data[].duplicate.rowNumber` | integer, or null |  |
| `data[].companyId` | integer, or null |  |

#### `PUT /api/v1/intake/import/run/`

**Run an import**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Creates a company for every row without errors. A likely duplicate is skipped unless its row number is in `include_duplicate_rows`. The new companies belong to the person who uploaded the file. A contact, user-provided profile values and a note are added when mapped. Existing companies are never changed and no research is started. Each row is saved on its own: if the request is cut off, send it again. Only the person who uploaded the file, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `batch_id` | integer | yes | min 1 |
| `include_duplicate_rows` | array of integer | no |  |

Response `data` (The upload with its counts; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `batchId` | integer |  |
| `fileName` | string |  |
| `rowCount` | integer |  |
| `status` | string |  |
| `columns` | array of string |  |
| `mapping` | object |  |
| `suggestedMapping` | object |  |
| `importedCount` | integer |  |
| `skippedCount` | integer |  |
| `failedCount` | integer |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/intake/import/update_mapping/`

**Save which column fills which field**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

`mapping` is {field: column name}. Fields: company_name, website, country, product_category, buyer_type, contact_name, contact_job_title, contact_email, contact_phone, stage, opportunity_value, probability, expected_order_date, lead_source, note. `company_name` is required; leave a field out (or send an empty text) to skip it. Replaces the saved mapping. Only before the import is run. Only the person who uploaded the file, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `batch_id` | integer | yes | min 1 |
| `mapping` | object | yes |  |

Response `data` (The upload; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `batchId` | integer |  |
| `fileName` | string |  |
| `rowCount` | integer |  |
| `status` | string |  |
| `columns` | array of string |  |
| `mapping` | object |  |
| `suggestedMapping` | object |  |
| `importedCount` | integer |  |
| `skippedCount` | integer |  |
| `failedCount` | integer |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

### Group: notes-actions

#### `GET /api/v1/notes-actions/action/count/`

**Count actions for the same filters**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

How many actions match the same filters as the list: the total, the number per status (`byStatus`, every status present) and how many are overdue. For badges and dashboards.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_type` | string enum | no | one of `CALL`, `EMAIL`, `FOLLOW_UP`, `MEETING`, `OTHER`, `RESEARCH_GAP`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `SEND_SAMPLE`; Only this type |
| `assigned_to` | string | no | A user id, or `me` for the signed-in user |
| `channel` | string enum | no | one of `CALL`, `EMAIL`, `LINKEDIN`, `MEETING`, `WHATSAPP`; Only this channel |
| `company_id` | integer | no | Only actions of this company |
| `contact_id` | integer | no | Only actions about this contact |
| `due` | string enum | no | one of `overdue`, `this_week`, `today`; overdue, today or this_week (open and in-progress actions, in the server's time zone) |
| `due_from` | string (date-time) | no | Due on or after this time (ISO 8601); with `due_to` this is the calendar range, all statuses |
| `due_to` | string (date-time) | no | Due on or before this time (ISO 8601) |
| `outcome` | string enum | no | one of `INTERESTED`, `MEETING_BOOKED`, `NOT_APPLICABLE`, `NOT_INTERESTED`, `NO_RESPONSE`, `OTHER`, `REQUESTED_PRICING`, `REQUESTED_SAMPLE`, `REQUIREMENT_RECEIVED`; Only this outcome |
| `priority` | string enum | no | one of `HIGH`, `LOW`, `MEDIUM`; Only this priority |
| `search_key` | string | no |  |
| `status` | string enum | no | one of `CANCELLED`, `DONE`, `DRAFT`, `IN_PROGRESS`, `OPEN`; Only actions in this status |

Response `data` (The counts; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `total` | integer |  |
| `overdue` | integer |  |
| `byStatus` | object |  |
| `byStatus.DRAFT` | integer |  |
| `byStatus.OPEN` | integer |  |
| `byStatus.IN_PROGRESS` | integer |  |
| `byStatus.DONE` | integer |  |
| `byStatus.CANCELLED` | integer |  |

#### `POST /api/v1/notes-actions/action/create/`

**Create an action or log an activity**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Create an action (the UI's follow-up). `status` is DRAFT (the default, "save draft"), OPEN (scheduled: needs `assigned_to_id` and `due_at`) or DONE ("log activity": something that already happened; needs an `outcome`, the title may be left out, the assignee defaults to you and `completed_at` to now). The channel follows the type for EMAIL, CALL and MEETING. Quotation value and currency belong only to SEND_QUOTATION. The creator is the signed-in user. **Nothing is sent**: a message is a draft a person sends elsewhere.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `contact_id` | integer, or null | no | min 1 |
| `channel` | any, or null | no |  |
| `subject` | string, or null | no | max length 500 |
| `message` | string, or null | no | max length 10000 |
| `priority` | string enum | no | one of `LOW`, `MEDIUM`, `HIGH`; * `LOW` - Low * `MEDIUM` - Medium * `HIGH` - High |
| `due_at` | string (date-time), or null | no |  |
| `assigned_to_id` | integer, or null | no | min 1 |
| `outcome` | any, or null | no |  |
| `response_sentiment` | any, or null | no |  |
| `outcome_note` | string, or null | no | max length 5000 |
| `quotation_value` | string (decimal), or null | no |  |
| `quotation_currency` | any, or null | no |  |
| `company_id` | integer | yes | min 1 |
| `action_type` | string enum | yes | one of `EMAIL`, `CALL`, `SEND_SAMPLE`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `MEETING`, `FOLLOW_UP`, `RESEARCH_GAP`, `OTHER`; * `EMAIL` - Email * `CALL` - Call * `SEND_SAMPLE` - Send Sample * `SEND_CATALOGUE` - Send Catalogue * `SEND_QUOTATION` - Send Quotation * `MEETING` - Meeting * `FOLLOW_UP` - Follow Up * `RESEARCH_GAP` - Research Gap * `OTHER` - Other |
| `title` | string | no | max length 255 |
| `status` | string enum | no | one of `DRAFT`, `OPEN`, `DONE`; default `DRAFT`; * `DRAFT` - Draft * `OPEN` - Open * `DONE` - Done |
| `completed_at` | string (date-time) | no |  |

Response `data` (The created action; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `actionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionType` | string |  |
| `channel` | string, or null |  |
| `title` | string |  |
| `subject` | string, or null |  |
| `message` | string, or null |  |
| `status` | string |  |
| `priority` | string |  |
| `dueAt` | string (date-time), or null |  |
| `assignedToId` | integer, or null |  |
| `assignedToName` | string, or null |  |
| `outcome` | string, or null |  |
| `responseSentiment` | string, or null |  |
| `outcomeNote` | string, or null |  |
| `quotationValue` | string (decimal), or null |  |
| `quotationCurrency` | string, or null |  |
| `completedAt` | string (date-time), or null |  |
| `closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `closedByName` | string, or null |  |
| `sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `origin` | string |  |
| `sourceSuggestionId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `isOverdue` | boolean |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/notes-actions/action/delete/`

**Delete an action**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate an action (soft delete; the row stays for audit). Only the action's creator, its assignee, a MANAGER or an ADMIN (403 otherwise).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_id` | integer | yes | Action id |

Response `data` (Action deactivated; camelCase):

#### `GET /api/v1/notes-actions/action/get/`

**Get one action**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one action. `isOverdue` is computed on read. Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_id` | integer | yes | Action id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The action; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `actionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionType` | string |  |
| `channel` | string, or null |  |
| `title` | string |  |
| `subject` | string, or null |  |
| `message` | string, or null |  |
| `status` | string |  |
| `priority` | string |  |
| `dueAt` | string (date-time), or null |  |
| `assignedToId` | integer, or null |  |
| `assignedToName` | string, or null |  |
| `outcome` | string, or null |  |
| `responseSentiment` | string, or null |  |
| `outcomeNote` | string, or null |  |
| `quotationValue` | string (decimal), or null |  |
| `quotationCurrency` | string, or null |  |
| `completedAt` | string (date-time), or null |  |
| `closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `closedByName` | string, or null |  |
| `sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `origin` | string |  |
| `sourceSuggestionId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `isOverdue` | boolean |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/action/get_all/`

**List actions**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List actions, newest first (sort with `sort_by=dueAt` for a to-do order), a page at a time. Filters combine. `due` is overdue, today or this_week and looks at open and in-progress actions; `due_from` / `due_to` (ISO 8601, both ends included) are the calendar range and cover every status. Actions of a deactivated company are never returned (404 when company_id points at one). Sort with response field names (actionId, dueAt, createdAt, updatedAt, priority, status, completedAt); filter_key: status, priority, actionType, channel, outcome, companyId, contactId, assignedToId, createdById, origin.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_type` | string enum | no | one of `CALL`, `EMAIL`, `FOLLOW_UP`, `MEETING`, `OTHER`, `RESEARCH_GAP`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `SEND_SAMPLE`; Only this type |
| `assigned_to` | string | no | A user id, or `me` for the signed-in user |
| `channel` | string enum | no | one of `CALL`, `EMAIL`, `LINKEDIN`, `MEETING`, `WHATSAPP`; Only this channel |
| `company_id` | integer | no | Only actions of this company |
| `contact_id` | integer | no | Only actions about this contact |
| `due` | string enum | no | one of `overdue`, `this_week`, `today`; overdue, today or this_week (open and in-progress actions, in the server's time zone) |
| `due_from` | string (date-time) | no | Due on or after this time (ISO 8601); with `due_to` this is the calendar range, all statuses |
| `due_to` | string (date-time) | no | Due on or before this time (ISO 8601) |
| `filter_key` | string enum | no | one of `actionType`, `assignedToId`, `channel`, `companyId`, `contactId`, `createdById`, `origin`, `outcome`, `priority`, `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `outcome` | string enum | no | one of `INTERESTED`, `MEETING_BOOKED`, `NOT_APPLICABLE`, `NOT_INTERESTED`, `NO_RESPONSE`, `OTHER`, `REQUESTED_PRICING`, `REQUESTED_SAMPLE`, `REQUIREMENT_RECEIVED`; Only this outcome |
| `page_num` | integer | no | default `1`; Page number |
| `priority` | string enum | no | one of `HIGH`, `LOW`, `MEDIUM`; Only this priority |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `status` | string enum | no | one of `CANCELLED`, `DONE`, `DRAFT`, `IN_PROGRESS`, `OPEN`; Only actions in this status |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of actions; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].actionId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].contactId` | integer, or null |  |
| `data[].contactName` | string, or null |  |
| `data[].actionType` | string |  |
| `data[].channel` | string, or null |  |
| `data[].title` | string |  |
| `data[].subject` | string, or null |  |
| `data[].message` | string, or null |  |
| `data[].status` | string |  |
| `data[].priority` | string |  |
| `data[].dueAt` | string (date-time), or null |  |
| `data[].assignedToId` | integer, or null |  |
| `data[].assignedToName` | string, or null |  |
| `data[].outcome` | string, or null |  |
| `data[].responseSentiment` | string, or null |  |
| `data[].outcomeNote` | string, or null |  |
| `data[].quotationValue` | string (decimal), or null |  |
| `data[].quotationCurrency` | string, or null |  |
| `data[].completedAt` | string (date-time), or null |  |
| `data[].closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `data[].closedByName` | string, or null |  |
| `data[].sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `data[].origin` | string |  |
| `data[].sourceSuggestionId` | integer, or null |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].isOverdue` | boolean |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/action/send/`

**Send an email follow-up**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Email an OPEN or IN_PROGRESS action whose channel is EMAIL to its contact, then mark it DONE with outcome NO_RESPONSE (sent, waiting for a reply), `completedAt` and `sentAt` now and `closedById` the sender. Only the action's creator, its assignee, a MANAGER or an ADMIN (403 otherwise). From the server's EMAIL_FROM, Reply-To the signed-in person, plain text: the subject and message exactly as written. 409 when it is not open or in progress, not an email action, has no active contact of the company with an email, the contact is marked do not contact, or the subject or message is empty (or the subject has a line break). 503 when email is not set up or the mail server refuses: nothing changes and it can be sent again. Log a reply later as a new activity. Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing sent if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |

Response `data` (The action after sending; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `actionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionType` | string |  |
| `channel` | string, or null |  |
| `title` | string |  |
| `subject` | string, or null |  |
| `message` | string, or null |  |
| `status` | string |  |
| `priority` | string |  |
| `dueAt` | string (date-time), or null |  |
| `assignedToId` | integer, or null |  |
| `assignedToName` | string, or null |  |
| `outcome` | string, or null |  |
| `responseSentiment` | string, or null |  |
| `outcomeNote` | string, or null |  |
| `quotationValue` | string (decimal), or null |  |
| `quotationCurrency` | string, or null |  |
| `completedAt` | string (date-time), or null |  |
| `closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `closedByName` | string, or null |  |
| `sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `origin` | string |  |
| `sourceSuggestionId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `isOverdue` | boolean |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/action/update/`

**Update an action**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change an action's details. Only the action's creator, its assignee, a MANAGER or an ADMIN (403 otherwise). Send only what changes: a field set to null is cleared (where it may be empty); the title, type and priority cannot be cleared. The status changes only through `update_status`. Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `contact_id` | integer, or null | no | min 1 |
| `channel` | any, or null | no |  |
| `subject` | string, or null | no | max length 500 |
| `message` | string, or null | no | max length 10000 |
| `priority` | string enum | no | one of `LOW`, `MEDIUM`, `HIGH`; * `LOW` - Low * `MEDIUM` - Medium * `HIGH` - High |
| `due_at` | string (date-time), or null | no |  |
| `assigned_to_id` | integer, or null | no | min 1 |
| `outcome` | any, or null | no |  |
| `response_sentiment` | any, or null | no |  |
| `outcome_note` | string, or null | no | max length 5000 |
| `quotation_value` | string (decimal), or null | no |  |
| `quotation_currency` | any, or null | no |  |
| `action_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |
| `action_type` | string enum | no | one of `EMAIL`, `CALL`, `SEND_SAMPLE`, `SEND_CATALOGUE`, `SEND_QUOTATION`, `MEETING`, `FOLLOW_UP`, `RESEARCH_GAP`, `OTHER`; * `EMAIL` - Email * `CALL` - Call * `SEND_SAMPLE` - Send Sample * `SEND_CATALOGUE` - Send Catalogue * `SEND_QUOTATION` - Send Quotation * `MEETING` - Meeting * `FOLLOW_UP` - Follow Up * `RESEARCH_GAP` - Research Gap * `OTHER` - Other |
| `title` | string | no | max length 255 |

Response `data` (The updated action; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `actionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionType` | string |  |
| `channel` | string, or null |  |
| `title` | string |  |
| `subject` | string, or null |  |
| `message` | string, or null |  |
| `status` | string |  |
| `priority` | string |  |
| `dueAt` | string (date-time), or null |  |
| `assignedToId` | integer, or null |  |
| `assignedToName` | string, or null |  |
| `outcome` | string, or null |  |
| `responseSentiment` | string, or null |  |
| `outcomeNote` | string, or null |  |
| `quotationValue` | string (decimal), or null |  |
| `quotationCurrency` | string, or null |  |
| `completedAt` | string (date-time), or null |  |
| `closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `closedByName` | string, or null |  |
| `sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `origin` | string |  |
| `sourceSuggestionId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `isOverdue` | boolean |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/action/update_status/`

**Move an action to another status**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Move an action along the allowed table. Only the action's creator, its assignee, a MANAGER or an ADMIN (403 otherwise). DRAFT to OPEN or CANCELLED; OPEN to IN_PROGRESS, DONE or CANCELLED; IN_PROGRESS to DONE or CANCELLED; DONE or CANCELLED back to OPEN. Anything else is a 409. OPEN needs an assignee and a due time (sent here or already set). DONE needs an outcome (NOT_APPLICABLE when there was no touchpoint) and stamps `completedAt`. Reopening needs a reason in `outcome_note`. Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `action_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |
| `status` | string enum | yes | one of `OPEN`, `IN_PROGRESS`, `DONE`, `CANCELLED`; * `OPEN` - Open * `IN_PROGRESS` - In Progress * `DONE` - Done * `CANCELLED` - Cancelled |
| `outcome` | string enum | no | one of `NO_RESPONSE`, `INTERESTED`, `REQUESTED_PRICING`, `REQUESTED_SAMPLE`, `REQUIREMENT_RECEIVED`, `MEETING_BOOKED`, `NOT_INTERESTED`, `OTHER`, `NOT_APPLICABLE`; * `NO_RESPONSE` - No Response * `INTERESTED` - Interested * `REQUESTED_PRICING` - Requested Pricing * `REQUESTED_SAMPLE` - Requested Sample * `REQUIREMENT_RECEIVED` - Requirement Received * `MEETING_BOOKED` - Meeting Booked * `NOT_INTERESTED` - Not Interested * `OTHER` - Other * `NOT_APPLICABLE` - Not Applicable |
| `outcome_note` | string | no | max length 5000 |
| `response_sentiment` | string enum | no | one of `POSITIVE`, `NEUTRAL`, `NEGATIVE`; * `POSITIVE` - Positive * `NEUTRAL` - Neutral * `NEGATIVE` - Negative |
| `assigned_to_id` | integer | no | min 1 |
| `due_at` | string (date-time) | no |  |

Response `data` (The action after the move; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `actionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionType` | string |  |
| `channel` | string, or null |  |
| `title` | string |  |
| `subject` | string, or null |  |
| `message` | string, or null |  |
| `status` | string |  |
| `priority` | string |  |
| `dueAt` | string (date-time), or null |  |
| `assignedToId` | integer, or null |  |
| `assignedToName` | string, or null |  |
| `outcome` | string, or null |  |
| `responseSentiment` | string, or null |  |
| `outcomeNote` | string, or null |  |
| `quotationValue` | string (decimal), or null |  |
| `quotationCurrency` | string, or null |  |
| `completedAt` | string (date-time), or null |  |
| `closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `closedByName` | string, or null |  |
| `sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `origin` | string |  |
| `sourceSuggestionId` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `isOverdue` | boolean |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/engagement/get/`

**Get the derived engagement summary**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The company's engagement summary: first and last contact, outreach attempts, the latest response and sentiment, the status per channel, meetings, the requirement, objection and sample feedback from notes, samples and quotations sent, and the next follow-up. **Computed on every read from the company's actions and notes, never stored, and cannot be written** (these dictionary fields are DERIVED). Each value lists the ids of the actions (`sourceActionIds`) and notes (`sourceNoteIds`) it was worked out from. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). Outreach is a DONE action with a channel; an outcome of NOT_APPLICABLE counts as no response information. Deleted actions and notes, and those of a deactivated company, do not count.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The engagement summary; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `companyName` | string |  |
| `fields` | object |  |
| `fields.firstOutreachDate` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.firstOutreachDate.fieldKey` | string, or null |  |
| `fields.firstOutreachDate.value` | any, or null |  |
| `fields.firstOutreachDate.sourceActionIds` | array of integer |  |
| `fields.firstOutreachDate.sourceNoteIds` | array of integer |  |
| `fields.lastContactDate` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.lastContactDate.fieldKey` | string, or null |  |
| `fields.lastContactDate.value` | any, or null |  |
| `fields.lastContactDate.sourceActionIds` | array of integer |  |
| `fields.lastContactDate.sourceNoteIds` | array of integer |  |
| `fields.lastContactChannel` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.lastContactChannel.fieldKey` | string, or null |  |
| `fields.lastContactChannel.value` | any, or null |  |
| `fields.lastContactChannel.sourceActionIds` | array of integer |  |
| `fields.lastContactChannel.sourceNoteIds` | array of integer |  |
| `fields.outreachAttempts` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.outreachAttempts.fieldKey` | string, or null |  |
| `fields.outreachAttempts.value` | any, or null |  |
| `fields.outreachAttempts.sourceActionIds` | array of integer |  |
| `fields.outreachAttempts.sourceNoteIds` | array of integer |  |
| `fields.responseStatus` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.responseStatus.fieldKey` | string, or null |  |
| `fields.responseStatus.value` | any, or null |  |
| `fields.responseStatus.sourceActionIds` | array of integer |  |
| `fields.responseStatus.sourceNoteIds` | array of integer |  |
| `fields.responseSentiment` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.responseSentiment.fieldKey` | string, or null |  |
| `fields.responseSentiment.value` | any, or null |  |
| `fields.responseSentiment.sourceActionIds` | array of integer |  |
| `fields.responseSentiment.sourceNoteIds` | array of integer |  |
| `fields.emailStatus` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.emailStatus.fieldKey` | string, or null |  |
| `fields.emailStatus.value` | any, or null |  |
| `fields.emailStatus.sourceActionIds` | array of integer |  |
| `fields.emailStatus.sourceNoteIds` | array of integer |  |
| `fields.linkedinStatus` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.linkedinStatus.fieldKey` | string, or null |  |
| `fields.linkedinStatus.value` | any, or null |  |
| `fields.linkedinStatus.sourceActionIds` | array of integer |  |
| `fields.linkedinStatus.sourceNoteIds` | array of integer |  |
| `fields.whatsappStatus` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.whatsappStatus.fieldKey` | string, or null |  |
| `fields.whatsappStatus.value` | any, or null |  |
| `fields.whatsappStatus.sourceActionIds` | array of integer |  |
| `fields.whatsappStatus.sourceNoteIds` | array of integer |  |
| `fields.meetingStatus` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.meetingStatus.fieldKey` | string, or null |  |
| `fields.meetingStatus.value` | any, or null |  |
| `fields.meetingStatus.sourceActionIds` | array of integer |  |
| `fields.meetingStatus.sourceNoteIds` | array of integer |  |
| `fields.meetingDate` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.meetingDate.fieldKey` | string, or null |  |
| `fields.meetingDate.value` | any, or null |  |
| `fields.meetingDate.sourceActionIds` | array of integer |  |
| `fields.meetingDate.sourceNoteIds` | array of integer |  |
| `fields.requirementReceived` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.requirementReceived.fieldKey` | string, or null |  |
| `fields.requirementReceived.value` | any, or null |  |
| `fields.requirementReceived.sourceActionIds` | array of integer |  |
| `fields.requirementReceived.sourceNoteIds` | array of integer |  |
| `fields.sampleRequested` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.sampleRequested.fieldKey` | string, or null |  |
| `fields.sampleRequested.value` | any, or null |  |
| `fields.sampleRequested.sourceActionIds` | array of integer |  |
| `fields.sampleRequested.sourceNoteIds` | array of integer |  |
| `fields.sampleSent` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.sampleSent.fieldKey` | string, or null |  |
| `fields.sampleSent.value` | any, or null |  |
| `fields.sampleSent.sourceActionIds` | array of integer |  |
| `fields.sampleSent.sourceNoteIds` | array of integer |  |
| `fields.sampleFeedback` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.sampleFeedback.fieldKey` | string, or null |  |
| `fields.sampleFeedback.value` | any, or null |  |
| `fields.sampleFeedback.sourceActionIds` | array of integer |  |
| `fields.sampleFeedback.sourceNoteIds` | array of integer |  |
| `fields.quotationSent` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.quotationSent.fieldKey` | string, or null |  |
| `fields.quotationSent.value` | any, or null |  |
| `fields.quotationSent.sourceActionIds` | array of integer |  |
| `fields.quotationSent.sourceNoteIds` | array of integer |  |
| `fields.quotationValue` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.quotationValue.fieldKey` | string, or null |  |
| `fields.quotationValue.value` | any, or null |  |
| `fields.quotationValue.sourceActionIds` | array of integer |  |
| `fields.quotationValue.sourceNoteIds` | array of integer |  |
| `fields.objection` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.objection.fieldKey` | string, or null |  |
| `fields.objection.value` | any, or null |  |
| `fields.objection.sourceActionIds` | array of integer |  |
| `fields.objection.sourceNoteIds` | array of integer |  |
| `fields.nextFollowUpDate` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.nextFollowUpDate.fieldKey` | string, or null |  |
| `fields.nextFollowUpDate.value` | any, or null |  |
| `fields.nextFollowUpDate.sourceActionIds` | array of integer |  |
| `fields.nextFollowUpDate.sourceNoteIds` | array of integer |  |
| `fields.nextAction` | object | One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The ids say which actions and notes it was worked out from. |
| `fields.nextAction.fieldKey` | string, or null |  |
| `fields.nextAction.value` | any, or null |  |
| `fields.nextAction.sourceActionIds` | array of integer |  |
| `fields.nextAction.sourceNoteIds` | array of integer |  |

#### `POST /api/v1/notes-actions/note/create/`

**Create a note or reply**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Write a note about an active company: an internal record, kept apart from public research and never turned into an evidence claim. Optionally tie it to a contact or an action of the same company, comment on one claim (`about_claim_id`), reply to a top-level note (`parent_note_id`; replies go one level deep) and link the claims it relies on (`evidence_claim_ids`; only linked, never changed). Status is USER_PROVIDED unless you say CONFLICTING (it contradicts a known claim) or VERIFIED, which is refused unless a VERIFIED claim is linked. The author is the signed-in user. The body is personal data and is never logged.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `note_type` | string enum | no | one of `CALL`, `MEETING`, `EMAIL`, `WHATSAPP`, `REQUIREMENT`, `OBJECTION`, `SAMPLE_FEEDBACK`, `GENERAL`; * `CALL` - Call * `MEETING` - Meeting * `EMAIL` - Email * `WHATSAPP` - Whatsapp * `REQUIREMENT` - Requirement * `OBJECTION` - Objection * `SAMPLE_FEEDBACK` - Sample Feedback * `GENERAL` - General |
| `contact_id` | integer, or null | no | min 1 |
| `action_id` | integer, or null | no | min 1 |
| `about_claim_id` | integer, or null | no | min 1 |
| `evidence_claim_ids` | array of integer | no |  |
| `verification_status` | string enum | no | one of `USER_PROVIDED`, `CONFLICTING`, `VERIFIED`; * `USER_PROVIDED` - USER PROVIDED * `CONFLICTING` - CONFLICTING * `VERIFIED` - VERIFIED |
| `company_id` | integer | yes | min 1 |
| `content` | string | yes | max length 5000 |
| `parent_note_id` | integer, or null | no | min 1 |

Response `data` (The created note; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `noteId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionId` | integer, or null |  |
| `aboutClaimId` | integer, or null |  |
| `parentNoteId` | integer, or null |  |
| `noteType` | string |  |
| `content` | string |  |
| `verificationStatus` | string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `replyCount` | integer |  |
| `evidenceClaimCount` | integer |  |
| `evidenceClaimIds` | array of integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/notes-actions/note/delete/`

**Delete a note (author only)**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate a note (soft delete; the row stays for audit). Only its author (403 otherwise). A note that still has replies cannot be deleted (409): their authors remove them first.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `note_id` | integer | yes | Note id |

Response `data` (Note deactivated; camelCase):

#### `GET /api/v1/notes-actions/note/get/`

**Get one note**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Get one note, with the ids of the claims it links (`evidenceClaimIds`). Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `note_id` | integer | yes | Note id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The note; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `noteId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionId` | integer, or null |  |
| `aboutClaimId` | integer, or null |  |
| `parentNoteId` | integer, or null |  |
| `noteType` | string |  |
| `content` | string |  |
| `verificationStatus` | string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `replyCount` | integer |  |
| `evidenceClaimCount` | integer |  |
| `evidenceClaimIds` | array of integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/note/get_all/`

**List notes**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

List notes, newest first, a page at a time. Conflicting notes are never hidden: filter on `verification_status` to find them. `top_level_only=true` leaves out replies; `parent_note_id` lists one thread. Every row has `replyCount` and `evidenceClaimCount`. `search_key` looks in the body. Notes of a deactivated company are never returned (404 when company_id points at one). Sort with response field names (noteId, createdAt, updatedAt, noteType, verificationStatus); filter_key: noteType, verificationStatus, companyId, contactId, actionId, aboutClaimId, parentNoteId, createdById.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `about_claim_id` | integer | no | Only notes about this claim |
| `action_id` | integer | no | Only notes tied to this action |
| `company_id` | integer | no | Only notes of this company |
| `contact_id` | integer | no | Only notes about this contact |
| `created_by_id` | integer | no | Only notes written by this user |
| `filter_key` | string enum | no | one of `aboutClaimId`, `actionId`, `companyId`, `contactId`, `createdById`, `noteType`, `parentNoteId`, `verificationStatus`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `note_type` | string enum | no | one of `CALL`, `EMAIL`, `GENERAL`, `MEETING`, `OBJECTION`, `REQUIREMENT`, `SAMPLE_FEEDBACK`, `WHATSAPP` |
| `page_num` | integer | no | default `1`; Page number |
| `parent_note_id` | integer | no | Only the replies to this note |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `top_level_only` | boolean | no | default `False` |
| `values` | string | no | Comma separated response fields to return |
| `verification_status` | string enum | no | one of `CONFLICTING`, `INFERRED`, `UNVERIFIED`, `USER_PROVIDED`, `VERIFIED` |

Response `data` (A page of notes; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].noteId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].contactId` | integer, or null |  |
| `data[].contactName` | string, or null |  |
| `data[].actionId` | integer, or null |  |
| `data[].aboutClaimId` | integer, or null |  |
| `data[].parentNoteId` | integer, or null |  |
| `data[].noteType` | string |  |
| `data[].content` | string |  |
| `data[].verificationStatus` | string |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].replyCount` | integer |  |
| `data[].evidenceClaimCount` | integer |  |
| `data[].evidenceClaimIds` | array of integer |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/note/update/`

**Update a note (author only)**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change a note. Only its author (403 for anyone else, admins included). Send only what changes: a contact, action or claim link set to null is removed; the body, type and status cannot be cleared. `evidence_claim_ids` replaces the linked claims. A note cannot move to another company or thread. VERIFIED needs a linked VERIFIED claim, also after unlinking. Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `note_type` | string enum | no | one of `CALL`, `MEETING`, `EMAIL`, `WHATSAPP`, `REQUIREMENT`, `OBJECTION`, `SAMPLE_FEEDBACK`, `GENERAL`; * `CALL` - Call * `MEETING` - Meeting * `EMAIL` - Email * `WHATSAPP` - Whatsapp * `REQUIREMENT` - Requirement * `OBJECTION` - Objection * `SAMPLE_FEEDBACK` - Sample Feedback * `GENERAL` - General |
| `contact_id` | integer, or null | no | min 1 |
| `action_id` | integer, or null | no | min 1 |
| `about_claim_id` | integer, or null | no | min 1 |
| `evidence_claim_ids` | array of integer | no |  |
| `verification_status` | string enum | no | one of `USER_PROVIDED`, `CONFLICTING`, `VERIFIED`; * `USER_PROVIDED` - USER PROVIDED * `CONFLICTING` - CONFLICTING * `VERIFIED` - VERIFIED |
| `note_id` | integer | yes | min 1 |
| `expected_updated_at` | string (date-time) | no |  |
| `content` | string | no | max length 5000 |

Response `data` (The updated note; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `noteId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `actionId` | integer, or null |  |
| `aboutClaimId` | integer, or null |  |
| `parentNoteId` | integer, or null |  |
| `noteType` | string |  |
| `content` | string |  |
| `verificationStatus` | string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `replyCount` | integer |  |
| `evidenceClaimCount` | integer |  |
| `evidenceClaimIds` | array of integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/suggestion/accept/`

**Accept a suggestion as an action**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Accept a suggestion (the UI's "Use suggestion"). Any signed-in person can. In one transaction this creates exactly one action recorded as created by you (assigned to nobody unless `assigned_to_id` is sent) and marks the suggestion ACCEPTED. 409 when its contact is marked do not contact. Optional overrides: `assigned_to_id`, `due_at`, `priority`, `title`, `message`. The action is a DRAFT unless both an assignee and a due time are known, otherwise OPEN. A suggestion can be decided once: accepting or dismissing it again is a 409. Later edits to the action never touch the suggestion. Nothing is sent.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `suggestion_id` | integer | yes | min 1 |
| `assigned_to_id` | integer | no | min 1 |
| `due_at` | string (date-time) | no |  |
| `priority` | string enum | no | one of `LOW`, `MEDIUM`, `HIGH`; * `LOW` - Low * `MEDIUM` - Medium * `HIGH` - High |
| `title` | string | no | max length 255 |
| `message` | string | no | max length 10000 |

Response `data` (The suggestion and the action it created; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `suggestion` | object | A recommendation, labelled as one. Every field is optional because callers may select columns with `values`. `evidenceClaimIds` is returned by get, accept and dismiss (lists have `evidenceClaimCount`). |
| `suggestion.label` | string |  |
| `suggestion.suggestionId` | integer |  |
| `suggestion.companyId` | integer |  |
| `suggestion.companyName` | string |  |
| `suggestion.contactId` | integer, or null |  |
| `suggestion.contactName` | string, or null |  |
| `suggestion.suggestionType` | string |  |
| `suggestion.title` | string |  |
| `suggestion.body` | string |  |
| `suggestion.rationale` | string |  |
| `suggestion.missingInformation` | string |  |
| `suggestion.suggestedWindow` | string, or null |  |
| `suggestion.priorityHint` | string, or null |  |
| `suggestion.verificationStatus` | string |  |
| `suggestion.confidence` | integer, or null |  |
| `suggestion.generatedBy` | string |  |
| `suggestion.researchRunId` | integer, or null |  |
| `suggestion.generatedAt` | string (date-time) |  |
| `suggestion.state` | string |  |
| `suggestion.decidedById` | integer, or null |  |
| `suggestion.decidedByName` | string, or null |  |
| `suggestion.decidedAt` | string (date-time), or null |  |
| `suggestion.decisionReason` | string, or null |  |
| `suggestion.overrideReason` | string, or null |  |
| `suggestion.acceptedActionId` | integer, or null |  |
| `suggestion.evidenceClaimCount` | integer |  |
| `suggestion.evidenceSourceCategoryCount` | integer |  |
| `suggestion.evidenceClaimIds` | array of integer |  |
| `suggestion.createdAt` | string (date-time) |  |
| `suggestion.updatedAt` | string (date-time) |  |
| `action` | object | An action as the API returns it. Every field is optional because callers may select columns with `values`. `isOverdue` is computed (open or in progress and past its due time); it is never stored. |
| `action.actionId` | integer |  |
| `action.companyId` | integer |  |
| `action.companyName` | string |  |
| `action.contactId` | integer, or null |  |
| `action.contactName` | string, or null |  |
| `action.actionType` | string |  |
| `action.channel` | string, or null |  |
| `action.title` | string |  |
| `action.subject` | string, or null |  |
| `action.message` | string, or null |  |
| `action.status` | string |  |
| `action.priority` | string |  |
| `action.dueAt` | string (date-time), or null |  |
| `action.assignedToId` | integer, or null |  |
| `action.assignedToName` | string, or null |  |
| `action.outcome` | string, or null |  |
| `action.responseSentiment` | string, or null |  |
| `action.outcomeNote` | string, or null |  |
| `action.quotationValue` | string (decimal), or null |  |
| `action.quotationCurrency` | string, or null |  |
| `action.completedAt` | string (date-time), or null |  |
| `action.closedById` | integer, or null | Who finished or cancelled it; null while open and for actions closed before this was recorded |
| `action.closedByName` | string, or null |  |
| `action.sentAt` | string (date-time), or null | When TradePilot emailed it (`action/send`); null when it was never sent from here |
| `action.origin` | string |  |
| `action.sourceSuggestionId` | integer, or null |  |
| `action.createdById` | integer |  |
| `action.createdByName` | string |  |
| `action.isOverdue` | boolean |  |
| `action.createdAt` | string (date-time) |  |
| `action.updatedAt` | string (date-time) |  |

#### `PUT /api/v1/notes-actions/suggestion/dismiss/`

**Dismiss a suggestion with a reason**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Dismiss a suggestion. Any signed-in person can. A `decision_reason` is required; it is stored with who dismissed it and when. A suggestion can be decided once (409 otherwise).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `suggestion_id` | integer | yes | min 1 |
| `decision_reason` | string | yes | max length 5000 |

Response `data` (The dismissed suggestion; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `label` | string |  |
| `suggestionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `suggestionType` | string |  |
| `title` | string |  |
| `body` | string |  |
| `rationale` | string |  |
| `missingInformation` | string |  |
| `suggestedWindow` | string, or null |  |
| `priorityHint` | string, or null |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `generatedBy` | string |  |
| `researchRunId` | integer, or null |  |
| `generatedAt` | string (date-time) |  |
| `state` | string |  |
| `decidedById` | integer, or null |  |
| `decidedByName` | string, or null |  |
| `decidedAt` | string (date-time), or null |  |
| `decisionReason` | string, or null |  |
| `overrideReason` | string, or null |  |
| `acceptedActionId` | integer, or null |  |
| `evidenceClaimCount` | integer |  |
| `evidenceSourceCategoryCount` | integer |  |
| `evidenceClaimIds` | array of integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/suggestion/get/`

**Get one suggestion**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

A suggestion is a recommendation, never confirmed buyer intent: it is INFERRED, carries its rationale, confidence and the claims it cites, and `evidenceSourceCategoryCount` (distinct source types among those claims). Get one suggestion, with the ids of the claims it cites (`evidenceClaimIds`). Suggestions cannot be created or edited over HTTP.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `suggestion_id` | integer | yes | Suggestion id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The suggestion; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `label` | string |  |
| `suggestionId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `contactId` | integer, or null |  |
| `contactName` | string, or null |  |
| `suggestionType` | string |  |
| `title` | string |  |
| `body` | string |  |
| `rationale` | string |  |
| `missingInformation` | string |  |
| `suggestedWindow` | string, or null |  |
| `priorityHint` | string, or null |  |
| `verificationStatus` | string |  |
| `confidence` | integer, or null |  |
| `generatedBy` | string |  |
| `researchRunId` | integer, or null |  |
| `generatedAt` | string (date-time) |  |
| `state` | string |  |
| `decidedById` | integer, or null |  |
| `decidedByName` | string, or null |  |
| `decidedAt` | string (date-time), or null |  |
| `decisionReason` | string, or null |  |
| `overrideReason` | string, or null |  |
| `acceptedActionId` | integer, or null |  |
| `evidenceClaimCount` | integer |  |
| `evidenceSourceCategoryCount` | integer |  |
| `evidenceClaimIds` | array of integer |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/suggestion/get_all/`

**List suggestions**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

A suggestion is a recommendation, never confirmed buyer intent: it is INFERRED, carries its rationale, confidence and the claims it cites, and `evidenceSourceCategoryCount` (distinct source types among those claims). List suggestions, newest first, a page at a time. Low-confidence suggestions are never hidden: every row has its confidence, and `min_confidence` is a filter you choose. A research gap (`suggestionType=RESEARCH_GAP`) says what is missing and why (for example identity not yet confirmed). Suggestions of a deactivated company are never returned (404 when company_id points at one). Sort with response field names (suggestionId, generatedAt, confidence, state, suggestionType); filter_key: state, suggestionType, verificationStatus, companyId, contactId.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no | Only suggestions for this company |
| `contact_id` | integer | no | Only suggestions about this contact |
| `filter_key` | string enum | no | one of `companyId`, `contactId`, `state`, `suggestionType`, `verificationStatus`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `min_confidence` | integer | no | Only suggestions with at least this confidence (0 to 100) |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `state` | string enum | no | one of `ACCEPTED`, `DISMISSED`, `SUGGESTED` |
| `suggestion_type` | string enum | no | one of `APPROACH`, `CONTACT_TO_APPROACH`, `NEXT_ACTION`, `OPENING_MESSAGE`, `RESEARCH_GAP`, `TIMING` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |
| `verification_status` | string enum | no | one of `CONFLICTING`, `INFERRED`, `UNVERIFIED`, `USER_PROVIDED`, `VERIFIED` |

Response `data` (A page of suggestions; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].label` | string |  |
| `data[].suggestionId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].contactId` | integer, or null |  |
| `data[].contactName` | string, or null |  |
| `data[].suggestionType` | string |  |
| `data[].title` | string |  |
| `data[].body` | string |  |
| `data[].rationale` | string |  |
| `data[].missingInformation` | string |  |
| `data[].suggestedWindow` | string, or null |  |
| `data[].priorityHint` | string, or null |  |
| `data[].verificationStatus` | string |  |
| `data[].confidence` | integer, or null |  |
| `data[].generatedBy` | string |  |
| `data[].researchRunId` | integer, or null |  |
| `data[].generatedAt` | string (date-time) |  |
| `data[].state` | string |  |
| `data[].decidedById` | integer, or null |  |
| `data[].decidedByName` | string, or null |  |
| `data[].decidedAt` | string (date-time), or null |  |
| `data[].decisionReason` | string, or null |  |
| `data[].overrideReason` | string, or null |  |
| `data[].acceptedActionId` | integer, or null |  |
| `data[].evidenceClaimCount` | integer |  |
| `data[].evidenceSourceCategoryCount` | integer |  |
| `data[].evidenceClaimIds` | array of integer |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `GET /api/v1/notes-actions/timeline/get_all/`

**List a company's or contact's history**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The history of one company or one contact (send `company_id`, `contact_id` or both): its notes, its actions and the decisions taken on suggestions, merged and in time order, newest first unless `sort_order=asc`. A note happens when it was written, an action when it was finished (DONE) or otherwise created, a suggestion decision when it was made; suggestions nobody has decided are not history. Each item has a `kind` (NOTE, ACTION, SUGGESTION_DECISION) and the fields of the other kinds are null. `kind` narrows the list. `from_date` / `to_date` (DD-MM-YY, both days included) bound when things happened. A page past the last is a 400; a missing or deactivated company or contact is a 404. Read-only.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no | Company id |
| `contact_id` | integer | no | Contact id |
| `from_date` | string | no | On or after this day (DD-MM-YY) |
| `kind` | string enum | no | one of `ACTION`, `NOTE`, `SUGGESTION_DECISION` |
| `limit` | integer | no |  |
| `page_num` | integer | no | default `1` |
| `sort_order` | string enum | no | one of `asc`, `desc`; default `desc` |
| `to_date` | string | no | On or before this day (DD-MM-YY) |

Response `data` (A page of the history; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].kind` | string |  |
| `data[].id` | integer |  |
| `data[].occurredAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |
| `data[].title` | string |  |
| `data[].companyId` | integer |  |
| `data[].contactId` | integer, or null |  |
| `data[].contactName` | string, or null |  |
| `data[].actorId` | integer, or null |  |
| `data[].actorName` | string, or null |  |
| `data[].noteType` | string, or null |  |
| `data[].content` | string, or null |  |
| `data[].verificationStatus` | string, or null |  |
| `data[].parentNoteId` | integer, or null |  |
| `data[].replyCount` | integer, or null |  |
| `data[].actionType` | string, or null |  |
| `data[].channel` | string, or null |  |
| `data[].status` | string, or null |  |
| `data[].priority` | string, or null |  |
| `data[].outcome` | string, or null |  |
| `data[].dueAt` | string (date-time), or null |  |
| `data[].isOverdue` | boolean, or null |  |
| `data[].assignedToName` | string, or null |  |
| `data[].closedByName` | string, or null | Who finished or cancelled the action; null otherwise |
| `data[].suggestionType` | string, or null |  |
| `data[].state` | string, or null |  |
| `data[].decisionReason` | string, or null |  |
| `data[].acceptedActionId` | integer, or null |  |

### Group: profile

#### `PUT /api/v1/profile/field/clear/`

**Clear a sales-owned profile field**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Empty a sales-owned profile field. A person records that the field is now empty: the history stays and the field shows no value. Same access rules as update. A field with no value is a 409.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `field_key` | string | yes | max length 255 |

Response `data` (The field after the change; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `label` | string |  |
| `uiGroup` | string, or null |  |
| `dataType` | string |  |
| `cardinality` | string |  |
| `ownerType` | string |  |
| `enumValues` | any, or null |  |
| `allowUserEntry` | boolean |  |
| `dictionaryStatus` | string |  |
| `value` | any, or null |  |
| `verificationStatus` | string, or null |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `hasConflict` | boolean |  |
| `conflictSetId` | integer, or null |  |
| `claimCount` | integer |  |
| `hasRestrictedEvidence` | boolean |  |
| `openGaps` | array of object |  |
| `openGaps[].gapId` | integer |  |
| `openGaps[].reason` | string |  |
| `openGaps[].description` | string |  |

#### `PUT /api/v1/profile/field/update/`

**Set a sales-owned profile field**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Set a sales-owned profile field (Opportunity Stage, Value, Probability, Expected Order Date, PO Status, First Order Value, Repeat Order Potential, Customer Status, Negotiation Status ...) by `field_key`. The change becomes a USER_PROVIDED claim attributed to the signed-in person; earlier claims are replaced as the current value but stay as history. `value` is checked against the dictionary row (data type, allowed values) and must not be null (use clear). Opportunity Stage must be Research, Contacted, Qualified, Quotation, Negotiation, Won or Lost; Probability 0 to 100; Opportunity Value and First Order Value 0 or more, under one trillion, at most 2 decimals (400 otherwise). Allowed for the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise). Only sales-owned fields (403 for any other); Sales Owner is the company's owner and is changed with `companies/company/update` (409). Returns the field as `profile/get` shows it.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `field_key` | string | yes | max length 255 |
| `value` | any | yes |  |

Response `data` (The field after the change; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `fieldDefinitionId` | integer |  |
| `fieldKey` | string |  |
| `label` | string |  |
| `uiGroup` | string, or null |  |
| `dataType` | string |  |
| `cardinality` | string |  |
| `ownerType` | string |  |
| `enumValues` | any, or null |  |
| `allowUserEntry` | boolean |  |
| `dictionaryStatus` | string |  |
| `value` | any, or null |  |
| `verificationStatus` | string, or null |  |
| `confidence` | integer, or null |  |
| `lastVerifiedAt` | string (date-time), or null |  |
| `hasConflict` | boolean |  |
| `conflictSetId` | integer, or null |  |
| `claimCount` | integer |  |
| `hasRestrictedEvidence` | boolean |  |
| `openGaps` | array of object |  |
| `openGaps[].gapId` | integer |  |
| `openGaps[].reason` | string |  |
| `openGaps[].description` | string |  |

#### `GET /api/v1/profile/get/`

**Get a company profile**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The company profile: every live dictionary field, grouped by module, with its current value, verification status (VERIFIED, USER_PROVIDED, INFERRED, UNVERIFIED or CONFLICTING), confidence, last verified date, conflict flag, the number of claims behind the value and the open research gaps. A field nobody has researched has `verificationStatus: null` (unknown). Sales Owner is served from the company's owner. The score fields (opportunity score, sales priority, account/product fit, buying signal, decision-maker access, research confidence) come from the current score and its dimensions, and last researched date and research status from the latest run that was not cancelled, all as INFERRED (null when unknown). A value that rests only on claims from RESTRICTED sources is withheld (`hasRestrictedEvidence: true`, value null). The 20 engagement facts (first outreach, last contact, response, meeting, sample, quotation...) are worked out from follow-ups and notes and are not listed here: read them at `notes-actions/engagement/get/`. Read-only: values change only through evidence intake.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The profile; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `companyName` | string |  |
| `companyGaps` | array of object |  |
| `companyGaps[].gapId` | integer |  |
| `companyGaps[].reason` | string |  |
| `companyGaps[].description` | string |  |
| `modules` | array of object |  |
| `modules[].module` | string |  |
| `modules[].fields` | array of object |  |
| `modules[].fields[].fieldDefinitionId` | integer |  |
| `modules[].fields[].fieldKey` | string |  |
| `modules[].fields[].label` | string |  |
| `modules[].fields[].uiGroup` | string, or null |  |
| `modules[].fields[].dataType` | string |  |
| `modules[].fields[].cardinality` | string |  |
| `modules[].fields[].ownerType` | string |  |
| `modules[].fields[].enumValues` | any, or null |  |
| `modules[].fields[].allowUserEntry` | boolean |  |
| `modules[].fields[].dictionaryStatus` | string |  |
| `modules[].fields[].value` | any, or null |  |
| `modules[].fields[].verificationStatus` | string, or null |  |
| `modules[].fields[].confidence` | integer, or null |  |
| `modules[].fields[].lastVerifiedAt` | string (date-time), or null |  |
| `modules[].fields[].hasConflict` | boolean |  |
| `modules[].fields[].conflictSetId` | integer, or null |  |
| `modules[].fields[].claimCount` | integer |  |
| `modules[].fields[].hasRestrictedEvidence` | boolean |  |
| `modules[].fields[].openGaps` | array of object |  |
| `modules[].fields[].openGaps[].gapId` | integer |  |
| `modules[].fields[].openGaps[].reason` | string |  |
| `modules[].fields[].openGaps[].description` | string |  |

### Group: research

#### `GET /api/v1/research/brief/get/`

**Get a company's opportunity brief**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The company page's opportunity brief, assembled from stored data only (no model is called): key profile facts with their status and confidence, the latest score, the newest run's product recommendations, open suggestions, key contacts (the five most relevant: buying role, then seniority, then influence; name, title and buying role only; people marked do-not-contact are left out), and the number of open conflicts and gaps. Recommendations carry `label: Recommendation` and are never buyer intent. Claims from RESTRICTED sources are not counted. Read-only.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The brief; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `companyName` | string |  |
| `identityConfidence` | integer, or null |  |
| `facts` | array of object |  |
| `facts[].fieldKey` | string |  |
| `facts[].label` | string |  |
| `facts[].value` | any, or null |  |
| `facts[].verificationStatus` | string, or null |  |
| `facts[].confidence` | integer, or null |  |
| `facts[].claimCount` | integer |  |
| `score` | object, or null |  |
| `score.scoreId` | integer |  |
| `score.overallScore` | integer, or null |  |
| `score.priorityTier` | string, or null |  |
| `score.configVersion` | integer |  |
| `score.computedAt` | string (date-time) |  |
| `score.scoredByType` | string |  |
| `score.systemScore` | integer, or null | The latest system score, whatever is current |
| `opportunities` | array of object |  |
| `opportunities[].kind` | string |  |
| `opportunities[].rank` | integer, or null |  |
| `opportunities[].title` | string |  |
| `opportunities[].rationale` | string |  |
| `opportunities[].gapDescription` | string, or null |  |
| `opportunities[].verificationStatus` | string |  |
| `opportunities[].claimCount` | integer |  |
| `opportunities[].label` | string |  |
| `suggestions` | array of object |  |
| `suggestions[].suggestionId` | integer |  |
| `suggestions[].suggestionType` | string |  |
| `suggestions[].title` | string |  |
| `suggestions[].priorityHint` | string, or null |  |
| `suggestions[].confidence` | integer, or null |  |
| `suggestions[].verificationStatus` | string |  |
| `suggestions[].label` | string |  |
| `keyContacts` | array of object |  |
| `keyContacts[].contactId` | integer |  |
| `keyContacts[].fullName` | string |  |
| `keyContacts[].jobTitle` | string, or null |  |
| `keyContacts[].buyingRole` | string, or null |  |
| `openConflicts` | integer |  |
| `openGaps` | integer |  |
| `note` | string |  |

#### `GET /api/v1/research/coverage/get/`

**Get a company's source coverage**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Which source layers (registries, trade data, GLEIF, Apollo, company website, directories, LinkedIn, retailers, trade fairs, news and hiring, social, entered by people) have current evidence for the company, with claim and field counts; the fields whose evidence comes from fewer source categories than the dictionary asks for; and the open gaps by reason. `NOT_FOUND` means nothing is stored, not that it was checked and found empty. Claims from RESTRICTED sources are not counted. Read-only.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | Company id |

Response `data` (The coverage; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyId` | integer |  |
| `companyName` | string |  |
| `layers` | array of object |  |
| `layers[].layer` | string |  |
| `layers[].sourceTypes` | array of string |  |
| `layers[].status` | string enum | one of `FOUND`, `NOT_FOUND`; * `FOUND` - FOUND * `NOT_FOUND` - NOT_FOUND |
| `layers[].claimCount` | integer |  |
| `layers[].fieldCount` | integer |  |
| `layers[].latestEvidenceAt` | string (date-time), or null |  |
| `layersFound` | integer |  |
| `layersTotal` | integer |  |
| `fieldsWithEvidence` | integer |  |
| `fieldsBelowMinimumCategories` | array of object |  |
| `fieldsBelowMinimumCategories[].fieldKey` | string |  |
| `fieldsBelowMinimumCategories[].label` | string |  |
| `fieldsBelowMinimumCategories[].categoriesFound` | integer |  |
| `fieldsBelowMinimumCategories[].categoriesNeeded` | integer |  |
| `openGapsByReason` | array of object |  |
| `openGapsByReason[].reason` | string |  |
| `openGapsByReason[].count` | integer |  |

#### `POST /api/v1/research/criteria/create/`

**Save a research criteria set**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Save which questions to answer, how deep to go, how recent events must be and which sources to use. Any signed-in user; the set is shared. Take the keys from `research/criteria/options/get/`. Keep web search or the website reader on. At the end of a run the evidence threshold opens a 'needs a second source' gap for fields resting on one kind of source. The name must be new (409 otherwise).

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `depth` | string enum | no | one of `STANDARD`, `COMPREHENSIVE`, `DEEP_DIVE`; * `STANDARD` - Standard * `COMPREHENSIVE` - Comprehensive * `DEEP_DIVE` - Deep Dive |
| `evidence_threshold` | string enum | no | one of `ANY_SOURCE`, `PREFER_CORROBORATED`, `TWO_INDEPENDENT`; * `ANY_SOURCE` - Any Source * `PREFER_CORROBORATED` - Prefer Corroborated * `TWO_INDEPENDENT` - Two Independent |
| `recency` | string enum | no | one of `DAYS_90`, `MONTHS_12`, `MONTHS_24`; * `DAYS_90` - Days 90 * `MONTHS_12` - Months 12 * `MONTHS_24` - Months 24 |
| `name` | string | yes | max length 150 |
| `questions` | array of string | yes |  |
| `sources` | array of string | yes |  |

Response `data` (The new criteria set; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `criteriaId` | integer |  |
| `name` | string |  |
| `questions` | array of string |  |
| `depth` | string |  |
| `evidenceThreshold` | string |  |
| `recency` | string |  |
| `sources` | array of string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/research/criteria/delete/`

**Delete a research criteria set**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate a saved set. Any signed-in user can read and use a set; only its creator, a MANAGER or an ADMIN changes or deletes it. Runs that used it keep their copy of the choices.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `criteria_id` | integer | yes | Criteria set id |

Response `data` (Criteria set deactivated; camelCase):

#### `GET /api/v1/research/criteria/get/`

**Get one research criteria set**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One saved set. Any signed-in user. Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `criteria_id` | integer | yes | Criteria set id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The criteria set; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `criteriaId` | integer |  |
| `name` | string |  |
| `questions` | array of string |  |
| `depth` | string |  |
| `evidenceThreshold` | string |  |
| `recency` | string |  |
| `sources` | array of string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/research/criteria/get_all/`

**List research criteria sets**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Saved sets, by name. Any signed-in user. `search_key` looks at the name; `depth`, `recency` and `created_by_id` filter. Sort with response field names.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `created_by_id` | integer | no |  |
| `depth` | string enum | no | one of `COMPREHENSIVE`, `DEEP_DIVE`, `STANDARD` |
| `filter_key` | string enum | no | one of `created_by_id`, `depth`, `recency`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `recency` | string enum | no | one of `DAYS_90`, `MONTHS_12`, `MONTHS_24` |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of criteria sets; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].criteriaId` | integer |  |
| `data[].name` | string |  |
| `data[].questions` | array of string |  |
| `data[].depth` | string |  |
| `data[].evidenceThreshold` | string |  |
| `data[].recency` | string |  |
| `data[].sources` | array of string |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `GET /api/v1/research/criteria/options/get/`

**Choices for a research criteria form**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The twelve questions, the depths with the calls a run may make at each, the evidence thresholds (`enforced` true: applied when a run ends), the recency windows and the sources with their current state. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The choices; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `questions` | array of object |  |
| `questions[].value` | string |  |
| `questions[].label` | string |  |
| `depths` | array of object |  |
| `depths[].value` | string |  |
| `depths[].label` | string |  |
| `depths[].searchBudget` | integer | Calls a run may make at this depth, from the server's setting |
| `evidenceThresholds` | array of object |  |
| `evidenceThresholds[].value` | string |  |
| `evidenceThresholds[].label` | string |  |
| `evidenceThresholds[].enforced` | boolean | true: a run applies the choice when it ends |
| `recencies` | array of object |  |
| `recencies[].value` | string |  |
| `recencies[].label` | string |  |
| `recencies[].days` | integer |  |
| `sources` | array of object |  |
| `sources[].sourceKey` | string |  |
| `sources[].name` | string |  |
| `sources[].state` | string |  |

#### `PUT /api/v1/research/criteria/update/`

**Update a research criteria set**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change a saved set. Any signed-in user can read and use a set; only its creator, a MANAGER or an ADMIN changes or deletes it. Send only what changes. Runs that already happened keep the choices they used.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `depth` | string enum | no | one of `STANDARD`, `COMPREHENSIVE`, `DEEP_DIVE`; * `STANDARD` - Standard * `COMPREHENSIVE` - Comprehensive * `DEEP_DIVE` - Deep Dive |
| `evidence_threshold` | string enum | no | one of `ANY_SOURCE`, `PREFER_CORROBORATED`, `TWO_INDEPENDENT`; * `ANY_SOURCE` - Any Source * `PREFER_CORROBORATED` - Prefer Corroborated * `TWO_INDEPENDENT` - Two Independent |
| `recency` | string enum | no | one of `DAYS_90`, `MONTHS_12`, `MONTHS_24`; * `DAYS_90` - Days 90 * `MONTHS_12` - Months 12 * `MONTHS_24` - Months 24 |
| `criteria_id` | integer | yes | min 1 |
| `name` | string | no | max length 150 |
| `questions` | array of string | no |  |
| `sources` | array of string | no |  |

Response `data` (The updated criteria set; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `criteriaId` | integer |  |
| `name` | string |  |
| `questions` | array of string |  |
| `depth` | string |  |
| `evidenceThreshold` | string |  |
| `recency` | string |  |
| `sources` | array of string |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `PUT /api/v1/research/gap/close/`

**Close, set aside or reopen a research gap**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Set a gap to RESOLVED, WONT_RESOLVE or back to OPEN, with a required `note`. The gap is kept. Company creator, sales owner, MANAGER or ADMIN. Research does not raise a WONT_RESOLVE gap again for the same field and reason. 409 when the gap already has that status, or reopening would duplicate an open gap.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `gap_id` | integer | yes | min 1 |
| `status` | string enum | yes | one of `OPEN`, `RESOLVED`, `WONT_RESOLVE`; * `OPEN` - Open * `RESOLVED` - Resolved * `WONT_RESOLVE` - Wont Resolve |
| `note` | string | yes | max length 5000 |

Response `data` (The gap; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `gapId` | integer |  |
| `companyId` | integer |  |
| `fieldDefinitionId` | integer, or null |  |
| `fieldKey` | string, or null |  |
| `fieldLabel` | string, or null |  |
| `description` | string |  |
| `reason` | string |  |
| `recommendedResearch` | string |  |
| `status` | string |  |
| `runId` | integer, or null |  |
| `resolvedByClaimId` | integer, or null |  |
| `decidedById` | integer, or null |  |
| `decidedByName` | string, or null |  |
| `decidedAt` | string (date-time), or null |  |
| `decisionNote` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/research/gap/get_all/`

**List research gaps**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The Research Gap List: what is still unknown about a company and why (unknown, ambiguous, restricted, conflicting, unavailable, below the confidence threshold, needs verification), newest first. Gaps of a deactivated company are never returned (404 when company_id points at one). `search_key` looks in the description. Sort with response field names (gapId, createdAt, reason, status); filter_key: status, reason, companyId, fieldKey.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `field_key` | string | no |  |
| `filter_key` | string enum | no | one of `companyId`, `fieldKey`, `reason`, `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `reason` | string enum | no | one of `AMBIGUOUS`, `BELOW_THRESHOLD`, `CONFLICTING`, `NEEDS_VERIFICATION`, `RESTRICTED`, `UNAVAILABLE`, `UNKNOWN` |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `status` | string enum | no | one of `OPEN`, `RESOLVED`, `WONT_RESOLVE` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of research gaps; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].gapId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].fieldDefinitionId` | integer, or null |  |
| `data[].fieldKey` | string, or null |  |
| `data[].fieldLabel` | string, or null |  |
| `data[].description` | string |  |
| `data[].reason` | string |  |
| `data[].recommendedResearch` | string |  |
| `data[].status` | string |  |
| `data[].runId` | integer, or null |  |
| `data[].resolvedByClaimId` | integer, or null |  |
| `data[].decidedById` | integer, or null |  |
| `data[].decidedByName` | string, or null |  |
| `data[].decidedAt` | string (date-time), or null |  |
| `data[].decisionNote` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/research/run/cancel/`

**Cancel a research run**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Stop an active run. Steps that never started are skipped; evidence already stored stays. 409 when the run has already ended. Allowed for the person who requested it, the company's sales owner, a MANAGER or an ADMIN.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `run_id` | integer | yes | min 1 |

Response `data` (The run after cancelling; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `runId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `status` | string |  |
| `stopReason` | string, or null |  |
| `lane` | string |  |
| `identityConfidenceAtStart` | integer, or null |  |
| `identityConfidenceAtEnd` | integer, or null |  |
| `identityOverrideReason` | string, or null |  |
| `maxSourceQueries` | integer |  |
| `queriesUsed` | integer |  |
| `maxGroundedQueries` | integer |  |
| `groundedQueriesUsed` | integer |  |
| `criteriaId` | integer, or null | The saved set the run was asked with, if any |
| `criteriaName` | string, or null |  |
| `criteriaQuestions` | array of string, or null | A copy of what the run used; null for a run without criteria |
| `criteriaDepth` | string, or null |  |
| `criteriaEvidenceThreshold` | string, or null | Applied when the run ends: fields on one kind of source get a NEEDS_VERIFICATION gap |
| `criteriaRecencyDays` | integer, or null |  |
| `criteriaSources` | array of string, or null |  |
| `requestedById` | integer |  |
| `requestedByName` | string |  |
| `startedAt` | string (date-time), or null |  |
| `finishedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `steps` | array of object |  |
| `steps[].stepId` | integer |  |
| `steps[].agentType` | string |  |
| `steps[].position` | integer |  |
| `steps[].status` | string |  |
| `steps[].attempts` | integer |  |
| `steps[].queriesUsed` | integer |  |
| `steps[].addedEvidence` | boolean |  |
| `steps[].failureCode` | string |  |
| `steps[].startedAt` | string (date-time), or null |  |
| `steps[].finishedAt` | string (date-time), or null |  |
| `cost` | object |  |
| `cost.estimatedUsd` | string | Estimate at list price, e.g. $0.047500; the invoice is the truth |
| `cost.searches` | integer | Grounded searches that ran (the paid ones) |
| `cost.unpricedCalls` | integer | Paid calls whose model has no known price (counted as 0) |

#### `POST /api/v1/research/run/create/`

**Start a research run**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Ask for one AI research pass on a company. Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise). Answers 201 with the new run; the work then happens in the background, so poll `run/get`. 409 when the company already has an active run, when research cannot start now (the message says why: no key, no queue, provider not enabled) or when a daily limit is reached. `identity_override_reason` lets the run go on although the identity is below 95; it is kept on the run.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `identity_override_reason` | string, or null | no | max length 1000 |
| `criteria_id` | integer, or null | no | min 1 |

Response `data` (The new run; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `runId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `status` | string |  |
| `stopReason` | string, or null |  |
| `lane` | string |  |
| `identityConfidenceAtStart` | integer, or null |  |
| `identityConfidenceAtEnd` | integer, or null |  |
| `identityOverrideReason` | string, or null |  |
| `maxSourceQueries` | integer |  |
| `queriesUsed` | integer |  |
| `maxGroundedQueries` | integer |  |
| `groundedQueriesUsed` | integer |  |
| `criteriaId` | integer, or null | The saved set the run was asked with, if any |
| `criteriaName` | string, or null |  |
| `criteriaQuestions` | array of string, or null | A copy of what the run used; null for a run without criteria |
| `criteriaDepth` | string, or null |  |
| `criteriaEvidenceThreshold` | string, or null | Applied when the run ends: fields on one kind of source get a NEEDS_VERIFICATION gap |
| `criteriaRecencyDays` | integer, or null |  |
| `criteriaSources` | array of string, or null |  |
| `requestedById` | integer |  |
| `requestedByName` | string |  |
| `startedAt` | string (date-time), or null |  |
| `finishedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `steps` | array of object |  |
| `steps[].stepId` | integer |  |
| `steps[].agentType` | string |  |
| `steps[].position` | integer |  |
| `steps[].status` | string |  |
| `steps[].attempts` | integer |  |
| `steps[].queriesUsed` | integer |  |
| `steps[].addedEvidence` | boolean |  |
| `steps[].failureCode` | string |  |
| `steps[].startedAt` | string (date-time), or null |  |
| `steps[].finishedAt` | string (date-time), or null |  |
| `cost` | object |  |
| `cost.estimatedUsd` | string | Estimate at list price, e.g. $0.047500; the invoice is the truth |
| `cost.searches` | integer | Grounded searches that ran (the paid ones) |
| `cost.unpricedCalls` | integer | Paid calls whose model has no known price (counted as 0) |

#### `GET /api/v1/research/run/get/`

**Get one research run**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One run with its status, stop reason, calls used against its budget, every step in order (status, attempts, whether it added evidence, a short failure code) and an estimated cost at list price. Any signed-in user. STOPPED_THRESHOLDS_MET means every planned step finished, whatever the identity confidence. `groundedQueriesUsed` counts calls that were allowed to search; `cost.searches` counts the searches that actually ran (the paid ones).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `run_id` | integer | yes |  |

Response `data` (The run; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `runId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `status` | string |  |
| `stopReason` | string, or null |  |
| `lane` | string |  |
| `identityConfidenceAtStart` | integer, or null |  |
| `identityConfidenceAtEnd` | integer, or null |  |
| `identityOverrideReason` | string, or null |  |
| `maxSourceQueries` | integer |  |
| `queriesUsed` | integer |  |
| `maxGroundedQueries` | integer |  |
| `groundedQueriesUsed` | integer |  |
| `criteriaId` | integer, or null | The saved set the run was asked with, if any |
| `criteriaName` | string, or null |  |
| `criteriaQuestions` | array of string, or null | A copy of what the run used; null for a run without criteria |
| `criteriaDepth` | string, or null |  |
| `criteriaEvidenceThreshold` | string, or null | Applied when the run ends: fields on one kind of source get a NEEDS_VERIFICATION gap |
| `criteriaRecencyDays` | integer, or null |  |
| `criteriaSources` | array of string, or null |  |
| `requestedById` | integer |  |
| `requestedByName` | string |  |
| `startedAt` | string (date-time), or null |  |
| `finishedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |
| `steps` | array of object |  |
| `steps[].stepId` | integer |  |
| `steps[].agentType` | string |  |
| `steps[].position` | integer |  |
| `steps[].status` | string |  |
| `steps[].attempts` | integer |  |
| `steps[].queriesUsed` | integer |  |
| `steps[].addedEvidence` | boolean |  |
| `steps[].failureCode` | string |  |
| `steps[].startedAt` | string (date-time), or null |  |
| `steps[].finishedAt` | string (date-time), or null |  |
| `cost` | object |  |
| `cost.estimatedUsd` | string | Estimate at list price, e.g. $0.047500; the invoice is the truth |
| `cost.searches` | integer | Grounded searches that ran (the paid ones) |
| `cost.unpricedCalls` | integer | Paid calls whose model has no known price (counted as 0) |

#### `GET /api/v1/research/run/get_all/`

**List research runs**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Research runs, newest first (no steps; use `run/get` for those). Runs of a deactivated company are never returned (404 when company_id points at one). Sort with response field names (runId, createdAt, status, queriesUsed); filter_key: status, lane, companyId, requestedById. `search_key` looks at the company name; `from_date` and `to_date` at when the run was asked for.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `filter_key` | string enum | no | one of `companyId`, `lane`, `requestedById`, `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `lane` | string enum | no | one of `BULK`, `INTERACTIVE` |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `status` | string enum | no | one of `CANCELLED`, `FAILED`, `PLANNED`, `RUNNING`, `STOPPED_BUDGET`, `STOPPED_NO_PROGRESS`, `STOPPED_THRESHOLDS_MET` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of runs; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].runId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].status` | string |  |
| `data[].stopReason` | string, or null |  |
| `data[].lane` | string |  |
| `data[].identityConfidenceAtStart` | integer, or null |  |
| `data[].identityConfidenceAtEnd` | integer, or null |  |
| `data[].identityOverrideReason` | string, or null |  |
| `data[].maxSourceQueries` | integer |  |
| `data[].queriesUsed` | integer |  |
| `data[].maxGroundedQueries` | integer |  |
| `data[].groundedQueriesUsed` | integer |  |
| `data[].criteriaId` | integer, or null | The saved set the run was asked with, if any |
| `data[].criteriaName` | string, or null |  |
| `data[].criteriaQuestions` | array of string, or null | A copy of what the run used; null for a run without criteria |
| `data[].criteriaDepth` | string, or null |  |
| `data[].criteriaEvidenceThreshold` | string, or null | Applied when the run ends: fields on one kind of source get a NEEDS_VERIFICATION gap |
| `data[].criteriaRecencyDays` | integer, or null |  |
| `data[].criteriaSources` | array of string, or null |  |
| `data[].requestedById` | integer |  |
| `data[].requestedByName` | string |  |
| `data[].startedAt` | string (date-time), or null |  |
| `data[].finishedAt` | string (date-time), or null |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `GET /api/v1/research/source/get_all/`

**List research sources and their status**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The sources research can use, with their real state. `state`: AVAILABLE (set up and switched on), DISABLED (set up, switched off by an ADMIN in the admin site), NEEDS_SETUP (the server has no key or address for it) or NO_ADAPTER (nothing is built for it yet). Enabled, verified, rate limit, terms link and licence notes come from the stored provider settings; calls and the last call date from the call log. A key is never returned. Read-only; any signed-in user. `search_key` looks at the name and description; `sort_by` only takes `name`; `filter_key` is not used here.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `filter_key` | string | no | Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `state` | string enum | no | one of `AVAILABLE`, `DISABLED`, `NEEDS_SETUP`, `NO_ADAPTER` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of sources; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].sourceKey` | string |  |
| `data[].name` | string |  |
| `data[].description` | string |  |
| `data[].state` | string enum | one of `AVAILABLE`, `DISABLED`, `NEEDS_SETUP`, `NO_ADAPTER`; * `AVAILABLE` - AVAILABLE * `DISABLED` - DISABLED * `NEEDS_SETUP` - NEEDS_SETUP * `NO_ADAPTER` - NO_ADAPTER |
| `data[].providerCode` | string, or null |  |
| `data[].isEnabled` | boolean, or null |  |
| `data[].accessVerified` | boolean, or null |  |
| `data[].accessVerifiedAt` | string (date-time), or null |  |
| `data[].rateLimitPerMinute` | integer, or null |  |
| `data[].termsUrl` | string, or null |  |
| `data[].licenseNotes` | string |  |
| `data[].callsLast30Days` | integer, or null |  |
| `data[].lastCallAt` | string (date-time), or null |  |

### Group: scoring

#### `PUT /api/v1/scoring/config/activate/`

**Activate a scoring config**

- Access: ADMIN only
- Success: 200. Other answers: 400, 401, 403, 404, 409.

ADMIN only (403 otherwise). Makes a DRAFT config ACTIVE and retires the one that was active; the approver and time are the signed-in ADMIN and now. 404 when the config does not exist; 409 when it is not a DRAFT, its weights do not add up to 100 or it has no formula description. An activated config is never edited again.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `config_id` | integer | yes | min 1 |

Response `data` (The config after activation; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `configId` | integer |  |
| `version` | integer |  |
| `status` | string |  |
| `weights` | any | One weight per score dimension, adding up to 100 |
| `formulaDescription` | string |  |
| `priorityThresholds` | any, or null | {HIGH, MEDIUM}: lowest overall score of each tier |
| `minimumDataRules` | any, or null |  |
| `approvedById` | integer, or null |  |
| `approvedByName` | string, or null |  |
| `approvedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/scoring/config/get/`

**Get one scoring config**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One scoring config with its weights, formula description, priority thresholds, minimum data rules and who approved it. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `config_id` | integer | yes |  |

Response `data` (The config; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `configId` | integer |  |
| `version` | integer |  |
| `status` | string |  |
| `weights` | any | One weight per score dimension, adding up to 100 |
| `formulaDescription` | string |  |
| `priorityThresholds` | any, or null | {HIGH, MEDIUM}: lowest overall score of each tier |
| `minimumDataRules` | any, or null |  |
| `approvedById` | integer, or null |  |
| `approvedByName` | string, or null |  |
| `approvedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/scoring/config/get_all/`

**List scoring configs**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Every scoring config, newest version first. Exactly one can be ACTIVE; none is until an ADMIN activates a DRAFT. Sort with response field names (configId, version, status, approvedAt, createdAt); filter_key: status.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `filter_key` | string enum | no | one of `status`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `status` | string enum | no | one of `ACTIVE`, `DRAFT`, `RETIRED` |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of configs; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].configId` | integer |  |
| `data[].version` | integer |  |
| `data[].status` | string |  |
| `data[].weights` | any | One weight per score dimension, adding up to 100 |
| `data[].formulaDescription` | string |  |
| `data[].priorityThresholds` | any, or null | {HIGH, MEDIUM}: lowest overall score of each tier |
| `data[].minimumDataRules` | any, or null |  |
| `data[].approvedById` | integer, or null |  |
| `data[].approvedByName` | string, or null |  |
| `data[].approvedAt` | string (date-time), or null |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/scoring/fit/config/activate/`

**Activate a fit config**

- Access: ADMIN only
- Success: 200. Other answers: 400, 401, 403, 404, 409.

ADMIN only (403 otherwise). Makes a DRAFT fit config ACTIVE and retires the one that was active; the approver and time are the signed-in ADMIN and now. 404 when the config does not exist; 409 when it is not a DRAFT, its weights do not add up to 100 or it has no description. Configs are made as DRAFT in the admin site; an activated config is never edited.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `fit_config_id` | integer | yes | min 1 |

Response `data` (The config after activation; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `fitConfigId` | integer |  |
| `version` | integer |  |
| `status` | string |  |
| `weights` | object | One weight per criterion (MARKET, CATEGORY, CUSTOMER_TYPE, SIZE, PRICE), adding up to 100 |
| `wantedBands` | array of string |  |
| `wantedPricePositions` | array of string |  |
| `minimumKnownCriteria` | integer |  |
| `description` | string |  |
| `approvedById` | integer, or null |  |
| `approvedByName` | string, or null |  |
| `approvedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/scoring/fit/config/get/`

**Get a fit config**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The rules of the fit score: weights per criterion, wanted employee bands and price positions, minimum known criteria and who approved it. Without `fit_config_id` the ACTIVE config is returned (404 when none is active). Wanted countries, categories and customer types come from Tanshu's profile and capabilities, not from here. Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `fit_config_id` | integer | no |  |

Response `data` (The config; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `fitConfigId` | integer |  |
| `version` | integer |  |
| `status` | string |  |
| `weights` | object | One weight per criterion (MARKET, CATEGORY, CUSTOMER_TYPE, SIZE, PRICE), adding up to 100 |
| `wantedBands` | array of string |  |
| `wantedPricePositions` | array of string |  |
| `minimumKnownCriteria` | integer |  |
| `description` | string |  |
| `approvedById` | integer, or null |  |
| `approvedByName` | string, or null |  |
| `approvedAt` | string (date-time), or null |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `POST /api/v1/scoring/fit/score/create/`

**Fit-score a company**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Computes the five fit criteria and the fit score for one company from its current profile, under the ACTIVE fit config, and stores the result as a new fit score (earlier ones stay). Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise). 404 when the company does not exist; 409 when no fit config is ACTIVE. No model or network call is made. The fit score says how well the company matches what Tanshu wants (country, product category, customer type, employee band, price position). It is separate from the opportunity score and is never merged into it. A criterion with no data is not known (null), never zero; the score is null when too few criteria are known.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |

Response `data` (The new fit score with its criteria; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `fitScoreId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `fitConfigId` | integer |  |
| `fitConfigVersion` | integer |  |
| `overallScore` | integer, or null |  |
| `explanation` | string |  |
| `scoredById` | integer |  |
| `scoredByName` | string |  |
| `computedAt` | string (date-time) |  |
| `createdAt` | string (date-time) |  |
| `components` | array of object |  |
| `components[].criterion` | string |  |
| `components[].value` | integer, or null | 100 = matches what Tanshu wants, 0 = does not; null = not known (see insufficientDataReason) |
| `components[].insufficientDataReason` | string |  |
| `components[].rationale` | string |  |
| `components[].weightUsed` | number (double), or null | Share of the fit score after the weights were renormalised, in percent |
| `components[].evidenceClaimIds` | array of integer | Claims behind the value; claims from RESTRICTED sources are never listed |

#### `GET /api/v1/scoring/fit/score/get_all/`

**List fit scores**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The fit history, newest first. The latest score of one company is `company_id` with `limit=1`. Scores of deactivated companies are hidden. Each row carries the criteria only on a single create; list rows are summaries. Sort with response field names (fitScoreId, overallScore, computedAt, companyName). The fit score says how well the company matches what Tanshu wants (country, product category, customer type, employee band, price position). It is separate from the opportunity score and is never merged into it. A criterion with no data is not known (null), never zero; the score is null when too few criteria are known.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `filter_key` | string enum | no | one of `company_id`, `fit_config_id`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `fit_config_id` | integer | no |  |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of fit scores; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].fitScoreId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].fitConfigId` | integer |  |
| `data[].fitConfigVersion` | integer |  |
| `data[].overallScore` | integer, or null |  |
| `data[].explanation` | string |  |
| `data[].scoredById` | integer |  |
| `data[].scoredByName` | string |  |
| `data[].computedAt` | string (date-time) |  |
| `data[].createdAt` | string (date-time) |  |

#### `GET /api/v1/scoring/queue/get_all/`

**List the scoring queue**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Every active company with its current score or none yet. The current score is the latest manual one, else the latest system one; the system score is shown beside it. `state` is SCORED when the current score has an overall number, else PENDING. Any signed-in user. `search_key` looks at the name, domain and aliases; `state`, `category`, `owner_id` and `country_code` combine. `sort_by`: displayName, currentScore or scoredAt; unknown values come last. `filter_key` is not used here. For a CSV export, read every page (limit up to 100).

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `category` | string | no | Main product category containing this text |
| `country_code` | string | no | Only this country (two letters) |
| `filter_key` | string | no | Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `owner_id` | integer | no | Only companies of this sales owner |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `state` | string enum | no | one of `PENDING`, `SCORED`; Scored or pending |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of the queue; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].companyId` | integer |  |
| `data[].displayName` | string |  |
| `data[].primaryDomain` | string, or null |  |
| `data[].countryCode` | string, or null |  |
| `data[].ownerId` | integer, or null |  |
| `data[].ownerName` | string, or null |  |
| `data[].productCategory` | string, or null |  |
| `data[].productCategoryStatus` | string, or null |  |
| `data[].state` | string | SCORED when the current score has an overall number, else PENDING |
| `data[].currentScoreId` | integer, or null |  |
| `data[].currentScore` | integer, or null | The latest manual score, else the latest system one |
| `data[].currentScoreType` | string, or null |  |
| `data[].priorityTier` | string, or null |  |
| `data[].scoredAt` | string (date-time), or null |  |
| `data[].scoreConfigVersion` | integer, or null |  |
| `data[].scoredByName` | string, or null |  |
| `data[].systemScoreId` | integer, or null |  |
| `data[].systemScore` | integer, or null |  |
| `data[].systemScoredAt` | string (date-time), or null |  |
| `data[].recommendedProduct` | string, or null |  |
| `data[].recommendedNextAction` | string, or null |  |
| `data[].pitchAngle` | string, or null |  |

#### `GET /api/v1/scoring/queue/summary/get/`

**Totals of the scoring queue**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Companies, how many are scored and pending, and the average current score (null when nothing is scored). Any signed-in user.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `category` | string | no | Main product category containing this text |
| `country_code` | string | no | Only this country (two letters) |
| `owner_id` | integer | no | Only companies of this sales owner |
| `search_key` | string | no | Name, domain or alias |

Response `data` (Totals; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `records` | integer |  |
| `scored` | integer |  |
| `pending` | integer |  |
| `averageScore` | number (double), or null | Of the current scores, one decimal; null when nothing is scored |

#### `POST /api/v1/scoring/score/create/`

**Score a company**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Computes the eleven dimensions and the overall score for one company from its current profile, under the ACTIVE scoring config, and stores the result as a new score (earlier scores stay). Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise). 404 when the company does not exist; 409 when no scoring config is ACTIVE. No model or network call is made. The values measure how completely and reliably the company's profile is known (evidence-weighted coverage of the fields behind each dimension), not commercial fit. A dimension with no data has a null value, never zero; the overall score is null when too few dimensions have data.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |

Response `data` (The new score with its components; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `scoreId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `configId` | integer |  |
| `configVersion` | integer |  |
| `researchRunId` | integer, or null |  |
| `overallScore` | integer, or null |  |
| `priorityTier` | string, or null |  |
| `explanation` | string |  |
| `scoredByType` | string |  |
| `scoredByName` | string, or null | Who entered a manual score; null for a system score |
| `recommendedProduct` | string, or null |  |
| `recommendedNextAction` | string, or null |  |
| `pitchAngle` | string, or null |  |
| `computedAt` | string (date-time) |  |
| `createdAt` | string (date-time) |  |
| `components` | array of object |  |
| `components[].dimension` | string |  |
| `components[].value` | integer, or null | 0 to 100; null = not enough data (see insufficientDataReason) |
| `components[].insufficientDataReason` | string |  |
| `components[].rationale` | string |  |
| `components[].weightUsed` | number (double), or null | Share of the overall score after the weights were renormalised, in percent |
| `components[].evidenceClaimIds` | array of integer | Claims behind the value; claims from RESTRICTED sources are never listed |

#### `POST /api/v1/scoring/score/create_manual/`

**Save a manual score**

- Access: Any signed-in user
- Success: 201. Other answers: 400, 401, 403, 404, 409.

A person's own score for a company: each entry of `components` is a dimension with a value (0 to 100) and a rationale; each dimension at most once. The overall score and tier are calculated with the ACTIVE scoring config; a dimension left out has no value. Fewer dimensions than the config needs for an overall score is a 400. It becomes the company's current score until a newer manual score replaces it; later system scores do not. `recommended_next_action` is only recorded: no follow-up is created. Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 otherwise). 404 when the company does not exist; 409 when no scoring config is ACTIVE.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | yes | min 1 |
| `components` | array of object | yes |  |
| `components[].dimension` | string enum | yes | one of `COMPANY_FIT`, `PRODUCT_FIT`, `MARKET_FIT`, `SOURCING_FIT`, `PRICE_FIT`, `CHANNEL_FIT`, `SUSTAINABILITY_FIT`, `GROWTH_TRIGGER`, `DECISION_MAKER_ACCESS`, `EXISTING_RELATIONSHIP_STRENGTH`, `DATA_EVIDENCE_CONFIDENCE`; * `COMPANY_FIT` - Company Fit * `PRODUCT_FIT` - Product Fit * `MARKET_FIT` - Market Fit * `SOURCING_FIT` - Sourcing Fit * `PRICE_FIT` - Price Fit * `CHANNEL_FIT` - Channel Fit * `SUSTAINABILITY_FIT` - Sustainability Fit * `GROWTH_TRIGGER` - Growth Trigger * `DECISION_MAKER_ACCESS` - Decision Maker Access * `EXISTING_RELATIONSHIP_STRENGTH` - Existing Relationship Strength * `DATA_EVIDENCE_CONFIDENCE` - Data Evidence Confidence |
| `components[].value` | integer | yes | min 0; max 100 |
| `components[].rationale` | string | yes | max length 2000 |
| `recommended_product` | string, or null | no | max length 255 |
| `recommended_next_action` | any, or null | no |  |
| `pitch_angle` | string, or null | no | max length 2000 |

Response `data` (The new score with its components; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `scoreId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `configId` | integer |  |
| `configVersion` | integer |  |
| `researchRunId` | integer, or null |  |
| `overallScore` | integer, or null |  |
| `priorityTier` | string, or null |  |
| `explanation` | string |  |
| `scoredByType` | string |  |
| `scoredByName` | string, or null | Who entered a manual score; null for a system score |
| `recommendedProduct` | string, or null |  |
| `recommendedNextAction` | string, or null |  |
| `pitchAngle` | string, or null |  |
| `computedAt` | string (date-time) |  |
| `createdAt` | string (date-time) |  |
| `components` | array of object |  |
| `components[].dimension` | string |  |
| `components[].value` | integer, or null | 0 to 100; null = not enough data (see insufficientDataReason) |
| `components[].insufficientDataReason` | string |  |
| `components[].rationale` | string |  |
| `components[].weightUsed` | number (double), or null | Share of the overall score after the weights were renormalised, in percent |
| `components[].evidenceClaimIds` | array of integer | Claims behind the value; claims from RESTRICTED sources are never listed |

#### `GET /api/v1/scoring/score/get/`

**Get one opportunity score**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One score with every dimension: value, why there is no value, rationale, the weight it carried and the evidence claims behind it (claims from RESTRICTED sources are not listed). Any signed-in user. The values measure how completely and reliably the company's profile is known (evidence-weighted coverage of the fields behind each dimension), not commercial fit. A dimension with no data has a null value, never zero; the overall score is null when too few dimensions have data.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `score_id` | integer | yes |  |

Response `data` (The score; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `scoreId` | integer |  |
| `companyId` | integer |  |
| `companyName` | string |  |
| `configId` | integer |  |
| `configVersion` | integer |  |
| `researchRunId` | integer, or null |  |
| `overallScore` | integer, or null |  |
| `priorityTier` | string, or null |  |
| `explanation` | string |  |
| `scoredByType` | string |  |
| `scoredByName` | string, or null | Who entered a manual score; null for a system score |
| `recommendedProduct` | string, or null |  |
| `recommendedNextAction` | string, or null |  |
| `pitchAngle` | string, or null |  |
| `computedAt` | string (date-time) |  |
| `createdAt` | string (date-time) |  |
| `components` | array of object |  |
| `components[].dimension` | string |  |
| `components[].value` | integer, or null | 0 to 100; null = not enough data (see insufficientDataReason) |
| `components[].insufficientDataReason` | string |  |
| `components[].rationale` | string |  |
| `components[].weightUsed` | number (double), or null | Share of the overall score after the weights were renormalised, in percent |
| `components[].evidenceClaimIds` | array of integer | Claims behind the value; claims from RESTRICTED sources are never listed |

#### `GET /api/v1/scoring/score/get_all/`

**List opportunity scores**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

The score history, newest first (no components; use `score/get` for those). For the latest score of a company send company_id with limit=1. Scores of a deactivated company are never returned (404 when company_id points at one). Sort with response field names (scoreId, computedAt, overallScore, companyId); filter_key: companyId, configId, priorityTier, scoredByType.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_id` | integer | no |  |
| `config_id` | integer | no |  |
| `filter_key` | string enum | no | one of `companyId`, `configId`, `priorityTier`, `scoredByType`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `priority_tier` | string enum | no | one of `HIGH`, `LOW`, `MEDIUM` |
| `scored_by_type` | string enum | no | one of `MANUAL`, `SYSTEM` |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of scores; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].scoreId` | integer |  |
| `data[].companyId` | integer |  |
| `data[].companyName` | string |  |
| `data[].configId` | integer |  |
| `data[].configVersion` | integer |  |
| `data[].researchRunId` | integer, or null |  |
| `data[].overallScore` | integer, or null |  |
| `data[].priorityTier` | string, or null |  |
| `data[].explanation` | string |  |
| `data[].scoredByType` | string |  |
| `data[].scoredByName` | string, or null | Who entered a manual score; null for a system score |
| `data[].recommendedProduct` | string, or null |  |
| `data[].recommendedNextAction` | string, or null |  |
| `data[].pitchAngle` | string, or null |  |
| `data[].computedAt` | string (date-time) |  |
| `data[].createdAt` | string (date-time) |  |

### Group: tanshu

#### `POST /api/v1/tanshu/capability/create/`

**Add a Tanshu capability (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 201. Other answers: 400, 401, 403, 404, 409.

Add something Tanshu can supply. MANAGER or ADMIN only. Category and product name are required. A price needs a currency; a low value cannot be above the high one. Research compares a company's product categories with the words of the category, product name and description, so write them descriptively.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `description` | string | no | max length 5000 |
| `differentiators` | string | no | max length 5000 |
| `materials` | array of string | no |  |
| `target_markets` | array of string | no |  |
| `certifications` | array of string | no |  |
| `moq_min` | integer, or null | no | min 0; max 2000000000 |
| `moq_max` | integer, or null | no | min 0; max 2000000000 |
| `price_min` | string (decimal), or null | no |  |
| `price_max` | string (decimal), or null | no |  |
| `price_currency` | any, or null | no |  |
| `lead_time_days` | integer, or null | no | min 0; max 36500 |
| `category` | string | yes | max length 255 |
| `product_name` | string | yes | max length 255 |

Response `data` (The new capability; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `capabilityId` | integer |  |
| `category` | string |  |
| `productName` | string |  |
| `description` | string |  |
| `materials` | array of string |  |
| `moqMin` | integer, or null |  |
| `moqMax` | integer, or null |  |
| `priceMin` | number (double), or null |  |
| `priceMax` | number (double), or null |  |
| `priceCurrency` | string, or null |  |
| `targetMarkets` | array of string |  |
| `certifications` | array of string |  |
| `differentiators` | string |  |
| `leadTimeDays` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `DELETE /api/v1/tanshu/capability/delete/`

**Delete a Tanshu capability (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Deactivate a capability. MANAGER or ADMIN only. It leaves every list; recommendations already made keep pointing at it.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `capability_id` | integer | yes | Capability id |

Response `data` (Capability deactivated; camelCase):

#### `GET /api/v1/tanshu/capability/get/`

**Get one Tanshu capability**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

One active capability. Any signed-in user. Use `values` to pick fields.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `capability_id` | integer | yes | Capability id |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The capability; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `capabilityId` | integer |  |
| `category` | string |  |
| `productName` | string |  |
| `description` | string |  |
| `materials` | array of string |  |
| `moqMin` | integer, or null |  |
| `moqMax` | integer, or null |  |
| `priceMin` | number (double), or null |  |
| `priceMax` | number (double), or null |  |
| `priceCurrency` | string, or null |  |
| `targetMarkets` | array of string |  |
| `certifications` | array of string |  |
| `differentiators` | string |  |
| `leadTimeDays` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/tanshu/capability/get_all/`

**List Tanshu capabilities**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Active capabilities, by category then product. Any signed-in user. `search_key` looks at the product name, the category and the description; `category` filters by one category (any letter case). Sort with response field names.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `category` | string | no |  |
| `filter_key` | string enum | no | one of `category`; Response field to filter by |
| `filter_value` | string | no | Value the filter field must equal |
| `from_date` | string | no | Created on or after this date (format DD-MM-YY) |
| `limit` | integer | no | default `10`; Rows per page, 1 to 100 |
| `page_num` | integer | no | default `1`; Page number |
| `search_key` | string | no | Text to search for |
| `sort_by` | string | no | Response field to sort by |
| `sort_order` | string enum | no | one of `asc`, `desc`; Sort direction |
| `to_date` | string | no | Created on or before this date (format DD-MM-YY) |
| `values` | string | no | Comma separated response fields to return |

Response `data` (A page of capabilities; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `presentPage` | integer |  |
| `totalPage` | integer |  |
| `totalCount` | integer |  |
| `nextPageUrl` | string |  |
| `previousPageUrl` | string |  |
| `data` | array of object |  |
| `data[].capabilityId` | integer |  |
| `data[].category` | string |  |
| `data[].productName` | string |  |
| `data[].description` | string |  |
| `data[].materials` | array of string |  |
| `data[].moqMin` | integer, or null |  |
| `data[].moqMax` | integer, or null |  |
| `data[].priceMin` | number (double), or null |  |
| `data[].priceMax` | number (double), or null |  |
| `data[].priceCurrency` | string, or null |  |
| `data[].targetMarkets` | array of string |  |
| `data[].certifications` | array of string |  |
| `data[].differentiators` | string |  |
| `data[].leadTimeDays` | integer, or null |  |
| `data[].createdById` | integer |  |
| `data[].createdByName` | string |  |
| `data[].createdAt` | string (date-time) |  |
| `data[].updatedAt` | string (date-time) |  |

#### `PUT /api/v1/tanshu/capability/update/`

**Update a Tanshu capability (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Change a capability. MANAGER or ADMIN only. Send only what changes; send [] to clear a list.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `description` | string | no | max length 5000 |
| `differentiators` | string | no | max length 5000 |
| `materials` | array of string | no |  |
| `target_markets` | array of string | no |  |
| `certifications` | array of string | no |  |
| `moq_min` | integer, or null | no | min 0; max 2000000000 |
| `moq_max` | integer, or null | no | min 0; max 2000000000 |
| `price_min` | string (decimal), or null | no |  |
| `price_max` | string (decimal), or null | no |  |
| `price_currency` | any, or null | no |  |
| `lead_time_days` | integer, or null | no | min 0; max 36500 |
| `capability_id` | integer | yes | min 1 |
| `category` | string | no | max length 255 |
| `product_name` | string | no | max length 255 |

Response `data` (The updated capability; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `capabilityId` | integer |  |
| `category` | string |  |
| `productName` | string |  |
| `description` | string |  |
| `materials` | array of string |  |
| `moqMin` | integer, or null |  |
| `moqMax` | integer, or null |  |
| `priceMin` | number (double), or null |  |
| `priceMax` | number (double), or null |  |
| `priceCurrency` | string, or null |  |
| `targetMarkets` | array of string |  |
| `certifications` | array of string |  |
| `differentiators` | string |  |
| `leadTimeDays` | integer, or null |  |
| `createdById` | integer |  |
| `createdByName` | string |  |
| `createdAt` | string (date-time) |  |
| `updatedAt` | string (date-time) |  |

#### `GET /api/v1/tanshu/profile/get/`

**Get the Tanshu company profile**

- Access: Any signed-in user
- Success: 200. Other answers: 400, 401, 403, 404, 409.

What Tanshu says about itself. Any signed-in user. Empty until first saved.

| Query parameter | Type | Required | Notes |
| --- | --- | --- | --- |
| `values` | string | no | Comma separated response fields to return |

Response `data` (The profile; camelCase; `values=` can trim fields):

| Field | Type | Notes |
| --- | --- | --- |
| `companyName` | string, or null |  |
| `website` | string, or null |  |
| `overview` | string |  |
| `targetCustomerTypes` | array of string |  |
| `targetMarkets` | array of string |  |
| `salesStrengths` | string |  |
| `sourcingStrengths` | string |  |
| `updatedByName` | string, or null |  |
| `updatedAt` | string (date-time), or null |  |

#### `PUT /api/v1/tanshu/profile/update/`

**Save the Tanshu company profile (MANAGER or ADMIN)**

- Access: MANAGER or ADMIN
- Success: 200. Other answers: 400, 401, 403, 404, 409.

Save the one company profile. MANAGER or ADMIN only. Send only what changes; the first save creates it. There is no draft state: what is saved is what everyone sees.

Request body (JSON, snake_case):

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `company_name` | string, or null | no | max length 255 |
| `website` | any, or null | no |  |
| `overview` | string | no | max length 5000 |
| `sales_strengths` | string | no | max length 5000 |
| `sourcing_strengths` | string | no | max length 5000 |
| `target_customer_types` | array of string | no |  |
| `target_markets` | array of string | no |  |

Response `data` (The saved profile; camelCase):

| Field | Type | Notes |
| --- | --- | --- |
| `companyName` | string, or null |  |
| `website` | string, or null |  |
| `overview` | string |  |
| `targetCustomerTypes` | array of string |  |
| `targetMarkets` | array of string |  |
| `salesStrengths` | string |  |
| `sourcingStrengths` | string |  |
| `updatedByName` | string, or null |  |
| `updatedAt` | string (date-time), or null |  |

<!-- END GENERATED -->
