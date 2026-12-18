from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .config import Settings
from .container import build_container
from .crypto import generate_encryption_key
from .database import Database
from .errors import AppError, ConfigError
from .security import AuthService
from .services.backup import BackupService
from .timeutil import to_cn_datetime_text


def cmd_generate_key(_args) -> int:
    print(generate_encryption_key())
    return 0


def cmd_reset_password(_args) -> int:
    settings = Settings.from_env()
    db = Database(settings.database_path)
    db.initialize()
    password = getpass.getpass("新管理员密码（非空，最多 128 个字符）: ")
    confirm = getpass.getpass("再次输入新密码: ")
    if password != confirm:
        print("两次输入的密码不一致", file=sys.stderr)
        return 1
    try:
        AuthService(db, settings).reset_password(password)
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    print("管理员密码已重置，所有现有登录会话已注销。")
    return 0


def cmd_backup(_args) -> int:
    settings = Settings.from_env()
    db = Database(settings.database_path)
    db.initialize()
    service = BackupService(db, settings)
    info = service.create_backup()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_restore(args) -> int:
    settings = Settings.from_env()
    source = Path(args.path).resolve()
    if not source.is_file():
        print("备份文件不存在", file=sys.stderr)
        return 1
    db = Database(settings.database_path)
    db.initialize()
    service = BackupService(db, settings)
    try:
        result = service.restore_path(source)
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("恢复完成。请重启 SIM-Monitor 并重新登录。")
    return 0


def cmd_cleanup(_args) -> int:
    settings = Settings.from_env()
    container = build_container(settings)
    try:
        deleted = container.scheduler_service.cleanup_retention()
        print(json.dumps({"deleted_query_records": deleted}, ensure_ascii=False))
    finally:
        container.query_manager.shutdown(wait=False)
    return 0


def cmd_status(_args) -> int:
    settings = Settings.from_env()
    container = build_container(settings)
    try:
        setup_required = container.auth_service.setup_required()
        account_count = container.db.scalar("SELECT COUNT(*) FROM accounts WHERE deleted_at IS NULL")
        credentials_count = container.db.scalar("SELECT COUNT(*) FROM credentials")
        schedule = container.scheduler_service.get_schedule_config()
        state = container.scheduler_service.get_schedule_state()
        print(
            json.dumps(
                {
                    "version": settings.app_version,
                    "database_path": str(settings.database_path),
                    "setup_required": setup_required,
                    "accounts": int(account_count or 0),
                    "credentials": int(credentials_count or 0),
                    "schedule": schedule,
                    "last_run_at": state.get("last_run_at"),
                    "last_status": state.get("last_status"),
                    "notification_channels_ready": settings.notification_readiness(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        container.query_manager.shutdown(wait=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="SIM-Monitor 管理命令")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p = subparsers.add_parser("generate-key", help="生成 SIM_ENCRYPTION_KEY")
    p.set_defaults(func=cmd_generate_key)

    p = subparsers.add_parser("reset-password", help="通过 SSH 重置管理员密码")
    p.set_defaults(func=cmd_reset_password)

    p = subparsers.add_parser("backup", help="创建 SQLite 在线备份")
    p.set_defaults(func=cmd_backup)

    p = subparsers.add_parser("restore", help="恢复备份（请先停止 SIM-Monitor）")
    p.add_argument("path", help="备份文件路径")
    p.set_defaults(func=cmd_restore)

    p = subparsers.add_parser("cleanup", help="按保留期限清理历史数据")
    p.set_defaults(func=cmd_cleanup)

    p = subparsers.add_parser("status", help="查看数据库和调度状态")
    p.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
