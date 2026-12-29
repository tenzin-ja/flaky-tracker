# GitHub webhook fixtures

Real deliveries captured from a development GitHub App on 2026-12-15, 16 and 27,
then sanitized. The fields, nesting and value types are exactly what GitHub sent.

| File | `X-GitHub-Event` | What it is |
| --- | --- | --- |
| `ping.json` | `ping` | Sent when the App's webhook is created. No `action`. |
| `installation.created.json` | `installation` | The App was installed on one repository. |
| `installation_repositories.added.json` | `installation_repositories` | The same installation was given access to a second repository. |
| `workflow_run.requested.json` | `workflow_run` | A run was queued: `conclusion` is `null`. Must be ignored. |
| `workflow_run.completed.success.json` | `workflow_run` | The same run, finished with all tests passing. |
| `workflow_run.completed.failure.json` | `workflow_run` | A different run of the same commit, finished with a failing test. |
| `workflow_run.completed.pull_request.attempt_1.json` | `workflow_run` | A pull request run that passed. Lists the PR. |
| `workflow_run.completed.pull_request.attempt_2.json` | `workflow_run` | The same run after "Re-run all jobs": same run ID and commit, but it failed. |
| `workflow_run.completed.push.json` | `workflow_run` | The push to `main` made by merging that PR. Lists no PRs. |

## What was changed

- The account, names, email, commit message, commit SHAs, webhook address,
  App client ID and every ID were replaced. An ID that appears in several
  places, or in several files, has the same replacement everywhere.
- Replacement IDs keep a realistic size. Run IDs are larger than 32 bits, so a
  column that is too small fails in tests instead of in production.
- The JSON is indented for readability. GitHub sends it without extra spaces.

## Using them

- The signature headers aren't included: they were made with a real secret and
  wouldn't match the changed body. Tests sign the file's bytes with a test secret.
- `X-GitHub-Delivery` isn't included. Tests choose a GUID, and reuse it to
  simulate a redelivery.
- `workflow_run.requested.json`, `workflow_run.completed.success.json` and
  `workflow_run.completed.failure.json` come from `workflow_dispatch` runs,
  which v1 doesn't support.
- A push to a branch that has an open PR hasn't been captured yet. Its
  `pull_requests` list may not be empty.
