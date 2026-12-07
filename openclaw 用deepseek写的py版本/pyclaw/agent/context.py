"""上下文构建：把「无限长的历史」压缩进「有限的窗口」。

这是 agent 工程里最不性感、但最容易出事的一块。三个必须解决的问题：

1. **超长**：历史必须裁剪，否则模型直接 400（context length exceeded）。
2. **配对完整性**：OpenAI 协议要求 `assistant(tool_calls)` 后面必须跟
   对应的 `tool` 消息。如果裁剪时把 assistant 删了却留下 tool，请求会报错。
   所以本实现按「用户轮次」整块裁剪，绝不从中间切。
3. **可感知**：被裁掉内容要让模型知道（"更早的 N 条已省略"），
   否则它会以为对话刚开始，反复问已经回答过的问题。

裁剪顺序（先便宜后昂贵）：
    a. 只保留最近 max_history_messages 条；
    b. 再按 token 预算从最早的整轮开始丢；
    c. 仍然超预算 → 只保留最后一条用户消息（保证至少能回答）。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..util import estimate_tokens, messages_tokens
from .types import Message


@dataclass
class ContextWindow:
    """裁剪结果。"""

    messages: list[Message]
    omitted: int = 0
    tokens: int = 0


def _is_safe_start(messages: list[Message], index: int) -> bool:
    """判断能否从 index 处开始保留。

    安全 = 该条是 user 消息（一轮的起点），且后面没有孤立的 tool 消息。
    """
    if index <= 0 or index >= len(messages):
        return True
    first = messages[index]
    if first.role == "tool":
        return False
    # 起点不能是「上一轮 tool_calls 的结果」
    if first.role == "assistant" and index > 0 and messages[index - 1].role == "tool":
        return False
    return first.role in ("user", "system")


def trim_messages(
    messages: list[Message],
    *,
    max_messages: int = 80,
    max_tokens: int = 24000,
) -> ContextWindow:
    """按条数与 token 预算裁剪历史，保证工具调用配对完整。"""
    if not messages:
        return ContextWindow([], 0, 0)

    kept = messages[-max_messages:] if max_messages > 0 else list(messages)
    omitted = len(messages) - len(kept)

    # 对齐到安全边界（向前找 user 消息；找不到就只留最后一条）
    start = 0
    if omitted and kept and kept[0].role == "tool":
        for i, msg in enumerate(kept):
            if msg.role == "user":
                start = i
                break
        else:
            start = len(kept) - 1
        omitted += start
        kept = kept[start:]

    # token 预算：从最早的整轮开始丢
    while kept and max_tokens > 0 and messages_tokens([m.to_api() for m in kept]) > max_tokens:
        cut = None
        for i in range(1, len(kept)):
            if kept[i].role == "user":
                cut = i
                break
        if cut is None:
            # 只剩一轮还超预算：保留最后一条，至少让模型看到当前问题
            omitted += len(kept) - 1
            kept = kept[-1:]
            break
        omitted += cut
        kept = kept[cut:]

    tokens = messages_tokens([m.to_api() for m in kept])
    return ContextWindow(messages=kept, omitted=omitted, tokens=tokens)


def build_messages(
    system_prompt: str,
    history: list[Message],
    *,
    max_messages: int = 80,
    max_tokens: int = 24000,
) -> ContextWindow:
    """组装最终发给模型的 messages：system + 裁剪后的历史。"""
    window = trim_messages(history, max_messages=max_messages, max_tokens=max_tokens)
    messages = [Message.system(system_prompt)] + window.messages
    window.messages = messages
    window.tokens = messages_tokens([m.to_api() for m in messages])
    return window
