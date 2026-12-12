"""订单 / 物流演示域工具。"""

from __future__ import annotations

from ..tools.order_tools import GetShipmentStatusTool, LookupOrdersTool, OrderActionTool, SearchMailTool
from . import FeatureModule

MODULE = FeatureModule(
    id="orders",
    register_tools=lambda _policy, _bus, _config: [
        SearchMailTool(),
        LookupOrdersTool(),
        GetShipmentStatusTool(),
        OrderActionTool(),
    ],
)