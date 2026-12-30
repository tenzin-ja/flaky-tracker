# Flaky Test Tracker — v1 Design

*Working name. Author: Tenzin Jamyang. Implementation spec for
[RFC 0001](docs/rfcs/0001-flaky-tracker-v1.md) rev. 5.*

> The RFC holds the decisions, rules, risks and plan. This document holds the
> exact limits, API calls, schema and algorithms needed to build it. Where the
> two disagree, the RFC wins, and this document gets fixed.

A GitHub App that records CI test results, detects which tests are flaky, and
comments on pull requests with the evidence, so developers can judge a failure.

---

## 1. Problem

A **flaky test** passes and fails on the same code with no change. Flaky tests
make developers rerun CI over and over, teach teams to ignore red builds, and are
hard to spot by hand because the evidence is spread across hundreds of runs.
Detecting them needs **history across runs**, which is what this App keeps.

## 2. What v1 does

1. A maintainer installs the App and adds one artifact-upload step to CI (§5.4).
2. The report of every supported completed workflow run is downloaded, and its
   test outcomes are stored.
3. Tests that pass and fail on **the same revision** get flake events (§7).
4. Each PR gets one comment, with one section per workflow, that gives every
   failed test one of three verdicts:

```markdown
<!-- flaky-tracker:v1 -->
### 🧪 `CI` · commit `a1b2c3d` — 3 of 214 tests failed

| Test | Verdict | Evidence |
| --- | --- | --- |
| `tests.test_auth::test_login_expired_token` | ⚠️ Has flaky history | Passed and failed on the same revision 2× in 30 days ([latest](…)). Can still be a real failure. |
| `tests.test_cards::test_import_variant` | ◻️ No flaky history observed | 7 prior observations in 30 days, no flip. Not proof of stability. |
| `tests.test_sync::test_backfill` | ❔ Not enough history | 1 of 3 prior observations needed in 30 days |

### ✅ `Integration` · commit `a1b2c3d` — all 12 reported tests passed
```

## 3. Scope

**In v1:** GitHub Actions; JUnit XML from **pytest**; same-repository `push`,
`schedule` and `pull_request` runs; one non-matrix test job and one suite per
workflow; both kinds of re-run; flake detection; PR comments; deployment on AWS.

**Not in v1:** other CI providers and documented setups for other test runners;
matrix, sharded or multiple test jobs per workflow; other triggers
(`workflow_dispatch`, `merge_group`, `pull_request_target`, …); comparison with
the default branch; **fork-triggered runs** (ignored entirely); stored failure
output; AI explanations; automatic recovery of missed webhooks; a dashboard;
quarantine or auto-retry; notifications outside GitHub.

---

## 4. Architecture

```
GitHub ──webhooks──► web (Django + gunicorn)
                       │ 1. verify signature   2. record delivery + run (1 txn)
                       │ 3. on_commit → enqueue   4. return 202
                       ▼
                     Redis ──► worker (Celery, concurrency 1) ──► GitHub REST API
                                   ▼
                              PostgreSQL ◄── admin (/admin/)
                                   ▲
   EventBridge Scheduler ──► short-lived sweep task (management command)
```

**One image, three uses:** `web` (`gunicorn config.wsgi`), `worker`
(`celery -A config worker --concurrency=1`) and the scheduled sweep command (§9).
There is no Celery Beat process.

**Why the handler does almost nothing:** GitHub expects a response within ~10 s.
Downloading artifacts takes longer, so the handler records the event and
returns; the worker does the slow work.

**Closing the Postgres–Redis gap**
([ADR 0005](docs/decisions/0005-recorded-run-recovery.md)):

1. The task is enqueued with `transaction.on_commit`, only after the run row is
   committed.
2. The **run row is the source of truth.** If enqueueing never happens (a crash,
   or Redis is down), the run stays `pending`, and the sweep re-enqueues it.
   Processing is idempotent, so a duplicate message is harmless.
3. If publishing fails, the error is logged and the webhook still returns 2xx,
   because the run is already recorded.

---

## 5. GitHub integration

### 5.1 App registration

- **Permissions:** Actions **read**, Pull requests **read & write** (this also
  allows comments on PRs through the issues API), Metadata **read**.
- **Events:** `Workflow run`. Apps receive `installation` and
  `installation_repositories` events automatically.
- **Secrets:** webhook secret and private key (`.pem`), never committed.

### 5.2 Receiving webhooks

1. Reject bodies over **5 MB** (413). Read the **raw body** before parsing JSON.
2. HMAC-SHA256 over the raw body with the webhook secret; compare it to
   `X-Hub-Signature-256` with `hmac.compare_digest`. Mismatch, or no secret configured → 401.
   Signed, but no valid delivery GUID or not a JSON object → 400.
3. Route by `X-GitHub-Event`:
   - `workflow_run` with `action == "completed"`: continue.
   - `installation`, `installation_repositories`: lifecycle handling (§5.8).
   - Anything else, including `requested` and `in_progress`: 204.
4. **Supported runs only.** In these cases, record the delivery, create no run
   and return 202:
   - **Forks:** `workflow_run.head_repository.id` differs from `repository.id`,
     or `head_repository` is missing.
   - **Triggers:** `workflow_run.event` isn't `push`, `schedule` or
     `pull_request`.
5. In one transaction: insert `Delivery(guid=X-GitHub-Delivery)` (a unique
   violation means a duplicate, so return 200) and upsert
   `WorkflowRun(run_id, run_attempt)` with `status=pending`.
6. Enqueue `process_run` with `transaction.on_commit`, then return 202, even if
   publishing fails (§4).

All conclusions are accepted (`success`, `failure`, `cancelled`, `timed_out`,
…). The run's artifacts decide whether there's anything to ingest.

**Local development:** forward webhooks with ngrok (`ngrok http 8000`), whose
free plan includes a fixed domain, so the App's webhook URL doesn't change. Add
that domain to `DJANGO_ALLOWED_HOSTS`. Don't use smee.io: its client parses and
re-serializes the JSON, so the body can differ from the bytes GitHub signed. The
App settings page lists recent deliveries and can **redeliver** any of them.

**Payload facts confirmed in M0** (RFC §13): a re-run keeps the `run_id`,
increases `run_attempt` and sends no `requested` event. A `push` run's
`pull_requests` can list an open PR. The payload doesn't say which jobs ran or
which merge commit a `pull_request` run tested.

### 5.3 Authenticating as the App

1. **App JWT:** RS256, `iat` = now − 60 s, `exp` ≤ now + 10 min, `iss` = client
   ID, signed with the private key. Used only for `/app/...` endpoints
   (installation tokens).
2. **Installation token:**
   `POST /app/installations/{installation_id}/access_tokens` → token valid about
   1 h. For now, request a new one for each run. After deployment, cache it in
   Redis per installation until 5 min before expiry, and delete the cache entry
   on suspend or uninstall.

### 5.4 Test reports

**Naming convention:** `test-results-<suite>-<attempt>`, where `<suite>` is a
stable name such as `unit` and `<attempt>` is `${{ github.run_attempt }}`.

```yaml
- run: pytest --junitxml=reports/junit.xml
# Keep this step's name: it marks the job that runs the tests.
- name: Upload test results for Flaky Test Tracker
  uses: actions/upload-artifact@v7
  if: always()
  with:
    name: test-results-unit-${{ github.run_attempt }}
    path: reports/junit.xml
    if-no-files-found: error
```

**Name parsing:** strip the `test-results-` prefix; the last `-`-separated
segment must be all digits (the attempt); the rest must be non-empty (the suite).
The attempt is never guessed from upload time or list order
([ADR 0002](docs/decisions/0002-junit-artifact-results.md)).

| Artifact name | Suite | Attempt | Accepted? |
| --- | --- | --- | --- |
| `test-results-unit-3` | `unit` | 3 | only if this run attempt is 3 |
| `test-results-2` | none | 2 | no: the suite is missing |
| `test-results-unit` | `unit` | none | no: the attempt is missing, even on attempt 1 |
| `coverage-report` | n/a | n/a | ignored |

**Discovery:** `GET /repos/{o}/{r}/actions/runs/{run_id}/artifacts?per_page=100`,
following `Link` headers through every page. Filter by prefix in Python (the
`name` query parameter is exact-match). Earlier attempts' artifacts can still be
listed after "Re-run failed jobs", so always compare the suffix with this
attempt. Skip artifacts already in the `Artifact` table with `status=complete`.

| Artifacts with this attempt's suffix | Result |
| --- | --- |
| Exactly one | Ingest it |
| More than one | Unsupported: v1 allows one suite per workflow |
| None, or it has expired | Check whether the tests ran (below) |

**No report for this attempt**
([ADR 0012](docs/decisions/0012-detect-whether-tests-re-ran.md)): list the
attempt's jobs with
`GET /repos/{o}/{r}/actions/runs/{run_id}/attempts/{attempt}/jobs` (all pages)
and find those with a step named `Upload test results for Flaky Test Tracker`.

| Jobs with the step | Result | Observations | PR comment |
| --- | --- | --- | --- |
| One, `started_at` before the attempt's `run_started_at` | Tests not re-run | none | unchanged |
| One, started at or after it | Report missing | none | says so |
| None, or more than one | Unsupported setup | none | see §15 |

Don't use the job's `run_attempt`: GitHub gives a copied job the new attempt's
number. A report that a full re-run deleted before it was downloaded is also
"report missing", and is never replaced by another attempt's report
([ADR 0011](docs/decisions/0011-reports-lost-to-reruns.md)).

**Limits (per run unless noted):**

| Limit | Value | On breach |
| --- | --- | --- |
| Compressed artifact size | 50 MB (checked from `size_in_bytes` and while downloading) | artifact rejected |
| XML files | 500; non-`.xml` entries ignored | extra files skipped, `partial` |
| Decompressed size per XML file | 25 MB | file rejected |
| Total decompressed | 200 MB | remaining files rejected |
| Test cases | 50,000 | parsing stops, `partial` |
| Element nesting depth | 64 | file rejected |
| Name / classname / file length | 1,024 chars | truncated for display; identity uses a hash of the full value |
| Processing time | Celery soft limit 240 s, hard limit 300 s | run `partial` or retried |

**Download and unzip:** the artifact endpoint returns a **302 redirect** to a
short-lived URL; httpx needs `follow_redirects=True`. Copy it to a
`tempfile.SpooledTemporaryFile` while counting bytes. Read each zip entry through
`ZipFile.open()` in chunks, counting decompressed bytes. Never trust the size
the zip header claims, and never extract entries to disk.

**Parsing:** use `defusedxml`. Outcome: a `<failure>` or `<error>` child →
failed; `<skipped>` → skipped; otherwise passed. Handle both `<testsuites>` and
bare `<testsuite>` roots and nested suites. Parsing incrementally to save memory
is optional; the limits aren't. Fixtures are in `tests/fixtures/junit/`.

**Failure text is discarded.** `<failure>`, `<error>` and `<system-out>` content
is never stored or logged. Real pytest reports include source code there.

**Test key:** `file::classname::name`. pytest's default report has no `file`
attribute, so that part is empty and the test is displayed as
`tests.test_auth::test_login`.

**Aggregation:** the same test key appearing several times in one attempt
(runner-level retries) is stored as **counts** (`passed_count`, `failed_count`,
`skipped_count`) on one `TestResult`. A test with both passes and failures in one
attempt is itself a flake signal (§7).

**Atomicity:** the artifact's `TestResult` rows **and** its `status=complete`
are written in one transaction, so a crash can't leave half an artifact
ingested.

### 5.5 PR comments

- Only for runs with `event == "pull_request"` from the same repository, linked
  through `workflow_run.pull_requests[]`. `push` and `schedule` runs never write,
  even when their payload lists an open PR.
- **Current head check:** `GET /repos/{o}/{r}/pulls/{n}`. If `head.sha` differs
  from the run's `head_sha`, store the results but don't touch the comment.
- **Section heading:** the run's `workflow_name`. It's only for display: names can
  change and two workflows can share one, so `workflow_id` identifies the section.
- **Section ordering:** each section (per workflow) records `head_sha`,
  `workflow_run`, `run_attempt` and `run_started_at`. Replace it only if the incoming
  run is for the current head **and** (the section shows an older head, **or**
  the incoming `(run_started_at, run_attempt)` is newer).
- **Concurrency:** hold a Postgres advisory lock on `(repo, pr)` while reading
  sections, rendering and PATCHing, so overlapping tasks can't overwrite each
  other. Bound both the lock wait and the API call.
- **Create vs update:**
  1. If `PrComment.comment_id` is stored → `PATCH /repos/{o}/{r}/issues/comments/{id}`.
     On 404 (deleted), forget it and continue.
  2. Otherwise, list the PR's comments (all pages) and look for one whose
     author is the App's bot user and whose body contains the marker. If found,
     store its ID and PATCH.
  3. Otherwise `POST /repos/{o}/{r}/issues/{n}/comments` and store the ID in
     the same transaction that records the section.
- **States per section:** failures table; "✅ all N reported tests passed";
  "⚠️ test report missing (setup link)"; "⚠️ report rejected: <reason>";
  "⚠️ report partially processed: <reason>". An attempt whose tests weren't
  re-run leaves the section as it is.
- **Escaping:** test names, workflow names and other report text go inside code spans or blocks
  with backticks escaped; `@` becomes `@​` so nobody gets pinged; no raw
  HTML or auto-linked URLs from report content.

### 5.6 API client behavior

- **Pagination:** always `per_page=100`; follow `Link: rel="next"` until it's
  gone.
- **Primary limit:** if `x-ratelimit-remaining == 0`, wait until
  `x-ratelimit-reset`.
- **Secondary limit:** 403/429 with `retry-after` → wait that long; with no
  header → wait ≥ 60 s, doubling on each retry.
- **Permission errors:** 401, or 403 with no rate-limit signal → no retry; mark
  the run `failed` with a diagnostic code, visible in the admin.
- **Transient errors:** network errors and 5xx → Celery retry with exponential
  backoff and jitter, at most 5 times.
- **Not in v1:** a rate-limit backoff shared between workers. There is one worker.

### 5.7 Missed webhook deliveries

GitHub **doesn't automatically retry** failed deliveries. v1 doesn't recover
them either ([ADR 0006](docs/decisions/0006-missed-webhook-deliveries.md)): an
operator can redeliver them by hand from the App's settings for the **past 3
days**. A redelivery keeps its GUID, so §5.2 step 5 dedupes it if the original
was recorded. The README's setup docs state this limit.

### 5.8 Installation lifecycle

| Event | Action |
| --- | --- |
| `installation.created` | create or update the installation and the repositories listed in the payload |
| `installation.deleted` | delete the installation (cascades to all data); drop its cached token |
| `installation.suspend` / `unsuspend` | set or clear `suspended_at`; drop its cached token |
| `installation_repositories.added` | same, for the repositories added |
| `installation_repositories.removed` | delete the listed repositories and their data |

**Late and repeated events.** Events can arrive in any order, and a reinstall
gives the same repositories a new installation ID. So `created` and `added` both
save the installation from their own payload, and a repository that already has a
row is updated (installation, name, visibility) and keeps its history. The
delivery and the rows are saved in one transaction.

**Known gap.** The signed event is trusted without asking GitHub, so a late event
from an old installation can point a repository back to it until the next event.
GitHub issues no token for a removed installation, so its runs can't be
processed in the meantime. The access check below comes with the API client.

**Fail closed.** The lists can be incomplete when the repository selection
changes, and v1 doesn't resync everything. If our records and an event disagree,
check access with GitHub before processing; if that fails, don't process. A
`process_run` for a deleted repo or a suspended installation stops at the claim
without writing results.

**A repository row means the App has access.** There is no inactive state. So:

- A `workflow_run` event for a repository without a row can be a late delivery
  that arrived after the removal. Create the row only after GitHub confirms access.
- If a repository is deleted while its run is being processed, the final write
  matches nothing, and saving results fails on a foreign key. The task treats
  both as "repository gone" and stops without retrying.

---

## 6. Data model

Django models; migrations are generated from them. Every model is registered in
the admin. `→` means a foreign key (`on_delete=CASCADE` unless noted).

**Naming:** `run_id` always means GitHub's run ID, which every attempt of a run
shares. A foreign key to `WorkflowRun`, which is one attempt, is always named
`workflow_run` (column `workflow_run_id`). In the same way, `comment_id` always
means GitHub's comment ID, and a foreign key to `PrComment` is named `pr_comment`.

```
-- webhooks
Installation
  id (GitHub installation id, PK), account_login, suspended_at (null), created_at

Repository
  id (GitHub repo id, PK), installation →, full_name, is_private, created_at

Delivery
  guid (PK), event, action, installation_id (null, not a foreign key), received_at

-- ingest
WorkflowRun                                       -- one row per attempt
  id (PK), repo →, run_id, run_attempt, workflow_id, workflow_name,
  event, head_sha, pr_number (null), run_started_at,
  status (pending|processing|processed|partial|unsupported|rejected|failed),
  claimed_at (null), attempts, diagnostic_code ("" if none), created_at
  UNIQUE (run_id, run_attempt)
  CHECK (run_attempt >= 1)
  INDEX (status, created_at)                     -- sweep

Artifact
  id (GitHub artifact id, PK), workflow_run →, name, suite, attempt,
  size_bytes, status (complete|rejected|partial), reject_reason, processed_at

Test
  id (PK), repo →, workflow_id, suite, key_hash (sha256 of test_key),
  test_key (display, truncated), file, classname, name, first_seen_at
  UNIQUE (repo, workflow_id, suite, key_hash)

TestResult
  id (PK), test →, workflow_run →, artifact →, outcome (passed|failed|skipped),
  passed_count, failed_count, skipped_count, duration_ms (null),
  occurred_at (= workflow_run.run_started_at), group_key
  UNIQUE (test, workflow_run)
  INDEX (test, occurred_at DESC)                  -- prior observations
  INDEX (test, group_key)                         -- flake detection

-- detection
FlakeEvent
  id (PK), test →, group_key, occurred_at
  UNIQUE (test, group_key)
  INDEX (test, occurred_at DESC)

-- comments
PrComment
  id (PK), repo →, pr_number, comment_id (null), updated_at
  UNIQUE (repo, pr_number)

PrCommentSection
  id (PK), pr_comment →, workflow_id, head_sha, workflow_run →, run_started_at,
  run_attempt, body_markdown
  UNIQUE (pr_comment, workflow_id)
```

**Outcome rule:** `outcome = failed` if `failed_count > 0`, else `passed` if
`passed_count > 0`, else `skipped`.

**Run outcome:** `status` says whether the work is finished, and
`diagnostic_code`, a short fixed code, says why it ended that way. It never holds
report content. Both cases without a report (§5.4) are finished work, so only the
code differs:

| Case | `status` | `diagnostic_code` |
| --- | --- | --- |
| Tests not re-run | `processed` | `tests_not_rerun` |
| Report missing | `processed` | `report_missing` |

**Repeated artifacts:** GitHub can list an earlier attempt's artifact again with
the same ID. The suffix check (§5.4) skips it. If that check ever fails, the
primary key rejects the second row.

**Retention:** the sweep command (§9) deletes `TestResult` rows with
`occurred_at` older than 90 days in bounded batches, and flake events with them.
Every statistic shown to users states its window and sample count.

---

## 7. Flaky detection

**Group key** (computed at ingest and stored on `TestResult`):

| `event` | `group_key` | Compares |
| --- | --- | --- |
| `push`, `schedule` | `sha:<workflow_id>:<head_sha>` | runs and attempts of the same commit |
| `pull_request` | `run:<run_id>` | attempts of one run, which test the same merge commit |

Other events never create a run (§5.2). The suite and workflow are part of the
test's identity (`Test`), so results from different suites are never compared.

**Recording flake events:** after an artifact is stored, under
`pg_advisory_xact_lock(hash(repo_id))`, for each test touched:

```sql
-- does this test now have both outcomes within this group?
SELECT SUM(passed_count) > 0 AND SUM(failed_count) > 0, MAX(occurred_at)
FROM test_result
WHERE test_id = %s AND group_key = %s;
-- if yes: INSERT INTO flake_event (test_id, group_key, occurred_at) ... ON CONFLICT DO NOTHING
```

The lock matters: without it, two workers storing the passing and the failing
result for the same group at the same moment could each see only their own row,
and both would miss the flake.

**Prior observation:** an earlier accepted attempt, inside the window, in which
this test ran and wasn't skipped. The current attempt doesn't count; earlier
attempts of the same run count separately.

**Verdicts** (failed tests in a PR run on the current head), in order
([ADR 0007](docs/decisions/0007-flake-detection-and-verdicts.md)):

1. **Has flaky history:** at least `FLAKY_MIN_EVENTS` (1) flake events in the
   last `FLAKY_WINDOW_DAYS` (30) days.
2. **Not enough history:** fewer than `FLAKY_MIN_OBSERVATIONS` (3) prior
   observations.
3. **No flaky history observed:** at least 3 prior observations and no flake
   event. It doesn't mean the test is stable, or that the PR broke it.

**Known limitations (README):** a flake is only seen when the same revision is
tested more than once; renamed tests start with no history; parametrized tests
are tracked per parameter set; tests that only run on PRs gain history slowly;
an environment change can look like a flake; workflows that check out a different
ref than the triggering commit aren't supported.

---

## 8. AI explanations

Not in v1 (RFC §16, F1). The section number is kept so references stay valid.

---

## 9. Background jobs

| Job | Trigger | Does |
| --- | --- | --- |
| `process_run(run_pk)` (Celery task) | webhook (`on_commit`), sweep | claim → discover → ingest → detect → comment → finish |
| Sweep (management command) | EventBridge Scheduler in production; by hand locally | re-enqueue stale runs, prune old data (§6), exit |

**Claim and final write**
([ADR 0005](docs/decisions/0005-recorded-run-recovery.md)):

- The claim is one conditional update. It matches only a `pending` run, or a
  `processing` run whose claim is stale, and only if the installation isn't
  suspended. It sets `processing` and `claimed_at`, and commits before any
  network call. If it matches nothing, the task does nothing.
- The final write matches only if the run is still `processing` with the **same
  `claimed_at`** this task set. If it matches nothing, a newer execution owns the
  run and the result is discarded.
- `claimed_at` identifies the claim. Separate claim tokens and heartbeats are
  deferred until there is more than one worker.

**Sweep rules:** re-enqueue runs `pending` for more than 5 min, and `processing`
runs whose `claimed_at` is more than 10 min old.

**Timing (all must hold):** soft time limit 240 s < hard time limit 300 s < stale
claim 10 min < Redis `visibility_timeout` 1 h. A task is killed well before its
claim counts as stale. These values are checked with crash tests (RFC §11).
Settings to add in M1: `CELERY_TASK_SOFT_TIME_LIMIT`,
`CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": 3600}`. Time limits
aren't enforced with `--pool=solo`, so crash tests run in a Linux container.

**Already configured:** `CELERY_TASK_ACKS_LATE`,
`CELERY_WORKER_PREFETCH_MULTIPLIER = 1`, `CELERY_TASK_TIME_LIMIT = 300`.

**Idempotency:** the claim, `Artifact.status`, `UNIQUE (test, workflow_run)`, `UNIQUE
(test, group_key)` on flake events, and the comment marker lookup.

**Testing tasks:** call the task functions directly against the test database,
with GitHub mocked by `respx`; one smoke test covers the Celery wiring.

---

## 10. Security and privacy

- Signed webhooks only; 5 MB body cap; constant-time comparison.
- Least-privilege permissions (§5.1); no repository contents.
- All report content is untrusted: size and count limits (§5.4), `defusedxml`,
  depth cap, field caps, deadlines.
- **What's stored** (stated in the README): test identifiers, outcomes,
  durations, and which run and commit they came from. Failure messages, stack
  traces and raw reports are never stored or logged. Test names can contain
  unexpected text, so they are limited and escaped.
- Uninstalling or removing a repo deletes its data (cascade).
- Secrets: AWS Secrets Manager in production, `.env` locally; OIDC for CI
  deploys.

---

## 11. Deployment and operations

Infrastructure is defined in **Terraform** (`infra/`), deployed in M3.

| Piece | AWS service |
| --- | --- |
| Images | ECR |
| `web`, `worker` | ECS Fargate: two services, one image. `worker` runs one task and deploys stop-before-start (minimum healthy 0%, maximum 100%) |
| Recovery sweep | EventBridge Scheduler → short-lived ECS task, same image |
| HTTPS for webhooks | ALB + ACM certificate |
| Database | RDS PostgreSQL (smallest; may share Cardfolio's instance) |
| Broker | ElastiCache Redis or a Redis container (open question) |
| Secrets | Secrets Manager → task environment variables |
| Logs, metrics, alarms | CloudWatch |

- **CI/CD:** every PR runs lint, types, tests and a Docker build. A merge to
  `main` pushes the image to ECR, runs `migrate` as a one-off ECS task, then
  updates the services. AWS access uses OIDC.
- **Logs:** JSON lines carrying `delivery_guid`, `run_id`, `run_attempt` and
  the task ID.
- **Alarms:** runs stuck `pending` > 15 min; task failure rate; 5xx on
  `/webhooks/github`.
- **Metrics** (RFC §9): webhook acknowledgement latency; webhook-to-comment
  latency; GitHub delivery delay (`run.updated_at` → receipt), reported
  separately; age of the oldest pending run; processed and failed runs; sweep
  re-enqueues; duplicate deliveries suppressed.
- **Not in v1:** Sentry, tracing, autoscaling, multi-AZ.
- **Cost:** smallest sizes, one task per service, no NAT gateway, an AWS Budget
  alert, and `terraform destroy` when idle. Estimate before provisioning.

---

## 12. Testing strategy

- **Unit:** signature verification; artifact-name parsing table (§5.4); JUnit
  parser with every fixture plus oversized and deeply nested files; group-key
  table; verdict table; comment rendering and escaping; failure text is never
  stored.
- **Integration:** tasks against a real Postgres test database, GitHub mocked
  with `respx`, including pagination and rate-limit responses.
- **Acceptance (M2–M4):** the scenarios in RFC §10, including full and
  failed-jobs re-runs, tests not re-run, duplicate and reordered deliveries,
  worker crash mid-run, a stale execution finishing late, and two runs racing to
  update one comment.
- **Failure injection (M4):** results are published in `docs/reliability.md`.
- **End to end:** the `flaky-playground` repo with randomly failing tests,
  real PRs and real comments.

---

## 13. Roadmap

Milestones and dates are in RFC 0001 §10. In short:

M0 setup & spikes → M1 walking skeleton → M2 detection correctness → M3 cloud
deployment → M4 reliability → M5 operational readiness → M6 portfolio release.

## 14. Stretch goals (after v1)

- Comparison with the default branch
- Matrix and multi-job workflows
- Preserving reports that a re-run would delete (ADR 0011)
- Fork PRs with an isolated, untrusted history
- GitHub Check Run alongside the comment
- Read-only dashboard (Django templates; public repos first)
- Weekly "flakiest tests" digest issue
- SQS as the Celery broker, with a write-up of the trade-offs
- Failure-rate thresholds tuned on collected data

## 15. Open decisions

See RFC 0001 §11, and:

- **Unsupported setup (§5.4):** what should the comment show when no job has the
  named step? A workflow that has nothing to do with tests, such as a deploy,
  looks the same as a renamed step. Decide in M1.
