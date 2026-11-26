# Report Dimensions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a 5-point completed-detection floor and four evidence-based report dimensions.

**Architecture:** Keep score and diagnostic decisions in pure helpers in `geo_core.py`. Use existing report payloads and the previous report row; render compact cards through one template placeholder.

**Tech Stack:** Python, FastAPI, SQLite, unittest, HTML/CSS

**Spec:** `docs/superpowers/specs/2026-11-09-report-dimensions-design.md`

## Global Constraints

- A completed detection has a minimum displayed score of 5.
- Failed detections still produce no report and consume no credit.
- New dimensions do not add points and never invent evidence.
- No database schema or external-provider changes.

## Review Focus

- Zero AI and zero entity evidence returns 5, not 0.
- Scores already above 5 remain unchanged.
- Missing identity/source evidence is shown as pending verification.
- No previous report is shown as no historical comparison.
- Existing report payloads without new fields remain renderable.

---

### Task 1: Score floor and diagnostic helpers

**Files:**
- Modify: `geo_core.py`
- Create: `tests/test_report_dimensions.py`

**Interfaces:**
- Produces: `apply_completed_detection_floor(score: float) -> float`
- Produces: `build_report_dimensions(data: dict, previous_score: float | None = None) -> list[dict]`

- [ ] Write failing unit tests for floor, evidence-safe statuses, and trend states.
- [ ] Run the focused tests and confirm expected failures.
- [ ] Implement the two pure helpers.
- [ ] Run focused tests and confirm they pass.

### Task 2: Detection and report integration

**Files:**
- Modify: `app.py`
- Modify: `report.html`
- Test: `tests/test_report_dimensions.py`

**Interfaces:**
- Consumes: helpers from Task 1.
- Produces: stored reports with a minimum score of 5 and rendered diagnostic cards.

- [ ] Add a failing source-level integration test for helper use and the template placeholder.
- [ ] Run it and confirm expected failure.
- [ ] Apply the score floor after successful samples, fetch the previous matching report, and render cards.
- [ ] Run focused tests and the complete test suite.
