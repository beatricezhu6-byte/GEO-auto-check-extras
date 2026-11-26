# Background Detection Design

## Intent

Prevent long GEO checks from being reported as connection failures when they exceed the reverse proxy timeout. A submitted check must remain observable across refreshes and must never generate or charge twice for the same submission.

## Goals

- Return a persistent job identifier immediately after a valid submission.
- Run the existing GEO sampling and report generation outside the request lifetime.
- Let the portal poll job state and automatically open the completed report.
- Preserve the submitted form across payment, refresh, and transient network failures.
- Charge one credit only after one report is stored successfully.
- Reusing the same submission key must return the same job and report.

## Non-goals

- Do not change scoring, sampling dimensions, payment pricing, or account rules.
- Do not introduce an external queue service for this release.
- Do not remove existing reports or modify historical orders.

## Constraints

- SQLite remains the source of truth.
- Existing synchronous `/api/check` clients remain compatible during rollout.
- Jobs and their payloads must survive page refresh and application restart.
- No secret, credential, or raw database content is committed.

## Approaches considered

1. Increase Nginx timeout. Rejected because model latency can still exceed any fixed browser-facing timeout and the client can disconnect.
2. Reduce GEO samples. Rejected because it weakens report completeness.
3. Persistent background job with polling. Selected because it separates model latency from the HTTP request, supports refresh recovery, and gives idempotency a durable boundary.

## Design

Add a `detection_jobs` table containing a unique client submission key, user, serialized input, state, report token, error text, timestamps, and credit-consumption marker. `POST /api/check/jobs` validates login and entitlement, returns an existing job for the same user/key, or creates a queued job and schedules it. `GET /api/check/jobs/{id}` returns only the owning user's job status.

The worker reuses the existing detection pipeline. A database transaction stores the report, decrements the credit once, and marks the job completed. Failed jobs store a safe user-facing error and do not decrement credit. On startup, queued/running jobs are returned to queued state and rescheduled; polling a queued job may also safely trigger scheduling.

The portal generates and persists a submission key with its draft, submits once, polls while queued/running, and redirects when complete. Refreshing restores the active job. Network polling failures show a continuing-state message rather than encouraging a duplicate submission.

## Release safety

Database migration is additive. Tests cover idempotency, ownership, completion, failure without charging, and portal refresh recovery. Deployment starts with code/database backup, schema initialization, service restart, health check, and one dedicated acceptance account. Rollback restores code; the additive table may remain safely unused.
