# 08 · 迭代路线（Roadmap）

> 这篇回答「接下来能怎么升级」。每条都给出：**为什么做、怎么做、验收标准、难度、改哪里**。
> 按 A→D 分四档，建议从 A 档挑一条动手。

## 优先级速览

| 档位 | 方向 | 价值 | 难度 | 建议顺序 |
|---|---|---|---|---|
| A 入门 | 上下文摘要压缩 | 长对话质量立刻提升 | ★★ | 1 |
| A | 更多渠道（Discord/飞书） | 复用 Channel，性价比高 | ★ | 2 |
| A | 工具并行执行 | 多工具场景提速 | ★★ | 3 |
| B 进阶 | asyncio 重写 IO 层 | 架构升级，接近 OpenClaw | ★★★ | 4 |
| B | 向量记忆 | 语义召回 | ★★ | 5 |
| B | 多 provider 原生协议 | Anthropic / Gemini | ★★ | 6 |
| B | 可观测性（OTel + 成本） | 知道钱花在哪 | ★★ | 7 |
| B | WebSocket + 前端升级 | 更好的流式与审批 | ★★★ | 8 |
| C 生产 | 沙箱执行 | exec 从审批升级到隔离 | ★★★ | 9 |
| C | 插件系统（manifest） | 走向生态 | ★★★ | 10 |
| C | 多 agent 路由/任务板 | 并行协作 | ★★★★ | 11 |
| C | 安全加固 | 敢放到公网 | ★★★ | 12 |
| D 差异化 | 语音/多模态 | 新交互 | ★★★★ | 13 |
| D | 自学习技能 | agent 自己沉淀流程 | ★★★ | 14 |
| D | 桌面壳/移动端 | 随身助手 | ★★★★ | 15 |

---

# A 档：一天内能做完

## A1. 上下文摘要压缩

**为什么**：现在是硬截断，聊久了会「失忆」。摘要压缩能在同样预算下保留更多信息。

**怎么做**：
1. 在 `agent/context.py` 增加 `summarize(messages, provider) -> str`；
2. `trim_messages` 发现超预算时，把最早 N 轮交给模型：「用 200 字总结这段对话的要点、
   已做决定、未完成事项」；
3. 把摘要作为一条 `system` 消息插在历史最前面（或塞进系统提示词的「历史摘要」段）；
4. 摘要结果缓存到 session meta，避免每轮都重新总结。

```python
# 伪代码
if tokens > budget and len(messages) > 8:
    old, rest = messages[:8], messages[8:]
    summary = provider.complete([...总结 prompt...]).content
    messages = [Message.system(f"[历史摘要] {summary}")] + rest
```

**验收**：连续 30 轮后，模型仍能回答「我们第一轮定的端口是多少」。

**注意**：摘要要保留「决定/数字/未完成项」，不要留寒暄；摘要本身也要计入预算。

## A2. 新渠道：Discord / 飞书 / 企业微信

**为什么**：`Channel` 抽象已经就位，加一个渠道 ≈ 150 行。

**怎么做**：
1. 复制 `channels/telegram.py`，保留 `start/stop/send` 三个方法；
2. 会话 key 用 `agent:<id>:<平台缩写>-<chat_id>`；
3. 白名单（`allow_from`）必须实现；
4. 在 `cli.py:cmd_run` 里按配置启动。

**验收**：从新渠道发消息，能在 `pyclaw sessions` 里看到独立会话，回答能发回。

## A3. 工具并行执行

**为什么**：模型一次返回多个独立工具调用（读 3 个文件）时，串行很慢。

**怎么做**：
1. `agent/loop.py` 里把 `for call in tool_calls` 换成 `ThreadPoolExecutor`；
2. **写操作要串行**：按 `tool.writes` 分组，读并行、写串行；
3. 审批仍然逐条进行（或一次性列出所有待批准项）；
4. 事件要带 `call_id`，否则前端分不清哪个结果属于哪个调用。

**验收**：一次「读 3 个文件并比较」的任务耗时显著下降，且消息顺序仍然正确。

**注意**：`ToolContext` 是共享的，工具不能改它的可变状态。

---

# B 档：一个周末

## B1. asyncio 重写 IO 层

**为什么**：线程模型在并发、取消、超时上都很别扭；OpenClaw 本身就是事件循环架构。

**怎么做**：
1. `LLMProvider.complete` → `async def complete`，用 `aiohttp.ClientSession` 流式读；
2. `Tool.run` → `async def run`；`exec` 用 `asyncio.create_subprocess_shell`；
3. Gateway 换成 `aiohttp.web`（或手写 asyncio HTTP）；
4. `threading.Event` → `asyncio.Event`；
5. SQLite 用 `asyncio.to_thread(...)` 包一层，避免阻塞事件循环。

**验收**：同一会话并发 10 个请求不互相阻塞；取消请求能立刻停止上游调用。

**注意**：这是一次大改，建议先在分支上做，并保留同步版本的测试作为行为基准。

## B2. 向量记忆

**为什么**：中文关键词检索召回率有限（「怎么部署」搜不到「上线流程」）。

**怎么做**：
1. 加 `memory_embeddings(id, vector, model)` 表；
2. 写入时调 embedding API（或本地 `sentence-transformers`）；
3. 检索时算余弦相似度，与关键词结果做 RRF 融合；
4. 注意：引入第三方依赖，建议做成可选 extra（`pip install pyclaw[vector]`）。

**验收**：同义改写的问题能召回正确记忆；无 embedding 服务时自动降级为关键词。

## B3. 多 Provider 原生协议

**为什么**：OpenAI 兼容层覆盖不了 Anthropic Messages、Gemini generateContent 的差异
（system 字段位置、tool 格式、流式事件名）。

**怎么做**：

1. 新建 `llm/anthropic.py`，实现 `LLMProvider`；
2. 在 `_BUILDERS` 注册 `type: "anthropic"`；
3. 把「消息格式转换」抽成独立函数，便于测试。

**验收**：`provider.type=anthropic` 时，工具调用与流式都正常；原有测试全绿。

## B4. 可观测性

**为什么**：你迟早会问「这个月花了多少钱」「哪个工具最慢」。

**怎么做**：
1. 每次 `llm.end` 记录 `usage` 到 SQLite（表 `usage_log`）；
2. `pyclaw stats` 输出：按天/会话/模型的 token 与成本；
3. 可选接 OpenTelemetry：`run` 作为 span，`tool` 作为子 span；
4. 加 Prometheus 指标（请求数、延迟、错误率）。

**验收**：`pyclaw stats --home .pyclaw` 能给出最近 7 天的 token 消耗表。

## B5. WebSocket + 前端升级

**为什么**：SSE 只能单向；审批、cron 通知需要服务器主动推。

**怎么做**：
1. 用 `websockets` 库或手写 RFC6455 帧解析（教学价值高，但费时）；
2. 协议：`{type:"chat", id, session, text}` / `{type:"event", ...}` / `{type:"approve", id}`；
3. 前端换成 React/Vue，工具卡片、审批弹窗组件化。

**验收**：审批请求能实时弹到网页上，点「批准」后 agent 继续执行。

---

# C 档：生产化

## C1. 沙箱执行

**为什么**：审批只能防「误操作」，防不了「恶意代码」。真正的隔离要靠容器/虚拟机。

**怎么做**：
1. `exec` 支持 `sandbox` 配置：`process`（当前）/ `docker` / `wsl`；
2. Docker：`docker run --rm -v <workspace>:/work -w /work --network none <image> sh -c <cmd>`；
3. 限制 CPU/内存/时长；只挂载工作区；
4. 文件工具仍走宿主机路径（或统一进沙箱）。

**验收**：在沙箱模式下 `rm -rf /` 只影响容器；宿主毫发无伤。

## C2. 插件系统

**为什么**：现在的 hook 是「任意 Python 文件」，没有版本、依赖、开关、权限声明。

**怎么做**：
1. 定义 `plugin.json`：`name/version/entry/permissions/contributes`；
2. 加载器校验权限（`fs:write` / `exec` / `network`），不满足就禁用；
3. 支持 `tools` / `channels` / `hooks` 三类贡献；
4. 加 `pyclaw plugin list|enable|disable`。

**验收**：一个声明了 `fs:write` 的插件在 readonly 模式下被拒绝加载。

## C3. 多 Agent 路由与任务板

**为什么**：主代理不该什么都自己干。OpenClaw 有 agent bindings、子代理、任务看板。

**怎么做**：
1. `agents` 配置：每个 agent 有自己的 prompt/工具子集/模型；
2. 路由规则：按渠道、按关键词、按「@某个 agent」；
3. 任务板表：`tasks(id, title, owner, status, deps)`，主代理派活、子代理领取；
4. 子代理完成后回投结论（announce）。

**验收**：一个任务能拆成 3 个子任务并行执行并汇总。

## C4. 安全加固清单

- [ ] 强制 token（长度 ≥ 32 字节随机）
- [ ] HTTPS 反代 + HSTS
- [ ] `unattended_approval=deny`
- [ ] 审计日志（谁在什么时候让 agent 做了什么）
- [ ] 提示词注入防护：外部内容打标签、禁止其触发工具组合
- [ ] 密钥管理：系统钥匙串 / 1Password CLI，不落盘
- [ ] 依赖与镜像的定期更新
- [ ] 备份与恢复演练

---

# D 档：差异化

## D1. 语音与多模态

- 接入 TTS/STT（OpenAI Whisper、Edge TTS）；
- 图片：把截图交给 vision 模型，让 agent「看屏幕」；
- 语音唤醒 + 连续对话，是「个人助手」体验的分水岭。

## D2. 自学习技能

- 任务完成后，让模型把步骤写成 `SKILL.md`；
- 人审后移入正式技能目录；
- 统计技能命中率，淘汰没用的。

## D3. 桌面壳 / 移动端

- Windows 托盘 + 全局快捷键（`pystray` / `keyboard`）；
- 打包：`PyInstaller` 或 `uv`；
- 移动端最省事的做法：PWA + Telegram，而不是写原生 app。

---

# 建议的里程碑

| 里程碑 | 内容 | 判断标准 |
|---|---|---|
| M1 可演示 | 当前代码 + 接入真实模型 | 能完成「查资料→写文件→汇报」 |
| M2 可信 | 摘要压缩 + 审计日志 + 沙箱 | 敢让它连续跑一天 |
| M3 可扩展 | 向量记忆 + 插件 + 多渠道 | 别人能写插件接入 |
| M4 产品化 | 前端 + 打包 + 多 agent | 非技术用户也能用 |

# 不建议现在做的事

- **一上来就重写 asyncio**：先把行为测清楚，否则你会分不清是 bug 还是重构错误。
- **过早引入框架**（LangChain/LlamaIndex）：它们会替你决定工具循环与上下文策略，
  而这正是你想学的部分。
- **追求 OpenClaw 功能对齐**：它的规模是几十万行；你要的是理解，不是数量。
- **在没有审计的情况下开 `full` 模式**：一次提示词注入就可能清空你的目录。

---

## 怎么选第一条

如果你只有一天：**A1 上下文摘要压缩**——改动集中在 `context.py`，效果立刻可见，
而且能顺带理解 token 预算。

如果你想练工程：**B1 asyncio 化**——最能拉开与「玩具项目」的差距。

如果你要给别人用：**C1 沙箱 + C4 安全清单**——先能兜底，再谈功能。

无论选哪条，做完记得：
1. 补测试（本项目所有功能都有对应测试）；
2. 更新文档（尤其是 README 的架构与命令表）；
3. 在 `docs/` 里记下「为什么这么改」，未来的你会感谢现在的你。
