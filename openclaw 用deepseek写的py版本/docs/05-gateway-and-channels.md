# 05 · Gateway 与渠道

> 对应代码：`pyclaw/gateway/server.py`、`pyclaw/gateway/webchat.py`、
> `pyclaw/channels/`。对应 OpenClaw 的 Gateway + Channels。

## 1. 为什么需要 Gateway

如果 agent 只服务终端，`cli.py` 里一个 `while True: input()` 就够了。
但真实的个人助手要同时服务：

- 网页（流式显示、会话切换）；
- 手机上的 Telegram；
- 定时任务（没有「用户」触发）；
- 你写脚本调 API。

这些入口共享同一份会话、记忆、工具、策略。于是需要一个**常驻进程**持有它们，
对外暴露统一的接口——这就是 Gateway。OpenClaw 的 Gateway 还是控制面
（管通道、配置、插件生命周期），本项目只实现最核心的「请求路由 + 流式」。

## 2. 路由与实现

```python
def _route(self, method, segments, query):
    if method == "GET" and path == "/":            return self._html(WEBCHAT_HTML)
    if method == "GET" and path == "/api/status":  return self._json(rt.status())
    ...
```

用 `http.server.ThreadingHTTPServer`，一个请求一个线程。路由是手写的 `if` 链，
因为它只有十几条，比引入框架更直观（也方便你加接口时直接读）。

### 2.1 请求体解析

```python
length = int(self.headers.get("Content-Length") or 0)
if length > MAX_BODY_BYTES: raise ValueError("请求体过大")
data = json.loads(self.rfile.read(length).decode("utf-8", "replace"))
```

三个细节：
- 必须先读 `Content-Length` 再读 body，HTTP/1.1 没有「读到 EOF」的约定；
- 限制大小，防止一个坏客户端把内存打满；
- 用 UTF-8 解码。中文乱码 90% 是客户端按错误编码发的（PowerShell 的
  `Invoke-RestMethod` 就容易把中文变成 `??????`，用 curl 或 Python 客户端验证）。

### 2.2 鉴权

```python
token = config.gateway.token
if not token:
    return client in ("127.0.0.1", "::1")     # 没配 token：只允许本机
supplied = Authorization: Bearer xxx 或 ?token=xxx
return hmac.compare_digest(supplied, token)
```

为什么允许 `?token=`？
浏览器的 `EventSource` 不能加自定义 header，SSE 只能把 token 放 query。
代价是 token 可能出现在访问日志里——所以本项目默认只监听回环地址，
并且 `Cache-Control: no-store`。

为什么用 `hmac.compare_digest`？
防止计时侧信道（虽然对本场景意义不大，但这是好习惯）。

## 3. 流式对话：SSE 协议

`POST /api/chat/stream` 返回 `text/event-stream`，每个事件是：

```
event: message.delta
data: {"session":"agent:main:web","text":"好的，我"}

```

（注意最后有一个空行，作为事件分隔符。）

一次完整对话的事件顺序：

```
event: stream.open      {"session": ..., "version": "0.1.0"}
event: run.start        {"channel": "webchat", "chars": 6}
event: message.in       {"text": "列出当前目录"}
event: llm.start        {"step": 1, "messages": 2}
event: message.delta    {"text": "好的，我来处理。"}
event: llm.end          {"step": 1, "tool_calls": 1}
event: tool.before      {"tool": "list_dir", "args": {"path": "."}}
event: tool.after       {"tool": "list_dir", "ok": true, "duration_ms": 3.2}
event: llm.start        {"step": 2, "messages": 4}
event: message.delta    {"text": "我调用了工具 `list_dir`…"}
...
event: done             {"reply": "…", "steps": 2, "tool_calls": 1, "duration_sec": 0.08}
```

`lookup_orders` / `get_shipment_status` 的 `tool.after` 会多带 `display: "shipments"` 和 `cards`（完整物流 JSON）。WebChat 据此画物流卡片，而不是把 JSON 当普通工具文本。登录或确认收货则是 `display: "gate"`。见 [09 订单与物流](09-orders-and-tracking.md)。

服务端实现的关键只有三行：

```python
def emit(event):
    self.wfile.write(event.to_sse().encode("utf-8"))
    self.wfile.flush()          # ← 不 flush 就攒在缓冲区里，前端看不到「流」
```

以及断线处理：

```python
try:
    emit(...)
except (OSError, ValueError):
    abort.set()                 # 客户端关了页面 → 通知 agent 中断，省 token
```

### 3.1 为什么不用 WebSocket

SSE 是单向的（服务器→浏览器），但对话请求本身可以用普通 POST。
对「发一条、流式回一条」的场景，SSE 更简单：不需要握手、不需要心跳协议、
nginx 默认支持。代价是「服务器主动推送」（比如审批请求、cron 通知）需要另开
`/api/events`。真正需要双向实时（如协同编辑）时再上 WS。

## 4. WebChat 前端如何消费

`webchat.py` 是一个纯 HTML 文件（约 400 行，含 CSS/JS），零构建、零 CDN。
核心逻辑只有 40 行：

```js
const res = await fetch("/api/chat/stream", {
  method: "POST",
  headers: HEADERS,
  body: JSON.stringify({ session, message }),
});
const reader = res.body.getReader();
const decoder = new TextDecoder();
let buffer = "";
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  let idx;
  while ((idx = buffer.indexOf("\n\n")) >= 0) {
    handleSSE(buffer.slice(0, idx));   // 一个完整事件
    buffer = buffer.slice(idx + 2);
  }
}
```

`handleSSE` 把 `event:` / `data:` 分开，按类型处理：
`message.delta` 追加到当前气泡并重新渲染 Markdown；
`tool.before` 插入一张工具卡片；`done` 收尾并显示步数/耗时。

### 4.1 前端渲染的注意点

- **必须转义 HTML**（`esc()`），否则模型输出 `<script>` 就是 XSS；
- Markdown 只支持子集（代码块、行内代码、粗体、链接），够用且安全；
- 代码块用占位符替换，避免被后续的行内规则破坏；
- 自动滚动到底部，但用户往上翻时不要强制（本实现简化了，始终滚到底）。

## 5. 事件流 `/api/events`

它是**全局**事件流：所有会话的 `tool.before`、`run.end` 都会推过来。
适合做「实时活动面板」或调试。实现用一个有界队列：

```python
q = queue.Queue(maxsize=500)
unsub = bus.on("*", lambda e: q.put_nowait(e) if not q.full() else None)
```

队列满就丢事件，**绝不阻塞 agent**。这是可观测性的通用原则：
监控不能让被监控的系统变慢。

## 6. 加一个新渠道（以 Discord 为例）

`channels/base.py` 只要求两个方法：

```python
class Channel(abc.ABC):
    def start(self, handler: MessageHandler) -> None: ...
    def stop(self) -> None: ...
```

`handler(text, session_key, meta) -> reply`。

Discord 的骨架（伪代码，思路与 Telegram 完全一致）：

```python
class DiscordChannel(Channel):
    name = "discord"

    def __init__(self, token, agent_id="main"):
        self.token = token
        self.agent_id = agent_id
        self._stop = threading.Event()

    def start(self, handler):
        self._ws = websocket.connect(DISCORD_GATEWAY_URL)   # 需要 websockets 库
        self._thread = threading.Thread(target=self._loop, args=(handler,), daemon=True)
        self._thread.start()

    def _loop(self, handler):
        while not self._stop.is_set():
            event = self._recv()
            if event["t"] != "MESSAGE_CREATE":
                continue
            text = event["d"]["content"].strip()
            channel_id = event["d"]["channel_id"]
            session = f"agent:{self.agent_id}:dc-{channel_id}"
            reply = handler(text, session, {"channel": "discord"})
            self._api("POST", f"/channels/{channel_id}/messages", {"content": reply[:2000]})
```

接线（`cli.py:cmd_run`）：

```python
if cfg.get("channels.discord.enabled"):
    DiscordChannel(os.environ["DISCORD_BOT_TOKEN"]).start(handler)
```

要点：
1. **会话隔离**：一个群/私聊一个 session，否则上下文会串；
2. **白名单**：`allow_from` 必填，否则任何人都能让你的 agent 跑命令；
3. **长度切分**：平台都有消息长度上限（Telegram 4096、Discord 2000）；
4. **幂等**：断线重连可能重发，用消息 id 去重；
5. **别在轮询线程里跑长任务**：本项目的 Telegram 是串行处理，慢任务会顶住后续消息
   （roadmap 里列为改进项）。

## 7. Telegram 配置（可跑通的最小步骤）

1. 在 Telegram 里找 `@BotFather`，`/newbot`，拿到 token；
2. 设置环境变量：`setx TELEGRAM_BOT_TOKEN "123:ABC"`（重开终端）；
3. 改配置：

```json
{
  "channels": {
    "telegram": {
      "enabled": true,
      "token_env": "TELEGRAM_BOT_TOKEN",
      "allow_from": ["你的 Telegram 数字 id"]
    }
  }
}
```

4. `python -m pyclaw run --home .pyclaw`；
5. 给 bot 发消息。

`allow_from` 留空表示「任何人可用」——**不要**在公网暴露的机器上这么配。
你的数字 id 可以问 `@userinfobot`。

## 8. 部署注意事项

| 事项 | 建议 |
|---|---|
| 监听地址 | 默认 `127.0.0.1`；要局域网访问改 `0.0.0.0` 并**必须**设 token |
| HTTPS | 用 Caddy/Nginx 反代；SSE 要关 buffering（`proxy_buffering off`） |
| 进程管理 | Windows 用 `nssm`/计划任务；Linux 用 systemd |
| 数据备份 | 备份 `<home>/state.db` 与 `workspace/`（含 MEMORY.md） |
| 升级 | 代码更新后重启进程；SQLite schema 用 `CREATE TABLE IF NOT EXISTS`，无需迁移 |
| 日志 | `<home>/logs/pyclaw.log`；建议接入轮转（防止无限增长） |

## 9. 当前实现的已知局限

1. **一请求一线程**：并发高时线程爆炸（个人使用无压力）；
2. **没有 WebSocket**：主动推送要走 `/api/events`；
3. **SSE 用 `Connection: close`**：每个流一次连接，不能复用（简单可靠）；
4. **单进程**：没有多实例/负载均衡；
5. **无重放**：刷新页面后，流式过程中的内容靠历史接口补齐（本实现会重新拉历史）。

升级方案见 [08 路线图](08-roadmap.md) 的「异步化」「WebSocket」。

## 10. 练习

1. 加 `GET /api/sessions/<key>/export` 返回 JSONL 附件。
2. 给 WebChat 加「停止生成」按钮：前端 abort fetch，服务端 `abort.set()`。
3. 把 `/api/events` 接进网页侧栏，做一个实时工具日志面板。
4. 实现 Discord 渠道（需要 `websockets` 库，或用 HTTP 轮询近似）。
5. 给 Gateway 加简单的速率限制（每 IP 每分钟 N 次）。

下一站：[06 技能系统](06-skills.md)。
