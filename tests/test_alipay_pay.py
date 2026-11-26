import json
import unittest
from unittest.mock import patch
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from alipay_pay import AlipayClient, AlipayConfig, AlipayError


class StubSigningAlipayClient(AlipayClient):
    def _sign(self, params: dict[str, str]) -> str:
        return "test-signature"


class VerifiedGatewayAlipayClient(StubSigningAlipayClient):
    def _verify_gateway_response(self, content: str, signature: str) -> bool:
        return True


class StubGatewayAlipayClient(StubSigningAlipayClient):
    def __init__(self, config):
        super().__init__(config)
        self.requests = []

    def _gateway_request(self, method: str, biz_content: dict) -> dict:
        self.requests.append((method, biz_content))
        return {"code": "10000", "trade_status": "WAIT_BUYER_PAY", "out_trade_no": biz_content["out_trade_no"]}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.payload


class AlipayQrPaymentTests(unittest.TestCase):
    def make_config(self):
        return AlipayConfig(
            app_id="test-app",
            private_key_path="unused-private-key.pem",
            alipay_public_key_path="unused-public-key.pem",
            notify_url="https://geo.example/payments/alipay/notify",
            return_url="https://geo.example/portal/orders",
            product="page",
        )

    def test_query_order_uses_trade_query_for_the_requested_order(self):
        client = StubGatewayAlipayClient(self.make_config())

        result = client.query_order("GEO202611120001")

        self.assertEqual("WAIT_BUYER_PAY", result["trade_status"])
        self.assertEqual([
            ("alipay.trade.query", {"out_trade_no": "GEO202611120001"})
        ], client.requests)

    def test_close_order_uses_trade_close_for_the_requested_order(self):
        client = StubGatewayAlipayClient(self.make_config())

        client.close_order("GEO202611120002")

        self.assertEqual([
            ("alipay.trade.close", {"out_trade_no": "GEO202611120002"})
        ], client.requests)

    def test_gateway_query_rejects_unsigned_response(self):
        client = StubSigningAlipayClient(self.make_config())
        payload = json.dumps({
            "alipay_trade_query_response": {
                "code": "10000",
                "trade_status": "TRADE_SUCCESS",
                "out_trade_no": "GEO202611120003",
            }
        }).encode("utf-8")

        with patch("alipay_pay.urllib.request.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AlipayError):
                client.query_order("GEO202611120003")

    def test_gateway_error_preserves_alipay_sub_code(self):
        client = VerifiedGatewayAlipayClient(self.make_config())
        payload = json.dumps({
            "alipay_trade_query_response": {
                "code": "40004",
                "sub_code": "ACQ.TRADE_NOT_EXIST",
                "sub_msg": "交易不存在",
            },
            "sign": "verified",
        }, ensure_ascii=False).encode("utf-8")

        with patch("alipay_pay.urllib.request.urlopen", return_value=FakeResponse(payload)):
            with self.assertRaises(AlipayError) as raised:
                client.query_order("GEO202611120004")

        self.assertEqual("ACQ.TRADE_NOT_EXIST", raised.exception.code)
    def test_qr_payment_opens_mobile_checkout_without_desktop_embed(self):
        client = StubSigningAlipayClient(AlipayConfig(
            app_id="test-app",
            private_key_path="unused-private-key.pem",
            alipay_public_key_path="unused-public-key.pem",
            notify_url="https://geo.example/payments/alipay/notify",
            return_url="https://geo.example/portal/orders",
            product="page",
        ))

        url = client.create_qr_payment_url(
            "GEO202611110001", "GEO 单次检测", Decimal("29.90")
        )
        query = parse_qs(urlparse(url).query)
        biz_content = json.loads(query["biz_content"][0])

        self.assertEqual(["alipay.trade.wap.pay"], query["method"])
        self.assertEqual("QUICK_WAP_WAY", biz_content["product_code"])
        self.assertNotIn("qr_pay_mode", biz_content)
        self.assertNotIn("qrcode_width", biz_content)

    def test_page_product_still_controls_ordinary_desktop_checkout(self):
        client = StubSigningAlipayClient(AlipayConfig(
            app_id="test-app",
            private_key_path="unused-private-key.pem",
            alipay_public_key_path="unused-public-key.pem",
            notify_url="https://geo.example/payments/alipay/notify",
            return_url="https://geo.example/portal/orders",
            product="page",
        ))

        url = client.create_payment_url(
            "GEO202611110002", "GEO 单次检测", Decimal("29.90"), mobile=True
        )
        query = parse_qs(urlparse(url).query)
        biz_content = json.loads(query["biz_content"][0])

        self.assertEqual(["alipay.trade.page.pay"], query["method"])
        self.assertEqual("FAST_INSTANT_TRADE_PAY", biz_content["product_code"])


if __name__ == "__main__":
    unittest.main()
