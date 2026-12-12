"""按用户轮次裁剪历史，并在必要时缩短当前轮的工具结果。"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..util import estimate_tokens, messages_tokens
from .types import Message


class ContextBudgetError(ValueError):
    """保留当前轮所需的最小历史超过预算。"""


@dataclass
class ContextWindow:
    """裁剪结果。"""

    messages: list[Message]
    omitted: int = 0
    tokens: int = 0


# 删除旧轮次，保留当前用户消息和完整的工具调用结构。
def trim_messages(
    messages: list[Message],
    *,
    max_messages: int = 80,
    max_tokens: int = 24000,
) -> ContextWindow:
    """删除旧轮次，保留当前用户消息和完整的工具调用结构。"""
    if not messages:
        return ContextWindow([], 0, 0)

    # 从最近的用户消息开始向前尝试纳入完整的旧轮次。
    starts = [i for i, message in enumerate(messages) if message.role == "user"]
    if messages[0].role == "system" or not starts:
        if not starts or starts[0] != 0:
            starts.insert(0, 0)

    start = starts[-1]
    kept = messages[start:]
    tokens = messages_tokens(message.to_api() for message in kept)
    if 0 < max_tokens < tokens:
        kept, tokens = _shorten_tool_results(kept, tokens, max_tokens)
        return ContextWindow(kept, start, tokens)

    for older_start in reversed(starts[:-1]):
        if 0 < max_messages < len(messages) - older_start:
            break
        older = messages[older_start:start]
        older_tokens = messages_tokens(message.to_api() for message in older)
        if 0 < max_tokens < tokens + older_tokens:
            break
        start = older_start
        tokens += older_tokens

    return ContextWindow(messages[start:], start, tokens)


# 缩短当前轮的工具结果以满足历史 token 预算。
def _shorten_tool_results(
    messages: list[Message], tokens: int, budget: int,
) -> tuple[list[Message], int]:
    marker = "（工具输出已截断）"
    marker_tokens = estimate_tokens(marker)
    results = sorted(
        ((estimate_tokens(message.content), i)
         for i, message in enumerate(messages) if message.role == "tool"),
        reverse=True,
    )
    for original_tokens, i in results:
        if original_tokens <= marker_tokens:
            break
        allowed = max(marker_tokens, original_tokens - (tokens - budget))
        message = messages[i]
        suffix = "\n" + marker
        low, high = 0, len(message.content)
        while low < high:
            mid = (low + high + 1) // 2
            if estimate_tokens(message.content[:mid] + suffix) <= allowed:
                low = mid
            else:
                high = mid - 1
        content = message.content[:low] + suffix if low else marker
        messages[i] = replace(message, content=content)
        tokens -= original_tokens - estimate_tokens(content)
        if tokens <= budget:
            return messages, tokens

    raise ContextBudgetError(
        f"当前轮的最小历史超过 token 预算（{budget}）。"
        "请缩短输入或缩小任务范围。"
    )


# 组装最终发给模型的 messages：system + 裁剪后的历史。
def build_messages(
    system_prompt: str,
    history: list[Message],
    *,
    max_messages: int = 80,
    max_tokens: int = 24000,
) -> ContextWindow:
    """组装最终发给模型的 messages：system + 裁剪后的历史。"""
    window = trim_messages(history, max_messages=max_messages, max_tokens=max_tokens)
    window.messages.insert(0, Message.system(system_prompt))
    window.tokens = messages_tokens(message.to_api() for message in window.messages)
    return window
