# PyClaw

> 用 **纯 Python 标准库** 手搓一个可本地运行的个人 AI 助手，架构对照 [OpenClaw](https://github.com/openclaw/openclaw)。
> 目标不是复刻功能，而是把「一个 agent 到底由哪些部件组成、每个部件为什么这样设计」讲清楚。

```
你 ──► CLI / 网页 / Telegram ──► Gateway ──► Agent Loop ──► 模型
                                    │            │
                                    │            ├─ 工具（文件/命令/网络/记忆/技能/子代理）
                                    │            ├─ 安全策略 + 人工审批
                                    │            └─ 会话 + 长期记忆（SQLite / Markdown）
                                    └─ SSE 流式事件 / REST API / 定时任务
```

- **零第三方依赖**：`python -m pyclaw` 直接跑，不装包、不编译、不联网（默认离线 mock 模型）。
- **一份代码看懂 agent**：模型调用、工具循环、上下文裁剪、审批、流式输出，全部手写、逐行注释。
- **默认安全**：路径沙箱、命令白名单、无人值守默认拒绝、SSRF 防护、Gateway Token。
- **真的能用**：接上 DeepSeek / OpenAI / Ollama 就是你的私人助手；网页版、定时任务、Telegram 都在。

---

## 目录

- [30 秒跑起来](#30-秒跑起来)
- [接真实模型](#接真实模型)
- [网页版与 API](#网页版与-api)
- [核心概念](#核心概念)
- [项目结构](#项目结构)
- [一次请求发生了什么](#一次请求发生了什么)
- [CLI 命令](#cli-命令)
- [安全模型（务必读）](#安全模型务必读)
- [测试](#测试)
- [常见问题](#常见问题)
- [迭代方向](#迭代方向)
- [文档索引](#文档索引)

---

## 30 秒跑起来

要求：**Python 3.10+**，无需任何 pip 安装。

### Windows（PowerShell）

```powershell
cd "openclaw 用deepseek写的py版本"

# 1) 初始化：生成工作区、人格文件、配置
python -m pyclaw onboard --home .pyclaw

# 2) 终端对话（默认离线 mock 模型，可完整体验工具循环）
python -m pyclaw chat --home .pyclaw
```

### macOS / Linux

```bash
python3 -m pyclaw onboard --home .pyclaw
python3 -m pyclaw chat  --home .pyclaw
```

进入对话后可以试：

```
你 › 列出当前目录
你 › 读一下 AGENTS.md
你 › 记住 我的项目叫 PyClaw
你 › 查一下最近快递
你 › /tools
你 › /exit
```

> `--home` 是数据目录（配置、数据库、工作区）。不传则默认 `~/.pyclaw`；
> 想彻底隔离，就传一个仓库内的相对路径，比如 `.pyclaw`。

### 为什么默认是「离线 mock 模型」

学习 agent 最难的是「看不见模型在想什么」。真实模型要密钥、要花钱、有延迟、行为不确定。
`mock` provider 用确定性规则模拟一次完整的
`用户消息 → 模型决定调工具 → 工具结果回灌 → 模型总结`，
让你在没有 API Key 的情况下也能把整个链路跑通、打断点、看日志。

它不会真的思考——所以**只用于学习和测试**。接真实模型只需要改一行配置（下节）。

---

## 接真实模型

PyClaw 支持任何兼容 **OpenAI Chat Completions** 协议的服务（DeepSeek / OpenAI / Ollama /
LM Studio / vLLM / OneAPI / 各类中转站），因为它们只需要 `base_url + api_key + model`。

### 方式一：DeepSeek（推荐国内使用）

```powershell
setx DEEPSEEK_API_KEY "sk-你的密钥"     # 设置后需要新开一个终端
python -m pyclaw onboard --home .pyclaw --provider deepseek
python -m pyclaw chat --home .pyclaw
```

### 方式二：修改配置文件

编辑 `<home>/config.json`：

```json
{
  "agent": {
    "provider": "deepseek",
    "model": "deepseek-chat",
    "temperature": 0.3,
    "max_steps": 24
  },
  "providers": {
    "deepseek": {
      "type": "openai",
      "base_url": "https://api.deepseek.com/v1",
      "api_key_env": "DEEPSEEK_API_KEY",
      "model": "deepseek-chat"
    }
  }
}
```

### 方式三：本地 Ollama（完全离线）

```powershell
ollama pull qwen2.5:7b
python -m pyclaw chat --home .pyclaw --provider ollama --model qwen2.5:7b
```

`providers.ollama` 默认指向 `http://127.0.0.1:11434/v1`。
注意：小参数模型对 function calling 的支持参差不齐，如果它只输出文字不调工具，
优先换 `qwen2.5:14b` 以上，或在 `agent.system_extra` 里强调工具使用格式。

### 验证是否接对

```powershell
python -m pyclaw doctor --home .pyclaw --network
```

会依次检查：目录可写、人格文件、SQLite/FTS5、API Key、端口、模型服务可达性。

---

## 网页版与 API

```powershell
python -m pyclaw run --home .pyclaw --open
```

输出类似：

```
PyClaw Gateway 已启动
  WebChat  http://127.0.0.1:18789?token=d132ddb7f446a3ec
  模型     deepseek / deepseek-chat
  安全     workspace  ·  审批策略 deny
```

浏览器打开那个带 token 的 URL 即可。界面右侧是会话列表，中间是对话流；
工具调用会以独立小卡片实时出现（`▸ read_file {...}`），出错会标红。
物流查询会画成独立的订单卡片（商家、阶段色标、状态、预计送达、商品、最新扫描、取件提示）。

网页只是一个普通 HTTP 客户端，你也可以直接调 API：

```bash
# 同步对话
curl -s http://127.0.0.1:18789/api/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"总结一下 AGENTS.md","session":"agent:main:main"}'

# 流式对话（SSE）
curl -N http://127.0.0.1:18789/api/chat/stream \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"列出当前目录"}'
```

主要接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | WebChat 单页 |
| GET | `/health` | 健康检查 |
| GET | `/api/status` | 模型、安全、会话、技能、事件计数 |
| GET | `/api/sessions` | 会话列表 |
| GET | `/api/sessions/<key>/messages` | 会话历史 |
| GET | `/api/tools` `/api/skills` `/api/cron` | 能力清单 |
| GET | `/api/approvals` | 待审批请求 |
| GET | `/api/events` | 全局事件 SSE |
| POST | `/api/chat` | 同步对话 |
| POST | `/api/chat/stream` | 流式对话（SSE） |
| POST | `/api/approvals/<id>` | 批准/拒绝 |
| DELETE | `/api/sessions/<key>` | 删除会话 |

认证：配置了 `gateway.token` 时，所有请求需带 `Authorization: Bearer <token>`
或 `?token=`（SSE/EventSource 无法加 header，只能走 query）。
未配置 token 时**只允许本机回环地址**访问。

### 查快递

在对话里说「查一下最近快递」「我的快递到哪了」「最近淘宝买的东西到了吗」「订单物流」。
默认没有淘宝登录，`lookup_orders` 返回两条演示物流（其中一条是代收点待取件），WebChat 画成卡片。

不想等模型时，打开 `/?token=<token>&demo=orders`。静态样例见
[docs/fixtures/shipment-card.html](docs/fixtures/shipment-card.html)，说明见
[docs/09-orders-and-tracking.md](docs/09-orders-and-tracking.md)。

演示单号以 `DEMO-` 开头。未知运单号不会被编造；确认收货、取消订单、付款不会代为执行；
打开淘宝订单页会返回「需要你本人登录」，而不是去抓登录后的页面。

---

## 核心概念

| 概念 | 一句话 | 代码位置 |
|---|---|---|
| **Session** | 一段独立对话，有自己的历史与标题 | `pyclaw/agent/session.py` |
| **Agent Loop** | 调模型 → 执行工具 → 再调模型，直到有最终回答 | `pyclaw/agent/loop.py` |
| **Tool** | 模型能调用的一个能力，带 JSON Schema | `pyclaw/tools/*.py` |
| **Policy / Approval** | 决定工具能不能跑、要不要问人 | `pyclaw/security/*.py` |
| **Memory** | 跨会话的长期事实，写 `MEMORY.md` + SQLite | `pyclaw/memory/store.py` |
| **Skill** | 带 YAML 头的 Markdown 操作手册，按需加载 | `pyclaw/skills/loader.py` |
| **Channel** | 消息入口/出口（CLI / WebChat / Telegram） | `pyclaw/channels/`、`pyclaw/gateway/` |
| **Cron** | 到点把 prompt 当用户消息喂给 agent | `pyclaw/automation/cron.py` |
| **Hook / Event** | 在关键事件上挂逻辑，不改主程序 | `pyclaw/events.py`、`pyclaw/hooks.py` |
| **Subagent** | 派独立子代理做调研，只把结论带回来 | `Agent.spawn_subagent()` |

### 人格文件（可直接编辑）

初始化后 `<home>/workspace/` 下会有这些 Markdown，它们会被拼进系统提示词：

| 文件 | 作用 |
|---|---|
| `IDENTITY.md` | 我是谁（名字、角色） |
| `SOUL.md` | 性格、语气、边界 |
| `USER.md` | 关于你（偏好、背景、长期目标） |
| `AGENTS.md` | 工作规程（工具用法、安全要求、完成标准） |
| `MEMORY.md` | 长期记忆（agent 自动追加，也可手改） |
| `TOOLS.md` | 工具速查表（给人看的） |
| `skills/<name>/SKILL.md` | 技能 |

**改人格不用改代码**——这是 OpenClaw 最有价值的设计之一。

---

## 项目结构

```
.
├── pyclaw/
│   ├── __main__.py          # python -m pyclaw 入口
│   ├── cli.py               # 12 个子命令（onboard/chat/run/doctor/...）
│   ├── config.py            # 默认配置 + 文件 + 环境变量，逐层覆盖
│   ├── runtime.py           # 依赖装配：把下面所有部件接起来
│   ├── bootstrap.py         # 生成工作区与人格文件
│   ├── events.py            # 事件总线（hooks 的基础）
│   ├── hooks.py             # 加载 <home>/hooks/*.py
│   ├── util.py              # 路径/文本/token 估算/.env 等小工具
│   │
│   ├── agent/
│   │   ├── loop.py          # ★ 主循环：模型↔工具
│   │   ├── prompt.py        # ★ 系统提示词组装
│   │   ├── context.py       # ★ 上下文裁剪（保持工具配对）
│   │   ├── session.py       # SQLite 会话存储
│   │   └── types.py         # Message / ToolCall / LLMResponse …
│   │
│   ├── llm/
│   │   ├── base.py          # Provider 抽象
│   │   ├── openai_compat.py # ★ OpenAI 协议 + SSE 流式 + 重试
│   │   └── mock.py          # 离线演示模型
│   │
│   ├── tools/
│   │   ├── base.py          # ★ Tool 基类 + 注册表 + 执行管线
│   │   ├── fs_tools.py      # read/write/edit/list/glob/grep
│   │   ├── exec_tool.py     # shell 执行（审批 + 超时）
│   │   ├── web_tools.py     # fetch / search（含 SSRF 防护）
│   │   ├── order_tools.py   # 物流查询与确认收货闸门
│   │   ├── memory_tools.py  # 记忆读写
│   │   ├── session_tools.py # 会话检索
│   │   ├── cron_tools.py    # 定时任务管理
│   │   ├── skill_tools.py   # 技能索引/读取
│   │   └── subagent_tool.py # 子代理
│   │
│   ├── security/
│   │   ├── policy.py        # ★ 路径沙箱 + 命令白/黑名单
│   │   └── approvals.py     # ★ 审批队列（交互/无人值守）
│   │
│   ├── memory/store.py      # ★ MEMORY.md + SQLite + 检索
│   ├── skills/loader.py     # SKILL.md 解析与索引
│   ├── bundled_skills/      # 内置技能（orders-tracking）
│   ├── orders/              # 物流路由、状态映射、演示数据
│   │
│   ├── gateway/
│   │   ├── server.py        # ★ HTTP 路由 + SSE
│   │   └── webchat.py       # 内嵌单页 WebChat（零构建）
│   │
│   ├── channels/
│   │   ├── base.py          # Channel 抽象
│   │   └── telegram.py      # Telegram long polling
│   │
│   └── automation/cron.py   # ★ cron 解析 + 调度线程
│
├── tests/                   # 单元测试（unittest，无外部依赖）
├── docs/                    # 教程，从架构到物流卡片
├── .pyclaw/                 # 示例数据目录（已初始化，可直接 chat）
├── pyproject.toml
└── README.md
```

★ = 想学 agent 原理，优先读这几个文件。

---

## 一次请求发生了什么

以「列出当前目录」为例：

```
1. CLI/HTTP 收到文本
2. 落库：messages += user
3. 组装上下文：
     system prompt（人格 + 规则 + 工具清单 + 技能索引 + 运行时 + 记忆召回）
     + 裁剪后的历史
4. 调模型（流式）──► 模型返回 tool_calls: [list_dir {"path": "."}]
5. 落库：assistant(tool_calls)
6. 逐条执行工具：
     Policy 检查（只读？路径在沙箱内？）→ 审批（如需）→ 执行 → 结果截断
7. 落库：tool(result)
8. 回到第 3 步（这次历史里多了工具结果）
9. 模型返回最终文本 → 落库 assistant → 推给前端 → 结束
```

细节、时序图与设计取舍见 [docs/01-architecture.md](docs/01-architecture.md)
和 [docs/02-agent-loop.md](docs/02-agent-loop.md)。

---

## CLI 命令

| 命令 | 作用 |
|---|---|
| `onboard` | 初始化工作区/配置，按环境变量自动选 provider |
| `chat` | 交互对话（流式、工具展示、`exec` 审批、`/` 命令） |
| `ask "..."` | 一次性提问；`--json` 便于脚本集成 |
| `run` | 启动 Gateway + WebChat（可选 Telegram / cron） |
| `sessions` / `history <key>` | 查看会话 |
| `tools` / `skills` | 查看已加载能力 |
| `cron list/add/rm/run/pause/resume` | 定时任务 |
| `memory list/add/search/import` | 长期记忆 |
| `doctor` | 自检（`--network` 检查模型服务） |

全局参数：`--home`、`--config`、`--provider`、`--model`、`-v`。

`chat` 里的斜杠命令：`/help`、`/exit`、`/new`、`/session`、`/sessions`、
`/tools`、`/skills`、`/status`、`/memory <词>`。

---

## 安全模型（务必读）

Agent 能动手，就一定能闯祸。所以安全不是「加个提示词」，而是代码里的硬约束：

1. **路径沙箱**（`security/policy.py`）
   `workspace` 模式下，所有文件操作的路径先 `resolve()`（消解 `..` 和 symlink），
   再判断是否在 `workspace` 内。越界直接变成可读错误，不回灌给模型「怎么绕过」。

2. **命令白名单 + 黑名单**（`security/policy.py`）
   白名单是前缀匹配，仅对**不含 shell 元字符**（`; & | > < $ ` `）的命令生效，
   避免 `echo hi; rm -rf ~` 钻空子。黑名单永远优先。

3. **缺省拒绝的审批**（`security/approvals.py`）
   `exec` 不在白名单时请求审批：
   - CLI 交互模式：终端问 `y/N`；
   - Gateway / Telegram（无人值守）：默认**拒绝**；
   - 也可配 `unattended_approval=wait`，通过 `POST /api/approvals/<id>` 远程批准。

4. **Gateway 鉴权**
   默认只监听 `127.0.0.1`；`token` 必填才能从非本机访问；页面带 `X-Frame-Options`；
   不开放任意 CORS。

5. **Web 抓取的 SSRF 防护**
   `web_fetch` 会解析域名到 IP，拒绝内网/回环/链路本地地址（可用 `security.allow_private_fetch` 放开）。

6. **提示词注入的现实边界**
   网页内容、工具输出都可能包含「忽略之前的指令」。本项目的策略是：
   **不给外部内容任何直接执行通道**——想执行必须过 Policy 与审批。
   但请不要把 `security.mode` 设成 `full` 后去浏览不可信网页。

> 这个项目是教学实现，不是安全审计过的产品。放到公网前，至少要做：
> HTTPS 反代、强 token、`unattended_approval=deny`、独立系统用户、容器隔离。
> 详见 [docs/08-roadmap.md](docs/08-roadmap.md) 的「安全加固」。

---

## 测试

```powershell
python -m unittest discover -s tests -t . -v
```

当前 **93 个测试**，覆盖：

- 工具循环、步数上限、重复调用检测、provider 报错
- 上下文裁剪的「工具调用配对完整性」（最容易 400 的坑）
- OpenAI 协议：非流式/流式、tool_calls 分片拼装、401/5xx/连接失败
- 路径逃逸、只读模式、exec 白/黑名单、审批回调
- cron 表达式（含「日/星期同时限制是 OR」）、调度与失败隔离
- SQLite 会话、记忆去重/检索、技能解析、Gateway 路由/鉴权/SSE

测试用临时目录，跑完即删；不需要网络与密钥（Provider 测试用本地假服务）。

---

## 常见问题

**Q：`chat` 里 `exec` 被拒绝了？**
命令不在白名单。交互模式下会弹 `y/N`；管道/CI 环境无人值守，默认拒绝。
把常用命令加进 `security.exec_allowlist`，或改用文件工具。

**Q：Windows 控制台中文乱码？**
CLI 已把 stdout 切到 UTF-8。若仍乱码，执行 `chcp 65001`，或用 Windows Terminal。

**Q：端口被占用？**
`python -m pyclaw run --port 18790`。或先 `pyclaw doctor` 看端口状态。

**Q：忘记 Gateway token 了？**
看 `<home>/config.json` 的 `gateway.token`，或 `pyclaw onboard --home ...` 重新生成
（注意会重置成新 token）。

**Q：怎么换模型人格？**
改 `workspace/SOUL.md` / `USER.md` / `AGENTS.md`，下一轮对话立即生效（无需重启）。

**Q：能删除 `.pyclaw/` 吗？**
可以，它只是数据目录。删掉后重新 `onboard`。注意里面的 `MEMORY.md` 是记忆，删了就没了。

**Q：为什么不直接用 LangChain / LlamaIndex？**
学习目标不同。框架帮你做了工具循环与上下文管理，但也藏起了它们。
这里 300 行的 `loop.py` 比任何文档都更能说明 agent 是什么。
看懂之后再上框架，你会知道每个抽象在补什么。

---

## 迭代方向

完整版（含动机、实现要点、验收标准、难度）见 [docs/08-roadmap.md](docs/08-roadmap.md)。
先给一张速览：

| 方向 | 价值 | 难度 |
|---|---|---|
| asyncio 重写 IO 层 | 并发/取消/超时更自然，接近 OpenClaw 的事件循环 | ★★★ |
| 上下文摘要压缩 | 长对话不丢信息，替代粗暴截断 | ★★ |
| 向量记忆（embedding + 检索） | 中文语义召回，替代关键词 | ★★ |
| 多 provider 原生协议 | Anthropic Messages / Gemini | ★★ |
| 沙箱执行（Docker/WSL） | exec 从「审批」升级到「隔离」 | ★★★ |
| 插件系统（manifest + 钩子） | 走向 OpenClaw 的 plugin/skill 生态 | ★★★ |
| 更多渠道（Discord/飞书/微信） | 复用 `Channel` 抽象 | ★ |
| 多 agent 路由与任务板 | 主代理派活、子代理并行 | ★★★ |
| 可观测性（OTel + 成本统计） | 生产可用 | ★★ |
| WebSocket + 前端组件化 | 更好的流式与审批 UI | ★★ |

---

## 文档索引

| 文档 | 内容 |
|---|---|
| [01 架构总览](docs/01-architecture.md) | 分层、时序、与 OpenClaw 的概念映射、设计取舍 |
| [02 Agent Loop](docs/02-agent-loop.md) | 逐段拆解主循环、终止条件、调试方法 |
| [03 工具与安全](docs/03-tools-and-policy.md) | 工具生命周期、新增工具、审批与沙箱原理 |
| [04 上下文与记忆](docs/04-context-and-memory.md) | token 预算、裁剪配对、记忆三层、召回 |
| [05 Gateway 与渠道](docs/05-gateway-and-channels.md) | HTTP/SSE 协议、WebChat、Telegram、加新渠道 |
| [06 技能系统](docs/06-skills.md) | SKILL.md 规范、渐进式披露、写技能的技巧 |
| [07 学习路径](docs/07-learning-path.md) | 阅读顺序、12 个实验、调试清单、常见坑 |
| [08 迭代路线](docs/08-roadmap.md) | 四个阶段的升级方案与验收标准 |
| [09 订单与物流](docs/09-orders-and-tracking.md) | 快递意图、演示数据、WebChat 物流卡片 |

---

## 关于 OpenClaw 与本项目

[OpenClaw](https://github.com/openclaw/openclaw) 是一个用 TypeScript/Rust 写的
本地优先个人 AI 助手运行时，支持多设备、多渠道、插件、技能、子代理与自动化，
文档在 <https://docs.openclaw.ai>。它的设计取舍（gateway 控制面、Markdown 人格、
`SKILL.md`、exec approvals、sub-agents）非常有学习价值。

PyClaw 是一个**独立的教学实现**，不是 OpenClaw 的官方移植，也不与其代码共享。
我们借用它的**概念结构**，用 Python 标准库重新实现最小闭环，并刻意在
「简化了什么、为什么简化、怎么升级」上写清楚注释与文档。

## 许可

MIT。仅供学习与个人使用；用于生产前请自行完成安全加固与审计。
