"""桌面传输层和真实本地网关的集成测试。"""

from __future__ import annotations

import json
import sqlite3
import unittest
from unittest.mock import ANY, patch

from pyclaw.desktop.client import GatewayClient, GatewayError, read_events
from pyclaw.desktop.installation import personal_gateway, read_profile
from pyclaw.gateway.server import GatewayServer
from pyclaw.security.access import AccessStore

from .helpers import TempHome


class TestDesktopClient(unittest.TestCase):
    # 验证 SSE 心跳、多行数据和最后一个事件的解析。
    def test_events(self):
        raw = iter([b": ping\r\n", b"\r\n", b"event: done\n", b"data: {\n", b'data: "ok": true}\n'])
        self.assertEqual(list(read_events(raw)), [("done", {"ok": True})])

    # 验证远程网关的连接限制和本机 HTTP 支持。
    def test_gateway_address(self):
        for url in ("http://example.com", "https://example.com?token=secret",
                    "https://user@example.com", "http://127.0.0.1:0"):
            with self.subTest(url=url), self.assertRaises(GatewayError):
                GatewayClient(url)
        self.assertEqual(GatewayClient("http://127.0.0.1:18789/").url, "http://127.0.0.1:18789")

    # 验证安装选项分别解析个人模式和团队网关地址。
    def test_installation_profiles(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        path = home.path / "desktop-profile.json"
        path.write_text('{"mode":"personal"}', encoding="utf-8-sig")
        self.assertEqual(read_profile(path), {"mode": "personal"})
        path.write_text('{"mode":"team","gateway_url":"https://team.example.com/"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "团队模式已停用"):
            read_profile(path)

    # 验证个人工作台自动连接本机，且不创建团队账号库或持久化临时连接凭据。
    def test_personal_installation_gateway(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        with patch.dict("os.environ", {"PYCLAW_GATEWAY_TOKEN": "external-setting"}):
            with personal_gateway(home.path) as client:
                self.assertTrue(client.url.startswith("http://127.0.0.1:"))
                self.assertNotEqual(client.token, "external-setting")
                self.assertFalse(client.overview()[0]["managed_access"])
                result = dict(client.stream_chat("agent:main:personal-test", "列出当前目录"))["done"]
                self.assertFalse(result["error"])
                with self.assertRaisesRegex(GatewayError, "HTTP 404"):
                    client.authenticate("personal-user", "example passphrase", register=True)
        self.assertFalse((home.path / "access.db").exists())
        config = json.loads((home.path / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["gateway"]["token"], "")

    # 通过真实本地 HTTP 验证鉴权、流式问答、公网查询与会话管理。
    def test_managed_gateway_roundtrip(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        runtime = home.runtime(gateway={"managed_access": True}, features={"team": True})
        gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
        token = gateway.managed.store.bootstrap("桌面测试用户")["token"]
        gateway.start(block=False)
        self.addCleanup(gateway.stop)

        with self.assertRaisesRegex(GatewayError, "HTTP 401"):
            GatewayClient(gateway.url).overview()

        client = GatewayClient(gateway.url, token)
        status, sessions = client.overview()
        self.assertTrue(status["managed_access"])
        self.assertEqual(sessions, [])
        key = "agent:main:desktop-问答"
        source = {"title": "公开资料", "url": "https://example.com", "snippet": ""}
        with patch("pyclaw.gateway.public_search.public_search", return_value=[source]) as search:
            events = list(client.stream_chat(key, "内部查询", "公开资料检索"))
        search.assert_called_once_with("公开资料检索", ANY)
        by_type = dict(events)
        self.assertIn("tool.result", by_type)
        self.assertEqual(by_type["public.search"]["sources"], [source])
        self.assertFalse(by_type["done"]["error"])
        self.assertTrue(by_type["done"]["reply"])
        self.assertEqual(client.sessions()[0]["key"], key)
        self.assertEqual(client.history(key)[0]["content"], "内部查询")
        self.assertTrue(client.delete_session(key))
        self.assertEqual(client.sessions(), [])

    # 验证申请自动拿到令牌且默认无资源权限，随后可用密码重新登录。
    def test_password_registration_and_login(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        gateway = GatewayServer(
            home.runtime(
                gateway={"managed_access": True},
                features={"team": True, "webchat": True},
            ),
            host="127.0.0.1",
            port=0,
        )
        store = gateway.managed.store
        owner = store.bootstrap("管理员")["user_id"]
        resource = store.create(owner, {"kind": "dataset", "name": "内部薪资"})["id"]
        gateway.start(block=False)
        self.addCleanup(gateway.stop)
        client = GatewayClient(gateway.url)
        password = "valid passphrase 测试"
        client.authenticate("新员工", password, register=True)
        first_token = client.token
        identity = client.json("/api/me")
        with self.assertRaisesRegex(GatewayError, "HTTP 404"):
            client.json(f"/api/resources/{resource}")
        with self.assertRaisesRegex(GatewayError, "HTTP 403"):
            client.json("/api/admin/users")
        with self.assertRaisesRegex(GatewayError, "HTTP 409"):
            client.authenticate("新员工", password, register=True)
        with self.assertRaisesRegex(GatewayError, "HTTP 401"):
            client.authenticate("新员工", "incorrect passphrase")
        client.authenticate("新员工", password)
        self.assertNotEqual(first_token, client.token)
        self.assertEqual(client.json("/api/me"), identity)
        self.assertNotIn("password_hash", store.authenticate(client.token))
        with store.connection() as db:
            saved = db.execute("SELECT password_hash FROM users WHERE name=?", ("新员工",)).fetchone()[0]
        self.assertNotIn(password, saved)
        with client._open("/") as response:
            self.assertIn("登录 PyClaw", response.read().decode("utf-8"))

    # 验证旧账号表迁移后能设置密码，重置后旧令牌失效。
    def test_existing_database_password_migration(self):
        home = TempHome()
        self.addCleanup(home.cleanup)
        path = home.path / "access.db"
        db = sqlite3.connect(path)
        try:
            db.execute("CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, "
                       "admin INTEGER NOT NULL, active INTEGER NOT NULL)")
            db.execute("INSERT INTO users VALUES ('original', '原管理员', 1, 1)")
            db.commit()
        finally:
            db.close()
        store = AccessStore(path)
        previous = store.recover_admin_token("原管理员", 1)
        store.set_password("原管理员", "first passphrase")
        self.assertIsNone(store.authenticate(previous["token"]))
        result = store.login({"name": "原管理员", "password": "first passphrase"})
        self.assertEqual(result["user_id"], "original")
        store.set_password("原管理员", "second passphrase")
        self.assertIsNone(store.authenticate(result["token"]))
        with self.assertRaises(PermissionError):
            store.login({"name": "原管理员", "password": "first passphrase"})
