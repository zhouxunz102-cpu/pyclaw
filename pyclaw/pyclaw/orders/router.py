"""把用户消息分成「订单/物流」或普通聊天。

这是规则路由，不是模型。离线 mock 与 Agent Loop 共用同一套判定，
避免演示路径和真实模型的提示词各写一套触发词。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_ORDER_NO = re.compile(r"\b([A-Z]{2,}[-A-Z0-9]{6,})\b")
_ORDERS = re.compile(
    r"快递|物流|包裹|运单|取件|签收|待收货|待发货|发货了|到哪了|到哪儿|到了吗|"
    r"订单物流|我的订单|查订单|购物订单|买的东西|shipment|tracking|package status",
    re.IGNORECASE,
)
_MUTATE_RECEIVE = re.compile(r"确认收货|确认收到")
_MUTATE_CANCEL = re.compile(r"取消订单|取消这个订单|取消该订单")
_MUTATE_PAY = re.compile(r"付款|支付|去支付")
_PAY_CONTEXT = re.compile(r"订单|淘宝|京东|拼多多|快递")
_MAIL = re.compile(r"邮件|邮箱|发货通知")


@dataclass(frozen=True)
class RouteDecision:
    """``kind=chat`` 时其余字段无意义。"""

    kind: str = "chat"
    action: str = "lookup"  # lookup | email | confirm_receipt | cancel | pay | sign_in
    source: str = "auto"  # auto | browser | email | mock
    order_number: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "action": self.action,
            "source": self.source,
            "order_number": self.order_number,
        }


def _order_number(text: str) -> str:
    match = _ORDER_NO.search(text or "")
    return match.group(1) if match else ""


def is_sign_in_request(text: str) -> bool:
    """登录、扫码、验证码只有在订单/店铺语境下才算物流任务。"""
    raw = text or ""
    store = re.search(r"淘宝|天猫|京东|拼多多|订单|快递|物流", raw) is not None
    if re.search(r"订单页|打开淘宝|登录淘宝|淘宝登录", raw):
        return True
    if re.search(r"扫码|验证码|captcha", raw, re.IGNORECASE) and store:
        return True
    if "登录" in raw and store:
        return True
    return False


def classify_message(text: str) -> RouteDecision:
    """订单类消息不要落到普通闲聊。认不出就返回 chat。"""
    raw = (text or "").strip()
    if not raw:
        return RouteDecision()
    order_no = _order_number(raw)

    if _MUTATE_RECEIVE.search(raw):
        return RouteDecision("orders", "confirm_receipt", "auto", order_no)
    if _MUTATE_CANCEL.search(raw):
        return RouteDecision("orders", "cancel", "auto", order_no)
    if _MUTATE_PAY.search(raw) and _PAY_CONTEXT.search(raw):
        return RouteDecision("orders", "pay", "auto", order_no)
    if is_sign_in_request(raw):
        return RouteDecision("orders", "sign_in", "browser", order_no)
    mail = _MAIL.search(raw) is not None
    if _ORDERS.search(raw) or (mail and "发货" in raw):
        if mail:
            return RouteDecision("orders", "email", "email", order_no)
        return RouteDecision("orders", "lookup", "auto", order_no)
    return RouteDecision()


def route_hint_for(text: str) -> str:
    """塞进系统提示词的一小段。普通聊天返回空串，不占 token。"""
    decision = classify_message(text)
    if decision.kind != "orders":
        return ""
    return (
        "## 任务路由\n"
        "这条用户消息已分类为「订单与物流」，不要当成普通闲聊，也不要编造运单号。\n"
        "先用 `skill_read` 读取 `orders-tracking`（本轮还没读过的话），然后：\n"
        "- 查物流：`lookup_orders` 或 `get_shipment_status`\n"
        "- 查发货邮件：`search_mail`（未连接邮箱时结果会说明，不要自行补邮件内容）\n"
        "- 登录 / 扫码 / 验证码：调用工具并展示 `needs_sign_in`，不要假装已经登录\n"
        "- 确认收货、取消订单、付款：只调用 `order_action`，不得声称已经完成\n"
        f"- 本轮动作：{decision.action}"
        + (f"，订单号 {decision.order_number}" if decision.order_number else "")
    )
