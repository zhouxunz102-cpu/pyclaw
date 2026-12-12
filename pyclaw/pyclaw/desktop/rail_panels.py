"""侧栏嵌入：作品库与素材灵感（与 WebChat 侧栏能力对齐）。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

from . import copy as ui
from .api.publish import PublishApi
from .client import GatewayClient, GatewayError
from .theme import FONT, RAIL_PANEL as RAIL
from .works_library import PLATFORM_ORDER


class WorksRailPanel(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        get_client: Callable[[], GatewayClient | None],
        *,
        on_show_cards: Callable[[list[dict]], None] | None = None,
        on_chat_prompt: Callable[[str], None] | None = None,
        on_open_full: Callable[[], None] | None = None,
    ):
        super().__init__(parent, bg=RAIL["bg"])
        self.get_client = get_client
        self.on_show_cards = on_show_cards
        self.on_chat_prompt = on_chat_prompt
        self.on_open_full = on_open_full
        self.works: list[dict] = []
        self.selected_work_id = tk.StringVar(value="")
        self.adapt_personas = tk.BooleanVar(value=False)
        self._build()

    def _owner_window(self) -> tk.Misc:
        return self.winfo_toplevel()

    def _client(self) -> GatewayClient | None:
        return self.get_client()

    def _build(self):
        top = tk.Frame(self, bg=RAIL["bg"])
        top.pack(fill="x", padx=8, pady=(4, 6))
        tk.Button(top, text=ui.WORKS_REFRESH, command=self.refresh, relief="flat", font=(FONT, 9), padx=8).pack(side="left")
        tk.Checkbutton(
            top,
            text=ui.WORKS_ADAPT,
            variable=self.adapt_personas,
            bg=RAIL["bg"],
            font=(FONT, 8),
            activebackground=RAIL["bg"],
        ).pack(side="right")

        self.listbox = tk.Listbox(
            self,
            font=(FONT, 9),
            bg=RAIL["bg"],
            fg=RAIL["text"],
            selectbackground=RAIL["hover"],
            relief="flat",
            highlightthickness=0,
            activestyle="none",
        )
        self.listbox.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        actions = tk.Frame(self, bg=RAIL["bg"])
        actions.pack(fill="x", padx=8, pady=(0, 8))
        tk.Button(
            actions,
            text=ui.WORKS_PREPARE,
            command=self._prepare_cards,
            bg=RAIL["accent"],
            fg="#fff",
            relief="flat",
            font=(FONT, 9),
            pady=5,
        ).pack(fill="x", pady=(0, 4))
        tk.Button(
            actions, text=ui.WORKS_COMPARE, command=self._compare, relief="flat", font=(FONT, 9), pady=4,
        ).pack(fill="x", pady=(0, 4))
        tk.Button(
            actions, text=ui.WORKS_INFER, command=self._infer_audience, relief="flat", font=(FONT, 9), pady=4,
        ).pack(fill="x", pady=(0, 4))
        if self.on_open_full:
            tk.Button(
                actions, text=ui.WORKS_FULL_WINDOW, command=self.on_open_full, relief="flat", font=(FONT, 8), pady=4,
            ).pack(fill="x")

    def refresh(self):
        client = self._client()
        if not client:
            return
        try:
            self.works = PublishApi(client).list_works(limit=40)
        except GatewayError as exc:
            messagebox.showerror(ui.WORKS_DLG_TITLE, str(exc), parent=self._owner_window())
            return
        self.listbox.delete(0, "end")
        for item in self.works:
            title = str(item.get("title") or ui.UNTITLED_WORK)[:22]
            self.listbox.insert("end", f"{title} · {item.get('status_label', '')}")
        wid = self.selected_work_id.get()
        if wid:
            for i, w in enumerate(self.works):
                if w.get("work_id") == wid:
                    self.listbox.selection_set(i)
                    break

    def _on_select(self, _event=None):
        idx = self.listbox.curselection()
        if not idx:
            return
        work = self.works[int(idx[0])]
        self.selected_work_id.set(work.get("work_id") or "")

    def _selected_work(self) -> dict | None:
        wid = self.selected_work_id.get().strip()
        for w in self.works:
            if w.get("work_id") == wid:
                return w
        return None

    def _prepare_cards(self):
        work = self._selected_work()
        client = self._client()
        if not work or not client:
            messagebox.showinfo(ui.WORKS_DLG_TITLE, ui.WORKS_SELECT_HINT, parent=self._owner_window())
            return
        wid = work["work_id"]
        platforms = list(work.get("platforms") or PLATFORM_ORDER)
        try:
            result = PublishApi(client).prepare_work(
                wid,
                platforms=platforms,
                adapt_from_personas=self.adapt_personas.get(),
            )
        except GatewayError as exc:
            messagebox.showerror(ui.WORKS_PREPARE_FAIL, str(exc), parent=self._owner_window())
            return
        cards = list(result.get("cards") or [])
        if cards and self.on_show_cards:
            self.on_show_cards(cards)
        elif not cards:
            messagebox.showinfo(ui.WORKS_DLG_TITLE, ui.WORKS_NO_CARDS, parent=self._owner_window())

    def _compare(self):
        wid = self.selected_work_id.get().strip()
        if not wid:
            messagebox.showinfo(ui.WORKS_DLG_TITLE, ui.WORKS_SELECT_HINT, parent=self._owner_window())
            return
        if self.on_chat_prompt:
            self.on_chat_prompt(f"compare_publish_work work_id={wid}")

    def _infer_audience(self):
        client = self._client()
        if not client:
            return
        try:
            result = PublishApi(client).infer_audience()
        except GatewayError as exc:
            messagebox.showerror(ui.WORKS_INFER_TITLE, str(exc), parent=self._owner_window())
            return
        lines = [str(result.get("summary") or "推断完成。")[:400]]
        messagebox.showinfo(ui.WORKS_INFER_TITLE, "\n".join(lines), parent=self._owner_window())


class CreativeRailPanel(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        get_client: Callable[[], GatewayClient | None],
        *,
        on_show_cards: Callable[[list[dict]], None] | None = None,
        on_chat_prompt: Callable[[str], None] | None = None,
        on_open_full: Callable[[], None] | None = None,
        on_prepared: Callable[[], None] | None = None,
    ):
        super().__init__(parent, bg=RAIL["bg"])
        self.get_client = get_client
        self.on_show_cards = on_show_cards
        self.on_chat_prompt = on_chat_prompt
        self.on_open_full = on_open_full
        self.on_prepared = on_prepared
        self.items: list[dict] = []
        self._row_items: list[dict] = []
        self.filter_kind = tk.StringVar(value="all")
        self._build()

    def _owner_window(self) -> tk.Misc:
        return self.winfo_toplevel()

    def _client(self) -> GatewayClient | None:
        return self.get_client()

    def _build(self):
        top = tk.Frame(self, bg=RAIL["bg"])
        top.pack(fill="x", padx=8, pady=(4, 4))
        tk.Button(top, text=ui.WORKS_REFRESH, command=self.refresh, relief="flat", font=(FONT, 9), padx=8).pack(side="left")

        if self.on_open_full:
            tk.Button(top, text="添加 / 整理素材", command=self.on_open_full, relief="flat",
                      font=(FONT, 9), padx=8).pack(side="left", padx=(6, 0))

        filt = tk.Frame(self, bg=RAIL["bg"])
        filt.pack(fill="x", padx=8, pady=(0, 4))
        for label, key in ui.CREATIVE_FILTER:
            tk.Radiobutton(
                filt,
                text=label,
                variable=self.filter_kind,
                value=key,
                command=self._render_list,
                bg=RAIL["bg"],
                font=(FONT, 8),
                activebackground=RAIL["bg"],
            ).pack(side="left", padx=(0, 6))

        tk.Label(
            self,
            text=ui.CREATIVE_MULTI_HINT,
            bg=RAIL["bg"],
            fg=RAIL["muted"],
            font=(FONT, 8),
            wraplength=220,
            justify="left",
        ).pack(anchor="w", padx=10, pady=(0, 4))

        self.listbox = tk.Listbox(
            self,
            font=(FONT, 9),
            bg=RAIL["bg"],
            fg=RAIL["text"],
            selectbackground=RAIL["hover"],
            relief="flat",
            highlightthickness=0,
            selectmode=tk.EXTENDED,
            activestyle="none",
        )
        self.listbox.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        actions = tk.Frame(self, bg=RAIL["bg"])
        actions.pack(fill="x", padx=8, pady=(0, 8))
        tk.Button(
            actions, text=ui.CREATIVE_TO_CHAT, command=self._to_chat, relief="flat", font=(FONT, 9), pady=5,
        ).pack(fill="x", pady=(0, 4))
        tk.Button(
            actions,
            text=ui.CREATIVE_PREPARE,
            command=self._prepare,
            bg=RAIL["accent"],
            fg="#fff",
            relief="flat",
            font=(FONT, 9),
            pady=5,
        ).pack(fill="x", pady=(0, 4))
        if self.on_open_full:
            tk.Button(
                actions, text=ui.CREATIVE_FULL, command=self.on_open_full, relief="flat", font=(FONT, 8), pady=4,
            ).pack(fill="x")

    def refresh(self):
        client = self._client()
        if not client:
            return
        try:
            api = PublishApi(client)
            mats = api.list_creative(kind="material", limit=80)
            ideas = api.list_creative(kind="idea", limit=80)
        except GatewayError as exc:
            messagebox.showerror(ui.CREATIVE_DLG_TITLE, str(exc), parent=self._owner_window())
            return
        self.items = mats + ideas
        self._render_list()

    def _filtered(self) -> list[dict]:
        f = self.filter_kind.get()
        if f == "all":
            return self.items
        return [i for i in self.items if i.get("kind") == f]

    def _render_list(self):
        rows = self._filtered()
        self.listbox.delete(0, "end")
        self._row_items = rows
        for row in rows:
            kind = row.get("kind_label") or row.get("kind") or ""
            if row.get("kind") == "material":
                title = row.get("title") or Path((row.get("files") or [""])[0]).name or ui.UNTITLED_MATERIAL
            else:
                title = (row.get("body_preview") or row.get("title") or "")[:20]
            self.listbox.insert("end", f"{title} · {kind}")

    def _selected_ids(self) -> list[str]:
        ids: list[str] = []
        for idx in self.listbox.curselection():
            if int(idx) < len(self._row_items):
                ids.append(self._row_items[int(idx)]["item_id"])
        return ids

    def _to_chat(self):
        ids = self._selected_ids()
        client = self._client()
        if not ids or not client:
            messagebox.showinfo(ui.CREATIVE_DLG_TITLE, ui.CREATIVE_SELECT_HINT, parent=self._owner_window())
            return
        try:
            bundle = PublishApi(client).compose_creative(ids)
        except GatewayError as exc:
            messagebox.showerror(ui.CREATIVE_MERGE_FAIL, str(exc), parent=self._owner_window())
            return
        if self.on_chat_prompt:
            self.on_chat_prompt(str(bundle.get("chat_prompt") or ""))

    def _prepare(self):
        ids = self._selected_ids()
        client = self._client()
        if not ids or not client:
            messagebox.showinfo(ui.CREATIVE_DLG_TITLE, ui.CREATIVE_SELECT_HINT, parent=self._owner_window())
            return
        try:
            result = PublishApi(client).prepare_creative(ids, platforms=list(PLATFORM_ORDER))
        except GatewayError as exc:
            messagebox.showerror(ui.CREATIVE_PREPARE_FAIL, str(exc), parent=self._owner_window())
            return
        cards = list(result.get("cards") or [])
        if cards and self.on_show_cards:
            self.on_show_cards(cards)
        self.refresh()
        if self.on_prepared:
            self.on_prepared()