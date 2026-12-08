"""物流卡片的数据结构：阶段映射与校验。

WebChat 只渲染通过 ``validate_shipment`` 的对象。阶段由商家状态文案映射，
调用方不要自行把「待取件」说成已签收。

映射约定（中文电商文案）：

    交易成功 / 已签收 / 已收货     → delivered
    卖家已发货 / 运输中 / 派送中 /
    待收货 / 待取件               → in_transit
    待发货                        → placed
    交易关闭                      → cancelled
    今日派送，或待取件且就是今天   → arriving_today
    延误 / 滞留 / 物流异常         → delayed
"""

from __future__ import annotations

import re
from typing import Any

STAGES = frozenset(
    {"placed", "in_transit", "arriving_today", "delivered", "delayed", "cancelled"}
)
SOURCES = frozenset({"taobao_orders_page", "email", "mock"})

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: 越靠前越优先。``待收货`` 不能命中 ``已收货``，所以用完整短语而不是单字。
_CANCELLED = ("交易关闭", "已取消", "订单取消", "退款成功")
_DELIVERED = ("交易成功", "已签收", "已收货")
_DELAYED = ("延误", "滞留", "物流异常", "异常件")
_TODAY = ("今日派送", "今天派送", "今日送达", "今天送达")
_IN_TRANSIT = ("卖家已发货", "运输中", "派送中", "待收货", "待取件", "已发货")
_PLACED = ("待发货", "等待发货", "待付款", "已下单", "等待买家付款")


def map_store_status(
    status: str,
    *,
    expected_date: str | None = None,
    today: str | None = None,
    context: str = "",
) -> str | None:
    """把商家/快递文案映射成卡片阶段。认不出就返回 None，调用方不得臆造阶段。"""
    blob = f"{status or ''}\n{context or ''}"
    if not blob.strip():
        return None
    if any(key in blob for key in _CANCELLED):
        return "cancelled"
    if any(key in blob for key in _DELIVERED):
        return "delivered"
    if any(key in blob for key in _DELAYED):
        return "delayed"
    pickup = "待取件" in blob
    mentions_today = "今日" in blob or "今天" in blob
    expected_is_today = bool(expected_date and today and expected_date == today)
    if any(key in blob for key in _TODAY) or (pickup and (mentions_today or expected_is_today)):
        return "arriving_today"
    if any(key in blob for key in _IN_TRANSIT):
        return "in_transit"
    if any(key in blob for key in _PLACED):
        return "placed"
    return None


def clean_http_url(url: Any) -> str | None:
    """只保留 http(s) 链接。空串、``javascript:`` 和猜测出来的地址一律丢掉。"""
    if not isinstance(url, str):
        return None
    text = url.strip()
    if text.startswith("https://") or text.startswith("http://"):
        return text
    return None


def validate_shipment(item: Any) -> list[str]:
    """返回错误列表；空列表表示可以交给前端渲染。"""
    errors: list[str] = []
    if not isinstance(item, dict):
        return ["shipment 必须是对象"]

    merchant = item.get("merchant")
    if not isinstance(merchant, dict) or not str(merchant.get("name") or "").strip():
        errors.append("merchant.name 必填")
    elif merchant.get("url") not in (None, "") and clean_http_url(merchant.get("url")) is None:
        errors.append("merchant.url 必须是 http(s)")

    if not str(item.get("orderNumber") or "").strip():
        errors.append("orderNumber 必填")
    if item.get("stage") not in STAGES:
        errors.append("stage 不在允许集合内")
    if not str(item.get("status") or "").strip():
        errors.append("status 必填")

    expected = item.get("expectedDeliveryDate", None)
    if expected is not None and (not isinstance(expected, str) or _DATE.match(expected) is None):
        errors.append("expectedDeliveryDate 必须是 YYYY-MM-DD 或 null")

    items = item.get("items")
    if not isinstance(items, list) or not items:
        errors.append("items 至少一条")
    else:
        for index, entry in enumerate(items):
            if not isinstance(entry, dict) or not str(entry.get("title") or "").strip():
                errors.append(f"items[{index}].title 必填")
                continue
            qty = entry.get("quantity", 1)
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                errors.append(f"items[{index}].quantity 必须是正整数")

    tracking = item.get("tracking", {})
    if tracking is None:
        tracking = {}
    if not isinstance(tracking, dict):
        errors.append("tracking 必须是对象")
    else:
        if tracking.get("url") not in (None, "") and clean_http_url(tracking.get("url")) is None:
            errors.append("tracking.url 必须是真实的 http(s) 链接")
        number = tracking.get("number", None)
        if number is not None and not str(number).strip():
            errors.append("tracking.number 为空时应省略，不能放空字符串")

    if item.get("source") not in SOURCES:
        errors.append("source 必须是 taobao_orders_page、email 或 mock")
    return errors


def normalize_shipment(raw: dict[str, Any], *, today: str) -> dict[str, Any] | None:
    """整理成卡片对象。状态对不上、或校验失败时返回 None（不补造运单号）。"""
    if not isinstance(raw, dict):
        return None
    status = str(raw.get("status") or "").strip()
    context = str(raw.get("context") or "")
    expected = raw.get("expectedDeliveryDate", None)
    if expected == "":
        expected = None
    if expected is not None:
        expected = str(expected)
    stage = map_store_status(status, expected_date=expected, today=today, context=context)
    if stage is None and raw.get("stage") in STAGES:
        stage = raw["stage"]
    if stage is None or not status:
        return None

    merchant_in = raw.get("merchant") if isinstance(raw.get("merchant"), dict) else {}
    name = str(merchant_in.get("name") or "").strip()
    if not name:
        return None
    merchant: dict[str, Any] = {"name": name}
    merchant_url = clean_http_url(merchant_in.get("url"))
    if merchant_url:
        merchant["url"] = merchant_url

    order_number = str(raw.get("orderNumber") or "").strip()
    if not order_number:
        return None

    items: list[dict[str, Any]] = []
    for entry in raw.get("items") or []:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        if not title:
            continue
        try:
            quantity = int(entry.get("quantity") or 1)
        except (TypeError, ValueError):
            quantity = 1
        if quantity < 1:
            quantity = 1
        item: dict[str, Any] = {"title": title, "quantity": quantity}
        image = entry.get("imageUrl")
        if isinstance(image, str) and (
            image.startswith("https://") or image.startswith("http://") or image.startswith("data:image/")
        ):
            item["imageUrl"] = image
        items.append(item)
    if not items:
        return None

    tracking_in = raw.get("tracking") if isinstance(raw.get("tracking"), dict) else {}
    tracking: dict[str, Any] = {}
    carrier = str(tracking_in.get("carrier") or "").strip()
    if carrier:
        tracking["carrier"] = carrier
    number = str(tracking_in.get("number") or "").strip()
    if number:
        tracking["number"] = number
    track_url = clean_http_url(tracking_in.get("url"))
    if track_url:
        tracking["url"] = track_url

    source = raw.get("source")
    if source not in SOURCES:
        return None

    shipment: dict[str, Any] = {
        "merchant": merchant,
        "orderNumber": order_number,
        "stage": stage,
        "status": status,
        "expectedDeliveryDate": expected,
        "items": items,
        "tracking": tracking,
        "source": source,
    }
    scan = raw.get("lastScan")
    if isinstance(scan, dict):
        cleaned = {
            key: str(scan.get(key) or "").strip()
            for key in ("place", "time", "summary")
            if str(scan.get(key) or "").strip()
        }
        if cleaned:
            shipment["lastScan"] = cleaned
    hint = str(raw.get("pickupHint") or "").strip()
    if hint:
        shipment["pickupHint"] = hint

    if validate_shipment(shipment):
        return None
    return shipment
