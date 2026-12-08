"""桌面侧栏打开的渠道、模型和用量面板。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .channel_directory import ChannelDirectory
from .client import GatewayClient
from .gmail_oauth import authorize


class IntegrationWindow(tk.Toplevel):
    # 构建两个标签页并读取当前网关的配置与用量。
    def __init__(self, owner, client: GatewayClient, model_id: str, on_model, on_accounts=None):
        super().__init__(owner)
        self.client = client
        self.model_id = model_id
        self.on_model = on_model
        self.on_accounts = on_accounts
        self.title("集成与模型 · PyClaw")
        self.geometry("1040x660")
        self.minsize(720, 505)
        self.configure(bg="#ffffff")
        self.transient(owner)
        self.work = queue.Queue()
        self.pending = False
        self.status = tk.StringVar(value="加载网关配置…")
        self.options: list[dict] = []

        container = ttk.Frame(self, padding=14)
        container.pack(fill="both", expand=True)
        tabs = ttk.Notebook(container)
        tabs.pack(fill="both", expand=True)
        social = ttk.Frame(tabs, padding=13)
        models = ttk.Frame(tabs, padding=13)
        tabs.add(social, text="社交渠道")
        tabs.add(models, text="模型与用量")
        self._build_channels(social)
        self._build_models(models)
        ttk.Label(container, textvariable=self.status, wraplength=650).pack(fill="x", pady=(9, 0))
        self.poll_timer = self.after(35, self._poll)
        self._task(self._load, self._render)

    # 创建带地区和类别筛选的平台目录，保留原来的授权操作。
    def _build_channels(self, parent):
        self.directory = ChannelDirectory(parent, self._connect_telegram, self._send_telegram,
                                          self._disconnect, self._account_action)
        self.directory.pack(fill="both", expand=True)

    # 创建可选模型、统计周期和各项用量列。
    def _build_models(self, parent):
        header = ttk.Frame(parent)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="接下来对话使用").pack(side="left", padx=(0, 8))
        self.model = ttk.Combobox(header, state="readonly", width=32)
        self.model.pack(side="left", fill="x", expand=True)
        self.model.bind("<<ComboboxSelected>>", self._choose_model)
        self.period = ttk.Combobox(header, state="readonly", values=("近 7 天", "近 30 天", "全部"), width=10)
        self.period.current(1)
        self.period.pack(side="right", padx=(7, 0))
        self.period.bind("<<ComboboxSelected>>", self._refresh_usage)
        self.totals = ttk.Label(parent, text="")
        self.totals.pack(anchor="w", pady=(0, 8))
        columns = {
            "provider": ("服务", 80), "model": ("模型", 145), "requests": ("请求", 52),
            "calls": ("调用", 52), "input_tokens": ("输入 Token", 86),
            "output_tokens": ("输出 Token", 86), "estimated_calls": ("估算调用", 77),
            "failed": ("失败", 52),
        }
        self.usage = ttk.Treeview(parent, columns=list(columns), show="headings")
        for key, (label, width) in columns.items():
            self.usage.heading(key, text=label)
            self.usage.column(key, width=width, minwidth=45, anchor="w" if key in ("provider", "model") else "e")
        self.usage.pack(fill="both", expand=True)

    # 运行网关请求，避免阻塞桌面事件循环。
    def _task(self, operation, done):
        if self.pending:
            return False
        self.pending = True
        self.status.set("正在处理…")

        # 在线程中执行网络请求，将结果交给 Tk 主线程。
        def run():
            try:
                self.work.put((done, operation(), ""))
            except Exception as exc:
                self.work.put((None, None, str(exc)))

        threading.Thread(target=run, name="pyclaw-integrations", daemon=True).start()
        return True

    # 将后台结果更新到面板。
    def _poll(self):
        try:
            done, result, error = self.work.get_nowait()
        except queue.Empty:
            pass
        else:
            self.pending = False
            self.status.set(error)
            if done:
                done(result)
        self.poll_timer = self.after(35, self._poll)

    # 在关闭窗口前撤销计时器，避免重新打开时保留旧账号面板。
    def destroy(self):
        self.after_cancel(self.poll_timer)
        super().destroy()

    # 获取渠道和模型目录以及默认 30 天统计。
    def _load(self):
        return (self.client.json("/api/integrations"), self.client.json("/api/models")["models"],
                self.client.json("/api/model-usage?days=30")["items"])

    # 显示初始网络响应，保留已选中的模型。
    def _render(self, payload):
        channels, self.options, usage = payload
        self._render_channels(channels)
        self.model.configure(values=[
            f"{item['provider']} / {item['model']}" + ("（默认）" if item["id"] == "default" else "")
            for item in self.options
        ])
        selected = next((i for i, item in enumerate(self.options) if item["id"] == self.model_id), 0)
        if self.options:
            self.model.current(selected)
        self._render_usage(usage)

    # 用网关返回的真实权限和状态更新渠道卡片。
    def _render_channels(self, data):
        self.directory.update_directory(data)
        if self.on_accounts:
            self.on_accounts(data.get("readable_accounts", []))

    # 显示每个模型的统计和合计。
    def _render_usage(self, rows):
        self.usage.delete(*self.usage.get_children())
        columns = self.usage["columns"]
        for row in rows:
            self.usage.insert("", "end", values=[row[column] for column in columns])
        requests = sum(row["requests"] for row in rows)
        tokens = sum(row["input_tokens"] + row["output_tokens"] for row in rows)
        self.totals.configure(text=f"{requests} 次对话请求  ·  {tokens:,} Token  ·  缺少服务回执时为估算")

    # 按选定周期重新读取当前用户的模型统计。
    def _refresh_usage(self, event=None):
        days = (7, 30, 0)[self.period.current()]
        self._task(lambda: self.client.json(f"/api/model-usage?days={days}")["items"], self._render_usage)

    # 更新下一条聊天请求要使用的模型。
    def _choose_model(self, event=None):
        index = self.model.current()
        if index >= 0:
            self.model_id = self.options[index]["id"]
            self.on_model(self.options[index])

    # 从目录发起账号绑定、测试连接、发送或解绑。
    def _account_action(self, action, channel, value):
        if action == "connect":
            self._account_form(channel, value["fields"])
            return
        identifier = value["id"]
        if action == "send":
            self._telegram_form(f"通过 {value['name']} 发送", ("收件人或频道 ID", "消息正文"),
                                "account_send", account=identifier)
            return
        if action == "disconnect" and not messagebox.askyesno(
            "解除绑定", f"从 PyClaw 删除「{value['name']}」的绑定和凭据？", parent=self
        ):
            return
        self._account_request(f"/{identifier}/{action}", {}, "验证通过" if action == "verify" else "已解除绑定")

    # 由平台适配器声明输入字段，密码与令牌始终遮盖显示。
    def _account_form(self, channel, fields):
        dialog = tk.Toplevel(self)
        dialog.title(f"绑定 {channel['name']} 账号")
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="填写平台签发的应用凭据或访问令牌。").pack(anchor="w", pady=(0, 10))
        entries = {}
        for field in fields:
            ttk.Label(body, text=field["label"]).pack(anchor="w")
            entry = ttk.Entry(body, width=46, show="●" if field["secret"] else "")
            entry.pack(fill="x", pady=(4, 8))
            entries[field["id"]] = entry

        # 提交凭据给 PyClaw 网关，并在官方验证后更新目录。
        def submit():
            credentials = {key: entry.get().strip() for key, entry in entries.items()}
            if not all(credentials.values()):
                messagebox.showerror(dialog.title(), "请填写全部凭据字段", parent=dialog)
                return
            if self._account_request("", {"channel": channel["id"], "credentials": credentials}, "验证通过，账号已绑定"):
                dialog.destroy()

        actions = ttk.Frame(body)
        actions.pack(fill="x")
        ttk.Button(actions, text="验证并绑定", command=submit).pack(side="right")
        if channel["id"] == "gmail":
            ttk.Button(actions, text="使用 Google 授权", command=lambda: self._gmail_form(dialog)).pack(
                side="right", padx=(0, 7)
            )
        next(iter(entries.values())).focus_set()

    # 用桌面 OAuth 客户端凭据发起系统浏览器授权，用户无需复制授权码。
    def _gmail_form(self, previous):
        previous.destroy()
        dialog = tk.Toplevel(self)
        dialog.title("授权 Gmail 只读访问")
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        entries = []
        for label, mask in (("Google 桌面应用 Client ID", ""), ("Google 桌面应用 Client Secret", "●")):
            ttk.Label(body, text=label).pack(anchor="w")
            entry = ttk.Entry(body, width=48, show=mask)
            entry.pack(fill="x", pady=(3, 8))
            entries.append(entry)
        ttk.Label(body, text="将在浏览器中打开 Google 只读授权页面。").pack(anchor="w", pady=(1, 8))

        # 等待 Google 回调并将授权码及 PKCE 验证串交给当前 PyClaw 网关。
        def submit():
            client_id, secret = (field.get().strip() for field in entries)

            # 请求本机回调后由网关签发并保存账号绑定。
            def apply():
                oauth = authorize(client_id, secret)
                self.client.json("/api/integrations/accounts", data={"channel": "gmail", "oauth": oauth})
                return self.client.json("/api/integrations")

            # 展示已通过验证的 Gmail 账号。
            def finished(result):
                self._render_channels(result)
                self.status.set("Gmail 已授权")

            if self._task(apply, finished):
                dialog.destroy()
                self.status.set("请在浏览器中完成 Google 授权…")

        ttk.Button(body, text="打开 Google 授权", command=submit).pack(anchor="e")
        entries[0].focus_set()

    # 提交账号操作，刷新当前平台的绑定状态。
    def _account_request(self, suffix, data, notice):
        # 执行操作后重新读取已验证的账号列表。
        def apply():
            self.client.json("/api/integrations/accounts" + suffix, data=data)
            return self.client.json("/api/integrations")

        # 更新卡片和详情，并报告结果。
        def finished(result):
            self._render_channels(result)
            self.status.set(notice)

        return self._task(apply, finished)

    # 收集机器人凭据与允许名单，凭据不写入桌面配置。
    def _connect_telegram(self):
        self._telegram_form("连接 Telegram", ("Bot Token", "允许的用户 ID（逗号分隔）"), "connect")

    # 由用户填写并确认一条消息的收件人与正文。
    def _send_telegram(self):
        self._telegram_form("发送 Telegram 消息", ("收件人用户 ID", "消息正文"), "send")

    # 创建仅包含本次操作所需字段的 Telegram 表单。
    def _telegram_form(self, title, labels, action, *, account=""):
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        entries = []
        for i, label in enumerate(labels):
            ttk.Label(body, text=label).pack(anchor="w")
            entry = ttk.Entry(body, width=48, show="●" if action == "connect" and i == 0 else "")
            entry.pack(fill="x", pady=(4, 9))
            entries.append(entry)

        # 收集字段，确认发送后再提交网关。
        def submit():
            first, second = (item.get().strip() for item in entries)
            if not first or not second:
                return
            if action != "connect" and not messagebox.askyesno(title, f"确认发送给 {first}？", parent=dialog):
                return
            if action == "account_send":
                if self._account_request(f"/{account}/send", {"target": first, "message": second},
                                         "平台已接受消息"):
                    dialog.destroy()
                return
            data = ({"token": first, "peers": [item.strip() for item in second.split(",") if item.strip()]}
                    if action == "connect" else {"peer": first, "message": second})
            if self._telegram(action, data):
                dialog.destroy()

        ttk.Button(body, text="连接" if action == "connect" else "发送", command=submit).pack(anchor="e")
        entries[0].focus_set()

    # 断开本次运行中连接的 Telegram 机器人。
    def _disconnect(self):
        self._telegram("disconnect", {})

    # 提交用户操作并加载最新的渠道状态。
    def _telegram(self, action, data):
        # 使用当前会话身份连接、断开或发送，随后刷新状态。
        def apply():
            self.client.json(f"/api/integrations/telegram/{action}", data=data)
            return self.client.json("/api/integrations")

        # 刷新状态并提示本次操作已完成。
        def finished(result):
            self._render_channels(result)
            self.status.set({"connect": "Telegram 已连接", "send": "消息已发送", "disconnect": "Telegram 已断开"}[action])

        return self._task(apply, finished)
