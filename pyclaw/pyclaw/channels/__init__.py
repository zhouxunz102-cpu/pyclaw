"""渠道子包：CLI / WebChat / Telegram。

CLI 与 WebChat 不需要单独类：
    - CLI 是 `cli.py` 里的一个 REPL，直接调 runtime.chat()；
    - WebChat 由 Gateway 的 HTTP 接口承载。
真正的「外部平台适配器」只有 Telegram 一个示例。
"""

from .base import Channel, InboundMessage, MessageHandler
from .telegram import TelegramChannel

__all__ = ["Channel", "InboundMessage", "MessageHandler", "TelegramChannel"]
