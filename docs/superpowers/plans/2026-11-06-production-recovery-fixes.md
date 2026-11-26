# Production Recovery Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Repair the recovered merchant web-resolution flow and lock the existing service-order catalog to its admin UI contract.

**Architecture:** Put the testable resolution workflow in dependency-free `geo_core.py`; keep provider-specific calling in `app.py`. Add standard-library tests so verification does not require payment credentials, model access, or a running server.

**Tech Stack:** Python 3, `asyncio`, `unittest`, FastAPI application code

**Spec:** `docs/superpowers/specs/2026-11-06-production-recovery-fixes-design.md`

## Global Constraints

- No production deployment or restart.
- No product, price, schema, or payment behavior changes.
- Tests must fail before production code changes.

## Review Focus

- Disabled lookup must not make a network/model call.
- Model failures must degrade to safe alias-only output.
- Unverified phone, address, and links must remain blank.
- Backend service products must exactly match the recovered admin UI.
- Direct purchase must remain restricted to `detect`.

---

### Task 1: Merchant resolution workflow

**Files:**
- Modify: `geo_core.py`
- Modify: `app.py`
- Create: `tests/test_merchant_resolution.py`

**Interfaces:**
- Produces: `resolve_merchant_profile(legal_name, industry, location, street, web_search_enabled, lookup)`
- Consumes: an optional async `lookup(prompt) -> str` callable

- [ ] Write tests for disabled lookup, verified lookup, and lookup failure.
- [ ] Run the focused tests and confirm they fail because the workflow is absent.
- [ ] Implement the core workflow and make the route delegate to it.
- [ ] Run focused and full tests.
- [ ] Commit the merchant-resolution fix.

### Task 2: Service product contract and recovery notes

**Files:**
- Create: `tests/test_product_contract.py`
- Modify: `docs/PRODUCTION_RECOVERY_2026-11-06.md`

**Interfaces:**
- Pins the recovered product codes, names, prices, and direct/service split.

- [ ] Write a contract test comparing `app.py` product definitions with `admin.html`.
- [ ] Run it and confirm the current recovered catalog passes; no product code change is expected.
- [ ] Correct the recovery note that incorrectly called the service set empty.
- [ ] Run the complete verification suite.
- [ ] Commit tests and documentation correction.
