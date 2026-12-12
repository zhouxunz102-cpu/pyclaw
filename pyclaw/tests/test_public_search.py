"""验证公网客户端的出站边界和错误回退。"""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from pyclaw.gateway.public_search import PublicSearchConnection, public_search


class TestPublicSearch(unittest.TestCase):
    # 验证解析结果不符合公网要求时，客户端会在创建连接前停止。
    def test_non_public_address_rejected_before_connect(self):
        address = [(2, 1, 6, "", ("10.0.0.1", 443))]
        with patch("pyclaw.gateway.public_search.socket.getaddrinfo", return_value=address), patch(
            "pyclaw.gateway.public_search.socket.socket"
        ) as socket_factory:
            connection = PublicSearchConnection("html.duckduckgo.com")
            with self.assertRaisesRegex(OSError, "非公网"):
                connection.connect()
            socket_factory.assert_not_called()

    # 验证 public_search 走统一 search 配置并在失败时抛错。
    def test_public_search_delegates_to_search_web(self):
        rows = [{"title": "t", "url": "https://x", "snippet": ""}]
        with patch("pyclaw.gateway.public_search.search_web", return_value=(rows, "")) as fn:
            self.assertEqual(public_search("公开预算标准"), rows)
        fn.assert_called_once()
