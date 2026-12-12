"""会话存储：SQLite 里的「聊天记录 + 会话元数据」。

为什么需要会话（session）而不是一个全局对话数组？
    - 同一个人可能同时开多个话题（网页一个、Telegram 一个、cron 一个）；
    - 上下文窗口有限，不同话题不该互相污染；
    - 重启进程后要能接着聊（持久化），并且能列出/搜索历史。

表结构（刻意保持极简）：
    sessions(key, agent_id, channel, peer, title, created_at, updated_at, meta)
    messages(id, session_key, seq, role, payload, created_at)

    `payload` 存 Message.to_dict() 的 JSON。为什么不把 role/content 拆成列？
    因为消息结构会演进（tool_calls、attachments、reasoning…），JSON 列加字段
    不需要迁移表；只有需要索引/统计的字段才提成列。

并发模型：
    Gateway 是多线程的，SQLite 默认连接不能跨线程。这里每次操作新开连接
    （SQLite 自身有文件锁），并开 WAL 让「读不阻塞写」。代价是每次连接有点开销，
    对个人助手场景完全够用。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from ..util import ensure_dir, now_iso
from .types import Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    key        TEXT PRIMARY KEY,
    agent_id   TEXT NOT NULL DEFAULT 'main',
    channel    TEXT NOT NULL DEFAULT 'cli',
    peer       TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    meta       TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    role        TEXT NOT NULL,
    payload     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE(session_key, seq)
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_key, seq);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);
"""


# 生成 OpenClaw 风格的会话 key：`agent:<agent_id>:<name>`。
def make_session_key(agent_id: str, name: str) -> str:
    """生成 OpenClaw 风格的会话 key：`agent:<agent_id>:<name>`。

    用固定前缀的好处：日志里一眼能看出这是会话，而不是文件路径或用户 id。
    """
    name = (name or "main").strip() or "main"
    return f"agent:{agent_id}:{name}"


class SessionStore:
    """会话与消息的持久化。"""

    # 打开会话数据库并初始化表结构。
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        ensure_dir(self.path.parent)
        self._lock = threading.RLock()
        self.init_schema()

    # -- 连接管理 -----------------------------------------------------------

    # 打开带连接设置的 SQLite 连接。
    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # 创建会话和消息数据表。
    def init_schema(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(SCHEMA)

    # -- 会话 ---------------------------------------------------------------

    # 存在则返回，不存在则创建。
    def ensure_session(
        self,
        key: str,
        *,
        agent_id: str = "main",
        channel: str = "cli",
        peer: str = "",
        title: str = "",
    ) -> dict[str, Any]:
        """存在则返回，不存在则创建。"""
        ts = now_iso()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE key = ?", (key,)).fetchone()
            if row is not None:
                # 渠道可能变化（同一个会话被网页和 Telegram 同时使用）
                if channel and row["channel"] != channel:
                    conn.execute(
                        "UPDATE sessions SET channel = ?, updated_at = ? WHERE key = ?",
                        (channel, ts, key),
                    )
                return self._session_row(conn, key)
            conn.execute(
                "INSERT INTO sessions(key, agent_id, channel, peer, title, created_at, updated_at, meta)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (key, agent_id, channel, peer, title, ts, ts, "{}"),
            )
            return self._session_row(conn, key)

    # 按键读取会话信息。
    def get_session(self, key: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return self._session_row(conn, key)

    # 读取会话记录并转换成字典。
    def _session_row(self, conn: sqlite3.Connection, key: str) -> dict[str, Any] | None:
        row = conn.execute("SELECT * FROM sessions WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE session_key = ?", (key,)
        ).fetchone()["c"]
        data = dict(row)
        data["meta"] = json.loads(data.get("meta") or "{}")
        data["message_count"] = int(count)
        return data

    # 按最近活跃排序。
    def list_sessions(self, limit: int = 50, channel: str | None = None) -> list[dict[str, Any]]:
        """按最近活跃排序。"""
        sql = (
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_key = s.key) AS message_count"
            " FROM sessions s"
        )
        params: list[Any] = []
        if channel:
            sql += " WHERE s.channel = ?"
            params.append(channel)
        sql += " ORDER BY s.updated_at DESC LIMIT ?"
        params.append(int(limit))
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["meta"] = json.loads(item.get("meta") or "{}")
            result.append(item)
        return result

    # 更新指定会话的标题。
    def set_title(self, key: str, title: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute("UPDATE sessions SET title = ? WHERE key = ?", (title[:120], key))

    # 更新活跃时间（每次对话结束调用）。
    def touch(self, key: str) -> None:
        """更新活跃时间（每次对话结束调用）。"""
        with self._lock, self._conn() as conn:
            conn.execute("UPDATE sessions SET updated_at = ? WHERE key = ?", (now_iso(), key))

    # 删除指定会话及其消息。
    def delete_session(self, key: str) -> bool:
        with self._lock, self._conn() as conn:
            cur = conn.execute("DELETE FROM messages WHERE session_key = ?", (key,))
            cur2 = conn.execute("DELETE FROM sessions WHERE key = ?", (key,))
            return cur.rowcount > 0 or cur2.rowcount > 0

    # -- 消息 ---------------------------------------------------------------

    # 追加一条消息，返回它的 seq。
    def append(self, session_key: str, message: Message) -> int:
        """追加一条消息，返回它的 seq。"""
        payload = json.dumps(message.to_dict(), ensure_ascii=False)
        ts = now_iso()
        with self._lock, self._conn() as conn:
            # BEGIN IMMEDIATE 保证「取 max(seq)+1」与写入之间没有竞态
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS m FROM messages WHERE session_key = ?",
                (session_key,),
            ).fetchone()
            seq = int(row["m"]) + 1
            conn.execute(
                "INSERT INTO messages(session_key, seq, role, payload, created_at) VALUES(?,?,?,?,?)",
                (session_key, seq, message.role, payload, ts),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE key = ?", (ts, session_key))
        return seq

    # 批量写入（同一事务），用于补录或测试。
    def append_many(self, session_key: str, messages: list[Message]) -> None:
        """批量写入（同一事务），用于补录或测试。"""
        for message in messages:
            self.append(session_key, message)

    # 读取历史消息（按 seq 升序）。
    def load_messages(self, session_key: str, limit: int | None = None) -> list[Message]:
        """读取历史消息（按 seq 升序）。

        limit 表示「只要最近 N 条」，但返回顺序仍是老的在前——
        模型需要按时间顺序读上下文。
        """
        with self._conn() as conn:
            if limit and limit > 0:
                rows = conn.execute(
                    "SELECT payload FROM messages WHERE session_key = ? ORDER BY seq DESC LIMIT ?",
                    (session_key, int(limit)),
                ).fetchall()
                rows = list(reversed(rows))
            else:
                rows = conn.execute(
                    "SELECT payload FROM messages WHERE session_key = ? ORDER BY seq ASC",
                    (session_key,),
                ).fetchall()
        out: list[Message] = []
        for row in rows:
            try:
                out.append(Message.from_dict(json.loads(row["payload"])))
            except (json.JSONDecodeError, TypeError):
                continue  # 坏数据跳过，不让一条脏记录毁掉整个会话
        return out

    # 统计指定会话中的消息数。
    def count_messages(self, session_key: str) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM messages WHERE session_key = ?", (session_key,)
            ).fetchone()
        return int(row["c"])

    # 跨会话全文搜索（LIKE 版，够个人使用；FTS5 见 roadmap）。
    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """跨会话全文搜索（LIKE 版，够个人使用；FTS5 见 roadmap）。"""
        like = f"%{query}%"
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT m.session_key, m.seq, m.role, m.payload, m.created_at, s.title"
                " FROM messages m LEFT JOIN sessions s ON s.key = m.session_key"
                " WHERE m.payload LIKE ? ORDER BY m.id DESC LIMIT ?",
                (like, int(limit)),
            ).fetchall()
        out = []
        for row in rows:
            payload = json.loads(row["payload"] or "{}")
            content = str(payload.get("content") or "")
            out.append(
                {
                    "session": row["session_key"],
                    "seq": row["seq"],
                    "role": row["role"],
                    "title": row["title"] or "",
                    "created_at": row["created_at"],
                    "snippet": content[:300],
                }
            )
        return out

    # -- 维护 ---------------------------------------------------------------

    # 把会话导出成 JSONL（一行一条），方便拿去分析或喂给别的工具。
    def export_jsonl(self, session_key: str, path: str | Path) -> Path:
        """把会话导出成 JSONL（一行一条），方便拿去分析或喂给别的工具。"""
        from ..util import write_text_atomic

        lines = []
        for msg in self.load_messages(session_key):
            lines.append(json.dumps(msg.to_dict(), ensure_ascii=False))
        return write_text_atomic(path, "\n".join(lines) + "\n")

    # 汇总当前组件的统计信息。
    def stats(self) -> dict[str, Any]:
        with self._conn() as conn:
            sessions = conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
            messages = conn.execute("SELECT COUNT(*) AS c FROM messages").fetchone()["c"]
        size = self.path.stat().st_size if self.path.exists() else 0
        return {
            "sessions": int(sessions),
            "messages": int(messages),
            "db_bytes": size,
            "db": str(self.path),
        }
