from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from ..errors import ParseError

_SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?B)\s*$", re.IGNORECASE)
_FLOW_UNITS = {
    "B": Decimal(1) / Decimal(1024),
    "KB": Decimal(1),
    "MB": Decimal(1024),
    "GB": Decimal(1024 * 1024),
    "TB": Decimal(1024 * 1024 * 1024),
}
_SAFE_PRODUCT_KEYS = (
    "title",
    "infiniteTitle",
    "infiniteValue",
    "infiniteUnit",
    "leftTitle",
    "leftHighlight",
    "leftTitleHh",
    "leftUnit",
    "rightCommon",
    "rightCommonUnit",
    "rightTitle",
    "rightTitleEnd",
    "rightTitleHh",
    "rightHighlight",
    "rightUnit",
    "unit",
)


def _decimal(value, field_name: str) -> Decimal:
    if isinstance(value, bool) or value is None or value == "":
        raise ParseError("PARSE_ERROR", f"{field_name} 缺失")
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ParseError("PARSE_ERROR", f"{field_name} 格式异常") from exc
    if not result.is_finite():
        raise ParseError("PARSE_ERROR", f"{field_name} 格式异常")
    return result


def _integer(value, field_name: str, default: int | None = 0) -> int | None:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ParseError("PARSE_ERROR", f"{field_name} 格式异常")
    try:
        return int(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError) as exc:
        raise ParseError("PARSE_ERROR", f"{field_name} 格式异常") from exc


def parse_size_to_kb(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return int(Decimal(str(value)))
    if not isinstance(value, str):
        return None
    match = _SIZE_RE.fullmatch(value)
    if not match:
        return None
    amount = Decimal(match.group(1))
    unit = match.group(2).upper()
    return int((amount * _FLOW_UNITS[unit]).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _parse_flow_item(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or "")
    if "流量" not in title:
        return None
    left_title = str(item.get("leftTitle") or "")
    right_title = str(item.get("rightTitle") or "")
    right_title_end = str(item.get("rightTitleEnd") or "")

    used_kb: int | None = None
    balance_kb: int | None = None
    total_kb: int | None = None

    if "已用" in left_title and "剩余" in right_title:
        used_kb = parse_size_to_kb(item.get("leftTitleHh"))
        balance_kb = parse_size_to_kb(item.get("rightTitleHh"))
        if used_kb is None or balance_kb is None:
            return None
        total_kb = used_kb + balance_kb
    elif "超出" in left_title and "/" in right_title_end:
        over_kb = parse_size_to_kb(item.get("leftTitleHh"))
        parts = right_title_end.split("/")
        total_part = parts[1] if len(parts) > 1 else ""
        parsed_total = parse_size_to_kb(total_part)
        if over_kb is None or parsed_total is None:
            return None
        balance_kb = -over_kb
        total_kb = parsed_total
        used_kb = total_kb - balance_kb
    elif "已用" in left_title and "降速" in right_title:
        size_match = re.search(r"(\d+(?:\.\d+)?\s*[KMGT]?B)", right_title, re.IGNORECASE)
        if not size_match:
            return None
        total_kb = parse_size_to_kb(size_match.group(1))
        used_kb = parse_size_to_kb(item.get("leftTitleHh"))
        if total_kb is None or used_kb is None:
            return None
        balance_kb = total_kb - used_kb
    else:
        # Conservative fallback for compatible response variants.
        used_kb = parse_size_to_kb(item.get("leftTitleHh"))
        balance_kb = parse_size_to_kb(item.get("rightTitleHh"))
        if used_kb is not None and balance_kb is not None:
            total_kb = used_kb + balance_kb
        elif "/" in right_title_end:
            parts = right_title_end.split("/")
            used_kb = parse_size_to_kb(parts[0])
            total_kb = parse_size_to_kb(parts[1]) if len(parts) > 1 else None
            if used_kb is None or total_kb is None:
                return None
            balance_kb = total_kb - used_kb
        else:
            return None

    return {
        "name": title,
        "used_kb": used_kb,
        "balance_kb": balance_kb,
        "total_kb": total_kb,
    }


def normalize_important_data(data: dict, *, captured_at: str | None = None) -> dict:
    if not isinstance(data, dict):
        raise ParseError("PARSE_ERROR", "重要数据不是有效对象")
    balance_info = data.get("balanceInfo")
    flow_info = data.get("flowInfo")
    if not isinstance(balance_info, dict):
        raise ParseError("PARSE_ERROR", "返回数据缺少 balanceInfo")
    if not isinstance(flow_info, dict):
        raise ParseError("PARSE_ERROR", "返回数据缺少 flowInfo")
    balance_data = balance_info.get("indexBalanceDataInfo")
    if not isinstance(balance_data, dict):
        raise ParseError("PARSE_ERROR", "返回数据缺少余额明细")
    balance_yuan_decimal = _decimal(balance_data.get("balance"), "余额")
    balance_cents = int((balance_yuan_decimal * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    balance_yuan = round(balance_cents / 100, 2)

    total_amount = flow_info.get("totalAmount")
    if not isinstance(total_amount, dict):
        raise ParseError("PARSE_ERROR", "返回数据缺少总流量")
    flow_used_kb = _integer(total_amount.get("used"), "已用流量")
    flow_remaining_kb = _integer(total_amount.get("balance"), "剩余流量")
    flow_over_kb = _integer(total_amount.get("over"), "超量流量", default=0)
    assert flow_used_kb is not None and flow_remaining_kb is not None
    flow_total_kb = flow_used_kb + flow_remaining_kb

    common_flow = flow_info.get("commonFlow")
    if not isinstance(common_flow, dict):
        raise ParseError("PARSE_ERROR", "返回数据缺少通用流量")
    common_used_kb = _integer(common_flow.get("used"), "通用已用流量")
    common_balance_kb = _integer(common_flow.get("balance"), "通用剩余流量")
    common_over_kb = _integer(common_flow.get("over"), "通用超量流量", default=0)
    assert common_used_kb is not None and common_balance_kb is not None
    common_total_kb = common_used_kb + common_balance_kb

    warnings: list[str] = []
    special_amount = flow_info.get("specialAmount")
    special_provided = isinstance(special_amount, dict)
    if special_provided:
        special_used_kb = _integer(special_amount.get("used"), "专用已用流量", default=0)
        special_balance_kb = _integer(special_amount.get("balance"), "专用剩余流量", default=0)
        special_over_kb = _integer(special_amount.get("over"), "专用超量流量", default=0)
        assert special_used_kb is not None and special_balance_kb is not None
        assert special_over_kb is not None
        special_total_kb = special_used_kb + special_balance_kb
    else:
        special_used_kb = 0
        special_total_kb = 0
        special_balance_kb = 0
        special_over_kb = 0
        warnings.append("接口未提供专用流量明细")

    voice_used = voice_balance = voice_total = None
    voice_info = data.get("voiceInfo")
    if isinstance(voice_info, dict) and isinstance(voice_info.get("voiceDataInfo"), dict):
        voice_data = voice_info["voiceDataInfo"]
        try:
            voice_used = _integer(voice_data.get("used"), "通话已用时长", default=0)
            voice_balance = _integer(voice_data.get("balance"), "通话剩余时长", default=0)
            voice_total = _integer(voice_data.get("total"), "通话总时长", default=0)
        except ParseError:
            warnings.append("通话用量数据结构异常")
            voice_used = voice_balance = voice_total = None
    else:
        warnings.append("接口未提供通话用量")

    flow_items: list[dict] = []
    raw_flow_list = flow_info.get("flowList")
    if isinstance(raw_flow_list, list):
        for item in raw_flow_list:
            parsed = _parse_flow_item(item)
            if parsed is not None:
                flow_items.append(parsed)
        if raw_flow_list and not flow_items:
            warnings.append("部分流量明细格式未能识别")
    else:
        warnings.append("接口未提供流量明细列表")

    return {
        "balance_cents": balance_cents,
        "balance_yuan": balance_yuan,
        "flow_used_kb": flow_used_kb,
        "flow_total_kb": flow_total_kb,
        "flow_remaining_kb": flow_remaining_kb,
        "flow_over_kb": flow_over_kb,
        "common_used_kb": common_used_kb,
        "common_balance_kb": common_balance_kb,
        "common_total_kb": common_total_kb,
        "common_over_kb": common_over_kb,
        "special_used_kb": special_used_kb,
        "special_total_kb": special_total_kb,
        "special_balance_kb": special_balance_kb,
        "special_over_kb": special_over_kb,
        "special_provided": special_provided,
        "voice_used_minutes": voice_used,
        "voice_balance_minutes": voice_balance,
        "voice_total_minutes": voice_total,
        "flow_items": flow_items,
        "warnings": warnings,
        "captured_at": captured_at,
    }


def _normalize_product(product: dict) -> dict:
    normalized: dict = {}
    for key in _SAFE_PRODUCT_KEYS:
        if key in product and product[key] is not None:
            value = product[key]
            if isinstance(value, (str, int, float, bool)):
                normalized[key] = value
    normalized.setdefault("title", "")
    return normalized


def normalize_flux_packages(data: dict) -> list[dict]:
    if not isinstance(data, dict):
        raise ParseError("PACKAGE_STRUCTURE_INVALID", "流量包接口返回结构异常")
    product_ratable = data.get("productOFFRatable")
    if not isinstance(product_ratable, dict):
        raise ParseError("PACKAGE_STRUCTURE_INVALID", "流量包返回缺少 productOFFRatable")
    packages = product_ratable.get("ratableResourcePackages")
    if not isinstance(packages, list):
        raise ParseError("PACKAGE_STRUCTURE_INVALID", "流量包返回缺少 ratableResourcePackages")
    normalized_packages: list[dict] = []
    for package in packages:
        if not isinstance(package, dict):
            continue
        products = package.get("productInfos")
        product_list = [
            _normalize_product(product) for product in products if isinstance(product, dict)
        ] if isinstance(products, list) else []
        normalized_packages.append(
            {
                "title": str(package.get("title") or "未命名流量包"),
                "product_count": len(product_list),
                "products": product_list,
            }
        )
    return normalized_packages
