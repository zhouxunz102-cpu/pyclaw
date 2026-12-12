"""技能（Skill）：用 Markdown 教 agent 一套做法，而不是改代码。

一个技能就是一个目录加一个 `SKILL.md`：

    workspace/skills/deploy-site/SKILL.md
    ---
    name: deploy-site
    description: 当用户要求部署静态站点到服务器时使用。
    ---
    # 部署静态站点
    1. 运行 `python build.py`
    2. ...

为什么用 Markdown 而不是 Python 插件？
    - 写给模型看的「流程知识」，用自然语言最直接；
    - 不需要重启、不引入代码执行风险；
    - 非程序员也能写。

格式约定（对齐 OpenClaw / ClawHub 的 skill 格式）：
    - YAML frontmatter 必填 `name` 与 `description`；
    - `description` 是模型决定是否加载的**唯一依据**，要写「何时用」而非「是什么」；
    - 正文是给模型看的操作手册，可以有步骤、示例、注意事项。

加载策略：
    启动时扫描所有 `SKILL.md`，只解析元数据（轻）；正文按需读取（重）。
    这就是「渐进式披露」——30 个技能也只占几十行 Prompt。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..util import read_text


@dataclass
class Skill:
    """一个技能的元数据 + 正文。"""

    name: str
    description: str
    path: Path
    body: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    # 将当前对象转换为字典。
    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "path": str(self.path),
            "meta": self.meta,
        }


# 解析 `---` 包裹的极简 YAML 头。
def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """解析 `---` 包裹的极简 YAML 头。

    只支持 `key: value` 与 `key: [a, b]`，不支持嵌套——技能头只需要这几个字段。
    引入 PyYAML 会给「零依赖」破例，而且 YAML 的复杂度对教学项目是负担。
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    _, header, body = parts
    meta: dict[str, Any] = {}
    for line in header.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not key:
            continue
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        elif value in ("true", "false"):
            meta[key] = value == "true"
        else:
            meta[key] = value.strip("'\"")
    return meta, body.lstrip("\n")


class SkillLoader:
    """扫描目录、解析技能、提供索引与读取。"""

    # 设置技能搜索目录与索引上限。
    def __init__(self, dirs: list[str | Path], max_skills: int = 100):
        self.dirs = [Path(d).expanduser() for d in dirs]
        self.max_skills = max_skills
        self._skills: dict[str, Skill] = {}
        self.errors: list[str] = []

    # -- 发现 ---------------------------------------------------------------

    # 重新扫描（支持热更新：改完 SKILL.md 下次对话生效）。
    def discover(self) -> "SkillLoader":
        """重新扫描（支持热更新：改完 SKILL.md 下次对话生效）。"""
        self._skills.clear()
        self.errors.clear()
        for root in self.dirs:
            if not root.is_dir():
                continue
            # 支持两种布局：skills/<name>/SKILL.md 与 skills/SKILL.md
            candidates = sorted(root.glob("*/SKILL.md")) + sorted(root.glob("SKILL.md"))
            for path in candidates:
                if len(self._skills) >= self.max_skills:
                    self.errors.append(f"技能数量超过上限 {self.max_skills}，其余被忽略")
                    break
                try:
                    skill = self._load_one(path)
                except Exception as exc:  # noqa: BLE001 - 单个坏技能不该拖垮整体
                    self.errors.append(f"{path}: {exc}")
                    continue
                if skill.name in self._skills:
                    self.errors.append(
                        f"技能重名：{skill.name}（{path}），已保留先发现的那个"
                    )
                    continue
                self._skills[skill.name] = skill
        return self

    # 解析并加载一个技能文件。
    def _load_one(self, path: Path) -> Skill:
        text = read_text(path)
        meta, body = parse_frontmatter(text)
        name = str(meta.get("name") or path.parent.name).strip()
        description = str(meta.get("description") or "").strip()
        if not description:
            # 没有 description 的技能对模型不可见，等于没写，给出明确错误
            raise ValueError("SKILL.md 缺少 `description`（模型靠它决定是否加载）")
        if not body.strip():
            raise ValueError("SKILL.md 正文为空")
        return Skill(name=name, description=description, path=path, body=body.strip(), meta=meta)

    # 补入还没有的技能。同名保持先加载的版本。
    def merge_missing(self, other: "SkillLoader") -> "SkillLoader":
        for name, skill in other._skills.items():
            if name not in self._skills:
                self._skills[name] = skill
        for err in other.errors:
            if err not in self.errors:
                self.errors.append(err)
        return self

    # -- 查询 ---------------------------------------------------------------

    # 按标识查询条目。
    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)

    # 列出当前组件管理的条目。
    def list(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in sorted(self._skills.values(), key=lambda s: s.name)]

    # 给系统提示词用的技能索引（只含名字 + 描述）。
    def index_text(self, limit: int = 60) -> str:
        """给系统提示词用的技能索引（只含名字 + 描述）。"""
        if not self._skills:
            return ""
        lines = ["## 可用技能（需要时用 `skill_read` 读取正文）"]
        for skill in sorted(self._skills.values(), key=lambda s: s.name)[:limit]:
            lines.append(f"- `{skill.name}`: {skill.description}")
        return "\n".join(lines)

    # 按关键词粗排，供 CLI 使用。
    def search(self, query: str) -> list[Skill]:
        """按关键词粗排，供 CLI 使用。"""
        query_l = query.lower()
        return [
            s
            for s in self._skills.values()
            if query_l in s.name.lower() or query_l in s.description.lower()
        ]

    # 返回技能索引中的条目数量。
    def __len__(self) -> int:
        return len(self._skills)

    # 汇总当前组件的统计信息。
    def stats(self) -> dict[str, Any]:
        return {
            "count": len(self._skills),
            "dirs": [str(d) for d in self.dirs],
            "errors": self.errors,
        }
