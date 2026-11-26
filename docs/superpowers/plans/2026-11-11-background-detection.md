# Background Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make long GEO checks persistent, resumable, and idempotent so proxy timeouts cannot create false failures or duplicate charges.

**Architecture:** Store detection jobs in SQLite and execute the existing detection pipeline asynchronously after returning a job id. The portal polls an authenticated status endpoint and restores an active job after refresh.

**Tech Stack:** Python, FastAPI, SQLite, vanilla JavaScript, unittest/pytest

**Spec:** `docs/superpowers/specs/2026-11-11-background-detection-design.md`

## Global Constraints

- Preserve existing scoring, payment, account, report, and order behavior.
- Store no secrets in source control.
- Debit exactly once and only after report persistence.
- Keep rollout additive and reversible.

## Review Focus

- Repeated submit with the same key returns one job and one report.
- Refresh during a running job resumes polling without a second submission.
- A worker/model failure leaves credit unchanged and exposes a safe error.
- Another user cannot view or resume a job.
- Restarted queued/running jobs can be safely scheduled again.

---

### Task 1: Persistent detection-job storage

**Files:**
- Modify: `database.py`
- Test: `tests/test_detection_jobs.py`

**Interfaces:**
- Produces: additive `detection_jobs` schema and indexes used by API helpers.

- [ ] Write schema tests for required columns, unique `(user_id, submission_key)`, and status index.
- [ ] Run the focused tests and confirm they fail because the table is absent.
- [ ] Add the minimal additive schema and migration metadata.
- [ ] Run focused database tests and confirm they pass.

### Task 2: Idempotent job API and worker lifecycle

**Files:**
- Modify: `app.py`
- Test: `tests/test_detection_jobs.py`

**Interfaces:**
- Consumes: `detection_jobs` table.
- Produces: `POST /api/check/jobs` and `GET /api/check/jobs/{job_id}`; scheduling and terminal-state helpers.

- [ ] Write failing tests for creation, same-key reuse, ownership, completion, failure, and restart recovery.
- [ ] Run focused tests and verify expected failures.
- [ ] Extract the existing check pipeline behind a worker-safe function without changing scoring.
- [ ] Implement job creation/status endpoints and in-process scheduling with a per-job guard.
- [ ] Make report insert, credit debit, and completed job state one database transaction.
- [ ] Run focused tests and existing payment/report tests.

### Task 3: Portal polling and refresh recovery

**Files:**
- Modify: `portal.html`
- Test: `tests/test_detection_jobs_portal.py`

**Interfaces:**
- Consumes: job create/status JSON.
- Produces: saved active-job state, polling UI, terminal redirect/error behavior.

- [ ] Write failing source-contract tests for stable submission keys, one submit, polling, reload recovery, and non-duplicating network errors.
- [ ] Run focused tests and verify expected failures.
- [ ] Implement the minimal portal job state and polling flow.
- [ ] Run focused portal tests and paid-checkout portal tests.

### Task 4: Full verification and controlled deployment

**Files:**
- Modify: `docs/CODEX_MEMORY.md` only if project facts changed.

**Interfaces:**
- Consumes: completed implementation.
- Produces: verified commit, GitHub push, production backup, deployment, and acceptance evidence.

- [ ] Run the full local test suite and syntax checks.
- [ ] Review diff for secrets, unrelated edits, and migration safety.
- [ ] Commit and push the implementation to the current branch.
- [ ] Back up production code and database and verify backup integrity.
- [ ] Deploy additive changes, initialize schema, restart, and verify health.
- [ ] Run acceptance: submit once, observe queued/running, complete, refresh recovery, one report, and one debit.
- [ ] Record the verified result in project memory and push that update separately.
