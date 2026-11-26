import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request


fd, db_path = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.unlink(db_path)
os.environ.update(
    GEO_DB_PATH=db_path,
    SMS_MODE="test",
    SMS_VERIFICATION_REQUIRED="true",
    SMS_CODE_SECRET="local-verification-secret-at-least-32-bytes",
    SMS_TEST_CODE="482731",
)

import uvicorn
from app import app


config = uvicorn.Config(app, host="127.0.0.1", port=8877, log_level="critical")
server = uvicorn.Server(config)
thread = threading.Thread(target=server.run, daemon=True)
thread.start()
base = "http://127.0.0.1:8877"
for _ in range(50):
    try:
        urllib.request.urlopen(base + "/api/sms/status")
        break
    except Exception:
        time.sleep(0.1)


def call(path, body=None, opener=None):
    client = opener or urllib.request.build_opener()
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        base + path, data=data, headers={"Content-Type": "application/json"}
    )
    with client.open(request) as response:
        return response.status, json.loads(response.read())


try:
    status = call("/api/sms/status")[1]
    phone = "13900001234"
    sent = call("/api/sms/send", {"phone": phone, "purpose": "register"})[1]
    try:
        call("/api/sms/send", {"phone": phone, "purpose": "register"})
        raise AssertionError("rate limit failed")
    except urllib.error.HTTPError as exc:
        assert exc.code == 429
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    registered = call(
        "/api/register",
        {
            "phone": phone,
            "sms_code": sent["test_code"],
            "password": "StrongPass88",
            "brand_name": "短信测试商户",
            "industry": "餐饮",
            "city": "青岛",
            "district": "市南区",
        },
        opener,
    )[1]
    call("/api/logout", {}, opener)
    login_sent = call("/api/sms/send", {"phone": phone, "purpose": "login"})[1]
    try:
        call("/api/login/sms", {"phone": phone, "sms_code": "000000"}, opener)
        raise AssertionError("wrong code accepted")
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
    logged_in = call(
        "/api/login/sms",
        {"phone": phone, "sms_code": login_sent["test_code"]},
        opener,
    )[1]
    me = call("/api/me", opener=opener)[1]
    assert status["enabled"] and status["required_for_register"]
    assert registered["ok"] and logged_in["ok"] and me["brand_name"] == "短信测试商户"
    try:
        call("/api/login/sms", {"phone": phone, "sms_code": login_sent["test_code"]}, opener)
        raise AssertionError("used code accepted twice")
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
    print("SMS_FLOW_OK")
finally:
    server.should_exit = True
    thread.join(5)
    try:
        os.remove(db_path)
    except OSError:
        pass
