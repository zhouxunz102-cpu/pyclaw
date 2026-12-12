"""自媒体相关 HTTP API（从 Gateway 拆出，可按功能开关）。"""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from typing import Any, Protocol


class PublishHttpHandler(Protocol):
    def _json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None: ...
    def _read_json(self) -> dict: ...


def try_handle_publish(
    gateway: Any,
    handler: PublishHttpHandler,
    method: str,
    path: str,
    segments: list[str],
    query: dict[str, list[str]],
) -> bool:
    if not path.startswith("/api/publish"):
        return False
    home: Path = gateway.runtime.config.paths.home

    if method == "GET" and path == "/api/publish/launchers":
        _publish_launchers(handler, home, query)
        return True
    if method == "POST" and path == "/api/publish/open":
        _publish_open(handler, home)
        return True
    if method == "GET" and path == "/api/publish/analytics":
        _publish_analytics(handler, home, query)
        return True
    if method == "POST" and path == "/api/publish/metrics":
        _publish_metrics_record(handler, home)
        return True
    if method == "GET" and path == "/api/publish/compare":
        _publish_compare(handler, home, query)
        return True
    if method == "POST" and path == "/api/publish/personas/infer":
        _publish_personas_infer(handler, home)
        return True
    if segments[:3] == ["api", "publish", "creative"]:
        if method == "GET" and len(segments) == 3:
            _publish_creative_list(handler, home, query)
            return True
        if method == "POST" and len(segments) == 3:
            _publish_creative_upsert(handler, home)
            return True
        if method == "POST" and len(segments) == 4 and segments[3] == "compose":
            _publish_creative_compose(handler, home)
            return True
        if method == "POST" and len(segments) == 4 and segments[3] == "prepare":
            _publish_creative_prepare(handler, home)
            return True
        if method == "GET" and len(segments) == 4:
            _publish_creative_get(handler, home, segments[3])
            return True
        if len(segments) == 5 and segments[4] == "archive" and method == "POST":
            _publish_creative_archive(handler, home, segments[3])
            return True
    if segments[:3] == ["api", "publish", "works"]:
        if method == "GET" and len(segments) == 3:
            _publish_works_list(handler, home, query)
            return True
        if method == "GET" and len(segments) == 4:
            _publish_work_get(handler, home, segments[3])
            return True
        if method == "PATCH" and len(segments) == 4:
            _publish_work_patch(handler, home, segments[3])
            return True
        if len(segments) == 5 and segments[4] == "note-snapshots" and method == "POST":
            try:
                result = gateway.runtime.note_tracking.import_snapshots(segments[3], handler._read_json())
            except ValueError as exc:
                handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            else:
                handler._json(result)
            return True
        if len(segments) == 5 and segments[4] == "note-tracking" and method in {"GET", "POST"}:
            tracking = gateway.runtime.note_tracking
            try:
                result = tracking.get(segments[3]) if method == "GET" else tracking.register(
                    segments[3], handler._read_json(),
                )
            except (TypeError, ValueError) as exc:
                handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            else:
                handler._json(result)
            return True
        if method == "POST" and len(segments) == 5 and segments[4] == "prepare":
            _publish_work_prepare(handler, home, segments[3])
            return True
    return False


def _publish_launchers(handler: PublishHttpHandler, home: Path, query: dict[str, list[str]]) -> None:
    from .launchers import resolve_launchers

    refresh = (query.get("refresh") or ["0"])[0] in {"1", "true", "yes"}
    try:
        payload = resolve_launchers(home, refresh=refresh)
    except OSError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        return
    handler._json(payload)


def _publish_works_list(handler: PublishHttpHandler, home: Path, query: dict[str, list[str]]) -> None:
    from .works_store import PublishWorksStore, enrich_works_metrics, seed_demo_work

    if (query.get("demo") or ["0"])[0] in {"1", "true", "yes"}:
        seed_demo_work(home)
    limit_raw = (query.get("limit") or ["20"])[0]
    try:
        limit = int(limit_raw)
    except ValueError:
        handler._json({"error": "limit 应为整数"}, HTTPStatus.BAD_REQUEST)
        return
    status = (query.get("status") or [""])[0].strip().lower() or None
    store = PublishWorksStore(home)
    works = enrich_works_metrics(home, store.list_works(limit=limit, status=status))
    handler._json({"works": works, "count": len(works)})


def _publish_work_get(handler: PublishHttpHandler, home: Path, work_id: str) -> None:
    from .works_store import PublishWorksStore, enrich_works_metrics

    store = PublishWorksStore(home)
    work = store.get(work_id)
    if not work:
        handler._json({"error": "找不到作品"}, HTTPStatus.NOT_FOUND)
        return
    enriched = enrich_works_metrics(home, [work])[0]
    handler._json(enriched)


def _publish_work_prepare(handler: PublishHttpHandler, home: Path, work_id: str) -> None:
    from .work_prepare import prepare_work_publish

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    try:
        payload = prepare_work_publish(
            home,
            work_id,
            title=data.get("title"),
            body=data.get("body"),
            account=data.get("account"),
            platforms=data.get("platforms"),
            tags=data.get("tags"),
            media_paths=data.get("media_paths"),
            platform_overrides=data.get("platform_overrides"),
            adapt_from_personas=bool(data.get("adapt_from_personas")),
            creator_notes=str(data.get("creator_notes") or ""),
        )
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(payload)


def _publish_work_patch(handler: PublishHttpHandler, home: Path, work_id: str) -> None:
    from .works_store import PublishWorksStore

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    store = PublishWorksStore(home)
    try:
        work = store.get(work_id)
        if not work:
            raise ValueError("找不到作品")
        platform = str(data.get("platform") or "").strip().lower()
        platform_status = str(data.get("platform_status") or "").strip().lower()
        status = str(data.get("status") or "").strip().lower()
        if platform and platform_status:
            work = store.set_platform_status(work_id, platform, platform_status)
        if status:
            work = store.set_work_status(work_id, status)
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json({"ok": True, "work": work})


def _publish_creative_list(handler: PublishHttpHandler, home: Path, query: dict[str, list[str]]) -> None:
    from .creative_store import CreativeStore

    kind = (query.get("kind") or [""])[0].strip().lower() or None
    limit_raw = (query.get("limit") or ["50"])[0]
    try:
        limit = int(limit_raw)
    except ValueError:
        handler._json({"error": "limit 应为整数"}, HTTPStatus.BAD_REQUEST)
        return
    store = CreativeStore(home)
    status = (query.get("status") or ["active"])[0].strip().lower()
    items = store.list_items(
        kind=kind, status=status or "active", limit=limit,
        category=(query.get("category") or [""])[0], tags=query.get("tag"),
    )
    handler._json({"items": items, "count": len(items)})


def _publish_creative_get(handler: PublishHttpHandler, home: Path, item_id: str) -> None:
    from .creative_store import CreativeStore

    row = CreativeStore(home).get(item_id)
    if not row:
        handler._json({"error": "找不到条目"}, HTTPStatus.NOT_FOUND)
        return
    handler._json(row)


def _publish_creative_upsert(handler: PublishHttpHandler, home: Path) -> None:
    from .creative_store import CreativeStore

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    store = CreativeStore(home)
    try:
        row = store.upsert(
            item_id=str(data.get("item_id") or ""),
            kind=str(data.get("kind") or ""),
            title=str(data.get("title") or ""),
            body=str(data.get("body") or ""),
            files=list(data.get("files") or []),
            tags=list(data.get("tags") or []),
            category=data.get("category"),
            links=data.get("links"),
            inline_images=data.get("inline_images"),
        )
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(row)


def _publish_creative_compose(handler: PublishHttpHandler, home: Path) -> None:
    from .creative_store import resolve_creative_context

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    ids = data.get("item_ids") or []
    if not isinstance(ids, list):
        handler._json({"error": "item_ids 应为数组"}, HTTPStatus.BAD_REQUEST)
        return
    payload = resolve_creative_context(home, [str(x) for x in ids])
    if not payload.get("items"):
        handler._json({"error": "没有有效条目"}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(payload)


def _publish_creative_prepare(handler: PublishHttpHandler, home: Path) -> None:
    from .creative_store import prepare_from_creative

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    ids = data.get("item_ids") or []
    if not isinstance(ids, list) or not ids:
        handler._json({"error": "请提供 item_ids"}, HTTPStatus.BAD_REQUEST)
        return
    try:
        payload = prepare_from_creative(
            home,
            [str(x) for x in ids],
            platforms=list(data.get("platforms") or []),
            adapt_from_personas=bool(data.get("adapt_from_personas")),
            creator_notes=str(data.get("creator_notes") or ""),
        )
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(payload)


def _publish_creative_archive(handler: PublishHttpHandler, home: Path, item_id: str) -> None:
    from .creative_store import CreativeStore

    store = CreativeStore(home)
    try:
        row = store.archive(item_id)
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(row)


def _publish_personas_infer(handler: PublishHttpHandler, home: Path) -> None:
    from .audience_inference import infer_audience_from_history
    from .heat_analysis import seed_demo_metrics

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    if bool(data.get("include_demo")):
        seed_demo_metrics(home)
    payload = infer_audience_from_history(
        home,
        days=int(data.get("days") or 90),
        hit_percentile=float(data.get("hit_percentile") or 70),
        platform=str(data.get("platform") or "").strip().lower() or None,
        apply=bool(data.get("apply")),
    )
    handler._json(payload)


def _publish_compare(handler: PublishHttpHandler, home: Path, query: dict[str, list[str]]) -> None:
    from .heat_analysis import compare_work_platforms, seed_demo_metrics

    work_id = (query.get("work_id") or [""])[0].strip()
    if not work_id:
        handler._json({"error": "请提供 work_id"}, HTTPStatus.BAD_REQUEST)
        return
    days_raw = (query.get("days") or ["30"])[0]
    try:
        days = int(days_raw)
    except ValueError:
        handler._json({"error": "days 应为整数"}, HTTPStatus.BAD_REQUEST)
        return
    if (query.get("demo") or ["0"])[0] in {"1", "true", "yes"}:
        seed_demo_metrics(home)
    try:
        payload = compare_work_platforms(home, work_id=work_id, days=days)
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(payload)


def _publish_analytics(handler: PublishHttpHandler, home: Path, query: dict[str, list[str]]) -> None:
    from .heat_analysis import analyze_publish_heat, seed_demo_metrics

    days_raw = (query.get("days") or ["30"])[0]
    try:
        days = int(days_raw)
    except ValueError:
        handler._json({"error": "days 应为整数"}, HTTPStatus.BAD_REQUEST)
        return
    platform = (query.get("platform") or [""])[0].strip().lower() or None
    work_id = (query.get("work_id") or [""])[0].strip() or None
    if (query.get("demo") or ["0"])[0] in {"1", "true", "yes"}:
        seed_demo_metrics(home)
    try:
        payload = analyze_publish_heat(home, days=days, platform=platform, work_id=work_id)
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    handler._json(payload)


def _publish_metrics_record(handler: PublishHttpHandler, home: Path) -> None:
    from .analytics_store import PublishAnalyticsStore
    from .cards import _normalize_platforms

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    platform = str(data.get("platform") or "").strip().lower()
    try:
        _normalize_platforms(platform, [])
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    store = PublishAnalyticsStore(home)
    row = store.record(
        platform=platform,
        views=int(data.get("views") or 0),
        likes=int(data.get("likes") or 0),
        comments=int(data.get("comments") or 0),
        shares=int(data.get("shares") or 0),
        collects=int(data.get("collects") or 0),
        work_id=str(data.get("work_id") or ""),
        title=str(data.get("title") or ""),
        post_url=str(data.get("post_url") or ""),
        note=str(data.get("note") or ""),
        source="api",
    )
    handler._json({"ok": True, "snapshot": row})


def _publish_open(handler: PublishHttpHandler, home: Path) -> None:
    from .launchers import open_publish

    try:
        data = handler._read_json()
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    platform = data.get("platform")
    if not isinstance(platform, str) or not platform.strip():
        handler._json({"error": "请指定 platform"}, HTTPStatus.BAD_REQUEST)
        return
    wid = str(data.get("work_id") or "").strip()
    try:
        result = open_publish(home, platform.strip(), force_browser=bool(data.get("force_browser")))
        if wid:
            from .works_store import PublishWorksStore

            try:
                PublishWorksStore(home).set_platform_status(wid, platform.strip(), "jumped")
            except ValueError:
                pass
    except ValueError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return
    except OSError as exc:
        handler._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        return
    handler._json(result)