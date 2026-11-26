# Merchant Source Label Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Show a transparent source label for every merchant candidate with a valid public URL.

**Architecture:** Extend the existing client-side source-label resolver with a generic domain label after trusted platform checks. Keep text-only rendering and current URL validation.

**Tech Stack:** JavaScript, unittest source contract

**Spec:** `docs/superpowers/specs/2026-11-11-merchant-source-label-design.md`

## Global Constraints

- Never label an unknown domain as a trusted platform.
- Do not render invalid URLs or create clickable source links.
- Preserve candidate selection behavior.

## Review Focus

- Trusted platform labels remain unchanged.
- Unknown valid domains show `公开网页（域名）`.
- Invalid URLs still produce no label.
- Domain text is assigned through `textContent`.

### Task 1: Extend source labels

- [x] Add failing portal contract tests for generic domains and invalid URLs.
- [x] Implement generic domain fallback after trusted platform checks.
- [x] Run focused and full tests.
- [x] Back up, deploy, verify, commit and push.
