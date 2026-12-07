# 04 · 上下文与记忆

> 对应代码：`pyclaw/agent/context.py`、`pyclaw/agent/prompt.py`、`pyclaw/memory/store.py`。
> 一句话：**上下文窗口是 agent 最稀缺的资源；记忆是把「无限历史」压成「有限事实」的手段。**

## 1. 上下文预算

模型一次能读多少 token 是硬限制（DeepSeek 64K、GPT-4o 128K、本地 7B 常是 8K）。
但「窗口够大」不等于「应该塞满」：

- token 越多，越贵、越慢；
- 无关信息会稀释注意力，回答质量反而下降；
- 超过窗口直接 400，整个请求失败。

本项目的预算（`config.json`）：

```json
{
  "agent": {
    "max_history_messages": 80,
    "max_context_tokens": 24000,
    "tool_output_limit": 12000
  }
}
```

注意 `max_context_tokens` 用的是**估算值**（`util.estimate_tokens`）：
CJK 字符按 1 token、其余按 4 字符 1 token。真实分词因模型而异，
但估算足以做「相对比较」——裁剪只需要判断「大概超没超」。

## 2. 裁剪算法

`trim_messages()` 按顺序做三件事：

```
原始历史（100 条）
   │
   ├─ 1. 只保留最近 max_history_messages 条
   │       → 得到 kept，记录 omitted
   │
   ├─ 2. 对齐安全边界：若 kept 以 role=tool 开头，
   │       向后找到最近的 user 消息作为起点
   │       （找不到就只保留最后一条）
   │
   └─ 3. token 预算：从最早的「整轮」开始丢，
           直到估算 token ≤ max_context_tokens
```

### 2.1 为什么必须「整轮」裁剪

OpenAI 协议要求：

```
assistant { tool_calls: [{id: "call_1"}] }
tool      { tool_call_id: "call_1" }
```

如果裁剪边界落在 `assistant` 与 `tool` 之间，就会剩下一条孤儿 `tool` 消息，
服务端报 400。更隐蔽的情况是：裁剪后第一条是 `assistant(tool_calls)`，
而它的 `user` 问题被删了——模型仍然能回答，但会困惑。

所以算法只允许在 `user` 消息处切分。代价是可能多丢几条，收益是**不会 400**。

### 2.2 被裁掉的内容要让模型知道

`build_system_prompt(omitted_messages=N)` 会在「运行时」一节写：

```
- 注意：更早的 12 条消息因上下文限制已被省略
```

没有这句话，模型会以为对话刚开始，重复问「你想做什么？」。

### 2.3 裁剪的升级方向

| 方案 | 做法 | 收益 | 代价 |
|---|---|---|---|
| 滑动窗口（当前） | 丢最早的 | 简单、零成本 | 丢信息 |
| 摘要压缩 | 让模型把旧对话压成 200 字摘要，替换原文 | 保留要点 | 多一次调用、可能失真 |
| 分层记忆 | 旧对话抽取成「事实」写入 MEMORY，原文进冷存储 | 长期可用 | 实现复杂 |
| RAG | 历史切块 + embedding，按当前问题检索 | 精准 | 需要向量库 |

推荐顺序：先做摘要压缩（改动小、收益大），再做 RAG。

## 3. 系统提示词的组装

`build_system_prompt()` 的顺序是刻意设计的：

```
1. 基础身份与工作方式（代码内置，完全稳定）
2. IDENTITY.md / SOUL.md / USER.md / AGENTS.md（用户文件，少变）
3. 工具清单（名字）
4. 安全边界
5. 技能索引（名字 + 一句话）
6. 运行时：时间、平台、shell、会话、渠道（每轮变）
7. 记忆召回（每轮变）
8. system_extra（用户追加）
```

**稳定内容在前，易变内容在后**——这是为了让服务端的 prefix cache 命中。
如果把「当前时间」放在第一行，每次请求前缀都不同，缓存全部失效，
成本可能翻几倍。

## 4. 记忆的三层结构

```
┌─────────────────────────────────────────────────────┐
│ 1. MEMORY.md（人可读、可手改，真相来源之一）          │
│    - [user] 用户偏好 PowerShell (2026-01-01)         │
│    - [project] 项目用 SQLite 存会话 (2026-01-02)      │
├─────────────────────────────────────────────────────┤
│ 2. SQLite memory 表（结构化 + 检索索引）              │
│    id / kind / text / tags / session_key / created_at│
├─────────────────────────────────────────────────────┤
│ 3. 召回（每轮对话前 top-k 注入 Prompt）               │
└─────────────────────────────────────────────────────┘
```

### 4.1 为什么同时要 Markdown 和数据库？

- Markdown 给你**审计和纠错**：agent 记错了，你直接改；
- 数据库给程序**检索和去重**：`memory_search` 要快、要能按 kind 过滤。

写入路径只有一条：`memory_write` 工具 → `MemoryStore.add()` → 同时写两边。
`pyclaw memory import` 则反向同步：把你手写进 MEMORY.md 的条目导入数据库。

### 4.2 记忆的 kind

| kind | 记什么 | 例子 |
|---|---|---|
| `user` | 用户属性 | 用户叫小林，在杭州 |
| `preference` | 偏好 | 回答要简洁，代码用类型注解 |
| `project` | 项目背景 | 这个仓库是 PyClaw 教学项目 |
| `decision` | 已决定的方案 | 选 SQLite 而不是 Postgres，因为要零依赖 |
| `fact` | 客观事实 | 部署端口 8080 |
| `note` | 其它 | 待确认：下周一讨论 |

kind 不是给模型看的分类学，而是给**检索和人工审计**用的标签。

## 5. 检索：FTS5 / LIKE / 向量

```python
results = memory.search("部署端口", k=5)
```

实现策略（`memory/store.py`）：

1. 把查询按空白/标点切词；
2. 如果 SQLite 编了 FTS5，用 `MATCH` + `bm25()` 排序；
3. **同时**用 `LIKE` 兜底；
4. 合并去重，按分数取前 k。

为什么需要 LIKE 兜底？
FTS5 的 `unicode61` 分词器对中文按「连续字母数字」切，`我们决定用SQLite存会话`
会变成一个 token，搜索 `SQLite` 匹配不到。LIKE 能覆盖子串，代价是全表扫描——
个人记忆几千条完全无压力。

向量检索（roadmap）能解决「语义相近但用词不同」的问题，
但需要 embedding 服务与向量库，是明显的复杂度跃升。先用关键词，够用。

## 6. 召回如何进入 Prompt

```python
recall = memory.search(用户这句话, k=config.memory.recall_k)
system_prompt += "## 长期记忆\n\n" + format_recall(recall)
```

输出形如：

```
## 长期记忆

以下是可能相关的长期记忆（来自 MEMORY.md，仅供参考）：
- [project] 项目用 SQLite 存会话（2026-01-02）
- [fact] 部署端口 8080（2026-01-03）
```

三个设计选择：

1. **只召回，不全量注入**：MEMORY.md 可能很长，全塞进去会挤占对话空间；
2. **标注「仅供参考」**：记忆可能过期，让模型知道需要时可向用户确认；
3. **每轮重算**：用户换话题后，相关记忆也会变。

## 7. 记忆卫生

记忆系统最大的问题不是「记不住」，而是「记太多、记错、记重复」。

| 问题 | 本项目的对策 |
|---|---|
| 重复记同一件事 | `add()` 按 (text, kind) 去重 |
| 记流水账 | 提示词要求「一条记忆只说一件事」，工具限制 500 字 |
| 过期信息 | 带日期；提示词说「记忆可能过期，重要决策要确认」 |
| 隐私 | 记忆落在本地；不要记密钥、身份证号 |
| 膨胀 | `memory list` / `memory delete` / 直接改 MEMORY.md |

更进一步（roadmap）：记忆打分（重要度/新近度/使用次数）、定期合并、
「忘记」机制、按会话隔离记忆。

## 8. 实验：亲眼看到裁剪

```powershell
python -m pyclaw chat --home .pyclaw
```

连续问 30 个问题（可以都是「读一下 SOUL.md」），然后：

```powershell
python -c "import json; from pyclaw.config import Config; from pyclaw.agent.session import SessionStore; from pyclaw.agent.prompt import build_system_prompt; print('ok')"
```

更直接的办法是把 `max_history_messages` 改成 4：

```json
{"agent": {"max_history_messages": 4}}
```

再问一句「我们刚才聊了什么？」——你会看到系统提示词里出现
「更早的 N 条消息已省略」，而模型的回答会变差。这就是裁剪的代价。

然后打开 `--verbose`，在 `build_context` 里临时加一行：

```python
logger.info("context: %d messages, %d tokens, omitted %d",
            len(messages), window.tokens, window.omitted)
```

再观察日志里的变化。

## 9. 练习

1. 实现「摘要压缩」：超过预算时，用模型把最早的 10 轮压成一段摘要，插入历史开头。
2. 给 `memory.search` 加时间衰减（越新权重越高）。
3. 实现 `memory_forget` 工具（按 id 或关键词删除），并加审批。
4. 做一个 `MEMORY.md` 的可视化页面（读文件 + 简单列表即可）。
5. 用 `sqlite3` 的 FTS5 给会话消息也建索引，实现 `/api/search`。

下一站：[05 Gateway 与渠道](05-gateway-and-channels.md)。
