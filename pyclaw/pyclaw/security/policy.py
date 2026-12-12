"""安全策略：agent 能碰什么、能跑什么、什么时候必须停下问人。

这是把「玩具 agent」和「能放心放在家里的 agent」分开的关键一层。
OpenClaw 的安全模型（permission modes + exec approvals + 工具策略）值得认真学，
本项目实现其中三条最核心的规则：

    1. **路径越权**：workspace 模式下所有文件操作必须落在 workspace 内
       （解析 symlink 之后再判断，防止 `../../etc/passwd` 与软链绕过）。
    2. **命令白名单/黑名单**：允许免审批的只有明确列出的前缀；危险片段一律拒绝。
    3. **缺省拒绝**：需要审批但无人值守时，默认拒绝而不是默默执行。

三种模式（`security.mode`）：
    readonly   只读：禁止写文件、禁止 exec、禁止改 cron
    workspace  默认：文件读写限制在 workspace，exec 需审批（白名单除外）
    full       完全信任：不限制路径（仍受 denylist 与审批约束）
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Config

#: 在任何模式下都禁止写入的敏感文件名（避免 agent 把密钥写出去或被覆盖）
PROTECTED_NAMES = {".env", "id_rsa", "id_ed25519"}

#: 判定「命令里含 shell 元字符」的正则：有这些字符时，白名单前缀不再可信，
#: 因为 `echo hi; rm -rf /` 也能通过 "echo" 前缀匹配。
_SHELL_META_RE = re.compile(r"[;&|`$><\n]")


class PolicyViolation(PermissionError):
    """策略拒绝。带着给用户看的理由，Agent 会把它变成工具错误回灌给模型。"""


@dataclass(frozen=True)
class Decision:
    """一次策略判定结果。

    allowed=True, requires_approval=False  → 直接执行
    allowed=True, requires_approval=True   → 先走审批
    allowed=False                          → 拒绝，reason 说明原因
    """

    allowed: bool
    requires_approval: bool = False
    reason: str = ""

    # 创建允许执行的策略判定。
    @classmethod
    def allow(cls) -> "Decision":
        return cls(True, False, "")

    # 创建需要人工审批的策略判定。
    @classmethod
    def ask(cls, reason: str) -> "Decision":
        return cls(True, True, reason)

    # 创建拒绝执行的策略判定。
    @classmethod
    def deny(cls, reason: str) -> "Decision":
        return cls(False, False, reason)


class Policy:
    """策略中心。所有工具都必须经过它，而不是自己判断路径。"""

    # 读取工作区和工具执行策略。
    def __init__(self, config: Config):
        self.config = config
        self.mode = str(config.get("security.mode", "workspace")).lower()
        if self.mode not in ("readonly", "workspace", "full"):
            self.mode = "workspace"
        self.workspace = Path(config.workspace).expanduser().resolve()
        self.exec_enabled = bool(config.get("security.exec_enabled", True))
        self.exec_allowlist = [str(x) for x in config.get("security.exec_allowlist", [])]
        self.exec_denylist = [str(x) for x in config.get("security.exec_denylist", [])]
        self.allowed_tools = [str(x) for x in (config.get("security.allowed_tools", []) or [])]
        self.denied_tools = [str(x) for x in (config.get("security.denied_tools", []) or [])]
        self.max_read_bytes = int(config.get("security.max_read_bytes", 256 * 1024))
        self.max_write_bytes = int(config.get("security.max_write_bytes", 512 * 1024))

    # -- 工具级 -------------------------------------------------------------

    # 工具是否允许执行。
    def check_tool(self, name: str, *, read_only: bool = False, writes: bool = False) -> Decision:
        """工具是否允许执行。

        `read_only` / `writes` 由工具自己声明（见 tools/base.py），
        这样新增工具时不需要改策略代码。
        """
        if name in self.denied_tools:
            return Decision.deny(f"工具 {name} 已被配置禁用")
        if self.allowed_tools and name not in self.allowed_tools:
            return Decision.deny(f"工具 {name} 不在 allowed_tools 白名单中")
        if self.mode == "readonly":
            if writes:
                return Decision.deny("当前是只读模式（security.mode=readonly），禁止写操作")
            if name in ("exec", "cron_add", "cron_remove", "subagent"):
                return Decision.deny(f"当前是只读模式，禁止使用 {name}")
        return Decision.allow()

    # -- 路径级 -------------------------------------------------------------

    # 把用户/模型给的路径解析成绝对路径，并做越权检查。
    def resolve_path(self, raw: str, *, for_write: bool = False) -> Path:
        """把用户/模型给的路径解析成绝对路径，并做越权检查。

        规则：
            - 相对路径以 workspace 为基准（agent 的「家」）；
            - 解析后必须在 workspace 内（full 模式除外）；
            - 写操作不能落在系统目录、且不能是受保护文件名。
        """
        if raw is None or str(raw).strip() == "":
            raise PolicyViolation("路径不能为空")
        candidate = Path(str(raw)).expanduser()
        if not candidate.is_absolute():
            candidate = self.workspace / candidate
        # resolve() 会消解 `..` 与 symlink，必须先解析再比较
        resolved = candidate.resolve()

        if self.mode != "full":
            if not self._is_inside_workspace(resolved):
                raise PolicyViolation(
                    f"路径越界：{resolved} 不在工作区 {self.workspace} 内。"
                    "（安全策略 security.mode=workspace；如确需访问，请改配置或把文件放进工作区）"
                )

        if for_write:
            if resolved.name in PROTECTED_NAMES:
                raise PolicyViolation(f"拒绝写入受保护文件：{resolved.name}")
            if self.mode == "readonly":
                raise PolicyViolation("只读模式下禁止写入")
            # 系统目录黑名单（Windows / POSIX 都覆盖）
            for blocked in ("C:\\Windows", "C:\\Program Files", "/etc", "/usr", "/bin", "/sbin"):
                try:
                    if resolved == Path(blocked) or Path(blocked) in resolved.parents:
                        raise PolicyViolation(f"拒绝写入系统目录：{blocked}")
                except (OSError, ValueError):
                    continue
        return resolved

    # 检查解析后的路径是否位于工作区内。
    def _is_inside_workspace(self, path: Path) -> bool:
        try:
            return path == self.workspace or self.workspace in path.parents
        except (OSError, ValueError):  # 不同盘符在 Windows 上会这样
            return False

    # 把绝对路径转成 workspace 相对路径，用于展示（避免泄露主机路径）。
    def relative_to_workspace(self, path: Path) -> str:
        """把绝对路径转成 workspace 相对路径，用于展示（避免泄露主机路径）。"""
        try:
            return str(path.relative_to(self.workspace)).replace("\\", "/")
        except ValueError:
            return str(path)

    # -- 命令级 -------------------------------------------------------------

    # 判断一条 shell 命令能否执行。
    def check_exec(self, command: str) -> Decision:
        """判断一条 shell 命令能否执行。"""
        cmd = (command or "").strip()
        if not cmd:
            return Decision.deny("命令为空")
        if not self.exec_enabled:
            return Decision.deny("exec 已被配置禁用（security.exec_enabled=false）")
        lowered = cmd.lower()
        for bad in self.exec_denylist:
            if bad.lower() and bad.lower() in lowered:
                return Decision.deny(f"命令包含被禁止的片段：{bad}")

        has_meta = bool(_SHELL_META_RE.search(cmd))
        if not has_meta:
            for prefix in self.exec_allowlist:
                if prefix and lowered.startswith(prefix.lower()):
                    return Decision.allow()
        # 其余情况一律要审批；无人值守时由 ApprovalManager 拒绝
        reason = "命令不在白名单内" if not has_meta else "命令包含管道/重定向/变量等 shell 元字符"
        return Decision.ask(f"exec 需要审批（{reason}）：{cmd}")

    # 生成配置或对象的可读描述。
    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "workspace": str(self.workspace),
            "exec_enabled": self.exec_enabled,
            "exec_allowlist": self.exec_allowlist,
            "denied_tools": self.denied_tools,
        }


# 大小写不敏感的通配匹配，配置里写 `*.log` 之类时用。
def matches_any(value: str, patterns: list[str]) -> bool:
    """大小写不敏感的通配匹配，配置里写 `*.log` 之类时用。"""
    value = value.lower()
    return any(fnmatch.fnmatch(value, p.lower()) for p in patterns if p)
