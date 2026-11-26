"""Idempotent order creation for the paid detection gate."""

from __future__ import annotations

from datetime import datetime
import secrets
import sqlite3

from order_expiry import order_expires_at


DETECT_PRODUCT_CODE = "detect"
DETECT_PRODUCT_NAME = "单次 AI 可见性检测"
DETECT_AMOUNT = 29.9
DETECT_CREDITS = 1


def build_payment_required(order, readiness: dict) -> dict:
    """Return the public cashier contract without exposing payment secrets."""
    order_no = str(order["order_no"])
    return {
        "error": "当前无可用检测次数",
        "need_pay": True,
        "order_no": order_no,
        "checkout_url": f"/order/{order_no}",
        "amount": float(order["amount"]),
        "expires_at": order_expires_at(order["created_at"]),
        "payment": {
            "wechat_ready": bool(readiness.get("wechat_ready")),
            "alipay_ready": bool(readiness.get("alipay_ready")),
        },
    }


def get_or_create_pending_detect_order(
    conn: sqlite3.Connection,
    user_id: int,
    source: str,
    now: str,
) -> sqlite3.Row:
    """Return one unpaid detection order for a user, creating it atomically."""
    started_transaction = not conn.in_transaction
    try:
        if started_transaction:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE orders SET status='closed' WHERE user_id=? AND product_code=? "
            "AND status='pending' AND created_at<=datetime(?,'-2 hours')",
            (int(user_id), DETECT_PRODUCT_CODE, now),
        )
        row = conn.execute(
            "SELECT * FROM orders WHERE user_id=? AND product_code=? AND status='pending' "
            "ORDER BY id DESC LIMIT 1",
            (int(user_id), DETECT_PRODUCT_CODE),
        ).fetchone()
        if not row:
            order_no = "GEO" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()
            cursor = conn.execute(
                "INSERT INTO orders(order_no,user_id,product_code,product_name,amount,credits,source,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    order_no,
                    int(user_id),
                    DETECT_PRODUCT_CODE,
                    DETECT_PRODUCT_NAME,
                    DETECT_AMOUNT,
                    DETECT_CREDITS,
                    str(source or "check_gate"),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM orders WHERE id=?", (cursor.lastrowid,)).fetchone()
        if started_transaction:
            conn.commit()
        return row
    except Exception:
        if started_transaction:
            conn.rollback()
        raise
