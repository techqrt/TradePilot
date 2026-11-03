#!/usr/bin/env bash
# Starts everything research needs on a development machine: the web server, one Celery worker and the Celery beat
# scheduler (it re-sends lost work every minute). Stop all three with Ctrl+C.
# With no REDIS_URL the queue is a local folder (.celery_broker, DEBUG=true required) and one worker is enough.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
CELERY=.venv/bin/celery
trap 'kill 0' EXIT INT TERM
"$PY" manage.py runserver 127.0.0.1:8000 --noreload &
"$CELERY" -A tradepilot worker -Q research_interactive,research_bulk -P solo -l info &
"$CELERY" -A tradepilot beat -l info -s celerybeat-schedule &
wait
