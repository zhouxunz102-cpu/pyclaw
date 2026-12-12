"""使用 Tk 创建独立的 PyClaw 桌面工作区。"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from . import copy as ui
from .client import GatewayClient, GatewayError
from .creative_library import CreativeLibraryPanel
from .attach_preview import AttachPreviewStrip
from .clipboard_image import clipboard_image_data_url
from .image_compress import compress_image_data_url
from .media_util import file_to_data_url
from .open_link import open_browser_url
from .transcript_format import inline_parts, markdown_blocks, plainize_markdown
from .help_window import HelpWindow
from .integrations import IntegrationPanel
from .settings_window import SettingsWindow
from .theme import (
    apply_desktop_theme,
    READ_FONT,
    READ_SIZE,
    ACTIVITY_WIDTH,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    FONT,
    ICON_RAIL_WIDTH,
    MIN_HEIGHT,
    MIN_WIDTH,
    PALETTE,
    SESSION_RAIL_WIDTH,
    center_window,
)

_HTTP_URL = re.compile(r"https?://[^\s\]\)>'\"，。；：！？、（）【】]+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\)]+)\)")
from .works_library import WorksLibraryPanel
EMPTY_TRANSCRIPT = ui.EMPTY_TRANSCRIPT
STAGE_LABEL = {
    "placed": "待发货",
    "in_transit": "运输中",
    "arriving_today": "今日到达",
    "delivered": "已送达",
    "delayed": "延误",
    "cancelled": "已取消",
}
STAGE_COLOR = {
    "placed": ("#1d4e89", "#e8f0fe"),
    "in_transit": ("#0e7490", "#e6f6f8"),
    "arriving_today": ("#92400e", "#fbf3d5"),
    "delivered": ("#1d684c", "#e7f6ef"),
    "delayed": ("#9a3412", "#fde8d8"),
    "cancelled": ("#9d3b2e", "#fde8e6"),
}
SOURCE_LABEL = {
    "mock": "演示数据",
    "email": "来自发货邮件",
    "taobao_orders_page": "淘宝订单页",
}


class Desktop:
    # 设置界面状态，创建窗口并启动非阻塞事件轮询。
    def __init__(self, root: tk.Tk, url: str, *, local_client: GatewayClient | None = None,
                 team_only: bool = False):
        self.root = root
        self.url = url
        self.client: GatewayClient | None = None
        self.local_client = local_client
        self.team_only = team_only
        self.managed = False
        self.job = False
        self.events: queue.Queue = queue.Queue()
        self.sessions: list[dict] = []
        self.current = ""
        self.reply_started = False
        self.received_delta = False
        self.follow_tail = True
        self.status = tk.StringVar(value=ui.STATUS_OFF)
        self.thread_name = tk.StringVar(value=ui.NEW_THREAD_NAME)
        self.public_query = tk.StringVar()
        self.readable_accounts: list[dict] = []
        self.activity_visible = False
        self.settings: tk.Toplevel | None = None
        self.app_settings: SettingsWindow | None = None
        self.help_window: HelpWindow | None = None
        self.integrations: IntegrationPanel | None = None
        self.section = "chats"
        self.library_section = "works"
        self.works_library: WorksLibraryPanel | None = None
        self.creative_library: CreativeLibraryPanel | None = None
        self.model_id = "default"
        self.model_options: list[dict] = []
        self.default_chat_model = "default"
        self.pending_files: dict[Path, str] = {}
        self.voice_active = False
        self.launcher_home = Path.home() / ".pyclaw"
        self._launchers_snapshot: dict | None = None
        self.pending_images: list[str] = []
        self.citation_urls: list[str] = []
        self._link_urls: dict[str, str] = {}
        self._link_counter = 0
        self._reply_chunks: list[str] = []
        self._pending_publish_cards: list[dict] = []
        self._reasoning_banner = False
        self._reasoning_chars = 0

        root.title(ui.APP_TITLE)
        root.minsize(MIN_WIDTH, MIN_HEIGHT)
        root.configure(bg=PALETTE["paper"])
        apply_desktop_theme(root)
        self._build()
        center_window(root, DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self._new_session()
        root.bind("<Control-n>", self._new_session)
        root.bind("<Control-Return>", self._send)
        root.after(30, self._poll)

    def connect_on_launch(self):
        if self.local_client:
            client = self.local_client
            self._work("connected", lambda: self._connection_info(client), ui.LOADING["open"])
        else:
            messagebox.showerror(ui.APP_TITLE, ui.LAUNCH_FAIL, parent=self.root)
            self.root.after(100, self.root.destroy)

    # 获取当前连接的模式、会话和本人已绑定的可读账号。
    def _connection_info(self, client):
        info, sessions = client.overview()
        if self.team_only and not info.get("managed_access"):
            raise GatewayError("团队客户端需要连接已启用多用户的网关")
        accounts = client.json("/api/integrations").get("readable_accounts", [])
        models = client.json("/api/models")
        return client, info, sessions, accounts, models

    # 创建统一的文本标签。
    def _label(self, parent, text="", *, variable=None, size=10, weight="normal",
               background="paper", foreground="text"):
        options = {"textvariable": variable} if variable else {"text": text}
        return tk.Label(parent, **options, bg=PALETTE[background], fg=PALETTE[foreground],
                        font=(FONT, size, weight), anchor="w")

    # 创建实心、侧栏或线框操作按钮，并在指针经过时轻轻变色。
    def _button(self, parent, text, action, *, primary=False, rail=False, ghost=False):
        if primary:
            bg, fg, hover = "accent", "on_accent", "accent_hover"
        elif rail:
            bg, fg, hover = "white", "text", "rail_hover"
        elif ghost:
            bg, fg, hover = "paper", "text", "active"
        else:
            bg, fg, hover = "white", "text", "active"
        button = tk.Button(
            parent, text=text, command=action, font=(FONT, 10, "bold"),
            bg=PALETTE[bg], fg=PALETTE[fg],
            activebackground=PALETTE[hover], activeforeground=PALETTE[fg],
            disabledforeground=PALETTE["rail_muted"] if primary or rail else PALETTE["muted"],
            relief="flat", cursor="hand2", borderwidth=0, padx=14, pady=9,
            highlightthickness=1 if ghost or rail else 0,
            highlightbackground=PALETTE["line"], highlightcolor=PALETTE["line"],
        )

        # 悬停只改变可用按钮的底色。
        def enter(_event):
            if str(button.cget("state")) != "disabled":
                button.configure(bg=PALETTE[hover])

        # 指针离开后恢复原来的底色。
        def leave(_event):
            button.configure(bg=PALETTE[bg])

        button.bind("<Enter>", enter)
        button.bind("<Leave>", leave)
        return button

    def _icon_rail_button(self, parent, text: str, command, *, tip: str = ""):
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            font=(FONT, 10),
            width=3,
            relief="flat",
            bg=PALETTE["icon_rail"],
            fg=PALETTE["rail_muted"],
            activebackground=PALETTE["icon_active"],
            activeforeground=PALETTE["rail_text"],
            cursor="hand2",
            borderwidth=0,
            pady=9,
        )
        btn.pack(fill="x", padx=7, pady=3)
        if tip:
            btn.bind("<Enter>", lambda _e: self.status.set(tip))
            btn.bind("<Leave>", lambda _e: self.status.set(ui.STATUS_ON if self.client else ui.STATUS_OFF))
        return btn

    # 组装会话导航、主对话区和活动面板。
    def _build(self):
        root = self.root
        root.grid_rowconfigure(0, weight=1)
        root.grid_columnconfigure(0, minsize=ICON_RAIL_WIDTH)
        root.grid_columnconfigure(1, minsize=SESSION_RAIL_WIDTH)
        root.grid_columnconfigure(2, weight=1, minsize=420)

        icon_rail = tk.Frame(root, bg=PALETTE["icon_rail"], width=ICON_RAIL_WIDTH)
        icon_rail.grid(row=0, column=0, sticky="nsew")
        icon_rail.pack_propagate(False)
        self.icon_rail = icon_rail

        self._icon_nav_buttons = {
            "chats": self._icon_rail_button(icon_rail, "⌂", self._show_chat, tip="对话"),
            "library": self._icon_rail_button(icon_rail, "▤", self._open_library, tip="资料库"),
            "channels": self._icon_rail_button(icon_rail, "↗", self._open_integrations, tip="社交渠道"),
        }
        tk.Frame(icon_rail, bg=PALETTE["icon_rail"]).pack(fill="both", expand=True)
        self.workspace_menu_button = self._icon_rail_button(icon_rail, "⋯", self._open_workspace_menu, tip="工作台菜单")

        rail = tk.Frame(root, bg=PALETTE["rail"], width=SESSION_RAIL_WIDTH, highlightthickness=0)
        rail.grid(row=0, column=1, sticky="nsew")
        rail.pack_propagate(False)
        self.rail = rail

        self._label(rail, "PyClaw", size=17, weight="bold", background="rail").pack(
            anchor="w", padx=18, pady=(19, 14),
        )
        self._sidebar_row(rail, "＋  新对话", self._new_session)
        self._label(rail, "资料库", size=9, background="rail", foreground="rail_muted").pack(
            anchor="w", padx=18, pady=(16, 4),
        )
        self.library_buttons = {
            "works": self._sidebar_row(rail, "▤  作品", self._open_works_library),
            "creative": self._sidebar_row(rail, "▧  素材与灵感", self._open_creative_library),
        }
        tk.Frame(rail, bg=PALETTE["line"], height=1).pack(fill="x", padx=18, pady=(12, 10))
        self._label(rail, "最近对话", size=9, background="rail", foreground="rail_muted").pack(
            anchor="w", padx=18, pady=(0, 4),
        )
        self.thread_list = ttk.Treeview(
            rail, style="History.Treeview", show="tree", selectmode="browse",
        )
        self.thread_list.column("#0", minwidth=0, width=200, stretch=True)
        self.thread_list.pack(fill="both", expand=True, padx=12, pady=(4, 14))
        self.thread_list.bind("<<TreeviewSelect>>", self._select_session)
        self.thread_list.bind("<ButtonRelease-1>", self._resume_visible_chat)

        self.content = tk.Frame(root, bg=PALETTE["paper"])
        self.content.grid(row=0, column=2, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        middle = self.chat_page = tk.Frame(self.content, bg=PALETTE["paper"])
        middle.grid(row=0, column=0, sticky="nsew")
        middle.grid_columnconfigure(0, weight=1)
        middle.grid_rowconfigure(2, weight=1)
        middle.grid_rowconfigure(3, weight=0)

        bar = tk.Frame(middle, bg=PALETTE["paper"])
        bar.grid(row=0, column=0, sticky="ew", padx=32, pady=(22, 0))
        names = tk.Frame(bar, bg=PALETTE["paper"])
        names.pack(side="left", fill="x", expand=True)
        self._label(names, variable=self.thread_name, size=17, weight="bold").pack(anchor="w")
        tk.Frame(middle, bg=PALETTE["line"], height=1).grid(row=1, column=0, sticky="ew", padx=32, pady=(16, 0))

        reading = tk.Frame(middle, bg=PALETTE["paper"])
        reading.grid(row=2, column=0, sticky="nsew", padx=32, pady=(10, 0))
        self.transcript = tk.Text(
            reading, wrap="word", font=(READ_FONT, READ_SIZE), bg=PALETTE["white"], fg=PALETTE["text"],
            relief="flat", padx=25, pady=18, spacing1=1, spacing2=5, spacing3=5, state="normal", cursor="arrow",
            selectbackground=PALETTE["active"], insertwidth=0, borderwidth=0, highlightthickness=0,
        )
        self.transcript.tag_configure(
            "you", foreground=PALETTE["accent"], font=(FONT, 9), spacing1=10, spacing3=2,
        )
        self.transcript.tag_configure(
            "user_body", background=PALETTE["user_bg"], font=(READ_FONT, READ_SIZE),
            lmargin1=12, lmargin2=12, rmargin=72, spacing1=6, spacing3=8,
        )
        self.transcript.tag_configure("assistant", foreground=PALETTE["text"], font=(FONT, 9, "bold"), spacing1=12, spacing3=2)
        self.transcript.tag_configure("assistant_body", font=(READ_FONT, READ_SIZE), spacing1=2, spacing2=5, spacing3=5)
        self.transcript.tag_configure("md_heading", font=(READ_FONT, 14, "bold"), spacing1=14, spacing3=6)
        self.transcript.tag_configure("md_bold", font=(READ_FONT, READ_SIZE, "bold"))
        self.transcript.tag_configure("md_italic", font=(READ_FONT, READ_SIZE, "italic"))
        self.transcript.tag_configure("md_bold_italic", font=(READ_FONT, READ_SIZE, "bold italic"))
        self.transcript.tag_configure("md_strike", overstrike=True, foreground=PALETTE["muted"])
        self.transcript.tag_configure("md_list", lmargin1=10, lmargin2=24, spacing3=3)
        self.transcript.tag_configure("md_rule", foreground=PALETTE["line"], spacing1=6, spacing3=6)
        self.transcript.tag_configure("md_code", font="TkFixedFont", background=PALETTE["paper"])
        self.transcript.tag_configure("md_quote", foreground=PALETTE["muted"], lmargin1=12, lmargin2=12)
        self.transcript.tag_configure("empty", foreground=PALETTE["muted"], font=(FONT, 12), justify="center", spacing1=36)
        self.transcript.tag_configure("error", foreground=PALETTE["error"], spacing1=8)
        self.transcript.pack(side="left", fill="both", expand=True)
        self.transcript.bind("<ButtonRelease-1>", self._hyperlink_click, add="+")
        scroll = ttk.Scrollbar(reading, command=self.transcript.yview)
        scroll.pack(side="right", fill="y")
        self.transcript.configure(yscrollcommand=self._scroll_changed)
        self.scrollbar = scroll

        composer = tk.Frame(middle, bg=PALETTE["paper"])
        composer.grid(row=3, column=0, sticky="ew", padx=32, pady=(12, 22))
        card = tk.Frame(composer, bg=PALETTE["white"], highlightbackground=PALETTE["line"], highlightthickness=1)
        card.pack(fill="x")
        self.input = tk.Text(
            card, height=3, wrap="word", font=(FONT, 11), bg=PALETTE["white"], fg=PALETTE["text"],
            relief="flat", padx=12, pady=10, highlightthickness=0, insertbackground=PALETTE["text"],
        )
        self.attach_strip = AttachPreviewStrip(
            card, above=self.input, on_change=self._on_attach_images_changed,
        )
        self.input.pack(fill="x")
        self.input.bind(
            "<FocusIn>",
            lambda _event: card.configure(highlightbackground=PALETTE["accent"], highlightthickness=1),
        )
        self.input.bind("<FocusOut>", lambda _event: card.configure(highlightbackground=PALETTE["line"]))
        self.input.bind("<Control-v>", self._on_input_paste, add=True)
        self.input.bind("<<Paste>>", self._on_input_paste, add=True)
        self.search = tk.Frame(card, bg=PALETTE["white"])
        self._label(self.search, ui.SEARCH_PUBLIC_LABEL, background="white", foreground="muted").pack(side="left", padx=(12, 8))
        tk.Entry(
            self.search, textvariable=self.public_query, relief="flat", font=(FONT, 10),
            bg=PALETTE["paper"], fg=PALETTE["text"], insertbackground=PALETTE["text"],
            highlightthickness=1, highlightbackground=PALETTE["line"], highlightcolor=PALETTE["accent"],
        ).pack(side="left", fill="x", expand=True, ipady=4)
        self._label(self.search, ui.SEARCH_PUBLIC_HINT, background="white", foreground="muted", size=9).pack(
            side="left", padx=(8, 12)
        )

        self.external = tk.Frame(card, bg=PALETTE["white"])
        self._label(self.external, ui.EXTERNAL_ACCOUNT, background="white", foreground="muted").pack(side="left", padx=(12, 8))
        self.account_picker = ttk.Combobox(self.external, state="readonly")
        self.account_picker.pack(side="left", fill="x", expand=True, ipady=2)
        self._label(self.external, ui.EXTERNAL_HINT, background="white", foreground="muted", size=9).pack(
            side="left", padx=(8, 12)
        )

        self.send_bar = tk.Frame(card, bg=PALETTE["white"])
        self.send_bar.pack(fill="x", padx=10, pady=(4, 10))
        self.attach_hint = tk.StringVar(value="")
        self._label(card, variable=self.attach_hint, foreground="muted", background="white", size=9).pack(
            anchor="w", padx=12, before=self.send_bar,
        )
        self._label(card, variable=self.status, foreground="muted", background="white", size=9).pack(
            anchor="w", padx=12, before=self.send_bar,
        )
        self.file_row = tk.Frame(card, bg=PALETTE["white"])
        attach = self._button(self.send_bar, "＋ 添加", lambda: self._attachment_menu(attach), ghost=True)
        attach.pack(side="left")
        self.voice_button = self._button(self.send_bar, ui.BTN_VOICE, self._voice_input, ghost=True)
        self.voice_button.pack(side="left", padx=(4, 0))
        self.send_button = self._button(self.send_bar, ui.BTN_SEND, self._send, primary=True)
        self.send_button.pack(side="right")
        self.effort_picker = ttk.Combobox(self.send_bar, width=10, state="disabled")
        self.effort_picker.pack(side="right", padx=6)
        self.effort_picker.set("默认推理")
        self.effort_values = [""]
        self.model_picker = ttk.Combobox(self.send_bar, width=22, state="readonly")
        self.model_picker.set("网关默认模型")
        self.model_picker.pack(side="right")
        self.model_picker.bind("<<ComboboxSelected>>", self._choose_turn_model)
        self.send_bar.bind("<Configure>", self._resize_model_picker)
        self.model_picker.configure(values=["网关默认模型"])
        self.model_picker.current(0)

        self._make_readonly(self.transcript)

        self.activity = tk.Frame(
            root, bg=PALETTE["activity"], width=ACTIVITY_WIDTH, highlightthickness=1,
            highlightbackground=PALETTE["line"],
        )
        self.activity.grid(row=0, column=3, sticky="nsew")
        self.activity.grid_remove()
        self.activity.pack_propagate(False)
        self._label(self.activity, ui.ACTIVITY_TITLE, size=14, weight="bold", background="activity").pack(
            anchor="w", padx=18, pady=(22, 2),
        )
        self._label(self.activity, ui.ACTIVITY_SUB, foreground="muted", size=9, background="activity").pack(
            anchor="w", padx=18,
        )
        tk.Frame(self.activity, bg=PALETTE["line"], height=1).pack(fill="x", padx=18, pady=(14, 0))
        self.activity_log = tk.Text(
            self.activity, bg=PALETTE["activity"], fg=PALETTE["text"], wrap="word", relief="flat",
            padx=16, pady=12, font=(FONT, 10), spacing3=10, takefocus=False,
            borderwidth=0, highlightthickness=0, cursor="arrow",
        )
        self.activity_log.tag_configure("ok", foreground=PALETTE["accent"])
        self.activity_log.tag_configure("bad", foreground=PALETTE["error"])
        self.activity_log.tag_configure("source", foreground=PALETTE["muted"])
        self.activity_log.tag_configure("hyperlink", foreground=PALETTE["link"], underline=True)
        self.transcript.tag_configure("hyperlink", foreground=PALETTE["link"], underline=True)
        self.activity_log.pack(fill="both", expand=True)
        self.activity_log.bind("<ButtonRelease-1>", self._hyperlink_click, add="+")
        self._make_readonly(self.activity_log)

    # 更新滚动条并记录读者是否停留在最新消息。
    def _scroll_changed(self, first, last):
        self.scrollbar.set(first, last)
        self.follow_tail = float(last) > 0.98

    # 切换活动面板的可见性。
    def _toggle_activity(self):
        self._set_activity_visible(not self.activity_visible)

    # 折叠活动栏时将右侧空间交还给对话区。
    def _set_activity_visible(self, visible: bool):
        self.activity_visible = visible
        if visible and self.section == "chats":
            self.activity.grid()
        else:
            self.activity.grid_remove()

    # 把物流查询结果画成浅色卡片，插进对话正文。
    def _shipment_cards(self, cards):
        for card in cards or []:
            if isinstance(card, dict):
                self._embed(self._shipment_card(card))

    def _shipment_card(self, card):
        stage = card.get("stage") if card.get("stage") in STAGE_LABEL else "in_transit"
        ink, wash = STAGE_COLOR[stage]
        frame = tk.Frame(
            self.transcript, bg=PALETTE["white"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=14, pady=12,
        )
        top = tk.Frame(frame, bg=PALETTE["white"])
        top.pack(fill="x")
        merchant = ((card.get("merchant") or {}).get("name")) or "商家"
        order = str(card.get("orderNumber") or "")
        title = merchant + (("  ·  " + order) if order else "")
        tk.Label(top, text=title, bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 10, "bold"), anchor="w").pack(
            side="left"
        )
        tk.Label(top, text=STAGE_LABEL[stage], bg=wash, fg=ink, font=(FONT, 9, "bold"), padx=8, pady=2).pack(
            side="right"
        )
        tk.Label(
            frame, text=str(card.get("status") or ""), bg=PALETTE["white"], fg=PALETTE["text"],
            font=(FONT, 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(8, 0))
        if card.get("expectedDeliveryDate"):
            tk.Label(
                frame, text="预计 " + str(card["expectedDeliveryDate"]), bg=PALETTE["white"],
                fg=PALETTE["muted"], font=(FONT, 9), anchor="w",
            ).pack(fill="x")
        item = (card.get("items") or [{}])[0] if card.get("items") else {}
        if item.get("title"):
            tk.Label(
                frame, text=str(item["title"]) + "    × " + str(item.get("quantity") or 1),
                bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 10), anchor="w",
            ).pack(fill="x", pady=(8, 0))
        scan = card.get("lastScan") or {}
        scan_line = " · ".join(str(part) for part in (scan.get("time"), scan.get("place"), scan.get("summary")) if part)
        if scan_line:
            tk.Label(
                frame, text=scan_line, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9),
                anchor="w", justify="left", wraplength=460,
            ).pack(fill="x", pady=(6, 0))
        if card.get("pickupHint"):
            tk.Label(
                frame, text=str(card["pickupHint"]), bg="#fbf3d5", fg="#92400e", font=(FONT, 9),
                anchor="w", padx=8, pady=4,
            ).pack(fill="x", pady=(8, 0))
        tracking = card.get("tracking") or {}
        track = " ".join(str(part) for part in (tracking.get("carrier"), tracking.get("number")) if part)
        if track:
            tk.Label(frame, text=track, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9), anchor="w").pack(
                fill="x", pady=(6, 0)
            )
        source = SOURCE_LABEL.get(str(card.get("source") or ""))
        if source:
            tk.Label(frame, text=source, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w").pack(
                fill="x", pady=(6, 0)
            )
        return frame

    def _launcher_home_path(self) -> Path:
        return self.launcher_home

    def _publish_launcher_info(self, platform: str) -> dict:
        from ..publish.launchers import resolve_launchers

        if self._launchers_snapshot is None:
            self._launchers_snapshot = resolve_launchers(self._launcher_home_path())
        platforms = self._launchers_snapshot.get("platforms") or {}
        item = platforms.get(platform)
        return dict(item) if isinstance(item, dict) else {}

    def _open_platform_publish(self, platform: str, work_id: str = "") -> None:
        from ..publish.launchers import open_publish

        open_publish(self._launcher_home_path(), platform)
        wid = str(work_id or "").strip()
        if wid and self.client:
            try:
                self.client.json(
                    f"/api/publish/works/{wid}",
                    method="PATCH",
                    data={"platform": platform, "platform_status": "jumped"},
                )
            except GatewayError:
                pass

    def _publish_compare_card(self, data):
        if not isinstance(data, dict) or data.get("kind") != "publish_compare":
            return
        frame = tk.Frame(
            self.transcript, bg=PALETTE["white"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=14, pady=12,
        )
        tk.Label(
            frame, text=ui.COMPARE_KICKER, bg=PALETTE["white"], fg=PALETTE["accent"],
            font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            frame, text=str(data.get("title") or data.get("work_id") or "作品"),
            bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 12, "bold"), anchor="w",
        ).pack(fill="x", pady=(6, 0))
        tk.Label(
            frame, text=str(data.get("summary") or ""), bg=PALETTE["white"], fg=PALETTE["text"],
            font=(FONT, 10), anchor="w", justify="left", wraplength=720,
        ).pack(fill="x", pady=(6, 0))
        heat = next((m for m in (data.get("metrics") or []) if m.get("key") == "heat"), None)
        if heat:
            tk.Label(frame, text="热度对比（最新）", bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9, "bold"),
                     anchor="w").pack(fill="x", pady=(10, 0))
            for bar in heat.get("bars") or []:
                row = tk.Frame(frame, bg=PALETTE["white"])
                row.pack(fill="x", pady=3)
                tk.Label(row, text=str(bar.get("platform_name") or "")[:4], bg=PALETTE["white"],
                         fg=PALETTE["text"], font=(FONT, 9), width=5, anchor="w").pack(side="left")
                track = tk.Frame(row, bg=PALETTE["rail"], height=10, width=280)
                track.pack(side="left", padx=(4, 8))
                track.pack_propagate(False)
                if bar.get("has_data") and float(bar.get("width_pct") or 0) > 0:
                    fill_w = max(4, int(280 * float(bar["width_pct"]) / 100))
                    tk.Frame(track, bg=str(bar.get("color") or PALETTE["accent"]), width=fill_w, height=10).pack(
                        side="left", fill="y"
                    )
                tk.Label(row, text=str(bar.get("value") if bar.get("has_data") else "—"), bg=PALETTE["white"],
                         fg=PALETTE["muted"], font=(FONT, 9), anchor="e").pack(side="left")
        timeline = data.get("timeline") or {}
        lines = [ln for ln in (timeline.get("lines") or []) if ln.get("has_data") and ln.get("polyline")]
        if lines and timeline.get("dates"):
            tk.Label(frame, text="热度走势", bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9, "bold"),
                     anchor="w").pack(fill="x", pady=(10, 0))
            canvas = tk.Canvas(frame, bg=PALETTE["paper"], height=int(timeline.get("height") or 120),
                                 width=int(timeline.get("width") or 420), highlightthickness=0)
            canvas.pack(anchor="w", pady=(4, 0))
            for line in lines:
                points = []
                for pair in str(line.get("polyline") or "").split():
                    x_s, y_s = pair.split(",", 1)
                    points.extend([float(x_s), float(y_s)])
                if len(points) >= 4:
                    canvas.create_line(*points, fill=str(line.get("color") or PALETTE["accent"]), width=2, smooth=True)
        tk.Label(
            frame, text="柱状图为最新快照；折线为多日热度。数据来自本地录入。",
            bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w", wraplength=720,
        ).pack(fill="x", pady=(8, 0))
        self._embed(frame)

    def _publish_heat_card(self, analysis):
        if not isinstance(analysis, dict) or analysis.get("kind") != "publish_heat":
            return
        trend_map = {"up": "↑ 上升", "down": "↓ 下降", "flat": "→ 持平"}
        frame = tk.Frame(
            self.transcript, bg=PALETTE["white"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=14, pady=12,
        )
        tk.Label(
            frame, text=f"发布热度分析 · 近 {analysis.get('range_days', 30)} 天",
            bg=PALETTE["white"], fg=PALETTE["accent"], font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            frame, text=str(analysis.get("summary") or ""), bg=PALETTE["white"], fg=PALETTE["text"],
            font=(FONT, 10), anchor="w", justify="left", wraplength=720,
        ).pack(fill="x", pady=(8, 0))
        for item in analysis.get("platforms") or []:
            if not item.get("has_data"):
                line = f"{item.get('platform_name')}：暂无记录"
                tk.Label(frame, text=line, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9), anchor="w").pack(
                    fill="x", pady=(6, 0)
                )
                continue
            latest = item.get("latest") or {}
            ch = (item.get("change_pct") or {}).get("heat")
            ch_text = "—" if ch is None else f"{ch:+.1f}%"
            spark = " · ".join(str(p.get("heat")) for p in (item.get("series") or []))
            line = (
                f"{item.get('platform_name')}  热度 {latest.get('heat')}  较上次 {ch_text}  "
                f"{trend_map.get(item.get('trend'), item.get('trend'))}  阅读 {latest.get('views')}  [{spark}]"
            )
            tk.Label(frame, text=line, bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 9), anchor="w",
                     wraplength=720, justify="left").pack(fill="x", pady=(6, 0))
        tk.Label(
            frame,
            text="热度为本地加权指数，数据来自你录入的快照；不接爬虫。",
            bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w", wraplength=720,
        ).pack(fill="x", pady=(8, 0))
        self._embed(frame)

    def _audience_inference_card(self, data):
        if not isinstance(data, dict) or data.get("kind") != "audience_inference":
            return
        frame = tk.Frame(
            self.transcript, bg=PALETTE["white"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=14, pady=12,
        )
        tk.Label(
            frame, text=f"观众画像推断 · 近 {data.get('days', 90)} 天爆款",
            bg=PALETTE["white"], fg=PALETTE["accent"], font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            frame, text=str(data.get("summary") or ""), bg=PALETTE["white"], fg=PALETTE["text"],
            font=(FONT, 10), anchor="w", justify="left", wraplength=720,
        ).pack(fill="x", pady=(8, 0))
        for block in data.get("platforms") or []:
            if not block.get("has_data"):
                continue
            tk.Label(
                frame, text=str(block.get("platform_name") or ""), bg=PALETTE["white"],
                fg=PALETTE["accent"], font=(FONT, 9, "bold"), anchor="w",
            ).pack(fill="x", pady=(8, 0))
            tk.Label(
                frame, text=str(block.get("audience_persona") or ""), bg=PALETTE["white"],
                fg=PALETTE["text"], font=(FONT, 9), anchor="w", justify="left", wraplength=720,
            ).pack(fill="x")
        if data.get("applied"):
            tk.Label(
                frame, text="已写回 publish_personas.json", bg=PALETTE["white"], fg=PALETTE["muted"],
                font=(FONT, 8), anchor="w",
            ).pack(fill="x", pady=(8, 0))
        self._embed(frame)

    def _publish_confirm_cards(self, cards):
        grouped: dict[str, list[dict]] = {}
        singles: list[dict] = []
        for card in cards or []:
            if not isinstance(card, dict) or card.get("kind") != "publish_confirm":
                continue
            work_id = str(card.get("work_id") or "")
            if work_id:
                grouped.setdefault(work_id, []).append(card)
            else:
                singles.append(card)
        for card in singles:
            self._embed(self._publish_confirm_card(card, compact=False))
        for items in grouped.values():
            if len(items) == 1:
                self._embed(self._publish_confirm_card(items[0], compact=False))
            else:
                self._embed(self._publish_work_group(items))

    def _publish_work_group(self, cards):
        head = cards[0]
        outer = tk.Frame(
            self.transcript, bg=PALETTE["paper"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=14, pady=12,
        )
        from ..publish.copy_adapt import cards_have_variants

        variants = cards_have_variants(cards)
        kicker = ui.PUBLISH_GROUP_KICKER.format(n=len(cards))
        if variants:
            kicker += " · 各平台差异化文案"
        tk.Label(
            outer, text=kicker, bg=PALETTE["paper"], fg=PALETTE["accent"],
            font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        if variants:
            tk.Label(
                outer,
                text="基准稿（分平台正文见下方各卡）",
                bg=PALETTE["paper"],
                fg=PALETTE["muted"],
                font=(FONT, 9),
                anchor="w",
            ).pack(fill="x", pady=(4, 0))
        base_title = str(head.get("base_title") or head.get("title") or "（无标题）")
        tk.Label(
            outer, text=base_title, bg=PALETTE["paper"], fg=PALETTE["text"],
            font=(FONT, 12, "bold"), anchor="w", justify="left", wraplength=720,
        ).pack(fill="x", pady=(6, 0))
        body = str(head.get("base_body") or head.get("body_preview") or head.get("body") or "")
        if body and not variants:
            tk.Label(
                outer, text=body, bg=PALETTE["paper"], fg=PALETTE["text"], font=(FONT, 10),
                anchor="w", justify="left", wraplength=720,
            ).pack(fill="x", pady=(6, 0))
        elif body and variants:
            tk.Label(
                outer, text=body[:200] + ("…" if len(body) > 200 else ""), bg=PALETTE["paper"],
                fg=PALETTE["muted"], font=(FONT, 9),
                anchor="w", justify="left", wraplength=720,
            ).pack(fill="x", pady=(4, 0))
        tags = [str(t) for t in (head.get("tags") or []) if str(t).strip()]
        if tags:
            tk.Label(
                outer, text=" ".join("#" + t.lstrip("#") for t in tags), bg=PALETTE["paper"],
                fg=PALETTE["muted"], font=(FONT, 9), anchor="w",
            ).pack(fill="x", pady=(4, 0))
        media = head.get("media") or []
        if media:
            lines = "\n".join(
                ("视频" if m.get("kind") == "video" else "图片") + " · " + str(m.get("name") or m.get("path") or "")
                for m in media
            )
            tk.Label(
                outer, text="素材\n" + lines, bg=PALETTE["paper"], fg=PALETTE["muted"], font=(FONT, 9),
                anchor="w", justify="left",
            ).pack(fill="x", pady=(4, 0))
        if head.get("account"):
            tk.Label(
                outer, text="账号 · " + str(head["account"]), bg=PALETTE["paper"], fg=PALETTE["muted"],
                font=(FONT, 9), anchor="w",
            ).pack(fill="x", pady=(4, 0))
        row = tk.Frame(outer, bg=PALETTE["paper"])
        row.pack(fill="x", pady=(10, 0))
        for card in cards:
            col = self._publish_confirm_card(card, compact=True)
            col.pack(side="left", fill="y", padx=(0, 8), pady=0)
        tk.Label(
            outer,
            text=ui.PUBLISH_EACH_CHECK,
            bg=PALETTE["paper"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w", wraplength=720,
        ).pack(fill="x", pady=(8, 0))
        paths = [str(m.get("path") or "") for m in media if m.get("path")]
        if paths:
            folder = str(Path(paths[0]).parent)

            def open_folder():
                subprocess.Popen(["explorer", folder], shell=True)

            tk.Button(
                outer, text=ui.PUBLISH_OPEN_FOLDER, command=open_folder,
                bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 9), padx=10, pady=4,
                highlightbackground=PALETTE["line"],
            ).pack(anchor="w", pady=(8, 0))
        return outer

    def _publish_confirm_card(self, card, *, compact: bool = False):
        wrap = 200 if compact else 460
        frame = tk.Frame(
            self.transcript, bg=PALETTE["white"], highlightbackground=PALETTE["line"],
            highlightthickness=1, padx=12, pady=10,
        )
        platform = str(card.get("platform_name") or card.get("platform") or "平台")
        tk.Label(
            frame, text="平台" if compact else ui.PUBLISH_CONFIRM_KICKER, bg=PALETTE["white"], fg=PALETTE["muted"],
            font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        if card.get("work_id"):
            tk.Label(
                frame, text="work_id · " + str(card["work_id"]), bg=PALETTE["white"], fg=PALETTE["muted"],
                font=(FONT, 8), anchor="w",
            ).pack(fill="x", pady=(2, 0))
        top = tk.Frame(frame, bg=PALETTE["white"])
        top.pack(fill="x", pady=(6, 0))
        if not compact:
            title = str(card.get("title") or "（无标题）")
            tk.Label(top, text=title, bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 11, "bold"), anchor="w").pack(
                side="left", fill="x", expand=True,
            )
        tk.Label(top, text=platform, bg=PALETTE["accent_soft"], fg=PALETTE["accent_hover"], font=(FONT, 9, "bold"), padx=8, pady=2).pack(
            side="right" if not compact else "left",
        )
        if compact:
            t = str(card.get("title") or "")
            if t:
                tk.Label(
                    frame, text=t, bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 10, "bold"),
                    anchor="w", justify="left", wraplength=wrap,
                ).pack(fill="x", pady=(6, 0))
            preview = str(card.get("body_preview") or card.get("body") or "")
            if preview:
                tk.Label(
                    frame, text=preview[:160] + ("…" if len(preview) > 160 else ""),
                    bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 9),
                    anchor="w", justify="left", wraplength=wrap,
                ).pack(fill="x", pady=(4, 0))
            if card.get("adaptation_note"):
                tk.Label(
                    frame, text=str(card["adaptation_note"])[:80], bg=PALETTE["white"], fg=PALETTE["muted"],
                    font=(FONT, 8), anchor="w", wraplength=wrap,
                ).pack(fill="x", pady=(2, 0))
        if not compact and card.get("account"):
            tk.Label(
                frame, text="账号 · " + str(card["account"]), bg=PALETTE["white"], fg=PALETTE["muted"],
                font=(FONT, 9), anchor="w",
            ).pack(fill="x", pady=(4, 0))
        if not compact:
            body = str(card.get("body_preview") or card.get("body") or "")
            if body:
                tk.Label(
                    frame, text=body, bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 10),
                    anchor="w", justify="left", wraplength=wrap,
                ).pack(fill="x", pady=(8, 0))
            if card.get("adaptation_note"):
                tk.Label(
                    frame, text=str(card["adaptation_note"]), bg=PALETTE["white"], fg=PALETTE["muted"],
                    font=(FONT, 8), anchor="w", wraplength=wrap,
                ).pack(fill="x", pady=(4, 0))
            tags = [str(t) for t in (card.get("tags") or []) if str(t).strip()]
            if tags:
                tag_line = " ".join("#" + t.lstrip("#") for t in tags)
                tk.Label(frame, text=tag_line, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9), anchor="w").pack(
                    fill="x", pady=(6, 0),
                )
        media = card.get("media") or []
        if not compact and media:
            lines = "\n".join(
                ("视频" if m.get("kind") == "video" else "图片") + " · " + str(m.get("name") or m.get("path") or "")
                for m in media
            )
            tk.Label(
                frame, text="素材\n" + lines, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 9),
                anchor="w", justify="left",
            ).pack(fill="x", pady=(6, 0))
        if card.get("platform_hint"):
            tk.Label(
                frame, text=str(card["platform_hint"]), bg=PALETTE["paper"], fg=PALETTE["muted"], font=(FONT, 8),
                anchor="w", justify="left", wraplength=wrap, padx=6, pady=4,
            ).pack(fill="x", pady=(8, 0))
        confirmed = tk.BooleanVar(value=False)
        tk.Checkbutton(
            frame,
            text=f"{ui.PUBLISH_CHECK}（{platform}）",
            variable=confirmed,
            bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 8), anchor="w",
            activebackground=PALETTE["white"], wraplength=wrap,
        ).pack(fill="x", pady=(10, 0))
        actions = tk.Frame(frame, bg=PALETTE["white"])
        actions.pack(fill="x", pady=(10, 0))
        copy_text = str(card.get("copy_text") or "")
        launcher = self._publish_launcher_info(str(card.get("platform") or ""))
        open_label = str(launcher.get("button_label") or ui.PUBLISH_OPEN_LABEL)
        via = (
            "将使用本机客户端（已记住检测，不重复扫描）"
            if launcher.get("has_app")
            else "将使用浏览器（已记住检测，不重复扫描）"
        )

        def open_publish():
            if not confirmed.get():
                messagebox.showinfo(ui.PUBLISH_CONFIRM_KICKER, ui.PUBLISH_NEED_CHECK, parent=self.root)
                return
            try:
                self._open_platform_publish(str(card.get("platform") or ""), str(card.get("work_id") or ""))
            except (OSError, ValueError) as exc:
                fallback = str(launcher.get("browser_url") or card.get("publish_url") or "")
                if fallback:
                    webbrowser.open(fallback)
                else:
                    messagebox.showerror(ui.PUBLISH_OPEN_FAIL, str(exc), parent=self.root)

        tk.Button(
            actions, text=open_label, command=open_publish,
            bg=PALETTE["accent_soft"], fg=PALETTE["accent_hover"],
            activebackground=PALETTE["active"], activeforeground=PALETTE["accent_hover"],
            font=(FONT, 9, "bold"), padx=8, pady=4, relief="flat",
        ).pack(side="left", padx=(0, 6))

        def copy_body():
            if not copy_text:
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(copy_text)
            messagebox.showinfo("已复制", ui.PUBLISH_COPIED, parent=self.root)

        tk.Button(
            actions, text=ui.PUBLISH_COPY_BTN, command=copy_body,
            bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 9), padx=8, pady=4, relief="flat",
            highlightbackground=PALETTE["line"],
        ).pack(side="left")

        tk.Label(
            frame, text=via, bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w", wraplength=wrap,
        ).pack(fill="x", pady=(6, 0))
        if not compact:
            paths = [str(m.get("path") or "") for m in media if m.get("path")]
            if paths:
                folder = str(Path(paths[0]).parent)

                def open_folder():
                    subprocess.Popen(["explorer", folder], shell=True)

                tk.Button(
                    actions, text=ui.PUBLISH_OPEN_FOLDER, command=open_folder,
                    bg=PALETTE["white"], fg=PALETTE["text"], font=(FONT, 9), padx=10, pady=4,
                    highlightbackground=PALETTE["line"],
                ).pack(side="left", padx=(8, 0))
            tk.Label(
                frame,
                text=ui.PUBLISH_FOOTNOTE,
                bg=PALETTE["white"], fg=PALETTE["muted"], font=(FONT, 8), anchor="w", wraplength=wrap,
            ).pack(fill="x", pady=(8, 0))
        return frame

    def _gate_card(self, gate):
        sign_in = bool(gate.get("needs_sign_in") or gate.get("kind") == "needs_sign_in")
        frame = tk.Frame(
            self.transcript, bg="#fbf3d5", highlightbackground="#e6d7a8", highlightthickness=1, padx=14, pady=12,
        )
        tk.Label(
            frame, text="需要你本人登录" if sign_in else "需要你本人确认",
            bg="#fbf3d5", fg="#92400e", font=(FONT, 9, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            frame, text=str(gate.get("reason") or "此操作不会自动执行"), bg="#fbf3d5", fg=PALETTE["text"],
            font=(FONT, 11), anchor="w", justify="left", wraplength=460,
        ).pack(fill="x", pady=(6, 0))
        tk.Label(
            frame, text="助手没有代为登录、确认收货、取消或付款。", bg="#fbf3d5", fg=PALETTE["muted"],
            font=(FONT, 9), anchor="w",
        ).pack(fill="x", pady=(6, 0))
        self._embed(frame)

    # 恢复历史工具结果，将发布卡片留到该轮正文末尾。
    def _render_stored_tool(self, content, pending_publish: list[dict]):
        start = content.find("```json")
        if start < 0:
            return
        start = content.find("\n", start)
        end = content.find("```", start + 1)
        if start < 0 or end < 0:
            return
        try:
            payload = json.loads(content[start:end])
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(payload, dict):
            return
        if payload.get("kind") == "shipments" and payload.get("shipments"):
            self._shipment_cards(payload["shipments"])
        elif payload.get("kind") == "publish_compare":
            self._publish_compare_card(payload)
        elif payload.get("kind") == "publish_heat":
            self._publish_heat_card(payload)
        elif payload.get("kind") == "publish_work" and payload.get("cards"):
            pending_publish.extend(payload["cards"])
        elif payload.get("kind") == "publish_confirm":
            pending_publish.append(payload)
        elif payload.get("kind") in {"needs_sign_in", "needs_approval"}:
            self._gate_card(payload)

    def _embed(self, widget):
        follow = self.follow_tail
        self.transcript.configure(state="normal")
        self.transcript.insert("end", "\n")
        self.transcript.window_create("end", window=widget, padx=2, pady=4)
        self.transcript.insert("end", "\n")
        if follow:
            self.transcript.see("end")

    @staticmethod
    def _make_readonly(widget) -> None:
        def block(_event):
            return "break"

        widget.bind("<Key>", block)
        widget.bind("<<Paste>>", block)

    @staticmethod
    def _trim_url(url: str) -> str:
        clean = url.rstrip(".,;:!?'\"，。；：！？、）】」")
        while clean.endswith(")") and clean.count(")") > clean.count("("):
            clean = clean[:-1]
        return clean

    def _open_url(self, url: str) -> None:
        target = self._trim_url(url)
        if open_browser_url(target):
            self.status.set("已在浏览器打开链接")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(target)
        self.status.set("打不开链接，已复制到剪贴板（Ctrl+V 到地址栏）")

    def _hyperlink_click(self, event) -> str | None:
        widget = event.widget
        try:
            index = widget.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return None
        for tag in widget.tag_names(index):
            url = self._link_urls.get(tag)
            if url:
                self._open_url(url)
                return "break"
        return None

    # 给明确的一段文本绑定一个链接，不影响其他会话或控件。
    def _bind_link_range(self, widget, start: str, end: str, url: str, *, automatic=False) -> None:
        self._link_counter += 1
        kind = "auto" if automatic else "direct"
        link_tag = f"hyperlink_{kind}_{self._link_counter}"
        self._link_urls[link_tag] = url
        widget.tag_add(link_tag, start, end)
        widget.tag_configure(link_tag, foreground=PALETTE["link"], underline=True)
        widget.tag_bind(link_tag, "<Enter>", lambda _e, w=widget: w.configure(cursor="hand2"))
        widget.tag_bind(link_tag, "<Leave>", lambda _e, w=widget: w.configure(cursor="arrow"))

    def _linkify_citations(self, widget, begin: str, urls=None) -> None:
        """把正文里的 [1]、【1】 绑到本次对话的引用 URL。"""
        sources = self.citation_urls if urls is None else urls
        if not sources:
            return
        widget.configure(state="normal")
        for index, url in enumerate(sources, 1):
            if not url:
                continue
            for token in (f"[{index}]", f"【{index}】"):
                start = begin
                while True:
                    pos = widget.search(token, start, stopindex="end", exact=True)
                    if not pos:
                        break
                    end = f"{pos}+{len(token)}c"
                    self._bind_link_range(widget, pos, end, url, automatic=True)
                    start = end

    def _linkify(self, widget) -> None:
        """http(s) 与 Markdown 链接可点击（勿设 state=disabled，否则 Windows 下点不了）。"""
        widget.configure(state="normal")
        for tag in widget.tag_names():
            if tag.startswith("hyperlink_auto_"):
                self._link_urls.pop(tag, None)
                widget.tag_delete(tag)
        text = widget.get("1.0", "end-1c")
        spans: list[tuple[str, str, str]] = []
        for url in dict.fromkeys(_HTTP_URL.findall(text)):
            target = self._trim_url(url)
            start = "1.0"
            while True:
                pos = widget.search(url, start, stopindex="end", exact=True)
                if not pos:
                    break
                end = f"{pos}+{len(url)}c"
                spans.append((pos, end, target))
                start = end
        for match in _MD_LINK.finditer(text):
            url = self._trim_url(match.group(2))
            label = match.group(1)
            start = "1.0"
            while True:
                pos = widget.search(f"[{label}]({match.group(2)})", start, stopindex="end", exact=True)
                if not pos:
                    break
                end = f"{pos}+{len(match.group(0))}c"
                spans.append((pos, end, url))
                start = end
        for pos, end, url in spans:
            self._bind_link_range(widget, pos, end, url, automatic=True)
        for tag in widget.tag_names():
            if tag.startswith("hyperlink_"):
                try:
                    widget.tag_raise(tag)
                except tk.TclError:
                    pass

    # 在只读文本框中追加内容，保留用户主动向上滚动的位置。
    def _write(self, widget, text, tag=(), *, clear=False, linkify: bool = True):
        follow = widget is self.transcript or self.follow_tail or clear
        widget.configure(state="normal")
        if clear:
            for name in widget.tag_names():
                if name.startswith("hyperlink_"):
                    self._link_urls.pop(name, None)
                    widget.tag_delete(name)
            widget.delete("1.0", "end")
        widget.insert("end", text, tag)
        if (
            linkify
            and widget in (self.transcript, self.activity_log)
            and (_HTTP_URL.search(text) or _MD_LINK.search(text))
        ):
            self._linkify(widget)
        if follow:
            widget.see("end")

    def _on_attach_images_changed(self, images: list[str]) -> None:
        self.pending_images = list(images)
        self._refresh_attach_hint()

    def _refresh_attach_hint(self) -> None:
        n = len(self.pending_images)
        self.attach_hint.set(ui.PASTE_IMAGE_HINT.format(n=n) if n else "")

    # 打开本轮附件和素材入口。
    def _attachment_menu(self, button):
        menu = tk.Menu(button, tearoff=False)
        menu.add_command(label="上传文件…", command=self._choose_files)
        menu.add_command(label="我的素材与灵感…", command=self._open_creative_library)
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    # 读取选中的图片和文档，并在输入栏保留可移除的附件。
    def _choose_files(self):
        paths = filedialog.askopenfilenames(
            parent=self.root, title="上传文件",
            filetypes=[("图片和文档", "*.png *.jpg *.jpeg *.gif *.webp *.bmp *.txt *.md *.csv *.tsv *.json *.log *.docx"),
                       ("所有文件", "*.*")],
        )
        self._add_attachment_paths(paths)

    # 根据类型保留文档正文或创建图片预览。
    def _add_attachment_paths(self, paths):
        from .media_util import CHAT_IMAGE_SUFFIXES, read_chat_document

        errors = []
        for raw in paths:
            path = Path(raw)
            try:
                if path.suffix.lower() in CHAT_IMAGE_SUFFIXES:
                    if len(self.pending_images) >= 4:
                        raise ValueError("单轮最多 4 张图片")
                    self.pending_images.append(file_to_data_url(path))
                elif path not in self.pending_files:
                    if len(self.pending_files) >= 4:
                        raise ValueError("单轮最多 4 份文档")
                    self.pending_files[path] = read_chat_document(path)
            except (OSError, ValueError) as exc:
                errors.append(f"{path.name} · {exc}")
        self.attach_strip.set_images(self.pending_images)
        self._refresh_attach_hint()
        self._render_pending_files()
        if errors:
            messagebox.showwarning("部分文件未添加", "\n".join(errors), parent=self.root)

    # 更新文档附件及其移除按钮。
    def _render_pending_files(self):
        for child in self.file_row.winfo_children():
            child.destroy()
        self.file_row.pack_forget()
        if self.pending_files:
            self.file_row.pack(fill="x", padx=10, before=self.send_bar)
        for path in self.pending_files:
            label = path.name if len(path.name) <= 22 else path.name[:19] + "…"
            self._button(self.file_row, label + " ×", lambda p=path: self._remove_file(p), ghost=True).pack(side="left")

    # 移除单份文档。
    def _remove_file(self, path):
        self.pending_files.pop(path, None)
        self._render_pending_files()

    # 清除已经发送或属于上一会话的附件。
    def _clear_turn_attachments(self):
        self.pending_files.clear()
        self.pending_images.clear()
        self.attach_strip.set_images([])
        self._refresh_attach_hint()
        self._render_pending_files()

    def _on_input_paste(self, event=None):
        data = clipboard_image_data_url()
        if not data:
            return None
        if len(self.pending_images) >= 4:
            messagebox.showinfo(ui.APP_TITLE, "最多附带 4 张图片。", parent=self.root)
            return "break"
        self.pending_images.append(data)
        self.attach_strip.set_images(self.pending_images)
        self._refresh_attach_hint()
        return "break"

    # 用相同的 Markdown 渲染路径显示本轮和历史回复。
    def _render_reply(self, text: str, *, linkify=True) -> str:
        widget = self.transcript
        begin = widget.index("end-1c")
        for block, value in markdown_blocks(text):
            if block == "table":
                self._render_table(value)
                continue
            if block == "rule":
                self._write(widget, "────────────────────────\n", "md_rule", linkify=False)
                continue
            base = {"heading": "md_heading", "code": "md_code", "quote": "md_quote",
                    "list": "md_list"}.get(block, "assistant_body")
            if block == "code":
                self._write(widget, value + "\n", base, linkify=False)
                continue
            for kind, content, url in inline_parts(value):
                start = widget.index("end-1c")
                styles = {"bold": "md_bold", "italic": "md_italic", "bold_italic": "md_bold_italic",
                          "strike": "md_strike", "code": "md_code"}
                parts = list(inline_parts(content)) if url else [(kind, content, "")]
                for style, fragment, _ in parts:
                    tags = (base, styles[style]) if style in styles else base
                    if block == "heading" and style == "bold":
                        tags = base
                    self._write(widget, fragment, tags, linkify=False)
                if url:
                    self._bind_link_range(widget, start, widget.index("end-1c"), url)
            self._write(widget, "\n", base, linkify=False)
        if linkify:
            self._linkify(widget)
        return begin

    # 用可换行的单元格呈现表格，保持中文列与列之间对齐。
    def _render_table(self, rows) -> None:
        width = max(320, self.transcript.winfo_width() - 90)
        columns = max(map(len, rows))
        if columns > 8:
            for row in rows:
                self._write(self.transcript, "  ·  ".join(plainize_markdown(cell) for cell in row) + "\n",
                            "assistant_body", linkify=False)
            return
        frame = tk.Frame(self.transcript, bg=PALETTE["line"])
        for row_index, row in enumerate(rows):
            for col in range(columns):
                text = row[col] if col < len(row) else ""
                link = next((url for kind, _, url in inline_parts(text) if kind == "link"), "")
                if not link and (match := _HTTP_URL.search(text)):
                    link = match.group()
                color = PALETTE["rail"] if row_index == 0 else PALETTE["paper" if row_index % 2 == 0 else "white"]
                parts = list(inline_parts(text))
                emphasized = len(parts) == 1 and parts[0][0] in {"bold", "bold_italic"}
                options = dict(text=plainize_markdown(text), anchor="nw", justify="left",
                               wraplength=max(30, width // columns - 20), padx=8, pady=5, bg=color,
                               fg=PALETTE["text"], font=(FONT, 10, "bold" if row_index == 0 or emphasized else "normal"))
                cell = tk.Label(frame, **options)
                if link:
                    cell.configure(cursor="hand2", fg=PALETTE["link"])
                    cell.bind("<ButtonRelease-1>", lambda event, url=link: self._open_url(url))
                cell.grid(row=row_index, column=col, sticky="nsew", padx=1, pady=1)
        self._embed(frame)

    def _note_citation_sources(self, sources: list[dict]) -> None:
        for item in sources:
            url = str(item.get("url") or "").strip()
            if url.startswith(("http://", "https://")) and url not in self.citation_urls:
                self.citation_urls.append(url)

    def _append_source_links(self, sources: list[dict]) -> None:
        if not sources:
            return
        self._note_citation_sources(sources)

    # 创建一条空白草稿，发送第一条消息后由网关保存。
    def _new_session(self, event=None):
        if self.job:
            return "break"
        self._show_chat()
        self.current = "agent:main:desktop-" + uuid4().hex
        self.thread_name.set(ui.NEW_THREAD_NAME)
        self.thread_list.selection_remove(self.thread_list.selection())
        self._write(self.transcript, EMPTY_TRANSCRIPT + f"\n\n{ui.EMPTY_HINT}", "empty", clear=True)
        self._write(self.activity_log, "", clear=True)
        self.input.delete("1.0", "end")
        self._clear_turn_attachments()
        self.public_query.set("")
        if self.readable_accounts:
            self.account_picker.current(0)
        self.input.focus_set()
        return "break"

    # 更新侧栏标题，并保留当前会话的选中状态。
    def _render_sessions(self, sessions):
        self.sessions = sessions
        self.thread_list.delete(*self.thread_list.get_children())
        for index, session in enumerate(sessions):
            title = session.get("title") or ui.UNTITLED_SESSION
            item = self.thread_list.insert("", "end", iid=str(index), text=title)
            if session["key"] == self.current:
                self.thread_list.selection_set(item)
                self.thread_name.set(title)

    # 在资料页点击已选中的会话时返回正文。
    def _resume_visible_chat(self, event):
        item = self.thread_list.identify_row(event.y)
        if item and item in self.thread_list.selection() and self.sessions[int(item)]["key"] == self.current:
            self._show_chat()

    # 在后台加载选中会话的历史。
    def _select_session(self, event=None):
        selected = self.thread_list.selection()
        if not selected or not self.client:
            return
        session = self.sessions[int(selected[0])]
        if session["key"] == self.current:
            if event is not None and self.thread_list.focus() == selected[0]:
                self._show_chat()
            return
        if self.job:
            selected = [str(i) for i, row in enumerate(self.sessions) if row["key"] == self.current]
            self.thread_list.selection_set(selected)
            return
        self._show_chat()
        self._work("history", lambda: (session, self.client.history(session["key"])), ui.LOADING["history"])

    # 刷新最近会话列表。
    def _refresh(self):
        if self.client:
            self._work("sessions", self.client.sessions, ui.LOADING["sessions"])
        else:
            self.connect_on_launch()

    def _fill_input(self, text: str) -> None:
        self._show_chat()
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        self.input.focus_set()

    # 创建左侧导航的文字入口。
    def _sidebar_row(self, parent, title, command):
        button = tk.Button(
            parent, text=title, command=command, anchor="w", cursor="hand2", relief="flat",
            bg=PALETTE["rail"], fg=PALETTE["text"], activebackground=PALETTE["active"],
            activeforeground=PALETTE["text"], font=(FONT, 10), borderwidth=0, padx=10, pady=6,
        )
        button.pack(fill="x", padx=12, pady=1)
        return button

    # 在左侧菜单集中工作台设置和对话操作。
    def _open_workspace_menu(self):
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="模型与设置", command=self._open_model_settings)
        menu.add_command(label="帮助", command=self._open_help)
        menu.add_separator()
        menu.add_command(
            label="隐藏活动栏" if self.activity_visible else "显示活动栏",
            command=self._show_chat_activity,
        )
        menu.add_command(label=ui.BTN_DELETE_THREAD, command=self._delete,
                         state="normal" if any(row["key"] == self.current for row in self.sessions) and not self.job else "disabled")
        button = self.workspace_menu_button
        try:
            menu.tk_popup(button.winfo_rootx() + button.winfo_width(), button.winfo_rooty())
        finally:
            menu.grab_release()

    # 显示对话并切换活动栏。
    def _show_chat_activity(self):
        self._show_chat()
        self._toggle_activity()

    # 切换中央页面，保持对话草稿并更新左侧选中状态。
    def _show_page(self, key, page):
        self.section = key
        if key in self.library_buttons:
            self.library_section = key
        for widget in self.content.grid_slaves():
            if widget is not page:
                widget.grid_remove()
        page.grid(row=0, column=0, sticky="nsew")
        self._set_activity_visible(self.activity_visible)
        active = "library" if key in self.library_buttons else key
        for name, button in self._icon_nav_buttons.items():
            button.configure(bg=PALETTE["icon_active" if name == active else "icon_rail"])
        for name, button in self.library_buttons.items():
            button.configure(bg=PALETTE["active" if name == key else "rail"])

    # 回到对话页。
    def _show_chat(self):
        self._show_page("chats", self.chat_page)

    # 从资料库图标回到最近使用的作品或素材页。
    def _open_library(self):
        if self.library_section == "creative":
            self._open_creative_library()
        else:
            self._open_works_library()

    # 在工作台内打开素材库。
    def _open_creative_library(self):
        if not self.client:
            return
        if self.creative_library is None:
            self.creative_library = CreativeLibraryPanel(
                self.content, self.client,
                on_chat_prompt=self._append_material_prompt,
                on_show_cards=self._show_publish_cards_from_library,
                on_attach=self._attach_material_bundle,
                media_home=self.launcher_home if self.local_client else None,
            )
        self._show_page("creative", self.creative_library)

    # 将素材备注添加到输入框，并预览个人本机素材中的文件。
    def _attach_material_bundle(self, bundle):
        self._show_chat()
        body = str(bundle.get("body_with_images") or bundle.get("body_draft") or "")
        links = bundle.get("links") or []
        if links:
            body += "\n\n参考链接\n" + "\n".join(links)
        if body:
            self._append_material_prompt(body)
        paths = bundle.get("media_paths") or []
        if paths and self.local_client:
            self._add_attachment_paths(paths)
        elif paths:
            self.status.set("已添加素材文字，团队网关上的文件请通过「上传文件」选取")

    # 将素材库内容追加到当前草稿。
    def _append_material_prompt(self, text):
        previous = self.input.get("1.0", "end-1c").strip()
        self._fill_input((previous + "\n\n" if previous else "") + text)

    # 在工作台内打开作品库。
    def _open_works_library(self):
        if not self.client:
            return
        if self.works_library is None:
            self.works_library = WorksLibraryPanel(
                self.content, self.client,
                on_chat_prompt=self._fill_input,
                on_show_cards=self._show_publish_cards_from_library,
            )
        if self.section != "works":
            self.works_library._load()
        self._show_page("works", self.works_library)

    def _show_publish_cards_from_library(self, cards: list[dict]) -> None:
        self._show_chat()
        self.transcript.configure(state="normal")
        self._write(self.transcript, "PyClaw\n", "assistant")
        self._publish_confirm_cards(cards)
        self.follow_tail = True
        self.transcript.see("end")
        self.root.lift()
        self.root.focus_force()

    # 在工作台内显示社交渠道和绑定状态。
    def _open_integrations(self):
        if not self.client:
            return
        if self.integrations is None:
            self.integrations = IntegrationPanel(self.content, self.client, self._readable_accounts)
        self._show_page("channels", self.integrations)

    # 直接打开设置的模型管理页。
    def _open_model_settings(self):
        self._open_app_settings()
        if self.app_settings and self.app_settings.winfo_exists():
            self.app_settings.show_model_tab()

    def _open_app_settings(self):
        if self.job:
            return
        if not self.client:
            if self.local_client:
                self.connect_on_launch()
            else:
                self._show_settings()
            return
        if self.app_settings and self.app_settings.winfo_exists():
            self.app_settings.lift()
            return

        self.app_settings = SettingsWindow(
            self.root,
            self.client,
            model_id=self.default_chat_model,
            on_catalog=self._apply_model_preferences,
            gateway_url=self.url,
            data_home=self.launcher_home,
            personal_embedded=bool(self.local_client),
            team_only=self.team_only,
            on_reconnect=None if self.local_client else self._show_settings,
            activity_visible=self.activity_visible,
            on_activity_visible=self._set_activity_visible,
        )

    def _open_help(self):
        if self.help_window and self.help_window.winfo_exists():
            self.help_window.lift()
            return
        self.help_window = HelpWindow(self.root, data_home=self.launcher_home)

    # 刷新外部账号选项，默认不读取任何账号。
    def _readable_accounts(self, accounts):
        self.readable_accounts = accounts
        if not accounts:
            self.external.pack_forget()
            return
        self.account_picker.configure(values=[
            "不读取外部资料",
            *(f"{'Gmail' if row['channel'] == 'gmail' else row['channel']} · {row['name']}" for row in accounts),
        ])
        self.account_picker.current(0)
        self.external.pack(fill="x", pady=(7, 0), before=self.send_bar)

    # 连接后采用网关保存的优先对话模型。
    def _apply_model_preferences(self, payload):
        previous = self.model_id if self.model_picker.current() > 0 else ""
        effort = self.effort_values[max(0, self.effort_picker.current())]
        self.model_options = [item for item in payload.get("models", []) if not item.get("generative")]
        self.default_chat_model = (payload.get("priority") or {}).get("chat") or "default"
        default = next((item for item in self.model_options if item["id"] == self.default_chat_model), None)
        if default is None:
            self.default_chat_model = "default"
        labels = ["默认 · " + (default["model"] if default else "网关模型")]
        labels.extend(f"{item['provider']} · {item['model']}" for item in self.model_options if item["id"] != "default")
        self.model_picker.configure(values=labels)
        options = [item["id"] for item in self.model_options if item["id"] != "default"]
        self.model_picker.current(options.index(previous) + 1 if previous in options else 0)
        self._choose_turn_model()
        if effort in self.effort_values:
            self.effort_picker.current(self.effort_values.index(effort))

    # 窗口较窄时缩短模型选择器以保留发送和附件按钮。
    def _resize_model_picker(self, event):
        width = 22 if event.width >= 495 else 12
        if int(self.model_picker.cget("width")) != width:
            self.model_picker.configure(width=width)

    # 切换下一轮的模型，按模型能力显示可用推理档位。
    def _choose_turn_model(self, event=None):
        index = self.model_picker.current()
        selectable = [item["id"] for item in self.model_options if item["id"] != "default"]
        self.model_id = selectable[index - 1] if 0 < index <= len(selectable) else self.default_chat_model
        model = next((item for item in self.model_options if item["id"] == self.model_id), {})
        self.effort_values = ["", *model.get("reasoning_levels", [])]
        labels = {"": "默认推理", "low": "低推理", "medium": "中推理", "high": "高推理"}
        self.effort_picker.configure(values=[labels[value] for value in self.effort_values])
        self.effort_picker.current(0)
        self.effort_picker.configure(state="readonly" if len(self.effort_values) > 1 else "disabled")

    # 请求删除当前已保存的会话。
    def _delete(self):
        if self.job or not self.client or not any(item["key"] == self.current for item in self.sessions):
            return
        if messagebox.askyesno(ui.DELETE_THREAD_TITLE, ui.DELETE_THREAD_BODY, parent=self.root):
            key = self.current
            self._work("delete", lambda: (self.client.delete_session(key), self.client.sessions()), ui.LOADING["delete"])

    # 显示网关设置窗口，个人令牌只在当前进程内使用。
    def _show_settings(self):
        if self.local_client:
            return
        if self.job:
            return
        if self.settings and self.settings.winfo_exists():
            self.settings.lift()
            return
        box = tk.Toplevel(self.root)
        self.settings = box
        box.title("登录 PyClaw")
        box.transient(self.root)
        box.resizable(False, False)
        body = tk.Frame(box, bg=PALETTE["paper"], padx=20, pady=18)
        body.pack(fill="both", expand=True)
        address = tk.StringVar(value=self.url)
        name = tk.StringVar()
        password = tk.StringVar()
        token = tk.StringVar()
        self._label(body, "网关地址", weight="bold").pack(anchor="w", pady=(0, 6))
        ttk.Entry(body, textvariable=address, width=46).pack(fill="x", pady=(0, 13))
        tabs = ttk.Notebook(body)
        tabs.pack(fill="x")
        account = tk.Frame(tabs, bg=PALETTE["paper"], padx=12, pady=12)
        existing = tk.Frame(tabs, bg=PALETTE["paper"], padx=12, pady=12)
        tabs.add(account, text="账号登录")
        if not self.team_only:
            tabs.add(existing, text="已有令牌")
        self._label(account, "账号", weight="bold").pack(anchor="w", pady=(0, 6))
        name_entry = ttk.Entry(account, textvariable=name)
        name_entry.pack(fill="x", pady=(0, 12))
        self._label(account, "密码", weight="bold").pack(anchor="w", pady=(0, 6))
        ttk.Entry(account, textvariable=password, show="●").pack(fill="x", pady=(0, 12))
        self._label(existing, "个人令牌或个人模式网关令牌", weight="bold").pack(anchor="w", pady=(0, 6))
        ttk.Entry(existing, textvariable=token, show="●").pack(fill="x", pady=(0, 12))

        # 在后台登录或申请账号，令牌由客户端接收和使用。
        def connect(event=None, *, register=False):
            if self.job:
                return
            use_account = tabs.index("current") == 0
            account_name, account_password = name.get().strip(), password.get()
            if use_account and (not account_name or not account_password):
                messagebox.showerror("账号登录", "请输入账号和密码", parent=box)
                return
            try:
                client = GatewayClient(address.get(), "" if use_account else token.get())
            except GatewayError as exc:
                messagebox.showerror("连接设置", str(exc), parent=box)
                return

            # 按选择完成密码认证，再读取当前账号的会话列表。
            def authenticate():
                if use_account:
                    client.authenticate(account_name, account_password, register=register)
                return self._connection_info(client)

            if self._work("connected", authenticate, "正在申请…" if register else "正在登录…"):
                password.set("")
                token.set("")

        buttons = tk.Frame(account, bg=PALETTE["paper"])
        buttons.pack(fill="x")
        self._button(buttons, "登录", connect, primary=True).pack(side="right")
        self._button(buttons, "申请账号", lambda: connect(register=True)).pack(side="right", padx=(0, 8))
        self._button(existing, "连接", connect, primary=True).pack(anchor="e")
        box.bind("<Return>", connect)
        name_entry.focus_set()

    # 启动后台工作，所有界面更新由主线程处理。
    def _work(self, kind, action, status):
        if self.job:
            return False
        self.job = True
        self.status.set(status)
        self.send_button.configure(state="disabled")

        # 把结果或错误交回主线程。
        def run():
            try:
                self.events.put((kind, action()))
            except Exception as exc:
                self.events.put(("failed", str(exc)))

        threading.Thread(target=run, name=f"pyclaw-desktop-{kind}", daemon=True).start()
        return True

    # 发起流式对话，单独传递用户明确提交的公网关键词。
    def _send(self, event=None):
        if self.section != "chats" or self.job:
            return "break"
        if not self.client:
            self.connect_on_launch()
            return "break"
        text = self.input.get("1.0", "end-1c").strip()
        images = list(self.pending_images)
        files = list(self.pending_files.items())
        if not text and not images and not files:
            return "break"
        request_text = "\n\n".join(filter(None, [
            text, *(f"【附件：{path.name}】\n{content}" for path, content in files),
        ]))
        if len(request_text) > 20000:
            self.status.set("正文和附件合计最多 20,000 字，请减少附件或缩短正文")
            return "break"
        effort = self.effort_values[max(0, self.effort_picker.current())]
        query = self.public_query.get().strip() if self.managed else ""
        account_index = self.account_picker.current()
        account = self.readable_accounts[account_index - 1]["id"] if 0 < account_index <= len(self.readable_accounts) else ""
        if len(query) > 500:
            self.status.set("公网关键词最多 500 字符")
            return "break"
        if self.transcript.get("1.0", "end-1c").startswith(EMPTY_TRANSCRIPT):
            self._write(self.transcript, "", clear=True)
        self._write(self.transcript, "你\n", "you")
        body = text or "（附件）"
        if files:
            body += "\n" + "、".join(path.name for path, _ in files)
        if images:
            body += f"\n（附带 {len(images)} 张图片）"
        self._write(self.transcript, body + "\n", "user_body")
        self._write(self.transcript, "\n")
        self.input.delete("1.0", "end")
        self._clear_turn_attachments()
        self.citation_urls.clear()
        self.public_query.set("")
        if self.readable_accounts:
            self.account_picker.current(0)
        self._write(self.activity_log, "", clear=True)
        self.reply_started = self.received_delta = False
        self._reply_chunks.clear()
        self._pending_publish_cards.clear()
        self._reasoning_banner = False
        self._reasoning_chars = 0
        client, session, model_id = self.client, self.current, self.model_id

        # 消费 SSE 并在返回最终事件后刷新当前用户的会话列表。
        def receive():
            finished = False
            uploads = [compress_image_data_url(url) for url in images]
            if sum(len(url.encode("utf-8")) for url in uploads) > 3_800_000:
                raise GatewayError("图片压缩后仍过大，请裁剪图片或分次发送")
            for kind, payload in client.stream_chat(
                session, request_text, query, model_id, account, images=uploads, reasoning_effort=effort,
            ):
                self.events.put(("stream", (kind, payload)))
                finished |= kind == "done"
            if not finished:
                raise GatewayError("对话流提前结束")
            return client.sessions()

        self._work("sessions", receive, "正在等待回复…")
        return "break"

    def _voice_input(self, event=None):
        if self.job or self.voice_active:
            return "break"
        self.voice_active = True
        self.voice_button.configure(state="disabled")
        session = self.current
        self.status.set("正在聆听（请说话）…")

        def run():
            try:
                from .speech_input import transcribe_microphone

                text = transcribe_microphone()
                self.events.put(("voice", (session, text)))
            except Exception as exc:
                self.events.put(("voice_error", str(exc)))

        threading.Thread(target=run, name="pyclaw-desktop-voice", daemon=True).start()
        return "break"

    # 根据当前事件增量显示模型回复、工具动作或公网来源。
    def _stream_event(self, kind, payload):
        if kind == "message.delta":
            self._begin_reply()
            piece = payload.get("text", "")
            self._reply_chunks.append(piece)
            self._write(self.transcript, piece, ("assistant_body", "assistant_pending"), linkify=False)
            self.received_delta = True
            self.status.set("正在输出…")
            self.transcript.update_idletasks()
        elif kind == "tool.before":
            self._write(self.activity_log, "调用 · " + payload.get("tool", "工具") + "\n")
        elif kind == "message.reasoning":
            self._reasoning_chars += len(payload.get("text") or "")
            if not self._reasoning_banner:
                self._write(self.activity_log, "思考中（折叠，不占对话正文）\n", "ok")
                self._reasoning_banner = True
            self.status.set(f"思考中… {self._reasoning_chars} 字")
        elif kind == "search.progress":
            event_type = str(payload.get("type") or "")
            if event_type == "call_started":
                action = payload.get("call") or {}
                if isinstance(action, dict):
                    act = action.get("action") or {}
                    if isinstance(act, dict) and act.get("type") == "search":
                        queries = act.get("queries") or []
                        hint = "、".join(str(q) for q in queries[:3]) if queries else ""
                        line = "联网检索" + (f"：{hint}" if hint else "") + "\n"
                        self._write(self.activity_log, line, "ok")
        elif kind == "tool.result":
            ok = bool(payload.get("ok"))
            status = "完成" if ok else "失败"
            self._write(self.activity_log, status + " · " + payload.get("tool", "工具") + "\n", "ok" if ok else "bad")
            for item in payload.get("sources") or []:
                title = str(item.get("title") or "来源")
                url = str(item.get("url") or "")
                self._write(self.activity_log, title + "\n", "ok")
                if url:
                    self._write(self.activity_log, url + "\n", "source")
            if ok and payload.get("sources"):
                self._append_source_links(payload["sources"])
            if payload.get("display") == "shipments" and payload.get("cards"):
                self._shipment_cards(payload["cards"])
            elif payload.get("display") == "publish_confirm" and payload.get("cards"):
                self._pending_publish_cards.extend(payload["cards"])
            elif payload.get("display") == "publish_compare" and payload.get("comparison"):
                self._publish_compare_card(payload["comparison"])
            elif payload.get("display") == "publish_heat" and payload.get("analysis"):
                self._publish_heat_card(payload["analysis"])
            elif payload.get("display") == "audience_inference" and payload.get("inference"):
                self._audience_inference_card(payload["inference"])
            elif payload.get("display") == "gate" and payload.get("gate"):
                self._gate_card(payload["gate"])
        elif kind == "public.search":
            if payload.get("error"):
                self._write(self.activity_log, payload["error"] + "\n", "bad")
            self._note_citation_sources(payload.get("sources", []))
            for item in payload.get("sources", []):
                self._write(self.activity_log, "公网 · " + item["title"] + "\n", "ok")
                self._write(self.activity_log, item["url"] + "\n", "source")
        elif kind == "done":
            reply = (payload.get("reply") or "".join(self._reply_chunks)).strip()
            ranges = self.transcript.tag_ranges("assistant_pending")
            for offset in range(len(ranges) - 2, -1, -2):
                self.transcript.delete(ranges[offset], ranges[offset + 1])
            begin = self.transcript.index("end-1c")
            if reply:
                self._begin_reply()
                begin = self._render_reply(reply)
            self._reply_chunks.clear()
            if self._reasoning_chars and self._reasoning_banner:
                self._write(
                    self.activity_log,
                    f"思考结束（约 {self._reasoning_chars} 字，未写入上下文）\n",
                    "source",
                )
            if payload.get("error"):
                self._write(self.transcript, "\n" + payload["error"], "error")
            self._write(self.transcript, "\n\n", linkify=False)
            self._linkify(self.transcript)
            self._linkify_citations(self.transcript, begin)
            self._linkify(self.activity_log)
            self._publish_confirm_cards(self._pending_publish_cards)
            self._pending_publish_cards.clear()

    # 在收到首个片段时添加助手标记。
    def _begin_reply(self):
        if not self.reply_started:
            self._write(self.transcript, "PyClaw\n", "assistant")
            self.reply_started = True

    # 从后台队列取结果，并更新活动、连接、会话和文稿。
    def _poll(self):
        for _ in range(100):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "stream":
                self._stream_event(*value)
                continue
            if kind == "voice":
                self.voice_active = False
                self.voice_button.configure(state="normal")
                session, text = value
                if text and session == self.current:
                    previous = self.input.get("1.0", "end-1c")
                    self.input.insert("end", (" " if previous and not previous[-1].isspace() else "") + text)
                    self.input.focus_set()
                self.status.set(ui.STATUS_ON if self.client else ui.STATUS_OFF)
                continue
            if kind == "voice_error":
                self.voice_active = False
                self.voice_button.configure(state="normal")
                messagebox.showwarning(ui.APP_TITLE, value, parent=self.root)
                self.status.set(ui.STATUS_ON if self.client else ui.STATUS_OFF)
                continue
            self.job = False
            self.send_button.configure(state="normal")
            self.status.set(ui.STATUS_ON if self.client else ui.STATUS_OFF)
            if kind == "connected":
                if self.integrations and self.integrations.winfo_exists():
                    self.integrations.destroy()
                    self.integrations = None
                for field in ("works_library", "creative_library"):
                    panel = getattr(self, field)
                    if panel is not None:
                        panel.destroy()
                        setattr(self, field, None)
                self._show_chat()
                if self.app_settings and self.app_settings.winfo_exists():
                    self.app_settings.destroy()
                if self.help_window and self.help_window.winfo_exists():
                    self.help_window.destroy()
                self.model_id = "default"
                self.model_picker.set("")
                self.effort_picker.set("")
                if self.settings and self.settings.winfo_exists():
                    self.settings.destroy()
                self.client, info, sessions, accounts, models = value
                self.url = self.client.url
                workspace = info.get("workspace")
                if workspace and self.local_client:
                    self.launcher_home = Path(str(workspace)).parent
                else:
                    self.launcher_home = Path.home() / ".pyclaw"
                self._launchers_snapshot = None
                self.managed = bool(info.get("managed_access"))
                if self.managed:
                    self.search.pack(fill="x", pady=(7, 0), before=self.send_bar)
                else:
                    self.search.pack_forget()
                self._apply_model_preferences(models)
                self.status.set(ui.STATUS_ON_PERSONAL if not self.managed else f"{ui.STATUS_ON} · 多用户")
                self._new_session()
                self._readable_accounts(accounts)
                self._render_sessions(sessions)
            elif kind == "sessions":
                self._render_sessions(value)
            elif kind == "history":
                session, messages = value
                self.current = session["key"]
                self.input.delete("1.0", "end")
                self._clear_turn_attachments()
                self.thread_name.set(session.get("title") or "未命名对话")
                self._write(self.transcript, "", clear=True)
                self._write(self.activity_log, "", clear=True)
                pending_publish: list[dict] = []
                for message in messages:
                    if message["role"] == "user":
                        self._publish_confirm_cards(pending_publish)
                        pending_publish.clear()
                    if message["role"] in {"user", "assistant"} and (message.get("content") or (message.get("meta") or {}).get("image_count")):
                        user = message["role"] == "user"
                        self._write(self.transcript, "你\n" if user else "PyClaw\n", "you" if user else "assistant")
                        if user:
                            body = message["content"]
                            if count := (message.get("meta") or {}).get("image_count"):
                                body += f"\n（附带 {count} 张图片）"
                            self._write(self.transcript, body + "\n", "user_body")
                        else:
                            begin = self._render_reply(message["content"], linkify=False)
                            self._linkify_citations(self.transcript, begin, (message.get("meta") or {}).get("source_urls", []))
                        self._write(self.transcript, "\n")
                    elif message["role"] == "tool":
                        self._write(self.activity_log, "历史工具 · " + (message.get("name") or "工具") + "\n", "source")
                        self._render_stored_tool(message.get("content") or "", pending_publish)
                self._publish_confirm_cards(pending_publish)
                self._linkify(self.transcript)
            elif kind == "delete":
                deleted, sessions = value
                if deleted:
                    self._new_session()
                self._render_sessions(sessions)
            elif kind == "failed":
                self.status.set(value)
                if self.settings and self.settings.winfo_exists():
                    messagebox.showerror("登录失败", value, parent=self.settings)
                elif self.client:
                    self._write(self.activity_log, value + "\n")
                else:
                    messagebox.showerror("连接失败", value, parent=self.root)
        self.root.after(30, self._poll)


# 打开 PyClaw 桌面客户端并运行窗口事件循环。
def launch(url: str, *, local_client: GatewayClient | None = None, team_only: bool = False) -> None:
    root = tk.Tk()
    app = Desktop(root, url, local_client=local_client, team_only=team_only)
    root.after_idle(app.connect_on_launch)
    root.mainloop()
