---
status: Accepted
date: 2026-12-16
source: RFC 0001 §5.2, §13 (M0 re-run spike)
supersedes:
superseded_by:
---

# 0011. Record reports lost to a full re-run as missing

## Context

The M0 spike re-ran one `pull_request` run three times:

| Attempt | Started with | Earlier artifacts afterwards |
| --- | --- | --- |
| 2 | Re-run all jobs | Attempt 1's was gone |
| 3 | Re-run failed jobs | Attempt 2's was kept |
| 4 | Re-run all jobs | Attempts 2 and 3's were gone |

A "gone" artifact was missing from the run's artifact list, and fetching it by
ID returned 404. The tests failed in attempt 2 and passed in attempt 4, so the
result didn't decide it. When exactly the artifacts are removed wasn't measured.

Normally the worker downloads a report soon after its run completes and stores
the results, so a later re-run loses nothing. The gap is a run that was recorded
but not processed yet, because the worker is down, behind or retrying, when
someone re-runs all jobs. The recovery sweep
([0005](0005-recorded-run-recovery.md)) can retry that run, but can't bring its
report back. If the web service is down too, the delivery itself is missed, which
[0006](0006-missed-webhook-deliveries.md) covers.

This was seen in one run of one repository. It is an observation, not
documented GitHub behavior.

## Constraints

- GitHub expects a webhook response within about 10 seconds.
- Setup must stay one install plus one workflow step.
- A lost report must never be counted as a pass or a failure.
- v1 scope is frozen.

## Alternatives considered

| Option | For | Against |
| --- | --- | --- |
| **Record the attempt's report as missing** | Simple; uses the missing-report outcome the design already has | Loses that attempt's observations, so a flake can go unnoticed |
| Download the report before answering the webhook | Shorter window in which it can be lost | Risks the response limit; downloads can still fail |
| Have the workflow send the report to the service | Doesn't depend on GitHub keeping the artifact | A secret and more setup in every repository; rejected in [0001](0001-github-app-integration.md) |

## Decision

When an attempt's artifact no longer exists, record its report as missing, with
a reason, and store no observations for it. Don't retry once GitHub confirms it
is gone, and never use another attempt's report in its place.

Look at preserving these reports again after v1.

## Consequences

- A flake can be missed, but never invented.
- Recovery of recorded runs (RFC G2) covers only reports that GitHub still has.
- A long worker outage or backlog makes losing reports more likely.

## Revisit if

- v1 is released: preserving reports is a candidate feature.
- Missing reports caused by re-runs turn out to be common.
- Further spikes or GitHub's documentation show different artifact behavior.
