"""记忆系统测试：写入、去重、检索、与 MEMORY.md 同步。"""

from __future__ import annotations

import unittest

from pyclaw.memory.store import MemoryStore, format_recall

from .helpers import TempHome


class TestMemory(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.md = self.home.path / "workspace" / "MEMORY.md"
        self.md.parent.mkdir(parents=True, exist_ok=True)
        self.store = MemoryStore(self.home.path / "state.db", self.md)

    # 验证新增记忆时会写入 Markdown。
    def test_add_writes_markdown(self) -> None:
        mem_id = self.store.add("用户偏好 PowerShell", kind="user")
        self.assertGreater(mem_id, 0)
        text = self.md.read_text(encoding="utf-8")
        self.assertIn("用户偏好 PowerShell", text)
        self.assertIn("[user]", text)

    # 验证重复记忆能够去重。
    def test_dedupe(self) -> None:
        first = self.store.add("项目用 SQLite 存会话")
        second = self.store.add("项目用 SQLite 存会话")
        self.assertEqual(first, second)
        self.assertEqual(len(self.store.list_recent()), 1)

    # 验证记忆检索支持中英文关键词。
    def test_search_english_and_chinese(self) -> None:
        self.store.add("部署端口是 8080", kind="project")
        self.store.add("用户喜欢简洁回答", kind="preference")
        self.store.add("数据库用 SQLite，开启 WAL", kind="project")

        hits = self.store.search("部署端口")
        self.assertTrue(any("8080" in h["text"] for h in hits))

        hits = self.store.search("SQLite WAL")
        self.assertTrue(any("SQLite" in h["text"] for h in hits))

        self.assertEqual(self.store.search("完全不存在的词"), [])

    # 验证检索遵守结果数量上限。
    def test_search_limit(self) -> None:
        for i in range(10):
            self.store.add(f"事实编号 {i} 关于 python")
        self.assertLessEqual(len(self.store.search("python", k=3)), 3)

    # 验证可从 Markdown 导入记忆。
    def test_import_markdown(self) -> None:
        self.md.write_text(
            "# MEMORY.md\n\n- [user] 用户叫小林 (2026-01-01)\n- [fact] 项目使用 Python (2026-01-02)\n",
            encoding="utf-8",
        )
        self.assertEqual(self.store.import_markdown(), 2)
        # 再导一次不重复
        self.assertEqual(self.store.import_markdown(), 0)
        self.assertEqual(len(self.store.list_recent()), 2)

    # 验证可以删除单条或清空所有记忆。
    def test_delete_and_clear(self) -> None:
        mem_id = self.store.add("临时记忆")
        self.assertTrue(self.store.delete(mem_id))
        self.assertEqual(self.store.list_recent(), [])
        self.store.add("a")
        self.store.add("b")
        self.assertEqual(self.store.clear(), 2)

    # 验证记忆统计和展示格式正确。
    def test_stats_and_format(self) -> None:
        self.store.add("测试记忆")
        stats = self.store.stats()
        self.assertEqual(stats["entries"], 1)
        self.assertIn("fts", stats)
        rendered = format_recall(self.store.list_recent())
        self.assertIn("测试记忆", rendered)
        self.assertEqual(format_recall([]), "")


if __name__ == "__main__":
    unittest.main()
