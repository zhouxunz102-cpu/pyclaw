"""向单次模型请求开放一个已选择的外部账号的只读工具。"""

from __future__ import annotations

import json

from ..tools.base import Tool, ToolContext, ToolResult
from .channel_accounts import ChannelAccounts
from .channel_providers import ChannelError
from .channel_readers import READ_CHANNELS


class ChannelSearchTool(Tool):
    name = "channel_search"
    read_only = True
    category = "external"
    parameters = {
        "query": {"type": "string", "description": "搜索词或频道标识。不需要查询词时留空。"},
        "limit": {"type": "integer", "description": "本次结果数，最多 6。"},
    }

    # 将工具绑定到本次请求已验证的账号。
    def __init__(self, store: ChannelAccounts, owner: str, account: dict):
        self.store = store
        self.owner = owner
        self.account = account["id"]
        self.description = "读取当前选中的外部账号。仅当用户要求时执行。" + READ_CHANNELS[account["channel"]]
        self.remaining = 8

    # 查询有限条结果，只将文本传给当前模型请求。
    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        try:
            self._count()
            rows = self.store.search(self.account, self.owner, args.get("query", ""), args.get("limit", 5))
        except (ValueError, LookupError, ChannelError) as exc:
            return self.err(str(exc))
        return self.ok(json.dumps(rows, ensure_ascii=False), transient=True)

    # 限制同一轮问答读取外部资料的次数。
    def _count(self) -> None:
        if not self.remaining:
            raise ValueError("本轮外部资料读取次数已达上限")
        self.remaining -= 1


class GmailReadTool(Tool):
    name = "gmail_read"
    description = "读取已选 Gmail 账号中指定邮件的正文。先用 channel_search 获得邮件 ID。"
    parameters = {"message_id": {"type": "string", "description": "已选 Gmail 账号范围内的邮件 ID"}}
    required = ["message_id"]
    read_only = True
    category = "external"

    # 与同一轮的账号搜索工具共用访问范围和次数预算。
    def __init__(self, search: ChannelSearchTool):
        self.search = search

    # 获取单封邮件正文并避免将原文保存到会话历史中。
    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        bound = self.search
        try:
            bound._count()
            mail = bound.store.read(bound.account, bound.owner, args["message_id"])
        except (ValueError, LookupError, ChannelError) as exc:
            return self.err(str(exc))
        return self.ok(json.dumps(mail, ensure_ascii=False), transient=True)


# 只装配当前账号的平台能执行的读取工具。
def build_read_tools(store: ChannelAccounts, owner: str, identifier: str) -> list[Tool]:
    account = store.get(identifier, owner)
    if account["channel"] not in READ_CHANNELS:
        raise ValueError("该渠道尚未支持模型读取")
    search = ChannelSearchTool(store, owner, account)
    return [search, GmailReadTool(search)] if account["channel"] == "gmail" else [search]
