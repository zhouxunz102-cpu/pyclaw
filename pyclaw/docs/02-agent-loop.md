# 02 · Agent Loop 逐段拆解

> 对应代码：`pyclaw/agent/loop.py`（约 430 行）。
> 这篇按执行顺序讲，每段都给出「为什么这样写」和「不这样写会怎样」。

## 0. 先看伪代码

```python
def run(session_key, text):
    append(session_key, user(text))
    for step in range(max_steps):
        messages = build_context(session_key)        # 系统提示 + 裁剪后的历史
        resp = provider.complete(messages, tools)    # 调模型
        if resp.tool_calls:
            append(session_key, assistant(resp.content, resp.tool_calls))
            for call in resp.tool_calls:
                result = execute(call)               # 策略 → 审批 → 执行 → 截断
                append(session_key, tool_result(call, result))
            continue
        append(session_key, assistant(resp.content))
        return resp.content
    return "达到最大步数，停止"
```

整个 agent 的本质就这些。剩下的代码都在处理**意外**：
模型不调工具、调了不存在的工具、工具报错、用户中断、上下文超长、模型死循环。

## 1. 入口：`Agent.run()`

```python
lock = self._session_lock(session_key)
if not lock.acquire(timeout=300):
    return RunResult(error="会话正忙")
```

**为什么加锁？** 同一会话可能同时收到两条消息（网页双击发送、Telegram 补发）。
不加锁会出现：两条 user 消息交错写入，`assistant(tool_calls)` 与 `tool` 结果错位，
下一轮 API 直接 400。锁的粒度是「会话」，不同会话可以并行。

```python
self.sessions.append(session_key, Message.user(text, channel=channel))
```

先落库再调模型。好处：即使模型调用失败，用户的提问也在历史里，可以直接重试；
坏处：一条永远得不到回答的消息会留在历史里（可接受）。

```python
try:
    result = self._loop(...)
except ProviderError as exc:
    result.error = str(exc)       # 认证/网络/模型名错误：给用户看
except Exception as exc:
    result.error = f"{type(exc).__name__}: {exc}"   # 兜底，绝不让 Gateway 线程挂掉
finally:
    self._finalize(...)           # 标题、touch、run.end 事件
    lock.release()
```

## 2. 组装上下文：`build_context()`

```
history = sessions.load_messages(key, limit=max_history*2)
trimmed = trim_messages(history, max_messages, max_tokens)
recall  = memory.search(用户这句话, k=5)
system  = build_system_prompt(..., omitted_messages=trimmed.omitted)
messages = [system] + trimmed.messages
```

三个细节：

1. **为什么先读 `max_history*2` 条？**
   要给裁剪算法留余量，才能准确统计「省略了多少条」，并让模型知道
   「更早的 N 条已省略」——否则它会以为对话刚开始，重复问已经回答过的问题。

2. **为什么记忆召回用「用户这句话」而不是整段历史？**
   召回是为了回答当前问题，用整段历史会把无关记忆带进来，浪费 token。

3. **为什么 system prompt 每次重建？**
   时间、会话、记忆都会变。但稳定部分（人格、规则、技能索引）放在前面，
   便于服务端的 prefix cache 命中。不要学某些实现把时间戳放最前面。

裁剪算法见 `agent/context.py`，核心约束：**按用户轮次整块裁剪**。
如果从中间切，可能留下一条 `role=tool` 却没有对应的 `assistant(tool_calls)`，
OpenAI 会返回 400 `messages with role 'tool' must be a response to a preceding message with 'tool_calls'`。

## 3. 调模型

```python
response = self.provider.complete(
    window.messages,
    tools=self.registry.specs(),
    on_delta=on_delta if (stream and provider.supports_stream) else None,
    abort=abort,
)
```

- `tools` 是 JSON Schema 数组，模型据此决定调什么。没有工具时传 `None`。
- `on_delta` 只用于 UI 展示，**不落库**；最终完整文本在 `response.content` 里。
  这一点很重要：如果边流式边落库，中断时会留下半句话。
- `usage` 有就用真实值覆盖估算值（`prompt_tokens`），没有就保留估算。

## 4. 工具分支

```python
if response.tool_calls:
    assistant = Message.assistant(response.content, response.tool_calls)
    self.sessions.append(session_key, assistant)
    for call in response.tool_calls:
        ... 重复检测 ...
        result = self.registry.execute(call, tool_ctx)
        self.sessions.append(session_key, Message.tool_result(call, result.content))
    continue
```

### 4.1 为什么 assistant 消息必须先落库？

因为 `tool` 消息要用 `tool_call_id` 指回它。顺序必须是：

```
assistant { tool_calls: [{id: "call_1", ...}] }
tool      { tool_call_id: "call_1", content: "..." }
```

反过来写，或者只写工具结果，下一次请求就会被服务端拒绝。

### 4.2 并行工具调用怎么处理？

当前是**串行**执行 `response.tool_calls`。原因：
- 审批需要一条条确认；
- 文件修改有顺序依赖（先写后读）；
- 教学版优先「可预测」。

想并行（OpenClaw 支持）就改成 `ThreadPoolExecutor`，但要注意：
写入类工具可能冲突，审批弹窗会交错。roadmap 里列为进阶项。

### 4.3 重复调用检测

```python
signature = f"{call.name}:{json.dumps(call.arguments, sort_keys=True)}"
if 最近 3 次完全相同:
    中断并告诉用户
```

模型陷入「同样的调用、同样的错误」是真实存在的行为（尤其小模型）。
控制手段有三层：
1. `max_steps`（硬上限）；
2. 重复签名检测（本实现）；
3. 工具结果里明确写「不要重复同样的调用」。

## 5. 终止条件

| 条件 | 结果 | 代码 |
|---|---|---|
| 模型不返回 tool_calls | 正常结束，`reply = content` | `return result` |
| 模型返回空 content | 用兜底文案，避免 UI 空白 | `if not reply` |
| 达到 `max_steps` | 明确告知用户「停下了」，不假装完成 | 循环外 |
| 连续 3 次相同调用 | 中断并解释原因 | 循环内 |
| `abort` 被设置 | `aborted=True`，回复「已取消」 | 每轮/每工具前 |
| Provider 抛错 | `error` 字段，不写 assistant 消息 | `run()` 的 except |

**没有「模型说完成就完成」的判断**。agent 的完成标准由提示词约束
（`AGENTS.md` 里的「声称完成前必须有验证动作」），不是代码能强制的。
这是当前所有 agent 的共同局限，也是 roadmap 里「自动验收」的方向。

## 6. 事件：让 UI 与插件看见过程

`Agent._emit()` 同时发往两处：
- `EventBus`：日志、hook、`/api/events`；
- `on_event` 回调：Gateway 直接写 SSE、CLI 直接打印。

事件表：

| 事件 | 触发点 | 前端用途 |
|---|---|---|
| `run.start` / `run.end` | 一轮开始/结束 | loading 状态、耗时 |
| `message.in` | 用户消息落库后 | 日志 |
| `llm.start` / `llm.end` | 模型调用前后 | 步数、token |
| `message.delta` | 流式文本片段 | 打字机效果 |
| `tool.before` / `tool.after` | 工具执行前后 | 工具卡片 |
| `tool.result` | 结果落库后 | 调试 |
| `policy.denied` | 策略拒绝 | 红色提示 |
| `memory.write` | 写入记忆 | 侧栏提示 |
| `subagent.start` / `subagent.end` | 子代理 | 嵌套展示 |
| `error` | 各类错误 | 错误卡片 |

设计原则：**事件只带摘要**（`preview` 200 字、`args` 截断），
完整内容在数据库里。否则一条读大文件的事件就能把日志和 SSE 撑爆。

## 7. 子代理：`spawn_subagent()`

```
主 agent ──subagent(task)──► 新 session: agent:main:sub-xxxx
                               │  独立上下文，看不到主对话
                               │  工具集去掉 subagent（防递归）
                               └─► 只返回最终结论文本
```

为什么值得单独做一个工具：
- 调研 5 个网页的全文不该进主上下文；
- 子任务的失败不应污染主对话；
- 子会话可审计（`pyclaw sessions` 能看到）。

实现上的简化：同步等待、最多两层、不共享记忆写入。
真实系统应该异步 + 可取消 + announce 回投（OpenClaw 的 sub-agent 有这些）。

## 8. 如何调试这个循环

### 8.1 把真实发给模型的消息打出来

在 `build_context()` 返回前加：

```python
import json
print(json.dumps([m.to_api() for m in messages], ensure_ascii=False, indent=2))
```

或者不改代码，用 hook（`<home>/hooks/dump_prompt.py`）：

```python
def register(bus, ctx):
    def on_llm(event):
        if event.type == "llm.start":
            pass  # 这里拿不到完整 messages，事件只带条数
    bus.on("llm.start", on_llm)
```

要看完整内容，还是临时加 print 最快。

### 8.2 用 mock 模型复现

```python
from pyclaw.llm.mock import MockProvider
agent.provider = MockProvider()
```

mock 的行为是确定的：`列出` → `list_dir`、`读一下 X` → `read_file`、
`搜索 X` → `web_search`、`记住 X` → `memory_write`、`几点` → `exec`。
用它验证「循环是否正常」比接真模型快 100 倍。

### 8.3 把步数调成 1

```json
{"agent": {"max_steps": 1}}
```

可以观察「只调一次模型、不执行工具」时的行为，确认终止逻辑。

### 8.4 看数据库

```powershell
python -c "import sqlite3,json; c=sqlite3.connect('.pyclaw/state.db'); [print(r) for r in c.execute('select seq,role,substr(payload,1,120) from messages order by id desc limit 10')]"
```

比翻日志直观：每条消息的 `role` 与 `payload` 就是模型看到的全部。

## 9. 常见错误与修复

| 现象 | 原因 | 修复 |
|---|---|---|
| 400 `tool` 消息没有对应 `tool_calls` | 裁剪从中间切了 | 用 `trim_messages` 的整轮裁剪 |
| 400 `content` 为 null | assistant 消息没带 content 字段 | `to_api()` 里显式给 `None` |
| 工具调了但模型假装没调 | 没把 tool 消息加入下一次请求 | 检查 `append` 与 `continue` |
| 无限循环 | 工具一直失败且模型不改参数 | `max_steps` + 重复检测 + 错误提示 |
| 回复被截断 | `max_tokens` 太小 | 调大，或让模型分段输出 |
| 中文乱码 | 终端编码不是 UTF-8 | CLI 已处理；HTTP 客户端要按 UTF-8 编码 body |

## 10. 练习题

1. 把工具执行改成并行（`concurrent.futures`），处理「写文件冲突」。
2. 增加一个 `ask_user` 工具：执行到一半停下来问用户，收到回答后继续。
3. 给 loop 加「预算」：超过 N 个 token 就强制总结并结束。
4. 实现「模型说完成但没验证」的检测：要求最后一步必须调用过某个工具。
5. 把 `max_steps` 的兜底改成「先让模型总结已有进展，再结束」。

下一站：[03 工具与安全](03-tools-and-policy.md)。
