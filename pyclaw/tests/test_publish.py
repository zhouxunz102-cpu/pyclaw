"""自媒体发布前确认卡与 prepare_publish 工具。"""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from pyclaw.agent.types import Message
from pyclaw.gateway.webchat import WEBCHAT_HTML, webchat_page
from pyclaw.llm.mock import MockProvider
from pyclaw.publish.cards import build_publish_card, build_publish_work, parse_model_payload, render_model_text
from pyclaw.publish.copy_adapt import cards_have_variants, generate_platform_overrides
from pyclaw.publish.persona_store import PublishPersonaStore
from pyclaw.publish.audience_inference import infer_audience_from_history
from pyclaw.tools.persona_tools import (
    AdaptPublishCopyTool,
    InferAudienceFromHitsTool,
    UpdatePublishPersonaTool,
)
from pyclaw.publish.analytics_store import PublishAnalyticsStore, compute_heat
from pyclaw.publish.heat_analysis import analyze_publish_heat, compare_work_platforms, seed_demo_metrics
from pyclaw.publish.launchers import cache_path, load_cache, resolve_launchers
from pyclaw.publish.work_prepare import prepare_work_publish
from pyclaw.publish.works_store import PublishWorksStore, seed_demo_work
from pyclaw.tools.publish_tools import (
    AnalyzePublishHeatTool,
    ComparePublishWorkTool,
    PreparePublishTool,
    RecordPublishMetricsTool,
)

from .helpers import TempHome, tool_context


class TestPublishWorks(unittest.TestCase):
    def test_prepare_registers_work(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        tool = PreparePublishTool()
        result = tool.run(
            {
                "platforms": ["weibo", "xiaohongshu"],
                "title": "测试稿",
                "body": "正文",
            },
            ctx,
        )
        self.assertTrue(result.ok)
        wid = result.meta["work_id"]
        work = PublishWorksStore(tmp.path).get(wid)
        self.assertIsNotNone(work)
        assert work is not None
        self.assertEqual(work["title"], "测试稿")
        self.assertEqual(set(work["platforms"]), {"weibo", "xiaohongshu"})

    def test_prepare_from_library_regenerates_cards(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        seed_demo_work(tmp.path)
        result = prepare_work_publish(tmp.path, "demo-work-001")
        self.assertTrue(result.get("cards"))
        self.assertEqual(result["work_id"], "demo-work-001")
        self.assertEqual(len(result["cards"]), 4)
        self.assertTrue(all(c.get("work_id") == "demo-work-001" for c in result["cards"]))

    def test_prepare_with_persona_adapt_variants(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        PublishPersonaStore(tmp.path).save({"niche": "通勤穿搭", "tone": "亲切"})
        ctx = tool_context(tmp.runtime())
        result = PreparePublishTool().run(
            {
                "platforms": ["weibo", "xiaohongshu"],
                "title": "秋冬叠穿",
                "body": "大衣+针织+直筒裤\n羽绒服+卫衣",
                "adapt_from_personas": True,
            },
            ctx,
        )
        self.assertTrue(result.ok)
        cards = result.meta["cards"]
        self.assertTrue(cards_have_variants(cards))
        work = PublishWorksStore(tmp.path).get(result.meta["work_id"])
        assert work is not None
        self.assertTrue(work.get("platform_overrides"))

    def test_infer_audience_from_hits(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        seed_demo_metrics(tmp.path)
        store = PublishAnalyticsStore(tmp.path)
        wid = "low-work-002"
        now = int(time.time())
        for plat in ("douyin", "weibo"):
            store.record(
                platform=plat,
                work_id=wid,
                title="普通日常记录",
                views=200,
                likes=5,
                comments=1,
                ts=now - 3600,
            )
        payload = infer_audience_from_history(tmp.path, days=90, hit_percentile=70, apply=True)
        self.assertTrue(any(p.get("has_data") for p in payload.get("platforms") or []))
        self.assertTrue(payload.get("applied"))
        personas = PublishPersonaStore(tmp.path).load()
        douyin = (personas.get("platforms") or {}).get("douyin") or {}
        self.assertIn("数据推断", douyin.get("audience_persona") or "")
        self.assertIsInstance(douyin.get("audience_evidence"), dict)

    def test_infer_audience_tool(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        result = InferAudienceFromHitsTool().run({"include_demo": True, "apply": True}, ctx)
        self.assertTrue(result.ok)
        self.assertEqual(result.meta.get("kind"), "audience_inference")

    def test_adapt_publish_copy_tool(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        UpdatePublishPersonaTool().run({"niche": "数码测评"}, ctx)
        out = AdaptPublishCopyTool().run(
            {"title": "耳机评测", "body": "降噪不错，佩戴舒适。", "platforms": ["weibo", "bilibili"]},
            ctx,
        )
        self.assertTrue(out.ok)
        overrides = out.meta.get("platform_overrides") or {}
        self.assertIn("weibo", overrides)
        self.assertNotEqual(overrides["weibo"].get("body"), overrides["bilibili"].get("body"))

    def test_prepare_from_library_subset_platforms(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        seed_demo_work(tmp.path)
        result = prepare_work_publish(tmp.path, "demo-work-001", platforms=["weibo", "douyin"])
        self.assertEqual(len(result["cards"]), 2)
        platforms = {c["platform"] for c in result["cards"]}
        self.assertEqual(platforms, {"weibo", "douyin"})
        work = result["work"]
        assert work is not None
        self.assertEqual(work["platforms"], ["weibo", "douyin"])
        self.assertNotIn("bilibili", work.get("platform_status") or {})

    def test_metrics_updates_platform_status(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        prep = PreparePublishTool().run(
            {"platform": "bilibili", "title": "t", "body": "b"},
            ctx,
        )
        wid = prep.meta["work_id"]
        RecordPublishMetricsTool().run(
            {"platform": "bilibili", "work_id": wid, "views": 10, "likes": 1, "comments": 0},
            ctx,
        )
        work = PublishWorksStore(tmp.path).get(wid)
        assert work is not None
        self.assertEqual(work["platform_status"]["bilibili"], "metrics_recorded")


class TestPublishCard(unittest.TestCase):
    def test_build_card_has_confirm_fields(self) -> None:
        card = build_publish_card(
            platform="weibo",
            title="标题",
            body="正文内容",
            account="@test",
            media_paths=["/tmp/a.jpg"],
            tags=["话题"],
        )
        self.assertEqual(card["kind"], "publish_confirm")
        self.assertEqual(card["platform"], "weibo")
        self.assertFalse(card["performed"])
        self.assertIn("weibo.com", card["publish_url"])
        self.assertIn("正文内容", card["copy_text"])
        self.assertEqual(card["media"][0]["kind"], "image")

    def test_unknown_platform_raises(self) -> None:
        with self.assertRaises(ValueError):
            build_publish_card(platform="tiktok", title="t", body="b")

    def test_multi_platform_work_shares_work_id(self) -> None:
        work = build_publish_work(
            platforms=["weibo", "xiaohongshu", "weibo"],
            title="同一篇",
            body="正文",
        )
        self.assertEqual(work["kind"], "publish_work")
        self.assertEqual(len(work["cards"]), 2)
        self.assertEqual(work["cards"][0]["work_id"], work["cards"][1]["work_id"])

    def test_render_and_parse_roundtrip(self) -> None:
        card = build_publish_card(platform="xiaohongshu", title="t", body="b")
        text = render_model_text(card)
        parsed = parse_model_payload(text)
        self.assertEqual(parsed["kind"], "publish_confirm")
        self.assertEqual(parsed["title"], "t")


class TestPreparePublishTool(unittest.TestCase):
    def test_tool_returns_publish_confirm_display(self) -> None:
        home = TempHome()
        self.addCleanup(home.cleanup)
        ctx = tool_context(home.runtime())
        tool = PreparePublishTool()
        result = tool.run(
            {
                "platforms": ["bilibili", "weibo"],
                "title": "教程",
                "body": "第一步…",
                "tags": ["Python"],
            },
            ctx,
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.display, "publish_confirm")
        self.assertEqual(len(result.meta["cards"]), 2)
        platforms = {c["platform"] for c in result.meta["cards"]}
        self.assertEqual(platforms, {"bilibili", "weibo"})
        self.assertIn("publish_work", result.content)


class TestMockPublish(unittest.TestCase):
    def test_mock_routes_publish_intent(self) -> None:
        from pyclaw.tools import build_registry

        home = TempHome()
        self.addCleanup(home.cleanup)
        runtime = home.runtime()
        registry = build_registry(runtime.config, runtime.policy)
        tools = registry.specs()
        provider = MockProvider()
        response = provider.complete(
            [Message.user("帮我把这篇发小红书")],
            tools=tools,
        )
        self.assertTrue(response.tool_calls)
        self.assertEqual(response.tool_calls[0].name, "prepare_publish")


class TestPublishAnalytics(unittest.TestCase):
    def test_record_and_analyze_trend(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        store = PublishAnalyticsStore(tmp.path)
        now = int(time.time())
        store.record(platform="weibo", views=100, likes=10, comments=2, work_id="w1", ts=now - 86400)
        store.record(platform="weibo", views=200, likes=20, comments=4, work_id="w1", ts=now - 3600)
        payload = analyze_publish_heat(tmp.path, days=30, platform="weibo")
        row = payload["platforms"][0]
        self.assertTrue(row["has_data"])
        self.assertEqual(row["trend"], "up")
        self.assertGreater(row["change_pct"]["heat"], 0)

    def test_heat_formula(self) -> None:
        self.assertEqual(compute_heat(views=100, likes=10, comments=2, shares=1, collects=3), 196.0)

    def test_analyze_tool_returns_card(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        tool = AnalyzePublishHeatTool()
        result = tool.run({"days": 30, "include_demo": True}, ctx)
        self.assertTrue(result.ok)
        self.assertEqual(result.display, "publish_heat")
        self.assertEqual(result.meta["analysis"]["kind"], "publish_heat")

    def test_record_tool(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        tool = RecordPublishMetricsTool()
        result = tool.run(
            {"platform": "douyin", "views": 1, "likes": 2, "comments": 0},
            ctx,
        )
        self.assertTrue(result.ok)

    def test_compare_work_four_platforms(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        seed_demo_metrics(tmp.path)
        payload = compare_work_platforms(tmp.path, work_id="demo-work-001", days=30)
        self.assertEqual(payload["kind"], "publish_compare")
        self.assertEqual(len(payload["metrics"]), 3)
        heat_bars = next(m for m in payload["metrics"] if m["key"] == "heat")
        with_data = [b for b in heat_bars["bars"] if b["has_data"]]
        self.assertEqual(len(with_data), 4)
        by_platform = {b["platform"]: b["value"] for b in with_data}
        self.assertGreater(by_platform["douyin"], by_platform["bilibili"])
        self.assertGreater(max(by_platform.values()), 0)

    def test_compare_tool_display(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        tool = ComparePublishWorkTool()
        result = tool.run({"work_id": "demo-work-001", "include_demo": True}, ctx)
        self.assertEqual(result.display, "publish_compare")
        self.assertEqual(result.meta["comparison"]["kind"], "publish_compare")


class TestNoteTracking(unittest.TestCase):
    # 验证发布登记、重复提交、错过的统计点和指标入库。
    def test_collects_due_note_once(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import Mock, patch

        from pyclaw.publish.note_tracking import NoteTracking

        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        works = PublishWorksStore(tmp.path)
        works.upsert_from_prepare(work_id="note", title="Example", body="Body", platforms=["xiaohongshu"])
        source = Mock(return_value={"views": 120, "likes": 8, "comments": 2, "shares": 1, "collects": 4})
        tracking = NoteTracking(tmp.path, collector=source)
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        post = "https://www.xiaohongshu.com/explore/0123456789abcdef01234567"
        data = {"post_url": post + "?xsec_token=private", "hours": [1, 24],
                "published_at": (now - timedelta(hours=2)).isoformat()}
        with patch("pyclaw.publish.note_tracking.time.time", return_value=now.timestamp()):
            tracking.register("note", data)
            status = tracking.register("note", data)
            self.assertEqual(status["publication"]["post_url"], post)
            self.assertEqual(len(status["jobs"]), 2)
            self.assertFalse(tracking.tick())
        self.assertEqual(works.get("note")["platform_status"]["xiaohongshu"], "user_done")
        with patch("pyclaw.publish.note_tracking.time.time", return_value=(now + timedelta(hours=22)).timestamp()):
            self.assertTrue(tracking.tick())
            self.assertFalse(tracking.tick())
        source.assert_called_once_with(post)
        missed, snapshot = tracking.get("note")["jobs"]
        self.assertIsNone(missed["snapshot_id"])
        self.assertEqual(snapshot["views"], 120)
        self.assertEqual(snapshot["collects"], 4)
        self.assertEqual(works.get("note")["platform_status"]["xiaohongshu"], "metrics_recorded")


class TestPublishLaunchers(unittest.TestCase):
    def test_cache_avoids_repeat_scan(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        home = tmp.path
        calls = {"n": 0}

        def fake_scan(platform: str) -> dict:
            calls["n"] += 1
            return {
                "platform": platform,
                "platform_name": platform,
                "has_app": False,
                "mode": "browser",
                "detected_via": "none",
                "protocol": "",
                "exe_path": "",
                "app_open": "",
                "browser_url": "https://example.com/",
                "open_url": "https://example.com/",
                "button_label": "浏览器打开发布页",
            }

        with patch("pyclaw.publish.launchers._scan_platform", side_effect=fake_scan):
            first = resolve_launchers(home)
            second = resolve_launchers(home)
        self.assertFalse(first["from_cache"])
        self.assertTrue(second["from_cache"])
        self.assertEqual(calls["n"], 4)
        self.assertTrue(cache_path(home).is_file())
        self.assertIsNotNone(load_cache(home))

    def test_refresh_rescans(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        home = tmp.path
        with patch("pyclaw.publish.launchers._scan_platform", return_value={
            "platform": "weibo",
            "platform_name": "微博",
            "has_app": True,
            "mode": "app",
            "detected_via": "protocol",
            "protocol": "sinaweibo",
            "exe_path": "",
            "app_open": "sinaweibo://",
            "browser_url": "https://weibo.com/",
            "open_url": "sinaweibo://",
            "button_label": "打开微博客户端",
        }):
            resolve_launchers(home)
            refreshed = resolve_launchers(home, refresh=True)
        self.assertFalse(refreshed["from_cache"])
        self.assertTrue(refreshed["platforms"]["weibo"]["has_app"])


class TestWebchatPublishUI(unittest.TestCase):
    def test_html_contains_publish_renderer(self) -> None:
        self.assertIn("renderPublishConfirm", WEBCHAT_HTML)
        self.assertIn("pub-row", WEBCHAT_HTML)
        self.assertIn("renderPublishHeat", WEBCHAT_HTML)
        self.assertIn("renderPublishCompare", WEBCHAT_HTML)
        self.assertIn("panelWorks", WEBCHAT_HTML)
        self.assertIn("loadWorksList", WEBCHAT_HTML)
        self.assertIn("loadCreativeList", WEBCHAT_HTML)
        page = webchat_page()
        self.assertIn("publish_work", page)
        self.assertIn("DEMO_PUBLISH_WORK", page)
        self.assertIn("DEMO_PUBLISH_HEAT", page)
        self.assertIn("DEMO_PUBLISH_COMPARE", page)


if __name__ == "__main__":
    unittest.main()