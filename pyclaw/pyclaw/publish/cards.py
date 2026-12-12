"""发布前确认卡：结构化载荷与平台发布页入口。"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

PLATFORM_IDS = frozenset({"weibo", "douyin", "bilibili", "xiaohongshu"})

_PLATFORMS: dict[str, dict[str, str]] = {
    "weibo": {
        "name": "微博",
        "publish_url": "https://weibo.com/",
        "hint": "在网页端写好图文后点击发送；本工具不会替你发微博。",
    },
    "bilibili": {
        "name": "哔哩哔哩",
        "publish_url": "https://member.bilibili.com/platform/upload/video/frame",
        "hint": "在创作中心上传视频并填写标题、分区与标签；视频文件需你在页面上传。",
    },
    "douyin": {
        "name": "抖音",
        "publish_url": "https://creator.douyin.com/creator-micro/content/upload",
        "hint": "在创作者中心上传短视频并确认发布；本工具不会代替你点击发布。",
    },
    "xiaohongshu": {
        "name": "小红书",
        "publish_url": "https://creator.xiaohongshu.com/publish/publish",
        "hint": "在创作者中心上传图文并确认；推荐在 App 内完成最后一步。",
    },
}


def _media_items(paths: list[str] | None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for raw in paths or []:
        text = str(raw or "").strip()
        if not text:
            continue
        path = Path(text)
        kind = "video" if path.suffix.lower() in {".mp4", ".mov", ".avi", ".mkv", ".webm"} else "image"
        items.append({"path": text, "name": path.name or text, "kind": kind})
    return items


def _copy_text(title: str, body: str, tags: list[str]) -> str:
    parts = [title.strip(), "", body.strip()]
    tag_line = " ".join(f"#{t.lstrip('#')}" for t in tags if str(t).strip())
    if tag_line:
        parts.extend(["", tag_line])
    return "\n".join(parts).strip()


# 组装单平台发布前确认卡。
def build_publish_card(
    *,
    platform: str,
    title: str,
    body: str,
    account: str = "",
    media_paths: list[str] | None = None,
    tags: list[str] | None = None,
    work_id: str = "",
    adaptation_note: str = "",
    copy_variant: bool = False,
) -> dict[str, Any]:
    key = str(platform or "").strip().lower()
    if key not in PLATFORM_IDS:
        allowed = "、".join(sorted(PLATFORM_IDS))
        raise ValueError(f"不支持的平台 `{platform}`，可选：{allowed}")
    title_clean = str(title or "").strip()
    body_clean = str(body or "").strip()
    if not title_clean and not body_clean:
        raise ValueError("标题与正文不能同时为空")
    meta = _PLATFORMS[key]
    tag_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
    media = _media_items(media_paths)
    card: dict[str, Any] = {
        "kind": "publish_confirm",
        "platform": key,
        "platform_name": meta["name"],
        "account": str(account or "").strip(),
        "title": title_clean,
        "body": body_clean,
        "body_preview": body_clean[:280] + ("…" if len(body_clean) > 280 else ""),
        "tags": tag_list,
        "media": media,
        "publish_url": meta["publish_url"],
        "platform_hint": meta["hint"],
        "copy_text": _copy_text(title_clean, body_clean, tag_list),
        "performed": False,
        "status": "pending_confirm",
    }
    if work_id:
        card["work_id"] = str(work_id)
    if adaptation_note:
        card["adaptation_note"] = str(adaptation_note)
    if copy_variant:
        card["copy_variant"] = True
    return card


def _normalize_platforms(platform: str, platforms: list[str] | None) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in list(platforms or []) + ([platform] if platform else []):
        key = str(raw or "").strip().lower()
        if not key or key in seen:
            continue
        if key not in PLATFORM_IDS:
            allowed = "、".join(sorted(PLATFORM_IDS))
            raise ValueError(f"不支持的平台 `{raw}`，可选：{allowed}")
        seen.add(key)
        ordered.append(key)
    if not ordered:
        raise ValueError("请至少选择一个平台：weibo、douyin、bilibili、xiaohongshu")
    return ordered


# 一篇作品对应多个平台的确认卡（可有 platform_overrides 分平台文案）。
def build_publish_work(
    *,
    platforms: list[str],
    title: str,
    body: str,
    account: str = "",
    media_paths: list[str] | None = None,
    tags: list[str] | None = None,
    work_id: str = "",
    platform_overrides: dict[str, dict[str, Any]] | None = None,
    adaptation_notes: dict[str, str] | None = None,
) -> dict[str, Any]:
    from .copy_adapt import cards_have_variants, normalize_platform_overrides, resolve_platform_copy

    keys = _normalize_platforms("", platforms)
    wid = str(work_id or "").strip() or secrets.token_hex(6)
    overrides = normalize_platform_overrides(platform_overrides, platforms=keys)
    tag_base = [str(t).strip() for t in (tags or []) if str(t).strip()]
    cards: list[dict[str, Any]] = []
    for key in keys:
        p_title, p_body, p_tags, is_variant = resolve_platform_copy(
            key,
            title=title,
            body=body,
            tags=tag_base,
            overrides=overrides,
        )
        note = (adaptation_notes or {}).get(key) or ""
        card = build_publish_card(
            platform=key,
            title=p_title,
            body=p_body,
            account=account,
            media_paths=media_paths,
            tags=p_tags,
            work_id=wid,
            adaptation_note=note,
            copy_variant=is_variant,
        )
        if is_variant or overrides:
            card["base_title"] = str(title or "").strip()
            card["base_body"] = str(body or "").strip()
        cards.append(card)
    title_clean = str(title or "").strip() or cards[0]["title"]
    body_clean = str(body or "").strip() or cards[0]["body"]
    body_preview = body_clean[:280] + ("…" if len(body_clean) > 280 else "")
    has_variants = cards_have_variants(cards)
    return {
        "kind": "publish_work",
        "work_id": wid,
        "title": title_clean,
        "body": body_clean,
        "body_preview": body_preview,
        "account": str(account or "").strip(),
        "tags": tag_base,
        "media": cards[0]["media"],
        "platforms": keys,
        "cards": cards,
        "platform_overrides": overrides,
        "has_platform_variants": has_variants,
        "performed": False,
    }


def render_model_text(payload: dict[str, Any]) -> str:
    """人话摘要 + JSON，供模型与会话回放使用。"""
    kind = payload.get("kind")
    lines: list[str] = []
    if kind == "publish_confirm":
        name = payload.get("platform_name") or payload.get("platform")
        lines.append(
            f"已为「{name}」生成发布前确认卡。用户需勾选核对并点击「去打开发布页」后，"
            "在平台界面本人完成发布；performed 始终为 false，助手不会代发。"
        )
        if payload.get("title"):
            lines.append(f"- 标题：{payload['title']}")
        if payload.get("account"):
            lines.append(f"- 账号：{payload['account']}")
        media = payload.get("media") or []
        if media:
            lines.append(f"- 素材 {len(media)} 个：" + "、".join(m.get("name", "") for m in media))
        lines.append(f"- 发布页：{payload.get('publish_url')}")
    elif kind == "publish_work":
        names = [
            _PLATFORMS.get(p, {}).get("name") or p
            for p in (payload.get("platforms") or [])
        ]
        variant = payload.get("has_platform_variants")
        lines.append(
            f"已为同一作品生成 {len(payload.get('cards') or [])} 张发布前确认卡（"
            + "、".join(names)
            + "）。"
            + ("各平台文案已按人设差异化；" if variant else "各平台共用基准稿；")
            + "每个平台需分别勾选并跳转；助手不会代发。"
        )
        if payload.get("title"):
            lines.append(f"- 基准标题：{payload['title']}")
        for card in payload.get("cards") or []:
            hint = ""
            if card.get("copy_variant"):
                hint = f"｜{card.get('title', '')[:24]}"
            lines.append(f"- {card.get('platform_name')}：{card.get('publish_url')}{hint}")
    else:
        lines.append(str(payload.get("note") or "没有发布确认信息。"))
    if payload.get("work_id"):
        lines.append(f"- work_id：`{payload['work_id']}`（作品库、录入指标、四平台对比请用同一 ID）")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)


def parse_model_payload(content: str) -> dict[str, Any]:
    marker = "```json"
    start = content.find(marker)
    if start < 0:
        raise ValueError("工具结果里没有 JSON")
    start = content.find("\n", start)
    end = content.find("```", start + 1)
    if start < 0 or end < 0:
        raise ValueError("JSON 代码块不完整")
    data = json.loads(content[start:end])
    if not isinstance(data, dict):
        raise ValueError("JSON 不是对象")
    return data


def demo_publish_work() -> dict[str, Any]:
    return build_publish_work(
        platforms=["xiaohongshu", "weibo", "douyin", "bilibili"],
        title="冬日通勤穿搭分享",
        body="三套低成本叠穿，适合 0–10℃。\n\n① 大衣 + 针织 + 直筒裤\n② 羽绒服 + 卫衣\n③ 风衣 + 马甲",
        account="@演示账号",
        media_paths=["C:\\Users\\demo\\Pictures\\look1.jpg", "C:\\Users\\demo\\Pictures\\look2.jpg"],
        tags=["通勤穿搭", "秋冬OOTD"],
    )


def demo_publish_card() -> dict[str, Any]:
    """单卡演示（兼容旧链接）。"""
    work = demo_publish_work()
    return work["cards"][0]