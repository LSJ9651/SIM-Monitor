# SIM-Monitor V1.0 开源项目分析与整体开发计划

## 1. 输入与现状

- 需求基线：`SIM-Monitor PRD.md`
- 项目一：`research/telecom-phone-device-id-tools`（MIT）
- 项目二：`research/ChinaTelecomMonitor`（AGPL-3.0）
- 已验证链路：`research/verify_deviceid_chain.py` 及真实账号 live 验证结果。

真实账号已经证明以下链路成立：

`项目一短信授权 DeviceId -> 项目二可信设备登录（loginType=4） -> 取得 Token -> qryImportantData -> to_summary -> userFluxPackage`

因此本项目不会重新猜测电信协议，而是直接封装这两个项目中已经验证的协议细节。

## 2. 两个开源项目源码分析

### 2.1 telecom-phone-device-id-tools

- `tools/telecom_auth/telecom.py`
  - 用 `md5("CT_IOS_11_" + 手机号)` 生成项目一 DeviceId。
  - 支持获取滑块、AES-ECB 加密滑块轨迹、验证滑块、发送短信、短信登录（loginType=2）、服务密码验证设备（loginType=4）。
  - 仅允许访问 `189.cn` 的官方接口，HTTPS 校验，不跟随重定向。
- `tools/telecom_auth/server.py`、`sessions.py`、`security.py`
  - 内存会话、10 分钟过期、每个手机号只保留一个授权会话。
  - 限制短信发送次数、验证码尝试次数、密码验证次数，避免重复触发。
- `tools/telecom_auth/static/*`
  - 提供人工拖动滑块、短信验证码和服务密码验证页面。
- 可复用部分：滑块与短信协议、DeviceId 生成规则、会话状态机、前端滑块几何计算。
- 不适合直接照搬部分：独立的 8765 服务和临时明文访问令牌；SIM-Monitor 将把它整合进自己的管理员登录体系和添加账户流程，DeviceId 不返回给浏览器。

### 2.2 ChinaTelecomMonitor

- `telecom_class.py`
  - v1 可信设备登录 `userLoginNormal`，已适配 `device_id` 分支（当前仓库内唯一未提交改动）。
  - `qry_important_data()`、`user_flux_package()` 查询地址和请求字段。
  - `to_summary()` 负责把余额、通用/专用流量、语音和流量包转为标准化数据。
  - `trans_number()` 为 Caesar +2 编码。
- `telecom_monitor.py`
  - 定时脚本、缓存 Token、Token 失效后重登、告警消息拼装。
  - 配置和登录信息以 JSON 明文落盘，不满足 PRD 的安全要求。
- `app/api_server.py`
  - Flask API 每次从明文 `login_info.json` 读取密码和 Token，无多账户、历史、认证。
- `notify.py`
  - 多渠道通知实现，体量较大，V1 不整体复制。
- 可复用部分：电信登录请求格式、查询请求格式、响应解析规则、Token 失效判断、流量单位换算。
- 需要重写部分：SQLite 持久化、加密凭证、多账户隔离、自动重登、历史记录、统一调度、通知去重、Web 管理后台、备份恢复、Docker 部署。

### 2.3 许可证与合规结论

- 项目一为 MIT，可复用，但必须保留版权和许可声明。
- 项目二为 GNU AGPL-3.0。SIM-Monitor 将复用并改写其电信协议和解析逻辑，因此 SIM-Monitor 整体按 **AGPL-3.0** 发布，并保留两个项目的版权、许可证和来源说明。
- 新增 `THIRD_PARTY_NOTICES.md` 和 `LICENSE`，明确代码来源。

### 2.4 PRD 与源码差异及处理

| 差异 | 影响 | V1 方案 |
|---|---|---|
| PRD 要求添加账户时直接完成短信授权，项目一独立运行在 8765 | 项目二没有滑块和短信流程 | 在 SIM-Monitor 后端内置授权会话，复用项目一协议；前端内嵌滑块向导 |
| 项目二把 Token、密码明文写入 JSON | 不满足 PRD 安全要求 | 使用 AES-256-GCM 加密写入 SQLite，密钥来自环境变量 |
| 项目二没有多账户、历史和调度 | 不能满足管理需求 | FastAPI + SQLite + APScheduler 从零构建业务层 |
| PRD 推荐 httpx，项目二使用 requests 并调整 SSL 安全级别 | 189.cn 旧 TLS 加密套件可能导致连接失败 | 使用 `httpx.Client` + 自定义 SSLContext（`DEFAULT:@SECLEVEL=1` + certifi），已对三个官方域名完成 TLS 连通验证 |
| 项目二查询 `qry_important_data` 的 `headerInfos.code` 为 `userFluxPackage` | 这是已验证请求的一部分 | 原样保留，不擅自修正 |
| 项目二 `to_summary` 依赖 `flowList` 若干中文文案字段，缺失时会抛异常 | 上游文案变动会导致解析失败 | 保留已验证路径，同时增加字段容错；核心字段缺失明确返回解析失败，不编造数据 |
| PRD 不要求保存运营商原始响应 | 长期存储原始响应会扩大敏感面 | 只保存规范化后的余额、流量、语音和套餐明细 |

## 3. 总体架构

```
Vue 3 + TypeScript + Element Plus + ECharts
                 │  /api
                 ▼
       FastAPI（单进程，127.0.0.1:8000）
   ┌─────────────┼──────────────┬───────────────┐
   │             │              │               │
账户/授权       查询服务        APScheduler     通知服务
   │             │              │               │
   ├──── 电信协议适配（项目一 + 项目二已验证逻辑）
   ├──── AES-256-GCM 凭证加密
   └──── SQLite（WAL）+ 在线备份
```

- 单容器部署：Docker 多阶段构建前端，Python 运行 FastAPI 并托管前端静态文件。
- 不引入 Redis、Celery、PostgreSQL、消息队列。
- 所有电信请求串行执行；APScheduler 只创建一个全局查询任务计划。
- 数据目录 `/app/data` 持久化数据库、备份和日志。

## 4. 数据库设计

核心表：

- `admin`：管理员 Argon2 密码哈希。
- `admin_sessions`：服务端会话哈希、CSRF Token、最后活跃时间、过期时间。
- `auth_rate_limits`：连续登录失败计数与锁定时间。
- `accounts`：手机号、备注、启用状态、删除时间、授权状态、最近查询状态与最新成功数据。
- `credentials`：加密的服务密码、DeviceId、Token、完整登录信息；只允许通过服务层解密。
- `query_history`：每次查询的触发方式、状态、错误、标准化余额/流量/语音和摘要。
- `package_history`：关联查询记录的流量包及产品明细。
- `notification_settings`：渠道、推送字段、阈值。
- `notification_events`：异常事件去重与恢复状态。
- `notification_logs`：发送结果和脱敏错误。
- `system_settings`：调度配置、调度状态、保留期限。
- `scheduler_runs`：计划执行记录，`slot_key` 唯一约束防止同一计划重复执行。

写操作使用显式事务；查询失败只写失败记录，不覆盖账户上次成功数据；永久删除账户时级联删除关联历史。

## 5. 后端模块与 API

- `app/config.py`：环境变量配置。
- `app/database.py`：SQLite 连接、事务、建表、迁移。
- `app/crypto.py`：AES-256-GCM 凭证加解密。
- `app/security.py`：Argon2、Session、CSRF、失败锁定。
- `app/telecom/auth.py`：滑块、短信、loginType=2、DeviceId 会话。
- `app/telecom/client.py`：loginType=4 可信登录、重要数据、流量包、重试与错误分类。
- `app/telecom/parser.py`：余额/流量/语音/套餐标准化。
- `app/services/accounts.py`：账户与凭证管理。
- `app/services/query.py`：查询编排、Token 自动重登、历史写入、通知判定。
- `app/services/onboarding.py`：内存授权会话与添加/重新授权流程。
- `app/services/scheduler.py`：全局 APScheduler 调度、错过后补跑一次、去重。
- `app/services/notifications.py`：Email / Telegram 渠道、字段渲染、测试、去重。
- `app/services/backup.py`：SQLite 在线备份、恢复、校验。
- `app/api/*`：认证、账户、授权、仪表盘、历史、调度、通知、系统管理 API。

API 统一使用 `/api` 前缀，认证使用 HttpOnly 服务端 Session Cookie；非 GET 管理接口要求 `X-CSRF-Token`。API 错误统一返回 `{"error": {"code": "...", "message": "..."}}`，不返回敏感原文。

## 6. 前端页面与接口映射

| 页面 | 主要接口 |
|---|---|
| 登录/首次设置 | `/api/auth/status`、`/api/auth/setup`、`/api/auth/login`、`/api/auth/session` |
| 仪表盘 | `/api/dashboard`、`/api/accounts/{id}/query` |
| 账户管理 | `/api/accounts*`、`/api/onboarding/*` |
| 历史数据 | `/api/history`、`/api/history/{id}`、ECharts 趋势图 |
| 定时任务 | `/api/scheduler`、`/api/scheduler/run-now` |
| 通知设置 | `/api/notifications/settings`、`/test`、`/logs` |
| 系统设置 | `/api/system/status`、`/settings`、`/logs`、`/backups*` |

添加账户向导集成滑块验证、短信验证码、服务密码/备注、可信登录和首次真实查询；页面不显示 DeviceId、密码和完整 Token。

## 7. 查询与自动登录流程

1. 从 SQLite 解密 Token 和登录信息。
2. 调用 `qryImportantData`；如返回 `X201`，用已保存 DeviceId 执行 loginType=4，更新 Token 后最多重试一次。
3. 解析并校验余额、流量、语音。
4. 调用 `userFluxPackage`；同样支持一次重登重试。
5. 解析流量包明细。
6. 在单个事务中保存成功记录、流量包并更新账户最新数据。
7. 任一步失败：保存失败记录和脱敏错误，保留上次成功数据，增加连续失败计数，不阻断其他账户。
8. 如 DeviceId 登录返回设备未信任/3006，标记授权失效并触发异常通知。

## 8. 开发阶段与验收

1. **基础骨架与安全层**：配置、SQLite、加密、认证、CSRF、文档、许可证。测试：建库、加密、首次设置、登录锁定、Cookie 属性。
2. **电信协议适配**：滑块/短信授权、可信登录、查询、解析、重登、字段一致性。测试：mock 请求字段与项目一/项目二一致；3006、无 Token、X201、解析缺字段。
3. **账户与历史业务**：添加/重新授权、启用停用、软删除恢复、永久删除、历史与包明细。测试：隔离、失败不覆盖、软删除不参与调度。
4. **调度与通知**：固定间隔、每日多时间、北京时间、重启恢复、错过补跑一次、去重、邮件/Telegram、阈值与异常去重。测试：重复 slot、并发保护、通知降噪。
5. **仪表盘与前端**：全部六个管理页面、滑块授权向导、图表、响应式布局。测试：`npm run build`、前后端接口联调。
6. **备份恢复与部署**：备份/恢复校验、Dockerfile、docker-compose、README、`.env.example`。测试：Compose 启动、健康检查、数据持久化。
7. **最终验收**：全量自动化测试；在不使用真实凭据的情况下验证所有逻辑；需要真实短信/滑块/服务密码/通知令牌的环节给出明确人工操作步骤，不伪造通过。

## 9. 风险与应对

- 电信接口非公开且可能变化：保留已验证请求字段，所有解析错误显式暴露并记录，不生成假数据。
- Token/DeviceId 泄露：凭证加密存储；日志脱敏；前端不显示完整凭证。
- 短信风控：同一授权会话只能发送一次，限制验证码和密码尝试。
- 时区与调度：数据库保存 UTC，APScheduler 固定 `Asia/Shanghai`，计划 slot 唯一。
- SQLite 并发：WAL、短事务、查询串行、备份使用 SQLite backup API。
- AGPL 合规：仓库整体使用 AGPL-3.0，保留第三方声明和源码可获取性说明。
