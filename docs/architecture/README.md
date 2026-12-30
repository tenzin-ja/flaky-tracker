---
updated: 2026-12-29
milestone: M1
---

# Architecture (as implemented)

This document describes what exists in the repository **today**. It is not the
target design. Planned behavior lives in
[RFC 0001](../rfcs/0001-flaky-tracker-v1.md) (what and why) and
[`DESIGN.md`](../../DESIGN.md) (exact specs). Decisions and their status live
in [`docs/decisions/`](../decisions/README.md).

**Current stage:** project scaffold, data model, a webhook endpoint that
verifies GitHub's signature, records each delivery once and saves the
repositories the App is installed on, and a GitHub API client that nothing calls
yet. Runs aren't recorded or processed yet.

## Status at a glance

| Component | Status | Where |
| --- | --- | --- |
| Django project (settings, URLs, WSGI) | Implemented | `config/` |
| Health check `GET /healthz` | Implemented | `core/views.py` |
| Django admin | Implemented (built-in and project models) | `/admin/` |
| PostgreSQL connection | Implemented | `DATABASE_URL` |
| Data model (installations, runs, results, comments) | Implemented (only the `webhooks/` tables are written so far) | `webhooks/`, `ingest/`, `detection/`, `comments/` |
| Celery app with Redis broker | Implemented (no tasks) | `config/celery.py`, `config/settings.py` |
| Container image (gunicorn) | Implemented | `Dockerfile` |
| Local Postgres 18 and Redis 8 | Implemented | `docker-compose.yml` |
| CI: lint, format, types, migration check, tests, image build | Implemented | `.github/workflows/ci.yml` |
| JUnit XML fixtures | Implemented (no parser uses them yet) | `tests/fixtures/junit/` |
| GitHub webhook fixtures | Implemented (used by the endpoint's tests) | `tests/fixtures/webhooks/` |
| GitHub App and flake detection settings | Partial: the flake detection settings are unused | `config/settings.py` |
| Webhook endpoint `POST /webhooks/github` | Partial: verifies, dedupes, records completed-run deliveries and saves repositories; uninstall, suspend and removal are ignored | `webhooks/views.py`, `signatures.py`, `deliveries.py`, `installations.py` |
| GitHub API client | Partial: authentication, requests and pagination; no retries, rate-limit handling or token cache | `githubapp/` |
| Artifact download and JUnit parsing | Planned | — |
| Flake detection and verdicts | Planned | — |
| PR comments | Planned | — |
| Recovery sweep for recorded runs | Planned | — |
| AWS infrastructure (Terraform) and deploys | Planned | no `infra/` directory yet |

## Runtime view

```mermaid
flowchart LR
    client["HTTP client<br/>(browser, load balancer)"] -->|"GET /healthz, /admin/"| web["web<br/>gunicorn + Django"]
    github["GitHub"] -->|"POST /webhooks/github"| web
    web --> pg[("PostgreSQL<br/>built-in and project tables")]
    worker["worker<br/>Celery"] -->|consumes| redis[("Redis<br/>broker")]
    web -. "can enqueue<br/>(no tasks yet)" .-> redis
```

GitHub can send webhooks to the app. The API client exists, but neither process
calls it yet.

**Processes** (one image for both):

- **web:** `gunicorn config.wsgi:application` with 2 workers on port 8000 (the
  image's default command). Locally: `manage.py runserver`.
- **worker:** `celery -A config worker`. It finds `tasks.py` modules in
  installed apps; none exist yet. On Windows it needs `--pool=solo`, under
  which Celery does not enforce task time limits.
- There is no scheduler process.

## Application structure

```text
config/
  settings.py   all settings, read from environment variables (.env in development)
  urls.py       /admin/, /healthz and /webhooks/github
  celery.py     Celery app; reads CELERY_* Django settings; autodiscovers tasks
  __init__.py   loads the Celery app when Django starts, so views can enqueue tasks
  wsgi.py       entry point for gunicorn
core/
  views.py      healthz view
webhooks/       models: Installation, Repository, Delivery
  views.py      GitHub webhook endpoint
  signatures.py    checks that GitHub signed the request body
  deliveries.py    records a delivery, or reports that it's a repeat
  installations.py  saves an installation and its repositories
githubapp/      GitHub API client (no models)
  auth.py       signs the App's JWT and trades it for an installation token
  client.py     sends requests, logs failures and follows pagination
ingest/         models: WorkflowRun, Artifact, Test, TestResult
detection/      model: FlakeEvent
comments/       models: PrComment, PrCommentSection
tests/
  test_health.py   /healthz responds, rejects POST
  test_setup.py    database reachable, no missing migrations, Celery reads Django settings
  test_schema.py   unique constraints, cascades, foreign key naming, admin registration
  test_webhook_fixtures.py  webhook fixtures are sanitized and have the needed fields
  test_webhook_view.py      endpoint limits, routing and status codes
  test_webhook_security.py  signatures and repeated deliveries
  test_webhook_installations.py  installation events save the right rows, in any order
  test_github_auth.py       App JWT and installation tokens
  test_github_client.py     request failures, logging and pagination
  fixtures/junit/  sample and malicious JUnit XML reports
  fixtures/webhooks/  sanitized GitHub webhook payloads
manage.py
```

Each feature app has `models.py`, `admin.py` and its own `migrations/`. Their
models depend on each other in one direction: `webhooks` ← `ingest` ←
`detection` and `comments` (`comments` also uses `webhooks`).

## Request flow

A request passes through Django's middleware in order: `SecurityMiddleware`
(HTTPS redirect and HSTS outside debug mode), WhiteNoise (serves collected
static files), sessions, CSRF, auth, messages and clickjacking protection, then
reaches a view.

`/healthz` returns `{"status": "ok"}` without touching the database or Redis.
It is a **liveness** check (the process is serving requests), not a
**readiness** check (its dependencies work).

`/webhooks/github` skips the CSRF check, because the signature proves who sent
the request. It checks, in order:

| Request | Response |
| --- | --- |
| Body over 5 MB | 413 |
| Missing or wrong signature, or no webhook secret configured | 401 |
| Signed, but no valid delivery ID or not a JSON object | 400 |
| Anything except `workflow_run.completed`, `installation.created` and `installation_repositories.added` | 204, not recorded |
| New delivery | 202, after its `Delivery` row, and any installation and repositories, are committed together |
| Repeated delivery | 200, not recorded again |

## Persistence

- **PostgreSQL:** configured from `DATABASE_URL`. After `migrate`, it holds
  Django's built-in tables (auth, admin, sessions, content types) and the
  project's ten tables. Fields, constraints and indexes are listed in
  [`DESIGN.md` §6](../../DESIGN.md#6-data-model).
  - Installations, repositories, artifacts and deliveries use GitHub's own ID as
    primary key. The other tables use an automatic `BigAutoField`.
  - Unique constraints reject repeats: a delivery, a run attempt, an artifact, a
    test's result in one attempt, a flake event in one group, a PR's comment and
    a workflow's section in it.
  - Deleting an installation or repository deletes all its data. Delivery
    records stay, because they aren't linked by a foreign key.
- **Redis:** Celery broker only (`REDIS_URL`). No result backend is configured.
- **Static files:** collected into the image at build time and served by
  WhiteNoise.

## Background processing

Configured in `config/settings.py` and checked by `tests/test_setup.py`:

- `CELERY_TASK_ACKS_LATE = True`: a message is acknowledged after its task
  finishes, so a task interrupted mid-run can be delivered again.
- `CELERY_WORKER_PREFETCH_MULTIPLIER = 1`: a worker reserves one message at a
  time.
- `CELERY_TASK_TIME_LIMIT = 300`: hard limit in seconds.

Not configured yet: a soft time limit, the Redis `visibility_timeout` (Celery's
default of one hour applies), retries, any task, `on_commit` enqueueing and the
recovery sweep.

## External integrations

**GitHub webhooks (incoming):** a development GitHub App is registered and
installed on the `flaky-playground` test repository. Its webhooks are verified
with `GITHUB_WEBHOOK_SECRET`.

**GitHub REST API (outgoing):** `githubapp/` signs a JWT with the App's private
key (`GITHUB_APP_CLIENT_ID`, `GITHUB_APP_PRIVATE_KEY_PATH`) and trades it for an
installation token, which can reach only that installation's repositories. It
requests a new token each time. Requests time out after 10 seconds. A failed one
is logged with its status code and raises `GitHubError`; nothing is retried.

## Security in place

- Secrets come from the environment; `.env` and `*.pem` are git-ignored.
  `DJANGO_SECRET_KEY` has no default, so the app refuses to start without one.
- `DEBUG` defaults to off. `ALLOWED_HOSTS` comes from the environment.
- Outside debug mode: HTTPS redirect (except `/healthz`), HSTS, secure session
  and CSRF cookies, and `X-Forwarded-Proto` trusted for a TLS-terminating load
  balancer.
- The container runs as a non-root user (uid 10001).
- Lint includes Ruff's `S` (security) rules; mypy runs in strict mode.
- `defusedxml` is installed, and fixtures for entity-expansion and external-
  entity attacks exist, but no code parses XML yet.

- Webhooks are accepted only with a valid HMAC-SHA256 signature of the raw body,
  compared in constant time. Without a configured secret, all are rejected.
- Request bodies are limited to 5 MB.

Not yet in place: `manage.py check --deploy` in CI.

## Reliability in place

- The Celery settings above (configured, not yet exercised by any task).
- `/healthz` for load balancer checks; health checks on the Compose services.
- CI on every pull request and on pushes to `main`: Ruff lint and format,
  mypy, a missing-migration check, pytest against Postgres 18, and a Docker
  build. `main` is protected and requires these checks.
- Reproducible installs from `uv.lock` (`uv sync --locked`).

## Known limitations

- Nothing user-facing works yet: the service doesn't process runs or post
  comments.
- No crash recovery exists, because no work is processed.
- No deployment: the image is built in CI but not pushed or run anywhere.

## Keeping this document current

Update it in the same pull request as any change to component
responsibilities, structure, data flow, persistence or deployment. Routine
changes inside a component don't need an update.
