"""可配置搜索后端。默认走国内必应；内网可配 SearXNG；境外站可走环境变量代理。"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..tools.web_tools import USER_AGENT, _parse_ddg

_BING_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0"
)
_QUERY_PREFIX = re.compile(
    r"^(?:请|帮我|帮忙)?(?:在网上)?(?:搜索|搜一下|搜一搜|查一下|查询|找一下|了解一下)\s*",
    re.IGNORECASE,
)
_QUERY_QUESTION = re.compile(
    r"^(什么是|是什么|什么叫|何谓|请问|解释一下?|介绍下?)\s*",
)
_TRAILING_PUNCT = re.compile(r"[？?。.!！\s]+$")

_SEARCH_HOST_ALLOW = frozenset(
    {"cn.bing.com", "www.bing.com", "html.duckduckgo.com", "duckduckgo.com"},
)

_TAG_RE = re.compile(r"<[^>]+>")
_BING_BLOCK = re.compile(r'<li class="b_algo".*?</li>', re.DOTALL | re.IGNORECASE)
_BING_TITLE = re.compile(
    r'<h2[^>]*>\s*<a[^>]+href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)
_BING_SNIPPET = re.compile(
    r'<div class="b_caption"[^>]*>.*?<p>(?P<snippet>.*?)</p>',
    re.DOTALL | re.IGNORECASE,
)


def _clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub("", text or "")).strip()


def _query_variants(original: str) -> list[str]:
    text = original.strip()
    out: list[str] = []

    def add(q: str) -> None:
        q = q.strip()
        if q and q not in out:
            out.append(q)

    add(text)
    core = _QUERY_PREFIX.sub("", text)
    core = _QUERY_QUESTION.sub("", core)
    core = _TRAILING_PUNCT.sub("", core).strip()
    if core:
        add(core)
        if len(core) >= 2:
            add(f'"{core}"')
    return out


def _focus_terms(query: str) -> list[str]:
    core = _QUERY_PREFIX.sub("", query.strip())
    core = _QUERY_QUESTION.sub("", core)
    core = _TRAILING_PUNCT.sub("", core).strip()
    terms: list[str] = []
    seen: set[str] = set()
    skip = frozenset({"什么", "如何", "为什么", "怎么", "是否", "哪些", "能否"})

    def add(term: str) -> None:
        term = term.strip()
        if len(term) < 2 or term in skip or term in seen:
            return
        seen.add(term)
        terms.append(term)

    if core:
        add(core.replace(" ", ""))
    for match in re.finditer(r"[\u4e00-\u9fff]{2,}", core):
        add(match.group(0))
    for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9._-]{1,}", core):
        add(match.group(0))
    return terms


def _low_relevance_payload(
    parsed: list[dict[str, str]],
    *,
    terms: list[str],
    host: str,
    used_query: str,
    limit: int,
) -> list[dict[str, str]]:
    hint = "、".join(terms) if terms else used_query
    note = {
        "title": "（搜索提示）",
        "url": f"https://{host}/search?" + urllib.parse.urlencode({"q": used_query}),
        "snippet": (
            f"结果标题/摘要中未出现关键词「{hint}」。"
            "常见原因：问句被拆词（如只搜「什么」）、或该词不是固定术语。"
            "以下为搜索引擎原始条目，引用前请核对。"
        ),
    }
    return [note, *parsed[: max(1, limit - 1)]]


def _filter_relevant(results: list[dict[str, str]], terms: list[str]) -> list[dict[str, str]]:
    if not terms:
        return results
    filtered: list[dict[str, str]] = []
    for item in results:
        blob = _clean_html(f"{item.get('title') or ''} {item.get('snippet') or ''}")
        if any(term in blob for term in terms):
            filtered.append(item)
    return filtered


def _config_get(config: Any, path: str, default: Any = None) -> Any:
    if config is None:
        return default
    if hasattr(config, "get"):
        return config.get(path, default)
    if isinstance(config, dict):
        cur: Any = config
        for part in path.split("."):
            if not isinstance(cur, dict):
                return default
            cur = cur.get(part)
        return default if cur is None else cur
    return default


def _search_settings(config: Any) -> dict[str, Any]:
    provider = str(_config_get(config, "search.provider", "bing_cn") or "bing_cn").strip().lower()
    return {
        "provider": provider,
        "bing_host": str(_config_get(config, "search.bing_host", "cn.bing.com") or "cn.bing.com").strip(),
        "searxng_url": str(_config_get(config, "search.searxng_url", "") or "").strip().rstrip("/"),
        "timeout_sec": max(5, min(60, int(_config_get(config, "search.timeout_sec", 20) or 20))),
        "fallback": str(_config_get(config, "search.fallback_provider", "duckduckgo") or "").strip().lower(),
    }


def _host_allowed_for_search(hostname: str, *, searxng_host: str | None) -> bool:
    host = (hostname or "").lower().strip(".")
    if not host:
        return False
    if host in _SEARCH_HOST_ALLOW:
        return True
    if searxng_host and host == searxng_host.lower():
        return True
    return False


def _is_private_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return True
    return False


def _http_get(
    url: str,
    *,
    timeout: int,
    headers: dict[str, str] | None = None,
    allow_private_host: bool = False,
) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("搜索 URL 无效")
    host = parsed.hostname.lower()
    if not allow_private_host:
        if _is_private_host(host):
            raise ValueError(f"拒绝访问内网主机：{host}")
        if not _host_allowed_for_search(host, searxng_host=None):
            raise ValueError(f"搜索主机未在白名单：{host}")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise OSError(f"HTTP {resp.status}")
        return resp.read(2 * 1024 * 1024)


def _parse_bing_results(html: str, *, limit: int, host: str) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for block in _BING_BLOCK.finditer(html):
        title_m = _BING_TITLE.search(block.group(0))
        if not title_m:
            continue
        link = urllib.parse.unquote(title_m.group("url").strip())
        if link.startswith("/"):
            link = f"https://{host}{link}"
        if "bing.com/ck/" in link or not link.startswith("http"):
            continue
        title = _clean_html(title_m.group("title"))
        snip_m = _BING_SNIPPET.search(block.group(0))
        snippet = _clean_html(snip_m.group("snippet")) if snip_m else ""
        if not title or link in seen:
            continue
        seen.add(link)
        results.append({"title": title[:160], "url": link[:500], "snippet": snippet[:300]})
        if len(results) >= limit:
            break
    return results


def _fetch_bing_html(query: str, *, host: str, timeout: int) -> str:
    if not _host_allowed_for_search(host, searxng_host=None):
        raise ValueError(f"不支持的必应主机：{host}")
    params = {"q": query, "ensearch": "0", "setlang": "zh-CN"}
    url = f"https://{host}/search?" + urllib.parse.urlencode(params)
    raw = _http_get(
        url,
        timeout=timeout,
        headers={
            "Accept": "text/html",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "User-Agent": _BING_UA,
        },
    )
    html = raw.decode("utf-8", errors="replace")
    if len(html) < 500:
        raise OSError("必应返回内容过短（可能被限流，请稍后重试）")
    return html


def _search_bing(query: str, *, limit: int, host: str, timeout: int) -> list[dict[str, str]]:
    terms = _focus_terms(query)
    last_error: OSError | None = None
    fetch_limit = max(limit * 3, 12)

    for q in _query_variants(query):
        for attempt in range(2):
            try:
                html = _fetch_bing_html(q, host=host, timeout=timeout)
                parsed = _parse_bing_results(html, limit=fetch_limit, host=host)
                if not parsed:
                    raise OSError("未能解析必应搜索结果（页面结构可能已变更）")
                relevant = _filter_relevant(parsed, terms)
                if relevant:
                    return relevant[:limit]
                if not terms:
                    return parsed[:limit]
                if parsed:
                    return _low_relevance_payload(
                        parsed,
                        terms=terms,
                        host=host,
                        used_query=q,
                        limit=limit,
                    )
                last_error = OSError("未能解析必应搜索结果")
            except OSError as exc:
                last_error = exc
                if attempt == 0 and "过短" in str(exc):
                    time.sleep(0.6)
                    continue
            break

    if last_error:
        raise last_error
    raise OSError("未能取得相关搜索结果")


def _search_searxng(query: str, *, limit: int, base_url: str, timeout: int) -> list[dict[str, str]]:
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("search.searxng_url 必须是完整的 http(s) 地址")
    path = parsed.path.rstrip("/") + "/search"
    url = urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, path, "", urllib.parse.urlencode({"q": query, "format": "json"}), ""),
    )
    raw = _http_get(
        url,
        timeout=timeout,
        headers={"Accept": "application/json"},
        allow_private_host=True,
    )
    data = json.loads(raw.decode("utf-8"))
    items = data.get("results") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise OSError("SearXNG 返回格式异常")
    results: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        link = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        snippet = _clean_html(str(item.get("content") or ""))
        if not link.startswith("http") or not title:
            continue
        results.append({"title": title[:160], "url": link[:500], "snippet": snippet[:300]})
        if len(results) >= limit:
            break
    if not results:
        raise OSError("SearXNG 没有返回结果")
    return results


def _search_duckduckgo(query: str, *, limit: int, timeout: int) -> list[dict[str, str]]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    html = _http_get(
        url,
        timeout=min(timeout, 10),
        headers={"Accept": "text/html", "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
    ).decode("utf-8", errors="replace")
    results = _parse_ddg(html, limit)
    if not results:
        raise OSError("DuckDuckGo 没有解析到结果（网络不可达或页面结构已变）")
    return [
        {"title": r["title"][:160], "url": r["url"][:500], "snippet": r["snippet"][:300]}
        for r in results
    ]


def _run_provider(name: str, query: str, *, limit: int, settings: dict[str, Any]) -> list[dict[str, str]]:
    timeout = int(settings["timeout_sec"])
    if name in ("bing_cn", "cn_bing", "bing"):
        host = settings["bing_host"] if name != "bing" else "www.bing.com"
        return _search_bing(query, limit=limit, host=host, timeout=timeout)
    if name == "searxng":
        base = settings["searxng_url"]
        if not base:
            raise ValueError("未配置 search.searxng_url")
        return _search_searxng(query, limit=limit, base_url=base, timeout=timeout)
    if name in ("duckduckgo", "ddg"):
        return _search_duckduckgo(query, limit=limit, timeout=timeout)
    raise ValueError(f"未知 search.provider：`{name}`")


def search_web(
    query: str,
    *,
    limit: int = 6,
    config: Any = None,
) -> tuple[list[dict[str, str]], str]:
    """执行搜索。返回 (结果列表, 错误说明)；成功时错误说明为空串。"""
    text = str(query or "").strip()
    if not text:
        return [], "查询词不能为空"
    limit = max(1, min(10, int(limit)))
    settings = _search_settings(config)
    providers = [settings["provider"]]
    fallback = settings["fallback"]
    if fallback and fallback not in providers:
        providers.append(fallback)

    errors: list[str] = []
    for name in providers:
        try:
            return _run_provider(name, text, limit=limit, settings=settings), ""
        except (OSError, urllib.error.URLError, TimeoutError, socket.timeout, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{name}: {exc}")
    hint = "可在 config.json 的 search 段设置 provider=bing_cn（国内）或 searxng_url（内网）；境外可用 fallback_provider=duckduckgo 并配置 HTTPS_PROXY。"
    return [], "；".join(errors) + "。" + hint


def parse_bing_html(html: str, *, limit: int) -> list[dict[str, str]]:
    """供测试：从必应 HTML 解析结果。"""
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for block in _BING_BLOCK.finditer(html):
        title_m = _BING_TITLE.search(block.group(0))
        if not title_m:
            continue
        link = title_m.group("url").strip()
        title = _clean_html(title_m.group("title"))
        if not title or link in seen:
            continue
        seen.add(link)
        results.append({"title": title, "url": link, "snippet": ""})
        if len(results) >= limit:
            break
    return results