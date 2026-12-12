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
  #sideTabs{display:flex;gap:4px;padding:0 12px 8px}
  .stab{flex:1;font-size:11px;padding:6px 4px;border-radius:8px;border:1px solid var(--line);
    background:var(--panel2);color:var(--muted);cursor:pointer}
  .stab.active{color:var(--accent);border-color:var(--accent)}
  #sidePanel{flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden}
  .spanel{flex:1;overflow:auto;padding:4px 8px 12px;display:flex;flex-direction:column;min-height:0}
  .spanel.hidden{display:none}
  #sessions{flex:1;overflow:auto}
  .lib-item{padding:8px 10px;border-radius:9px;cursor:pointer;margin-bottom:2px;border:1px solid transparent}
  .lib-item:hover{background:var(--panel2)}
  .lib-item.active,.lib-item.selected{background:var(--panel2);border-color:var(--line);box-shadow:inset 2px 0 0 var(--accent)}
  .lib-item .t{font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .lib-item .m{font-size:10px;color:var(--muted);margin-top:3px}
  .lib-toolbar{padding:4px 8px 6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .lib-toolbar button{font-size:11px;padding:5px 8px;border-radius:8px;border:1px solid var(--line);
    background:var(--panel2);color:var(--text);cursor:pointer}
  .lib-actions{flex:0 0 auto;padding:8px;border-top:1px solid var(--line);display:flex;flex-direction:column;gap:6px}
  .lib-actions button{font-size:11px;padding:7px 10px;border-radius:8px;border:1px solid var(--line);
    background:var(--panel2);color:var(--text);cursor:pointer}
  .lib-actions button.primary{background:var(--accent2);color:#0b1220;border-color:transparent;font-weight:600}
  .lib-empty{font-size:11px;color:var(--muted);padding:12px 10px;text-align:center;line-height:1.45}
  .lib-filter{display:flex;gap:4px;padding:4px 8px 2px}
  .lib-filter button{font-size:10px;padding:4px 8px;border-radius:6px;border:1px solid var(--line);
    background:transparent;color:var(--muted);cursor:pointer}
  .lib-filter button.on{color:var(--accent);border-color:var(--accent)}
  .lib-check{font-size:10px;color:var(--muted);padding:0 8px 6px}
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
  .bubble .table-scroll{overflow-x:auto;margin:9px 0}
  .bubble table{width:100%;border-collapse:collapse;text-align:left}
  .bubble th,.bubble td{padding:6px 9px;border:1px solid var(--line);vertical-align:top}
  .bubble th{background:var(--panel2)}
  .bubble a{overflow-wrap:anywhere}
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
  .pub-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;
    padding:14px 16px 12px;margin:8px 0 12px;border-left:3px solid var(--accent2)}
  .pub-kicker{font-size:11px;font-weight:700;color:var(--accent2);letter-spacing:.35px}
  .pub-top{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:6px}
  .pub-title{font-size:15px;font-weight:700;line-height:1.4;min-width:0}
  .pub-badge{flex:0 0 auto;font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;
    color:#a5f3fc;background:#083344}
  .pub-account{font-size:12px;color:var(--muted);margin-top:4px}
  .pub-body{font-size:13px;color:var(--text);margin-top:10px;line-height:1.55;white-space:pre-wrap}
  .pub-tags{font-size:12px;color:var(--muted);margin-top:8px}
  .pub-media{font-size:12px;color:var(--muted);margin-top:8px;line-height:1.45}
  .pub-hint{margin-top:8px;font-size:12px;color:#fcd34d;line-height:1.45}
  .pub-check{display:flex;align-items:flex-start;gap:8px;margin-top:12px;font-size:12.5px}
  .pub-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .pub-actions button{font-size:12.5px;padding:7px 12px;border-radius:9px;border:1px solid var(--line);
    background:var(--panel2);color:var(--text);cursor:pointer}
  .pub-actions button.primary{background:var(--accent2);color:#0b1220;border-color:transparent;font-weight:700}
  .pub-actions button:disabled{opacity:.42;cursor:not-allowed}
  .pub-foot{margin-top:10px;font-size:11.5px;color:var(--muted);line-height:1.45}
  .pub-via{margin-top:6px;font-size:11px;color:var(--muted)}
  .pub-work-meta{margin-top:6px;font-size:11px;color:var(--muted);font-family:var(--mono)}
  .pub-work-meta code{color:var(--accent2)}
  .pub-work{background:var(--panel2);border:1px solid var(--line);border-radius:16px;
    padding:14px 16px 12px;margin:8px 0 14px}
  .pub-work-kicker{font-size:11px;font-weight:700;color:var(--accent);letter-spacing:.35px}
  .pub-work-title{font-size:16px;font-weight:700;margin-top:6px;line-height:1.35}
  .pub-work-body{font-size:13px;margin-top:8px;line-height:1.55;white-space:pre-wrap;color:var(--text)}
  .pub-work-meta{font-size:12px;color:var(--muted);margin-top:8px;line-height:1.45}
  .pub-row{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px;align-items:stretch}
  .pub-row .pub-card{flex:1 1 220px;min-width:200px;max-width:100%;margin:0}
  .heat-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;
    padding:14px 16px 12px;margin:8px 0 14px;border-left:3px solid #a78bfa}
  .heat-kicker{font-size:11px;font-weight:700;color:#c4b5fd;letter-spacing:.35px}
  .heat-summary{font-size:13px;line-height:1.55;margin-top:8px;color:var(--text)}
  .heat-table{width:100%;border-collapse:collapse;margin-top:12px;font-size:12px}
  .heat-table th,.heat-table td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left}
  .heat-table th{color:var(--muted);font-weight:600}
  .heat-table td.spark{font-family:var(--mono);color:var(--muted);font-size:11px}
  .heat-table td.muted{color:var(--muted)}
  .heat-foot{margin-top:10px;font-size:11px;color:var(--muted);line-height:1.45}
  .cmp-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;
    padding:14px 16px 12px;margin:8px 0 14px;border-left:3px solid #f472b6}
  .cmp-kicker{font-size:11px;font-weight:700;color:#f9a8d4;letter-spacing:.35px}
  .cmp-title{font-size:15px;font-weight:700;margin-top:6px;line-height:1.35}
  .cmp-summary{font-size:13px;line-height:1.55;margin-top:8px;color:var(--text)}
  .cmp-section{margin-top:14px;font-size:12px;font-weight:650;color:var(--muted)}
  .cmp-bar-row{display:flex;align-items:center;gap:8px;margin-top:7px;font-size:12px}
  .cmp-bar-row .name{width:54px;flex:0 0 54px;color:var(--text)}
  .cmp-track{flex:1;height:12px;background:#0b0e13;border-radius:999px;overflow:hidden;border:1px solid var(--line)}
  .cmp-fill{height:100%;border-radius:999px;min-width:2px}
  .cmp-bar-row .val{width:52px;flex:0 0 52px;text-align:right;font-family:var(--mono);color:var(--muted)}
  .cmp-legend{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px;font-size:11px;color:var(--muted)}
  .cmp-legend span::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle;background:currentColor}
  .cmp-chart{margin-top:8px;max-width:100%;overflow:auto}
  .cmp-chart svg{display:block}
  .cmp-foot{margin-top:10px;font-size:11px;color:var(--muted);line-height:1.45}
  .pub-card.compact .pub-title,.pub-card.compact .pub-body,.pub-card.compact .pub-tags,
  .pub-card.compact .pub-media,.pub-card.compact .pub-account{display:none}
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
  #accountDialog{width:min(390px,90vw);color:var(--text);background:var(--panel2);
    border:1px solid var(--line);border-radius:var(--radius);padding:22px}
  #accountDialog::backdrop{background:#10141dcb}
  #accountForm{display:grid;gap:10px}
  #accountForm input,#accountForm button{font:inherit;padding:8px;border-radius:6px;
    color:var(--text);background:var(--panel);border:1px solid var(--line)}
  #accountForm label{display:grid;gap:5px}
  #accountActions{display:flex;gap:8px;justify-content:flex-end}
  #accountError{min-height:1em;margin:0;color:var(--muted)}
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
  <div id="sideTabs">
    <button type="button" class="stab active" data-panel="chats">对话</button>
    <button type="button" class="stab" data-panel="works">作品</button>
    <button type="button" class="stab" data-panel="creative">素材</button>
  </div>
  <div id="sidePanel">
    <div id="panelChats" class="spanel"><div id="sessions"></div></div>
    <div id="panelWorks" class="spanel hidden">
      <div class="lib-toolbar">
        <button type="button" id="worksRefresh">刷新</button>
        <label style="font-size:10px;color:var(--muted);display:flex;align-items:center;gap:4px">
          <input type="checkbox" id="workAdaptPersona"> 按人设分平台
        </label>
      </div>
      <div id="worksList"></div>
      <div id="workActions" class="lib-actions hidden">
        <button type="button" class="primary" id="workPrepare">打开发布确认卡</button>
        <button type="button" id="workCompare">四平台对比</button>
      </div>
    </div>
    <div id="panelCreative" class="spanel hidden">
      <div class="lib-toolbar">
        <button type="button" id="creativeRefresh">刷新</button>
      </div>
      <div class="lib-filter" id="creativeFilter">
        <button type="button" class="on" data-kind="all">全部</button>
        <button type="button" data-kind="material">素材</button>
        <button type="button" data-kind="idea">想法</button>
      </div>
      <div class="lib-check" id="creativeHint">点击多选（可混选素材与想法），再合并送对话或备稿</div>
      <div id="creativeList" style="flex:1;overflow:auto"></div>
      <div class="lib-actions">
        <button type="button" id="creativeToChat">多选合并送对话</button>
        <button type="button" class="primary" id="creativePrepare">多选一键备稿</button>
      </div>
    </div>
  </div>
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
    <input id="publicQuery" type="text" hidden maxlength="500"
      aria-label="公网搜索关键词" placeholder="公网搜索关键词，仅填写可公开的信息">
    <div class="hint">工具调用会显示在回答上方。试试「查一下最近快递」。确认收货、取消和付款不会代为执行。</div>
  </div>
</main>
<dialog id="accountDialog" aria-labelledby="accountTitle">
  <form id="accountForm">
    <h2 id="accountTitle">登录 PyClaw</h2>
    <label>账号<input id="accountName" autocomplete="username" maxlength="200" required></label>
    <label>密码<input id="accountPassword" type="password" autocomplete="current-password"
      maxlength="256" required></label>
    <p id="accountError" role="status"></p>
    <div id="accountActions">
      <button type="submit" value="register">申请账号</button>
      <button type="submit" value="login">登录</button>
    </div>
  </form>
</dialog>

<script>
"use strict";
const DEMO_SHIPMENTS = null;
const DEMO_PUBLISH = null;
const DEMO_PUBLISH_WORK = null;
const DEMO_PUBLISH_HEAT = null;
const DEMO_PUBLISH_COMPARE = null;
const $ = (s) => document.querySelector(s);
const params = new URLSearchParams(location.search);
const managed = document.body.dataset.managedAccess === "true";
const TOKEN = managed ? "" : params.get("token") || "";
const HEADERS = { "Content-Type": "application/json" };
if (TOKEN) HEADERS["Authorization"] = "Bearer " + TOKEN;
const publicQuery = $("#publicQuery");
publicQuery.hidden = !managed;

const state = {
  session: params.get("session") || "agent:main:web",
  sending: false,
  currentBubble: null,
  publishLaunchers: null,
  sidePanel: "chats",
  selectedWorkId: "",
  works: [],
  creativeItems: [],
  creativeSelected: new Set(),
  creativeFilter: "all",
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

async function loadPublishLaunchers(refresh) {
  try {
    const suffix = refresh ? "?refresh=1" : "";
    state.publishLaunchers = await api("/api/publish/launchers" + suffix);
  } catch (e) {
    state.publishLaunchers = null;
  }
}
function publishLauncher(platform) {
  const bucket = state.publishLaunchers && state.publishLaunchers.platforms;
  return bucket && bucket[platform] ? bucket[platform] : null;
}

/* 认证成功后，令牌保存在本页请求头中。 */
function signIn() {
  const dialog = $("#accountDialog");
  const form = $("#accountForm");
  const error = $("#accountError");
  const buttons = [...form.querySelectorAll("button")];
  dialog.showModal();
  dialog.addEventListener("cancel", (event) => event.preventDefault());
  if (!window.isSecureContext) {
    error.textContent = "请通过 HTTPS 访问后再登录。";
    buttons.forEach((button) => button.disabled = true);
    return new Promise(() => {});
  }
  return new Promise((resolve) => {
    form.onsubmit = async (event) => {
      event.preventDefault();
      const action = event.submitter?.value || "login";
      const password = $("#accountPassword");
      const body = JSON.stringify({name: $("#accountName").value, password: password.value});
      password.value = "";
      buttons.forEach((button) => button.disabled = true);
      error.textContent = "";
      try {
        const res = await fetch("/api/auth/" + action, {method: "POST", headers: HEADERS, body});
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || "认证失败");
        HEADERS.Authorization = "Bearer " + result.token;
        dialog.close();
        resolve();
      } catch (exc) {
        error.textContent = exc.message;
        password.focus();
      } finally {
        buttons.forEach((button) => button.disabled = false);
      }
    };
  });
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
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/)
    .map((cell) => cell.trim().replace(/\\\|/g, "|"));
  const lines = out.split("\n");
  const rendered = [];
  for (let i = 0; i < lines.length; i++) {
    if (i + 1 < lines.length && lines[i].includes("|") && lines[i + 1].includes("|") &&
        cells(lines[i + 1]).every((cell) => /^:?-{3,}:?$/.test(cell))) {
      const headers = cells(lines[i]);
      const cell = (tag, value) => "<" + tag + ">" + value + "</" + tag + ">";
      let table = "<div class=\"table-scroll\"><table><thead><tr>" +
        headers.map((value) => cell("th", value)).join("") + "</tr></thead><tbody>";
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const row = cells(lines[i]);
        table += "<tr>" + headers.map((_, j) => cell("td", row[j] || "")).join("") + "</tr>";
        i++;
      }
      blocks.push(table + "</tbody></table></div>");
      rendered.push("\u0000B" + (blocks.length - 1) + "\u0000");
      i--;
    } else if (/^#{1,6}\s/.test(lines[i])) {
      blocks.push("<h3>" + lines[i].replace(/^#{1,6}\s+/, "") + "</h3>");
      rendered.push("\u0000B" + (blocks.length - 1) + "\u0000");
    } else {
      rendered.push(lines[i]);
    }
  }
  out = rendered.join("\n");
  out = out.split(/\n{2,}/).map((p) => "<p>" + p.replace(/\n/g, "<br>") + "</p>").join("");
  out = out.replace(/\u0000B(\d+)\u0000/g, (_, i) => "</p>" + blocks[+i] + "<p>");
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
function mountPublishCard(parent, c, compact) {
  if (!c || typeof c !== "object" || c.kind !== "publish_confirm") return;
  const el = document.createElement("div");
  el.className = "pub-card" + (compact ? " compact" : "");
  const platform = esc(c.platform_name || c.platform || "平台");
  const title = esc(c.title || "（无标题）");
  const account = c.account ? '<div class="pub-account">账号 · ' + esc(c.account) + "</div>" : "";
  const body = esc(c.body_preview || c.body || "");
  const tags = (c.tags || []).map((t) => "#" + String(t).replace(/^#/, "")).join(" ");
  const mediaLines = (c.media || []).map((m) => esc((m.kind === "video" ? "视频" : "图片") + " · " + (m.name || m.path || "")));
  const media = mediaLines.length
    ? '<div class="pub-media">素材<br>' + mediaLines.join("<br>") + "</div>"
    : "";
  const tagHtml = tags ? '<div class="pub-tags">' + esc(tags) + "</div>" : "";
  const adapt = c.adaptation_note
    ? '<div class="pub-hint">' + esc(String(c.adaptation_note)) + "</div>"
    : "";
  const hint = c.platform_hint ? '<div class="pub-hint">' + esc(c.platform_hint) + "</div>" : "";
  const launcher = publishLauncher(c.platform);
  const copyText = String(c.copy_text || "");
  const openLabel = (launcher && launcher.button_label) || "去打开发布页";
  const viaText = launcher && launcher.has_app
    ? "将使用本机客户端（检测结果已保存，不会重复扫描）"
    : "将使用浏览器打开发布页（检测结果已保存）";
  const workLine = c.work_id
    ? '<div class="pub-work-meta">work_id · <code>' + esc(c.work_id) + "</code></div>"
    : "";
  el.innerHTML =
    '<div class="pub-kicker">' + (compact ? "平台" : "发布前确认") + "</div>"
    + workLine
    + '<div class="pub-top"><div class="pub-title">' + title + '</div><span class="pub-badge">' + platform + "</span></div>"
    + account
    + '<div class="pub-body">' + body + "</div>"
    + tagHtml + media + adapt + hint
    + '<label class="pub-check"><input type="checkbox" class="pub-ok">我已核对，准备在「' + platform + "」本人发布</label>"
    + '<div class="pub-actions">'
    + '<button type="button" class="primary pub-open" disabled>' + esc(openLabel) + "</button>"
    + '<button type="button" class="pub-copy">复制文案</button>'
    + "</div>"
    + '<div class="pub-via">' + esc(viaText) + "</div>"
    + (compact ? "" : '<div class="pub-foot">助手不会在未勾选确认时代为发布；在平台点「发送/发布」后，由你在平台完成最后一步。</div>');
  const box = el.querySelector(".pub-ok");
  const openBtn = el.querySelector(".pub-open");
  const copyBtn = el.querySelector(".pub-copy");
  function syncOpen() { openBtn.disabled = !(box && box.checked); }
  if (box) box.addEventListener("change", syncOpen);
  if (copyBtn) copyBtn.onclick = () => {
    if (!copyText) return;
    navigator.clipboard.writeText(copyText).then(() => {
      copyBtn.textContent = "已复制";
      setTimeout(() => { copyBtn.textContent = "复制文案"; }, 1600);
    }).catch(() => window.prompt("请手动复制：", copyText));
  };
  if (openBtn) openBtn.onclick = async () => {
    if (!box || !box.checked) return;
    try {
      const body = { platform: c.platform };
      if (c.work_id) body.work_id = c.work_id;
      await api("/api/publish/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    } catch (e) {
      const fallback = (launcher && launcher.browser_url) || c.publish_url;
      if (fallback && safeHttp(fallback)) window.open(fallback, "_blank", "noreferrer");
      else addTool("打开发布失败：" + e.message, true);
    }
  };
  parent.appendChild(el);
}
function groupPublishCards(cards) {
  const list = (cards || []).filter((c) => c && c.kind === "publish_confirm");
  const groups = [];
  const byWork = new Map();
  const singles = [];
  for (const c of list) {
    if (c.work_id) {
      if (!byWork.has(c.work_id)) byWork.set(c.work_id, []);
      byWork.get(c.work_id).push(c);
    } else singles.push(c);
  }
  for (const [wid, items] of byWork) {
    groups.push({ work_id: wid, cards: items });
  }
  for (const c of singles) groups.push({ work_id: "", cards: [c] });
  return groups;
}
function renderPublishConfirm(cards) {
  for (const group of groupPublishCards(cards)) {
    const items = group.cards || [];
    if (!items.length) continue;
    if (items.length === 1 && !items[0].work_id) {
      mountPublishCard($("#stream"), items[0], false);
      continue;
    }
    const head = items[0];
    const variants = items.some((c) => c.copy_variant)
      || new Set(items.map((c) => (c.title || "") + "\n" + (c.body || ""))).size > 1;
    const wrap = document.createElement("div");
    wrap.className = "pub-work";
    const tags = (head.tags || []).map((t) => "#" + String(t).replace(/^#/, "")).join(" ");
    const mediaLines = (head.media || []).map((m) => esc((m.kind === "video" ? "视频" : "图片") + " · " + (m.name || m.path || "")));
    let meta = "";
    if (head.account) meta += "<div>账号 · " + esc(head.account) + "</div>";
    if (tags) meta += "<div>" + esc(tags) + "</div>";
    if (mediaLines.length) meta += "<div>素材<br>" + mediaLines.join("<br>") + "</div>";
    const kicker = "同一作品 · " + items.length + " 个平台" + (variants ? " · 各平台差异化文案" : "");
    const baseBody = variants
      ? '<div class="pub-work-body" style="color:var(--muted);font-size:12px">基准稿见下方各卡。'
        + esc(String(head.base_body || head.body_preview || head.body || "").slice(0, 180)) + "</div>"
      : '<div class="pub-work-body">' + esc(head.body_preview || head.body || "") + "</div>";
    wrap.innerHTML =
      '<div class="pub-work-kicker">' + kicker + "</div>"
      + '<div class="pub-work-title">' + esc(head.base_title || head.title || "（无标题）") + "</div>"
      + baseBody
      + (meta ? '<div class="pub-work-meta">' + meta + "</div>" : "")
      + '<div class="pub-foot">每个平台需分别勾选确认并跳转；助手不会代发。</div>';
    const row = document.createElement("div");
    row.className = "pub-row";
    wrap.appendChild(row);
    items.forEach((c) => mountPublishCard(row, c, true));
    $("#stream").appendChild(wrap);
  }
  scrollBottom();
}
function renderPublishHeat(analysis) {
  if (!analysis || analysis.kind !== "publish_heat") return;
  const trendMap = { up: "↑ 上升", down: "↓ 下降", flat: "→ 持平" };
  let rows = "";
  (analysis.platforms || []).forEach((p) => {
    if (!p.has_data) {
      rows += "<tr><td>" + esc(p.platform_name) + '</td><td colspan="5" class="muted">暂无记录</td></tr>';
      return;
    }
    const l = p.latest || {};
    const ch = p.change_pct && p.change_pct.heat;
    const chText = ch == null ? "—" : ((ch >= 0 ? "+" : "") + ch + "%");
    const spark = (p.series || []).map((s) => s.heat).join(" · ");
    rows += "<tr><td>" + esc(p.platform_name) + "</td><td>" + esc(String(l.heat))
      + "</td><td>" + esc(chText) + "</td><td>" + esc(trendMap[p.trend] || p.trend)
      + "</td><td>" + esc(String(l.views)) + '</td><td class="spark">' + esc(spark) + "</td></tr>";
  });
  const el = document.createElement("div");
  el.className = "heat-card";
  el.innerHTML =
    '<div class="heat-kicker">发布热度分析 · 近 ' + esc(String(analysis.range_days)) + " 天</div>"
    + '<div class="heat-summary">' + esc(analysis.summary || "") + "</div>"
    + '<table class="heat-table"><thead><tr><th>平台</th><th>热度</th><th>较上次</th><th>趋势</th><th>阅读</th><th>日曲线</th>'
    + "</tr></thead><tbody>" + rows + "</tbody></table>"
    + '<div class="heat-foot">热度为本地加权指数（阅读×1 + 赞×5 + 评×8 + 转发×12 + 收藏×6），用于纵向对比；数据来自你录入的快照。</div>';
  $("#stream").appendChild(el);
  scrollBottom();
}
function renderPublishCompare(data) {
  if (!data || data.kind !== "publish_compare") return;
  const el = document.createElement("div");
  el.className = "cmp-card";
  let metricHtml = "";
  (data.metrics || []).forEach((metric) => {
    metricHtml += '<div class="cmp-section">' + esc(metric.label || metric.key) + "</div>";
    (metric.bars || []).forEach((bar) => {
      const width = bar.has_data ? bar.width_pct : 0;
      const val = bar.has_data ? bar.value : "—";
      metricHtml +=
        '<div class="cmp-bar-row"><span class="name">' + esc(bar.platform_name)
        + '</span><div class="cmp-track"><div class="cmp-fill" style="width:' + width
        + "%;background:" + esc(bar.color || "#888") + '"></div></div><span class="val">'
        + esc(String(val)) + "</span></div>";
    });
  });
  const timeline = data.timeline || {};
  let legend = "";
  (timeline.lines || []).forEach((line) => {
    if (!line.has_data) return;
    legend += '<span style="color:' + esc(line.color) + '">' + esc(line.platform_name) + "</span>";
  });
  const w = timeline.width || 420;
  const h = timeline.height || 140;
  let polylines = "";
  (timeline.lines || []).forEach((line) => {
    if (!line.polyline) return;
    polylines += '<polyline fill="none" stroke="' + esc(line.color) + '" stroke-width="2.2" points="'
      + esc(line.polyline) + '"></polyline>';
  });
  const dates = (timeline.dates || []).join(" · ");
  el.innerHTML =
    '<div class="cmp-kicker">同一作品 · 四平台对比</div>'
    + '<div class="cmp-title">' + esc(data.title || data.work_id || "作品") + "</div>"
    + '<div class="cmp-summary">' + esc(data.summary || "") + "</div>"
    + metricHtml
    + '<div class="cmp-section">热度走势（近 ' + esc(String(data.range_days)) + " 天）</div>"
    + '<div class="cmp-legend">' + legend + "</div>"
    + '<div class="cmp-chart"><svg viewBox="0 0 ' + w + " " + h
    + '" width="100%" height="' + h + '" role="img" aria-label="四平台热度折线">'
    + '<rect x="0" y="0" width="' + w + '" height="' + h + '" fill="#0b0e13" rx="8"></rect>'
    + polylines + "</svg></div>"
    + '<div class="cmp-foot">' + esc(dates) + "</div>";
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
  } else if (payload.kind === "publish_heat") {
    renderPublishHeat(payload);
  } else if (payload.kind === "publish_compare") {
    renderPublishCompare(payload);
  } else if (payload.kind === "publish_work" && payload.cards && payload.cards.length) {
    renderPublishConfirm(payload.cards);
  } else if (payload.kind === "publish_confirm") {
    renderPublishConfirm([payload]);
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
    const data = await api("/api/sessions/" + encodeURIComponent(key) + "/messages?limit=60&include_images=0");
    (data.messages || []).forEach((m) => {
      if (m.role === "user") addMsg("user", (m.content || "") + (m.meta?.image_count ? "\n（附带 " + m.meta.image_count + " 张图片）" : ""));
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

function fillInput(text) {
  const input = $("#input");
  input.value = text;
  input.dispatchEvent(new Event("input"));
  input.focus();
}

function publishDemoQuery() {
  const d = params.get("demo");
  return d === "publish" || d === "analytics" || d === "compare" ? "&demo=1" : "";
}

function switchSidePanel(name) {
  state.sidePanel = name;
  document.querySelectorAll(".stab").forEach((b) => {
    b.classList.toggle("active", b.dataset.panel === name);
  });
  $("#panelChats").classList.toggle("hidden", name !== "chats");
  $("#panelWorks").classList.toggle("hidden", name !== "works");
  $("#panelCreative").classList.toggle("hidden", name !== "creative");
  $("#newChat").style.display = name === "chats" ? "" : "none";
  if (name === "works") loadWorksList();
  if (name === "creative") loadCreativeList();
}

async function loadWorksList() {
  const box = $("#worksList");
  if (!box) return;
  box.innerHTML = '<div class="lib-empty">加载中…</div>';
  try {
    const data = await api("/api/publish/works?limit=40" + publishDemoQuery());
    state.works = data.works || [];
    box.innerHTML = "";
    if (!state.works.length) {
      box.innerHTML = '<div class="lib-empty">暂无作品。对话中 prepare_publish 或从素材一键备稿。</div>';
      state.selectedWorkId = "";
      $("#workActions").classList.add("hidden");
      return;
    }
    state.works.forEach((w) => {
      const el = document.createElement("div");
      el.className = "lib-item" + (w.work_id === state.selectedWorkId ? " active" : "");
      const plats = (w.platforms || []).join("、") || "—";
      el.innerHTML =
        '<div class="t">' + esc(w.title || "(无标题)") + "</div>"
        + '<div class="m">' + esc(w.status_label || "") + " · " + esc(plats) + "</div>";
      el.onclick = () => {
        state.selectedWorkId = w.work_id;
        loadWorksList();
        $("#workActions").classList.remove("hidden");
      };
      box.appendChild(el);
    });
    if (state.selectedWorkId && !state.works.some((w) => w.work_id === state.selectedWorkId)) {
      state.selectedWorkId = "";
      $("#workActions").classList.add("hidden");
    }
  } catch (e) {
    box.innerHTML = '<div class="lib-empty">加载失败：' + esc(e.message) + "</div>";
  }
}

async function prepareSelectedWork() {
  const wid = state.selectedWorkId;
  if (!wid) return;
  const adapt = $("#workAdaptPersona") && $("#workAdaptPersona").checked;
  try {
    const result = await api("/api/publish/works/" + encodeURIComponent(wid) + "/prepare", {
      method: "POST",
      body: JSON.stringify({
        platforms: ["weibo", "douyin", "bilibili", "xiaohongshu"],
        adapt_from_personas: !!adapt,
      }),
    });
    const cards = result.cards || [];
    if (cards.length) {
      renderPublishConfirm(cards);
      scrollBottom();
      addTool("已从作品库生成发布确认卡 · work_id " + wid, false);
    }
  } catch (e) {
    addTool("备稿失败：" + e.message, true);
  }
}

function compareSelectedWork() {
  const wid = state.selectedWorkId;
  if (!wid) return;
  fillInput("compare_publish_work work_id=" + wid);
  switchSidePanel("chats");
}

async function loadCreativeList() {
  const box = $("#creativeList");
  if (!box) return;
  box.innerHTML = '<div class="lib-empty">加载中…</div>';
  try {
    const [materials, ideas] = await Promise.all([
      api("/api/publish/creative?kind=material&limit=60"),
      api("/api/publish/creative?kind=idea&limit=60"),
    ]);
    state.creativeItems = (materials.items || []).concat(ideas.items || []);
    renderCreativeList();
  } catch (e) {
    box.innerHTML = '<div class="lib-empty">加载失败：' + esc(e.message) + "</div>";
  }
}

function renderCreativeList() {
  const box = $("#creativeList");
  const filt = state.creativeFilter;
  const rows = state.creativeItems.filter((it) => {
    if (filt === "all") return true;
    return it.kind === filt;
  });
  box.innerHTML = "";
  if (!rows.length) {
    box.innerHTML = '<div class="lib-empty">暂无条目。对话中 save_creative_item 或在桌面「素材与灵感」添加。</div>';
    return;
  }
  rows.forEach((it) => {
    const el = document.createElement("div");
    const sel = state.creativeSelected.has(it.item_id);
    el.className = "lib-item" + (sel ? " selected" : "");
    const label = it.kind_label || it.kind || "";
    const title = it.title || it.body_preview || it.item_id;
    el.innerHTML =
      '<div class="t">' + esc(title) + "</div>"
      + '<div class="m">' + esc(label) + " · " + esc(it.item_id) + "</div>";
    el.onclick = () => {
      if (state.creativeSelected.has(it.item_id)) state.creativeSelected.delete(it.item_id);
      else state.creativeSelected.add(it.item_id);
      renderCreativeList();
      const n = state.creativeSelected.size;
      $("#creativeHint").textContent = n
        ? "已选 " + n + " 条 · 可合并送对话或一键备稿"
        : "点击多选（可混选素材与想法），再合并送对话或备稿";
    };
    box.appendChild(el);
  });
}

function selectedCreativeIds() {
  return [...state.creativeSelected];
}

async function creativeComposeToChat() {
  const ids = selectedCreativeIds();
  if (!ids.length) {
    addTool("请在侧栏「素材」中先选择条目", true);
    switchSidePanel("creative");
    return;
  }
  try {
    const bundle = await api("/api/publish/creative/compose", {
      method: "POST",
      body: JSON.stringify({ item_ids: ids }),
    });
    fillInput(bundle.chat_prompt || "");
    switchSidePanel("chats");
  } catch (e) {
    addTool("合并失败：" + e.message, true);
  }
}

async function creativePrepareWork() {
  const ids = selectedCreativeIds();
  if (!ids.length) {
    addTool("请先多选素材/想法", true);
    switchSidePanel("creative");
    return;
  }
  try {
    const result = await api("/api/publish/creative/prepare", {
      method: "POST",
      body: JSON.stringify({
        item_ids: ids,
        platforms: ["weibo", "douyin", "bilibili", "xiaohongshu"],
      }),
    });
    const cards = result.cards || [];
    if (cards.length) {
      renderPublishConfirm(cards);
      scrollBottom();
      addTool("已从素材合并备稿 · work_id " + (result.work_id || ""), false);
    }
    switchSidePanel("chats");
    if (result.work_id) {
      state.selectedWorkId = result.work_id;
      loadWorksList();
    }
  } catch (e) {
    addTool("备稿失败：" + e.message, true);
  }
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
      if (payload.display === "publish_confirm" && Array.isArray(payload.cards) && payload.cards.length) {
        renderPublishConfirm(payload.cards);
        break;
      }
      if (payload.display === "publish_heat" && payload.analysis) {
        renderPublishHeat(payload.analysis);
        break;
      }
      if (payload.display === "publish_compare" && payload.comparison) {
        renderPublishCompare(payload.comparison);
        break;
      }
      if (payload.display === "audience_inference" && payload.inference) {
        addTool("观众画像推断：" + (payload.inference.summary || "").slice(0, 200), false);
        break;
      }
      if (payload.display === "creative_compose" && payload.chat_prompt) {
        addTool("已合并素材上下文，可在侧栏「素材」查看或继续对话", false);
        break;
      }
      if (!payload.ok) addTool("✗ " + payload.tool + " 失败：" + (payload.preview || "").slice(0, 160), true);
      break;
    }
    case "public.search": {
      if (payload.error) addTool(payload.error, true);
      else for (const source of payload.sources || []) addTool("公网来源 · " + source.title, false);
      break;
    }
    case "error": {
      addTool("错误：" + (payload.message || ""), true);
      break;
    }
    case "done": {
      if (state.currentBubble && (payload.reply || !state.currentBubble.dataset.raw)) {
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
  const body = { session: state.session, message: text };
  if (!publicQuery.hidden && publicQuery.value.trim()) body.public_query = publicQuery.value.trim();
  publicQuery.value = "";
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
      body: JSON.stringify(body),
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
document.querySelectorAll(".stab").forEach((btn) => {
  btn.onclick = () => switchSidePanel(btn.dataset.panel || "chats");
});
$("#worksRefresh").onclick = () => loadWorksList();
$("#workPrepare").onclick = () => prepareSelectedWork();
$("#workCompare").onclick = () => compareSelectedWork();
$("#creativeRefresh").onclick = () => loadCreativeList();
$("#creativeToChat").onclick = () => creativeComposeToChat();
$("#creativePrepare").onclick = () => creativePrepareWork();
document.querySelectorAll("#creativeFilter button").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll("#creativeFilter button").forEach((b) => b.classList.remove("on"));
    btn.classList.add("on");
    state.creativeFilter = btn.dataset.kind || "all";
    renderCreativeList();
  };
});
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
  if (managed) await signIn();
  await loadStatus();
  await loadPublishLaunchers(false);
  await loadSessions();
  if (params.get("session")) {
    await switchSession(state.session, "");
  } else {
    try {
      const data = await api("/api/sessions/agent:main%3Amain/messages?limit=40&include_images=0");
      if (data.messages && data.messages.length) {
        state.session = "agent:main:main";
        $("#toptitle").textContent = "主会话";
        (data.messages || []).forEach((m) => {
          if (m.role === "user") addMsg("user", (m.content || "") + (m.meta?.image_count ? "\n（附带 " + m.meta.image_count + " 张图片）" : ""));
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
  if (params.get("demo") === "compare" && DEMO_PUBLISH_COMPARE && DEMO_PUBLISH_COMPARE.kind === "publish_compare") {
    addMsg("user", "同一作品做个四平台对比图");
    renderPublishCompare(DEMO_PUBLISH_COMPARE);
    addMsg("assistant", "柱状图为最新快照，折线为近几日热度走势（演示数据 demo-work-001）。");
  }
  if (params.get("demo") === "analytics" && DEMO_PUBLISH_HEAT && DEMO_PUBLISH_HEAT.kind === "publish_heat") {
    addMsg("user", "分析一下各平台发布热度变化");
    renderPublishHeat(DEMO_PUBLISH_HEAT);
    addMsg("assistant", "以上为演示曲线（source=demo）。真实使用请在作品发布后录入各平台后台数据。");
  }
  if (params.get("demo") === "publish" && DEMO_PUBLISH_WORK && DEMO_PUBLISH_WORK.cards) {
    addMsg("user", "帮我把这篇同时发小红书、微博、抖音和 B 站");
    renderPublishConfirm(DEMO_PUBLISH_WORK.cards);
    addMsg("assistant", "四个平台各有一张确认卡。请分别勾选后再跳转；我不会代发。");
  }
  $("#input").focus();
})();
</script>
</body>
</html>
"""


def webchat_page() -> str:
    """把演示物流/发布确认卡注进页面，``?demo=orders`` / ``?demo=publish`` 无需经过模型。"""
    import json
    import tempfile
    from pathlib import Path

    from ..orders.providers import demo_shipments_json
    from ..publish.cards import demo_publish_card, demo_publish_work
    from ..publish.heat_analysis import analyze_publish_heat, compare_work_platforms, seed_demo_metrics

    demo_home = Path(tempfile.gettempdir()) / "pyclaw-webchat-demo-heat"
    demo_home.mkdir(parents=True, exist_ok=True)
    seed_demo_metrics(demo_home)
    demo_heat = analyze_publish_heat(demo_home, days=30)
    demo_compare = compare_work_platforms(demo_home, work_id="demo-work-001", days=30)

    page = WEBCHAT_HTML
    for anchor, value in (
        ("const DEMO_SHIPMENTS = null;", "const DEMO_SHIPMENTS = " + demo_shipments_json() + ";"),
        (
            "const DEMO_PUBLISH = null;",
            "const DEMO_PUBLISH = " + json.dumps(demo_publish_card(), ensure_ascii=False) + ";",
        ),
        (
            "const DEMO_PUBLISH_WORK = null;",
            "const DEMO_PUBLISH_WORK = " + json.dumps(demo_publish_work(), ensure_ascii=False) + ";",
        ),
        (
            "const DEMO_PUBLISH_HEAT = null;",
            "const DEMO_PUBLISH_HEAT = " + json.dumps(demo_heat, ensure_ascii=False) + ";",
        ),
        (
            "const DEMO_PUBLISH_COMPARE = null;",
            "const DEMO_PUBLISH_COMPARE = " + json.dumps(demo_compare, ensure_ascii=False) + ";",
        ),
    ):
        if anchor in page:
            page = page.replace(anchor, value, 1)
    return page
