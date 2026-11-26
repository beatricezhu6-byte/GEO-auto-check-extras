# GEO 自动检测

面向本地商家的 AI 可见性检测与专业报告平台。系统通过真实模型样本，检查品牌在 AI 回答中的识别、提及和推荐情况。

- 客户端：<https://geo.example.com>
- 管理端：<https://admin.example.com>

## 正式环境资料

服务器目录、数据库位置、备份方法、检查命令和故障恢复步骤统一记录在 [《正式环境运维交接说明》](docs/OPERATIONS.md)。该文档不包含密码、私钥或正式环境密钥。

## 主要功能

- 商家注册、登录和独立数据空间
- AI 可见性检测与可归档报告
- 历史报告、权益、订单和预约
- 独立管理员后台
- 短信验证与微信支付对接

## 本地启动

需要 Python 3.10 或更高版本。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

本地访问地址：<http://127.0.0.1:8000>

## 配置与账号

`.env.example` 是可提交的配置模板；实际 `.env`、`.env.wechat`、支付证书和私钥都不得提交。

| 配置类别 | 放置位置 |
| --- | --- |
| 模型访问密钥 | 本机或服务器的 `.env` |
| 管理员账号与密码哈希 | 服务器环境变量 |
| 短信配置 | 服务器环境变量 |
| 微信支付私钥和证书 | 服务器受保护的 `secrets/` 目录 |

开发环境默认关闭正式支付。不要把真实支付、短信或模型密钥写进代码、README、Issue 或截图。

## 目录说明

| 位置 | 用途 |
| --- | --- |
| `app.py` | Web 服务、账户、订单、检测与报告接口 |
| `geo_core.py` | GEO 检测与评分逻辑 |
| `sms_service.py` | 短信验证服务 |
| `wechat_pay.py` | 微信支付签名、下单与回调 |
| `assets/` | 前端素材 |
| `deploy/` | 服务器和 Nginx 部署参考 |
| `test_ark.py`、`test_sms_flow.py` | 需要显式配置后才运行的集成验证 |

## 检查与发布

- `.github/workflows/verify.yml` 会在推送或创建合并请求时安装依赖并检查 Python 语法。
- 含真实模型、短信或支付调用的测试不会在 GitHub Actions 中自动运行。
- 重要上线前请更新 [CHANGELOG.md](CHANGELOG.md)，确认环境变量与回退标签。
