"""网关根路径：未启用 WebChat 时的说明页。"""

from __future__ import annotations

API_LANDING_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>PyClaw Gateway</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 36rem; margin: 3rem auto; padding: 0 1rem; color: #1c1c1c; }
    p { line-height: 1.6; color: #444; }
    code { background: #f3f3f1; padding: 2px 6px; border-radius: 4px; }
  </style>
</head>
<body>
  <h1>PyClaw 网关</h1>
  <p>当前未启用网页聊天（WebChat）。请使用<strong>桌面工作台</strong>（<code>python -m pyclaw desktop</code> 或安装后的 PyClaw.pyw）进行对话与自媒体操作。</p>
  <p>REST / SSE API 仍在本端口可用（如 <code>/api/chat/stream</code>、<code>/health</code>）。</p>
</body>
</html>
"""