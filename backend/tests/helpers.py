from __future__ import annotations

import copy
from collections import deque
from typing import Any

from app.errors import TelecomError
from app.telecom.client import TelecomClient, extract_login_result

PHONE = "15312349651"
DEVICE_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
TOKEN = "T" * 176
NEW_TOKEN = "N" * 176


def important_response(*, balance: str = "24.90", flow_kb: int = 409600, id: int | None = None) -> dict:
    return {
        "headerInfos": {"code": "0000", "reason": "操作成功"},
        "responseData": {
            "resultCode": "0000",
            "resultMsg": "操作成功",
            "data": {
                "balanceInfo": {
                    "indexBalanceDataInfo": {"balance": balance},
                    "errorMes": "",
                    "phoneBillBars": [],
                },
                "flowInfo": {
                    "totalAmount": {"used": 0, "balance": flow_kb, "over": 0},
                    "commonFlow": {"used": 0, "balance": flow_kb, "over": 0},
                    "specialAmount": {"used": 0, "balance": 0, "over": 0},
                    "flowList": [
                        {
                            "title": "国内通用流量",
                            "leftTitle": "已用",
                            "rightTitle": "剩余",
                            "leftTitleHh": "0MB",
                            "rightTitleHh": f"{flow_kb // 1024}MB",
                            "rightTitleEnd": f"0MB/{flow_kb // 1024}MB",
                        }
                    ],
                },
                "voiceInfo": {
                    "voiceDataInfo": {"used": 0, "balance": 0, "total": 0}
                },
                "integralInfo": {},
                "storageInfo": {},
                "thresholdTypes": [],
            },
        },
    }


def flux_response(packages: list[dict] | None = None) -> dict:
    if packages is None:
        packages = [
            {
                "title": "国内通用流量",
                "productInfos": [
                    {
                        "title": "电信无忧卡201905-国内移动上网流量",
                        "infiniteTitle": "",
                        "leftTitle": "已用",
                        "leftHighlight": "0MB",
                        "rightCommon": "400MB",
                    },
                    {
                        "title": "电信无忧卡201905-国内移动上网流量",
                        "infiniteTitle": "",
                        "leftTitle": "已用",
                        "leftHighlight": "0MB",
                        "rightCommon": "400MB",
                    },
                ],
            }
        ]
    return {
        "headerInfos": {"code": "0000", "reason": "操作成功"},
        "responseData": {
            "resultCode": "0000",
            "resultMsg": "操作成功",
            "data": {
                "productOFFRatable": {"ratableResourcePackages": packages},
                "mainProductOFFInfo": {},
                "queryFailInfo": {},
            },
        },
    }


def login_success_response(*, token: str = TOKEN, result_code: str = "0000", result_msg: str = "操作成功") -> dict:
    return {
        "headerInfos": {"code": "0000", "reason": "操作成功"},
        "responseData": {
            "resultCode": result_code,
            "resultMsg": result_msg,
            "data": {
                "loginSuccessResult": {
                    "token": token,
                    "provinceCode": "600101",
                    "cityCode": "8441900",
                }
            }
            if result_code == "0000"
            else {},
        },
    }


def token_expired_response() -> dict:
    return {"headerInfos": {"code": "X201", "reason": "Token失效"}}


class FakeTelecomClient:
    def __init__(self):
        self.login_info: dict = {}
        self.token: str | None = None
        self.calls: list[dict] = []
        self.login_responses = deque()
        self.important_responses = deque()
        self.flux_responses = deque()

    def set_login_info(self, login_info: dict) -> None:
        self.login_info = dict(login_info)
        self.token = login_info.get("token")

    def do_login(self, phonenum: str, password: str, *, device_id: str) -> dict:
        self.calls.append({"method": "do_login", "phonenum": phonenum, "device_id": device_id})
        return self.login_responses.popleft() if self.login_responses else login_success_response()

    def authenticate_device(self, phonenum: str, password: str, device_id: str) -> dict:
        self.calls.append(
            {"method": "authenticate_device", "phonenum": phonenum, "device_id": device_id}
        )
        raw = self.login_responses.popleft() if self.login_responses else login_success_response()
        return extract_login_result(raw, phone=phonenum, password=password)

    def qry_important_data(self, *, token: str | None = None) -> dict:
        self.calls.append({"method": "important", "token": token})
        if self.important_responses:
            return self.important_responses.popleft()
        return important_response()

    def user_flux_package(self, *, token: str | None = None) -> dict:
        self.calls.append({"method": "flux_package", "token": token})
        if self.flux_responses:
            return self.flux_responses.popleft()
        return flux_response()

    @staticmethod
    def is_token_invalid(response: dict) -> bool:
        return TelecomClient.is_token_invalid(response)


class FakeAuthSession:
    def __init__(self, phone: str):
        self.phone = phone
        self.calls: list[tuple] = []
        self.challenge_count = 0

    def get_challenge(self) -> dict:
        self.challenge_count += 1
        return {
            "background_img": "aGVsbG8=",
            "slider_img": "aGVsbG8=",
            "background_width": 340,
            "background_height": 200,
            "slider_width": 60,
            "slider_height": 200,
        }

    def send_sms(self, distance: float, track: str, start_time: int, end_time: int) -> None:
        self.calls.append(("send_sms", distance, track, start_time, end_time))

    def submit_sms(self, code: str) -> str:
        self.calls.append(("submit_sms", code))
        if code != "123456":
            raise TelecomError("SMS_LOGIN_FAILED", "短信验证码验证失败，请检查验证码", category="auth")
        return DEVICE_ID


def make_fake_client_factory(client: FakeTelecomClient):
    return lambda: client


def sample_flow_response_with_invalid_package() -> dict:
    return {
        "headerInfos": {"code": "0000"},
        "responseData": {"resultCode": "0000", "data": {}},
    }


def deepcopy(data: Any) -> Any:
    return copy.deepcopy(data)


def setup_admin(client, password: str = "password123") -> str:
    response = client.post("/api/auth/setup", json={"password": password})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def write_headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}

def complete_onboarding(client, csrf: str, *, phone: str = PHONE, note: str = "主卡", password: str = "123456"):
    track = "0.100#0.000#1700000000000%0.250#0.000#1700000000100"
    challenge = client.post(
        "/api/onboarding/challenge",
        json={"phone": phone},
        headers=write_headers(csrf),
    )
    assert challenge.status_code == 200, challenge.text
    session_id = challenge.json()["session_id"]
    send = client.post(
        f"/api/onboarding/{session_id}/send-sms",
        json={
            "distance": 0.25,
            "track": track,
            "start_time": 1700000000000,
            "end_time": 1700000000100,
        },
        headers=write_headers(csrf),
    )
    assert send.status_code == 200, send.text
    verify = client.post(
        f"/api/onboarding/{session_id}/verify-sms",
        json={"code": "123456"},
        headers=write_headers(csrf),
    )
    assert verify.status_code == 200, verify.text
    complete = client.post(
        f"/api/onboarding/{session_id}/complete",
        json={"service_password": password, "note": note},
        headers=write_headers(csrf),
    )
    assert complete.status_code == 200, complete.text
    return session_id, complete.json()