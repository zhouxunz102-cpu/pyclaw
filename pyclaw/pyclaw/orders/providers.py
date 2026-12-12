"""物流数据源：邮箱通知 → 店铺连接器 → 浏览器闸门 → 演示数据。

默认没有真实邮箱、也没有店铺 API。``lookup`` 的 ``source=auto`` 会落到内置
演示单，让 WebChat 能画出卡片。演示单上的单号是固定样例（``DEMO-`` 前缀），
查询一个不存在的单号时返回空列表，而不是现场编一个。

浏览器只定义接口。当前实现 ``StubOrderBrowser`` 一律返回 ``needs_sign_in``，
因为仓库里没有 Playwright，也不会去逆向淘宝或保存 Cookie。
"""

from __future__ import annotations

import abc
import json
import re
import urllib.parse
from datetime import date, timedelta
from typing import Any

from .router import classify_message
from .schema import normalize_shipment

_GENERIC = (
    "快递",
    "物流",
    "包裹",
    "订单",
    "最近",
    "到了吗",
    "到哪",
    "到哪儿",
    "查询",
    "查一下",
    "我的",
    "东西",
    "买的",
    "淘宝",
    "京东",
    "拼多多",
    "发货",
    "通知",
    "邮件",
    "邮箱",
)

_ACTION_LABEL = {
    "confirm_receipt": "确认收货",
    "cancel": "取消订单",
    "pay": "付款",
}


def _thumb(char: str, bg: str, fg: str) -> str:
    """内嵌 SVG，演示卡片不依赖外网图片。"""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="88" height="88">'
        f'<rect width="88" height="88" rx="16" fill="{bg}"/>'
        f'<text x="44" y="58" text-anchor="middle" font-size="36" '
        f'font-family="sans-serif" fill="{fg}">{char}</text></svg>'
    )
    return "data:image/svg+xml," + urllib.parse.quote(svg)


def _is_generic_query(query: str) -> bool:
    """「查一下最近快递」这种句子没有商品关键词，应返回全部近期包裹。"""
    cleaned = query or ""
    for word in sorted(_GENERIC, key=len, reverse=True):
        cleaned = cleaned.replace(word, "")
    cleaned = re.sub(r"[\s，。！？、的了吗呢啊吧呀到哪最近查一下]+", "", cleaned)
    return cleaned == ""


def _matches(shipment: dict[str, Any], query: str) -> bool:
    text = (query or "").strip()
    if _is_generic_query(text):
        return True
    blob = json.dumps(shipment, ensure_ascii=False).lower()
    return text.lower() in blob


def mock_shipments(today: date | None = None) -> list[dict[str, Any]]:
    """1–2 条演示物流。其中一条是代收点待取件。"""
    day = today or date.today()
    yesterday = day - timedelta(days=1)
    later = day + timedelta(days=2)
    raw = [
        {
            "merchant": {"name": "淘宝", "url": "https://www.taobao.com"},
            "orderNumber": "DEMO-TB-20261208-158",
            "status": "待取件（中通快递）",
            # 预计日就是今天，阶段应为 arriving_today；不填运单号，避免假装有真实单号。
            "expectedDeliveryDate": day.isoformat(),
            "items": [
                {
                    "title": "无线降噪耳机 黑色",
                    "quantity": 1,
                    "imageUrl": _thumb("耳", "#16302a", "#6ee7b7"),
                }
            ],
            # 非法链接必须被丢掉，卡片里不能出现 tracking.url。
            "tracking": {"carrier": "中通快递", "url": "javascript:alert(1)"},
            "lastScan": {
                "place": "杭州市西湖区文三路菜鸟驿站（代收点）",
                "time": f"{day.isoformat()} 09:18",
                "summary": "已放入代收点，请凭取件码取件",
            },
            "pickupHint": "取件后五位 57962",
            "source": "mock",
        },
        {
            "merchant": {"name": "淘宝", "url": "https://www.taobao.com"},
            "orderNumber": "DEMO-TB-20261203-881",
            "status": "运输中",
            "expectedDeliveryDate": later.isoformat(),
            "items": [
                {
                    "title": "机械键盘 87 键 青轴",
                    "quantity": 1,
                    "imageUrl": _thumb("键", "#1e293b", "#93c5fd"),
                }
            ],
            "tracking": {"carrier": "圆通速递", "number": "DEMO-YT-3129084412"},
            "lastScan": {
                "place": "上海转运中心",
                "time": f"{yesterday.isoformat()} 21:06",
                "summary": "已发出，下一站杭州",
            },
            "source": "mock",
        },
    ]
    shipments: list[dict[str, Any]] = []
    for item in raw:
        normalized = normalize_shipment(item, today=day.isoformat())
        if normalized is not None:
            shipments.append(normalized)
    return shipments


def demo_email_notices(today: date | None = None) -> list[dict[str, Any]]:
    """连接邮箱之后才能看到的样例通知。字段都来自「邮件正文」，不从别的源补单号。"""
    day = today or date.today()
    raw = [
        {
            "merchant": {"name": "淘宝", "url": "https://www.taobao.com"},
            "orderNumber": "DEMO-TB-20261208-158",
            "status": "待取件（中通快递）",
            "context": "您的包裹今日已到达代收点",
            "expectedDeliveryDate": day.isoformat(),
            "items": [{"title": "无线降噪耳机 黑色", "quantity": 1}],
            "tracking": {"carrier": "中通快递"},
            "lastScan": {
                "place": "杭州市西湖区文三路菜鸟驿站（代收点）",
                "time": f"{day.isoformat()} 09:18",
                "summary": "已放入代收点，请凭取件码取件",
            },
            "pickupHint": "取件后五位 57962",
            "source": "email",
        }
    ]
    notices: list[dict[str, Any]] = []
    for item in raw:
        normalized = normalize_shipment(item, today=day.isoformat())
        if normalized is not None:
            notices.append(normalized)
    return notices


def search_mailbox(query: str, *, connected: bool, today: date | None = None) -> dict[str, Any]:
    """邮箱搜索。未连接时返回空列表，不猜测收件箱里有什么。"""
    if not connected:
        return {
            "kind": "mailbox",
            "connected": False,
            "notices": [],
            "note": "尚未连接邮箱。不会猜测发货邮件。可先用 lookup_orders 查看演示物流。",
        }
    notices = [item for item in demo_email_notices(today) if _matches(item, query)]
    return {
        "kind": "mailbox",
        "connected": True,
        "notices": notices,
        "note": f"演示邮箱中有 {len(notices)} 封匹配的发货通知。" if notices else "邮箱里没有匹配的发货通知。",
    }


def sign_in_gate(query: str = "") -> dict[str, Any]:
    """登录 / 扫码 / 验证码：结构化闸门，不收集账号。"""
    if re.search(r"验证码|captcha", query or "", re.IGNORECASE):
        method = "captcha"
    elif "密码" in (query or ""):
        method = "password"
    else:
        method = "qr"
    return {
        "kind": "needs_sign_in",
        "needs_sign_in": True,
        "provider": "taobao",
        "method": method,
        "reason": "查看淘宝订单页需要你本人登录。助手不会保存 Cookie，也不会代你过验证码。",
        "approval": "sign_in",
        "performed": False,
    }


def approval_gate(action: str, order_number: str = "") -> dict[str, Any]:
    """确认收货 / 取消 / 付款一律不执行。"""
    label = _ACTION_LABEL.get(action, action)
    return {
        "kind": "needs_approval",
        "needs_approval": True,
        "action": action if action in _ACTION_LABEL else "unknown",
        "orderNumber": order_number or None,
        "performed": False,
        "approval": "human",
        "reason": f"{label}只能由你本人在商家页面完成，助手不会代为执行。",
    }


def not_found(note: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": "not_found",
        "shipments": [],
        "note": note,
    }
    payload.update(extra)
    return payload


class OrderConnector(abc.ABC):
    """店铺开放接口的扩展点。默认不注册任何连接器。"""

    name: str = "store"

    @abc.abstractmethod
    def search(self, query: str) -> list[dict[str, Any]]:
        """返回尚未 normalize 的物流字典，或已经 normalize 的卡片。"""


class ConnectorHub:
    def __init__(self) -> None:
        self._connectors: list[OrderConnector] = []

    def register(self, connector: OrderConnector) -> None:
        self._connectors.append(connector)

    def search(self, query: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for connector in self._connectors:
            found.extend(connector.search(query))
        return found

    def __len__(self) -> int:
        return len(self._connectors)


#: 进程内注册表。测试请传入自己的 hub，避免互相污染。
connectors = ConnectorHub()


class OrderBrowser(abc.ABC):
    """最后手段：用户自己登录后的订单页。

    实现者遇到登录、二维码或验证码时必须返回 ``sign_in_gate``，
    不能把 Cookie 写进仓库或配置。
    """

    @abc.abstractmethod
    def fetch(self, query: str) -> dict[str, Any]:
        """返回 ``kind=shipments`` 或 ``kind=needs_sign_in``。"""


class StubOrderBrowser(OrderBrowser):
    """没有浏览器自动化时的占位。任何抓取都停在登录闸门。"""

    def fetch(self, query: str) -> dict[str, Any]:
        return sign_in_gate(query)


default_browser: OrderBrowser = StubOrderBrowser()


def _dedupe(shipments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in shipments:
        key = str(item.get("orderNumber") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def lookup(
    query: str = "",
    *,
    source: str = "auto",
    email_connected: bool = False,
    today: date | None = None,
    hub: ConnectorHub | None = None,
    browser: OrderBrowser | None = None,
) -> dict[str, Any]:
    """按邮箱 → 店铺连接器 → 浏览器 → 演示数据的顺序查物流。"""
    day = today or date.today()
    source = (source or "auto").strip().lower()
    decision = classify_message(query)

    if decision.action in _ACTION_LABEL:
        return approval_gate(decision.action, decision.order_number)
    if source == "browser" or decision.action == "sign_in":
        return (browser or default_browser).fetch(query)

    if source in ("auto", "email") and (email_connected or source == "email"):
        mailbox = search_mailbox(query, connected=email_connected, today=day)
        if not mailbox["connected"]:
            if source == "email":
                return {
                    "kind": "mailbox",
                    "connected": False,
                    "shipments": [],
                    "note": mailbox["note"],
                }
        elif mailbox["notices"]:
            return {
                "kind": "shipments",
                "shipments": mailbox["notices"],
                "source": "email",
            }
        elif source == "email":
            return not_found("邮箱里没有匹配的发货通知，没有编造运单。")

    store = hub if hub is not None else connectors
    if source in ("auto", "store") and len(store):
        normalized: list[dict[str, Any]] = []
        for raw in store.search(query):
            if not isinstance(raw, dict):
                continue
            if "stage" in raw and "merchant" in raw and "source" in raw:
                item = raw if not validate_quietly(raw) else normalize_shipment(raw, today=day.isoformat())
            else:
                item = normalize_shipment(raw, today=day.isoformat())
            if item is not None and _matches(item, query):
                normalized.append(item)
        normalized = _dedupe(normalized)
        if normalized:
            return {"kind": "shipments", "shipments": normalized, "source": normalized[0]["source"]}

    if source in ("auto", "mock"):
        found = [item for item in mock_shipments(day) if _matches(item, query)]
        if not found:
            return not_found("没有匹配的演示物流。未知单号不会被编造成新的运单。")
        return {"kind": "shipments", "shipments": found, "source": "mock"}

    return not_found("没有可用的物流来源。")


def validate_quietly(item: dict[str, Any]) -> list[str]:
    from .schema import validate_shipment

    return validate_shipment(item)


def get_shipment(
    *,
    order_number: str = "",
    tracking_number: str = "",
    email_connected: bool = False,
    today: date | None = None,
    hub: ConnectorHub | None = None,
) -> dict[str, Any]:
    """按订单号或运单号精确查找。对不上就空，绝不按用户给的号码现编一条状态。"""
    order_number = (order_number or "").strip()
    tracking_number = (tracking_number or "").strip()
    if not order_number and not tracking_number:
        return not_found("需要订单号或运单号。没有单号就不要猜。")

    day = today or date.today()
    pool: list[dict[str, Any]] = []
    if email_connected:
        pool.extend(demo_email_notices(day))
    store = hub if hub is not None else connectors
    for raw in store.search(""):
        item = raw if isinstance(raw, dict) and not validate_quietly(raw) else normalize_shipment(raw, today=day.isoformat())
        if item is not None:
            pool.append(item)
    pool.extend(mock_shipments(day))

    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in pool:
        number = str((item.get("tracking") or {}).get("number") or "")
        matched = (order_number and item.get("orderNumber") == order_number) or (
            tracking_number and number == tracking_number
        )
        if not matched:
            continue
        key = str(item.get("orderNumber") or number)
        if key in seen:
            continue
        seen.add(key)
        found.append(item)
    if not found:
        return not_found(
            "没有这条记录，不会编造运单号或物流状态。",
            orderNumber=order_number or None,
            trackingNumber=tracking_number or None,
        )
    return {"kind": "shipments", "shipments": found[:1], "source": found[0]["source"]}


def render_model_text(payload: dict[str, Any]) -> str:
    """给模型看的文本：先是人话摘要，末尾附完整 JSON，方便会话回放时还原卡片。"""
    kind = payload.get("kind")
    lines: list[str] = []
    if kind == "shipments":
        shipments = payload.get("shipments") or []
        lines.append(
            f"找到 {len(shipments)} 条物流。每条的 source 标明来源；"
            "演示数据不是实时淘宝抓取，未知运单不会被补造。"
        )
        for item in shipments:
            merchant = (item.get("merchant") or {}).get("name") or "商家"
            extra = f"｜{item['pickupHint']}" if item.get("pickupHint") else ""
            lines.append(
                f"- {merchant} {item.get('orderNumber')}｜{item.get('status')}｜阶段 {item.get('stage')}{extra}"
            )
    elif kind == "needs_sign_in":
        lines.append(str(payload.get("reason") or "需要登录"))
        lines.append("performed: false")
    elif kind == "needs_approval":
        lines.append(str(payload.get("reason") or "需要你本人确认"))
        lines.append("performed: false")
    elif kind == "mailbox":
        lines.append(str(payload.get("note") or ""))
        for item in payload.get("notices") or []:
            lines.append(f"- {item.get('orderNumber')}｜{item.get('status')}")
    else:
        lines.append(str(payload.get("note") or "没有匹配的物流。"))
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)


def parse_model_payload(content: str) -> dict[str, Any]:
    """从工具文本里取出 JSON 块。"""
    marker = "```json"
    start = content.find(marker)
    if start < 0:
        raise ValueError("工具结果里没有 JSON")
    start = content.find("\n", start)
    end = content.find("```", start + 1)
    if start < 0 or end < 0:
        raise ValueError("JSON 代码块不完整")
    data = json.loads(content[start:end])
    if not isinstance(data, dict):
        raise ValueError("JSON 不是对象")
    return data


def demo_shipments_json(today: date | None = None) -> str:
    """注入 WebChat 的演示数据（``?demo=orders``）。"""
    return json.dumps(mock_shipments(today), ensure_ascii=False)
