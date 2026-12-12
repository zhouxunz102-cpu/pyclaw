"""从作品库记录重新生成发布确认卡。"""

from __future__ import annotations

from typing import Any

from .cards import build_publish_card, build_publish_work
from .works_store import PublishWorksStore


def prepare_work_publish(
    home,
    work_id: str,
    *,
    title: str | None = None,
    body: str | None = None,
    account: str | None = None,
    platforms: list[str] | None = None,
    tags: list[str] | None = None,
    media_paths: list[str] | None = None,
    platform_overrides: dict[str, Any] | None = None,
    adapt_from_personas: bool = False,
    creator_notes: str = "",
) -> dict[str, Any]:
    store = PublishWorksStore(home)
    work = store.get(work_id)
    if not work:
        raise ValueError(f"找不到作品 work_id={work_id}")
    title_clean = str(title if title is not None else work.get("title") or "").strip()
    body_clean = str(body if body is not None else work.get("body") or "").strip()
    if not title_clean and not body_clean:
        raise ValueError("标题与正文不能同时为空")
    platform_list = list(platforms if platforms is not None else work.get("platforms") or [])
    if not platform_list:
        raise ValueError("作品未配置发布平台")
    tag_list = list(tags if tags is not None else work.get("tags") or [])
    media_list = list(media_paths if media_paths is not None else work.get("media_paths") or [])
    account_text = str(account if account is not None else work.get("account") or "")
    if adapt_from_personas:
        overrides = {}
    elif platform_overrides is not None:
        overrides = dict(platform_overrides)
    else:
        stored = work.get("platform_overrides") or {}
        overrides = {k: v for k, v in stored.items() if k in platform_list}
    adaptation_notes: dict[str, str] = {}
    if adapt_from_personas:
        from .copy_adapt import generate_platform_overrides

        bundle = generate_platform_overrides(
            home,
            title=title_clean,
            body=body_clean,
            platforms=platform_list,
            tags=tag_list,
            creator_notes=creator_notes,
        )
        overrides = bundle.get("platform_overrides") or {}
        adaptation_notes = bundle.get("adaptation_notes") or {}
    store.upsert_from_prepare(
        work_id=work_id,
        title=title_clean,
        body=body_clean,
        platforms=platform_list,
        account=account_text,
        tags=tag_list,
        media_paths=media_list,
        platform_overrides=overrides,
    )
    if len(platform_list) == 1:
        from .copy_adapt import resolve_platform_copy

        key = platform_list[0]
        p_title, p_body, p_tags, is_variant = resolve_platform_copy(
            key,
            title=title_clean,
            body=body_clean,
            tags=tag_list,
            overrides=overrides,
        )
        card = build_publish_card(
            platform=key,
            title=p_title,
            body=p_body,
            account=account_text,
            media_paths=media_list,
            tags=p_tags,
            work_id=work_id,
            adaptation_note=adaptation_notes.get(key, ""),
            copy_variant=is_variant,
        )
        if is_variant or overrides:
            card["base_title"] = title_clean
            card["base_body"] = body_clean
        cards = [card]
        kind = "publish_confirm"
        payload: dict[str, Any] = card
    else:
        payload = build_publish_work(
            platforms=platform_list,
            title=title_clean,
            body=body_clean,
            account=account_text,
            media_paths=media_list,
            tags=tag_list,
            work_id=work_id,
            platform_overrides=overrides,
            adaptation_notes=adaptation_notes,
        )
        cards = payload["cards"]
        kind = "publish_work"
    return {
        "ok": True,
        "work_id": work_id,
        "kind": kind,
        "cards": cards,
        "work": store.get(work_id),
        "payload": payload,
    }