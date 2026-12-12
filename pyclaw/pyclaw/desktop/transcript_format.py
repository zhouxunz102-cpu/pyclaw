"""解析模型 Markdown，供桌面富文本和纯文本视图使用。"""

from __future__ import annotations

import re

_CODE_FENCE = re.compile(r"^```")
_INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
_INLINE_CODE = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"^#{1,6}\s+")


def plainize_markdown(text: str) -> str:
    if not text:
        return ""
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _CODE_FENCE.match(line.strip()):
            in_fence = not in_fence
            if in_fence:
                out.append("")
            continue
        if in_fence:
            out.append("  " + line)
            continue
        line = _HEADING.sub("", line)
        line = "".join(f"{value} ({url})" if url else value for _, value, url in inline_parts(line))
        if re.match(r"^[-*]\s+", line):
            line = "• " + line.lstrip("-* ").lstrip()
        out.append(line)
    return "\n".join(out).strip("\n") + ("\n" if text.endswith("\n") else "")


def strip_md_inline_chunk(chunk: str) -> str:
    """流式增量：去掉行内 ** 等，避免边输出边显示原始 Markdown。"""
    if not chunk:
        return ""
    chunk = _INLINE_BOLD.sub(r"\1", chunk)
    chunk = _INLINE_CODE.sub(r"\1", chunk)
    return chunk
# 将 Markdown 划分为正文、标题、代码和表格，不解释原始 HTML。
def markdown_blocks(text: str):
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.lstrip().startswith("```"):
            code = []
            index += 1
            while index < len(lines) and not lines[index].lstrip().startswith("```"):
                code.append(lines[index])
                index += 1
            yield "code", "\n".join(code)
        elif index + 1 < len(lines) and "|" in line and _table_separator(lines[index + 1]):
            rows = [_table_cells(line)]
            index += 2
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                rows.append(_table_cells(lines[index]))
                index += 1
            yield "table", rows
            continue
        elif (heading := re.match(r"^(#{1,6})\s+(.+)$", line)):
            yield "heading", heading.group(2)
        elif (bullet := re.match(r"^\s*[-*+]\s+(.+)$", line)):
            yield "list", "• " + bullet.group(1)
        elif (numbered := re.match(r"^\s*(\d{1,9})[.)]\s+(.+)$", line)):
            yield "list", f"{numbered.group(1)}. {numbered.group(2)}"
        elif re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):
            yield "rule", ""
        elif line.startswith("> "):
            yield "quote", line[2:]
        else:
            yield "text", line
        index += 1


# 判断表头下一行是否是 Markdown 表格分隔线。
def _table_separator(line: str) -> bool:
    fields = _table_cells(line)
    return "|" in line and bool(fields) and all(re.fullmatch(r":?-{3,}:?", field) for field in fields)


# 解析表格单元格并保留转义竖线。
def _table_cells(line: str) -> list[str]:
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


INLINE = re.compile(
    r"(?P<escape>\\[\\*_~\x60\[\]])"
    r"|\[(?P<label>[^\]\n]+)\]\((?P<url>https?://[^\s()]+(?:\([^\s()]*\)[^\s()]*)*)\)"
    r"|(?P<code>\x60[^\x60\n]+\x60)"
    r"|(?P<strong_em>\*\*\*[^*\n]+\*\*\*|(?<!\w)___[^_\n]+___(?!\w))"
    r"|(?P<strong>\*\*[^*\n]+\*\*|(?<!\w)__[^_\n]+__(?!\w))"
    r"|(?P<italic>(?<!\*)\*[^*\n]+\*(?!\*)|(?<!\w)_[^_\n]+_(?!\w))"
    r"|(?P<strike>~~[^~\n]+~~)"
)


# 解析行内链接和格式标记，保留普通文本与转义字符。
def inline_parts(text: str):
    start = 0
    for match in INLINE.finditer(text):
        if start < match.start():
            yield "text", text[start:match.start()], ""
        if url := match.group("url"):
            yield "link", match.group("label"), url
        elif match.lastgroup == "escape":
            yield "text", match.group()[1:], ""
        else:
            kind = match.lastgroup
            trim = {"strong_em": 3, "strong": 2, "strike": 2}.get(kind, 1)
            yield {"strong": "bold", "strong_em": "bold_italic"}.get(kind, kind), match.group()[trim:-trim], ""
        start = match.end()
    if start < len(text):
        yield "text", text[start:], ""
