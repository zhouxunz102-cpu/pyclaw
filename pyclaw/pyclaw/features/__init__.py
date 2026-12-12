"""可插拔功能模块：工具注册与网关路由按域拆分。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from ..config import Config

# 功能 ID → 配置键（features.<id>，默认 true）
FEATURE_KEYS = {
    "core": "features.core",
    "publish": "features.publish",
    "orders": "features.orders",
    "automation": "features.automation",
    "skills": "features.skills",
    "webchat": "features.webchat",
    "team": "features.team",
}


def webchat_enabled(config: Config) -> bool:
    return feature_enabled(config, "webchat", default=False)


def team_enabled(config: Config) -> bool:
    return feature_enabled(config, "team", default=False)


def feature_enabled(config: Config, feature_id: str, *, default: bool = True) -> bool:
    key = FEATURE_KEYS.get(feature_id, f"features.{feature_id}")
    return bool(config.get(key, default))


@dataclass(frozen=True)
class FeatureModule:
    """一个业务域：可选工具列表 + 可选 HTTP 派发。"""

    id: str
    register_tools: Callable[[Any, Any, Config], Iterable[Any]] | None = None
    # (handler, method, path, segments, query) -> True 表示已处理
    dispatch_http: Callable[..., bool] | None = None


_REGISTRY: list[FeatureModule] = []


def register_module(module: FeatureModule) -> None:
    _REGISTRY.append(module)


def iter_modules() -> list[FeatureModule]:
    return list(_REGISTRY)


def enabled_modules(config: Config) -> list[FeatureModule]:
    return [m for m in _REGISTRY if feature_enabled(config, m.id)]


def load_builtin_modules() -> None:
    """幂等加载内置功能模块定义。"""
    if _REGISTRY:
        return
    from . import automation as automation_mod
    from . import core as core_mod
    from . import orders as orders_mod
    from . import publish as publish_mod
    from . import skills as skills_mod

    for mod in (core_mod, publish_mod, orders_mod, automation_mod, skills_mod):
        register_module(mod.MODULE)


def collect_tools(config: Config, policy: Any, bus: Any | None) -> list[Any]:
    load_builtin_modules()
    tools: list[Tool] = []
    for module in enabled_modules(config):
        if module.register_tools:
            tools.extend(module.register_tools(policy, bus, config))
    return tools