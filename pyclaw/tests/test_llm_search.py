"""模型自带联网搜索配置。"""

from __future__ import annotations

import unittest

from pyclaw.config import Config
from pyclaw.llm.llm_search import prepare_search_request, use_local_web_search
from pyclaw.llm.openai_compat import OpenAICompatProvider

from .helpers import TempHome


class TestLlmSearch(unittest.TestCase):
    def test_default_mode_is_llm(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        cfg = home.runtime().config
        self.assertFalse(use_local_web_search(cfg))

    def test_deepseek_native_tools(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        cfg = Config(home.runtime().config.raw, home.path)
        cfg.set("agent.provider", "deepseek")
        provider = OpenAICompatProvider(
            base_url="https://api.deepseek.com/v1", model="deepseek-flash", label="deepseek",
        )
        req = prepare_search_request(cfg, provider)
        types = {t.get("type") for t in req.native_tools}
        self.assertIn("deepseek_web_search", types)

    def test_local_mode_enables_web_search_tool(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        from pyclaw.features.core import _core_tools
        from pyclaw.security.policy import Policy

        cfg = home.runtime().config
        cfg.set("search.mode", "local")
        names = {t.name for t in _core_tools(Policy(cfg), None, cfg)}
        self.assertIn("web_search", names)