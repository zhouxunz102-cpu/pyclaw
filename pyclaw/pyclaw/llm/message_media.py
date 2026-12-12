"""从用户消息里判断是否在引用图片（路径、链接或素材合并文案）。"""

from __future__ import annotations

import re

_IMAGE_URL = re.compile(
    r"https?://\S+\.(?:png|jpe?g|gif|webp|bmp|svg)(?:\?\S*)?",
    re.IGNORECASE,
)
_LOCAL_IMAGE = re.compile(
    r"(?:[A-Za-z]:\\|/|\\)[^\s\"'<>|]+\.(?:png|jpe?g|gif|webp|bmp|svg)",
    re.IGNORECASE,
)
_DATA_IMAGE = re.compile(r"data:image/[a-z0-9.+-]+[;,]", re.IGNORECASE)


def message_references_images(text: str) -> bool:
    if not (text or "").strip():
        return False
    if "data:image/" in text.lower() or _DATA_IMAGE.search(text):
        return True
    if _IMAGE_URL.search(text):
        return True
    if _LOCAL_IMAGE.search(text):
        return True
    if "图片 ·" in text or "附件路径" in text:
        return True
    return False