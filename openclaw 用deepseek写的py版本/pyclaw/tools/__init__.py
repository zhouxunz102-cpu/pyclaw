"""工具集合的组装入口。

加一个新工具只需要两步：
    1. 在本目录写一个 `Tool` 子类；
    2. 在 `build_registry()` 里 `registry.register(...)`（或用 `register_all`）。

工具的顺序不影响模型行为（specs() 会按名字排序），但会影响文档生成顺序。
"""

from __future__ import annotations

from ..config import Config
from ..events import EventBus
from ..security import Policy
from .base import Tool, ToolContext, ToolRegistry, ToolResult, repair_json
from .cron_tools import CronAddTool, CronListTool, CronRemoveTool
from .exec_tool import ExecTool
from .fs_tools import (
    EditFileTool,
    GlobTool,
    GrepTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
)
from .memory_tools import MemorySearchTool, MemoryWriteTool
from .order_tools import GetShipmentStatusTool, LookupOrdersTool, OrderActionTool, SearchMailTool
from .session_tools import SessionHistoryTool, SessionSearchTool, SessionsListTool
from .skill_tools import SkillListTool, SkillReadTool
from .subagent_tool import SubagentTool
from .web_tools import WebFetchTool, WebSearchTool

__all__ = ["Tool", "ToolContext", "ToolRegistry", "ToolResult", "repair_json", "build_registry"]


def build_registry(config: Config, policy: Policy, bus: EventBus | None = None) -> ToolRegistry:
    """构造带全部内置工具的注册表。"""
    registry = ToolRegistry(policy=policy, bus=bus)
    registry.register_all(
        [
            # 文件
            ReadFileTool(),
            WriteFileTool(),
            EditFileTool(),
            ListDirTool(),
            GlobTool(),
            GrepTool(),
            # 系统
            ExecTool(),
            # 网络
            WebFetchTool(),
            WebSearchTool(),
            # 订单 / 物流（演示数据 + 登录闸门，不抓取淘宝私有接口）
            SearchMailTool(),
            LookupOrdersTool(),
            GetShipmentStatusTool(),
            OrderActionTool(),
            # 记忆
            MemoryWriteTool(),
            MemorySearchTool(),
            # 会话
            SessionsListTool(),
            SessionSearchTool(),
            SessionHistoryTool(),
            # 自动化
            CronAddTool(),
            CronListTool(),
            CronRemoveTool(),
            # 技能
            SkillListTool(),
            SkillReadTool(),
            # 多代理
            SubagentTool(),
        ]
    )
    return registry
