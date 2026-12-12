"""文件工具：agent 的「手」。

设计原则：
    1. **所有路径都过 Policy.resolve_path**：越界会变成可读错误，而不是抛异常；
    2. **输出有界**：读文件按行分页、grep/list 有条数上限，防止一次撑爆上下文；
    3. **可定位**：读文件带行号，方便后面 `edit_file` 精确替换；
    4. **文本优先**：二进制文件直接拒绝，并提示用 exec 处理。

对照 OpenClaw：它的 fs 工具族（read / write / edit / apply_patch / glob / grep）
行为几乎一致——「先读再改」「精确替换」「大文件分页」是 agent 写代码的基本功。
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any, Iterator

from .base import Tool, ToolContext, ToolResult

#: 遍历时跳过的目录：这些目录既大又几乎不含用户内容
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
}

#: 单文件读取上限（行），超过就用 offset/limit 继续读
DEFAULT_READ_LINES = 400

#: 文本文件判定：出现 NUL 字节视为二进制
# 判断给定数据是否看起来是二进制内容。
def is_binary(raw: bytes) -> bool:
    return b"\x00" in raw[:8192]


# 将文件大小格式化为便于阅读的单位。
def format_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f}{unit}" if unit == "B" else f"{num:.1f}{unit}"
        num /= 1024.0
    return f"{num:.1f}GB"


# 遍历目录下的文件，跳过 SKIP_DIRS。
def iter_files(root: Path, *, follow_symlinks: bool = False) -> Iterator[Path]:
    """遍历目录下的文件，跳过 SKIP_DIRS。

    用 os.walk 而不是 rglob，因为可以原地剪枝（topdown + dirs[:] = ...），
    在大仓库里性能差距明显。
    """
    for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".tmp")]
        for name in filenames:
            yield Path(dirpath) / name


# 生成相对于工作区的展示路径。
def _rel(path: Path, ctx: ToolContext) -> str:
    return ctx.policy.relative_to_workspace(path)


class ReadFileTool(Tool):
    name = "read_file"
    description = (
        "读取文本文件，返回带行号的内容。大文件用 offset/limit 分页。"
        "这是修改文件前的必要步骤——不要凭记忆改代码。"
    )
    parameters = {
        "path": {"type": "string", "description": "文件路径（相对工作区或绝对路径）"},
        "offset": {"type": "integer", "description": "起始行号，从 1 开始，默认 1"},
        "limit": {"type": "integer", "description": f"最多读取多少行，默认 {DEFAULT_READ_LINES}"},
    }
    required = ["path"]
    read_only = True
    category = "files"

    # 读取指定文件的内容并支持分段返回。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = ctx.policy.resolve_path(args["path"])
        if not path.exists():
            return self.err(
                f"文件不存在：{_rel(path, ctx)}\n"
                "提示：用 list_dir 或 glob 确认路径；相对路径基于工作区。"
            )
        if path.is_dir():
            return self.err(f"{_rel(path, ctx)} 是目录，请用 list_dir")
        raw = path.read_bytes()
        if len(raw) > ctx.policy.max_read_bytes:
            return self.err(
                f"文件太大（{format_size(len(raw))}，上限 {format_size(ctx.policy.max_read_bytes)}）。"
                "请用 offset/limit 分页读取。"
            )
        if is_binary(raw):
            return self.err(f"{_rel(path, ctx)} 看起来是二进制文件，无法按文本读取。")

        text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines()
        offset = max(1, int(args.get("offset") or 1))
        limit = max(1, int(args.get("limit") or DEFAULT_READ_LINES))
        total = len(lines)
        chunk = lines[offset - 1 : offset - 1 + limit]
        if not chunk and total > 0:
            return self.err(f"offset={offset} 超出文件行数（共 {total} 行）")

        width = len(str(offset + len(chunk)))
        body = "\n".join(f"{offset + i:>{width}}| {line}" for i, line in enumerate(chunk))
        header = f"# {_rel(path, ctx)}（共 {total} 行，显示 {offset}-{offset + len(chunk) - 1}）"
        if offset + len(chunk) - 1 < total:
            body += f"\n…（还有 {total - (offset + len(chunk) - 1)} 行，用 offset={offset + len(chunk)} 继续）"
        return self.ok(f"{header}\n{body}", path=_rel(path, ctx), total_lines=total)


class WriteFileTool(Tool):
    name = "write_file"
    description = "写入/覆盖整个文本文件（自动创建父目录）。整篇重写用它，局部修改用 edit_file。"
    parameters = {
        "path": {"type": "string", "description": "目标文件路径"},
        "content": {"type": "string", "description": "完整文件内容"},
    }
    required = ["path", "content"]
    writes = True
    category = "files"

    # 将文本写入指定文件。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = ctx.policy.resolve_path(args["path"], for_write=True)
        content = str(args["content"])
        size = len(content.encode("utf-8"))
        if size > ctx.policy.max_write_bytes:
            return self.err(
                f"内容太大（{format_size(size)}，上限 {format_size(ctx.policy.max_write_bytes)}）。"
                "请拆分成多个文件，或分批写入。"
            )
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        action = "覆盖" if existed else "创建"
        return self.ok(
            f"已{action} {_rel(path, ctx)}（{len(content.splitlines())} 行，{format_size(size)}）",
            path=_rel(path, ctx),
            bytes=size,
            created=not existed,
        )


class EditFileTool(Tool):
    name = "edit_file"
    description = (
        "在文件中做精确字符串替换。old_string 必须在文件中唯一出现（除非 replace_all=true）。"
        "比 write_file 安全：不会误删未提及的内容。"
    )
    parameters = {
        "path": {"type": "string", "description": "目标文件"},
        "old_string": {"type": "string", "description": "要被替换的原文（需完全匹配，含缩进）"},
        "new_string": {"type": "string", "description": "替换后的内容；传空字符串表示删除"},
        "replace_all": {"type": "boolean", "description": "是否替换所有匹配，默认 false"},
    }
    required = ["path", "old_string"]
    writes = True
    category = "files"

    # 替换文件中唯一匹配的文本。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = ctx.policy.resolve_path(args["path"], for_write=True)
        if not path.exists():
            return self.err(f"文件不存在：{_rel(path, ctx)}（先用 read_file 确认）")
        old = str(args["old_string"])
        new = str(args.get("new_string") or "")
        replace_all = bool(args.get("replace_all"))
        if old == "":
            return self.err("old_string 不能为空；要新建文件请用 write_file")

        text = path.read_text(encoding="utf-8", errors="replace")
        count = text.count(old)
        if count == 0:
            hint = ""
            # 常见原因：缩进/换行差异。给一个小提示，比让模型瞎猜有用。
            stripped = old.strip()
            if stripped and stripped in text:
                hint = "\n提示：找到内容但空白/缩进不匹配，请从 read_file 的输出里原样复制（含缩进）。"
            return self.err(f"在 {_rel(path, ctx)} 中找不到 old_string。{hint}")
        if count > 1 and not replace_all:
            line_nos = [i + 1 for i, line in enumerate(text.splitlines()) if old.splitlines()[0] in line]
            return self.err(
                f"old_string 出现了 {count} 次（行：{line_nos[:10]}）。"
                "请提供更长的上下文使其唯一，或设置 replace_all=true。"
            )
        updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        path.write_text(updated, encoding="utf-8", newline="\n")
        return self.ok(
            f"已修改 {_rel(path, ctx)}：替换 {count if replace_all else 1} 处",
            path=_rel(path, ctx),
            replaced=count if replace_all else 1,
        )


class ListDirTool(Tool):
    name = "list_dir"
    description = "列出目录内容（目录在前，含大小）。recursive=true 时递归展示，最多 200 项。"
    parameters = {
        "path": {"type": "string", "description": "目录路径，默认工作区根目录"},
        "recursive": {"type": "boolean", "description": "是否递归，默认 false"},
    }
    required = []
    read_only = True
    category = "files"

    # 列出指定目录中的文件和子目录。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = ctx.policy.resolve_path(args.get("path") or ".")
        if not root.exists():
            return self.err(f"目录不存在：{_rel(root, ctx)}")
        if not root.is_dir():
            return self.err(f"{_rel(root, ctx)} 不是目录，请用 read_file")

        recursive = bool(args.get("recursive"))
        entries: list[str] = []
        if not recursive:
            children = sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            for child in children[:300]:
                if child.is_dir():
                    entries.append(f"[DIR ] {child.name}/")
                else:
                    try:
                        size = child.stat().st_size
                    except OSError:
                        size = 0
                    entries.append(f"[FILE] {child.name}  ({format_size(size)})")
        else:
            base = root
            for path in sorted(iter_files(root, follow_symlinks=False)):
                rel = path.relative_to(base).as_posix()
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
                depth = rel.count("/")
                entries.append(f"{'  ' * depth}{path.name}  ({format_size(size)})")
                if len(entries) >= 200:
                    entries.append("…（超过 200 项，已截断）")
                    break

        if not entries:
            return self.ok(f"{_rel(root, ctx)} 是空目录")
        return self.ok(
            f"# {_rel(root, ctx)}（{len(entries)} 项）\n" + "\n".join(entries),
            path=_rel(root, ctx),
            count=len(entries),
        )


class GlobTool(Tool):
    name = "glob"
    description = "按通配符查找文件，例如 `**/*.py`、`docs/*.md`。结果按修改时间倒序。"
    parameters = {
        "pattern": {"type": "string", "description": "通配符模式，支持 ** 递归"},
        "path": {"type": "string", "description": "搜索根目录，默认工作区"},
        "limit": {"type": "integer", "description": "最多返回多少条，默认 100"},
    }
    required = ["pattern"]
    read_only = True
    category = "files"

    # 根据通配符匹配工作区路径。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = ctx.policy.resolve_path(args.get("path") or ".")
        if not root.is_dir():
            return self.err(f"{_rel(root, ctx)} 不是目录")
        pattern = str(args["pattern"]).replace("\\", "/")
        limit = max(1, min(500, int(args.get("limit") or 100)))

        matches: list[tuple[float, str, int]] = []
        for path in iter_files(root):
            rel = path.relative_to(root).as_posix()
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(path.name, pattern):
                try:
                    stat = path.stat()
                    matches.append((stat.st_mtime, rel, stat.st_size))
                except OSError:
                    continue
        matches.sort(reverse=True)
        if not matches:
            return self.ok(f"没有匹配 `{pattern}` 的文件（根目录：{_rel(root, ctx)}）", count=0)
        lines = [f"{rel}  ({format_size(size)})" for _, rel, size in matches[:limit]]
        if len(matches) > limit:
            lines.append(f"…（共 {len(matches)} 个，仅显示前 {limit} 个）")
        return self.ok("\n".join(lines), count=len(matches))


class GrepTool(Tool):
    name = "grep"
    description = (
        "用正则搜索文件内容，返回 `文件:行号: 内容`。可先用 glob 缩小范围。"
        "适合「哪里定义了这个函数」「谁引用了这个变量」。"
    )
    parameters = {
        "pattern": {"type": "string", "description": "Python 正则表达式"},
        "path": {"type": "string", "description": "搜索根目录，默认工作区"},
        "include": {"type": "string", "description": "只搜匹配该通配符的文件，例如 *.py"},
        "max_results": {"type": "integer", "description": "最多返回多少条，默认 100"},
        "case_sensitive": {"type": "boolean", "description": "是否区分大小写，默认 false"},
    }
    required = ["pattern"]
    read_only = True
    category = "files"

    # 在工作区文件中查找匹配文本。
    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = ctx.policy.resolve_path(args.get("path") or ".")
        flags = 0 if args.get("case_sensitive") else re.IGNORECASE
        try:
            regex = re.compile(str(args["pattern"]), flags)
        except re.error as exc:
            return self.err(f"正则表达式不合法：{exc}")
        include = str(args.get("include") or "*")
        max_results = max(1, min(1000, int(args.get("max_results") or 100)))

        hits: list[str] = []
        files_scanned = 0
        for path in iter_files(root):
            if not (fnmatch.fnmatch(path.name, include) or include == "*"):
                continue
            try:
                if path.stat().st_size > 2 * 1024 * 1024:
                    continue  # 跳过超大文件，避免卡死
                raw = path.read_bytes()
            except OSError:
                continue
            if is_binary(raw):
                continue
            files_scanned += 1
            text = raw.decode("utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    rel = path.relative_to(root).as_posix()
                    hits.append(f"{rel}:{lineno}: {line.strip()[:300]}")
                    if len(hits) >= max_results:
                        break
            if len(hits) >= max_results:
                hits.append(f"…（达到上限 {max_results} 条，请缩小范围）")
                break

        if not hits:
            return self.ok(f"没有匹配（扫描 {files_scanned} 个文件）", count=0)
        return self.ok("\n".join(hits), count=len(hits), files=files_scanned)
