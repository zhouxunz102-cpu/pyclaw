"""Agent 主循环测试：工具循环、终止条件、错误处理、子代理。"""

from __future__ import annotations

import unittest

from pyclaw.agent.loop import Agent
from pyclaw.agent.types import LLMResponse, Message, ToolCall
from pyclaw.llm.base import LLMProvider, ProviderError

from .helpers import TempHome


class AlwaysToolProvider(LLMProvider):
    """每次都要求调用 list_dir 的假模型：用于测步数上限与重复检测。"""

    name = "always-tool"

    def __init__(self) -> None:
        super().__init__(model="always-tool")

    def complete(self, messages, tools=None, *, on_delta=None, abort=None) -> LLMResponse:
        return LLMResponse(
            content="",
            tool_calls=[ToolCall(id="c1", name="list_dir", arguments={"path": "."})],
            finish_reason="tool_calls",
        )


class FailingProvider(LLMProvider):
    name = "failing"

    def __init__(self) -> None:
        super().__init__(model="failing")

    def complete(self, messages, tools=None, *, on_delta=None, abort=None) -> LLMResponse:
        raise ProviderError("模拟：API Key 无效")


class TestAgentLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.session = self.runtime.default_session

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

    def test_session_title_autofill(self) -> None:
        self.runtime.chat("列出当前目录", session_key=self.session, stream=False)
        session = self.runtime.sessions.get_session(self.session)
        assert session is not None
        self.assertIn("列出当前目录", session["title"])

    def test_max_steps_guard(self) -> None:
        agent = self._agent_with(AlwaysToolProvider())
        result = agent.run(self.session, "随便", max_steps=2, stream=False)
        self.assertIn("最大步数", result.reply)
        self.assertEqual(result.steps, 2)

    def test_repeat_call_detection(self) -> None:
        agent = self._agent_with(AlwaysToolProvider())
        result = agent.run(self.session, "随便", max_steps=10, stream=False)
        self.assertIn("重复调用", result.reply)
        self.assertLess(result.steps, 10)

    def test_provider_error_is_reported(self) -> None:
        agent = self._agent_with(FailingProvider())
        result = agent.run(self.session, "你好", stream=False)
        self.assertIn("API Key 无效", result.error)
        self.assertEqual(result.reply, "")
        # 用户消息应该已经落库，便于重新提问
        messages = self.runtime.sessions.load_messages(self.session)
        self.assertEqual(messages[0].role, "user")

    def test_empty_message(self) -> None:
        result = self.runtime.chat("   ", session_key=self.session, stream=False)
        self.assertEqual(result.error, "空消息")

    def test_subagent(self) -> None:
        reply = self.runtime.agent.spawn_subagent("列出当前目录")
        self.assertIn("子代理", reply)
        self.assertIn("list_dir", reply)
        # 子会话应独立存在
        sub_sessions = [s for s in self.runtime.sessions.list_sessions() if "sub" in s["key"]]
        self.assertTrue(sub_sessions)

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
