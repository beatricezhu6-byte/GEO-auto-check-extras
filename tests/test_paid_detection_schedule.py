from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PaidDetectionScheduleContractTests(unittest.TestCase):
    def test_switch_script_has_verified_rollback(self):
        script = (ROOT / "deploy" / "enable-paid-detection.sh").read_text(encoding="utf-8")
        self.assertIn("GEO_REGISTRATION_CREDITS=0", script)
        self.assertNotIn("GEO_PAID_DETECTION_ENABLED=true", script)
        self.assertIn("registration_credits", script)
        self.assertIn("rollback", script)
        self.assertIn("DRY_RUN", script)

    def test_timer_uses_the_confirmed_launch_time(self):
        timer = (ROOT / "deploy" / "geo-paid-enable.timer").read_text(encoding="utf-8")
        self.assertIn("OnCalendar=2026-11-12 00:00:00 Asia/Shanghai", timer)
        self.assertIn("AccuracySec=1s", timer)

    def test_service_invokes_the_archived_switch_script(self):
        service = (ROOT / "deploy" / "geo-paid-enable.service").read_text(encoding="utf-8")
        self.assertIn("ExecStart=/usr/local/sbin/geo-enable-paid-detection", service)
        self.assertIn("Type=oneshot", service)


if __name__ == "__main__":
    unittest.main()
