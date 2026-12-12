"""OpenAI 兼容 Provider 测试：用本地假服务验证协议细节。

这是最值得写测试的一块，因为真实模型的返回格式全是「协议细节」：
    - 流式 SSE 分片
    - tool_calls 按 index 分片拼装
    - 401/429/5xx 的错误映射与重试
这些代码不测，就只能等接上真模型时踩坑。
"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pyclaw.agent.types import Message
from pyclaw.llm.base import ProviderError
from pyclaw.llm.openai_compat import OpenAICompatProvider


class _FakeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests: list[dict] = []
    fail_first: int = 0

    # 处理 HTTP 请求日志。
    def log_message(self, *args) -> None:  # noqa: D401
        pass

    # 处理 HTTP POST 请求。
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).requests.append({"path": self.path, "payload": payload, "auth": self.headers.get("Authorization")})

        if "/unauthorized" in self.path:
            self._json(401, {"error": {"message": "Invalid API key"}})
            return
        if "/server-error" in self.path:
            self._json(500, {"error": {"message": "boom"}})
            return

        if payload.get("stream"):
            self._stream(payload)
        else:
            self._json(
                200,
                {
                    "model": payload.get("model"),
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "你好",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'},
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                },
            )

    # 向模型客户端发送模拟的 SSE 响应。
    def _stream(self, payload: dict) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        chunks = [
            {"choices": [{"delta": {"content": "你好"}}]},
            {"choices": [{"delta": {"content": "，"}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_x",
                                    "function": {"name": "read_file", "arguments": '{"pa'},
                                }
                            ]
                        }
                    }
                ]
            },
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'th":"a.txt"}'}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 5, "completion_tokens": 3}},
        ]
        for chunk in chunks:
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    # 返回模拟模型接口的 JSON 响应。
    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class TestOpenAICompat(unittest.TestCase):
    # 为测试类启动共享的本地模型服务。
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    # 关闭测试类使用的本地模型服务。
    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        _FakeHandler.requests.clear()

    # 构建连接本地模拟服务的模型提供方。
    def _provider(self, suffix: str = "") -> OpenAICompatProvider:
        return OpenAICompatProvider(
            base_url=self.base + suffix,
            api_key="sk-test",
            model="fake-model",
            max_retries=0,
        )

    # 验证非流式响应可解析工具调用。
    def test_non_stream_with_tool_calls(self) -> None:
        provider = self._provider("/v1")
        resp = provider.complete([Message.user("读文件")])
        self.assertEqual(resp.content, "你好")
        self.assertEqual(len(resp.tool_calls), 1)
        call = resp.tool_calls[0]
        self.assertEqual(call.name, "read_file")
        self.assertEqual(call.arguments, {"path": "a.txt"})
        self.assertEqual(resp.usage["prompt_tokens"], 11)
        # 鉴权头与路径正确
        self.assertEqual(_FakeHandler.requests[0]["auth"], "Bearer sk-test")
        self.assertTrue(_FakeHandler.requests[0]["path"].endswith("/v1/chat/completions"))

    # 验证流式响应能重组文本和工具调用。
    def test_stream_assembles_text_and_tool_calls(self) -> None:
        provider = self._provider("/v1")
        pieces: list[str] = []
        resp = provider.complete([Message.user("读文件")], on_delta=pieces.append)
        self.assertEqual("".join(pieces), "你好，")
        self.assertEqual(resp.content, "你好，")
        self.assertEqual(len(resp.tool_calls), 1)
        self.assertEqual(resp.tool_calls[0].id, "call_x")
        self.assertEqual(resp.tool_calls[0].name, "read_file")
        self.assertEqual(resp.tool_calls[0].arguments, {"path": "a.txt"})
        self.assertEqual(resp.finish_reason, "tool_calls")

    # 验证请求携带工具定义。
    def test_tools_payload(self) -> None:
        provider = self._provider("/v1")
        tools = [{"type": "function", "function": {"name": "x", "parameters": {}}}]
        provider.complete([Message.user("hi")], tools=tools)
        payload = _FakeHandler.requests[0]["payload"]
        self.assertEqual(payload["tools"], tools)
        self.assertEqual(payload["tool_choice"], "auto")

    # 验证401 错误转换为可读提示。
    def test_401_maps_to_readable_error(self) -> None:
        provider = self._provider("/unauthorized")
        with self.assertRaises(ProviderError) as ctx:
            provider.complete([Message.user("hi")])
        self.assertIn("401", str(ctx.exception))
        self.assertIn("API Key", str(ctx.exception))
        self.assertFalse(ctx.exception.retryable)

    # 验证5xx 错误可重试。
    def test_5xx_is_retryable(self) -> None:
        provider = OpenAICompatProvider(
            base_url=self.base + "/server-error",
            api_key="k",
            model="m",
            max_retries=1,
        )
        with self.assertRaises(ProviderError) as ctx:
            provider.complete([Message.user("hi")])
        self.assertTrue(ctx.exception.retryable)
        # 1 次原始请求 + 1 次重试
        self.assertEqual(len(_FakeHandler.requests), 2)

    # 验证连接错误转换为可读提示。
    def test_connection_error_is_readable(self) -> None:
        provider = OpenAICompatProvider(
            base_url="http://127.0.0.1:1/v1", api_key="k", model="m", max_retries=0
        )
        with self.assertRaises(ProviderError) as ctx:
            provider.complete([Message.user("hi")])
        self.assertIn("无法连接", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
