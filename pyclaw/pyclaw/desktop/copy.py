"""桌面界面文案（集中管理，便于改写）。"""

from __future__ import annotations

APP_TITLE = "PyClaw 工作台"
WINDOW_TAGLINE = "写稿、备稿、发布前确认"

STATUS_OFF = "未连接"
STATUS_ON = "已连接"
STATUS_ON_PERSONAL = "已连接 · 个人模式"

EMPTY_TRANSCRIPT = "暂无消息。"
EMPTY_HINT = "在下方输入内容并发送。"

NEW_THREAD_NAME = "新对话"
UNTITLED_SESSION = "未命名对话"
UNTITLED_WORK = "（无标题）"

MODEL_PREFIX = "模型 · "

# 图标栏：(一字标, 悬停提示)
NAV_ICON = {
    "chats": ("聊", "对话"),
    "works": ("稿", "作品库"),
    "creative": ("材", "素材与想法"),
    "integrations": ("联", "社交渠道"),
    "settings": ("设", "设置"),
    "help": ("帮", "帮助"),
}

# 侧栏主区：(标题, 副标题)
NAV_PANEL = {
    "chats": ("对话", "历史会话"),
    "works": ("作品", "发布前请本人确认"),
    "creative": ("素材", "文件与灵感"),
}

BTN_NEW_CHAT = "＋  新建对话"
BTN_SEND = "发送"
BTN_ACTIVITY = "活动"
BTN_SETTINGS = "设置"
BTN_HELP = "帮助"
BTN_DELETE_THREAD = "删除对话"
RECENT_THREADS = "最近对话"

SEARCH_PUBLIC_LABEL = "公网搜索"
SEARCH_PUBLIC_HINT = "交给模型自带联网检索（可公开关键词）"
BTN_VOICE = "语音"
PASTE_IMAGE_HINT = "已贴入 {n} 张（自动压缩，最多 4 张）"
EXTERNAL_ACCOUNT = "外部账号（只读）"
EXTERNAL_HINT = "仅本轮生效，原文不写入长期记忆"
PRIORITY_IMAGE_GEN = "默认生图/视频"
IMAGE_GEN_NONE = "未设置"

ACTIVITY_TITLE = "活动"
ACTIVITY_SUB = "工具调用与来源"

# —— 作品侧栏 ——
WORKS_REFRESH = "刷新"
WORKS_ADAPT = "按人设分平台"
WORKS_PREPARE = "打开发布确认卡"
WORKS_COMPARE = "四平台对比"
WORKS_INFER = "爆款推断观众画像"
WORKS_FULL_WINDOW = "打开完整作品库…"
WORKS_DLG_TITLE = "作品"
WORKS_SELECT_HINT = "请先选择一条作品。"
WORKS_NO_CARDS = "没有生成确认卡。"
WORKS_INFER_TITLE = "观众画像"
WORKS_PREPARE_FAIL = "备稿失败"

# —— 素材侧栏 ——
CREATIVE_FILTER = (("全部", "all"), ("素材", "material"), ("想法", "idea"))
CREATIVE_MULTI_HINT = "Ctrl/Shift 多选，可跨类型合并"
CREATIVE_TO_CHAT = "多选合并送对话"
CREATIVE_PREPARE = "多选一键备稿"
CREATIVE_FULL = "打开完整素材窗口…"
CREATIVE_DLG_TITLE = "素材"
CREATIVE_SELECT_HINT = "请多选至少一条素材或想法。"
CREATIVE_MERGE_FAIL = "合并失败"
CREATIVE_PREPARE_FAIL = "备稿失败"

# —— 帮助 / 设置 ——
HELP_TITLE = "帮助 · PyClaw"
HELP_SHORTCUTS = "键盘快捷方式"
HELP_WORKBENCH = "自媒体工作台"
HELP_WORKBENCH_BODY = (
    "左侧图标栏可切换对话、作品库与素材；备稿与发布确认卡在对话区展示。\n"
    "不会在未确认的情况下自动发布，请在确认卡或平台页面完成最后一步。"
)
HELP_DOCS = "文档"
DOC_DESKTOP = "桌面客户端说明"
DOC_MODELS = "集成与模型配置"
DOC_ARCH = "架构概览"

SETTINGS_TITLE = "设置 · PyClaw"
TAB_MODEL = "模型"
TAB_CONNECT = "连接"
TAB_UI = "界面"
GATEWAY_ADDR = "网关地址"
DATA_HOME = "数据目录"
OPEN_DATA_DIR = "打开数据目录"
PERSONAL_GATEWAY_NOTE = "个人模式使用本机内置网关，关闭应用后停止。"
UI_ACTIVITY = "显示右侧活动面板（工具调用与公网来源）"

INSTALL_TITLE = "安装 PyClaw"
INSTALL_HEAD = "安装个人工作台"
INSTALL_BODY = "安装后双击 PyClaw.pyw 进入本机工作台（内置网关，无需 WebChat 或团队登录）。"
INSTALL_DIR = "安装目录"
INSTALL_BTN = "安装"
INSTALL_FAIL = "安装失败"
INSTALL_OK = "安装完成"

CONNECT_FAIL_TITLE = "连接失败"
LAUNCH_FAIL = (
    "请使用：python -m pyclaw desktop，或已安装的 PyClaw.pyw。\n"
    "团队模式与手动连接入口已关闭。"
)

DELETE_THREAD_TITLE = "删除对话"
DELETE_THREAD_BODY = "确定删除当前对话及全部消息？"

LOADING = {
    "open": "正在打开…",
    "history": "正在加载历史…",
    "sessions": "正在加载对话列表…",
    "delete": "正在删除…",
}

PUBLISH_CONFIRM_KICKER = "发布前确认"
PUBLISH_CHECK = "我已核对，准备在对应平台本人发布"
PUBLISH_OPEN_LABEL = "去打开发布页"
PUBLISH_COPY_BTN = "复制文案"
PUBLISH_OPEN_FOLDER = "打开素材文件夹"
PUBLISH_FOOTNOTE = "助手不会在未勾选确认时代为发布；在平台点「发送/发布」后由你本人完成。"
PUBLISH_GROUP_KICKER = "同一作品 · {n} 个平台"
PUBLISH_NEED_CHECK = "请先勾选确认，再打开发布页。"
PUBLISH_COPIED = "全文已复制到剪贴板，可在平台粘贴。"

SHORTCUT_ROWS = (
    ("Ctrl+N", "新建对话"),
    ("Ctrl+Enter", "发送消息"),
)

HELP_OPEN_EXT = "用记事本打开"
HELP_OPEN_FAIL = "打开文件"
HELP_READ_FAIL = "无法读取文档："
HELP_DOC_MISSING = "文档"
HELP_DATA_LABEL = "数据目录："

SETTINGS_PROCESSING = "正在处理…"
SETTINGS_RECONNECT = "切换连接…"
SETTINGS_SIDEBAR = "侧栏与面板"
SETTINGS_TEAM_NOTE = "团队模式通过 HTTPS 连接管理员配置的网关。"

DOC_OPEN_FAIL_TITLE = "打开文件"

INSTALL_OK_BODY = "双击以下文件打开 PyClaw：\n{launcher}"

UNTITLED_MATERIAL = "（素材）"

COMPARE_KICKER = "同一作品 · 四平台对比"
PUBLISH_OPEN_FAIL = "打开发布"
PUBLISH_EACH_CHECK = "每个平台需分别勾选并跳转；助手不会代发。"
