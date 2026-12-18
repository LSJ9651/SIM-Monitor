from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app.errors import TelecomError
from app.telecom.auth import caesar
from app.telecom.client import TelecomClient, extract_login_result, normalize_device_id
from app.telecom.transport import TelecomTransport
from tests.helpers import DEVICE_ID, PHONE, TOKEN, login_success_response, token_expired_response

PROJECT_ROOT = Path(__file__).resolve().parents[2]
P1_TELECOM = (
    PROJECT_ROOT
    / "research"
    / "telecom-phone-device-id-tools"
    / "tools"
    / "telecom_auth"
    / "telecom.py"
)


class RecordingTransport:
    def __init__(self, response=None):
        self.response = response or login_success_response()
        self.calls = []

    def post(self, url, body, *, retries=None):
        self.calls.append({"url": url, "body": body, "retries": retries})
        return self.response


class P1Transport:
    def __init__(self):
        self.calls = []

    def post(self, host, path, body):
        self.calls.append({"url": f"{host.rstrip('/')}{path}", "body": body})
        return {"responseData": {"resultCode": "0000"}}


def _load_p1_module():
    if not P1_TELECOM.is_file():
        pytest.skip("reference project is not included in this checkout")
    spec = importlib.util.spec_from_file_location("p1_telecom_test", P1_TELECOM)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_trusted_login_matches_research_project_one_key_fields(monkeypatch):
    p1 = _load_p1_module()
    p1_transport = P1Transport()
    p1_auth = p1.TelecomAuth(PHONE, transport=p1_transport)
    p1_auth._candidate_device_id = DEVICE_ID
    assert p1_auth.verify_device_id("123456") is True
    p1_body = p1_transport.calls[0]["body"]

    transport = RecordingTransport()
    client = TelecomClient(transport=transport, query_retries=0)
    captured_plain = {}
    def fake_encrypt(text):
        captured_plain["plain"] = text
        return "CIPHER"

    monkeypatch.setattr(client, "encrypt", fake_encrypt)
    response = client.do_login(PHONE, "123456", device_id=DEVICE_ID)
    assert response["responseData"]["resultCode"] == "0000"
    call = transport.calls[0]
    our_body = call["body"]

    assert call["url"] == p1_transport.calls[0]["url"]
    p1_fields = dict(p1_body["content"]["fieldData"])
    our_fields = dict(our_body["content"]["fieldData"])
    assert p1_fields.pop("loginAuthCipherAsymmertric")
    assert our_fields.pop("loginAuthCipherAsymmertric") == "CIPHER"
    assert our_fields == p1_fields
    assert our_body["content"]["attach"] == p1_body["content"]["attach"] == "iPhone"
    p1_headers = dict(p1_body["headerInfos"])
    our_headers = dict(our_body["headerInfos"])
    assert p1_headers.pop("timestamp").endswith("00")
    ts = our_headers.pop("timestamp")
    assert our_headers == p1_headers
    assert captured_plain["plain"] == f"iPhone 14 15.4.0{DEVICE_ID[:12]}{PHONE}{ts}1234560$$$0."


def test_trusted_login_field_values_exact():
    transport = RecordingTransport()
    client = TelecomClient(transport=transport)
    client.encrypt = lambda text: "CIPHER"
    client.do_login(PHONE, "123456", device_id=DEVICE_ID.upper())
    body = transport.calls[0]["body"]
    fields = body["content"]["fieldData"]
    assert fields["androidId"] == caesar(DEVICE_ID)
    assert fields["authentication"] == caesar("123456")
    assert fields["deviceUid"] == f"3{PHONE}"
    assert fields["loginType"] == "4"
    assert fields["systemVersion"] == "15.4.0"
    assert fields["isChinatelecom"] == "0"
    assert fields["phoneNum"] == caesar(PHONE)
    assert body["headerInfos"]["userLoginName"] == caesar(PHONE)
    assert body["headerInfos"]["shopId"] == "20002"
    assert body["headerInfos"]["source"] == "110003"
    assert body["headerInfos"]["sourcePassword"] == "Sid98s"
    assert body["headerInfos"]["clientType"] == "#12.2.0#channel50#iPhone 14 Pro#"


def test_invalid_device_id_fails_before_request():
    transport = RecordingTransport()
    client = TelecomClient(transport=transport)
    with pytest.raises(TelecomError) as exc:
        client.do_login(PHONE, "123456", device_id="not-a-device-id")
    assert exc.value.code == "INVALID_DEVICE_ID"
    assert transport.calls == []


def test_query_request_bodies_and_endpoints():
    transport = RecordingTransport()
    client = TelecomClient(transport=transport, query_retries=2)
    client.set_login_info(
        {
            "phonenum": PHONE,
            "password": "123456",
            "token": TOKEN,
            "provinceCode": "600101",
            "cityCode": "8441900",
        }
    )
    client.qry_important_data()
    important_call = transport.calls[-1]
    assert important_call["url"] == "https://appfuwu.189.cn:9021/query/qryImportantData"
    assert important_call["retries"] == 2
    important_body = important_call["body"]
    assert important_body["headerInfos"]["code"] == "userFluxPackage"
    assert important_body["headerInfos"]["token"] == TOKEN
    assert important_body["headerInfos"]["userLoginName"] == caesar(PHONE)
    assert important_body["content"]["fieldData"]["account"] == caesar(PHONE)
    assert important_body["content"]["fieldData"]["provinceCode"] == "600101"
    assert important_body["content"]["fieldData"]["cityCode"] == "8441900"
    assert important_body["content"]["attach"] == "test"

    client.user_flux_package()
    flux_call = transport.calls[-1]
    assert flux_call["url"] == "https://appfuwu.189.cn:9021/query/userFluxPackage"
    flux_body = flux_call["body"]
    assert flux_body["headerInfos"]["token"] == TOKEN
    assert flux_body["content"]["fieldData"]["account"] == caesar(PHONE)
    assert flux_body["content"]["fieldData"]["queryFlag"] == "0"
    assert flux_body["content"]["fieldData"]["accessAuth"] == "1"


def test_transport_rejects_non_official_endpoint():
    with pytest.raises(TelecomError) as exc:
        TelecomTransport._validate_url("https://evil.example.com/login/client/userLoginNormal")
    assert exc.value.code == "INVALID_ENDPOINT"
    TelecomTransport._validate_url("https://appgologin.189.cn:9031/login/client/userLoginNormal")


def test_extract_login_result_errors():
    with pytest.raises(TelecomError) as device_exc:
        extract_login_result(
            login_success_response(result_code="3006", result_msg="设备未信任"),
            phone=PHONE,
            password="123456",
        )
    assert device_exc.value.code == "DEVICE_NOT_TRUSTED"

    with pytest.raises(TelecomError) as missing_exc:
        extract_login_result(
            {
                "headerInfos": {"code": "0000"},
                "responseData": {"resultCode": "0000", "data": {}},
            },
            phone=PHONE,
            password="123456",
        )
    assert missing_exc.value.code == "LOGIN_TOKEN_MISSING"


def test_token_invalid_detection():
    assert TelecomClient.is_token_invalid(token_expired_response()) is True
    assert TelecomClient.is_token_invalid(login_success_response()) is False


def test_normalize_device_id():
    assert normalize_device_id(f"  {DEVICE_ID.upper()}  ") == DEVICE_ID
    with pytest.raises(TelecomError):
        normalize_device_id("1234")
