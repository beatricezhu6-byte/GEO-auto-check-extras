"""Public response filtering and lightweight abuse controls."""

import hashlib
import hmac
import time

from order_expiry import order_expires_at


ORDER_PUBLIC_FIELDS = (
    "order_no", "product_code", "product_name", "amount", "credits", "status",
    "payment_provider", "created_at", "paid_at",
)

APPOINTMENT_SERVICE_TYPES = {"报告解读", "优化路径咨询", "长期复检规划", "矩阵系统开通"}


def public_order(row) -> dict:
    result = {name: row[name] for name in ORDER_PUBLIC_FIELDS if name in row.keys()}
    if result.get("product_code") == "detect":
        result["expires_at"] = order_expires_at(result.get("created_at", ""))
    return result


def csv_safe(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def password_registration_error(password: str) -> str:
    if len(password) < 8:
        return "密码至少需要 8 位"
    if len(password) > 72:
        return "密码不能超过 72 位"
    return ""


def report_access_allowed(report, user_id, is_admin: bool = False) -> bool:
    return bool(is_admin) or bool(report["is_public"]) or (
        user_id is not None and int(report["user_id"]) == int(user_id)
    )


def sign_admin_report_view(token: str, expires: int, secret: str) -> str:
    message = f"{token}:{int(expires)}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def admin_report_view_allowed(
    token: str,
    expires,
    signature: str,
    secret: str,
    *,
    now: int | None = None,
    max_future_seconds: int = 600,
) -> bool:
    if not secret or not signature:
        return False
    try:
        expires_at = int(expires)
    except (TypeError, ValueError):
        return False
    current = int(time.time()) if now is None else int(now)
    if expires_at < current or expires_at > current + max_future_seconds:
        return False
    expected = sign_admin_report_view(token, expires_at, secret)
    return hmac.compare_digest(expected, str(signature))


def payment_audit_fields(provider: str, reason: str, order_no: str = "") -> dict[str, str]:
    return {
        "provider": str(provider)[:20],
        "reason": str(reason)[:80],
        "order_no": str(order_no)[:64],
    }


def allow_action(conn, action: str, subject: str, now: str, limit: int, window_seconds: int) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM action_limits WHERE action=? AND subject=? "
        "AND created_at>datetime(?,?)",
        (action, subject, now, f"-{int(window_seconds)} seconds"),
    ).fetchone()
    if int(row[0]) >= int(limit):
        return False
    conn.execute(
        "INSERT INTO action_limits(action,subject,created_at) VALUES(?,?,?)",
        (action, subject, now),
    )
    conn.execute("DELETE FROM action_limits WHERE created_at<datetime(?,'-2 days')", (now,))
    return True
