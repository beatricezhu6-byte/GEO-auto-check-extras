# Order Expiry and Portal Consistency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 统一用户端支付与检测入口，并让超过两小时且确认未支付的检测订单自动安全关闭。

**Architecture:** 在现有 FastAPI 后台调度循环中增加独立的订单过期扫描，复用支付结算函数并为支付宝补充主动查询能力。前端依据订单返回的到期时间显示倒计时和关闭状态；现有创建订单时的过期兜底继续保留。

**Tech Stack:** Python 3、FastAPI、SQLite、asyncio、原生 JavaScript、unittest、支付宝 OpenAPI、微信支付 API v3

**Spec:** `docs/superpowers/specs/2026-11-12-order-expiry-and-portal-consistency-design.md`

## Global Constraints

- 订单有效期固定为创建后 2 小时。
- 只处理 `product_code='detect'` 且 `status='pending'` 的订单。
- 支付成功必须结算；查询异常或未知状态必须保留待支付。
- 不记录支付密钥、完整支付响应或其他敏感数据。
- 所有用户端检测入口统一为 `/portal/check`。

## Review Focus

- 支付成功但回调延迟：主动查询必须先结算，不能关闭订单。
- 支付渠道尚未选择：到期后可直接安全关闭本地订单。
- 支付平台暂时不可用：保留待支付，下一轮重试。
- 多个应用进程或重复调度：状态更新必须幂等，不能重复发放次数。
- 用户停留在支付页跨过到期时间：页面必须停止支付并提示重新发起检测。

---

### Task 1: Portal Copy, Link and Plan Card Consistency

**Files:**
- Modify: `portal.html`
- Modify: `app.py`
- Test: `tests/test_paid_detection_copy.py`

**Interfaces:**
- Produces: 所有用户端检测链接使用 `/portal/check`；方案页使用“双支付”文案；方案说明不显示蓝色短横装饰。

- [ ] **Step 1: Write failing copy and link contract tests**
- [ ] **Step 2: Run the focused tests and verify the expected failures**
- [ ] **Step 3: Replace user-facing `/check` links and the Alipay-only copy, then remove the blue plan-card dash decoration**
- [ ] **Step 4: Run the focused tests and verify they pass**
- [ ] **Step 5: Commit the completed task**

### Task 2: Order Expiry Contract and Alipay Query

**Files:**
- Modify: `alipay_pay.py`
- Create: `order_expiry.py`
- Test: `tests/test_alipay_pay.py`
- Create: `tests/test_order_expiry.py`

**Interfaces:**
- Produces: `AlipayClient.query_order(order_no) -> dict`
- Produces: `reconcile_expired_detect_order(conn, row, now, payment_services) -> str`
- Produces: `expire_pending_detect_orders(db_path, now, payment_services, limit=20) -> dict`

- [ ] **Step 1: Write failing tests for signed Alipay query parsing and response verification**
- [ ] **Step 2: Run tests and verify they fail because query support is absent**
- [ ] **Step 3: Implement the minimal Alipay query method**
- [ ] **Step 4: Write failing expiry tests for unpaid, paid, unknown, provider-free and repeated execution cases**
- [ ] **Step 5: Run tests and verify the expected failures**
- [ ] **Step 6: Implement provider reconciliation and atomic state updates**
- [ ] **Step 7: Run both focused test modules and verify they pass**
- [ ] **Step 8: Commit the completed task**

### Task 3: Scheduler and Public Order Expiry Data

**Files:**
- Modify: `app.py`
- Modify: `operational_safety.py`
- Test: `tests/test_order_expiry.py`
- Test: `tests/test_operational_safety.py`

**Interfaces:**
- Consumes: `expire_pending_detect_orders(...)`
- Produces: 后台每 60 秒执行过期扫描；订单公开响应包含 `expires_at`，但不暴露敏感支付数据。

- [ ] **Step 1: Write failing scheduler and public response tests**
- [ ] **Step 2: Run tests and verify the expected failures**
- [ ] **Step 3: Add the order-expiry loop to application startup and shutdown**
- [ ] **Step 4: Add derived `expires_at` to the public order response**
- [ ] **Step 5: Run focused tests and verify they pass**
- [ ] **Step 6: Commit the completed task**

### Task 4: Checkout Countdown and Closed State

**Files:**
- Modify: `portal.html`
- Test: `tests/test_paid_detection_portal.py`

**Interfaces:**
- Consumes: `/api/order/{order_no}` fields `status` and `expires_at`
- Produces: two-hour expiry notice, live countdown, expired-order payment lock and restart link.

- [ ] **Step 1: Write failing front-end contract tests for the notice, countdown and closed state**
- [ ] **Step 2: Run tests and verify the expected failures**
- [ ] **Step 3: Implement countdown rendering and stop QR/payment actions when closed or expired**
- [ ] **Step 4: Run focused tests and verify they pass**
- [ ] **Step 5: Commit the completed task**

### Task 5: Full Verification, Deployment and Traceability

**Files:**
- Modify: `docs/CODEX_MEMORY.md`
- Modify as needed: deployment documentation only if the existing service lifecycle changes

**Interfaces:**
- Verifies: code, database safety, live UI, payment status handling and GitHub history.

- [ ] **Step 1: Run all unit and contract tests**
- [ ] **Step 2: Review the diff for secrets, database files and unrelated changes**
- [ ] **Step 3: Back up production code and database before deployment**
- [ ] **Step 4: Deploy only the verified files and restart the service**
- [ ] **Step 5: Verify health, logs, database integrity and the live user flow**
- [ ] **Step 6: Update project memory without credentials or private data**
- [ ] **Step 7: Commit and push all implementation and memory changes to the current branch**
