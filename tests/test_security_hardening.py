import sqlite3
import unittest

from security_hardening import (
    clear_login_failures,
    login_rate_limited,
    public_cookie_secure,
    record_login_failure,
    security_headers,
)


class SecurityHardeningTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE login_failures(id INTEGER PRIMARY KEY,scope TEXT,subject TEXT,request_ip TEXT,failed_at TEXT)"
        )

    def tearDown(self):
        self.conn.close()

    def test_public_cookie_is_secure_only_for_https(self):
        self.assertTrue(public_cookie_secure("https://geo.example.com"))
        self.assertFalse(public_cookie_secure("http://localhost:8000"))
        self.assertFalse(public_cookie_secure(""))

    def test_public_security_headers_block_embedding_and_unsafe_features(self):
        headers = security_headers()
        self.assertEqual("DENY", headers["X-Frame-Options"])
        self.assertEqual("nosniff", headers["X-Content-Type-Options"])
        self.assertIn("geolocation=()", headers["Permissions-Policy"])
        self.assertIn("max-age=", headers["Strict-Transport-Security"])

    def test_eight_recent_failures_trigger_limit(self):
        for _ in range(8):
            record_login_failure(self.conn, "user", "13800000000", "1.2.3.4", "2026-11-10 10:00:00")
        self.assertTrue(login_rate_limited(self.conn, "user", "13800000000", "1.2.3.4", "2026-11-10 10:09:59"))
        self.assertFalse(login_rate_limited(self.conn, "user", "13800000000", "1.2.3.4", "2026-11-10 10:11:00"))

    def test_scopes_are_isolated_and_success_can_clear_subject(self):
        for _ in range(8):
            record_login_failure(self.conn, "admin", "owner", "1.2.3.4", "2026-11-10 10:00:00")
        self.assertFalse(login_rate_limited(self.conn, "user", "owner", "1.2.3.4", "2026-11-10 10:05:00"))
        clear_login_failures(self.conn, "admin", "owner")
        self.assertFalse(login_rate_limited(self.conn, "admin", "owner", "1.2.3.4", "2026-11-10 10:05:00"))


if __name__ == "__main__":
    unittest.main()
