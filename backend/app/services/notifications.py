from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

import httpx

from ..config import Settings, is_valid_feishu_webhook_url
from ..crypto import mask_phone
from ..database import Database
from ..errors import AppError
from ..timeutil import to_cn_datetime_text, utc_now_iso

ALLOWED_FIELDS = (
    "phone",
    "balance",
    "flow_used_total",
    "common_remaining_total",
    "special_remaining_total",
    "voice_remaining_total",
    "packages_products",
    "query_status",
    "query_time",
)
DEFAULT_FIELDS = [
    "phone",
    "balance",
    "flow_used_total",
    "common_remaining_total",
    "special_remaining_total",
    "voice_remaining_total",
    "query_time",
]
ALLOWED_CHANNELS = ("none", "email", "telegram", "feishu")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class NotificationDeliveryError(RuntimeError):
    pass


def _format_flow(kb: int | None) -> str:
    if kb is None:
        return "暂无数据"
    mb = kb / 1024
    if abs(mb) >= 1024:
        return f"{mb / 1024:.1f} GB"
    rendered = f"{mb:.1f}"
    if rendered == "-0.0":
        rendered = "0.0"
    return f"{rendered} MB"


def _format_remaining_total(
    balance_kb: int | None,
    over_kb: int | None,
    total_kb: int | None,
) -> str:
    numerator = -int(over_kb) if over_kb and over_kb > 0 else balance_kb
    return f"{_format_flow(numerator)} / {_format_flow(total_kb)}"


def _format_voice(remaining: int | None, total: int | None) -> str:
    if remaining is None or total is None:
        return "暂无数据"
    return f"{int(remaining)} 分钟 / {int(total)} 分钟"


def _format_packages_products(packages: list[dict]) -> str:
    entries: list[str] = []
    for package in packages:
        if not isinstance(package, dict):
            continue
        title = str(package.get("title") or "").strip() or "其他"
        product_names: list[str] = []
        seen: set[str] = set()
        raw_products = package.get("products")
        if isinstance(raw_products, list):
            for product in raw_products:
                if not isinstance(product, dict):
                    continue
                name = str(product.get("title") or "").strip()
                if name and name not in seen:
                    seen.add(name)
                    product_names.append(name)
        if product_names:
            entries.append(f"{title}（{'、'.join(product_names)}）")
        else:
            entries.append(title)
    return "；".join(entries) if entries else "暂无数据"


class NotificationService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def get_settings(self) -> dict:
        row = self.db.fetchone("SELECT * FROM notification_settings WHERE id = 1")
        data = dict(row) if row else {}
        try:
            fields = json.loads(data.get("fields_json") or "[]")
        except ValueError:
            fields = DEFAULT_FIELDS
        if not isinstance(fields, list) or any(field not in ALLOWED_FIELDS for field in fields):
            fields = list(DEFAULT_FIELDS)
        else:
            fields = [field for field in ALLOWED_FIELDS if field in fields]
            if not fields:
                fields = list(DEFAULT_FIELDS)
        readiness = self.settings.notification_readiness()
        return {
            "enabled": bool(data.get("enabled")),
            "channel": data.get("channel") or "none",
            "email_to": data.get("email_to") or "",
            "telegram_chat_id": data.get("telegram_chat_id") or self.settings.telegram_chat_id or "",
            "notify_on_schedule": bool(data.get("notify_on_schedule")),
            "notify_on_anomaly": bool(data.get("notify_on_anomaly")),
            "notify_on_manual": bool(data.get("notify_on_manual")),
            "low_balance_cents": int(data.get("low_balance_cents") or 0),
            "low_balance_yuan": round(int(data.get("low_balance_cents") or 0) / 100, 2),
            "low_flow_mb": int(data.get("low_flow_mb") or 0),
            "consecutive_failure_threshold": int(data.get("consecutive_failure_threshold") or 3),
            "fields": fields or DEFAULT_FIELDS,
            "available_fields": list(ALLOWED_FIELDS),
            "readiness": readiness,
            "updated_at": data.get("updated_at"),
        }

    def update_settings(self, payload: dict) -> dict:
        current = self.get_settings()
        channel = str(payload.get("channel", current["channel"])).strip().lower()
        if channel not in ALLOWED_CHANNELS:
            raise AppError(400, "INVALID_CHANNEL", "通知渠道无效")
        enabled = bool(payload.get("enabled", current["enabled"]))
        email_to = str(payload.get("email_to", current["email_to"]) or "").strip()
        chat_id = str(payload.get("telegram_chat_id", current["telegram_chat_id"]) or "").strip()
        fields = payload.get("fields", current["fields"])
        if not isinstance(fields, list) or not fields or any(field not in ALLOWED_FIELDS for field in fields):
            raise AppError(400, "INVALID_FIELDS", "推送字段配置无效")
        fields = [field for field in ALLOWED_FIELDS if field in fields]
        if enabled and channel == "email" and not _EMAIL_RE.fullmatch(email_to):
            raise AppError(400, "INVALID_EMAIL", "请填写有效的接收邮箱")
        if enabled and channel == "telegram" and not (chat_id or self.settings.telegram_chat_id):
            raise AppError(400, "INVALID_CHAT_ID", "请填写 Telegram Chat ID")
        low_balance_cents = current["low_balance_cents"]
        if "low_balance_yuan" in payload:
            try:
                low_balance_cents = max(0, int(round(float(payload["low_balance_yuan"]) * 100)))
            except (TypeError, ValueError):
                raise AppError(400, "INVALID_THRESHOLD", "余额阈值格式无效")
        elif "low_balance_cents" in payload:
            try:
                low_balance_cents = max(0, int(payload["low_balance_cents"]))
            except (TypeError, ValueError):
                raise AppError(400, "INVALID_THRESHOLD", "余额阈值格式无效")
        try:
            low_flow_mb = max(0, int(payload.get("low_flow_mb", current["low_flow_mb"])))
            failure_threshold = int(
                payload.get("consecutive_failure_threshold", current["consecutive_failure_threshold"])
            )
        except (TypeError, ValueError):
            raise AppError(400, "INVALID_THRESHOLD", "异常阈值格式无效")
        failure_threshold = max(1, min(failure_threshold, 100))
        self.db.execute(
            """
            UPDATE notification_settings
            SET enabled = ?, channel = ?, email_to = ?, telegram_chat_id = ?,
                notify_on_schedule = ?, notify_on_anomaly = ?, notify_on_manual = ?,
                low_balance_cents = ?, low_flow_mb = ?, consecutive_failure_threshold = ?,
                fields_json = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                1 if enabled else 0,
                channel,
                email_to,
                chat_id,
                int(bool(payload.get("notify_on_schedule", current["notify_on_schedule"]))),
                int(bool(payload.get("notify_on_anomaly", current["notify_on_anomaly"]))),
                int(bool(payload.get("notify_on_manual", current["notify_on_manual"]))),
                low_balance_cents,
                low_flow_mb,
                failure_threshold,
                json.dumps(fields, ensure_ascii=False),
                utc_now_iso(),
            ),
        )
        return self.get_settings()

    def _channel_target(self, settings: dict) -> tuple[str, str]:
        channel = settings["channel"]
        if channel == "email":
            return channel, settings["email_to"]
        if channel == "telegram":
            return channel, settings["telegram_chat_id"] or self.settings.telegram_chat_id
        if channel == "feishu":
            return channel, ""
        return channel, ""

    def _deliver_once(self, channel: str, target: str, subject: str, body: str) -> None:
        if channel == "email":
            self._send_email(target, subject, body)
        elif channel == "telegram":
            self._send_telegram(target, subject, body)
        elif channel == "feishu":
            self._send_feishu(subject, body)
        else:
            raise NotificationDeliveryError("未配置通知渠道")

    def _send_email(self, target: str, subject: str, body: str) -> None:
        if not target or not _EMAIL_RE.fullmatch(target):
            raise NotificationDeliveryError("接收邮箱未配置")
        if not self.settings.smtp_host:
            raise NotificationDeliveryError("SMTP_HOST 未配置")
        sender = self.settings.smtp_from or self.settings.smtp_username
        if not sender:
            raise NotificationDeliveryError("SMTP_FROM 或 SMTP_USERNAME 未配置")
        message = EmailMessage()
        message["From"] = sender
        message["To"] = target
        message["Subject"] = subject
        message.set_content(body)
        try:
            if self.settings.smtp_use_ssl:
                server = smtplib.SMTP_SSL(
                    self.settings.smtp_host,
                    self.settings.smtp_port,
                    timeout=15,
                    context=ssl.create_default_context(),
                )
            else:
                server = smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=15)
            with server:
                server.ehlo()
                if self.settings.smtp_use_tls and not self.settings.smtp_use_ssl:
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                if self.settings.smtp_username:
                    server.login(self.settings.smtp_username, self.settings.smtp_password)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise NotificationDeliveryError("邮件发送失败，请检查 SMTP 配置") from exc

    def _send_telegram(self, target: str, subject: str, body: str) -> None:
        token = self.settings.telegram_bot_token
        chat_id = target or self.settings.telegram_chat_id
        if not token:
            raise NotificationDeliveryError("TELEGRAM_BOT_TOKEN 未配置")
        if not chat_id:
            raise NotificationDeliveryError("Telegram Chat ID 未配置")
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        text = f"{subject}\n\n{body}".strip()
        try:
            with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                response = client.post(
                    url,
                    json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
                )
            if response.status_code >= 400:
                raise NotificationDeliveryError("Telegram 通知发送失败，请检查 Bot Token 和 Chat ID")
            try:
                payload = response.json()
            except ValueError as exc:
                raise NotificationDeliveryError("Telegram 返回异常响应") from exc
            if not payload.get("ok"):
                raise NotificationDeliveryError("Telegram 通知发送失败，请检查 Bot Token 和 Chat ID")
        except httpx.HTTPError as exc:
            raise NotificationDeliveryError("连接 Telegram 失败") from exc

    @staticmethod
    def _feishu_sign(timestamp: str, secret: str) -> str:
        """Feishu custom-bot signature: HMAC-SHA256 over empty payload with key=f"{timestamp}\n{secret}"."""
        string_to_sign = f"{timestamp}\n{secret}"
        hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
        return base64.b64encode(hmac_code).decode("ascii")

    def _send_feishu(self, subject: str, body: str) -> None:
        url = self.settings.feishu_webhook_url.strip()
        if not is_valid_feishu_webhook_url(url):
            raise NotificationDeliveryError(
                "FEISHU_WEBHOOK_URL 未配置或格式不正确，需要飞书自定义机器人 V2 Webhook 地址"
            )
        text = f"{subject}\n\n{body}".strip()
        payload: dict = {"msg_type": "text", "content": {"text": text}}
        secret = self.settings.feishu_webhook_secret.strip()
        if secret:
            timestamp = str(int(time.time()))
            payload["timestamp"] = timestamp
            payload["sign"] = self._feishu_sign(timestamp, secret)
        try:
            with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                response = client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise NotificationDeliveryError("连接飞书失败") from exc
        if response.status_code >= 400:
            raise NotificationDeliveryError("飞书通知发送失败，请检查 Webhook 配置")
        try:
            data = response.json()
        except ValueError as exc:
            raise NotificationDeliveryError("飞书返回异常响应") from exc
        if not isinstance(data, dict):
            raise NotificationDeliveryError("飞书返回异常响应")
        code = data.get("code")
        legacy_code = data.get("StatusCode")
        failed_code = code if code is not None else legacy_code
        if failed_code is not None and str(failed_code) == "0":
            return
        if str(failed_code) == "19021":
            raise NotificationDeliveryError("飞书签名校验失败，请检查 FEISHU_WEBHOOK_SECRET")
        raise NotificationDeliveryError("飞书通知发送失败，请检查 Webhook 配置")
    def send_regular(
        self,
        *,
        subject: str,
        body: str,
        event_type: str,
        account_id: int | None = None,
        bypass_enabled: bool = False,
    ) -> tuple[bool, str | None]:
        cfg = self.get_settings()
        if not bypass_enabled and not cfg["enabled"]:
            return False, "通知未启用"
        channel, target = self._channel_target(cfg)
        if channel == "none":
            return False, "未配置通知渠道"
        error_message: str | None = None
        sent = False
        for attempt in range(2):
            try:
                self._deliver_once(channel, target, subject, body)
                sent = True
                break
            except NotificationDeliveryError as exc:
                error_message = str(exc)
                if attempt == 0:
                    continue
            except Exception:
                error_message = "通知发送失败"
                break
        self._log(account_id, channel, event_type, "sent" if sent else "failed", error_message)
        return sent, error_message

    def send_test(self) -> dict:
        cfg = self.get_settings()
        channel, target = self._channel_target(cfg)
        if channel == "none":
            raise AppError(400, "CHANNEL_NOT_CONFIGURED", "请先选择并保存通知渠道")
        body = (
            "如果你收到这条消息，说明通知渠道配置可用。\n"
            f"发送时间：{to_cn_datetime_text(utc_now_iso())}（北京时间）"
        )
        sent, error = self.send_regular(
            subject="[SIM-Monitor] 测试通知",
            body=body,
            event_type="test",
            bypass_enabled=True,
        )
        if not sent:
            raise AppError(502, "NOTIFICATION_TEST_FAILED", error or "测试通知发送失败")
        return {"sent": True, "channel": channel}

    def _log(
        self,
        account_id: int | None,
        channel: str,
        event_type: str,
        status: str,
        error_message: str | None = None,
    ) -> None:
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO notification_logs(account_id, channel, event_type, status, error_message, created_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (account_id, channel, event_type, status, (error_message or "")[:300] or None, now, now),
        )

    def list_logs(self, limit: int = 50) -> list[dict]:
        rows = self.db.fetchall(
            """
            SELECT l.*, a.phone
            FROM notification_logs l
            LEFT JOIN accounts a ON a.id = l.account_id
            ORDER BY l.created_at DESC, l.id DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 200)),),
        )
        return [dict(row) for row in rows]

    def list_events(self, limit: int = 50) -> list[dict]:
        rows = self.db.fetchall(
            """
            SELECT e.*, a.phone
            FROM notification_events e
            LEFT JOIN accounts a ON a.id = e.account_id
            ORDER BY e.active DESC, e.updated_at DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 200)),),
        )
        return [dict(row) for row in rows]

    def _set_event(
        self,
        *,
        account_id: int,
        event_type: str,
        event_key: str,
        active: bool,
    ) -> None:
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO notification_events(
                account_id, event_key, event_type, active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_key) DO UPDATE SET
                account_id = excluded.account_id,
                event_type = excluded.event_type,
                active = excluded.active,
                updated_at = excluded.updated_at
            """,
            (account_id, event_key, event_type, 1 if active else 0, now, now),
        )

    def _trigger_event(
        self,
        *,
        account: dict,
        event_type: str,
        subject: str,
        body: str,
    ) -> None:
        account_id = int(account["id"])
        event_key = f"{event_type}:{account_id}"
        row = self.db.fetchone(
            "SELECT * FROM notification_events WHERE event_key = ?", (event_key,)
        )
        if row is not None and row["active"] and row["last_sent_at"]:
            return
        self._set_event(
            account_id=account_id,
            event_type=event_type,
            event_key=event_key,
            active=True,
        )
        cfg = self.get_settings()
        if not cfg["enabled"] or not cfg["notify_on_anomaly"]:
            return
        sent, error = self.send_regular(
            subject=subject,
            body=body,
            event_type=event_type,
            account_id=account_id,
        )
        now = utc_now_iso()
        if sent:
            self.db.execute(
                """
                UPDATE notification_events
                SET last_sent_at = ?, last_error = NULL, updated_at = ?
                WHERE event_key = ?
                """,
                (now, now, event_key),
            )
        else:
            self.db.execute(
                """
                UPDATE notification_events
                SET last_error = ?, updated_at = ?
                WHERE event_key = ?
                """,
                ((error or "通知发送失败")[:300], now, event_key),
            )

    def _clear_event(self, account_id: int, event_type: str) -> None:
        self.db.execute(
            "UPDATE notification_events SET active = 0, updated_at = ? WHERE event_key = ?",
            (utc_now_iso(), f"{event_type}:{account_id}"),
        )

    def handle_query_anomalies(
        self,
        *,
        account: dict,
        summary: dict | None,
        error_code: str | None,
        consecutive_failures: int,
        error_message: str | None = None,
        auth_error: bool | None = None,
    ) -> None:
        cfg = self.get_settings()
        account_id = int(account["id"])
        phone = account.get("phone") or ""
        phone_line = f"手机：{mask_phone(phone)}" if "phone" not in cfg["fields"] else f"手机：{phone}"

        if auth_error is None:
            auth_error = error_code in {
                "DEVICE_NOT_TRUSTED",
                "LOGIN_FAILED",
                "LOGIN_TOKEN_MISSING",
                "TOKEN_INVALID",
                "CREDENTIALS_MISSING",
                "AUTH_INVALID",
            }
        if auth_error:
            self._trigger_event(
                account=account,
                event_type="auth_invalid",
                subject="[SIM-Monitor] 电信授权失效",
                body=(
                    "电信授权已失效，自动重新登录未能恢复。\n"
                    f"{phone_line}\n"
                    f"原因：{error_message or '需要重新完成短信授权'}\n"
                    "请登录 SIM-Monitor 对该账户执行“重新授权”。"
                ),
            )
        elif summary is not None:
            self._clear_event(account_id, "auth_invalid")

        threshold = max(1, cfg["consecutive_failure_threshold"])
        if error_code and consecutive_failures >= threshold:
            self._trigger_event(
                account=account,
                event_type="consecutive_failure",
                subject="[SIM-Monitor] 连续查询失败",
                body=(
                    "账户连续查询失败，请检查网络或电信接口状态。\n"
                    f"{phone_line}\n"
                    f"连续失败：{consecutive_failures} 次\n"
                    f"最近错误：{error_message or error_code}"
                ),
            )
        elif summary is not None:
            self._clear_event(account_id, "consecutive_failure")

        if summary and cfg["low_balance_cents"] > 0:
            if summary["balance_cents"] < cfg["low_balance_cents"]:
                self._trigger_event(
                    account=account,
                    event_type="low_balance",
                    subject="[SIM-Monitor] 余额不足提醒",
                    body=(
                        "账户余额低于设定阈值。\n"
                        f"{phone_line}\n"
                        f"当前余额：{summary['balance_yuan']:.2f} 元\n"
                        f"提醒阈值：{cfg['low_balance_yuan']:.2f} 元"
                    ),
                )
            else:
                self._clear_event(account_id, "low_balance")
        elif summary:
            self._clear_event(account_id, "low_balance")

        if summary and cfg["low_flow_mb"] > 0 and (summary.get("flow_total_kb") or 0) > 0:
            remaining_mb = (summary.get("flow_remaining_kb") or 0) / 1024
            if remaining_mb < cfg["low_flow_mb"]:
                self._trigger_event(
                    account=account,
                    event_type="low_flow",
                    subject="[SIM-Monitor] 剩余流量不足提醒",
                    body=(
                        "账户剩余流量低于设定阈值。\n"
                        f"{phone_line}\n"
                        f"剩余流量：{_format_flow(summary.get('flow_remaining_kb'))}\n"
                        f"提醒阈值：{cfg['low_flow_mb']} MB"
                    ),
                )
            else:
                self._clear_event(account_id, "low_flow")
        elif summary:
            self._clear_event(account_id, "low_flow")

    def render_query_summary(self, account_results: list[dict], cfg: dict | None = None) -> str:
        cfg = cfg or self.get_settings()
        fields = set(cfg["fields"])
        blocks: list[str] = []
        for result in account_results:
            account = result["account"]
            outcome = result["outcome"]
            summary = outcome.get("summary")
            lines: list[str] = []
            if "phone" in fields:
                lines.append(f"手机：{account.get('phone') or ''}")
            if summary:
                if "balance" in fields:
                    balance_yuan = summary.get("balance_yuan")
                    if balance_yuan is None and summary.get("balance_cents") is not None:
                        balance_yuan = float(summary["balance_cents"]) / 100
                    lines.append(f"余额：{float(balance_yuan or 0):.2f} 元")
                common_used_raw = summary.get("common_used_kb")
                common_total_raw = summary.get("common_total_kb")
                special_used_raw = summary.get("special_used_kb")
                special_total_raw = summary.get("special_total_kb")
                has_split_flow = common_total_raw is not None or special_total_raw is not None
                if "flow_used_total" in fields:
                    if has_split_flow:
                        used_total_kb = int(common_used_raw or 0) + int(special_used_raw or 0)
                        flow_total_kb = int(common_total_raw or 0) + int(special_total_raw or 0)
                    else:
                        used_total_kb = int(summary.get("flow_used_kb") or 0)
                        flow_total_kb = int(summary.get("flow_total_kb") or 0)
                    lines.append(
                        f"已用/总流量：{_format_flow(used_total_kb)} / {_format_flow(flow_total_kb)}"
                    )
                if "common_remaining_total" in fields:
                    if has_split_flow:
                        common_balance_kb = summary.get("common_balance_kb")
                        if common_balance_kb is None and common_total_raw is not None:
                            common_balance_kb = int(common_total_raw) - int(common_used_raw or 0)
                        common_remaining = _format_remaining_total(
                            common_balance_kb,
                            summary.get("common_over_kb"),
                            common_total_raw,
                        )
                    else:
                        common_remaining = _format_remaining_total(
                            summary.get("flow_remaining_kb"),
                            summary.get("flow_over_kb"),
                            summary.get("flow_total_kb"),
                        )
                    lines.append(f"剩余通用流量：{common_remaining}")
                if "special_remaining_total" in fields:
                    special_provided = summary.get("special_provided")
                    if special_provided is None:
                        special_provided = "接口未提供专用流量明细" not in (
                            summary.get("warnings") or []
                        )
                    if not special_provided:
                        lines.append("剩余专用流量：无")
                    else:
                        special_balance_kb = summary.get("special_balance_kb")
                        if special_balance_kb is None and special_total_raw is not None:
                            special_balance_kb = int(special_total_raw) - int(special_used_raw or 0)
                        lines.append(
                            "剩余专用流量："
                            + _format_remaining_total(
                                special_balance_kb,
                                summary.get("special_over_kb"),
                                special_total_raw,
                            )
                        )
                if "voice_remaining_total" in fields:
                    lines.append(
                        "剩余语音通话："
                        + _format_voice(
                            summary.get("voice_balance_minutes"),
                            summary.get("voice_total_minutes"),
                        )
                    )
                if "packages_products" in fields:
                    packages = outcome.get("packages") or []
                    lines.append(f"流量包/产品名：{_format_packages_products(packages)}")
            if "query_status" in fields:
                lines.append(f"状态：{'成功' if outcome.get('status') == 'success' else '失败'}")
            if summary is None and outcome.get("error_message"):
                lines.append(f"原因：{outcome['error_message']}")
            if "query_time" in fields:
                lines.append(f"查询时间：{to_cn_datetime_text(outcome.get('finished_at')) or ''}")
            blocks.append("\n".join(lines) if lines else f"账户状态：{outcome.get('status')}")
        return "\n\n".join(blocks)

    def render_scheduled_summary(self, account_results: list[dict], cfg: dict | None = None) -> str:
        return self.render_query_summary(account_results, cfg=cfg)

    def render_manual_summary(self, account_results: list[dict], cfg: dict | None = None) -> str:
        return self.render_query_summary(account_results, cfg=cfg)

    def send_scheduled_summary(self, account_results: list[dict]) -> tuple[bool, str | None]:
        cfg = self.get_settings()
        if not cfg["enabled"] or not cfg["notify_on_schedule"] or not account_results:
            return False, "未启用定时完成通知"
        body = self.render_scheduled_summary(account_results, cfg)
        return self.send_regular(
            subject="[SIM-Monitor] 定时查询完成",
            body=body,
            event_type="scheduled_summary",
        )

    def send_manual_summary(self, account_results: list[dict]) -> tuple[bool, str | None]:
        cfg = self.get_settings()
        if not cfg["enabled"] or not cfg["notify_on_manual"] or not account_results:
            return False, "未启用手动完成通知"
        body = self.render_manual_summary(account_results, cfg)
        return self.send_regular(
            subject="[SIM-Monitor] 手动查询完成",
            body=body,
            event_type="manual_summary",
        )
