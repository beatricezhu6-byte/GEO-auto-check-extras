import hashlib
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

from starlette.requests import Request
from starlette.responses import Response

import app


class MerchantSessionExpiryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = app.DB_PATH
        app.DB_PATH = os.path.join(self.temp_dir.name, "geo.db")
        app.init_db()
        with app.db_conn() as conn:
            conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,created_at) VALUES(?,?,?,?)",
                ("13800000000", "unused", "test", app.now_text()),
            )
            self.user_id = conn.execute("SELECT id FROM users").fetchone()["id"]

    def tearDown(self):
        app.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    @staticmethod
    def request_with_session(token):
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/portal",
                "headers": [(b"cookie", f"geo_session={token}".encode())],
            }
        )

    def test_new_merchant_session_expires_in_seven_days(self):
        response = Response()
        app.issue_session(response, self.user_id)

        with app.db_conn() as conn:
            row = conn.execute("SELECT created_at, expires_at FROM sessions").fetchone()
        lifetime = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["created_at"])

        self.assertEqual(7 * 24 * 60 * 60, int(lifetime.total_seconds()))
        self.assertIn("Max-Age=604800", response.headers["set-cookie"])

    def test_session_created_more_than_seven_days_ago_is_rejected(self):
        token = "old-but-not-expired"
        with app.db_conn() as conn:
            conn.execute(
                "INSERT INTO sessions(token_hash,user_id,expires_at,created_at) "
                "VALUES(?,?,datetime('now','localtime','+20 days'),datetime('now','localtime','-8 days'))",
                (hashlib.sha256(token.encode()).hexdigest(), self.user_id),
            )

        self.assertIsNone(app.session_user(self.request_with_session(token)))


if __name__ == "__main__":
    unittest.main()
