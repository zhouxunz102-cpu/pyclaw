"""设置中的模型接入、优先选择与用量。"""

from __future__ import annotations

from collections.abc import Callable

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from . import copy as ui
from .client import GatewayClient


class ModelsPanel(ttk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        client: GatewayClient,
        model_id: str,
        on_catalog: Callable[[dict], None],
        *,
        run_task: Callable[[Callable[[], object], Callable[[object], None]], bool],
        set_status: Callable[[str], None],
        toplevel: tk.Misc,
    ):
        super().__init__(parent)
        self.client = client
        self.model_id = model_id
        self.on_catalog = on_catalog
        self._run_task = run_task
        self._set_status = set_status
        self._window = toplevel
        self.options: list[dict] = []
        self.catalog: list[dict] = []
        self.can_manage = False
        self._filling = False
        self.priority = {"chat": model_id, "image_gen": ""}
        self._build()

    def _build(self):
        connect = ttk.LabelFrame(self, text="接入模型", padding=8)
        connect.pack(fill="x", pady=(0, 8))
        ttk.Label(connect, text="地区").grid(row=0, column=0, sticky="w")
        self.region = ttk.Combobox(connect, state="readonly", width=10, values=("全部", "国内", "海外", "本机", "聚合平台"))
        self.region.current(0)
        self.region.grid(row=0, column=1, sticky="ew", padx=(6, 10))
        self.region.bind("<<ComboboxSelected>>", lambda _event: self._fill_providers())
        ttk.Label(connect, text="服务").grid(row=0, column=2, sticky="w")
        self.service = ttk.Combobox(connect, state="readonly", width=22)
        self.service.grid(row=0, column=3, sticky="ew", padx=(6, 0))
        self.service.bind("<<ComboboxSelected>>", lambda _event: self._fill_service_models())
        ttk.Label(connect, text="模型").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.service_model = ttk.Combobox(connect, state="readonly", width=28)
        self.service_model.grid(row=1, column=1, sticky="ew", padx=(6, 10), pady=(6, 0))
        self.service_model.bind("<<ComboboxSelected>>", lambda _event: self._toggle_custom_model())
        ttk.Label(connect, text="其他模型 ID").grid(row=1, column=2, sticky="e", pady=(6, 0))
        self.custom_model = ttk.Entry(connect, width=28)
        self.custom_model.grid(row=1, column=3, sticky="ew", padx=(6, 0), pady=(6, 0))
        ttk.Label(connect, text="API Key").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.api_key = ttk.Entry(connect, show="●")
        self.api_key.grid(row=2, column=1, sticky="ew", padx=(6, 10), pady=(6, 0))
        ttk.Label(connect, text="接口地址").grid(row=2, column=2, sticky="e", pady=(6, 0))
        self.base_url = ttk.Entry(connect)
        self.base_url.grid(row=2, column=3, sticky="ew", padx=(6, 0), pady=(6, 0))
        actions = ttk.Frame(connect)
        actions.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        capabilities = ttk.Frame(connect)
        capabilities.grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.vision_var = tk.BooleanVar()
        self.reasoning_var = tk.BooleanVar()
        self.vision_check = ttk.Checkbutton(capabilities, text="自定义模型支持图片", variable=self.vision_var)
        self.reasoning_check = ttk.Checkbutton(capabilities, text="自定义模型支持标准推理档位", variable=self.reasoning_var)
        self.vision_check.pack(side="left")
        self.reasoning_check.pack(side="left", padx=(10, 0))
        self.connect_button = ttk.Button(actions, text="添加模型", command=self._connect_model)
        self.connect_button.pack(side="right")
        self.key_hint = ttk.Label(actions, text="")
        self.key_hint.pack(side="left")
        connect.columnconfigure(1, weight=1)
        connect.columnconfigure(3, weight=1)

        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="优先对话").pack(side="left")
        self.model = ttk.Combobox(header, state="readonly", width=28)
        self.model.pack(side="left", fill="x", expand=True, padx=(6, 12))
        self.model.bind("<<ComboboxSelected>>", self._choose_model)
        ttk.Label(header, text=ui.PRIORITY_IMAGE_GEN).pack(side="left")
        self.image_gen = ttk.Combobox(header, state="readonly", width=28)
        self.image_gen.pack(side="left", fill="x", expand=True, padx=(6, 12))
        self.image_gen.bind("<<ComboboxSelected>>", self._choose_image_gen)
        pages = ttk.Notebook(self)
        pages.pack(fill="both", expand=True)
        connections = ttk.Frame(pages, padding=8)
        usage_page = ttk.Frame(pages, padding=8)
        pages.add(connections, text="已接入模型与密钥")
        pages.add(usage_page, text="调用与用量")

        columns = {
            "provider": ("服务", 105), "model": ("模型 ID", 215),
            "key": ("API Key", 82), "url": ("接口地址", 230),
        }
        self.connections = ttk.Treeview(connections, columns=list(columns), show="headings", selectmode="browse", height=6)
        for key, (title, width) in columns.items():
            self.connections.heading(key, text=title)
            self.connections.column(key, width=width, minwidth=65)
        controls = ttk.Frame(connections)
        controls.pack(side="bottom", fill="x", pady=(8, 0))
        self.rotate_button = ttk.Button(controls, text="更换服务密钥…", command=self._rotate_key)
        self.rotate_button.pack(side="left")
        self.disconnect_button = ttk.Button(controls, text="移除模型…", command=self._disconnect_model)
        self.disconnect_button.pack(side="left", padx=6)
        scrollbar = ttk.Scrollbar(connections, orient="vertical", command=self.connections.yview)
        scrollbar.pack(side="right", fill="y")
        self.connections.configure(yscrollcommand=scrollbar.set)
        self.connections.pack(fill="both", expand=True)
        self.connections.bind("<<TreeviewSelect>>", self._update_connection_actions)

        usage_header = ttk.Frame(usage_page)
        usage_header.pack(fill="x", pady=(0, 8))
        self.period = ttk.Combobox(usage_header, state="readonly", values=("近 7 天", "近 30 天", "全部"), width=10)
        self.period.current(1)
        self.period.pack(side="right")
        self.period.bind("<<ComboboxSelected>>", self._refresh_usage)
        self.totals = ttk.Label(usage_header, text="")
        self.totals.pack(side="left")
        columns = {
            "provider": ("服务", 80), "model": ("模型", 145), "requests": ("请求", 52),
            "calls": ("调用", 52), "input_tokens": ("输入 Token", 86),
            "output_tokens": ("输出 Token", 86), "estimated_calls": ("估算调用", 77),
            "failed": ("失败", 52),
        }
        self.usage = ttk.Treeview(usage_page, columns=list(columns), show="headings", height=10)
        for key, (label, width) in columns.items():
            self.usage.heading(key, text=label)
            self.usage.column(key, width=width, minwidth=45, anchor="w" if key in ("provider", "model") else "e")
        self.usage.pack(fill="both", expand=True)

    def load_initial(self):
        def operation():
            models = self.client.json("/api/models")
            usage = self.client.json("/api/model-usage?days=30")["items"]
            return models, usage

        def finished(payload):
            models, usage = payload
            self.show_models(models)
            self.render_usage(usage)

        self._run_task(operation, finished)

    def show_models(self, models):
        self._filling = True
        self.options = models["models"]
        self.catalog = models.get("catalog", [])
        self.can_manage = bool(models.get("can_manage", True))
        self.priority = models.get("priority") or {"chat": "default", "image_gen": ""}
        self.model_id = self.priority.get("chat") or self.model_id
        self._fill_providers()
        chat_options = [item for item in self.options if not item.get("generative")]
        self.model.configure(values=[self._model_label(item) for item in chat_options])
        selected = self.connections.selection()
        self.connections.delete(*self.connections.get_children())
        for item in self.options:
            self.connections.insert("", "end", iid=item["id"], values=(
                item["provider"], item["model"],
                "已配置" if item.get("key_set") else "未配置",
                item.get("base_url") or "—",
            ))
        if selected and self.connections.exists(selected[0]):
            self.connections.selection_set(selected[0])
        self._update_connection_actions()
        self.connect_button.configure(state="normal" if self.can_manage else "disabled")
        gen_options = [item for item in self.options if item.get("generative")]
        self.image_gen.configure(
            values=[ui.IMAGE_GEN_NONE, *[self._model_label(item) for item in gen_options]],
        )
        self._select_combo(self.model, chat_options, self.model_id)
        if self.priority.get("image_gen"):
            self._select_combo(self.image_gen, gen_options, self.priority["image_gen"], offset=1)
        elif self.image_gen["values"]:
            self.image_gen.current(0)
        self.on_catalog(models)
        self._filling = False
        state = "readonly" if self.can_manage else "disabled"
        for widget in (self.region, self.service, self.service_model):
            widget.configure(state=state)
        self.image_gen.configure(state=state)
        self.model.configure(state=state)
        self.api_key.configure(state="normal" if self.can_manage else "disabled")

    @staticmethod
    def _model_label(item):
        mark = ""
        if item.get("generative"):
            mark = "生图 · "
        elif item.get("vision"):
            mark = "图文 · "
        suffix = "（当前默认）" if item["id"] == "default" else ""
        return f"{mark}{item.get('name') or item['model']} · {item['provider']}{suffix}"

    @staticmethod
    def _select_combo(widget, items, identifier, offset=0):
        selected = next((i for i, item in enumerate(items) if item["id"] == identifier), None)
        if selected is not None and widget["values"]:
            widget.current(selected + offset)

    def _visible_catalog(self):
        if self.region.current() == 4:
            return [item for item in self.catalog if item["id"] in {"openrouter", "siliconflow", "together", "custom"}]
        region = {0: "", 1: "domestic", 2: "overseas", 3: "local"}.get(self.region.current(), "")
        rows = []
        for item in self.catalog:
            if item["region"] == "custom" or not region or item["region"] == region:
                rows.append(item)
        return rows

    def _fill_providers(self):
        rows = self._visible_catalog()
        self._provider_rows = rows
        self.service.configure(values=[item["name"] for item in rows])
        if rows:
            self.service.current(0)
        self._fill_service_models()

    def _current_provider(self):
        index = self.service.current()
        rows = getattr(self, "_provider_rows", [])
        if index < 0 or index >= len(rows):
            return None
        return rows[index]

    def _fill_service_models(self):
        provider = self._current_provider()
        models = list(provider["models"]) if provider else []
        labels = [item["name"] for item in models]
        if provider and (provider.get("custom_model") or models):
            labels.append("其他模型 ID")
        self.key_hint.configure(text=(
            "已配置密钥，留空复用" if provider and provider.get("key_set") else
            "同一服务下的模型共用密钥"
        ))
        self._service_models = models
        self.service_model.configure(values=labels)
        if labels:
            self.service_model.current(0)
        self.base_url.configure(state="normal")
        self.base_url.delete(0, "end")
        if provider and provider.get("base_url"):
            self.base_url.insert(0, provider["base_url"])
        editable = self.can_manage and (not provider or provider["id"] == "custom" or not provider.get("base_url"))
        self.base_url.configure(state="normal" if editable else "disabled")
        self._toggle_custom_model()

    def _toggle_custom_model(self):
        provider = self._current_provider()
        custom = provider and (
            provider.get("custom_model") or self.service_model.current() >= len(getattr(self, "_service_models", []))
        )
        editable = "normal" if custom and self.can_manage else "disabled"
        self.custom_model.configure(state=editable)
        self.vision_check.configure(state=editable)
        self.reasoning_check.configure(state=editable)
        if not custom:
            self.vision_var.set(False)
            self.reasoning_var.set(False)

    def _connect_model(self):
        provider = self._current_provider()
        if not provider or not self.can_manage:
            return
        models = getattr(self, "_service_models", [])
        index = self.service_model.current()
        if 0 <= index < len(models):
            model = models[index]["id"]
            custom = False
        else:
            model = self.custom_model.get().strip()
            custom = True
        body = {
            "provider": provider["id"],
            "model": model,
            "api_key": self.api_key.get().strip(),
            "base_url": self.base_url.get().strip(),
            "custom": custom,
            "vision": custom and self.vision_var.get(),
            "standard_reasoning": custom and self.reasoning_var.get(),
        }

        def apply():
            return self.client.json("/api/models/connect", data=body)

        def finished(result):
            self.api_key.delete(0, "end")
            self.show_models(result)
            self._set_status("模型已接入")

        self._run_task(apply, finished)

    # 从接入清单读取当前选中的模型。
    def _selected_connection(self):
        selected = self.connections.selection()
        return next((row for row in self.options if row["id"] in selected), None)

    # 根据权限和接入来源启用密钥操作。
    def _update_connection_actions(self, event=None):
        item = self._selected_connection()
        state = "normal" if self.can_manage and item and item.get("managed_connection") else "disabled"
        self.rotate_button.configure(state=state)
        self.disconnect_button.configure(state=state)

    # 输入新密钥并替换该服务共享的密钥。
    def _rotate_key(self):
        item = self._selected_connection()
        if not self.can_manage or not item or not item.get("managed_connection"):
            return
        key = simpledialog.askstring(
            "更换 API Key", f"{item['provider']} 下已接入的模型会共用新密钥。",
            show="●", parent=self._window,
        )
        if not key or not key.strip():
            return

        def apply():
            return self.client.json("/api/models/key", data={"id": item["id"], "api_key": key.strip()})

        def finished(result):
            self.show_models(result)
            self._set_status("服务密钥已更新")

        self._run_task(apply, finished)

    # 移除已接入清单中选中的模型。
    def _disconnect_model(self):
        item = self._selected_connection()
        if not self.can_manage or not item or not item.get("managed_connection"):
            return
        if not messagebox.askyesno("移除模型", f"移除「{item.get('name') or item['model']}」？", parent=self._window):
            return

        def apply():
            return self.client.json("/api/models/disconnect", data={"id": item["id"]})

        self._run_task(apply, lambda result: self.show_models(result))

    def _save_priority(self, chat, image_gen):
        def apply():
            return self.client.json("/api/models/priority", data={"chat": chat, "image_gen": image_gen})

        def finished(result):
            self.show_models(result)
            self._set_status("已更新模型偏好")

        self._run_task(apply, finished)

    def render_usage(self, rows):
        self.usage.delete(*self.usage.get_children())
        columns = self.usage["columns"]
        for row in rows:
            self.usage.insert("", "end", values=[row[column] for column in columns])
        requests = sum(row["requests"] for row in rows)
        tokens = sum(row["input_tokens"] + row["output_tokens"] for row in rows)
        self.totals.configure(text=f"{requests} 次对话请求  ·  {tokens:,} Token  ·  缺少服务回执时为估算")

    def _refresh_usage(self, event=None):
        days = (7, 30, 0)[self.period.current()]

        def apply():
            return self.client.json(f"/api/model-usage?days={days}")["items"]

        self._run_task(apply, self.render_usage)

    def _choose_model(self, event=None):
        if self._filling:
            return
        index = self.model.current()
        options = [item for item in self.options if not item.get("generative")]
        if self.can_manage and 0 <= index < len(options):
            self._save_priority(options[index]["id"], self.priority.get("image_gen") or "")

    def _choose_image_gen(self, event=None):
        if self._filling or not self.can_manage:
            return
        index = self.image_gen.current()
        gen_options = [item for item in self.options if item.get("generative")]
        image_gen = ""
        if index > 0 and index - 1 < len(gen_options):
            image_gen = gen_options[index - 1]["id"]
        self._save_priority(self.model_id, image_gen)