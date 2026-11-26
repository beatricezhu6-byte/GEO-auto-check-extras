# Prepaid Security Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不启用收费、不改变现有业务数据的前提下，补齐 GEO 收费前的会话、登录、响应头和待支付订单安全保护。

**Architecture:** 应用层集中处理会话 Cookie、登录失败计数和检测订单过期；Nginx 负责公开域名的统一安全响应头。所有行为先由独立自动测试固定，再发布到生产并做只读验证。

**Tech Stack:** Python/FastAPI/SQLite, Nginx, unittest

**Spec:** `docs/superpowers/specs/2026-11-10-prepaid-security-hardening-design.md`

## Global Constraints

- `GEO_PAID_DETECTION_ENABLED` 在本次发布后仍为 `false`。
- 不减少或重置现有用户次数、订单、报告和账号关系。
- 不记录密码、支付数据、验证码或其他敏感内容。
- 不增加第三方依赖，不修改页面视觉和支付价格。

## Review Focus

- HTTP 本地测试环境不应被强制设置只能 HTTPS 使用的 Cookie。
- 正常登录成功后必须清理对应账号的失败计数。
- 不同账号和用户/管理员登录计数不得互相污染。
- 过期处理不得关闭已支付、已关闭或其他商品订单。
- 延迟支付回调仍必须保持幂等，不重复发放次数。

---

### Task 1: 用户会话 Cookie 与安全响应头

**Files:**
- Modify: `app.py`
- Create: `tests/test_security_hardening.py`
- Modify: production Nginx GEO public-host configuration during release

**Interfaces:**
- Produces: `public_cookie_secure() -> bool`
- Consumed by: `issue_session(response, user_id)`

- [ ] 写失败测试，验证 HTTPS 正式地址启用 `Secure`，本地测试地址保持可登录。
- [ ] 运行测试并确认因普通用户 Cookie 未设置 `Secure` 而失败。
- [ ] 实现 `public_cookie_secure()` 并由普通用户会话使用。
- [ ] 写发布检查，要求公开域名具备 `X-Frame-Options`、`X-Content-Type-Options`、`Referrer-Policy`、`Permissions-Policy` 和 HSTS。
- [ ] 运行专项和完整测试。
- [ ] 提交会话安全代码与测试。

### Task 2: 登录失败限流

**Files:**
- Modify: `database.py`
- Modify: `app.py`
- Modify: `tests/test_security_hardening.py`

**Interfaces:**
- Produces: `login_rate_limited(conn, scope, subject, ip, now) -> bool`
- Produces: `record_login_failure(conn, scope, subject, ip, now) -> None`
- Produces: `clear_login_failures(conn, scope, subject) -> None`
- Consumed by: `/api/login` and `/api/admin/login`

- [ ] 写失败测试，验证 10 分钟内第 8 次失败后限流、窗口外恢复、成功后清理、用户与管理员隔离。
- [ ] 运行测试并确认登录失败表和辅助函数尚不存在。
- [ ] 增加兼容升级的 `login_failures` 表与索引，不改动既有数据。
- [ ] 实现最小限流辅助函数并接入两个登录接口。
- [ ] 返回通用错误，不暴露账号是否存在。
- [ ] 运行专项和完整测试。
- [ ] 提交登录限流代码与测试。

### Task 3: 两小时待支付检测订单过期

**Files:**
- Modify: `paid_checkout.py`
- Modify: `tests/test_paid_detection_checkout.py`

**Interfaces:**
- Extends: `get_or_create_pending_detect_order(conn, user_id, source, now) -> sqlite3.Row`

- [ ] 写失败测试，验证两小时内复用、超过两小时关闭并新建、已支付与其他用户订单不受影响。
- [ ] 运行测试并确认旧订单会被无限复用。
- [ ] 在同一即时事务中关闭该用户超时的 pending detect 订单，再查询或创建订单。
- [ ] 运行专项和完整测试，复核重复回调幂等测试。
- [ ] 提交订单过期代码与测试。

### Task 4: 发布、生产验证与 GitHub 留痕

**Files:**
- Commit: design and plan documents
- Modify: production GEO public-host Nginx configuration only after backup

- [ ] 检查差异中不存在密钥、数据库、环境文件和无关改动。
- [ ] 运行 Python 编译、完整测试和代码格式检查。
- [ ] 获取 GitHub 远端状态，确认不会覆盖他人提交。
- [ ] 备份生产 GEO 代码、数据库和 Nginx 配置，校验数据库完整性。
- [ ] 在服务器临时目录再次运行完整测试。
- [ ] 发布已测试代码，增加公开域名安全响应头并检查 Nginx 配置后平滑重载。
- [ ] 验证用户端、管理员端、服务、支付通道和安全响应头正常，确认收费开关仍关闭。
- [ ] 推送当前分支到 GitHub，禁止强制推送。
