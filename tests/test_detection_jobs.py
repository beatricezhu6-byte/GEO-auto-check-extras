import os
import asyncio
import tempfile
import unittest

from database import connect_database, initialize_database
from detection_jobs import (
    claim_detection_job,
    complete_detection_job,
    create_or_get_detection_job,
    fail_detection_job,
    get_detection_job,
    requeue_interrupted_job,
    recover_completed_detection_job,
    run_detection_job,
)


class DetectionJobSchemaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "geo.db")
        initialize_database(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_detection_jobs_have_persistent_idempotent_state(self):
        with connect_database(self.db_path) as conn:
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(detection_jobs)")
            }
            indexes = {
                row["name"]: bool(row["unique"])
                for row in conn.execute("PRAGMA index_list(detection_jobs)")
            }

        self.assertEqual(
            {
                "id", "job_id", "user_id", "submission_key", "payload", "status",
                "report_token", "error", "credit_consumed", "created_at", "updated_at",
                "started_at", "completed_at", "lease_expires_at",
            },
            columns,
        )
        self.assertTrue(indexes["idx_detection_jobs_user_submission"])
        self.assertFalse(indexes["idx_detection_jobs_status_updated"])
        with connect_database(self.db_path) as conn:
            report_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(reports)")
            }
        self.assertIn("detection_job_id", report_columns)


class DetectionJobLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "geo.db")
        initialize_database(self.db_path)
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO users(phone,password_hash,brand_name,credits,created_at) "
                "VALUES(?,?,?,?,?)",
                ("13900000001", "hash", "测试商户", 1, "2026-11-11 11:00:00"),
            )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_same_submission_key_returns_one_job(self):
        first, created_first = create_or_get_detection_job(
            self.db_path, 1, "submit-1", {"brand_name": "测试商户"}, "2026-11-11 11:01:00"
        )
        second, created_second = create_or_get_detection_job(
            self.db_path, 1, "submit-1", {"brand_name": "被忽略的重复内容"}, "2026-11-11 11:01:01"
        )

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first["job_id"], second["job_id"])
        self.assertEqual("测试商户", second["payload"]["brand_name"])

    def test_job_can_be_claimed_only_once(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-2", {"brand_name": "测试商户"}, "2026-11-11 11:02:00"
        )

        self.assertTrue(claim_detection_job(
            self.db_path, job["job_id"], "2026-11-11 11:02:01", "2026-11-11 11:32:01"
        ))
        self.assertFalse(claim_detection_job(
            self.db_path, job["job_id"], "2026-11-11 11:02:02", "2026-11-11 11:32:02"
        ))

    def test_different_key_reuses_users_active_job_atomically(self):
        first, _ = create_or_get_detection_job(
            self.db_path, 1, "tab-one", {"brand_name": "测试商户"}, "2026-11-11 11:02:00"
        )
        second, created = create_or_get_detection_job(
            self.db_path, 1, "tab-two", {"brand_name": "另一个标签页"}, "2026-11-11 11:02:01"
        )

        self.assertFalse(created)
        self.assertEqual(first["job_id"], second["job_id"])

    def test_completion_records_report_without_second_credit_debit(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-3", {"brand_name": "测试商户"}, "2026-11-11 11:03:00"
        )
        claim_detection_job(self.db_path, job["job_id"], "2026-11-11 11:03:01", "2026-11-11 11:33:01")

        self.assertTrue(complete_detection_job(
            self.db_path, job["job_id"], "report-token", True, "2026-11-11 11:05:00"
        ))
        self.assertFalse(complete_detection_job(
            self.db_path, job["job_id"], "other-token", True, "2026-11-11 11:05:01"
        ))
        completed = get_detection_job(self.db_path, job["job_id"], 1)

        self.assertEqual("completed", completed["status"])
        self.assertEqual("report-token", completed["report_token"])
        self.assertEqual(1, completed["credit_consumed"])

    def test_failure_and_restart_recovery_do_not_consume_credit(self):
        failed, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-4", {"brand_name": "测试商户"}, "2026-11-11 11:06:00"
        )
        claim_detection_job(self.db_path, failed["job_id"], "2026-11-11 11:06:01", "2026-11-11 11:36:01")
        self.assertTrue(fail_detection_job(
            self.db_path, failed["job_id"], "检测服务暂时不可用", "2026-11-11 11:06:02"
        ))
        self.assertEqual(0, get_detection_job(self.db_path, failed["job_id"], 1)["credit_consumed"])

        interrupted, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-5", {"brand_name": "测试商户"}, "2026-11-11 11:07:00"
        )
        claim_detection_job(self.db_path, interrupted["job_id"], "2026-11-11 11:07:01", "2026-11-11 11:37:01")
        self.assertTrue(requeue_interrupted_job(
            self.db_path, interrupted["job_id"], 1, "2026-11-11 11:08:00"
        ))
        self.assertEqual("queued", get_detection_job(self.db_path, interrupted["job_id"], 1)["status"])

    def test_worker_records_one_successful_terminal_result(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-6", {"brand_name": "测试商户"}, "2026-11-11 11:09:00"
        )

        async def successful_runner(payload):
            self.assertEqual("测试商户", payload["brand_name"])
            return {"report_token": "worker-report", "credits_remaining": 0}

        result = asyncio.run(run_detection_job(
            self.db_path, job["job_id"], successful_runner, lambda: "2026-11-11 11:10:00"
        ))

        self.assertEqual("completed", result["status"])
        self.assertEqual("worker-report", result["report_token"])
        self.assertEqual(1, result["credit_consumed"])

    def test_worker_failure_is_terminal_without_credit_consumption(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-7", {"brand_name": "测试商户"}, "2026-11-11 11:11:00"
        )

        async def failed_runner(payload):
            return {"error": "AI 检测服务暂时不可用"}

        result = asyncio.run(run_detection_job(
            self.db_path, job["job_id"], failed_runner, lambda: "2026-11-11 11:12:00"
        ))

        self.assertEqual("failed", result["status"])
        self.assertEqual(0, result["credit_consumed"])
        self.assertEqual("AI 检测服务暂时不可用", result["error"])

    def test_restart_recovers_report_committed_before_job_state_update(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-8", {"brand_name": "测试商户"}, "2026-11-11 11:13:00"
        )
        claim_detection_job(self.db_path, job["job_id"], "2026-11-11 11:13:01", "2026-11-11 11:43:01")
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO reports(token,user_id,brand_name,score,grade,payload,is_public,created_at,detection_job_id) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                ("crash-report", 1, "测试商户", 50, "C", "{}", 0, "2026-11-11 11:15:00", job["job_id"]),
            )

        recovered = recover_completed_detection_job(
            self.db_path, job["job_id"], 1, "2026-11-11 11:16:00"
        )

        self.assertEqual("completed", recovered["status"])
        self.assertEqual("crash-report", recovered["report_token"])
        self.assertEqual(1, recovered["credit_consumed"])

    def test_report_recovery_overrides_failed_state(self):
        job, _ = create_or_get_detection_job(
            self.db_path, 1, "submit-9", {"brand_name": "测试商户"}, "2026-11-11 11:17:00"
        )
        claim_detection_job(self.db_path, job["job_id"], "2026-11-11 11:17:01", "2026-11-11 11:47:01")
        fail_detection_job(self.db_path, job["job_id"], "状态更新异常", "2026-11-11 11:17:02")
        with connect_database(self.db_path) as conn:
            conn.execute(
                "INSERT INTO reports(token,user_id,brand_name,score,grade,payload,is_public,created_at,detection_job_id) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                ("late-report", 1, "测试商户", 55, "C", "{}", 0, "2026-11-11 11:17:01", job["job_id"]),
            )

        recovered = recover_completed_detection_job(
            self.db_path, job["job_id"], 1, "2026-11-11 11:18:00"
        )

        self.assertEqual("completed", recovered["status"])
        self.assertEqual("late-report", recovered["report_token"])


if __name__ == "__main__":
    unittest.main()
