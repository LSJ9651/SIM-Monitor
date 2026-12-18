from __future__ import annotations

import pytest

from app.errors import ParseError
from app.telecom.parser import (
    normalize_flux_packages,
    normalize_important_data,
    parse_size_to_kb,
)
from tests.helpers import flux_response, important_response


def test_normalize_important_data_live_sample():
    response = important_response()
    summary = normalize_important_data(
        response["responseData"]["data"], captured_at="2026-12-18T00:00:00Z"
    )
    assert summary["balance_cents"] == 2490
    assert summary["balance_yuan"] == 24.9
    assert summary["flow_used_kb"] == 0
    assert summary["flow_total_kb"] == 409600
    assert summary["flow_remaining_kb"] == 409600
    assert summary["common_used_kb"] == 0
    assert summary["common_balance_kb"] == 409600
    assert summary["common_total_kb"] == 409600
    assert summary["special_used_kb"] == 0
    assert summary["special_balance_kb"] == 0
    assert summary["special_total_kb"] == 0
    assert summary["special_over_kb"] == 0
    assert summary["special_provided"] is True
    assert summary["voice_used_minutes"] == 0
    assert summary["voice_total_minutes"] == 0
    assert len(summary["flow_items"]) == 1
    item = summary["flow_items"][0]
    assert item["name"] == "国内通用流量"
    assert item["used_kb"] == 0
    assert item["balance_kb"] == 409600
    assert item["total_kb"] == 409600
    assert summary["warnings"] == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("400MB", 409600),
        ("1.5GB", 1572864),
        ("512KB", 512),
        (1024, 1024),
        (None, None),
        ("unknown", None),
    ],
)
def test_parse_size_to_kb(value, expected):
    assert parse_size_to_kb(value) == expected


def test_parse_flow_over_limit_item():
    data = important_response()["responseData"]["data"]
    data["flowInfo"]["flowList"] = [
        {
            "title": "国内通用流量",
            "leftTitle": "超出",
            "rightTitle": "已用",
            "rightTitleEnd": "0MB/400MB",
            "leftTitleHh": "10MB",
            "rightTitleHh": "10MB",
        }
    ]
    summary = normalize_important_data(data)
    item = summary["flow_items"][0]
    assert item["balance_kb"] == -10 * 1024
    assert item["total_kb"] == 400 * 1024
    assert item["used_kb"] == 410 * 1024


def test_missing_core_structure_raises():
    data = important_response()["responseData"]["data"]
    del data["balanceInfo"]
    with pytest.raises(ParseError):
        normalize_important_data(data)


def test_flux_packages_live_sample():
    response = flux_response()
    packages = normalize_flux_packages(response["responseData"]["data"])
    assert len(packages) == 1
    assert packages[0]["title"] == "国内通用流量"
    assert packages[0]["product_count"] == 2
    assert packages[0]["products"][0]["title"].startswith("电信无忧卡201905")


def test_flux_packages_invalid_structure_raises():
    with pytest.raises(ParseError):
        normalize_flux_packages({})


def test_flux_packages_empty_list_is_valid():
    data = {"productOFFRatable": {"ratableResourcePackages": []}}
    assert normalize_flux_packages(data) == []

def test_normalize_special_over_and_missing_special_flag():
    data = important_response()["responseData"]["data"]
    data["flowInfo"]["commonFlow"] = {"used": 100 * 1024, "balance": 300 * 1024, "over": 10 * 1024}
    data["flowInfo"]["specialAmount"] = {"used": 10 * 1024, "balance": 20 * 1024, "over": 5 * 1024}
    data["voiceInfo"]["voiceDataInfo"] = {"used": 12, "balance": 88, "total": 100}
    summary = normalize_important_data(data)
    assert summary["common_balance_kb"] == 300 * 1024
    assert summary["common_over_kb"] == 10 * 1024
    assert summary["special_used_kb"] == 10 * 1024
    assert summary["special_balance_kb"] == 20 * 1024
    assert summary["special_total_kb"] == 30 * 1024
    assert summary["special_over_kb"] == 5 * 1024
    assert summary["special_provided"] is True
    assert summary["voice_balance_minutes"] == 88
    assert summary["voice_total_minutes"] == 100

    missing_special = important_response()["responseData"]["data"]
    del missing_special["flowInfo"]["specialAmount"]
    missing_summary = normalize_important_data(missing_special)
    assert missing_summary["special_provided"] is False
    assert missing_summary["special_total_kb"] == 0
    assert "接口未提供专用流量明细" in missing_summary["warnings"]
