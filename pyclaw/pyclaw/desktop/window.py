"""使用 Tk 创建独立的 PyClaw 桌面工作区。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from uuid import uuid4

from .client import GatewayClient, GatewayError
from .integrations import IntegrationWindow


PALETTE = {
    "paper": "#f7f7f6", "white": "#ffffff", "line": "#e6e6e4",
    "text": "#1c1c1c", "muted": "#6f6f6c", "rail": "#ffffff",
    "rail_hover": "#f1f1ef", "rail_text": "#1c1c1c", "rail_muted": "#6f6f6c",
    "accent": "#1d684c", "accent_hover": "#16553d", "active": "#f1f1ef",
    "error": "#9d3b2e", "user_bg": "#f3f3f1", "activity": "#ffffff",
}
FONT = "Microsoft YaHei UI"
EMPTY_TRANSCRIPT = "开始一段新对话。"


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
        self.status = tk.StringVar(value="未连接")
        self.thread_name = tk.StringVar(value="新对话")
        self.model = tk.StringVar(value="未连接网关")
        self.public_query = tk.StringVar()
        self.readable_accounts: list[dict] = []
        self.activity_visible = True
        self.settings: tk.Toplevel | None = None
        self.integrations: IntegrationWindow | None = None
        self.model_id = "default"

        root.title("PyClaw · 工作台")
        root.geometry("1180x760")
        root.minsize(900, 560)
        root.configure(bg=PALETTE["paper"])
        self._build()
        self._new_session()
        root.bind("<Control-n>", self._new_session)
        root.bind("<Control-Return>", self._send)
        root.after(30, self._poll)

    # 个人模式直接连接进程内网关，团队或手动模式打开连接窗口。
    def connect_on_launch(self):
        if self.local_client:
            client = self.local_client
            self._work("connected", lambda: self._connection_info(client), "正在打开本机工作台…")
        else:
            self._show_settings()

    # 获取当前连接的模式、会话和本人已绑定的可读账号。
    def _connection_info(self, client):
        info, sessions = client.overview()
        if self.team_only and not info.get("managed_access"):
            raise GatewayError("团队客户端需要连接已启用多用户的网关")
        accounts = client.json("/api/integrations").get("readable_accounts", [])
        return client, info, sessions, accounts

    # 创建统一的文本标签。
    def _label(self, parent, text="", *, variable=None, size=10, weight="normal",
               background="paper", foreground="text"):
        options = {"textvariable": variable} if variable else {"text": text}
        return tk.Label(parent, **options, bg=PALETTE[background], fg=PALETTE[foreground],
                        font=(FONT, size, weight), anchor="w")

    # 创建实心、侧栏或线框操作按钮，并在指针经过时轻轻变色。
    def _button(self, parent, text, action, *, primary=False, rail=False, ghost=False):
        if primary:
            bg, fg, hover = "accent", "rail_text", "accent_hover"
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
            relief="flat", cursor="hand2", borderwidth=0, padx=14, pady=8,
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

    # 组装会话导航、主对话区和活动面板。
    def _build(self):
        root = self.root
        root.grid_rowconfigure(0, weight=1)
        root.grid_columnconfigure(1, weight=1)
        rail = tk.Frame(root, bg=PALETTE["rail"], width=248, highlightthickness=1,
                        highlightbackground=PALETTE["line"])
        rail.grid(row=0, column=0, sticky="nsew")
        rail.pack_propagate(False)

        brand = tk.Frame(rail, bg=PALETTE["rail"])
        brand.pack(fill="x", padx=18, pady=(22, 16))
        mark = tk.Label(brand, text="P", bg=PALETTE["accent"], fg="#ffffff",
                        font=(FONT, 12, "bold"), width=2, pady=2)
        mark.pack(side="left", padx=(0, 10))
        titles = tk.Frame(brand, bg=PALETTE["rail"])
        titles.pack(side="left", fill="x", expand=True)
        self._label(titles, "PyClaw", size=18, weight="bold", background="rail", foreground="rail_text").pack(anchor="w")
        self._label(titles, "工作台", background="rail", foreground="rail_muted").pack(anchor="w")
        self._button(rail, "＋  新建对话", self._new_session, primary=True).pack(fill="x", padx=16, pady=(2, 8))
        self._button(rail, "集成与模型", self._open_integrations, rail=True).pack(
            fill="x", padx=16, pady=(0, 18)
        )
        self._label(rail, "最近会话", weight="bold", background="rail", foreground="rail_muted").pack(anchor="w", padx=20)
        self.thread_list = tk.Listbox(
            rail, bg=PALETTE["rail"], fg=PALETTE["rail_text"], selectbackground=PALETTE["rail_hover"],
            selectforeground=PALETTE["rail_text"], activestyle="none", font=(FONT, 10),
            borderwidth=0, highlightthickness=0, selectborderwidth=0, exportselection=False,
        )
        self.thread_list.pack(fill="both", expand=True, padx=12, pady=(8, 12))
        self.thread_list.bind("<<ListboxSelect>>", self._select_session)

        middle = tk.Frame(root, bg=PALETTE["paper"])
        middle.grid(row=0, column=1, sticky="nsew")
        middle.grid_columnconfigure(0, weight=1)
        middle.grid_rowconfigure(2, weight=1)

        bar = tk.Frame(middle, bg=PALETTE["paper"])
        bar.grid(row=0, column=0, sticky="ew", padx=28, pady=(18, 0))
        names = tk.Frame(bar, bg=PALETTE["paper"])
        names.pack(side="left", fill="x", expand=True)
        self._label(names, variable=self.thread_name, size=18, weight="bold").pack(anchor="w")
        self._label(names, variable=self.model, foreground="muted").pack(anchor="w", pady=(2, 0))
        self._button(bar, "活动", self._toggle_activity, ghost=True).pack(side="right", pady=(4, 0))
        self._button(bar, "删除会话", self._delete, ghost=True).pack(side="right", padx=(0, 8), pady=(4, 0))
        tk.Frame(middle, bg=PALETTE["line"], height=1).grid(row=1, column=0, sticky="ew", pady=(14, 0))

        reading = tk.Frame(middle, bg=PALETTE["white"])
        reading.grid(row=2, column=0, sticky="nsew", padx=28, pady=(12, 0))
        self.transcript = tk.Text(
            reading, wrap="word", font=(FONT, 11), bg=PALETTE["white"], fg=PALETTE["text"],
            relief="flat", padx=6, pady=8, spacing1=1, spacing3=2, state="disabled", cursor="arrow",
            selectbackground=PALETTE["active"], insertwidth=0, borderwidth=0, highlightthickness=0,
        )
        self.transcript.tag_configure("you", foreground=PALETTE["accent"], font=(FONT, 9, "bold"), spacing1=10, spacing3=2)
        self.transcript.tag_configure(
            "user_body", background=PALETTE["user_bg"], font=(FONT, 11),
            lmargin1=12, lmargin2=12, rmargin=72, spacing1=6, spacing3=8,
        )
        self.transcript.tag_configure("assistant", foreground=PALETTE["text"], font=(FONT, 9, "bold"), spacing1=12, spacing3=2)
        self.transcript.tag_configure("assistant_body", font=(FONT, 11), spacing1=2, spacing3=2)
        self.transcript.tag_configure("empty", foreground=PALETTE["muted"], font=(FONT, 12), justify="center", spacing1=36)
        self.transcript.tag_configure("error", foreground=PALETTE["error"], spacing1=8)
        self.transcript.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(reading, command=self.transcript.yview)
        scroll.pack(side="right", fill="y")
        self.transcript.configure(yscrollcommand=self._scroll_changed)
        self.scrollbar = scroll

        composer = tk.Frame(middle, bg=PALETTE["paper"])
        composer.grid(row=3, column=0, sticky="ew", padx=28, pady=(10, 16))
        card = tk.Frame(composer, bg=PALETTE["white"], highlightbackground=PALETTE["line"], highlightthickness=1)
        card.pack(fill="x")
        self.input = tk.Text(
            card, height=2, wrap="word", font=(FONT, 11), bg=PALETTE["white"], fg=PALETTE["text"],
            relief="flat", padx=12, pady=10, highlightthickness=0, insertbackground=PALETTE["text"],
        )
        self.input.pack(fill="x")
        self.input.bind("<FocusIn>", lambda _event: card.configure(highlightbackground=PALETTE["accent"]))
        self.input.bind("<FocusOut>", lambda _event: card.configure(highlightbackground=PALETTE["line"]))
        self.search = tk.Frame(card, bg=PALETTE["white"])
        self._label(self.search, "公网关键词", background="white", foreground="muted").pack(side="left", padx=(12, 8))
        tk.Entry(
            self.search, textvariable=self.public_query, relief="flat", font=(FONT, 10),
            bg=PALETTE["paper"], fg=PALETTE["text"], insertbackground=PALETTE["text"],
            highlightthickness=1, highlightbackground=PALETTE["line"], highlightcolor=PALETTE["accent"],
        ).pack(side="left", fill="x", expand=True, ipady=4)
        self._label(self.search, "仅填可公开信息", background="white", foreground="muted", size=9).pack(
            side="left", padx=(8, 12)
        )

        self.external = tk.Frame(card, bg=PALETTE["white"])
        self._label(self.external, "外部账号", background="white", foreground="muted").pack(side="left", padx=(12, 8))
        self.account_picker = ttk.Combobox(self.external, state="readonly")
        self.account_picker.pack(side="left", fill="x", expand=True, ipady=2)
        self._label(self.external, "仅本轮 · 资料交给所选模型", background="white", foreground="muted", size=9).pack(
            side="left", padx=(8, 12)
        )

        self.send_bar = tk.Frame(card, bg=PALETTE["white"])
        self.send_bar.pack(fill="x", padx=10, pady=(4, 10))
        self._label(self.send_bar, variable=self.status, foreground="muted", background="white").pack(
            side="left", fill="x", expand=True, padx=(4, 8)
        )
        self._label(self.send_bar, "Ctrl+Enter", foreground="muted", background="white", size=9).pack(side="right", padx=(0, 8))
        self.send_button = self._button(self.send_bar, "发送", self._send, primary=True)
        self.send_button.pack(side="right")

        self.activity = tk.Frame(root, bg=PALETTE["activity"], width=268)
        self.activity.grid(row=0, column=2, sticky="nsew")
        self.activity.pack_propagate(False)
        self._label(self.activity, "活动", size=15, weight="bold", background="activity").pack(anchor="w", padx=16, pady=(20, 2))
        self._label(self.activity, "工具调用 · 公网来源", foreground="muted", size=9, background="activity").pack(anchor="w", padx=16)
        tk.Frame(self.activity, bg=PALETTE["line"], height=1).pack(fill="x", padx=16, pady=(12, 0))
        self.activity_log = tk.Text(
            self.activity, bg=PALETTE["activity"], fg=PALETTE["text"], wrap="word", relief="flat",
            padx=16, pady=12, state="disabled", font=(FONT, 10), spacing3=10, takefocus=False,
            borderwidth=0, highlightthickness=0, cursor="arrow",
        )
        self.activity_log.tag_configure("ok", foreground=PALETTE["accent"])
        self.activity_log.tag_configure("bad", foreground=PALETTE["error"])
        self.activity_log.tag_configure("source", foreground=PALETTE["muted"])
        self.activity_log.pack(fill="both", expand=True)

    # 更新滚动条并记录读者是否停留在最新消息。
    def _scroll_changed(self, first, last):
        self.scrollbar.set(first, last)
        self.follow_tail = float(last) > 0.98

    # 切换活动面板的可见性。
    def _toggle_activity(self):
        self.activity_visible = not self.activity_visible
        if self.activity_visible:
            self.activity.grid()
        else:
            self.activity.grid_remove()

    # 在只读文本框中追加内容，保留用户主动向上滚动的位置。
    def _write(self, widget, text, tag=(), *, clear=False):
        follow = widget is not self.transcript or self.follow_tail or clear
        widget.configure(state="normal")
        if clear:
            widget.delete("1.0", "end")
        widget.insert("end", text, tag)
        widget.configure(state="disabled")
        if follow:
            widget.see("end")

    # 创建一条空白草稿，发送第一条消息后由网关保存。
    def _new_session(self, event=None):
        if self.job:
            return "break"
        self.current = "agent:main:desktop-" + uuid4().hex
        self.thread_name.set("新对话")
        self.thread_list.selection_clear(0, "end")
        self._write(self.transcript, EMPTY_TRANSCRIPT + "\n\n在下面写下要处理的事。", "empty", clear=True)
        self._write(self.activity_log, "", clear=True)
        self.input.delete("1.0", "end")
        self.public_query.set("")
        if self.readable_accounts:
            self.account_picker.current(0)
        self.input.focus_set()
        return "break"

    # 更新侧栏标题，并保留当前会话的选中状态。
    def _render_sessions(self, sessions):
        self.sessions = sessions
        self.thread_list.delete(0, "end")
        for index, session in enumerate(sessions):
            title = session.get("title") or "未命名对话"
            self.thread_list.insert("end", "  " + title)
            if session["key"] == self.current:
                self.thread_list.selection_set(index)
                self.thread_name.set(title)

    # 在后台加载选中会话的历史。
    def _select_session(self, event=None):
        selected = self.thread_list.curselection()
        if not selected or not self.client:
            return
        if self.job:
            self._render_sessions(self.sessions)
            return
        session = self.sessions[selected[0]]
        if session["key"] == self.current:
            return
        self._work("history", lambda: (session, self.client.history(session["key"])), "正在读取会话…")

    # 刷新最近会话列表。
    def _refresh(self):
        if self.client:
            self._work("sessions", self.client.sessions, "正在刷新…")
        else:
            self.connect_on_launch()

    # 从侧栏打开当前账号的渠道设置和模型用量面板。
    def _open_integrations(self):
        if not self.client:
            self.connect_on_launch()
            return
        if self.integrations and self.integrations.winfo_exists():
            self.integrations.lift()
            return
        self.integrations = IntegrationWindow(
            self.root, self.client, self.model_id, self._select_model, self._readable_accounts
        )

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

    # 记录接下来聊天请求使用的模型，并更新主页面的模型名称。
    def _select_model(self, model):
        self.model_id = model["id"]
        self.model.set(f"{model['provider']}  /  {model['model']}")

    # 请求删除当前已保存的会话。
    def _delete(self):
        if self.job or not self.client or not any(item["key"] == self.current for item in self.sessions):
            return
        if messagebox.askyesno("删除会话", "确定删除当前会话和其中的消息？", parent=self.root):
            key = self.current
            self._work("delete", lambda: (self.client.delete_session(key), self.client.sessions()), "正在删除…")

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
        if self.job:
            return "break"
        if not self.client:
            self.connect_on_launch()
            return "break"
        text = self.input.get("1.0", "end-1c").strip()
        if not text:
            return "break"
        query = self.public_query.get().strip() if self.managed else ""
        account_index = self.account_picker.current()
        account = self.readable_accounts[account_index - 1]["id"] if 0 < account_index <= len(self.readable_accounts) else ""
        if len(query) > 500:
            self.status.set("公网关键词最多 500 字符")
            return "break"
        if self.transcript.get("1.0", "end-1c").startswith(EMPTY_TRANSCRIPT):
            self._write(self.transcript, "", clear=True)
        self._write(self.transcript, "你\n", "you")
        self._write(self.transcript, text + "\n", "user_body")
        self._write(self.transcript, "\n")
        self.input.delete("1.0", "end")
        self.public_query.set("")
        if self.readable_accounts:
            self.account_picker.current(0)
        self._write(self.activity_log, "", clear=True)
        self.reply_started = self.received_delta = False
        client, session, model_id = self.client, self.current, self.model_id

        # 消费 SSE 并在返回最终事件后刷新当前用户的会话列表。
        def receive():
            finished = False
            for kind, payload in client.stream_chat(session, text, query, model_id, account):
                self.events.put(("stream", (kind, payload)))
                finished |= kind == "done"
            if not finished:
                raise GatewayError("对话流提前结束")
            return client.sessions()

        self._work("sessions", receive, "正在等待回复…")
        return "break"

    # 根据当前事件增量显示模型回复、工具动作或公网来源。
    def _stream_event(self, kind, payload):
        if kind == "message.delta":
            self._begin_reply()
            self._write(self.transcript, payload.get("text", ""), "assistant_body")
            self.received_delta = True
        elif kind == "tool.before":
            self._write(self.activity_log, "调用 · " + payload.get("tool", "工具") + "\n")
        elif kind == "tool.result":
            ok = bool(payload.get("ok"))
            status = "完成" if ok else "失败"
            self._write(self.activity_log, status + " · " + payload.get("tool", "工具") + "\n", "ok" if ok else "bad")
        elif kind == "public.search":
            if payload.get("error"):
                self._write(self.activity_log, payload["error"] + "\n", "bad")
            for item in payload.get("sources", []):
                self._write(self.activity_log, "公网 · " + item["title"] + "\n", "ok")
                self._write(self.activity_log, item["url"] + "\n", "source")
        elif kind == "done":
            if not self.received_delta and payload.get("reply"):
                self._begin_reply()
                self._write(self.transcript, payload["reply"], "assistant_body")
            if payload.get("error"):
                self._write(self.transcript, "\n" + payload["error"], "error")
            self._write(self.transcript, "\n\n")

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
            self.job = False
            self.send_button.configure(state="normal")
            self.status.set("已连接" if self.client else "未连接")
            if kind == "connected":
                if self.integrations and self.integrations.winfo_exists():
                    self.integrations.destroy()
                self.model_id = "default"
                if self.settings and self.settings.winfo_exists():
                    self.settings.destroy()
                self.client, info, sessions, accounts = value
                self.url = self.client.url
                self.managed = bool(info.get("managed_access"))
                if self.managed:
                    self.search.pack(fill="x", pady=(7, 0), before=self.send_bar)
                else:
                    self.search.pack_forget()
                provider = info.get("provider", {})
                self.model.set(f"{provider.get('name', '')}  /  {provider.get('model', '')}")
                self.status.set("已连接 · 多用户" if self.managed else "已连接 · 个人")
                self._new_session()
                self._readable_accounts(accounts)
                self._render_sessions(sessions)
            elif kind == "sessions":
                self._render_sessions(value)
            elif kind == "history":
                session, messages = value
                self.current = session["key"]
                self.thread_name.set(session.get("title") or "未命名对话")
                self._write(self.transcript, "", clear=True)
                self._write(self.activity_log, "", clear=True)
                for message in messages:
                    if message["role"] in {"user", "assistant"} and message.get("content"):
                        user = message["role"] == "user"
                        self._write(self.transcript, "你\n" if user else "PyClaw\n", "you" if user else "assistant")
                        self._write(self.transcript, message["content"] + "\n", "user_body" if user else "assistant_body")
                        self._write(self.transcript, "\n")
                    elif message["role"] == "tool":
                        self._write(self.activity_log, "历史工具 · " + (message.get("name") or "工具") + "\n", "source")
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
