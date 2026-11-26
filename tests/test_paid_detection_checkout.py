import sqlite3
import unittest

from paid_checkout import build_payment_required, get_or_create_pending_detect_order


class PaidDetectionCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_no TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                product_code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                amount REAL NOT NULL,
                credits INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                source TEXT NOT NULL,
                created_at TEXT NOT NULL,
                paid_at TEXT DEFAULT ''
            )
            """
        )

    def tearDown(self):
        self.conn.close()

    def test_first_request_creates_single_detect_order(self):
        row = get_or_create_pending_detect_order(
            self.conn, user_id=7, source="check_gate", now="2026-11-10 10:00:00"
        )

        self.assertEqual("detect", row["product_code"])
        self.assertEqual("单次 AI 可见性检测", row["product_name"])
        self.assertEqual(29.9, row["amount"])
        self.assertEqual(1, row["credits"])
        self.assertEqual("pending", row["status"])

    def test_repeated_request_reuses_existing_unpaid_detect_order(self):
        first = get_or_create_pending_detect_order(
            self.conn, user_id=7, source="check_gate", now="2026-11-10 10:00:00"
        )
        second = get_or_create_pending_detect_order(
            self.conn, user_id=7, source="check_gate", now="2026-11-10 10:00:01"
        )

        self.assertEqual(first["order_no"], second["order_no"])

    def test_pending_order_older_than_two_hours_is_closed_and_replaced(self):
        first = get_or_create_pending_detect_order(self.conn, 1, "check_gate", "2026-11-10 08:00:00")
        second = get_or_create_pending_detect_order(self.conn, 1, "check_gate", "2026-11-10 10:00:01")
        self.assertNotEqual(first["order_no"], second["order_no"])
        old = self.conn.execute("SELECT status FROM orders WHERE order_no=?", (first["order_no"],)).fetchone()
        self.assertEqual("closed", old["status"])
        count = self.conn.execute(
            "SELECT COUNT(*) FROM orders WHERE user_id=1 AND product_code='detect' AND status='pending'"
        ).fetchone()[0]
        self.assertEqual(1, count)

    def test_paid_order_is_never_reused(self):
        first = get_or_create_pending_detect_order(
            self.conn, user_id=7, source="check_gate", now="2026-11-10 10:00:00"
        )
        self.conn.execute("UPDATE orders SET status='paid' WHERE id=?", (first["id"],))
        second = get_or_create_pending_detect_order(
            self.conn, user_id=7, source="check_gate", now="2026-11-10 10:01:00"
        )

        self.assertNotEqual(first["order_no"], second["order_no"])

    def test_payment_response_contains_existing_checkout_and_dual_channel_readiness(self):
        order = {
            "order_no": "GEO20261110ABC123",
            "amount": 29.9,
            "created_at": "2026-11-10 10:00:00",
        }
        response = build_payment_required(
            order,
            {"wechat_ready": True, "alipay_ready": True},
        )

        self.assertTrue(response["need_pay"])
        self.assertEqual("GEO20261110ABC123", response["order_no"])
        self.assertEqual("/order/GEO20261110ABC123", response["checkout_url"])
        self.assertEqual(29.9, response["amount"])
        self.assertEqual("2026-11-10 12:00:00", response["expires_at"])
        self.assertTrue(response["payment"]["wechat_ready"])
        self.assertTrue(response["payment"]["alipay_ready"])


if __name__ == "__main__":
    unittest.main()
