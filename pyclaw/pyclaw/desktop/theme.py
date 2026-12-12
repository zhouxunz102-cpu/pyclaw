"""桌面工作台共享字体、颜色和控件样式。"""

from __future__ import annotations

from tkinter import font, ttk

FONT = "Segoe UI Variable Text"
READ_FONT = "Microsoft YaHei UI"
READ_SIZE = 11
MONO_FONT = "Sarasa Term SC"

# 默认窗口：约 16:10，侧栏适中、对话区更宽
DEFAULT_WIDTH = 1320
DEFAULT_HEIGHT = 820
MIN_WIDTH = 1024
MIN_HEIGHT = 640

ICON_RAIL_WIDTH = 52
SESSION_RAIL_WIDTH = 252
ACTIVITY_WIDTH = 248

PALETTE = {
    "paper": "#f6f7f8",
    "white": "#ffffff",
    "line": "#dfe2e5",
    "text": "#171b21",
    "muted": "#4d5661",
    "rail": "#f4f5f6",
    "rail_hover": "#e9ebed",
    "rail_text": "#151b23",
    "rail_muted": "#4b5664",
    "accent": "#365bc3",
    "accent_hover": "#2849a5",
    "accent_soft": "#e8efff",
    "active": "#e2e5e8",
    "error": "#a7363b",
    "user_bg": "#f0f2f7",
    "activity": "#f3f5f6",
    "icon_rail": "#eef0f2",
    "icon_active": "#e0e3e6",
    "link": "#245697",
    "on_accent": "#ffffff",
}


# 将原生控件、数据表格和设置页统一到同一套视觉主题。
def apply_desktop_theme(root) -> None:
    families = {name.casefold() for name in font.families(root)}
    ui_family = FONT if FONT.casefold() in families else font.nametofont("TkDefaultFont", root).actual("family")
    mono_family = MONO_FONT if MONO_FONT.casefold() in families else (
        next((name for name in ("Cascadia Mono", "Consolas") if name.casefold() in families),
             font.nametofont("TkFixedFont", root).actual("family"))
    )
    root.option_add("*Font", (ui_family, 10))
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        font.nametofont(name, root).configure(family=ui_family, size=10)
    font.nametofont("TkFixedFont", root).configure(family=mono_family, size=10)

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", background=PALETTE["paper"], foreground=PALETTE["text"], font=(ui_family, 10))
    style.configure("TButton", padding=(10, 5), background=PALETTE["white"], bordercolor=PALETTE["line"])
    style.map("TButton", background=[("pressed", PALETTE["active"]), ("active", PALETTE["accent_soft"])])
    for name in ("TEntry", "TCombobox"):
        style.configure(name, padding=4, fieldbackground=PALETTE["white"], bordercolor=PALETTE["line"])
    style.map("TCombobox", fieldbackground=[("readonly", PALETTE["white"]), ("disabled", PALETTE["paper"])])
    style.configure("TNotebook", borderwidth=0)
    style.configure("TNotebook.Tab", padding=(13, 7), borderwidth=0, background=PALETTE["rail"])
    style.map("TNotebook.Tab", background=[("selected", PALETTE["white"]), ("active", PALETTE["accent_soft"])])
    style.configure("Treeview", fieldbackground=PALETTE["white"], background=PALETTE["white"],
                    rowheight=max(25, font.nametofont("TkDefaultFont", root).metrics("linespace") + 10))
    style.map("Treeview", background=[("selected", PALETTE["active"])], foreground=[("selected", PALETTE["text"])])
    style.configure("History.Treeview", background=PALETTE["rail"], fieldbackground=PALETTE["rail"],
                    borderwidth=0, relief="flat", font=(READ_FONT, 11),
                    rowheight=max(37, font.nametofont("TkDefaultFont", root).metrics("linespace") + 17))
    style.configure("Treeview.Heading", padding=(7, 5), background=PALETTE["rail"], font=(ui_family, 10, "bold"))

RAIL_PANEL = {
    "bg": PALETTE["rail"],
    "hover": PALETTE["rail_hover"],
    "text": PALETTE["text"],
    "muted": PALETTE["rail_muted"],
    "accent": PALETTE["accent"],
    "line": PALETTE["line"],
}


def center_window(root, width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT) -> None:
    root.update_idletasks()
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    margin = 48
    w = min(width, max(MIN_WIDTH, screen_w - margin))
    h = min(height, max(MIN_HEIGHT, screen_h - margin))
    x = max(0, (screen_w - w) // 2)
    y = max(0, (screen_h - h) // 2)
    root.geometry(f"{w}x{h}+{x}+{y}")