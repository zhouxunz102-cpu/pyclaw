"""作品库：work_id 贯穿备稿、发布确认与指标录入。"""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from .cards import PLATFORM_IDS

_DB_NAME = "publish_works.db"

WORK_STATUSES = frozenset({"draft", "pending_publish", "tracking", "done", "archived"})
PLATFORM_STATUSES = frozenset({"pending_confirm", "jumped", "metrics_recorded", "user_done"})

_STATUS_LABEL = {
    "draft": "草稿",
    "pending_publish": "待发布",
    "tracking": "跟进数据",
    "done": "已完成",
    "archived": "已归档",
}
_PLATFORM_STATUS_LABEL = {
    "pending_confirm": "待确认发布",
    "jumped": "已跳转发布页",
    "metrics_recorded": "已录入数据",
    "user_done": "本人已发布",
}


def db_path(home: Path) -> Path:
    path = Path(home).expanduser().resolve() / _DB_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def new_work_id() -> str:
    return secrets.token_hex(6)


class PublishWorksStore:
    def __init__(self, home: Path):
        self.path = db_path(home)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS publish_work (
                    work_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    account TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    media_json TEXT NOT NULL DEFAULT '[]',
                    platforms_json TEXT NOT NULL DEFAULT '[]',
                    platform_status_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_ts INTEGER NOT NULL,
                    updated_ts INTEGER NOT NULL
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS publish_work_updated ON publish_work(updated_ts DESC)"
            )
            cols = {row[1] for row in db.execute("PRAGMA table_info(publish_work)").fetchall()}
            if "platform_overrides_json" not in cols:
                db.execute(
                    "ALTER TABLE publish_work ADD COLUMN platform_overrides_json TEXT NOT NULL DEFAULT '{}'"
                )

    def upsert_from_prepare(
        self,
        *,
        work_id: str,
        title: str,
        body: str,
        platforms: list[str],
        account: str = "",
        tags: list[str] | None = None,
        media_paths: list[str] | None = None,
        platform_overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        wid = str(work_id or "").strip() or new_work_id()
        now = int(time.time())
        tags_json = json.dumps(list(tags or []), ensure_ascii=False)
        media_json = json.dumps(list(media_paths or []), ensure_ascii=False)
        platform_list = [p for p in platforms if p in PLATFORM_IDS]
        from .copy_adapt import normalize_platform_overrides

        overrides_json = json.dumps(
            normalize_platform_overrides(platform_overrides, platforms=platform_list),
            ensure_ascii=False,
        )
        existing = self.get(wid)
        platform_status = dict(existing.get("platform_status") or {}) if existing else {}
        for key in platform_list:
            platform_status.setdefault(key, "pending_confirm")
        for key in list(platform_status):
            if key not in platform_list:
                del platform_status[key]
        status = "pending_publish"
        if existing and existing.get("status") in WORK_STATUSES:
            if existing["status"] in ("tracking", "done"):
                status = existing["status"]
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                """
                INSERT INTO publish_work (
                    work_id, title, body, account, tags_json, media_json, platforms_json,
                    platform_status_json, platform_overrides_json, status, created_ts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(work_id) DO UPDATE SET
                    title=excluded.title,
                    body=excluded.body,
                    account=excluded.account,
                    tags_json=excluded.tags_json,
                    media_json=excluded.media_json,
                    platforms_json=excluded.platforms_json,
                    platform_status_json=excluded.platform_status_json,
                    platform_overrides_json=excluded.platform_overrides_json,
                    status=excluded.status,
                    updated_ts=excluded.updated_ts
                """,
                (
                    wid,
                    title,
                    body,
                    account,
                    tags_json,
                    media_json,
                    json.dumps(platform_list, ensure_ascii=False),
                    json.dumps(platform_status, ensure_ascii=False),
                    overrides_json,
                    status,
                    existing["created_ts"] if existing else now,
                    now,
                ),
            )
        return self.get(wid) or {}

    def get(self, work_id: str) -> dict[str, Any] | None:
        wid = str(work_id or "").strip()
        if not wid:
            return None
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM publish_work WHERE work_id = ?",
                (wid,),
            ).fetchone()
        if not row:
            return None
        return _row_to_work(dict(row))

    def list_works(self, *, limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 200))
        clauses = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                f"SELECT * FROM publish_work{where} ORDER BY updated_ts DESC LIMIT ?",
                params,
            ).fetchall()
        return [_row_to_work(dict(row)) for row in rows]

    def set_platform_status(self, work_id: str, platform: str, platform_status: str) -> dict[str, Any]:
        wid = str(work_id or "").strip()
        key = str(platform or "").strip().lower()
        state = str(platform_status or "").strip().lower()
        if key not in PLATFORM_IDS:
            raise ValueError(f"未知平台：{platform}")
        if state not in PLATFORM_STATUSES:
            raise ValueError(f"无效平台状态：{platform_status}")
        work = self.get(wid)
        if not work:
            raise ValueError(f"找不到作品 work_id={work_id}")
        platform_status_map = dict(work.get("platform_status") or {})
        platform_status_map[key] = state
        work_status = _derive_work_status(work.get("platforms") or [], platform_status_map)
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                """
                UPDATE publish_work
                SET platform_status_json = ?, status = ?, updated_ts = ?
                WHERE work_id = ?
                """,
                (
                    json.dumps(platform_status_map, ensure_ascii=False),
                    work_status,
                    now,
                    wid,
                ),
            )
        updated = self.get(wid)
        return updated or {}

    def set_work_status(self, work_id: str, status: str) -> dict[str, Any]:
        wid = str(work_id or "").strip()
        state = str(status or "").strip().lower()
        if state not in WORK_STATUSES:
            raise ValueError(f"无效作品状态：{status}")
        if not self.get(wid):
            raise ValueError(f"找不到作品 work_id={work_id}")
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                "UPDATE publish_work SET status = ?, updated_ts = ? WHERE work_id = ?",
                (state, now, wid),
            )
        return self.get(wid) or {}

    def on_metrics_recorded(self, work_id: str, platform: str) -> None:
        wid = str(work_id or "").strip()
        if not wid:
            return
        try:
            self.set_platform_status(wid, platform, "metrics_recorded")
        except ValueError:
            pass


def _derive_work_status(platforms: list[str], platform_status: dict[str, str]) -> str:
    if not platforms:
        return "draft"
    states = [platform_status.get(p, "pending_confirm") for p in platforms]
    if all(s in ("user_done", "metrics_recorded") for s in states):
        return "done"
    if any(s in ("metrics_recorded", "jumped", "user_done") for s in states):
        return "tracking"
    return "pending_publish"


def _row_to_work(row: dict[str, Any]) -> dict[str, Any]:
    try:
        tags = json.loads(row.get("tags_json") or "[]")
    except json.JSONDecodeError:
        tags = []
    try:
        media = json.loads(row.get("media_json") or "[]")
    except json.JSONDecodeError:
        media = []
    try:
        platforms = json.loads(row.get("platforms_json") or "[]")
    except json.JSONDecodeError:
        platforms = []
    try:
        platform_status = json.loads(row.get("platform_status_json") or "{}")
    except json.JSONDecodeError:
        platform_status = {}
    try:
        platform_overrides = json.loads(row.get("platform_overrides_json") or "{}")
    except json.JSONDecodeError:
        platform_overrides = {}
    status = str(row.get("status") or "draft")
    return {
        "work_id": row["work_id"],
        "title": row.get("title") or "",
        "body": row.get("body") or "",
        "body_preview": (row.get("body") or "")[:280],
        "account": row.get("account") or "",
        "tags": tags if isinstance(tags, list) else [],
        "media_paths": media if isinstance(media, list) else [],
        "platforms": platforms if isinstance(platforms, list) else [],
        "platform_overrides": platform_overrides if isinstance(platform_overrides, dict) else {},
        "platform_status": platform_status if isinstance(platform_status, dict) else {},
        "status": status,
        "status_label": _STATUS_LABEL.get(status, status),
        "created_ts": int(row.get("created_ts") or 0),
        "updated_ts": int(row.get("updated_ts") or 0),
        "platform_status_labels": {
            key: _PLATFORM_STATUS_LABEL.get(val, val)
            for key, val in (platform_status or {}).items()
        },
    }


def enrich_works_metrics(home: Path, works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .analytics_store import PublishAnalyticsStore

    store = PublishAnalyticsStore(home)
    out: list[dict[str, Any]] = []
    for work in works:
        wid = work.get("work_id") or ""
        metrics: dict[str, Any] = {}
        for platform in work.get("platforms") or []:
            rows = store.list_snapshots(platform=platform, work_id=wid, since_ts=0, limit=200)
            if rows:
                latest = rows[-1]
                metrics[platform] = {
                    "heat": latest.get("heat"),
                    "views": latest.get("views"),
                    "likes": latest.get("likes"),
                    "ts": latest.get("ts"),
                }
        item = dict(work)
        item["metrics"] = metrics
        out.append(item)
    return out


def seed_demo_work(home: Path) -> None:
    store = PublishWorksStore(home)
    if store.get("demo-work-001"):
        return
    store.upsert_from_prepare(
        work_id="demo-work-001",
        title="冬日通勤穿搭分享",
        body="三套低成本叠穿，适合 0–10℃。",
        platforms=["xiaohongshu", "weibo", "douyin", "bilibili"],
        account="@演示账号",
        tags=["通勤穿搭", "秋冬OOTD"],
        media_paths=[r"C:\Users\demo\Pictures\look1.jpg"],
    )
    for platform, state in (
        ("douyin", "metrics_recorded"),
        ("xiaohongshu", "metrics_recorded"),
        ("weibo", "jumped"),
        ("bilibili", "pending_confirm"),
    ):
        try:
            store.set_platform_status("demo-work-001", platform, state)
        except ValueError:
            pass