# Merchant Candidate Format Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Normalize merchant candidates into consistent fields and render every candidate with the same card structure.

**Architecture:** Clean result titles at the existing search-result extraction boundary, then render only populated structured fields in the portal. Preserve existing URL trust labeling and selection behavior.

**Tech Stack:** Python, JavaScript, FastAPI templates, unittest

**Spec:** `docs/superpowers/specs/2026-11-11-merchant-candidate-format-design.md`

## Global Constraints

- Preserve the four-candidate limit and search quota behavior.
- Never invent missing addresses, phone numbers or sources.
- Do not change detection, report or payment behavior.
- Back up production code and database before deployment.

## Review Focus

- Search-result titles containing pipes and detail labels produce a clean store name.
- Address and phone remain separate fields and are not duplicated in the name.
- Missing address, phone or trusted source creates no misleading placeholder row.
- Candidate selection still fills the corresponding form fields.
- Untrusted source domains remain hidden in the UI.

---

### Task 1: Normalize candidate data and card rendering

**Files:**
- Modify: `doubao_search.py`
- Modify: `portal.html`
- Modify: `tests/test_doubao_search.py`
- Modify: `tests/test_merchant_resolution_portal.py`

**Interfaces:**
- Consumes: search result dictionaries with title, snippet and URL
- Produces: candidate dictionaries with clean structured fields

- [x] Add failing backend tests for pipe-separated and detail-prefixed titles.
- [x] Add failing portal contract tests for populated-only labeled rows.
- [x] Run focused tests and confirm expected failures.
- [x] Implement minimal backend title cleaning and frontend fixed card rendering.
- [x] Run focused tests and full suite.
- [x] Back up, deploy and verify production.
- [x] Commit and push the current branch.
