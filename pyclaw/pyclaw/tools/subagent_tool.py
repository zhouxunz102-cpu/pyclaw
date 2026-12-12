"""子代理工具：把一个大任务「分包」出去。

为什么需要子代理？
    主会话的上下文很贵。如果为了调研 5 个网页，把 5 篇全文都读进主会话，
    上下文立刻被撑爆，而且后续对话全背着这些无关内容。
    子代理模式：派一个独立 agent 去调研，只把**结论**带回来。
    主会话的上下文因此保持干净——这是 OpenClaw sub-agents 的核心价值。

本实现的安全约束：
    - 最多两层（主 → 子），防止无限递归 spawn；
    - 子代理继承同一份 Policy（不能越权）；
    - 子代理有独立会话（可审计），且不含 subagent 工具。
"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult


class SubagentTool(Tool):
    name = "subagent"
    description = (
        "派生一个子代理去完成独立的子任务（调研、分析、写草稿），只返回最终结论。"
        "适合信息量大但只需结论的任务。不要在子任务里再派子代理。"
    )
    parameters = {
        "task": {"type": "string", "description": "交给子代理的完整任务描述（它看不到当前对话）"},
        "name": {"type": "string", "description": "子会话名，可空（自动生成）"},
    }
    required = ["task"]
    category = "agent"

    # 派生子代理执行任务并返回结论。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        agent = ctx.agent
        if agent is None or not hasattr(agent, "spawn_subagent"):
            return self.err("当前运行环境不支持子代理")
        task = str(args["task"]).strip()
        if len(task) < 5:
            return self.err("任务描述太短，子代理看不到当前对话，需要完整背景")
        try:
            reply = agent.spawn_subagent(task, name=str(args.get("name") or ""))
        except RuntimeError as exc:
            return self.err(str(exc))
        except Exception as exc:  # noqa: BLE001 - 子代理失败不应拖垮主循环
            return self.err(f"子代理执行失败：{type(exc).__name__}: {exc}")
        return self.ok(reply or "（子代理没有返回内容）", task=task[:200])
