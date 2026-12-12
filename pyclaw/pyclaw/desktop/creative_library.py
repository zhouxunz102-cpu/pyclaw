"""素材与灵感库：管理本地文件与创作想法。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlencode

from .attach_preview import photo_from_path
from .client import GatewayClient, GatewayError
from .file_drop import bind_file_drop
from .media_util import CHAT_IMAGE_SUFFIXES
from .open_link import open_browser_url

from .theme import FONT, PALETTE, READ_FONT, READ_SIZE

PLATFORM_ORDER = ("weibo", "douyin", "bilibili", "xiaohongshu")
PLATFORM_LABELS = {
    "weibo": "微博",
    "douyin": "抖音",
    "bilibili": "哔哩哔哩",
    "xiaohongshu": "小红书",
}


class CreativeLibraryPanel(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        client: GatewayClient,
        *,
        on_chat_prompt: Callable[[str], None] | None = None,
        on_show_cards: Callable[[list[dict]], None] | None = None,
        on_attach: Callable[[dict], None] | None = None,
        media_home: Path | None = None,
    ):
        super().__init__(parent)
        self.client = client
        self.on_chat_prompt = on_chat_prompt
        self.on_show_cards = on_show_cards
        self.on_attach = on_attach
        self.media_home = media_home
        self.new_files: set[str] = set()
        self.inline_widgets: dict[str, str] = {}
        self.configure(bg=PALETTE["paper"])
        self.selected_id = tk.StringVar(value="")
        self._files: list[str] = []
        self.items: list[dict] = []
        self.item_by_id: dict[str, dict] = {}
        self.material_rows: list[dict] = []
        self.idea_rows: list[dict] = []
        self._build()
        self.after(100, self._load)

    def _build(self):
        top = tk.Frame(self, bg=PALETTE["paper"], padx=16, pady=12)
        top.pack(fill="x")
        tk.Label(
            top, text="素材与灵感", bg=PALETTE["paper"], fg=PALETTE["text"],
            font=(FONT, 14, "bold"),
        ).pack(side="left")
        tk.Button(top, text="刷新", command=self._load, relief="flat", bg=PALETTE["white"], padx=10).pack(
            side="right"
        )

        filters = ttk.Frame(self, padding=(16, 0, 16, 8))
        filters.pack(fill="x")
        self.category_filter = tk.StringVar()
        self.tag_filter = tk.StringVar()
        for label, variable in (("分类", self.category_filter), ("标签", self.tag_filter)):
            ttk.Label(filters, text=label).pack(side="left", padx=(0, 5))
            entry = ttk.Entry(filters, textvariable=variable, width=15)
            entry.pack(side="left", padx=(0, 10))
            entry.bind("<Return>", lambda _event: self._load())
        ttk.Button(filters, text="筛选", command=self._load).pack(side="left")
        ttk.Button(filters, text="清除", command=self._reset_filters).pack(side="left", padx=6)

        body = tk.Frame(self, bg=PALETTE["paper"], padx=22)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=PALETTE["paper"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.notebook = ttk.Notebook(left)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)
        self.tab_kind = tk.StringVar(value="material")
        tabs = self.notebook
        mat_tab = tk.Frame(tabs)
        idea_tab = tk.Frame(tabs)
        tabs.add(mat_tab, text="素材")
        tabs.add(idea_tab, text="想法")
        tabs.bind("<<NotebookTabChanged>>", self._on_tab)

        hint = tk.Label(
            mat_tab,
            text="Ctrl/Shift 多选；可跨「素材」「想法」两页分别选中后合并",
            bg=PALETTE["white"],
            fg=PALETTE["muted"],
            font=(FONT, 8),
            wraplength=220,
            justify="left",
        )
        hint.pack(fill="x", padx=8, pady=(6, 0))
        self.list_material = tk.Listbox(
            mat_tab,
            font=(FONT, 10),
            bg=PALETTE["white"],
            relief="flat",
            highlightthickness=0,
            selectmode=tk.EXTENDED, exportselection=False,
        )
        self.list_material.pack(fill="both", expand=True, padx=6, pady=6)
        self.list_material.bind("<<ListboxSelect>>", lambda _e: self._on_select("material"))

        tk.Label(
            idea_tab,
            text="Ctrl/Shift 多选，与素材页选中项一并合并",
            bg=PALETTE["white"],
            fg=PALETTE["muted"],
            font=(FONT, 8),
            wraplength=220,
            justify="left",
        ).pack(fill="x", padx=8, pady=(6, 0))
        self.list_idea = tk.Listbox(
            idea_tab,
            font=(FONT, 10),
            bg=PALETTE["white"],
            relief="flat",
            highlightthickness=0,
            selectmode=tk.EXTENDED, exportselection=False,
        )
        self.list_idea.pack(fill="both", expand=True, padx=6, pady=6)
        self.list_idea.bind("<<ListboxSelect>>", lambda _e: self._on_select("idea"))

        right = tk.Frame(body, bg=PALETTE["white"])
        right.grid(row=0, column=1, sticky="nsew")
        form = tk.Frame(right, bg=PALETTE["white"], padx=20, pady=16)
        form.pack(fill="both", expand=True)

        tk.Label(form, text="标题", font=(FONT, 9), bg=PALETTE["white"], anchor="w").pack(fill="x")
        self.title_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.title_var, font=(READ_FONT, READ_SIZE)).pack(fill="x", pady=(5, 14))

        text_bar = tk.Frame(form, bg=PALETTE["white"])
        text_bar.pack(fill="x")
        tk.Label(text_bar, text="正文", bg=PALETTE["white"], fg=PALETTE["text"],
                 font=(READ_FONT, 10, "bold")).pack(side="left")
        ttk.Button(text_bar, text="粘贴文字", command=self._paste_text).pack(side="right")
        editor = tk.Frame(form, bg=PALETTE["line"], padx=1, pady=1)
        editor.pack(fill="both", expand=True, pady=(6, 12))
        self.body = tk.Text(
            editor, height=7, wrap="word", font=(READ_FONT, READ_SIZE), relief="flat", padx=13, pady=10,
            spacing1=2, spacing2=4, spacing3=6, bg=PALETTE["white"], fg=PALETTE["text"],
            highlightthickness=0, undo=True,
        )
        scroll = ttk.Scrollbar(editor, command=self.body.yview)
        self.body.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.body.pack(side="left", fill="both", expand=True)
        bind_file_drop(self.body, self._drop_files, with_position=True)

        self.files_frame = tk.Frame(form, bg=PALETTE["white"])
        self.files_frame.pack(fill="x", pady=(0, 8))
        self.drop_area = tk.Label(
            self.files_frame, text="拖到此处收集图片 · 拖到正文安排位置", bg=PALETTE["accent_soft"], fg=PALETTE["text"], pady=10,
        )
        self.drop_area.pack(fill="x")
        if not bind_file_drop(self.drop_area, self._drop_files):
            self.drop_area.configure(text="通过下方按钮添加图片或文件")
        self.drop_area.bind("<Button-1>", lambda _event: self._pick_files())
        file_row = tk.Frame(self.files_frame, bg=PALETTE["white"])
        file_row.pack(fill="x", pady=(6, 2))
        self.files_box = tk.Listbox(
            file_row, height=3, font=(FONT, 10), relief="flat", exportselection=False,
            bg=PALETTE["paper"], fg=PALETTE["text"], selectbackground=PALETTE["active"],
            selectforeground=PALETTE["text"], highlightthickness=0,
        )
        self.files_box.pack(side="left", fill="both", expand=True)
        self.preview = tk.Label(file_row, bg=PALETTE["paper"], cursor="hand2")
        self.preview.pack(side="right", padx=(9, 0))
        self.preview.bind("<ButtonRelease-1>", self._open_image_preview)
        self.files_box.bind("<<ListboxSelect>>", self._refresh_preview)
        self.files_box.bind("<Double-Button-1>", self._open_image_preview)
        bf = tk.Frame(self.files_frame, bg=PALETTE["white"])
        bf.pack(fill="x")
        tk.Button(bf, text="添加文件…", command=self._pick_files, relief="flat", padx=8).pack(side="left", padx=(0, 6))
        ttk.Button(bf, text="插入正文", command=self._insert_selected_image).pack(side="left", padx=(0, 6))
        ttk.Button(bf, text="移除", command=self._remove_file).pack(side="left")

        self.link_bar = tk.Frame(form, bg=PALETTE["white"])
        self.link_bar.pack(fill="x", pady=(4, 0))
        tk.Label(self.link_bar, text="来源链接", bg=PALETTE["white"], fg=PALETTE["muted"],
                 font=(READ_FONT, 10)).pack(side="left")
        ttk.Button(self.link_bar, text="打开当前行", command=self._open_source_link).pack(side="right")
        self.links = tk.Text(form, height=2, wrap="none", font=(READ_FONT, 10), relief="flat", padx=8, pady=5,
                             bg=PALETTE["paper"], fg=PALETTE["text"], highlightthickness=0)
        self.links.pack(fill="x", pady=(4, 12))
        fields = tk.Frame(form, bg=PALETTE["white"])
        fields.pack(fill="x")
        self.category_var = tk.StringVar()
        self.tags_var = tk.StringVar()
        for column, (label, variable) in enumerate((("分类", self.category_var), ("标签（逗号分隔）", self.tags_var))):
            fields.columnconfigure(column, weight=1)
            pad = (0, 8) if column == 0 else (8, 0)
            tk.Label(fields, text=label, bg=PALETTE["white"], fg=PALETTE["muted"],
                     font=(READ_FONT, 10)).grid(row=0, column=column, sticky="w", padx=pad)
            ttk.Entry(fields, textvariable=variable, font=(READ_FONT, 10)).grid(
                row=1, column=column, sticky="ew", padx=pad, pady=(4, 0),
            )

        actions = tk.Frame(self, bg=PALETTE["paper"], padx=16, pady=12)
        actions.pack(fill="x")
        tk.Button(actions, text="新建", command=self._new_item, relief="flat", padx=12, pady=6).pack(
            side="left", padx=(0, 8)
        )
        tk.Button(
            actions, text="保存", command=self._save, bg=PALETTE["accent"], fg="#fff", relief="flat", padx=12, pady=6,
        ).pack(side="left", padx=(0, 8))
        if self.on_attach:
            tk.Button(actions, text="添加到对话", command=self._attach_selection,
                      relief="flat", padx=12, pady=6).pack(side="left", padx=(0, 8))
        more = ttk.Menubutton(actions, text="更多")
        menu = tk.Menu(more, tearoff=False)
        menu.add_command(label="合并为对话指令", command=self._to_chat)
        menu.add_command(label="进作品库备稿", command=self._prepare_work)
        menu.add_separator()
        menu.add_command(label="复制素材 ID", command=self._copy_id)
        menu.add_command(label="归档", command=self._archive)
        more.configure(menu=menu)
        more.pack(side="right")

        self._sync_files_view()

    def _on_tab(self, _event=None):
        try:
            self.tab_kind.set("idea" if self.notebook.index(self.notebook.select()) == 1 else "material")
        except tk.TclError:
            return
        self._sync_files_visibility()

    def _sync_files_visibility(self):
        if self.tab_kind.get() == "material":
            self.files_frame.pack(fill="x", pady=(0, 8), before=self.link_bar)
        else:
            self.files_frame.pack_forget()

    # 清除素材库列表筛选。
    def _reset_filters(self):
        self.category_filter.set("")
        self.tag_filter.set("")
        self._load()

    # 按中文或英文逗号分隔标签。
    @staticmethod
    def _tags(value):
        return [token.strip() for token in value.replace("，", ",").split(",") if token.strip()]

    def _api_list(self, kind: str) -> list[dict]:
        params = [("kind", kind), ("limit", 80), ("category", self.category_filter.get())]
        params.extend(("tag", tag) for tag in self._tags(self.tag_filter.get()))
        data = self.client.json("/api/publish/creative?" + urlencode(params))
        return list(data.get("items") or [])

    def _load(self):
        try:
            self.material_rows = self._api_list("material")
            self.idea_rows = self._api_list("idea")
        except GatewayError as exc:
            messagebox.showerror("素材与灵感", str(exc), parent=self)
            return
        self.items = self.material_rows + self.idea_rows
        self.item_by_id = {i["item_id"]: i for i in self.items}
        self.list_material.delete(0, "end")
        for row in self.material_rows:
            label = f"{row.get('title') or Path((row.get('files') or [''])[0]).name or '(无标题)'}  ·  {row['item_id']}"
            tags = " ".join("#" + tag for tag in row.get("tags", []))
            detail = " · ".join(part for part in (row.get("category"), tags) if part)
            self.list_material.insert("end", f"{label}  ·  {detail}" if detail else label)
        self.list_idea.delete(0, "end")
        for row in self.idea_rows:
            preview = (row.get("body_preview") or row.get("title") or "")[:28]
            label = f"{preview}  ·  {row['item_id']}"
            self.list_idea.insert("end", label)

    def _collect_selected_ids(self) -> list[str]:
        ids: list[str] = []
        for idx in self.list_material.curselection():
            if int(idx) < len(self.material_rows):
                ids.append(self.material_rows[int(idx)]["item_id"])
        for idx in self.list_idea.curselection():
            if int(idx) < len(self.idea_rows):
                wid = self.idea_rows[int(idx)]["item_id"]
                if wid not in ids:
                    ids.append(wid)
        if not ids:
            iid = self.selected_id.get().strip()
            if iid:
                ids = [iid]
        return ids

    def _current_kind(self) -> str:
        return self.tab_kind.get()

    def _on_select(self, kind: str):
        self.tab_kind.set(kind)
        self._sync_files_visibility()
        lb = self.list_material if kind == "material" else self.list_idea
        rows = self.material_rows if kind == "material" else self.idea_rows
        idx = lb.curselection()
        if not idx:
            return
        row = rows[int(idx[-1])]
        self.selected_id.set(row["item_id"])
        self.title_var.set(str(row.get("title") or ""))
        self.tags_var.set(", ".join(row.get("tags") or []))
        self.category_var.set(row.get("category") or "")
        self.links.delete("1.0", "end")
        self.links.insert("1.0", "\n".join(row.get("links") or []))
        self._files = list(row.get("files") or [])
        self.new_files.clear()
        self._set_body(row.get("body") or "", row.get("inline_images") or [])
        self._sync_files_view()

    # 刷新附件列表并显示选中图片的缩略图。
    def _sync_files_view(self, *, selected=0):
        self.files_box.delete(0, "end")
        for path in self._files:
            self.files_box.insert("end", Path(path).name or path)
        if self._files:
            index = min(selected, len(self._files) - 1)
            self.files_box.selection_set(index)
            self.files_box.see(index)
        self._refresh_preview()

    # 读取选中的本机附件路径。
    def _selected_image(self):
        selected = self.files_box.curselection()
        if not selected:
            return None
        raw = self._files[selected[0]]
        path = Path(raw)
        if path.suffix.lower() in CHAT_IMAGE_SUFFIXES and (self.media_home or raw in self.new_files):
            return path
        return None

    # 更新当前附件的缩略图。
    def _refresh_preview(self, _event=None):
        path = self._selected_image()
        photo = photo_from_path(self.preview, path, 72) if path else None
        self.preview.image = photo
        self.preview.configure(image=photo or "", text="预览不可用" if path and not photo else "")

    # 点击缩略图后在独立窗口放大查看。
    def _open_image_preview(self, _event=None, *, path=None):
        path = path or self._selected_image()
        if not path:
            return
        dialog = tk.Toplevel(self)
        dialog.transient(self.winfo_toplevel())
        dialog.title(path.name)
        photo = photo_from_path(dialog, path, min(1050, int(dialog.winfo_screenheight() * .75)))
        if photo:
            label = tk.Label(dialog, image=photo, bg=PALETTE["white"], padx=14, pady=14)
            label.image = photo
            label.pack(fill="both", expand=True)
        else:
            ttk.Label(dialog, text="无法预览这张图片", padding=20).pack()
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    # 把已选图片放在正文光标处。
    def _insert_selected_image(self):
        path = self._selected_image()
        if path:
            self._insert_image("insert", str(path))
            self.body.focus_set()

    # 在正文放入可点击的图片或缺失文件占位。
    def _insert_image(self, index, raw):
        path = Path(raw)
        photo = photo_from_path(self.body, path, 210) if self.media_home or raw in self.new_files else None
        image = tk.Label(self.body, image=photo or "", text="" if photo else f"图片 · {path.name}",
                         bg=PALETTE["paper"], fg=PALETTE["muted"], cursor="hand2")
        image.image = photo
        if photo:
            image.bind("<ButtonRelease-1>", lambda _event: self._open_image_preview(path=path))
        self.body.window_create(index, window=image, align="center", padx=4, pady=6)
        self.inline_widgets[str(image)] = raw

    # 恢复正文和同一段落中的图片相对位置。
    def _set_body(self, body, positions):
        self.body.delete("1.0", "end")
        self.inline_widgets.clear()
        previous = 0
        for position in positions:
            offset, file = position["offset"], position["file"]
            self.body.insert("end", body[previous:offset])
            if 0 <= file < len(self._files):
                self._insert_image("end", self._files[file])
            previous = offset
        self.body.insert("end", body[previous:])
        self.body.edit_reset()

    # 从富文本提取正文和图片锚点。
    def _serialize_body(self, file_indices):
        parts, positions = [], []
        offset = 0
        for kind, value, _ in self.body.dump("1.0", "end-1c", text=True, window=True):
            if kind == "text":
                parts.append(value)
                offset += len(value)
            elif (file := file_indices.get(self.inline_widgets.get(value))) is not None:
                positions.append({"offset": offset, "file": file})
        return "".join(parts), positions

    def _new_item(self):
        self.selected_id.set("")
        self.title_var.set("")
        self._set_body("", [])
        self.tags_var.set("")
        self.category_var.set("")
        self.links.delete("1.0", "end")
        self._files = []
        self.new_files.clear()
        self._sync_files_view()
        self._sync_files_visibility()

    def _pick_files(self):
        paths = filedialog.askopenfilenames(
            parent=self,
            title="选择图片或视频",
            filetypes=[
                ("媒体", "*.jpg *.jpeg *.png *.gif *.webp *.mp4 *.mov *.mkv"),
                ("全部", "*.*"),
            ],
        )
        for path in paths:
            if path and path not in self._files:
                self._files.append(path)
                self.new_files.add(path)
        self._sync_files_view()

    # 打开光标所在行的来源链接。
    def _open_source_link(self):
        if not open_browser_url(self.links.get("insert linestart", "insert lineend")):
            messagebox.showinfo("来源链接", "请将光标放在一个有效的链接所在行。", parent=self)

    # 将剪贴板文字追加到当前素材。
    def _paste_text(self):
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        if text:
            if self.body.get("1.0", "end-1c").strip():
                self.body.insert("end", "\n\n")
            self.body.insert("end", text)
            self.body.focus_set()

    # 把拖入的图片加入待保存列表。
    def _drop_files(self, paths, position=None):
        if self._current_kind() != "material":
            return
        images = [path for path in paths if Path(path).suffix.lower() in CHAT_IMAGE_SUFFIXES and Path(path).is_file()]
        for path in images:
            if path not in self._files:
                self._files.append(path)
                self.new_files.add(path)
        if position and images:
            x, y = position
            self.body.mark_set("insert", f"@{x},{y}")
            for path in images:
                self._insert_image("insert", path)
            self.body.focus_set()
        self._sync_files_view(selected=self._files.index(images[-1]) if images else 0)
        if len(images) != len(paths):
            messagebox.showinfo("添加图片", "拖入区接受 PNG、JPEG、GIF、WebP 和 BMP 图片。", parent=self)

    # 为本次新选的图片保存一份本地素材副本。
    def _saved_files(self):
        result = []
        indices = {}
        for raw in self._files:
            original = raw
            path = Path(raw)
            if self.media_home and raw in self.new_files and path.suffix.lower() in CHAT_IMAGE_SUFFIXES:
                with path.open("rb") as source:
                    data = source.read(20_000_001)
                if not data or len(data) > 20_000_000:
                    raise ValueError(f"{path.name} 为空或超过 20 MB")
                folder = self.media_home / "creative-media" / sha256(data).hexdigest()
                folder.mkdir(parents=True, exist_ok=True)
                saved = folder / path.name
                if not saved.exists():
                    saved.write_bytes(data)
                raw = str(saved)
            if raw not in result:
                result.append(raw)
            indices[original] = result.index(raw)
        return result, indices

    def _remove_file(self):
        idx = self.files_box.curselection()
        if not idx:
            return
        raw = self._files.pop(int(idx[0]))
        self.new_files.discard(raw)
        anchors = self.body.dump("1.0", "end-1c", window=True)
        for _, name, at in reversed(anchors):
            if self.inline_widgets.get(name) == raw:
                self.body.delete(at, f"{at}+1c")
                self.inline_widgets.pop(name, None)
        self._sync_files_view(selected=idx[0])

    def _save(self):
        kind = self._current_kind()
        tags = self._tags(self.tags_var.get())
        payload = {
            "kind": kind,
            "title": self.title_var.get().strip(),
            "tags": tags,
            "category": self.category_var.get().strip(),
            "links": self.links.get("1.0", "end-1c").splitlines(),
        }
        iid = self.selected_id.get().strip()
        if iid:
            payload["item_id"] = iid
        try:
            files, indices = self._saved_files() if kind == "material" else ([], {})
            body, positions = self._serialize_body(indices)
            if len(positions) > 100:
                raise ValueError("每条素材最多保留 100 个行内图片位置")
            payload.update(files=files, body=body, inline_images=positions)
            row = self.client.json("/api/publish/creative", method="POST", data=payload)
        except (GatewayError, OSError, ValueError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self.selected_id.set(row.get("item_id") or "")
        self._files = list(row.get("files") or [])
        self.new_files.clear()
        self._set_body(row.get("body") or "", row.get("inline_images") or [])
        self._sync_files_view()
        self._load()
        messagebox.showinfo("已保存", f"已保存{row.get('kind_label')}：{row.get('item_id')}", parent=self)

    def _archive(self):
        iid = self.selected_id.get().strip()
        if not iid:
            messagebox.showinfo("素材与灵感", "请先选择或保存一条记录。", parent=self)
            return
        try:
            self.client.json(f"/api/publish/creative/{iid}/archive", method="POST", data={})
        except GatewayError as exc:
            messagebox.showerror("归档失败", str(exc), parent=self)
            return
        self._new_item()
        self._load()

    def _compose(self, item_ids: list[str]) -> dict:
        return self.client.json("/api/publish/creative/compose", method="POST", data={"item_ids": item_ids})

    def _to_chat(self):
        ids = self._collect_selected_ids()
        if not ids:
            messagebox.showinfo("素材与灵感", "请在列表中选中一条或多条（Ctrl/Shift），可跨素材与想法两页。", parent=self)
            return
        try:
            bundle = self._compose(ids)
        except GatewayError as exc:
            messagebox.showerror("合并失败", str(exc), parent=self)
            return
        prompt = str(bundle.get("chat_prompt") or "")
        n = len(ids)
        if self.on_chat_prompt and prompt:
            self.on_chat_prompt(prompt)
            messagebox.showinfo(
                "已填入对话",
                f"已合并 {n} 条素材/想法到主窗口输入框，发送后由助手生成文案草案。",
                parent=self,
            )
        elif prompt:
            self.clipboard_clear()
            self.clipboard_append(prompt)
            messagebox.showinfo("已复制", f"已合并 {n} 条并复制到剪贴板。", parent=self)

    # 把所选素材和想法交给工作台输入栏。
    def _attach_selection(self):
        ids = self._collect_selected_ids()
        if not ids:
            messagebox.showinfo("我的素材", "请先选择要添加的素材或想法。", parent=self)
            return
        try:
            bundle = self._compose(ids)
        except GatewayError as exc:
            messagebox.showerror("添加素材失败", str(exc), parent=self)
            return
        self.on_attach(bundle)

    def _prepare_work(self):
        ids = self._collect_selected_ids()
        if not ids:
            messagebox.showinfo("素材与灵感", "请先多选或选中要备稿的条目。", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("进作品库备稿")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.geometry("400x260")
        tk.Label(dialog, text=f"将合并 {len(ids)} 条并写入作品库", font=(FONT, 10), padx=16, pady=12).pack(
            anchor="w"
        )
        plat_vars = {pid: tk.BooleanVar(value=True) for pid in PLATFORM_ORDER}
        box = tk.Frame(dialog, padx=16)
        box.pack(fill="x")
        for idx, pid in enumerate(PLATFORM_ORDER):
            tk.Checkbutton(
                box, text=PLATFORM_LABELS[pid], variable=plat_vars[pid], font=(FONT, 10),
            ).grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 12))
        adapt_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            dialog, text="按人设生成分平台文案", variable=adapt_var, font=(FONT, 9),
        ).pack(anchor="w", padx=16, pady=(12, 0))

        def run():
            platforms = [pid for pid in PLATFORM_ORDER if plat_vars[pid].get()]
            if not platforms:
                messagebox.showwarning("备稿", "请至少选一个平台。", parent=dialog)
                return
            try:
                result = self.client.json(
                    "/api/publish/creative/prepare",
                    method="POST",
                    data={
                        "item_ids": ids,
                        "platforms": platforms,
                        "adapt_from_personas": adapt_var.get(),
                    },
                )
            except GatewayError as exc:
                messagebox.showerror("备稿失败", str(exc), parent=dialog)
                return
            dialog.destroy()
            cards = list(result.get("cards") or [])
            wid = result.get("work_id") or ""
            if cards and self.on_show_cards:
                self.on_show_cards(cards)
                messagebox.showinfo(
                    "已进作品库",
                    f"作品 work_id={wid} 已创建，发布确认卡已插入主对话区。",
                    parent=self,
                )
            else:
                messagebox.showinfo("已进作品库", f"作品 work_id={wid} 已创建。", parent=self)

        tk.Button(dialog, text="生成确认卡", command=run, relief="flat", padx=14, pady=8).pack(pady=16)

    def _copy_id(self):
        ids = self._collect_selected_ids()
        if not ids:
            return
        text = ", ".join(ids)
        self.clipboard_clear()
        self.clipboard_append(text)
        messagebox.showinfo("已复制", f"item_id：{text}", parent=self)