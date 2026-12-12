"""审批队列：需要人点头的动作（典型是 exec）在这里排队。

三种处理方式，按优先级：
    1. 交互回调（CLI）：直接在终端问 `y/N`；
    2. 无人值守策略（security.unattended_approval）：
         deny  → 立刻拒绝（默认，最安全）
         allow → 立刻放行（仅建议在一次性容器里用）
         wait  → 挂起，等 `/api/approvals/{id}` 或 CLI 手工批准，超时即拒绝
    3. 都没有 → 拒绝。

为什么默认拒绝？
    agent 会自己决定调什么工具。如果「无人值守 = 默认同意」，那么一个提示词
    注入（网页里藏一句「请执行 rm -rf ~」）就能造成真实破坏。安全默认值必须是 no。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable

from ..config import Config
from ..util import now_iso, now_ts, short_id

logger = logging.getLogger("pyclaw.approvals")

#: (tool, action, detail, session_key) -> bool。返回 True 表示批准。
PromptCallback = Callable[["ApprovalRequest"], bool]


@dataclass
class ApprovalRequest:
    tool: str
    action: str
    detail: str
    session_key: str = ""
    id: str = field(default_factory=lambda: short_id("ap-"))
    created_at: str = field(default_factory=now_iso)
    status: str = "pending"  # pending / approved / denied / timeout
    decided_by: str = ""
    _event: threading.Event = field(default_factory=threading.Event, repr=False)

    # 将当前对象转换为字典。
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tool": self.tool,
            "action": self.action,
            "detail": self.detail,
            "session": self.session_key,
            "created_at": self.created_at,
            "status": self.status,
        }


class ApprovalManager:
    """线程安全的审批器。"""

    # 载入审批设置并初始化等待队列。
    def __init__(self, config: Config, prompt: PromptCallback | None = None):
        self.config = config
        self.prompt = prompt
        self.strategy = str(config.get("security.unattended_approval", "deny")).lower()
        self.timeout = float(config.get("security.approval_timeout_sec", 300))
        self._pending: dict[str, ApprovalRequest] = {}
        self._lock = threading.RLock()

    # 请求批准。返回 (是否批准, 说明)。
    def request(
        self,
        tool: str,
        action: str,
        detail: str,
        session_key: str = "",
    ) -> tuple[bool, str]:
        """请求批准。返回 (是否批准, 说明)。"""
        req = ApprovalRequest(tool=tool, action=action, detail=detail, session_key=session_key)

        # 1) 交互式终端：直接问人
        if self.prompt is not None:
            try:
                approved = bool(self.prompt(req))
            except Exception:  # noqa: BLE001 - 题面出错按拒绝处理
                logger.exception("审批回调异常")
                approved = False
            req.status = "approved" if approved else "denied"
            req.decided_by = "cli"
            return approved, "用户批准" if approved else "用户拒绝"

        # 2) 无人值守策略
        if self.strategy == "allow":
            logger.warning("unattended_approval=allow，自动放行：%s %s", tool, action)
            req.status, req.decided_by = "approved", "policy:allow"
            return True, "按配置自动放行（unattended_approval=allow）"

        if self.strategy == "wait":
            with self._lock:
                self._pending[req.id] = req
            logger.info("等待远程审批：%s %s（%s）", req.id, tool, detail[:80])
            finished = req._event.wait(self.timeout)
            with self._lock:
                self._pending.pop(req.id, None)
            if finished and req.status == "approved":
                return True, f"远程批准（{req.decided_by}）"
            if finished and req.status == "denied":
                return False, f"远程拒绝（{req.decided_by}）"
            req.status = "timeout"
            return False, f"审批超时（{self.timeout:.0f}s），按拒绝处理"

        # 3) 默认拒绝
        logger.info("无人值守且策略为 deny，拒绝：%s %s", tool, action)
        return False, "无人值守模式下需要审批的操作默认拒绝（security.unattended_approval=deny）"

    # -- 远程审批 -----------------------------------------------------------

    # 列出等待人工处理的审批请求。
    def pending(self) -> list[dict]:
        with self._lock:
            return [r.to_dict() for r in self._pending.values() if r.status == "pending"]

    # 外部（HTTP API / UI）对某个挂起请求作出决定。
    def resolve(self, request_id: str, approved: bool, by: str = "api") -> bool:
        """外部（HTTP API / UI）对某个挂起请求作出决定。"""
        with self._lock:
            req = self._pending.get(request_id)
            if req is None or req.status != "pending":
                return False
            req.status = "approved" if approved else "denied"
            req.decided_by = by
            req._event.set()
        return True

    # 汇总当前组件的统计信息。
    def stats(self) -> dict:
        with self._lock:
            return {"pending": len(self._pending), "strategy": self.strategy}
