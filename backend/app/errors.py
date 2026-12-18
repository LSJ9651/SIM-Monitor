from __future__ import annotations


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ConfigError(RuntimeError):
    pass


class CryptoError(RuntimeError):
    pass


class TelecomError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        category: str = "carrier",
        retryable: bool = False,
        http_status: int | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.category = category
        self.retryable = retryable
        self.http_status = http_status


class ParseError(TelecomError):
    def __init__(self, code: str, message: str):
        super().__init__(code, message, category="parse")
