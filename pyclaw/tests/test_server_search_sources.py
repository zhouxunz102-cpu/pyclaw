from __future__ import annotations

import unittest

from pyclaw.llm.llm_search import server_search_sources


class TestServerSearchSources(unittest.TestCase):
    def test_deepseek_message_shape(self):
        raw = {
            "choices": [
                {
                    "message": {
                        "content": "answer",
                        "server_tool_calls": [
                            {
                                "calls": [
                                    {
                                        "type": "deepseek_web_search",
                                        "kind": "search",
                                        "sources": [
                                            {"title": "Doc", "url": "https://api-docs.deepseek.com/updates"},
                                        ],
                                    }
                                ]
                            }
                        ],
                        "annotations": [
                            {
                                "type": "url_citation",
                                "url_citation": {
                                    "url": "https://example.com/x",
                                    "title": "Ex",
                                },
                            }
                        ],
                    }
                }
            ]
        }
        urls = {item["url"] for item in server_search_sources(raw)}
        self.assertIn("https://api-docs.deepseek.com/updates", urls)
        self.assertIn("https://example.com/x", urls)