"""订单与物流工具。

四个工具都是只读的：查邮件、查订单、查一条运单、以及「动作闸门」。
确认收货、取消、付款不会真的发出去——``order_action`` 只返回结构化拒绝，
让 WebChat 画成需要本人确认的卡片。登录同理，走 ``needs_sign_in``，
不把账号密码收进对话。
"""

from __future__ import annotations

from typing import Any

from ..orders.providers import (
    _ACTION_LABEL,
    approval_gate,
    get_shipment,
    lookup,
    render_model_text,
    search_mailbox,
)
from ..orders.schema import validate_shipment
from .base import Tool, ToolContext, ToolResult


def _cards_result(payload: dict[str, Any]) -> ToolResult:
    text = render_model_text(payload)
    kind = payload.get("kind")
    if kind == "shipments":
        cards = [item for item in payload.get("shipments") or [] if not validate_shipment(item)]
        return ToolResult(
            ok=True,
            content=text,
            display="shipments",
            meta={"cards": cards, "kind": "shipments", "count": len(cards)},
        )
    if kind in ("needs_sign_in", "needs_approval"):
        return ToolResult(ok=True, content=text, display="gate", meta={"gate": payload, "kind": kind})
    return ToolResult(ok=True, content=text, display="text", meta={"kind": kind or "text"})


class SearchMailTool(Tool):
    name = "search_mail"
    description = (
        "在已连接的邮箱里搜索发货/物流通知。用户说「快递邮件」「发货通知」时使用。"
        "未连接邮箱时返回空结果，不要根据空结果编造邮件内容。"
    )
    parameters = {
        "query": {"type": "string", "description": "搜索词，如订单号、快递、店铺名。可空，表示最近的发货通知"},
        "limit": {"type": "integer", "description": "最多返回多少封，默认 5"},
    }
    required: list[str] = []
    read_only = True
    category = "orders"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        connected = bool(ctx.config.get("orders.email_connected", False))
        payload = search_mailbox(str(args.get("query") or ""), connected=connected)
        limit = args.get("limit") or 5
        try:
            limit = max(1, int(limit))
        except (TypeError, ValueError):
            limit = 5
        if payload.get("notices"):
            payload = dict(payload)
            payload["notices"] = list(payload["notices"])[:limit]
        return ToolResult(
            ok=True,
            content=render_model_text(payload),
            display="text",
            meta={"kind": "mailbox", "connected": connected, "count": len(payload.get("notices") or [])},
        )


class LookupOrdersTool(Tool):
    name = "lookup_orders"
    description = (
        "查询近期订单物流，供聊天界面渲染物流卡片。用户问「快递到了吗」「订单物流」"
        "「最近买的东西到哪了」时调用。默认使用演示数据（source=mock）。"
        "source=browser 表示打开店铺订单页：未登录时返回 needs_sign_in，不要假装已登录。"
        "source=email 只看已连接邮箱。不要编造工具没有返回的运单号。"
    )
    parameters = {
        "query": {
            "type": "string",
            "description": "用户的原话或关键词，如「最近快递」「耳机」。空则返回近期包裹",
        },
        "source": {
            "type": "string",
            "description": "auto（默认，邮箱→店铺→演示数据）| mock | email | browser",
        },
    }
    required: list[str] = []
    read_only = True
    category = "orders"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        source = str(args.get("source") or ctx.config.get("orders.default_source", "auto") or "auto")
        payload = lookup(
            str(args.get("query") or ""),
            source=source,
            email_connected=bool(ctx.config.get("orders.email_connected", False)),
        )
        return _cards_result(payload)


class GetShipmentStatusTool(Tool):
    name = "get_shipment_status"
    description = (
        "按订单号或运单号查询一条物流。两个参数至少给一个，且必须是用户或上游工具"
        "已经提供的号码。查不到就说明没有记录，禁止编造运单号、轨迹或签收状态。"
    )
    parameters = {
        "order_number": {"type": "string", "description": "订单号，例如 DEMO-TB-20261208-158。未知就不要填"},
        "tracking_number": {"type": "string", "description": "运单号。未知就不要填，不要发明一个"},
    }
    required: list[str] = []
    read_only = True
    category = "orders"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        payload = get_shipment(
            order_number=str(args.get("order_number") or ""),
            tracking_number=str(args.get("tracking_number") or ""),
            email_connected=bool(ctx.config.get("orders.email_connected", False)),
        )
        return _cards_result(payload)


class OrderActionTool(Tool):
    name = "order_action"
    description = (
        "用户要求确认收货、取消订单或付款时调用。这个工具不会执行这些操作，"
        "只会返回 needs_approval，提醒用户本人到商家页面处理。"
        "action 取值：confirm_receipt | cancel | pay。"
    )
    parameters = {
        "action": {
            "type": "string",
            "description": "confirm_receipt（确认收货）| cancel（取消订单）| pay（付款）",
        },
        "order_number": {"type": "string", "description": "可选。没有真实订单号就留空，不要编造"},
    }
    required = ["action"]
    read_only = True
    category = "orders"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = str(args.get("action") or "").strip()
        if action not in _ACTION_LABEL:
            return self.err("action 只能是 confirm_receipt、cancel 或 pay，且助手不会代为执行")
        payload = approval_gate(action, str(args.get("order_number") or ""))
        return _cards_result(payload)
