"""定时任务工具。"""

from __future__ import annotations

from ..tools.cron_tools import CronAddTool, CronListTool, CronRemoveTool
from . import FeatureModule

MODULE = FeatureModule(
    id="automation",
    register_tools=lambda _policy, _bus, _config: [
        CronAddTool(),
        CronListTool(),
        CronRemoveTool(),
    ],
)