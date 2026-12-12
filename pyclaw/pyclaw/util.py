"""通用小工具：路径、时间、文本截断、token 估算、原子写文件、.env 加载。

这些函数被几乎所有模块复用，所以刻意保持「无依赖、无副作用、可单测」。

对照 OpenClaw：
    OpenClaw 里类似的东西散落在 `src/utils/*`、`src/infra/*`。这里集中成一个
    文件，是为了让学习者先看到「基础设施层」有多薄——它不该成为理解障碍。
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

# ---------------------------------------------------------------------------
# 时间
# ---------------------------------------------------------------------------


# 返回带时区的 ISO8601 时间字符串（UTC）。
def now_iso() -> str:
    """返回带时区的 ISO8601 时间字符串（UTC）。

    全项目统一用 UTC 存时间，展示时再由前端/CLI 转本地时区。
    这样可以避免「服务器在哪个时区」这类经典 bug。
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Unix 时间戳（秒），用于计算耗时、过期时间等。
def now_ts() -> float:
    """Unix 时间戳（秒），用于计算耗时、过期时间等。"""
    return time.time()


# 把秒数格式化成 `1h2m3s` 这种人类可读形式，用于日志与 CLI 输出。
def human_duration(seconds: float) -> str:
    """把秒数格式化成 `1h2m3s` 这种人类可读形式，用于日志与 CLI 输出。"""
    seconds = max(0.0, float(seconds))
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes}m{sec}s"
    return f"{minutes}m{sec}s"


# ---------------------------------------------------------------------------
# 路径 / 文件
# ---------------------------------------------------------------------------


# 确保目录存在并返回 Path 对象（幂等）。
def ensure_dir(path: str | Path) -> Path:
    """确保目录存在并返回 Path 对象（幂等）。"""
    p = Path(path).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


# 读文本文件，不存在时返回 default 而不是抛异常。
def read_text(path: str | Path, default: str | None = None) -> str:
    """读文本文件，不存在时返回 default 而不是抛异常。

    配置文件、SOUL.md 这类「可选但重要」的文件都靠它，避免到处 try/except。
    """
    p = Path(path).expanduser()
    try:
        return p.read_text(encoding="utf-8")
    except FileNotFoundError:
        if default is None:
            raise
        return default


# 原子写：先写同目录临时文件，再 os.replace 覆盖。
def write_text_atomic(path: str | Path, content: str) -> Path:
    """原子写：先写同目录临时文件，再 os.replace 覆盖。

    为什么要原子？agent 会在对话中途写 MEMORY.md / 配置文件，
    如果进程正好被杀，半截文件会破坏下一次启动。os.replace 在同一分区内是原子的。
    """
    p = Path(path).expanduser()
    ensure_dir(p.parent)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, p)  # Windows / POSIX 都是原子替换
    return p


# 把任意文本变成可用作文件名 / 会话 id 的 slug。
def slugify(text: str, max_len: int = 48) -> str:
    """把任意文本变成可用作文件名 / 会话 id 的 slug。

    中文不会被转拼音（那需要额外依赖），而是保留——Windows/Linux 文件名都支持。
    非「字母/数字/下划线/连字符」的字符统一折叠成 `-`，因此 `Hello World!` → `hello-world`。
    """
    text = (text or "").strip().lower()
    text = re.sub(r"[^\w]+", "-", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    return (text or "session")[:max_len]


# 生成短随机 id，例如 `sub-3f9a1c2b`。
def short_id(prefix: str = "") -> str:
    """生成短随机 id，例如 `sub-3f9a1c2b`。"""
    return f"{prefix}{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# 文本 / token
# ---------------------------------------------------------------------------


# 按字符截断，并在末尾标注被截掉的长度。
def truncate(text: str, limit: int, note: str = "") -> str:
    """按字符截断，并在末尾标注被截掉的长度。

    工具输出必须截断：一个 `cat` 大文件就可能撑爆上下文窗口。
    OpenClaw 同样对工具输出做截断（并且分页提示模型用 offset 继续读）。
    """
    text = text or ""
    if limit <= 0 or len(text) <= limit:
        return text
    head = text[:limit]
    tail_note = note or f"\n...[已截断，原文 {len(text)} 字符，仅显示前 {limit} 字符]"
    return head + tail_note


# 极简 token 估算。
def estimate_tokens(text: str) -> int:
    """极简 token 估算。

    真实分词需要 tiktoken 这类库（又会引入依赖和模型差异）。
    教学版用经验公式：英文 ~4 字符/token，中文 ~1.5 字符/token。
    这里取折中：按「CJK 字符算 1 token，其余 4 字符算 1 token」。
    """
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    rest = len(text) - cjk
    return cjk + max(0, rest // 4)


# 估算一整串消息的 token 数（含每条消息的结构开销）。
def messages_tokens(messages: Iterable[dict[str, Any]]) -> int:
    """估算一整串消息的 token 数（含每条消息的结构开销）。"""
    total = 0
    for msg in messages:
        total += 4  # role / 分隔符等固定开销
        content = msg.get("content") or ""
        if isinstance(content, list):
            for part in content:
                if part.get("type") == "image_url":
                    # 视觉输入由模型按图像计费，不能按传输用的 Base64 字符计费。
                    total += 512
                elif part.get("type") == "text":
                    total += estimate_tokens(str(part.get("text") or ""))
        else:
            total += estimate_tokens(str(content))
        for call in msg.get("tool_calls") or []:
            fn = call.get("function") or {}
            total += estimate_tokens(str(fn.get("name") or ""))
            total += estimate_tokens(str(fn.get("arguments") or ""))
    return total


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\n{3,}")


# 把 HTML 粗暴地转成纯文本（无第三方解析器时的务实做法）。
def html_to_text(html: str) -> str:
    """把 HTML 粗暴地转成纯文本（无第三方解析器时的务实做法）。

    去掉 script/style 内容 → 去标签 → 收敛空白。够用于给模型「读网页」。
    想要更好效果就换 trafilatura / readability，见 roadmap。
    """
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", html)
    text = _HTML_TAG_RE.sub(" ", html)
    # 常见实体
    for entity, char in (
        ("&nbsp;", " "),
        ("&amp;", "&"),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&quot;", '"'),
        ("&#39;", "'"),
    ):
        text = text.replace(entity, char)
    text = re.sub(r"[ \t]+", " ", text)
    text = _WS_RE.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


# 统一使用 ensure_ascii=False + 紧凑分隔符：中文可读、体积更小。
def json_dumps(obj: Any) -> str:
    """统一使用 ensure_ascii=False + 紧凑分隔符：中文可读、体积更小。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# 宽松 JSON 解析：失败返回 default。
def json_loads(text: str, default: Any = None) -> Any:
    """宽松 JSON 解析：失败返回 default。

    模型给的 tool arguments 经常带小毛病（尾逗号、单引号、多余文本），
    所以工具层还需要更宽容的修复器，见 `tools/base.py: _repair_json`。
    """
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


# 递归合并字典，override 优先。用于「默认配置 + 用户配置」。
def deep_merge(base: dict, override: dict) -> dict:
    """递归合并字典，override 优先。用于「默认配置 + 用户配置」。"""
    result = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


# ---------------------------------------------------------------------------
# .env
# ---------------------------------------------------------------------------


# 极简 .env 解析：`KEY=value`，忽略注释与空行，不覆盖已存在的环境变量。
def load_dotenv(path: str | Path = ".env") -> dict[str, str]:
    """极简 .env 解析：`KEY=value`，忽略注释与空行，不覆盖已存在的环境变量。

    不引 python-dotenv 是为了零依赖；语义上够用：
        - 支持 `export KEY=value`
        - 支持单/双引号包裹
        - 支持行尾注释（仅在值未被引号包裹时）
    """
    p = Path(path)
    loaded: dict[str, str] = {}
    if not p.is_file():
        return loaded
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :]
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.sub(r"\s+#.*$", "", value)
        if key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded
