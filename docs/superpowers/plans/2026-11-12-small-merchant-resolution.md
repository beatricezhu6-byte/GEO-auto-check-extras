# Small Merchant Resolution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find local small merchants despite harmless category-word differences while preserving the official map/storefront name.

**Architecture:** Add a conservative brand-core matcher to candidate extraction and run a bounded sequence of local search queries in the existing merchant resolver. Merge and deduplicate candidates, require source and address evidence, and keep ambiguous results user-selectable.

**Tech Stack:** Python, FastAPI, existing Doubao Search client, `unittest`, HTML/JavaScript portal.

**Spec:** `docs/superpowers/specs/2026-11-12-small-merchant-resolution-design.md`

## Global Constraints

- Continue using the existing free search service; do not add a paid map API.
- Search aliases must never overwrite the official merchant name.
- Candidates require a valid source URL and detailed address evidence.
- Do not automatically select among multiple local stores.

## Review Focus

- Category insertions such as `刁四麻辣烫` versus `刁四藤椒麻辣烫` must match.
- Generic category-only names must not match unrelated stores.
- Out-of-area results must not appear as local candidates.
- News and brand-introduction pages must remain excluded.
- Existing exact-name candidates and the four-result limit must remain stable.

---

### Task 1: Conservative small-merchant name matching

**Files:**
- Modify: `doubao_search.py`
- Test: `tests/test_doubao_search.py`

**Interfaces:**
- Produces: `merchant_name_matches(candidate_name: str, requested_name: str) -> bool`
- Consumes: normalized search titles/snippets already handled by `extract_merchant_candidates`.

- [ ] Add failing tests for `刁四麻辣烫` matching `刁四藤椒麻辣烫`, unrelated麻辣烫 not matching, and exact-name behavior remaining unchanged.
- [ ] Run the focused tests and confirm the new variant case fails.
- [ ] Implement core brand-token matching and use it in candidate extraction without rewriting `storefront_name`.
- [ ] Run `tests.test_doubao_search` and confirm all cases pass.
- [ ] Commit the tested matcher change.

### Task 2: Bounded local query expansion and candidate merging

**Files:**
- Modify: `app.py`
- Test: `tests/test_doubao_search.py`

**Interfaces:**
- Consumes: `extract_merchant_candidates(results, legal_name)`.
- Produces: a deduplicated list of at most four candidates across bounded full-name and core-name searches.

- [ ] Add failing source-contract tests for multiple bounded search queries, address/area terms, deduplication, and the existing free-search client.
- [ ] Run the focused tests and confirm the query-expansion assertions fail.
- [ ] Implement at most three search combinations and merge candidates by URL/address while preserving official result names.
- [ ] Run focused resolver and search tests.
- [ ] Commit the query-expansion change.

### Task 3: Regression, deployment, and live acceptance

**Files:**
- Modify only if a regression requires it: `portal.html`
- Test: `tests/`

**Interfaces:**
- Consumes: `/api/merchant/resolve` response and existing candidate-card selection.
- Produces: deployed small-store lookup with no payment, report, or account regressions.

- [ ] Run the complete test suite and require zero failures.
- [ ] Back up the production files before deployment.
- [ ] Deploy only changed tested files and restart the GEO service.
- [ ] Verify health and database integrity.
- [ ] Live-test `刁四麻辣烫` in 黄岛区, confirm local candidates and official-name preservation, then test one existing large chain.
- [ ] Push the final implementation commits to the current GitHub branch.
