# Research queue (Celery and Redis)

Written for: the owner and the developers who run and extend the research workflow.

Slice R2 (2026-11-02). It adds the queue, the run and step lifecycle, the shared limiter, the sweeper and the trigger on `companies/company/create/`. No real research step exists yet (R3 onward add them), so a real run has no steps and **nothing is started in production until R3**.

## 1. How a company gets researched

1. A person creates a company. The create answers at once and never waits or fails because of research.
2. After the create has committed, if research is ready (key and model set, a queue configured, at least one research step exists, and an ADMIN enabled the provider), one `ResearchRun` and its `ResearchStep` rows are stored. The first step is made `READY` and sent to the queue `research_interactive`.
3. A worker takes the message, **claims the step in the database** (a conditional update, `READY` to `RUNNING`, with a lease), runs the agent's handler, and writes the result. Then it makes the next step `READY` and sends it. Steps of one run go one at a time; steps of different companies go side by side.
4. The run ends when all steps are done, the run used its provider calls (`MAX_SOURCE_QUERIES_PER_RUN`, default 80), a step failed or a handler stopped it (the old 'two steps in a row added no evidence' rule was removed 2026-11-27; it added no evidence, a handler asked to stop (for example identity not confirmed), a step failed for good, or a person cancelled it.

The database is the source of truth. Redis carries only in-flight messages. If Redis is flushed, restarted or down, nothing is lost: the sweeper (Celery beat, every minute) sends again any step that is `READY` but was never sent or was sent more than 20 minutes ago, returns steps whose worker died to `READY` once the lease runs out (5 minutes), and moves on runs stuck between two steps.

## 2. Guarantees

| Risk | What stops it |
|---|---|
| A message delivered twice | The step is claimed with `UPDATE ... WHERE status='READY'`; the second delivery finds it taken and does nothing. |
| A worker dies in the middle | Messages are acknowledged after the task (`acks_late`) and redelivered if the worker is lost; the lease also expires and the sweeper returns the step. After `RESEARCH_STEP_MAX_ATTEMPTS` (3) the step and run are failed. |
| Too many calls to Gemini | One shared per-minute ceiling for all workers (`GEMINI_MAX_CALLS_PER_MINUTE`, default 30; **set it below your Google project's real limit**). Over the ceiling a step is held back and retried later; this does not use an attempt or a call. |
| An outage or a quota problem | A shared circuit breaker: five failures in a minute and every worker waits a minute before calling again. |
| One run using all the money | A per-run call budget, enforced by a conditional update and by a database check. |
| One person or one burst | Daily caps of runs per person (50) and in total (500). Past a cap the company is still created, just not researched. |
| A company researched twice at once | A partial unique constraint in the database: one `PLANNED` or `RUNNING` run per company. |
| The queue starving a new company | Two queues: `research_interactive` (started by a person) and `research_bulk` (re-runs, the sweeper). |
| Redis down when a company is created | The create succeeds, the run stays `PLANNED`, the sweeper sends it when Redis is back. |

## 3. Running it

### Development (no Redis)

`scripts/dev.sh` starts the web server, one worker and the beat scheduler together. With no `REDIS_URL` and `DEBUG=true` the queue is the local folder `.celery_broker/` (ignored by git); that supports one worker, which is all development needs. The worker uses the `solo` pool because Celery's default pool does not start on macOS.

### Production

Run, under a supervisor that restarts them (systemd, Docker or the platform's own):

```
celery -A tradepilot worker -Q research_interactive -c 4 -n interactive@%h
celery -A tradepilot worker -Q research_bulk        -c 2 -n bulk@%h
celery -A tradepilot beat   -s /var/lib/tradepilot/celerybeat-schedule     # exactly one beat in the whole system
```

- `REDIS_URL` is required (`rediss://:password@host:6379/0`). Without it, and with `DEBUG=false`, research does not run.
- Use PostgreSQL (`DB_ENGINE=postgresql`). SQLite allows one writer, so several workers would meet "database is locked".
- Set `GEMINI_MAX_CALLS_PER_MINUTE` from the limit shown in Google AI Studio for your project.
- Connections to the database = web processes + worker concurrency. Size the PostgreSQL limit (or add a pooler) for that.
- Scale research by adding workers; the web tier does not change.
- Monitoring: the log line `Research sweep: {...}` appears only when the sweeper repaired something. A growing number of `READY` steps with an old `enqueued_at`, or a Redis list length that keeps growing, means workers are down or too few. An optional Flower dashboard is your choice; it is not part of the repository.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `REDIS_URL` | empty | Broker and shared cache. Empty = local folder queue in `DEBUG`, no research otherwise. |
| `MAX_SOURCE_QUERIES_PER_RUN` | 80 | Provider calls one run may make. |
| `GEMINI_MAX_CALLS_PER_MINUTE` | 30 | Shared ceiling across all workers. |
| `RESEARCH_MAX_RUNS_PER_USER_PER_DAY` / `RESEARCH_MAX_RUNS_PER_DAY` | 50 / 500 | Daily caps (UTC). |
| `RESEARCH_STEP_MAX_ATTEMPTS` | 3 | Tries per step before it fails. |

With `REDIS_URL` set, Django's cache also uses Redis, so the login, register and password-change throttle counters are shared by every web process (before, each process counted alone).

## 4. Testing one company on demand (R3)

`python manage.py research_company <company_id>` runs one company in the current process with the real provider and prints a report; see [research-provider.md](research-provider.md) section 6. Automatic research when a company is created is switched off by `RESEARCH_AUTO_ON_CREATE=false` (the default) and also needs an ADMIN to enable the provider; the on-create hook from R2 does nothing until both are on.

Settings added in R3: `MAX_GROUNDED_CALLS_PER_RUN` (unset by default since 2026-11-24 = no separate limit on the paid searches; set a number to cap them, 0 to switch them off), `MAX_SOURCE_QUERIES_PER_RUN` (40 since 2026-11-24), `RESOLVE_GROUNDING_LINKS` (true, reads the real address behind Google's citation links; see `research-provider.md` section 20), `RESEARCH_AUTO_ON_CREATE` (false), `WEBSITE_FETCH_TIMEOUT_SECONDS` (10), `WEBSITE_FETCH_MAX_BYTES` (1000000), `WEBSITE_FETCH_USER_AGENT` (put a contact address in it before real use).

Steps R4 added: COMPANY and BUSINESS_MODEL (see [research-provider.md](research-provider.md) section 10). R5 added PRODUCT, RETAIL_CHANNEL and SOURCING (section 11 of research-provider.md). A run stops after the identity step unless it was started with a reason to continue (`--continue-despite-identity`); pages read in a run are cached for that run so later steps do not visit the site again.

## 5. How to add a research step

Subclass `StepHandler` (`research/services/handlers.py`), set its `agent_type`, and implement `run(context)`. The only way to reach Gemini is `context.ask(prompt)`: it applies the shared ceiling and the run's budget, makes the call through the gateway, and feeds the circuit breaker. `context.generate(prompt)` is a plain model call (tokens only), `context.ask(prompt)` is a grounded Google search (paid, limited by `MAX_GROUNDED_CALLS_PER_RUN`; catch `GroundedBudgetExhausted`), and `context.read_page(url)` reads a web page through the safe reader. Return a `StepResult` (did it add evidence; optionally a reason to stop the run). Register the handler; it is then added to every new run in the agent order. Never hold a database transaction open across `ask`.

## 6. Not verified

- **Real Redis.** Nothing here has run against a Redis server (none is installed on the development machine, by decision). Tested instead: the Redis counters against `fakeredis`, the whole lifecycle against a stand-in queue, and one end-to-end run with a real Celery worker and beat on the local-folder queue (two runs of three steps; the beat sweeper rescued a step that had never been sent).
- **Parallel workers.** The 100-company simulation (`research/tests/test_load.py`) takes messages in random order in one thread, with messages delivered twice, workers killed mid-step, provider failures and a tight shared ceiling. It proves the claim, retry, lease and sweeper logic, not real parallelism.
- **PostgreSQL.**
- **Redis with several workers: first run checklist (staging).** Set `REDIS_URL` and `DB_ENGINE=postgresql`; start 2 interactive workers, 1 bulk worker and one beat; enable a test step; create 50 companies; check that every step ran once (`research_step.attempts = 1` for all, no `FAILED`), that `provider_call_log` rows per minute stay under `GEMINI_MAX_CALLS_PER_MINUTE`, then stop one worker with `kill -9` mid-run and check the run still finishes within about 10 minutes (lease 5 minutes plus the sweeper).
