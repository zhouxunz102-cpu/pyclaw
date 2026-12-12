"""消息里的图片引用检测与模型路由。"""

from __future__ import annotations

import unittest

from pyclaw.llm.catalog import ModelCatalog
from pyclaw.llm.message_media import message_references_images

from .helpers import TempHome


class TestMessageMedia(unittest.TestCase):
    def test_detects_paths_and_markers(self):
        self.assertTrue(message_references_images(r"C:\photos\a.PNG"))
        self.assertTrue(message_references_images("附件路径（备稿可引用）：\n- /tmp/x.jpg"))
        self.assertFalse(message_references_images("今天天气怎么样"))

    def test_resolve_for_message_uses_chat_when_multimodal(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        config = home.runtime().config
        catalog = ModelCatalog(config)
        catalog.connect({
            "provider": "deepseek",
            "model": "deepseek-flash",
            "api_key": "sk-test",
        })
        chat_id = next(i for i in catalog.items if i != "default")
        config.set("models.priority", {"chat": chat_id, "image_gen": ""})
        resolved = catalog.resolve_for_message(chat_id, "请看 C:\\a.jpg")
        self.assertEqual(resolved, chat_id)

    def test_resolve_falls_back_to_legacy_vision_priority(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        config = home.runtime().config
        catalog = ModelCatalog(config)
        catalog.connect({
            "provider": "deepseek",
            "model": "deepseek-v4-pro",
            "api_key": "sk-chat",
        })
        catalog.connect({
            "provider": "qwen",
            "model": "qwen-vl-plus",
            "api_key": "sk-vl",
        })
        chat_id = next(i for i in catalog.items if catalog.items[i]["model"] == "deepseek-v4-pro")
        vl_id = next(i for i in catalog.items if catalog.items[i]["model"] == "qwen-vl-plus")
        config.set("models.priority", {"chat": chat_id, "vision": vl_id, "image_gen": ""})
        self.assertEqual(
            catalog.resolve_for_message(chat_id, "分析图片 · foo.png"),
            vl_id,
        )