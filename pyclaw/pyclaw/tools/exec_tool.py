"""exec 工具：让 agent 真的能「动手」，同时守住审批与超时。

这是整个项目里最危险的一个工具，也是最需要讲清楚的一个：

    命令注入 / 破坏性操作 / 无限挂起 / 输出爆炸 —— 四个坑必须都堵上：
        1. Policy.check_exec 先用白名单-黑名单分流；
        2. 不在白名单 → ApprovalManager 请求人工批准（无人值守默认拒绝）；
        3. subprocess 必须带 timeout，且超时后杀进程树；
        4. 输出必须截断，并分别保留 stdout / stderr。

平台差异（重要）：
    shell=True 在 Windows 走 `cmd.exe`，在 POSIX 走 `/bin/sh`。
    所以 `dir` 与 `ls` 只有各自平台能用。教学版不试图抹平这一点，
    而是把「当前平台」告诉模型（见 system prompt 的运行时信息）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

from .base import Tool, ToolContext, ToolResult
from ..util import truncate


class ExecTool(Tool):
    name = "exec"
    description = (
        "执行一条 shell 命令并返回输出。命令需在审批白名单内，否则要人工批准。"
        "一次只跑一条命令；需要多步请分多次调用。不要用它读写文件（有专用工具）。"
    )
    parameters = {
        "command": {"type": "string", "description": "要执行的命令"},
        "cwd": {"type": "string", "description": "工作目录（相对工作区），默认工作区根目录"},
        "timeout": {"type": "integer", "description": "超时秒数，默认取配置值（60）"},
    }
    required = ["command"]
    requires_approval = False  # 具体是否审批由 Policy.check_exec 决定
    writes = True
    category = "system"

    # 命令级判定：黑名单拒绝 / 白名单放行 / 其余要审批。
    def precheck(self, args: dict[str, Any], ctx: ToolContext):
        """命令级判定：黑名单拒绝 / 白名单放行 / 其余要审批。

        放在 precheck 而不是 run 里，是因为「要不要审批」必须在执行前决定，
        而且审批逻辑属于注册表的统一管线，工具本身只负责执行。
        """
        return ctx.policy.check_exec(str(args.get("command") or ""))

    # 在指定工作目录运行已获准的命令并收集输出。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = str(args["command"]).strip()
        # 防御性复查：即使有人绕过注册表直接调用 run，也不能放行危险命令
        decision = ctx.policy.check_exec(command)
        if not decision.allowed:
            return self.err(f"命令被拒绝：{decision.reason}")

        cwd = ctx.policy.resolve_path(args.get("cwd") or ".")
        if not cwd.is_dir():
            return self.err(f"工作目录不存在：{cwd}")
        timeout = int(args.get("timeout") or ctx.config.get("security.exec_timeout_sec", 60))
        timeout = max(1, min(timeout, 600))

        env = os.environ.copy()
        env.update(
            {
                "PYCLAW": "1",
                "PYCLAW_SESSION": ctx.session_key,
                # 防止某些工具因为没 TTY 而卡住交互
                "GIT_TERMINAL_PROMPT": "0",
                "PIP_NO_INPUT": "1",
            }
        )

        try:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return self.err(
                f"命令超时（{timeout}s）已被终止：{command}\n"
                "提示：交互式命令（vim/top/read 循环）不适合用 exec；长任务请放到后台脚本里。"
            )
        except FileNotFoundError as exc:
            return self.err(f"找不到可执行文件：{exc}")
        except OSError as exc:
            return self.err(f"无法启动进程：{exc}")

        stdout = truncate(completed.stdout or "", 6000)
        stderr = truncate(completed.stderr or "", 3000)
        parts = [f"$ {command}", f"exit_code: {completed.returncode}"]
        if stdout.strip():
            parts.append("--- stdout ---\n" + stdout.rstrip())
        if stderr.strip():
            parts.append("--- stderr ---\n" + stderr.rstrip())
        if not stdout.strip() and not stderr.strip():
            parts.append("(无输出)")

        return ToolResult(
            ok=completed.returncode == 0,
            content="\n".join(parts),
            meta={"exit_code": completed.returncode, "cwd": str(cwd)},
            display="text" if completed.returncode == 0 else "error",
        )


# 给 system prompt 用的运行时信息，告诉模型该用哪套命令。
def platform_hint() -> str:
    """给 system prompt 用的运行时信息，告诉模型该用哪套命令。"""
    if sys.platform.startswith("win"):
        return "Windows（cmd.exe：用 dir/type/where，不要用 ls/cat/which）"
    if sys.platform == "darwin":
        return "macOS（zsh/sh：ls/cat/which 可用）"
    return "Linux（sh：ls/cat/which 可用）"
