"""从本地热度快照与作品库推断各平台观众画像。"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

from .analytics_store import PublishAnalyticsStore
from .cards import PLATFORM_IDS, _PLATFORMS
from .persona_store import PublishPersonaStore
from .works_store import PublishWorksStore

_THEME_HINTS = (
    "穿搭",
    "ootd",
    "通勤",
    "测评",
    "评测",
    "开箱",
    "教程",
    "攻略",
    "vlog",
    "日常",
    "种草",
    "好物",
    "健身",
    "美食",
    "旅行",
    "数码",
    "护肤",
    "彩妆",
    "职场",
    "干货",
    "情感",
    "育儿",
    "家居",
    "游戏",
)


def _latest_per_work(
    store: PublishAnalyticsStore,
    *,
    since_ts: int,
    platform: str | None = None,
) -> list[dict[str, Any]]:
    rows = store.list_snapshots(platform=platform, since_ts=since_ts, limit=5000)
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        plat = str(row.get("platform") or "").lower()
        wid = str(row.get("work_id") or "").strip() or f"snap-{row.get('id')}"
        key = (plat, wid)
        prev = best.get(key)
        if prev is None or float(row.get("heat") or 0) >= float(prev.get("heat") or 0):
            best[key] = dict(row)
    return list(best.values())


def _heat_threshold(heats: list[float], percentile: float) -> float:
    if not heats:
        return 0.0
    ordered = sorted(heats)
    if len(ordered) == 1:
        return ordered[0]
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * percentile / 100.0)))
    return ordered[idx]


def _rates(row: dict[str, Any]) -> dict[str, float]:
    views = max(int(row.get("views") or 0), 1)
    likes = int(row.get("likes") or 0)
    comments = int(row.get("comments") or 0)
    shares = int(row.get("shares") or 0)
    collects = int(row.get("collects") or 0)
    return {
        "like_rate": likes / views,
        "comment_rate": comments / views,
        "share_rate": shares / views,
        "collect_rate": collects / views,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "collects": collects,
        "views": views,
    }


def _themes_from_text(text: str) -> list[str]:
    found: list[str] = []
    low = str(text or "").lower()
    for hint in _THEME_HINTS:
        if hint.lower() in low or hint in str(text or ""):
            found.append(hint)
    return found


def _collect_themes(hits: list[dict[str, Any]], works: PublishWorksStore) -> list[str]:
    bag: list[str] = []
    for row in hits:
        title = str(row.get("title") or "")
        bag.extend(_themes_from_text(title))
        wid = str(row.get("work_id") or "")
        work = works.get(wid) if wid else None
        if work:
            bag.extend(_themes_from_text(work.get("title") or ""))
            bag.extend(_themes_from_text(work.get("body") or ""))
            for tag in work.get("tags") or []:
                bag.extend(_themes_from_text(str(tag)))
    counts = Counter(bag)
    return [name for name, _ in counts.most_common(5)]


def _interaction_traits(rates: list[dict[str, float]], platform: str) -> list[str]:
    if not rates:
        return ["互动数据不足，先多录入几篇热度快照"]
    avg = {
        key: sum(r[key] for r in rates) / len(rates)
        for key in ("like_rate", "comment_rate", "share_rate", "collect_rate")
    }
    traits: list[str] = []
    if avg["comment_rate"] >= 0.012:
        traits.append("愿留言讨论、评论区活跃")
    elif avg["comment_rate"] >= 0.004:
        traits.append("偶有评论，偏围观型")
    else:
        traits.append("少说多看、偏静默浏览")

    if avg["share_rate"] >= 0.008 or (
        avg["share_rate"] >= avg["like_rate"] * 0.12 and avg["share_rate"] > 0.002
    ):
        traits.append("转发/分享意愿强、易爆表扩散")
    if avg["collect_rate"] >= 0.01:
        traits.append("爱收藏备用、偏实用攻略型消费")
    if avg["like_rate"] >= 0.05:
        traits.append("点赞率高、情绪共鸣或爽点明确")
    elif avg["like_rate"] < 0.02 and sum(r["views"] for r in rates) / len(rates) > 1000:
        traits.append("播放/阅读量大但点赞偏低，偏泛流量曝光")

    plat = str(platform or "").lower()
    if plat == "douyin" and not traits:
        traits.append("竖屏快刷、重视前 3 秒钩子")
    if plat == "xiaohongshu" and avg["collect_rate"] >= avg["share_rate"]:
        traits.append("种草链路明显，适合步骤清单体")
    if plat == "bilibili" and avg["comment_rate"] >= 0.006:
        traits.append("愿意长评与弹幕互动")
    if plat == "weibo" and avg["share_rate"] >= 0.004:
        traits.append("话题传播与共鸣转发达标")

    return traits[:4]


def _compose_audience_persona(
    platform: str,
    *,
    themes: list[str],
    traits: list[str],
    top_hit: dict[str, Any] | None,
    hit_count: int,
    days: int,
) -> str:
    name = _PLATFORMS.get(platform, {}).get("name") or platform
    theme_part = "、".join(themes) if themes else "你近期高表现内容的共性题材"
    trait_part = "；".join(traits)
    ref = ""
    if top_hit:
        ref = (
            f"参考爆款《{str(top_hit.get('title') or '')[:24]}》"
            f"（热度 {top_hit.get('heat')}，近 {days} 天）"
        )
    return (
        f"【数据推断·{name}】近 {days} 天内 {hit_count} 条高表现作品显示，"
        f"观众对「{theme_part}」类内容更买账；互动特征：{trait_part}。"
        f"{ref}（来自本地录入快照，非平台官方画像。）"
    )


def _style_hint_from_hits(hits: list[dict[str, Any]], works: PublishWorksStore) -> str:
    if not hits:
        return ""
    titles = [str(h.get("title") or "") for h in hits if h.get("title")]
    avg_len = sum(len(t) for t in titles) / max(len(titles), 1)
    hints: list[str] = []
    if avg_len <= 16:
        hints.append("爆款标题偏短、信息密度高")
    elif avg_len >= 28:
        hints.append("爆款标题偏长、卖点前置")
    bodies_short = 0
    for row in hits:
        wid = str(row.get("work_id") or "")
        work = works.get(wid) if wid else None
        if work and len(str(work.get("body") or "")) < 200:
            bodies_short += 1
    if bodies_short >= max(1, len(hits) // 2):
        hints.append("正文以短分点为主")
    return "；".join(hints)


def infer_audience_from_history(
    home,
    *,
    days: int = 90,
    hit_percentile: float = 70.0,
    platform: str | None = None,
    apply: bool = False,
    merge_style_notes: bool = True,
) -> dict[str, Any]:
    days = max(7, min(int(days), 365))
    hit_percentile = max(50.0, min(float(hit_percentile), 95.0))
    since_ts = int(time.time()) - days * 86400
    analytics = PublishAnalyticsStore(home)
    works = PublishWorksStore(home)
    posts = _latest_per_work(analytics, since_ts=since_ts, platform=platform)
    keys = [platform] if platform else sorted(PLATFORM_IDS)
    platform_results: list[dict[str, Any]] = []

    by_plat: dict[str, list[dict[str, Any]]] = {k: [] for k in keys if k in PLATFORM_IDS}
    for row in posts:
        plat = str(row.get("platform") or "").lower()
        if plat in by_plat:
            by_plat[plat].append(row)

    for plat in keys:
        plat = str(plat or "").lower()
        if plat not in PLATFORM_IDS:
            continue
        items = by_plat.get(plat) or []
        heats = [float(p.get("heat") or 0) for p in items]
        threshold = _heat_threshold(heats, hit_percentile)
        hits = [p for p in items if float(p.get("heat") or 0) >= threshold and float(p.get("heat") or 0) > 0]
        if not hits and items:
            hits = [max(items, key=lambda p: float(p.get("heat") or 0))]
        hits.sort(key=lambda p: float(p.get("heat") or 0), reverse=True)
        top = hits[0] if hits else None
        themes = _collect_themes(hits, works)
        rates = [_rates(h) for h in hits]
        traits = _interaction_traits(rates, plat)
        audience = _compose_audience_persona(
            plat,
            themes=themes,
            traits=traits,
            top_hit=top,
            hit_count=len(hits),
            days=days,
        )
        style_hint = _style_hint_from_hits(hits, works)
        evidence = {
            "inferred_at": int(time.time()),
            "window_days": days,
            "hit_percentile": hit_percentile,
            "hit_count": len(hits),
            "heat_threshold": round(threshold, 2),
            "themes": themes,
            "traits": traits,
            "top_hits": [
                {
                    "work_id": h.get("work_id"),
                    "title": h.get("title"),
                    "heat": h.get("heat"),
                    "views": h.get("views"),
                    "likes": h.get("likes"),
                    "comments": h.get("comments"),
                }
                for h in hits[:5]
            ],
        }
        platform_results.append(
            {
                "platform": plat,
                "platform_name": _PLATFORMS[plat]["name"],
                "has_data": bool(items),
                "audience_persona": audience,
                "style_notes_addition": style_hint,
                "evidence": evidence,
            }
        )

    payload: dict[str, Any] = {
        "kind": "audience_inference",
        "days": days,
        "hit_percentile": hit_percentile,
        "platforms": platform_results,
        "applied": False,
    }
    if not any(p["has_data"] for p in platform_results):
        payload["summary"] = (
            f"近 {days} 天没有热度快照。请先用 record_publish_metrics 录入各平台数据，"
            "或 include_demo 写入演示曲线后再推断。"
        )
        return payload

    payload["summary"] = (
        f"已根据近 {days} 天本地爆款（约前 {100 - int(hit_percentile)}% 高热度作品）"
        "推断各平台观众画像；数据来自你录入的快照与作品库标题/标签。"
    )

    if apply:
        store = PublishPersonaStore(home)
        current = store.load()
        updates: dict[str, Any] = {"platforms": {}}
        for block in platform_results:
            if not block.get("has_data"):
                continue
            pid = block["platform"]
            prev = (current.get("platforms") or {}).get(pid) or {}
            style = str(prev.get("style_notes") or "")
            if merge_style_notes and block.get("style_notes_addition"):
                addition = str(block["style_notes_addition"])
                if addition and addition not in style:
                    style = (style + "；" + addition).strip("；") if style else addition
            updates["platforms"][pid] = {
                "audience_persona": block["audience_persona"],
                "audience_evidence": block["evidence"],
                "style_notes": style or prev.get("style_notes", ""),
            }
        saved = store.save(updates)
        payload["applied"] = True
        payload["personas"] = saved

    return payload


def render_inference_model_text(payload: dict[str, Any]) -> str:
    lines = [str(payload.get("summary") or "观众画像推断结果：")]
    for block in payload.get("platforms") or []:
        if not block.get("has_data"):
            lines.append(f"- {block.get('platform_name')}：暂无数据")
            continue
        lines.append(f"- {block.get('platform_name')}：")
        lines.append(f"  {block.get('audience_persona')}")
        if block.get("style_notes_addition"):
            lines.append(f"  文风提示：{block['style_notes_addition']}")
    if payload.get("applied"):
        lines.append("- 已写回 publish_personas.json 的 audience_persona。")
    lines.append("")
    lines.append("```json")
    lines.append(__import__("json").dumps(payload, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)