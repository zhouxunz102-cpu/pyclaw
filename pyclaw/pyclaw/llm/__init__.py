"""Provider 工厂：根据配置类型构造客户端。

新增一个模型服务通常只需要两步：
    1. 在配置 `providers` 里加一条（type 选 openai / mock）；
    2. 如果需要特殊协议（Anthropic Messages、Gemini generateContent），
       在本目录写一个 `LLMProvider` 子类，并在下面的 `_BUILDERS` 注册。
"""

from __future__ import annotations

from ..config import Config
from .base import LLMProvider, ProviderError
from .mock import MockProvider
from .openai_compat import OpenAICompatProvider

__all__ = [
    "LLMProvider",
    "ProviderError",
    "MockProvider",
    "OpenAICompatProvider",
    "build_provider",
]


# 按配置构造 provider 实例。
def build_provider(config: Config, *, bound_key: str | None = None) -> LLMProvider:
    """按配置构造 provider 实例。"""
    spec = config.provider_spec()
    kind = str(spec.get("type") or "openai").lower()
    model = config.model
    temperature = float(config.get("agent.temperature", 0.3))
    max_tokens = int(config.get("agent.max_tokens", 2048))

    if kind == "mock":
        return MockProvider(model=model or "mock-1", temperature=temperature, max_tokens=max_tokens)

    if kind in ("openai", "openai_compat", "openai-compatible"):
        base_url = str(spec.get("base_url") or "")
        if not base_url:
            raise ProviderError(f"provider {config.provider_name} 缺少 base_url")
        return OpenAICompatProvider(
            base_url=base_url,
            api_key=config.resolve_api_key(spec) if bound_key is None else bound_key,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=int(spec.get("timeout") or 120),
            extra_headers=spec.get("extra_headers") or {},
            extra_body=spec.get("extra_body") or {},
            max_retries=int(spec.get("max_retries") or 2),
            label=str(spec.get("label") or config.provider_name),
        )

    raise ProviderError(
        f"不支持的 provider 类型：{kind}。可用：mock、openai（兼容协议）。"
        "如需 Anthropic/Gemini 等原生协议，请新增 LLMProvider 子类。"
    )
