"""OpenAI Chat Completions 兼容客户端（仅用标准库 urllib）。

一份代码同时支持：
    - DeepSeek   https://api.deepseek.com/v1
    - OpenAI     https://api.openai.com/v1
    - Ollama     http://127.0.0.1:11434/v1
    - LM Studio / vLLM / OneAPI / 各类中转站（只要兼容该协议）

实现要点（也是新手最容易踩的坑）：
    1. **流式是 SSE**：响应体是 `data: {...}` 行，最后一行 `data: [DONE]`；
    2. **工具调用也是流式的**：`tool_calls` 按 `index` 分片到达，
       `function.arguments` 是一段段字符串拼接出来的，必须自己累加；
    3. **错误体不是 JSON** 时（网关 502 HTML）也要能给出可读报错；
    4. **重试只对可重试错误**：网络错误/429/5xx 重试，401/400 立刻失败。
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from ..agent.types import LLMResponse, Message, ToolCall
from .base import DeltaCallback, LLMProvider, ProviderError

ReasoningCallback = DeltaCallback

#: 单次请求的套接字超时（秒）。流式时这是「两个数据块之间」的最大等待。
DEFAULT_TIMEOUT = 120


class OpenAICompatProvider(LLMProvider):
    """OpenAI Chat Completions 协议客户端。"""

    name = "openai"

    # 保存模型接口地址、凭据和请求配置。
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        model: str = "gpt-4o-mini",
        temperature: float = 0.3,
        max_tokens: int = 2048,
        timeout: int = DEFAULT_TIMEOUT,
        extra_headers: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        max_retries: int = 2,
        label: str = "openai",
    ):
        super().__init__(model=model, temperature=temperature, max_tokens=max_tokens)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.extra_headers = dict(extra_headers or {})
        self.extra_body = dict(extra_body or {})
        self.max_retries = max_retries
        self.name = label
        self.use_reasoning_limits = False

    # -- 公共 API -----------------------------------------------------------

    # 报告当前模型提供方是否支持流式输出。
    @property
    def supports_stream(self) -> bool:
        return True

    # 发起一次补全；有 on_delta 时走流式，否则一次性返回。
    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        *,
        request_extras: dict[str, Any] | None = None,
        on_delta: DeltaCallback | None = None,
        on_reasoning: ReasoningCallback | None = None,
        on_search_event: Callable[[dict[str, Any]], None] | None = None,
        abort: threading.Event | None = None,
    ) -> LLMResponse:
        """发起一次补全；有 on_delta 时走流式，否则一次性返回。"""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.to_api() for m in messages],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if self.use_reasoning_limits:
            payload.pop("temperature")
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        payload.update(self.extra_body)
        if request_extras:
            for key, value in request_extras.items():
                if key == "tools" and value:
                    continue
                payload[key] = value

        stream = bool(on_delta) and self.supports_stream
        payload["stream"] = stream

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if abort is not None and abort.is_set():
                raise ProviderError("请求已被用户取消")
            try:
                if stream:
                    return self._complete_stream(
                        payload, on_delta, on_reasoning, on_search_event, abort,
                    )
                return self._complete_once(payload)
            except ProviderError as exc:
                last_error = exc
                if not exc.retryable or attempt >= self.max_retries:
                    raise
                # 指数退避：0.8s, 1.6s…；期间响应中断也要及时退出
                delay = 0.8 * (2**attempt)
                if abort is not None:
                    if abort.wait(delay):
                        raise ProviderError("请求已被用户取消") from exc
                else:
                    time.sleep(delay)
        raise last_error or ProviderError("未知的 Provider 错误")

    # -- 内部实现 -----------------------------------------------------------

    # 生成 Chat Completions 请求地址。
    def _endpoint(self) -> str:
        # 允许用户直接填完整的 /chat/completions 地址
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    # 构建模型接口的 HTTP 请求头。
    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "pyclaw/0.1",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        return headers

    # 发送模型 HTTP 请求并返回响应。
    def _open(self, payload: dict[str, Any]):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self._endpoint(), data=body, headers=self._headers(), method="POST"
        )
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise ProviderError(f"请求超时（{self.timeout}s）：{reason}", retryable=True) from exc
            raise ProviderError(
                f"无法连接模型服务 {self._endpoint()}：{reason}\n"
                "排查：1) base_url 是否正确 2) 是否需要代理 3) 本地模型服务是否已启动",
                retryable=True,
            ) from exc
        except socket.timeout as exc:
            raise ProviderError(f"请求超时（{self.timeout}s）", retryable=True) from exc

    # 把 HTTP 错误体翻译成人话。
    def _http_error(self, exc: urllib.error.HTTPError) -> ProviderError:
        """把 HTTP 错误体翻译成人话。"""
        status = exc.code
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读错误体失败不应盖住原始错误
            raw = ""
        detail = ""
        try:
            data = json.loads(raw)
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                detail = err.get("message") or json.dumps(err, ensure_ascii=False)
            elif isinstance(err, str):
                detail = err
            elif isinstance(data, dict):
                detail = data.get("message") or ""
        except (json.JSONDecodeError, AttributeError):
            detail = raw.strip()[:500]

        if status == 401:
            hint = "API Key 无效或未设置（检查环境变量 DEEPSEEK_API_KEY / OPENAI_API_KEY）"
        elif status == 403:
            hint = "无权访问该模型或该接口"
        elif status == 404:
            hint = "接口路径不存在，检查 base_url 是否包含 /v1，以及模型名是否正确"
        elif status == 429:
            hint = "触发限流或余额不足，稍后重试"
        elif status >= 500:
            hint = "模型服务端错误，可稍后重试"
        else:
            hint = "请求被拒绝，检查参数（如 max_tokens、tools 是否被支持）"
        msg = f"模型服务返回 HTTP {status}：{hint}"
        if detail:
            msg += f"\n服务端说明：{detail}"
        return ProviderError(msg, status=status, retryable=status == 429 or status >= 500)

    # -- 非流式 -------------------------------------------------------------

    # 执行一次非流式模型请求。
    def _complete_once(self, payload: dict[str, Any]) -> LLMResponse:
        with self._open(payload) as resp:
            raw_bytes = resp.read()
        try:
            data = json.loads(raw_bytes.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            preview = raw_bytes[:300].decode("utf-8", "replace")
            raise ProviderError(f"模型返回的不是 JSON，前 300 字节：{preview}") from exc
        return self._parse_response(data)

    # 解析模型接口返回的文本和工具调用。
    @staticmethod
    def _parse_response(data: dict[str, Any]) -> LLMResponse:
        choices = data.get("choices") or []
        if not choices:
            # 某些兼容实现会返回 {"error": ...} 但状态码 200
            err = data.get("error") or data
            raise ProviderError(f"模型返回中没有 choices：{json.dumps(err, ensure_ascii=False)[:300]}")
        choice = choices[0]
        msg = choice.get("message") or {}
        tool_calls = [
            ToolCall.from_api(tc) for tc in (msg.get("tool_calls") or []) if isinstance(tc, dict)
        ]
        # 少数模型把工具调用塞进 content（ReAct 风格文本），这里不做猜测，
        # 交给用户用 `system_extra` 约束输出格式。
        content = msg.get("content") or ""
        if isinstance(content, list):  # 多模态 content 数组
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        usage = data.get("usage") or {}
        return LLMResponse(
            content=str(content),
            tool_calls=tool_calls,
            finish_reason=str(choice.get("finish_reason") or "stop"),
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
            },
            model=str(data.get("model") or ""),
            raw=data,
        )

    # -- 流式 ---------------------------------------------------------------

    # 读取流式响应并重组文本与工具调用。
    def _complete_stream(
        self,
        payload: dict[str, Any],
        on_delta: DeltaCallback | None,
        on_reasoning: ReasoningCallback | None,
        on_search_event: Callable[[dict[str, Any]], None] | None,
        abort: threading.Event | None,
    ) -> LLMResponse:
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        # index -> {id, name, arguments 拼接}
        tool_buffer: dict[int, dict[str, Any]] = {}
        finish_reason = "stop"
        model = ""
        usage: dict[str, int] = {}
        final_message: dict[str, Any] = {}

        with self._open(payload) as resp:
            for raw_line in resp:
                if abort is not None and abort.is_set():
                    raise ProviderError("请求已被用户取消")
                line = raw_line.decode("utf-8", "replace").strip()
                if not line or line.startswith(":"):
                    continue  # 心跳/注释行
                if line.startswith("data:"):
                    line = line[5:].strip()
                if line == "[DONE]":
                    break
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue  # 容忍非数据行（部分网关会夹带调试输出）
                if isinstance(chunk, dict) and chunk.get("error"):
                    raise ProviderError(
                        f"流式返回错误：{json.dumps(chunk['error'], ensure_ascii=False)[:300]}"
                    )
                model = chunk.get("model") or model
                if chunk.get("usage"):
                    usage = {
                        "prompt_tokens": int(chunk["usage"].get("prompt_tokens") or 0),
                        "completion_tokens": int(chunk["usage"].get("completion_tokens") or 0),
                    }
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        finish_reason = str(choice["finish_reason"])
                    reasoning = delta.get("reasoning_content")
                    if reasoning:
                        reasoning_parts.append(reasoning)
                        if on_reasoning:
                            on_reasoning(reasoning)
                    text = delta.get("content")
                    if text:
                        content_parts.append(text)
                        if on_delta:
                            on_delta(text)
                    ste = choice.get("server_tool_event") or delta.get("server_tool_event")
                    if isinstance(ste, dict) and on_search_event:
                        on_search_event(ste)
                    if delta.get("annotations"):
                        final_message["annotations"] = delta["annotations"]
                    if delta.get("server_tool_calls"):
                        final_message["server_tool_calls"] = delta["server_tool_calls"]
                    msg = choice.get("message")
                    if isinstance(msg, dict):
                        final_message = {**final_message, **msg}
                        piece = msg.get("content")
                        if isinstance(piece, str) and piece:
                            joined = "".join(content_parts)
                            if piece != joined:
                                extra = piece[len(joined) :] if piece.startswith(joined) else piece
                                if extra:
                                    content_parts.append(extra)
                                    if on_delta:
                                        on_delta(extra)
                    for tc in delta.get("tool_calls") or []:
                        self._accumulate_tool_call(tool_buffer, tc)

        if not content_parts and isinstance(final_message.get("content"), str):
            content_parts.append(final_message["content"])
        final_message.setdefault("content", "".join(content_parts))
        if reasoning_parts:
            final_message["reasoning_content"] = "".join(reasoning_parts)
        tool_calls = [
            ToolCall(
                id=item.get("id") or f"call_{idx}",
                name=item.get("name") or "",
                arguments=_safe_json_object(item.get("arguments") or ""),
                raw_arguments=item.get("arguments") or "{}",
            )
            for idx, item in sorted(tool_buffer.items())
        ]
        return LLMResponse(
            content="".join(content_parts),
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage or {},
            model=model,
            raw={"choices": [{"message": final_message}]},
        )

    # 把流式分片的 tool_call 拼起来。
    @staticmethod
    def _accumulate_tool_call(buffer: dict[int, dict[str, Any]], tc: dict[str, Any]) -> None:
        """把流式分片的 tool_call 拼起来。

        分片形态示例：
            {"index":0,"id":"call_abc","function":{"name":"read_file","arguments":"{\"pa"}}
            {"index":0,"function":{"arguments":"th\":\"a.txt\"}"}}
        注意后续分片通常不再带 id/name。
        """
        idx = int(tc.get("index") or 0)
        slot = buffer.setdefault(idx, {"id": "", "name": "", "arguments": ""})
        if tc.get("id"):
            slot["id"] = str(tc["id"])
        fn = tc.get("function") or {}
        if fn.get("name"):
            slot["name"] += str(fn["name"])
        if fn.get("arguments"):
            slot["arguments"] += str(fn["arguments"])


# 解析工具参数；失败返回空 dict（由工具层再尝试修复）。
def _safe_json_object(raw: str) -> dict[str, Any]:
    """解析工具参数；失败返回空 dict（由工具层再尝试修复）。"""
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {"value": data}
    except json.JSONDecodeError:
        return {}
