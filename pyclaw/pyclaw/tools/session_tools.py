"""会话工具：让 agent 能「回看」自己的历史和其它会话。

为什么 agent 需要这个？
    用户问「我们上周讨论的部署方案是什么」时，当前会话里未必有答案。
    让模型自己调用 session_search 去查，比把全部历史塞进上下文更省 token，
    也更接近人类「翻聊天记录」的行为。

安全注意：
    这里只允许读，不允许写别的会话（避免一个会话篡改另一个会话的记录）。
"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult


class SessionsListTool(Tool):
    name = "sessions_list"
    description = "列出最近的会话（key、渠道、标题、消息数、最后活跃时间）。用于了解都有哪些对话。"
    parameters = {
        "limit": {"type": "integer", "description": "条数，默认 10"},
    }
    required = []
    read_only = True
    category = "session"

    # 列出可访问的会话。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = ctx.service("sessions")
        sessions = store.list_sessions(limit=max(1, min(50, int(args.get("limit") or 10))))
        if not sessions:
            return self.ok("还没有任何会话。", count=0)
        lines = []
        for s in sessions:
            mark = "← 当前" if s["key"] == ctx.session_key else ""
            lines.append(
                f"- {s['key']} [{s['channel']}] {s.get('title') or '(无标题)'} "
                f"· {s['message_count']} 条 · {s['updated_at']} {mark}"
            )
        return self.ok("\n".join(lines), count=len(sessions))


class SessionSearchTool(Tool):
    name = "session_search"
    description = (
        "在所有会话的历史消息里做关键词搜索，返回片段。"
        "用于回答「之前聊过什么」这类问题。"
    )
    parameters = {
        "query": {"type": "string", "description": "关键词"},
        "limit": {"type": "integer", "description": "条数，默认 10"},
    }
    required = ["query"]
    read_only = True
    category = "session"

    # 在已保存的会话消息中搜索。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = ctx.service("sessions")
        hits = store.search(str(args["query"]), limit=max(1, min(50, int(args.get("limit") or 10))))
        if not hits:
            return self.ok("没有搜到相关历史消息。", count=0)
        lines = []
        for hit in hits:
            snippet = hit["snippet"].replace("\n", " ")
            lines.append(
                f"- {hit['session']} #{hit['seq']} [{hit['role']}] {hit['created_at'][:10]}\n  {snippet}"
            )
        return self.ok("\n".join(lines), count=len(hits))


class SessionHistoryTool(Tool):
    name = "session_history"
    description = (
        "读取指定会话的最近若干条消息。不传 session 则读当前会话。"
        "用于「把某个话题的上下文捞回来」。"
    )
    parameters = {
        "session": {"type": "string", "description": "会话 key，例如 agent:main:main；留空表示当前会话"},
        "limit": {"type": "integer", "description": "最近多少条，默认 20"},
    }
    required = []
    read_only = True
    category = "session"

    # 读取指定会话的历史消息。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = ctx.service("sessions")
        key = str(args.get("session") or ctx.session_key)
        messages = store.load_messages(key, limit=max(1, min(100, int(args.get("limit") or 20))))
        if not messages:
            return self.ok(f"会话 {key} 没有消息。", count=0)
        lines = []
        for msg in messages:
            preview = msg.content.replace("\n", " ")[:200]
            tools = f" [tools: {', '.join(c.name for c in msg.tool_calls)}]" if msg.tool_calls else ""
            lines.append(f"[{msg.role}]{tools} {preview}")
        return self.ok(f"# {key} 最近 {len(messages)} 条\n" + "\n".join(lines), count=len(messages))
