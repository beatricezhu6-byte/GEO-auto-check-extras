import os
import tempfile
import unittest
from unittest.mock import patch

from app import settle_alipay_order
from database import connect_database, initialize_database


class AlipaySettlementTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "geo.db")
        initialize_database(self.db_path)
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,credits,created_at) "
                "VALUES(?,?,?,?,?)",
                ("13800000000", "hash", "测试商家", 1, "2026-11-03 10:00:00"),
            )
            conn.execute(
                "INSERT INTO orders(order_no,user_id,product_code,product_name,amount,credits,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    "GEO-ALIPAY-1",
                    1,
                    "detect",
                    "单次 AI 可见性检测",
                    29.9,
                    1,
                    "pending",
                    "2026-11-03 10:01:00",
                ),
            )
        self.env = {
            "ALIPAY_APP_ID": "2021007112693741",
            "ALIPAY_SELLER_ID": "2088000000000000",
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def _row(self, conn):
        return conn.execute(
            "SELECT * FROM orders WHERE order_no='GEO-ALIPAY-1'"
        ).fetchone()

    def _notification(self, **changes):
        value = {
            "trade_status": "TRADE_SUCCESS",
            "out_trade_no": "GEO-ALIPAY-1",
            "app_id": "2021007112693741",
            "seller_id": "2088000000000000",
            "total_amount": "29.90",
            "trade_no": "2026110322000000000001",
        }
        value.update(changes)
        return value

    def test_rejects_amount_that_only_matches_after_float_rounding(self):
        with patch.dict(os.environ, self.env, clear=False), connect_database(
            self.db_path
        ) as conn:
            with self.assertRaises(ValueError):
                settle_alipay_order(
                    conn, self._row(conn), self._notification(total_amount="29.899")
                )

    def test_rejects_wrong_provider_identity_or_unsuccessful_trade(self):
        invalid = (
            {"trade_status": "WAIT_BUYER_PAY"},
            {"out_trade_no": "OTHER"},
            {"app_id": "other-app"},
            {"seller_id": "other-seller"},
            {"total_amount": "29.91"},
        )
        with patch.dict(os.environ, self.env, clear=False), connect_database(
            self.db_path
        ) as conn:
            for changes in invalid:
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    settle_alipay_order(
                        conn, self._row(conn), self._notification(**changes)
                    )

    def test_valid_notification_grants_credits_exactly_once(self):
        with patch.dict(os.environ, self.env, clear=False), connect_database(
            self.db_path
        ) as conn:
            first = settle_alipay_order(conn, self._row(conn), self._notification())
            second = settle_alipay_order(conn, self._row(conn), self._notification())
            order = self._row(conn)
            user = conn.execute("SELECT credits FROM users WHERE id=1").fetchone()

        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual("paid", order["status"])
        self.assertEqual("2026110322000000000001", order["transaction_id"])
        self.assertEqual(2, user["credits"])


if __name__ == "__main__":
    unittest.main()

