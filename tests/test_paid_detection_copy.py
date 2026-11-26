from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = (
    "开始免费检测",
    "注册领取首次检测体验",
    "注册送 1 次检测体验",
    "注册送1次检测体验",
    "体验次数已用完",
    "注册即领 1 次 AI 可见性检测",
)


class PaidDetectionCopyTests(unittest.TestCase):
    def test_public_pages_make_no_free_trial_promises(self):
        content = "\n".join(
            (ROOT / filename).read_text(encoding="utf-8")
            for filename in ("index.html", "portal.html")
        )
        for phrase in FORBIDDEN:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, content)

    def test_portal_uses_dual_payment_copy_and_canonical_detection_links(self):
        portal = (ROOT / "portal.html").read_text(encoding="utf-8")

        self.assertIn("在订单页使用支付宝或微信支付", portal)
        self.assertIn("canonicalizeDetectionLinks", portal)
        self.assertIn("a[href=\"/check\"]", portal)

    def test_service_plan_features_have_no_dash_pseudo_element(self):
        portal = (ROOT / "portal.html").read_text(encoding="utf-8")

        self.assertIn(".service-card li:before{display:none}", portal)

    def test_report_list_does_not_offer_public_sharing_controls(self):
        portal = (ROOT / "portal.html").read_text(encoding="utf-8")

        self.assertNotIn("关闭报告分享", portal)
        self.assertNotIn("生成分享链接", portal)


if __name__ == "__main__":
    unittest.main()
