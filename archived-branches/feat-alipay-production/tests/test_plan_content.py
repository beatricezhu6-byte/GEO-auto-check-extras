import unittest

import app


class ServicePlanContentTests(unittest.TestCase):
    def setUp(self):
        self.html = app.portal_html().body.decode("utf-8")

    def test_geo_plan_explains_recommendation_and_monthly_value(self):
        self.assertIn("全年推荐", self.html)
        self.assertIn("约 ¥250 / 月", self.html)
        self.assertIn("约 ¥333 / 月", self.html)
        self.assertIn("约 ¥433 / 月", self.html)

    def test_matrix_plan_uses_documented_authorization_boundaries(self):
        self.assertIn("仅抖音，授权 1 个账号", self.html)
        self.assertIn("单账号多平台运营", self.html)
        self.assertIn("最多授权 20 个账号", self.html)
        self.assertIn("guide:'29,800'", self.html)
        self.assertIn("<del>¥${p.guide}</del>", self.html)
        self.assertIn("运营版推荐", self.html)

    def test_public_page_states_delivery_and_service_boundaries(self):
        for text in (
            "全款到账后开通",
            "一次线上操作培训",
            "报价 30 天内有效",
            "企业号认证费 600 元",
            "违规使用导致的封号或处罚不在服务范围",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.html)

    def test_public_page_does_not_expose_internal_pricing_fields(self):
        for text in ("我方成本", "毛利额", "消耗平台预存金额", "银行账号"):
            with self.subTest(text=text):
                self.assertNotIn(text, self.html)

    def test_matrix_plan_opens_directly_on_pricing_cards(self):
        self.assertIn("让品牌在 AI 答案里持续被看见", self.html)
        self.assertNotIn("按账号数量与平台范围选择矩阵版本", self.html)
        self.assertNotIn("CONTENT MATRIX SYSTEM", self.html)

    def test_desktop_registration_uses_fixed_left_panel_and_scrollable_form(self):
        self.assertIn(".auth-page:has(#register-form){height:min(780px,calc(100vh - 44px));min-height:720px}", self.html)
        self.assertIn(".auth-page:has(#register-form) .auth-form-wrap{overflow-y:auto;align-items:flex-start", self.html)
        self.assertIn(".auth-page:has(#register-form) .tech-brand-inner{height:100%;grid-template-rows:auto auto auto auto auto;align-content:start;row-gap:12px}", self.html)


if __name__ == "__main__":
    unittest.main()
