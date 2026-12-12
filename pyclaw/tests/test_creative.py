"""素材与灵感库。"""

from __future__ import annotations

import unittest

from pyclaw.publish.creative_store import CreativeStore, prepare_from_creative, resolve_creative_context
from pyclaw.tools.creative_tools import ComposeFromCreativeTool, ListCreativeItemsTool, SaveCreativeItemTool
from pyclaw.tools.publish_tools import PreparePublishTool

from .helpers import TempHome, tool_context


class TestCreativeStore(unittest.TestCase):
    def test_save_compose_and_prepare(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        store = CreativeStore(tmp.path)
        idea = store.upsert(kind="idea", title="秋冬穿搭灵感", body="想写三套叠穿，主打通勤。")
        mat = store.upsert(
            kind="material",
            title="搭配图",
            body="办公室窗边自然光",
            files=[r"C:\tmp\look1.jpg"],
            tags=["穿搭"],
        )
        bundle = resolve_creative_context(tmp.path, [idea["item_id"], mat["item_id"]])
        self.assertIn("秋冬", bundle.get("body_draft") or "")
        self.assertEqual(len(bundle.get("media_paths") or []), 1)
        self.assertTrue(bundle.get("chat_prompt"))

        ctx = tool_context(tmp.runtime())
        prep = PreparePublishTool().run(
            {
                "title": "",
                "body": "",
                "platform": "weibo",
                "creative_item_ids": [idea["item_id"], mat["item_id"]],
            },
            ctx,
        )
        self.assertTrue(prep.ok)
        self.assertTrue(prep.meta.get("cards"))

    # 验证标签筛选返回完整素材和独立来源链接。
    def test_search_by_category_and_tags(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        store = CreativeStore(tmp.path)
        url = "https://example.com/long-read"
        item = store.upsert(kind="material", title="摘录", body="参考正文",
                            category="Design", tags=["Mood", "夏日"], links=[url])
        store.upsert(kind="material", title="另一条", category="Design", tags=["Mood"])
        result = ListCreativeItemsTool().run(
            {"category": "design", "tags": ["#mood", "夏日"], "limit": 1},
            tool_context(tmp.runtime()),
        )
        self.assertEqual([row["item_id"] for row in result.meta["items"]], [item["item_id"]])
        self.assertEqual(result.meta["items"][0]["body"], "参考正文")
        bundle = resolve_creative_context(tmp.path, [item["item_id"]])
        self.assertIn(url, bundle["chat_prompt"])
        self.assertNotIn(url, bundle["body_draft"])
        with self.assertRaises(ValueError):
            store.upsert(kind="material", links=["file:///private/file.txt"])

    # 行内图与正文分开保存，素材摘录保留位置。
    def test_preserves_inline_image_position(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        store = CreativeStore(tmp.path)
        body = "第一段\n第二段"
        position = {"offset": 4, "file": 0}
        saved = store.upsert(kind="material", body=body, files=["cover.jpg"], inline_images=[position])
        self.assertEqual(store.get(saved["item_id"])["inline_images"], [position])
        bundle = resolve_creative_context(tmp.path, [saved["item_id"]])
        self.assertIn("第一段\n【素材图：cover.jpg】第二段", bundle["body_with_images"])
        self.assertNotIn("【素材图：", bundle["body_draft"])
        with self.assertRaises(ValueError):
            store.upsert(kind="material", body=body, files=["cover.jpg"], inline_images=[{"offset": 80, "file": 0}])

    def test_prepare_from_creative_multi(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        store = CreativeStore(tmp.path)
        a = store.upsert(kind="idea", title="标题A", body="正文A")
        b = store.upsert(kind="material", title="图", body="说明", files=[r"C:\a.jpg"])
        out = prepare_from_creative(
            tmp.path,
            [a["item_id"], b["item_id"]],
            platforms=["weibo", "xiaohongshu"],
        )
        self.assertTrue(out.get("cards"))
        self.assertEqual(len(out["cards"]), 2)
        self.assertEqual(len(out.get("creative_item_ids") or []), 2)

    def test_tools(self) -> None:
        tmp = TempHome()
        self.addCleanup(tmp.cleanup)
        ctx = tool_context(tmp.runtime())
        saved = SaveCreativeItemTool().run(
            {"kind": "idea", "title": "t", "body": "内容"},
            ctx,
        )
        self.assertTrue(saved.ok)
        iid = saved.meta["item"]["item_id"]
        out = ComposeFromCreativeTool().run({"item_ids": [iid]}, ctx)
        self.assertTrue(out.ok)
        self.assertEqual(out.meta.get("kind"), "creative_context")