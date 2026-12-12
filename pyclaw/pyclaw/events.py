"""事件总线：把「发生了什么」广播出去，而不是把日志硬编码进主流程。

为什么 agent 需要事件？
    一次对话里会发生：收到消息、模型开始/结束、工具调用前/后、审批、写记忆、
    出错、结束。UI 需要实时渲染、日志需要结构化记录、插件需要在特定点插入逻辑。
    如果这些都写成 `print`，系统就长不出插件生态。

用法：
    bus.on("tool.before", lambda ev: print(ev.data["tool"]))
    bus.emit(Event("tool.before", {"tool": "exec"}))

对照 OpenClaw：这就是它的 hooks 体系（`tool.before` / `message.out` /
`session.end` 等）的极简版。事件名保持「名词.动词」风格，方便按前缀订阅。
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Callable

from .agent.types import Event

Handler = Callable[[Event], None]
logger = logging.getLogger("pyclaw.events")


class EventBus:
    """线程安全的事件总线（同步派发）。

    同步派发意味着某个 handler 慢会拖住调用方——这是刻意的取舍：
    教学场景下「顺序确定」比「高吞吐」重要。需要异步就丢进队列，
    roadmap 里列为改进项。
    """

    # 初始化订阅者和事件总线状态。
    def __init__(self, history_size: int = 200):
        self._handlers: dict[str, list[Handler]] = {}
        self._lock = threading.RLock()
        self._history: deque[Event] = deque(maxlen=history_size)
        # 记录事件计数，方便 `/api/status` 与测试观察
        self.counts: dict[str, int] = {}

    # 订阅某类事件（`*` 表示全部）。返回取消订阅的函数。
    def on(self, event_type: str, handler: Handler) -> Callable[[], None]:
        """订阅某类事件（`*` 表示全部）。返回取消订阅的函数。"""
        with self._lock:
            self._handlers.setdefault(event_type, []).append(handler)

        # 移除已注册的事件订阅。
        def unsubscribe() -> None:
            with self._lock:
                handlers = self._handlers.get(event_type, [])
                if handler in handlers:
                    handlers.remove(handler)

        return unsubscribe

    # 派发事件。handler 抛异常只记日志，不影响主流程。
    def emit(self, event: Event | str, data: dict | None = None) -> Event:
        """派发事件。handler 抛异常只记日志，不影响主流程。"""
        if isinstance(event, str):
            event = Event(event, data or {})
        with self._lock:
            self._history.append(event)
            self.counts[event.type] = self.counts.get(event.type, 0) + 1
            handlers = list(self._handlers.get(event.type, [])) + list(
                self._handlers.get("*", [])
            )
        for handler in handlers:
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - 插件错误不能拖垮 agent
                logger.exception("事件处理器出错：%s", event.type)
        return event

    # 最近事件（供 /api/events 首次连接时补历史）。
    def history(self, limit: int = 50) -> list[dict]:
        """最近事件（供 /api/events 首次连接时补历史）。"""
        with self._lock:
            items = list(self._history)[-limit:]
        return [e.to_dict() for e in items]

    # 清理事件总线状态。
    def clear(self) -> None:
        with self._lock:
            self._handlers.clear()
            self._history.clear()
            self.counts.clear()
