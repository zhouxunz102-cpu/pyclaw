"""搜索后端：必应解析与配置路由。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pyclaw.search.providers import _filter_relevant, _focus_terms, parse_bing_html, search_web

_BING_SNIPPET = """
<li class="b_algo"><h2><a href="https://example.com/a">示例标题</a></h2>
<div class="b_caption"><p>摘要一句</p></div></li>
"""


class TestSearchProviders(unittest.TestCase):
    def test_focus_terms_strips_question_prefix(self) -> None:
        terms = _focus_terms("什么是世界循环")
        self.assertIn("世界循环", terms)

    def test_filter_drops_irrelevant_dictionary_hits(self) -> None:
        junk = [
            {"title": "什么（汉语词语）_百度百科", "url": "https://baike.baidu.com", "snippet": ""},
            {"title": "世界循环与叙事结构", "url": "https://example.com", "snippet": "讨论世界循环"},
        ]
        kept = _filter_relevant(junk, ["世界循环"])
        self.assertEqual(len(kept), 1)
        self.assertIn("世界循环", kept[0]["title"])

    def test_parse_bing_html(self) -> None:
        rows = parse_bing_html(_BING_SNIPPET, limit=3)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://example.com/a")
        self.assertIn("示例", rows[0]["title"])

    def test_bing_provider_called(self) -> None:
        cfg = {"search": {"provider": "bing_cn", "fallback_provider": ""}}
        fake = [{"title": "t", "url": "https://x", "snippet": "s"}]
        with patch("pyclaw.search.providers._search_bing", return_value=fake) as fn:
            rows, err = search_web("查询", limit=3, config=cfg)
        self.assertEqual(err, "")
        self.assertEqual(rows, fake)
        fn.assert_called_once()

    def test_fallback_on_primary_failure(self) -> None:
        cfg = {"search": {"provider": "bing_cn", "fallback_provider": "duckduckgo"}}
        fake = [{"title": "d", "url": "https://d", "snippet": ""}]
        with patch("pyclaw.search.providers._search_bing", side_effect=OSError("bing down")), patch(
            "pyclaw.search.providers._search_duckduckgo", return_value=fake,
        ) as ddg:
            rows, err = search_web("q", config=cfg)
        self.assertEqual(err, "")
        self.assertEqual(rows, fake)
        ddg.assert_called_once()