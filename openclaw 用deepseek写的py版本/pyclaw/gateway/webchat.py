"""内嵌的 WebChat 单页界面（零构建、零 npm、零 CDN）。

为什么手写而不上 React？
    教学项目要的是「最小可运行闭环」：一个 HTML 文件，`python -m pyclaw run`
    之后浏览器直接打开就能聊天。它通过两个接口和 Gateway 说话：
        POST /api/chat/stream  → SSE 流式对话
        GET  /api/sessions     → 会话列表
    把这段 JS 读完，你就理解了「流式 agent UI」的全部本质：解析 SSE、拼文本、渲染。

如果你要做一个正式产品，这里的经验可以直接迁到 React/Vue：
    - 事件是 `event: 类型` + `data: JSON`，按类型分发；
    - 文本增量（message.delta）追加到当前气泡；
    - 工具事件（tool.before/after）渲染成独立卡片；
    - 结束事件（done）收尾并解除 loading。
"""

WEBCHAT_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PyClaw</title>
<style>
  :root{
    --bg:#0f1115; --panel:#161a21; --panel2:#1c222b; --line:#252c37;
    --text:#e6e9ef; --muted:#8b95a5; --accent:#6ee7b7; --accent2:#60a5fa;
    --user:#1e293b; --danger:#f87171; --ok:#34d399; --radius:12px;
    --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
  }
  *{box-sizing:border-box}
  html,body{height:100%;margin:0}
  body{background:var(--bg);color:var(--text);
    font-family:system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
    display:flex;overflow:hidden}
  /* 侧边栏 */
  #sidebar{width:260px;flex:0 0 260px;background:var(--panel);border-right:1px solid var(--line);
    display:flex;flex-direction:column;min-height:0}
  #brand{padding:16px 16px 12px;border-bottom:1px solid var(--line)}
  #brand h1{font-size:16px;margin:0;letter-spacing:.3px}
  #brand .sub{font-size:11px;color:var(--muted);margin-top:4px}
  #newChat{margin:12px 16px 6px;padding:9px 12px;border-radius:10px;border:1px solid var(--line);
    background:var(--panel2);color:var(--text);cursor:pointer;font-size:13px}
  #newChat:hover{border-color:var(--accent);color:var(--accent)}
  #sessions{flex:1;overflow:auto;padding:6px 8px 16px}
  .sess{padding:9px 10px;border-radius:9px;cursor:pointer;margin-bottom:2px}
  .sess:hover{background:var(--panel2)}
  .sess.active{background:var(--panel2);box-shadow:inset 2px 0 0 var(--accent)}
  .sess .t{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .sess .m{font-size:11px;color:var(--muted);margin-top:3px}
  #foot{padding:10px 16px;border-top:1px solid var(--line);font-size:11px;color:var(--muted)}
  /* 主区 */
  #main{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
  #topbar{height:52px;flex:0 0 52px;border-bottom:1px solid var(--line);display:flex;
    align-items:center;gap:10px;padding:0 18px;background:var(--panel)}
  #dot{width:8px;height:8px;border-radius:50%;background:var(--muted)}
  #dot.on{background:var(--ok);box-shadow:0 0 8px var(--ok)}
  #topmeta{font-size:12px;color:var(--muted);margin-left:auto;font-family:var(--mono)}
  #messages{flex:1;overflow:auto;padding:22px 8px 8px}
  .wrap{max-width:820px;margin:0 auto}
  .msg{display:flex;gap:10px;margin-bottom:18px;align-items:flex-start}
  .msg .avatar{width:26px;height:26px;border-radius:7px;flex:0 0 26px;display:flex;
    align-items:center;justify-content:center;font-size:12px;font-weight:700;margin-top:2px}
  .user .avatar{background:#243042;color:var(--accent2)}
  .bot .avatar{background:#16302a;color:var(--accent)}
  .bubble{font-size:14.5px;line-height:1.7;min-width:0;flex:1;overflow-wrap:anywhere}
  .bubble p{margin:0 0 8px}
  .bubble p:last-child{margin-bottom:0}
  .bubble pre{background:#0b0e13;border:1px solid var(--line);border-radius:8px;
    padding:11px 13px;overflow:auto;font-family:var(--mono);font-size:12.5px;line-height:1.55}
  .bubble code{font-family:var(--mono);font-size:12.5px;background:#0b0e13;
    border:1px solid var(--line);border-radius:4px;padding:1px 5px}
  .bubble pre code{border:0;background:none;padding:0}
  .bubble a{color:var(--accent2)}
  .bubble ul{margin:4px 0 8px;padding-left:20px}
  .tool{font-family:var(--mono);font-size:11.5px;color:var(--muted);background:#12161d;
    border:1px solid var(--line);border-left:2px solid var(--accent2);border-radius:6px;
    padding:5px 9px;margin:6px 0;white-space:pre-wrap;overflow-wrap:anywhere}
  .tool.err{border-left-color:var(--danger);color:#fca5a5}
  .meta{font-size:11px;color:var(--muted);margin-top:6px}
  /* 物流卡片：沿用深色面板，阶段用色块区分 */
  .ship-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;
    padding:14px 16px 12px;margin:8px 0 12px}
  .ship-top{display:flex;justify-content:space-between;align-items:center;gap:10px}
  .merchant{font-size:13px;font-weight:650;min-width:0}
  .merchant .ord{color:var(--muted);font-weight:500;font-family:var(--mono);font-size:12px}
  .stage{flex:0 0 auto;font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;
    letter-spacing:.2px}
  .stage.placed{color:#93c5fd;background:#172554}
  .stage.in_transit{color:#67e8f9;background:#083344}
  .stage.arriving_today{color:#fde68a;background:#422006}
  .stage.delivered{color:#6ee7b7;background:#052e24}
  .stage.delayed{color:#fdba74;background:#431407}
  .stage.cancelled{color:#fca5a5;background:#450a0a}
  .ship-status{font-size:16px;font-weight:700;margin:8px 0 2px;line-height:1.35}
  .ship-sub{color:var(--muted);font-size:12px}
  .ship-item{display:flex;gap:10px;margin-top:10px;align-items:center}
  .thumb{width:44px;height:44px;border-radius:8px;background:#0b0e13;object-fit:cover;flex:0 0 44px}
  .thumb.ph{display:flex;align-items:center;justify-content:center;color:var(--accent);
    font-weight:700;border:1px solid var(--line)}
  .item-title{font-size:13.5px}
  .scan{font-size:12.5px;color:var(--muted);margin-top:8px;line-height:1.5}
  .pickup{margin-top:8px;font-size:12.5px;background:#1c1917;color:#fde68a;border-radius:8px;padding:6px 8px}
  .track{margin-top:8px;font-size:12px;font-family:var(--mono);color:var(--muted)}
  .ship-source{margin-top:8px;font-size:11px;color:var(--muted)}
  .gate-card{background:#1c1917;border:1px solid #44403c;border-radius:14px;padding:14px 16px;margin:8px 0 12px}
  .gate-kicker{font-size:11px;font-weight:700;color:#fde68a;letter-spacing:.4px}
  .gate-title{font-size:14.5px;margin-top:6px;line-height:1.5}
  .gate-method{margin-top:6px;font-size:12.5px;color:#fcd34d}
  .gate-foot{margin-top:8px;font-size:12px;color:var(--muted)}
  /* 输入区 */
  #composer{padding:12px 18px 18px;border-top:1px solid var(--line);background:var(--panel)}
  .box{max-width:820px;margin:0 auto;background:var(--panel2);border:1px solid var(--line);
    border-radius:var(--radius);padding:8px 10px;display:flex;gap:8px;align-items:flex-end}
  .box:focus-within{border-color:#33405a}
  textarea{flex:1;background:transparent;border:0;outline:0;color:var(--text);resize:none;
    font:14.5px/1.6 inherit;max-height:180px;padding:6px 4px}
  #send{background:var(--accent);color:#06231a;border:0;border-radius:9px;
    padding:8px 16px;font-weight:700;cursor:pointer;font-size:13px}
  #send:disabled{opacity:.45;cursor:not-allowed}
  .hint{max-width:820px;margin:7px auto 0;font-size:11px;color:var(--muted)}
  @media(max-width:720px){#sidebar{display:none}}
</style>
</head>
<body>
<aside id="sidebar">
  <div id="brand">
    <h1>PyClaw</h1>
    <div class="sub">本地优先个人 AI 助手 · Python</div>
  </div>
  <button id="newChat">＋ 新对话</button>
  <div id="sessions"></div>
  <div id="foot">网关：本机 · <span id="secmode">-</span></div>
</aside>

<main id="main">
  <div id="topbar">
    <div id="dot"></div>
    <div id="toptitle">新对话</div>
    <div id="topmeta">连接中…</div>
  </div>
  <div id="messages"><div class="wrap" id="stream"></div></div>
  <div id="composer">
    <div class="box">
      <textarea id="input" rows="1" placeholder="让 PyClaw 做点什么…（Enter 发送 / Shift+Enter 换行）"></textarea>
      <button id="send">发送</button>
    </div>
    <div class="hint">工具调用会显示在回答上方。试试「查一下最近快递」。确认收货、取消和付款不会代为执行。</div>
  </div>
</main>

<script>
"use strict";
const DEMO_SHIPMENTS = null;
const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);
const TOKEN = params.get("token") || "";
const HEADERS = { "Content-Type": "application/json" };
if (TOKEN) HEADERS["Authorization"] = "Bearer " + TOKEN;

const state = {
  session: params.get("session") || "agent:main:web",
  sending: false,
  currentBubble: null,
};

/* ---------------- 基础请求 ---------------- */
async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { ...HEADERS, ...(options.headers || {}) } });
  const ct = res.headers.get("content-type") || "";
  if (!res.ok) {
    const text = await res.text();
    throw new Error("HTTP " + res.status + ": " + text.slice(0, 300));
  }
  return ct.includes("json") ? res.json() : res.text();
}

/* ---------------- 渲染 ---------------- */
function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function md(text) {
  // 极简 Markdown：代码块 → 行内代码 → 粗体 → 链接 → 段落
  let out = esc(text);
  const blocks = [];
  out = out.replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
    blocks.push("<pre><code>" + code.replace(/\n$/, "") + "</code></pre>");
    return "\u0000B" + (blocks.length - 1) + "\u0000";
  });
  out = out.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
  out = out.split(/\n{2,}/).map((p) => "<p>" + p.replace(/\n/g, "<br>") + "</p>").join("");
  out = out.replace(/\u0000B(\d+)\u0000/g, (_, i) => blocks[+i]);
  return out;
}
function addMsg(role, text) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + (role === "user" ? "user" : "bot");
  wrap.innerHTML =
    '<div class="avatar">' + (role === "user" ? "你" : "PC") + "</div>" +
    '<div class="bubble"></div>';
  const bubble = wrap.querySelector(".bubble");
  bubble.dataset.raw = text || "";
  bubble.innerHTML = md(text || "");
  $("#stream").appendChild(wrap);
  scrollBottom();
  return bubble;
}
function addTool(text, isErr) {
  const div = document.createElement("div");
  div.className = "tool" + (isErr ? " err" : "");
  div.textContent = text;
  $("#stream").appendChild(div);
  scrollBottom();
  return div;
}
const STAGE_LABEL = {
  placed: "待发货",
  in_transit: "运输中",
  arriving_today: "今日到达",
  delivered: "已送达",
  delayed: "延误",
  cancelled: "已取消",
};
const SOURCE_LABEL = {
  mock: "演示数据",
  email: "来自发货邮件",
  taobao_orders_page: "淘宝订单页",
};
function safeHttp(url) {
  const u = String(url || "");
  return /^https?:\/\//i.test(u) ? u : "";
}
function safeImage(url) {
  const u = String(url || "");
  if (/^https?:\/\//i.test(u)) return u;
  if (/^data:image\/(png|jpe?g|gif|webp|svg\+xml)[;,]/i.test(u)) return u;
  return "";
}
function renderShipments(cards) {
  (cards || []).forEach((s) => {
    if (!s || typeof s !== "object") return;
    const stage = STAGE_LABEL[s.stage] ? s.stage : "in_transit";
    const merchant = (s.merchant && s.merchant.name) || "商家";
    const merchantUrl = safeHttp(s.merchant && s.merchant.url);
    const item = (s.items && s.items[0]) || {};
    const img = safeImage(item.imageUrl);
    const track = s.tracking || {};
    const trackUrl = safeHttp(track.url);
    const scan = s.lastScan || {};
    const scanLine = [scan.time, scan.place, scan.summary].filter(Boolean).join(" · ");
    const el = document.createElement("div");
    el.className = "ship-card";
    const nameHtml = merchantUrl
      ? '<a href="' + esc(merchantUrl) + '" target="_blank" rel="noreferrer">' + esc(merchant) + "</a>"
      : esc(merchant);
    let html = '<div class="ship-top"><div class="merchant">' + nameHtml
      + (s.orderNumber ? '<span class="ord"> · ' + esc(s.orderNumber) + "</span>" : "")
      + '</div><span class="stage ' + stage + '">' + esc(STAGE_LABEL[stage]) + "</span></div>";
    html += '<div class="ship-status">' + esc(s.status || "") + "</div>";
    if (s.expectedDeliveryDate) html += '<div class="ship-sub">预计 ' + esc(s.expectedDeliveryDate) + "</div>";
    if (item.title) {
      html += '<div class="ship-item">';
      html += img
        ? '<img class="thumb" alt="" src="' + esc(img) + '">'
        : '<div class="thumb ph">' + esc(String(item.title).slice(0, 1)) + "</div>";
      html += '<div><div class="item-title">' + esc(item.title) + "</div>"
        + '<div class="ship-sub">× ' + esc(item.quantity || 1) + "</div></div></div>";
    }
    if (scanLine) html += '<div class="scan">' + esc(scanLine) + "</div>";
    if (s.pickupHint) html += '<div class="pickup">' + esc(s.pickupHint) + "</div>";
    if (track.carrier || track.number) {
      const label = [track.carrier, track.number].filter(Boolean).join(" ");
      html += '<div class="track">' + (trackUrl
        ? '<a href="' + esc(trackUrl) + '" target="_blank" rel="noreferrer">' + esc(label) + "</a>"
        : esc(label)) + "</div>";
    }
    if (SOURCE_LABEL[s.source]) html += '<div class="ship-source">' + esc(SOURCE_LABEL[s.source]) + "</div>";
    el.innerHTML = html;
    $("#stream").appendChild(el);
  });
  scrollBottom();
}
function renderGate(gate) {
  if (!gate || typeof gate !== "object") return;
  const el = document.createElement("div");
  el.className = "gate-card";
  const signIn = gate.needs_sign_in || gate.kind === "needs_sign_in";
  const methodMap = { qr: "扫码登录", captcha: "验证码", password: "账号登录" };
  const method = gate.method ? ("方式：" + (methodMap[gate.method] || gate.method)) : "";
  el.innerHTML =
    '<div class="gate-kicker">' + (signIn ? "需要你本人登录" : "需要你本人确认") + "</div>"
    + '<div class="gate-title">' + esc(gate.reason || "此操作不会自动执行") + "</div>"
    + (method ? '<div class="gate-method">' + esc(method) + "</div>" : "")
    + '<div class="gate-foot">助手没有代为登录、确认收货、取消或付款。</div>';
  $("#stream").appendChild(el);
  scrollBottom();
}
function extractPayload(text) {
  const raw = String(text || "");
  const matched = raw.match(/```json\n([\s\S]*?)```/);
  if (!matched) return null;
  try { return JSON.parse(matched[1]); } catch (e) { return null; }
}
function renderStoredTool(message) {
  const payload = extractPayload(message && message.content);
  if (!payload) return;
  if (payload.kind === "shipments" && payload.shipments && payload.shipments.length) {
    renderShipments(payload.shipments);
  } else if (payload.kind === "needs_sign_in" || payload.kind === "needs_approval") {
    renderGate(payload);
  }
}
function scrollBottom() {
  const box = $("#messages");
  box.scrollTop = box.scrollHeight;
}

/* ---------------- 会话 ---------------- */
async function loadStatus() {
  try {
    const st = await api("/api/status");
    $("#dot").classList.add("on");
    $("#topmeta").textContent = st.provider.model + " · " + st.provider.name;
    $("#secmode").textContent = "安全模式 " + st.security.mode;
  } catch (e) {
    $("#topmeta").textContent = "连接失败";
    $("#dot").style.background = "var(--danger)";
  }
}
async function loadSessions() {
  try {
    const data = await api("/api/sessions?limit=50");
    const box = $("#sessions");
    box.innerHTML = "";
    (data.sessions || []).forEach((s) => {
      const el = document.createElement("div");
      el.className = "sess" + (s.key === state.session ? " active" : "");
      el.innerHTML =
        '<div class="t">' + esc(s.title || "(无标题)") + "</div>" +
        '<div class="m">' + esc(s.channel) + " · " + s.message_count + " 条 · " + esc((s.updated_at || "").slice(5, 16)) + "</div>";
      el.onclick = () => switchSession(s.key, s.title);
      box.appendChild(el);
    });
  } catch (e) { /* 静默：状态栏已经提示连接失败 */ }
}
async function switchSession(key, title) {
  state.session = key;
  $("#toptitle").textContent = title || key;
  $("#stream").innerHTML = "";
  try {
    const data = await api("/api/sessions/" + encodeURIComponent(key) + "/messages?limit=60");
    (data.messages || []).forEach((m) => {
      if (m.role === "user") addMsg("user", m.content);
      else if (m.role === "tool") renderStoredTool(m);
      else if (m.role === "assistant" && m.content) addMsg("assistant", m.content);
    });
  } catch (e) {
    addTool("加载历史失败：" + e.message, true);
  }
  loadSessions();
}
function newChat() {
  state.session = "agent:main:web-" + Date.now().toString(36);
  $("#stream").innerHTML = "";
  $("#toptitle").textContent = "新对话";
  loadSessions();
  $("#input").focus();
}

/* ---------------- 流式对话 ---------------- */
function handleSSE(block) {
  const lines = block.split("\n");
  let type = "message", data = "";
  for (const line of lines) {
    if (line.startsWith("event:")) type = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!data && type !== "done") return;
  let payload = {};
  try { payload = JSON.parse(data || "{}"); } catch (e) { return; }

  switch (type) {
    case "message.delta": {
      const bubble = state.currentBubble;
      if (!bubble) break;
      bubble.dataset.raw = (bubble.dataset.raw || "") + (payload.text || "");
      bubble.innerHTML = md(bubble.dataset.raw);
      scrollBottom();
      break;
    }
    case "tool.before": {
      const args = payload.args || {};
      let brief = "";
      try { brief = JSON.stringify(args); } catch (e) { brief = String(args); }
      if (brief.length > 160) brief = brief.slice(0, 160) + "…";
      addTool("▸ " + payload.tool + "  " + brief, false);
      break;
    }
    case "tool.after": {
      if (payload.display === "shipments" && Array.isArray(payload.cards) && payload.cards.length) {
        renderShipments(payload.cards);
        break;
      }
      if (payload.display === "gate" && payload.gate) {
        renderGate(payload.gate);
        break;
      }
      if (!payload.ok) addTool("✗ " + payload.tool + " 失败：" + (payload.preview || "").slice(0, 160), true);
      break;
    }
    case "error": {
      addTool("错误：" + (payload.message || ""), true);
      break;
    }
    case "done": {
      if (state.currentBubble && !state.currentBubble.dataset.raw) {
        state.currentBubble.innerHTML = md(payload.reply || "（无内容）");
      }
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent =
        "步数 " + payload.steps + " · 工具 " + payload.tool_calls + " 次 · " +
        (payload.duration_sec || 0) + "s" + (payload.error ? " · 出错" : "");
      if (state.currentBubble) state.currentBubble.appendChild(meta);
      break;
    }
  }
}

async function send() {
  if (state.sending) return;
  const input = $("#input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  input.style.height = "auto";
  addMsg("user", text);
  state.currentBubble = addMsg("assistant", "");
  state.sending = true;
  $("#send").disabled = true;

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: HEADERS,
      body: JSON.stringify({ session: state.session, message: text }),
    });
    if (!res.ok || !res.body) {
      const t = await res.text();
      throw new Error("HTTP " + res.status + " " + t.slice(0, 200));
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf("\n\n")) >= 0) {
        handleSSE(buffer.slice(0, idx));
        buffer = buffer.slice(idx + 2);
      }
    }
  } catch (e) {
    addTool("请求失败：" + e.message, true);
  } finally {
    state.sending = false;
    $("#send").disabled = false;
    state.currentBubble = null;
    loadSessions();
  }
}

/* ---------------- 事件绑定 ---------------- */
$("#send").onclick = send;
$("#newChat").onclick = newChat;
$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
$("#input").addEventListener("input", (e) => {
  const el = e.target;
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 180) + "px";
});

/* ---------------- 启动 ---------------- */
(async function init() {
  await loadStatus();
  await loadSessions();
  if (params.get("session")) {
    await switchSession(state.session, "");
  } else {
    try {
      const data = await api("/api/sessions/agent:main%3Amain/messages?limit=40");
      if (data.messages && data.messages.length) {
        state.session = "agent:main:main";
        $("#toptitle").textContent = "主会话";
        (data.messages || []).forEach((m) => {
          if (m.role === "user") addMsg("user", m.content);
          else if (m.role === "tool") renderStoredTool(m);
          else if (m.role === "assistant" && m.content) addMsg("assistant", m.content);
        });
      }
    } catch (e) { /* 没有主会话就算了 */ }
  }
  if (params.get("demo") === "orders" && Array.isArray(DEMO_SHIPMENTS) && DEMO_SHIPMENTS.length) {
    addMsg("user", "查一下最近快递");
    renderShipments(DEMO_SHIPMENTS);
    addMsg("assistant", "以上是离线演示物流（source 为 mock），没有连接淘宝账号，也没有编造未知运单号。");
  }
  $("#input").focus();
})();
</script>
</body>
</html>
"""


def webchat_page() -> str:
    """把演示物流注进页面，``?demo=orders`` 不经过模型也能看到卡片。"""
    from ..orders.providers import demo_shipments_json

    anchor = "const DEMO_SHIPMENTS = null;"
    injected = "const DEMO_SHIPMENTS = " + demo_shipments_json() + ";"
    if anchor not in WEBCHAT_HTML:
        return WEBCHAT_HTML
    return WEBCHAT_HTML.replace(anchor, injected, 1)
