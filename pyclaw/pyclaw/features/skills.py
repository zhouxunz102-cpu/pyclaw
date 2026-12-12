"""技能目录工具。"""

from __future__ import annotations

from ..tools.skill_tools import SkillListTool, SkillReadTool
from . import FeatureModule

MODULE = FeatureModule(
    id="skills",
    register_tools=lambda _policy, _bus, _config: [
        SkillListTool(),
        SkillReadTool(),
    ],
)