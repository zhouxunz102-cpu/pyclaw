# 07 · 学习路径

> 这篇是「怎么用这个仓库学 agent」的说明书。建议按顺序做，每步都有可验证的输出。

## 0. 先建立一张地图（30 分钟）

1. 读 [README](../README.md) 的「一次请求发生了什么」；
2. 读 [01 架构](01-architecture.md) 的分层图与模块职责表；
3. 打开 `pyclaw/runtime.py`，对照架构图找到每个部件被构造的位置；
4. 跑一遍：

```powershell
python -m pyclaw onboard --home .pyclaw
python -m pyclaw chat --home .pyclaw
```

在对话里输入「列出当前目录」，观察工具调用如何发生。

**验收**：能口头说出「用户消息 → Gateway → Agent → 模型 → 工具 → 模型 → 回复」
这条链路上各模块的名字。

## 1. 读主循环（1–2 小时）

文件：`pyclaw/agent/loop.py`

阅读顺序：
1. `run()`：会话锁、落库、异常兜底、`finally`；
2. `_loop()`：四种情况（工具调用 / 最终回答 / 重复检测 / 步数上限）；
3. `build_context()`：历史 + 召回 + 系统提示；
4. `spawn_subagent()`：嵌套 agent 的最小实现。

配套实验：
- 把 `max_steps` 改成 1，问一个需要多步的问题，看它如何停下；
- 在 `_loop` 里每个 `continue` 前加 `print("step", steps)`，观察步数；
- 用 `--verbose` 看 `llm.start/end` 事件。

**验收**：能解释「为什么工具结果也要作为消息落库」。

## 2. 读 Prompt 与上下文（1 小时）

文件：`agent/prompt.py`、`agent/context.py`

实验：
```python
from pyclaw.config import Config
from pyclaw.runtime import Runtime
rt = Runtime(Config.load(home=".pyclaw"))
w = rt.agent.build_context(session_key=rt.default_session, query="测试")
print(w.messages[0].content)     # 完整系统提示词
print(len(w.messages), w.tokens, w.omitted)
```

把 `max_history_messages` 调小，观察 `omitted` 与提示词里的「已省略」提示。

**验收**：能解释「为什么裁剪必须按用户轮次整块切」。

## 3. 读工具管线（1–2 小时）

文件：`tools/base.py` → `tools/fs_tools.py` → `security/policy.py`

实验：
1. 在 `ToolRegistry.execute` 的每个阶段加日志，看一次 `read_file` 走了哪些判断；
2. 用 `ask "读一下 ../README.md"`，观察路径越界如何变成工具错误（而不是崩溃）；
3. 改 `security.exec_allowlist`，观察 `exec` 何时需要审批。

**验收**：能画出「工具调用 8 步管线」，并说明每步失败时的行为。

## 4. 读 Provider（1 小时）

文件：`llm/openai_compat.py`

重点：
- `_complete_stream` 如何把分片的 `tool_calls` 拼起来；
- `_http_error` 如何把 401/404/429 翻译成人话；
- 重试为什么只针对 429/5xx。

实验：把 `base_url` 改成一个不存在的端口，看错误提示是否可操作。

**验收**：能说清「流式工具调用为什么需要按 index 累加」。

## 5. 读 Gateway 与前端（1 小时）

文件：`gateway/server.py`、`gateway/webchat.py`

实验：
1. `pyclaw run --port 18999`，浏览器打开；
2. F12 → Network → 看 `/api/chat/stream` 的 EventStream 帧；
3. 用 curl `-N` 看原始字节；
4. 关掉页面，观察服务端日志里 `abort` 的效果（token 不再继续消耗）。

**验收**：能不看代码写出一个消费该 SSE 的最小客户端。

## 6. 读存储与记忆（1 小时）

文件：`agent/session.py`、`memory/store.py`

实验：
```powershell
python -c "import sqlite3; c=sqlite3.connect('.pyclaw/state.db'); print(c.execute('select count(*) from messages').fetchone())"
python -m pyclaw memory add "测试记忆：端口 8080" --home .pyclaw
python -m pyclaw memory search 端口 --home .pyclaw
```

然后直接编辑 `.pyclaw/workspace/MEMORY.md` 加一行，再 `memory import`。

**验收**：能解释「为什么记忆同时写 SQLite 和 Markdown」。

## 7. 读渠道与自动化（1 小时）

文件：`channels/telegram.py`、`automation/cron.py`

实验：
```powershell
python -m pyclaw cron add "*/5 * * * *" "读一下 MEMORY.md，用一句话总结" --home .pyclaw
python -m pyclaw cron list --home .pyclaw
python -m pyclaw cron run <job-id> --home .pyclaw
```

**验收**：能说出 cron 的「日/星期」字段同时限制时为什么是 OR。

## 8. 改一处，跑一次（持续）

最小改动建议（从易到难）：

| # | 改动 | 涉及文件 | 学到什么 |
|---|---|---|---|
| 1 | 在 `chat` 里加 `/ping` 命令 | `cli.py` | CLI 结构 |
| 2 | 加一个 `system_info` 工具 | `tools/` | 工具生命周期 |
| 3 | 把系统提示词里的名字改成你的 | `config.py` / `workspace/SOUL.md` | Prompt 组装 |
| 4 | 加一个 `readonly` 之外的「演示模式」 | `security/policy.py` | 策略设计 |
| 5 | 给 WebChat 加「停止生成」按钮 | `webchat.py` + `server.py` | SSE + 中断 |
| 6 | 上下文超限时用模型做摘要 | `agent/context.py` | 压缩策略 |
| 7 | 记忆检索加时间衰减 | `memory/store.py` | 检索排序 |
| 8 | 加 Discord 渠道 | `channels/` | 渠道抽象 |
| 9 | 工具并行执行 | `agent/loop.py` | 并发与冲突 |
| 10 | 改成 asyncio | 全局 | IO 模型 |

## 9. 12 个实验清单

每个实验都能在 30 分钟内完成，且结果可观察。

1. **观察上下文膨胀**：连续对话 30 轮，打印 `window.tokens`，画出增长曲线。
2. **制造一次 400**：手动把一条 `tool` 消息的 `tool_call_id` 改成不存在的值，
   看服务端报什么错，再修回来。
3. **让工具报错**：`read_file` 传一个目录路径，观察模型如何根据错误修正。
4. **拒绝审批**：在 CLI 里让 agent 跑 `whoami`，选 `N`，看它如何向用户解释。
5. **路径逃逸**：`ask "读一下 ../../etc/passwd"`，确认被拒绝。
6. **SSRF**：`ask "抓取 http://127.0.0.1:18789/health"`，确认被拒绝。
7. **重复调用**：把 `max_steps=10`，问一个工具永远失败的任务，看「重复调用」中断。
8. **子代理**：`ask "用子代理调研 Python 的 asyncio 是什么"`，看子会话出现在 sessions。
9. **技能生效**：把 `hello-skill` 的描述改成「用户问天气时使用」，再问天气。
10. **定时任务**：创建一个 `*/1 * * * *` 任务，等一分钟，看会话里多出消息。
11. **Token 成本**：接真实模型，记录 10 轮对话的 `usage`，算平均成本。
12. **Hook**：在 `<home>/hooks/` 写一个 hook，把 `tool.after` 的耗时写进 CSV。

## 10. 调试工具箱

| 想干什么 | 方法 |
|---|---|
| 看完整请求体 | `build_context` 前 `print(json.dumps([m.to_api() ...]))` |
| 看事件流 | `curl -N http://127.0.0.1:18789/api/events?token=...` |
| 看日志 | `<home>/logs/pyclaw.log`；`-v` 打开 DEBUG |
| 查数据库 | `python -c "import sqlite3; ..."` 或 DB Browser for SQLite |
| 复现模型行为 | 换 `MockProvider`，行为确定 |
| 单步调试 | `python -m pdb -m pyclaw chat ...`（线程里断点用 `threading.settrace`） |
| 只看工具 | `python -m pyclaw tools --home .pyclaw` |
| 检查配置 | `python -m pyclaw doctor --home .pyclaw --network` |

## 11. 常见坑

1. **Windows 控制台编码**：CLI 已切 UTF-8；HTTP 客户端要确保 body 是 UTF-8。
2. **`setx` 后必须新开终端**：环境变量不会注入已存在的进程。
3. **Ollama 小模型不调工具**：换大模型，或在 `system_extra` 里强调。
4. **代理干扰**：`HTTP_PROXY` 会影响 `urllib`；本地模型服务要加 `NO_PROXY=127.0.0.1`。
5. **SQLite 被占用**：同时开两个进程写同一个库一般没问题（WAL），
   但如果把库放在网盘同步目录里，锁会出问题。
6. **`.pyclaw` 被误删**：记忆和会话都在里面，删了就没了。定期备份。
7. **`max_steps` 太小**：复杂任务会「话说到一半停下」，先调到 24。
8. **把 token 贴进截图**：Gateway URL 带 token，分享前先删。

## 12. 四周计划（可选）

| 周 | 目标 | 产出 |
|---|---|---|
| 第 1 周 | 跑通 + 读懂 loop/prompt/context | 能画出请求时序图；改一次人格 |
| 第 2 周 | 读懂 tools/policy/provider | 新增 1 个工具 + 1 个技能 |
| 第 3 周 | 读懂 gateway/channels/memory | 写一个自己的渠道或前端小改 |
| 第 4 周 | 选一个 roadmap 方向实现 | 一个可演示的升级（见 [08](08-roadmap.md)） |

完成第 4 周后，你已经有能力去读 OpenClaw 的 TypeScript 源码了——
概念是同一套，剩下的只是语言与工程规模。

下一站：[08 迭代路线](08-roadmap.md)。
