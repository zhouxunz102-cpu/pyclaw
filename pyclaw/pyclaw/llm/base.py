"""Provider 抽象层：把「跟哪个模型说话」与「agent 怎么思考」解耦。

只要实现 `LLMProvider.complete()`，就能接入任意模型服务：
    - `openai_compat.py`：OpenAI Chat Completions 协议（DeepSeek/OpenAI/Ollama/vLLM…）
    - `mock.py`：离线剧本模型，用来在没有 API Key 的情况下学习与跑测试

为什么用同步阻塞接口？
    教学版用「线程 + 阻塞 IO」，一个请求一个线程，读代码时调用栈清晰。
    换成 asyncio 是 roadmap 里的第一优先级（见 docs/08-roadmap.md）。
"""

from __future__ import annotations

import abc
import threading
from typing import Callable

from ..agent.types import LLMResponse, Message

#: 流式增量回调：收到一段文本就调用一次，用于 CLI/SSE 实时输出。
DeltaCallback = Callable[[str], None]


class ProviderError(RuntimeError):
    """Provider 层的可展示错误（网络、鉴权、限流、协议不兼容）。"""

    # 保存模型调用失败的信息及重试状态。
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class LLMProvider(abc.ABC):
    """所有模型客户端的共同父类。"""

    #: 人类可读名字，用于日志和 `pyclaw doctor`
    name: str = "base"

    # 设置模型名称和生成参数。
    def __init__(self, model: str = "", temperature: float = 0.3, max_tokens: int = 2048):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens

    # 是否支持 function calling。不支持时 Agent 只能纯文本回答。
    @property
    def supports_tools(self) -> bool:
        """是否支持 function calling。不支持时 Agent 只能纯文本回答。"""
        return True

    # 报告当前模型提供方是否支持流式输出。
    @property
    def supports_stream(self) -> bool:
        return False

    # 给定消息历史与工具清单，返回模型这一轮的输出。
    @abc.abstractmethod
    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        *,
        on_delta: DeltaCallback | None = None,
        abort: threading.Event | None = None,
    ) -> LLMResponse:
        """给定消息历史与工具清单，返回模型这一轮的输出。

        `on_delta` 非空且 `supports_stream` 为真时，应边收边回调；
        无论是否流式，最终都要返回完整的 `LLMResponse`。
        `abort` 用于用户中途取消（CLI Ctrl-C / HTTP 断开）。
        """
        raise NotImplementedError
