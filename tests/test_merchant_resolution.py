import asyncio
import unittest

from geo_core import resolve_merchant_profile


class MerchantResolutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_lookup_returns_fallback_within_configured_deadline(self):
        async def lookup(_prompt):
            await asyncio.sleep(0.05)
            return "招牌简称：不应返回"

        result = await resolve_merchant_profile(
            "青岛大家乐KTV", "KTV", "山东省青岛市市南区", "香港中路街道",
            web_search_enabled=True,
            lookup=lookup,
            lookup_timeout=0.01,
        )

        self.assertEqual("alias_only", result["status"])
        self.assertIn("暂未核验到", result["notice"])

    async def test_disabled_lookup_returns_safe_alias_without_calling_provider(self):
        async def lookup(_prompt):
            raise AssertionError("disabled lookup must not call the provider")

        result = await resolve_merchant_profile(
            "北京市朝阳区春风面馆个体工商户",
            "餐饮服务",
            "北京市",
            "朝阳区",
            web_search_enabled=False,
            lookup=lookup,
        )

        self.assertEqual("春风面馆", result["storefront_name"])
        self.assertEqual("alias_only", result["status"])
        self.assertEqual("", result["address"])
        self.assertEqual("", result["store_phone"])
        self.assertEqual("基础", result["confidence"])

    async def test_enabled_lookup_returns_only_parser_verified_public_data(self):
        async def lookup(prompt):
            self.assertIn("春风面馆", prompt)
            return (
                "招牌简称：春风面馆\n"
                "详细地址：北京市朝阳区幸福路88号\n"
                "联系电话：010-12345678\n"
                "平台链接：https://example.com/shop/1\n"
                "来源：https://example.com/shop/1\n"
                "同店依据：名称、区域和电话一致"
            )

        result = await resolve_merchant_profile(
            "北京市朝阳区春风面馆个体工商户",
            "面馆",
            "北京市",
            "朝阳区",
            web_search_enabled=True,
            lookup=lookup,
        )

        self.assertEqual("verified", result["status"])
        self.assertEqual("北京市朝阳区幸福路88号", result["address"])
        self.assertEqual("010-12345678", result["store_phone"])
        self.assertEqual(3, result["verified_count"])
        self.assertEqual("已核验", result["confidence"])

    async def test_provider_annotation_can_supply_the_public_source_url(self):
        async def lookup(_prompt):
            return {
                "content": (
                    "招牌简称：大家乐KTV（黄岛家佳源店）\n"
                    "详细地址：山东省青岛市黄岛区长江中路308号B1层B1008号\n"
                    "联系电话：0532-88235556\n"
                    "平台链接：无\n"
                    "来源：无\n"
                    "同店依据：名称、区县和道路一致"
                ),
                "annotations": [
                    {"type": "url_citation", "url_citation": {"url": "https://www.amap.com/place/example"}}
                ],
            }

        result = await resolve_merchant_profile(
            "大家乐", "KTV", "山东省青岛市黄岛区", "长江中路",
            web_search_enabled=True,
            lookup=lookup,
        )

        self.assertEqual("verified", result["status"])
        self.assertEqual("山东省青岛市黄岛区长江中路308号B1层B1008号", result["address"])
        self.assertEqual("0532-88235556", result["store_phone"])
        self.assertEqual("https://www.amap.com/place/example", result["source"])

    async def test_lookup_failure_returns_same_safe_fallback(self):
        async def lookup(_prompt):
            raise TimeoutError("provider timed out")

        result = await resolve_merchant_profile(
            "北京市朝阳区春风面馆个体工商户",
            "面馆",
            "北京市",
            "朝阳区",
            web_search_enabled=True,
            lookup=lookup,
        )

        self.assertEqual("alias_only", result["status"])
        self.assertEqual("", result["address"])
        self.assertEqual("", result["store_phone"])
        self.assertEqual("基础", result["confidence"])


if __name__ == "__main__":
    unittest.main()
