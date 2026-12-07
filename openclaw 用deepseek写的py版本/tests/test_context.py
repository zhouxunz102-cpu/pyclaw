"""上下文裁剪测试：工具调用配对完整性、预算裁剪。"""

from __future__ import annotations

import unittest

from pyclaw.agent.context import build_messages, trim_messages
from pyclaw.agent.types import Message, ToolCall


def _call(name: str = "read_file") -> ToolCall:
    return ToolCall(id=f"call_{name}", name=name, arguments={"path": "a.txt"})


class TestTrim(unittest.TestCase):
    def test_basic_messages(self) -> None:
        messages = []
        for i in range(6):
            messages.append(Message.user(f"q{i}"))
            messages.append(Message.assistant(f"a{i}"))
        window = trim_messages(messages, max_messages=4, max_tokens=100000)
        self.assertEqual(len(window.messages), 4)
        self.assertEqual(window.omitted, 8)
        self.assertEqual(window.messages[0].content, "q4")

    def test_never_starts_with_tool_message(self) -> None:
        call = _call()
        messages = [
            Message.user("q1"),
            Message.assistant("", [call]),
            Message.tool_result(call, "内容"),
            Message.assistant("答1"),
            Message.user("q2"),
            Message.assistant("答2"),
        ]
        # 窗口恰好从 tool 消息开始，应该向后推到 user 消息
        window = trim_messages(messages, max_messages=4, max_tokens=100000)
        self.assertNotEqual(window.messages[0].role, "tool")
        self.assertEqual(window.messages[0].role, "user")

    def test_token_budget(self) -> None:
        messages = [Message.user("长" * 500), Message.assistant("回答" * 200)]
        window = trim_messages(messages, max_messages=10, max_tokens=10)
        self.assertEqual(len(window.messages), 1)  # 至少保留最后一条
        self.assertEqual(window.omitted, 1)

    def test_empty(self) -> None:
        window = trim_messages([], max_messages=5, max_tokens=100)
        self.assertEqual(window.messages, [])
        self.assertEqual(window.tokens, 0)

    def test_build_messages_prepends_system(self) -> None:
        window = build_messages("SYS", [Message.user("hi")], max_tokens=1000)
        self.assertEqual(window.messages[0].role, "system")
        self.assertEqual(window.messages[0].content, "SYS")
        self.assertEqual(window.messages[1].role, "user")


if __name__ == "__main__":
    unittest.main()
