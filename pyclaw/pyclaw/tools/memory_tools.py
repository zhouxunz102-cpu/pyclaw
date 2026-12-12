"""记忆工具：让 agent 自己决定「什么值得长期记住」。

两个工具的分工：
    memory_write  写入一条事实（用户偏好、项目决定、踩过的坑）
    memory_search 检索（回答「上次我们说的部署端口是多少」这类问题）

写好记忆的关键是「写事实，不写寒暄」：
    好：`用户偏好 PowerShell 而不是 bash，Windows 11`
    坏：`用户问了一个关于 PowerShell 的问题，我回答了`
"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult

MEMORY_KINDS = ("user", "project", "decision", "fact", "preference", "note")


class MemoryWriteTool(Tool):
    name = "memory_write"
    description = (
        "写入一条长期记忆（跨会话保留）。只记稳定、可复用的事实，例如用户偏好、"
        "项目约定、重要决定。不要记闲聊或临时信息。一条记忆只表达一件事。"
    )
    parameters = {
        "text": {"type": "string", "description": "记忆内容，一句话，尽量包含主语"},
        "kind": {
            "type": "string",
            "description": f"类型，可选：{'/'.join(MEMORY_KINDS)}",
        },
        "tags": {"type": "string", "description": "逗号分隔的标签，便于检索，可空"},
    }
    required = ["text"]
    writes = True
    category = "memory"

    # 将指定事实保存到长期记忆。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = ctx.service("memory")
        text = str(args["text"]).strip()
        if len(text) < 2:
            return self.err("记忆内容太短，请写一句完整的事实")
        if len(text) > 500:
            return self.err("记忆内容过长（>500 字符），请拆成多条更聚焦的记忆")
        kind = str(args.get("kind") or "note").strip()
        if kind not in MEMORY_KINDS:
            kind = "note"
        mem_id = store.add(text, kind=kind, tags=str(args.get("tags") or ""), session_key=ctx.session_key)
        ctx.bus.emit("memory.write", {"id": mem_id, "kind": kind, "text": text})
        return self.ok(f"已记住（#{mem_id}, {kind}）：{text}", id=mem_id, kind=kind)


class MemorySearchTool(Tool):
    name = "memory_search"
    description = "检索长期记忆，返回与查询最相关的若干条。回答历史/偏好类问题前先查一下。"
    parameters = {
        "query": {"type": "string", "description": "检索关键词，可用空格分隔多个词"},
        "k": {"type": "integer", "description": "返回条数，默认 5"},
    }
    required = ["query"]
    read_only = True
    category = "memory"

    # 检索匹配关键词的长期记忆。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = ctx.service("memory")
        results = store.search(str(args["query"]), k=max(1, int(args.get("k") or 5)))
        if not results:
            return self.ok("没有找到相关记忆。（也可能确实没记过；不要编造。）", count=0)
        lines = []
        for item in results:
            created = str(item.get("created_at", ""))[:10]
            lines.append(f"#{item['id']} [{item['kind']}] {item['text']}（{created}）")
        return self.ok("\n".join(lines), count=len(results))
