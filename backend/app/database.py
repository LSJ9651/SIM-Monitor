from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from .timeutil import utc_now_iso

SCHEMA_VERSION = 3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    password_changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    user_agent TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_expires ON admin_sessions(expires_at);

CREATE TABLE IF NOT EXISTS auth_rate_limits (
    key TEXT PRIMARY KEY,
    failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    carrier TEXT NOT NULL DEFAULT 'telecom',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    auth_status TEXT NOT NULL DEFAULT 'pending_auth'
        CHECK (auth_status IN ('normal', 'pending_auth', 'auth_invalid')),
    query_status TEXT NOT NULL DEFAULT 'never'
        CHECK (query_status IN ('never', 'running', 'success', 'failed')),
    last_query_at TEXT,
    last_success_at TEXT,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    latest_balance_cents INTEGER,
    latest_flow_used_kb INTEGER,
    latest_flow_total_kb INTEGER,
    latest_flow_remaining_kb INTEGER,
    latest_common_used_kb INTEGER,
    latest_common_total_kb INTEGER,
    latest_special_used_kb INTEGER,
    latest_special_total_kb INTEGER,
    latest_voice_used INTEGER,
    latest_voice_total INTEGER,
    latest_package_count INTEGER,
    latest_summary_json TEXT,
    latest_query_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_accounts_active ON accounts(deleted_at, enabled);
CREATE INDEX IF NOT EXISTS idx_accounts_phone ON accounts(phone);

CREATE TABLE IF NOT EXISTS credentials (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    password_enc TEXT NOT NULL,
    device_id_enc TEXT NOT NULL,
    token_enc TEXT,
    login_info_enc TEXT,
    device_id_bound_at TEXT,
    token_updated_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    trigger_type TEXT NOT NULL CHECK (trigger_type IN ('initial', 'scheduled', 'manual', 'catchup')),
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error_code TEXT,
    error_message TEXT,
    error_category TEXT,
    balance_cents INTEGER,
    balance_yuan REAL,
    flow_used_kb INTEGER,
    flow_total_kb INTEGER,
    flow_remaining_kb INTEGER,
    common_used_kb INTEGER,
    common_total_kb INTEGER,
    special_used_kb INTEGER,
    special_total_kb INTEGER,
    voice_used_minutes INTEGER,
    voice_balance_minutes INTEGER,
    voice_total_minutes INTEGER,
    package_count INTEGER,
    summary_json TEXT,
    relogin_attempted INTEGER NOT NULL DEFAULT 0,
    relogin_succeeded INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_query_history_account_time ON query_history(account_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_query_history_status ON query_history(status);
CREATE INDEX IF NOT EXISTS idx_query_history_started ON query_history(started_at);

CREATE TABLE IF NOT EXISTS package_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    query_history_id INTEGER NOT NULL REFERENCES query_history(id) ON DELETE CASCADE,
    captured_at TEXT NOT NULL,
    package_index INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    product_count INTEGER NOT NULL DEFAULT 0,
    products_json TEXT NOT NULL DEFAULT '[]',
    total_kb INTEGER,
    used_kb INTEGER,
    balance_kb INTEGER
);
CREATE INDEX IF NOT EXISTS idx_package_history_query ON package_history(query_history_id, package_index);
CREATE INDEX IF NOT EXISTS idx_package_history_account ON package_history(account_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS notification_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    channel TEXT NOT NULL DEFAULT 'none' CHECK (channel IN ('none', 'email', 'telegram', 'feishu')),
    email_to TEXT NOT NULL DEFAULT '',
    telegram_chat_id TEXT NOT NULL DEFAULT '',
    notify_on_schedule INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_schedule IN (0, 1)),
    notify_on_anomaly INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_anomaly IN (0, 1)),
    notify_on_manual INTEGER NOT NULL DEFAULT 0 CHECK (notify_on_manual IN (0, 1)),
    low_balance_cents INTEGER NOT NULL DEFAULT 1000,
    low_flow_mb INTEGER NOT NULL DEFAULT 1024,
    consecutive_failure_threshold INTEGER NOT NULL DEFAULT 3,
    fields_json TEXT NOT NULL DEFAULT '["phone","balance","flow_used_total","common_remaining_total","special_remaining_total","voice_remaining_total","query_time"]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
    event_key TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    last_sent_at TEXT,
    last_error TEXT,
    payload_summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notification_events_active ON notification_events(active, account_id);

CREATE TABLE IF NOT EXISTS notification_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    channel TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notification_logs_time ON notification_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduler_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_key TEXT NOT NULL UNIQUE,
    trigger_type TEXT NOT NULL CHECK (trigger_type IN ('scheduled', 'manual_all', 'catchup')),
    scheduled_for TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed')),
    total_accounts INTEGER NOT NULL DEFAULT 0,
    success_accounts INTEGER NOT NULL DEFAULT 0,
    failed_accounts INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_scheduler_runs_started ON scheduler_runs(started_at DESC);
"""


NOTIFICATION_SETTINGS_TABLE_DDL = """
CREATE TABLE notification_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    channel TEXT NOT NULL DEFAULT 'none' CHECK (channel IN ('none', 'email', 'telegram', 'feishu')),
    email_to TEXT NOT NULL DEFAULT '',
    telegram_chat_id TEXT NOT NULL DEFAULT '',
    notify_on_schedule INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_schedule IN (0, 1)),
    notify_on_anomaly INTEGER NOT NULL DEFAULT 1 CHECK (notify_on_anomaly IN (0, 1)),
    notify_on_manual INTEGER NOT NULL DEFAULT 0 CHECK (notify_on_manual IN (0, 1)),
    low_balance_cents INTEGER NOT NULL DEFAULT 1000,
    low_flow_mb INTEGER NOT NULL DEFAULT 1024,
    consecutive_failure_threshold INTEGER NOT NULL DEFAULT 3,
    fields_json TEXT NOT NULL DEFAULT '["phone","balance","flow_used_total","common_remaining_total","special_remaining_total","voice_remaining_total","query_time"]',
    updated_at TEXT NOT NULL
)
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path),
            timeout=15.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def _migrate_notification_settings(self) -> None:
        """Upgrade notification_settings while preserving existing notification values."""
        now = utc_now_iso()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'notification_settings'"
            ).fetchone()
            table_sql = (row["sql"] or "") if row is not None else ""
            columns = {
                item["name"]
                for item in conn.execute("PRAGMA table_info(notification_settings)").fetchall()
            }
            if row is not None and "'feishu'" not in table_sql:
                conn.execute("ALTER TABLE notification_settings RENAME TO notification_settings_v1")
                conn.execute(NOTIFICATION_SETTINGS_TABLE_DDL)
                conn.execute(
                    """
                    INSERT INTO notification_settings(
                        id, enabled, channel, email_to, telegram_chat_id,
                        notify_on_schedule, notify_on_anomaly, notify_on_manual,
                        low_balance_cents, low_flow_mb, consecutive_failure_threshold,
                        fields_json, updated_at
                    )
                    SELECT id, enabled, channel, email_to, telegram_chat_id,
                           notify_on_schedule, notify_on_anomaly, 0,
                           low_balance_cents, low_flow_mb, consecutive_failure_threshold,
                           fields_json, updated_at
                    FROM notification_settings_v1
                    """
                )
                conn.execute("DROP TABLE notification_settings_v1")
            elif row is not None and "notify_on_manual" not in columns:
                conn.execute(
                    """
                    ALTER TABLE notification_settings
                    ADD COLUMN notify_on_manual INTEGER NOT NULL DEFAULT 0
                        CHECK (notify_on_manual IN (0, 1))
                    """
                )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (2, ?)",
                (now,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (3, ?)",
                (now,),
            )

    def initialize(self) -> None:
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_SQL)
        self._migrate_notification_settings()
        with self.connection() as conn:
            now = utc_now_iso()
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (1, ?)",
                (now,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO notification_settings(id, updated_at) VALUES (1, ?)",
                (now,),
            )
            default_settings = {
                "schedule": '{"enabled":false,"mode":"interval","interval_minutes":120,"daily_times":["08:00"]}',
                "schedule_state": "{}",
                "retention_days": "365",
            }
            for key, value in default_settings.items():
                conn.execute(
                    "INSERT OR IGNORE INTO system_settings(key, value, updated_at) VALUES (?, ?, ?)",
                    (key, value, now),
                )
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(sql, params)
            return cursor.lastrowid

    def execute_rowcount(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(sql, params)
            return cursor.rowcount

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.fetchone(sql, params)
        return None if row is None else row[0]

    def backup_to(self, target: Path) -> None:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        source = self._connect()
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
            destination.execute("PRAGMA journal_mode = DELETE")
            destination.commit()
        finally:
            destination.close()
            source.close()
        try:
            target.chmod(0o600)
        except OSError:
            pass
