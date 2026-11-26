# GEO Auto Check Extras

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Status](https://img.shields.io/badge/status-archived-lightgrey)

从早期开发分支提取的 GEO 自动检测技术模块归档。个人所有，按模块保存，方便复用、对照和二次开发。

本仓库不是开箱即用的完整应用。需要某个能力时，把对应模块和测试复制到你的工程里即可。

## Contents

| 分类 | 主要文件 | 用途 |
| --- | --- | --- |
| 付费检测 | `paid_checkout.py`、`order_expiry.py`、`free_credit_migration.py` | 订单创建、支付检查、过期处理、额度迁移 |
| 后台任务 | `detection_jobs.py`、`rollout.py` | 异步检测任务、批量发布与执行控制 |
| 搜索与识别 | `doubao_search.py`、`tests/test_doubao_search.py` | 商户候选抓取、来源标注、手机号与地址解析 |
| 账号与安全 | `account_bridge.py`、`security_hardening.py`、`operational_safety.py` | 外部账号绑定、登录失败限制、运营安全约束 |
| 支付接入 | `alipay_pay.py`、`wechat_pay.py` | 支付宝 / 微信支付签名、下单、回调与验签 |
| 核心逻辑 | `geo_core.py`、`database.py`、`sms_service.py` | 评分、数据存储、短信验证码流程 |
| 历史归档 | `archived-branches/feat-alipay-production/` | 另一条分支中的可用文件与测试 |
| 配套资料 | `docs/`、`deploy/`、`tests/` | 设计记录、部署参考、单元测试 |

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

按需取用模块，不建议把整个归档目录直接当线上服务部署。

## Tests

```bash
python -m unittest discover -s tests
```

部分用例需要本地 `.env` 或外部服务配置；未配置时会跳过或失败，不影响模块代码本身阅读。

## Notes

- 所有域名、服务器地址、品牌与公司信息均已替换为示例值。
- `.env.example` 只是配置模板，不含真实密钥、证书或账号。
- 少数历史文件存在早期编码损坏，未收录。
- 本仓库为技术归档，不承诺持续维护或向后兼容。
