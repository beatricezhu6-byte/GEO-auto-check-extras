# Direct Cashier and Candidate Cards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make zero-credit detection open the existing ¥29.9 cashier immediately and present clean, evidence-backed merchant candidate cards.

**Architecture:** Keep the backend as the source of truth for credits, order reuse, and payment readiness. Adjust only portal transition UI and candidate filtering/rendering.

**Tech Stack:** FastAPI, Python standard library, vanilla HTML/CSS/JavaScript, unittest

**Spec:** `docs/superpowers/specs/2026-11-11-direct-cashier-and-candidate-cards-design.md`

## Global Constraints

- Preserve existing credits, orders, reports and payment callbacks.
- Do not create a second payment/order path.
- Render search-derived text with `textContent` only.
- Candidate list is capped at 4.

## Review Focus

- Zero credits with charging enabled opens the cashier without intermediate result copy.
- Existing credits still start detection without cashier.
- Closing cashier restores the submit button and keeps the form draft.
- Repeated submit reuses backend pending order and remains guarded in the browser.
- News/article results with a brand mention are excluded from candidates.

---

### Task 1: Direct cashier transition

**Files:**
- Modify: `portal.html`
- Test: `tests/test_paid_detection_portal.py`

**Interfaces:**
- Consumes: `/api/check/jobs` response fields `need_pay`, `order_no`, `payment`
- Produces: existing `openPaidDetectionCashier(order, resume, onClose)` flow with no intermediate result panel

- [ ] Add failing portal contract assertions for direct cashier transition and draft preservation.
- [ ] Run focused test and confirm failure.
- [ ] Remove intermediate task copy for the submit/payment decision while preserving duplicate-submit guard.
- [ ] Run focused test and confirm pass.

### Task 2: Clean candidate filtering and cards

**Files:**
- Modify: `doubao_search.py`
- Modify: `portal.html`
- Test: `tests/test_doubao_search.py`
- Test: `tests/test_merchant_resolution_portal.py`

**Interfaces:**
- Consumes: search results with title, URL and snippet
- Produces: `extract_merchant_candidates(results, brand_name)` records and safe selectable DOM cards

- [ ] Add failing tests that reject news copy and require labeled card fields and a selection action.
- [ ] Run focused tests and confirm failure.
- [ ] Tighten storefront extraction and build structured cards with source host labels.
- [ ] Run focused tests and confirm pass.

### Task 3: Verify and release

**Files:**
- Verify all changed files and tests

- [ ] Run full unittest suite and diff checks.
- [ ] Commit the complete change.
- [ ] Back up production code and database to a dated archive.
- [ ] Deploy only changed runtime files, restart service and verify `/api/health`.
- [ ] Push current branch to GitHub.
