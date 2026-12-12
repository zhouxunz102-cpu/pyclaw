"""桌面渠道管理、模型选择和用量的本地 HTTP 集成测试。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pyclaw.desktop.client import GatewayClient, GatewayError
from pyclaw.desktop.channel_directory import filter_channels
from pyclaw.gateway.channel_accounts import ChannelAccounts
from pyclaw.gateway.channel_catalog import channel_catalog
from pyclaw.gateway.channel_providers import ChannelError, verify
from pyclaw.gateway.server import GatewayServer

from .helpers import TempHome


class TestIntegrationHub(unittest.TestCase):
    # 验证国内与海外可结合分类及平台名称筛选。
    def test_platform_directory_filters(self):
        directory = channel_catalog()
        domestic = filter_channels(directory, "domestic", "短视频")
        overseas = filter_channels(directory, "overseas", "短视频")
        self.assertEqual({item["id"] for item in domestic}, {"douyin", "kuaishou", "wechat-channels"})
        self.assertEqual([item["id"] for item in overseas], ["tiktok"])
        result = filter_channels(directory, "overseas", "图文社区", "INSTA")
        self.assertEqual([item["id"] for item in result], ["instagram"])
        self.assertEqual(result[0]["integration"], "native")
        self.assertEqual(filter_channels(directory, "domestic", "即时通讯")[0]["integration"], "native")
        self.assertEqual(len({item["id"] for item in directory}), len(directory))

    # 启动一个仅使用离线模型的临时网关。
    def gateway(self, *, managed: bool):
        home = TempHome()
        self.addCleanup(home.cleanup)
        overrides: dict = {
            "gateway": {"managed_access": managed},
            "models": {
                "selectable": [{"id": "alternative", "provider": "mock", "model": "mock-alternative"}],
            },
        }
        if managed:
            overrides["features"] = {"team": True}
        runtime = home.runtime(**overrides)
        gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
        gateway.start(block=False)
        self.addCleanup(gateway.stop)
        return gateway

    # 验证选择模型会改变真实调用目标，并按用户和模型记录用量。
    def test_model_selection_and_user_usage(self):
        gateway = self.gateway(managed=True)
        store = gateway.managed.store
        administrator = store.bootstrap("Hub Admin")
        user = store.administer(administrator["user_id"], "users", {"name": "员工"})
        token = store.administer(administrator["user_id"], "tokens", {"user_id": user["id"]})
        admin = GatewayClient(gateway.url, administrator["token"])
        employee = GatewayClient(gateway.url, token["token"])
        models = admin.json("/api/models")["models"]
        self.assertEqual([item["id"] for item in models], ["default", "alternative"])
        self.assertEqual(models[1]["model"], "mock-alternative")
        with self.assertRaisesRegex(GatewayError, "HTTP 400"):
            list(admin.stream_chat("chat", "hello", model_id="unknown"))
        events = list(admin.stream_chat("chat", "hello", model_id="alternative"))
        self.assertFalse(dict(events)["done"]["error"])
        self.assertEqual(admin.json("/api/model-usage?days=7")["items"][0]["model"], "mock-alternative")
        self.assertEqual(employee.json("/api/model-usage")["items"], [])
        data = admin.json("/api/model-usage?days=0")["items"][0]
        self.assertEqual(data["requests"], 1)
        self.assertGreaterEqual(data["estimated_calls"], 1)
        self.assertGreater(data["input_tokens"], 0)
        self.assertGreater(data["output_tokens"], 0)
        self.assertIn("slack", admin.json("/api/integrations")["native_platforms"])
        employee_channels = employee.json("/api/integrations")
        self.assertFalse(employee_channels["can_manage"])
        self.assertFalse(employee_channels["native_telegram"])
        self.assertEqual(employee_channels["accounts"], [])
        with self.assertRaisesRegex(GatewayError, "HTTP 404"):
            admin.json("/api/integrations/telegram/connect", data={})

    # 验证个人模式的原生 Telegram 凭据验证、发送名单和断开操作。
    def test_personal_telegram_controls(self):
        gateway = self.gateway(managed=False)
        client = GatewayClient(gateway.url.split("?")[0], gateway.token)
        self.assertTrue(client.json("/api/integrations")["native_telegram"])
        path = "/api/integrations/telegram/"
        with patch("pyclaw.gateway.integrations.TelegramChannel") as channel_class:
            channel = channel_class.return_value
            channel.identity.return_value = {"username": "demo_bot"}
            channel.allow_from = {"123456"}
            connected = client.json(path + "connect", data={
                "token": "123456:token_fake_123", "peers": ["123456"],
            })
            self.assertEqual(connected["name"], "demo_bot")
            self.assertTrue(channel_class.call_args.kwargs["private_only"])
            with self.assertRaisesRegex(GatewayError, "HTTP 403"):
                client.json(path + "send", data={"peer": "654321", "message": "denied"})
            channel.send_message.assert_not_called()
            self.assertTrue(client.json(path + "send", data={"peer": "123456", "message": "test"})["ok"])
            channel.send_message.assert_called_once_with("123456", "test")
            client.json(path + "disconnect", data={})
            channel.stop.assert_called_once()
            self.assertFalse(client.json("/api/integrations")["telegram_connected"])

    # 验证账号绑定、验证与发送实际路由到对应官方 API，并限制团队普通成员。
    def test_native_channel_account_lifecycle(self):
        gateway = self.gateway(managed=True)
        store = gateway.managed.store
        owner = store.bootstrap("Native Admin")
        member = store.administer(owner["user_id"], "users", {"name": "团队员工"})
        member_token = store.administer(owner["user_id"], "tokens", {"user_id": member["id"]})["token"]
        admin = GatewayClient(gateway.url, owner["token"])
        employee = GatewayClient(gateway.url, member_token)
        path = "/api/integrations/accounts"
        secret = "mock-slack-secret"
        data = {"channel": "slack", "credentials": {"token": secret, "url": "ignored"}}
        with patch("pyclaw.gateway.channel_providers._call") as network:
            with self.assertRaisesRegex(GatewayError, "HTTP 403"):
                employee.json(path, data={"channel": "instagram", "credentials": {"token": secret}})
            network.assert_not_called()
            network.side_effect = ChannelError("拒绝凭据")
            with self.assertRaisesRegex(GatewayError, "HTTP 502"):
                admin.json(path, data=data)
            self.assertEqual(admin.json("/api/integrations")["accounts"], [])
            network.side_effect = None
            network.return_value = {"ok": True, "user_id": "U123", "user": "test_bot"}
            account = admin.json(path, data=data)
            network.assert_called_with("https://slack.com/api/auth.test", token=secret, auth="Bearer")
            self.assertEqual(account["name"], "test_bot")
            self.assertNotIn(secret, str(admin.json("/api/integrations")))
            self.assertEqual(employee.json("/api/integrations")["accounts"], [])
            database = gateway.integrations.accounts.path
            if gateway.integrations.accounts.persistent:
                self.assertNotIn(secret.encode(), database.read_bytes())
                self.assertEqual(ChannelAccounts(database.parent).list(owner["user_id"])[0]["id"], account["id"])
            account_path = f"{path}/{account['id']}"
            with self.assertRaisesRegex(GatewayError, "HTTP 403"):
                employee.json(account_path + "/send", data={"target": "C123", "message": "unauthorized"})
            self.assertEqual(admin.json(account_path + "/verify", data={})["id"], account["id"])
            admin.json(account_path + "/send", data={"target": "C123", "message": "demo"})
            network.assert_called_with("https://slack.com/api/chat.postMessage", token=secret,
                                       data={"channel": "C123", "text": "demo"})
            admin.json(account_path + "/disconnect", data={})
            self.assertEqual(admin.json("/api/integrations")["accounts"], [])
            with self.assertRaisesRegex(GatewayError, "HTTP 404"):
                admin.json("/api/integrations/openclaw/send", data={})

    # 接入国内外模型后可指定对话与生图模型，密钥不回传。
    def test_connect_mainstream_models_and_priorities(self):
        gateway = self.gateway(managed=True)
        store = gateway.managed.store
        administrator = store.bootstrap("模型管理员")
        user = store.administer(administrator["user_id"], "users", {"name": "成员"})
        token = store.administer(administrator["user_id"], "tokens", {"user_id": user["id"]})
        admin = GatewayClient(gateway.url, administrator["token"])
        employee = GatewayClient(gateway.url, token["token"])
        catalog = admin.json("/api/models")["catalog"]
        by_region = {}
        for item in catalog:
            by_region.setdefault(item["region"], set()).add(item["id"])
        self.assertIn("deepseek", by_region["domestic"])
        self.assertIn("qwen", by_region["domestic"])
        self.assertIn("openai", by_region["overseas"])
        self.assertIn("gemini", by_region["overseas"])
        qwen = next(item for item in catalog if item["id"] == "qwen")
        self.assertTrue(any(model["vision"] for model in qwen["models"]))
        self.assertTrue(any(model["vision"] for model in next(item for item in catalog if item["id"] == "openai")["models"]))
        with self.assertRaisesRegex(GatewayError, "HTTP 403"):
            employee.json("/api/models/connect", data={"provider": "deepseek", "model": "deepseek-v4-pro", "api_key": "secret"})
        connected = admin.json("/api/models/connect", data={
            "provider": "deepseek", "model": "deepseek-v4-pro", "api_key": "sk-test-secret",
        })
        self.assertNotIn("sk-test-secret", str(connected))
        chat = next(item for item in connected["models"] if item["model"] == "deepseek-v4-pro")
        gen_payload = admin.json("/api/models/connect", data={
            "provider": "qwen", "model": "wan2.5-t2i-preview", "api_key": "sk-gen-secret",
        })
        image_gen = next(item for item in gen_payload["models"] if item["model"] == "wan2.5-t2i-preview")
        self.assertTrue(image_gen["generative"])
        saved = admin.json("/api/models/priority", data={
            "chat": chat["id"], "image_gen": image_gen["id"],
        })
        self.assertEqual(saved["priority"], {"chat": chat["id"], "image_gen": image_gen["id"]})
        self.assertNotIn("sk-gen-secret", str(saved))
        provider = gateway.runtime.models.provider(chat["id"], gateway.runtime.provider)
        self.assertEqual(provider.api_key, "sk-test-secret")
        self.assertEqual(provider.model, "deepseek-v4-pro")
        with self.assertRaisesRegex(GatewayError, "HTTP 400"):
            admin.json("/api/models/priority", data={"chat": "missing-model-id", "image_gen": ""})

    # 验证逐轮推理请求和服务密钥更新，并检查团队权限。
    def test_model_reasoning_and_key_rotation(self):
        from pyclaw.agent.types import LLMResponse

        gateway = self.gateway(managed=True)
        store = gateway.managed.store
        owner = store.bootstrap("模型管理员")
        member = store.administer(owner["user_id"], "users", {"name": "成员"})
        token = store.administer(owner["user_id"], "tokens", {"user_id": member["id"]})
        admin = GatewayClient(gateway.url, owner["token"])
        employee = GatewayClient(gateway.url, token["token"])
        payload = admin.json("/api/models/connect", data={
            "provider": "openrouter", "model": "anthropic/claude-sonnet-4.5", "api_key": "first-test-key",
        })
        entry = next(row for row in payload["models"] if row["provider"] == "openrouter")
        model = entry["id"]
        self.assertEqual(entry["reasoning_levels"], ["low", "medium", "high"])
        key_update = {"id": model, "api_key": "second-test-key"}
        with self.assertRaisesRegex(GatewayError, "HTTP 403"):
            employee.json("/api/models/key", data=key_update)
        saved = admin.json("/api/models/key", data=key_update)
        self.assertNotIn("second-test-key", str(saved))
        self.assertEqual(gateway.runtime.models.provider(model, gateway.runtime.provider).api_key, "second-test-key")
        for model_id, effort in ((model, "invalid"), ("default", "high")):
            with self.assertRaisesRegex(GatewayError, "HTTP 400"):
                list(employee.stream_chat("reasoning", "hello", model_id=model_id, reasoning_effort=effort))
        with patch("pyclaw.llm.openai_compat.OpenAICompatProvider._complete_stream",
                   return_value=LLMResponse(content="ready")) as complete:
            for effort in ("high", ""):
                result = dict(employee.stream_chat("reasoning", "hello", model_id=model, reasoning_effort=effort))
                self.assertFalse(result["done"]["error"])
            self.assertEqual(complete.call_args_list[0].args[0]["reasoning_effort"], "high")
            self.assertNotIn("reasoning_effort", complete.call_args_list[1].args[0])

    # 验证国内应用凭据绑定和目录平台的真实接入状态。
    def test_native_provider_validation(self):
        directory = {row["id"]: row for row in channel_catalog()}
        self.assertEqual(directory["feishu"]["integration"], "native")
        self.assertEqual(directory["douyin"]["integration"], "native")
        self.assertEqual(directory["taobao"]["integration"], "native")
        self.assertEqual(directory["taobao"]["region"], "domestic")
        self.assertEqual(directory["medium"]["integration"], "directory")
        with patch("pyclaw.gateway.channel_providers._call", return_value={
            "code": 0, "tenant_access_token": "not-returned",
        }) as network:
            result = verify("feishu", {"app_id": "cli_demo", "app_secret": "example"})
            self.assertEqual(result, ("cli_demo", "cli_demo"))
            network.assert_called_with("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                                       data={"app_id": "cli_demo", "app_secret": "example"})
        with patch("pyclaw.gateway.channel_providers._call", return_value={
            "err_no": 0, "data": {"open_id": "test-user", "nickname": "示例"},
        }) as network:
            self.assertEqual(verify("douyin", {"token": "demo", "open_id": "test-user"}), ("test-user", "示例"))
            network.assert_called_with("https://open.douyin.com/oauth/userinfo/",
                                       data={"access_token": "demo", "open_id": "test-user"})
