"""将已发布的小红书笔记和计划统计快照关联到作品。"""

from __future__ import annotations

import http.client
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime
from urllib.parse import urlsplit

from .analytics_store import PublishAnalyticsStore, compute_heat
from .works_store import PublishWorksStore

METRICS = ("views", "likes", "comments", "shares", "collects")


# 校验长链接并仅保留作品路径，避免保存分享链接里的令牌。
def normalize_note_url(raw):
    try:
        url = urlsplit(raw.strip())
        valid_host = url.netloc.lower() in {"www.xiaohongshu.com", "xiaohongshu.com"}
    except (AttributeError, ValueError):
        valid_host = False
    if not valid_host or url.scheme != "https" or not re.fullmatch(
        r"/(?:explore|discovery/item)/[a-fA-F0-9]{24}/?", url.path,
    ):
        raise ValueError("请输入小红书笔记长链接，短链接需在浏览器中打开后复制")
    return "https://www.xiaohongshu.com/explore/" + url.path.rstrip("/").split("/")[-1].lower()


class NoteTracking:
    # 创建发布记录和定时任务表，并连接已有指标库。
    def __init__(self, home, *, collector=None):
        self.home = home
        self.path = PublishAnalyticsStore(home).path
        self.collector = collector
        self.port = os.environ.get("PYCLAW_XHS_METRICS_PORT", "")
        saved = home / "note-collector.port"
        if not self.port and saved.is_file():
            self.port = saved.read_text(encoding="utf-8", errors="replace").strip()
        if not re.fullmatch(r"[0-9]{1,5}", self.port) or not 1 <= int(self.port) <= 65535:
            self.port = ""
        self.stop_event = threading.Event()
        self.thread = None
        with closing(self._db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS note_publication (
                    work_id TEXT PRIMARY KEY, post_url TEXT NOT NULL UNIQUE, published_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS note_collection (
                    id INTEGER PRIMARY KEY, work_id TEXT NOT NULL, due_at INTEGER NOT NULL,
                    next_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    snapshot_id INTEGER, error TEXT NOT NULL DEFAULT "",
                    UNIQUE(work_id, due_at)
                );
            """)

    # 返回支持命名列的 SQLite 连接。
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    # 保存笔记与作品关联，并用绝对时间保存统计点。
    def register(self, work_id, data):
        store = PublishWorksStore(self.home)
        work = store.get(work_id)
        if not work or "xiaohongshu" not in work.get("platforms", []):
            raise ValueError("请选择含小红书发布目标的作品")
        if not isinstance(data, dict):
            raise ValueError("发布记录必须为 JSON 对象")
        post_url = normalize_note_url(data.get("post_url", ""))
        try:
            moment = datetime.fromisoformat(data.get("published_at", ""))
            if moment.utcoffset() is None:
                raise ValueError
            published_at = int(moment.timestamp())
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise ValueError("发布时间需要包含时区，例如 2026-12-10T20:00:00+08:00") from exc
        if published_at > time.time() + 60:
            raise ValueError("发布时间不能在将来")
        offsets = data.get("hours", [1, 24, 72, 168])
        if (not isinstance(offsets, list) or not 1 <= len(offsets) <= 20
                or any(type(value) is not int or not 1 <= value <= 8760 for value in offsets)):
            raise ValueError("请输入 1 到 20 个统计时间点，每个为发布后 1 至 8760 小时")
        now = int(time.time())
        try:
            with closing(self._db()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute("SELECT * FROM note_publication WHERE work_id=?", (work_id,)).fetchone()
                if existing and (existing["post_url"], existing["published_at"]) != (post_url, published_at):
                    raise ValueError("该作品已绑定笔记及发布时间")
                db.execute("INSERT OR IGNORE INTO note_publication VALUES (?, ?, ?)", (work_id, post_url, published_at))
                if not db.execute("SELECT 1 FROM note_publication WHERE work_id=?", (work_id,)).fetchone():
                    raise ValueError("该笔记链接已关联其他作品")
                db.executemany("""
                    INSERT OR IGNORE INTO note_collection(work_id, due_at, next_at, error) VALUES (?, ?, ?, ?)
                """, [(work_id, due, max(now, due), "注册时已错过该时间点" if due < now else "")
                      for due in sorted({published_at + offset * 3600 for offset in offsets})])
                db.execute("""
                    UPDATE note_collection SET attempts=3
                    WHERE work_id=? AND error='注册时已错过该时间点'
                """, (work_id,))
        except sqlite3.IntegrityError as exc:
            raise ValueError("该笔记链接已关联其他作品") from exc
        if (work.get("platform_status") or {}).get("xiaohongshu") != "metrics_recorded":
            store.set_platform_status(work_id, "xiaohongshu", "user_done")
        return self.get(work_id)

    # 返回发布记录及统计时间、结果和失败信息。
    def get(self, work_id):
        with closing(self._db()) as db:
            publication = db.execute("SELECT * FROM note_publication WHERE work_id=?", (work_id,)).fetchone()
            jobs = db.execute("""
                SELECT j.*, m.ts AS collected_at, m.views, m.likes, m.comments, m.shares, m.collects
                FROM note_collection j LEFT JOIN metric_snapshot m ON m.id=j.snapshot_id
                WHERE j.work_id=? ORDER BY j.due_at
            """, (work_id,)).fetchall()
            snapshots = db.execute("""
                SELECT id, ts, views, likes, comments, shares, collects, source
                FROM metric_snapshot WHERE work_id=? AND platform='xiaohongshu' ORDER BY ts, id
            """, (work_id,)).fetchall()
            # 浏览器只显示部分计数时单独合并，历史分析仍仅使用完整快照。
            rows=[dict(row) for row in snapshots]
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='creator_observation'").fetchone():
                for entry in db.execute("SELECT ts,metrics FROM creator_observation WHERE work_id=?", (work_id,)):
                    values=json.loads(entry["metrics"])
                    if len(values)<len(METRICS):
                        rows.append({"ts":entry["ts"],"source":"browser_partial",**values})
                rows.sort(key=lambda row:row["ts"])
        return {"publication": dict(publication) if publication else None,
                "jobs": [dict(job) for job in jobs], "snapshots": rows,
                "collector_configured": bool(self.collector or self.port)}

    # 保存从创作后台抄录的历史累计值，同一时刻重复导入时更新该行。
    def import_snapshots(self, work_id, data):
        rows = data.get("snapshots") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
            raise ValueError("每次可导入 1 至 500 行数据")
        works = PublishWorksStore(self.home)
        work = works.get(work_id)
        if not work or "xiaohongshu" not in work.get("platforms", []):
            raise ValueError("找不到对应的小红书作品")
        now = time.time()
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            post = db.execute("SELECT * FROM note_publication WHERE work_id=?", (work_id,)).fetchone()
            if not post:
                raise ValueError("请先登记已发布笔记")
            seen = set()
            for index, row in enumerate(rows, 1):
                try:
                    moment = datetime.fromisoformat(row["at"])
                    if moment.utcoffset() is None:
                        raise ValueError
                    stamp = int(moment.timestamp())
                except (TypeError, KeyError, ValueError, OverflowError, OSError) as exc:
                    raise ValueError(f"第 {index} 行时间格式无效，请保留时区") from exc
                if stamp in seen or not post["published_at"] <= stamp <= now:
                    raise ValueError(f"第 {index} 行时间重复，或超出发布至今的范围")
                seen.add(stamp)
                counts = {name: row.get(name) for name in METRICS}
                if any(type(value) is not int or not 0 <= value <= 10**12 for value in counts.values()):
                    raise ValueError(f"第 {index} 行需要五项非负整数")
                values = (*counts.values(), compute_heat(**counts))
                existing = db.execute("""
                    SELECT id FROM metric_snapshot
                    WHERE work_id=? AND platform='xiaohongshu' AND ts=? AND source='creator_import'
                """, (work_id, stamp)).fetchone()
                if existing:
                    db.execute("""
                        UPDATE metric_snapshot SET views=?,likes=?,comments=?,shares=?,collects=?,heat=? WHERE id=?
                    """, (*values, existing["id"]))
                else:
                    db.execute("""
                        INSERT INTO metric_snapshot(ts,platform,work_id,title,post_url,views,likes,comments,
                            shares,collects,heat,source)
                        VALUES (?, 'xiaohongshu', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'creator_import')
                    """, (stamp, work_id, work["title"], post["post_url"], *values))
        works.set_platform_status(work_id, "xiaohongshu", "metrics_recorded")
        return self.get(work_id)

    # POST 到管理员在本机配置的适配器，作品链接只作为请求数据。
    def _fetch(self, post_url):
        if self.collector:
            return self.collector(post_url)
        connection = http.client.HTTPConnection("127.0.0.1", int(self.port), timeout=8)
        try:
            body = json.dumps({"platform": "xiaohongshu", "post_url": post_url})
            connection.request("POST", "/metrics", body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"数据适配器返回 HTTP {response.status}")
            raw = response.read(65_537)
            if len(raw) > 65_536:
                raise ValueError("数据适配器响应过大")
            return json.loads(raw)
        finally:
            connection.close()

    # 领取一个到期任务，失败最多重试两次，成功与指标入库在同一事务完成。
    def tick(self):
        if not (self.collector or self.port):
            return False
        now = int(time.time())
        with closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("""
                SELECT j.*, n.post_url FROM note_collection j JOIN note_publication n USING(work_id)
                WHERE snapshot_id IS NULL AND attempts < 3 AND next_at <= ? ORDER BY next_at, id LIMIT 1
            """, (now,)).fetchone()
            if not job:
                return False
            db.execute("UPDATE note_collection SET next_at=? WHERE id=?", (now + 900, job["id"]))
        try:
            payload = self._fetch(job["post_url"])
            if (not isinstance(payload, dict)
                    or any(type(payload.get(name)) is not int or not 0 <= payload[name] <= 10**12 for name in METRICS)):
                raise ValueError("统计来源必须返回阅读、点赞、评论、分享和收藏五项计数")
            counts = {name: payload[name] for name in METRICS}
        except (OSError, ValueError, OverflowError, http.client.HTTPException) as exc:
            error = str(exc) if type(exc) is ValueError else "数据适配器暂时不可用或返回的数据无效"
            with closing(self._db()) as db, db:
                db.execute("UPDATE note_collection SET attempts=attempts+1, error=? WHERE id=?", (error, job["id"]))
            return True
        store = PublishWorksStore(self.home)
        work = store.get(job["work_id"]) or {}
        collected_at = int(time.time())
        with closing(self._db()) as db, db:
            snapshot = db.execute("""
                INSERT INTO metric_snapshot(ts,platform,work_id,title,post_url,views,likes,comments,
                    shares,collects,heat,source,note)
                VALUES (?, "xiaohongshu", ?, ?, ?, ?, ?, ?, ?, ?, ?, "scheduled", ?)
            """, (collected_at, job["work_id"], work.get("title", ""), job["post_url"],
                  *(counts[name] for name in METRICS), compute_heat(**counts), str(job["due_at"])))
            db.execute("UPDATE note_collection SET snapshot_id=?, error='' WHERE id=?", (snapshot.lastrowid, job["id"]))
        if work:
            store.set_platform_status(job["work_id"], "xiaohongshu", "metrics_recorded")
        return True

    # 启动统计工作线程。
    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="pyclaw-note-tracking", daemon=True)
        self.thread.start()

    # 轮询到期任务，遇到数据库错误时等下一次轮询。
    def _run(self):
        while not self.stop_event.is_set():
            try:
                if self.tick():
                    continue
            except sqlite3.Error:
                pass
            self.stop_event.wait(20)

    # 停止线程并等待当前请求退出。
    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=10)
