"""发布热度时间序列与环比分析。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from .analytics_store import PublishAnalyticsStore
from .cards import PLATFORM_IDS, _PLATFORMS

PLATFORM_COLORS: dict[str, str] = {
    "weibo": "#e6162d",
    "douyin": "#1c1c1c",
    "bilibili": "#00a1d6",
    "xiaohongshu": "#ff2442",
}

_METRIC_SPECS = (
    ("heat", "热度"),
    ("views", "阅读/播放"),
    ("likes", "点赞"),
)


def _pct_change(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None if current <= 0 else 100.0
    return round((current - previous) / previous * 100.0, 1)


def _trend_label(series: list[dict[str, Any]]) -> str:
    if len(series) < 2:
        return "flat"
    heats = [float(p.get("heat") or 0) for p in series[-5:]]
    delta = heats[-1] - heats[0]
    if delta > max(heats[0], 1) * 0.08:
        return "up"
    if delta < -max(heats[0], 1) * 0.08:
        return "down"
    return "flat"


def _day_key(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _aggregate_by_day(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = _day_key(int(row["ts"]))
        heat = float(row.get("heat") or 0)
        slot = buckets.get(key)
        if slot is None or heat >= float(slot.get("heat") or 0):
            buckets[key] = {
                "date": key,
                "heat": heat,
                "views": int(row.get("views") or 0),
                "likes": int(row.get("likes") or 0),
                "comments": int(row.get("comments") or 0),
            }
    return [buckets[key] for key in sorted(buckets)]


def analyze_publish_heat(
    home,
    *,
    days: int = 30,
    platform: str | None = None,
    work_id: str | None = None,
) -> dict[str, Any]:
    days = max(1, min(int(days), 365))
    store = PublishAnalyticsStore(home)
    since = int(time.time()) - days * 86400
    keys = [platform] if platform else sorted(PLATFORM_IDS)
    platform_rows: list[dict[str, Any]] = []

    for key in keys:
        key = str(key or "").strip().lower()
        if key not in PLATFORM_IDS:
            continue
        rows = store.list_snapshots(platform=key, work_id=work_id or None, since_ts=since)
        meta = _PLATFORMS[key]
        if not rows:
            platform_rows.append(
                {
                    "platform": key,
                    "platform_name": meta["name"],
                    "has_data": False,
                    "trend": "flat",
                    "series": [],
                    "latest": None,
                    "previous": None,
                    "change_pct": {},
                }
            )
            continue
        latest = rows[-1]
        previous = rows[-2] if len(rows) >= 2 else None
        series = _aggregate_by_day(rows)
        change = {
            "heat": _pct_change(float(latest["heat"]), float(previous["heat"])) if previous else None,
            "views": _pct_change(float(latest["views"]), float(previous["views"])) if previous else None,
            "likes": _pct_change(float(latest["likes"]), float(previous["likes"])) if previous else None,
        }
        platform_rows.append(
            {
                "platform": key,
                "platform_name": meta["name"],
                "has_data": True,
                "trend": _trend_label(series),
                "series": series,
                "latest": latest,
                "previous": previous,
                "change_pct": change,
                "snapshot_count": len(rows),
            }
        )

    ranked = sorted(
        [p for p in platform_rows if p.get("has_data")],
        key=lambda item: float((item.get("latest") or {}).get("heat") or 0),
        reverse=True,
    )
    summary_parts: list[str] = []
    if not ranked:
        summary_parts.append(f"近 {days} 天还没有记录的平台指标。可用 record_publish_metrics 录入后台数据。")
    else:
        top = ranked[0]
        summary_parts.append(
            f"近 {days} 天共 {sum(p.get('snapshot_count', 0) for p in ranked)} 条快照。"
        )
        summary_parts.append(
            f"当前热度最高：{top['platform_name']}（热度 {top['latest']['heat']}）。"
        )
        movers = [p for p in ranked if p.get("change_pct", {}).get("heat") is not None]
        if movers:
            best = max(movers, key=lambda p: p["change_pct"]["heat"] or -999)
            if best["change_pct"]["heat"] is not None:
                summary_parts.append(
                    f"较上次快照升幅最大：{best['platform_name']}（{best['change_pct']['heat']:+.1f}%）。"
                )

    return {
        "kind": "publish_heat",
        "range_days": days,
        "work_id": work_id or "",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "platforms": platform_rows,
        "ranking": [
            {
                "platform": p["platform"],
                "platform_name": p["platform_name"],
                "heat": float(p["latest"]["heat"]),
                "trend": p["trend"],
            }
            for p in ranked
        ],
        "summary": " ".join(summary_parts),
    }


def _latest_per_platform(
    store: PublishAnalyticsStore, work_id: str, since_ts: int
) -> tuple[str, list[dict[str, Any]]]:
    title = ""
    items: list[dict[str, Any]] = []
    for key in sorted(PLATFORM_IDS):
        rows = store.list_snapshots(platform=key, work_id=work_id, since_ts=since_ts)
        meta = _PLATFORMS[key]
        if not rows:
            items.append(
                {
                    "platform": key,
                    "platform_name": meta["name"],
                    "color": PLATFORM_COLORS[key],
                    "has_data": False,
                    "latest": None,
                }
            )
            continue
        latest = rows[-1]
        if not title and latest.get("title"):
            title = str(latest["title"])
        items.append(
            {
                "platform": key,
                "platform_name": meta["name"],
                "color": PLATFORM_COLORS[key],
                "has_data": True,
                "latest": latest,
                "series": _aggregate_by_day(rows),
            }
        )
    return title, items


def _build_metric_bars(platform_items: list[dict[str, Any]], metric_key: str) -> dict[str, Any]:
    label = next((name for key, name in _METRIC_SPECS if key == metric_key), metric_key)
    values: list[dict[str, Any]] = []
    max_val = 0.0
    for item in platform_items:
        if not item.get("has_data") or not item.get("latest"):
            values.append(
                {
                    "platform": item["platform"],
                    "platform_name": item["platform_name"],
                    "color": item["color"],
                    "value": 0,
                    "has_data": False,
                    "width_pct": 0.0,
                }
            )
            continue
        val = float(item["latest"].get(metric_key) or 0)
        max_val = max(max_val, val)
        values.append(
            {
                "platform": item["platform"],
                "platform_name": item["platform_name"],
                "color": item["color"],
                "value": val,
                "has_data": True,
                "width_pct": 0.0,
            }
        )
    for bar in values:
        if bar["has_data"] and max_val > 0:
            bar["width_pct"] = round(float(bar["value"]) / max_val * 100.0, 1)
    return {"key": metric_key, "label": label, "max": max_val, "bars": values}


def _build_heat_timeline(platform_items: list[dict[str, Any]]) -> dict[str, Any]:
    dates: set[str] = set()
    per_platform: dict[str, dict[str, float]] = {}
    for item in platform_items:
        if not item.get("has_data"):
            continue
        by_day = {p["date"]: float(p["heat"]) for p in (item.get("series") or [])}
        per_platform[item["platform"]] = by_day
        dates.update(by_day.keys())
    ordered = sorted(dates)
    lines: list[dict[str, Any]] = []
    points: list[float] = []
    for item in platform_items:
        key = item["platform"]
        series = [per_platform.get(key, {}).get(day, 0.0) for day in ordered]
        if any(series):
            points.extend(series)
        lines.append(
            {
                "platform": key,
                "platform_name": item["platform_name"],
                "color": item["color"],
                "has_data": item.get("has_data") and bool(series),
                "values": series,
            }
        )
    max_y = max(points) if points else 1.0
    width, height = 420, 140
    chart_lines: list[dict[str, Any]] = []
    for line in lines:
        if not line["has_data"]:
            chart_lines.append({**line, "polyline": ""})
            continue
        coords: list[str] = []
        n = len(ordered)
        for idx, val in enumerate(line["values"]):
            x = round((idx / max(n - 1, 1)) * width, 1)
            y = round(height - (float(val) / max_y) * (height - 16), 1)
            coords.append(f"{x},{y}")
        chart_lines.append({**line, "polyline": " ".join(coords)})
    return {
        "dates": ordered,
        "max_heat": max_y,
        "width": width,
        "height": height,
        "lines": chart_lines,
    }


def compare_work_platforms(
    home,
    *,
    work_id: str,
    days: int = 30,
) -> dict[str, Any]:
    work_id = str(work_id or "").strip()
    if not work_id:
        raise ValueError("请提供 work_id，与 prepare_publish / record_publish_metrics 使用同一 ID")
    days = max(1, min(int(days), 365))
    store = PublishAnalyticsStore(home)
    since = int(time.time()) - days * 86400
    title, platform_items = _latest_per_platform(store, work_id, since)
    has_any = any(item.get("has_data") for item in platform_items)
    metrics = [_build_metric_bars(platform_items, key) for key, _ in _METRIC_SPECS]
    timeline = _build_heat_timeline(platform_items)
    ranked = sorted(
        [p for p in platform_items if p.get("has_data") and p.get("latest")],
        key=lambda item: float(item["latest"]["heat"]),
        reverse=True,
    )
    if not has_any:
        summary = f"作品 {work_id} 在近 {days} 天没有四平台快照，请先 record_publish_metrics 录入。"
    else:
        lead = ranked[0]
        summary = (
            f"作品「{title or work_id}」四平台对比：当前热度最高 {lead['platform_name']}（{lead['latest']['heat']}）。"
        )
        if len(ranked) >= 2:
            second = ranked[1]
            gap = float(lead["latest"]["heat"]) - float(second["latest"]["heat"])
            summary += f" 领先 {second['platform_name']} {gap:.0f} 热度点。"
    return {
        "kind": "publish_compare",
        "work_id": work_id,
        "title": title,
        "range_days": days,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "platforms": platform_items,
        "metrics": metrics,
        "timeline": timeline,
        "summary": summary,
    }


def render_compare_model_text(payload: dict[str, Any]) -> str:
    lines = [str(payload.get("summary") or "")]
    heat_bars = next((m for m in payload.get("metrics") or [] if m.get("key") == "heat"), None)
    if heat_bars:
        for bar in heat_bars.get("bars") or []:
            if not bar.get("has_data"):
                lines.append(f"- {bar.get('platform_name')}：暂无")
            else:
                lines.append(f"- {bar.get('platform_name')}：热度 {bar.get('value')}")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)


def render_heat_model_text(payload: dict[str, Any]) -> str:
    lines = [str(payload.get("summary") or "")]
    for item in payload.get("platforms") or []:
        if not item.get("has_data"):
            lines.append(f"- {item.get('platform_name')}：暂无记录")
            continue
        latest = item["latest"]
        ch = item.get("change_pct") or {}
        heat_ch = ch.get("heat")
        extra = f" 较上次 {heat_ch:+.1f}%" if heat_ch is not None else ""
        lines.append(
            f"- {item['platform_name']}：热度 {latest['heat']}，阅读 {latest['views']}，"
            f"赞 {latest['likes']}，评 {latest['comments']}{extra}，趋势 {item['trend']}"
        )
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)


def seed_demo_metrics(home) -> None:
    """离线演示：写入四个平台的示例时间序列（仅当库为空时）。"""
    from .works_store import seed_demo_work

    seed_demo_work(home)
    store = PublishAnalyticsStore(home)
    if store.list_snapshots(since_ts=0, limit=1):
        return
    now = int(time.time())
    demos = [
        ("xiaohongshu", [1200, 2800, 4100], [88, 142, 210], [12, 28, 45]),
        ("weibo", [800, 950, 1100], [45, 52, 61], [8, 9, 11]),
        ("douyin", [5000, 12000, 28000], [320, 890, 2100], [40, 120, 280]),
        ("bilibili", [300, 520, 680], [22, 38, 51], [5, 9, 14]),
    ]
    for idx, (platform, views, likes, comments) in enumerate(demos):
        for offset, day in enumerate((7, 3, 0)):
            store.record(
                platform=platform,
                work_id="demo-work-001",
                title="冬日通勤穿搭分享",
                views=views[offset],
                likes=likes[offset],
                comments=comments[offset],
                shares=likes[offset] // 10,
                collects=likes[offset] // 3,
                source="demo",
                ts=now - day * 86400 - idx * 120,
            )