# Flaky Test Tracker

A GitHub App that records CI test results, detects flaky tests and comments the
evidence on pull requests, so developers can judge whether a failure is theirs.

> **Status:** in development; nothing user-facing works yet. A local end-to-end
> demo is planned for late January 2027 and an AWS deployment for mid-February.
> See [RFC 0001](docs/rfcs/0001-flaky-tracker-v1.md) for the scope and plan, and
> [DESIGN.md](DESIGN.md) for the detailed design.

## How it will work

1. You install the App on a repository and have CI upload pytest's JUnit XML
   report as an artifact named `test-results-<suite>-<attempt>`, for example
   `test-results-unit-1`.
2. When a workflow run finishes, the App downloads the report and stores each
   test's outcome. Failure messages and stack traces are never stored.
3. A test that both passes and fails on the **same revision** is recorded as a
   flake.
4. On pull requests, the App keeps one comment up to date that gives each failed
   test a verdict with its evidence: **has flaky history**, **not enough
   history** or **no flaky history observed**.

**Not in v1:** matrix or multiple test jobs per workflow, runs from forks, and
automatic recovery of webhooks missed while the App is down.

## Tech stack

- **App:** Python 3.13 · Django · Celery · Redis · PostgreSQL
- **GitHub integration:** GitHub App webhooks and REST API (httpx, PyJWT)
- **Tooling:** uv · Ruff · mypy · pytest
- **Delivery (planned):** Docker · GitHub Actions · Terraform · AWS (ECS Fargate,
  EventBridge Scheduler, RDS, Redis, ECR, Secrets Manager, CloudWatch)

## Local development

Requirements: [uv](https://docs.astral.sh/uv/) and Docker.

```bash
# 1. Start PostgreSQL and Redis
docker compose up -d

# 2. Install dependencies (creates .venv from uv.lock)
uv sync

# 3. Configure environment variables, then set DJANGO_SECRET_KEY in .env
cp .env.example .env             # Windows PowerShell: Copy-Item .env.example .env

# 4. Apply migrations and run the web server
uv run python manage.py migrate
uv run python manage.py runserver     # http://localhost:8000/healthz

# 5. Run a Celery worker (separate terminal)
uv run celery -A config worker --loglevel=info

# 6. Run checks
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy .
```

On Windows, Celery's default worker pool isn't supported; add `--pool=solo` when
running the worker outside Docker.

## Project layout

```text
config/          Django project: settings, URLs, Celery app, WSGI
core/            Shared pieces (health check)
webhooks/        GitHub webhook endpoint; installations, repositories and deliveries
ingest/          Workflow runs, artifacts, tests and results (models only)
detection/       Flake events (models only)
comments/        Pull request comments (models only)
tests/           pytest suite
  fixtures/      Sample JUnit XML reports and GitHub webhook payloads
docs/            RFC, decision records and the implemented architecture
```

The feature apps are filled in milestone by milestone; see [RFC 0001](docs/rfcs/0001-flaky-tracker-v1.md).

## License

MIT
