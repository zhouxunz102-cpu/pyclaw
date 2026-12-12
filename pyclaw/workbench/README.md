# PyClaw Windows 工作台

在项目根目录双击 `Start-Workbench.cmd`。它使用当前项目的 `.venv` 和旧工作台的 `.pyclaw-desktop-dev` 目录。窗口退出后本机网关及采集线程随之关闭。单独打开 Rust 可执行文件无法启动后端。

## 首次构建

需要 Windows x64、WebView2、Visual Studio C++ 构建工具、Rust MSVC、Node.js 和 Python 3.12。在包含 pyproject.toml 的 pyclaw 目录执行以下 PowerShell 命令。

```powershell
uv sync --extra desktop-dnd --extra dev
Set-Location workbench
npm.cmd ci
npm.cmd run build
$env:Path = "$HOME\.cargo\bin;$env:Path"
cargo build --manifest-path src-tauri/Cargo.toml
Set-Location ..
.venv\Scripts\python.exe -B -m pyclaw desktop --ui tauri --home .pyclaw-desktop-dev
```

可用 `--ui tk` 进入旧界面，`--ui build` 进入原浏览器界面。为保持数据一致，切换前关闭当前工作台并使用同一个 `--home`。已安装的旧个人版使用安装目录下的 `data/personal`，也可把该路径传给 `--home`。本次没有迁移数据库。

团队模式使用 `desktop --team-url https://团队网关地址`。启动后可注册或登录，服务器需启用团队和托管访问。团队工作台按网关能力提供会话、授权资料、模型及平台账号。不会把个人作品库、个人记忆或本机定时任务作为团队数据展示。

## 功能入口

- 在对话框按加号上传图片或文本文件，按地球图标填写单独的公开检索词。在右侧选择模型和该模型支持的推理级别。账号读取选择在每次发送后清空。
- 在素材与灵感中拖放、粘贴或选择图片，双击放大。编辑后点击保存。可勾选多条素材添加到对话或生成分平台备稿。
- 在作品详情中核对文案并打开对应发布页面。发布后手动确认，或在小红书登记笔记长链接和带本地时间的发布时间。打开页面不会自动执行最终发布。
- 数据分析按单篇小红书笔记显示真实快照。导入每行使用 `时间,阅读,点赞,评论,分享,收藏`，不含表头。时间示例为 `2026-12-10T18:30:00+08:00`。
- 自动采集需要授权的本机适配器，详见 [采集接口](../docs/小红书笔记定时统计.md)。在设置页保存端口后重启。环境变量 PYCLAW_XHS_METRICS_PORT 优先于保存的端口。端口已配置只表示已有地址，实际采集结果见计划列表。
- 预览仅允许从当前数据目录的 creative-media 加载图片。旧素材引用的外部文件仍保留原路径。

## 验收与截图

```powershell
.venv\Scripts\python.exe -B -m pytest -q
.venv\Scripts\python.exe -B workbench/verify.py
Set-Location workbench
node gallery.mjs
```

桌面验收通过 WebView2 测试端口连接两次独立的 Tauri 窗口。临时目录中使用本地模拟模型、测试账号、样例笔记及合成快照。截图位于 [工作台图册](../screenshots/index.html)。验收不调用真实平台授权或发送接口。

## 实现位置

- `src-tauri/src/main.rs` 负责原生窗口、WebView 存储和导航限制。
- `../pyclaw/desktop/studio.py` 负责回环服务、会话密钥、图片和网关调用。原始网关令牌仅保存在 Python 进程中。
- `main.tsx` 管理侧栏、登录、会话和流式对话。图文编辑与趋势在 `library.tsx`，账号、模型和设置在 `manage.tsx`。
- `api.ts` 处理本机请求和分段解码。`style.css` 定义视觉样式和紧凑窗口布局。
