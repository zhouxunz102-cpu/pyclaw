"""通用工具函数测试：这些是最底层、最该稳定的部分。"""

from __future__ import annotations

import unittest
from pathlib import Path

from pyclaw.util import (
    deep_merge,
    estimate_tokens,
    html_to_text,
    load_dotenv,
    messages_tokens,
    slugify,
    truncate,
    write_text_atomic,
)

from .helpers import temp_dir


class TestText(unittest.TestCase):
    # 验证超长字符串可以按限制截断。
    def test_truncate(self) -> None:
        self.assertEqual(truncate("hello", 10), "hello")
        out = truncate("x" * 100, 10)
        self.assertTrue(out.startswith("x" * 10))
        self.assertIn("已截断", out)
        self.assertEqual(truncate("", 10), "")

    # 验证token 估算考虑中日韩字符。
    def test_estimate_tokens_cjk(self) -> None:
        # 中文基本 1 字 1 token，英文约 4 字符 1 token
        self.assertGreaterEqual(estimate_tokens("你好世界"), 4)
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens(""), 0)

    # 验证消息 token 估算包含工具调用。
    def test_messages_tokens_includes_tool_calls(self) -> None:
        msgs = [
            {"role": "user", "content": "hi"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "read_file", "arguments": '{"path":"a.txt"}'}}
                ],
            },
        ]
        plain = messages_tokens([{"role": "user", "content": "hi"}])
        self.assertGreater(messages_tokens(msgs), plain)

    # 验证HTML 可转换为纯文本。
    def test_html_to_text(self) -> None:
        html = "<html><head><style>x{}</style></head><body><h1>标题</h1><p>正文 &amp; 更多</p><script>alert(1)</script></body></html>"
        text = html_to_text(html)
        self.assertIn("标题", text)
        self.assertIn("正文 & 更多", text)
        self.assertNotIn("alert", text)
        self.assertNotIn("<h1>", text)

    # 验证输入文本可转为适合标识符的短名称。
    def test_slugify(self) -> None:
        self.assertEqual(slugify("Hello World!"), "hello-world")
        self.assertEqual(slugify("a/b:c"), "a-b-c")
        self.assertEqual(slugify(""), "session")


class TestFiles(unittest.TestCase):
    # 验证原子写入会创建父目录。
    def test_atomic_write_creates_parents(self) -> None:
        with temp_dir() as tmp:
            target = Path(tmp) / "a" / "b" / "c.txt"
            write_text_atomic(target, "内容\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "内容\n")
            # 不应残留临时文件
            self.assertEqual(list(target.parent.glob(".*.tmp")), [])

    # 验证可以从 dotenv 文件加载环境变量。
    def test_load_dotenv(self) -> None:
        with temp_dir() as tmp:
            env = Path(tmp) / ".env"
            env.write_text(
                "# comment\nFOO_PYCLAW_TEST=bar\nexport BAZ_PYCLAW_TEST='qux'\nBAD_LINE\n",
                encoding="utf-8",
            )
            loaded = load_dotenv(env)
            self.assertEqual(loaded["FOO_PYCLAW_TEST"], "bar")
            self.assertEqual(loaded["BAZ_PYCLAW_TEST"], "qux")
            self.assertNotIn("BAD_LINE", loaded)


class TestMerge(unittest.TestCase):
    # 验证嵌套配置能够递归合并。
    def test_deep_merge(self) -> None:
        base = {"a": {"x": 1, "y": 2}, "b": 3}
        override = {"a": {"y": 20, "z": 30}}
        merged = deep_merge(base, override)
        self.assertEqual(merged, {"a": {"x": 1, "y": 20, "z": 30}, "b": 3})
        # 不修改入参
        self.assertEqual(base["a"]["y"], 2)


if __name__ == "__main__":
    unittest.main()
