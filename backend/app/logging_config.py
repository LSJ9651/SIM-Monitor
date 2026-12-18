from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from .config import Settings

_PHONE_RE = re.compile(r"(?<![0-9])(1[3-9][0-9])[0-9]{4}([0-9]{4})(?![0-9])")
_HEX_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}(?![0-9a-fA-F])")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")
_TELEGRAM_RE = re.compile(r"(?i)/bot[^/\s]+/")
_FEISHU_HOOK_RE = re.compile(r"(open-apis/bot/v2/hook/)[A-Za-z0-9_-]+")
_SECRET_KV_RE = re.compile(
    r"(?i)(password|token|device_id|deviceid|service_password)\s*[=:]\s*[^,\s;]+"
)


def _sanitize_text(text: str) -> str:
    text = _PHONE_RE.sub(r"\1****\2", text)
    text = _HEX_RE.sub("[REDACTED_HEX]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED]", text)
    text = _TELEGRAM_RE.sub("/bot[REDACTED]/", text)
    text = _FEISHU_HOOK_RE.sub(r"\1[REDACTED]", text)
    text = _SECRET_KV_RE.sub(lambda match: f"{match.group(1)}=[REDACTED]", text)
    return text


class SensitiveDataFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn's AccessFormatter expects the original 5-tuple in record.args.
        # Redact string elements in place instead of flattening record.args.
        if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) >= 5:
            record.args = tuple(
                _sanitize_text(value) if isinstance(value, str) else value
                for value in record.args
            )
            return True
        try:
            text = record.getMessage()
        except Exception:
            return True
        record.msg = _sanitize_text(text)
        record.args = ()
        return True


def configure_logging(settings: Settings) -> None:
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("sim_monitor")
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root.setLevel(level)
    for existing in list(root.handlers):
        if getattr(existing, "_sim_monitor_handler", False):
            root.removeHandler(existing)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    filter_ = SensitiveDataFilter()

    file_handler = RotatingFileHandler(
        settings.logs_dir / "app.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(filter_)
    file_handler._sim_monitor_handler = True

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.addFilter(filter_)
    console_handler._sim_monitor_handler = True

    root.addHandler(file_handler)
    root.addHandler(console_handler)
    root.propagate = False

    # Apply the same redaction filter to uvicorn loggers when present.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        for handler in logger.handlers:
            if not any(isinstance(existing, SensitiveDataFilter) for existing in handler.filters):
                handler.addFilter(filter_)
