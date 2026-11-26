# GEO 正式环境运维交接说明

> 用途：当项目负责人、开发人员或后续接手人员忘记部署细节时，以本文件作为正式环境的快速索引。
>
> 最后核对：2026-11-02（Asia/Shanghai）

## 1. 正式环境总览

| 项目 | 当前信息 |
| --- | --- |
| GitHub 仓库 | <https://github.com/beatricezhu6-byte/GEO-auto-check> |
| 正式客户端 | <https://geo.example.com> |
| 正式管理端 | <https://admin.example.com> |
| 正式服务器 | `YOUR_SERVER_IP` |
| 应用目录 | `/opt/geo-check` |
| Python 虚拟环境 | `/opt/geo-check/venv` |
| 系统服务 | `geo-check.service` |
| 服务运行用户 | `nginx` |
| 主数据库 | `/var/lib/geo-check/geo.db` |
| 数据库备份目录 | `/opt/geo-check/backups/` |

## 2. 数据库在哪里

正式数据保存在服务器上的 SQLite 数据库：

```text
/var/lib/geo-check/geo.db
```

它不在网站公开目录中，不能通过浏览器直接下载。当前文件归属为 `nginx:nginx`，权限为 `0640`，只有服务器上的授权用户和 GEO 服务可以读取。

数据库包含用户、检测任务、报告、订单、项目申请等正式业务数据。**不要把 `geo.db` 上传到 GitHub，也不要通过微信、邮件或网盘直接传输未加密的数据库文件。**

## 3. 管理员从哪里看数据库状态

1. 打开 <https://admin.example.com> 并登录管理员账号。
2. 进入管理后台的“数据状态”。
3. 可查看数据库连通性、完整性、结构版本、文件大小和最近检查时间。

安全边界：

- 数据库状态接口只允许管理端域名访问。
- 未登录访问会返回 `401`。
- 客户端域名访问管理数据库接口会返回 `404`。
- 页面只展示状态和统计，不展示密码、令牌、身份证号或数据库原始内容。

## 4. 常用检查命令

以下操作需要先用已授权的 SSH 密钥登录正式服务器。仓库中不得保存服务器密码、私钥或真实 `.env` 文件。

### 查看服务状态

```bash
systemctl status geo-check --no-pager
```

### 查看最近运行日志

```bash
journalctl -u geo-check -n 200 --no-pager
```

### 检查网站健康状态

```bash
curl -fsS https://geo.example.com/api/health
```

### 检查数据库完整性和结构

```bash
/opt/geo-check/venv/bin/python /opt/geo-check/manage_db.py \
  --database /var/lib/geo-check/geo.db check
```

## 5. 数据库备份

### 手动创建一次在线备份

```bash
backup="/opt/geo-check/backups/manual-$(date +%Y%m%d-%H%M%S)-geo.db"
/opt/geo-check/venv/bin/python /opt/geo-check/manage_db.py \
  --database /var/lib/geo-check/geo.db \
  backup --output "$backup"
```

备份完成后应再次执行数据库检查，并确认备份文件确实存在、大小正常。

### 当前备份说明

- 部署脚本会在变更前创建备份。
- 服务器内备份默认放在 `/opt/geo-check/backups/`。
- 同一台服务器上的备份只能防止误改和部分发布故障，**不能防止整台服务器或整块磁盘损坏**。

后续应补充：每天自动把加密备份复制到阿里云 OSS 或腾讯云 COS，设置保留周期，并至少每季度做一次恢复演练。

## 6. 发布和回滚原则

正式代码以 GitHub `main` 分支为准。发布前应：

1. 确认 GitHub Actions 检查通过。
2. 记录当前提交编号。
3. 备份数据库和当前代码。
4. 更新正式代码并安装新增依赖。
5. 执行数据库检查。
6. 重启 `geo-check.service`。
7. 验证客户端、管理端和 `/api/health`。

若发布后发生故障：

1. 先停止继续写入或重复发布。
2. 保存故障日志和当前数据库副本。
3. 将代码回退到上一个已验证的 Git 提交。
4. 只有在确认数据库损坏或迁移错误时，才使用最近备份恢复数据库。
5. 恢复后执行完整性检查，再启动服务并验证核心业务。

## 7. 安全注意事项

以下内容永远不能提交到 GitHub：

- SSH 私钥、服务器密码和管理员明文密码；
- `.env`、`.env.wechat` 等正式环境配置；
- 模型 API Key、短信密钥、支付私钥与证书；
- 正式数据库、数据库备份、身份证照片和营业执照原图；
- 用户手机号、身份证号、订单明细等个人或经营敏感数据。

GitHub 只保存代码、可公开的部署说明和不含秘密的配置模板。真实密钥应保存在服务器受保护的环境文件或云密钥管理服务中。

## 8. 忘记时先看哪里

1. **网站是否正常：**访问 <https://geo.example.com/api/health>。
2. **业务数据在哪：**`/var/lib/geo-check/geo.db`。
3. **后台看状态：**<https://admin.example.com> 的“数据状态”。
4. **代码在哪：**<https://github.com/beatricezhu6-byte/GEO-auto-check>。
5. **备份在哪：**服务器 `/opt/geo-check/backups/`。
6. **服务叫什么：**`geo-check.service`。

如果更换服务器、域名、数据库或备份方案，必须在同一次发布中同步更新本文件。

## 9. 单次检测收费开关

- 收费开关位于正式环境文件：`GEO_PAID_DETECTION_ENABLED`。
- 新注册用户始终默认 0 次检测；正式收费开关开启后，无可用次数的用户会在检测最后一步看到 ¥29.9 收银台。关闭收费开关只用于紧急止付，不恢复免费次数。
- `deploy/enable-paid-detection.sh` 会先备份环境文件，再开启收费、重启服务并验证公开配置；验证失败会自动回退。
- `deploy/geo-paid-enable.service` 和 `deploy/geo-paid-enable.timer` 是 2026-11-12 00:00（Asia/Shanghai）的一次性上线模板。
- 安装前必须先运行 `DRY_RUN=1 bash deploy/enable-paid-detection.sh`，并确认当前值、服务器时区和完整备份。
- 上线后检查 `/api/public/config`：`paid_detection_enabled=true`、`registration_credits=0`、`detect_price=29.9`。
- 若需紧急回退，将环境文件中的开关恢复为 `false` 并重启 `geo-check.service`；不得删除或回滚用户、订单、支付和报告数据。
