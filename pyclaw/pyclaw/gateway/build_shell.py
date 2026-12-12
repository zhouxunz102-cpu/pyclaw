"""Grok Build 风格工作台外壳（在 WebChat 能力上改布局与视觉）。

布局：窄图标栏 | 会话/作品侧栏 | 主对话 | 右侧活动流（思考、联网搜索）。
桌面 ``pyclaw desktop`` 默认在独立应用窗口打开 ``/build?token=…``。
"""

from __future__ import annotations

from .webchat import webchat_page

# Grok Build / Cursor Agent 近似色板
_BUILD_VARS = """  :root{
    --bg:#0a0a0a; --panel:#141414; --panel2:#1a1a1a; --line:#2a2a2a;
    --text:#ececec; --muted:#8a8a8a; --accent:#a8f0c8; --accent2:#6eb6ff;
    --user:#1c1c1c; --danger:#f87171; --ok:#4ade80; --radius:10px;
    --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
    --icon-rail:52px; --activity-w:300px;
  }"""

_BUILD_LAYOUT_CSS = r"""
  body.build-shell{display:grid;grid-template-columns:var(--icon-rail) 260px minmax(0,1fr) var(--activity-w);
    overflow:hidden}
  body.build-shell #iconRail{grid-column:1;grid-row:1;background:#0f0f0f;border-right:1px solid var(--line);
    display:flex;flex-direction:column;align-items:center;padding:12px 0;gap:4px;min-height:0}
  body.build-shell #iconRail .logo{width:32px;height:32px;border-radius:8px;background:linear-gradient(135deg,#3d5afe,#00c853);
    color:#fff;font-weight:800;font-size:14px;display:flex;align-items:center;justify-content:center;margin-bottom:12px}
  body.build-shell #iconRail .ir{display:flex;flex-direction:column;align-items:center;gap:14px;flex:1;width:100%}
  body.build-shell #iconRail button.ib{width:40px;height:36px;border:0;border-radius:8px;background:transparent;
    color:var(--muted);cursor:pointer;font-size:16px;line-height:1}
  body.build-shell #iconRail button.ib:hover,body.build-shell #iconRail button.ib.on{background:var(--panel2);color:var(--text)}
  body.build-shell #iconRail .ir-foot{margin-top:auto;padding-bottom:8px;display:flex;flex-direction:column;gap:8px}
  body.build-shell #sidebar{grid-column:2;width:auto;flex:none;border-right:1px solid var(--line)}
  body.build-shell #main{grid-column:3;border-right:1px solid var(--line)}
  body.build-shell #brand h1{font-size:14px;font-weight:650}
  body.build-shell #brand .sub{font-size:10px}
  body.build-shell #topbar{height:46px;flex:0 0 46px;background:var(--bg);padding:0 20px}
  body.build-shell #toptitle{font-size:13px;font-weight:600;color:var(--text)}
  body.build-shell #modelPick{margin-left:12px;font-size:11px;padding:5px 10px;border-radius:8px;
    border:1px solid var(--line);background:var(--panel2);color:var(--text);max-width:220px}
  body.build-shell #composer{padding:10px 20px 18px;background:var(--bg);border-top:1px solid var(--line)}
  body.build-shell #composer .box{max-width:920px;border-radius:22px;border:1px solid #333;background:var(--panel2);
    padding:6px 6px 6px 14px;align-items:flex-end}
  body.build-shell #composer .box textarea{font-size:14px;line-height:1.45}
  body.build-shell #composer .box #attachImg{flex:0 0 auto;border:0;background:transparent;color:var(--muted);
    cursor:pointer;font-size:18px;padding:8px 6px;border-radius:12px}
  body.build-shell #composer .box #attachImg:hover{color:var(--text);background:#252525}
  body.build-shell #send{border-radius:16px;padding:8px 18px;background:var(--text);color:#0a0a0a}
  body.build-shell #send:hover{filter:brightness(.92)}
  body.build-shell #activity{grid-column:4;background:var(--panel);display:flex;flex-direction:column;min-height:0}
  body.build-shell #activityHead{padding:14px 14px 10px;border-bottom:1px solid var(--line);font-size:12px;font-weight:650}
  body.build-shell #activitySub{font-size:10px;color:var(--muted);font-weight:400;margin-top:3px}
  body.build-shell #activityLog{flex:1;overflow:auto;padding:10px 12px;font-size:11.5px;line-height:1.55;color:var(--muted);
    font-family:var(--mono);white-space:pre-wrap;word-break:break-word}
  body.build-shell #activityLog .chunk{margin-bottom:10px;padding:8px 10px;border-radius:8px;background:var(--panel2);
    border:1px solid var(--line)}
  body.build-shell #activityLog .chunk.reasoning{border-left:2px solid #a78bfa}
  body.build-shell #activityLog .chunk.search{border-left:2px solid var(--accent2)}
  body.build-shell #foot{display:none}
  body.build-shell .attach-preview{display:flex;gap:6px;flex-wrap:wrap;max-width:920px;margin:0 auto 8px}
  body.build-shell .attach-preview img{height:48px;border-radius:8px;border:1px solid var(--line)}
"""

_ICON_RAIL = r"""<nav id="iconRail" aria-label="工作台导航">
  <div class="logo" title="PyClaw 工作台">P</div>
  <div class="ir">
    <button type="button" class="ib on" data-panel="chats" title="对话">💬</button>
    <button type="button" class="ib" data-panel="works" title="作品">📁</button>
    <button type="button" class="ib" data-panel="creative" title="素材">✨</button>
  </div>
  <div class="ir-foot">
    <button type="button" class="ib" id="openClassic" title="经典 Web 全功能页">🌐</button>
  </div>
</nav>
"""

_ACTIVITY = r"""<aside id="activity" aria-label="活动">
  <div id="activityHead">活动<div id="activitySub">思考过程 · 联网搜索</div></div>
  <div id="activityLog"></div>
</aside>
"""

_ACTIVITY_JS = r"""
function appendActivity(text, kind) {
  const log = document.getElementById("activityLog");
  if (!log || !text) return;
  const el = document.createElement("div");
  el.className = "chunk " + (kind || "");
  el.textContent = text;
  log.appendChild(el);
  log.scrollTop = log.scrollHeight;
}
function clearActivity() {
  const log = document.getElementById("activityLog");
  if (log) log.innerHTML = "";
}
let pendingImages = [];
function renderAttachPreview() {
  let row = document.getElementById("attachPreview");
  const composer = document.getElementById("composer");
  if (!composer) return;
  if (!row) {
    row = document.createElement("div");
    row.id = "attachPreview";
    row.className = "attach-preview";
    composer.insertBefore(row, composer.querySelector(".box"));
  }
  row.innerHTML = "";
  pendingImages.forEach((src) => {
    const img = document.createElement("img");
    img.src = src;
    img.alt = "附件";
    row.appendChild(img);
  });
}
async function pickImages() {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/*";
  input.multiple = true;
  input.onchange = async () => {
    const files = Array.from(input.files || []).slice(0, 4 - pendingImages.length);
    for (const file of files) {
      const data = await new Promise((res, rej) => {
        const r = new FileReader();
        r.onload = () => res(String(r.result || ""));
        r.onerror = rej;
        r.readAsDataURL(file);
      });
      pendingImages.push(data);
    }
    pendingImages = pendingImages.slice(0, 4);
    renderAttachPreview();
  };
  input.click();
}
async function loadModelPick() {
  const sel = document.getElementById("modelPick");
  if (!sel) return;
  try {
    const data = await api("/api/models");
    const list = (data.models || []).filter((m) => !m.generative);
    sel.innerHTML = "";
    list.forEach((m) => {
      const o = document.createElement("option");
      o.value = m.id || "";
      o.textContent = m.name || m.id || m.model;
      if (data.priority && data.priority.chat === o.value) o.selected = true;
      sel.appendChild(o);
    });
    sel.onchange = () => {
      if (!sel.value) return;
      api("/api/models/priority", {
        method: "POST",
        body: JSON.stringify({ chat: sel.value }),
      }).catch(() => {});
    };
  } catch (e) { /* optional */ }
}
"""

_SSE_PATCH = r"""
    case "message.reasoning": {
      appendActivity(payload.text || "", "reasoning");
      break;
    }
    case "search.progress": {
      const bit = payload.query || payload.status || payload.message || payload.phase || "";
      appendActivity(bit || JSON.stringify(payload), "search");
      break;
    }
"""

_COMPOSER_PATCH = (
    '<textarea id="input" rows="1" placeholder="'
    'Plan, @ for context, / for commands（Enter 发送 / Shift+Enter 换行）"></textarea>\n'
    '      <button type="button" id="attachImg" title="添加图片">🖼</button>\n'
    '      <button id="send">发送</button>'
)

_SEND_PATCH = r"""
  const body = { session: state.session, message: text };
  if (pendingImages.length) body.images = pendingImages.slice();
  pendingImages = [];
  renderAttachPreview();
"""


def build_shell_page() -> str:
    page = webchat_page()
    page = page.replace("<body>", '<body class="build-shell">', 1)
    # 覆盖 :root 变量块（webchat 第一段样式）
    start = page.find(":root{")
    end = page.find("*{box-sizing", start)
    if start >= 0 and end > start:
        page = page[:start] + _BUILD_VARS + "\n  " + page[end:]
    page = page.replace(
        "@media(max-width:720px){#sidebar{display:none}}",
        _BUILD_LAYOUT_CSS + "\n  @media(max-width:900px){body.build-shell #activity{display:none}}"
        "\n  @media(max-width:720px){#sidebar{display:none}}",
        1,
    )
    page = page.replace("<aside id=\"sidebar\">", _ICON_RAIL + "\n<aside id=\"sidebar\">", 1)
    page = page.replace("</main>", "</main>\n" + _ACTIVITY, 1)
    page = page.replace(
        '<div id="toptitle">新对话</div>',
        '<div id="toptitle">新对话</div>\n    <select id="modelPick" aria-label="对话模型"></select>',
        1,
    )
    page = page.replace(
        '<textarea id="input" rows="1" placeholder="让 PyClaw 做点什么…（Enter 发送 / Shift+Enter 换行）"></textarea>\n'
        '      <button id="send">发送</button>',
        _COMPOSER_PATCH,
        1,
    )
    page = page.replace(
        "/* ---------------- 流式对话 ---------------- */",
        _ACTIVITY_JS + "\n/* ---------------- 流式对话 ---------------- */",
        1,
    )
    page = page.replace('case "message.delta":', _SSE_PATCH + '\n    case "message.delta":', 1)
    page = page.replace(
        "const body = { session: state.session, message: text };",
        _SEND_PATCH.strip(),
        1,
    )
    page = page.replace(
        "state.currentBubble = addMsg(\"assistant\", \"\");",
        "clearActivity();\n  state.currentBubble = addMsg(\"assistant\", \"\");",
        1,
    )
    page = page.replace(
        'document.querySelectorAll(".stab").forEach((btn) => {',
        'document.querySelectorAll("#iconRail button.ib[data-panel]").forEach((btn) => {\n'
        '  btn.onclick = () => {\n'
        '    switchSidePanel(btn.dataset.panel || "chats");\n'
        '    document.querySelectorAll("#iconRail button.ib[data-panel]").forEach((b) => '
        'b.classList.toggle("on", b === btn));\n'
        '  };\n});\n'
        'const classic = document.getElementById("openClassic");\n'
        'if (classic) classic.onclick = () => {\n'
        '  const q = TOKEN ? "?token=" + encodeURIComponent(TOKEN) : "";\n'
        '  window.open("/" + q, "_blank");\n'
        '};\n'
        'const attachBtn = document.getElementById("attachImg");\n'
        'if (attachBtn) attachBtn.onclick = pickImages;\n'
        'document.querySelectorAll(".stab").forEach((btn) => {',
        1,
    )
    page = page.replace(
        "await loadStatus();",
        "await loadStatus();\n  await loadModelPick();",
        1,
    )
    page = page.replace("<title>PyClaw</title>", "<title>PyClaw · 工作台</title>", 1)
    page = page.replace("<h1>PyClaw</h1>", "<h1>工作台</h1>", 1)
    page = page.replace(
        '<div class="sub">本地优先个人 AI 助手 · Python</div>',
        '<div class="sub">Grok Build 布局 · 本机网关</div>',
        1,
    )
    return page