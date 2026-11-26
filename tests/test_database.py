import os
import sqlite3
import tempfile
import unittest

from database import (
    SCHEMA_VERSION,
    admin_database_snapshot,
    backup_database,
    connect_database,
    database_status,
    initialize_database,
)


class DatabaseLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "data", "geo.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_initialize_creates_complete_schema_and_is_idempotent(self):
        first = initialize_database(self.db_path)
        second = initialize_database(self.db_path)

        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertEqual(SCHEMA_VERSION, second["schema_version"])
        self.assertEqual([], second["missing_tables"])
        self.assertEqual("ok", second["integrity"])

        with connect_database(self.db_path) as conn:
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            indexes = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }

        self.assertEqual("wal", journal_mode.lower())
        self.assertEqual(1, foreign_keys)
        self.assertIn("idx_reports_user_created", indexes)
        self.assertIn("idx_orders_user_created", indexes)
        self.assertIn("idx_events_created", indexes)

    def test_initialize_upgrades_legacy_database_without_losing_rows(self):
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    phone TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    brand_name TEXT NOT NULL,
                    industry TEXT DEFAULT '', city TEXT DEFAULT '', district TEXT DEFAULT '',
                    credits INTEGER NOT NULL DEFAULT 1,
                    membership TEXT NOT NULL DEFAULT '体验版',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_no TEXT UNIQUE NOT NULL,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    product_code TEXT NOT NULL, product_name TEXT NOT NULL,
                    amount REAL NOT NULL, credits INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending', source TEXT DEFAULT '',
                    created_at TEXT NOT NULL, paid_at TEXT
                );
                CREATE TABLE appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    brand_name TEXT DEFAULT '', industry TEXT DEFAULT '', name TEXT DEFAULT '', phone TEXT NOT NULL,
                    visibility_score REAL DEFAULT 0, ref_code TEXT DEFAULT '', status TEXT NOT NULL DEFAULT '待联系',
                    created_at TEXT NOT NULL
                );
                INSERT INTO users(phone,password_hash,brand_name,created_at)
                VALUES('13900000000','hash','测试品牌','2026-11-02 10:00:00');
                INSERT INTO orders(order_no,user_id,product_code,product_name,amount,created_at)
                VALUES('GEO-LEGACY-1',1,'detect','单次检测',29.9,'2026-11-02 10:01:00');
                """
            )
            conn.commit()
        finally:
            conn.close()

        status = initialize_database(self.db_path)

        self.assertTrue(status["ok"])
        with connect_database(self.db_path) as conn:
            order = conn.execute(
                "SELECT order_no,payment_provider,transaction_id FROM orders"
            ).fetchone()
            order_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(orders)")
            }
            appointment_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(appointments)")
            }

        self.assertEqual("GEO-LEGACY-1", order["order_no"])
        self.assertEqual("", order["payment_provider"])
        self.assertEqual("", order["transaction_id"])
        self.assertIn("payment_payload", order_columns)
        self.assertIn("service_type", appointment_columns)
        self.assertIn("report_token", appointment_columns)

    def test_backup_creates_readable_consistent_copy(self):
        initialize_database(self.db_path)
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,created_at) VALUES(?,?,?,?)",
                ("13800000000", "hash", "备份品牌", "2026-11-02 11:00:00"),
            )

        backup_path = os.path.join(self.temp_dir.name, "backups", "geo-backup.db")
        backup_database(self.db_path, backup_path)

        backup_status = database_status(backup_path)
        self.assertTrue(backup_status["ok"])
        with connect_database(backup_path) as conn:
            brand_name = conn.execute("SELECT brand_name FROM users").fetchone()[0]
        self.assertEqual("备份品牌", brand_name)

    def test_admin_snapshot_exposes_only_safe_operational_metadata(self):
        initialize_database(self.db_path)
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,created_at) VALUES(?,?,?,?)",
                ("13700000000", "secret-hash", "管理端测试品牌", "2026-11-02 12:00:00"),
            )
            conn.execute(
                "INSERT INTO events(user_id,event,created_at) VALUES(?,?,?)",
                (1, "page_view", "2026-11-02 12:01:00"),
            )

        snapshot = admin_database_snapshot(self.db_path)

        self.assertTrue(snapshot["health"]["ok"])
        self.assertEqual(1, snapshot["records"]["users"])
        self.assertEqual(1, snapshot["records"]["events"])
        self.assertEqual("2026-11-02 12:01:00", snapshot["latest_activity_at"])
        serialized = str(snapshot)
        self.assertNotIn(self.db_path, serialized)
        self.assertNotIn("secret-hash", serialized)
        self.assertNotIn("13700000000", serialized)


if __name__ == "__main__":
    unittest.main()
