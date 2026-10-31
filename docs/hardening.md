# S15 hardening review

Slice S15 (2026-10-31). Nothing here adds a feature. It reviews what S0 to S14 built, fixes the defects it found, and pins
the rules with tests so they cannot drift. Test count after S15: 1149.

## 1. What was found and fixed

| # | Finding | Fix | Test |
|---|---|---|---|
| F1 | A source marked `RESTRICTED` **after** a note or a suggestion cited it still showed the claim id and was still counted (`evidenceClaimIds`, `evidenceClaimCount`, `evidenceSourceCategoryCount`). The claim list hid it, so the reads disagreed. | `Note` and `ActionSuggestion` ids and counts skip claims from a RESTRICTED source. | `notes_actions/tests/test_restricted_after_linking.py` |
| F2 | The conflict list counted RESTRICTED claims (`claimCount`) and named a RESTRICTED claim as the decision (`selectedClaimId`); a gap named the RESTRICTED claim that closed it (`resolvedByClaimId`). | Counts skip them; the ids are returned as `null` (`EvidenceClaim.withhold_restricted`). The link itself in the database is untouched. | same file |
| F3 | The admin site (`/admin/login/`) had **no brake on password guessing**, while the API login did. Same accounts, same passwords. | `AdminLoginThrottleMiddleware`: 10 a minute per address, 5 a minute per account (hashed, case and spaces ignored), counted on every sign-in attempt; a throttled attempt is refused before the password is checked (so the right password waits too); 429 with `Retry-After`; the log line carries the address, never the account. `NUM_PROXIES = 0` means a forwarded-for header buys nothing. | `accounts/tests/test_admin_login_throttle.py` (9) |
| F4 | A permission denial (403) was logged without saying **whom** it refused (Section 7 item 11 asks for permission denials). | `Forbidden... -> 403 for user_id=N` (an id, never a name or email). | `common/tests/test_route_guard.py` |
| F5 | Django's own 4xx log lines (`django.request`) carried the request id `-`, so they could not be joined to the rest of a request. | `RequestIdFilter` reads the id from the record's request. | same file |

Real defects were F1 to F3. F4 and F5 were gaps against the checklist.

## 2. New guards (they fail when someone adds or changes an endpoint carelessly)

- **Access model in one place** (`common/tests/test_route_guard.py`). Every route under `api/v1/` is found by walking the URL
  resolver. Exactly three are public (`auth/login`, `auth/refresh`, `auth/register`); one is ADMIN only (`auth/user/create`); two
  are MANAGER or ADMIN (`companies/company/delete`, `evidence/conflict/resolve`); every other route is `IsAuthenticated`. A new
  route that is not listed fails the test until someone decides. The same file proves: a stranger gets 401 with
  `WWW-Authenticate` on every protected route; a deactivated person holding a still-valid token gets 401 on every protected route;
  a SALES user gets 403 on exactly the role-restricted routes; every route answers only its own verb (405 otherwise).
- **Column whitelists on all nine lists** (same file). `sort_by`, `filter_key` and `values` pointing at a password, a join through
  the user table, `pk__in` or a SQL fragment are a 400 on every list endpoint.
- **Privacy sweep** (`notes_actions/tests/test_privacy_sweep.py`). One pass through every write endpoint with a personal-data
  marker in every free-text field (contact name, email, phone, note, subject, message, outcome, decisions, a profile value, a
  suggestion body), plus filters and two refused requests, with the **root logger** and the **activity log** watched. No marker
  appears in either. The same pass proves **every write endpoint leaves an activity-log row** and that the sweep reaches all of them.

## 3. Review notes with no code change

- **Activity log.** Signals cover every model of the project (checked by `test_every_business_model_is_covered_and_the_log_is_not`),
  rows hold ids and field names only. Known limits (unchanged, listed so nobody assumes more): nothing is logged outside a web
  request (management commands, the dictionary loader); `QuerySet.update()` and `bulk_create()` send no signals (the only business
  uses are the dictionary version switch in `FieldDefinition` that re-points profile rows and open conflicts to the new version,
  and refresh-token bookkeeping, which is excluded on purpose); a change made on the reverse side of a many-to-many is not logged.
- **Personal data.** Contacts (name, email, phone, LinkedIn) and note bodies are readable by every signed-in user (owner decision
  L11, Section 9.5), writable only by the rules in the access model, and never in logs or the activity log. Soft-deleted rows stay in
  the database for audit and are not served. **Operational note for deployment:** the web server's access log records the query
  string, and a person may type a name or email into `search_key`. Configure the server (or proxy) to drop the query string from its
  access log. The application itself logs only paths.
- **Lock-out trade-off.** The per-account throttle (API and admin) means five wrong guesses a minute against an account block that
  account's sign-in for a minute, including its owner. It is the owner-approved design (S2), reconfirmed for the admin site on 2026-10-31; the alternative is per-address only.
- **Admin site.** Only active ADMIN users open it (`is_staff` is a property). Evidence claims, profile fields, scores and the
  logs are read-only there.
- **Deploy check.** `check --deploy` still reports HSTS (W004), SSL redirect (W008) and key length (W009 on throwaway test keys):
  deployment is undefined in the brief. Set them with the deployment decision (S-12).

## 4. Section 7 checklist, item by item

| # | Item | Result | How it was checked |
|---|---|---|---|
| 1 | Database design | Met | S8 gate: every one of 101 constraints left out one at a time against the suite; ERD and `tables.md` compared with the models by script. PostgreSQL **not verified**. |
| 2 | API structure | Met, two polish items for S16 | 45 operations, all under `api/v1/` in `<resource>/<verb>/` style; every one has a description and the 400/401/403/404/409 responses; envelope and statuses tested. **Gaps for S16:** no operation has a `summary`; throttled routes do not list 429. |
| 3 | Input validation | Met | Serializers then model constraints; unknown enum values list the allowed ones (`StrictChoiceField`); country (ISO alpha-2), currency, domain and email normalizers in `common/normalizers.py`; column whitelists proven on all nine lists. Upload validation exists (`validate_upload`), no upload endpoint exists yet. |
| 4 | Error handling | Met | Hierarchy in `common/exceptions`, `IntegrityError` and `ProtectedError` to 409, unexpected errors logged with a traceback and answered generically. Provider failure outcomes exist as data (`QueryOutcome`, `ProviderCallLog`); no provider code exists. |
| 5 | Passwords | Met, one gap closed | Argon2 first, four validators, generic failure, throttles, 30-minute access token, single-use rotated refresh token with only its id stored. **F3 closed the admin-site gap.** |
| 6 | Secrets | Met | `Configurations` with masked `Secret`; request secrets are `repr=False`; `ProviderConfig` has no key column. |
| 7 | Environment variables | Met | All 21 variables of the list are in `.env.example` and read in `tradepilot/config.py` (checked by script); required ones fail fast. |
| 8 | Reusable frontend | Out of scope | The substitute is `docs/api-contract.md` (S16). |
| 9 | Folder structure | Met | Layer folders per app as in the prompt; `docs/` holds ERD, tables, dictionary, traceability, this file. |
| 10 | Meaningful names | Met, two flagged | No abbreviations found outside Django's own signatures. Two booleans do not follow `is_`/`has_`: `ProviderConfig.access_verified` and `Contact.do_not_contact` (a business term from the UI). Renaming needs a migration on tables the owner's database already has. **Owner decision (2026-10-31): leave both as accepted exceptions.** |
| 11 | Logging | Met, F4 and F5 | Auth failures, permission denials (now with the user id), business-rule rejections, suggestion accept/dismiss, status transitions, unexpected errors. No passwords, tokens, keys, bodies, emails or phones (privacy sweep). |
| 12 | Git history | Met | Conventional Commits, no WIP or fixup, `.gitignore` first; commits made only on the owner's word. |
| 13 | Libraries | Met | Eight direct dependencies, all pinned, all with owner approval; `pip check` clean. Not run: a vulnerability audit (`pip-audit` is not installed and adding it needs approval). |
| 14 | No secrets in the repository | Met | Search of tracked files and of this slice's diff for key-like strings: only a message constant (`invalid_refresh_token`) matched. Only `.env.example` is tracked. Not run: a history-wide scanner (gitleaks/detect-secrets need approval). |

## 5. Not verified

PostgreSQL (none available); behaviour behind several server processes (throttle counters live in each process's cache); a
dependency vulnerability audit; a history-wide secret scan with a dedicated tool.
