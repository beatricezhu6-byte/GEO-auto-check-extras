# Merchant Candidate Selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let users choose the correct storefront when smart completion finds multiple public matches.

**Architecture:** Parse bounded provider results into evidence-backed candidates in `doubao_search.py`, attach them to the existing merchant resolution response, and render selectable cards in `portal.html`. Preserve the existing unique verified result path and safe fallback.

**Tech Stack:** Python 3.11, FastAPI, vanilla JavaScript, unittest.

**Spec:** `docs/superpowers/specs/2026-11-11-merchant-candidates-design.md`

## Global Constraints

- Return at most four candidates.
- Require an HTTP(S) public source URL; never invent address or phone.
- Do not automatically select an ambiguous candidate.
- Do not add provider calls beyond the existing guarded search request.

## Review Focus

- Duplicate results must collapse by URL and address.
- Results without a usable address must not become candidates.
- Phone numbers are optional and must remain bounded.
- Candidate content must be rendered with DOM text properties, not HTML injection.
- Empty candidates must preserve the current manual-entry fallback.

---

### Task 1: Evidence-backed candidate extraction

**Files:**
- Modify: `doubao_search.py`
- Modify: `app.py`
- Test: `tests/test_doubao_search.py`

**Interfaces:**
- Produces: `extract_merchant_candidates(results: list[dict], brand_name: str) -> list[dict]`
- Produces response field: `candidates: list[dict]`

- [ ] Write failing tests for valid candidates, duplicates, missing addresses, unsafe URLs, and four-item cap.
- [ ] Run the focused tests and confirm the expected failure.
- [ ] Implement minimal extraction and attach candidates only when the unique resolver returns no verified data.
- [ ] Run focused and full tests.

### Task 2: Portal candidate selection

**Files:**
- Modify: `portal.html`
- Test: `tests/test_merchant_resolution_portal.py`

**Interfaces:**
- Consumes: `response.candidates` from Task 1.
- Produces: candidate cards that fill `storefront_name`, `address`, `store_phone`, and `platform_url`.

- [ ] Write failing portal contract tests for candidate rendering, safe text assignment, and click-to-fill.
- [ ] Run the focused tests and confirm failure.
- [ ] Implement the smallest candidate list UI using DOM construction and `textContent`.
- [ ] Run focused and full tests.
- [ ] Back up production, deploy, run one live acceptance search, and push the commit.
