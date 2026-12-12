"""Hook 加载器：不修改主程序，就能在关键事件上挂逻辑。

约定：`<home>/hooks/*.py` 里每个文件暴露一个 `register(bus, ctx)` 函数。
启动时被 import，`ctx` 提供 config / bus / logger。典型用途：

    - 把事件写到自己的日志系统 / 通知渠道
    - 统计 token 消耗、工具成功率
    - 在 `tool.before` 时做额外的策略拦截（例如禁止访问某个域名）
    - 在 `run.end` 时把摘要发到飞书/钉钉

安全性：hook 是本地任意 Python 代码，等价于用户自己写的插件——
只加载你信任的目录。这也是 OpenClaw 对插件信任模型反复强调的点。
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .events import EventBus

logger = logging.getLogger("pyclaw.hooks")


@dataclass
class HookContext:
    """传给 register() 的上下文，避免 hook 直接摸私有属性。"""

    config: Config
    bus: EventBus
    logger: logging.Logger


# 加载 `<home>/hooks/*.py`，返回成功加载的文件名列表。
def load_hooks(home: str | Path, bus: EventBus, config: Config) -> list[str]:
    """加载 `<home>/hooks/*.py`，返回成功加载的文件名列表。"""
    hook_dir = Path(home) / "hooks"
    loaded: list[str] = []
    if not hook_dir.is_dir():
        return loaded
    ctx = HookContext(config=config, bus=bus, logger=logging.getLogger("pyclaw.hooks.user"))
    for path in sorted(hook_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module_name = f"pyclaw_hook_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise ImportError("无法创建模块 spec")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            register = getattr(module, "register", None)
            if not callable(register):
                raise AttributeError("缺少 register(bus, ctx) 函数")
            register(bus, ctx)
            loaded.append(path.name)
            logger.info("已加载 hook：%s", path.name)
        except Exception:  # noqa: BLE001 - 单个 hook 失败不影响主程序
            logger.exception("加载 hook 失败：%s", path.name)
    return loaded
