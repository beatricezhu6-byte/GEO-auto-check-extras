# Paid Detection Checkout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the final-step ¥29.9 payment flow for users without detection credits while keeping charging disabled until 2026-11-12 00:00 Asia/Shanghai.

**Architecture:** Keep the existing `/api/check`, order, Alipay, WeChat and verified callback paths. The server reuses one unpaid `detect` order per user when charging is enabled; the portal saves a non-sensitive detection draft locally, opens an in-page dual-channel cashier only after the final submit, and resumes detection only after payment has credited the account.

**Tech Stack:** Python/FastAPI/SQLite, HTML/CSS/vanilla JavaScript, unittest contract tests.

**Spec:** `docs/superpowers/specs/2026-11-09-paid-detection-rollout-design.md`

## Global Constraints

- `GEO_PAID_DETECTION_ENABLED` remains `false` in production during today's release.
- Existing users, credits, reports, orders and payments are never reset or reduced.
- Payment success is authoritative only through existing verified callbacks and idempotent credit granting.
- Detection inputs are saved only in browser local storage; never store passwords, payment data or session data.
- GEO and Zhilingquan administrator authentication remains isolated.

## Review Focus

- Repeated final-submit clicks reuse one unpaid detect order instead of creating duplicates.
- A paid order cannot grant credits twice when callbacks or polling repeat.
- Payment cancellation or timeout keeps the draft and does not start detection.
- Payment completion automatically resumes exactly one saved detection attempt.
- Mobile and desktop both expose usable Alipay and WeChat choices.

---

### Task 1: Idempotent pending detect order

**Files:**
- Modify: `app.py`
- Test: `tests/test_paid_detection_checkout.py`

**Interfaces:**
- Produces: `get_or_create_pending_detect_order(conn, user_id, source, now) -> sqlite3.Row`
- Consumed by: insufficient-credit branch in `POST /api/check`

- [ ] Write failing tests proving the first call creates a ¥29.9 one-credit detect order and repeated calls reuse it.
- [ ] Run the focused test and confirm failure because the helper does not exist.
- [ ] Implement the helper inside an immediate transaction and return only the signed-in user's unpaid detect order.
- [ ] Make `/api/check` return `need_pay`, `order_no`, `checkout_url`, `amount` and payment readiness only when paid detection is enabled.
- [ ] Run focused and full GEO tests.
- [ ] Commit with `feat: reuse pending paid detection order`.

### Task 2: Final-step payment modal and draft recovery

**Files:**
- Modify: `portal.html`
- Test: `tests/test_paid_detection_portal.py`

**Interfaces:**
- Consumes: `/api/check` payment response, existing order detail, Alipay QR and WeChat Native endpoints.
- Produces: local draft key `geo_detection_draft_v1` and an accessible in-page cashier.

- [ ] Write failing contract tests for the draft key, ¥29.9 modal, both payment channels, order polling and automatic post-payment resume.
- [ ] Run the focused test and confirm expected missing-contract failures.
- [ ] Save and restore only merchant detection fields in local storage.
- [ ] On `need_pay`, render the cashier without leaving the form; reuse the returned order number and existing payment QR endpoints.
- [ ] Poll the order status; after paid, show “支付成功，正在开始检测” and automatically resubmit the saved payload exactly once.
- [ ] Keep the draft on cancellation/error and clear it only after a report succeeds.
- [ ] Verify desktop/mobile layout and run focused plus full tests.
- [ ] Commit with `feat: add final-step paid detection cashier`.

### Task 3: Release gate with charging disabled

**Files:**
- Modify only tests/docs if verification finds a gap.

- [ ] Check diffs for secrets, databases, runtime files and unrelated changes.
- [ ] Run Python compilation and the complete GEO test suite.
- [ ] Review the whole branch for payment, order, credit and admin-isolation regressions.
- [ ] Back up production code and database, then publish only the tested GEO files.
- [ ] Verify production reports `paid_detection_enabled=false`, both payment channels remain ready, normal pages work and services are healthy.
- [ ] Commit any verification-only documentation, push the current branch to GitHub, and stop without enabling charging.
