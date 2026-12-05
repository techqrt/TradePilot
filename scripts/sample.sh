#!/usr/bin/env bash
# Runs the web app on a throwaway database of made-up records (sample.sqlite3), for developing screens. Your own
# database is not used. Web research stays off and no worker is started, so nothing costs money or leaves the machine.
# Delete sample.sqlite3 to start again. Set PORT to use another port than 8000.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
export DB_ENGINE=sqlite3 DB_NAME=sample.sqlite3 DEBUG=true RESEARCH_AUTO_ON_CREATE=false
"$PY" manage.py migrate --verbosity 0
"$PY" manage.py seed_demo_data
exec "$PY" manage.py runserver "127.0.0.1:${PORT:-8000}" --noreload
