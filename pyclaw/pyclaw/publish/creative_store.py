"""素材与灵感库：本地管理图片/视频路径与创作想法，供后续备稿。"""

from __future__ import annotations

import json
import secrets
import sqlite3
from urllib.parse import urlsplit
import time
from contextlib import closing
from pathlib import Path
from typing import Any

_DB_NAME = "publish_creative.db"
KINDS = frozenset({"material", "idea"})
STATUSES = frozenset({"active", "archived"})

_KIND_LABEL = {"material": "素材", "idea": "想法"}
_STATUS_LABEL = {"active": "使用中", "archived": "已归档"}


def db_path(home: Path) -> Path:
    path = Path(home).expanduser().resolve() / _DB_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def new_item_id() -> str:
    return "cr-" + secrets.token_hex(5)


class CreativeStore:
    def __init__(self, home: Path):
        self.path = db_path(home)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS creative_item (
                    item_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL DEFAULT '',
                    files_json TEXT NOT NULL DEFAULT '[]',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_ts INTEGER NOT NULL,
                    updated_ts INTEGER NOT NULL
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(creative_item)")}
            for column, default in (("category", ""), ("links_json", "[]"), ("inline_images_json", "[]")):
                if column not in columns:
                    db.execute(f"ALTER TABLE creative_item ADD COLUMN {column} TEXT NOT NULL DEFAULT '{default}'")
            db.execute(
                "CREATE INDEX IF NOT EXISTS creative_kind_updated "
                "ON creative_item(kind, updated_ts DESC)"
            )

    def upsert(
        self,
        *,
        item_id: str = "",
        kind: str,
        title: str = "",
        body: str = "",
        files: list[str] | None = None,
        tags: list[str] | None = None,
        category: str | None = None,
        links: list[str] | None = None,
        inline_images: list[dict] | None = None,
        status: str = "active",
    ) -> dict[str, Any]:
        key = str(kind or "").strip().lower()
        if key not in KINDS:
            raise ValueError("kind 应为 material 或 idea")
        st = str(status or "active").strip().lower()
        if st not in STATUSES:
            raise ValueError("status 无效")
        iid = str(item_id or "").strip() or new_item_id()
        now = int(time.time())
        existing = self.get(iid)
        clean_files = _clean_files(files)
        body = str(body or "")
        if inline_images is None and existing and existing["files"] == clean_files and existing["body"] == body:
            inline_images = existing["inline_images"]
        inline_images = _clean_inline_images(inline_images, body, clean_files)
        files_json = json.dumps(clean_files, ensure_ascii=False)
        inline_images_json = json.dumps(inline_images, ensure_ascii=False)
        tags_json = json.dumps(_clean_tags(tags), ensure_ascii=False)
        category = str(category if category is not None else (existing or {}).get("category", "")).strip()[:60]
        links = _clean_links(links if links is not None else (existing or {}).get("links", []))
        links_json = json.dumps(links, ensure_ascii=False)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                """
                INSERT INTO creative_item (
                    item_id, kind, title, body, files_json, tags_json, category, links_json, inline_images_json,
                    status, created_ts, updated_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    kind=excluded.kind,
                    title=excluded.title,
                    body=excluded.body,
                    files_json=excluded.files_json,
                    tags_json=excluded.tags_json,
                    category=excluded.category,
                    links_json=excluded.links_json,
                    inline_images_json=excluded.inline_images_json,
                    status=excluded.status,
                    updated_ts=excluded.updated_ts
                """,
                (
                    iid,
                    key,
                    str(title or "").strip(),
                    body if inline_images else body.strip(),
                    files_json,
                    tags_json,
                    category,
                    links_json,
                    inline_images_json,
                    st,
                    existing["created_ts"] if existing else now,
                    now,
                ),
            )
        row = self.get(iid)
        if row is None:
            raise RuntimeError("保存失败")
        return row

    def get(self, item_id: str) -> dict[str, Any] | None:
        iid = str(item_id or "").strip()
        if not iid:
            return None
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM creative_item WHERE item_id = ?",
                (iid,),
            ).fetchone()
        if not row:
            return None
        return _row_to_item(dict(row))

    def list_items(
        self,
        *,
        kind: str | None = None,
        status: str = "active",
        limit: int = 100,
        category: str = "",
        tags: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        clauses = ["status = ?"]
        params: list[Any] = [str(status or "active").strip().lower()]
        if kind:
            k = str(kind).strip().lower()
            if k in KINDS:
                clauses.append("kind = ?")
                params.append(k)
        if category.strip():
            clauses.append("fold(category) = ?")
            params.append(category.strip().casefold())
        for tag in _clean_tags(tags):
            clauses.append("""EXISTS (
                SELECT 1 FROM json_each(CASE WHEN json_valid(tags_json) THEN tags_json ELSE '[]' END)
                WHERE fold(value) = ?
            )""")
            params.append(tag.casefold())
        sql = (
            "SELECT * FROM creative_item WHERE "
            + " AND ".join(clauses)
            + " ORDER BY updated_ts DESC LIMIT ?"
        )
        params.append(limit)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.create_function("fold", 1, lambda value: str(value or "").casefold())
            rows = db.execute(sql, params).fetchall()
        return [_row_to_item(dict(r)) for r in rows]

    def archive(self, item_id: str) -> dict[str, Any]:
        iid = str(item_id or "").strip()
        if not self.get(iid):
            raise ValueError(f"找不到条目 item_id={iid}")
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute(
                "UPDATE creative_item SET status = 'archived', updated_ts = ? WHERE item_id = ?",
                (now, iid),
            )
        row = self.get(iid)
        if row is None:
            raise RuntimeError("归档失败")
        return row


def resolve_creative_context(home: Path, item_ids: list[str]) -> dict[str, Any]:
    """合并多条素材/想法，供备稿或模型生成文案。"""
    store = CreativeStore(home)
    ideas: list[str] = []
    materials: list[str] = []
    contextual_materials: list[str] = []
    media_paths: list[str] = []
    tags: list[str] = []
    links: list[str] = []
    titles: list[str] = []
    blocks: list[dict[str, Any]] = []
    for raw in item_ids:
        iid = str(raw or "").strip()
        if not iid:
            continue
        item = store.get(iid)
        if not item or item.get("status") != "active":
            continue
        blocks.append(item)
        for link in item.get("links", []):
            if link not in links:
                links.append(link)
        if item.get("title"):
            titles.append(str(item["title"]))
        for tag in item.get("tags") or []:
            if tag not in tags:
                tags.append(tag)
        if item["kind"] == "idea":
            chunk = str(item.get("body") or "").strip()
            if item.get("title"):
                chunk = f"【{item['title']}】\n{chunk}" if chunk else str(item["title"])
            if chunk:
                ideas.append(chunk)
        else:
            note = str(item.get("body") or "").strip()
            label = str(item.get("title") or "素材").strip()
            file_list = item.get("files") or []
            for path in file_list:
                if path not in media_paths:
                    media_paths.append(path)
            line = label
            if file_list:
                line += "：" + "、".join(Path(p).name for p in file_list[:5])
            materials.append(f"{line}\n{note}" if note else line)
            annotated_note = _annotate_image_positions(item, file_list)
            contextual_materials.append(f"{line}\n{annotated_note}" if annotated_note else line)
    title_hint = titles[0] if titles else ""
    body_parts: list[str] = []
    if ideas:
        body_parts.append("【想法】\n" + "\n\n".join(ideas))
    if materials:
        body_parts.append("【素材】\n" + "\n\n".join(materials))
    context_parts = [part for part in body_parts if part.startswith("【想法】")]
    if contextual_materials:
        context_parts.append("【素材】\n" + "\n\n".join(contextual_materials))
    prompt_lines = [
        "请根据以下本地素材与想法，帮我整理成一版可用于多平台发稿的基准标题与正文（先出草稿，不代发）：",
        "",
    ]
    if ideas:
        prompt_lines.append("—— 想法 ——")
        prompt_lines.extend(ideas)
        prompt_lines.append("")
    if materials:
        prompt_lines.append("—— 素材 ——")
        prompt_lines.extend(contextual_materials)
    if links:
        prompt_lines.extend(("", "参考链接", *links))
    if media_paths:
        prompt_lines.append("")
        prompt_lines.append("附件路径（备稿可引用）：")
        for p in media_paths:
            prompt_lines.append(f"- {p}")
    return {
        "kind": "creative_context",
        "item_ids": [b["item_id"] for b in blocks],
        "items": blocks,
        "title_hint": title_hint,
        "body_draft": "\n\n".join(body_parts).strip(),
        "body_with_images": "\n\n".join(context_parts).strip(),
        "media_paths": media_paths,
        "links": links,
        "tags": tags,
        "chat_prompt": "\n".join(prompt_lines).strip(),
    }


# 在交给模型的摘录里标出行内图片位置。
def _annotate_image_positions(item, files):
    body = item["body"]
    parts = []
    previous = 0
    for position in item["inline_images"]:
        offset, file = position["offset"], position["file"]
        if 0 <= file < len(files):
            parts.append(body[previous:offset])
            parts.append(f"【素材图：{Path(files[file]).name}】")
            previous = offset
    parts.append(body[previous:])
    return "".join(parts).strip()


def prepare_from_creative(
    home: Path,
    item_ids: list[str],
    *,
    platforms: list[str] | None = None,
    adapt_from_personas: bool = False,
    creator_notes: str = "",
) -> dict[str, Any]:
    """合并素材/想法后写入作品库并生成发布确认卡。"""
    from .cards import _normalize_platforms
    from .work_prepare import prepare_work_publish
    from .works_store import PublishWorksStore, new_work_id

    bundle = resolve_creative_context(home, item_ids)
    if not bundle.get("items"):
        raise ValueError("没有有效的素材或想法条目")
    body = str(bundle.get("body_draft") or "").strip()
    title = str(bundle.get("title_hint") or "").strip()
    if not title and body:
        title = body.split("\n", 1)[0].strip()[:40]
    if not title:
        title = "未命名稿件"
    if not body:
        raise ValueError("合并后正文为空，请补充想法或素材说明")
    keys = _normalize_platforms(
        "",
        platforms or ["weibo", "douyin", "bilibili", "xiaohongshu"],
    )
    wid = new_work_id()
    PublishWorksStore(home).upsert_from_prepare(
        work_id=wid,
        title=title,
        body=body,
        platforms=keys,
        tags=list(bundle.get("tags") or []),
        media_paths=list(bundle.get("media_paths") or []),
    )
    result = prepare_work_publish(
        home,
        wid,
        platforms=keys,
        adapt_from_personas=adapt_from_personas,
        creator_notes=creator_notes,
    )
    result["creative_item_ids"] = list(bundle.get("item_ids") or [])
    return result


def _clean_files(files: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in files or []:
        text = str(raw or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _clean_tags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in tags or []:
        t = str(raw or "").strip().lstrip("#")
        if t and t not in out:
            out.append(t)
    return out


# 校验长文来源链接，仅保存供查看和引用。
def _clean_links(links: list[str]) -> list[str]:
    if not isinstance(links, list) or len(links) > 20:
        raise ValueError("每条素材最多保存 20 个链接")
    result = []
    for link in links:
        link = str(link).strip()
        if not link:
            continue
        try:
            parsed = urlsplit(link)
            valid = parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username and not parsed.password
        except ValueError:
            valid = False
        if not valid or len(link) > 2048 or any(char.isspace() for char in link):
            raise ValueError("来源链接需要填写完整的 HTTP 或 HTTPS 地址")
        if link not in result:
            result.append(link)
    return result


# 校验图片位置，按正文字符和附件索引保存。
def _clean_inline_images(raw, body, files):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 100:
        raise ValueError("每条素材最多可插入 100 张行内图")
    result = []
    for position in raw:
        offset = position.get("offset") if isinstance(position, dict) else None
        file = position.get("file") if isinstance(position, dict) else None
        if type(offset) is not int or not 0 <= offset <= len(body) or type(file) is not int or not 0 <= file < len(files):
            raise ValueError("行内图片位置或附件索引无效")
        result.append({"offset": offset, "file": file})
    return sorted(result, key=lambda position: position["offset"])


def _row_to_item(row: dict[str, Any]) -> dict[str, Any]:
    try:
        files = json.loads(row.get("files_json") or "[]")
    except json.JSONDecodeError:
        files = []
    try:
        tags = json.loads(row.get("tags_json") or "[]")
    except json.JSONDecodeError:
        tags = []
    try:
        links = json.loads(row.get("links_json") or "[]")
    except json.JSONDecodeError:
        links = []
    try:
        inline_images = json.loads(row.get("inline_images_json") or "[]")
    except json.JSONDecodeError:
        inline_images = []
    kind = str(row.get("kind") or "idea")
    status = str(row.get("status") or "active")
    body = row.get("body") or ""
    return {
        "item_id": row["item_id"],
        "kind": kind,
        "kind_label": _KIND_LABEL.get(kind, kind),
        "title": row.get("title") or "",
        "body": body,
        "body_preview": body[:200] + ("…" if len(body) > 200 else ""),
        "files": files if isinstance(files, list) else [],
        "tags": tags if isinstance(tags, list) else [],
        "category": row.get("category") or "",
        "links": links if isinstance(links, list) else [],
        "inline_images": inline_images if isinstance(inline_images, list) else [],
        "status": status,
        "status_label": _STATUS_LABEL.get(status, status),
        "created_ts": int(row.get("created_ts") or 0),
        "updated_ts": int(row.get("updated_ts") or 0),
    }