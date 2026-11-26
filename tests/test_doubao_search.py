import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from doubao_search import (
    DoubaoSearchClient,
    SearchQuotaExceeded,
    build_merchant_search_queries,
    extract_merchant_candidates,
    merge_merchant_candidates,
    merchant_name_matches,
)


class DoubaoSearchClientTests(unittest.TestCase):
    def test_category_insertion_preserves_the_same_merchant_identity(self):
        self.assertTrue(merchant_name_matches("刁四藤椒麻辣烫", "刁四麻辣烫"))

    def test_generic_category_does_not_match_an_unrelated_merchant(self):
        self.assertFalse(merchant_name_matches("杨国福麻辣烫", "刁四麻辣烫"))

    def test_category_only_request_does_not_match_an_unrelated_merchant(self):
        self.assertFalse(merchant_name_matches("杨国福麻辣烫", "麻辣烫"))

    def test_exact_merchant_name_still_matches(self):
        self.assertTrue(merchant_name_matches("刁四麻辣烫（黄岛店）", "刁四麻辣烫"))

    def test_small_merchant_queries_are_bounded_and_keep_local_evidence(self):
        queries = build_merchant_search_queries(
            "刁四麻辣烫",
            "麻辣烫",
            "山东省青岛市黄岛区",
            "长江中路",
        )

        self.assertLessEqual(len(queries), 3)
        self.assertIn("刁四麻辣烫", queries[0])
        self.assertIn("黄岛区", queries[0])
        self.assertTrue(any("刁四" in query and "麻辣烫" in query for query in queries[1:]))
        self.assertTrue(any("长江中路" in query for query in queries))
        self.assertEqual(len(queries), len(set(queries)))

    def test_candidates_merge_by_url_or_address_and_remain_capped(self):
        batches = [
            [{
                "storefront_name": "刁四麻辣烫",
                "address": "青岛市黄岛区长江中路1号",
                "platform_url": "https://www.amap.com/place/one",
                "source": "https://www.amap.com/place/one",
            }],
            [{
                "storefront_name": "刁四藤椒麻辣烫",
                "address": "青岛市黄岛区长江中路1号",
                "platform_url": "https://map.baidu.com/place/two",
                "source": "https://map.baidu.com/place/two",
            }],
            [
                {
                    "storefront_name": f"刁四麻辣烫（测试{index}店）",
                    "address": f"青岛市黄岛区测试路{index}号",
                    "platform_url": f"https://example.com/{index}",
                    "source": f"https://example.com/{index}",
                }
                for index in range(5)
            ],
        ]

        merged = merge_merchant_candidates(batches)

        self.assertEqual(4, len(merged))
        self.assertEqual("刁四麻辣烫", merged[0]["storefront_name"])
        self.assertEqual(1, sum(item["address"].endswith("长江中路1号") for item in merged))

    def test_out_of_area_store_is_excluded_when_local_area_is_required(self):
        results = [{
            "title": "刁四藤椒麻辣烫（市南店）",
            "url": "https://www.amap.com/place/outside",
            "snippet": "地址：青岛市市南区香港中路10号 电话：0532-12345678",
        }]

        self.assertEqual(
            [],
            extract_merchant_candidates(results, "刁四麻辣烫", required_location="山东省青岛市黄岛区"),
        )

    def test_search_variant_does_not_overwrite_the_requested_official_name(self):
        results = [{
            "title": "刁四藤椒麻辣烫（黄岛店）",
            "url": "https://www.amap.com/place/diaosi-huangdao",
            "snippet": "地址：青岛市黄岛区长江中路266号 电话：0532-12345678",
        }]

        candidates = extract_merchant_candidates(
            results,
            "刁四麻辣烫",
            required_location="山东省青岛市黄岛区",
        )

        self.assertEqual(1, len(candidates))
        self.assertEqual("刁四麻辣烫", candidates[0]["storefront_name"])
        self.assertEqual("刁四藤椒麻辣烫（黄岛店）", candidates[0]["source_storefront_name"])

    def test_candidate_titles_are_normalized_into_store_name_and_fields(self):
        results = [
            {
                "title": "大家乐KTV(金鼎广场店) | 山东省青岛市黄岛区井冈山路198号利群金鼎广场3F(一楼专用电梯直达) 休闲玩乐",
                "url": "https://www.amap.com/place/one",
                "snippet": "地址：山东省青岛市黄岛区井冈山路198号利群金鼎广场3F 电话：0532-66061998 类型：KTV",
            },
            {
                "title": "大家乐KTV(融创店) 青岛市黄岛区 | 青岛市黄岛区滨海大道2777号融创茂F1层 | 0532-66061998",
                "url": "https://www.amap.com/place/three",
                "snippet": "地址：青岛市黄岛区滨海大道2777号融创茂F1层 电话：0532-66061998",
            },
            {
                "title": "[大家乐KTV]详细 | 青岛市黄岛区东岳东路与阅武路交叉路口往东约220米 | 13800000000",
                "url": "https://www.amap.com/place/two",
                "snippet": "地址：青岛市黄岛区东岳东路与阅武路交叉路口往东约220米 电话：13800000000",
            },
        ]

        candidates = extract_merchant_candidates(results, "大家乐")

        self.assertEqual(3, len(candidates))
        self.assertEqual("大家乐KTV(金鼎广场店)", candidates[0]["storefront_name"])
        self.assertEqual(
            "山东省青岛市黄岛区井冈山路198号利群金鼎广场3F",
            candidates[0]["address"],
        )
        self.assertEqual("0532-66061998", candidates[0]["store_phone"])
        self.assertEqual("大家乐KTV(融创店)", candidates[1]["storefront_name"])
        self.assertEqual("大家乐KTV", candidates[2]["storefront_name"])
        self.assertEqual("13800000000", candidates[2]["store_phone"])

    def test_extracts_store_address_from_map_title_when_snippet_has_no_address_label(self):
        results = [{
            "title": "星巴克咖啡(青岛融创茂店) | 山东省青岛市黄岛区滨海大道2777号融创茂一层",
            "url": "https://www.amap.com/place/starbucks-one",
            "snippet": "星巴克咖啡青岛融创茂店，咖啡馆，营业中",
        }]

        candidates = extract_merchant_candidates(results, "星巴克")

        self.assertEqual(1, len(candidates))
        self.assertEqual("星巴克咖啡(青岛融创茂店)", candidates[0]["storefront_name"])
        self.assertEqual(
            "山东省青岛市黄岛区滨海大道2777号融创茂一层",
            candidates[0]["address"],
        )

    def test_extracts_store_address_when_phone_precedes_address(self):
        results = [{
            "title": "星巴克（青岛黄岛佳世客店）攻略",
            "url": "https://touch.travel.qunar.com/dist/poi/5146205",
            "snippet": (
                "人均：46元。电话：86990511。"
                "地址：青岛市黄岛经济技术开发区长江中路419号。点评内容。"
            ),
        }]

        candidates = extract_merchant_candidates(results, "星巴克")

        self.assertEqual(1, len(candidates))
        self.assertEqual("星巴克（青岛黄岛佳世客店）", candidates[0]["storefront_name"])
        self.assertEqual(
            "青岛市黄岛经济技术开发区长江中路419号",
            candidates[0]["address"],
        )

    def test_strips_review_metadata_from_candidate_name_and_address(self):
        results = [{
            "title": (
                "星巴克(黄岛店) 人均: 暂无 口味: 暂无 环境: 暂无 "
                "服务: 暂无 营业时间: 暂无"
            ),
            "url": "https://map.360.cn/place/starbucks-huangdao",
            "snippet": (
                "地址：青岛市黄岛区黄岛经济技术开发区长江中路419号 "
                "具体位置 电话：0532-86996530"
            ),
        }]

        candidates = extract_merchant_candidates(results, "星巴克")

        self.assertEqual(1, len(candidates))
        self.assertEqual("星巴克(黄岛店)", candidates[0]["storefront_name"])
        self.assertEqual(
            "青岛市黄岛区黄岛经济技术开发区长江中路419号",
            candidates[0]["address"],
        )

    def test_extracts_evidence_backed_candidates_and_deduplicates(self):
        results = [
            {
                "title": "大家乐KTV(融创店)(青岛市黄岛区)地址电话-Amap",
                "url": "https://www.amap.com/place/B0LRHS8BD2",
                "snippet": "大家乐KTV(融创店) 地址: 青岛市黄岛区滨海大道2777号融创茂F1层 电话: 0532-66061998 类型: KTV",
            },
            {
                "title": "duplicate",
                "url": "https://www.amap.com/place/B0LRHS8BD2",
                "snippet": "地址: 青岛市黄岛区滨海大道2777号融创茂F1层",
            },
            {
                "title": "大家乐品牌介绍",
                "url": "https://example.com/brand",
                "snippet": "没有具体门店地址",
            },
            {
                "title": "unsafe",
                "url": "javascript:alert(1)",
                "snippet": "地址: 青岛市黄岛区测试路1号",
            },
        ]

        candidates = extract_merchant_candidates(results, "大家乐")

        self.assertEqual(1, len(candidates))
        self.assertEqual("大家乐KTV(融创店)", candidates[0]["storefront_name"])
        self.assertEqual("青岛市黄岛区滨海大道2777号融创茂F1层", candidates[0]["address"])
        self.assertEqual("0532-66061998", candidates[0]["store_phone"])
        self.assertEqual("https://www.amap.com/place/B0LRHS8BD2", candidates[0]["platform_url"])

    def test_candidate_list_is_capped_at_four(self):
        results = [
            {
                "title": f"大家乐KTV第{index}店",
                "url": f"https://example.com/shop/{index}",
                "snippet": f"地址: 青岛市黄岛区测试路{index}号 电话: 0532-1234567{index}",
            }
            for index in range(6)
        ]

        self.assertEqual(4, len(extract_merchant_candidates(results, "大家乐")))

    def test_news_article_with_brand_mention_is_not_a_store_candidate(self):
        results = [{
            "title": "City youth festival opens this week",
            "url": "https://news.example.com/story",
            "snippet": "HappyKTV sponsored the event 地址: Qingdao Huangdao Road 266 电话: 0532-12345678",
        }]

        self.assertEqual([], extract_merchant_candidates(results, "HappyKTV"))

    def test_brand_introduction_page_is_not_a_store_candidate(self):
        results = [{
            "title": "刁四麻辣烫品牌介绍",
            "url": "https://example.com/brand/diaosi",
            "snippet": "总部地址：青岛市黄岛区长江中路266号 品牌加盟与企业介绍",
        }]

        self.assertEqual(
            [],
            extract_merchant_candidates(
                results,
                "刁四麻辣烫",
                required_location="山东省青岛市黄岛区",
            ),
        )

    def test_subscription_search_uses_expected_payload_and_records_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "geo.db")
            captured = []

            def transport(url, headers, payload, timeout):
                captured.append((url, headers, payload, timeout))
                return {
                    "Result": {
                        "WebResults": [
                            {
                                "Title": "Test shop",
                                "Url": "https://example.com/shop",
                                "Snippet": "Public shop information",
                            }
                        ]
                    }
                }

            client = DoubaoSearchClient(
                api_key="test-key",
                db_path=db_path,
                monthly_limit=480,
                transport=transport,
            )

            results = asyncio.run(client.search("test shop Qingdao"))

            self.assertEqual("https://example.com/shop", results[0]["url"])
            self.assertEqual(1, len(captured))
            _, headers, payload, timeout = captured[0]
            self.assertEqual("Bearer test-key", headers["Authorization"])
            self.assertEqual("web", payload["SearchType"])
            self.assertEqual(6, payload["Count"])
            self.assertTrue(payload["Filter"]["NeedUrl"])
            self.assertLessEqual(timeout, 8)
            conn = sqlite3.connect(db_path)
            try:
                used = conn.execute(
                    "SELECT used_calls FROM doubao_search_usage"
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(1, used)

    def test_monthly_limit_stops_before_calling_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "geo.db")
            calls = []

            def transport(*args):
                calls.append(args)
                return {"Result": {"WebResults": []}}

            client = DoubaoSearchClient(
                api_key="test-key",
                db_path=db_path,
                monthly_limit=1,
                transport=transport,
            )
            asyncio.run(client.search("first query"))

            with self.assertRaises(SearchQuotaExceeded):
                asyncio.run(client.search("second query"))

            self.assertEqual(1, len(calls))

    def test_missing_key_never_calls_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            client = DoubaoSearchClient(
                api_key="",
                db_path=str(Path(tmp) / "geo.db"),
                transport=lambda *args: calls.append(args),
            )

            with self.assertRaises(ValueError):
                asyncio.run(client.search("query"))

            self.assertEqual([], calls)

    def test_merchant_resolver_uses_guarded_search_instead_of_chat_web_search(self):
        app_source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        endpoint = app_source.split('@app.post("/api/merchant/resolve")', 1)[1].split(
            '@app.post("/api/admin/orders")', 1
        )[0]

        self.assertIn("DOUBAO_SEARCH_CLIENT.search", endpoint)
        self.assertIn("build_merchant_search_queries", endpoint)
        self.assertIn("format_search_context", endpoint)
        self.assertIn("extract_merchant_candidates", endpoint)
        self.assertIn("required_location=location", endpoint)
        self.assertIn("merge_merchant_candidates", endpoint)
        self.assertIn('resolved["candidates"]', endpoint)
        self.assertNotIn("web_search_options", endpoint)


if __name__ == "__main__":
    unittest.main()
