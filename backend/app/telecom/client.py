from __future__ import annotations

import base64
import re
from datetime import datetime

from Crypto.Cipher import PKCS1_v1_5
from Crypto.PublicKey import RSA

from ..errors import TelecomError
from ..timeutil import APP_TZ
from .auth import RSA_PUB_B64, caesar
from .transport import TelecomTransport

DEVICE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
PUBLIC_KEY_PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    + RSA_PUB_B64
    + "\n-----END PUBLIC KEY-----"
)


def normalize_device_id(value: str) -> str:
    device_id = str(value or "").strip().lower()
    if not DEVICE_ID_RE.fullmatch(device_id):
        raise TelecomError("INVALID_DEVICE_ID", "DeviceId 必须是 32 位十六进制字符串", category="validation")
    return device_id


class TelecomClient:
    """Trusted login and query client adapted from ChinaTelecomMonitor (AGPL-3.0)."""

    def __init__(self, *, transport: TelecomTransport | None = None, query_retries: int = 2):
        self._transport = transport or TelecomTransport()
        self._query_retries = max(0, query_retries)
        self.login_info: dict = {}
        self.phonenum: str | None = None
        self.password: str | None = None
        self.token: str | None = None
        self.client_type = "#12.2.0#channel50#iPhone 14 Pro#"

    def set_login_info(self, login_info: dict) -> None:
        self.login_info = dict(login_info or {})
        self.phonenum = self.login_info.get("phonenum")
        self.password = self.login_info.get("password")
        self.token = self.login_info.get("token")

    @staticmethod
    def trans_number(value: str, encode: bool = True) -> str:
        return caesar(value, 2 if encode else -2)

    @staticmethod
    def encrypt(text: str) -> str:
        public_key = RSA.import_key(PUBLIC_KEY_PEM.encode("utf-8"))
        cipher = PKCS1_v1_5.new(public_key)
        return base64.b64encode(cipher.encrypt(text.encode("utf-8"))).decode("ascii")

    def do_login(self, phonenum: str, password: str, *, device_id: str) -> dict:
        phone = (phonenum or self.phonenum or "").strip()
        service_password = password or self.password or ""
        if not re.fullmatch(r"[0-9]{11}", phone):
            raise TelecomError("INVALID_PHONE", "手机号格式无效", category="validation")
        if not service_password:
            raise TelecomError("MISSING_PASSWORD", "请输入电信服务密码", category="validation")
        device = normalize_device_id(device_id)
        ts = datetime.now(APP_TZ).strftime("%Y%m%d%H%M%S")
        encrypted_text = (
            f"iPhone 14 15.4.0{device[:12]}{phone}{ts}{service_password}0$$$0."
        )
        body = {
            "content": {
                "fieldData": {
                    "accountType": "",
                    "androidId": self.trans_number(device),
                    "authentication": self.trans_number(service_password),
                    "deviceUid": f"3{phone}",
                    "isChinatelecom": "0",
                    "loginAuthCipherAsymmertric": self.encrypt(encrypted_text),
                    "loginType": "4",
                    "phoneNum": self.trans_number(phone),
                    "systemVersion": "15.4.0",
                },
                "attach": "iPhone",
            },
            "headerInfos": {
                "code": "userLoginNormal",
                "clientType": self.client_type,
                "timestamp": ts,
                "shopId": "20002",
                "source": "110003",
                "sourcePassword": "Sid98s",
                "userLoginName": self.trans_number(phone),
            },
        }
        return self._transport.post(
            "https://appgologin.189.cn:9031/login/client/userLoginNormal",
            body,
            retries=1,
        )

    def authenticate_device(self, phonenum: str, password: str, device_id: str) -> dict:
        response = self.do_login(phonenum, password, device_id=device_id)
        return extract_login_result(response, phone=phonenum, password=password)

    @staticmethod
    def is_token_invalid(response: dict) -> bool:
        if not isinstance(response, dict):
            return False
        header = response.get("headerInfos") or {}
        if str(header.get("code") or "") == "X201":
            return True
        response_data = response.get("responseData")
        if isinstance(response_data, dict) and str(response_data.get("resultCode") or "") == "X201":
            return True
        return False

    def qry_important_data(self, *, token: str | None = None) -> dict:
        if not self.phonenum:
            raise TelecomError("NOT_LOGGED_IN", "账户登录信息不存在", category="auth")
        ts = datetime.now(APP_TZ).strftime("%Y%m%d%H%M00")
        body = {
            "content": {
                "fieldData": {
                    "provinceCode": self.login_info.get("provinceCode") or "600101",
                    "cityCode": self.login_info.get("cityCode") or "8441900",
                    "shopId": "20002",
                    "isChinatelecom": "0",
                    "account": self.trans_number(self.phonenum),
                },
                "attach": "test",
            },
            "headerInfos": {
                "code": "userFluxPackage",
                "clientType": self.client_type,
                "timestamp": ts,
                "shopId": "20002",
                "source": "110003",
                "sourcePassword": "Sid98s",
                "userLoginName": self.trans_number(self.phonenum),
                "token": token or self.token or "",
            },
        }
        return self._transport.post(
            "https://appfuwu.189.cn:9021/query/qryImportantData",
            body,
            retries=self._query_retries,
        )

    def user_flux_package(self, *, token: str | None = None) -> dict:
        if not self.phonenum:
            raise TelecomError("NOT_LOGGED_IN", "账户登录信息不存在", category="auth")
        ts = datetime.now(APP_TZ).strftime("%Y%m%d%H%M00")
        body = {
            "content": {
                "fieldData": {
                    "queryFlag": "0",
                    "accessAuth": "1",
                    "account": self.trans_number(self.phonenum),
                },
                "attach": "test",
            },
            "headerInfos": {
                "code": "userFluxPackage",
                "clientType": self.client_type,
                "timestamp": ts,
                "shopId": "20002",
                "source": "110003",
                "sourcePassword": "Sid98s",
                "userLoginName": self.trans_number(self.phonenum),
                "token": token or self.token or "",
            },
        }
        return self._transport.post(
            "https://appfuwu.189.cn:9021/query/userFluxPackage",
            body,
            retries=self._query_retries,
        )


def extract_login_result(response: dict, *, phone: str, password: str) -> dict:
    if not isinstance(response, dict):
        raise TelecomError("INVALID_RESPONSE", "电信登录接口返回结构异常", category="response")
    header = response.get("headerInfos") or {}
    response_data = response.get("responseData")
    header_code = str(header.get("code") or "")
    header_reason = str(header.get("reason") or header.get("resultDesc") or "")
    if not isinstance(response_data, dict):
        if header_code == "X201":
            raise TelecomError("TOKEN_INVALID", "电信登录状态已失效", category="auth")
        raise TelecomError("LOGIN_FAILED", "电信登录接口返回异常", category="carrier")
    result_code = str(response_data.get("resultCode") or "")
    result_msg = str(response_data.get("resultMsg") or response_data.get("resultDesc") or header_reason or "")
    if result_code == "3006":
        raise TelecomError(
            "DEVICE_NOT_TRUSTED",
            "电信返回 3006：设备未信任，请重新完成短信授权",
            category="device",
        )
    if result_code != "0000":
        friendly = "电信登录失败"
        if result_code:
            friendly = f"电信登录失败（代码 {result_code}）"
        if result_msg and "密码" in result_msg:
            friendly = "服务密码错误或登录被拒绝"
        raise TelecomError("LOGIN_FAILED", friendly, category="auth")
    data = response_data.get("data") or {}
    login_result = data.get("loginSuccessResult") if isinstance(data, dict) else None
    if not isinstance(login_result, dict) or not str(login_result.get("token") or "").strip():
        raise TelecomError("LOGIN_TOKEN_MISSING", "电信登录成功但未返回有效 Token", category="auth")
    token = str(login_result["token"]).strip()
    login_info = dict(login_result)
    login_info.update(
        {
            "phonenum": phone,
            "password": password,
            "token": token,
        }
    )
    return {
        "result_code": result_code,
        "result_msg": result_msg,
        "header_code": header_code,
        "header_reason": header_reason,
        "login_info": login_info,
    }


def extract_query_data(response: dict, endpoint_name: str) -> dict:
    if not isinstance(response, dict):
        raise TelecomError("INVALID_RESPONSE", "电信查询接口返回结构异常", category="response")
    if TelecomClient.is_token_invalid(response):
        raise TelecomError("TOKEN_INVALID", "Token 已失效", category="token")
    header = response.get("headerInfos") or {}
    header_code = str(header.get("code") or "")
    header_reason = str(header.get("reason") or "")
    response_data = response.get("responseData")
    if not isinstance(response_data, dict):
        safe_reason = header_reason or f"接口代码 {header_code or 'UNKNOWN'}"
        raise TelecomError("QUERY_FAILED", f"{endpoint_name}查询失败：{safe_reason}", category="carrier")
    data = response_data.get("data")
    if not isinstance(data, dict):
        raise TelecomError("INVALID_RESPONSE", f"{endpoint_name}返回的数据结构不完整", category="response")
    return data
