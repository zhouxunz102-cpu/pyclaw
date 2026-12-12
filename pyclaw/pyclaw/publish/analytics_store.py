"""各平台发布指标快照的本地存储。"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any


def db_path(home: Path) -> Path:
    path = Path(home).expanduser().resolve() / "publish_analytics.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def compute_heat(
    *,
    views: int = 0,
    likes: int = 0,
    comments: int = 0,
    shares: int = 0,
    collects: int = 0,
) -> float:
    """综合热度（用于趋势对比，非平台官方指数）。"""
    return round(
        views * 1.0 + likes * 5.0 + comments * 8.0 + shares * 12.0 + collects * 6.0,
        2,
    )


class PublishAnalyticsStore:
    def __init__(self, home: Path):
        self.path = db_path(home)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS metric_snapshot (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    platform TEXT NOT NULL,
                    work_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    post_url TEXT NOT NULL DEFAULT '',
                    views INTEGER NOT NULL DEFAULT 0,
                    likes INTEGER NOT NULL DEFAULT 0,
                    comments INTEGER NOT NULL DEFAULT 0,
                    shares INTEGER NOT NULL DEFAULT 0,
                    collects INTEGER NOT NULL DEFAULT 0,
                    heat REAL NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'manual',
                    note TEXT NOT NULL DEFAULT ''
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS metric_snapshot_platform_ts "
                "ON metric_snapshot(platform, ts DESC)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS metric_snapshot_work "
                "ON metric_snapshot(work_id, platform, ts DESC)"
            )

    def record(
        self,
        *,
        platform: str,
        views: int = 0,
        likes: int = 0,
        comments: int = 0,
        shares: int = 0,
        collects: int = 0,
        work_id: str = "",
        title: str = "",
        post_url: str = "",
        source: str = "manual",
        note: str = "",
        ts: int | None = None,
    ) -> dict[str, Any]:
        stamp = int(ts if ts is not None else time.time())
        heat = compute_heat(
            views=views, likes=likes, comments=comments, shares=shares, collects=collects
        )
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            cur = db.execute(
                """
                INSERT INTO metric_snapshot (
                    ts, platform, work_id, title, post_url,
                    views, likes, comments, shares, collects, heat, source, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stamp,
                    platform,
                    work_id,
                    title,
                    post_url,
                    int(views),
                    int(likes),
                    int(comments),
                    int(shares),
                    int(collects),
                    heat,
                    source,
                    note,
                ),
            )
            row_id = int(cur.lastrowid or 0)
        return {
            "id": row_id,
            "ts": stamp,
            "platform": platform,
            "work_id": work_id,
            "title": title,
            "post_url": post_url,
            "views": int(views),
            "likes": int(likes),
            "comments": int(comments),
            "shares": int(shares),
            "collects": int(collects),
            "heat": heat,
            "source": source,
            "note": note,
        }

    def list_snapshots(
        self,
        *,
        platform: str | None = None,
        work_id: str | None = None,
        since_ts: int = 0,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        clauses = ["ts >= ?"]
        params: list[Any] = [since_ts]
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if work_id:
            clauses.append("work_id = ?")
            params.append(work_id)
        sql = (
            "SELECT id, ts, platform, work_id, title, post_url, views, likes, comments, "
            "shares, collects, heat, source, note FROM metric_snapshot WHERE "
            + " AND ".join(clauses)
            + " ORDER BY ts ASC LIMIT ?"
        )
        params.append(int(limit))
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(sql, params).fetchall()
        return [dict(row) for row in rows]