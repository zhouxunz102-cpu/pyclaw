# 01 · 架构总览

> 读完这篇，你应该能回答：一个请求从进来到出去，经过了哪些对象？每个对象为什么存在？
> 如果只能读一个文件，读 `pyclaw/runtime.py`——它把下面所有部件接在一起。

## 1. 设计目标与取舍

| 目标 | 做法 | 代价 |
|---|---|---|
| 零安装即可运行 | 只用标准库（urllib / sqlite3 / http.server / threading） | 没有 aiohttp/FastAPI 的性能与生态 |
| 每个环节都可见 | 手写 HTTP、SSE、工具循环、cron 解析 | 代码量比调库多，但都是可读的 |
| 默认安全 | 路径沙箱 + 命令白名单 + 无人值守拒绝 | 第一次用会觉得「怎么老被拒」 |
| 方便替换 | Provider / Tool / Channel 都是抽象类 | 多一层间接，需要读懂接口 |

**不追求**：高并发、分布式、多租户、完整 OpenClaw 功能对齐。

## 2. 分层图

```
┌──────────────────────────── 入口层 ────────────────────────────┐
│  CLI (cli.py)        WebChat (gateway/webchat.py)   Telegram    │
│      │                       │  HTTP/SSE               │        │
└──────┼───────────────────────┼─────────────────────────┼────────┘
       │                       ▼                         │
       │            ┌─────────────────────┐              │
       │            │ Gateway (server.py) │◄─────────────┘
       │            │ 路由/鉴权/SSE        │
       │            └──────────┬──────────┘
       ▼                       ▼
┌────────────────────── Runtime (runtime.py) ─────────────────────┐
│  装配：Config / Bus / Policy / Approvals / Stores / Agent        │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
┌──────────────────────── Agent (agent/loop.py) ──────────────────┐
│  run(session, text):                                            │
│    build_context() ─► provider.complete() ─► tool loop ─► reply  │
└───────┬──────────────────────┬───────────────────────┬──────────┘
        ▼                      ▼                       ▼
┌───────────────┐   ┌────────────────────┐   ┌──────────────────┐
│ prompt.py     │   │ llm/               │   │ tools/           │
│ context.py    │   │ openai_compat.py   │   │ registry+20 tools│
│               │   │ mock.py            │   │ security/policy  │
└───────┬───────┘   └────────────────────┘   └────────┬─────────┘
        │                                             │
        ▼                                             ▼
┌─────────────────────────── 数据层 ───────────────────────────────┐
│ SessionStore (SQLite)  MemoryStore (SQLite + MEMORY.md)          │
│ CronScheduler (SQLite)  workspace/ (Markdown + 用户文件)          │
└──────────────────────────────────────────────────────────────────┘
```

## 3. 模块职责

| 模块 | 职责 | 不负责 |
|---|---|---|
| `cli.py` | 参数解析、终端渲染、审批交互 | 业务逻辑 |
| `gateway/server.py` | HTTP 路由、鉴权、SSE 编码 | 对话逻辑 |
| `gateway/webchat.py` | 单页 UI（纯 HTML/CSS/JS） | 状态持久化 |
| `runtime.py` | 构造并持有所有部件、生命周期 | 具体行为 |
| `agent/loop.py` | 工具循环、事件、错误兜底 | 模型协议细节、路径安全 |
| `agent/prompt.py` | 拼系统提示词（纯函数） | IO |
| `agent/context.py` | 裁剪历史、保持 tool 配对 | 召回策略 |
| `agent/session.py` | 消息持久化、搜索 | 上下文策略 |
| `llm/*` | 协议、流式解析、重试 | 业务语义 |
| `tools/*` | 单个能力的实现 | 审批、截断（由管线统一） |
| `security/*` | 能不能做、要不要问人 | 具体怎么做 |
| `memory/store.py` | 长期事实的存取与检索 | 何时记（由模型决定） |
| `skills/loader.py` | 解析 SKILL.md、生成索引 | 执行技能（技能是说明书） |
| `orders/` | 物流意图、状态映射、演示数据 | 登录淘宝、代确认收货 |
| `automation/cron.py` | 调度与持久化 | 被调度的任务内容 |
| `events.py` / `hooks.py` | 事件广播、插件加载 | 业务逻辑 |

## 4. 一次对话的时序

```
CLI/HTTP          Agent              Store            Provider        Tool/Policy
   │                │                  │                 │                │
   │ run(text)      │                  │                 │                │
   ├───────────────►│ ensure_session   │                 │                │
   │                ├─────────────────►│                 │                │
   │                │ append(user)     │                 │                │
   │                ├─────────────────►│                 │                │
   │                │ build_context    │                 │                │
   │                ├─────────────────►│ load_history    │                │
   │                │                  │                 │                │
   │                │ complete(msgs)   │                 │                │
   │                ├──────────────────┼────────────────►│                │
   │                │◄─────────────────┼─────────────────┤ tool_calls     │
   │                │ append(assistant)│                 │                │
   │                ├─────────────────►│                 │                │
   │                │ execute(tool)    │                 │                │
   │                ├──────────────────┼─────────────────┼───────────────►│
   │                │                  │                 │   policy check │
   │                │                  │                 │   approval?    │
   │                │◄─────────────────┼─────────────────┼────────────────┤
   │                │ append(tool)     │                 │                │
   │                ├─────────────────►│                 │                │
   │                │  （循环，直到无 tool_calls）        │                │
   │                │ append(reply)    │                 │                │
   │◄───────────────┤                  │                 │                │
```

关键点：**工具结果也是消息**。模型下一轮看到的不是「工具返回值」这个特殊结构，
而是一条 `role=tool` 的消息——这就是为什么 agent 能「看到」自己刚才做了什么。

## 5. 存储布局

| 路径 | 内容 | 谁写 |
|---|---|---|
| `<home>/config.json` | 用户配置 | `onboard` / 你 |
| `<home>/state.db` | `sessions` `messages` `memory` `cron_jobs` | 运行时 |
| `<home>/workspace/*.md` | 人格、规程、记忆 | `onboard` / agent / 你 |
| `<home>/workspace/skills/*/SKILL.md` | 技能 | 你 / agent |
| `<home>/workspace/` 其它文件 | agent 的产出 | agent |
| `<home>/logs/pyclaw.log` | 运行日志 | 运行时 |
| `<home>/logs/events.log` | 示例 hook 写的事件 | hook |
| `<home>/hooks/*.py` | 插件 | 你 |

SQLite 使用 WAL 模式：读不阻塞写，多个连接可并发。每次操作新开连接
（`SessionStore._conn`），因为连接不能跨线程共享；对个人助手负载完全足够。

## 6. 配置优先级

```
代码内 DEFAULT_CONFIG
   └─► <home>/config.json          （深合并）
        └─► 环境变量 PYCLAW_*      （只覆盖 provider/model/port/security 等少数项）
             └─► CLI 参数 --provider/--model
```

密钥**永远不写进 config**，只写环境变量名（`api_key_env`）；`doctor` 与 `/api/config`
输出时都会打码。

## 7. 与 OpenClaw 的概念映射

| OpenClaw 概念 | PyClaw 对应 | 说明 |
|---|---|---|
| Gateway（控制面，WebSocket/HTTP） | `gateway/server.py`（HTTP + SSE） | 简化：无 WS、无多节点 |
| Agent loop | `agent/loop.py` | 同样是「模型↔工具」循环 |
| Sessions（含 main session） | `SessionStore` + `agent:<id>:<name>` | 简化：无会话附件/克隆 |
| Workspace 人格文件（SOUL/IDENTITY/USER/AGENTS） | `bootstrap.py` 生成，`prompt.py` 拼接 | 语义一致 |
| Memory（Markdown + 检索） | `MEMORY.md` + SQLite 检索 | 简化：关键词而非向量 |
| Skills（`SKILL.md` + 渐进披露） | `skills/loader.py` + `skill_read` | 语义一致 |
| Tools（exec/read/write/web…） | `tools/*` | 子集 |
| Exec approvals / permission modes | `security/policy.py` + `approvals.py` | 三种模式 + 审批 |
| Channels（WhatsApp/Telegram/…） | `channels/` + Gateway WebChat | 只实现了 Telegram 示例 |
| Automations（cron/webhook） | `automation/cron.py` | 只有 cron，无 webhook |
| Sub-agents | `Agent.spawn_subagent()` | 同步、两层、只回结论 |
| Plugins / hooks | `events.py` + `hooks.py` | 文件级 hook，无 manifest |
| ClawHub 技能市场 | 无 | 技能格式兼容，可手动拷贝 |

> OpenClaw 仍在快速演进，以上是**概念层面**的对照，不是 API 对照。
> 以官方文档 <https://docs.openclaw.ai> 为准。

## 8. 三个关键设计决策

### 8.1 为什么用线程而不是 asyncio？

模型调用和工具执行都是阻塞 IO。用 `ThreadingHTTPServer + 每会话一把锁`：
- 调用栈线性，`pdb` 单步调试不会掉进事件循环；
- 一个请求一个线程，出问题容易定位；
- 代价：并发上限低，取消要显式传 `threading.Event`。

升级路径见 roadmap 第 1 条：把 `complete()` / `execute()` 改成 `async def`，
`Gateway` 换成 aiohttp，其余结构不变——这正是把「流程」和「IO」分开写的好处。

### 8.2 为什么自己写 HTTP/SSE？

`http.server` 的 API 很薄，正好让你看清：
- HTTP/1.1 需要 `Content-Length` 或 `Connection: close`；
- SSE 就是 `event:` + `data:` + 空行；
- 流式响应的关键只是「写完就 flush」。

换成 FastAPI 只需 30 行，但你就少了一次理解协议的机会。

### 8.3 为什么工具错误不抛异常？

工具失败（路径越界、命令被拒、正则写错）是**正常情况**，应该让模型看到并修正。
所以 `ToolRegistry.execute()` 把所有异常转成 `ToolResult.error(...)`，
再变成 `role=tool` 的消息。只有进程级错误（Provider 认证失败、磁盘满）才向上抛。

## 9. 扩展点清单

| 想改什么 | 改哪里 |
|---|---|
| 换模型/加 provider | `llm/` + 配置 `providers` |
| 加工具 | 继承 `Tool`，在 `tools/__init__.py` 注册 |
| 加渠道 | 继承 `Channel`，在 `cli.py:cmd_run` 启动 |
| 改人格 | `workspace/*.md` |
| 加技能 | `workspace/skills/<n>/SKILL.md` |
| 加事件处理 | `<home>/hooks/*.py` 的 `register(bus, ctx)` |
| 改安全策略 | `config.json` 的 `security` + `security/policy.py` |
| 改上下文策略 | `agent/context.py` |
| 加接口 | `gateway/server.py` 的 `_route` |

读完这篇，建议按 [07 学习路径](07-learning-path.md) 的顺序动手。
