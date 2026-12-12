"""订单与物流：意图路由、状态映射、演示数据。

这里不连接淘宝私有接口，也不读取浏览器 Cookie。
真实页面需要登录时，工具返回结构化的 ``needs_sign_in``，由 WebChat 画成闸门卡片。
"""

from .router import RouteDecision, classify_message, route_hint_for
from .schema import STAGES, map_store_status, validate_shipment

__all__ = [
    "RouteDecision",
    "STAGES",
    "classify_message",
    "map_store_status",
    "route_hint_for",
    "validate_shipment",
]
