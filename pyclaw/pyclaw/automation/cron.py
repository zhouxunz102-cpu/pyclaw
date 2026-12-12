"""定时任务：让 agent 在你睡觉时也能干活。

组成：
    1. `CronExpr`    —— 5 段 cron 表达式的解析与匹配（纯函数，好测试）
    2. `CronScheduler` —— SQLite 持久化 + 后台线程 + 到点触发

cron 表达式（标准 5 段，本地时区）：
    ┌───────── 分钟 0-59
    │ ┌─────── 小时 0-23
    │ │ ┌───── 日 1-31
    │ │ │ ┌─── 月 1-12（或 jan-dec）
    │ │ │ │ ┌─ 星期 0-7（0 和 7 都是周日，或 sun-sat）
    │ │ │ │ │
    * * * * *
支持：`*`、`5`、`1-5`、`*/15`、`0-30/10`、逗号列表 `1,15,30`。

为什么自己写解析器？
    第三方 `croniter` 很好，但「零依赖」是本项目的卖点；而且 cron 语义不复杂，
    自己实现一遍能彻底搞懂「日/星期同时限制时是 OR」这种坑。

安全提醒：定时任务的 prompt 会在无人值守下运行（exec 需要审批时按 deny 处理），
所以不要把「需要人确认才能做的事」塞进 cron。
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..events import EventBus
from ..util import ensure_dir, now_iso, short_id

logger = logging.getLogger("pyclaw.cron")

#: 名字映射：cron 里写 `mon` 比写 `1` 可读
MONTH_NAMES = {
    name: i + 1
    for i, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
WEEKDAY_NAMES = {
    name: i % 7
    for i, name in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"])
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cron_jobs (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    cron        TEXT NOT NULL,
    prompt      TEXT NOT NULL,
    session_key TEXT NOT NULL,
    channel     TEXT NOT NULL DEFAULT 'cron',
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    last_run    TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    next_run    TEXT NOT NULL DEFAULT ''
);
"""


class CronExpr:
    """一条解析后的 cron 表达式。"""

    __slots__ = ("expression", "minutes", "hours", "days", "months", "weekdays",
                 "day_wildcard", "weekday_wildcard",
                 "_min_wild", "_hour_wild", "_month_wild")

    # 解析定时表达式并保存各字段的匹配规则。
    def __init__(self, expression: str):
        self.expression = expression
        fields = expression.split()
        if len(fields) != 5:
            raise ValueError(
                f"cron 需要 5 段（分 时 日 月 周），收到 {len(fields)} 段：{expression!r}"
            )
        self.minutes, self._min_wild = _parse_field(fields[0], 0, 59, None)
        self.hours, self._hour_wild = _parse_field(fields[1], 0, 23, None)
        self.days, self.day_wildcard = _parse_field(fields[2], 1, 31, None)
        self.months, self._month_wild = _parse_field(fields[3], 1, 12, MONTH_NAMES)
        self.weekdays, self.weekday_wildcard = _parse_field(fields[4], 0, 7, WEEKDAY_NAMES)
        # 7 与 0 等价（都是周日）
        if 7 in self.weekdays:
            self.weekdays.discard(7)
            self.weekdays.add(0)

    # 判断某个时刻是否命中。星期与日期的组合遵循标准 cron 语义。
    def matches(self, dt: datetime) -> bool:
        """判断某个时刻是否命中。星期与日期的组合遵循标准 cron 语义。"""
        if dt.minute not in self.minutes or dt.hour not in self.hours:
            return False
        if dt.month not in self.months:
            return False
        cron_weekday = (dt.weekday() + 1) % 7  # Python: 周一=0；cron: 周日=0
        day_ok = dt.day in self.days
        weekday_ok = cron_weekday in self.weekdays
        # 关键细节：两个字段都不是 * 时，标准 cron 用 OR；否则用 AND
        if not self.day_wildcard and not self.weekday_wildcard:
            return day_ok or weekday_ok
        return day_ok and weekday_ok

    # 求严格晚于 start 的下一个命中时刻（本地时间，秒清零）。
    def next_after(self, start: datetime) -> datetime:
        """求严格晚于 start 的下一个命中时刻（本地时间，秒清零）。

        逐分钟暴力搜索对 1 年内的表达式够快；但「每年 1 月 1 日」这种表达式
        要扫 50 万次。所以先按月/日/时/分逐级跳过，平均几十次比较就出结果。
        """
        moment = (start + timedelta(minutes=1)).replace(second=0, microsecond=0)
        limit = moment + timedelta(days=366 * 2)
        while moment < limit:
            if moment.month not in self.months:
                # 跳到下个月 1 日 00:00
                if moment.month == 12:
                    moment = moment.replace(year=moment.year + 1, month=1, day=1, hour=0, minute=0)
                else:
                    moment = moment.replace(month=moment.month + 1, day=1, hour=0, minute=0)
                continue
            if not self._day_matches(moment):
                moment = (moment + timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if moment.hour not in self.hours:
                moment = (moment + timedelta(hours=1)).replace(minute=0)
                continue
            if moment.minute not in self.minutes:
                moment = moment + timedelta(minutes=1)
                continue
            return moment
        raise ValueError(f"在未来两年内找不到执行时间：{self.expression}")

    # 判断指定日期是否符合日期和星期规则。
    def _day_matches(self, moment: datetime) -> bool:
        day_ok = moment.day in self.days
        cron_weekday = (moment.weekday() + 1) % 7
        weekday_ok = cron_weekday in self.weekdays
        if not self.day_wildcard and not self.weekday_wildcard:
            return day_ok or weekday_ok
        return day_ok and weekday_ok

    # 生成配置或对象的可读描述。
    def describe(self) -> str:
        # 格式化定时规则字段。
        def fmt(values: set[int], names: dict[str, int] | None = None) -> str:
            if visible := sorted(values):
                return ",".join(str(v) for v in visible[:6]) + ("…" if len(visible) > 6 else "")
            return ""

        return (
            f"分[{fmt(self.minutes)}] 时[{fmt(self.hours)}] "
            f"日[{fmt(self.days)}] 月[{fmt(self.months)}] 周[{fmt(self.weekdays)}]"
        )


# 解析单个字段，返回 (取值集合, 是否为通配符)。
def _parse_field(
    text: str, low: int, high: int, names: dict[str, int] | None
) -> tuple[set[int], bool]:
    """解析单个字段，返回 (取值集合, 是否为通配符)。"""
    text = text.strip().lower()
    if not text:
        raise ValueError("cron 字段为空")
    wildcard = text in ("*", "*/1")
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, _, step_text = part.partition("/")
            try:
                step = int(step_text)
            except ValueError as exc:
                raise ValueError(f"步长不是整数：{step_text!r}") from exc
            if step <= 0:
                raise ValueError("步长必须 > 0")
        if part in ("*", ""):
            start, end = low, high
        elif "-" in part:
            a, _, b = part.partition("-")
            start, end = _to_int(a, names), _to_int(b, names)
        else:
            start = end = _to_int(part, names)
        if start > end:
            # 支持 `fri-mon` 这种跨周写法
            rng = list(range(start, high + 1)) + list(range(low, end + 1))
        else:
            rng = list(range(start, end + 1))
        values.update(v for i, v in enumerate(rng) if i % step == 0)
        if any(v < low or v > high for v in values):
            raise ValueError(f"取值超出范围 {low}-{high}：{text}")
    if not values:
        raise ValueError(f"cron 字段没有有效值：{text}")
    return values, wildcard


# 将数字或命名别名转换为整数。
def _to_int(token: str, names: dict[str, int] | None) -> int:
    token = token.strip()
    if names and token in names:
        return names[token]
    try:
        return int(token)
    except ValueError as exc:
        raise ValueError(f"无法识别的 cron 取值：{token!r}") from exc


@dataclass
class CronJob:
    id: str
    name: str
    cron: str
    prompt: str
    session_key: str
    channel: str = "cron"
    enabled: bool = True
    created_at: str = ""
    last_run: str = ""
    last_status: str = ""
    next_run: str = ""

    # 将当前对象转换为字典。
    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "cron": self.cron,
            "prompt": self.prompt,
            "session": self.session_key,
            "channel": self.channel,
            "enabled": self.enabled,
            "created_at": self.created_at,
            "last_run": self.last_run,
            "last_status": self.last_status,
            "next_run": self.next_run,
        }


class CronScheduler:
    """SQLite 持久化的 cron 调度器。

    runner 的签名是 `(prompt, session_key) -> str`，返回执行结果摘要。
    这样调度器完全不依赖 Agent 类型——测试时传一个 lambda 就行。
    """

    # 设置调度间隔、任务执行回调和数据库连接路径。
    def __init__(
        self,
        db_path: str | Path,
        runner: Callable[[str, str], str],
        bus: EventBus | None = None,
        check_interval: float = 20.0,
    ):
        self.db_path = Path(db_path)
        ensure_dir(self.db_path.parent)
        self.runner = runner
        self.bus = bus or EventBus()
        self.check_interval = max(1.0, float(check_interval))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._init_schema()

    # -- 存储 ---------------------------------------------------------------

    # 打开带连接设置的 SQLite 连接。
    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # 创建当前存储组件需要的数据表。
    def _init_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(SCHEMA)

    # -- CRUD ---------------------------------------------------------------

    # 新增一条记录。
    def add(
        self,
        *,
        cron: str,
        prompt: str,
        name: str = "",
        session_key: str = "",
        channel: str = "cron",
    ) -> dict[str, Any]:
        expr = CronExpr(cron)  # 先校验
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("prompt 不能为空")
        job = CronJob(
            id=short_id("job-"),
            name=(name or prompt[:30]).strip(),
            cron=cron,
            prompt=prompt,
            session_key=session_key or "agent:main:main",
            channel=channel,
            created_at=now_iso(),
            next_run=expr.next_after(datetime.now()).isoformat(timespec="minutes"),
        )
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO cron_jobs(id, name, cron, prompt, session_key, channel, enabled,"
                " created_at, next_run) VALUES(?,?,?,?,?,?,1,?,?)",
                (job.id, job.name, job.cron, job.prompt, job.session_key, job.channel,
                 job.created_at, job.next_run),
            )
        self.bus.emit("cron.add", {"id": job.id, "cron": cron, "next_run": job.next_run})
        logger.info("新增定时任务 %s（%s），下次 %s", job.id, cron, job.next_run)
        return job.to_dict()

    # 按标识移除记录。
    def remove(self, job_id: str) -> bool:
        with self._lock, self._conn() as conn:
            cur = conn.execute("DELETE FROM cron_jobs WHERE id = ?", (job_id,))
            ok = cur.rowcount > 0
        if ok:
            self.bus.emit("cron.remove", {"id": job_id})
        return ok

    # 设置指定定时任务的启用状态。
    def set_enabled(self, job_id: str, enabled: bool) -> bool:
        with self._lock, self._conn() as conn:
            if enabled:
                row = conn.execute("SELECT cron FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None:
                    return False
                next_run = CronExpr(row["cron"]).next_after(datetime.now()).isoformat(timespec="minutes")
                cur = conn.execute(
                    "UPDATE cron_jobs SET enabled = 1, next_run = ? WHERE id = ?", (next_run, job_id)
                )
            else:
                cur = conn.execute("UPDATE cron_jobs SET enabled = 0 WHERE id = ?", (job_id,))
            return cur.rowcount > 0

    # 列出当前组件管理的条目。
    def list(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM cron_jobs ORDER BY created_at DESC").fetchall()
        return [self._row_to_job(r).to_dict() for r in rows]

    # 按标识查询条目。
    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row).to_dict() if row else None

    # 将数据库记录转换为定时任务对象。
    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> CronJob:
        return CronJob(
            id=row["id"],
            name=row["name"],
            cron=row["cron"],
            prompt=row["prompt"],
            session_key=row["session_key"],
            channel=row["channel"],
            enabled=bool(row["enabled"]),
            created_at=row["created_at"],
            last_run=row["last_run"],
            last_status=row["last_status"],
            next_run=row["next_run"],
        )

    # -- 执行 ---------------------------------------------------------------

    # 立即执行一次（调试用，`pyclaw cron run <id>`）。
    def run_now(self, job_id: str) -> str:
        """立即执行一次（调试用，`pyclaw cron run <id>`）。"""
        job = self.get(job_id)
        if not job:
            raise ValueError(f"没有这个任务：{job_id}")
        return self._execute(job)

    # 运行定时任务并更新执行状态。
    def _execute(self, job: dict[str, Any]) -> str:
        logger.info("执行定时任务 %s：%s", job["id"], job["prompt"][:60])
        self.bus.emit("cron.run", {"id": job["id"], "prompt": job["prompt"][:200]})
        status = ""
        session_key = job.get("session") or job.get("session_key") or "agent:main:main"
        try:
            reply = self.runner(job["prompt"], session_key)
            status = f"ok: {str(reply)[:120]}"
        except Exception as exc:  # noqa: BLE001 - 单个任务失败不能杀掉调度线程
            logger.exception("定时任务失败 %s", job["id"])
            status = f"error: {type(exc).__name__}: {exc}"[:300]
            reply = ""
        now = datetime.now()
        try:
            next_run = CronExpr(job["cron"]).next_after(now).isoformat(timespec="minutes")
        except ValueError:
            next_run = ""
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE cron_jobs SET last_run = ?, last_status = ?, next_run = ? WHERE id = ?",
                (now.isoformat(timespec="seconds"), status, next_run, job["id"]),
            )
        self.bus.emit("cron.done", {"id": job["id"], "status": status})
        return status

    # 检查并执行所有到点的任务，返回到点数量。
    def tick(self) -> int:
        """检查并执行所有到点的任务，返回到点数量。

        手动调用 tick() 也是对调度器的单测入口（不需要真等一分钟）。
        """
        now = datetime.now()
        due: list[dict[str, Any]] = []
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM cron_jobs WHERE enabled = 1").fetchall()
        for row in rows:
            job = self._row_to_job(row).to_dict()
            if not job["next_run"]:
                continue
            try:
                next_run = datetime.fromisoformat(job["next_run"])
            except ValueError:
                continue
            if next_run <= now:
                due.append(job)
        for job in due:
            self._execute(job)
        return len(due)

    # -- 线程 ---------------------------------------------------------------

    # 启动当前组件的后台服务。
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pyclaw-cron", daemon=True)
        self._thread.start()
        logger.info("cron 调度器已启动（每 %.0fs 检查一次）", self.check_interval)

    # 定期检查并运行到期的定时任务。
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                logger.exception("cron tick 异常")
            self._stop.wait(self.check_interval)

    # 停止当前组件的后台工作。
    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    # 判断调度线程是否正在运行。
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())
