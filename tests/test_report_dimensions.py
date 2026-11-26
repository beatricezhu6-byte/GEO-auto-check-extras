import unittest

from geo_core import apply_completed_detection_floor, build_report_dimensions


class ReportScoreFloorTests(unittest.TestCase):
    def test_completed_detection_without_hits_gets_five_points(self):
        self.assertEqual(5, apply_completed_detection_floor(0))

    def test_completed_detection_below_floor_is_raised_to_five_points(self):
        self.assertEqual(5, apply_completed_detection_floor(3))

    def test_completed_detection_keeps_scores_above_floor(self):
        self.assertEqual(37.5, apply_completed_detection_floor(37.5))


class ReportDimensionTests(unittest.TestCase):
    def test_missing_evidence_is_not_presented_as_verified(self):
        dimensions = build_report_dimensions({
            "platforms": [],
            "merchant_identity": {},
            "entity_verification": {"status": "not_found"},
            "local_reputation": {"status": "not_found"},
            "score": 5,
        })

        by_key = {item["key"]: item for item in dimensions}
        self.assertEqual("检测资料已记录", by_key["accuracy"]["status"])
        self.assertEqual("推荐覆盖较低", by_key["attitude"]["status"])
        self.assertEqual("公开信源覆盖较少", by_key["sources"]["status"])
        self.assertEqual("首期检测基线", by_key["history"]["status"])

        report_copy = " ".join(
            f"{item['status']} {item['detail']}" for item in dimensions
        )
        for uncertain_phrase in ("待核验", "暂未找到", "不能确定", "尚未", "不足", "仍需", "暂无"):
            self.assertNotIn(uncertain_phrase, report_copy)

    def test_verified_evidence_and_previous_score_produce_specific_statuses(self):
        dimensions = build_report_dimensions({
            "platforms": [{"mentioned": True, "rank": 2, "recommendations": ["测试门店"]}],
            "merchant_identity": {"completeness": 100, "platform_url": "https://example.com/shop"},
            "entity_verification": {"status": "verified"},
            "local_reputation": {"status": "verified"},
            "score": 25,
            "ai_score": 20,
        }, previous_ai_score=10)

        by_key = {item["key"]: item for item in dimensions}
        self.assertEqual("主体线索已核验", by_key["accuracy"]["status"])
        self.assertEqual("已进入推荐", by_key["attitude"]["status"])
        self.assertEqual("已有可复核信源", by_key["sources"]["status"])
        self.assertEqual("较上次提升10分", by_key["history"]["status"])

    def test_user_supplied_url_alone_is_not_treated_as_a_verified_source(self):
        dimensions = build_report_dimensions({
            "platforms": [],
            "merchant_identity": {"platform_url": "https://example.com/unverified"},
            "entity_verification": {"status": "not_found"},
            "local_reputation": {"status": "not_found"},
            "score": 5,
        })

        by_key = {item["key"]: item for item in dimensions}
        self.assertEqual("公开信源覆盖较少", by_key["sources"]["status"])

    def test_competitor_list_does_not_claim_the_merchant_was_recommended(self):
        dimensions = build_report_dimensions({
            "platforms": [{"mentioned": False, "rank": None, "recommendations": ["其他门店"]}],
            "merchant_identity": {},
            "entity_verification": {"status": "not_found"},
            "local_reputation": {"status": "not_found"},
            "score": 5,
        })

        by_key = {item["key"]: item for item in dimensions}
        self.assertEqual("推荐覆盖较低", by_key["attitude"]["status"])


if __name__ == "__main__":
    unittest.main()
