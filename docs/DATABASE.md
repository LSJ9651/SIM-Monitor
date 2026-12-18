# SIM-Monitor 数据库说明

数据库：SQLite（WAL 模式），默认路径 `data/sim-monitor.sqlite3`。

原则：一个手机号对应独立凭证；历史始终关联账户；失败不覆盖上次成功数据；软删除保留历史；永久删除级联清理历史；查询结果写入使用数据库事务。

## 1. 管理员与会话

### admin

| 字段 | 说明 |
|---|---|
| id | 固定为 1 |
| password_hash | Argon2 哈希 |
| created_at | 创建时间（UTC ISO） |
| password_changed_at | 最近修改密码时间 |

### admin_sessions

| 字段 | 说明 |
|---|---|
| token_hash | 会话 Token 的 SHA-256，不保存原始 Token |
| csrf_token | 当前会话 CSRF Token |
| created_at / last_seen_at / expires_at | 会话时间，30 分钟空闲过期 |
| user_agent | 截断后的浏览器 UA |

### auth_rate_limits

| 字段 | 说明 |
|---|---|
| key | 固定 `admin` |
| failed_count | 连续失败次数 |
| locked_until | 锁定截止时间 |
| updated_at | 更新时间 |

## 2. 账户与凭证

### accounts

| 字段 | 说明 |
|---|---|
| id / phone / note | 账户主键、11 位手机号（唯一）、备注 |
| carrier | 首期固定 `telecom` |
| enabled | 是否参与定时查询 |
| auth_status | `normal` / `pending_auth` / `auth_invalid` |
| query_status | `never` / `running` / `success` / `failed` |
| last_query_at / last_success_at / last_error | 最近查询概览 |
| consecutive_failures | 连续失败次数 |
| latest_balance_cents | 最近成功余额（分） |
| latest_flow_*_kb | 总/已用/剩余流量（KB） |
| latest_common_*_kb / latest_special_*_kb | 通用/专用流量（KB） |
| latest_voice_* | 语音最近成功用量（分钟） |
| latest_package_count | 最近成功流量包数量 |
| latest_summary_json | 规范化摘要 JSON（不含凭证） |
| latest_query_id | 最近一次成功查询历史 ID |
| created_at / updated_at / deleted_at | 时间与软删除标记 |

页面派生状态：`deleted`、`disabled`、`pending_auth`、`auth_invalid`、`query_error`、`normal`。

### credentials

| 字段 | 说明 |
|---|---|
| account_id | 主键，外键关联 accounts，级联删除 |
| password_enc | AES-256-GCM 加密的服务密码 |
| device_id_enc | AES-256-GCM 加密的 DeviceId |
| token_enc | AES-256-GCM 加密的 Token |
| login_info_enc | AES-256-GCM 加密的完整登录信息 JSON |
| device_id_bound_at / token_updated_at / updated_at | 凭证时间 |

## 3. 查询与套餐历史

### query_history

记录每次查询（包括失败和进行中）：

- `account_id`、`trigger_type`（initial/scheduled/manual/catchup）、`status`（running/success/failed）。
- `started_at`、`finished_at`（UTC）。
- `error_code`、`error_message`、`error_category`。
- `relogin_attempted`、`relogin_succeeded`。
- 成功数据列：余额、流量、通用/专用流量、语音、流量包数量、`summary_json`。

失败记录不会写回更新 accounts 的 `latest_*` 字段。

### package_history

| 字段 | 说明 |
|---|---|
| account_id / query_history_id | 关联账户与查询，随历史级联删除 |
| captured_at | 查询时间 |
| package_index | 包序号 |
| title | 流量包标题 |
| product_count | 产品数量 |
| products_json | 规范化产品明细（只保存展示字段，不保存原始响应） |
| total_kb / used_kb / balance_kb | 预留总量字段；实际以接口字段可得为准 |

## 4. 通知

### notification_settings（单行 id=1）

- `enabled`、`channel`（none/email/telegram/feishu）、`email_to`、`telegram_chat_id`。
- `notify_on_schedule`、`notify_on_anomaly`、`notify_on_manual`。
- `low_balance_cents`、`low_flow_mb`、`consecutive_failure_threshold`。
- `fields_json`：推送字段白名单。
- 不保存 SMTP 密码、Telegram Bot Token、飞书 Webhook URL 或飞书签名密钥。
- 数据库版本 2 迁移会重建 `notification_settings` 表以扩展 `channel` 的 CHECK 约束；版本 3 迁移新增 `notify_on_manual`（默认 0），两次迁移都会完整保留原有通知开关、阈值和字段配置。

### notification_events

- `event_key` 唯一（如 `low_balance:1`）。
- `active` 表示异常是否持续；`last_sent_at` 存在且 active 时持续异常不再重复发送。
- 恢复时将 active 置 0，再次异常可重新触发。

### notification_logs

记录每次通知尝试的渠道、事件类型、成功/失败状态、脱敏错误和时间。

## 5. 系统设置与调度

### system_settings

键值表：

- `schedule`：`{"enabled":false,"mode":"interval","interval_minutes":120,"daily_times":["08:00"]}`
- `schedule_state`：`active_since`、`last_claimed_slot_at`、`last_run_at`、`last_status`、`last_error`
- `retention_days`：默认 365

### scheduler_runs

| 字段 | 说明 |
|---|---|
| slot_key | 唯一计划 slot，例如 `interval:<UTC>`、`daily:<北京时间>`、`manual_all:<uuid>` |
| trigger_type | scheduled / manual_all / catchup |
| scheduled_for / started_at / finished_at | 计划与执行时间 |
| status | running / success / partial / failed |
| total_accounts / success_accounts / failed_accounts | 账户统计 |
| error_message | 脱敏错误 |

## 6. 备份与恢复

- 使用 SQLite 在线 backup API，默认文件 `sim-monitor-YYYYMMDD-HHMMSS.sqlite3` 存放在 `data/backups/`。
- 恢复前执行 `PRAGMA integrity_check` 和必要表检查；自动创建当前库安全备份。
- 恢复完成后清空 `admin_sessions`，强制所有会话重新登录。
- 备份和数据库不包含 `SIM_ENCRYPTION_KEY`；恢复后必须提供同一密钥。
