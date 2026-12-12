"""用临时网关和本地创作页面验收小红书只读同步。"""

import os
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

from pyclaw.desktop.installation import personal_gateway
from pyclaw.desktop.xhs import CN, Creator
from pyclaw.desktop.xhs_browser import ORIGIN, read_pages
from pyclaw.publish.note_tracking import NoteTracking

from .helpers import temp_dir


# 在隔离浏览器拦截测试文档请求，绝不访问真实账号。
def fixture(home, interactive, stop):
    from playwright.sync_api import sync_playwright

    now = datetime.now(CN)
    html = "<meta charset=utf-8><div>小红书号：demo_studio</div><table><thead><tr><th>笔记</th><th>发布时间</th><th>观看</th><th>点赞</th><th>评论</th><th>分享</th><th>收藏</th></tr></thead><tbody>"
    for i, (title, views) in enumerate(
        [
            ("海边散步的三个取景点", "9,296"),
            ("傍晚的城市漫游指南", "5,410"),
            ("清晨的街角花店", "2,950"),
            ("用自然光拍好一杯咖啡", "1,702"),
        ]
    ):
        stamp = (now - timedelta(hours=20 - i)).strftime("%Y-%m-%d %H:%M")
        nid = "abcd"[i] * 24
        html += f'<tr><td><a href="https://www.xiaohongshu.com/explore/{nid}?token=hidden">{title}</a></td><td>{stamp}</td><td>{views}</td><td>{772 - i * 200}</td><td>{80 - i * 20}</td><td>{142 - i * 40}</td><td>{385 - i * 100}</td></tr>'
    html += "</tbody></table>"
    with patch.dict(os.environ, {"TEMP": str(home), "TMP": str(home)}), sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            page = browser.new_page()
            page.route(
                "**/*",
                lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=html),
            )
            page.goto(ORIGIN + "/test")
            return read_pages(page)
        finally:
            browser.close()


# 构造定时测试的单篇笔记。
def sample():
    return {
        "account": "studio",
        "notes": [
            {
                "title": "周末",
                "id": "c" * 24,
                "date": (datetime.now(CN) - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"),
                "metrics": dict(views=12, likes=6, collects=2, comments=1, shares=0),
            }
        ],
    }


class TestCreator(unittest.TestCase):
    # 首次修正缺失字段后，后续页面同步复用同一关联。
    def test_missing(self):
        with temp_dir() as home:
            c = Creator(NoteTracking(home))
            payload = sample()
            note = payload["notes"][0]
            stamp = note["date"]
            note.update(date=stamp[:10], id="")
            c.command("import", payload)
            self.assertFalse(c.store.list_works())
            c.command(
                "complete",
                dict(
                    url="https://www.xiaohongshu.com/explore/" + "d" * 24,
                    title="周末",
                    date=stamp[:10],
                    published=stamp,
                ),
            )
            c.command("import", payload)
            self.assertEqual(len(c.store.list_works()), 1)
            self.assertTrue(c.status()["notes"][0]["work_id"])

    # 检查扩展配对、刷新请求和解除授权后的失效行为。
    def test_live(self):
        import time

        with temp_dir() as home:
            creator = Creator(NoteTracking(home))
            data = sample()
            data["live"] = True
            token = creator.command("import", data)["session"]
            with self.assertRaises(PermissionError):
                creator.extension("invalid", {})
            creator.command("sync", None)
            for _ in range(100):
                request = creator.extension(token, {})["request"]
                if request:
                    break
                time.sleep(0.02)
            self.assertTrue(request)
            data["notes"][0]["metrics"]["likes"] = 11
            creator.extension(token, {"request": request, "payload": data})
            with creator.lock:
                self.assertEqual(creator.status()["notes"][0]["metrics"]["likes"], 11)
            creator.command("disconnect", None)
            with self.assertRaises(PermissionError):
                creator.extension(token, {})

    # 确认真实浏览器的可见表格提取、链接脱敏及模型工具调用。
    def test_browser_and_model(self):
        with temp_dir() as home, personal_gateway(home) as c:
            c.creator.reader = fixture
            self.assertEqual(c.creator.sync(True), 4)
            row = c.creator.status()["notes"][0]
            self.assertEqual(row["metrics"]["views"], 9296)
            self.assertNotIn("hidden", str(row))
            events = dict(c.stream_chat("agent:main:creator", "读取小红书作品数据"))
            self.assertIn("9296", events["done"]["reply"])

    # 验证工作台重启后定时刷新、同秒去重及不跨账号混入。
    def test_resume(self):
        with temp_dir() as home:
            tracking = NoteTracking(home)
            payload = sample()
            creator = Creator(tracking, lambda *_: payload)
            creator.sync(True)
            s = creator.status()
            wid = s["notes"][0]["work_id"]
            with patch("time.time", return_value=s["last_sync"] + 3610):
                creator = Creator(tracking, lambda *_: payload)
                creator.tick()
                creator.sync()
                self.assertEqual(len(tracking.get(wid)["snapshots"]), 2)
                creator.command("interval", 0)
            with patch("time.time", return_value=s["last_sync"] + 9000):
                creator.tick()
                self.assertEqual(len(tracking.get(wid)["snapshots"]), 2)
            payload["account"] = "other"
            with self.assertRaisesRegex(ValueError, "账号"):
                creator.sync()

    # 真实卡片结构中置顶标签、嵌套行和图标顺序不能影响编号、标题及指标。
    def test_creator_cards(self):
        from playwright.sync_api import sync_playwright

        html = """<div class="user-info"><span class="name-box">示例</span></div>
        <div class="note-card" data-impression='{"noteId":"aaaaaaaaaaaaaaaaaaaaaaaa"}'>
        <div>置顶</div><span class="note-card__title">周末</span>
        <div class="note-card__row">2026-01-01 12:34</div>
        <div class="note-card__stat"><svg><path d="M3.25611 3.91336"/></svg>7</div>
        <div class="note-card__stat"><svg><path d="M3.18233 10.985"/></svg>0</div>
        <div class="note-card__stat"><svg><path d="M1 2"/></svg>91</div></div>"""
        with temp_dir() as home, patch.dict(os.environ, {"TEMP": str(home), "TMP": str(home)}), sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page()
                page.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body=html))
                page.goto(ORIGIN + "/new/note-manager")
                result = read_pages(page)
                self.assertEqual(result["account"], "示例")
                self.assertEqual(result["notes"], [dict(id="a"*24, title="周末", date="2026-01-01 12:34", metrics={"likes":7,"comments":0})])
            finally:
                browser.close()

    # 同名作品必须确认，不覆盖文稿，缺失计数不能补零。
    def test_ambiguous(self):
        with temp_dir() as home:
            c = Creator(NoteTracking(home))
            for i in ["one", "two"]:
                c.store.upsert_from_prepare(
                    work_id=i, title="周末", body="原文", platforms=["xiaohongshu"]
                )
            payload = sample()
            del payload["notes"][0]["metrics"]["likes"]
            c.command("import", payload)
            self.assertEqual(len(c.status()["notes"][0]["choices"]), 2)
            c.command("associate", {"id": "c" * 24, "work_id": "two"})
            self.assertEqual(c.store.get("two")["body"], "原文")
            self.assertNotIn("likes", c.tracking.get("two")["snapshots"][0])
            self.assertFalse(c.tracking.get("one")["publication"])

    # 校验作品概览只返回当前账号的数据，封面读取禁止任意路径。
    def test_portfolio(self):
        with temp_dir() as home:
            c = Creator(NoteTracking(home))
            c.command("import", sample())
            row = c.status()["notes"][0]
            points = c.command("history", None)[row["work_id"]]
            self.assertEqual(points[0]["views"], 12)
            folder = c.home / "xhs-covers"
            folder.mkdir()
            (folder / (row["id"] + ".jpg")).write_bytes(b"image")
            self.assertTrue(c.command("cover", row["id"]).startswith("data:image/jpeg"))
            with self.assertRaises(ValueError):
                c.command("cover", "../test")
            self.assertEqual(c.command("cover", "d"*24), "")
            with closing(c.tracking._db()) as db, db:
                db.execute("UPDATE creator_state SET account='other',rows_json='[]'")
            self.assertFalse(c.command("history", None))
            self.assertFalse(c.command("cover", row["id"]))

    # 检查唯一匹配以及登记后到期计划执行。
    def test_due(self):
        with temp_dir() as home:
            payload = sample()
            c = Creator(NoteTracking(home), lambda *_: payload)
            c.store.upsert_from_prepare(
                work_id="one", title="周末", body="保留", platforms=["xiaohongshu"]
            )
            c.sync(True)
            self.assertEqual(c.status()["notes"][0]["work_id"], "one")
            ts = c.status()["last_sync"]
            with closing(c.tracking._db()) as db, db:
                db.execute(
                    "UPDATE note_collection SET due_at=?,next_at=? WHERE id=2", (ts + 300, ts + 300)
                )
            with patch("time.time", return_value=ts + 301):
                c.tick()
                self.assertTrue(c.tracking.get("one")["jobs"][1]["collected_at"])
