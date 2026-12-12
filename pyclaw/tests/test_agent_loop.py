"""Agent 主循环测试：工具循环、终止条件、错误处理、子代理。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pyclaw.agent.loop import Agent
from pyclaw.agent.types import LLMResponse, Message, ToolCall
from pyclaw.llm.base import LLMProvider, ProviderError
from pyclaw.util import messages_tokens

from .helpers import TempHome


class AlwaysToolProvider(LLMProvider):
    """每次都要求调用 list_dir 的假模型：用于测步数上限与重复检测。"""

    name = "always-tool"

    # 初始化可控的测试模型。
    def __init__(self) -> None:
        super().__init__(model="always-tool")

    # 反复返回相同的工具请求，用于验证循环停止条件。
    def complete(
        self, messages, tools=None, *, request_extras=None, on_delta=None,
        on_reasoning=None, on_search_event=None, abort=None,
    ) -> LLMResponse:
        return LLMResponse(
            content="",
            tool_calls=[ToolCall(id="c1", name="list_dir", arguments={"path": "."})],
            finish_reason="tool_calls",
        )


class FailingProvider(LLMProvider):
    name = "failing"

    # 初始化可控的测试模型。
    def __init__(self) -> None:
        super().__init__(model="failing")

    # 抛出模拟模型异常，用于验证代理的错误提示。
    def complete(
        self, messages, tools=None, *, request_extras=None, on_delta=None,
        on_reasoning=None, on_search_event=None, abort=None,
    ) -> LLMResponse:
        raise ProviderError("模拟：API Key 无效")


class TestAgentLoop(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.session = self.runtime.default_session

    # 验证离线模型能跑完整工具循环。
    def test_tool_loop_with_mock(self) -> None:
        result = self.runtime.chat("列出当前目录", session_key=self.session, stream=False)
        self.assertEqual(result.error, "")
        self.assertIn("list_dir", result.reply)
        self.assertGreaterEqual(result.steps, 2)
        self.assertEqual(result.tool_calls, 1)
        messages = self.runtime.sessions.load_messages(self.session)
        roles = [m.role for m in messages]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])
        self.assertEqual(messages[2].name, "list_dir")
        self.assertTrue(messages[2].tool_call_id)

    # 验证图片的传输编码不会用完上下文，旧轮仍保留文字。
    def test_old_images_do_not_fill_later_context(self):
        image = "data:image/png;base64," + "a" * 180000
        for step in range(5):
            result = self.runtime.chat(f"记下主题 {step}", images=[image], stream=False)
            self.assertFalse(result.error)
        window = self.runtime.agent.build_context(session_key=self.session, query="下一步")
        users = [item for item in window.messages if item.role == "user"]
        self.assertEqual(len(users), 5)
        self.assertEqual(sum(bool(item.meta.get("images")) for item in users), 1)
        self.assertLess(messages_tokens([users[-1].to_api()]), 600)
        self.assertIn("主题 0", users[0].content)
        stored = self.runtime.sessions.load_messages(self.session)
        self.assertEqual(sum(bool(item.meta.get("images")) for item in stored), 5)

    # 验证模型实际报告更小的上下文上限时会重裁并重试。
    def test_retries_provider_context_overflow(self):
        self.runtime.sessions.ensure_session(self.session)
        for _ in range(8):
            self.runtime.sessions.append(self.session, Message.user("旧主题" * 440))
            self.runtime.sessions.append(self.session, Message.assistant("旧答复" * 440))
        with patch.object(self.runtime.provider, "complete", side_effect=[
            ProviderError("This model's maximum context length is 12000 tokens", status=400),
            LLMResponse(content="已继续"),
        ]) as complete:
            result = self.runtime.chat("当前问题", stream=False)
        self.assertFalse(result.error)
        self.assertEqual(result.reply, "已继续")
        self.assertEqual(complete.call_count, 2)
        self.assertLess(len(complete.call_args_list[1].args[0]), len(complete.call_args_list[0].args[0]))

    # 验证会话标题能自动填充。
    def test_session_title_autofill(self) -> None:
        self.runtime.chat("列出当前目录", session_key=self.session, stream=False)
        session = self.runtime.sessions.get_session(self.session)
        assert session is not None
        self.assertIn("列出当前目录", session["title"])

    # 验证模型调用达到步数上限时停止。
    def test_max_steps_guard(self) -> None:
        agent = self._agent_with(AlwaysToolProvider())
        result = agent.run(self.session, "随便", max_steps=2, stream=False)
        self.assertIn("最大步数", result.reply)
        self.assertEqual(result.steps, 2)

    # 验证重复工具调用会被检测并停止。
    def test_repeat_call_detection(self) -> None:
        agent = self._agent_with(AlwaysToolProvider())
        result = agent.run(self.session, "随便", max_steps=10, stream=False)
        self.assertIn("重复调用", result.reply)
        self.assertLess(result.steps, 10)

    # 验证模型接口错误会返回给调用者。
    def test_provider_error_is_reported(self) -> None:
        agent = self._agent_with(FailingProvider())
        result = agent.run(self.session, "你好", stream=False)
        self.assertIn("API Key 无效", result.error)
        self.assertEqual(result.reply, "")
        # 用户消息应该已经落库，便于重新提问
        messages = self.runtime.sessions.load_messages(self.session)
        self.assertEqual(messages[0].role, "user")

    # 验证空消息会被拒绝。
    def test_empty_message(self) -> None:
        result = self.runtime.chat("   ", session_key=self.session, stream=False)
        self.assertEqual(result.error, "空消息")

    # 验证子代理能返回结果。
    def test_subagent(self) -> None:
        reply = self.runtime.agent.spawn_subagent("列出当前目录")
        self.assertIn("子代理", reply)
        self.assertIn("list_dir", reply)
        # 子会话应独立存在
        sub_sessions = [s for s in self.runtime.sessions.list_sessions() if "sub" in s["key"]]
        self.assertTrue(sub_sessions)

    # 验证限制子代理的嵌套深度。
    def test_subagent_depth_limit(self) -> None:
        rt = self.runtime
        deep = Agent(
            config=rt.config,
            sessions=rt.sessions,
            provider=rt.provider,
            registry=rt.registry,
            skills=rt.skills,
            memory=rt.memory,
            policy=rt.policy,
            approvals=rt.approvals,
            bus=rt.bus,
            depth=1,
        )
        with self.assertRaises(RuntimeError):
            deep.spawn_subagent("再做一次")

    # 验证构建上下文时包含人格设置。
    def test_context_built_with_persona(self) -> None:
        window = self.runtime.agent.build_context(
            session_key=self.session, query="测试", channel="cli"
        )
        system = window.messages[0]
        self.assertEqual(system.role, "system")
        self.assertIn("PyClaw", system.content)
        self.assertIn("安全边界", system.content)
        self.assertIn("已加载工具", system.content)

    # -- 辅助 ---------------------------------------------------------------

    # 使用指定模型提供方创建测试 Agent。
    def _agent_with(self, provider: LLMProvider) -> Agent:
        rt = self.runtime
        return Agent(
            config=rt.config,
            sessions=rt.sessions,
            provider=provider,
            registry=rt.registry,
            skills=rt.skills,
            memory=rt.memory,
            policy=rt.policy,
            approvals=rt.approvals,
            bus=rt.bus,
            services=rt.agent.services,
        )


if __name__ == "__main__":
    unittest.main()
