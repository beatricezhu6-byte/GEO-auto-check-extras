from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PaidDetectionPortalContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.portal = (ROOT / "portal.html").read_text(encoding="utf-8")

    def test_detection_draft_is_saved_and_restored(self):
        self.assertIn("geo_detection_draft_v1", self.portal)
        self.assertIn("saveDetectionDraft", self.portal)
        self.assertIn("loadDetectionDraft", self.portal)
        self.assertIn("clearDetectionDraft", self.portal)

    def test_final_step_cashier_shows_price_and_both_payment_channels(self):
        self.assertIn("paid-detection-modal", self.portal)
        self.assertIn("单次检测 ¥29.9", self.portal)
        self.assertIn("支付宝", self.portal)
        self.assertIn("微信支付", self.portal)
        self.assertIn("/alipay/qr.svg", self.portal)
        self.assertIn("/wechat/native", self.portal)

    def test_paid_order_is_polled_and_detection_resumes_only_once(self):
        self.assertIn("pollPaidDetectionOrder", self.portal)
        self.assertIn("paidDetectionResumeStarted", self.portal)
        self.assertIn("支付成功，正在开始检测", self.portal)
        self.assertIn("resumePaidDetection", self.portal)

    def test_duplicate_submit_guard_exists(self):
        self.assertIn("detectionSubmitInFlight", self.portal)

    def test_zero_credit_flow_opens_cashier_without_intermediate_task_panel(self):
        self.assertIn("if(data.need_pay&&data.order_no)", self.portal)
        self.assertIn("openPaidDetectionCashier(data", self.portal)
        self.assertNotIn("正在创建检测任务", self.portal)
        self.assertIn("saveDetectionDraft(rawDraft)", self.portal)

    def test_disabled_paid_rollout_shows_visible_feedback(self):
        self.assertIn("if(data.need_pay){result.className='check-result show'", self.portal)
        self.assertIn("收费功能尚未开启", self.portal)


    def test_checkout_shows_two_hour_expiry_and_locks_closed_order(self):
        self.assertIn("formatOrderExpiry", self.portal)
        self.assertIn("startOrderExpiryCountdown", self.portal)
        self.assertIn("请在两小时内完成支付", self.portal)
        self.assertIn("latest.status==='closed'", self.portal)
        self.assertIn("订单已关闭，请重新发起检测", self.portal)
        self.assertIn('href="/portal/check"', self.portal)


if __name__ == "__main__":
    unittest.main()
