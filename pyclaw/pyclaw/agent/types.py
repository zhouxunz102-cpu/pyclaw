"""对话里流动的核心数据结构：消息、工具调用、模型响应、运行结果、事件。

把它们单独放一个文件，是因为「数据形状」是整个 agent 的契约：
    - Provider 产出 `LLMResponse`（可能带 tool_calls）
    - Agent Loop 把 tool_calls 交给 Tool Registry，拿回 `ToolResult`
    - 两者都被写成 `Message`，存进 Session Store，再拼回上下文

对照 OpenClaw：
    OpenClaw 用 TypeScript 的类型系统描述同样几件事（`AgentMessage`、
    `ToolCallContent`、`AgentEvent`）。Python 这里用 dataclass + 显式序列化，
    避免把「数据库里的 JSON」和「API 里的 JSON」混为一谈。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from ..util import json_dumps, now_iso

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCall:
    """模型请求的一次工具调用。

    `arguments` 已经解析成 dict；`raw_arguments` 保留原始字符串，
    出问题时能原样打印给用户看（模型偶尔会输出不合法的 JSON）。
    """

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw_arguments: str = ""

    # 转成 OpenAI `tools` 协议要求的 assistant.tool_calls 元素。
    def to_api(self) -> dict[str, Any]:
        """转成 OpenAI `tools` 协议要求的 assistant.tool_calls 元素。"""
        return {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": self.raw_arguments or json_dumps(self.arguments),
            },
        }

    # 将当前对象转换为字典。
    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "arguments": self.arguments,
            "raw_arguments": self.raw_arguments,
        }

    # 从模型接口返回的数据构建工具调用。
    @classmethod
    def from_api(cls, obj: dict[str, Any]) -> "ToolCall":
        fn = obj.get("function") or {}
        raw = fn.get("arguments") or "{}"
        args: dict[str, Any]
        if isinstance(raw, dict):  # 少数兼容实现直接返回对象
            args, raw = raw, json_dumps(raw)
        else:
            try:
                parsed = json.loads(raw) if raw else {}
                args = parsed if isinstance(parsed, dict) else {"value": parsed}
            except json.JSONDecodeError:
                args = {}
        return cls(
            id=str(obj.get("id") or ""),
            name=str(fn.get("name") or obj.get("name") or ""),
            arguments=args,
            raw_arguments=raw if isinstance(raw, str) else json_dumps(raw),
        )

    # 从持久化字典恢复对象。
    @classmethod
    def from_dict(cls, obj: dict[str, Any]) -> "ToolCall":
        return cls(
            id=str(obj.get("id") or ""),
            name=str(obj.get("name") or ""),
            arguments=dict(obj.get("arguments") or {}),
            raw_arguments=str(obj.get("raw_arguments") or ""),
        )


@dataclass
class Message:
    """一条对话消息。role=tool 时 content 就是工具结果文本。"""

    role: Role
    content: str = ""
    # 仅 assistant 消息可能带：模型决定调用哪些工具
    tool_calls: list[ToolCall] = field(default_factory=list)
    # 仅 tool 消息带：对应哪个 tool_call
    tool_call_id: str = ""
    name: str = ""  # tool 名，便于调试
    ts: str = field(default_factory=now_iso)
    # 元数据：例如 {"channel": "cli", "tokens": 123, "hidden": true}
    meta: dict[str, Any] = field(default_factory=dict)

    # -- 序列化 -------------------------------------------------------------

    # 用于 SQLite 持久化的「本项目自有格式」（不是 OpenAI 格式）。
    def to_dict(self) -> dict[str, Any]:
        """用于 SQLite 持久化的「本项目自有格式」（不是 OpenAI 格式）。"""
        data: dict[str, Any] = {"role": self.role, "content": self.content, "ts": self.ts}
        if self.tool_calls:
            data["tool_calls"] = [c.to_dict() for c in self.tool_calls]
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        if self.name:
            data["name"] = self.name
        if self.meta:
            data["meta"] = self.meta
        return data

    # 从持久化字典恢复对象。
    @classmethod
    def from_dict(cls, obj: dict[str, Any]) -> "Message":
        return cls(
            role=obj.get("role", "user"),
            content=str(obj.get("content") or ""),
            tool_calls=[ToolCall.from_dict(c) for c in obj.get("tool_calls") or []],
            tool_call_id=str(obj.get("tool_call_id") or ""),
            name=str(obj.get("name") or ""),
            ts=str(obj.get("ts") or now_iso()),
            meta=dict(obj.get("meta") or {}),
        )

    # 转成 OpenAI chat/completions 的 message 结构。
    def to_api(self) -> dict[str, Any]:
        """转成 OpenAI chat/completions 的 message 结构。

        注意两个容易踩的坑：
            1. assistant 带 tool_calls 时，content 可以为 null 但字段要在；
            2. tool 消息必须带 tool_call_id，否则服务端会 400。
        """
        if self.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": self.content or None}
            if self.tool_calls:
                msg["tool_calls"] = [c.to_api() for c in self.tool_calls]
            return msg
        if self.role == "tool":
            return {"role": "tool", "tool_call_id": self.tool_call_id, "content": self.content}
        if self.role == "user":
            images = self.meta.get("images") if isinstance(self.meta.get("images"), list) else []
            urls = [str(u) for u in images if isinstance(u, str) and u.startswith("data:image/")]
            if urls:
                parts: list[dict[str, Any]] = []
                if (self.content or "").strip():
                    parts.append({"type": "text", "text": self.content})
                else:
                    parts.append({"type": "text", "text": "请结合图片回答。"})
                for url in urls:
                    parts.append({
                        "type": "image_url",
                        "image_url": {"url": url, "detail": "low"},
                    })
                return {"role": "user", "content": parts}
        return {"role": self.role, "content": self.content}

    # -- 构造快捷方法 -------------------------------------------------------

    # 创建系统消息。
    @classmethod
    def system(cls, text: str) -> "Message":
        return cls(role="system", content=text)

    # 创建用户消息。
    @classmethod
    def user(cls, text: str, **meta: Any) -> "Message":
        return cls(role="user", content=text, meta=meta)

    # 创建助手消息并附带工具调用。
    @classmethod
    def assistant(cls, text: str = "", tool_calls: list[ToolCall] | None = None) -> "Message":
        return cls(role="assistant", content=text, tool_calls=tool_calls or [])

    # 创建与指定调用关联的工具结果消息。
    @classmethod
    def tool_result(cls, call: ToolCall, content: str) -> "Message":
        return cls(role="tool", content=content, tool_call_id=call.id, name=call.name)

    # 单行预览，日志/列表用。
    def preview(self, limit: int = 80) -> str:
        """单行预览，日志/列表用。"""
        text = (self.content or "").replace("\n", " ⏎ ")
        return text if len(text) <= limit else text[:limit] + "…"


@dataclass
class LLMResponse:
    """一次模型调用的结果。"""

    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    # 判断模型回复是否包含工具调用。
    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)

    # 将模型回复转换成助手消息。
    def as_message(self) -> Message:
        return Message.assistant(self.content, self.tool_calls)


@dataclass
class ToolResult:
    """工具执行结果。

    `ok=False` 不会中断循环——错误信息同样要回灌给模型，让它自己修正
    （这是 agent 自愈能力的关键，也是 OpenClaw 的默认行为）。
    """

    ok: bool = True
    content: str = ""
    # 结构化元数据：耗时、退出码、是否被截断等，会进事件流而不是模型上下文。
    meta: dict[str, Any] = field(default_factory=dict)
    # 给 UI 的展示类型：text / diff / json / error
    display: str = "text"

    # 构建表示失败的工具结果。
    @classmethod
    def error(cls, message: str, **meta: Any) -> "ToolResult":
        return cls(ok=False, content=f"错误：{message}", meta=dict(meta), display="error")


@dataclass
class RunResult:
    """一轮 `Agent.run()` 的整体结果，用于 CLI / HTTP 返回与测试断言。"""

    session_key: str
    reply: str = ""
    steps: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    duration_sec: float = 0.0
    error: str = ""
    aborted: bool = False
    model_calls: int = 0
    estimated_model_calls: int = 0


@dataclass
class Event:
    """事件总线里流动的事件。

    对齐 OpenClaw 的 hooks：`session.start` / `tool.before` / `tool.after` /
    `message.out` / `run.end`……插件与日志都挂在事件上，而不是硬编码进主流程。
    """

    type: str
    data: dict[str, Any] = field(default_factory=dict)

    # 将当前对象转换为字典。
    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "data": self.data}

    # SSE 帧：`event: xxx\ndata: {...}\n\n`。
    def to_sse(self) -> str:
        """SSE 帧：`event: xxx\\ndata: {...}\\n\\n`。"""
        return f"event: {self.type}\ndata: {json_dumps(self.data)}\n\n"
