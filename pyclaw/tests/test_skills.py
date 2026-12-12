"""技能加载测试：frontmatter 解析、发现、错误处理、索引生成。"""

from __future__ import annotations

import unittest
from pathlib import Path

from pyclaw.skills.loader import SkillLoader, parse_frontmatter

from .helpers import temp_dir


class TestFrontmatter(unittest.TestCase):
    # 验证能解析技能文件的元数据和正文。
    def test_parse(self) -> None:
        text = "---\nname: demo\ndescription: 演示技能\nversion: 0.1.0\ntags: [a, b]\n---\n\n# 正文\n内容"
        meta, body = parse_frontmatter(text)
        self.assertEqual(meta["name"], "demo")
        self.assertEqual(meta["description"], "演示技能")
        self.assertEqual(meta["tags"], ["a", "b"])
        self.assertTrue(body.startswith("# 正文"))

    # 验证可识别没有元数据头的技能文本。
    def test_no_frontmatter(self) -> None:
        meta, body = parse_frontmatter("# 只有正文")
        self.assertEqual(meta, {})
        self.assertEqual(body, "# 只有正文")


class TestLoader(unittest.TestCase):
    # 准备单个测试需要的隔离环境。
    def setUp(self) -> None:
        import shutil

        from .helpers import make_temp_dir

        self.root = make_temp_dir("skills-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.skills_dir = self.root / "skills"
        self.skills_dir.mkdir()

    # 写入测试所用的技能文件。
    def _write(self, name: str, description: str, body: str = "步骤 1") -> Path:
        folder = self.skills_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "SKILL.md"
        path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n", encoding="utf-8")
        return path

    # 验证可发现并按名称查询技能。
    def test_discover_and_get(self) -> None:
        self._write("deploy", "部署站点时使用")
        self._write("review", "代码审查时使用")
        loader = SkillLoader([self.skills_dir]).discover()
        self.assertEqual(len(loader), 2)
        skill = loader.get("deploy")
        assert skill is not None
        self.assertEqual(skill.description, "部署站点时使用")
        self.assertIn("步骤 1", skill.body)
        index = loader.index_text()
        self.assertIn("deploy", index)
        self.assertIn("部署站点时使用", index)

    # 验证缺失技能描述会报告错误。
    def test_missing_description_is_error(self) -> None:
        path = self.skills_dir / "bad" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("---\nname: bad\n---\n\n正文\n", encoding="utf-8")
        loader = SkillLoader([self.skills_dir]).discover()
        self.assertEqual(len(loader), 0)
        self.assertTrue(any("description" in e for e in loader.errors))

    # 验证同名技能按预期处理。
    def test_duplicate_name(self) -> None:
        self._write("dup", "第一个")
        # 同名，不同目录：应保留第一个并记录错误
        other = self.root / "skills2" / "dup"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text(
            "---\nname: dup\ndescription: 第二个\n---\n\n正文\n", encoding="utf-8"
        )
        loader = SkillLoader([self.skills_dir, self.root / "skills2"]).discover()
        self.assertEqual(len(loader), 1)
        self.assertTrue(any("重名" in e for e in loader.errors))
        skill = loader.get("dup")
        assert skill is not None
        self.assertEqual(skill.description, "第一个")

    # 验证没有技能时索引为空。
    def test_empty_index(self) -> None:
        loader = SkillLoader([self.skills_dir / "nope"]).discover()
        self.assertEqual(loader.index_text(), "")
        self.assertEqual(loader.list(), [])


if __name__ == "__main__":
    unittest.main()
