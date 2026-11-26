import json
import sqlite3
import unittest

from free_credit_migration import apply_removals, eligible_user_ids


class FreeCreditMigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(
            """
            CREATE TABLE users(id INTEGER PRIMARY KEY, credits INTEGER NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE reports(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);
            CREATE TABLE admin_actions(
                id INTEGER PRIMARY KEY, operator TEXT NOT NULL, action TEXT NOT NULL,
                target_type TEXT NOT NULL, target_id TEXT NOT NULL,
                detail TEXT NOT NULL, created_at TEXT NOT NULL
            );
            """
        )

    def tearDown(self):
        self.conn.close()

    def add_user(self, user_id, credits, created_at="2026-11-11 12:00:00", reports=0):
        self.conn.execute("INSERT INTO users VALUES(?,?,?)", (user_id, credits, created_at))
        for report_id in range(reports):
            self.conn.execute("INSERT INTO reports VALUES(?,?)", (user_id * 10 + report_id, user_id))

    def test_only_pre_cutoff_positive_accounts_without_reports_are_eligible(self):
        self.add_user(1, 1)
        self.add_user(2, 1, reports=1)
        self.add_user(3, 0)
        self.add_user(4, 1, created_at="2026-11-12 00:00:00")

        self.assertEqual(eligible_user_ids(self.conn, "2026-11-12 00:00:00"), [1])

    def test_apply_removes_exactly_one_and_writes_audit_record(self):
        self.add_user(1, 3)

        changed = apply_removals(self.conn, "2026-11-12 00:00:00", "2026-11-12 10:00:00")

        self.assertEqual(changed, 1)
        self.assertEqual(self.conn.execute("SELECT credits FROM users WHERE id=1").fetchone()[0], 2)
        action = self.conn.execute(
            "SELECT action,target_type,target_id,detail FROM admin_actions"
        ).fetchone()
        self.assertEqual(action[:3], ("取消注册赠送检测次数", "merchant", "1"))
        self.assertEqual(json.loads(action[3]), {"before": 3, "delta": -1, "after": 2, "reason": "取消注册免费检测"})

    def test_apply_is_idempotent(self):
        self.add_user(1, 2)

        self.assertEqual(apply_removals(self.conn, "2026-11-12 00:00:00", "2026-11-12 10:00:00"), 1)
        self.assertEqual(apply_removals(self.conn, "2026-11-12 00:00:00", "2026-11-12 10:01:00"), 0)
        self.assertEqual(self.conn.execute("SELECT credits FROM users WHERE id=1").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
