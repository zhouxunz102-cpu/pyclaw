"""安全策略测试：路径沙箱、只读模式、exec 判定。"""

from __future__ import annotations

import unittest

from pyclaw.security.policy import Policy, PolicyViolation

from .helpers import TempHome


class TestPolicy(unittest.TestCase):
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.config = self.home.config()
        self.policy = Policy(self.config)

    def test_workspace_inside(self) -> None:
        path = self.policy.resolve_path("notes/a.txt")
        self.assertTrue(str(path).startswith(str(self.policy.workspace)))
        # 允许 `./` 与嵌套
        nested = self.policy.resolve_path("./a/../b.txt")
        self.assertEqual(nested.name, "b.txt")

    def test_escape_rejected(self) -> None:
        with self.assertRaises(PolicyViolation):
            self.policy.resolve_path("../outside.txt")
        with self.assertRaises(PolicyViolation):
            self.policy.resolve_path("C:\\Windows\\win.ini")
        with self.assertRaises(PolicyViolation):
            self.policy.resolve_path("")

    def test_protected_write(self) -> None:
        with self.assertRaises(PolicyViolation):
            self.policy.resolve_path(".env", for_write=True)
        # 读取不受限
        self.assertTrue(self.policy.resolve_path(".env"))

    def test_readonly_mode(self) -> None:
        config = self.home.config(security={"mode": "readonly"})
        policy = Policy(config)
        self.assertFalse(policy.check_tool("write_file", writes=True).allowed)
        self.assertFalse(policy.check_tool("exec").allowed)
        self.assertTrue(policy.check_tool("read_file", read_only=True).allowed)
        with self.assertRaises(PolicyViolation):
            policy.resolve_path("x.txt", for_write=True)

    def test_full_mode_allows_outside(self) -> None:
        config = self.home.config(security={"mode": "full"})
        policy = Policy(config)
        resolved = policy.resolve_path("C:\\Temp\\pyclaw-outside.txt")
        self.assertTrue(str(resolved).lower().startswith("c:\\temp"))

    def test_exec_decisions(self) -> None:
        self.assertTrue(self.policy.check_exec("dir").allowed)
        self.assertTrue(self.policy.check_exec("echo hello").allowed)
        ask = self.policy.check_exec("whoami")
        self.assertTrue(ask.allowed)
        self.assertTrue(ask.requires_approval)
        self.assertFalse(self.policy.check_exec("rm -rf /").allowed)
        # 白名单前缀 + shell 元字符 → 仍要审批
        sneaky = self.policy.check_exec("echo hi; whoami")
        self.assertTrue(sneaky.allowed)
        self.assertTrue(sneaky.requires_approval)
        self.assertFalse(self.policy.check_exec("").allowed)

    def test_denied_tool(self) -> None:
        config = self.home.config(security={"denied_tools": ["exec"]})
        policy = Policy(config)
        self.assertFalse(policy.check_tool("exec").allowed)


if __name__ == "__main__":
    unittest.main()
