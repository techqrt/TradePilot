# TradePilot backend docs

Scope, design and slice order live in `MASTER_PROMPT_notes_action_tracker.md`. Project state lives in `CLAUDE.md`.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # set SECRET_KEY; nothing else is needed for SQLite
python manage.py check
python manage.py test tradepilot_apps
```

`.env` is ignored by git. Startup fails with the names of any required variable that is missing or invalid.
Development uses SQLite (`DB_ENGINE=sqlite3`, the default; the file is `db.sqlite3`, ignored by git). To use PostgreSQL on a server, set `DB_ENGINE=postgresql` and `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`; no code change. See "Portability rules" in [tables.md](tables.md).
Create the database and the first administrator (who then creates the other users in the admin site at `/admin/`):

```bash
python manage.py migrate
python manage.py createsuperuser     # asks for email, name and password; the password is checked by the four validators
python manage.py runserver
```

Load the draft field dictionary (all rows stay DRAFT; an ADMIN approves them in the admin site, action "Approve selected"):

```bash
python manage.py load_field_dictionary tradepilot_apps/dictionary/data/field_dictionary_draft.csv
```

Sign in at `POST /api/v1/auth/login/`. Anyone can register with `POST /api/v1/auth/register/` (the account stays inactive until an ADMIN activates it in the admin site, action "Activate selected users"). An ADMIN creates other users with `POST /api/v1/auth/user/create/` (or in the admin site) and each user changes their own password with `PUT /api/v1/auth/user/update_password/`.  the interactive API docs are at `/api/schema/swagger-ui/` (open when `DEBUG=true`, login required otherwise).

## API status

Live under `/api/v1/` (full detail in the OpenAPI schema at `/api/schema/`, Swagger UI at `/api/schema/swagger-ui/`):

| Area | Endpoints |
|---|---|
| auth (S2) | `auth/login/ refresh/ logout/ me/ register/`, `auth/user/create/`, `auth/user/update_password/` |
| companies (S9) | `companies/company/{create,update,delete,get,get_all}/` |
| contacts (S9) | `companies/contact/{create,update,delete,get,get_all}/` |
| dictionary (S10) | `dictionary/field/{get,get_all}/` (read-only) |
| profile (S10, S10b) | `profile/get/?company_id=`, `profile/field/{update,clear}/` (PUT; sales-owned fields only) |
| evidence (S10) | `evidence/claim/{get,get_all}/` (read-only), `evidence/conflict/get_all/`, `evidence/conflict/resolve/` (MANAGER/ADMIN) |
| research gaps (S10) | `research/gap/get_all/` (read-only) |
| notes (S11) | `notes-actions/note/{create,update,delete,get,get_all}/` |
| actions (S12) | `notes-actions/action/{create,update,delete,get,get_all,count}/`, `notes-actions/action/update_status/` |
| suggestions (S13) | `notes-actions/suggestion/{get,get_all}/` (read-only), `notes-actions/suggestion/{accept,dismiss}/` (PUT) |
| history (S14) | `notes-actions/timeline/get_all/`, `notes-actions/engagement/get/` (read-only, computed on every read) |

Everything in the prompt's Section 9.4 now exists. Hardening (S15) and the acceptance scenario with the API contract (S16) are built. Every endpoint needs a bearer token; responses are `{status, message, data}`, field names are camelCase, request fields are snake_case.

## Documents

| File | What it holds | Status |
|---|---|---|
| [erd.md](erd.md) | Mermaid ERD of every table and relation | S1 design lock, checked again in S8 |
| [tables.md](tables.md) | Every column, constraint, index and `on_delete` | S1 design lock |
| [data-dictionary.md](data-dictionary.md) | How the profile fields work, the draft dictionary, design locks L1 to L15, sign-offs S-1 to S-14 | S1 design lock, checked again in S8 |
| [traceability.md](traceability.md) | Requirement to table to build slice, with status | S1, updated every slice |
| [hardening.md](hardening.md) | S15 review: findings and fixes, the guards that pin the access model, the Section 7 checklist item by item | S15 |
| [research-queue.md](research-queue.md) | The research queue (Celery and Redis): lifecycle, guarantees, how to run it in development and production, settings, how to add a step, what is not verified | R2 |
| [research-provider.md](research-provider.md) | Gemini model decision, prices and limits, what the provider layer does and does not do, how to run the first real check | R1 |
| [api-contract.md](api-contract.md) | Conventions, access model, status vocabulary, screen-to-endpoint map, and the generated reference of every endpoint, field, enum, filter and error shape (`python manage.py export_api_contract` refreshes it; a test fails when it is stale) | S16 |

The draft field dictionary is `tradepilot_apps/dictionary/data/field_dictionary_draft.csv`. Every row is `DRAFT`; nothing is approved.
