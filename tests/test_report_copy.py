import asyncio
import unittest

from starlette.requests import Request

import app


class ReportCopyTests(unittest.TestCase):
    def test_report_hides_internal_verification_notices(self):
        token = "test-report-with-verification-notices"
        report = {
            "brand_name": "测试门店",
            "industry": "泥炉烤肉店",
            "city": "青岛市",
            "district": "黄岛区",
            "created_at": "2026-11-13 12:00:00",
            "report_id": "GEO-TEST-001",
            "score": 30,
            "raw_score": 30,
            "platforms": [],
            "industry_resolution": {
                "corrected": True,
                "submitted": "特色餐饮",
                "category": "泥炉烤肉店",
            },
            "entity_verification": {
                "status": "verified",
                "evidence": "商家名称、地址和电话已交叉核验。",
            },
            "merchant_identity": {
                "legal_name": "测试门店",
                "completeness": 100,
            },
            "local_reputation": {"status": "not_found"},
            "advisory": {
                "schema_version": 2,
                "actions": [{
                    "title": "统一公开资料",
                    "detail": "整理品牌事实并统一各平台信息。",
                    "priority": "P0",
                    "deadline": "7天",
                    "deliverable": "品牌事实表和信息核对清单。",
                    "acceptance": "核心字段逐项一致；无法确认的内容明确标记待核验，不使用推测表述。",
                    "metric": "公开信息一致率达到100%",
                }],
            },
        }
        app.REPORTS[token] = report
        request = Request({
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "server": ("geo.example.com", 443),
            "path": f"/report/{token}",
            "query_string": b"",
            "headers": [],
        })

        try:
            response = asyncio.run(app.report_page(token, request))
            html = response.body.decode("utf-8")
        finally:
            app.REPORTS.pop(token, None)

        self.assertNotIn("<div class='category-notice'>", html)
        self.assertNotIn("行业口径已自动校正", html)
        self.assertNotIn("商家公开信息已核验", html)
        self.assertNotIn("本地口碑待核验", html)
        for uncertain_phrase in ("待核验", "暂未找到", "不能确定"):
            self.assertNotIn(uncertain_phrase, html)


if __name__ == "__main__":
    unittest.main()
