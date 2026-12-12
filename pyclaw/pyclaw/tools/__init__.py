"""工具集合的组装入口（按 features 模块注册）。"""

from __future__ import annotations

from ..config import Config
from ..events import EventBus
from ..security import Policy
from .base import Tool, ToolContext, ToolRegistry, ToolResult, repair_json

__all__ = ["Tool", "ToolContext", "ToolRegistry", "ToolResult", "repair_json", "build_registry"]


def build_registry(config: Config, policy: Policy, bus: EventBus | None = None) -> ToolRegistry:
    """构造当前配置下已启用功能模块的工具注册表。"""
    from ..features import collect_tools

    registry = ToolRegistry(policy=policy, bus=bus)
    registry.register_all(collect_tools(config, policy, bus))
    return registry