"""人设画像与分平台改稿工具。"""

from __future__ import annotations

import json
from typing import Any

from ..publish.audience_inference import infer_audience_from_history, render_inference_model_text
from ..publish.copy_adapt import generate_platform_overrides, normalize_platform_overrides
from ..publish.cards import _normalize_platforms
from ..publish.heat_analysis import seed_demo_metrics
from ..publish.persona_store import PublishPersonaStore
from .base import Tool, ToolContext, ToolResult
from .publish_tools import _coerce_str_list


class GetPublishPersonasTool(Tool):
    name = "get_publish_personas"
    description = (
        "读取本地创作者画像与各平台人设、观众画像（微博/抖音/B站/小红书）。"
        "分平台改稿前应先了解这些人设；用户可要求 update_publish_persona 更新。"
    )
    parameters: dict[str, Any] = {}
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        payload = PublishPersonaStore(ctx.config.paths.home).load()
        lines = [
            "创作者与各平台人设（本地 publish_personas.json）：",
            f"- 领域：{payload.get('creator', {}).get('niche') or '（未填）'}",
            f"- 语气：{payload.get('creator', {}).get('tone') or '（未填）'}",
        ]
        for pid, block in (payload.get("platforms") or {}).items():
            lines.append(f"- {pid} 观众：{(block.get('audience_persona') or '')[:48]}")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(ok=True, content="\n".join(lines), meta={"personas": payload})


class UpdatePublishPersonaTool(Tool):
    name = "update_publish_persona"
    description = (
        "更新创作者或单平台的人设/观众画像字段。"
        "也可用 profile_text 一次写入创作者自述并由规则抽取摘要。"
    )
    parameters = {
        "summary": {"type": "string", "description": "创作者一句话介绍"},
        "niche": {"type": "string", "description": "内容领域/定位"},
        "tone": {"type": "string", "description": "语气风格"},
        "notes": {"type": "string", "description": "其他备注"},
        "platform": {"type": "string", "description": "可选，只改该平台：weibo|douyin|bilibili|xiaohongshu"},
        "creator_persona": {"type": "string", "description": "该平台上的创作者人设"},
        "audience_persona": {"type": "string", "description": "该平台目标观众画像"},
        "style_notes": {"type": "string", "description": "该平台文风要点"},
        "profile_text": {
            "type": "string",
            "description": "可选，用户长篇自述；会抽取领域/语气写入创作者画像",
        },
    }
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = PublishPersonaStore(ctx.config.paths.home)
        text = str(args.get("profile_text") or "").strip()
        if text:
            payload = store.apply_profile_text(text)
        else:
            payload = store.save(dict(args))
        return ToolResult(
            ok=True,
            content="已更新发稿人设画像。\n\n```json\n"
            + json.dumps(payload, ensure_ascii=False, indent=2)
            + "\n```",
            meta={"personas": payload},
        )


class InferAudienceFromHitsTool(Tool):
    name = "infer_audience_from_hits"
    description = (
        "根据本地「爆款」热度历史（record_publish_metrics 录入的快照）与各平台表现最好的作品，"
        "自动推断观众画像（选题偏好、互动习惯），并可写回 publish_personas.json。"
        "用户说「从数据推断观众」「根据爆款更新画像」时调用。"
    )
    parameters = {
        "days": {"type": "integer", "description": "回看多少天，默认 90"},
        "hit_percentile": {
            "type": "number",
            "description": "热度分位阈值 50–95，默认 70（约前 30% 视为爆款）",
        },
        "platform": {"type": "string", "description": "可选，只推断单一平台"},
        "apply": {
            "type": "boolean",
            "description": "为 true 时将推断的 audience_persona 写入人设文件",
        },
        "include_demo": {
            "type": "boolean",
            "description": "离线演示：库为空时写入 demo 曲线",
        },
    }
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        home = ctx.config.paths.home
        if bool(args.get("include_demo")) or str(ctx.config.get("agent.provider") or "") == "mock":
            seed_demo_metrics(home)
        platform = str(args.get("platform") or "").strip().lower() or None
        if platform:
            try:
                _normalize_platforms(platform, [])
            except ValueError as exc:
                return ToolResult.error(str(exc), tool=self.name)
        payload = infer_audience_from_history(
            home,
            days=int(args.get("days") or 90),
            hit_percentile=float(args.get("hit_percentile") or 70),
            platform=platform,
            apply=bool(args.get("apply")),
        )
        return ToolResult(
            ok=True,
            content=render_inference_model_text(payload),
            display="audience_inference",
            meta={"inference": payload, "kind": "audience_inference"},
        )


class AdaptPublishCopyTool(Tool):
    name = "adapt_publish_copy"
    description = (
        "根据创作者与各平台人设/观众画像，从基准 title/body 生成各平台差异化文案（platform_overrides）。"
        "真实模型可先改写再传入 prepare_publish；离线规则会给出示例变体。"
        "生成后请用 prepare_publish 带上 platform_overrides 或 adapt_from_personas=true 出确认卡。"
    )
    parameters = {
        "title": {"type": "string", "description": "基准标题"},
        "body": {"type": "string", "description": "基准正文"},
        "platforms": {
            "type": "array",
            "items": {"type": "string"},
            "description": "要改稿的平台，默认四平台",
        },
        "tags": {"type": "array", "items": {"type": "string"}, "description": "基准话题"},
        "creator_notes": {"type": "string", "description": "可选，本篇额外说明"},
        "platform_overrides": {
            "type": "object",
            "description": "可选，模型已写好覆盖稿时直接传入（会校验平台键）",
        },
    }
    required = ["title", "body"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "").strip()
        if not title and not body:
            return ToolResult.error("标题与正文不能同时为空", tool=self.name)
        try:
            keys = _normalize_platforms(
                "",
                _coerce_str_list(args.get("platforms"))
                or ["weibo", "douyin", "bilibili", "xiaohongshu"],
            )
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        manual = args.get("platform_overrides")
        if manual and isinstance(manual, dict):
            overrides = normalize_platform_overrides(manual, platforms=keys)
            bundle = {
                "kind": "publish_platform_overrides",
                "base_title": title,
                "base_body": body,
                "platform_overrides": overrides,
                "adaptation_notes": {p: "模型/用户提供" for p in overrides},
            }
        else:
            bundle = generate_platform_overrides(
                ctx.config.paths.home,
                title=title,
                body=body,
                platforms=keys,
                tags=_coerce_str_list(args.get("tags")),
                creator_notes=str(args.get("creator_notes") or ""),
            )
        lines = [
            "已生成各平台文案覆盖（platform_overrides），请核对后再 prepare_publish。",
            f"- 基准标题：{bundle.get('base_title')}",
        ]
        for pid, block in (bundle.get("platform_overrides") or {}).items():
            note = (bundle.get("adaptation_notes") or {}).get(pid, "")
            lines.append(f"- {pid}：{block.get('title', '')[:32]}（{note[:40]}）")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(bundle, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(ok=True, content="\n".join(lines), meta=bundle)