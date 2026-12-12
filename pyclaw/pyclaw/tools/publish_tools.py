"""自媒体发稿工具：只生成发布前确认卡，不调用平台发帖接口。"""

from __future__ import annotations

from typing import Any

from ..publish.analytics_store import PublishAnalyticsStore
from ..publish.cards import (
    _normalize_platforms,
    build_publish_card,
    build_publish_work,
    render_model_text,
)
from ..publish.copy_adapt import generate_platform_overrides, normalize_platform_overrides
from ..publish.works_store import PublishWorksStore, new_work_id
from ..publish.heat_analysis import (
    analyze_publish_heat,
    compare_work_platforms,
    render_compare_model_text,
    render_heat_model_text,
    seed_demo_metrics,
)
from .base import Tool, ToolContext, ToolResult


class PreparePublishTool(Tool):
    name = "prepare_publish"
    description = (
        "为微博、抖音、哔哩哔哩或小红书生成「发布前确认卡」。"
        "可传 platform（单平台）或 platforms（多平台数组）。"
        "默认各平台共用基准 title/body；传 platform_overrides 或 adapt_from_personas=true 可为各平台生成差异化文案。"
        "用户要在对应平台本人发布：本工具只备稿、展示确认卡并提供发布页链接，不会在未确认时代发。"
    )
    parameters = {
        "platform": {
            "type": "string",
            "description": "单平台时填写：weibo | douyin | bilibili | xiaohongshu",
        },
        "platforms": {
            "type": "array",
            "description": "多平台时填写，与 platform 二选一或同时用（会合并去重）",
            "items": {"type": "string"},
        },
        "title": {"type": "string", "description": "标题或微博短文标题"},
        "body": {"type": "string", "description": "正文、描述或笔记内容"},
        "account": {"type": "string", "description": "可选，发稿账号昵称或 @ 名，便于用户核对"},
        "media_paths": {
            "type": "array",
            "description": "可选，本地图片/视频路径列表",
            "items": {"type": "string"},
        },
        "tags": {
            "type": "array",
            "description": "可选，话题标签",
            "items": {"type": "string"},
        },
        "work_id": {
            "type": "string",
            "description": "可选，沿用已有作品 ID；省略则新建并写入作品库",
        },
        "platform_overrides": {
            "type": "object",
            "description": "可选，分平台文案：{ weibo: {title, body, tags}, ... }",
        },
        "adapt_from_personas": {
            "type": "boolean",
            "description": "为 true 时按本地人设/观众画像自动生成各平台 platform_overrides",
        },
        "creator_notes": {
            "type": "string",
            "description": "配合 adapt_from_personas，本篇额外说明",
        },
        "creative_item_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "可选，引用素材/灵感库条目，合并正文与 media_paths",
        },
    }
    required = ["title", "body"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        media = _coerce_str_list(args.get("media_paths"))
        tags = _coerce_str_list(args.get("tags"))
        account = str(args.get("account") or "")
        title = str(args.get("title") or "")
        body = str(args.get("body") or "")
        creative_ids = _coerce_str_list(args.get("creative_item_ids"))
        if creative_ids:
            from ..publish.creative_store import resolve_creative_context

            bundle = resolve_creative_context(ctx.config.paths.home, creative_ids)
            if not title.strip() and bundle.get("title_hint"):
                title = str(bundle["title_hint"])
            extra_body = str(bundle.get("body_draft") or "").strip()
            if extra_body:
                body = (body.strip() + "\n\n" + extra_body).strip() if body.strip() else extra_body
            for path in bundle.get("media_paths") or []:
                if path not in media:
                    media.append(path)
            for t in bundle.get("tags") or []:
                if t not in tags:
                    tags.append(t)
        if not title.strip() and not body.strip():
            return ToolResult.error("标题与正文不能同时为空（可只传 creative_item_ids）", tool=self.name)
        try:
            keys = _normalize_platforms(
                str(args.get("platform") or ""),
                _coerce_str_list(args.get("platforms")),
            )
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        wid = str(args.get("work_id") or "").strip() or new_work_id()
        adaptation_notes: dict[str, str] = {}
        overrides: dict[str, Any] = {}
        if bool(args.get("adapt_from_personas")):
            bundle = generate_platform_overrides(
                ctx.config.paths.home,
                title=title,
                body=body,
                platforms=keys,
                tags=tags,
                creator_notes=str(args.get("creator_notes") or ""),
            )
            overrides = bundle.get("platform_overrides") or {}
            adaptation_notes = bundle.get("adaptation_notes") or {}
        elif args.get("platform_overrides"):
            overrides = normalize_platform_overrides(args.get("platform_overrides"), platforms=keys)
        works = PublishWorksStore(ctx.config.paths.home)
        try:
            works.upsert_from_prepare(
                work_id=wid,
                title=title,
                body=body,
                platforms=keys,
                account=account,
                tags=tags,
                media_paths=media,
                platform_overrides=overrides,
            )
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        try:
            if len(keys) == 1:
                from ..publish.copy_adapt import resolve_platform_copy

                key = keys[0]
                p_title, p_body, p_tags, is_variant = resolve_platform_copy(
                    key,
                    title=title,
                    body=body,
                    tags=tags,
                    overrides=overrides,
                )
                card = build_publish_card(
                    platform=key,
                    title=p_title,
                    body=p_body,
                    account=account,
                    media_paths=media,
                    tags=p_tags,
                    work_id=wid,
                    adaptation_note=adaptation_notes.get(key, ""),
                    copy_variant=is_variant,
                )
                if is_variant or overrides:
                    card["base_title"] = title
                    card["base_body"] = body
                cards = [card]
                content = render_model_text(card)
            else:
                work = build_publish_work(
                    platforms=keys,
                    title=title,
                    body=body,
                    account=account,
                    media_paths=media,
                    tags=tags,
                    work_id=wid,
                    platform_overrides=overrides,
                    adaptation_notes=adaptation_notes,
                )
                cards = work["cards"]
                content = render_model_text(work)
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        return ToolResult(
            ok=True,
            content=content,
            display="publish_confirm",
            meta={
                "cards": cards,
                "work_id": wid,
                "kind": "publish_work" if len(cards) > 1 else "publish_confirm",
                "count": len(cards),
            },
        )


class RecordPublishMetricsTool(Tool):
    name = "record_publish_metrics"
    description = (
        "记录某一平台一条作品的热度快照（阅读/赞/评/转发/收藏）。"
        "用于后续分析各平台热度变化；数据来自用户提供的后台截图或平台开放读接口，不会自动爬取。"
    )
    parameters = {
        "platform": {"type": "string", "description": "weibo | douyin | bilibili | xiaohongshu"},
        "views": {"type": "integer", "description": "播放/阅读数"},
        "likes": {"type": "integer", "description": "点赞数"},
        "comments": {"type": "integer", "description": "评论数"},
        "shares": {"type": "integer", "description": "转发/分享数，可 0"},
        "collects": {"type": "integer", "description": "收藏数，可 0"},
        "work_id": {"type": "string", "description": "可选，同一作品 ID（与 prepare_publish 的 work_id 一致）"},
        "title": {"type": "string", "description": "可选，作品标题"},
        "post_url": {"type": "string", "description": "可选，作品链接"},
        "note": {"type": "string", "description": "可选备注，如「发布后 24h」"},
    }
    required = ["platform", "views", "likes", "comments"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        platform = str(args.get("platform") or "").strip().lower()
        try:
            _normalize_platforms(platform, [])
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        store = PublishAnalyticsStore(ctx.config.paths.home)
        wid = str(args.get("work_id") or "").strip()
        row = store.record(
            platform=platform,
            views=int(args.get("views") or 0),
            likes=int(args.get("likes") or 0),
            comments=int(args.get("comments") or 0),
            shares=int(args.get("shares") or 0),
            collects=int(args.get("collects") or 0),
            work_id=wid,
            title=str(args.get("title") or ""),
            post_url=str(args.get("post_url") or ""),
            note=str(args.get("note") or ""),
            source="agent",
        )
        if wid:
            PublishWorksStore(ctx.config.paths.home).on_metrics_recorded(wid, platform)
        text = (
            f"已记录 {platform} 热度快照：热度 {row['heat']}，阅读 {row['views']}，"
            f"赞 {row['likes']}，评 {row['comments']}。"
        )
        if wid:
            text += f" 已关联作品库 work_id={wid}。"
        return ToolResult(ok=True, content=text, meta={"snapshot": row, "work_id": wid})


class AnalyzePublishHeatTool(Tool):
    name = "analyze_publish_heat"
    description = (
        "分析各平台发布热度变化：环比上次快照、近 N 日趋势、平台排名。"
        "用户问「哪个平台更火」「热度变化」「数据复盘」时调用。若无数据会说明如何先用 record_publish_metrics 录入。"
    )
    parameters = {
        "days": {"type": "integer", "description": "统计最近多少天，默认 30"},
        "platform": {"type": "string", "description": "可选，只看单一平台"},
        "work_id": {"type": "string", "description": "可选，限定同一作品"},
        "include_demo": {
            "type": "boolean",
            "description": "离线演示时若为 true 且库为空，会写入演示曲线再分析",
        },
    }
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        home = ctx.config.paths.home
        if bool(args.get("include_demo")) or str(ctx.config.get("agent.provider") or "") == "mock":
            seed_demo_metrics(home)
        days = int(args.get("days") or 30)
        platform = str(args.get("platform") or "").strip().lower() or None
        work_id = str(args.get("work_id") or "").strip() or None
        if platform:
            try:
                _normalize_platforms(platform, [])
            except ValueError as exc:
                return ToolResult.error(str(exc), tool=self.name)
        payload = analyze_publish_heat(home, days=days, platform=platform, work_id=work_id)
        return ToolResult(
            ok=True,
            content=render_heat_model_text(payload),
            display="publish_heat",
            meta={"analysis": payload, "kind": "publish_heat"},
        )


class ComparePublishWorkTool(Tool):
    name = "compare_publish_work"
    description = (
        "同一作品在四个平台的对比图：最新热度/阅读/点赞柱状对比 + 热度走势折线。"
        "需要 work_id（与发稿、录入指标时一致）。用户问「四平台对比」「同一篇哪边更火」时调用。"
    )
    parameters = {
        "work_id": {"type": "string", "description": "作品 ID，多平台共用同一值"},
        "days": {"type": "integer", "description": "近多少天内的快照，默认 30"},
        "include_demo": {
            "type": "boolean",
            "description": "离线演示：库为空时写入 demo-work-001 示例曲线",
        },
    }
    required = ["work_id"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        home = ctx.config.paths.home
        if bool(args.get("include_demo")) or str(ctx.config.get("agent.provider") or "") == "mock":
            seed_demo_metrics(home)
        work_id = str(args.get("work_id") or "").strip()
        try:
            payload = compare_work_platforms(home, work_id=work_id, days=int(args.get("days") or 30))
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        return ToolResult(
            ok=True,
            content=render_compare_model_text(payload),
            display="publish_compare",
            meta={"comparison": payload, "kind": "publish_compare"},
        )


def _coerce_str_list(raw: Any) -> list[str]:
    if raw in (None, ""):
        return []
    if isinstance(raw, list):
        return [str(item) for item in raw if str(item).strip()]
    text = str(raw).strip()
    return [text] if text else []