"""系统提示词组装：agent 的「人格 + 规则 + 环境感知」。

为什么要单独一个文件，而不是在 loop 里拼字符串？
    因为系统提示词是一个 agent 最需要反复调优的东西。把它变成**纯函数**，
    就能单测（给定输入断言输出）、能 diff、能缓存（稳定前缀）。

组装顺序（也是 OpenClaw 的思路）：
    稳定内容在前，易变内容在后 —— 这样 prefix 缓存命中率最高：
        1. 基础身份与工作原则（代码内置，稳定）
        2. IDENTITY.md / SOUL.md / USER.md / AGENTS.md（用户文件，少变）
        3. 工具与安全说明（半稳定）
        4. 技能索引（半稳定）
        5. 运行时信息（时间、会话、平台 —— 每轮都变）
        6. 记忆召回（每轮都变）
        7. system_extra（用户追加）

一个常见错误是把「当前时间」放最前面：每次请求前缀都不同，缓存全失效。
"""

from __future__ import annotations

import platform
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import Config
from ..llm.llm_search import use_local_web_search
from ..util import read_text

#: 只读这些「人格文件」，顺序即拼接顺序
PERSONA_FILES = ("IDENTITY.md", "SOUL.md", "USER.md", "AGENTS.md")

BASE_PREAMBLE = """你是 {name}，一个运行在用户自己电脑上的个人 AI 助手。

## 工作方式
- 你能调用工具：读文件、改文件、跑命令、搜网页、记长期记忆、开子代理。
- **先看再做**：不确定文件内容就先读；不确定环境就先查，不要凭印象编造。
- 多步任务先在心里列计划，再逐步执行；每步都验证结果，别假设成功。
- 回答直接、具体。先给结论，再给细节。不确定就明说。
- 用中文回答（除非用户用其它语言提问，或代码/术语需要英文）。

## 关于工具
- 只在需要时调用工具，不要为了「显得勤奋」而调用。
- 工具返回错误时，读懂错误再调整；同一个错误不要重复三次。
- 工具输出可能被截断，需要更多内容时用参数分页，而不是猜测。

你不必假装自己是人类。你是这个工作区里的一双可靠的手。"""


# 组装完整的系统提示词。纯函数，便于测试与缓存。
def _image_gen_line(config: Config) -> str:
    priority = config.get("models.priority") or {}
    target = str(priority.get("image_gen") or "").strip()
    if not target:
        return ""
    for item in config.get("models.connections") or []:
        if isinstance(item, dict) and item.get("id") == target:
            name = str(item.get("name") or item.get("model") or target)
            provider = str(item.get("provider") or "")
            model = str(item.get("model") or "")
            return (
                f"- 默认生图/视频模型：{name}"
                f"（{provider} / {model}）。用户明确要求生成图片或视频时使用它。"
            )
    return ""


def build_system_prompt(
    config: Config,
    *,
    tool_names: list[str] | None = None,
    skills_index: str = "",
    memory_recall: str = "",
    session_key: str = "",
    channel: str = "cli",
    omitted_messages: int = 0,
    is_subagent: bool = False,
    route_hint: str = "",
) -> str:
    """组装完整的系统提示词。纯函数，便于测试与缓存。"""
    workspace = Path(config.workspace)
    sections: list[str] = []

    preamble = BASE_PREAMBLE.format(name=config.agent_name)
    if is_subagent:
        preamble += (
            "\n\n## 子代理模式\n"
            "你是被主代理派来执行**单个子任务**的。你看不到主对话，"
            "所以只依据任务描述工作；完成后用简洁的结论回复（不要寒暄）。"
        )
    sections.append(preamble)

    # 用户可编辑的人格/规则文件
    for filename in PERSONA_FILES:
        content = read_text(workspace / filename, default="").strip()
        if content:
            sections.append(f"# 来自 {filename}\n\n{content}")

    # 工具清单（名字而已，详细 schema 由 API 的 tools 字段提供）
    if tool_names:
        sections.append(
            "## 已加载工具\n"
            + "、".join(f"`{name}`" for name in tool_names)
            + "\n\n需要参数说明时参考每个工具的 schema；不要臆造不存在的工具。"
        )
    if not use_local_web_search(config):
        sections.append(
            "## 联网搜索\n"
            "实时检索由**当前大模型服务**在服务端执行（DeepSeek 声明 deepseek_web_search 等）。"
            "工具列表里不会出现 web_search；需要查时效性信息时应依赖模型联网，"
            "并在回答里给出可核实的完整 https 链接。"
        )
    sections.append(
        "## 表达风格\n"
        "像同事口述：短句、少层级，默认不要用「结论 / 需要撤回 / 一句话」式公关模板。"
        "没核实过的事实不要写具体日期或内幕；说不清就直说「公开信息里没有」。"
        "联网后正文里可用 [1][2] 标注出处，并在文末列出对应完整 https 链接。"
        "桌面客户端里请少用 Markdown 标题和加粗，以自然段落和「•」列表为主。"
    )

    # 安全边界说明：让模型知道「为什么会被拒绝」，减少无效重试
    sections.append(
        "## 安全边界\n"
        f"- 安全模式：{config.get('security.mode', 'workspace')}"
        f"（readonly=只读 / workspace=限制在工作区 / full=不限制）\n"
        f"- 工作区：{workspace}\n"
        "- 文件操作相对工作区解析；越界会被拒绝。\n"
        "- `exec` 不在白名单时需要人工审批；被拒绝就向用户解释，不要换写法绕过。\n"
        "- 不要把 .env、API Key、token 的内容写进回答或文件。"
    )

    if skills_index:
        sections.append(skills_index)

    if route_hint.strip():
        sections.append(route_hint.strip())

    # 运行时信息（易变，放后面）
    now = datetime.now().astimezone()
    runtime = [
        "## 运行时",
        f"- 当前时间：{now.strftime('%Y-%m-%d %H:%M:%S %Z')}（{now.tzinfo}）",
        f"- 平台：{platform.system()} {platform.release()} / Python {sys.version.split()[0]}",
        f"- shell：{'PowerShell/cmd（Windows）' if sys.platform.startswith('win') else '/bin/sh'}",
        f"- 会话：{session_key or '(未命名)'}",
        f"- 渠道：{channel}",
    ]
    if omitted_messages:
        runtime.append(f"- 注意：更早的 {omitted_messages} 条消息因上下文限制已被省略")
    image_gen = _image_gen_line(config)
    if image_gen:
        runtime.append(image_gen)
    sections.append("\n".join(runtime))

    if memory_recall:
        sections.append("## 长期记忆\n\n" + memory_recall)

    extra = str(config.get("agent.system_extra") or "").strip()
    if extra:
        sections.append("## 用户追加指令\n\n" + extra)

    return "\n\n".join(s.strip() for s in sections if s and s.strip()) + "\n"


# 供 /api/status 与 doctor 使用的运行时快照。
def describe_runtime() -> dict[str, Any]:
    """供 /api/status 与 doctor 使用的运行时快照。"""
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": str(Path.cwd()),
    }
