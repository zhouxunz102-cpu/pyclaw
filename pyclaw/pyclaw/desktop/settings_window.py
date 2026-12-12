"""工作台设置：模型、连接与界面偏好。"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import tkinter as tk
from tkinter import ttk

from . import copy as ui
from .client import GatewayClient
from .models_panel import ModelsPanel

from .theme import FONT, PALETTE


class SettingsWindow(tk.Toplevel):
    def __init__(
        self,
        owner: tk.Misc,
        client: GatewayClient,
        *,
        model_id: str,
        on_catalog: Callable[[dict], None],
        gateway_url: str,
        data_home: Path,
        personal_embedded: bool,
        team_only: bool,
        on_reconnect: Callable[[], None] | None = None,
        activity_visible: bool,
        on_activity_visible: Callable[[bool], None],
    ):
        super().__init__(owner)
        self.client = client
        self.on_reconnect = on_reconnect
        self.title(ui.SETTINGS_TITLE)
        self.geometry("920x640")
        self.minsize(720, 520)
        self.configure(bg=PALETTE["paper"])
        self.transient(owner)
        self.work = queue.Queue()
        self.pending = False
        self.status = tk.StringVar(value="")

        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        tabs = ttk.Notebook(outer)
        tabs.pack(fill="both", expand=True)

        models_tab = ttk.Frame(tabs, padding=10)
        connect_tab = ttk.Frame(tabs, padding=14)
        ui_tab = ttk.Frame(tabs, padding=14)
        self.tabs = tabs
        self.models_tab = models_tab
        tabs.add(models_tab, text=ui.TAB_MODEL)
        tabs.add(connect_tab, text=ui.TAB_CONNECT)
        tabs.add(ui_tab, text=ui.TAB_UI)

        self.models_panel = ModelsPanel(
            models_tab,
            client,
            model_id,
            on_catalog,
            run_task=self._task,
            set_status=self.status.set,
            toplevel=self,
        )
        self.models_panel.pack(fill="both", expand=True)
        self._build_connection(
            connect_tab, gateway_url, data_home, personal_embedded, team_only, on_reconnect,
        )
        self._build_ui(ui_tab, activity_visible, on_activity_visible)

        ttk.Label(outer, textvariable=self.status, wraplength=720).pack(fill="x", pady=(8, 0))
        self.poll_timer = self.after(35, self._poll)
        self.models_panel.load_initial()

    # 从输入栏直接打开模型管理。
    def show_model_tab(self):
        self.tabs.select(self.models_tab)

    def _build_connection(
        self,
        parent,
        url: str,
        data_home: Path,
        personal: bool,
        team_only: bool,
        on_reconnect: Callable[[], None] | None,
    ):
        ttk.Label(parent, text=ui.GATEWAY_ADDR, font=(FONT, 10, "bold")).pack(anchor="w")
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(6, 14))
        url_var = tk.StringVar(value=url)
        entry = ttk.Entry(row, textvariable=url_var, state="readonly")
        entry.pack(side="left", fill="x", expand=True)
        if personal:
            ttk.Label(parent, text=ui.PERSONAL_GATEWAY_NOTE, wraplength=640).pack(anchor="w")
        else:
            ttk.Label(parent, text=ui.SETTINGS_TEAM_NOTE, wraplength=640).pack(anchor="w")

        ttk.Label(parent, text=ui.DATA_HOME, font=(FONT, 10, "bold")).pack(anchor="w", pady=(12, 0))
        ttk.Label(parent, text=str(data_home), wraplength=640).pack(anchor="w", pady=(6, 8))

        actions = ttk.Frame(parent)
        actions.pack(fill="x", pady=(4, 0))

        def open_folder():
            path = data_home
            if sys.platform == "win32":
                subprocess.Popen(["explorer", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])

        ttk.Button(actions, text=ui.OPEN_DATA_DIR, command=open_folder).pack(side="left")
        if on_reconnect and not personal:

            def reconnect():
                self.destroy()
                on_reconnect()

            ttk.Button(actions, text=ui.SETTINGS_RECONNECT, command=reconnect).pack(side="left", padx=(8, 0))

    def _build_ui(self, parent, activity_visible: bool, on_activity: Callable[[bool], None]):
        ttk.Label(parent, text=ui.SETTINGS_SIDEBAR, font=(FONT, 10, "bold")).pack(anchor="w")
        show_activity = tk.BooleanVar(value=activity_visible)

        def toggle():
            on_activity(bool(show_activity.get()))

        ttk.Checkbutton(parent, text=ui.UI_ACTIVITY, variable=show_activity,
                        command=toggle).pack(anchor="w", pady=(8, 0))

    def _task(self, operation, done):
        if self.pending:
            return False
        self.pending = True
        self.status.set(ui.SETTINGS_PROCESSING)

        def run():
            try:
                self.work.put((done, operation(), ""))
            except Exception as exc:
                self.work.put((None, None, str(exc)))

        threading.Thread(target=run, name="pyclaw-settings", daemon=True).start()
        return True

    def _poll(self):
        try:
            done, result, error = self.work.get_nowait()
        except queue.Empty:
            pass
        else:
            self.pending = False
            if error:
                self.status.set(error)
            elif done:
                self.status.set("")
                done(result)
        self.poll_timer = self.after(35, self._poll)

    def destroy(self):
        self.after_cancel(self.poll_timer)
        super().destroy()