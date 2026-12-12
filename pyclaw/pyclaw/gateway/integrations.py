"""原生渠道账号目录与个人模式的 Telegram 私聊运行时。"""

from __future__ import annotations

import re
import threading

from ..channels.telegram import MAX_MESSAGE_CHARS, TelegramChannel
from ..runtime import Runtime
from .channel_accounts import ChannelAccounts
from .channel_catalog import channel_catalog
from .channel_providers import PROVIDERS
from .channel_readers import READ_CHANNELS


BOT_TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]{10,}$")
PEER_ID = re.compile(r"^[1-9][0-9]{0,19}$")


class Integrations:
    # 保存可信配置和个人模式下可用的 Telegram 连接。
    def __init__(self, runtime: Runtime):
        self.runtime = runtime
        self.managed = bool(runtime.config.get("gateway.managed_access"))
        self._lock = threading.Lock()
        self.loaded_telegram: TelegramChannel | None = None
        self.telegram: TelegramChannel | None = None
        self.bot_name = ""
        self.accounts = ChannelAccounts(runtime.config.home)

    # 构造渠道目录，账号与操作只向拥有管理权限的用户展示。
    def catalog(self, *, can_manage: bool, owner: str = "local") -> dict:
        with self._lock:
            connected = self.telegram is not None or self.loaded_telegram is not None
            bot_name = self.bot_name
        return {
            "can_manage": can_manage,
            "native_telegram": not self.managed and can_manage,
            "telegram_connected": connected,
            "telegram_can_send": bool(bot_name) and not self.managed and can_manage,
            "telegram_name": bot_name,
            "native_platforms": {
                key: {"fields": [{"id": identifier, "label": label, "secret": secret}
                                 for identifier, label, secret in provider.fields],
                      "can_send": can_manage and bool(provider.action),
                      "can_bind": can_manage or key in READ_CHANNELS}
                for key, provider in PROVIDERS.items()
            },
            "accounts": self.accounts.list(owner, legacy=can_manage),
            "readable_accounts": [row for row in self.accounts.list(owner) if row["channel"] in READ_CHANNELS],
            "persistent_accounts": self.accounts.persistent,
            "channels": channel_catalog(),
        }

    # 用 Bot Token 验证机器人，并把接收范围限制到选定的私聊账号。
    def connect_telegram(self, token: str, peers: list[str]) -> dict:
        if self.managed:
            raise PermissionError("团队模式请由管理员绑定 Telegram 账号；收信机器人仅个人模式可用")
        if not isinstance(token, str) or len(token) > 128 or not BOT_TOKEN.fullmatch(token):
            raise ValueError("请输入有效的 Telegram Bot Token")
        if not isinstance(peers, list) or not 1 <= len(peers) <= 100 or not all(
            isinstance(peer, str) and PEER_ID.fullmatch(peer) for peer in peers
        ):
            raise ValueError("请至少提供一个有权使用机器人的 Telegram 数字用户 ID")
        with self._lock:
            if self.loaded_telegram is not None:
                raise ValueError("已有网关配置启动的 Telegram 连接，请在该网关配置中管理")
            channel = TelegramChannel(token, allow_from=peers, agent_id=self.runtime.config.agent_id,
                                      private_only=True)
            identity = channel.identity()
            if self.telegram:
                self.telegram.stop()
            channel.start(self._reply)
            self.telegram = channel
            self.bot_name = str(identity.get("username") or identity.get("first_name") or "Telegram")
            return {"name": self.bot_name}

    # 将已授权的 Telegram 私聊交给个人模式的对话运行时。
    def _reply(self, text: str, key: str, metadata: dict) -> str:
        result = self.runtime.chat(text, session_key=key, channel="telegram", stream=False)
        return result.error or result.reply

    # 向当前连接允许的私聊收件人发送用户手动确认的文本。
    def send_telegram(self, peer: str, text: str) -> None:
        if self.managed:
            raise PermissionError("团队模式没有原生 Telegram 发送权限")
        if not isinstance(peer, str) or not isinstance(text, str) or not 1 <= len(text) <= MAX_MESSAGE_CHARS:
            raise ValueError(f"请输入收件人和 1 到 {MAX_MESSAGE_CHARS} 字符的消息")
        with self._lock:
            if not self.telegram:
                raise ValueError("请先连接 Telegram 机器人")
            if peer not in self.telegram.allow_from:
                raise PermissionError("该收件人不在允许名单中")
            self.telegram.send_message(peer, text)

    # 关闭从桌面启动的 Telegram 连接，并删除内存凭据的引用。
    def close(self) -> None:
        with self._lock:
            if self.telegram:
                self.telegram.stop()
                self.telegram = None
            self.bot_name = ""
