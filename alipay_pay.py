"""Small, dependency-light Alipay website payment client.

Credentials are read from server-side environment variables only.  The client
supports RSA2 key mode and certificate/public-key files for response and
notification verification.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


class AlipayError(RuntimeError):
    def __init__(self, message: str, *, code: str = ""):
        super().__init__(message)
        self.code = str(code or "")


@dataclass(frozen=True)
class AlipayConfig:
    app_id: str
    private_key_path: str
    alipay_public_key_path: str
    notify_url: str
    return_url: str
    seller_id: str = ""
    product: str = "page"
    gateway: str = "https://openapi.alipay.com/gateway.do"

    @classmethod
    def from_env(cls) -> "AlipayConfig":
        return cls(
            app_id=os.getenv("ALIPAY_APP_ID", "").strip(),
            private_key_path=os.getenv("ALIPAY_APP_PRIVATE_KEY_PATH", "").strip(),
            alipay_public_key_path=os.getenv("ALIPAY_PUBLIC_KEY_PATH", "").strip(),
            notify_url=os.getenv("ALIPAY_NOTIFY_URL", "").strip(),
            return_url=os.getenv("ALIPAY_RETURN_URL", "").strip(),
            seller_id=os.getenv("ALIPAY_SELLER_ID", "").strip(),
            product=os.getenv("ALIPAY_PAYMENT_PRODUCT", "page").strip().lower(),
            gateway=os.getenv("ALIPAY_GATEWAY", "https://openapi.alipay.com/gateway.do").strip(),
        )

    def missing(self) -> list[str]:
        required = {
            "ALIPAY_APP_ID": self.app_id,
            "ALIPAY_APP_PRIVATE_KEY_PATH": self.private_key_path,
            "ALIPAY_PUBLIC_KEY_PATH": self.alipay_public_key_path,
            "ALIPAY_NOTIFY_URL": self.notify_url,
            "ALIPAY_RETURN_URL": self.return_url,
        }
        return [name for name, value in required.items() if not value]


class AlipayClient:
    def __init__(self, config: AlipayConfig):
        self.config = config

    def _private_key(self):
        try:
            with open(self.config.private_key_path, "rb") as handle:
                return serialization.load_pem_private_key(handle.read(), password=None)
        except (OSError, ValueError) as exc:
            raise AlipayError("支付宝应用私钥文件不存在或格式无效") from exc

    def _public_key(self):
        try:
            with open(self.config.alipay_public_key_path, "rb") as handle:
                value = handle.read()
            if b"BEGIN CERTIFICATE" in value:
                return x509.load_pem_x509_certificate(value).public_key()
            return serialization.load_pem_public_key(value)
        except (OSError, ValueError) as exc:
            raise AlipayError("支付宝公钥或支付宝公钥证书不存在或格式无效") from exc

    @staticmethod
    def _canonical(params: dict[str, str], exclude_sign_type: bool = False) -> str:
        excluded = {"sign"}
        if exclude_sign_type:
            excluded.add("sign_type")
        return "&".join(
            f"{key}={value}" for key, value in sorted(params.items())
            if value not in (None, "") and key not in excluded
        )

    def _sign(self, params: dict[str, str]) -> str:
        signature = self._private_key().sign(
            self._canonical(params).encode("utf-8"), padding.PKCS1v15(), hashes.SHA256()
        )
        return base64.b64encode(signature).decode("ascii")

    def verify(self, params: dict[str, str]) -> bool:
        signature = params.get("sign", "")
        if not signature:
            return False
        try:
            self._public_key().verify(
                base64.b64decode(signature),
                self._canonical(params, exclude_sign_type=True).encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except (InvalidSignature, ValueError):
            return False

    @staticmethod
    def _response_content(raw: str, response_key: str) -> str:
        marker = json.dumps(response_key, ensure_ascii=False) + ":"
        start = raw.find(marker)
        if start < 0:
            marker = json.dumps(response_key, ensure_ascii=False) + ": "
            start = raw.find(marker)
        if start < 0:
            raise AlipayError("支付宝订单查询响应格式无效")
        start += len(marker)
        while start < len(raw) and raw[start].isspace():
            start += 1
        if start >= len(raw) or raw[start] != "{":
            raise AlipayError("支付宝订单查询响应格式无效")
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(raw)):
            char = raw[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return raw[start:index + 1]
        raise AlipayError("支付宝订单查询响应格式无效")

    def _verify_gateway_response(self, content: str, signature: str) -> bool:
        if not signature:
            return False
        try:
            self._public_key().verify(
                base64.b64decode(signature),
                content.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except (InvalidSignature, ValueError):
            return False

    def create_payment_url(
        self,
        order_no: str,
        subject: str,
        amount: Decimal,
        mobile: bool = False,
        embedded: bool = False,
        force_wap: bool = False,
    ) -> str:
        missing = self.config.missing()
        if missing:
            raise AlipayError("支付宝支付尚未配置：" + "、".join(missing))
        use_wap = force_wap or self.config.product == "wap" or (
            self.config.product == "auto" and mobile
        )
        method = "alipay.trade.wap.pay" if use_wap else "alipay.trade.page.pay"
        biz_content = {
            "out_trade_no": order_no,
            "total_amount": f"{amount:.2f}",
            "subject": subject[:256],
            "product_code": "QUICK_WAP_WAY" if use_wap else "FAST_INSTANT_TRADE_PAY",
        }
        if use_wap:
            biz_content["quit_url"] = self.config.return_url
        elif embedded:
            biz_content["qr_pay_mode"] = "4"
            biz_content["qrcode_width"] = 220
        params = {
            "app_id": self.config.app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "notify_url": self.config.notify_url,
            "return_url": self.config.return_url,
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        params["sign"] = self._sign(params)
        return self.config.gateway + "?" + urllib.parse.urlencode(params)

    def create_qr_payment_url(self, order_no: str, subject: str, amount: Decimal) -> str:
        """Create a mobile cashier URL for users scanning the desktop QR."""
        return self.create_payment_url(
            order_no, subject, amount, mobile=True, embedded=False, force_wap=True
        )

    def _gateway_request(self, method: str, biz_content: dict) -> dict:
        missing = self.config.missing()
        if missing:
            raise AlipayError("支付宝支付尚未配置：" + "、".join(missing))
        response_key = method.replace(".", "_") + "_response"
        params = {
            "app_id": self.config.app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "biz_content": json.dumps(biz_content, ensure_ascii=False, separators=(",", ":")),
        }
        params["sign"] = self._sign(params)
        request = urllib.request.Request(
            self.config.gateway,
            data=urllib.parse.urlencode(params).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read().decode("utf-8")
                payload = json.loads(raw)
        except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AlipayError("无法查询支付宝订单状态") from exc
        result = payload.get(response_key)
        if not isinstance(result, dict):
            raise AlipayError("支付宝订单查询响应格式无效")
        content = self._response_content(raw, response_key)
        if not self._verify_gateway_response(content, str(payload.get("sign") or "")):
            raise AlipayError("支付宝订单查询响应验签失败")
        if str(result.get("code") or "") != "10000":
            raise AlipayError(
                str(result.get("sub_msg") or result.get("msg") or "支付宝订单查询失败"),
                code=str(result.get("sub_code") or result.get("code") or ""),
            )
        return result

    def query_order(self, order_no: str) -> dict:
        return self._gateway_request("alipay.trade.query", {"out_trade_no": order_no})

    def close_order(self, order_no: str) -> None:
        self._gateway_request("alipay.trade.close", {"out_trade_no": order_no})
