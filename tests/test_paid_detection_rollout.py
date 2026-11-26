import os
import unittest
from unittest.mock import patch

from rollout import paid_detection_enabled, registration_credits


class PaidDetectionRolloutTests(unittest.TestCase):
    def test_disabled_by_default_grants_no_registration_credit(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(paid_detection_enabled())
            self.assertEqual(registration_credits(), 0)

    def test_payment_and_registration_credits_are_independent(self):
        with patch.dict(os.environ, {
            "GEO_PAID_DETECTION_ENABLED": "true",
            "GEO_REGISTRATION_CREDITS": "1",
        }, clear=True):
            self.assertTrue(paid_detection_enabled())
            self.assertEqual(registration_credits(), 1)

        with patch.dict(os.environ, {
            "GEO_PAID_DETECTION_ENABLED": "true",
            "GEO_REGISTRATION_CREDITS": "0",
        }, clear=True):
            self.assertTrue(paid_detection_enabled())
            self.assertEqual(registration_credits(), 0)

    def test_registration_credit_value_is_bounded(self):
        for value, expected in (("-1", 0), ("2", 2), ("99", 10), ("bad", 0)):
            with self.subTest(value=value), patch.dict(
                os.environ, {"GEO_REGISTRATION_CREDITS": value}, clear=True
            ):
                self.assertEqual(registration_credits(), expected)

    def test_false_like_values_do_not_enable_charging(self):
        for value in ("", "0", "false", "off", "no"):
            with self.subTest(value=value), patch.dict(
                os.environ, {"GEO_PAID_DETECTION_ENABLED": value}, clear=True
            ):
                self.assertFalse(paid_detection_enabled())


if __name__ == "__main__":
    unittest.main()
