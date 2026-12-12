"""自媒体：作品库、素材、人设、发稿确认（工具 + HTTP）。"""

from __future__ import annotations

from . import FeatureModule


def _tools(_policy, _bus, _config):
    from ..tools.creative_tools import ComposeFromCreativeTool, ListCreativeItemsTool, SaveCreativeItemTool
    from ..tools.persona_tools import (
        AdaptPublishCopyTool,
        GetPublishPersonasTool,
        InferAudienceFromHitsTool,
        UpdatePublishPersonaTool,
    )
    from ..tools.publish_tools import (
        AnalyzePublishHeatTool,
        ComparePublishWorkTool,
        PreparePublishTool,
        RecordPublishMetricsTool,
    )
    from ..tools.work_tools import GetPublishWorkTool, ListPublishWorksTool, UpdatePublishWorkTool

    return [
        PreparePublishTool(),
        GetPublishPersonasTool(),
        UpdatePublishPersonaTool(),
        InferAudienceFromHitsTool(),
        AdaptPublishCopyTool(),
        RecordPublishMetricsTool(),
        AnalyzePublishHeatTool(),
        ComparePublishWorkTool(),
        ListCreativeItemsTool(),
        SaveCreativeItemTool(),
        ComposeFromCreativeTool(),
        ListPublishWorksTool(),
        GetPublishWorkTool(),
        UpdatePublishWorkTool(),
    ]


def _dispatch(gateway, handler, method: str, path: str, segments: list[str], query: dict) -> bool:
    from ..publish.http_api import try_handle_publish

    return try_handle_publish(gateway, handler, method, path, segments, query)


MODULE = FeatureModule(id="publish", register_tools=_tools, dispatch_http=_dispatch)