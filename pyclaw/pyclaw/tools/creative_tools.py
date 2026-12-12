"""素材与灵感库工具。"""

from __future__ import annotations

import json
from typing import Any

from ..publish.creative_store import CreativeStore, resolve_creative_context
from .base import Tool, ToolContext, ToolResult
from .publish_tools import _coerce_str_list


class ListCreativeItemsTool(Tool):
    name = "list_creative_items"
    description = "按分类或标签检索素材与灵感。返回保存的正文、图片路径及来源链接，可基于这些条目提炼灵感。"
    parameters = {
        "kind": {"type": "string", "description": "可选：material | idea，不填则全部"},
        "limit": {"type": "integer", "description": "最多条数，默认 30"},
        "category": {"type": "string", "description": "分类名称"},
        "tags": {"type": "array", "items": {"type": "string"}, "description": "精确匹配所有指定标签"},
        "include_archived": {"type": "boolean", "description": "是否包含已归档"},
    }
    required: list[str] = []
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = CreativeStore(ctx.config.paths.home)
        kind = str(args.get("kind") or "").strip().lower() or None
        if kind and kind not in {"material", "idea"}:
            return ToolResult.error("kind 应为 material 或 idea", tool=self.name)
        limit = int(args.get("limit") or 30)
        filters = {"kind": kind, "category": str(args.get("category") or ""),
                   "tags": _coerce_str_list(args.get("tags")), "limit": limit}
        items = store.list_items(status="active", **filters)
        if bool(args.get("include_archived")):
            archived = store.list_items(status="archived", **filters)
            seen = {i["item_id"] for i in items}
            for row in archived:
                if row["item_id"] not in seen:
                    items.append(row)
        lines = [f"素材与灵感库共 {len(items)} 条。"]
        for row in items:
            extra = ""
            if row["kind"] == "material" and row.get("files"):
                extra = f"  文件 {len(row['files'])} 个"
            lines.append(
                f"- {row['item_id']}｜{row['kind_label']}｜{row.get('title') or row.get('body_preview')[:24]}{extra}"
            )
        payload = {"kind": "creative_list", "items": items}
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(ok=True, content="\n".join(lines), meta={"items": items, "count": len(items)})


class SaveCreativeItemTool(Tool):
    name = "save_creative_item"
    description = (
        "保存或更新一条素材（本地文件路径+备注）或想法（文字灵感）。"
        "生成发稿文案前可先写入库中统一管理。"
    )
    parameters = {
        "item_id": {"type": "string", "description": "可选，更新时填写"},
        "kind": {"type": "string", "description": "material | idea"},
        "title": {"type": "string", "description": "标题或素材名"},
        "body": {"type": "string", "description": "想法正文或素材说明"},
        "files": {
            "type": "array",
            "items": {"type": "string"},
            "description": "素材类：本地图片/视频路径",
        },
        "tags": {"type": "array", "items": {"type": "string"}, "description": "标签"},
        "category": {"type": "string", "description": "分类"},
        "links": {"type": "array", "items": {"type": "string"}, "description": "长文来源链接"},
    }
    required = ["kind"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        store = CreativeStore(ctx.config.paths.home)
        try:
            row = store.upsert(
                item_id=str(args.get("item_id") or ""),
                kind=str(args.get("kind") or ""),
                title=str(args.get("title") or ""),
                body=str(args.get("body") or ""),
                files=_coerce_str_list(args.get("files")),
                tags=_coerce_str_list(args.get("tags")),
                category=args.get("category"),
                links=_coerce_str_list(args.get("links")) if "links" in args else None,
            )
        except ValueError as exc:
            return ToolResult.error(str(exc), tool=self.name)
        text = f"已保存 {row['kind_label']} {row['item_id']}：{row.get('title') or row.get('body_preview')[:40]}"
        return ToolResult(ok=True, content=text, meta={"item": row})


class ComposeFromCreativeTool(Tool):
    name = "compose_from_creative"
    description = (
        "从若干素材/想法条目合并出备稿上下文（标题提示、正文草稿、媒体路径、可送入对话的 prompt）。"
        "用户选定素材后生成文案或调用 prepare_publish 时使用。"
    )
    parameters = {
        "item_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "creative 条目 ID 列表",
        }
    }
    required = ["item_ids"]
    read_only = True
    category = "publish"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        ids = _coerce_str_list(args.get("item_ids"))
        if not ids:
            return ToolResult.error("请提供 item_ids", tool=self.name)
        bundle = resolve_creative_context(ctx.config.paths.home, ids)
        if not bundle.get("items"):
            return ToolResult.error("没有找到有效条目", tool=self.name)
        lines = [
            "已合并素材与想法，可据此生成基准稿。",
            f"- 条目：{', '.join(bundle['item_ids'])}",
        ]
        if bundle.get("title_hint"):
            lines.append(f"- 标题提示：{bundle['title_hint']}")
        if bundle.get("media_paths"):
            lines.append(f"- 媒体路径 {len(bundle['media_paths'])} 个")
        lines.append("")
        lines.append(bundle.get("chat_prompt") or "")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(bundle, ensure_ascii=False, indent=2))
        lines.append("```")
        return ToolResult(
            ok=True,
            content="\n".join(lines),
            meta=bundle,
            display="creative_compose",
        )