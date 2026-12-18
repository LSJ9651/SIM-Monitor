from __future__ import annotations

import ssl
import time
from urllib.parse import urlsplit

import certifi
import httpx

from ..errors import TelecomError

ALLOWED_ENDPOINTS: dict[tuple[str, int], tuple[str, ...]] = {
    ("appgologinsz.189.cn", 443): ("/login/client/",),
    ("appgologin.189.cn", 9031): ("/login/client/userLoginNormal",),
    ("appfuwu.189.cn", 9021): ("/query/",),
}

BASE_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json; charset=UTF-8",
    "Connection": "Keep-Alive",
    "Accept-Encoding": "gzip",
    "user-agent": "P216010901",
}


def create_telecom_ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        context.set_ciphers("DEFAULT:@SECLEVEL=1")
    except ssl.SSLError:
        pass
    return context


class TelecomTransport:
    """Strict official-endpoint transport with optional bounded retries."""

    def __init__(self, *, timeout: float = 25.0, retries: int = 0):
        self.timeout = timeout
        self.retries = max(0, retries)
        self._ssl_context = create_telecom_ssl_context()

    @staticmethod
    def _validate_url(url: str) -> None:
        parsed = urlsplit(url)
        try:
            port = parsed.port or 443
        except ValueError as exc:
            raise TelecomError("INVALID_ENDPOINT", "电信接口地址无效", category="validation") from exc
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.hostname is None
        ):
            raise TelecomError("INVALID_ENDPOINT", "不允许访问非官方电信接口", category="validation")
        prefixes = ALLOWED_ENDPOINTS.get((parsed.hostname, port))
        if not prefixes or not any(parsed.path.startswith(prefix) for prefix in prefixes):
            raise TelecomError("INVALID_ENDPOINT", "不允许访问非官方电信接口", category="validation")

    def post(self, url: str, body: dict, *, retries: int | None = None) -> dict:
        self._validate_url(url)
        attempts = max(1, (self.retries if retries is None else retries) + 1)
        last_error: Exception | None = None
        with httpx.Client(
            verify=self._ssl_context,
            timeout=self.timeout,
            follow_redirects=False,
            http2=False,
        ) as client:
            for attempt in range(attempts):
                try:
                    response = client.post(url, json=body, headers=BASE_HEADERS)
                    if response.status_code >= 500:
                        raise TelecomError(
                            "CARRIER_HTTP_ERROR",
                            f"电信接口暂时不可用（HTTP {response.status_code}）",
                            category="network",
                            retryable=True,
                            http_status=response.status_code,
                        )
                    if response.status_code >= 400:
                        raise TelecomError(
                            "CARRIER_HTTP_ERROR",
                            f"电信接口返回 HTTP {response.status_code}",
                            category="network",
                            retryable=False,
                            http_status=response.status_code,
                        )
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise TelecomError(
                            "INVALID_RESPONSE",
                            "电信接口返回了无法解析的响应",
                            category="response",
                        ) from exc
                    if not isinstance(payload, dict):
                        raise TelecomError(
                            "INVALID_RESPONSE",
                            "电信接口返回结构异常",
                            category="response",
                        )
                    return payload
                except TelecomError as exc:
                    last_error = exc
                    if not exc.retryable or attempt >= attempts - 1:
                        raise
                except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                    last_error = exc
                    if attempt >= attempts - 1:
                        error = TelecomError(
                            "NETWORK_ERROR",
                            "连接电信接口失败，请检查服务器网络",
                            category="network",
                            retryable=True,
                        )
                        raise error from exc
                time.sleep(min(2.0, 0.6 * (attempt + 1)))
        if isinstance(last_error, TelecomError):
            raise last_error
        raise TelecomError("NETWORK_ERROR", "连接电信接口失败，请检查服务器网络", category="network", retryable=True)
