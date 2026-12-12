"""功能模块开关与组装。"""

from __future__ import annotations

import unittest

from pyclaw.config import Config
from pyclaw.features import collect_tools, feature_enabled, load_builtin_modules
from pyclaw.security.policy import Policy
from pyclaw.tools import build_registry

from .helpers import TempHome


class TestFeatures(unittest.TestCase):
    def test_feature_toggle_publish_tools(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        runtime = home.runtime()
        cfg = runtime.config
        cfg.set("features.publish", False)
        registry = build_registry(cfg, Policy(cfg))
        names = set(registry.names())
        self.assertNotIn("prepare_publish", names)
        self.assertIn("read_file", names)

    def test_collect_respects_orders_flag(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        cfg = home.runtime().config
        cfg.set("features.orders", False)
        load_builtin_modules()
        tools = collect_tools(cfg, Policy(cfg), None)
        names = {t.name for t in tools}
        self.assertNotIn("lookup_orders", names)

    def test_feature_enabled_default(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        cfg = Config.load(home=home.path)
        self.assertTrue(feature_enabled(cfg, "publish"))