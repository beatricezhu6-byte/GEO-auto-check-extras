# Production Config Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align deployment defaults and documentation with zero registration credits and reproducible dependency installation.

**Architecture:** Keep production secrets and the live payment switch outside the repository. Make the checked-in example safe, make operations guidance match the current product rule, and install the repository lock file during deployment.

**Tech Stack:** Bash, dotenv configuration, Markdown, Python unittest

**Spec:** `docs/superpowers/specs/2026-11-12-production-config-alignment-design.md`

## Global Constraints

- Registration credits must default to exactly `0`.
- The repository example must not enable live charging by default.
- Production dependencies must come from `requirements.lock`.
- No production data or secrets may be changed.

## Review Focus

- A copied `.env.example` must not grant a free detection.
- A fresh deployment must fail clearly if the lock file is missing.
- The deployment script must remain valid Bash.
- Existing payment and detection tests must remain green.
- Documentation must not promise a free flow when charging is disabled.

---

### Task 1: Align configuration, operations guidance, and deployment

**Files:**
- Modify: `.env.example`
- Modify: `docs/OPERATIONS.md`
- Modify: `deploy/deploy.sh`

**Interfaces:**
- Consumes: `requirements.lock` and the existing `.env` loading behavior.
- Produces: a safe example configuration and reproducible deployment command.

- [ ] Set `GEO_REGISTRATION_CREDITS=0` while keeping `PAYMENT_MODE=disabled` in the example.
- [ ] Replace the obsolete free-flow operations sentence with the permanent zero-credit rule.
- [ ] Require `requirements.lock` and install from it in `deploy/deploy.sh`.
- [ ] Run Bash syntax validation and the full Python test suite.
- [ ] Commit and push the verified change.
