# SIM-Monitor 技术架构说明

## 1. 设计目标

- 单机个人部署，目标环境 2 核 2 GB Linux。
- 优先复用两个开源项目已验证的中国电信协议，不重复实现接口细节。
- 以 SQLite 为唯一持久化组件，不引入 Redis、Celery、PostgreSQL、消息队列或独立微服务。
- 所有敏感凭证加密保存，日志和前端不暴露 DeviceId、Token、服务密码或完整原始响应。

## 2. 组件与目录

### 2.1 FastAPI 应用

入口：`backend/app/main.py`（`uvicorn app.main:app`），应用工厂：`backend/app/factory.py`。

- `config.py`：环境变量与数据目录配置。
- `database.py`：SQLite 连接、WAL、外键、显式事务和表结构。
- `crypto.py`：AES-256-GCM 凭证加密；密钥由 `SIM_ENCRYPTION_KEY` 派生。
- `security.py`：Argon2 密码哈希、服务端 Session、CSRF、登录失败锁定。
- `deps.py`：认证与 CSRF FastAPI 依赖。
- `api/`：认证、账户、授权会话、历史、调度、通知、系统管理、仪表盘路由。
- `services/`：业务编排。
- `telecom/`：中国电信协议与响应解析。
- `cli.py`：通过 SSH 执行的密码重置、备份、恢复、清理和状态命令。

### 2.2 电信适配层

- `telecom/transport.py`：基于 `httpx.Client`，只允许访问三个官方 `189.cn` 域名和限定路径；配置 `DEFAULT:@SECLEVEL=1` + certifi 以兼容官方旧 TLS 套件；查询接口有限重试，登录有限重试，短信发送不自动重试。
- `telecom/auth.py`：改编自 `telecom-phone-device-id-tools`（MIT）的滑块、AES-ECB 滑块字段加密、短信登录、DeviceId 生成。
- `telecom/client.py`：改编自 `ChinaTelecomMonitor`（AGPL-3.0）的可信设备登录（`loginType=4`）、`qryImportantData`、`userFluxPackage` 请求格式、Token 失效检测、登录结果提取。
- `telecom/parser.py`：规范化余额、流量、语音、流量明细和流量包；核心字段缺失明确抛出解析错误，不编造数据。

### 2.3 业务服务

- `AccountService`：账户列表、启停、软删除/恢复/永久删除、加密凭证读写、历史查询。
- `OnboardingService`：内存授权会话（10 分钟 TTL），先滑块再短信再服务密码；每个手机号只保留一个会话；限制短信发送次数、验证码尝试（5 次）和服务密码尝试（5 次）；DeviceId 只在服务器内部流转，不返回前端。
- `QueryService`：查询编排；Token 失效时用加密保存的 DeviceId 自动重登并最多重试一次；成功时单事务保存查询历史、套餐明细和账户最新数据；失败只写失败记录且保留上次成功数据。
- `QueryJobManager`：单 worker 串行队列，按账户防重复提交；手动查询、全部查询、定时查询统一进入队列。
- `SchedulerService`：APScheduler `BackgroundScheduler`，固定 `Asia/Shanghai`；持久化计划和上次计划 slot；`scheduler_runs.slot_key` 唯一防重复；启动后检查停机期间错过的最新 slot 并只补跑一次。
- `NotificationService`：邮件 SMTP、Telegram 和飞书群机器人 Webhook 渠道，模板字段可选；飞书支持可选签名校验；异常事件表去重，恢复后清除，再次发生可重新通知；通知失败只记录日志，不影响查询数据。
- `BackupService`：SQLite backup API 在线备份、完整性校验、恢复前自动创建安全备份；恢复后清空会话。
- `DashboardService` / `SettingsService`：汇总仪表盘数据和系统状态/日志。

## 3. 添加账户调用链

1. 管理员在 Web 端输入手机号，`POST /api/onboarding/challenge`。
2. 后端 `OnboardingService` 创建内存授权会话，调用项目一协议获取滑块图片。
3. 前端展示图片并人工拖动；`POST /api/onboarding/{id}/send-sms` 提交归一化距离、轨迹、起止时间。
4. 后端使用滑块 `extra` 中的 AES 密钥加密字段，向电信验证滑块并请求短信；同一会话重复发送会被拒绝。
5. 前端提交 6 位验证码，`POST /api/onboarding/{id}/verify-sms`；后端执行 `loginType=2` 短信登录，成功后仅在服务端保存候选 DeviceId。
6. 前端提交服务密码，`POST /api/onboarding/{id}/complete`；后端执行 `loginType=4`：
   - `deviceUid = "3" + phone`
   - `androidId = caesar(device_id, +2)`
   - `authentication = caesar(password, +2)`
   - `phoneNum` / `userLoginName = caesar(phone, +2)`
   - RSA 明文：`iPhone 14 15.4.0{device_id[:12]}{phone}{timestamp}{password}0$$$0.`
7. 验证 `responseData.resultCode == "0000"` 和非空 Token；AES-256-GCM 加密服务密码、DeviceId、Token 和登录信息。
8. 创建或更新账户并立即执行一次真实查询；即使首次查询失败，授权信息仍保留且状态显示为查询异常，不伪装成功。

## 4. 查询与 Token 自动重登

```
读取加密凭证并解密
        │
        ▼
qryImportantData ──X201──► 使用 DeviceId 自动 loginType=4 ──3006/失败──► 标记 auth_invalid + 通知
        │ 成功                         │ 成功
        ▼                              ▼
规范化余额/流量/语音          更新加密 Token 后重试一次
        │
        ▼
userFluxPackage ──X201──► 同上（一次查询最多重登一次）
        │ 成功
        ▼
解析流量包 → 单事务写 history/package/accounts → 异步/同步通知评估
```

失败规则：

- 解析失败、网络失败、接口异常：写失败历史，`last_error` 更新，连续失败计数 +1，**不覆盖** `latest_*` 成功数据。
- `DeviceId` 不可用/3006：账户状态标记 `auth_invalid`，触发异常事件，需重新授权。
- 一个账户失败不会影响其他账户的查询循环。

## 5. 调度与重启恢复

- 计划配置保存于 `system_settings.schedule`：`enabled`、`mode`（interval/daily）、`interval_minutes`、`daily_times`。
- 状态保存于 `system_settings.schedule_state`：`active_since`、`last_claimed_slot_at`、`last_run_at`、`last_status`、`last_error`。
- 时间计算显式使用 `ZoneInfo("Asia/Shanghai")`，数据库存储 UTC ISO 时间。
- 固定间隔：以 `active_since` 为锚点按间隔计算下一次计划时间。
- 每日时间：以 CronTrigger 按北京时间触发每个时间点。
- 每次触发前向 `scheduler_runs` 插入 `slot_key`，唯一约束保证同一计划 slot 只执行一次。
- 启动时标记上次中断的 `running` 记录为失败，并检查锚点以来最新一个到期 slot；若尚未 claim，则只补跑一次最新计划。
- 所有账户串行执行，单账户失败不中断后续账户。

## 6. 安全模型

- 访问路径：服务器回环 `127.0.0.1:8000` + SSH 隧道 + Web 密码。
- 管理员密码：Argon2id 哈希。
- 连续 5 次失败锁定 15 分钟。
- 服务端 Session：数据库保存 SHA-256 Token 哈希，30 分钟空闲过期；Cookie 为 HttpOnly、SameSite=Strict，可配置 Secure。
- 所有非 GET 管理接口强制 `X-CSRF-Token`。
- 凭证字段使用 AES-256-GCM 加密并带认证标签，密文格式 `v1:<base64>`。
- 日志过滤器脱敏手机号、长十六进制、Bearer Token、密码字段、Telegram Bot Token URL 和飞书 Webhook Token。飞书 Webhook URL 与签名密钥只存在服务器环境变量，不进入数据库或 API 响应。
- 静态响应设置 CSP、X-Frame-Options、nosniff、Referrer-Policy。

## 7. 部署形态

- 多阶段 Dockerfile：Node 22 构建前端 → Python 3.12-slim 运行 FastAPI 并托管 `frontend/dist`。
- 容器内 Uvicorn 监听 `0.0.0.0:8000`；Docker Compose 仅发布 `127.0.0.1:8000:8000`，从主机视角满足只监听回环地址。
- `./data` 映射 `/app/data`，包含 SQLite 数据库、备份、日志。
- 健康检查访问 `/health`。
