"""上下文裁剪测试：工具调用配对完整性、预算裁剪。"""

from __future__ import annotations

import unittest

from pyclaw.agent.context import ContextBudgetError, build_messages, trim_messages
from pyclaw.agent.types import Message, ToolCall


# 构建具有稳定调用 ID 的测试工具请求。
def _call(name: str = "read_file") -> ToolCall:
    return ToolCall(id=f"call_{name}", name=name, arguments={"path": "a.txt"})


class TestTrim(unittest.TestCase):
    # 验证按消息条数裁剪普通会话历史。
    def test_basic_messages(self) -> None:
        messages = []
        for i in range(6):
            messages.append(Message.user(f"q{i}"))
            messages.append(Message.assistant(f"a{i}"))
        window = trim_messages(messages, max_messages=4, max_tokens=100000)
        self.assertEqual(len(window.messages), 4)
        self.assertEqual(window.omitted, 8)
        self.assertEqual(window.messages[0].content, "q4")

    # 验证裁剪后的历史不会以孤立的工具结果开头。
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

    # 验证当前轮无法压缩到预算内时报告错误。
    def test_token_budget(self) -> None:
        messages = [Message.user("长" * 500), Message.assistant("回答" * 200)]
        with self.assertRaises(ContextBudgetError):
            trim_messages(messages, max_messages=10, max_tokens=10)

    # 验证截断超长工具结果时保留整个当前轮。
    def test_long_tool_result_keeps_current_turn(self) -> None:
        call = _call()
        result = Message.tool_result(call, "长" * 500)
        messages = [Message.user("读取文件"), Message.assistant("", [call]), result]
        window = trim_messages(messages, max_messages=2, max_tokens=50)
        self.assertEqual([m.role for m in window.messages], ["user", "assistant", "tool"])
        self.assertEqual(window.messages[-1].tool_call_id, call.id)
        self.assertIn("工具输出已截断", window.messages[-1].content)
        self.assertLessEqual(window.tokens, 50)
        self.assertEqual(result.content, "长" * 500)

    # 验证截断多工具响应时保留全部调用 ID。
    def test_multiple_tool_results_keep_all_call_ids(self) -> None:
        long_call, short_call = _call(), _call("list_dir")
        messages = [
            Message.user("旧问题"),
            Message.assistant("旧回复"),
            Message.user("当前问题"),
            Message.assistant("", [long_call, short_call]),
            Message.tool_result(long_call, "长" * 500),
            Message.tool_result(short_call, "短结果"),
        ]
        window = trim_messages(messages, max_messages=4, max_tokens=70)
        self.assertEqual(window.omitted, 2)
        self.assertEqual(window.messages[0].content, "当前问题")
        self.assertEqual([m.tool_call_id for m in window.messages[2:]], [long_call.id, short_call.id])
        self.assertIn("工具输出已截断", window.messages[2].content)
        self.assertEqual(window.messages[3].content, "短结果")
        self.assertLessEqual(window.tokens, 70)

    # 验证空历史返回空窗口。
    def test_empty(self) -> None:
        window = trim_messages([], max_messages=5, max_tokens=100)
        self.assertEqual(window.messages, [])
        self.assertEqual(window.tokens, 0)

    # 验证系统提示词位于历史消息之前。
    def test_build_messages_prepends_system(self) -> None:
        window = build_messages("SYS", [Message.user("hi")], max_tokens=1000)
        self.assertEqual(window.messages[0].role, "system")
        self.assertEqual(window.messages[0].content, "SYS")
        self.assertEqual(window.messages[1].role, "user")


if __name__ == "__main__":
    unittest.main()
