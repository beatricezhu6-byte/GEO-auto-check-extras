# GEO Paid Detection Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete today's production backups, ordinary-user account bridge foundation, disabled-by-default charging switch, conditional zero-credit registration, and removal of free-trial copy without enabling charging.

**Architecture:** GEO remains the owner of GEO sessions and business data. Zhilingquan exposes a narrowly scoped ordinary-user verification endpoint, while GEO links the returned stable user identity to its own user record; admin authentication never participates. A server-side rollout policy controls both new-user credits and public copy, and remains disabled until the scheduled launch.

**Tech Stack:** Python/FastAPI/SQLite/HTML/JavaScript (GEO); Java 17/Spring Boot/MySQL/BCrypt (Zhilingquan); pytest and Maven tests.

**Spec:** `docs/superpowers/specs/2026-11-09-paid-detection-rollout-design.md`

## Global Constraints

- Charging remains disabled today; activation is scheduled separately for 2026-11-12 00:00 Asia/Shanghai.
- Existing GEO credits, reports, orders, payments, and users are never reset or migrated downward.
- GEO and Zhilingquan administrators, roles, sessions, and dashboards remain completely separate.
- No plaintext password, token, key, environment file, database, or runtime file may enter Git.
- Every task must pass its focused tests and the relevant regression suite before the next task starts.

## Review Focus

- A new registration while charging is disabled receives the current free credit; the same registration while enabled receives zero.
- Existing users retain all stored credits regardless of rollout state.
- A Zhilingquan administrator can never authenticate through the ordinary-user bridge.
- A verified phone matching an existing GEO user links rather than creating a duplicate.
- Public page copy and backend registration policy report the same rollout state.

---

### Task 1: Verified production backups and baselines

**Files:**
- Create outside Git: timestamped GEO and Zhilingquan production code/database backups
- Record non-secret backup verification in the work log only

- [ ] Resolve the active production paths, services, database locations, and current revisions for both systems.
- [ ] Create timestamped code and database backups without stopping or modifying production data.
- [ ] Verify archives are readable, database checks succeed, and services remain healthy.
- [ ] Capture local `git status`, current branches, and existing unrelated changes before editing.

### Task 2: Rollout policy and registration credits

**Files:**
- Modify: `app.py`
- Modify: `database.py`
- Test: `tests/test_paid_detection_rollout.py`

**Interfaces:**
- Produces: server-side rollout-state helper and public configuration response used by registration and pages.

- [ ] Write failing tests for disabled state = current free credit, enabled state = zero credit, explicit registration insert, and unchanged existing credits.
- [ ] Run focused tests and confirm expected failures.
- [ ] Implement the minimal rollout helper, public state response, and explicit registration credit assignment.
- [ ] Run focused and full GEO tests; inspect database schema behavior against a temporary database.

### Task 3: Zhilingquan ordinary-user verification bridge

**Files:**
- Modify: Zhilingquan authentication service/controller/config files identified during implementation
- Test: matching Spring Boot authentication tests

**Interfaces:**
- Produces: protected server-to-server verification for ordinary users only, returning stable user ID, verified phone, and display name; never password hash or admin data.

- [ ] Write failing tests for valid ordinary user, invalid password, disabled user policy, administrator rejection, rate limiting/signature rejection, and response field allowlist.
- [ ] Run focused Maven tests and confirm expected failures.
- [ ] Implement the minimum protected endpoint by reusing existing password verification and ordinary-user table only.
- [ ] Run focused and full relevant Zhilingquan tests; confirm admin login code and routes are untouched.

### Task 4: GEO external identity linking

**Files:**
- Modify: `database.py`
- Modify: `app.py`
- Test: `tests/test_external_user_linking.py`

**Interfaces:**
- Consumes: Zhilingquan ordinary-user verification response.
- Produces: unique provider/external-user binding linked to one GEO user.

- [ ] Write failing tests for new linked GEO user, same-phone existing user, repeated login idempotency, conflicting external identity, GEO-only user remaining local, and admin isolation.
- [ ] Run focused tests and confirm expected failures.
- [ ] Add an additive identity-link table/migration and implement verification/linking without copying passwords or GEO business data.
- [ ] Run focused and full GEO tests; inspect migration against a copied temporary database.

### Task 5: Remove free-trial promises and align page state

**Files:**
- Modify: `index.html`
- Modify: `portal.html`
- Test: page/copy contract tests under `tests/`

- [ ] Write failing contract tests that reject “开始免费检测”, “注册领取首次检测体验”, “注册送1次检测体验”, and “体验次数已用完”.
- [ ] Run tests and confirm they fail on current copy.
- [ ] Replace free-trial promises with neutral “开始检测”, “检测权益”, and “单次检测 29.9 元” wording while charging remains disabled.
- [ ] Run contract tests, full GEO tests, and browser-level checks for desktop/mobile entry, registration, login, and detection pages.

### Task 6: Final safety gate

**Files:**
- Update only tests/docs required by the completed work

- [ ] Review diffs for secrets, databases, runtime files, unrelated edits, and accidental admin coupling.
- [ ] Run all GEO tests and relevant complete Zhilingquan tests.
- [ ] Verify charging is still disabled and current production behavior has not changed.
- [ ] Report completed items, test evidence, backup locations, remaining blockers, and stop without implementing the payment modal or enabling charging.
