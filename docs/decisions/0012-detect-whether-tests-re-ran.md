---
status: Accepted
date: 2026-12-17
source: RFC 0001 §5.2, §5.3, §13; R3
supersedes:
superseded_by:
---

# 0012. Find the test job by its upload step to tell whether tests re-ran

## Context

"Re-run failed jobs" creates a new attempt, but only failed jobs run again. If
`lint` failed and the tests passed, the new attempt has no test report. The app
must tell two cases apart:

- **Tests not re-run:** nothing was lost. Add no observation and leave the PR
  comment as it is.
- **Report missing:** the tests ran but their report isn't there. Say so.

The `workflow_run` payload doesn't say which jobs ran. The M0 spike (one
`pull_request` run with a `lint` and a `test` job) showed what the jobs API
returns for an attempt in which only `lint` ran again:

| Field of the `test` job | Value in attempt 3 | Useful? |
| --- | --- | --- |
| `run_attempt` | 3, although it last ran in attempt 2 | No, misleading |
| `conclusion` | `success`, copied from attempt 2 | No |
| `started_at` | 75 seconds before attempt 3 started | Yes |
| `steps` | Same names and times as in attempt 2 | Names the job's steps |

So a job that started before its attempt did was copied, not run. The app still
needs to know which job is the test job. This was seen in one run; it isn't
documented GitHub behavior that we found.

## Constraints

- Setup must stay one install plus one workflow step.
- A missing report must never be hidden or counted as a pass.
- No new GitHub permissions. Listing jobs needs only Actions read.

## Alternatives considered

| Option | For | Against |
| --- | --- | --- |
| **Fixed name on the upload step** | Finds the exact job; the step is already required | Breaks if the step is renamed |
| Assume the tests didn't run if any job was copied | No setup change | Wrong if the tests re-ran and their upload failed, which hides a missing report |
| Match the job to the previous report's upload time | No setup change | Ambiguous when jobs overlap; timing guesses were rejected in [0002](0002-junit-artifact-results.md) |
| Support only "Re-run all jobs" | Simplest | Drops a common way to re-run, and full re-runs delete reports ([0011](0011-reports-lost-to-reruns.md)) |

## Decision

The documented setup names the upload step
`Upload test results for Flaky Test Tracker`.

If an attempt has its own report, use it and skip this check. Otherwise, list
that attempt's jobs and look for the ones with that step:

| Jobs with the step | Outcome |
| --- | --- |
| One, started before the attempt | Tests not re-run |
| One, started at or after the attempt | Report missing |
| None, or more than one | Unsupported setup, with a reason. Never "tests not re-run" |

"The attempt started" means its `run_started_at`.

## Consequences

- Both kinds of re-run can be supported, so RFC risk R3's fallback isn't needed.
- Renaming the step doesn't affect attempts that have a report.
- An attempt without a report costs one more API request, or more if its jobs
  span several pages.
- It relies on undocumented behavior, so it needs a test using captured API
  responses.

## Revisit if

- A copied job ever has a start time after its attempt started.
- A job that is cancelled or skipped before the upload step doesn't list it.
  This wasn't tested.
- GitHub adds a field that says whether a job was copied.
- Matrix or multiple test jobs are supported.
