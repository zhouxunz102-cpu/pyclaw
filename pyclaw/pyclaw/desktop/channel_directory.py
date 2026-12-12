"""按地区和类别浏览平台卡片，并查看真实的接入方式。"""

from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk

from .client import GatewayClient, GatewayError
from .theme import FONT, PALETTE as THEME


REGIONS = {"all": "全部", "domestic": "国内", "overseas": "海外"}
PALETTE = {
    "panel": THEME["paper"], "card": THEME["white"], "line": THEME["line"],
    "ink": THEME["text"], "secondary": THEME["muted"], "accent": THEME["accent"],
    "active": THEME["accent_soft"], "ochre": THEME["muted"], "ochre_bg": THEME["rail"],
}


# 按地区、类别和搜索文本筛选渠道，保留目录中的编排顺序。
def filter_channels(items: list[dict], region: str, category: str, query: str = "") -> list[dict]:
    phrase = query.strip().casefold()
    return [
        item for item in items
        if (region == "all" or item["region"] == region)
        and (category == "全部分类" or item["category"] == category)
        and (not phrase or phrase in f"{item['name']} {item['id']}".casefold())
    ]


class ChannelDirectory(ttk.Frame):
    # 创建地区筛选、滚动卡片列表和可打开的操作面板。
    def __init__(self, parent, on_connect, on_send_native, on_disconnect, on_account):
        super().__init__(parent)
        self.data: dict = {}
        self.items: list[dict] = []
        self.visible: list[dict] = []
        self.selected = ""
        self.region = "all"
        self.columns = 0
        self.on_connect = on_connect
        self.on_send_native = on_send_native
        self.on_disconnect = on_disconnect
        self.on_account = on_account
        self.selected_account = ""

        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="平台目录", font=(FONT, 16, "bold")).pack(side="left")
        self.summary = ttk.Label(header)
        self.summary.pack(side="right")

        filters = ttk.Frame(self)
        filters.pack(fill="x", pady=(0, 11))
        self.region_buttons = {}
        for code, title in REGIONS.items():
            button = self._button(filters, title, lambda key=code: self._set_region(key))
            button.pack(side="left", padx=(0, 5))
            self.region_buttons[code] = button
        self.category = ttk.Combobox(filters, values=("全部分类",), state="readonly", width=12)
        self.category.current(0)
        self.category.pack(side="left", padx=(9, 8))
        self.category.bind("<<ComboboxSelected>>", self._apply_filter)
        ttk.Label(filters, text="搜索平台").pack(side="right", padx=(9, 5))
        self.query = tk.StringVar()
        ttk.Entry(filters, textvariable=self.query, width=19).pack(side="right", fill="x", expand=True)
        self.query.trace_add("write", self._apply_filter)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        list_area = ttk.Frame(body)
        list_area.grid(row=0, column=0, sticky="nsew")
        self.canvas = tk.Canvas(list_area, background=PALETTE["panel"], highlightthickness=0, width=475)
        self.canvas.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(list_area, orient="vertical", command=self.canvas.yview)
        scroll.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.card_area = tk.Frame(self.canvas, bg=PALETTE["panel"])
        self.canvas_window = self.canvas.create_window((0, 0), window=self.card_area, anchor="nw")
        self.card_area.bind("<Configure>", self._content_resized)
        self.canvas.bind("<Configure>", self._canvas_resized)
        self.canvas.bind("<MouseWheel>", self._scroll)
        self.detail = tk.Frame(body, width=264, bg=PALETTE["card"],
                               highlightthickness=1, highlightbackground=PALETTE["line"])
        self.detail.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        self.detail.pack_propagate(False)
        self.detail.grid_remove()

    # 创建与 PyClaw 工作台配色一致的文本按钮。
    def _button(self, parent, label, action, *, primary: bool = False):
        return tk.Button(parent, text=label, command=action, relief="flat", borderwidth=0,
                         bg=PALETTE["accent" if primary else "active"],
                         fg="white" if primary else PALETTE["ink"], cursor="hand2",
                         activebackground=PALETTE["line"], font=(FONT, 9, "bold"), padx=9, pady=5)

    # 创建带统一间距和字形的卡片文本。
    def _label(self, parent, text, *, bg="card", fg="ink", size=10, bold=False, wrap=0):
        return tk.Label(parent, text=text, bg=PALETTE[bg], fg=PALETTE[fg],
                        font=(FONT, size, "bold" if bold else "normal"),
                        anchor="w", justify="left", wraplength=wrap)

    # 更新目录和连接状态，保留已经选中的筛选条件。
    def update_directory(self, data: dict):
        self.data = data
        self.items = [{
            "region": "domestic" if row["id"] in {"feishu", "qqbot"} else "overseas",
            "category": "即时通讯", "mark": row["name"][:2], "integration": "directory", **row,
        } for row in data["channels"]]
        self._update_categories()
        self._apply_filter()

    # 切换地区，根据该地区可用分类调整菜单。
    def _set_region(self, region: str):
        self.region = region
        self._update_categories()
        self._apply_filter()

    # 更新所选地区的分类，并在可用时保留原来的选择。
    def _update_categories(self):
        categories = ["全部分类", *dict.fromkeys(
            item["category"] for item in filter_channels(self.items, self.region, "全部分类")
        )]
        current = self.category.get()
        self.category.configure(values=categories)
        self.category.set(current if current in categories else categories[0])

    # 结合地区、分类和搜索条件重新显示卡片。
    def _apply_filter(self, *_):
        self.visible = filter_channels(self.items, self.region, self.category.get(), self.query.get())
        self.summary.configure(text=f"{len(self.visible)} 个平台")
        for code, button in self.region_buttons.items():
            count = len(self.items) if code == "all" else sum(item["region"] == code for item in self.items)
            active = self.region == code
            button.configure(text=f"{REGIONS[code]} {count}", bg=PALETTE["accent" if active else "active"],
                             fg="white" if active else PALETTE["ink"])
        selected = next((item for item in self.visible if item["id"] == self.selected), None)
        if selected:
            self._render_detail(selected)
        else:
            self.selected = ""
            self.detail.grid_remove()
        self.canvas.yview_moveto(0)
        self._render_cards()

    # 在窗口尺寸变化时调整列数。
    def _canvas_resized(self, event):
        self.canvas.itemconfigure(self.canvas_window, width=event.width)
        columns = self._column_count()
        if columns != self.columns:
            self._render_cards()

    # 根据卡片宽度确定能显示的列数。
    def _column_count(self) -> int:
        return max(1, min(3, self.canvas.winfo_width() // 220))

    # 使滚动区域跟随卡片总高度。
    def _content_resized(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    # 按鼠标滚轮滚动平台列表。
    def _scroll(self, event):
        self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    # 按国内、海外分段排列卡片。
    def _render_cards(self):
        for child in self.card_area.winfo_children():
            child.destroy()
        self.columns = self._column_count()
        for col in range(3):
            self.card_area.grid_columnconfigure(
                col, weight=int(col < self.columns), uniform="platform" if col < self.columns else ""
            )
        if not self.visible:
            self._label(self.card_area, "当前筛选下没有平台", bg="panel", fg="secondary").grid(
                row=0, column=0, padx=10, pady=18, sticky="w"
            )
            return
        row = 0
        for code in ("domestic", "overseas"):
            matching = [item for item in self.visible if item["region"] == code]
            if not matching:
                continue
            heading = self._label(self.card_area, f"{REGIONS[code]}平台", bg="panel", size=11, bold=True)
            heading.grid(row=row, column=0, columnspan=self.columns, sticky="ew", padx=7, pady=(10, 5))
            heading.bind("<MouseWheel>", self._scroll)
            row += 1
            for index, channel in enumerate(matching):
                card = self._card(channel)
                card.grid(row=row + index // self.columns, column=index % self.columns,
                          sticky="nsew", padx=6, pady=5)
            row += (len(matching) + self.columns - 1) // self.columns

    # 获取当前平台的已绑定账号。
    def _accounts(self, channel: dict) -> list[dict]:
        return [account for account in self.data.get("accounts", []) if account["channel"] == channel["id"]]

    # 区分原生接口、管理权限和已绑定状态。
    def _state(self, channel: dict) -> tuple[str, str]:
        if channel["id"] not in self.data.get("native_platforms", {}):
            return "平台目录", "等待原生接入"
        if not self.data["native_platforms"][channel["id"]].get("can_bind"):
            return "原生接入", "由团队管理员管理"
        count = len(self._accounts(channel))
        if count:
            return "原生接入", f"已绑定 {count} 个账号"
        if channel["id"] == "telegram" and self.data.get("telegram_connected"):
            return "原生接入", "收信机器人已启动"
        return "原生接入", "可在客户端绑定"

    # 创建平台卡片，标记地区、用途及实际接入能力。
    def _card(self, channel: dict):
        selected = channel["id"] == self.selected
        card = tk.Frame(self.card_area, bg=PALETTE["card"], highlightbackground=PALETTE["accent" if selected else "line"],
                        highlightthickness=1, padx=11, pady=10)
        identity = tk.Frame(card, bg=PALETTE["card"])
        identity.pack(fill="x")
        mark = self._label(identity, channel["mark"], bg="active" if channel["region"] == "domestic" else "ochre_bg",
                           fg="accent" if channel["region"] == "domestic" else "ochre", bold=True)
        mark.configure(width=4, height=2, anchor="center")
        mark.pack(side="left", padx=(0, 7))
        name = self._label(identity, channel["name"], bold=True, wrap=135)
        name.pack(fill="x", expand=True, side="left")
        mode, status = self._state(channel)
        category = self._label(card, f"{channel['category']}  ·  {mode}", fg="secondary", size=9)
        category.pack(fill="x", pady=(6, 4))
        action = self._button(card, "查看", lambda: self._select(channel))
        action.pack(side="right", padx=(3, 0))
        wrap = max(85, self.canvas.winfo_width() // self.columns - 105)
        availability = self._label(card, status, fg="accent", size=9, wrap=wrap)
        availability.pack(side="left", fill="x", expand=True)
        for item in (card, identity, mark, name, category, availability, action):
            item.bind("<MouseWheel>", self._scroll)
            if item is not action:
                item.bind("<Button-1>", lambda event: self._select(channel))
        return card

    # 选中卡片后在右侧展示该平台的入口和允许操作。
    def _select(self, channel: dict):
        if self.selected != channel["id"]:
            self.selected_account = ""
        self.selected = channel["id"]
        self._render_detail(channel)
        self._render_cards()

    # 关闭右侧详情并恢复完整的卡片区域。
    def _close_detail(self):
        self.selected = ""
        self.detail.grid_remove()
        self._render_cards()

    # 打开经目录或网关验证的浏览器入口。
    @staticmethod
    def _open_url(url: str):
        try:
            normalized = GatewayClient(url).url
        except GatewayError:
            return
        webbrowser.open(normalized)

    # 显示平台用途、接入状态和已实现的操作。
    def _render_detail(self, channel: dict):
        self.detail.grid()
        for child in self.detail.winfo_children():
            child.destroy()
        bar = tk.Frame(self.detail, bg=PALETTE["card"])
        bar.pack(fill="x", padx=13, pady=(11, 6))
        self._label(bar, channel["name"], size=12, bold=True, wrap=168).pack(side="left")
        self._button(bar, "关闭", self._close_detail).pack(side="right")
        mode, status = self._state(channel)
        self._label(self.detail, f"{REGIONS[channel['region']]}  ·  {channel['category']}", fg="secondary").pack(
            fill="x", padx=13, pady=(0, 7)
        )
        ttk.Separator(self.detail, orient="horizontal").pack(fill="x", padx=13, pady=(0, 10))
        self._label(self.detail, mode, bold=True).pack(fill="x", padx=13)
        self._label(self.detail, status, fg="secondary", wrap=225).pack(fill="x", padx=13, pady=(3, 10))
        native = self.data.get("native_platforms", {}).get(channel["id"])
        if native and native.get("can_bind"):
            self._detail_action("绑定账号", lambda: self.on_account("connect", channel, native), primary=True)
            accounts = self._accounts(channel)
            if accounts:
                self._account_picker(channel, native, accounts)
            if not self.data.get("persistent_accounts"):
                self._label(self.detail, "凭据保留在本次网关运行中", fg="secondary", wrap=225).pack(
                    fill="x", padx=13, pady=(3, 5)
                )
        if channel["id"] == "telegram" and self.data.get("native_telegram"):
            if not self.data.get("telegram_connected") or self.data.get("telegram_can_send"):
                self._detail_action("配置机器人收信", self.on_connect)
            if self.data.get("telegram_can_send"):
                self._detail_action("通过收信机器人发送", self.on_send_native)
                self._detail_action("停止机器人收信", self.on_disconnect)
        if channel["guide"]:
            self._detail_action("打开官方说明", lambda: self._open_url(channel["guide"]))

    # 展示已绑定账号，允许重新验证、手动发送或解除绑定。
    def _account_picker(self, channel: dict, native: dict, accounts: list[dict]):
        self._label(self.detail, "已绑定账号", bold=True).pack(fill="x", padx=13, pady=(5, 4))
        picker = ttk.Combobox(self.detail, state="readonly", width=17,
                              values=[account["name"] for account in accounts])
        picker.pack(fill="x", padx=13, pady=(0, 4))
        current = next((i for i, account in enumerate(accounts) if account["id"] == self.selected_account), 0)
        picker.current(current)
        timestamp = self._label(self.detail, "", fg="secondary", size=9, wrap=225)
        timestamp.pack(fill="x", padx=13, pady=(0, 6))

        # 更新选中的账号以及该账号最后一次通过验证的时间。
        def change(event=None):
            account = accounts[picker.current()]
            self.selected_account = account["id"]
            timestamp.configure(text="最近验证 " + account["verified_at"].replace("T", " "))

        # 让操作从当前选中的账号取 ID。
        def apply(action):
            self.on_account(action, channel, accounts[picker.current()])

        picker.bind("<<ComboboxSelected>>", change)
        change()
        actions = tk.Frame(self.detail, bg=PALETTE["card"])
        actions.pack(fill="x", padx=13, pady=(0, 7))
        self._button(actions, "验证", lambda: apply("verify")).pack(side="left", padx=(0, 4))
        if native.get("can_send"):
            self._button(actions, "发送", lambda: apply("send")).pack(side="left", padx=(0, 4))
        self._button(actions, "解绑", lambda: apply("disconnect")).pack(side="left")

    # 将详情操作按按钮顺序排列，不重复展示导航。
    def _detail_action(self, label, action, *, primary=False):
        self._button(self.detail, label, action, primary=primary).pack(fill="x", padx=13, pady=(0, 6))
