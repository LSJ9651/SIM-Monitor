from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path

from ..config import Settings
from ..database import Database
from ..errors import AppError
from ..timeutil import APP_TZ, to_iso, utc_now

_BACKUP_NAME_RE = re.compile(r"^sim-monitor-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.sqlite3$")
_REQUIRED_TABLES = {
    "admin",
    "admin_sessions",
    "accounts",
    "credentials",
    "query_history",
    "package_history",
    "notification_settings",
    "notification_events",
    "notification_logs",
    "system_settings",
    "scheduler_runs",
}


class BackupService:
    def __init__(self, db: Database, settings: Settings, *, scheduler_service=None, query_manager=None):
        self.db = db
        self.settings = settings
        self.scheduler_service = scheduler_service
        self.query_manager = query_manager
        self.settings.prepare_directories()

    def create_backup(self) -> dict:
        self.settings.backups_dir.mkdir(parents=True, exist_ok=True)
        base = datetime.now(APP_TZ).strftime("sim-monitor-%Y%m%d-%H%M%S")
        target = self.settings.backups_dir / f"{base}.sqlite3"
        counter = 1
        while target.exists():
            target = self.settings.backups_dir / f"{base}-{counter}.sqlite3"
            counter += 1
        self.db.backup_to(target)
        self._validate_file(target)
        return self._metadata(target)

    def list_backups(self) -> list[dict]:
        self.settings.backups_dir.mkdir(parents=True, exist_ok=True)
        backups = []
        for path in self.settings.backups_dir.iterdir():
            if path.is_file() and _BACKUP_NAME_RE.fullmatch(path.name):
                backups.append(self._metadata(path))
        backups.sort(key=lambda item: item["created_at"], reverse=True)
        return backups

    def resolve_backup(self, name: str) -> Path:
        if not isinstance(name, str) or not _BACKUP_NAME_RE.fullmatch(name):
            raise AppError(400, "INVALID_BACKUP_NAME", "备份文件名无效")
        path = (self.settings.backups_dir / name).resolve()
        if path.parent != self.settings.backups_dir.resolve():
            raise AppError(400, "INVALID_BACKUP_NAME", "备份文件名无效")
        if not path.is_file():
            raise AppError(404, "BACKUP_NOT_FOUND", "备份文件不存在")
        return path

    def _metadata(self, path: Path) -> dict:
        stat = path.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=APP_TZ)
        return {
            "name": path.name,
            "size_bytes": stat.st_size,
            "created_at": to_iso(modified),
            "created_at_beijing": modified.strftime("%Y-%m-%d %H:%M:%S"),
            "download_url": f"/api/system/backups/{path.name}",
        }

    def _validate_file(self, path: Path) -> None:
        conn = None
        try:
            uri = f"{path.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise AppError(400, "INVALID_BACKUP", "备份文件完整性校验失败")
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            missing = _REQUIRED_TABLES - tables
            if missing:
                raise AppError(400, "INVALID_BACKUP", "备份文件不是有效的 SIM-Monitor 数据库")
        except sqlite3.Error as exc:
            raise AppError(400, "INVALID_BACKUP", "无法读取备份文件") from exc
        finally:
            if conn is not None:
                conn.close()

    def restore_backup(self, name: str) -> dict:
        path = self.resolve_backup(name)
        return self.restore_path(path)

    def restore_path(self, path: Path) -> dict:
        source = Path(path).resolve()
        if not source.is_file():
            raise AppError(404, "BACKUP_NOT_FOUND", "备份文件不存在")
        self._validate_file(source)
        if self.query_manager is not None and not self.query_manager.wait_idle(timeout=30):
            raise AppError(409, "QUERY_BUSY", "当前有查询任务正在执行，请稍后再恢复")
        paused = False
        if self.scheduler_service is not None:
            scheduler = self.scheduler_service.scheduler
            if scheduler.running:
                scheduler.pause()
                paused = True
        safety_backup = None
        try:
            safety_backup = self.create_backup()
            source_conn = sqlite3.connect(str(source))
            try:
                with self.db.connection() as destination_conn:
                    source_conn.backup(destination_conn)
            finally:
                source_conn.close()
            self.db.initialize()
            self.db.execute("DELETE FROM admin_sessions")
            if self.scheduler_service is not None:
                self.scheduler_service.apply_schedule()
        finally:
            if paused:
                self.scheduler_service.scheduler.resume()
        return {
            "restored": True,
            "backup_name": source.name,
            "safety_backup": safety_backup["name"] if safety_backup else None,
            "requires_login": True,
            "restored_at": to_iso(utc_now()),
        }
