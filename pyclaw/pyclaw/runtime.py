"""Runtime：把所有部件组装成一个「可运行的助手」。

这是依赖注入的汇合点，也是你读代码时最该先看的一页（第 2 个该看 loop.py）：

    Config ──► Policy / Approvals（安全）
       │
       ├──► SessionStore ─┐
       ├──► MemoryStore ──┼──► Agent（provider + tools + skills）
       ├──► SkillLoader ──┘
       ├──► ToolRegistry ─┘
       │
       └──► CronScheduler ──► agent.run()  （到点把 prompt 当用户消息喂进来）

为什么要一个 Runtime 而不是一堆全局变量？
    - CLI 与 Gateway 复用同一套装配逻辑；
    - 测试时可以传入临时 home、mock provider、自动批准的 approvals；
    - 后台资源（cron 线程）有明确的 start/stop 生命周期。
"""

from __future__ import annotations

import logging
import logging
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .agent.loop import Agent
from .agent.prompt import describe_runtime
from .agent.session import SessionStore, make_session_key
from .automation.cron import CronScheduler
from .bootstrap import initialize
from .config import Config
from .events import EventBus
from .hooks import load_hooks
from .llm import build_provider
from .llm.catalog import ModelCatalog, ModelUsage
from .memory.store import MemoryStore
from .security import ApprovalManager, Policy
from .skills.loader import SkillLoader
from .tools import Tool, ToolRegistry, build_registry
from .util import ensure_dir, now_iso

logger = logging.getLogger("pyclaw.runtime")

#: CLI 交互审批的回调签名：(request) -> bool
ApprovalPrompt = Callable[[Any], bool]


class Runtime:
    """一个进程内的完整助手实例。"""

    # 装配会话、模型、工具和后台服务。
    def __init__(
        self,
        config: Config,
        *,
        approval_prompt: ApprovalPrompt | None = None,
        unattended: bool = True,
        auto_bootstrap: bool = True,
        usage_scope_home: Path | None = None,
    ):
        self.config = config
        self.started_at = now_iso()
        self.unattended = unattended

        if auto_bootstrap:
            # 缺工作区时自动补，避免用户第一次运行就遇到「文件不存在」
            ensure_dir(config.workspace)
            if not (config.workspace / "SOUL.md").exists():
                initialize(config)

        self.bus = EventBus()
        self.sessions = SessionStore(config.paths.db)
        self.memory = MemoryStore(config.paths.db, config.workspace / "MEMORY.md")
        self.policy = Policy(config)
        self.approvals = ApprovalManager(config, prompt=approval_prompt)

        skill_dirs: list[Path] = [config.paths.skills]
        for extra in config.get("skills.extra_dirs", []) or []:
            path = Path(str(extra)).expanduser()
            skill_dirs.append(path if path.is_absolute() else config.workspace / path)
        self.skills = SkillLoader(skill_dirs).discover()
        bundled = Path(__file__).resolve().parent / "bundled_skills"
        if bundled.is_dir():
            self.skills.merge_missing(SkillLoader([bundled]).discover())

        self.registry = build_registry(config, self.policy, self.bus)
        self.provider = build_provider(config)
        self.models = ModelCatalog(config)
        self.model_usage = ModelUsage((usage_scope_home or config.home) / "model-usage.db")
        self.agent = Agent(
            config=config,
            sessions=self.sessions,
            provider=self.provider,
            registry=self.registry,
            skills=self.skills,
            memory=self.memory,
            policy=self.policy,
            approvals=self.approvals,
            bus=self.bus,
            name=config.agent_id,
        )

        from .publish.note_tracking import NoteTracking

        self.note_tracking = NoteTracking(config.paths.home)
        self.cron = CronScheduler(
            config.paths.db,
            runner=self._cron_runner,
            bus=self.bus,
            check_interval=float(config.get("cron.check_interval_sec", 20)),
        )
        # 工具通过 ctx.service("cron") 拿到调度器；这里用同一 dict 引用挂上去
        self.agent.services["cron"] = self.cron
        self.agent.services["runtime"] = self

        self.hooks = load_hooks(config.home, self.bus, config)

    # -- 运行 ---------------------------------------------------------------

    # 返回默认对话会话的键。
    @property
    def default_session(self) -> str:
        return make_session_key(self.config.agent_id, "main")

    # 转调 Agent，顺便把「无人值守」的默认值补上。
    def chat(
        self,
        text: str,
        *,
        session_key: str | None = None,
        channel: str = "cli",
        on_event: Callable | None = None,
        abort=None,
        stream: bool = True,
        unattended: bool | None = None,
        request_context: str = "",
        request_sources: list[dict] | None = None,
        model_id: str = "default",
        reasoning_effort: str = "",
        read_tools: list[Tool] | None = None,
        images: list[str] | None = None,
    ):
        """转调 Agent，顺便把「无人值守」的默认值补上。"""
        request_registry = None
        if read_tools:
            request_registry = ToolRegistry(self.policy, self.bus)
            knowledge_search = self.registry.get("knowledge_search")
            if knowledge_search is not None:
                request_registry.register(knowledge_search)
            request_registry.register_all(read_tools)
        result = self.agent.run(
            session_key or self.default_session,
            text,
            channel=channel,
            unattended=self.unattended if unattended is None else unattended,
            on_event=on_event,
            abort=abort,
            stream=stream,
            request_context=request_context,
            request_sources=request_sources,
            provider=self.models.provider(model_id, self.provider, reasoning_effort),
            request_registry=request_registry,
            images=images,
        )
        try:
            self.model_usage.record(self.models.get(model_id), result)
        except sqlite3.Error:
            logging.getLogger("pyclaw.runtime").exception("记录模型用量失败")
        return result

    # 在指定会话中执行定时任务提示词。
    def _cron_runner(self, prompt: str, session_key: str) -> str:
        result = self.chat(
            prompt,
            session_key=session_key,
            channel="cron",
            unattended=True,
            stream=False,
        )
        if result.error:
            raise RuntimeError(result.error)
        return result.reply

    # -- 生命周期 -----------------------------------------------------------

    # 启动后台服务（cron）。Gateway 与 `pyclaw run` 会调用。
    def start_background(self) -> None:
        """启动后台服务（cron）。Gateway 与 `pyclaw run` 会调用。"""
        if self.config.get("cron.enabled", True):
            self.cron.start()
        if self.note_tracking.port:
            self.note_tracking.start()

    # 停止运行时的定时任务调度器。
    def stop(self) -> None:
        self.note_tracking.stop()
        self.cron.stop()

    # -- 状态 ---------------------------------------------------------------

    # 汇总当前组件的运行状态。
    def status(self) -> dict[str, Any]:
        session_stats = self.sessions.stats()
        return {
            "agent": self.agent.status(),
            "provider": {
                "name": self.config.provider_name,
                "model": self.provider.model,
                "type": type(self.provider).__name__,
                "stream": self.provider.supports_stream,
            },
            "security": self.policy.describe(),
            "approvals": self.approvals.stats(),
            "memory": self.memory.stats(),
            "skills": self.skills.stats(),
            "sessions": session_stats,
            "cron": {"jobs": len(self.cron.list()), "running": self.cron.running},
            "hooks": self.hooks,
            "events": dict(self.bus.counts),
            "runtime": describe_runtime(),
            "started_at": self.started_at,
            "workspace": str(self.config.workspace),
        }
