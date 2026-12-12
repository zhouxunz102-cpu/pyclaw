"""创作者与各平台人设、观众画像（本地 JSON，供分平台改稿）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .cards import PLATFORM_IDS

_FILE = "publish_personas.json"

_DEFAULT_CREATOR = {
    "summary": "",
    "niche": "",
    "tone": "",
    "notes": "",
}

_DEFAULT_PLATFORM: dict[str, dict[str, str]] = {
    "weibo": {
        "creator_persona": "观点明快、善用短句和热点的资讯型账号",
        "audience_persona": "刷信息流、愿意转发共鸣段子的泛娱乐用户",
        "style_notes": "标题抓情绪；正文 140 字内更佳；话题标签 2–4 个",
    },
    "douyin": {
        "creator_persona": "前 3 秒抛钩子、口语化的短视频创作者",
        "audience_persona": "竖屏快刷、重视节奏与行动号召的年轻用户",
        "style_notes": "首句强钩子；短行分段；适合口播/字幕文案",
    },
    "bilibili": {
        "creator_persona": "愿意解释原理、结构清晰的知识/生活 UP 主",
        "audience_persona": "愿意看完长一点内容、重标题与分区的 B 站用户",
        "style_notes": "标题可稍长；正文像简介+要点；分区/标签在发布页补",
    },
    "xiaohongshu": {
        "creator_persona": "真实种草、场景化描述的图文博主",
        "audience_persona": "搜攻略、重颜值与可复制步骤的女性为主的种草用户",
        "style_notes": "姐妹感口语；分点+emoji；标签偏搜索词",
    },
}


def personas_path(home: Path) -> Path:
    path = Path(home).expanduser().resolve() / _FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def default_payload() -> dict[str, Any]:
    return {
        "creator": dict(_DEFAULT_CREATOR),
        "platforms": {key: dict(_DEFAULT_PLATFORM[key]) for key in PLATFORM_IDS},
        "updated_ts": 0,
    }


class PublishPersonaStore:
    def __init__(self, home: Path):
        self.path = personas_path(home)

    def load(self) -> dict[str, Any]:
        base = default_payload()
        if not self.path.is_file():
            return base
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return base
        if not isinstance(raw, dict):
            return base
        creator = raw.get("creator")
        if isinstance(creator, dict):
            for key in _DEFAULT_CREATOR:
                if creator.get(key) is not None:
                    base["creator"][key] = str(creator.get(key) or "")
        platforms = raw.get("platforms")
        if isinstance(platforms, dict):
            for pid in PLATFORM_IDS:
                block = platforms.get(pid)
                if isinstance(block, dict):
                    for field in ("creator_persona", "audience_persona", "style_notes"):
                        if block.get(field) is not None:
                            base["platforms"][pid][field] = str(block.get(field) or "")
                    evidence = block.get("audience_evidence")
                    if isinstance(evidence, dict):
                        base["platforms"][pid]["audience_evidence"] = evidence
        base["updated_ts"] = int(raw.get("updated_ts") or 0)
        return base

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        import time

        merged = self.load()
        creator = payload.get("creator")
        if isinstance(creator, dict):
            for key in _DEFAULT_CREATOR:
                if key in creator:
                    merged["creator"][key] = str(creator.get(key) or "")
        platforms = payload.get("platforms")
        if isinstance(platforms, dict):
            for pid in PLATFORM_IDS:
                block = platforms.get(pid)
                if isinstance(block, dict):
                    for field in ("creator_persona", "audience_persona", "style_notes"):
                        if field in block:
                            merged["platforms"][pid][field] = str(block.get(field) or "")
                    if "audience_evidence" in block and isinstance(block["audience_evidence"], dict):
                        merged["platforms"][pid]["audience_evidence"] = block["audience_evidence"]
        plat = str(payload.get("platform") or "").strip().lower()
        if plat in PLATFORM_IDS:
            for field in ("creator_persona", "audience_persona", "style_notes"):
                if payload.get(field) is not None:
                    merged["platforms"][plat][field] = str(payload.get(field) or "")
            if isinstance(payload.get("audience_evidence"), dict):
                merged["platforms"][plat]["audience_evidence"] = payload["audience_evidence"]
        for field in ("summary", "niche", "tone", "notes"):
            if payload.get(field) is not None:
                merged["creator"][field] = str(payload.get(field) or "")
        merged["updated_ts"] = int(time.time())
        self.path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        return merged

    def apply_profile_text(self, text: str) -> dict[str, Any]:
        """从用户自述提炼创作者画像字段（规则抽取，真实模型可改写字段后再 save）。"""
        lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
        blob = " ".join(lines)
        creator = dict(_DEFAULT_CREATOR)
        creator["summary"] = blob[:400] if blob else ""
        for ln in lines:
            low = ln.lower()
            if any(k in ln for k in ("领域", "方向", "定位", "niche")):
                creator["niche"] = ln.split("：", 1)[-1].split(":", 1)[-1].strip()[:120]
            if any(k in ln for k in ("语气", "风格", "人设", "tone")):
                creator["tone"] = ln.split("：", 1)[-1].split(":", 1)[-1].strip()[:120]
        if not creator["niche"] and blob:
            creator["niche"] = blob[:80]
        return self.save({"creator": creator})