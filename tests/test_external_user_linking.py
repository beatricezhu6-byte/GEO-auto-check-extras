import sqlite3
import unittest

from account_bridge import ensure_identity_schema, link_external_identity, normalize_external_identity


class ExternalUserLinkingTests(unittest.TestCase):
    def test_existing_ordinary_login_response_uses_verified_phone_account(self):
        identity = normalize_external_identity({
            "code": 0,
            "data": {"user": {"id": 42, "phone": "138****0000", "name": "普通用户"}},
        }, "13800000000")

        self.assertEqual("42", identity["external_user_id"])
        self.assertEqual("13800000000", identity["phone"])
        self.assertEqual("普通用户", identity["display_name"])

    def test_masked_phone_response_rejects_non_phone_login_account(self):
        identity = normalize_external_identity({
            "code": 0,
            "data": {"user": {"id": 42, "phone": "138****0000", "name": "普通用户"}},
        }, "member42")

        self.assertIsNone(identity)

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                brand_name TEXT NOT NULL,
                industry TEXT DEFAULT '', city TEXT DEFAULT '', district TEXT DEFAULT '',
                credits INTEGER NOT NULL DEFAULT 0,
                membership TEXT NOT NULL DEFAULT '标准版',
                created_at TEXT NOT NULL
            )
            """
        )
        ensure_identity_schema(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_same_phone_links_existing_geo_user(self):
        user_id = self.conn.execute(
            "INSERT INTO users(phone,password_hash,brand_name,created_at) VALUES(?,?,?,?)",
            ("13800000000", "local-hash", "原 GEO 用户", "2026-11-09 10:00:00"),
        ).lastrowid
        linked_id = link_external_identity(
            self.conn, "geo-check", "geo-42", "13800000000", "GEO 检测用户", 0,
            "2026-11-09 10:01:00", allow_existing_phone_link=True,
        )
        self.assertEqual(linked_id, user_id)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)

    def test_unverified_existing_phone_cannot_be_silently_linked(self):
        self.conn.execute(
            "INSERT INTO users(phone,password_hash,brand_name,created_at) VALUES(?,?,?,?)",
            ("13400000000", "local-hash", "未验证旧用户", "2026-11-09 10:00:00"),
        )
        with self.assertRaisesRegex(ValueError, "existing phone requires verification"):
            link_external_identity(
                self.conn, "geo-check", "geo-46", "13400000000", "GEO 检测用户", 0,
                "2026-11-09 10:01:00",
            )

    def test_new_external_user_creates_zero_credit_geo_user(self):
        linked_id = link_external_identity(
            self.conn, "geo-check", "geo-43", "13900000000", "新用户", 0,
            "2026-11-09 10:02:00",
        )
        user = self.conn.execute("SELECT * FROM users WHERE id=?", (linked_id,)).fetchone()
        self.assertEqual(user["phone"], "13900000000")
        self.assertEqual(user["credits"], 0)
        self.assertEqual(user["password_hash"], "!external-login-only!")

    def test_repeated_external_login_is_idempotent(self):
        first = link_external_identity(
            self.conn, "geo-check", "geo-44", "13700000000", "用户", 0,
            "2026-11-09 10:03:00",
        )
        second = link_external_identity(
            self.conn, "geo-check", "geo-44", "13700000000", "用户", 0,
            "2026-11-09 10:04:00",
        )
        self.assertEqual(second, first)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM external_identities").fetchone()[0], 1)

    def test_external_identity_cannot_move_to_another_phone(self):
        link_external_identity(
            self.conn, "geo-check", "geo-45", "13600000000", "用户甲", 0,
            "2026-11-09 10:05:00",
        )
        with self.assertRaisesRegex(ValueError, "identity conflict"):
            link_external_identity(
                self.conn, "geo-check", "geo-45", "13500000000", "用户乙", 0,
                "2026-11-09 10:06:00",
            )


if __name__ == "__main__":
    unittest.main()
