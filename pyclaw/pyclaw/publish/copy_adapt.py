"""按平台人设与观众画像，从基准稿生成各平台文案覆盖。"""

from __future__ import annotations

import re
from typing import Any

from .cards import PLATFORM_IDS, _PLATFORMS
from .persona_store import PublishPersonaStore

_OVERRIDE_FIELDS = frozenset({"title", "body", "tags"})


def normalize_platform_overrides(
    raw: Any,
    *,
    platforms: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    if not raw or not isinstance(raw, dict):
        return {}
    allowed = set(platforms or []) or set(PLATFORM_IDS)
    out: dict[str, dict[str, Any]] = {}
    for key, val in raw.items():
        pid = str(key or "").strip().lower()
        if pid not in PLATFORM_IDS or pid not in allowed:
            continue
        if not isinstance(val, dict):
            continue
        block: dict[str, Any] = {}
        for field in _OVERRIDE_FIELDS:
            if field not in val:
                continue
            if field == "tags":
                block["tags"] = _tag_list(val.get("tags"))
            else:
                block[field] = str(val.get(field) or "").strip()
        if block.get("title") or block.get("body") or block.get("tags"):
            out[pid] = block
    return out


def resolve_platform_copy(
    platform: str,
    *,
    title: str,
    body: str,
    tags: list[str] | None,
    overrides: dict[str, dict[str, Any]] | None,
) -> tuple[str, str, list[str], bool]:
    pid = str(platform or "").strip().lower()
    block = (overrides or {}).get(pid) or {}
    use_override = bool(block.get("title") or block.get("body") or block.get("tags"))
    out_title = str(block.get("title") or title or "").strip()
    out_body = str(block.get("body") or body or "").strip()
    out_tags = _tag_list(block.get("tags")) if block.get("tags") is not None else list(tags or [])
    return out_title, out_body, out_tags, use_override


def cards_have_variants(cards: list[dict[str, Any]]) -> bool:
    if len(cards) < 2:
        return False
    sigs = {(c.get("title"), c.get("body")) for c in cards}
    return len(sigs) > 1


def generate_platform_overrides(
    home,
    *,
    title: str,
    body: str,
    platforms: list[str],
    tags: list[str] | None = None,
    creator_notes: str = "",
) -> dict[str, Any]:
    store = PublishPersonaStore(home)
    personas = store.load()
    creator = personas.get("creator") or {}
    base_tags = list(tags or [])
    platform_blocks = personas.get("platforms") or {}
    overrides: dict[str, dict[str, Any]] = {}
    notes: dict[str, str] = {}
    for pid in platforms:
        if pid not in PLATFORM_IDS:
            continue
        plat = platform_blocks.get(pid) or {}
        adapted = _adapt_one(
            pid,
            title=title,
            body=body,
            tags=base_tags,
            creator=creator,
            platform_persona=plat,
            creator_notes=creator_notes,
        )
        overrides[pid] = {
            "title": adapted["title"],
            "body": adapted["body"],
            "tags": adapted["tags"],
        }
        notes[pid] = adapted["adaptation_note"]
    return {
        "kind": "publish_platform_overrides",
        "base_title": title.strip(),
        "base_body": body.strip(),
        "base_tags": base_tags,
        "platform_overrides": overrides,
        "adaptation_notes": notes,
        "personas_used": {
            "creator": creator,
            "platforms": {p: platform_blocks.get(p) for p in platforms},
        },
    }


def _adapt_one(
    platform: str,
    *,
    title: str,
    body: str,
    tags: list[str],
    creator: dict[str, Any],
    platform_persona: dict[str, Any],
    creator_notes: str,
) -> dict[str, Any]:
    name = _PLATFORMS.get(platform, {}).get("name") or platform
    tone = str(creator.get("tone") or "").strip()
    niche = str(creator.get("niche") or "").strip()
    aud = str(platform_persona.get("audience_persona") or "")
    cre = str(platform_persona.get("creator_persona") or "")
    note_parts = [f"「{name}」面向{aud[:24]}…" if aud else f"「{name}」差异化文案"]
    if cre:
        note_parts.append(f"人设：{cre[:36]}")
    if tone:
        note_parts.append(f"创作者语气：{tone[:24]}")
    adaptation_note = "；".join(note_parts)

    base_body = _strip_extra_blanks(body)
    base_title = title.strip() or base_body.split("\n", 1)[0][:40]

    if platform == "weibo":
        out_title = _clip(base_title, 28)
        lines = [ln for ln in base_body.splitlines() if ln.strip()]
        core = " ".join(lines) if lines else base_body
        if niche and niche not in core:
            core = f"{core}（{niche[:12]}）"
        out_body = _clip(core.replace("  ", " "), 130)
        out_tags = _merge_tags(tags, ["分享", niche[:8] if niche else "日常"])[:4]
    elif platform == "douyin":
        hook = base_title if base_title else (base_body.split("\n", 1)[0] if base_body else "你一定要看这个")
        out_title = _clip(f"{hook}｜3秒看懂", 30)
        paras = [ln.strip() for ln in base_body.splitlines() if ln.strip()]
        if not paras:
            paras = [base_body]
        script = [f"【开头】{hook}！"]
        script.extend(paras[:4])
        script.append("【结尾】觉得有用点个关注，评论区说说你的情况。")
        out_body = "\n".join(script)
        out_tags = _merge_tags(tags, ["干货", "vlog"])[:5]
    elif platform == "bilibili":
        out_title = _clip(f"【{niche or '生活记录'}】{base_title}", 40)
        bullets = [ln.strip() for ln in base_body.splitlines() if ln.strip()]
        if not bullets:
            bullets = [base_body]
        numbered = [f"{i + 1}. {ln}" for i, ln in enumerate(bullets[:6])]
        out_body = (
            f"视频简介\n{base_title}\n\n"
            + "\n".join(numbered)
            + "\n\n欢迎在弹幕/评论区补充你的经验。"
        )
        out_tags = _merge_tags(tags, ["生活", "经验分享"])[:6]
    elif platform == "xiaohongshu":
        out_title = _clip(f"✨{base_title}｜{niche or '真实分享'}", 22)
        bullets = [ln.strip() for ln in base_body.splitlines() if ln.strip()]
        if not bullets:
            bullets = [base_body]
        lines = ["姐妹们下午好～今天这篇是实放心得：", ""]
        for i, ln in enumerate(bullets[:5], 1):
            lines.append(f"✅ {ln}")
        lines.extend(["", "有问题评论区聊，记得收藏备用～"])
        out_body = "\n".join(lines)
        out_tags = _merge_tags(tags, [niche or "好物分享", "攻略"])[:8]
    else:
        out_title, out_body, out_tags = base_title, base_body, tags

    extra = str(creator_notes or "").strip()
    if extra and platform == "weibo":
        out_body = _clip(out_body + " " + extra[:40], 140)

    return {
        "title": out_title,
        "body": out_body,
        "tags": out_tags,
        "adaptation_note": adaptation_note,
    }


def _tag_list(raw: Any) -> list[str]:
    if raw in (None, ""):
        return []
    if isinstance(raw, list):
        return [str(t).strip().lstrip("#") for t in raw if str(t).strip()]
    text = str(raw).strip()
    parts = re.split(r"[\s,，、]+", text)
    return [p.lstrip("#") for p in parts if p]


def _merge_tags(base: list[str], extra: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in list(base) + list(extra):
        t = str(raw or "").strip().lstrip("#")
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _clip(text: str, limit: int) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def _strip_extra_blanks(text: str) -> str:
    lines = [ln.rstrip() for ln in str(text or "").splitlines()]
    return "\n".join(lines).strip()