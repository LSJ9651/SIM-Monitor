from __future__ import annotations

import os
from datetime import datetime

from ..config import Settings
from ..database import Database
from ..errors import AppError
from ..timeutil import APP_TZ, to_iso, utc_now, utc_now_iso


class SettingsService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings

    def get_retention_days(self) -> int:
        raw = self.db.scalar("SELECT value FROM system_settings WHERE key = 'retention_days'")
        try:
            return max(1, min(int(raw or 365), 3650))
        except (TypeError, ValueError):
            return 365

    def update_retention_days(self, days: int) -> int:
        try:
            value = int(days)
        except (TypeError, ValueError):
            raise AppError(400, "INVALID_RETENTION", "保留天数必须是整数")
        if not 1 <= value <= 3650:
            raise AppError(400, "INVALID_RETENTION", "保留天数必须在 1 到 3650 天之间")
        self.db.execute(
            """
            INSERT INTO system_settings(key, value, updated_at) VALUES ('retention_days', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (str(value), utc_now_iso()),
        )
        return value

    def get_status(self, *, scheduler_state: dict | None = None) -> dict:
        db_size = self.settings.database_path.stat().st_size if self.settings.database_path.exists() else 0
        backups = list(self.settings.backups_dir.glob("*.sqlite3")) if self.settings.backups_dir.exists() else []
        last_backup = max(backups, key=lambda p: p.stat().st_mtime) if backups else None
        return {
            "version": self.settings.app_version,
            "database_path_display": str(self.settings.database_path),
            "database_size_bytes": db_size,
            "data_dir_display": str(self.settings.data_dir),
            "retention_days": self.get_retention_days(),
            "timezone": "Asia/Shanghai",
            "notification_readiness": self.settings.notification_readiness(),
            "last_backup": (
                {
                    "name": last_backup.name,
                    "created_at": to_iso(datetime.fromtimestamp(last_backup.stat().st_mtime, tz=APP_TZ)),
                    "created_at_beijing": datetime.fromtimestamp(
                        last_backup.stat().st_mtime, tz=APP_TZ
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                }
                if last_backup
                else None
            ),
            "scheduler": scheduler_state or {},
            "server_time_utc": to_iso(utc_now()),
            "server_time_beijing": datetime.now(APP_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        }

    def read_logs(self, lines: int = 200) -> list[str]:
        lines = max(1, min(int(lines), 500))
        log_path = self.settings.logs_dir / "app.log"
        if not log_path.is_file():
            return []
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as handle:
                content = handle.readlines()
        except OSError:
            return []
        return [line.rstrip("\n") for line in content[-lines:]]
