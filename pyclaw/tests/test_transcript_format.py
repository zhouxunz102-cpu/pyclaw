from __future__ import annotations

import unittest

from pyclaw.desktop.open_link import browser_target
from pyclaw.desktop.transcript_format import inline_parts, markdown_blocks, plainize_markdown, strip_md_inline_chunk


class TestTranscriptFormat(unittest.TestCase):
    def test_plainize(self) -> None:
        raw = "## 标题\n\n**粗体** 和 `code`。\n- 条目\n"
        plain = plainize_markdown(raw)
        self.assertNotIn("**", plain)
        self.assertNotIn("##", plain)
        self.assertIn("粗体", plain)
        self.assertIn("•", plain)

    def test_strip_chunk(self) -> None:
        self.assertEqual(strip_md_inline_chunk("**a**"), "a")

    # 覆盖重点格式、编号列表和普通标识符。
    def test_rich_emphasis_and_lists(self):
        segments = [(kind, text) for kind, text, _ in inline_parts(
            "__重点__ _斜体_ ***粗斜体*** ~~旧值~~ file_name"
        ) if kind != "text"]
        self.assertEqual(segments, [("bold", "重点"), ("italic", "斜体"),
                                    ("bold_italic", "粗斜体"), ("strike", "旧值")])
        self.assertEqual(list(markdown_blocks("2) 第二项\n---")), [("list", "2. 第二项"), ("rule", "")])
        self.assertEqual(plainize_markdown("path_name"), "path_name")

    # 识别表格、代码和带括号的来源链接，保留问号与参数。
    def test_markdown_structure_and_links(self):
        blocks = list(markdown_blocks("## 对比\n| 名称 | 结果 |\n| --- | :---: |\n| A | 好 |"))
        self.assertEqual(blocks[0], ("heading", "对比"))
        self.assertEqual(blocks[1], ("table", [["名称", "结果"], ["A", "好"]]))
        url = "https://example.org/wiki/A_(B)?q=1&tab=2"
        self.assertEqual(list(inline_parts(f"[来源]({url})")), [("link", "来源", url)])
        self.assertEqual(browser_target(url), url)
        self.assertEqual(browser_target("file:///C:/private.txt"), "")


if __name__ == "__main__":
    unittest.main()
