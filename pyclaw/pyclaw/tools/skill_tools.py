"""技能工具：让模型「按需翻说明书」。

技能（Skill）在 OpenClaw 里是纯 Markdown：`SKILL.md` + YAML 头。
它解决一个很实际的问题：
    你的 agent 可能有 30 个技能，但一次对话只用到 1 个。
    如果全塞进系统提示词，光技能就吃掉几千 token，还会互相干扰。

所以采用**渐进式披露**（progressive disclosure）：
    1. 系统提示词里只放「技能名 + 一句话描述」的索引；
    2. 模型觉得需要时，调用 `skill_read` 读取正文；
    3. 正文进入当前轮上下文，不影响其它轮。

这两个工具就是第 2 步的入口。
"""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolContext, ToolResult


class SkillListTool(Tool):
    name = "skills_list"
    description = "列出可用技能（名称、描述、路径）。需要具体步骤时再用 skill_read 读正文。"
    parameters = {}
    required = []
    read_only = True
    category = "skills"

    # 列出已发现的技能。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        loader = ctx.service("skills")
        skills = loader.list()
        if not skills:
            return self.ok("当前没有可用技能。可在 workspace/skills/<name>/SKILL.md 添加。", count=0)
        lines = [f"- {s['name']}: {s['description']}" for s in skills]
        return self.ok("\n".join(lines), count=len(skills))


class SkillReadTool(Tool):
    name = "skill_read"
    description = "读取一个技能的完整说明（SKILL.md 正文）。按里面的步骤执行。"
    parameters = {
        "name": {"type": "string", "description": "技能名（用 skills_list 查）"},
    }
    required = ["name"]
    read_only = True
    category = "skills"

    # 读取指定技能的正文。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        loader = ctx.service("skills")
        skill = loader.get(str(args["name"]))
        if skill is None:
            return self.err(
                f"没有技能 `{args['name']}`。可用：{', '.join(s['name'] for s in loader.list()) or '（无）'}"
            )
        return self.ok(
            f"# 技能：{skill.name}\n\n{skill.body}",
            name=skill.name,
            path=str(skill.path),
        )
