from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .errors import ConfigError

_APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = _APP_ROOT if (_APP_ROOT / "frontend").is_dir() else _APP_ROOT.parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


FEISHU_WEBHOOK_PATH_PREFIX = "/open-apis/bot/v2/hook/"


def is_valid_feishu_webhook_url(value: str) -> bool:
    """Accept only a Feishu custom-bot V2 webhook URL."""
    if not isinstance(value, str) or not value or any(ch.isspace() for ch in value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() == "open.feishu.cn"
        and port in (None, 443)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path.startswith(FEISHU_WEBHOOK_PATH_PREFIX)
        and len(parsed.path) > len(FEISHU_WEBHOOK_PATH_PREFIX)
    )


@dataclass(slots=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    database_path: Path | None = None
    frontend_dist: Path = field(default_factory=lambda: PROJECT_ROOT / "frontend" / "dist")
    encryption_key: str = ""
    log_level: str = "INFO"
    secure_cookies: bool = False
    app_version: str = "1.0.0"
    session_idle_minutes: int = 30
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    telecom_timeout_seconds: float = 25.0
    telecom_query_retries: int = 2
    onboarding_ttl_seconds: int = 600
    scheduler_misfire_grace_seconds: int = 900
    backups_dir: Path = field(init=False)
    logs_dir: Path = field(init=False)

    # Notification secrets are intentionally environment-only.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    feishu_webhook_url: str = ""
    feishu_webhook_secret: str = ""

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root).resolve()
        self.data_dir = Path(self.data_dir).resolve()
        self.frontend_dist = Path(self.frontend_dist).resolve()
        if self.database_path is None:
            self.database_path = self.data_dir / "sim-monitor.sqlite3"
        else:
            self.database_path = Path(self.database_path).resolve()
        self.backups_dir = self.data_dir / "backups"
        self.logs_dir = self.data_dir / "logs"

    def prepare_directories(self) -> None:
        for directory in (self.data_dir, self.backups_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(directory, 0o700)
            except OSError:
                pass

    @classmethod
    def from_env(cls, *, load_dotenv: bool = True) -> "Settings":
        if load_dotenv:
            _load_dotenv(PROJECT_ROOT / ".env")
        data_dir = Path(os.environ.get("SIM_DATA_DIR") or (PROJECT_ROOT / "data"))
        db_raw = os.environ.get("SIM_DATABASE_PATH")
        database_path = Path(db_raw) if db_raw else None
        frontend_raw = os.environ.get("SIM_FRONTEND_DIST")
        frontend_dist = Path(frontend_raw) if frontend_raw else PROJECT_ROOT / "frontend" / "dist"
        settings = cls(
            data_dir=data_dir,
            database_path=database_path,
            frontend_dist=frontend_dist,
            encryption_key=os.environ.get("SIM_ENCRYPTION_KEY", ""),
            log_level=os.environ.get("SIM_LOG_LEVEL", "INFO").upper(),
            secure_cookies=_env_bool("SIM_SECURE_COOKIES", False),
            app_version=os.environ.get("SIM_APP_VERSION", "1.0.0"),
            smtp_host=os.environ.get("SMTP_HOST", "").strip(),
            smtp_port=int(os.environ.get("SMTP_PORT", "587") or "587"),
            smtp_username=os.environ.get("SMTP_USERNAME", "").strip(),
            smtp_password=os.environ.get("SMTP_PASSWORD", ""),
            smtp_from=os.environ.get("SMTP_FROM", "").strip(),
            smtp_use_tls=_env_bool("SMTP_USE_TLS", True),
            smtp_use_ssl=_env_bool("SMTP_USE_SSL", False),
            telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
            feishu_webhook_url=os.environ.get("FEISHU_WEBHOOK_URL", "").strip(),
            feishu_webhook_secret=os.environ.get("FEISHU_WEBHOOK_SECRET", "").strip(),
        )
        settings.prepare_directories()
        if not settings.encryption_key:
            raise ConfigError(
                "SIM_ENCRYPTION_KEY is not set. Copy .env.example to .env and run: python -m app.cli generate-key"
            )
        from .crypto import derive_key

        derive_key(settings.encryption_key)
        return settings

    def notification_readiness(self) -> dict:
        return {
            "email": bool(self.smtp_host and (self.smtp_from or self.smtp_username)),
            "telegram": bool(self.telegram_bot_token),
            "feishu": is_valid_feishu_webhook_url(self.feishu_webhook_url),
        }
