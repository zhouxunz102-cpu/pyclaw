"""Channel 抽象：agent 的「耳朵和嘴」。

一句话：**Agent 只认文本，Channel 负责把各种平台的消息翻译成文本，再把回复发回去。**

OpenClaw 支持 WhatsApp/Telegram/Discord/Slack/iMessage/Matrix… 十几个渠道。
它们的共同点正是这个接口：

    start(handler)   开始监听；收到消息就调用 handler(text, session_key, meta)
    stop()           停止监听
    send(peer, text) 主动发消息（cron 通知、子代理公告用）

有了这层抽象，加一个新平台不需要碰 agent 一行代码。
本项目的 Telegram 实现是完整可用的示例；WebChat 则直接走 Gateway 的 HTTP 接口。
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class InboundMessage:
    """一条进来的消息。"""

    channel: str
    text: str
    peer: str  # 平台侧的用户/群标识
    session_key: str
    sender: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


#: handler(text, session_key, meta) -> reply；返回空串表示不回复
MessageHandler = Callable[[str, str, dict[str, Any]], str]


class Channel(abc.ABC):
    """渠道基类。"""

    name: str = "base"

    # 开始监听（阻塞或起后台线程，由实现决定）。
    @abc.abstractmethod
    def start(self, handler: MessageHandler) -> None:
        """开始监听（阻塞或起后台线程，由实现决定）。"""

    # 停止监听。
    @abc.abstractmethod
    def stop(self) -> None:
        """停止监听。"""

    # 向指定会话发送文本。
    def send(self, peer: str, text: str) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError(f"{self.name} 不支持主动发送")
