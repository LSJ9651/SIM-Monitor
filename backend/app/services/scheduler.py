from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from ..config import Settings
from ..database import Database
from ..errors import AppError
from ..timeutil import APP_TZ, parse_iso, to_cn_datetime_text, to_iso, utc_now, utc_now_iso
from .accounts import AccountService
from .notifications import NotificationService
from .query import QueryJobManager

logger = logging.getLogger(__name__)

DEFAULT_SCHEDULE = {
    "enabled": False,
    "mode": "interval",
    "interval_minutes": 120,
    "daily_times": ["08:00"],
}

ALLOWED_MODES = {"interval", "daily"}
VALID_TRIGGER_TYPES = {"scheduled", "catchup", "manual_all"}


class SchedulerService:
    def __init__(
        self,
        db: Database,
        accounts: AccountService,
        query_manager: QueryJobManager,
        notifications: NotificationService,
        settings: Settings,
        *,
        scheduler: BackgroundScheduler | None = None,
    ):
        self.db = db
        self.accounts = accounts
        self.query_manager = query_manager
        self.notifications = notifications
        self.settings = settings
        self.scheduler = scheduler or BackgroundScheduler(timezone=APP_TZ)
        self._started = False

    def initialize(self) -> None:
        self._recover_interrupted_runs()
        if not self.scheduler.running:
            self.scheduler.start()
        self._started = True
        self.apply_schedule()
        self.scheduler.add_job(
            self.check_catch_up,
            trigger="date",
            run_date=datetime.now(APP_TZ) + timedelta(seconds=2),
            id="sim-startup-catchup",
            replace_existing=True,
            max_instances=1,
        )
        self.scheduler.add_job(
            self._maintenance_job,
            trigger=CronTrigger(hour=3, minute=15, timezone=APP_TZ),
            id="sim-maintenance",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=self.settings.scheduler_misfire_grace_seconds,
        )

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        self.query_manager.shutdown(wait=False)

    def _recover_interrupted_runs(self) -> None:
        now = utc_now_iso()
        self.db.execute(
            """
            UPDATE scheduler_runs
            SET status = 'failed', finished_at = ?, error_message = '上次计划任务因服务重启中断'
            WHERE status = 'running'
            """,
            (now,),
        )

    def get_schedule_config(self) -> dict:
        raw = self.db.scalar("SELECT value FROM system_settings WHERE key = 'schedule'")
        data = dict(DEFAULT_SCHEDULE)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    data.update(parsed)
            except ValueError:
                pass
        mode = data.get("mode") if data.get("mode") in ALLOWED_MODES else "interval"
        try:
            interval = max(1, min(int(data.get("interval_minutes") or 120), 1440))
        except (TypeError, ValueError):
            interval = 120
        times = data.get("daily_times")
        if not isinstance(times, list) or not times:
            times = ["08:00"]
        clean_times = []
        for item in times:
            parsed_time = self._parse_time(item)
            if parsed_time is not None:
                clean_times.append(parsed_time)
        if not clean_times:
            clean_times = ["08:00"]
        return {
            "enabled": bool(data.get("enabled")),
            "mode": mode,
            "interval_minutes": interval,
            "daily_times": sorted(set(clean_times)),
        }

    def get_schedule_state(self) -> dict:
        raw = self.db.scalar("SELECT value FROM system_settings WHERE key = 'schedule_state'")
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}

    def _save_schedule_config(self, config: dict) -> None:
        self.db.execute(
            """
            INSERT INTO system_settings(key, value, updated_at) VALUES ('schedule', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (json.dumps(config, ensure_ascii=False), utc_now_iso()),
        )

    def _save_schedule_state(self, state: dict) -> None:
        self.db.execute(
            """
            INSERT INTO system_settings(key, value, updated_at) VALUES ('schedule_state', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (json.dumps(state, ensure_ascii=False), utc_now_iso()),
        )

    def update_schedule(self, payload: dict) -> dict:
        current = self.get_schedule_config()
        enabled = bool(payload.get("enabled", current["enabled"]))
        mode = str(payload.get("mode", current["mode"]))
        if mode not in ALLOWED_MODES:
            raise AppError(400, "INVALID_SCHEDULE_MODE", "定时模式只能是固定间隔或每日指定时间")
        try:
            interval_minutes = int(payload.get("interval_minutes", current["interval_minutes"]))
        except (TypeError, ValueError):
            raise AppError(400, "INVALID_INTERVAL", "查询间隔必须是整数分钟")
        if not 1 <= interval_minutes <= 1440:
            raise AppError(400, "INVALID_INTERVAL", "查询间隔必须在 1 到 1440 分钟之间")
        raw_times = payload.get("daily_times", current["daily_times"])
        if not isinstance(raw_times, list) or len(raw_times) > 12:
            raise AppError(400, "INVALID_DAILY_TIMES", "每日执行时间最多设置 12 个")
        daily_times: list[str] = []
        for item in raw_times:
            parsed = self._parse_time(item)
            if parsed is None:
                raise AppError(400, "INVALID_DAILY_TIMES", "每日执行时间格式应为 HH:MM")
            daily_times.append(parsed)
        daily_times = sorted(set(daily_times))
        if mode == "daily" and not daily_times:
            raise AppError(400, "INVALID_DAILY_TIMES", "至少设置一个每日执行时间")
        if not daily_times:
            daily_times = ["08:00"]
        config = {
            "enabled": enabled,
            "mode": mode,
            "interval_minutes": interval_minutes,
            "daily_times": daily_times,
        }
        self._save_schedule_config(config)
        previous_state = self.get_schedule_state()
        new_state = {
            "active_since": utc_now_iso(),
            "last_claimed_slot_at": None,
            "last_run_at": previous_state.get("last_run_at"),
            "last_status": previous_state.get("last_status"),
            "last_error": previous_state.get("last_error"),
        }
        self._save_schedule_state(new_state)
        self.apply_schedule()
        return self.get_state()

    def apply_schedule(self) -> None:
        config = self.get_schedule_config()
        for job in list(self.scheduler.get_jobs()):
            if job.id.startswith("sim-") and job.id not in ("sim-maintenance", "sim-startup-catchup"):
                self.scheduler.remove_job(job.id)
        if not config["enabled"]:
            return
        state = self.get_schedule_state()
        if not state.get("active_since"):
            state["active_since"] = utc_now_iso()
            self._save_schedule_state(state)
        if config["mode"] == "interval":
            next_run = self._compute_next_interval_run(config, state, utc_now())
            if next_run is not None:
                self.scheduler.add_job(
                    self._interval_job,
                    trigger=IntervalTrigger(
                        minutes=config["interval_minutes"],
                        start_date=next_run.astimezone(APP_TZ),
                        timezone=APP_TZ,
                    ),
                    id="sim-interval",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=self.settings.scheduler_misfire_grace_seconds,
                )
        else:
            for time_text in config["daily_times"]:
                hour, minute = self._time_parts(time_text)
                self.scheduler.add_job(
                    self._daily_job,
                    trigger=CronTrigger(hour=hour, minute=minute, timezone=APP_TZ),
                    args=[hour, minute],
                    id=f"sim-daily-{hour:02d}{minute:02d}",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=self.settings.scheduler_misfire_grace_seconds,
                )

    def get_state(self) -> dict:
        config = self.get_schedule_config()
        state = self.get_schedule_state()
        next_run = self._compute_next_run(config, state, utc_now()) if config["enabled"] else None
        runs = self.list_runs(limit=20)
        return {
            "schedule": config,
            "next_run_at": to_iso(next_run) if next_run else None,
            "next_run_at_beijing": to_cn_datetime_text(to_iso(next_run)) if next_run else None,
            "last_run_at": state.get("last_run_at"),
            "last_run_at_beijing": to_cn_datetime_text(state.get("last_run_at")),
            "last_status": state.get("last_status"),
            "last_error": state.get("last_error"),
            "last_claimed_slot_at": state.get("last_claimed_slot_at"),
            "timezone": "Asia/Shanghai",
            "busy": self.query_manager.is_busy(),
            "runs": runs,
        }

    def list_runs(self, limit: int = 20) -> list[dict]:
        rows = self.db.fetchall(
            "SELECT * FROM scheduler_runs ORDER BY started_at DESC, id DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        )
        return [dict(row) for row in rows]

    def run_all_now(self) -> dict:
        if self.query_manager.is_busy():
            raise AppError(409, "QUERY_BUSY", "当前有查询任务正在执行，请稍后再试")
        account_ids = [
            int(row["id"])
            for row in self.db.fetchall(
                "SELECT id FROM accounts WHERE deleted_at IS NULL AND enabled = 1 ORDER BY id"
            )
        ]
        if not account_ids:
            raise AppError(400, "NO_ENABLED_ACCOUNTS", "没有已启用的账户")
        now = utc_now_iso()
        slot_key = f"manual_all:{uuid.uuid4().hex}"
        run_id = self._insert_run(
            slot_key=slot_key,
            trigger_type="manual_all",
            scheduled_for=now,
            total_accounts=len(account_ids),
        )
        submitted = self.query_manager.submit_all(
            account_ids,
            query_trigger="manual",
            run_callback=lambda results: self._finalize_run(run_id, results, trigger_type="manual_all"),
            allow_when_busy=False,
        )
        if not submitted:
            self._finish_run_without_results(run_id, "已有查询任务正在执行")
            raise AppError(409, "QUERY_BUSY", "当前有查询任务正在执行，请稍后再试")
        return {"accepted": True, "run_id": run_id}

    def check_catch_up(self) -> None:
        config = self.get_schedule_config()
        if not config["enabled"]:
            return
        state = self.get_schedule_state()
        active_since = parse_iso(state.get("active_since"))
        if active_since is None:
            active_since = utc_now()
            state["active_since"] = to_iso(active_since)
            self._save_schedule_state(state)
        last_claimed = parse_iso(state.get("last_claimed_slot_at"))
        now = utc_now()
        candidate = self._latest_due_slot(config, active_since, now)
        if candidate is None or candidate <= active_since:
            return
        if last_claimed is not None and candidate <= last_claimed:
            return
        slot_key = self._slot_key(config["mode"], candidate)
        self._trigger_slot(slot_key, candidate, trigger_type="catchup")

    def _interval_job(self) -> None:
        config = self.get_schedule_config()
        if not config["enabled"] or config["mode"] != "interval":
            return
        state = self.get_schedule_state()
        anchor = parse_iso(state.get("active_since")) or utc_now()
        candidate = self._latest_due_slot(config, anchor, utc_now())
        if candidate is None or candidate <= anchor:
            return
        last_claimed = parse_iso(state.get("last_claimed_slot_at"))
        if last_claimed is not None and candidate <= last_claimed:
            return
        self._trigger_slot(self._slot_key("interval", candidate), candidate, trigger_type="scheduled")

    def _daily_job(self, hour: int, minute: int) -> None:
        config = self.get_schedule_config()
        if not config["enabled"] or config["mode"] != "daily":
            return
        now_local = utc_now().astimezone(APP_TZ)
        local_slot = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        scheduled_for = local_slot.astimezone(timezone.utc)
        slot_key = f"daily:{local_slot.strftime('%Y-%m-%dT%H:%M')}"
        self._trigger_slot(slot_key, scheduled_for, trigger_type="scheduled")

    def _trigger_slot(self, slot_key: str, scheduled_for: datetime, *, trigger_type: str) -> bool:
        account_ids = [
            int(row["id"])
            for row in self.db.fetchall(
                "SELECT id FROM accounts WHERE deleted_at IS NULL AND enabled = 1 ORDER BY id"
            )
        ]
        try:
            run_id = self._insert_run(
                slot_key=slot_key,
                trigger_type=trigger_type,
                scheduled_for=to_iso(scheduled_for),
                total_accounts=len(account_ids),
            )
        except sqlite3.IntegrityError:
            return False
        state = self.get_schedule_state()
        state["last_claimed_slot_at"] = to_iso(scheduled_for)
        state["last_scheduled_for"] = to_iso(scheduled_for)
        self._save_schedule_state(state)
        submitted = self.query_manager.submit_all(
            account_ids,
            query_trigger=trigger_type,
            run_callback=lambda results: self._finalize_run(run_id, results, trigger_type=trigger_type),
            allow_when_busy=True,
        )
        if not submitted:
            self._finish_run_without_results(run_id, "查询队列拒绝任务")
        return submitted

    def _insert_run(
        self,
        *,
        slot_key: str,
        trigger_type: str,
        scheduled_for: str,
        total_accounts: int,
    ) -> int:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO scheduler_runs(
                    slot_key, trigger_type, scheduled_for, started_at, status, total_accounts
                ) VALUES (?, ?, ?, ?, 'running', ?)
                """,
                (slot_key, trigger_type, scheduled_for, now, total_accounts),
            )
            return int(cursor.lastrowid)

    def _finish_run_without_results(self, run_id: int, error: str) -> None:
        now = utc_now_iso()
        self.db.execute(
            """
            UPDATE scheduler_runs
            SET status = 'failed', finished_at = ?, error_message = ?
            WHERE id = ?
            """,
            (now, error[:300], run_id),
        )

    def _finalize_run(self, run_id: int, results: list[dict], *, trigger_type: str) -> None:
        finished_at = utc_now_iso()
        success_count = sum(1 for result in results if result.get("status") == "success")
        failed_count = len(results) - success_count
        if not results or failed_count == 0:
            status = "success"
        elif success_count == 0:
            status = "failed"
        else:
            status = "partial"
        error_message = None
        for result in results:
            if result.get("status") != "success":
                error_message = result.get("error_message") or result.get("error_code")
                break
        self.db.execute(
            """
            UPDATE scheduler_runs
            SET status = ?, finished_at = ?, total_accounts = ?, success_accounts = ?,
                failed_accounts = ?, error_message = ?
            WHERE id = ?
            """,
            (
                status,
                finished_at,
                len(results),
                success_count,
                failed_count,
                (error_message or "")[:300] or None,
                run_id,
            ),
        )
        state = self.get_schedule_state()
        state["last_run_at"] = finished_at
        state["last_status"] = status
        state["last_error"] = (error_message or "")[:300] or None
        self._save_schedule_state(state)

        if trigger_type in ("scheduled", "catchup", "manual_all") and results:
            try:
                account_results = []
                for result in results:
                    account = self.accounts.get_account_raw(int(result["account_id"]))
                    account_results.append({"account": account, "outcome": result})
                if trigger_type == "manual_all":
                    self.notifications.send_manual_summary(account_results)
                else:
                    self.notifications.send_scheduled_summary(account_results)
            except Exception as exc:
                logger.warning("Query summary notification failed: %s", type(exc).__name__)

    def _maintenance_job(self) -> None:
        try:
            self.cleanup_retention()
        except Exception as exc:
            logger.error("Retention cleanup failed: %s", type(exc).__name__)

    def cleanup_retention(self) -> int:
        raw_days = self.db.scalar("SELECT value FROM system_settings WHERE key = 'retention_days'")
        try:
            retention_days = max(1, min(int(raw_days or 365), 3650))
        except (TypeError, ValueError):
            retention_days = 365
        cutoff = to_iso(utc_now() - timedelta(days=retention_days))
        with self.db.transaction() as conn:
            cursor = conn.execute("DELETE FROM query_history WHERE started_at < ?", (cutoff,))
            conn.execute("DELETE FROM notification_logs WHERE created_at < ?", (cutoff,))
            return int(cursor.rowcount or 0)

    @staticmethod
    def _time_parts(value) -> tuple[int, int] | None:
        if not isinstance(value, str):
            return None
        text = value.strip()
        try:
            hour_text, minute_text = text.split(":", 1)
            hour = int(hour_text)
            minute = int(minute_text)
        except (ValueError, AttributeError):
            return None
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        return hour, minute

    @classmethod
    def _parse_time(cls, value) -> str | None:
        parts = cls._time_parts(value)
        if parts is None:
            return None
        return f"{parts[0]:02d}:{parts[1]:02d}"

    @staticmethod
    def _slot_key(mode: str, slot_utc: datetime) -> str:
        if mode == "interval":
            return f"interval:{to_iso(slot_utc)}"
        return f"daily:{slot_utc.astimezone(APP_TZ).strftime('%Y-%m-%dT%H:%M')}"

    def _latest_due_slot(self, config: dict, active_since: datetime, now: datetime) -> datetime | None:
        if now < active_since:
            return None
        if config["mode"] == "interval":
            interval = timedelta(minutes=int(config["interval_minutes"]))
            steps = int((now - active_since).total_seconds() // interval.total_seconds())
            return active_since + steps * interval
        # Daily mode: the latest due occurrence is always today or yesterday.
        now_local = now.astimezone(APP_TZ)
        candidates: list[datetime] = []
        for day_offset in (0, -1):
            day = (now_local + timedelta(days=day_offset)).date()
            for time_text in config["daily_times"]:
                hour, minute = self._time_parts(time_text)
                local_candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=APP_TZ)
                candidate = local_candidate.astimezone(timezone.utc)
                if candidate <= now and candidate >= active_since:
                    candidates.append(candidate)
        return max(candidates) if candidates else None

    def _compute_next_run(self, config: dict, state: dict, now: datetime) -> datetime | None:
        if not config["enabled"]:
            return None
        if config["mode"] == "interval":
            anchor = parse_iso(state.get("active_since")) or now
            return self._compute_next_interval_run(config, state, now, anchor)
        now_local = now.astimezone(APP_TZ)
        candidates: list[datetime] = []
        for day_offset in (0, 1):
            day = (now_local + timedelta(days=day_offset)).date()
            for time_text in config["daily_times"]:
                hour, minute = self._time_parts(time_text)
                local_candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=APP_TZ)
                candidate = local_candidate.astimezone(timezone.utc)
                if candidate > now:
                    candidates.append(candidate)
        return min(candidates) if candidates else None

    @staticmethod
    def _compute_next_interval_run(
        config: dict, state: dict, now: datetime, anchor: datetime | None = None
    ) -> datetime | None:
        anchor = anchor or parse_iso(state.get("active_since")) or now
        interval = timedelta(minutes=int(config["interval_minutes"]))
        if now < anchor:
            return anchor
        steps = int((now - anchor).total_seconds() // interval.total_seconds()) + 1
        candidate = anchor + steps * interval
        last_claimed = parse_iso(state.get("last_claimed_slot_at"))
        if last_claimed is not None and candidate <= last_claimed:
            candidate = last_claimed + interval
        return candidate
