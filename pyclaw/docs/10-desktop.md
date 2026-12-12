# PyClaw 桌面客户端

PyClaw 桌面客户端默认打开 **Tk 桌面工作台**（图标栏、会话侧栏、主对话与右侧活动面板）。可选 **``--ui build``** 在浏览器中打开 Grok Build 布局页（``/build``），适合对照调试 Web 界面。

## Windows 安装

先安装带 Tcl/Tk 组件的 Python 3.10 或更新版本。在源码目录打开 PowerShell：

    python -m pyclaw install-desktop

在图形安装向导中选择以下一种模式。默认安装到 %LOCALAPPDATA%\PyClaw，双击该目录中的 PyClaw.pyw 或 Start-PyClaw.cmd 打开。

- **个人使用**：从本机直接进入工作台。应用管理自己的本机网关和数据，不显示账号申请、密码或令牌页面。关闭应用时停止内置网关。个人数据保存在安装目录的 `data\personal`。
- **团队使用**与 **WebChat 网页端** 当前已默认停用（`features.team` / `features.webchat` 为 false）。请使用桌面工作台。

个人模式使用一个仅在进程内使用的临时连接凭据保护本机 HTTP 端口，用户无需填写。

## 源码启动

从包含 `pyproject.toml` 与 `pyclaw` 包的源码目录：

    python -m pyclaw desktop --home .pyclaw

将启动**个人桌面工作台**（Tk 界面，内置本机网关）。若要在浏览器中打开 Grok Build 布局：

    python -m pyclaw desktop --home .pyclaw --ui build

另开终端仅启动 API 网关（无网页聊天）：

    python -m pyclaw run --home .pyclaw

## 使用

- 最左侧图标栏切换对话、作品与素材；会话侧栏可新建对话并切换历史。Ctrl+N 新建对话，Ctrl+Enter 发送消息。
- 输入框支持 **Ctrl+V 粘贴截图/图片**（最多 4 张）；发送栏 **「语音」** 需可选依赖 `uv sync --extra desktop-voice`，或系统 **Win+H** 听写。
- 已粘贴的图片可点击缩略图放大，发送前可移除。安装 Pillow 时支持更多图片格式的预览和压缩。旧图片不会反复发给模型，后续轮次仍可参考当时的文字内容。需要模型再次查看图片时，可重新附上。
- 回复的标题、列表、表格和来源链接按最终内容渲染。上下文预算会预留系统提示词、工具说明和模型输出空间，优先保留最近完整轮次。
- 回复 **流式** 输出；正文里的 `https://`、Markdown 链接与引用 `[1]` 可点击打开浏览器。
- 多用户模式会显示独立的公网关键词输入框。关键词发送到公网搜索服务，业务问题继续由网关按当前用户权限检索。
- 右侧活动面板显示工具状态和公网来源。可从顶部「活动」或「设置 → 界面」切换。
- 「设」或顶部「设置」打开模型接入、用量与连接；「联」打开社交渠道集成。参阅 [集成与模型配置](11-integrations-and-models.md)。
- 「帮」或顶部「帮助」查看快捷方式与文档链接。
如果 Python 缺少 Tkinter，安装带 Tcl/Tk 组件的 Python 后再启动客户端。

若要重新启用 WebChat 或团队模式，在 `config.json` 中将 `features.webchat` / `features.team` 设为 `true`（团队模式另需 `gateway.managed_access`）。

## 联网搜索

默认 `search.mode` 为 **`llm`**：由当前接入的大模型自带联网（如 DeepSeek `deepseek_web_search`、Kimi `$web_search`、百炼 `enable_search`、xAI `search_parameters`），不再走本地必应抓取。

若需恢复旧行为（助手工具 `web_search` + 必应/SearXNG），在 `config.json` 设置：

```json
"search": {
  "mode": "local",
  "provider": "bing_cn",
  "searxng_url": "http://192.168.1.10:8080",
  "fallback_provider": ""
}
```

访问境外 DuckDuckGo 时在 `.env` 配置 `HTTPS_PROXY`（见 `.env.example`）。
