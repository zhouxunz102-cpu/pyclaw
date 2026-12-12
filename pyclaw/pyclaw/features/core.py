"""核心能力：文件、网络、记忆、会话、子代理。"""

from __future__ import annotations

from ..tools.cron_tools import CronAddTool, CronListTool, CronRemoveTool
from ..tools.exec_tool import ExecTool
from ..tools.fs_tools import EditFileTool, GlobTool, GrepTool, ListDirTool, ReadFileTool, WriteFileTool
from ..tools.memory_tools import MemorySearchTool, MemoryWriteTool
from ..tools.session_tools import SessionHistoryTool, SessionSearchTool, SessionsListTool
from ..tools.subagent_tool import SubagentTool
from ..llm.llm_search import use_local_web_search
from ..tools.web_tools import WebFetchTool, WebSearchTool
from . import FeatureModule


def _core_tools(_policy, _bus, config):
    tools = [
        ReadFileTool(),
        WriteFileTool(),
        EditFileTool(),
        ListDirTool(),
        GlobTool(),
        GrepTool(),
        ExecTool(),
        WebFetchTool(),
        MemoryWriteTool(),
        MemorySearchTool(),
        SessionsListTool(),
        SessionSearchTool(),
        SessionHistoryTool(),
        SubagentTool(),
    ]
    if use_local_web_search(config):
        tools.insert(7, WebSearchTool())
    return tools


MODULE = FeatureModule(
    id="core",
    register_tools=_core_tools,
)