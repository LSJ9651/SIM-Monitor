# SIM-Monitor

SIM-Monitor 是一个面向个人使用的中国电信 SIM 卡监控应用，用于管理多个电信手机号，查询话费余额、通用/专用流量、语音用量和套餐流量包明细，查看历史趋势，并通过邮件、Telegram 或飞书接收通知。

快速流程：**添加手机号 → 定时或手动查询 → 查看历史 / 接收通知**

> [!IMPORTANT]
> 手机号的滑块验证和短信验证码必须由账户本人在模拟官方验证流程中完成。SIM-Monitor 不提供自动识别、绕过或代收验证码能力。

## 界面示例

<table>
  <tr>
    <td align="center" valign="middle">
      <img src="docs/images/notification-settings.png" alt="通知设置与消息预览" height="320">
    </td>
    <td align="center" valign="middle">
      <img src="docs/images/feishu-message-example.jpg" alt="飞书消息推送示例" height="320">
    </td>
  </tr>
  <tr>
    <td align="center">通知设置与消息预览</td>
    <td align="center">飞书消息推送示例</td>
  </tr>
</table>

## 功能

- **账户管理**：管理多个中国电信手机号，支持启用、停用、软删除、恢复、永久删除和备注。
- **可信设备授权**：通过官方滑块、短信验证码和服务密码生成 DeviceId，使用可信设备登录并保存加密 Token。
- **自动查询**：查询话费余额、流量总额、通用/专用流量、语音剩余与总量、流量包和产品明细；失败不会覆盖上一次成功数据。
- **Token 自动恢复**：检测 `X201` 等失效响应后，使用已保存 DeviceId 自动重新登录并重试一次。
- **全局定时任务**：固定间隔或每日多个时间点，统一使用北京时间；重启后恢复计划，停机期间错过的任务只补跑最新一次。
- **历史数据**：余额和流量趋势图、查询记录、失败记录与套餐明细，默认保留 365 天并可配置。
- **多渠道通知**：支持 SMTP 邮件、Telegram Bot 和飞书自定义机器人 Webhook；支持定时汇总、手动查询结果、异常提醒、阈值和测试通知。
- **推送字段配置**：9 个可选字段，支持字段开关与消息预览；消息按字段逐行输出。
- **安全**：Argon2 管理员密码、30 分钟服务端 Session、CSRF 防护、登录失败锁定、AES-256-GCM 凭证加密和日志脱敏。
- **数据保护**：SQLite 在线备份、Web 下载与恢复、CLI 备份/恢复、管理员密码重置。
- **轻量部署**：Docker Compose 一键部署，SQLite 数据持久化，服务仅监听本机回环地址。

## 架构

```text
浏览器（Vue 3 + Element Plus + ECharts）
                │  /api（Cookie + CSRF）
                ▼
       FastAPI（127.0.0.1:8000）
   ┌────────────┼───────────────┬──────────────┐
账户/授权      查询编排        APScheduler    通知服务
   │            │               │              │
   ├──── 中国电信协议适配（滑块/短信/可信登录/余额/流量/流量包）
   ├──── AES-256-GCM 凭证加密
   └──── SQLite（WAL）+ 在线备份
```

项目结构：

```text
SIM-Monitor/
├── backend/
│   ├── app/
│   │   ├── api/             # REST API 路由
│   │   ├── services/        # 账户、查询、授权、调度、通知、备份
│   │   ├── telecom/         # 电信协议适配与数据解析
│   │   ├── security.py      # Argon2、Session、CSRF、失败锁定
│   │   ├── crypto.py        # AES-256-GCM 凭证加密
│   │   ├── database.py      # SQLite 表结构与事务
│   │   └── cli.py           # 管理命令
│   ├── tests/               # pytest 自动化测试
│   └── requirements.txt
├── frontend/                # Vue 3 + TypeScript 管理后台
├── docs/                    # 架构、API、数据库和测试文档
├── data/                    # 运行时数据（Git 忽略）
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── LICENSE
└── THIRD_PARTY_NOTICES.md
```

更多文档：

- [技术架构](docs/ARCHITECTURE.md)
- [API 说明](docs/API.md)
- [数据库结构](docs/DATABASE.md)
- [测试报告](docs/TEST_REPORT.md)
- [发布与版本管理](docs/RELEASING.md)

当前稳定版本：`v1.0.0`。正式版本使用 SemVer 标签发布，并同步提供 Docker Hub 和 GHCR 镜像。

## 环境要求

- 服务器：Linux，2 核 CPU、2 GB 内存，Docker + Docker Compose。
- 浏览器：现代桌面浏览器或手机浏览器；管理后台优先适配桌面端并兼容移动端。
- 本地开发（可选）：Python 3.12、Node.js 20+。

## 快速开始（Docker Compose）

### 1. 准备配置

```bash
cp .env.example .env
```

生成加密密钥（任选一种）：

```bash
# 先用 Docker 构建应用镜像，再生成
docker compose build sim-monitor
docker compose run --rm sim-monitor python -m app.cli generate-key

# 或本机有 Python 时
python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

将输出填入 `.env` 的 `SIM_ENCRYPTION_KEY`。该密钥用于加密 DeviceId、Token 和服务密码，不要提交到 Git，也不要丢失；丢失后需要重新授权或使用同密钥备份恢复。

设置文件权限并准备数据目录：

```bash
chmod 600 .env
mkdir -p data
sudo chown -R 1000:1000 data
```

容器内应用以 UID/GID 1000 运行。Windows Docker Desktop 一般无需执行 `chown`。

### 2. 构建并启动

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/health
```

健康检查返回：

```json
{"status":"ok","version":"1.0.0"}
```

### 使用 Docker Hub 预构建镜像

也可以直接使用公开镜像，不需要在服务器上构建。生产 Compose 默认固定使用 `1.0.0`，可以在 `.env` 中指定版本：

```env
SIM_IMAGE=lsj9651/sim-monitor
SIM_IMAGE_TAG=1.0.0
```

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
```

升级或回滚只需要修改 `SIM_IMAGE_TAG`，再执行上面的命令：

```bash
SIM_IMAGE_TAG=1.0.1 docker compose -f docker-compose.prod.yml pull
SIM_IMAGE_TAG=1.0.1 docker compose -f docker-compose.prod.yml up -d
```

发布流程、镜像标签规则和回滚步骤见 [发布与版本管理](docs/RELEASING.md)。

### 3. 通过 SSH 隧道访问

服务只绑定服务器的 `127.0.0.1:8000`，不会直接暴露到公网。在本地电脑执行：

```bash
ssh -L 8000:127.0.0.1:8000 用户名@服务器IP
```

保持隧道连接后，浏览器打开 <http://127.0.0.1:8000>。

首次访问会要求设置管理员密码。密码只要求非空，最长 128 个字符，使用 Argon2 哈希保存；此后每次访问都需要登录，空闲 30 分钟后 Session 自动失效。

### 4. 添加第一个中国电信手机号

1. 进入“账户管理”，点击“添加手机号”。
2. 输入 11 位电信号码和可选备注，点击“获取滑块”。
3. 手动拖动官方滑块完成验证，然后点击“发送短信”。
4. 输入收到的 6 位短信验证码并提交；每个授权会话只能发送一次短信，验证码最多尝试 5 次。
5. 输入中国电信服务密码。
6. 点击“完成登录并首次查询”。系统会生成并加密保存 DeviceId，完成可信设备登录，并立即查询真实余额、流量和流量包数据。

授权成功后，页面不会显示完整 DeviceId 或 Token。如果登录成功但首次查询失败，账户仍会保留，并显示失败原因，可稍后手动查询或重新授权。

## 日常使用

| 页面 | 主要功能 |
|---|---|
| 仪表盘 | 账户数量、异常数、余额汇总、流量概览、最近失败和下次定时任务 |
| 账户管理 | 手动查询、修改备注、重新授权、启用/停用、软删除/恢复、永久删除 |
| 历史数据 | 筛选手机号和时间范围，查看余额/流量趋势与实际查询明细 |
| 定时任务 | 固定间隔或每日多时间点、下次执行时间、最近运行结果、立即查询全部 |
| 通知设置 | 通知渠道、触发规则、推送字段、异常阈值、消息预览、测试通知和日志 |
| 系统设置 | 管理员密码、历史保留期限、状态信息、备份下载/恢复和运行日志 |

定时任务页面会保留未保存的本地草稿；后台自动刷新只更新调度状态和执行记录，不会覆盖正在编辑的表单。点击显式“刷新”会提示是否放弃未保存修改。

## 通知配置

通知凭据只从服务器环境变量读取，不保存在数据库或 Web 页面中。

### 邮件（SMTP）

```env
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=user@example.com
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=user@example.com
SMTP_USE_TLS=true
SMTP_USE_SSL=false
```

### Telegram

```env
TELEGRAM_BOT_TOKEN=123456:replace-with-bot-token
TELEGRAM_CHAT_ID=123456789
```

### 飞书群机器人（Webhook）

1. 在飞书群中打开“群设置”→ “机器人”→ “添加机器人”→ “自定义机器人”。
2. 复制机器人 V2 Webhook 地址，格式为 `https://open.feishu.cn/open-apis/bot/v2/hook/...`。
3. 如果启用了签名校验，同时复制签名密钥。
4. 在 `.env` 中设置：

```env
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/your-webhook-token
FEISHU_WEBHOOK_SECRET=可选，开启签名校验时填写
```

如果机器人启用了“自定义关键词”安全设置，建议填写 `SIM-Monitor`。

修改 `.env` 后重建容器：

```bash
docker compose up -d --force-recreate
```

然后在“通知设置”页面选择渠道、填写接收配置、保存并点击“发送测试通知”。测试失败不会伪造成功，原因会写入通知日志。

### 推送字段

消息正文每个字段单独一行；批量或多账户查询时，不同账户之间空一行。

| 字段 | 默认 | 消息格式 |
|---|---:|---|
| 手机 | 开启 | `手机：<手机号>` |
| 余额 | 开启 | `余额：<金额> 元`，保留两位小数 |
| 已用/总流量 | 开启 | `已用/总流量：<已用流量> / <总流量>`，总流量 = 通用 + 专用 |
| 剩余通用流量 | 开启 | `剩余通用流量：<剩余或 -超出> / <通用总额>` |
| 剩余专用流量 | 开启 | `剩余专用流量：<剩余或 -超出> / <专用总额>`；接口未返回时显示 `剩余专用流量：无` |
| 剩余语音通话 | 开启 | `剩余语音通话：<剩余分钟> / <总分钟>` |
| 流量包/产品名 | 关闭 | `流量包/产品名：<包名>（<产品名>）` |
| 状态 | 关闭 | `状态：成功` 或 `状态：失败` |
| 查询时间 | 开启 | `查询时间：<北京时间>` |

格式规则：

- 流量按大小自动显示为 MB 或 GB，并统一保留一位小数；超出部分显示为负数，例如 `-1.0 GB / 30.0 GB`。
- 同一个包内重复的产品名只显示一次，多个产品用顿号分隔，多个包之间用分号分隔；包标题缺失时显示“其他”。
- 专用流量数据存在时按真实数值显示；确认接口没有返回时显示“无”。
- 邮件、Telegram 和飞书使用同一套消息内容格式。

### 触发规则

- **定时查询汇总**：开启“定时查询完成后推送结果”后，计划任务完成时推送汇总。
- **手动查询结果**：开启“手动查询完成后推送结果”后，单个账户手动查询或“立即查询全部”完成时推送。
- **异常提醒**：支持余额低于阈值、剩余流量低于阈值、连续失败达到阈值、电信授权失效等提醒。
- 持续异常去重，异常恢复后再次出现才会重新通知；通知失败不影响查询结果保存。

## 运维命令

### 启动、停止和日志

```bash
docker compose stop
docker compose start
docker compose down
docker compose logs -f --tail=200
docker compose up -d --build
```

### 状态检查

```bash
docker compose exec sim-monitor python -m app.cli status
```

### 备份与恢复

Web 方式：进入“系统设置”，点击“立即备份”，下载备份文件；恢复时上传备份，系统会先创建当前数据库的安全备份，然后恢复并注销全部会话。

CLI 方式：

```bash
# 创建备份，文件位于 /app/data/backups/
docker compose exec sim-monitor python -m app.cli backup

# 恢复前建议先停止服务
docker compose stop sim-monitor
docker compose run --rm sim-monitor python -m app.cli restore /app/data/backups/<备份文件名>
docker compose start sim-monitor
```

恢复备份时必须使用相同的 `SIM_ENCRYPTION_KEY`，否则加密凭证无法解密。

### 重置管理员密码

```bash
docker compose exec sim-monitor python -m app.cli reset-password
```

按提示输入两次新密码，所有已有登录会话会被注销。该命令只通过服务器终端或 SSH 执行。

### 清理历史

在“系统设置”调整保留天数并点击“立即清理过期记录”，或执行：

```bash
docker compose exec sim-monitor python -m app.cli cleanup
```

清理只删除过期的查询历史、套餐明细和通知日志，不会删除账户、有效凭证和设置。系统每日 03:15（北京时间）自动执行保留清理。

## 本地开发与测试

### 后端

```bash
cd backend
python -m venv ../.venv
../.venv/Scripts/python -m pip install -r requirements.txt   # Windows
# Linux/macOS: ../.venv/bin/python -m pip install -r requirements.txt

cd ..
$env:PYTHONPATH = "backend"                                  # Windows PowerShell
.\.venv\Scripts\python.exe -m pytest backend/tests
```

本地启动后端：

```powershell
$env:SIM_ENCRYPTION_KEY = "your-long-random-key"
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 前端

```bash
cd frontend
npm install
npm run dev      # 开发服务器，/api 代理到 127.0.0.1:8000
npm run build    # 构建到 frontend/dist，由 FastAPI 托管
```

## 安全说明

- 服务默认只监听 `127.0.0.1:8000`，通过 SSH 隧道访问；不要将端口直接映射到公网。
- `SIM_ENCRYPTION_KEY`、SMTP 密码、Telegram Bot Token、飞书 Webhook URL 和签名密钥只保存在服务器 `.env`。
- DeviceId、Token 和服务密码使用 AES-256-GCM 加密存储。
- 日志自动脱敏手机号、长十六进制凭证、Bearer Token、密码字段、Telegram Bot URL 和飞书 Webhook Token。
- Session Cookie 为 HttpOnly、SameSite=Strict；使用 HTTPS 或可信 TLS 终止时可设置 `SIM_SECURE_COOKIES=true`。
- 数据库和备份文件限制权限；不要上传数据库、`.env` 或备份到公共位置。
- 不长期保存运营商原始响应，只保存规范化后的业务数据。

## 已知限制

- 仅支持中国电信，不支持中国移动和中国联通。
- 单个管理员使用，不提供多用户、角色和公开注册。
- 滑块和短信验证码必须人工完成。
- 电信接口属于非公开接口，可能随官方调整而变化；解析失败会明确报错且不覆盖上次成功数据。
- 套餐月付金额暂未接入；当前可查询流量、语音、余额和流量包/产品信息。
- 专用流量或语音字段是否可用取决于电信接口返回；缺失时不会伪造数据。
- 通知渠道支持 SMTP、Telegram 和飞书自定义机器人；暂不支持飞书企业自建应用、微信等。
- 备份恢复需要原加密密钥；忘记密钥后已有加密凭证无法恢复。

## 许可

SIM-Monitor 采用 **GNU Affero General Public License v3.0（AGPL-3.0）**。电信登录与查询解析实现参考并改编自 `ChinaTelecomMonitor`（AGPL-3.0），同时保留 `telecom-phone-device-id-tools`（MIT）的版权与许可声明。详见 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
