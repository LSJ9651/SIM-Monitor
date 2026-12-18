# SIM-Monitor API 说明

## 通用约定

- 基础路径：`/api`
- 请求/响应格式：JSON（备份下载除外）。
- 认证：登录或首次设置成功后，服务端设置 HttpOnly Cookie `sim_monitor_session`；所有管理接口都需要该 Cookie。
- CSRF：所有 `POST` / `PUT` / `PATCH` / `DELETE` 管理接口（除公开的 `/api/auth/setup`、`/api/auth/login`）必须带请求头 `X-CSRF-Token`，值来自登录/会话接口返回的 `csrf_token`。
- 错误格式：

```json
{
  "error": {
    "code": "ACCOUNT_NOT_FOUND",
    "message": "账户不存在"
  }
}
```

- 参数校验错误统一返回 HTTP 422，错误码 `VALIDATION_ERROR`，不回显敏感输入。
- 时间：数据库和 API 原始时间为 UTC ISO 8601；前端统一按 `Asia/Shanghai` 显示。

## 公开接口

### GET /health

健康检查。

```json
{"status":"ok","version":"1.0.0"}
```

### GET /api/auth/status

检查是否首次启动。

```json
{"setup_required":true}
```

### POST /api/auth/setup

首次启动设置管理员密码（仅当尚无管理员时可用）。

```json
{"password":"任意非空密码，最长128字符"}
```

成功返回 `{"authenticated":true,"csrf_token":"..."}` 并设置 Cookie。

### POST /api/auth/login

```json
{"password":"管理员密码"}
```

成功返回 `{"authenticated":true,"csrf_token":"..."}`。连续失败 5 次锁定 15 分钟，返回 HTTP 429 `LOGIN_LOCKED`。

## 会话接口

### GET /api/auth/session

需要登录。返回 `{"authenticated":true,"csrf_token":"..."}`。

### POST /api/auth/logout

需要登录 + CSRF。注销当前 Session 并删除 Cookie。

### POST /api/auth/change-password

需要登录 + CSRF。

```json
{"current_password":"当前密码","new_password":"新密码"}
```

修改成功后所有旧会话失效，并返回新的 `csrf_token` 与 Cookie。

## 账户管理

### GET /api/accounts?include_deleted=false

返回 `{"items":[...]}`。账户字段包含手机号、备注、状态、余额、流量、查询状态、最近时间等，不包含 DeviceId、Token、密码。

### GET /api/accounts/{account_id}

返回单个账户详情（含最近的规范化摘要 `latest_summary`）。

### PATCH /api/accounts/{account_id}

```json
{"note":"新备注"}
```

### POST /api/accounts/{account_id}/query

将单个账户加入串行查询队列，返回 HTTP 202；若该手机号正在查询或有批量查询任务运行，返回 HTTP 409 `QUERY_BUSY`。

### POST /api/accounts/{account_id}/enable

启用账户，使其重新参与定时查询。

### POST /api/accounts/{account_id}/disable

停用账户，不再参与定时查询；仍允许手动查询。

### POST /api/accounts/{account_id}/delete

软删除：设置 `deleted_at`、停用并隐藏于默认列表；历史数据保留。

### POST /api/accounts/{account_id}/restore

恢复软删除账户；恢复后重新参与全局查询计划。

### POST /api/accounts/{account_id}/permanent-delete

```json
{"confirm_phone":"完整11位手机号"}
```

永久删除账户并级联清理凭证、查询历史、套餐历史和通知事件。手机号不匹配返回 400 `PHONE_CONFIRM_MISMATCH`。

## 短信授权与添加账户

授权会话保存在后端内存中，默认 10 分钟过期；同一手机号只保留一个会话。DeviceId 不会返回给浏览器。

### POST /api/onboarding/challenge

```json
{"phone":"15312345678","account_id":null}
```

`account_id` 用于对已有账户重新授权；新增账户时省略或传 `null`。

返回：

```json
{
  "session_id": "43位随机字符串",
  "challenge": {
    "background_img": "base64或dataURL",
    "slider_img": "base64或dataURL",
    "background_width": 340,
    "background_height": 200,
    "slider_width": 60,
    "slider_height": 200
  }
}
```

### POST /api/onboarding/{session_id}/refresh

刷新滑块，返回新的 `challenge`。如果上次短信发送失败且尚未成功发送，会清除失败状态以允许重试。

### POST /api/onboarding/{session_id}/send-sms

```json
{
  "distance": 0.25,
  "track": "0.100#0.000#1700000000000%0.250#0.000#1700000000100",
  "start_time": 1700000000000,
  "end_time": 1700000000100
}
```

- `distance`：归一化水平距离，0 ~ 1。
- `track`：每段 `水平#垂直#毫秒时间戳`，用 `%` 连接；必须由前端真实拖动产生。
- 同一会话只能成功发送一次短信；重复请求返回 409 `SMS_ALREADY_REQUESTED`。

### POST /api/onboarding/{session_id}/verify-sms

```json
{"code":"123456"}
```

短信登录成功后返回 `{"sms_verified":true}`；验证码最多尝试 5 次。DeviceId 只在服务端内部保存。

### POST /api/onboarding/{session_id}/complete

```json
{"service_password":"电信服务密码","note":"主卡"}
```

执行可信设备登录、加密保存凭证、创建/更新账户并立即执行一次真实查询。返回：

```json
{
  "account": {"id":1,"phone":"15312345678","status":"normal","query_status":"success"},
  "initial_query": {
    "status": "success",
    "history_id": 1,
    "summary": {"balance_yuan": 24.90},
    "packages": []
  }
}
```

若登录成功但首次查询失败，接口仍返回 200，但 `account.query_status` 为 `failed`、`account.status` 为 `query_error`，`initial_query.status` 为 `failed`，不会把账户标记为正常。

### DELETE /api/onboarding/{session_id}

取消授权并清除内存会话。

## 仪表盘

### GET /api/dashboard

返回：

- `stats`：账户总数、启用数、异常数、余额汇总。
- `accounts`：账户列表及当前余额/流量。
- `recent_failures`：最近 10 条失败查询。
- `schedule`：全局计划开关、下次执行、最近执行状态、队列忙碌状态。

## 历史数据

### GET /api/history

查询参数：

- `account_id`：可选。
- `start` / `end`：`YYYY-MM-DD` 或带时区的 ISO 时间；日期按北京时间解释。
- `status`：`success` / `failed` / `running`。
- `limit`：1 ~ 1000，默认 50。
- `offset`：默认 0。

返回 `{"items":[...],"total":123,"limit":50,"offset":0}`。

### GET /api/history/trends

查询参数：`account_id`（必填）、`start`、`end`、`limit`（默认 500，最大 1000）。

只返回成功记录的余额、流量、语音和流量包数量，按时间升序，用于趋势图。

### GET /api/history/{history_id}

返回单条记录详情，包括 `summary` 和 `packages`（及每个包的产品明细）。

## 定时任务

### GET /api/scheduler

返回：

- `schedule`：`enabled`、`mode`、`interval_minutes`、`daily_times`。
- `next_run_at` / `next_run_at_beijing`。
- `last_run_at` / `last_status` / `last_error`。
- `timezone`: `"Asia/Shanghai"`。
- `busy`、`runs`（最近 20 次执行记录）。

### PUT /api/scheduler

```json
{
  "enabled": true,
  "mode": "daily",
  "interval_minutes": 120,
  "daily_times": ["08:00", "20:00"]
}
```

- `mode`：`interval` 或 `daily`。
- `interval_minutes`：1 ~ 1440。
- `daily_times`：最多 12 个 `HH:MM` 且不能重复。
- 保存后立即重新安排调度并重置计划锚点。

### POST /api/scheduler/run-now

手动查询全部启用且未删除账户；返回 202 `{"accepted":true,"run_id":...}`。若当前有查询任务则返回 409 `QUERY_BUSY`。

### GET /api/scheduler/runs?limit=20

返回最近计划执行记录。

## 通知设置

### GET /api/notifications/settings

返回通知开关、渠道、接收地址、阈值、推送字段、服务器渠道就绪状态（`readiness.email`、`readiness.telegram`、`readiness.feishu`，只返回布尔值，不返回密钥）。

### PUT /api/notifications/settings

```json
{
  "enabled": true,
  "channel": "email",
  "email_to": "owner@example.com",
  "telegram_chat_id": "",
  "notify_on_schedule": true,
  "notify_on_anomaly": true,
  "notify_on_manual": false,
  "low_balance_yuan": 10,
  "low_flow_mb": 1024,
  "consecutive_failure_threshold": 3,
  "fields": [
    "phone",
    "balance",
    "flow_used_total",
    "common_remaining_total",
    "special_remaining_total",
    "voice_remaining_total",
    "query_time"
  ]
}
```

`notify_on_manual=true` 时，单个手动查询和“立即查询全部”完成后会通过当前通知渠道推送结果摘要（仍需 `enabled=true` 且渠道可用）。

`fields` 可用值：`phone`、`balance`、`flow_used_total`、`common_remaining_total`、`special_remaining_total`、`voice_remaining_total`、`packages_products`、`query_status`、`query_time`。默认开启除 `packages_products`、`query_status` 外的 7 项；旧的 `flow_total`、`flow_used`、`flow_remaining`、`packages` 配置会自动回退到新默认组合。流量数值保留一位小数，超出部分使用负数显示。

`channel` 可用值：`none`、`email`、`telegram`、`feishu`。选择 `feishu` 时不需要在请求体中传 Webhook；服务器从环境变量 `FEISHU_WEBHOOK_URL`（飞书自定义机器人 V2 Webhook）和可选的 `FEISHU_WEBHOOK_SECRET`（签名校验密钥）读取配置。

### POST /api/notifications/test

使用当前已保存的设置发送测试通知（即使 `enabled=false` 也允许测试）。选择飞书时成功返回 `{"sent":true,"channel":"feishu"}`；未配置服务器凭据或发送失败时返回 502 `NOTIFICATION_TEST_FAILED`，并在通知日志记录失败。

### GET /api/notifications/logs?limit=50

最近通知发送记录。

### GET /api/notifications/events?limit=50

异常事件及是否持续中、最近发送时间、最近错误。

## 系统管理

### GET /api/system/status

返回版本、数据库大小、数据目录、时区、保留期限、通知渠道是否已配置、最近备份、调度状态和服务器时间；不返回任何密钥。

### GET /api/system/settings

```json
{"retention_days":365}
```

### PUT /api/system/settings

```json
{"retention_days":365}
```

范围 1 ~ 3650 天。

### POST /api/system/retention/cleanup

立即清理过期历史和通知日志，返回 `{"deleted_query_records":n}`。

### GET /api/system/logs?lines=200

返回最近日志行（最多 500 行）。日志经过手机号、长十六进制、Bearer Token 等自动脱敏。

### GET /api/system/backups

返回备份文件列表（文件名、大小、北京时间、下载地址）。

### POST /api/system/backups

创建 SQLite 在线备份并返回元数据。

### GET /api/system/backups/{name}

下载备份文件（`application/vnd.sqlite3`）。文件名必须匹配 `sim-monitor-YYYYMMDD-HHMMSS.sqlite3` 且位于备份目录内，防止路径穿越。

### POST /api/system/backups/{name}/restore

```json
{"confirm": true}
```

恢复前自动创建当前库安全备份、校验备份完整性、暂停调度并等待查询队列空闲。恢复完成后清空所有登录会话并删除 Cookie，返回：

```json
{
  "restored": true,
  "backup_name": "...",
  "safety_backup": "...",
  "requires_login": true,
  "restored_at": "..."
}
```
