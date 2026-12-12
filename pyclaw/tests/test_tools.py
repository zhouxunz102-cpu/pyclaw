"""工具测试：文件读写改、搜索、路径沙箱、exec 审批、参数修复。"""

from __future__ import annotations

import unittest

from pyclaw.agent.types import ToolCall
from pyclaw.tools.base import repair_json

from .helpers import TempHome, tool_context


class TestFsTools(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.ctx = tool_context(self.runtime)
        self.registry = self.runtime.registry

    # 通过工具注册表执行一次测试调用。
    def call(self, name: str, **args):
        return self.registry.execute(ToolCall(id="t1", name=name, arguments=args), self.ctx)

    # 验证文件可以写入、读取和编辑。
    def test_write_read_edit(self) -> None:
        result = self.call("write_file", path="notes/a.txt", content="第一行\n第二行\n")
        self.assertTrue(result.ok, result.content)
        self.assertTrue((self.runtime.config.workspace / "notes" / "a.txt").is_file())

        read = self.call("read_file", path="notes/a.txt")
        self.assertTrue(read.ok)
        self.assertIn("1| 第一行", read.content)
        self.assertIn("共 2 行", read.content)

        edit = self.call("edit_file", path="notes/a.txt", old_string="第二行", new_string="改过了")
        self.assertTrue(edit.ok, edit.content)
        self.assertIn("改过了", (self.runtime.config.workspace / "notes" / "a.txt").read_text(encoding="utf-8"))

    # 验证文件编辑要求目标内容唯一。
    def test_edit_requires_unique_match(self) -> None:
        self.call("write_file", path="dup.txt", content="x\ny\nx\n")
        result = self.call("edit_file", path="dup.txt", old_string="x", new_string="z")
        self.assertFalse(result.ok)
        self.assertIn("出现了 2 次", result.content)
        # replace_all 可以
        result = self.call("edit_file", path="dup.txt", old_string="x", new_string="z", replace_all=True)
        self.assertTrue(result.ok)

    # 验证编辑不存在的文件会报错。
    def test_edit_missing_file(self) -> None:
        result = self.call("edit_file", path="nope.txt", old_string="a", new_string="b")
        self.assertFalse(result.ok)
        self.assertIn("不存在", result.content)

    # 验证文件工具拒绝越过工作区的路径。
    def test_path_escape_denied(self) -> None:
        result = self.call("write_file", path="../escape.txt", content="x")
        self.assertFalse(result.ok)
        self.assertIn("策略拒绝", result.content)
        self.assertFalse((self.home.path / "escape.txt").exists())

    # 验证目录列举、文件匹配和文本搜索可用。
    def test_list_glob_grep(self) -> None:
        self.call("write_file", path="src/a.py", content="def hello():\n    return 1\n")
        self.call("write_file", path="src/b.txt", content="hello world\n")
        listing = self.call("list_dir", path="src")
        self.assertIn("a.py", listing.content)

        found = self.call("glob", pattern="**/*.py")
        self.assertIn("a.py", found.content)
        self.assertNotIn("b.txt", found.content)

        hits = self.call("grep", pattern="hello", include="*.py")
        self.assertTrue(hits.ok)
        self.assertIn("a.py:1", hits.content)

    # 验证读取不存在的文件或二进制文件会报错。
    def test_read_missing_and_binary(self) -> None:
        self.assertFalse(self.call("read_file", path="missing.txt").ok)
        (self.runtime.config.workspace / "bin.dat").write_bytes(b"\x00\x01\x02")
        result = self.call("read_file", path="bin.dat")
        self.assertFalse(result.ok)
        self.assertIn("二进制", result.content)

    # 验证文件读取可以分页。
    def test_read_pagination(self) -> None:
        content = "\n".join(f"line{i}" for i in range(1, 51))
        self.call("write_file", path="big.txt", content=content)
        result = self.call("read_file", path="big.txt", offset=10, limit=5)
        self.assertIn("10| line10", result.content)
        self.assertIn("还有 36 行", result.content)


class TestExecTool(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.ctx = tool_context(self.runtime)
        self.registry = self.runtime.registry

    # 验证白名单内的命令可以执行。
    def test_allowlisted_command(self) -> None:
        result = self.registry.execute(
            ToolCall(id="e1", name="exec", arguments={"command": "echo pyclaw-test"}), self.ctx
        )
        self.assertTrue(result.ok, result.content)
        self.assertIn("pyclaw-test", result.content)
        self.assertIn("exit_code: 0", result.content)

    # 验证无人值守时会拒绝未列入白名单的命令。
    def test_unlisted_command_denied_when_unattended(self) -> None:
        result = self.registry.execute(
            ToolCall(id="e2", name="exec", arguments={"command": "whoami"}), self.ctx
        )
        self.assertFalse(result.ok)
        self.assertIn("未被批准", result.content)

    # 验证黑名单中的命令会被拒绝。
    def test_denylisted_command(self) -> None:
        result = self.registry.execute(
            ToolCall(id="e3", name="exec", arguments={"command": "shutdown /s"}), self.ctx
        )
        self.assertFalse(result.ok)
        self.assertIn("策略拒绝", result.content)

    # 验证需要审批时会调用审批回调。
    def test_approval_callback(self) -> None:
        # 换成「总是批准」的审批器
        from pyclaw.security import ApprovalManager

        self.runtime.approvals = ApprovalManager(self.runtime.config, prompt=lambda req: True)
        self.ctx.approvals = self.runtime.approvals
        result = self.registry.execute(
            ToolCall(id="e4", name="exec", arguments={"command": "whoami"}), self.ctx
        )
        self.assertTrue(result.ok, result.content)


class TestRegistryBasics(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.ctx = tool_context(self.runtime)
        self.registry = self.runtime.registry

    # 验证未知工具会返回错误。
    def test_unknown_tool(self) -> None:
        result = self.registry.execute(ToolCall(id="x", name="not_a_tool", arguments={}), self.ctx)
        self.assertFalse(result.ok)
        self.assertIn("未知工具", result.content)

    # 验证缺少必填参数时返回错误。
    def test_missing_required_arg(self) -> None:
        result = self.registry.execute(ToolCall(id="x", name="read_file", arguments={}), self.ctx)
        self.assertFalse(result.ok)
        self.assertIn("缺少必填参数", result.content)

    # 验证能修复部分格式异常的 JSON 参数。
    def test_repair_json(self) -> None:
        self.assertEqual(repair_json('```json\n{"path": "a.txt"}\n```'), {"path": "a.txt"})
        self.assertEqual(repair_json('{"path": "a.txt",}'), {"path": "a.txt"})
        self.assertEqual(repair_json("{'path': 'a.txt'}"), {"path": "a.txt"})
        self.assertIsNone(repair_json("not json"))

    # 验证工具描述符合预期的接口结构。
    def test_tool_schema_shape(self) -> None:
        specs = self.registry.specs()
        self.assertTrue(specs)
        for spec in specs:
            self.assertEqual(spec["type"], "function")
            self.assertIn("name", spec["function"])
            self.assertEqual(spec["function"]["parameters"]["type"], "object")

    # 验证长期记忆工具可以读写。
    def test_memory_tools(self) -> None:
        write = self.registry.execute(
            ToolCall(id="m1", name="memory_write", arguments={"text": "用户使用 Windows", "kind": "user"}),
            self.ctx,
        )
        self.assertTrue(write.ok)
        search = self.registry.execute(
            ToolCall(id="m2", name="memory_search", arguments={"query": "Windows"}), self.ctx
        )
        self.assertTrue(search.ok)
        self.assertIn("Windows", search.content)


if __name__ == "__main__":
    unittest.main()
