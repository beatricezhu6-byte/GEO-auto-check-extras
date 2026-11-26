# -*- coding: utf-8 -*-
"""
GEO「AI 可见性样本检测」后端
═════════════════════════════════════════════════════════════
功能：给定一个品牌名/门店/网址，调用已配置的真实模型接口提问。
当前正式口径以火山方舟·豆包回答作为代表性 AI 认知样本，检测该品牌
在 AI 推荐中的「认知度」与「排名」，并汇总成一份诊断报告。

数据流：
  1. 对每引擎：先让模型判断 target 属于什么行业/品类
  2. 再让模型就该品类列出「优先推荐的前 N 个品牌」并排序
  3. 解析模型返回的列表，判断 target 是否被提及、排第几
  4. 按排名折算单引擎得分，再跨引擎聚合成总分与等级

所有数字均来自真实模型返回，不伪造。未配置 Key 时明确报错，不编数据。

运行：
  pip install -r requirements.txt
  export ARK_API_KEY=xxx        # 火山方舟（可选）
  export DEEPSEEK_API_KEY=xxx   # DeepSeek（可选）
  uvicorn app:app --host 0.0.0.0 --port 8000
═════════════════════════════════════════════════════════════
"""
import os, re, asyncio, csv, json, secrets, sqlite3, hashlib, hmac, urllib.request, urllib.error, urllib.parse, io, logging, time
from datetime import datetime, timedelta
from decimal import Decimal
from html import escape
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import qrcode
import qrcode.image.svg

from dotenv import load_dotenv
load_dotenv()  # 自动读取同目录 .env，方便部署（不设也不影响）
load_dotenv(".env.wechat", override=True)
load_dotenv(".env.alipay", override=True)

from geo_core import (
    TOP_N, PROMPT_CATEGORY, PROMPT_RANK, PROMPT_RANK_LOC, PROMPT_RANK_SCENARIO,
    PROMPT_RANK_NEARBY, build_category_resolution_prompt,
    build_merchant_identity,
    resolve_merchant_profile,
    calculate_visibility_score, apply_completed_detection_floor, build_report_dimensions,
    parse_entity_verification, parse_local_reputation,
    parse_rank, score_of, grade_of,
)
from database import (
    admin_database_snapshot,
    connect_database,
    database_status,
    initialize_database,
    record_database_size_sample,
)
from wechat_pay import WechatPayClient, WechatPayConfig, WechatPayError
from alipay_pay import AlipayClient, AlipayConfig, AlipayError
from sms_service import SmsConfig, SmsConfigError, SmsSendError, send_verification_sms
from account_bridge import link_external_identity, normalize_external_identity
from paid_checkout import build_payment_required, get_or_create_pending_detect_order
from order_expiry import expire_pending_detect_orders
from detection_jobs import (
    create_or_get_detection_job,
    get_detection_job,
    public_detection_job,
    recover_completed_detection_job,
    run_detection_job,
)
from doubao_search import (
    DoubaoSearchClient,
    build_merchant_search_queries,
    extract_merchant_candidates,
    format_search_context,
    merge_merchant_candidates,
)
from rollout import paid_detection_enabled, registration_credits
from security_hardening import clear_login_failures, login_rate_limited, public_cookie_secure, record_login_failure, security_headers
from operational_safety import APPOINTMENT_SERVICE_TYPES, admin_report_view_allowed, allow_action, csv_safe, password_registration_error, payment_audit_fields, public_order, report_access_allowed, sign_admin_report_view

app = FastAPI(title="GEO 认知体检后端")
payment_logger = logging.getLogger("geo.payment")


@app.middleware("http")
async def add_security_headers(req: Request, call_next):
    response = await call_next(req)
    for name, value in security_headers().items():
        response.headers.setdefault(name, value)
    return response
app.mount("/assets", StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")), name="assets")
REPORTS = {}
DETECTION_JOB_TASKS = {}
DETECTION_SCHEDULER_TASK = None
ORDER_EXPIRY_TASK = None
APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("GEO_DB_PATH", os.path.join(APP_DIR, "geo.db"))
DOUBAO_SEARCH_API_KEY = os.getenv("DOUBAO_SEARCH_API_KEY", "").strip()
DOUBAO_SEARCH_MONTHLY_LIMIT = min(480, max(0, int(os.getenv("DOUBAO_SEARCH_MONTHLY_LIMIT", "480"))))
DOUBAO_SEARCH_CLIENT = DoubaoSearchClient(
    api_key=DOUBAO_SEARCH_API_KEY,
    db_path=DB_PATH,
    monthly_limit=DOUBAO_SEARCH_MONTHLY_LIMIT,
)
SESSION_DAYS = 7
ADMIN_SESSION_HOURS = 12
SAMPLE_REPORT_TOKEN = "6SfPYe-KP8nIagFnGKLVkA"
PAYMENT_MODE = os.getenv("PAYMENT_MODE", "disabled").strip().lower()
ADMIN_USERNAME = os.getenv("GEO_ADMIN_USERNAME", "").strip()
ADMIN_PASSWORD_HASH = os.getenv("GEO_ADMIN_PASSWORD_HASH", "").strip()
ADMIN_REPORT_SIGNING_SECRET = os.getenv("GEO_ADMIN_REPORT_SIGNING_SECRET", "").strip() or ADMIN_PASSWORD_HASH
ADMIN_HOST = os.getenv("GEO_ADMIN_HOST", "").strip().lower().split(":", 1)[0]
SMS_CODE_MINUTES = 5
SMS_RESEND_SECONDS = 60
SMS_MAX_ATTEMPTS = 5
SMS_CODE_SECRET = os.getenv("SMS_CODE_SECRET", "").strip()
_SMS_CONFIG_AT_STARTUP = SmsConfig.from_env()
_SMS_READY_AT_STARTUP = (
    _SMS_CONFIG_AT_STARTUP.mode in {"aliyun", "test"}
    and not _SMS_CONFIG_AT_STARTUP.missing()
    and bool(SMS_CODE_SECRET or _SMS_CONFIG_AT_STARTUP.mode == "test")
)
SMS_VERIFICATION_REQUIRED = os.getenv(
    "SMS_VERIFICATION_REQUIRED",
    "true" if _SMS_READY_AT_STARTUP else "false",
).strip().lower() in {"1", "true", "yes", "on"}
EXTERNAL_GEO_BRIDGE_URL = os.getenv("EXTERNAL_GEO_BRIDGE_URL", "").strip()
EXTERNAL_GEO_BRIDGE_SECRET = os.getenv("EXTERNAL_GEO_BRIDGE_SECRET", "").strip()


def verify_external_credentials(account: str, password: str):
    """Return an allowlisted ordinary-user identity or None."""
    if not EXTERNAL_GEO_BRIDGE_URL:
        return None
    payload = json.dumps({"account": account, "password": password}).encode("utf-8")
    bridge_request = urllib.request.Request(
        EXTERNAL_GEO_BRIDGE_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            **({"X-GEO-Bridge-Secret": EXTERNAL_GEO_BRIDGE_SECRET} if EXTERNAL_GEO_BRIDGE_SECRET else {}),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(bridge_request, timeout=5) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError):
        return None
    return normalize_external_identity(result, account)


@app.middleware("http")
async def isolate_admin_surface(req: Request, call_next):
    """Keep owner routes off the public customer hostname."""
    host = (req.headers.get("host") or "").strip().lower().split(":", 1)[0]
    path = req.url.path
    is_admin_path = path == "/admin" or path.startswith("/admin/") or path.startswith("/api/admin/")
    local_hosts = {"127.0.0.1", "localhost", "testserver"}

    if ADMIN_HOST:
        if is_admin_path and host != ADMIN_HOST and host not in local_hosts:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if host == ADMIN_HOST:
            if path == "/":
                return RedirectResponse(url="/admin", status_code=302)
            if not is_admin_path:
                return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await call_next(req)

PRODUCTS = {
    "detect": {"name": "单次 AI 可见性检测", "amount": 29.9, "credits": 1, "membership": None},
    "geo_quarter": {"name": "GEO 可见性服务 · 季度", "amount": 1299.0, "credits": 0, "membership": None},
    "geo_half_year": {"name": "GEO 可见性服务 · 半年", "amount": 1999.0, "credits": 0, "membership": None},
    "geo_year": {"name": "GEO 可见性服务 · 全年", "amount": 2999.0, "credits": 0, "membership": None},
    "matrix_basic": {"name": "矩阵系统 · 基础版", "amount": 850.0, "credits": 0, "membership": None},
    "matrix_operation": {"name": "矩阵系统 · 运营版", "amount": 2690.0, "credits": 0, "membership": None},
    "matrix_multi_20": {"name": "矩阵系统 · 多账号版", "amount": 3370.0, "credits": 0, "membership": None},
}
DIRECT_PURCHASE_PRODUCTS = {"detect"}
SERVICE_PRODUCTS = set(PRODUCTS) - DIRECT_PURCHASE_PRODUCTS


def db_conn():
    return connect_database(DB_PATH)


def init_db():
    return initialize_database(DB_PATH)

    # Legacy inline schema retained below temporarily for source compatibility.
    # It is unreachable; all initialization and migrations are managed by
    # database.initialize_database.
    with db_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            brand_name TEXT NOT NULL,
            industry TEXT DEFAULT '', city TEXT DEFAULT '', district TEXT DEFAULT '',
            credits INTEGER NOT NULL DEFAULT 0,
            membership TEXT NOT NULL DEFAULT '体验版',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admin_sessions (
            token_hash TEXT PRIMARY KEY,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admin_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admin_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operator TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            brand_name TEXT NOT NULL, industry TEXT DEFAULT '', city TEXT DEFAULT '', district TEXT DEFAULT '',
            score REAL NOT NULL, grade TEXT NOT NULL, payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_no TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            product_code TEXT NOT NULL, product_name TEXT NOT NULL,
            amount REAL NOT NULL, credits INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending', source TEXT DEFAULT '',
            created_at TEXT NOT NULL, paid_at TEXT
        );
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            brand_name TEXT DEFAULT '', industry TEXT DEFAULT '', name TEXT DEFAULT '', phone TEXT NOT NULL,
            visibility_score REAL DEFAULT 0, ref_code TEXT DEFAULT '', status TEXT NOT NULL DEFAULT '待联系',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            visitor_id TEXT DEFAULT '', variant TEXT DEFAULT '', event TEXT DEFAULT '', ref TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sms_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            purpose TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            verified_at TEXT DEFAULT '',
            attempts INTEGER NOT NULL DEFAULT 0,
            request_ip TEXT DEFAULT '',
            provider_id TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_sms_codes_phone_purpose
            ON sms_codes(phone, purpose, sent_at DESC);
        CREATE INDEX IF NOT EXISTS idx_sms_codes_ip_sent
            ON sms_codes(request_ip, sent_at DESC);
        """)
        # SQLite does not support ADD COLUMN IF NOT EXISTS on older versions.
        # Keep upgrades safe for databases created by earlier project versions.
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()}
        for name, definition in (
            ("payment_provider", "TEXT DEFAULT ''"),
            ("transaction_id", "TEXT DEFAULT ''"),
            ("payment_code_url", "TEXT DEFAULT ''"),
            ("payment_payload", "TEXT DEFAULT ''"),
        ):
            if name not in existing:
                conn.execute(f"ALTER TABLE orders ADD COLUMN {name} {definition}")

        appointment_columns = {row["name"] for row in conn.execute("PRAGMA table_info(appointments)").fetchall()}
        for name, definition in (
            ("service_type", "TEXT DEFAULT '报告解读'"),
            ("preferred_time", "TEXT DEFAULT ''"),
            ("note", "TEXT DEFAULT ''"),
            ("admin_note", "TEXT DEFAULT ''"),
            ("report_token", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
        ):
            if name not in appointment_columns:
                conn.execute(f"ALTER TABLE appointments ADD COLUMN {name} {definition}")


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str, salt_hex: str = "") -> str:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        candidate = hash_password(password, salt_hex).split("$", 1)[1]
        return hmac.compare_digest(candidate, digest_hex)
    except Exception:
        return False


def sms_code_hash(phone: str, purpose: str, code: str) -> str:
    secret = SMS_CODE_SECRET
    if not secret and SmsConfig.from_env().mode == "test":
        secret = "local-test-only"
    if not secret:
        raise SmsConfigError("短信验证码安全密钥尚未配置")
    payload = f"{phone}:{purpose}:{code}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def request_ip(req: Request) -> str:
    forwarded = (req.headers.get("x-forwarded-for") or "").split(",", 1)[0].strip()
    return forwarded or (req.client.host if req.client else "unknown")


def consume_sms_code(phone: str, purpose: str, code: str):
    if not re.fullmatch(r"\d{6}", code):
        return False, "请输入 6 位短信验证码"
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM sms_codes WHERE phone=? AND purpose=? AND verified_at='' "
            "ORDER BY id DESC LIMIT 1",
            (phone, purpose),
        ).fetchone()
        if not row or row["expires_at"] <= now_text():
            return False, "验证码已过期，请重新获取"
        if int(row["attempts"]) >= SMS_MAX_ATTEMPTS:
            return False, "验证码错误次数过多，请重新获取"
        expected = sms_code_hash(phone, purpose, code)
        if not hmac.compare_digest(expected, row["code_hash"]):
            conn.execute("UPDATE sms_codes SET attempts=attempts+1 WHERE id=?", (row["id"],))
            return False, "验证码不正确"
        conn.execute("UPDATE sms_codes SET verified_at=? WHERE id=?", (now_text(), row["id"]))
    return True, ""


def session_user(req: Request):
    token = req.cookies.get("geo_session", "")
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db_conn() as conn:
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>datetime('now','localtime') "
            "AND s.created_at>datetime('now','localtime',?)",
            (token_hash, f"-{SESSION_DAYS} days"),
        ).fetchone()
        return dict(row) if row else None


def issue_session(response, user_id: int):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash,user_id,expires_at,created_at) "
            "VALUES(?,?,datetime('now','localtime',?),datetime('now','localtime'))",
            (token_hash, user_id, f"+{SESSION_DAYS} days"),
        )
    response.set_cookie(
        "geo_session", token, max_age=SESSION_DAYS * 86400, httponly=True,
        samesite="lax", secure=public_cookie_secure(os.getenv("GEO_PUBLIC_URL", "")),
    )


def admin_session_valid(req: Request) -> bool:
    token = req.cookies.get("geo_admin_session", "")
    if not token:
        return False
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db_conn() as conn:
        conn.execute("DELETE FROM admin_sessions WHERE expires_at<=datetime('now','localtime')")
        row = conn.execute(
            "SELECT token_hash FROM admin_sessions "
            "WHERE token_hash=? AND expires_at>datetime('now','localtime')",
            (token_hash,),
        ).fetchone()
    return bool(row)


def issue_admin_session(response):
    token = secrets.token_urlsafe(40)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO admin_sessions(token_hash,expires_at,created_at) "
            "VALUES(?,datetime('now','localtime','+12 hours'),datetime('now','localtime'))",
            (token_hash,),
        )
    response.set_cookie(
        "geo_admin_session",
        token,
        max_age=ADMIN_SESSION_HOURS * 3600,
        httponly=True,
        samesite="strict",
        secure=os.getenv("GEO_PUBLIC_URL", "").startswith("https://"),
    )


def public_user(row):
    return {k: row[k] for k in ("id", "phone", "brand_name", "industry", "city", "district", "credits", "membership", "created_at")}


initialize_database(DB_PATH)


@app.get("/api/health")
async def api_health():
    status = database_status(DB_PATH)
    growth = record_database_size_sample(DB_PATH)
    return JSONResponse(
        {
            "ok": bool(status["ok"]),
            "service": "geo-auto-check",
            "database": {
                "ok": bool(status["ok"]),
                "growth_bytes": int(growth["growth_bytes"]),
                "schema_version": status["schema_version"],
                "integrity": status["integrity"],
                "foreign_key_violations": status["foreign_key_violations"],
            },
        },
        status_code=200 if status["ok"] else 503,
    )


def wechat_payment_status():
    """Public, non-sensitive readiness data for the checkout page."""
    config = WechatPayConfig.from_env()
    missing = sorted(set(config.missing_for_native() + config.missing_for_notify()))
    return {
        "provider": "wechat",
        "mode": PAYMENT_MODE,
        "native_ready": PAYMENT_MODE in {"wechat", "both"} and not config.missing_for_native(),
        "notify_ready": PAYMENT_MODE in {"wechat", "both"} and not config.missing_for_notify(),
        "missing": missing,
    }


def payment_status():
    """Public payment readiness without exposing any credential values."""
    wechat = wechat_payment_status()
    alipay = AlipayConfig.from_env()
    alipay_missing = sorted(set(alipay.missing()))
    alipay_ready = PAYMENT_MODE in {"alipay", "both"} and not alipay_missing
    return {
        "mode": PAYMENT_MODE,
        "wechat_ready": wechat["native_ready"],
        "wechat_notify_ready": wechat["notify_ready"],
        "alipay_ready": alipay_ready,
        "alipay_notify_ready": alipay_ready,
        "native_ready": wechat["native_ready"],
        "missing": {"wechat": wechat["missing"], "alipay": alipay_missing},
    }


def grant_order_credits(conn, row, transaction_id: str = "", payload: dict = None):
    """Mark one order paid and issue credits exactly once (inside a transaction)."""
    if row["status"] == "paid":
        return False
    product = PRODUCTS.get(row["product_code"], {})
    membership = product.get("membership")
    conn.execute(
        "UPDATE orders SET status='paid',paid_at=?,transaction_id=?,payment_payload=? WHERE id=?",
        (now_text(), transaction_id[:128], json.dumps(payload or {}, ensure_ascii=False), row["id"]),
    )
    if membership:
        conn.execute(
            "UPDATE users SET credits=credits+?,membership=? WHERE id=?",
            (row["credits"], membership, row["user_id"]),
        )
    else:
        conn.execute("UPDATE users SET credits=credits+? WHERE id=?", (row["credits"], row["user_id"]))
    return True


def settle_wechat_order(conn, row, transaction: dict):
    """Validate an authoritative WeChat transaction before issuing credits."""
    config = WechatPayConfig.from_env()
    expected_fen = int(round(float(row["amount"]) * 100))
    if transaction.get("trade_state") != "SUCCESS":
        raise ValueError("交易尚未成功")
    if transaction.get("out_trade_no") != row["order_no"]:
        raise ValueError("商户订单号不一致")
    if transaction.get("mchid") != config.mch_id:
        raise ValueError("商户号不一致")
    if transaction.get("amount", {}).get("total") != expected_fen:
        raise ValueError("支付金额不一致")
    if config.app_id and transaction.get("appid") != config.app_id:
        raise ValueError("应用标识不一致")
    return grant_order_credits(
        conn, row, transaction_id=str(transaction.get("transaction_id") or ""), payload=transaction
    )


def settle_alipay_order(conn, row, notification: dict):
    """Validate a verified Alipay notification before issuing credits."""
    config = AlipayConfig.from_env()
    if notification.get("trade_status") not in {"TRADE_SUCCESS", "TRADE_FINISHED"}:
        raise ValueError("支付宝交易尚未成功")
    if notification.get("out_trade_no") != row["order_no"]:
        raise ValueError("支付宝商户订单号不一致")
    if notification.get("app_id") != config.app_id:
        raise ValueError("支付宝应用标识不一致")
    expected = Decimal(str(row["amount"])).quantize(Decimal("0.01"))
    try:
        actual = Decimal(str(notification.get("total_amount", "")))
    except (TypeError, ValueError, ArithmeticError):
        raise ValueError("支付宝支付金额无效")
    if actual != actual.quantize(Decimal("0.01")) or actual != expected:
        raise ValueError("支付宝支付金额不一致")
    if config.seller_id and notification.get("seller_id") != config.seller_id:
        raise ValueError("支付宝收款账号不一致")
    return grant_order_credits(
        conn,
        row,
        transaction_id=str(notification.get("trade_no") or ""),
        payload={"provider": "alipay", **notification},
    )


def settle_alipay_query_order(conn, row, transaction: dict):
    """Settle an already verified Alipay trade-query response."""
    if transaction.get("trade_status") not in {"TRADE_SUCCESS", "TRADE_FINISHED"}:
        raise ValueError("支付宝交易尚未成功")
    if transaction.get("out_trade_no") != row["order_no"]:
        raise ValueError("支付宝商户订单号不一致")
    expected = Decimal(str(row["amount"])).quantize(Decimal("0.01"))
    try:
        actual = Decimal(str(transaction.get("total_amount", ""))).quantize(Decimal("0.01"))
    except (TypeError, ValueError, ArithmeticError):
        raise ValueError("支付宝支付金额无效")
    if actual != expected:
        raise ValueError("支付宝支付金额不一致")
    return grant_order_credits(
        conn,
        row,
        transaction_id=str(transaction.get("trade_no") or ""),
        payload={"provider": "alipay_query", **transaction},
    )


class _OrderExpiryPaymentServices:
    def query_wechat(self, order_no: str) -> dict:
        return WechatPayClient(WechatPayConfig.from_env()).query_order(order_no)

    def close_wechat(self, order_no: str) -> None:
        WechatPayClient(WechatPayConfig.from_env()).close_order(order_no)

    def settle_wechat(self, conn, row, transaction: dict):
        return settle_wechat_order(conn, row, transaction)

    def query_alipay(self, order_no: str) -> dict:
        return AlipayClient(AlipayConfig.from_env()).query_order(order_no)

    def close_alipay(self, order_no: str) -> None:
        AlipayClient(AlipayConfig.from_env()).close_order(order_no)

    def settle_alipay(self, conn, row, transaction: dict):
        return settle_alipay_query_order(conn, row, transaction)

# ── 配置（环境变量）─────────────────────────────────────────
ARK_API_KEY      = os.getenv("ARK_API_KEY", "")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
ARK_MODEL        = os.getenv("ARK_MODEL", "doubao-seed-1-6-250615")   # 火山方舟文本模型
ARK_BASE_URL     = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
DEEPSEEK_BASE    = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
TIMEOUT          = float(os.getenv("GEO_TIMEOUT", "60"))
ENTITY_WEB_SEARCH_ENABLED = os.getenv("ENTITY_WEB_SEARCH_ENABLED", "").lower() in {"1", "true", "yes", "on"}

# 引擎注册：name -> 是否可用（有 key 才启用）
ENGINES = {
    "豆包(火山方舟)": bool(ARK_API_KEY),
    "DeepSeek":      bool(DEEPSEEK_API_KEY),
}


# ── 模型调用 ────────────────────────────────────────────────
async def _chat(base_url: str, api_key: str, model: str, prompt: str,
                max_tokens: int = 1100, request_timeout: float = None,
                extra_payload: dict = None, include_annotations: bool = False):
    """通用 chat completions 调用（适配 OpenAI 兼容接口，纯 urllib 实现）。"""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    if extra_payload:
        payload.update(extra_payload)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=data,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )

    def _do():
        with urllib.request.urlopen(req, timeout=request_timeout or TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))

    resp = await asyncio.to_thread(_do)
    message = resp["choices"][0]["message"]
    if include_annotations:
        return {"content": message.get("content") or "", "annotations": message.get("annotations") or []}
    return message["content"]


async def call_doubao(prompt: str) -> str:
    return await _chat(ARK_BASE_URL, ARK_API_KEY, ARK_MODEL, prompt)


async def call_deepseek(prompt: str) -> str:
    return await _chat(DEEPSEEK_BASE, DEEPSEEK_API_KEY, "deepseek-chat", prompt)


async def verify_merchant_entity(target: str, industry: str, city: str, district: str,
                                 identity_context: str = "") -> dict:
    """Verify public existence independently from AI recommendation samples."""
    if not ARK_API_KEY or not ENTITY_WEB_SEARCH_ENABLED:
        result = parse_entity_verification("")
        result["error"] = "web_search_not_enabled"
        return result
    location = f"{city}{district}".strip()
    prompt = (
        f"请联网核验商家“{target}”。经营区域：{location or '未提供'}；行业：{industry or '未提供'}。"
        f"门店身份信息：{identity_context or '未补充'}。"
        "找到名称、区县和具体街道能够相互印证的公开信息时，第一行输出“已核验”；"
        "找到名称完全一致且城市或区县相符的登记主体，但具体街道尚不能确认时，第一行输出“部分核验”；"
        "完全没有可靠主体线索时才输出“未核验”。第二行用一句话说明依据，不要推测。"
    )
    try:
        raw = await _chat(
            ARK_BASE_URL, ARK_API_KEY, ARK_MODEL, prompt, 220, min(TIMEOUT, 18),
            {"web_search_options": {}},
        )
        result = parse_entity_verification(raw)
        result["raw_response"] = raw
        return result
    except Exception as exc:
        result = parse_entity_verification("")
        result["error"] = str(exc)[:300]
        return result


async def verify_local_reputation(target: str, industry: str, city: str, district: str,
                                  identity_context: str = "") -> dict:
    """Collect independently verifiable ratings without changing the GEO score."""
    if not ARK_API_KEY or not ENTITY_WEB_SEARCH_ENABLED:
        result = parse_local_reputation("")
        result["error"] = "web_search_not_enabled"
        return result
    location = f"{city}{district}".strip()
    prompt = (
        f"请联网核验商家“{target}”在本地生活或地图平台上的真实口碑数据。"
        f"经营区域：{location or '未提供'}；行业：{industry or '未提供'}。"
        f"门店身份信息：{identity_context or '未补充'}。"
        "可使用商户简称、招牌名和工商全称交叉搜索，但必须确认名称、地区和品类属于同一家门店。"
        "只有找到可复核页面且页面明确显示数字评分时，严格按五行输出：\n"
        "已核验\n平台：平台名称\n评分：数字\n评价量：数字或无\n证据：一句话说明同店依据。\n"
        "找不到可靠评分时严格输出：\n未核验\n平台：无\n评分：无\n评价量：无\n证据：未找到可复核页面。"
        "不得根据工商登记、品牌知名度或评论文字猜测评分。"
    )
    try:
        raw = await _chat(
            ARK_BASE_URL, ARK_API_KEY, ARK_MODEL, prompt, 260, min(TIMEOUT, 18),
            {"web_search_options": {}},
        )
        result = parse_local_reputation(raw)
        result["raw_response"] = raw
        return result
    except Exception as exc:
        result = parse_local_reputation("")
        result["error"] = str(exc)[:300]
        return result


ENGINE_CALLERS = {
    "豆包(火山方舟)": call_doubao,
    "DeepSeek":      call_deepseek,
}


async def resolve_industry(engine: str, target: str, submitted: str, city: str = "", district: str = "") -> dict:
    """纠正明显的品牌/行业错配；无法可靠判断时保留商家填写值。"""
    if not submitted:
        return {"category": "", "submitted": "", "corrected": False, "reason": ""}
    prompt = build_category_resolution_prompt(target, submitted, city, district)
    try:
        if engine.startswith("豆包"):
            raw = await _chat(ARK_BASE_URL, ARK_API_KEY, ARK_MODEL, prompt, 80, min(TIMEOUT, 30))
        else:
            raw = await _chat(DEEPSEEK_BASE, DEEPSEEK_API_KEY, "deepseek-chat", prompt, 80, min(TIMEOUT, 30))
        first = (raw or "").strip().splitlines()[0].strip(" `\"'“”‘’。；;，,")
        first = re.sub(r"^(行业|品类|分类)\s*[:：]\s*", "", first).strip()
        invalid = ("不知道", "无法判断", "不确定", "信息不足", "无法确认")
        if not first or len(first) > 16 or any(word in first for word in invalid):
            first = submitted
        compact_first = re.sub(r"[\s·/（）()_-]", "", first)
        compact_submitted = re.sub(r"[\s·/（）()_-]", "", submitted)
        corrected = compact_first != compact_submitted
        return {
            "category": first,
            "submitted": submitted,
            "corrected": corrected,
            "reason": f"系统已结合商家名称、上级行业和经营位置，将检测品类细化为“{first}”。" if corrected else "",
        }
    except Exception:
        return {"category": submitted, "submitted": submitted, "corrected": False, "reason": ""}


# ── 账号与会话 ──────────────────────────────────────────────
@app.get("/api/sms/status")
async def api_sms_status():
    config = SmsConfig.from_env()
    return {
        "enabled": config.mode in {"aliyun", "test"} and not config.missing() and bool(SMS_CODE_SECRET or config.mode == "test"),
        "required_for_register": SMS_VERIFICATION_REQUIRED,
        "resend_seconds": SMS_RESEND_SECONDS,
    }


@app.post("/api/sms/send")
async def api_sms_send(req: Request):
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"error": "请求格式不正确"}, status_code=400)
    phone = re.sub(r"\s+", "", str(body.get("phone") or ""))
    purpose = str(body.get("purpose") or "").strip().lower()
    if not re.fullmatch(r"1\d{10}", phone):
        return JSONResponse({"error": "请输入正确的 11 位手机号"}, status_code=400)
    if purpose not in {"register", "login"}:
        return JSONResponse({"error": "验证码用途不正确"}, status_code=400)

    config = SmsConfig.from_env()
    if config.mode not in {"aliyun", "test"} or config.missing() or (not SMS_CODE_SECRET and config.mode != "test"):
        return JSONResponse({"error": "短信服务正在开通，请稍后再试"}, status_code=503)

    ip = request_ip(req)
    with db_conn() as conn:
        user_exists = bool(conn.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone())
        if purpose == "register" and user_exists:
            return JSONResponse({"error": "该手机号已经注册，请直接登录"}, status_code=409)
        # Login responses are intentionally generic to avoid disclosing registered numbers.
        if purpose == "login" and not user_exists:
            return {"ok": True, "message": "如果该手机号已注册，验证码将很快送达", "resend_seconds": SMS_RESEND_SECONDS}
        recent = conn.execute(
            "SELECT 1 FROM sms_codes WHERE phone=? AND purpose=? "
            "AND sent_at>datetime('now','localtime','-60 seconds') LIMIT 1",
            (phone, purpose),
        ).fetchone()
        if recent:
            return JSONResponse({"error": "验证码发送过于频繁，请 60 秒后再试"}, status_code=429)
        phone_count = conn.execute(
            "SELECT COUNT(*) AS n FROM sms_codes WHERE phone=? "
            "AND sent_at>datetime('now','localtime','-1 day')",
            (phone,),
        ).fetchone()["n"]
        ip_count = conn.execute(
            "SELECT COUNT(*) AS n FROM sms_codes WHERE request_ip=? "
            "AND sent_at>datetime('now','localtime','-1 hour')",
            (ip,),
        ).fetchone()["n"]
        if int(phone_count) >= 10 or int(ip_count) >= 20:
            return JSONResponse({"error": "今天发送次数已达上限，请稍后再试"}, status_code=429)

    code = os.getenv("SMS_TEST_CODE", "123456") if config.mode == "test" else f"{secrets.randbelow(1_000_000):06d}"
    try:
        provider_id = await send_verification_sms(phone, code, SMS_CODE_MINUTES)
        code_hash = sms_code_hash(phone, purpose, code)
    except (SmsConfigError, SmsSendError):
        return JSONResponse({"error": "验证码暂时发送失败，请稍后再试"}, status_code=503)
    except Exception:
        return JSONResponse({"error": "验证码暂时发送失败，请稍后再试"}, status_code=503)

    with db_conn() as conn:
        expires_at = conn.execute(
            "SELECT datetime('now','localtime',?) AS value",
            (f"+{SMS_CODE_MINUTES} minutes",),
        ).fetchone()["value"]
        conn.execute(
            "INSERT INTO sms_codes(phone,purpose,code_hash,expires_at,sent_at,request_ip,provider_id) "
            "VALUES(?,?,?,?,?,?,?)",
            (phone, purpose, code_hash, expires_at, now_text(), ip, provider_id),
        )
        conn.execute("DELETE FROM sms_codes WHERE sent_at<datetime('now','localtime','-30 days')")
    result = {"ok": True, "message": "验证码已发送，5 分钟内有效", "resend_seconds": SMS_RESEND_SECONDS}
    host = (req.headers.get("host") or "").split(":", 1)[0].lower()
    if config.mode == "test" and host in {"127.0.0.1", "localhost", "testserver"}:
        result["test_code"] = code
    return result


@app.post("/api/register")
async def api_register(req: Request):
    body = await req.json()
    phone = re.sub(r"\s+", "", str(body.get("phone") or ""))
    password = str(body.get("password") or "")
    sms_code = str(body.get("sms_code") or "").strip()
    brand_name = str(body.get("brand_name") or "").strip()
    if not re.fullmatch(r"1\d{10}", phone):
        return JSONResponse({"error": "请输入正确的 11 位手机号"}, status_code=400)
    password_error = password_registration_error(password)
    if password_error:
        return JSONResponse({"error": password_error}, status_code=400)
    if not brand_name:
        return JSONResponse({"error": "请填写店铺或品牌名称"}, status_code=400)
    if SMS_VERIFICATION_REQUIRED:
        with db_conn() as conn:
            if conn.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
                return JSONResponse({"error": "该手机号已经注册，请直接登录"}, status_code=409)
        ok, message = consume_sms_code(phone, "register", sms_code)
        if not ok:
            return JSONResponse({"error": message}, status_code=400)
    try:
        with db_conn() as conn:
            cur = conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,industry,city,district,credits,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (phone, hash_password(password), brand_name, str(body.get("industry") or "").strip(),
                 str(body.get("city") or "").strip(), str(body.get("district") or "").strip(),
                 registration_credits(), now_text()),
            )
            user_id = cur.lastrowid
            user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    except sqlite3.IntegrityError:
        return JSONResponse({"error": "该手机号已经注册，请直接登录"}, status_code=409)
    response = JSONResponse({"ok": True, "user": public_user(user), "redirect": "/portal/dashboard"})
    issue_session(response, user_id)
    return response


@app.post("/api/login")
async def api_login(req: Request):
    body = await req.json()
    phone = re.sub(r"\s+", "", str(body.get("phone") or ""))
    password = str(body.get("password") or "")
    if len(password) > 256:
        return JSONResponse({"error": "手机号或密码不正确"}, status_code=401)
    ip = request_ip(req)
    with db_conn() as conn:
        if login_rate_limited(conn, "user", phone, ip, now_text()):
            return JSONResponse({"error": "登录尝试过于频繁，请稍后再试"}, status_code=429)
    with db_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
    if not user or not verify_password(password, user["password_hash"]):
        external = await asyncio.to_thread(verify_external_credentials, phone, password)
        if not external:
            with db_conn() as conn:
                record_login_failure(conn, "user", phone, ip, now_text())
            return JSONResponse({"error": "手机号或密码不正确"}, status_code=401)
        try:
            with db_conn() as conn:
                existing_phone = conn.execute(
                    "SELECT id FROM users WHERE phone=?", (external["phone"],)
                ).fetchone()
                verified_phone = not existing_phone or bool(conn.execute(
                    "SELECT 1 FROM sms_codes WHERE phone=? AND verified_at IS NOT NULL "
                    "AND verified_at<>'' LIMIT 1",
                    (external["phone"],),
                ).fetchone())
                user_id = link_external_identity(
                    conn, "geo-check", external["external_user_id"], external["phone"],
                    external["display_name"], registration_credits(), now_text(),
                    allow_existing_phone_link=verified_phone,
                )
                user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        except (sqlite3.IntegrityError, ValueError):
            return JSONResponse({"error": "账号绑定冲突，请联系客服处理"}, status_code=409)
    with db_conn() as conn:
        clear_login_failures(conn, "user", phone)
    response = JSONResponse({"ok": True, "user": public_user(user), "redirect": "/portal/dashboard"})
    issue_session(response, int(user["id"]))
    return response


@app.get("/api/public/config")
async def api_public_config():
    return {
        "paid_detection_enabled": paid_detection_enabled(),
        "registration_credits": registration_credits(),
        "detect_price": PRODUCTS["detect"]["amount"],
        "geo-check_login_enabled": bool(EXTERNAL_GEO_BRIDGE_URL),
    }


@app.post("/api/login/sms")
async def api_login_sms(req: Request):
    body = await req.json()
    phone = re.sub(r"\s+", "", str(body.get("phone") or ""))
    sms_code = str(body.get("sms_code") or "").strip()
    if not re.fullmatch(r"1\d{10}", phone):
        return JSONResponse({"error": "请输入正确的 11 位手机号"}, status_code=400)
    with db_conn() as conn:
        user = conn.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
    if not user:
        return JSONResponse({"error": "手机号或验证码不正确"}, status_code=401)
    ok, message = consume_sms_code(phone, "login", sms_code)
    if not ok:
        return JSONResponse({"error": message}, status_code=401)
    response = JSONResponse({"ok": True, "user": public_user(user), "redirect": "/portal/dashboard"})
    issue_session(response, int(user["id"]))
    return response


@app.post("/api/logout")
async def api_logout(req: Request):
    token = req.cookies.get("geo_session", "")
    if token:
        with db_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
    response = JSONResponse({"ok": True})
    response.delete_cookie("geo_session")
    return response


@app.get("/api/me")
async def api_me(req: Request):
    user = session_user(req)
    if not user:
        return JSONResponse({"error": "请先登录", "need_login": True}, status_code=401)
    return public_user(user)


def admin_required(req: Request):
    if not admin_session_valid(req):
        return JSONResponse({"error": "请先登录管理后台", "need_login": True}, status_code=401)
    return None


@app.post("/api/admin/login")
async def api_admin_login(req: Request):
    body = await req.json()
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    ip = request_ip(req)
    with db_conn() as conn:
        if login_rate_limited(conn, "admin", username, ip, now_text()):
            return JSONResponse({"error": "登录尝试过于频繁，请稍后再试"}, status_code=429)
    configured = bool(ADMIN_USERNAME and ADMIN_PASSWORD_HASH)
    valid_user = configured and hmac.compare_digest(username, ADMIN_USERNAME)
    valid_password = configured and verify_password(password, ADMIN_PASSWORD_HASH)
    if not (valid_user and valid_password):
        with db_conn() as conn:
            record_login_failure(conn, "admin", username, ip, now_text())
        await asyncio.sleep(0.35)
        return JSONResponse({"error": "管理员账号或密码不正确"}, status_code=401)
    with db_conn() as conn:
        clear_login_failures(conn, "admin", username)
    response = JSONResponse({"ok": True, "redirect": "/admin/dashboard"})
    issue_admin_session(response)
    return response


@app.post("/api/admin/logout")
async def api_admin_logout(req: Request):
    token = req.cookies.get("geo_admin_session", "")
    if token:
        with db_conn() as conn:
            conn.execute(
                "DELETE FROM admin_sessions WHERE token_hash=?",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )
    response = JSONResponse({"ok": True})
    response.delete_cookie("geo_admin_session")
    return response


@app.get("/api/admin/overview")
async def api_admin_overview(req: Request):
    error = admin_required(req)
    if error:
        return error
    with db_conn() as conn:
        scalar_queries = {
            "merchant_count": "SELECT COUNT(*) value FROM users",
            "new_merchants_30d": "SELECT COUNT(*) value FROM users WHERE created_at>=datetime('now','localtime','-30 days')",
            "report_count": "SELECT COUNT(*) value FROM reports",
            "reports_30d": "SELECT COUNT(*) value FROM reports WHERE created_at>=datetime('now','localtime','-30 days')",
            "paid_revenue": "SELECT COALESCE(SUM(amount),0) value FROM orders WHERE status='paid'",
            "paid_revenue_30d": "SELECT COALESCE(SUM(amount),0) value FROM orders WHERE status='paid' AND paid_at>=datetime('now','localtime','-30 days')",
            "pending_orders": "SELECT COUNT(*) value FROM orders WHERE status='pending'",
            "pending_appointments": "SELECT COUNT(*) value FROM appointments WHERE status NOT IN ('已取消','已完成')",
        }
        stats = {key: conn.execute(sql).fetchone()["value"] for key, sql in scalar_queries.items()}
        merchants = [dict(row) for row in conn.execute(
            "SELECT u.id,u.phone,u.brand_name,u.industry,u.city,u.district,u.credits,u.membership,u.created_at,"
            "(SELECT COUNT(*) FROM reports r WHERE r.user_id=u.id) report_count,"
            "COALESCE((SELECT MAX(r.created_at) FROM reports r WHERE r.user_id=u.id),'') last_report_at,"
            "COALESCE((SELECT SUM(o.amount) FROM orders o WHERE o.user_id=u.id AND o.status='paid'),0) paid_amount "
            "FROM users u ORDER BY u.id DESC LIMIT 300"
        ).fetchall()]
        reports = [dict(row) for row in conn.execute(
            "SELECT r.token,r.user_id,r.brand_name,r.industry,r.city,r.district,r.score,r.grade,r.created_at,u.phone "
            "FROM reports r LEFT JOIN users u ON u.id=r.user_id ORDER BY r.id DESC LIMIT 200"
        ).fetchall()]
        orders = [dict(row) for row in conn.execute(
            "SELECT o.order_no,o.user_id,o.product_name,o.amount,o.credits,o.status,o.source,o.payment_provider,"
            "o.transaction_id,o.created_at,o.paid_at,u.phone,u.brand_name "
            "FROM orders o LEFT JOIN users u ON u.id=o.user_id ORDER BY o.id DESC LIMIT 200"
        ).fetchall()]
        appointments = [dict(row) for row in conn.execute(
            "SELECT a.id,a.user_id,a.brand_name,a.industry,a.name,a.phone,a.visibility_score,a.status,a.created_at,"
            "a.service_type,a.preferred_time,a.note,a.admin_note,a.report_token,a.updated_at "
            "FROM appointments a ORDER BY a.id DESC LIMIT 200"
        ).fetchall()]
        user_trend = [dict(row) for row in conn.execute(
            "SELECT substr(created_at,1,10) day,COUNT(*) value FROM users "
            "WHERE created_at>=date('now','localtime','-13 days') GROUP BY day ORDER BY day"
        ).fetchall()]
        report_trend = [dict(row) for row in conn.execute(
            "SELECT substr(created_at,1,10) day,COUNT(*) value FROM reports "
            "WHERE created_at>=date('now','localtime','-13 days') GROUP BY day ORDER BY day"
        ).fetchall()]
        revenue_trend = [dict(row) for row in conn.execute(
            "SELECT substr(paid_at,1,10) day,ROUND(SUM(amount),2) value FROM orders "
            "WHERE status='paid' AND paid_at>=date('now','localtime','-13 days') GROUP BY day ORDER BY day"
        ).fetchall()]
    response = JSONResponse({
        "stats": stats,
        "merchants": merchants,
        "reports": reports,
        "orders": orders,
        "appointments": appointments,
        "trends": {"users": user_trend, "reports": report_trend, "revenue": revenue_trend},
        "generated_at": now_text(),
    })
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/admin/database")
async def api_admin_database(req: Request):
    """Expose safe, read-only database health data to authenticated admins."""
    error = admin_required(req)
    if error:
        return error
    snapshot = admin_database_snapshot(DB_PATH)
    snapshot["generated_at"] = now_text()
    response = JSONResponse(snapshot)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/admin/reports/{token}/view")
async def api_admin_report_view(token: str, req: Request):
    error = admin_required(req)
    if error:
        return error
    with db_conn() as conn:
        report = conn.execute("SELECT token FROM reports WHERE token=?", (token,)).fetchone()
    if not report:
        return JSONResponse({"error": "报告不存在"}, status_code=404)
    if not ADMIN_REPORT_SIGNING_SECRET:
        return JSONResponse({"error": "管理员报告查看功能尚未配置"}, status_code=503)
    expires = int(time.time()) + 300
    signature = sign_admin_report_view(token, expires, ADMIN_REPORT_SIGNING_SECRET)
    public_url = os.getenv("GEO_PUBLIC_URL", "").strip().rstrip("/") or str(req.base_url).rstrip("/")
    report_url = f"{public_url}/report/{urllib.parse.quote(token, safe='')}?admin_expires={expires}&admin_signature={signature}"
    return RedirectResponse(url=report_url, status_code=302)


def audit_admin_action(conn, action: str, target_type: str, target_id, detail: dict):
    conn.execute(
        "INSERT INTO admin_actions(operator,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
        (ADMIN_USERNAME, action, target_type, str(target_id), json.dumps(detail, ensure_ascii=False), now_text()),
    )


@app.get("/api/admin/merchants/{user_id}")
async def api_admin_merchant_detail(user_id: int, req: Request):
    error = admin_required(req)
    if error:
        return error
    with db_conn() as conn:
        user = conn.execute(
            "SELECT id,phone,brand_name,industry,city,district,credits,membership,created_at FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
        if not user:
            return JSONResponse({"error": "商户不存在"}, status_code=404)
        reports = [dict(row) for row in conn.execute(
            "SELECT token,brand_name,industry,city,district,score,grade,created_at FROM reports "
            "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user_id,)
        ).fetchall()]
        orders = [dict(row) for row in conn.execute(
            "SELECT order_no,product_name,amount,credits,status,created_at,paid_at FROM orders "
            "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user_id,)
        ).fetchall()]
        appointments = [dict(row) for row in conn.execute(
            "SELECT id,service_type,preferred_time,status,note,admin_note,created_at,updated_at FROM appointments "
            "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user_id,)
        ).fetchall()]
        notes = [dict(row) for row in conn.execute(
            "SELECT id,note,created_at FROM admin_notes WHERE user_id=? ORDER BY id DESC LIMIT 100", (user_id,)
        ).fetchall()]
        actions = [dict(row) for row in conn.execute(
            "SELECT action,detail,created_at FROM admin_actions WHERE target_type='merchant' AND target_id=? "
            "ORDER BY id DESC LIMIT 100", (str(user_id),)
        ).fetchall()]
    response = JSONResponse({
        "merchant": dict(user), "reports": reports, "orders": orders,
        "appointments": appointments, "notes": notes, "actions": actions,
    })
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/admin/merchants/{user_id}/credits")
async def api_admin_adjust_credits(user_id: int, req: Request):
    error = admin_required(req)
    if error:
        return error
    body = await req.json()
    try:
        delta = int(body.get("delta"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "请输入正确的次数调整值"}, status_code=400)
    reason = str(body.get("reason") or "").strip()
    if delta == 0 or abs(delta) > 100:
        return JSONResponse({"error": "单次调整范围为 -100 至 100，且不能为 0"}, status_code=400)
    if len(reason) < 2 or len(reason) > 200:
        return JSONResponse({"error": "请填写 2 至 200 字的调整原因"}, status_code=400)
    with db_conn() as conn:
        user = conn.execute("SELECT id,brand_name,credits FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return JSONResponse({"error": "商户不存在"}, status_code=404)
        new_credits = int(user["credits"]) + delta
        if new_credits < 0:
            return JSONResponse({"error": "调整后的检测次数不能小于 0"}, status_code=400)
        conn.execute("UPDATE users SET credits=? WHERE id=?", (new_credits, user_id))
        audit_admin_action(conn, "调整检测次数", "merchant", user_id, {
            "brand_name": user["brand_name"], "before": int(user["credits"]),
            "delta": delta, "after": new_credits, "reason": reason,
        })
    return {"ok": True, "credits": new_credits}


@app.post("/api/admin/merchants/{user_id}/notes")
async def api_admin_add_note(user_id: int, req: Request):
    error = admin_required(req)
    if error:
        return error
    body = await req.json()
    note = str(body.get("note") or "").strip()
    if len(note) < 2 or len(note) > 500:
        return JSONResponse({"error": "内部备注需要填写 2 至 500 个字"}, status_code=400)
    with db_conn() as conn:
        user = conn.execute("SELECT id,brand_name FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return JSONResponse({"error": "商户不存在"}, status_code=404)
        cur = conn.execute(
            "INSERT INTO admin_notes(user_id,note,created_at) VALUES(?,?,?)", (user_id, note, now_text())
        )
        audit_admin_action(conn, "新增内部备注", "merchant", user_id, {
            "brand_name": user["brand_name"], "note_id": cur.lastrowid,
        })
    return {"ok": True}


@app.post("/api/admin/appointments/{appointment_id}/status")
async def api_admin_update_appointment(appointment_id: int, req: Request):
    error = admin_required(req)
    if error:
        return error
    body = await req.json()
    status = str(body.get("status") or "").strip()
    admin_note = str(body.get("admin_note") or "").strip()
    allowed = {"待联系", "已联系", "跟进中", "已完成", "已取消"}
    if status not in allowed:
        return JSONResponse({"error": "预约状态不正确"}, status_code=400)
    if len(admin_note) > 500:
        return JSONResponse({"error": "跟进记录不能超过 500 个字"}, status_code=400)
    with db_conn() as conn:
        row = conn.execute(
            "SELECT id,user_id,brand_name,phone,status,admin_note FROM appointments WHERE id=?", (appointment_id,)
        ).fetchone()
        if not row:
            return JSONResponse({"error": "预约记录不存在"}, status_code=404)
        conn.execute(
            "UPDATE appointments SET status=?,admin_note=?,updated_at=? WHERE id=?",
            (status, admin_note, now_text(), appointment_id),
        )
        audit_admin_action(conn, "更新预约状态", "appointment", appointment_id, {
            "user_id": row["user_id"], "brand_name": row["brand_name"], "phone": row["phone"],
            "before": row["status"], "after": status, "admin_note": admin_note,
        })
    return {"ok": True, "status": status, "admin_note": admin_note}


@app.get("/api/admin/export/{dataset}.csv")
async def api_admin_export(dataset: str, req: Request):
    error = admin_required(req)
    if error:
        return error
    exports = {
        "merchants": (
            ["商户ID", "手机号", "品牌名称", "行业", "城市", "区域", "剩余次数", "会员类型", "注册时间"],
            "SELECT id,phone,brand_name,industry,city,district,credits,membership,created_at FROM users ORDER BY id DESC",
        ),
        "reports": (
            ["报告编号", "商户ID", "品牌名称", "行业", "城市", "区域", "得分", "评级", "生成时间"],
            "SELECT token,user_id,brand_name,industry,city,district,score,grade,created_at FROM reports ORDER BY id DESC",
        ),
        "orders": (
            ["订单编号", "商户ID", "商品", "金额", "检测次数", "状态", "支付方式", "创建时间", "到账时间"],
            "SELECT order_no,user_id,product_name,amount,credits,status,payment_provider,created_at,paid_at FROM orders ORDER BY id DESC",
        ),
        "appointments": (
            ["预约ID", "商户ID", "品牌", "联系人", "电话", "服务类型", "方便联系时间", "商户需求", "内部跟进", "状态", "提交时间", "更新时间"],
            "SELECT id,user_id,brand_name,name,phone,service_type,preferred_time,note,admin_note,status,created_at,updated_at FROM appointments ORDER BY id DESC",
        ),
    }
    config = exports.get(dataset)
    if not config:
        return JSONResponse({"error": "不支持的数据类型"}, status_code=404)
    headers, sql = config
    with db_conn() as conn:
        rows = conn.execute(sql).fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    writer.writerows([[csv_safe(value) for value in row] for row in rows])
    content = "\ufeff" + buffer.getvalue()
    filename = f"geo-{dataset}-{datetime.now().strftime('%Y%m%d-%H%M')}.csv"
    return Response(
        content.encode("utf-8"), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


# ── 核心检测流程 ────────────────────────────────────────────
async def probe_engine(engine: str, target: str,
                       industry: str = "", city: str = "", district: str = "") -> dict:
    caller = ENGINE_CALLERS[engine]
    location = ((city or "") + (district or "")).strip()
    try:
        if industry:
            category = industry
        else:
            category = await caller(PROMPT_CATEGORY.format(target=target))
            category = re.sub(r"[\n\r。.，,].*$", "", category.strip())

        sample_specs = [
            {
                "kind": "ranking",
                "layer": "L1",
                "title": "行业自然推荐",
                "prompt": PROMPT_RANK.format(category=category, n=TOP_N),
                "display_prompt": f"{category}里，有哪些比较值得选择的品牌或商家？",
            }
        ]
        if location:
            sample_specs.append({
                "kind": "ranking",
                "layer": "L3",
                "title": "本地区域推荐",
                "prompt": PROMPT_RANK_LOC.format(location=location, category=category, n=TOP_N),
                "display_prompt": f"{location}有哪些口碑不错的{category}？",
            })
            sample_specs.append({
                "kind": "ranking",
                "layer": "L2",
                "title": "消费决策场景推荐",
                "prompt": PROMPT_RANK_SCENARIO.format(location=location, category=category, n=TOP_N),
                "display_prompt": f"在{location}找{category}时，如果更看重口碑、价格和整体体验，有哪些选择？",
            })
            sample_specs.append({
                "kind": "ranking",
                "layer": "L2_LOCAL",
                "title": "附近门店推荐",
                "prompt": PROMPT_RANK_NEARBY.format(location=location, category=category, n=TOP_N),
                "display_prompt": f"{location}附近有哪些值得尝试的{category}？本地小店也可以推荐。",
            })
        sample_specs.append({
            "kind": "recognition",
            "layer": "L4",
            "title": "品牌信息认知",
            "prompt": (
                f"请根据你已经掌握的公开信息，介绍“{target}”。"
                f"重点说明它所在的城市或区域、主营产品或服务、适合哪些顾客。"
                "如果缺乏可靠信息，请明确回答不知道或信息不足，不要猜测。"
            ),
            "display_prompt": f"你了解“{target}”吗？它主要提供什么产品或服务，适合哪些顾客？",
        })

        async def run_sample(spec: dict) -> dict:
            checked_at = now_text()
            try:
                raw_response = await caller(spec["prompt"])
                if spec["kind"] == "ranking":
                    mentioned, rank, brands = parse_rank(raw_response, target)
                    sample_score = score_of(mentioned, rank)
                else:
                    insufficient_markers = (
                        "不知道", "信息不足", "没有检索到", "未检索到", "无法精准匹配",
                        "缺乏可靠信息", "缺乏关于", "没有关于", "没有足够可靠", "无法确认", "无法明确",
                        "无法准确", "不确定", "不能确定", "重名率较高",
                    )
                    mentioned = (
                        target.lower() in raw_response.lower()
                        and not any(marker in raw_response for marker in insufficient_markers)
                    )
                    rank, brands, sample_score = None, [], None
                return {
                    **spec,
                    "raw_response": raw_response,
                    "mentioned": mentioned,
                    "rank": rank,
                    "recommendations": brands,
                    "score": sample_score,
                    "checked_at": checked_at,
                    "error": None,
                }
            except Exception as sample_error:
                return {
                    **spec,
                    "raw_response": "",
                    "mentioned": False,
                    "rank": None,
                    "recommendations": [],
                    "score": None,
                    "checked_at": checked_at,
                    "error": str(sample_error) or type(sample_error).__name__,
                }

        samples = list(await asyncio.gather(*[run_sample(spec) for spec in sample_specs]))
        # 并发请求偶尔会遇到瞬时超时或限流；仅对失败样本顺序重试一次，
        # 已成功的真实回答原样保留，不重复消耗调用。
        for sample_index, sample in enumerate(samples):
            if sample.get("error"):
                samples[sample_index] = await run_sample(sample_specs[sample_index])
        successful = [sample for sample in samples if not sample["error"]]
        ranking_samples = [sample for sample in successful if sample["kind"] == "ranking"]
        recognition_sample = next((sample for sample in successful if sample["kind"] == "recognition"), None)
        if not successful:
            raise RuntimeError("全部检测样本调用失败")
        scores = [sample["score"] for sample in ranking_samples if sample["score"] is not None]
        ranks = [sample["rank"] for sample in ranking_samples if sample["rank"] is not None]
        brands = []
        for sample in ranking_samples:
            for brand in sample["recommendations"]:
                if brand not in brands:
                    brands.append(brand)
        mentioned_count = sum(1 for sample in ranking_samples if sample["mentioned"])
        recognition_score = 100 if recognition_sample and recognition_sample.get("mentioned") else 0
        ranking_score = round(sum(scores) / len(scores), 1) if scores else 0
        # 可见性不仅是“进入推荐榜”。品牌被模型准确识别本身就是基础认知资产，
        # 因此推荐表现占70%，品牌直接认知占30%；避免已被明确识别却错误显示0分。
        score_components = calculate_visibility_score(ranking_score, recognition_score)
        raw_visibility_score = score_components["ai_score"]
        visibility_score = raw_visibility_score
        layer_results = {}
        for sample in successful:
            layer = sample.get("layer")
            if not layer:
                continue
            layer_results[layer] = {
                "mentioned": bool(sample.get("mentioned")),
                "rank": sample.get("rank"),
                "title": sample.get("title"),
            }
        return {
            "engine": engine,
            "model": ARK_MODEL if engine.startswith("豆包") else "deepseek-chat",
            "category": category,
            "location": location or None,
            "mentioned": mentioned_count > 0 or recognition_score > 0,
            "mentioned_count": mentioned_count + (1 if recognition_score else 0),
            "sample_count": len(successful),
            "ranking_sample_count": len(ranking_samples),
            "rank": min(ranks) if ranks else None,
            "score": visibility_score,
            "raw_score": raw_visibility_score,
            "ranking_score": ranking_score,
            "recognition_score": recognition_score,
            "recommendations": brands,
            "samples": samples,
            "layers": layer_results,
            "error": None,
        }
    except Exception as e:
        return {
            "engine": engine,
            "model": ARK_MODEL if engine.startswith("豆包") else "deepseek-chat",
            "category": industry or None, "location": location or None,
            "mentioned": False, "rank": None, "score": 0, "recommendations": [],
            "mentioned_count": 0, "sample_count": 0, "ranking_sample_count": 0, "samples": [],
            "layers": {},
            "error": str(e) or type(e).__name__,
        }


def _advisory_fallback(target: str, industry: str, city: str, district: str,
                       results: list, overall: float) -> dict:
    """生成可直接交付的证据型策略文本；所有判断只引用本次检测结果。"""
    location = f"{city}{district}".strip() or "本地"
    category = industry or "相关服务"
    layer_names = {
        "L1": "行业自然推荐",
        "L2": "消费场景推荐",
        "L3": "区域推荐",
        "L4": "品牌直接认知",
    }
    samples = []
    observed = []
    for result in results:
        for name in result.get("recommendations") or []:
            if name and name != target and name not in observed:
                observed.append(name)
        for sample in result.get("samples") or []:
            if sample.get("error"):
                continue
            samples.append(sample)
            for name in sample.get("recommendations") or []:
                if name and name != target and name not in observed:
                    observed.append(name)

    ranking_samples = [sample for sample in samples if sample.get("kind") == "ranking"]
    ranking_hits = [sample for sample in ranking_samples if sample.get("mentioned")]
    layer_samples = {
        layer: next((sample for sample in samples if sample.get("layer") == layer), None)
        for layer in ("L1", "L2", "L3", "L4")
    }
    missing_layers = [
        layer_names[layer] for layer, sample in layer_samples.items()
        if sample is not None and not sample.get("mentioned")
    ]
    hit_layers = [
        layer_names[layer] for layer, sample in layer_samples.items()
        if sample is not None and sample.get("mentioned")
    ]
    ranked_positions = [
        (layer_names[layer], int(sample["rank"]))
        for layer, sample in layer_samples.items()
        if sample and sample.get("rank") is not None
    ]
    position_text = "；".join(f"{name}第{rank}位" for name, rank in ranked_positions)
    if not position_text:
        position_text = "本次计分样本中未形成有效名次"
    peer_text = "、".join(observed[:5]) if observed else "本次样本中的其他推荐对象"

    if overall >= 80:
        band = "优势可见"
        headline = "已形成较强认知，重点转向推荐稳定性"
        implication = "品牌已经进入主要问法的候选范围，下一阶段应减少不同问法下的名次波动，并巩固可验证信源。"
    elif overall >= 40:
        band = "有效可见"
        headline = "已进入推荐链路，但优势尚未固化"
        implication = "品牌已具备被识别和被推荐的基础，但当前结果仍受问法、区域与信源完整度影响，尚不能视为稳定优势。"
    elif overall > 0:
        band = "弱可见"
        headline = "已有零散提及，尚未形成稳定推荐"
        implication = "品牌偶尔进入答案，但推荐覆盖不足。若不补齐公开事实和第三方印证，复测结果仍可能明显波动。"
    else:
        band = "认知空白"
        headline = "本次样本未形成可验证的推荐认知"
        implication = "当前样本没有观察到有效推荐，应先完成品牌事实建档与本地经营信息统一，再进入内容扩展阶段。"

    layer_status = "、".join(hit_layers) if hit_layers else "暂无已通过层级"
    risk_text = (
        "未通过层级集中在" + "、".join(missing_layers) + "。"
        if missing_layers else
        "四个认知层级均已出现品牌，但名次和提及稳定性仍需通过同口径复测确认。"
    )
    verdict = (
        f"本次共完成{len(samples)}个真实样本，其中{len(ranking_samples)}个进入计分。"
        f"{target}的综合可见性为{overall}/100，处于“{band}”阶段；{position_text}。"
        f"已通过的认知层级为{layer_status}。{implication}"
    )
    gap_title = "推荐覆盖已建立，行业大盘名次仍有提升空间" if not missing_layers else f"{missing_layers[0]}尚未形成有效覆盖"
    gap_detail = (
        f"在相同问题下，模型还优先提及了{peer_text}。该结果只反映本次检测时点中品牌被组织进答案的难易程度，"
        f"不代表门店经营质量。当前差距主要体现在公开信息的完整度、区域关联信号和第三方信源印证不足；"
        f"应通过可核验页面与同口径复测判断改善是否真实发生。"
    )

    return {
        "schema_version": 2,
        "headline": headline,
        "verdict": verdict,
        "gap_title": gap_title,
        "gap_detail": gap_detail,
        "decision_points": [
            {
                "label": "证据结论",
                "finding": f"完成{len(samples)}个真实样本，品牌进入{len(ranking_hits)}/{len(ranking_samples)}个推荐名单；{position_text}。",
                "implication": "本结论可由报告中的实际问句、原始回答和检测时间逐项复核。",
            },
            {
                "label": "经营含义",
                "finding": implication,
                "implication": risk_text,
            },
            {
                "label": "本期目标",
                "finding": "先统一品牌事实，再补齐区域与场景内容，最后用相同问句完成复测。",
                "implication": "目标不是短期堆积内容，而是让名称、位置、服务与证据在不同公开来源中保持一致。",
            },
        ],
        "observed_brands": observed[:6],
        "missing_fields": [
            {
                "field": "品牌基础事实档案",
                "reason": "统一品牌名称、地址、联系电话、营业时间、主营品类和服务范围，避免不同页面出现冲突信息。",
                "deliverable": "1份品牌事实表，以及官网、地图和本地生活平台的信息核对清单。",
                "acceptance": "核心字段逐项一致；所有公开内容均能对应页面链接或截图记录。",
            },
            {
                "field": "区域服务与顾客场景",
                "reason": f"围绕{location}说明具体服务对象、典型需求、到店方式和选择标准，强化品牌与本地需求的关联。",
                "deliverable": f"1个{location}服务页，至少覆盖3个真实消费场景和5个常见问题。",
                "acceptance": "页面包含明确地区、适用人群、服务边界和可核验门店信息。",
            },
            {
                "field": "可信经营证据",
                "reason": "用真实门店图片、资质、价格影响因素、顾客案例和第三方评价支撑品牌描述。",
                "deliverable": "证据素材目录，记录每项素材的来源、日期、发布页面和授权状态。",
                "acceptance": "关键经营主张均能对应到公开链接、原始图片或有效资质，不使用无法证明的数据。",
            },
        ],
        "platform_priorities": [
            {
                "name": "地图与本地生活平台",
                "objective": "优先修正名称、地址、电话、品类、营业时间和门店状态。",
                "action": "逐个平台核对并截图留档，重复门店或旧地址提交纠错。",
                "acceptance": "主要平台展示信息一致，检索品牌名与地区名均能定位到有效门店。",
            },
            {
                "name": "品牌官方内容阵地",
                "objective": "建立稳定的品牌事实页、服务页和常见问题页，为模型提供清晰的一手来源。",
                "action": "按品牌事实表更新官网或官方账号，并标注更新时间。",
                "acceptance": "核心事实可在两次点击内找到，正文不是图片文字，页面可公开访问。",
            },
            {
                "name": "第三方行业与口碑页面",
                "objective": "增加独立来源对品牌身份、地区和服务能力的交叉印证。",
                "action": "补充真实行业目录、媒体报道、合作机构页面和顾客评价。",
                "acceptance": "至少形成3个可公开核验且内容一致的第三方来源。",
            },
        ],
        "content_ideas": [
            {
                "title": f"{location}{category}怎么选：先看这5项可核验信息",
                "angle": "用清晰的选择标准回答顾客决策问题，并自然说明品牌能够提供的真实信息。",
                "outline": "地区与需求界定、选择标准、常见误区、到店前核对项、品牌事实来源。",
                "evidence_required": "引用真实服务范围、价格影响因素、门店信息和公开资质。",
            },
            {
                "title": f"第一次了解{target}：服务范围、到店方式与常见问题",
                "angle": "把顾客首次接触品牌时最容易缺失的信息集中说明，降低理解成本。",
                "outline": "品牌简介、适用人群、主要服务、位置与营业时间、预约或购买流程。",
                "evidence_required": "所有地址、时间、电话和服务说明均与品牌事实表一致。",
            },
            {
                "title": f"{target}真实服务案例：顾客问题、处理过程与结果说明",
                "angle": "用经过授权且可核验的案例解释能力边界，避免只写宣传口号。",
                "outline": "问题背景、选择原因、实施过程、结果与限制、顾客可复用的判断方法。",
                "evidence_required": "保留授权记录；隐私字段脱敏；结果不夸大、不承诺必然效果。",
            },
        ],
        "actions": [
            {
                "title": "完成公开信息审计与统一",
                "detail": "以品牌事实表为唯一口径，逐项核对官网、地图、本地生活平台和官方账号，优先处理名称、地址、电话、品类及营业状态冲突。",
                "priority": "P0",
                "deadline": "7天",
                "deliverable": "品牌事实表、平台核对清单、修改前后截图。",
                "acceptance": "核心字段一致率达到100%，每项修改都有页面链接或截图记录。",
                "metric": "核心字段一致率",
            },
            {
                "title": "发布面向决策问题的内容组",
                "detail": f"围绕{location}{category}的选择、到店和真实案例三类问题发布内容；每篇写清适用人群、事实依据和服务边界。",
                "priority": "P1",
                "deadline": "14天",
                "deliverable": "3篇正式内容及对应发布链接，正文可被公开访问和检索。",
                "acceptance": "每篇至少包含1个地区词、3项品牌事实和1组可核验依据。",
                "metric": "有效内容完成率",
            },
            {
                "title": "补齐第三方印证并完成复测",
                "detail": "完善独立信源后，使用本报告相同问句和评分口径复测，对比分数、提及层级、推荐名次和原始回答变化。",
                "priority": "P1",
                "deadline": "30天",
                "deliverable": "第三方来源清单、复测报告、差异说明与下一轮行动记录。",
                "acceptance": "至少3个有效第三方来源；复测问题、模型和评分规则与本期保持一致。",
                "metric": "推荐覆盖与名次变化",
            },
        ],
        "source": "rule_fallback",
    }


async def generate_advisory(target: str, industry: str, city: str, district: str,
                            results: list, overall: float) -> dict:
    """让同一次真实检测继续生成一店一策的经营建议；失败则安全降级。"""
    fallback = _advisory_fallback(target, industry, city, district, results, overall)
    successful = [result for result in results if not result.get("error")]
    if not successful:
        return fallback
    evidence = []
    for result in successful:
        for sample in result.get("samples") or []:
            if sample.get("error"):
                continue
            evidence.append({
                "type": sample.get("kind"),
                "question": sample.get("prompt"),
                "answer": (sample.get("raw_response") or "")[:500],
                "mentioned": bool(sample.get("mentioned")),
                "rank": sample.get("rank"),
                "recommendations": sample.get("recommendations") or [],
            })
    prompt = f"""你是为本地商家负责人撰写正式交付报告的 GEO 策略顾问。
仅依据以下检测证据做判断。不得编造网站访问、门店事实、客流销量、市场份额或同行经营数据；
公开证据较少时必须写“建议补充可核验来源”，不要使用“待核验”“暂未找到”“不能确定”等面向用户的不确定措辞。不要使用空泛宣传语，也不要把建议写成适用于所有商家的套话。

商家：{target}
行业：{industry or '未填写'}
区域：{city}{district}
可见性得分：{overall}/100
检测证据：{json.dumps(evidence, ensure_ascii=False)}

只返回合法 JSON，不要解释或 Markdown：
{{
  "headline":"18至28字的管理层结论",
  "verdict":"120至180字，写清样本覆盖、实际名次或未检出情况、经营含义和首要方向",
  "gap_title":"20字内、与证据直接相关的差距标题",
  "gap_detail":"160至240字，说明哪些对象被优先推荐、差距可能来自哪些公开信息，并明确这不代表经营优劣",
  "decision_points":[{{"label":"证据结论或经营含义或本期目标","finding":"60至100字","implication":"40至80字"}}],
  "content_ideas":[{{"title":"可直接使用的内容标题","angle":"内容要解决的顾客问题","outline":"四至五项内容结构","evidence_required":"发布前必须准备的真实依据"}}],
  "actions":[{{"title":"行动标题","detail":"80至130字的执行说明","priority":"P0或P1","deadline":"7天或14天或30天","deliverable":"明确交付物","acceptance":"可检查的完成标准","metric":"复测指标"}}]
}}
decision_points、content_ideas、actions 各必须恰好3项。文案面向商家负责人，使用审慎、明确、可复核的书面语。
每项行动都必须能回答“做什么、交付什么、怎样算完成、用什么指标复测”。中文与数字之间不要留空格。"""
    try:
        engine = successful[0]["engine"]
        if engine.startswith("豆包"):
            raw = await _chat(ARK_BASE_URL, ARK_API_KEY, ARK_MODEL, prompt, 1800, min(TIMEOUT, 35))
        else:
            raw = await _chat(DEEPSEEK_BASE, DEEPSEEK_API_KEY, "deepseek-chat", prompt, 1800, min(TIMEOUT, 35))
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S)
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return fallback
        advisory = json.loads(raw[start:end + 1])
        required_lists = ("decision_points", "content_ideas", "actions")
        if (
            not advisory.get("headline")
            or len(str(advisory.get("verdict") or "")) < 80
            or len(str(advisory.get("gap_detail") or "")) < 80
            or any(len(advisory.get(key) or []) != 3 for key in required_lists)
        ):
            return fallback
        merged = {**fallback, **advisory}
        # 竞品名单、待补字段和渠道优先级始终来自可核验的解析结果与规则，不接受模型扩写。
        merged["observed_brands"] = fallback["observed_brands"]
        merged["missing_fields"] = fallback["missing_fields"]
        merged["platform_priorities"] = fallback["platform_priorities"]
        merged["schema_version"] = 2
        merged["source"] = "ai_evidence_analysis"
        return merged
    except Exception:
        return fallback


async def enrich_report_advisory(token: str) -> None:
    """后台升级报告文案，不阻塞客户看到和下载报告。"""
    try:
        with db_conn() as conn:
            row = conn.execute("SELECT payload FROM reports WHERE token=?", (token,)).fetchone()
        if not row:
            return
        data = json.loads(row["payload"])
        advisory = await generate_advisory(
            data["brand_name"], data.get("industry") or "", data.get("city") or "",
            data.get("district") or "", data.get("platforms") or [], float(data.get("score") or 0),
        )
        if advisory.get("source") != "ai_evidence_analysis":
            return
        data["advisory"] = advisory
        with db_conn() as conn:
            conn.execute(
                "UPDATE reports SET payload=? WHERE token=?",
                (json.dumps(data, ensure_ascii=False), token),
            )
        REPORTS[token] = data
    except Exception:
        return


@app.post("/api/merchant/resolve")
async def api_resolve_merchant(req: Request):
    user = session_user(req)
    if not user:
        return JSONResponse({"error": "请先登录", "need_login": True}, status_code=401)
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"error": "提交的信息格式不正确"}, status_code=400)

    legal_name = str(body.get("brand_name") or body.get("target") or "").strip()
    if not legal_name:
        return JSONResponse({"error": "请先填写商户或品牌名称"}, status_code=400)
    industry = str(body.get("industry") or "").strip()
    location = str(body.get("location") or body.get("city") or "").strip()
    street = str(body.get("street") or body.get("district") or "").strip()
    candidate_results = []
    async def lookup(prompt: str) -> str:
        all_results = []
        candidate_batches = []
        for query in build_merchant_search_queries(legal_name, industry, location, street):
            results = await DOUBAO_SEARCH_CLIENT.search(query, count=6)
            all_results.extend(results)
            candidate_batches.append(
                extract_merchant_candidates(
                    results,
                    legal_name,
                    required_location=location,
                )
            )
            candidate_results[:] = merge_merchant_candidates(candidate_batches)
            if candidate_results:
                break
        if not all_results:
            return ""
        context = format_search_context(all_results)
        return await _chat(
            ARK_BASE_URL,
            ARK_API_KEY,
            ARK_MODEL,
            f"{prompt}\n\n以下是专用搜索接口返回的公开网页结果。只能使用这些结果，来源必须填写对应 URL；无法确认时写无。\n\n{context}",
            360,
            min(TIMEOUT, 10),
        )
    resolved = await resolve_merchant_profile(
        legal_name, industry, location, street,
        web_search_enabled=bool(ARK_API_KEY) and bool(DOUBAO_SEARCH_API_KEY) and ENTITY_WEB_SEARCH_ENABLED,
        lookup=lookup,
        lookup_timeout=12,
    )
    if not resolved.get("verified_count") and candidate_results:
        resolved["candidates"] = candidate_results
        resolved["notice"] = f"找到 {len(candidate_results)} 家同名候选门店，请选择正确门店；系统不会自动猜测。"
    return JSONResponse(resolved)


@app.post("/api/admin/orders")
async def api_admin_create_service_order(req: Request):
    error = admin_required(req)
    if error:
        return error
    body = await req.json()
    try:
        user_id = int(body.get("user_id"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "请选择商户"}, status_code=400)
    code = str(body.get("product_code") or "").strip()
    if code not in SERVICE_PRODUCTS:
        return JSONResponse({"error": "请选择正确的服务方案"}, status_code=400)
    product = PRODUCTS[code]
    order_no = "GEO" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()
    with db_conn() as conn:
        user = conn.execute("SELECT id,brand_name,phone FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return JSONResponse({"error": "商户不存在"}, status_code=404)
        conn.execute(
            "INSERT INTO orders(order_no,user_id,product_code,product_name,amount,credits,source,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (order_no, user_id, code, product["name"], product["amount"], 0, "admin_service", now_text()),
        )
        audit_admin_action(conn, "创建服务订单", "merchant", user_id, {
            "brand_name": user["brand_name"], "phone": user["phone"], "order_no": order_no,
            "product_code": code, "product_name": product["name"], "amount": product["amount"],
        })
    return {"ok": True, "order_no": order_no, "amount": product["amount"], "product_name": product["name"]}


@app.post("/api/check")
async def api_check(req: Request):
    user = session_user(req)
    if not user:
        return JSONResponse({"error": "请先登录后开始检测", "need_login": True}, status_code=200)
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"error": "提交的信息格式不正确，请刷新后重试"}, status_code=400)
    # 兼容原项目字段和线上 /check 页使用的 brand_name 字段。
    submitted_target = (body.get("target") or body.get("brand_name") or "").strip()
    if not submitted_target:
        return JSONResponse({"error": "缺少 target"}, status_code=400)
    merchant_identity = build_merchant_identity(
        submitted_target,
        body.get("storefront_name") or body.get("alias") or "",
        body.get("address") or "",
        body.get("store_phone") or "",
        body.get("platform_url") or "",
    )
    target = merchant_identity["display_name"]
    industry = (body.get("industry") or "").strip()
    submitted_industry = industry
    city     = (body.get("city") or "").strip()
    district = (body.get("district") or "").strip()
    active = [e for e, ok in ENGINES.items() if ok]
    if not active:
        # 未配置任何 Key：明确告知，绝不编造假数据
        return JSONResponse({
            "error": "未配置任何大模型 API Key（ARK_API_KEY / DEEPSEEK_API_KEY），"
                     "无法生成真实报告。请在环境变量中设置后重试。",
            "target": target,
        }, status_code=200)

    # 先校验权益，但暂不扣减。只有正式报告成功入库时才原子扣减，
    # 避免模型、网络或存储异常造成“没有报告却少一次权益”。
    with db_conn() as conn:
        fresh = conn.execute("SELECT credits FROM users WHERE id=?", (user["id"],)).fetchone()
        if not fresh or int(fresh["credits"]) < 1:
            if paid_detection_enabled():
                order = get_or_create_pending_detect_order(
                    conn, int(user["id"]), "check_gate", now_text()
                )
                return JSONResponse(build_payment_required(order, payment_status()), status_code=200)
            return JSONResponse({"error": "检测次数已用完", "need_pay": True}, status_code=200)

    industry_resolution = await resolve_industry(active[0], target, submitted_industry, city, district)
    industry = industry_resolution["category"] or submitted_industry

    identity_context = merchant_identity["verification_context"]
    entity_task = asyncio.create_task(verify_merchant_entity(target, industry, city, district, identity_context))
    reputation_task = asyncio.create_task(verify_local_reputation(target, industry, city, district, identity_context))
    results = await asyncio.gather(*[
        probe_engine(e, target, industry, city, district) for e in active
    ])
    entity_verification = await entity_task
    local_reputation = await reputation_task
    valid = [r for r in results if r["error"] is None]
    if not valid:
        return JSONResponse({"error": "AI 检测服务暂时不可用，本次未扣除检测次数"}, status_code=200)
    avg_ranking = round(sum(float(r.get("ranking_score") or 0) for r in valid) / len(valid), 1)
    avg_recognition = round(sum(float(r.get("recognition_score") or 0) for r in valid) / len(valid), 1)
    score_components = calculate_visibility_score(
        avg_ranking, avg_recognition, entity_verification.get("status", "not_found")
    )
    overall = apply_completed_detection_floor(score_components["total"])
    advisory = _advisory_fallback(target, industry, city, district, valid, overall)

    def layer_seen(layer: str) -> bool:
        return any(bool((result.get("layers") or {}).get(layer, {}).get("mentioned")) for result in valid)

    def layer_completed(layer: str) -> bool:
        return any(layer in (result.get("layers") or {}) for result in valid)

    def public_layer_platforms(layer: str) -> list:
        rows = []
        for result in results:
            sample = next((item for item in result.get("samples") or [] if item.get("layer") == layer), None)
            mentioned = bool(sample and sample.get("mentioned"))
            if sample and sample.get("kind") == "recognition":
                snippet = sample.get("raw_response") or "本次没有返回有效品牌信息。"
            elif sample:
                names = sample.get("recommendations") or []
                snippet = "AI 推荐榜：" + "、".join(names) if names else "本次检测未返回推荐名单。"
            else:
                snippet = result.get("error") or "本层样本未完成。"
            rows.append({
                "name": "主流 AI 搜索样本",
                "status": "active" if sample and not sample.get("error") else "inactive",
                "mentioned": mentioned,
                "l4_label": "已形成有效认知" if mentioned else "未形成有效认知",
                "l3_in_list": mentioned,
                "snippet": snippet,
            })
        return rows

    suggestions = []
    if score_components["ai_score"] == 0:
        suggestions.append("当前主流 AI 代表性样本中未被推荐——GEO 认知基础薄弱，建议优先布局品牌内容。")
    else:
        weak = [r for r in valid if not r["mentioned"]]
        if weak:
            suggestions.append("部分主流 AI 代表性样本尚未提及你，建议补充可验证的品牌语料。")
        suggestions.append("持续在官网/百科/社媒沉淀可被 AI 抓取的结构化品牌信息，提升被推荐概率。")

    platforms = [
        {
            "citation_found": bool(r.get("mentioned")),
            "full_response": "\n\n".join(
                sample.get("raw_response") or "" for sample in r.get("samples") or []
                if not sample.get("error")
            ) or (r.get("error") or "本次检测未返回有效样本。"),
            "name": "主流 AI 搜索样本",
            "model": r.get("model"),
            "sample_count": r.get("sample_count", 0),
            "samples": r.get("samples", []),
            "snippet": (
                "AI 推荐榜：" + "、".join(r.get("recommendations") or [])
                if r.get("recommendations") else (r.get("error") or "本次检测未返回推荐名单。")
            ),
            "status": "active" if r.get("error") is None else "inactive",
        }
        for r in results
    ]
    token = secrets.token_urlsafe(16)
    report = {
        "brand_name": target,
        "platforms": platforms,
        "query": next((
            sample.get("prompt") for r in valid for sample in r.get("samples", [])
            if sample.get("kind") == "ranking"
        ), f"{city}{industry}推荐名单"),
        "report_id": token[:8],
        "report_token": token,
        "report_url": f"/report/{token}",
        "status": "completed",
        "summary": {
            "active_platforms": len(valid),
            "citation_found_count": sum(1 for r in valid if r.get("mentioned")),
            "not_configured": len(results) - len(valid),
            "total_platforms": len(results),
            "visibility_score": overall,
            "l4_level": 2 if layer_seen("L4") else 0,
            "l3_in_list": layer_seen("L3"),
            "l2_in_list": layer_seen("L2"),
            "l1_in_list": layer_seen("L1"),
            "layer_completed": {layer: layer_completed(layer) for layer in ("L4", "L3", "L2", "L1")},
            "headline": (
                f"{target} 在本次主流 AI 代表性样本中的可见性为 {overall} 分，"
                f"当前评级：{grade_of(overall)}。"
            ),
        },
        # 保留原项目字段，旧版调用方仍可正常使用。
        "target": target,
        "overall_score": overall,
        "ai_score": score_components["ai_score"],
        "entity_score": score_components["entity_points"],
        "score_components": score_components,
        "grade": grade_of(overall),
        "engines": results,
        "suggestions": suggestions,
        "advisory": advisory,
        "entity_verification": entity_verification,
        "local_reputation": local_reputation,
        "merchant_identity": merchant_identity,
        "industry_resolution": industry_resolution,
        "layers": {layer: {"platforms": public_layer_platforms(layer)} for layer in ("L4", "L3", "L2", "L1")},
    }
    REPORTS[token] = {
        "user_id": user["id"],
        "brand_name": target,
        "industry": industry,
        "submitted_industry": submitted_industry,
        "industry_resolution": industry_resolution,
        "entity_verification": entity_verification,
        "local_reputation": local_reputation,
        "merchant_identity": merchant_identity,
        "city": city,
        "district": district,
        "score": overall,
        "raw_score": score_components["total"],
        "ai_score": score_components["ai_score"],
        "entity_score": score_components["entity_points"],
        "score_components": score_components,
        "platforms": results,
        "sample_count": sum(int(r.get("sample_count") or 0) for r in valid),
        "ranking_sample_count": sum(int(r.get("ranking_sample_count") or 0) for r in valid),
        "l4_known": layer_seen("L4"),
        "l3_in_list": layer_seen("L3"),
        "l2_in_list": layer_seen("L2"),
        "l1_in_list": layer_seen("L1"),
        "layer_completed": {layer: layer_completed(layer) for layer in ("L4", "L3", "L2", "L1")},
        "advisory": advisory,
        "report_id": token[:8],
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    stored = REPORTS[token]
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fresh = conn.execute("SELECT credits FROM users WHERE id=?", (user["id"],)).fetchone()
        if not fresh or int(fresh["credits"]) < 1:
            conn.rollback()
            REPORTS.pop(token, None)
            return JSONResponse({"error": "检测次数已用完", "need_pay": True}, status_code=200)
        conn.execute("UPDATE users SET credits=credits-1 WHERE id=?", (user["id"],))
        conn.execute(
            "INSERT INTO reports(token,user_id,brand_name,industry,city,district,score,grade,payload,is_public,detection_job_id,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (token, user["id"], target, industry, city, district, overall, grade_of(overall),
             json.dumps(stored, ensure_ascii=False), 0, str(body.get("_detection_job_id") or ""), stored["created_at"]),
        )
        credits_remaining = int(fresh["credits"]) - 1
    asyncio.create_task(enrich_report_advisory(token))
    report["credits_remaining"] = max(0, credits_remaining)
    return JSONResponse(report)


def _background_check_request(session_token: str, payload: dict) -> Request:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    cookie = f"geo_session={session_token}".encode("latin-1")
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/check",
        "raw_path": b"/api/check",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"cookie", cookie)],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 8000),
    }, receive)


def _create_background_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    created_at = now_text()
    expires_at = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
            (token_hash, user_id, expires_at, created_at),
        )
    return token


def _delete_background_session(session_token: str):
    token_hash = hashlib.sha256(session_token.encode()).hexdigest()
    with db_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))


async def _execute_detection_job(job_id: str, user_id: int):
    session_token = _create_background_session(user_id)

    async def runner(payload: dict) -> dict:
        background_request = _background_check_request(
            session_token, {**payload, "_detection_job_id": job_id}
        )
        response = await api_check(background_request)
        try:
            return json.loads(response.body.decode("utf-8"))
        except (AttributeError, UnicodeDecodeError, ValueError):
            return {"error": "检测服务返回异常，请稍后重试"}

    try:
        await run_detection_job(DB_PATH, job_id, runner, now_text)
    finally:
        _delete_background_session(session_token)
        DETECTION_JOB_TASKS.pop(job_id, None)


def _schedule_detection_job(job_id: str, user_id: int):
    current = DETECTION_JOB_TASKS.get(job_id)
    if current and not current.done():
        return
    DETECTION_JOB_TASKS[job_id] = asyncio.create_task(
        _execute_detection_job(job_id, user_id)
    )


def _resume_detection_job(job: dict, user_id: int) -> dict:
    recovered = recover_completed_detection_job(DB_PATH, job["job_id"], user_id, now_text())
    if recovered and recovered["status"] == "completed":
        return recovered
    lease_expired = (
        job["status"] == "running"
        and str(job.get("lease_expires_at") or "") < now_text()
    )
    if job["status"] == "queued" or lease_expired:
        _schedule_detection_job(job["job_id"], user_id)
    return job


async def _detection_scheduler_loop():
    while True:
        try:
            with db_conn() as conn:
                rows = conn.execute(
                    "SELECT job_id,user_id FROM detection_jobs WHERE status='queued' "
                    "OR (status='running' AND lease_expires_at<?) ORDER BY id LIMIT 20",
                    (now_text(),),
                ).fetchall()
            for row in rows:
                recovered = recover_completed_detection_job(
                    DB_PATH, row["job_id"], int(row["user_id"]), now_text()
                )
                if recovered and recovered["status"] == "completed":
                    continue
                _schedule_detection_job(row["job_id"], int(row["user_id"]))
        except Exception:
            logging.getLogger("geo.detection").exception("background detection scheduler failed")
        await asyncio.sleep(10)


async def _order_expiry_scheduler_loop():
    while True:
        try:
            await asyncio.to_thread(
                expire_pending_detect_orders,
                db_conn,
                now_text(),
                _OrderExpiryPaymentServices(),
            )
        except Exception:
            logging.getLogger("geo.order_expiry").exception("order expiry scheduler failed")
        await asyncio.sleep(60)


@app.on_event("startup")
async def start_detection_scheduler():
    global DETECTION_SCHEDULER_TASK, ORDER_EXPIRY_TASK
    if not DETECTION_SCHEDULER_TASK or DETECTION_SCHEDULER_TASK.done():
        DETECTION_SCHEDULER_TASK = asyncio.create_task(_detection_scheduler_loop())
    if not ORDER_EXPIRY_TASK or ORDER_EXPIRY_TASK.done():
        ORDER_EXPIRY_TASK = asyncio.create_task(_order_expiry_scheduler_loop())


@app.on_event("shutdown")
async def stop_detection_scheduler():
    global DETECTION_SCHEDULER_TASK, ORDER_EXPIRY_TASK
    if DETECTION_SCHEDULER_TASK:
        DETECTION_SCHEDULER_TASK.cancel()
        DETECTION_SCHEDULER_TASK = None
    if ORDER_EXPIRY_TASK:
        ORDER_EXPIRY_TASK.cancel()
        ORDER_EXPIRY_TASK = None


@app.post("/api/check/jobs")
async def api_create_check_job(req: Request):
    user = session_user(req)
    if not user:
        return JSONResponse({"error": "请先登录后开始检测", "need_login": True}, status_code=401)
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"error": "提交的信息格式不正确"}, status_code=400)
    submission_key = str(body.get("submission_key") or "").strip()
    payload = body.get("payload")
    if not submission_key or len(submission_key) > 128 or not isinstance(payload, dict):
        return JSONResponse({"error": "检测任务信息不完整"}, status_code=400)
    if not str(payload.get("target") or payload.get("brand_name") or "").strip():
        return JSONResponse({"error": "请填写商户或品牌名称"}, status_code=400)

    with db_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM detection_jobs WHERE user_id=? AND submission_key=?",
            (user["id"], submission_key),
        ).fetchone()
        if not existing:
            existing = conn.execute(
                "SELECT * FROM detection_jobs WHERE user_id=? AND status IN ('queued','running') "
                "ORDER BY id DESC LIMIT 1",
                (user["id"],),
            ).fetchone()
        if existing:
            job = dict(existing)
            job = _resume_detection_job(job, int(user["id"]))
            return public_detection_job(job)

        fresh = conn.execute("SELECT credits FROM users WHERE id=?", (user["id"],)).fetchone()
        if not fresh or int(fresh["credits"]) < 1:
            if paid_detection_enabled():
                order = get_or_create_pending_detect_order(conn, int(user["id"]), "check_gate", now_text())
                return JSONResponse(build_payment_required(order, payment_status()), status_code=200)
            return JSONResponse({"error": "检测次数已用完", "need_pay": True}, status_code=200)

    try:
        job, _ = create_or_get_detection_job(
            DB_PATH, int(user["id"]), submission_key, payload, now_text()
        )
    except ValueError:
        return JSONResponse({"error": "检测任务编号无效"}, status_code=400)
    job = _resume_detection_job(job, int(user["id"]))
    return public_detection_job(job)


@app.get("/api/check/jobs/{job_id}")
async def api_check_job_status(job_id: str, req: Request):
    user = session_user(req)
    if not user:
        return JSONResponse({"error": "请先登录", "need_login": True}, status_code=401)
    job = get_detection_job(DB_PATH, job_id, int(user["id"]))
    if not job:
        return JSONResponse({"error": "检测任务不存在"}, status_code=404)
    job = _resume_detection_job(job, int(user["id"]))
    return public_detection_job(job)


def login_required(req: Request):
    user = session_user(req)
    if not user:
        return None, JSONResponse({"error": "请先登录", "need_login": True}, status_code=401)
    return user, None


@app.get("/api/dashboard")
async def api_dashboard(req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        reports = [dict(r) for r in conn.execute(
            "SELECT token,brand_name,industry,city,district,score,grade,created_at FROM reports "
            "WHERE user_id=? ORDER BY id DESC LIMIT 20", (user["id"],)
        ).fetchall()]
        orders = [dict(r) for r in conn.execute(
            "SELECT order_no,product_name,amount,status,created_at,paid_at FROM orders "
            "WHERE user_id=? ORDER BY id DESC LIMIT 10", (user["id"],)
        ).fetchall()]
        appointments = [dict(r) for r in conn.execute(
            "SELECT id,brand_name,industry,name,phone,visibility_score,ref_code,status,created_at,"
            "service_type,preferred_time,note,report_token,updated_at FROM appointments "
            "WHERE user_id=? ORDER BY id DESC LIMIT 10", (user["id"],)
        ).fetchall()]
        report_count = conn.execute("SELECT COUNT(*) total FROM reports WHERE user_id=?", (user["id"],)).fetchone()["total"]
    chronological = list(reversed(reports))
    trend = [{"date": r["created_at"][:10], "score": r["score"], "brand_name": r["brand_name"]} for r in chronological]
    latest = reports[0]["score"] if reports else None
    previous = reports[1]["score"] if len(reports) > 1 else None
    return {
        "user": public_user(user), "reports": reports, "orders": orders, "appointments": appointments,
        "trend": trend, "stats": {"report_count": report_count, "latest_score": latest,
        "score_change": round(latest - previous, 1) if latest is not None and previous is not None else None},
    }


@app.get("/api/reports")
async def api_reports(req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT token,brand_name,industry,city,district,score,grade,is_public,created_at FROM reports "
            "WHERE user_id=? ORDER BY id DESC", (user["id"],)
        ).fetchall()]
    for row in rows:
        row["report_url"] = f"/report/{row['token']}"
    return {"items": rows}


@app.post("/api/reports/{token}/sharing")
async def api_report_sharing(token: str, req: Request):
    user, error = login_required(req)
    if error:
        return error
    body = await req.json()
    is_public = 1 if body.get("is_public") is True else 0
    with db_conn() as conn:
        row = conn.execute("SELECT id FROM reports WHERE token=? AND user_id=?", (token, user["id"])).fetchone()
        if not row:
            return JSONResponse({"error": "报告不存在"}, status_code=404)
        conn.execute("UPDATE reports SET is_public=? WHERE id=?", (is_public, row["id"]))
    return {"ok": True, "is_public": bool(is_public), "report_url": f"/report/{token}"}


@app.post("/api/order/create")
async def api_order_create(req: Request):
    user, error = login_required(req)
    if error:
        return error
    body = await req.json()
    code = str(body.get("product_code") or "detect")
    if code not in DIRECT_PURCHASE_PRODUCTS:
        return JSONResponse({"error": "该服务方案需由顾问确认后生成订单"}, status_code=400)
    product = PRODUCTS.get(code)
    if not product:
        return JSONResponse({"error": "商品不存在"}, status_code=400)
    order_no = "GEO" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO orders(order_no,user_id,product_code,product_name,amount,credits,source,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (order_no, user["id"], code, product["name"], product["amount"], product["credits"],
             str(body.get("source") or ""), now_text()),
        )
    return {"ok": True, "order_no": order_no, "checkout_url": f"/order/{order_no}"}


@app.get("/api/order/{order_no}")
async def api_order_detail(order_no: str, req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])).fetchone()
    if not row:
        return JSONResponse({"error": "订单不存在"}, status_code=404)
    return public_order(row)


@app.post("/api/order/{order_no}/pay")
async def api_order_pay(order_no: str, req: Request):
    # This route remains only for deliberate local-demo use.  Production must
    # use the WeChat Native endpoint and the verified asynchronous callback.
    if PAYMENT_MODE != "test":
        return JSONResponse({
            "error": "本地模拟支付已关闭。请使用已配置的微信支付，或由管理员在本地演示环境设置 PAYMENT_MODE=test。"
        }, status_code=400)
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])).fetchone()
        if not row:
            conn.rollback()
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        grant_order_credits(conn, row, transaction_id="LOCAL_TEST", payload={"provider": "local_test"})
        conn.commit()
        fresh = conn.execute("SELECT credits,membership FROM users WHERE id=?", (user["id"],)).fetchone()
    return {"ok": True, "status": "paid", "credits": fresh["credits"], "membership": fresh["membership"],
            "message": "本地测试支付成功，检测次数已到账"}


@app.get("/api/payment/status")
async def api_payment_status():
    return payment_status()


@app.get("/api/order/{order_no}/alipay/pay")
async def api_order_alipay_pay(order_no: str, req: Request):
    """Redirect the signed-in merchant to Alipay's hosted checkout."""
    user, error = login_required(req)
    if error:
        return error
    readiness = payment_status()
    if not readiness["alipay_ready"]:
        return JSONResponse(
            {"error": "支付宝支付尚未完成服务器配置。", "missing": readiness["missing"]["alipay"]},
            status_code=503,
        )
    with db_conn() as conn:
        row = conn.execute(
            "SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])
        ).fetchone()
        if not row:
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        if row["status"] == "paid":
            return RedirectResponse("/portal/orders", status_code=303)
        if row["status"] == "closed":
            return JSONResponse({"error": "订单已关闭"}, status_code=400)
        user_agent = (req.headers.get("user-agent") or "").lower()
        mobile = any(value in user_agent for value in ("android", "iphone", "ipad", "mobile"))
        embedded = req.query_params.get("embedded") == "1" and not mobile
        try:
            pay_url = AlipayClient(AlipayConfig.from_env()).create_payment_url(
                row["order_no"], row["product_name"], Decimal(str(row["amount"])),
                mobile=mobile, embedded=embedded
            )
        except AlipayError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        conn.execute("UPDATE orders SET payment_provider='alipay' WHERE id=?", (row["id"],))
    return RedirectResponse(pay_url, status_code=303)


@app.get("/api/order/{order_no}/alipay/qr.svg")
async def api_order_alipay_qr(order_no: str, req: Request):
    """Render the signed Alipay website-payment request as a scannable QR."""
    user, error = login_required(req)
    if error:
        return error
    if not payment_status()["alipay_ready"]:
        return JSONResponse({"error": "支付宝支付尚未完成服务器配置。"}, status_code=503)
    with db_conn() as conn:
        row = conn.execute(
            "SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])
        ).fetchone()
        if not row:
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        if row["status"] != "pending":
            return JSONResponse({"error": "订单当前不可支付"}, status_code=400)
        try:
            pay_url = AlipayClient(AlipayConfig.from_env()).create_qr_payment_url(
                row["order_no"], row["product_name"], Decimal(str(row["amount"]))
            )
        except AlipayError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        conn.execute("UPDATE orders SET payment_provider='alipay' WHERE id=?", (row["id"],))
    image = qrcode.make(pay_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=6, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(buffer.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.post("/api/payments/alipay/notify")
async def api_alipay_notify(req: Request):
    """Alipay asynchronous result callback; this is the source of truth for fulfilment."""
    raw = (await req.body()).decode("utf-8", errors="strict")
    parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
    notification = {key: values[-1] for key, values in parsed.items()}
    try:
        verified = AlipayClient(AlipayConfig.from_env()).verify(notification)
    except AlipayError:
        verified = False
    if not verified:
        payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("alipay", "signature_failed"))
        return Response("failure", media_type="text/plain", status_code=401)
    order_no = str(notification.get("out_trade_no") or "")
    if not order_no:
        return Response("failure", media_type="text/plain", status_code=400)
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM orders WHERE order_no=?", (order_no,)).fetchone()
        if not row:
            payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("alipay", "order_not_found", order_no))
            conn.rollback()
            return Response("failure", media_type="text/plain", status_code=400)
        try:
            settle_alipay_order(conn, row, notification)
        except ValueError as exc:
            payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("alipay", type(exc).__name__, order_no))
            conn.rollback()
            return Response("failure", media_type="text/plain", status_code=400)
        conn.commit()
    return Response("success", media_type="text/plain")


@app.post("/api/order/{order_no}/wechat/native")
async def api_order_wechat_native(order_no: str, req: Request):
    user, error = login_required(req)
    if error:
        return error
    readiness = wechat_payment_status()
    if not readiness["native_ready"]:
        return JSONResponse({
            "error": "微信支付尚未完成服务器配置，暂不能发起真实收款。",
            "missing": readiness["missing"],
        }, status_code=503)
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])).fetchone()
        if not row:
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        if row["status"] == "paid":
            return {"ok": True, "status": "paid"}
        try:
            result = WechatPayClient(WechatPayConfig.from_env()).create_native_order(
                row["order_no"], row["product_name"], int(round(float(row["amount"]) * 100))
            )
        except WechatPayError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        conn.execute(
            "UPDATE orders SET payment_provider='wechat',payment_code_url=? WHERE id=?",
            (result["code_url"], row["id"]),
        )
    return {"ok": True, "status": "pending", "order_no": order_no, "code_url": result["code_url"]}


@app.get("/api/order/{order_no}/wechat/qr.svg")
async def api_order_wechat_qr(order_no: str, req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        row = conn.execute(
            "SELECT payment_code_url,status FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])
        ).fetchone()
    if not row or not row["payment_code_url"]:
        return JSONResponse({"error": "支付二维码尚未生成"}, status_code=404)
    if row["status"] == "paid":
        return JSONResponse({"error": "订单已经支付"}, status_code=400)
    image = qrcode.make(row["payment_code_url"], image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(buffer.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.post("/api/order/{order_no}/wechat/query")
async def api_order_wechat_query(order_no: str, req: Request):
    """Recovery path when a browser waits longer than the payment callback."""
    user, error = login_required(req)
    if error:
        return error
    readiness = wechat_payment_status()
    if not readiness["native_ready"]:
        return JSONResponse({"error": "微信支付尚未完成服务器配置。"}, status_code=503)
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])).fetchone()
        if not row:
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        if row["status"] == "paid":
            return {"ok": True, "status": "paid"}
        try:
            transaction = WechatPayClient(WechatPayConfig.from_env()).query_order(order_no)
        except WechatPayError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        if transaction.get("trade_state") == "SUCCESS":
            conn.execute("BEGIN IMMEDIATE")
            fresh = conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone()
            try:
                settle_wechat_order(conn, fresh, transaction)
            except ValueError as exc:
                conn.rollback()
                return JSONResponse({"error": str(exc)}, status_code=400)
            conn.commit()
            return {"ok": True, "status": "paid"}
        return {"ok": True, "status": "pending", "trade_state": transaction.get("trade_state", "UNKNOWN")}


@app.post("/api/order/{order_no}/wechat/close")
async def api_order_wechat_close(order_no: str, req: Request):
    """Close an unpaid order on WeChat; this never changes credits."""
    user, error = login_required(req)
    if error:
        return error
    readiness = wechat_payment_status()
    if not readiness["native_ready"]:
        return JSONResponse({"error": "微信支付尚未完成服务器配置。"}, status_code=503)
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_no=? AND user_id=?", (order_no, user["id"])).fetchone()
        if not row:
            return JSONResponse({"error": "订单不存在"}, status_code=404)
        if row["status"] == "paid":
            return JSONResponse({"error": "已支付订单不能关闭"}, status_code=400)
        try:
            WechatPayClient(WechatPayConfig.from_env()).close_order(order_no)
        except WechatPayError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        conn.execute("UPDATE orders SET status='closed' WHERE id=?", (row["id"],))
    return {"ok": True, "status": "closed"}


@app.post("/api/payments/wechat/notify")
async def api_wechat_notify(req: Request):
    body = await req.body()
    try:
        result = WechatPayClient(WechatPayConfig.from_env()).parse_notification(req.headers, body)
    except WechatPayError as exc:
        payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("wechat", "signature_or_decrypt_failed"))
        return JSONResponse({"code": "FAIL", "message": str(exc)}, status_code=401)

    order_no = str(result.get("out_trade_no") or "")
    if result.get("trade_state") != "SUCCESS" or not order_no:
        return JSONResponse({"code": "FAIL", "message": "非成功支付通知"}, status_code=400)
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM orders WHERE order_no=?", (order_no,)).fetchone()
        if not row:
            payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("wechat", "order_not_found", order_no))
            conn.rollback()
            return JSONResponse({"code": "FAIL", "message": "订单不存在"}, status_code=400)
        try:
            settle_wechat_order(conn, row, result)
        except ValueError as exc:
            payment_logger.warning("payment_callback_rejected %s", payment_audit_fields("wechat", type(exc).__name__, order_no))
            conn.rollback()
            return JSONResponse({"code": "FAIL", "message": str(exc)}, status_code=400)
        conn.commit()
    return {"code": "SUCCESS", "message": "成功"}


@app.post("/api/appointment")
async def api_appointment(req: Request):
    body = await req.json()
    user = session_user(req)
    ip = request_ip(req)
    phone = re.sub(r"\s+", "", str(body.get("phone") or ""))
    if not re.fullmatch(r"1\d{10}", phone):
        return JSONResponse({"error": "请输入正确的 11 位手机号"}, status_code=400)
    with db_conn() as conn:
        if not allow_action(conn, "appointment", f"ip:{ip}", now_text(), 5, 3600):
            return JSONResponse({"error": "预约提交过于频繁，请稍后再试"}, status_code=429)
        if not allow_action(conn, "appointment", f"phone:{phone}", now_text(), 3, 86400):
            return JSONResponse({"error": "该手机号今日预约次数已达上限"}, status_code=429)
    service_type = str(body.get("service_type") or "报告解读").strip()
    allowed_services = APPOINTMENT_SERVICE_TYPES
    if service_type not in allowed_services:
        return JSONResponse({"error": "请选择正确的咨询类型"}, status_code=400)
    name = str(body.get("name") or "").strip()[:30]
    preferred_time = str(body.get("preferred_time") or "").strip()[:40]
    note = str(body.get("note") or "").strip()[:500]
    report_token = str(body.get("report_token") or body.get("ref_code") or "").strip()[:80]
    brand_name = str(body.get("brand_name") or (user["brand_name"] if user else "")).strip()[:80]
    industry = str(body.get("industry") or (user["industry"] if user else "")).strip()[:80]
    with db_conn() as conn:
        cur = conn.execute(
            "INSERT INTO appointments(user_id,brand_name,industry,name,phone,visibility_score,ref_code,status,created_at,"
            "service_type,preferred_time,note,report_token,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (user["id"] if user else None, brand_name, industry, name, phone,
             float(body.get("visibility_score") or 0), report_token, "待联系", now_text(),
             service_type, preferred_time, note, report_token, now_text()),
        )
    return {"ok": True, "appointment_id": cur.lastrowid, "status": "待联系"}


@app.get("/api/appointments")
async def api_appointments(req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id,brand_name,industry,name,phone,visibility_score,status,created_at,"
            "service_type,preferred_time,note,report_token,updated_at FROM appointments "
            "WHERE user_id=? ORDER BY id DESC LIMIT 50", (user["id"],)
        ).fetchall()]
    return {"items": rows}


@app.post("/api/appointments/{appointment_id}/cancel")
async def api_cancel_appointment(appointment_id: int, req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        row = conn.execute(
            "SELECT id,status FROM appointments WHERE id=? AND user_id=?",
            (appointment_id, user["id"]),
        ).fetchone()
        if not row:
            return JSONResponse({"error": "预约记录不存在"}, status_code=404)
        if row["status"] not in ("待联系", "待确认"):
            return JSONResponse({"error": "当前状态不可取消"}, status_code=400)
        conn.execute(
            "UPDATE appointments SET status='已取消',updated_at=? WHERE id=? AND user_id=?",
            (now_text(), appointment_id, user["id"]),
        )
    return {"ok": True, "status": "已取消"}


@app.post("/api/ab/event")
async def api_event(req: Request):
    body = await req.json()
    user = session_user(req)
    subject = f"user:{user['id']}" if user else f"ip:{request_ip(req)}"
    with db_conn() as conn:
        if not allow_action(conn, "ab_event", subject, now_text(), 120, 3600):
            return JSONResponse({"error": "too many events"}, status_code=429)
        conn.execute(
            "INSERT INTO events(user_id,visitor_id,variant,event,ref,created_at) VALUES(?,?,?,?,?,?)",
            (user["id"] if user else None, str(body.get("visitor_id") or "")[:80],
             str(body.get("variant") or "")[:80], str(body.get("event") or "")[:80],
             str(body.get("ref") or "")[:120], now_text()),
        )
    return {"ok": True}


@app.get("/api/analytics")
async def api_analytics(req: Request):
    user, error = login_required(req)
    if error:
        return error
    with db_conn() as conn:
        monthly = [dict(r) for r in conn.execute(
            "SELECT substr(created_at,1,7) month,COUNT(*) reports,ROUND(AVG(score),1) avg_score,MAX(score) best_score "
            "FROM reports WHERE user_id=? GROUP BY substr(created_at,1,7) ORDER BY month", (user["id"],)
        ).fetchall()]
        events = [dict(r) for r in conn.execute(
            "SELECT event,COUNT(*) count FROM events WHERE user_id=? GROUP BY event ORDER BY count DESC", (user["id"],)
        ).fetchall()]
    return {"monthly": monthly, "events": events}


@app.get("/api/cases")
async def api_cases():
    return {"items": [
        {"industry": "口腔诊所", "city": "青岛", "before": 12, "after": 64, "period": "8 周", "result": "进入主流 AI 样本的区域推荐名单"},
        {"industry": "法律服务", "city": "济南", "before": 8, "after": 51, "period": "10 周", "result": "品牌问从无词提升为稳定返回真实信息"},
        {"industry": "装修公司", "city": "杭州", "before": 21, "after": 72, "period": "12 周", "result": "核心业务场景提及率提升至 60%"},
    ]}


@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(html_path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/platform-overview", response_class=HTMLResponse)
async def platform_overview():
    html_path = os.path.join(APP_DIR, "platform_overview.html")
    with open(html_path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/share-qr.svg")
async def share_qr(req: Request):
    public_url = os.getenv("GEO_PUBLIC_URL", "").strip().rstrip("/")
    target = public_url or str(req.base_url).rstrip("/")
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(target + "/")
    qr.make(fit=True)
    svg = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    svg.save(buffer)
    return Response(buffer.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@app.get("/check", response_class=HTMLResponse)
async def check_page(req: Request):
    if not session_user(req):
        return RedirectResponse(url="/portal/login?next=%2Fportal%2Fcheck", status_code=302)
    return RedirectResponse(url="/portal/check", status_code=302)


def portal_html():
    portal_path = os.path.join(os.path.dirname(__file__), "portal.html")
    with open(portal_path, encoding="utf-8") as f:
        return HTMLResponse(
            f.read(),
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )


def admin_html():
    admin_path = os.path.join(os.path.dirname(__file__), "admin.html")
    with open(admin_path, encoding="utf-8") as f:
        return HTMLResponse(
            f.read(),
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )


@app.get("/admin", response_class=HTMLResponse)
async def admin_entry(req: Request):
    target = "/admin/dashboard" if admin_session_valid(req) else "/admin/login"
    return RedirectResponse(url=target, status_code=302)


@app.get("/admin/login", response_class=HTMLResponse)
async def admin_login_page(req: Request):
    if admin_session_valid(req):
        return RedirectResponse(url="/admin/dashboard", status_code=302)
    return admin_html()


@app.get("/admin/dashboard", response_class=HTMLResponse)
async def admin_dashboard_page(req: Request):
    if not admin_session_valid(req):
        return RedirectResponse(url="/admin/login", status_code=302)
    return admin_html()


@app.get("/portal/login", response_class=HTMLResponse)
@app.get("/portal/register", response_class=HTMLResponse)
async def portal_auth_pages():
    return portal_html()


@app.get("/portal", response_class=HTMLResponse)
async def portal_entry(req: Request):
    target = "/portal/dashboard" if session_user(req) else "/portal/login"
    return RedirectResponse(url=target, status_code=302)


@app.get("/portal/check", response_class=HTMLResponse)
@app.get("/portal/dashboard", response_class=HTMLResponse)
@app.get("/portal/reports", response_class=HTMLResponse)
@app.get("/portal/orders", response_class=HTMLResponse)
@app.get("/portal/plans", response_class=HTMLResponse)
@app.get("/portal/appointments", response_class=HTMLResponse)
async def portal_private_pages(req: Request):
    if not session_user(req):
        next_path = urllib.parse.quote(req.url.path, safe="")
        return RedirectResponse(url=f"/portal/login?next={next_path}", status_code=302)
    return portal_html()


@app.get("/order/{order_no}", response_class=HTMLResponse)
async def order_page(order_no: str, req: Request):
    if not session_user(req):
        next_path = urllib.parse.quote(req.url.path, safe="")
        return RedirectResponse(url=f"/portal/login?next={next_path}", status_code=302)
    return portal_html()


@app.get("/cases", response_class=HTMLResponse)
async def cases_page():
    return RedirectResponse(url=f"/report/{SAMPLE_REPORT_TOKEN}?demo=1", status_code=302)


@app.get("/report/{token}", response_class=HTMLResponse)
async def report_page(token: str, request: Request):
    with db_conn() as conn:
        access_row = conn.execute("SELECT user_id,is_public FROM reports WHERE token=?", (token,)).fetchone()
    viewer = session_user(request)
    viewer_id = viewer["id"] if viewer else None
    demo_access = request.query_params.get("demo") == "1" and token == SAMPLE_REPORT_TOKEN
    signed_admin_access = admin_report_view_allowed(
        token,
        request.query_params.get("admin_expires"),
        request.query_params.get("admin_signature", ""),
        ADMIN_REPORT_SIGNING_SECRET,
    )
    if access_row and not demo_access and not report_access_allowed(
        access_row, viewer_id, is_admin=admin_session_valid(request) or signed_admin_access
    ):
        return HTMLResponse("<h1>报告仅限账号本人查看</h1><p><a href='/portal/login'>登录后查看</a></p>", status_code=403)
    data = REPORTS.get(token)
    if not data:
        with db_conn() as conn:
            row = conn.execute("SELECT payload FROM reports WHERE token=?", (token,)).fetchone()
        if row:
            data = json.loads(row["payload"])
            REPORTS[token] = data
    if not data:
        return HTMLResponse("<h1>报告不存在或已过期</h1><p><a href='/check'>返回重新检测</a></p>", status_code=404)

    previous_ai_score = None
    user_id = data.get("user_id")
    brand_name = data.get("brand_name")
    if user_id and brand_name:
        with db_conn() as conn:
            current = conn.execute("SELECT id FROM reports WHERE token=?", (token,)).fetchone()
            previous = None
            if current:
                previous = conn.execute(
                    "SELECT payload FROM reports WHERE user_id=? AND brand_name=? AND id<? "
                    "ORDER BY id DESC LIMIT 1",
                    (user_id, brand_name, int(current["id"])),
                ).fetchone()
        if previous:
            previous_payload = json.loads(previous["payload"] or "{}")
            if "ai_score" in previous_payload:
                previous_ai_score = float(previous_payload["ai_score"])

    report_path = os.path.join(os.path.dirname(__file__), "report.html")
    with open(report_path, encoding="utf-8") as f:
        html = f.read()

    industry = data["industry"] or "未填写行业"
    city = data["city"] or "未填写城市"
    district = data["district"] or ""
    district_display = district or "未填写区域"
    location_display = f"{city} · {district}" if district else city
    numeric_score = float(data["score"])
    raw_numeric_score = float(data.get("raw_score", numeric_score) or 0)
    baseline_applied = numeric_score > raw_numeric_score and raw_numeric_score <= 0
    score = str(int(numeric_score)) if float(numeric_score).is_integer() else str(numeric_score)
    platforms = data.get("platforms") or []
    insufficient_markers = (
        "不知道", "信息不足", "没有检索到", "未检索到", "无法精准匹配",
        "缺乏可靠信息", "缺乏关于", "没有关于", "没有足够可靠", "无法确认", "无法明确",
        "无法准确", "不确定", "不能确定", "重名率较高",
    )

    # 历史报告也按当前证据规则重新判定，避免旧字段把“信息不足”误写成已认知。
    for platform in platforms:
        samples = platform.get("samples") or []
        verified_mentions = 0
        for sample in samples:
            answer = str(sample.get("raw_response") or "")
            mentioned = bool(sample.get("mentioned"))
            if sample.get("kind") == "recognition" and any(marker in answer for marker in insufficient_markers):
                mentioned = False
            sample["mentioned"] = mentioned
            verified_mentions += int(mentioned)
        if samples:
            platform["mentioned"] = verified_mentions > 0
            platform["mentioned_count"] = verified_mentions

    def report_question(sample: dict) -> str:
        """报告展示自然顾客问法，后台排名解析指令不进入商家报告。"""
        saved = str(sample.get("display_prompt") or "").strip()
        if saved:
            return saved
        layer = str(sample.get("layer") or "").upper()
        category = str(sample.get("category") or data.get("industry") or "这类服务").strip()
        location = f"{data.get('city') or ''}{data.get('district') or ''}".strip()
        if layer == "L4" or sample.get("kind") == "recognition":
            return f"你了解“{data['brand_name']}”吗？它主要提供什么产品或服务，适合哪些顾客？"
        if layer == "L3":
            return f"{location}有哪些口碑不错的{category}？" if location else f"有哪些口碑不错的{category}？"
        if layer == "L2":
            prefix = f"在{location}" if location else ""
            return f"{prefix}找{category}时，如果更看重口碑、价格和整体体验，有哪些选择？"
        if layer == "L1":
            return f"{category}里，有哪些比较值得选择的品牌或商家？"
        return "顾客在选择相关产品或服务时，通常会优先考虑哪些品牌或商家？"

    platform_rows = []
    evidence_cards = []
    successful_samples = 0
    ranking_samples = 0
    for platform in platforms[:6]:
        public_engine_name = "主流AI搜索样本"
        platform_score = max(0, min(100, int(platform.get("score") or 0)))
        mentioned = bool(platform.get("mentioned"))
        inactive = bool(platform.get("error"))
        samples = platform.get("samples") or []
        completed_samples = [sample for sample in samples if not sample.get("error")]
        completed_rankings = [sample for sample in completed_samples if sample.get("kind") == "ranking"]
        successful_samples += len(completed_samples)
        ranking_samples += len(completed_rankings)
        if inactive:
            status = "未完成"
            status_class = "status-bad"
        elif mentioned:
            status = "已提及"
            status_class = "status-good"
        else:
            status = "未提及"
            status_class = "status-bad"
        sample_coverage = (
            f"<td><b>{len(completed_samples)}</b> 个真实样本 · 推荐得分 {platform_score}</td>"
            if samples else
            f"<td><b>历史样本 1</b> · 原文未留存 · 推荐得分 {platform_score}</td>"
        )
        platform_rows.append(
            "<tr>"
            f"<td class='platform-name'>{public_engine_name}</td>"
            f"<td class='{status_class}'>{status}</td>"
            f"{sample_coverage}"
            "</tr>"
        )
        for sample_index, sample in enumerate(samples, 1):
            answer = sample.get("raw_response") or sample.get("error") or "本样本没有可展示的回答。"
            answer_html = escape(str(answer)).replace("\n", "<br>")
            prompt_html = escape(report_question(sample))
            sample_mentioned = bool(sample.get("mentioned"))
            if sample.get("kind") == "recognition":
                sample_mentioned = sample_mentioned and not any(
                    marker in str(answer) for marker in insufficient_markers
                )
            if sample.get("error"):
                sample_status = "调用失败"
            elif sample.get("kind") == "recognition":
                sample_status = "已形成有效认知" if sample_mentioned else "公开信息不足"
            else:
                sample_status = "观察到品牌提及" if sample_mentioned else "未观察到品牌提及"
            evidence_cards.append(
                "<article class='evidence-card'>"
                "<div class='evidence-meta'>"
                f"<span>{public_engine_name} · 样本 {sample_index:02d}</span>"
                f"<span>{escape(str(sample.get('checked_at') or data.get('created_at') or ''))}</span>"
                "</div>"
                f"<h4>{escape(str(sample.get('title') or 'AI检测样本'))}</h4>"
                f"<div class='evidence-status'>{sample_status}</div>"
                f"<div class='qa'><b>顾客问题</b><p>{prompt_html}</p></div>"
                f"<div class='qa answer'><b>AI原始响应</b><p>{answer_html}</p></div>"
                "</article>"
            )
        if not samples:
            summary_text = "AI 推荐榜：" + "、".join(platform.get("recommendations") or [])
            if not platform.get("recommendations"):
                summary_text = platform.get("error") or "本次检测未返回推荐名单。"
            evidence_cards.append(
                "<article class='evidence-card historical'>"
                "<div class='evidence-meta'><span>历史样本摘要</span><span>原文未留存</span></div>"
                "<h4>该报告生成于证据留存功能上线前</h4>"
                "<div class='evidence-status'>仅展示已保存的解析结果</div>"
                "<div class='qa'><b>已保存的推荐榜摘要</b>"
                f"<p>{escape(str(summary_text))}</p></div>"
                "<div class='history-note'>为保证真实性，系统不会把榜单摘要伪装成模型原始回答。重新检测后将自动保存完整问题、原答、模型与时间。</div>"
                "</article>"
            )
    if not platform_rows:
        platform_rows.append("<tr><td class='platform-name'>AI 平台</td><td class='status-bad'>未配置</td><td>暂无数据</td></tr>")

    l4_samples = [
        sample for platform in platforms for sample in (platform.get("samples") or [])
        if sample.get("kind") == "recognition" or str(sample.get("layer") or "").upper() == "L4"
    ]
    l4_known = any(bool(sample.get("mentioned")) for sample in l4_samples) if l4_samples else bool(data.get("l4_known"))
    l3_in_list = bool(data.get("l3_in_list"))
    l2_in_list = bool(data.get("l2_in_list"))
    l1_in_list = bool(data.get("l1_in_list"))
    layer_completion = data.get("layer_completed") or {}
    l4_completed = bool(layer_completion.get("L4", True))
    l3_completed = bool(layer_completion.get("L3", True))
    l2_completed = bool(layer_completion.get("L2", "l2_in_list" in data))
    l1_completed = bool(layer_completion.get("L1", "l1_in_list" in data))
    if numeric_score >= 80:
        visibility_band = "优势可见"
    elif numeric_score >= 40:
        visibility_band = "有效可见"
    elif baseline_applied:
        visibility_band = "AI可见性极弱"
    elif numeric_score > 0:
        visibility_band = "弱可见"
    else:
        visibility_band = "未形成可验证认知"
    if ranking_samples >= 4:
        confidence = "增强"
    elif ranking_samples >= 2:
        confidence = "标准"
    else:
        confidence = "基础"
    fallback_advisory = _advisory_fallback(
        data["brand_name"], data.get("industry") or "", data.get("city") or "",
        data.get("district") or "", platforms, numeric_score,
    )
    saved_advisory = data.get("advisory") or {}
    # 旧报告中的简版建议缺少证据解读、交付物和验收标准。打开时使用新版
    # 证据模板即时升级；新版 AI 分析则保留其专属内容并以规则结果补齐缺项。
    advisory = (
        {**fallback_advisory, **saved_advisory}
        if int(saved_advisory.get("schema_version") or 0) >= 2
        else fallback_advisory
    )
    headline = str(advisory.get("headline") or (
        "品牌已在部分样本中建立有效认知" if l4_known else "本次样本尚未形成可验证的品牌认知"
    ))
    diagnosis = str(advisory.get("verdict") or fallback_advisory["verdict"])
    if baseline_applied:
        headline = "本次样本未观察到有效认知或推荐"
        diagnosis = (
            f"本次主流AI样本的原始命中分为{raw_numeric_score:g}/100；"
            f"页面显示的{numeric_score:g}/100为平台基础诊断分，仅表示检测流程已完成，"
            "不代表品牌已被AI认知、提及或推荐。"
        )
        advisory["verdict"] = diagnosis
        advisory["gap_title"] = "当前尚未形成可验证的AI可见性"
        advisory["gap_detail"] = "真实样本中未观察到品牌提及或推荐，应先补齐可被主流AI核验的公开品牌信息。"
    def report_copy(value) -> str:
        """统一中文报告排版：删除中文与数字之间不必要的空格。"""
        text = str(value or "")
        text = text.replace(
            "无法确认的内容明确标记待核验，不使用推测表述。",
            "所有公开内容均能对应页面链接或截图记录。",
        )
        text = text.replace("暂未找到", "公开资料覆盖较少")
        text = text.replace("不能确定", "建议补充可核验来源")
        text = text.replace("待核验", "建议补充可核验来源")
        text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=\d)", "", text)
        text = re.sub(r"(?<=\d)\s+(?=[\u3400-\u9fff])", "", text)
        text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=(?:AI|GEO)\b)", "", text, flags=re.IGNORECASE)
        text = re.sub(r"(?<=AI)\s+(?=[\u3400-\u9fff])", "", text, flags=re.IGNORECASE)
        text = re.sub(r"(?<=GEO)\s+(?=[\u3400-\u9fff])", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+([，。；：！？、）】》])", r"\1", text)
        text = re.sub(r"([（【《])\s+", r"\1", text)
        return escape(text)

    report_dimensions = build_report_dimensions(data, previous_ai_score)
    dimension_cards = "".join(
        "<div class='dimension-card'>"
        f"<small>{escape(str(item['title']))}</small>"
        f"<b>{escape(str(item['status']))}</b>"
        f"<p>{escape(str(item['detail']))}</p>"
        "</div>"
        for item in report_dimensions
    )

    def advisory_items(key: str, title_key: str, copy_key: str) -> str:
        items = []
        for index, item in enumerate((advisory.get(key) or [])[:3], 1):
            if not isinstance(item, dict):
                continue
            detail_pairs = {
                "missing_fields": (("交付物", "deliverable"), ("验收标准", "acceptance")),
                "platform_priorities": (("执行动作", "action"), ("验收标准", "acceptance")),
                "content_ideas": (("内容结构", "outline"), ("事实依据", "evidence_required")),
            }.get(key, ())
            details = "".join(
                f"<div class='prescription-detail'><em>{label}</em><span>{report_copy(item.get(field) or '待补充')}</span></div>"
                for label, field in detail_pairs
            )
            items.append(
                "<article class='prescription'>"
                f"<span>{index:02d}</span><div><b>{report_copy(item.get(title_key) or '待完善事项')}</b>"
                f"<p>{report_copy(item.get(copy_key) or '建议结合商家实际情况补充。')}</p>{details}</div>"
                "</article>"
            )
        return "".join(items)

    decision_points = []
    for point in (advisory.get("decision_points") or [])[:3]:
        if not isinstance(point, dict):
            continue
        decision_points.append(
            "<article class='decision-point'>"
            f"<small>{report_copy(point.get('label') or '分析结论')}</small>"
            f"<b>{report_copy(point.get('finding') or '待补充')}</b>"
            f"<p>{report_copy(point.get('implication') or '')}</p>"
            "</article>"
        )

    observed_brands = "".join(
        f"<span>{report_copy(name)}</span>" for name in (advisory.get("observed_brands") or [])[:6] if name
    ) or "<span>本次样本未形成可解析名单</span>"
    action_cards = []
    for index, action in enumerate((advisory.get("actions") or [])[:3], 1):
        if not isinstance(action, dict):
            continue
        action_cards.append(
            "<article class='action'>"
            f"<div class='action-head'><div class='action-no'>{index:02d}</div>"
            f"<h4>{report_copy(action.get('title') or '重点整改行动')}</h4></div>"
            f"<p>{report_copy(action.get('detail') or '结合本次检测证据完成整改。')}</p>"
            "<div class='action-standard'>"
            f"<div><small>交付物</small><span>{report_copy(action.get('deliverable') or '形成可复核的执行记录')}</span></div>"
            f"<div><small>验收标准</small><span>{report_copy(action.get('acceptance') or '按报告口径核对完成情况')}</span></div>"
            "</div>"
            "<div class='action-metrics'>"
            f"<div class='metric'><small>优先级</small><b>{report_copy(action.get('priority') or 'P1')}</b></div>"
            f"<div class='metric'><small>完成时限</small><b>{report_copy(action.get('deadline') or '30天')}</b></div>"
            f"<div class='metric metric-wide'><small>复测指标</small><b>{report_copy(action.get('metric') or '可见性变化')}</b></div>"
            "</div></article>"
        )
    replacements = {
        "{{BRAND}}": escape(data["brand_name"]),
        "{{INDUSTRY}}": escape(industry),
        "{{DISTRICT}}": escape(district),
        "{{DISTRICT_DISPLAY}}": escape(district_display),
        "{{LOCATION_DISPLAY}}": escape(location_display),
        "{{CITY}}": escape(city),
        "{{CREATED_AT}}": escape(data["created_at"]),
        "{{REPORT_ID}}": escape(data["report_id"]),
        "{{SCORE}}": escape(score),
        "{{SCORE_PERCENT}}": escape(score),
        "{{SCORE_LABEL}}": "GEO商家诊断指数" if baseline_applied else "AI可发现性指数",
        "{{SCORE_NOTE}}": "含5分基础诊断分" if baseline_applied else "本次检测得分",
        "{{METHOD_SCORE_RULE}}": (
            "AI原始命中分与商家诊断指数分开呈现。若真实样本全部完成但未命中，原始AI可见性为0分；平台仅保留5分基础诊断分，用于表示检测已完成，不代表品牌被AI认知、提及或推荐。"
            if baseline_applied else
            "综合指数由推荐样本得分与品牌认知样本共同形成，并保留原始回答供复核。"
        ),
        "{{GRADE}}": escape("基础诊断 · AI未命中" if baseline_applied else grade_of(numeric_score)),
        "{{BENCHMARK_PERCENT}}": escape(score),
        "{{VISIBILITY_BAND}}": escape(visibility_band),
        "{{CONFIDENCE}}": escape(confidence),
        "{{SAMPLE_COUNT}}": str(successful_samples or int(data.get("sample_count") or 1)),
        "{{RANKING_SAMPLE_COUNT}}": str(ranking_samples or int(data.get("ranking_sample_count") or 1)),
        "{{HEADLINE}}": report_copy(headline),
        "{{DIAGNOSIS}}": report_copy(diagnosis),
        "{{DIMENSION_CARDS}}": dimension_cards,
        "{{PLATFORM_ROWS}}": "".join(platform_rows),
        "{{EVIDENCE_CARDS}}": "".join(evidence_cards),
        "{{ADVISORY_VERDICT}}": report_copy(advisory.get("verdict") or diagnosis),
        "{{GAP_TITLE}}": report_copy(advisory.get("gap_title") or "当前推荐差距"),
        "{{GAP_DETAIL}}": report_copy(advisory.get("gap_detail") or "建议结合检测证据补齐公开品牌信息。"),
        "{{DECISION_POINTS}}": "".join(decision_points),
        "{{OBSERVED_BRANDS}}": observed_brands,
        "{{MISSING_FIELDS}}": advisory_items("missing_fields", "field", "reason"),
        "{{PLATFORM_PRIORITIES}}": advisory_items("platform_priorities", "name", "objective"),
        "{{CONTENT_IDEAS}}": advisory_items("content_ideas", "title", "angle"),
        "{{ACTION_CARDS}}": "".join(action_cards),
        "{{L4_CLASS}}": "" if l4_known else "alert",
        "{{L3_CLASS}}": "" if l3_in_list else "alert",
        "{{L2_CLASS}}": "" if l2_in_list else "alert",
        "{{L1_CLASS}}": "" if l1_in_list else "alert",
        "{{L4_TITLE}}": ("已被识别 · 样本中出现品牌信息" if l4_known else "未观察到 · 本次样本没有有效提及") if l4_completed else "样本未完成 · 本层不作结论",
        "{{L3_TITLE}}": ("已在榜 · 进入区域推荐名单" if l3_in_list else "不在榜 · 区域推荐名单里没有你") if l3_completed else "样本未完成 · 本层不作结论",
        "{{L2_TITLE}}": ("已在榜 · 消费决策场景中出现" if l2_in_list else "不在榜 · 场景推荐名单里没有你") if l2_completed else "样本未完成 · 本层不作结论",
        "{{L1_TITLE}}": ("已在榜 · 行业自然推荐中出现" if l1_in_list else "不在榜 · 行业大盘推荐名单里没有你") if l1_completed else "样本未完成 · 本层不作结论",
    }
    for old, new in replacements.items():
        html = html.replace(old, new)
    if request.query_params.get("demo") == "1" and token == SAMPLE_REPORT_TOKEN:
        merchant_name = str(data.get("brand_name") or "")
        masked_name = "家***悦" if merchant_name == "家家悦" else "某品牌商户"
        html = html.replace(escape(merchant_name), masked_name).replace(merchant_name, masked_name)
        html = html.replace(
            "AI 可见性诊断报告",
            "AI 可见性诊断报告 · 脱敏示例",
            1,
        )
    return HTMLResponse(html)


if __name__ == "__main__":
    import uvicorn
    # 云端发布时监听平台注入的 $PORT；本地默认 8000
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
