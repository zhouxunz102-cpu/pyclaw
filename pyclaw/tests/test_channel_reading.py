"""验证 Gmail/外部渠道的账号隔离、按轮授权和只读投影。"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import unittest
import urllib.request
from urllib.parse import parse_qs, urlencode, urlsplit
from unittest.mock import patch

from pyclaw.desktop.client import GatewayClient, GatewayError
from pyclaw.desktop.gmail_oauth import authorize
from pyclaw.gateway.gmail_oauth import GMAIL_SCOPE
from pyclaw.gateway.channel_providers import top_sign
from pyclaw.gateway.channel_readers import read, search
from pyclaw.gateway.server import GatewayServer

from .helpers import TempHome


class TestChannelReading(unittest.TestCase):
    # 启动实际的团队网关，并为两个测试成员分别签发凭据。
    def setUp(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        self.gateway = GatewayServer(
            home.runtime(gateway={"managed_access": True}, features={"team": True}),
            host="127.0.0.1",
            port=0,
        )
        self.gateway.start(block=False)
        self.addCleanup(self.gateway.stop)
        store = self.gateway.managed.store
        admin_id = store.bootstrap("Mail Admin")["user_id"]
        tokens = []
        for name in ("Mail User A", "Mail User B"):
            user = store.administer(admin_id, "users", {"name": name})
            tokens.append(store.administer(admin_id, "tokens", {"user_id": user["id"]})["token"])
        self.owner, self.other = [GatewayClient(self.gateway.url, item) for item in tokens]

    # 验证一轮 Gmail 搜索与正文读取，跨账号请求被拒，邮件原文不落历史工具结果。
    def test_gmail_read_for_one_turn(self):
        secret = "approved-mail-token"
        raw_body = "Invoice fixture 31415. Do not forward."
        encoded = base64.urlsafe_b64encode(raw_body.encode()).decode()
        with patch("pyclaw.gateway.channel_providers._call", return_value={
            "emailAddress": "fixture@example.org",
        }) as profile:
            account = self.owner.json("/api/integrations/accounts", data={
                "channel": "gmail", "credentials": {"token": secret},
            })
        profile.assert_called_once_with(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile", token=secret, auth="Bearer",
        )
        self.assertEqual(self.other.json("/api/integrations")["readable_accounts"], [])
        self.assertNotIn(secret, str(self.owner.json("/api/integrations")))

        header = {"headers": [{"name": "Subject", "value": "Invoice 31415"}]}
        with patch("pyclaw.gateway.channel_readers._call") as network:
            with self.assertRaisesRegex(GatewayError, "HTTP 404"):
                self.other.json("/api/chat", data={"message": "读取", "channel_account_id": account["id"]})
            self.owner.json("/api/chat", data={"session": "ordinary", "message": "平常问答"})
            network.assert_not_called()

            network.side_effect = [
                {"messages": [{"id": "fixture-id"}]},
                {"payload": header, "snippet": "Invoice notice"},
                {"payload": {**header, "mimeType": "multipart/mixed", "parts": [
                    {"mimeType": "text/plain", "body": {"data": encoded}},
                    {"filename": "private.txt", "mimeType": "text/plain", "body": {"data": encoded}},
                ]}},
            ]
            response = self.owner.json("/api/chat", data={
                "session": "external-mail", "message": "搜索发票并读取正文", "channel_account_id": account["id"],
            })
            self.assertFalse(response["error"])
            self.assertIn("31415", response["reply"])
            calls = [call.args[0] for call in network.call_args_list]
            self.assertEqual(len(calls), 3)
            self.assertTrue(all(call.kwargs["token"] == secret for call in network.call_args_list))
            self.assertTrue(calls[0].startswith("https://gmail.googleapis.com/gmail/v1/users/me/messages?"))
            self.assertTrue(calls[-1].endswith("format=full"))

        messages = self.owner.history("external-mail")
        results = [item["content"] for item in messages if item["role"] == "tool"]
        self.assertEqual(results, ["（外部资料仅用于当次对话）"] * 2)
        self.assertNotIn(secret, json.dumps(messages))
        self.owner.json(f"/api/integrations/accounts/{account['id']}/disconnect", data={})
        with self.assertRaisesRegex(GatewayError, "HTTP 404"):
            self.owner.json("/api/chat", data={"message": "读取", "channel_account_id": account["id"]})

    # 验证 Slack 使用固定的只读操作，并丢弃附件与任意目标地址。
    def test_slack_read_projection(self):
        with patch("pyclaw.gateway.channel_readers._call", return_value={
            "messages": [{"ts": "1.2", "text": "Project status", "user": "U12",
                          "files": [{"url_private": "https://example.com/private"}]}],
        }) as network:
            rows = search("slack", "fake", "C123", 2)
            self.assertEqual(rows, [{"id": "1.2", "sender": "U12", "text": "Project status"}])
            network.assert_called_once_with("https://slack.com/api/conversations.history?channel=C123&limit=2", token="fake")
            with self.assertRaises(ValueError):
                search("slack", "fake", "https://example.com", 2)
            with self.assertRaises(ValueError):
                search("msteams", "fake", "../test", 2)
            self.assertEqual(network.call_count, 1)

    # 验证邮件预览会忽略附件、HTML 表单和外部图片，只保留文本。
    # 淘宝只返回买家订单摘要，签名不把密钥放进参数。
    def test_taobao_buyer_orders(self):
        self.assertEqual(
            top_sign({"b": "2", "a": "1"}, "secret"),
            hashlib.md5(b"secreta1b2secret").hexdigest().upper(),
        )
        payload = {"trades_bought_get_response": {"trades": {"trade": {
            "tid": 100, "title": "马克杯", "status": "WAIT_BUYER_PAY",
            "payment": "12.00", "created": "2026-12-01 10:00:00",
            "receiver_mobile": "13800000000",
        }}}}
        with patch("pyclaw.gateway.channel_readers.top_call", return_value=payload) as call:
            rows = search("taobao", "", "待付款", 5, credentials={
                "app_id": "key", "app_secret": "secret", "token": "session",
            })
        self.assertEqual(rows, [{
            "id": "100", "title": "马克杯", "status": "待付款",
            "payment": "12.00", "created": "2026-12-01 10:00:00", "pay_time": "",
        }])
        self.assertEqual(call.call_args.args[:1], ("taobao.trades.bought.get",))
        self.assertEqual(call.call_args.kwargs["fields"], "tid,title,status,payment,created,pay_time")
        self.assertEqual(call.call_args.kwargs["status"], "WAIT_BUYER_PAY")

    def test_gmail_text_only(self):
        page = "<p>Hello world</p><img src='https://example.com/tracker.png'>"
        encoded = base64.urlsafe_b64encode(page.encode()).decode()
        with patch("pyclaw.gateway.channel_readers._call", return_value={
            "payload": {"mimeType": "text/html", "body": {"data": encoded}},
        }):
            body = read("gmail", "fake", "message-id")["body"]
        self.assertIn("Hello world", body)
        self.assertNotIn("tracker", body)

    # 模拟系统浏览器回调，验证 PyClaw 使用 PKCE 和唯一状态匹配 OAuth 回调。
    def test_desktop_gmail_oauth_callback(self):
        captured = {}

        # 只发送到测试进程自己的回环监听端口，模拟 Google 返回的授权码。
        def browser(url):
            query = parse_qs(urlsplit(url).query)
            captured.update(query)
            params = urlencode({"state": query["state"][0], "code": "fixture-oauth-code"})

            # 在授权函数进入监听循环后访问回调。
            def callback():
                with urllib.request.urlopen(query["redirect_uri"][0] + "?" + params, timeout=5):
                    pass

            threading.Thread(target=callback, daemon=True).start()
            return True

        with patch("pyclaw.desktop.gmail_oauth.webbrowser.open", side_effect=browser):
            result = authorize("12345678-fixture.apps.googleusercontent.com", "fixture-secret")
        self.assertEqual(result["code"], "fixture-oauth-code")
        self.assertEqual(captured["code_challenge_method"], ["S256"])
        self.assertEqual(captured["scope"], [GMAIL_SCOPE])
        self.assertGreaterEqual(len(result["verifier"]), 43)

    # 验证网关交换授权码，令牌到期后刷新，并把刷新后的令牌用于 Gmail 请求。
    def test_gmail_oauth_refresh(self):
        data = {"channel": "gmail", "oauth": {
            "client_id": "12345678-fixture.apps.googleusercontent.com", "client_secret": "fixture-secret",
            "code": "fixture-code", "verifier": "x" * 64, "redirect": "http://127.0.0.1:29391/gmail/callback",
        }}
        with patch("pyclaw.gateway.gmail_oauth._request", side_effect=[
            {"access_token": "first-token", "refresh_token": "fixture-refresh", "expires_in": 0},
            {"access_token": "next-token", "expires_in": 3600},
        ]) as oauth, patch("pyclaw.gateway.channel_providers._call", return_value={
            "emailAddress": "oauth-user@example.test",
        }) as profile:
            account = self.owner.json("/api/integrations/accounts", data=data)
            self.owner.json(f"/api/integrations/accounts/{account['id']}/verify", data={})
        self.assertEqual([call.args[0]["grant_type"] for call in oauth.call_args_list],
                         ["authorization_code", "refresh_token"])
        self.assertEqual([call.kwargs["token"] for call in profile.call_args_list], ["first-token", "next-token"])
        self.assertNotIn("fixture-secret", str(self.owner.json("/api/integrations")))
