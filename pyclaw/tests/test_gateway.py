"""Gateway 测试：HTTP 路由、鉴权、同步对话、SSE 流式。

测试会真的起一个本地 HTTP 服务（端口 0，由系统分配），
跑完立刻关掉，不依赖外网。
"""

from __future__ import annotations

import json
import unittest
import urllib.error
import urllib.request

from pyclaw.gateway.server import GatewayServer

from .helpers import TempHome

TOKEN = "test-token-123"


class TestGateway(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime(gateway={"token": TOKEN})
        self.gateway = GatewayServer(self.runtime, host="127.0.0.1", port=0)
        self.gateway.start(block=False)
        self.addCleanup(self.gateway.stop)
        self.base = f"http://127.0.0.1:{self.gateway._actual_port}"

    # -- 辅助 ---------------------------------------------------------------

    # 向测试网关发送 GET 请求并读取结果。
    def get(self, path: str, token: str | None = TOKEN, raw: bool = False):
        req = urllib.request.Request(self.base + path)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read()
            return resp.status, (body if raw else json.loads(body.decode("utf-8")))

    # 向测试网关发送 POST 请求并读取结果。
    def post(self, path: str, payload: dict, token: str | None = TOKEN):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8")

    # -- 测试 ---------------------------------------------------------------

    # 验证健康检查端点要求提供令牌。
    def test_health_requires_token(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/health", token=None)
        self.assertEqual(ctx.exception.code, 401)

        status, data = self.get("/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])

    # 验证支持通过查询参数提供令牌。
    def test_token_via_query(self) -> None:
        status, data = self.get(f"/api/status?token={TOKEN}", token=None)
        self.assertEqual(status, 200)
        self.assertIn("provider", data)
        self.assertEqual(data["provider"]["model"], "mock-1")

    # 验证首页在未启用 WebChat 时返回 API 说明页。
    def test_index_html(self) -> None:
        status, body = self.get(f"/?token={TOKEN}", token=None, raw=True)
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("PyClaw", text)
        self.assertIn("桌面工作台", text)

    # Grok Build 外壳页应包含四栏布局标记。
    def test_build_shell_html(self) -> None:
        runtime = self.home.runtime(gateway={"token": TOKEN}, features={"webchat": True})
        gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
        gateway.start(block=False)
        self.addCleanup(gateway.stop)
        base = f"http://127.0.0.1:{gateway._actual_port}"
        req = urllib.request.Request(base + f"/build?token={TOKEN}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = resp.status
            body = resp.read()
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn('class="build-shell"', text)
        self.assertIn("id=\"iconRail\"", text)
        self.assertIn("id=\"activity\"", text)
        self.assertIn("message.reasoning", text)

    # 验证工具和技能清单接口可访问。
    def test_tools_and_skills_endpoints(self) -> None:
        _, data = self.get("/api/tools")
        names = [t["name"] for t in data["tools"]]
        self.assertIn("read_file", names)
        self.assertIn("subagent", names)

        _, data = self.get("/api/skills")
        self.assertIn("skills", data)

    # 验证同步对话接口能返回回复。
    def test_chat_sync(self) -> None:
        status, body = self.post("/api/chat", {"message": "列出当前目录"})
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["error"], "")
        self.assertIn("list_dir", data["reply"])
        self.assertEqual(data["tool_calls"], 1)

    # 验证流式对话接口返回 SSE 事件。
    def test_chat_stream_sse(self) -> None:
        data = json.dumps({"message": "列出当前目录", "session": "agent:main:web-test"}).encode()
        req = urllib.request.Request(
            self.base + "/api/chat/stream",
            data=data,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            body = resp.read().decode("utf-8")

        self.assertIn("event: stream.open", body)
        self.assertIn("event: tool.before", body)
        self.assertIn("event: done", body)
        # 取出 done 事件的 data 校验
        blocks = [b for b in body.split("\n\n") if b.strip()]
        done = [b for b in blocks if "event: done" in b]
        self.assertTrue(done)
        payload = json.loads(done[0].split("data:", 1)[1].strip())
        self.assertIn("list_dir", payload["reply"])
        self.assertFalse(payload["error"])

    # 验证会话相关接口能读写会话数据。
    def test_sessions_endpoints(self) -> None:
        self.post("/api/chat", {"message": "列出当前目录", "session": "agent:main:list-test"})
        _, data = self.get("/api/sessions")
        keys = [s["key"] for s in data["sessions"]]
        self.assertIn("agent:main:list-test", keys)

        _, data = self.get("/api/sessions/agent:main:list-test/messages")
        self.assertGreaterEqual(len(data["messages"]), 3)

        req = urllib.request.Request(
            self.base + "/api/sessions/agent:main:list-test",
            headers={"Authorization": f"Bearer {TOKEN}"},
            method="DELETE",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            deleted = json.loads(resp.read().decode())
        self.assertTrue(deleted["deleted"])

    # 验证未知路由返回错误状态。
    def test_unknown_route(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/nope")
        self.assertEqual(ctx.exception.code, 404)

    # 验证无效对话请求体会被拒绝。
    def test_bad_chat_payload(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("/api/chat", {"message": ""})
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
