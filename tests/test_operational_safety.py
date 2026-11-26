import sqlite3
import unittest

import operational_safety
from operational_safety import APPOINTMENT_SERVICE_TYPES, allow_action, csv_safe, password_registration_error, payment_audit_fields, public_order, report_access_allowed


class OperationalSafetyTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE action_limits(id INTEGER PRIMARY KEY,action TEXT,subject TEXT,created_at TEXT)"
        )

    def test_public_order_excludes_provider_payload_and_transaction_id(self):
        order = {
            "order_no": "GEO1", "product_code": "detect", "product_name": "检测",
            "amount": 29.9, "credits": 1, "status": "paid", "payment_provider": "wechat",
            "created_at": "2026-11-10 08:15:00", "paid_at": "2026-11-10",
            "transaction_id": "secret-provider-id", "payment_payload": "private callback",
        }
        result = public_order(order)
        self.assertNotIn("transaction_id", result)
        self.assertNotIn("payment_payload", result)
        self.assertEqual("paid", result["status"])
        self.assertEqual("2026-11-10 10:15:00", result["expires_at"])

    def test_portal_matrix_consultation_is_an_allowed_service(self):
        self.assertIn("矩阵系统开通", APPOINTMENT_SERVICE_TYPES)

    def test_csv_safe_neutralizes_formula_prefixes(self):
        for value in ("=cmd", "+1+1", "-2+3", "@SUM(A1)"):
            self.assertTrue(csv_safe(value).startswith("'"))
        self.assertEqual("普通品牌", csv_safe("普通品牌"))

    def test_action_limit_accepts_first_requests_then_rejects_excess(self):
        for _ in range(3):
            self.assertTrue(allow_action(self.conn, "appointment", "ip:1.2.3.4", "2026-11-10 10:00:00", 3, 3600))
        self.assertFalse(allow_action(self.conn, "appointment", "ip:1.2.3.4", "2026-11-10 10:10:00", 3, 3600))
        self.assertTrue(allow_action(self.conn, "appointment", "ip:1.2.3.4", "2026-11-10 11:01:00", 3, 3600))

    def test_new_password_policy_is_bounded_without_changing_existing_hashes(self):
        self.assertTrue(password_registration_error("123456"))
        self.assertEqual("", password_registration_error("SafePass2026"))
        self.assertTrue(password_registration_error("x" * 73))

    def test_private_report_requires_owner_but_legacy_public_report_remains_shareable(self):
        self.assertTrue(report_access_allowed({"user_id": 7, "is_public": 0}, 7))
        self.assertFalse(report_access_allowed({"user_id": 7, "is_public": 0}, None))
        self.assertTrue(report_access_allowed({"user_id": 7, "is_public": 1}, None))

    def test_private_report_is_available_to_authenticated_admin(self):
        self.assertTrue(report_access_allowed({"user_id": 7, "is_public": 0}, None, is_admin=True))

    def test_short_lived_admin_report_link_only_allows_its_report_before_expiry(self):
        signer = getattr(operational_safety, "sign_admin_report_view", None)
        validator = getattr(operational_safety, "admin_report_view_allowed", None)
        self.assertIsNotNone(signer, "admin report links need a signer")
        self.assertIsNotNone(validator, "admin report links need a validator")

        signature = signer("report-a", 1_700_000_300, "server-secret")
        self.assertTrue(validator("report-a", "1700000300", signature, "server-secret", now=1_700_000_000))
        self.assertFalse(validator("report-b", "1700000300", signature, "server-secret", now=1_700_000_000))
        self.assertFalse(validator("report-a", "1700000300", signature, "server-secret", now=1_700_000_301))
        self.assertFalse(validator("report-a", "not-a-time", signature, "server-secret", now=1_700_000_000))

    def test_payment_audit_never_keeps_payload_or_credentials(self):
        fields = payment_audit_fields("wechat", "signature_failed", "GEO123")
        self.assertEqual({"provider": "wechat", "reason": "signature_failed", "order_no": "GEO123"}, fields)


if __name__ == "__main__":
    unittest.main()
