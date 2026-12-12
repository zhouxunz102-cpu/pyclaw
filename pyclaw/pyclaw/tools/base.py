"""工具系统的基础设施：Tool 基类、上下文、注册表、执行管线。

一次工具调用的完整生命周期（也是本项目最值得读的一段代码）：

    Agent Loop 拿到模型返回的 tool_call
        │
        ▼
    ToolRegistry.execute()
        │ 1. 找工具（未知工具 → 返回错误文本，让模型自己改）
        │ 2. 参数修复（模型偶尔给坏 JSON）
        │ 3. 策略检查（readonly / workspace / full，路径是否越界）
        │ 4. 审批（exec 等危险动作；无人值守默认拒绝）
        │ 5. emit tool.before
        │ 6. 执行 + 计时 + 异常兜底
        │ 7. 截断超长输出
        │ 8. emit tool.after
        ▼
    ToolResult → 变成 role=tool 的消息回灌给模型

关键设计：**工具永远不抛异常给主循环**。失败也要变成一段结构化文本，
因为模型读到「PermissionError: 路径越界」后能自己换路径，而崩溃只会让用户看到 Traceback。
"""

from __future__ import annotations

import abc
import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..agent.types import Event, ToolCall, ToolResult
from ..config import Config
from ..events import EventBus
from ..security import ApprovalManager, Decision, Policy, PolicyViolation
from ..util import truncate

# ---------------------------------------------------------------------------
# 工具上下文
# ---------------------------------------------------------------------------


@dataclass
class ToolContext:
    """一次工具调用能看到的全部「环境」。

    注意这里没有全局单例：所有依赖显式传入，测试时可以整体替换
    （比如把 workspace 指向 tmp 目录、把 approvals 换成自动批准）。
    """

    config: Config
    policy: Policy
    approvals: ApprovalManager
    bus: EventBus
    workspace: Path
    session_key: str = ""
    # 反向引用 Agent，供 subagent 这类「需要再跑一个 agent」的工具使用
    agent: Any = None
    # 服务注册表：{"memory": MemoryStore, "sessions": SessionStore, "cron": CronScheduler, ...}
    services: dict[str, Any] = field(default_factory=dict)
    # 用户中断信号（HTTP 断开 / Ctrl-C）
    abort: threading.Event = field(default_factory=threading.Event)
    # 是否无人值守（Gateway / Telegram）：影响审批行为
    unattended: bool = True
    # 实时事件回调（Gateway SSE / CLI 渲染）；不设则只进事件总线
    on_event: Any = None

    # 从当前工具上下文读取指定服务。
    def service(self, name: str) -> Any:
        if name not in self.services:
            raise KeyError(f"服务未注册：{name}")
        return self.services[name]

    # 同时发往事件总线和调用方回调。
    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        """同时发往事件总线和调用方回调。

        工具不能直接依赖 Gateway/CLI，所以由上下文把「往哪发」注入进来。
        """
        event = Event(event_type, data)
        self.bus.emit(event)
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception:  # noqa: BLE001 - UI 断开不影响工具执行
                pass


# ---------------------------------------------------------------------------
# Tool 基类
# ---------------------------------------------------------------------------


class Tool(abc.ABC):
    """所有工具的父类。

    子类只需声明元数据 + 实现 `run()`。JSON Schema 由 `parameters` 自动生成，
    这样「给模型看的工具描述」和「代码里的实现」不会漂移。
    """

    name: str = ""
    description: str = ""
    #: JSON Schema 的 properties 部分，例如 {"path": {"type": "string", ...}}
    parameters: dict[str, dict[str, Any]] = {}
    #: 必填参数名
    required: list[str] = []
    #: 只读工具：readonly 模式仍可使用
    read_only: bool = False
    #: 会修改文件系统/外部状态：readonly 模式禁用
    writes: bool = False
    #: 是否总是需要人工审批（exec 等）
    requires_approval: bool = False
    #: 分类，仅用于文档与 UI 分组
    category: str = "general"

    # 转成 OpenAI tools 协议里的一个元素。
    def schema(self) -> dict[str, Any]:
        """转成 OpenAI tools 协议里的一个元素。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": list(self.required),
                    "additionalProperties": False,
                },
            },
        }

    # 工具自定义的预检（例如 exec 要按命令内容判断是否审批）。
    def precheck(self, args: dict[str, Any], ctx: ToolContext) -> Decision | None:
        """工具自定义的预检（例如 exec 要按命令内容判断是否审批）。

        默认返回 None，表示沿用 `policy.check_tool()` 的通用判定。
        返回 Decision 时，注册表会把它的 `allowed` / `requires_approval` 合并进来。
        """
        return None

    # 最小参数校验：必填项是否存在、类型是否对得上。
    def validate(self, args: dict[str, Any]) -> str | None:
        """最小参数校验：必填项是否存在、类型是否对得上。

        返回错误字符串或 None。注意不要做过度校验——模型比死板 schema 更会
        自我修正，给出可读错误比拒绝调用更有用。
        """
        for key in self.required:
            if key not in args or args[key] in (None, ""):
                return f"缺少必填参数 `{key}`。期望参数：{', '.join(self.required)}"
        for key, spec in self.parameters.items():
            if key not in args:
                continue
            expected = spec.get("type")
            value = args[key]
            if expected == "string" and not isinstance(value, str):
                args[key] = str(value)
            elif expected == "integer" and not isinstance(value, int):
                try:
                    args[key] = int(value)
                except (TypeError, ValueError):
                    return f"参数 `{key}` 应为整数，收到 {value!r}"
            elif expected == "boolean" and not isinstance(value, bool):
                if isinstance(value, str):
                    args[key] = value.lower() in ("true", "1", "yes")
        return None

    # 执行工具。实现里可以抛 PolicyViolation / ValueError，。
    @abc.abstractmethod
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        """执行工具。实现里可以抛 PolicyViolation / ValueError，
        注册表会统一转成 ToolResult.error()。"""
        raise NotImplementedError

    # -- 便捷返回 -----------------------------------------------------------

    # 构建成功的工具结果。
    @staticmethod
    def ok(content: str, **meta: Any) -> ToolResult:
        return ToolResult(ok=True, content=content, meta=meta)

    # 构建失败的工具结果。
    @staticmethod
    def err(message: str, **meta: Any) -> ToolResult:
        return ToolResult(ok=False, content=f"错误：{message}", meta=meta, display="error")


# ---------------------------------------------------------------------------
# 参数修复
# ---------------------------------------------------------------------------


# 尽力修复模型给的不合法 JSON 参数。
def repair_json(raw: str) -> dict[str, Any] | None:
    """尽力修复模型给的不合法 JSON 参数。

    常见毛病：
        - 被 markdown 代码块包住（```json ... ```）
        - 单引号 / 尾逗号 / 未加引号的键
        - 前面带一句废话（"Sure! {...}"）
    这里只做保守修复，修不好就返回 None（由调用方报错给模型，让它重发）。
    """
    if not raw:
        return None
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    candidate = text[start : end + 1]
    for attempt in (
        candidate,
        re.sub(r",\s*([}\]])", r"\1", candidate),
        re.sub(r"'([^']*)'", r'"\1"', candidate),
    ):
        try:
            data = json.loads(attempt)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            continue
    return None


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------


class ToolRegistry:
    """工具注册表 + 执行管线。"""

    # 初始化工具映射并保存策略和事件总线。
    def __init__(self, policy: Policy, bus: EventBus | None = None):
        self.policy = policy
        self.bus = bus or EventBus()
        self._tools: dict[str, Tool] = {}

    # -- 注册 ---------------------------------------------------------------

    # 将一个工具加入注册表。
    def register(self, tool: Tool) -> None:
        if not tool.name:
            raise ValueError("工具必须有 name")
        if tool.name in self._tools:
            raise ValueError(f"工具重名：{tool.name}")
        self._tools[tool.name] = tool

    # 将多个工具加入注册表。
    def register_all(self, tools: list[Tool]) -> None:
        for tool in tools:
            self.register(tool)

    # 按标识查询条目。
    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    # 列出已注册的工具名称。
    def names(self) -> list[str]:
        return sorted(self._tools)

    # 返回所有已注册的工具对象。
    def all(self) -> list[Tool]:
        return [self._tools[n] for n in sorted(self._tools)]

    # 复制一份注册表，去掉指定工具。
    def clone_without(self, names: set[str]) -> "ToolRegistry":
        """复制一份注册表，去掉指定工具。

        用途：子代理不能再拿 `subagent` 工具，否则会无限递归；
        以后做「只读模式给模型更少的工具」也用它。
        """
        clone = ToolRegistry(policy=self.policy, bus=self.bus)
        for name, tool in self._tools.items():
            if name not in names:
                clone._tools[name] = tool
        return clone

    # 给模型的工具清单（按名字排序，保证 prompt 稳定、可缓存）。
    def specs(self) -> list[dict[str, Any]]:
        """给模型的工具清单（按名字排序，保证 prompt 稳定、可缓存）。"""
        return [t.schema() for t in self.all()]

    # 给人类看的工具清单。
    def describe(self) -> list[dict[str, Any]]:
        """给人类看的工具清单。"""
        return [
            {
                "name": t.name,
                "category": t.category,
                "description": t.description.split("\n")[0],
                "read_only": t.read_only,
                "writes": t.writes,
                "needs_approval": t.requires_approval,
            }
            for t in self.all()
        ]

    # -- 执行 ---------------------------------------------------------------

    # 检查参数与权限、按需审批并运行工具。
    def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult.error(
                f"未知工具 `{call.name}`。可用工具：{', '.join(self.names())}",
                tool=call.name,
            )

        # 参数修复：流式拼接或模型手抖都可能产生坏 JSON
        args = dict(call.arguments or {})
        if not args and call.raw_arguments:
            repaired = repair_json(call.raw_arguments)
            if repaired:
                args = repaired

        # 策略检查
        decision = self.policy.check_tool(call.name, read_only=tool.read_only, writes=tool.writes)
        if not decision.allowed:
            ctx.emit(
                "policy.denied",
                {"tool": call.name, "reason": decision.reason, "session": ctx.session_key},
            )
            return ToolResult.error(f"策略拒绝：{decision.reason}", tool=call.name, denied=True)

        validation_error = tool.validate(args)
        if validation_error:
            return ToolResult.error(f"{validation_error}", tool=call.name, invalid_args=True)

        # 工具自定义预检（exec 的命令级判定走这里）
        specific = tool.precheck(args, ctx)
        if specific is not None:
            if not specific.allowed:
                return ToolResult.error(f"策略拒绝：{specific.reason}", tool=call.name, denied=True)
            decision = Decision(
                allowed=True,
                requires_approval=decision.requires_approval or specific.requires_approval,
                reason=specific.reason or decision.reason,
            )

        # 审批
        needs_approval = tool.requires_approval or decision.requires_approval
        if needs_approval:
            detail = args.get("command") or json.dumps(args, ensure_ascii=False)[:400]
            approved, why = ctx.approvals.request(
                tool=call.name,
                action=decision.reason or "tool requires approval",
                detail=str(detail),
                session_key=ctx.session_key,
            )
            if not approved:
                return ToolResult.error(f"操作未被批准：{why}", tool=call.name, denied=True)

        # 执行
        ctx.emit(
            "tool.before", {"tool": call.name, "args": _clip_args(args), "session": ctx.session_key}
        )
        started = time.perf_counter()
        try:
            result = tool.run(args, ctx)
        except PolicyViolation as exc:
            result = ToolResult.error(f"策略拒绝：{exc}", tool=call.name, denied=True)
        except (KeyError, ValueError) as exc:
            result = ToolResult.error(f"参数或环境错误：{exc}", tool=call.name)
        except TimeoutError as exc:
            result = ToolResult.error(f"执行超时：{exc}", tool=call.name)
        except Exception as exc:  # noqa: BLE001 - 工具错误不能让 agent 崩溃
            result = ToolResult.error(f"{type(exc).__name__}: {exc}", tool=call.name, traceback=True)
        duration = time.perf_counter() - started

        # 截断：上下文是稀缺资源
        limit = int(ctx.config.get("agent.tool_output_limit", 12000))
        result.content = truncate(result.content, limit)
        result.meta.setdefault("tool", call.name)
        result.meta["duration_ms"] = round(duration * 1000, 1)

        event_data: dict[str, Any] = {
            "tool": call.name,
            "ok": result.ok,
            "duration_ms": result.meta["duration_ms"],
            "session": ctx.session_key,
            "preview": "（外部资料仅用于当次对话）" if result.meta.get("transient") else result.content[:200],
            "display": result.display,
        }
        if result.display == "shipments" and result.meta.get("cards"):
            event_data["cards"] = result.meta["cards"]
        if result.display == "publish_confirm" and result.meta.get("cards"):
            event_data["cards"] = result.meta["cards"]
        if result.display == "publish_heat" and result.meta.get("analysis"):
            event_data["analysis"] = result.meta["analysis"]
        if result.display == "publish_compare" and result.meta.get("comparison"):
            event_data["comparison"] = result.meta["comparison"]
        if result.display == "gate" and result.meta.get("gate"):
            event_data["gate"] = result.meta["gate"]
        ctx.emit("tool.after", event_data)
        return result


# 事件里只放参数摘要，避免把整篇文件内容写进日志。
def _clip_args(args: dict[str, Any], limit: int = 300) -> dict[str, Any]:
    """事件里只放参数摘要，避免把整篇文件内容写进日志。"""
    out: dict[str, Any] = {}
    for key, value in args.items():
        if isinstance(value, str) and len(value) > limit:
            out[key] = value[:limit] + f"…({len(value)} chars)"
        else:
            out[key] = value
    return out


__all__ = [
    "Decision",
    "Tool",
    "ToolContext",
    "ToolRegistry",
    "repair_json",
    "ToolResult",
]
