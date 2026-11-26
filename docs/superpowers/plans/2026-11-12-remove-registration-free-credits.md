# Remove Registration Free Credits Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Disable all future registration gifts and safely revoke each still-unconsumed legacy registration credit.

**Architecture:** Registration defaults become zero at every application/schema boundary. A focused migration utility previews eligible pre-cutoff accounts, creates an online SQLite backup, applies one-credit adjustments transactionally and records an audit action.

**Tech Stack:** Python, SQLite, unittest/pytest, FastAPI runtime configuration.

**Spec:** `docs/superpowers/specs/2026-11-12-remove-registration-free-credits-design.md`

## Global Constraints

- Preserve purchased and administrator-granted credits.
- Apply only after backup and preview.
- Cutoff is `2026-11-12 00:00:00` Asia/Shanghai.
- Push all code and operational records to the current GitHub branch.

## Review Focus

- Existing user with a report must not lose another credit.
- Pre-cutoff user with multiple credits and no report loses exactly one.
- Post-cutoff user is unchanged.
- Re-running the migration makes no second adjustment.
- Backup or transaction failure leaves production data unchanged.

---

### Task 1: Zero future registration grants

**Files:**
- Modify: `rollout.py`
- Modify: `database.py`
- Modify: `app.py`
- Test: `tests/test_paid_detection_rollout.py`

- [ ] Write failing tests for zero default and safe invalid-value fallback.
- [ ] Run the focused tests and confirm the expected failures.
- [ ] Change all registration/schema defaults to zero.
- [ ] Run focused tests and confirm they pass.

### Task 2: Safe legacy-credit migration

**Files:**
- Create: `free_credit_migration.py`
- Create: `tests/test_free_credit_migration.py`

- [ ] Write failing behavior tests for eligibility, exact one-credit removal, auditing and idempotency.
- [ ] Run the focused tests and confirm the expected failure.
- [ ] Implement dry-run planning, SQLite backup and transactional apply behavior.
- [ ] Run the focused tests and the full suite.

### Task 3: Production rollout and evidence

**Files:**
- Modify: `docs/OPERATIONS.md`
- Modify: `docs/CODEX_MEMORY.md`

- [ ] Push the pending memory commit and implementation commits.
- [ ] Back up production code and database.
- [ ] Deploy the tested files and set registration credits to zero.
- [ ] Preview and apply the migration once.
- [ ] Verify configuration, integrity, service health and remaining eligibility.
- [ ] Record deployment evidence and push it to GitHub.
