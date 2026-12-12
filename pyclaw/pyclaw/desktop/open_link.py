"""使用系统默认浏览器打开已验证的 http(s) URL。"""

from __future__ import annotations

import os
import webbrowser
from urllib.parse import urlsplit


# 校验链接，保留 URL 本身的查询参数和片段。
def browser_target(url: str) -> str:
    target = (url or "").strip()
    if any(ord(char) < 32 for char in target):
        return ""
    try:
        parsed = urlsplit(target)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not (parsed.username or parsed.password):
            return target
    except ValueError:
        pass
    return ""


# 通过系统的 URL 关联打开浏览器，不经过命令解释器。
def open_browser_url(url: str) -> bool:
    target = browser_target(url)
    if not target:
        return False
    if os.name == "nt":
        try:
            os.startfile(target)
            return True
        except OSError:
            pass
    try:
        return bool(webbrowser.open(target))
    except OSError:
        return False
