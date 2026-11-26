# -*- coding: utf-8 -*-
"""
一键自检：验证 ARK_API_KEY + 模型名是否可用（零依赖，纯标准库）
用法（本机任一终端）：
  python test_ark.py
"""
import json, os, urllib.request

# 优先读 .env
key, model = "", ""
env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(env_path):
    for line in open(env_path, encoding="utf-8"):
        line = line.strip()
        if line.startswith("ARK_API_KEY="): key = line.split("=",1)[1].strip()
        if line.startswith("ARK_MODEL="): model = line.split("=",1)[1].strip()
if not key:
    key = os.getenv("ARK_API_KEY","")
if not model:
    model = os.getenv("ARK_MODEL","doubao-seed-1-6-250615")

print("Key:", key[:12] + "..." + key[-5:], "| Model:", model)

req = urllib.request.Request(
    "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
    data=json.dumps({
        "model": model,
        "messages": [{"role":"user","content":"请只回答两个字：在的"}],
        "max_tokens": 16,
    }).encode(),
    headers={"Authorization": f"Bearer {key}", "Content-Type":"application/json"},
    method="POST",
)
try:
    r = urllib.request.urlopen(req, timeout=30)
    data = json.loads(r.read().decode())
    print("✅ 调通！模型回复：", data["choices"][0]["message"]["content"])
except urllib.error.HTTPError as e:
    body = e.read().decode(errors="replace")
    print("❌ HTTP", e.code, "——", body[:500])
    if e.code == 404:
        print("   → 多半是模型名不对：去控制台「在线推理→已开通模型」抄准确模型ID，改 .env 的 ARK_MODEL")
    if e.code == 403:
        print("   → 多半是资源包未覆盖该模型/权限：确认账号资源包是文本 token，或开通该模型")
except Exception as e:
    print("❌ 连接失败：", e)
    print("   → 网络/代理问题。换到能出网的机器（比如你本机/ECS）再跑这个脚本。")
