"""记忆系统：跨会话的「长期事实」+ 关键词召回。

为什么需要它？
    会话历史是「这段时间聊了什么」；记忆是「关于用户/项目的稳定事实」。
    两者混在一起会导致：聊得越久，上下文越被琐事占满，真正重要的信息反而被裁掉。

本实现分三层（对应 OpenClaw 的 memory 分层思路）：
    1. **MEMORY.md**：人可读、可手改的 Markdown 记忆文件（真相来源）；
    2. **SQLite 表**：结构化条目 + 检索索引（可 FTS5，无则 LIKE 回退）；
    3. **召回**：每轮对话前用用户消息做一次 top-k 检索，把相关条目塞进 Prompt。

写入路径：
    Agent 调用 `memory_write` 工具 → `MemoryStore.add()` → 同时写 SQLite 和 MEMORY.md。
    这样「模型记的东西」和「你手工记的东西」落在同一个文件里，便于审计与纠错。
"""

from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from ..util import ensure_dir, now_iso, write_text_atomic

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL DEFAULT 'note',
    text        TEXT NOT NULL,
    tags        TEXT NOT NULL DEFAULT '',
    session_key TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_created ON memory(created_at DESC);
"""

#: FTS5 是 SQLite 的可选编译特性，存在就用（更好），不存在就回退 LIKE。
FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    text, tags, content='memory', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memory BEGIN
    INSERT INTO memory_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS memory_ad AFTER DELETE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, text, tags) VALUES ('delete', old.id, old.text, old.tags);
END;
CREATE TRIGGER IF NOT EXISTS memory_au AFTER UPDATE ON memory BEGIN
    INSERT INTO memory_fts(memory_fts, rowid, text, tags) VALUES ('delete', old.id, old.text, old.tags);
    INSERT INTO memory_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags);
END;
"""

#: 记忆文件里条目的格式：`- [kind] text (2026-01-01)`
_ENTRY_RE = re.compile(r"^-\s*\[(?P<kind>[^\]]+)\]\s*(?P<text>.*?)(?:\s*\((?P<ts>[^)]+)\))?$")


class MemoryStore:
    """记忆的读写与检索。"""

    # 设置数据库与记忆文件路径并初始化索引。
    def __init__(self, db_path: str | Path, memory_file: str | Path | None = None):
        self.path = Path(db_path)
        self.memory_file = Path(memory_file) if memory_file else None
        ensure_dir(self.path.parent)
        self._lock = threading.RLock()
        self.has_fts = False
        self._init_schema()

    # 打开带连接设置的 SQLite 连接。
    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=15.0)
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
            try:
                conn.executescript(FTS_SCHEMA)
                self.has_fts = True
            except sqlite3.OperationalError:
                # 这个 Python 的 sqlite 没编 FTS5，退回 LIKE 检索。
                self.has_fts = False

    # -- 写入 ---------------------------------------------------------------

    # 写入一条记忆，返回 id。
    def add(
        self,
        text: str,
        *,
        kind: str = "note",
        tags: str = "",
        session_key: str = "",
        prune_similar: bool = True,
    ) -> int:
        """写入一条记忆，返回 id。

        prune_similar=True 时，若内容完全相同则不重复插入（返回已有 id）——
        模型很爱重复记同一件事，去重能显著延缓记忆膨胀。
        """
        text = " ".join((text or "").split())
        if not text:
            raise ValueError("记忆内容不能为空")
        kind = (kind or "note").strip()[:32]
        tags = (tags or "").strip()[:200]
        ts = now_iso()

        with self._lock, self._conn() as conn:
            if prune_similar:
                row = conn.execute(
                    "SELECT id FROM memory WHERE text = ? AND kind = ?", (text, kind)
                ).fetchone()
                if row is not None:
                    return int(row["id"])
            cur = conn.execute(
                "INSERT INTO memory(kind, text, tags, session_key, created_at) VALUES(?,?,?,?,?)",
                (kind, text, tags, session_key, ts),
            )
            mem_id = int(cur.lastrowid or 0)

        self._append_markdown(kind, text, ts)
        return mem_id

    # 同步追加到 MEMORY.md，让记忆「肉眼可见、可手改」。
    def _append_markdown(self, kind: str, text: str, ts: str) -> None:
        """同步追加到 MEMORY.md，让记忆「肉眼可见、可手改」。"""
        if not self.memory_file:
            return
        line = f"- [{kind}] {text} ({ts[:10]})\n"
        existing = ""
        if self.memory_file.exists():
            existing = self.memory_file.read_text(encoding="utf-8")
        if line in existing:
            return
        if not existing.strip():
            existing = (
                "# MEMORY.md — PyClaw 的长期记忆\n\n"
                "> 这个文件既是给模型看的资料，也是给你看的审计日志。\n"
                "> 格式约定：`- [类型] 内容 (日期)`。可以直接手改、删改。\n\n"
            )
        write_text_atomic(self.memory_file, existing.rstrip("\n") + "\n" + line)

    # 批量导入（用于 `pyclaw memory import` 或迁移脚本）。
    def add_many(self, items: list[dict[str, Any]], session_key: str = "") -> int:
        """批量导入（用于 `pyclaw memory import` 或迁移脚本）。"""
        count = 0
        for item in items:
            self.add(
                str(item.get("text") or ""),
                kind=str(item.get("kind") or "note"),
                tags=str(item.get("tags") or ""),
                session_key=session_key,
            )
            count += 1
        return count

    # -- 检索 ---------------------------------------------------------------

    # 按关键词召回 top-k。
    def search(self, query: str, k: int = 5) -> list[dict[str, Any]]:
        """按关键词召回 top-k。

        中文分词是难点：FTS5 的 unicode61 对中文按「连续字符」切，效果一般。
        所以这里做两件事：
            1. FTS 只作为加分项；查询串先按空白/标点切词；
            2. 同时用 LIKE 兜底，保证「只要包含关键词就能被找到」。
        这是「够用且可解释」的取舍，向量检索列为 roadmap。
        """
        query = (query or "").strip()
        if not query:
            return []
        terms = [t for t in re.split(r"[\s,，。！？!?;；:：/\\|]+", query) if len(t) >= 2][:8]
        if not terms:
            terms = [query[:16]]

        results: dict[int, dict[str, Any]] = {}
        with self._conn() as conn:
            if self.has_fts:
                fts_query = " OR ".join(f'"{t}"' for t in terms)
                try:
                    rows = conn.execute(
                        "SELECT m.id, m.kind, m.text, m.tags, m.created_at,"
                        " bm25(memory_fts) AS score FROM memory_fts"
                        " JOIN memory m ON m.id = memory_fts.rowid"
                        " WHERE memory_fts MATCH ? ORDER BY score LIMIT ?",
                        (fts_query, int(k) * 3),
                    ).fetchall()
                    for row in rows:
                        results[int(row["id"])] = dict(row)
                except sqlite3.OperationalError:
                    pass  # 查询语法问题就只用 LIKE
            # LIKE 兜底（同时覆盖中文子串）
            for term in terms[:4]:
                rows = conn.execute(
                    "SELECT id, kind, text, tags, created_at, 0.0 AS score FROM memory"
                    " WHERE text LIKE ? OR tags LIKE ? ORDER BY id DESC LIMIT ?",
                    (f"%{term}%", f"%{term}%", int(k)),
                ).fetchall()
                for row in rows:
                    results.setdefault(int(row["id"]), dict(row))

        ordered = sorted(results.values(), key=lambda r: (r["score"], r["id"]))
        return ordered[: max(1, int(k))]

    # 读取最近保存的长期记忆。
    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, kind, text, tags, created_at FROM memory ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    # 按标识删除一条记忆。
    def delete(self, mem_id: int) -> bool:
        with self._lock, self._conn() as conn:
            cur = conn.execute("DELETE FROM memory WHERE id = ?", (int(mem_id),))
            return cur.rowcount > 0

    # 删除全部长期记忆条目。
    def clear(self) -> int:
        with self._lock, self._conn() as conn:
            cur = conn.execute("DELETE FROM memory")
            return cur.rowcount

    # 汇总当前组件的统计信息。
    def stats(self) -> dict[str, Any]:
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM memory").fetchone()["c"]
        return {"entries": int(total), "fts": self.has_fts, "file": str(self.memory_file or "")}

    # -- 与 Markdown 对齐 ---------------------------------------------------

    # 把手工编辑过的 MEMORY.md 条目同步进数据库（增量、去重）。
    def import_markdown(self, path: str | Path | None = None) -> int:
        """把手工编辑过的 MEMORY.md 条目同步进数据库（增量、去重）。

        场景：你直接改 MEMORY.md 加了几条事实，希望 agent 也能检索到。
        """
        target = Path(path) if path else self.memory_file
        if target is None or not target.is_file():
            return 0
        count = 0
        for line in target.read_text(encoding="utf-8").splitlines():
            match = _ENTRY_RE.match(line.strip())
            if not match:
                continue
            text = match.group("text").strip()
            if not text:
                continue
            kind = (match.group("kind") or "note").strip()
            with self._conn() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM memory WHERE text = ? AND kind = ? LIMIT 1", (text, kind)
                ).fetchone()
            if exists:
                continue
            # 已经手写在文件里，不要再追加一遍
            self.add(text, kind=kind, prune_similar=True)
            count += 1
        return count


# 把召回结果格式化成 Prompt 片段（给模型的记忆上下文）。
def format_recall(results: list[dict[str, Any]]) -> str:
    """把召回结果格式化成 Prompt 片段（给模型的记忆上下文）。"""
    if not results:
        return ""
    lines = ["以下是可能相关的长期记忆（来自 MEMORY.md，仅供参考）："]
    for item in results:
        kind = item.get("kind", "note")
        created = str(item.get("created_at", ""))[:10]
        lines.append(f"- [{kind}] {item.get('text', '')}（{created}）")
    return "\n".join(lines)
