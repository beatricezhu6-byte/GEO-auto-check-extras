"""Safely reconcile and expire unpaid detection orders."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta


LOGGER = logging.getLogger("geo.order_expiry")
WECHAT_UNPAID_STATES = {"NOTPAY", "CLOSED", "REVOKED", "PAYERROR"}
ALIPAY_PAID_STATES = {"TRADE_SUCCESS", "TRADE_FINISHED"}
ALIPAY_UNPAID_STATES = {"WAIT_BUYER_PAY", "TRADE_CLOSED"}


def order_expires_at(created_at: str) -> str:
    try:
        created = datetime.strptime(str(created_at), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ""
    return (created + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")


def _close_local(conn, row) -> bool:
    cursor = conn.execute(
        "UPDATE orders SET status='closed' WHERE id=? AND status='pending'",
        (row["id"],),
    )
    return cursor.rowcount == 1


def _reconcile_order(conn, row, services) -> str:
    provider = str(row["payment_provider"] or "").lower()
    if not provider:
        return "closed" if _close_local(conn, row) else "deferred"

    if provider == "wechat":
        transaction = services.query_wechat(row["order_no"])
        state = str(transaction.get("trade_state") or "")
        if state == "SUCCESS":
            fresh = conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone()
            if fresh and fresh["status"] == "pending":
                services.settle_wechat(conn, fresh, transaction)
            return "paid"
        if state not in WECHAT_UNPAID_STATES:
            return "deferred"
        if state == "NOTPAY":
            services.close_wechat(row["order_no"])
        return "closed" if _close_local(conn, row) else "deferred"

    if provider == "alipay":
        try:
            transaction = services.query_alipay(row["order_no"])
        except Exception as exc:
            if str(getattr(exc, "code", "")) == "ACQ.TRADE_NOT_EXIST":
                return "closed" if _close_local(conn, row) else "deferred"
            raise
        state = str(transaction.get("trade_status") or "")
        if state in ALIPAY_PAID_STATES:
            fresh = conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone()
            if fresh and fresh["status"] == "pending":
                services.settle_alipay(conn, fresh, transaction)
            return "paid"
        if state not in ALIPAY_UNPAID_STATES:
            return "deferred"
        if state == "WAIT_BUYER_PAY":
            services.close_alipay(row["order_no"])
        return "closed" if _close_local(conn, row) else "deferred"

    return "deferred"


def expire_pending_detect_orders(connection_factory, now: str, services, limit: int = 20) -> dict:
    """Reconcile a bounded batch of two-hour-old pending detection orders."""
    with connection_factory() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE product_code='detect' AND status='pending' "
            "AND created_at<=datetime(?,'-2 hours') ORDER BY id LIMIT ?",
            (now, int(limit)),
        ).fetchall()
        result = {"closed": 0, "paid": 0, "deferred": 0}
        for row in rows:
            fresh = conn.execute("SELECT * FROM orders WHERE id=?", (row["id"],)).fetchone()
            if not fresh or fresh["status"] != "pending":
                continue
            try:
                outcome = _reconcile_order(conn, fresh, services)
            except Exception as exc:
                LOGGER.warning(
                    "order_expiry_deferred provider=%s order_no=%s reason=%s",
                    str(fresh["payment_provider"] or "none")[:20],
                    str(fresh["order_no"])[:64],
                    type(exc).__name__,
                )
                outcome = "deferred"
            result[outcome] += 1
        return result
