"""作品库查询与状态更新。"""

from __future__ import annotations

import json
from typing import Any

from ..publish.works_store import (
    PLATFORM_STATUSES,
    PublishWorksStore,
    WORK_STATUSES,
    enrich_works_metrics,
)
from .base import Tool, ToolContext, ToolResult


class ListPublishWorksTool(Tool):
    name = "list_publish_works"
    description = "列出本地作品库中的备稿/发布任务，含 work_id、平台与状态。"
    parameters = {
        "limit": {"type": "integer", "description": "最多返回几条，默认 20"},
        "status": {"type": "string", "description": "可选筛选：draft|pending_publish|tracking|done|archived"},
    }
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = PublishWorksStore(ctx.config.paths.home)
        status = str(args.get("status") or "").strip().lower() or None
        if status and status not in WORK_STATUSES:
            return ToolResult.error(f"无效 status：{status}", tool=self.name)
        works = enrich_works_metrics(
            ctx.config.paths.home,
            store.list_works(limit=int(args.get("limit") or 20), status=status),
        )
        lines = [f"作品库共 {len(works)} 条（按最近更新排序）。"]
        for item in works:
            platforms = "、".join(item.get("platforms") or [])
            lines.append(
                f"- {item['work_id']}｜{item.get('title') or '(无标题)'}｜"
                f"{item.get('status_label')}｜平台 {platforms}"
            )
        payload = {"kind": "publish_work_list", "works": works}
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(ok=True, content="\n".join(lines), meta={"works": works, "count": len(works)})


class GetPublishWorkTool(Tool):
    name = "get_publish_work"
    description = "按 work_id 查看作品详情、各平台状态与最新指标摘要。"
    parameters = {
        "work_id": {"type": "string", "description": "作品 ID"},
    }
    required = ["work_id"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        wid = str(args.get("work_id") or "").strip()
        store = PublishWorksStore(ctx.config.paths.home)
        work = store.get(wid)
        if not work:
            return ToolResult.error(f"找不到作品 work_id={wid}", tool=self.name)
        enriched = enrich_works_metrics(ctx.config.paths.home, [work])[0]
        lines = [
            f"作品 {wid}：{work.get('title')}",
            f"状态：{work.get('status_label')}",
        ]
        for platform in work.get("platforms") or []:
            plabel = (work.get("platform_status_labels") or {}).get(platform, "")
            metric = (enriched.get("metrics") or {}).get(platform)
            extra = f" 热度 {metric['heat']}" if metric else ""
            lines.append(f"- {platform}：{plabel}{extra}")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(enriched, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(ok=True, content="\n".join(lines), meta={"work": enriched})


class UpdatePublishWorkTool(Tool):
    name = "update_publish_work"
    description = (
        "更新作品或某平台状态。平台状态：pending_confirm|jumped|metrics_recorded|user_done；"
        "作品状态：draft|pending_publish|tracking|done|archived。"
    )
    parameters = {
        "work_id": {"type": "string", "description": "作品 ID"},
        "status": {"type": "string", "description": "可选，整体作品状态"},
        "platform": {"type": "string", "description": "可选，配合 platform_status 使用"},
        "platform_status": {"type": "string", "description": "可选，单平台状态"},
    }
    required = ["work_id"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        wid = str(args.get("work_id") or "").strip()
        store = PublishWorksStore(ctx.config.paths.home)
        try:
            platform = str(args.get("platform") or "").strip().lower()
            platform_status = str(args.get("platform_status") or "").strip().lower()
            status = str(args.get("status") or "").strip().lower()
            work = store.get(wid)
            if not work:
                raise ValueError(f"找不到作品 work_id={wid}")
            if platform and platform_status:
                if platform_status not in PLATFORM_STATUSES:
                    raise ValueError(f"无效 platform_status：{platform_status}")
                work = store.set_platform_status(wid, platform, platform_status)
            if status:
                if status not in WORK_STATUSES:
                    raise ValueError(f"无效 status：{status}")
                work = store.set_work_status(wid, status)
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        text = f"已更新作品 {wid}，当前状态 {work.get('status_label')}。"
        return ToolResult(ok=True, content=text, meta={"work": work})