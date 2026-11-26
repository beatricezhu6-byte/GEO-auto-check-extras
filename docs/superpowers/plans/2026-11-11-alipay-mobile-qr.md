# Alipay Mobile QR Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the desktop-presented Alipay QR code open Alipay's mobile checkout instead of a compressed desktop cashier page.

**Architecture:** Reuse the existing signed WAP payment request for QR contents. Keep order ownership, amount, callback settlement and frontend rendering unchanged.

**Tech Stack:** Python, FastAPI, Alipay RSA2 client, pytest

**Spec:** `docs/superpowers/specs/2026-11-11-alipay-mobile-qr-design.md`

## Global Constraints

- Do not change payment amount, callback settlement or WeChat payment behavior.
- Preserve server-side signing and existing order ownership checks.
- Back up production code and database before deployment.

## Review Focus

- QR links must use `alipay.trade.wap.pay` and `QUICK_WAP_WAY`.
- QR links must not contain desktop embedded QR parameters.
- Direct mobile checkout must remain WAP payment.
- Desktop direct checkout behavior must remain controlled by the configured product mode.
- Existing callback and order tests must remain green.

---

### Task 1: Generate mobile checkout links for Alipay QR codes

**Files:**
- Modify: `tests/test_alipay_pay.py`
- Modify: `alipay_pay.py`

**Interfaces:**
- Consumes: `AlipayClient.create_payment_url(..., mobile=True)`
- Produces: `AlipayClient.create_qr_payment_url(...)` returning a signed WAP checkout URL

- [x] **Step 1: Write the failing test**

Add a test asserting that `create_qr_payment_url` contains method `alipay.trade.wap.pay`, product code `QUICK_WAP_WAY`, and no `qr_pay_mode`.

- [x] **Step 2: Run the focused test and verify the expected failure**

Run: `pytest tests/test_alipay_pay.py -q`
Expected: the new QR test fails because the current URL uses page pay.

- [x] **Step 3: Implement the minimal change**

Change `create_qr_payment_url` to call `create_payment_url` with `mobile=True` and without desktop embedding.

- [x] **Step 4: Verify focused and full tests**

Run the focused payment test, then the full test suite. Expected: all pass.

- [x] **Step 5: Back up, deploy and verify production**

Back up `/opt/geo-check`, `.env` files and `/var/lib/geo-check/geo.db`; deploy only the changed payment client, restart the service, and verify health plus a signed QR response without completing a payment.

- [x] **Step 6: Commit and push**

Commit implementation, tests, spec and plan; push the current branch to `origin`.
