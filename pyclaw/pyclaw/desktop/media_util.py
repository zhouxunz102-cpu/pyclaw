"""桌面附件：本地图片转 data URL。"""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

CHAT_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def file_to_data_url(path: Path, *, max_bytes: int = 4_000_000) -> str:
    suffix = path.suffix.lower()
    if suffix not in CHAT_IMAGE_SUFFIXES:
        raise ValueError(f"不支持的图片格式：{suffix}")
    with path.open("rb") as source:
        raw = source.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("单张图片不能超过 4MB")
    mime = mimetypes.types_map.get(suffix) or "image/jpeg"
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"

# 从常见文本文件或 Word 文档提取可发送给模型的正文。
def read_chat_document(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            with ZipFile(path) as archive, archive.open("word/document.xml") as source:
                xml = source.read(2_000_001)
            if len(xml) > 2_000_000:
                raise ValueError("Word 正文超过 2MB")
            root = ElementTree.fromstring(xml)
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            content = "\n".join("".join(node.text or "" for node in paragraph.iter(ns + "t"))
                                for paragraph in root.iter(ns + "p"))
        except (BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise ValueError("无法解析 Word 正文") from exc
    elif suffix in {".txt", ".md", ".csv", ".tsv", ".json", ".log"}:
        with path.open("rb") as source:
            raw = source.read(60_001)
        if len(raw) > 60_000:
            raise ValueError("文本文件超过 60KB")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                content = raw.decode("gb18030")
            except UnicodeDecodeError as exc:
                raise ValueError("无法识别文本编码") from exc
    else:
        raise ValueError("支持图片、DOCX、TXT、Markdown、CSV、TSV、JSON 和 LOG")
    if not content.strip() or "\0" in content:
        raise ValueError("文件没有可读取的正文")
    if len(content) > 20000:
        raise ValueError("文件正文超过 20,000 字")
    return content.replace("\r\n", "\n").replace("\r", "\n").strip()
