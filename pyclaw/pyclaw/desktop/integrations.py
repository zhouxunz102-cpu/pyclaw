"""桌面打开的社交渠道与账号绑定面板。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from collections.abc import Callable

from tkinter import messagebox, ttk

from .channel_directory import ChannelDirectory
from .client import GatewayClient
from .gmail_oauth import authorize
from .theme import PALETTE


class IntegrationPanel(tk.Frame):
    def __init__(self, owner, client: GatewayClient, on_accounts: Callable | None = None):
        super().__init__(owner)
        self.client = client
        self.on_accounts = on_accounts
        self.configure(bg=PALETTE["paper"])
        self.work = queue.Queue()
        self.pending = False
        self.status = tk.StringVar(value="加载网关配置…")

        container = ttk.Frame(self, padding=14)
        container.pack(fill="both", expand=True)
        social = ttk.Frame(container, padding=4)
        social.pack(fill="both", expand=True)
        self.directory = ChannelDirectory(
            social, self._connect_telegram, self._send_telegram, self._disconnect, self._account_action,
        )
        self.directory.pack(fill="both", expand=True)
        ttk.Label(container, textvariable=self.status, wraplength=650).pack(fill="x", pady=(9, 0))
        self.poll_timer = self.after(35, self._poll)
        self._task(self._load, self._render)

    def _task(self, operation, done):
        if self.pending:
            return False
        self.pending = True
        self.status.set("正在处理…")

        def run():
            try:
                self.work.put((done, operation(), ""))
            except Exception as exc:
                self.work.put((None, None, str(exc)))

        threading.Thread(target=run, name="pyclaw-integrations", daemon=True).start()
        return True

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

    def destroy(self):
        self.after_cancel(self.poll_timer)
        super().destroy()

    def _load(self):
        return self.client.json("/api/integrations")

    def _render(self, channels):
        self._render_channels(channels)

    def _render_channels(self, data):
        self.directory.update_directory(data)
        if self.on_accounts:
            self.on_accounts(data.get("readable_accounts", []))

    def _account_action(self, action, channel, value):
        if action == "connect":
            self._account_form(channel, value["fields"])
            return
        identifier = value["id"]
        if action == "send":
            self._telegram_form(
                f"通过 {value['name']} 发送", ("收件人或频道 ID", "消息正文"), "account_send", account=identifier,
            )
            return
        if action == "disconnect" and not messagebox.askyesno(
            "解除绑定", f"从 PyClaw 删除「{value['name']}」的绑定和凭据？", parent=self,
        ):
            return
        self._account_request(f"/{identifier}/{action}", {}, "验证通过" if action == "verify" else "已解除绑定")

    def _account_form(self, channel, fields):
        dialog = tk.Toplevel(self)
        dialog.title(f"绑定 {channel['name']} 账号")
        dialog.transient(self.winfo_toplevel())
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="填写平台签发的应用凭据或访问令牌。").pack(anchor="w", pady=(0, 10))
        entries = {}
        for field in fields:
            ttk.Label(body, text=field["label"]).pack(anchor="w")
            entry = ttk.Entry(body, width=46, show="●" if field["secret"] else "")
            entry.pack(fill="x", pady=(4, 8))
            entries[field["id"]] = entry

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
                side="right", padx=(0, 7),
            )
        next(iter(entries.values())).focus_set()

    def _gmail_form(self, previous):
        previous.destroy()
        dialog = tk.Toplevel(self)
        dialog.title("授权 Gmail 只读访问")
        dialog.transient(self.winfo_toplevel())
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        entries = []
        for label, mask in (("Google 桌面应用 Client ID", ""), ("Google 桌面应用 Client Secret", "●")):
            ttk.Label(body, text=label).pack(anchor="w")
            entry = ttk.Entry(body, width=48, show=mask)
            entry.pack(fill="x", pady=(3, 8))
            entries.append(entry)
        ttk.Label(body, text="将在浏览器中打开 Google 只读授权页面。").pack(anchor="w", pady=(1, 8))

        def submit():
            client_id, secret = (field.get().strip() for field in entries)

            def apply():
                oauth = authorize(client_id, secret)
                self.client.json("/api/integrations/accounts", data={"channel": "gmail", "oauth": oauth})
                return self.client.json("/api/integrations")

            def finished(result):
                self._render_channels(result)
                self.status.set("Gmail 已授权")

            if self._task(apply, finished):
                dialog.destroy()
                self.status.set("请在浏览器中完成 Google 授权…")

        ttk.Button(body, text="打开 Google 授权", command=submit).pack(anchor="e")
        entries[0].focus_set()

    def _account_request(self, suffix, data, notice):
        def apply():
            self.client.json("/api/integrations/accounts" + suffix, data=data)
            return self.client.json("/api/integrations")

        def finished(result):
            self._render_channels(result)
            self.status.set(notice)

        return self._task(apply, finished)

    def _connect_telegram(self):
        self._telegram_form("连接 Telegram", ("Bot Token", "允许的用户 ID（逗号分隔）"), "connect")

    def _send_telegram(self):
        self._telegram_form("发送 Telegram 消息", ("收件人用户 ID", "消息正文"), "send")

    def _telegram_form(self, title, labels, action, *, account=""):
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.transient(self.winfo_toplevel())
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        entries = []
        for i, label in enumerate(labels):
            ttk.Label(body, text=label).pack(anchor="w")
            entry = ttk.Entry(body, width=48, show="●" if action == "connect" and i == 0 else "")
            entry.pack(fill="x", pady=(4, 9))
            entries.append(entry)

        def submit():
            first, second = (item.get().strip() for item in entries)
            if not first or not second:
                return
            if action != "connect" and not messagebox.askyesno(title, f"确认发送给 {first}？", parent=dialog):
                return
            if action == "account_send":
                if self._account_request(f"/{account}/send", {"target": first, "message": second}, "平台已接受消息"):
                    dialog.destroy()
                return
            data = (
                {"token": first, "peers": [item.strip() for item in second.split(",") if item.strip()]}
                if action == "connect"
                else {"peer": first, "message": second}
            )
            if self._telegram(action, data):
                dialog.destroy()

        ttk.Button(body, text="连接" if action == "connect" else "发送", command=submit).pack(anchor="e")
        entries[0].focus_set()

    def _disconnect(self):
        self._telegram("disconnect", {})

    def _telegram(self, action, data):
        def apply():
            self.client.json(f"/api/integrations/telegram/{action}", data=data)
            return self.client.json("/api/integrations")

        def finished(result):
            self._render_channels(result)
            self.status.set({"connect": "Telegram 已连接", "send": "消息已发送", "disconnect": "Telegram 已断开"}[action])

        return self._task(apply, finished)