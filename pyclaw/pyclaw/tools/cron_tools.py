"""定时任务工具：把「以后每天早上帮我总结一次」变成可执行的 job。

OpenClaw 的 automations（cron jobs）支持丰富的调度与投递策略；
教学版只保留最小闭环：
    一条 5 段 cron 表达式 + 一段 prompt + 投递到哪个会话。

真正执行由 `automation/cron.py` 里的调度线程负责：
它每隔 N 秒醒来，检查 next_run，到点就把 prompt 当成一条用户消息喂给 Agent，
并把回复写回目标会话（这样你能在会话历史里看到定时任务的结果）。
"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult


class CronAddTool(Tool):
    name = "cron_add"
    description = (
        "创建一个定时任务。cron 是 5 段表达式（分 时 日 月 周），例如 `0 9 * * *` 表示每天 9:00。"
        "prompt 是到点后发给 agent 的指令。"
    )
    parameters = {
        "cron": {"type": "string", "description": "5 段 cron 表达式，如 `*/30 * * * *`"},
        "prompt": {"type": "string", "description": "到点后要 agent 执行的指令"},
        "name": {"type": "string", "description": "任务名，便于识别，可空"},
        "session": {"type": "string", "description": "结果投递到哪个会话 key，留空表示当前会话"},
    }
    required = ["cron", "prompt"]
    writes = True
    requires_approval = True
    category = "automation"

    # 为助手创建定时任务。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        scheduler = ctx.service("cron")
        try:
            job = scheduler.add(
                cron=str(args["cron"]),
                prompt=str(args["prompt"]),
                name=str(args.get("name") or ""),
                session_key=str(args.get("session") or ctx.session_key),
            )
        except ValueError as exc:
            return self.err(f"{exc}")
        return self.ok(
            f"已创建定时任务 {job['id']}（{job['cron']}，下次执行 {job['next_run']}）",
            job=job,
        )


class CronListTool(Tool):
    name = "cron_list"
    description = "列出所有定时任务及其下次执行时间。"
    parameters = {}
    required = []
    read_only = True
    category = "automation"

    # 列出已配置的定时任务。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        jobs = ctx.service("cron").list()
        if not jobs:
            return self.ok("没有定时任务。", count=0)
        lines = []
        for job in jobs:
            status = "启用" if job["enabled"] else "暂停"
            lines.append(
                f"- {job['id']} [{status}] `{job['cron']}` {job['name'] or '(未命名)'}\n"
                f"  下次：{job.get('next_run') or '-'}；上次：{job.get('last_run') or '-'}"
                f"（{job.get('last_status') or '-'}）\n  prompt: {job['prompt'][:80]}"
            )
        return self.ok("\n".join(lines), count=len(jobs))


class CronRemoveTool(Tool):
    name = "cron_remove"
    description = "删除一个定时任务。"
    parameters = {
        "id": {"type": "string", "description": "任务 id（用 cron_list 查）"},
    }
    required = ["id"]
    writes = True
    requires_approval = True
    category = "automation"

    # 按标识删除定时任务。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        removed = ctx.service("cron").remove(str(args["id"]))
        if not removed:
            return self.err(f"没有这个任务：{args['id']}")
        return self.ok(f"已删除任务 {args['id']}")
