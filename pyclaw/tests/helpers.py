"""测试辅助：每个测试用独立临时 home，互不污染。"""

from __future__ import annotations

import logging
import shutil
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from pyclaw.config import Config
from pyclaw.runtime import Runtime
from pyclaw.tools.base import ToolContext

#: 测试里故意制造错误（Provider 报错、cron 任务失败），日志会打印 traceback，
#: 干扰 unittest 输出。这里把 pyclaw 的日志压到 CRITICAL——测试断言的是行为，不是日志。
logging.getLogger("pyclaw").setLevel(logging.CRITICAL)

#: 测试临时目录放在仓库内，避免 Windows 沙箱拒绝写系统 Temp。
#: 注意：这里手写 mkdir 而不用 tempfile.mkdtemp —— 某些受限环境会给
#: mkdtemp 创建的子目录加保护性 ACL，导致后续写入被拒绝。
TEST_TMP_ROOT = Path(__file__).resolve().parent.parent / ".test-tmp"


# 创建测试用临时目录。
def make_temp_dir(prefix: str = "pyclaw-") -> Path:
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TEST_TMP_ROOT / f"{prefix}{uuid.uuid4().hex[:12]}"
    path.mkdir()
    return path


# 提供自动清理的临时目录上下文。
@contextmanager
def temp_dir(prefix: str = "pyclaw-") -> Iterator[Path]:
    path = make_temp_dir(prefix)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class TempHome:
    """创建一个临时 PYCLAW_HOME，并在测试结束时删除。"""

    # 准备测试配置和临时工作区。
    def __init__(self) -> None:
        self.path = make_temp_dir("home-")

    # 构造测试使用的配置。
    def config(self, **overrides: Any) -> Config:
        base: dict[str, Any] = {
            "agent": {"provider": "mock", "model": "mock-1", "max_steps": 6},
            "gateway": {"token": ""},
            "logging": {"level": "WARNING"},
        }
        merged = _deep_merge(base, overrides)
        return Config.load(home=self.path, overrides=merged)

    # 按测试配置构建运行时。
    def runtime(self, **overrides: Any) -> Runtime:
        return Runtime(self.config(**overrides), unattended=True)

    # 清理测试创建的资源。
    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


# 递归合并测试配置。
def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


# 构造一个可用的工具上下文（session 用默认主会话）。
def tool_context(runtime: Runtime) -> ToolContext:
    """构造一个可用的工具上下文（session 用默认主会话）。"""
    runtime.sessions.ensure_session(runtime.default_session)
    return ToolContext(
        config=runtime.config,
        policy=runtime.policy,
        approvals=runtime.approvals,
        bus=runtime.bus,
        workspace=runtime.config.workspace,
        session_key=runtime.default_session,
        agent=runtime.agent,
        services=runtime.agent.services,
        unattended=True,
    )
