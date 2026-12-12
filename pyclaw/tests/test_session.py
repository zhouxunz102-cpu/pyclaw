"""会话存储测试：持久化、顺序、裁剪、搜索、导出。"""

from __future__ import annotations

import json
import unittest

from pyclaw.agent.session import SessionStore, make_session_key
from pyclaw.agent.types import Message, ToolCall

from .helpers import TempHome


class TestSessionStore(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.store = SessionStore(self.home.path / "state.db")
        self.key = make_session_key("main", "test")

    # 验证会话键按预期生成。
    def test_make_key(self) -> None:
        self.assertEqual(make_session_key("main", "web"), "agent:main:web")
        self.assertEqual(make_session_key("main", ""), "agent:main:main")

    # 验证可创建并按键读取会话。
    def test_ensure_and_get(self) -> None:
        session = self.store.ensure_session(self.key, channel="cli")
        self.assertEqual(session["key"], self.key)
        self.assertEqual(session["message_count"], 0)
        self.assertEqual(session["channel"], "cli")
        # 幂等
        again = self.store.ensure_session(self.key, channel="webchat")
        self.assertEqual(again["channel"], "webchat")

    # 验证写入和读取保持消息顺序。
    def test_append_and_load_order(self) -> None:
        self.store.ensure_session(self.key)
        for i in range(5):
            self.store.append(self.key, Message.user(f"消息{i}"))
        messages = self.store.load_messages(self.key)
        self.assertEqual([m.content for m in messages], [f"消息{i}" for i in range(5)])
        last_two = self.store.load_messages(self.key, limit=2)
        self.assertEqual([m.content for m in last_two], ["消息3", "消息4"])

    # 验证工具调用及结果可以持久化后恢复。
    def test_roundtrip_with_tool_calls(self) -> None:
        self.store.ensure_session(self.key)
        call = ToolCall(id="call_1", name="read_file", arguments={"path": "a.txt"}, raw_arguments='{"path":"a.txt"}')
        self.store.append(self.key, Message.assistant("我先读一下", [call]))
        self.store.append(self.key, Message.tool_result(call, "内容"))
        messages = self.store.load_messages(self.key)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].tool_calls[0].name, "read_file")
        self.assertEqual(messages[0].tool_calls[0].arguments["path"], "a.txt")
        self.assertEqual(messages[1].tool_call_id, "call_1")

    # 验证可设置会话标题并搜索会话。
    def test_title_and_search(self) -> None:
        self.store.ensure_session(self.key)
        self.store.append(self.key, Message.user("我们决定用 SQLite 存会话"))
        self.store.set_title(self.key, "存储选型")
        sessions = self.store.list_sessions()
        self.assertEqual(sessions[0]["title"], "存储选型")
        hits = self.store.search("SQLite")
        self.assertEqual(len(hits), 1)
        self.assertIn("SQLite", hits[0]["snippet"])

    # 验证会话可删除。
    def test_delete(self) -> None:
        self.store.ensure_session(self.key)
        self.store.append(self.key, Message.user("hi"))
        self.assertTrue(self.store.delete_session(self.key))
        self.assertIsNone(self.store.get_session(self.key))

    # 验证会话可导出为 JSONL。
    def test_export_jsonl(self) -> None:
        self.store.ensure_session(self.key)
        self.store.append(self.key, Message.user("导出我"))
        out = self.home.path / "export.jsonl"
        self.store.export_jsonl(self.key, out)
        lines = out.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(json.loads(lines[0])["content"], "导出我")

    # 验证会话统计正确。
    def test_stats(self) -> None:
        self.store.ensure_session(self.key)
        self.store.append(self.key, Message.user("hi"))
        stats = self.store.stats()
        self.assertEqual(stats["sessions"], 1)
        self.assertEqual(stats["messages"], 1)


if __name__ == "__main__":
    unittest.main()
