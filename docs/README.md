# TradePilot backend docs

Scope, design and slice order live in `MASTER_PROMPT_notes_action_tracker.md`. Project state lives in `CLAUDE.md`.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the required values
python manage.py check
python manage.py test tradepilot_apps
```

`.env` is ignored by git. Required variables are listed in `.env.example`; startup fails with the names of any that are missing or invalid.
Do not run `migrate` yet: the custom user model arrives in slice S2 and must exist before the first migration.

## Documents to come

| File | Slice |
|---|---|
| `erd.md` | S1, checked in S8 |
| `data-dictionary.md` | S1, checked in S8 |
| `api-contract.md` | S16 |
