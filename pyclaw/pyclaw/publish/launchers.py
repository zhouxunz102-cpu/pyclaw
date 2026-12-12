"""发布跳转：优先本地客户端，否则浏览器；检测结果持久化，避免重复扫描。"""

from __future__ import annotations

import json
import os
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cards import PLATFORM_IDS, _PLATFORMS

_CACHE_VERSION = 1
_CACHE_NAME = "publish_launchers.json"

# 协议、备用客户端路径（主要用于 Windows；未命中则走浏览器）。
_SPECS: dict[str, dict[str, Any]] = {
    "weibo": {
        "schemes": ["sinaweibo"],
        "app_uri": "sinaweibo://",
        "exe_paths": [
            "{LOCALAPPDATA}/Weibo/Weibo.exe",
            "{PROGRAMFILES}/Weibo/Weibo.exe",
        ],
    },
    "douyin": {
        "schemes": ["snssdk1128", "douyin"],
        "app_uri": "snssdk1128://",
        "exe_paths": [
            "{LOCALAPPDATA}/Douyin/douyin.exe",
            "{LOCALAPPDATA}/抖音/抖音.exe",
            "{PROGRAMFILES}/Douyin/douyin.exe",
        ],
    },
    "bilibili": {
        "schemes": ["bilibili"],
        "app_uri": "bilibili://",
        "exe_paths": [
            "{LOCALAPPDATA}/bilibili/bilibili.exe",
            "{PROGRAMFILES}/bilibili/bilibili.exe",
        ],
    },
    "xiaohongshu": {
        "schemes": ["xhsdiscover", "xiaohongshu"],
        "app_uri": "xhsdiscover://",
        "exe_paths": [
            "{LOCALAPPDATA}/Programs/xiaohongshu/xiaohongshu.exe",
            "{LOCALAPPDATA}/xiaohongshu/xiaohongshu.exe",
        ],
    },
}


def cache_path(home: Path) -> Path:
    return Path(home).expanduser().resolve() / _CACHE_NAME


def load_cache(home: Path) -> dict[str, Any] | None:
    path = cache_path(home)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("version") != _CACHE_VERSION:
        return None
    platforms = data.get("platforms")
    if not isinstance(platforms, dict):
        return None
    return data


def save_cache(home: Path, payload: dict[str, Any]) -> None:
    path = cache_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# 返回各平台跳转信息；默认读缓存，仅首次或 refresh=True 时扫描本机。
def resolve_launchers(home: Path, *, refresh: bool = False) -> dict[str, Any]:
    cached = None if refresh else load_cache(home)
    if cached and cached.get("platforms"):
        cached = dict(cached)
        cached["from_cache"] = True
        return cached
    scanned_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    platforms: dict[str, dict[str, Any]] = {}
    for key in sorted(PLATFORM_IDS):
        platforms[key] = _scan_platform(key)
    payload = {
        "version": _CACHE_VERSION,
        "scanned_at": scanned_at,
        "platforms": platforms,
        "from_cache": False,
    }
    save_cache(home, payload)
    return payload


def launcher_for(home: Path, platform: str, *, refresh: bool = False) -> dict[str, Any]:
    key = str(platform or "").strip().lower()
    if key not in PLATFORM_IDS:
        raise ValueError(f"未知平台：{platform}")
    data = resolve_launchers(home, refresh=refresh)
    item = dict((data.get("platforms") or {}).get(key) or _empty_launcher(key))
    item["from_cache"] = bool(data.get("from_cache"))
    item["scanned_at"] = data.get("scanned_at")
    return item


def open_publish(home: Path, platform: str, *, force_browser: bool = False) -> dict[str, Any]:
    info = launcher_for(home, platform)
    url = str(info.get("browser_url") or "")
    mode = "browser"
    if not force_browser and info.get("has_app") and info.get("app_open"):
        url = str(info["app_open"])
        mode = "app"
    if not url:
        raise ValueError("没有可用的打开地址")
    _open_url(url)
    return {"ok": True, "platform": platform, "mode": mode, "url": url}


def _scan_platform(platform: str) -> dict[str, Any]:
    spec = _SPECS[platform]
    meta = _PLATFORMS[platform]
    browser_url = meta["publish_url"]
    scheme_hit = _first_registered(spec.get("schemes") or [])
    exe_hit = _first_existing_exe(spec.get("exe_paths") or [])
    has_app = bool(scheme_hit or exe_hit)
    detected_via = "none"
    if scheme_hit:
        detected_via = "protocol"
    elif exe_hit:
        detected_via = "exe"
    app_open = spec.get("app_uri") if has_app else ""
    mode = "app" if has_app else "browser"
    name = meta["name"]
    button_label = f"打开{name}客户端" if has_app else "浏览器打开发布页"
    return {
        "platform": platform,
        "platform_name": name,
        "has_app": has_app,
        "mode": mode,
        "detected_via": detected_via,
        "protocol": scheme_hit or "",
        "exe_path": exe_hit or "",
        "app_open": app_open or "",
        "browser_url": browser_url,
        "open_url": app_open if has_app else browser_url,
        "button_label": button_label,
    }


def _empty_launcher(platform: str) -> dict[str, Any]:
    meta = _PLATFORMS.get(platform, {})
    browser_url = meta.get("publish_url", "")
    name = meta.get("name", platform)
    return {
        "platform": platform,
        "platform_name": name,
        "has_app": False,
        "mode": "browser",
        "detected_via": "none",
        "protocol": "",
        "exe_path": "",
        "app_open": "",
        "browser_url": browser_url,
        "open_url": browser_url,
        "button_label": "浏览器打开发布页",
    }


def _first_registered(schemes: list[str]) -> str:
    for scheme in schemes:
        text = str(scheme or "").strip().lower().rstrip(":")
        if text and _protocol_registered(text):
            return text
    return ""


def _protocol_registered(scheme: str) -> bool:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme):
                return True
        except OSError:
            return False
    if sys.platform == "darwin":
        return Path(f"/Applications/{scheme}.app").exists()
    return False


def _expand_path(pattern: str) -> Path:
    mapping = {
        "{LOCALAPPDATA}": os.environ.get("LOCALAPPDATA", ""),
        "{PROGRAMFILES}": os.environ.get("PROGRAMFILES", ""),
        "{PROGRAMFILES(X86)}": os.environ.get("PROGRAMFILES(X86)", ""),
        "{HOME}": str(Path.home()),
    }
    text = pattern
    for key, value in mapping.items():
        text = text.replace(key, value)
    return Path(os.path.expandvars(text))


def _first_existing_exe(patterns: list[str]) -> str:
    for pattern in patterns:
        path = _expand_path(str(pattern))
        if path.is_file():
            return str(path)
    if sys.platform == "darwin":
        for pattern in patterns:
            name = Path(pattern).name.replace(".exe", ".app")
            candidate = Path("/Applications") / name
            if candidate.exists():
                return str(candidate)
    return ""


def _open_url(url: str) -> None:
    text = str(url or "").strip()
    if not text:
        raise ValueError("空地址")
    if sys.platform == "win32":
        os.startfile(text)  # noqa: S606 — intentional: OS hands off to registered app/browser
        return
    if sys.platform == "darwin" and text.endswith(".app"):
        os.spawnlp(os.P_NOWAIT, "open", "open", text)
        return
    webbrowser.open(text)