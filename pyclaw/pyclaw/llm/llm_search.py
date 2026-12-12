"""大模型厂商自带的联网搜索（Chat Completions 扩展 tools / extra_body）。

search.mode=llm（默认）时启用；search.mode=local 时仍使用 PyClaw 本地必应抓取。
"""

from __future__ import annotations

from typing import Any

from ..config import Config
from .base import LLMProvider

# 由服务商执行，客户端只回传参数（如 Kimi $web_search）
PROVIDER_ECHO_TOOLS = frozenset({"$web_search"})


def search_mode(config: Config) -> str:
    return str(config.get("search.mode", "llm") or "llm").strip().lower()


def use_local_web_search(config: Config) -> bool:
    return search_mode(config) == "local"


def is_provider_echo_tool(name: str) -> bool:
    return name in PROVIDER_ECHO_TOOLS


def _provider_key(config: Config, provider: LLMProvider) -> str:
    label = str(getattr(provider, "name", "") or "").lower()
    agent_provider = str(config.get("agent.provider") or "").lower()
    base = ""
    spec = (config.get("providers") or {}).get(agent_provider) or {}
    base = str(spec.get("base_url") or "").lower()
    if "deepseek" in label or "deepseek" in agent_provider or "deepseek.com" in base:
        return "deepseek"
    if "moonshot" in label or "moonshot" in agent_provider or "moonshot" in base:
        return "moonshot"
    if "dashscope" in base or agent_provider == "qwen" or "aliyun" in base:
        return "qwen"
    if "x.ai" in base or agent_provider == "xai":
        return "xai"
    if "bigmodel" in base or agent_provider == "zhipu":
        return "zhipu"
    return label or agent_provider


class SearchRequest:
    __slots__ = ("native_tools", "request_extras")

    def __init__(self, native_tools: list[dict], request_extras: dict[str, Any]):
        self.native_tools = native_tools
        self.request_extras = request_extras


def prepare_search_request(config: Config, provider: LLMProvider) -> SearchRequest:
    if use_local_web_search(config):
        return SearchRequest([], {})
    key = _provider_key(config, provider)
    tools: list[dict] = []
    extras: dict[str, Any] = {}

    if key == "deepseek":
        tools.extend(
            [
                {"type": "deepseek_web_search"},
                {"type": "deepseek_read_url"},
            ]
        )
    elif key == "moonshot":
        tools.append(
            {
                "type": "builtin_function",
                "function": {"name": "$web_search"},
            }
        )
    elif key == "qwen":
        extras["enable_search"] = True
    elif key == "xai":
        extras["search_parameters"] = {"mode": "auto"}

    return SearchRequest(tools, extras)


def merge_tool_payload(
    function_tools: list[dict] | None,
    native_tools: list[dict],
) -> list[dict] | None:
    merged = list(native_tools or [])
    if function_tools:
        merged.extend(function_tools)
    return merged or None


def server_search_sources(raw: dict) -> list[dict[str, str]]:
    """从 Chat Completions 扩展字段提取模型服务端联网结果（如 DeepSeek）。"""
    if not isinstance(raw, dict):
        return []
    choices = raw.get("choices") or []
    if not choices:
        return []
    msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
    if not isinstance(msg, dict):
        return []
    seen: set[str] = set()
    items: list[dict[str, str]] = []

    def add(title: str, url: str) -> None:
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen:
            return
        seen.add(url)
        items.append({"title": (title or url).strip()[:200], "url": url})

    for step in msg.get("server_tool_calls") or []:
        if not isinstance(step, dict):
            continue
        for call in step.get("calls") or []:
            if not isinstance(call, dict):
                continue
            for src in call.get("sources") or []:
                if isinstance(src, dict):
                    add(str(src.get("title") or ""), str(src.get("url") or ""))
    for ann in msg.get("annotations") or []:
        if not isinstance(ann, dict):
            continue
        cite = ann.get("url_citation") or {}
        if isinstance(cite, dict):
            add(str(cite.get("title") or ""), str(cite.get("url") or ""))
    return items