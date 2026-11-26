"""Minimal WeChat Pay v3 Native-payment client.

This module deliberately contains no merchant credentials.  It only becomes
active when every required value is supplied through environment variables.
"""
import base64
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class WechatPayError(RuntimeError):
    pass


@dataclass(frozen=True)
class WechatPayConfig:
    mch_id: str
    app_id: str
    serial_no: str
    private_key_path: str
    platform_cert_path: str
    platform_public_key_path: str
    platform_public_key_id: str
    api_v3_key: str
    notify_url: str
    base_url: str = "https://api.mch.weixin.qq.com"

    @classmethod
    def from_env(cls) -> "WechatPayConfig":
        return cls(
            mch_id=os.getenv("WECHAT_MCH_ID", "").strip(),
            app_id=os.getenv("WECHAT_APP_ID", "").strip(),
            serial_no=os.getenv("WECHAT_MCH_SERIAL_NO", "").strip(),
            private_key_path=os.getenv("WECHAT_MCH_PRIVATE_KEY_PATH", "").strip(),
            platform_cert_path=os.getenv("WECHAT_PLATFORM_CERT_PATH", "").strip(),
            platform_public_key_path=os.getenv("WECHAT_PLATFORM_PUBLIC_KEY_PATH", "").strip(),
            platform_public_key_id=os.getenv("WECHAT_PLATFORM_PUBLIC_KEY_ID", "").strip(),
            api_v3_key=os.getenv("WECHAT_API_V3_KEY", "").strip(),
            notify_url=os.getenv("WECHAT_NOTIFY_URL", "").strip(),
            base_url=os.getenv("WECHAT_BASE_URL", "https://api.mch.weixin.qq.com").rstrip("/"),
        )

    def missing_for_native(self) -> list[str]:
        required = {
            "WECHAT_MCH_ID": self.mch_id,
            "WECHAT_APP_ID": self.app_id,
            "WECHAT_MCH_SERIAL_NO": self.serial_no,
            "WECHAT_MCH_PRIVATE_KEY_PATH": self.private_key_path,
            "WECHAT_PLATFORM_CERT_PATH or WECHAT_PLATFORM_PUBLIC_KEY_PATH": (
                self.platform_cert_path or self.platform_public_key_path
            ),
            "WECHAT_NOTIFY_URL": self.notify_url,
        }
        if self.platform_public_key_path:
            required["WECHAT_PLATFORM_PUBLIC_KEY_ID"] = self.platform_public_key_id
        return [name for name, value in required.items() if not value]

    def missing_for_notify(self) -> list[str]:
        required = {
            "WECHAT_MCH_ID": self.mch_id,
            "WECHAT_PLATFORM_CERT_PATH 或 WECHAT_PLATFORM_PUBLIC_KEY_PATH": (
                self.platform_cert_path or self.platform_public_key_path
            ),
            "WECHAT_API_V3_KEY": self.api_v3_key,
        }
        return [name for name, value in required.items() if not value]

    def expected_wechat_serial(self) -> str:
        return self.platform_public_key_id if self.platform_public_key_path else ""


class WechatPayClient:
    def __init__(self, config: WechatPayConfig):
        self.config = config

    def _merchant_private_key(self):
        try:
            with open(self.config.private_key_path, "rb") as f:
                return serialization.load_pem_private_key(f.read(), password=None)
        except OSError as exc:
            raise WechatPayError("未找到商户私钥文件，请检查 WECHAT_MCH_PRIVATE_KEY_PATH") from exc
        except ValueError as exc:
            raise WechatPayError("商户私钥文件无效或需要密码") from exc

    def _authorization(self, method: str, path: str, body: str) -> str:
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(16)
        message = f"{method}\n{path}\n{timestamp}\n{nonce}\n{body}\n".encode("utf-8")
        signature = self._merchant_private_key().sign(
            message, padding.PKCS1v15(), hashes.SHA256()
        )
        encoded = base64.b64encode(signature).decode("ascii")
        return (
            'WECHATPAY2-SHA256-RSA2048 '
            f'mchid="{self.config.mch_id}",nonce_str="{nonce}",timestamp="{timestamp}",'
            f'serial_no="{self.config.serial_no}",signature="{encoded}"'
        )

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) if payload is not None else ""
        request_headers = {
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": self._authorization(method, path, body),
        }
        if self.config.platform_public_key_id:
            request_headers["Wechatpay-Serial"] = self.config.platform_public_key_id
        request = urllib.request.Request(
            url=self.config.base_url + path,
            data=body.encode("utf-8") if body else None,
            method=method,
            headers=request_headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read()
                self._verify_wechat_signature(response.headers, raw)
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(raw).get("message", raw)
            except json.JSONDecodeError:
                detail = raw
            raise WechatPayError(f"微信支付下单失败：{detail}") from exc
        except urllib.error.URLError as exc:
            raise WechatPayError("无法连接微信支付服务，请检查服务器网络") from exc

    def create_native_order(self, order_no: str, description: str, amount_fen: int) -> dict[str, Any]:
        missing = self.config.missing_for_native()
        if missing:
            raise WechatPayError("微信支付尚未配置：" + "、".join(missing))
        result = self._request("POST", "/v3/pay/transactions/native", {
            "appid": self.config.app_id,
            "mchid": self.config.mch_id,
            "description": description[:127],
            "out_trade_no": order_no,
            "notify_url": self.config.notify_url,
            "amount": {"total": amount_fen, "currency": "CNY"},
        })
        if not result.get("code_url"):
            raise WechatPayError("微信支付未返回二维码地址")
        return result

    def query_order(self, order_no: str) -> dict[str, Any]:
        missing = self.config.missing_for_native()
        if missing:
            raise WechatPayError("微信支付尚未配置：" + "、".join(missing))
        encoded_order_no = urllib.parse.quote(order_no, safe="")
        encoded_mch_id = urllib.parse.quote(self.config.mch_id, safe="")
        return self._request(
            "GET", f"/v3/pay/transactions/out-trade-no/{encoded_order_no}?mchid={encoded_mch_id}"
        )

    def close_order(self, order_no: str) -> None:
        missing = self.config.missing_for_native()
        if missing:
            raise WechatPayError("微信支付尚未配置：" + "、".join(missing))
        encoded_order_no = urllib.parse.quote(order_no, safe="")
        self._request(
            "POST", f"/v3/pay/transactions/out-trade-no/{encoded_order_no}/close",
            {"mchid": self.config.mch_id},
        )

    def _platform_public_key(self):
        if self.config.platform_public_key_path:
            try:
                with open(self.config.platform_public_key_path, "rb") as f:
                    return serialization.load_pem_public_key(f.read())
            except OSError as exc:
                raise WechatPayError("未找到微信支付公钥，请检查 WECHAT_PLATFORM_PUBLIC_KEY_PATH") from exc
            except ValueError as exc:
                raise WechatPayError("微信支付公钥格式无效") from exc
        try:
            with open(self.config.platform_cert_path, "rb") as f:
                certificate = x509.load_pem_x509_certificate(f.read())
            return certificate.public_key()
        except OSError as exc:
            raise WechatPayError("未找到微信支付平台证书，请检查 WECHAT_PLATFORM_CERT_PATH") from exc
        except ValueError as exc:
            raise WechatPayError("微信支付平台证书格式无效") from exc

    def _verify_wechat_signature(self, headers: Any, body: bytes) -> None:
        timestamp = headers.get("Wechatpay-Timestamp", "")
        nonce = headers.get("Wechatpay-Nonce", "")
        signature = headers.get("Wechatpay-Signature", "")
        serial = headers.get("Wechatpay-Serial", "")
        expected_serial = self.config.expected_wechat_serial()
        if not timestamp or not nonce or not signature or not serial:
            raise WechatPayError("微信支付响应缺少验签信息")
        if expected_serial and serial != expected_serial:
            raise WechatPayError("微信支付响应公钥 ID 不匹配")
        try:
            signed_message = timestamp.encode() + b"\n" + nonce.encode() + b"\n" + body + b"\n"
            self._platform_public_key().verify(
                base64.b64decode(signature), signed_message, padding.PKCS1v15(), hashes.SHA256()
            )
        except Exception as exc:
            raise WechatPayError("微信支付响应验签失败") from exc

    def parse_notification(self, headers: Any, body: bytes) -> dict[str, Any]:
        self._verify_wechat_signature(headers, body)
        missing = self.config.missing_for_notify()
        if missing:
            raise WechatPayError("微信支付回调尚未配置：" + "、".join(missing))
        timestamp = headers.get("Wechatpay-Timestamp", "")
        nonce = headers.get("Wechatpay-Nonce", "")
        signature = headers.get("Wechatpay-Signature", "")
        if not timestamp or not nonce or not signature:
            raise WechatPayError("微信支付回调缺少验签头")
        try:
            signed_message = timestamp.encode() + b"\n" + nonce.encode() + b"\n" + body + b"\n"
            self._platform_public_key().verify(
                base64.b64decode(signature), signed_message, padding.PKCS1v15(), hashes.SHA256()
            )
        except Exception as exc:
            raise WechatPayError("微信支付回调验签失败") from exc
        try:
            envelope = json.loads(body.decode("utf-8"))
            resource = envelope["resource"]
            plaintext = AESGCM(self.config.api_v3_key.encode("utf-8")).decrypt(
                resource["nonce"].encode("utf-8"),
                base64.b64decode(resource["ciphertext"]),
                resource.get("associated_data", "").encode("utf-8"),
            )
            return json.loads(plaintext.decode("utf-8"))
        except Exception as exc:
            raise WechatPayError("微信支付回调内容解密失败") from exc
