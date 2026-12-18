from __future__ import annotations

import base64
import hashlib
from datetime import datetime

from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

from ..errors import TelecomError
from ..timeutil import APP_TZ
from .transport import TelecomTransport

RSA_PUB_B64 = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDBkLT15ThVgz6/NOl6s8GNPofd"
    "WzWbCkWnkaAm7O2LjkM1H7dMvzkiqdxU02jamGRHLX/ZNMCXHnPcW/sDhiFCBN18"
    "qFvy8g6VYb9QtroI09e176s+ZCtiv7hbin2cCTj99iUpnEloZm19lwHyo69u5UMi"
    "PMpq0/XKBO8lYhN/gwIDAQAB"
)


def caesar(text: str, shift: int = 2) -> str:
    return "".join(chr((ord(char) + shift) & 0xFFFF) for char in text)


def rsa_encrypt_b64(text: str) -> str:
    public_key = RSA.import_key(base64.b64decode(RSA_PUB_B64))
    cipher = PKCS1_v1_5.new(public_key)
    return base64.b64encode(cipher.encrypt(text.encode("utf-8"))).decode("ascii")


def aes_ecb_encrypt_b64(text: str, key: bytes) -> str:
    cipher = AES.new(key, AES.MODE_ECB)
    encrypted = cipher.encrypt(pad(text.encode("utf-8"), AES.block_size))
    return base64.b64encode(encrypted).decode("ascii")


class TelecomAuthSession:
    """DeviceId onboarding protocol adapted from telecom-phone-device-id-tools (MIT)."""

    def __init__(self, phone: str, *, transport: TelecomTransport | None = None):
        self.phone = phone
        self._uid = hashlib.md5(f"CT_IOS_11_{phone}".encode("utf-8")).hexdigest()
        self._key = ""
        self._isct = "0"
        self._slider: dict | None = None
        self._candidate_device_id: str | None = None
        self._transport = transport or TelecomTransport()

    def _update_login_state(self, data: dict) -> None:
        if data.get("key"):
            self._key = str(data["key"])
        if data.get("isChinatelecom") is not None:
            self._isct = str(data["isChinatelecom"])

    def _login_v2(self, code: str, field_data: dict, header_extra: dict | None = None) -> tuple[dict, dict]:
        headers = {
            "broadAccount": "",
            "broadToken": "",
            "fixedLineAccount": "",
            "fixedLineToken": "",
            "provinceCode": "",
            "code": code,
            "source": "120002",
            "sourcePassword": "TiqmIZ",
            "userLoginName": "",
            "clientType": "#13.4.0#channel50#iPhone 11 Pro Max#",
            "token": "",
            "timestamp": datetime.now(APP_TZ).strftime("%Y%m%d%H%M%S"),
            "shopId": "20004",
        }
        if header_extra:
            headers.update(header_extra)
        body = {
            "headerInfos": headers,
            "content": {"attach": "iPhone", "fieldData": field_data},
        }
        result = self._transport.post(
            f"https://appgologinsz.189.cn/login/client/{code}",
            body,
            retries=0,
        )
        if not isinstance(result.get("responseData"), dict):
            raise TelecomError("INVALID_RESPONSE", "电信接口返回结构异常", category="response")
        response_data = result["responseData"]
        data = response_data.get("data") or {}
        if not isinstance(data, dict):
            raise TelecomError("INVALID_RESPONSE", "电信接口返回结构异常", category="response")
        return response_data, data

    def get_challenge(self) -> dict:
        random_fields = {
            "deviceUid": self._uid,
            "imsi": "",
            "key": self._key,
            "payType": "",
            "phoneNum": caesar(self.phone),
            "salesProdId": "",
            "scene": "55",
            "signSignatureString": "",
            "validationCode": "",
        }
        _, random_data = self._login_v2("getLoginRandomCode", random_fields)
        self._update_login_state(random_data)
        slider_fields = {
            "account": caesar(self.phone),
            "clientType": "1",
            "deviceUid": caesar(self._uid),
            "scene": "1",
        }
        _, slider = self._login_v2("getSliderVerificationPicture", slider_fields)
        background = slider.get("backgroundImg") or slider.get("bigImg")
        slider_image = slider.get("sliderImg") or slider.get("smallImg")
        if not background or not slider_image or not slider.get("key") or not slider.get("extra"):
            raise TelecomError("INCOMPLETE_CHALLENGE", "电信接口未返回完整的滑块验证数据", category="carrier")
        self._slider = {"key": str(slider["key"]), "extra": str(slider["extra"])}
        return {
            "background_img": background,
            "slider_img": slider_image,
            "background_width": slider.get("backgroundWidth"),
            "background_height": slider.get("backgroundHeight"),
            "slider_width": slider.get("sliderWidth"),
            "slider_height": slider.get("sliderHeight"),
        }

    def send_sms(self, distance: float, track: str, start_time: int, end_time: int) -> None:
        if not self._slider:
            raise TelecomError("MISSING_CHALLENGE", "滑块已失效，请刷新后重试", category="validation")
        try:
            key = base64.b64decode(self._slider["extra"], validate=True)
        except (ValueError, TypeError) as exc:
            raise TelecomError("INVALID_CHALLENGE", "滑块数据无效，请刷新后重试", category="response") from exc
        verification_fields = {
            "account": caesar(self.phone),
            "clientType": "1",
            "deviceUid": caesar(self._uid),
            "distance": aes_ecb_encrypt_b64("%.4f" % distance, key),
            "endTime": aes_ecb_encrypt_b64(str(end_time), key),
            "startTime": aes_ecb_encrypt_b64(str(start_time), key),
            "key": self._slider["key"],
            "scene": "1",
            "shopId": "20002",
            "slidingTrack": aes_ecb_encrypt_b64(track, key),
        }
        _, verification = self._login_v2("verificationSliderPicture", verification_fields)
        signature = verification.get("signSignatureString")
        if not signature:
            raise TelecomError("SLIDER_REJECTED", "滑块验证未通过，请刷新后重试", category="carrier")
        sms_fields = {
            "deviceUid": self._uid,
            "imsi": "",
            "key": self._key,
            "payType": "",
            "phoneNum": caesar(self.phone),
            "salesProdId": "",
            "scene": "55",
            "signSignatureString": signature,
            "validationCode": "",
        }
        headers, data = self._login_v2("getLoginRandomCode", sms_fields)
        self._update_login_state(data)
        result_code = str(headers.get("resultCode") or "")
        description = str(headers.get("resultDesc") or "")
        if result_code not in ("0", "0000") and not any(hint in description for hint in ("成功", "60s", "重复获取")):
            raise TelecomError(
                "SMS_FAILED",
                "短信发送失败，请稍后重试或刷新滑块",
                category="carrier",
                http_status=int(result_code) if result_code.isdigit() else None,
            )

    def submit_sms(self, code: str) -> str:
        timestamp = datetime.now(APP_TZ).strftime("%Y%m%d%H%M%S")

        def padded(value: str, length: int) -> str:
            return (value or "")[:length].ljust(length, "$")

        model_prefix = "iPhone 11"[:10].ljust(10, " ")
        plain = (
            model_prefix
            + "16.1."
            + self._uid[:12]
            + self.phone[:11]
            + timestamp[:14]
            + padded(code, 6)
            + padded("0", 4)
            + padded("0.000000", 2)
        )
        fields = {
            "accountType": "",
            "authentication": base64.b64encode(caesar(code).encode("utf-8")).decode("ascii"),
            "clientType": "1",
            "deviceUid": self._uid,
            "isChinatelecom": self._isct or "1",
            "loginAuthCipherAsymmertric": rsa_encrypt_b64(plain),
            "loginType": "2",
            "phoneNum": caesar(self.phone),
            "signSignatureString": "",
            "systemVersion": "16.1.1",
        }
        _, data = self._login_v2(
            "userLoginNormal",
            fields,
            {"userLoginName": caesar(self.phone), "timestamp": timestamp},
        )
        login_result = data.get("loginSuccessResult") or {}
        if not isinstance(login_result, dict) or not login_result.get("token"):
            raise TelecomError("SMS_LOGIN_FAILED", "短信验证码验证失败，请检查验证码", category="auth")
        self._candidate_device_id = self._uid
        return self._candidate_device_id

    def verify_device_id(self, service_password: str) -> str:
        if not self._candidate_device_id:
            raise TelecomError("MISSING_LOGIN", "请先完成短信验证", category="validation")
        return self._candidate_device_id
