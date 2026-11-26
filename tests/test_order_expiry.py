import contextlib
from pathlib import Path
import sqlite3
import unittest

from alipay_pay import AlipayError
from order_expiry import expire_pending_detect_orders


class FakePaymentServices:
    def __init__(self, *, wechat=None, alipay=None, fail=False):
        self.wechat = wechat or {}
        self.alipay = alipay or {}
        self.fail = fail
        self.closed = []
        self.settled = []

    def query_wechat(self, order_no):
        if self.fail:
            raise RuntimeError("provider unavailable")
        return self.wechat

    def close_wechat(self, order_no):
        self.closed.append(("wechat", order_no))

    def settle_wechat(self, conn, row, transaction):
        self.settled.append(("wechat", row["order_no"]))
        conn.execute("UPDATE orders SET status='paid' WHERE id=?", (row["id"],))

    def query_alipay(self, order_no):
        if self.fail:
            raise RuntimeError("provider unavailable")
        return self.alipay

    def close_alipay(self, order_no):
        self.closed.append(("alipay", order_no))

    def settle_alipay(self, conn, row, transaction):
        self.settled.append(("alipay", row["order_no"]))
        conn.execute("UPDATE orders SET status='paid' WHERE id=?", (row["id"],))


class MissingAlipayOrderServices(FakePaymentServices):
    def query_alipay(self, order_no):
        raise AlipayError("交易不存在", code="ACQ.TRADE_NOT_EXIST")


class OrderExpiryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_no TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                product_code TEXT NOT NULL,
                status TEXT NOT NULL,
                payment_provider TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

    def factory(self):
        return contextlib.nullcontext(self.conn)

    def add_order(self, order_no, provider="", status="pending", created_at="2026-11-12 08:00:00"):
        self.conn.execute(
            "INSERT INTO orders(order_no,user_id,product_code,status,payment_provider,created_at) VALUES(?,1,'detect',?,?,?)",
            (order_no, status, provider, created_at),
        )

    def status(self, order_no):
        return self.conn.execute("SELECT status FROM orders WHERE order_no=?", (order_no,)).fetchone()[0]

    def test_unstarted_expired_order_closes_without_provider_call(self):
        self.add_order("GEO-NO-PROVIDER")
        services = FakePaymentServices(fail=True)

        result = expire_pending_detect_orders(self.factory, "2026-11-12 10:00:01", services)

        self.assertEqual("closed", self.status("GEO-NO-PROVIDER"))
        self.assertEqual({"closed": 1, "paid": 0, "deferred": 0}, result)

    def test_successful_wechat_payment_is_settled_instead_of_closed(self):
        self.add_order("GEO-WECHAT-PAID", "wechat")
        services = FakePaymentServices(wechat={"trade_state": "SUCCESS"})

        result = expire_pending_detect_orders(self.factory, "2026-11-12 10:00:01", services)

        self.assertEqual("paid", self.status("GEO-WECHAT-PAID"))
        self.assertEqual([("wechat", "GEO-WECHAT-PAID")], services.settled)
        self.assertEqual({"closed": 0, "paid": 1, "deferred": 0}, result)

    def test_confirmed_unpaid_alipay_order_is_closed_at_provider_and_locally(self):
        self.add_order("GEO-ALIPAY-UNPAID", "alipay")
        services = FakePaymentServices(alipay={"trade_status": "WAIT_BUYER_PAY"})

        result = expire_pending_detect_orders(self.factory, "2026-11-12 10:00:01", services)

        self.assertEqual("closed", self.status("GEO-ALIPAY-UNPAID"))
        self.assertEqual([("alipay", "GEO-ALIPAY-UNPAID")], services.closed)
        self.assertEqual({"closed": 1, "paid": 0, "deferred": 0}, result)

    def test_unknown_or_unavailable_provider_state_is_deferred(self):
        self.add_order("GEO-UNKNOWN", "wechat")
        services = FakePaymentServices(fail=True)

        result = expire_pending_detect_orders(self.factory, "2026-11-12 10:00:01", services)

        self.assertEqual("pending", self.status("GEO-UNKNOWN"))
        self.assertEqual({"closed": 0, "paid": 0, "deferred": 1}, result)

    def test_missing_alipay_trade_is_closed_locally(self):
        self.add_order("GEO-ALIPAY-MISSING", "alipay")

        result = expire_pending_detect_orders(
            self.factory,
            "2026-11-12 10:00:01",
            MissingAlipayOrderServices(),
        )

        self.assertEqual("closed", self.status("GEO-ALIPAY-MISSING"))
        self.assertEqual({"closed": 1, "paid": 0, "deferred": 0}, result)

    def test_only_expired_pending_detection_orders_are_scanned(self):
        self.add_order("GEO-RECENT", created_at="2026-11-12 09:30:00")
        self.add_order("GEO-PAID", status="paid")
        self.conn.execute(
            "INSERT INTO orders(order_no,user_id,product_code,status,payment_provider,created_at) VALUES('GEO-SERVICE',1,'geo_year','pending','',?)",
            ("2026-11-12 08:00:00",),
        )

        result = expire_pending_detect_orders(self.factory, "2026-11-12 10:00:01", FakePaymentServices())

        self.assertEqual({"closed": 0, "paid": 0, "deferred": 0}, result)
        self.assertEqual("pending", self.status("GEO-RECENT"))
        self.assertEqual("paid", self.status("GEO-PAID"))
        self.assertEqual("pending", self.status("GEO-SERVICE"))

    def test_application_runs_a_separate_minute_expiry_scheduler(self):
        app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")

        self.assertIn("async def _order_expiry_scheduler_loop()", app_source)
        self.assertIn("await asyncio.sleep(60)", app_source)
        self.assertIn("expire_pending_detect_orders", app_source)
        self.assertIn("ORDER_EXPIRY_TASK", app_source)


if __name__ == "__main__":
    unittest.main()
