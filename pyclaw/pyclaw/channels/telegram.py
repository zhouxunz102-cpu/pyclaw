"""Telegram 渠道：用 Bot API 的 long polling，不需要公网 IP。

这是「渠道适配器」最典型的形态，读完可以照抄成 Discord/Slack/飞书版本：

    getUpdates(offset, timeout=25)  ← 长轮询，服务端挂住直到有新消息
        │
        ├─ 过滤：allow_from 白名单、忽略自己/机器人、只处理文本
        ├─ 会话：一个 chat 一个 session（`agent:main:tg-<chat_id>`）
        ├─ 处理：交给 handler（内部就是 runtime.chat，阻塞直到回答完）
        └─ sendMessage(chat_id, reply)  ← 长消息按 4000 字符分片

为什么用 long polling 而不是 webhook？
    webhook 需要公网 HTTPS 与证书；long polling 只要出网就能跑，
    是个人助手最实用的选择（OpenClaw 同样默认推荐 polling）。

已知局限（roadmap 里有）：
    - 串行处理：一条消息处理完才继续轮询，慢任务会顶住后面的消息；
    - offset 只在内存里，重启后可能重复处理最近一条；
    - 只处理文本，语音/图片需要额外接入。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from .base import Channel, MessageHandler

logger = logging.getLogger("pyclaw.telegram")

API_BASE = "https://api.telegram.org/bot"
MAX_MESSAGE_CHARS = 4000


class TelegramError(RuntimeError):
    pass


class TelegramChannel(Channel):
    name = "telegram"

    # 保存 Telegram 渠道配置并初始化轮询状态。
    def __init__(
        self,
        token: str,
        handler: MessageHandler | None = None,
        *,
        allow_from: list[str] | None = None,
        agent_id: str = "main",
        poll_timeout: int = 25,
        private_only: bool = False,
    ):
        self.token = token
        self.allow_from = {str(x).strip() for x in (allow_from or []) if str(x).strip()}
        self.agent_id = agent_id
        self.poll_timeout = poll_timeout
        self.private_only = private_only
        self._handler = handler
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.offset = 0

    # -- 生命周期 -----------------------------------------------------------

    # 启动当前组件的后台服务。
    def start(self, handler: MessageHandler) -> None:
        self._handler = handler
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pyclaw-telegram", daemon=True)
        self._thread.start()
        logger.info("Telegram 渠道已启动（allow_from=%s）", self.allow_from or "所有人")

    # 停止当前组件的后台工作。
    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    # -- 轮询 ---------------------------------------------------------------

    # 通过长轮询接收并处理 Telegram 更新。
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                updates = self._call(
                    "getUpdates",
                    {
                        "offset": self.offset,
                        "timeout": self.poll_timeout,
                        "allowed_updates": ["message"],
                    },
                    timeout=self.poll_timeout + 15,
                )
            except TelegramError as exc:
                if "401" in str(exc) or "403" in str(exc):
                    logger.error("Telegram token 无效或权限不足，渠道停止：%s", exc)
                    return
                logger.warning("Telegram 轮询失败，5 秒后重试：%s", exc)
                self._stop.wait(5)
                continue
            except Exception as exc:  # noqa: BLE001 - 网络异常不应杀线程
                logger.warning("Telegram 轮询异常：%s", exc)
                self._stop.wait(5)
                continue

            for update in updates or []:
                self.offset = max(self.offset, int(update.get("update_id", 0)) + 1)
                try:
                    self._handle_update(update)
                except Exception:  # noqa: BLE001
                    logger.exception("处理 Telegram 更新失败")

    # 解析 Telegram 更新并处理接收到的消息。
    def _handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        frm = message.get("from") or {}
        text = (message.get("text") or "").strip()
        chat_id = chat.get("id")
        if not chat_id or not text:
            return
        if self.private_only and chat.get("type") != "private":
            return
        if frm.get("is_bot"):
            return
        sender = str(frm.get("id") or "")
        if self.allow_from and sender not in self.allow_from and str(frm.get("username") or "") not in self.allow_from:
            logger.info("忽略未授权用户 %s（配置 channels.telegram.allow_from）", sender)
            return
        if self._handler is None:
            return

        session_key = f"agent:{self.agent_id}:tg-{chat_id}"
        logger.info("收到 Telegram 消息 chat=%s len=%s", chat_id, len(text))
        reply = self._handler(text, session_key, {"channel": "telegram", "peer": str(chat_id)})
        if reply:
            self.send(str(chat_id), reply)

    # -- 发送 ---------------------------------------------------------------

    # 向指定会话发送文本。
    def send(self, peer: str, text: str) -> None:
        for chunk in _split(text, MAX_MESSAGE_CHARS):
            try:
                self.send_message(peer, chunk)
            except TelegramError as exc:
                logger.warning("发送 Telegram 消息失败：%s", exc)
                return

    # 查询机器人身份，用于验证用户配置的 Bot Token。
    def identity(self) -> dict:
        return self._call("getMe", {}, timeout=10)

    # 发送一条消息并把平台错误交给调用者。
    def send_message(self, peer: str, text: str) -> None:
        self._call("sendMessage", {"chat_id": peer, "text": text,
                                  "disable_web_page_preview": True}, timeout=30)

    # -- HTTP ---------------------------------------------------------------

    # 调用指定接口并读取响应。
    def _call(self, method: str, payload: dict[str, Any], timeout: int = 30) -> Any:
        url = f"{API_BASE}{self.token}/{method}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise TelegramError(f"HTTP {exc.code} {detail}") from exc
        except urllib.error.URLError as exc:
            raise TelegramError(f"网络错误：{exc.reason}") from exc
        if not data.get("ok"):
            raise TelegramError(str(data.get("description") or data))
        return data.get("result")


# 按长度切片，尽量不切断 UTF-8 字符（Python str 切片天然安全）。
def _split(text: str, limit: int) -> list[str]:
    """按长度切片，尽量不切断 UTF-8 字符（Python str 切片天然安全）。"""
    text = text or ""
    if len(text) <= limit:
        return [text] if text else []
    return [text[i : i + limit] for i in range(0, len(text), limit)]
