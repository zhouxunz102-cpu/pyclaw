"""作品库窗口：浏览 work_id、平台状态与快捷操作。"""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from datetime import datetime

from .client import GatewayClient, GatewayError

from .theme import FONT, PALETTE

PLATFORM_ORDER = ("weibo", "douyin", "bilibili", "xiaohongshu")
PLATFORM_LABELS = {
    "weibo": "微博",
    "douyin": "抖音",
    "bilibili": "哔哩哔哩",
    "xiaohongshu": "小红书",
}


class WorksLibraryPanel(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        client: GatewayClient,
        *,
        on_chat_prompt: Callable[[str], None] | None = None,
        on_show_cards: Callable[[list[dict]], None] | None = None,
    ):
        super().__init__(parent)
        self.client = client
        self.on_chat_prompt = on_chat_prompt
        self.on_show_cards = on_show_cards
        self.configure(bg=PALETTE["paper"])
        self.selected_work_id = tk.StringVar(value="")
        self._build()
        self.after(100, self._load)

    def _build(self):
        top = tk.Frame(self, bg=PALETTE["paper"], padx=16, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="作品库", bg=PALETTE["paper"], fg=PALETTE["text"], font=(FONT, 14, "bold")).pack(
            side="left"
        )
        tk.Button(top, text="刷新", command=self._load, relief="flat", bg=PALETTE["white"], padx=10).pack(
            side="right"
        )

        body = tk.Frame(self, bg=PALETTE["paper"], padx=16, pady=0)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=PALETTE["white"], highlightbackground=PALETTE["line"], highlightthickness=1)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.work_list = tk.Listbox(
            left, font=(FONT, 10), bg=PALETTE["white"], fg=PALETTE["text"],
            selectbackground="#e7f6ef", relief="flat", highlightthickness=0,
        )
        self.work_list.pack(fill="both", expand=True, padx=8, pady=8)
        self.work_list.bind("<<ListboxSelect>>", self._on_select)

        right = tk.Frame(body, bg=PALETTE["white"], highlightbackground=PALETTE["line"], highlightthickness=1)
        right.grid(row=0, column=1, sticky="nsew")
        self.detail = tk.Text(
            right, wrap="word", font=(FONT, 10), bg=PALETTE["white"], fg=PALETTE["text"],
            relief="flat", padx=12, pady=12, state="disabled",
        )
        self.detail.pack(fill="both", expand=True)

        plat_row = tk.Frame(right, bg=PALETTE["white"], padx=12)
        plat_row.pack(fill="x", pady=(0, 10))
        tk.Label(
            plat_row,
            text="本次备稿平台（勾选后点「打开发布确认卡」或「编辑并重备稿」）",
            bg=PALETTE["white"],
            fg=PALETTE["muted"],
            font=(FONT, 9),
            anchor="w",
        ).pack(fill="x")
        self.platform_vars = self._make_platform_vars(plat_row, [])
        checks = tk.Frame(plat_row, bg=PALETTE["white"])
        checks.pack(fill="x", pady=(6, 0))
        for idx, pid in enumerate(PLATFORM_ORDER):
            tk.Checkbutton(
                checks,
                text=PLATFORM_LABELS[pid],
                variable=self.platform_vars[pid],
                bg=PALETTE["white"],
                fg=PALETTE["text"],
                font=(FONT, 10),
                activebackground=PALETTE["white"],
            ).grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 16), pady=2)
        self.adapt_personas = tk.BooleanVar(value=False)
        tk.Checkbutton(
            plat_row,
            text="按本地人设/观众画像生成分平台文案",
            variable=self.adapt_personas,
            bg=PALETTE["white"],
            fg=PALETTE["text"],
            font=(FONT, 9),
            activebackground=PALETTE["white"],
        ).pack(anchor="w", pady=(8, 0))

        actions = tk.Frame(self, bg=PALETTE["paper"], padx=16, pady=12)
        actions.pack(fill="x")
        tk.Button(
            actions, text="打开发布确认卡", command=self._open_publish_cards,
            bg=PALETTE["accent"], fg="#fff", relief="flat", padx=12, pady=6,
        ).pack(side="left", padx=(0, 8))
        tk.Button(actions, text="编辑并重备稿", command=self._edit_and_prepare, relief="flat", padx=12, pady=6).pack(
            side="left", padx=(0, 8)
        )
        tk.Button(actions, text="标记已发布", command=self._mark_done, relief="flat", padx=12, pady=6).pack(
            side="left", padx=(0, 8),
        )
        tk.Button(actions, text="笔记趋势", command=self._open_note_trend, relief="flat", padx=12, pady=6).pack(
            side="left",
        )
        more = ttk.Menubutton(actions, text="更多")
        menu = tk.Menu(more, tearoff=False)
        menu.add_command(label="四平台对比", command=self._prompt_compare)
        menu.add_command(label="推断观众画像", command=self._infer_audience)
        menu.add_command(label="复制作品 ID", command=self._copy_id)
        more.configure(menu=menu)
        more.pack(side="right")

        self.works: list[dict] = []
        self.work_by_id: dict[str, dict] = {}

    def _make_platform_vars(self, _parent: tk.Misc, initial: list[str]) -> dict[str, tk.BooleanVar]:
        initial_set = set(initial)
        return {pid: tk.BooleanVar(value=pid in initial_set) for pid in PLATFORM_ORDER}

    def _set_platform_vars(self, platforms: list[str]) -> None:
        selected = set(platforms)
        for pid in PLATFORM_ORDER:
            self.platform_vars[pid].set(pid in selected)

    def _platforms_from_vars(self, vars_map: dict[str, tk.BooleanVar]) -> list[str]:
        return [pid for pid in PLATFORM_ORDER if vars_map[pid].get()]

    def _require_platforms(self, vars_map: dict[str, tk.BooleanVar] | None = None) -> list[str] | None:
        picked = self._platforms_from_vars(vars_map or self.platform_vars)
        if not picked:
            messagebox.showwarning("作品库", "请至少勾选一个发布平台。", parent=self)
            return None
        return picked

    def _work_path(self, work_id: str, *, suffix: str = "") -> str:
        safe = urllib.parse.quote(work_id, safe="")
        base = f"/api/publish/works/{safe}"
        return base + suffix

    def _load(self):
        try:
            data = self.client.json("/api/publish/works?limit=50")
        except GatewayError as exc:
            messagebox.showerror("作品库", str(exc), parent=self)
            return
        self.works = list(data.get("works") or [])
        self.work_by_id = {w["work_id"]: w for w in self.works if w.get("work_id")}
        self.work_list.delete(0, "end")
        for item in self.works:
            title = str(item.get("title") or "(无标题)")[:28]
            label = f"{title}  ·  {item.get('status_label')}  ·  {item.get('work_id')}"
            self.work_list.insert("end", label)
        selected = self.selected_work_id.get()
        for index, item in enumerate(self.works):
            if item.get("work_id") == selected:
                self.work_list.selection_set(index)
                self.work_list.see(index)
                self._on_select()
                break

    def _selected_work(self) -> dict | None:
        wid = self.selected_work_id.get().strip()
        if not wid:
            return None
        return self.work_by_id.get(wid)

    def _on_select(self, _event=None):
        idx = self.work_list.curselection()
        if not idx:
            return
        work = self.works[int(idx[0])]
        self.selected_work_id.set(work.get("work_id") or "")
        lines = [
            f"标题：{work.get('title')}",
            f"work_id：{work.get('work_id')}",
            f"状态：{work.get('status_label')}",
            f"账号：{work.get('account') or '—'}",
            "",
            (work.get("body_preview") or work.get("body") or "")[:600],
            "",
            "平台状态：",
        ]
        overrides = work.get("platform_overrides") or {}
        if overrides:
            lines.append("分平台文案：已保存差异化覆盖")
        for platform in work.get("platforms") or []:
            plabel = (work.get("platform_status_labels") or {}).get(platform, "—")
            metric = (work.get("metrics") or {}).get(platform)
            heat = f"  最新热度 {metric['heat']}" if metric else ""
            ov = overrides.get(platform) or {}
            extra = ""
            if ov.get("title"):
                extra = f"  「{str(ov.get('title'))[:20]}」"
            lines.append(f"  · {platform}：{plabel}{heat}{extra}")
        if "xiaohongshu" in work.get("platforms", []):
            try:
                tracking = self.client.json(self._work_path(work["work_id"], suffix="/note-tracking"))
            except GatewayError:
                lines.append("\n暂时无法读取小红书统计计划")
            else:
                publication = tracking["publication"]
                if publication:
                    lines.extend(["", "小红书笔记 · " + publication["post_url"]])
                    if not tracking["collector_configured"]:
                        lines.append("尚未配置统计数据来源")
                    for job in tracking["jobs"]:
                        due = datetime.fromtimestamp(job["due_at"]).strftime("%m-%d %H:%M")
                        if job["snapshot_id"]:
                            at = datetime.fromtimestamp(job["collected_at"]).strftime("%m-%d %H:%M")
                            summary = (
                                f"{at} 采集 · 阅读 {job['views']} · 点赞 {job['likes']} · 评论 {job['comments']}"
                                f" · 分享 {job['shares']} · 收藏 {job['collects']}"
                            )
                        else:
                            summary = job["error"] or "待采集"
                        lines.append(f"  {due} 计划 · {summary}")
                else:
                    lines.append("\n发布后可在「标记平台已发布」中登记笔记链接和统计时间")
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", "\n".join(lines))
        self.detail.configure(state="disabled")
        self._set_platform_vars(list(work.get("platforms") or []))

    def _prepare_request(self, work_id: str, overrides: dict | None = None) -> dict:
        body = dict(overrides or {})
        platforms = self._platforms_from_vars(self.platform_vars)
        if platforms:
            body["platforms"] = platforms
        if self.adapt_personas.get():
            body["adapt_from_personas"] = True
        return self.client.json(
            self._work_path(work_id, suffix="/prepare"),
            method="POST",
            data=body,
        )

    def _open_publish_cards(self):
        work = self._selected_work()
        if not work:
            messagebox.showinfo("作品库", "请先选择一条作品。", parent=self)
            return
        wid = work["work_id"]
        platforms = self._require_platforms()
        if not platforms:
            return
        try:
            result = self._prepare_request(wid, {"platforms": platforms})
        except GatewayError as exc:
            messagebox.showerror("生成确认卡失败", str(exc), parent=self)
            return
        cards = list(result.get("cards") or [])
        if not cards:
            messagebox.showinfo("作品库", "没有生成发布确认卡。", parent=self)
            return
        if self.on_show_cards:
            self.on_show_cards(cards)
            messagebox.showinfo(
                "已打开发布卡",
                "发布前确认卡已插入主对话区。请勾选核对后再跳转平台发布。",
                parent=self,
            )
        else:
            messagebox.showinfo("作品库", "当前环境无法展示卡片。", parent=self)

    def _edit_and_prepare(self):
        work = self._selected_work()
        if not work:
            messagebox.showinfo("作品库", "请先选择一条作品。", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("编辑并重备稿")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.geometry("520x480")
        plat_wrap = tk.Frame(dialog)
        plat_wrap.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(plat_wrap, text="发布平台", font=(FONT, 10), anchor="w").pack(fill="x")
        dialog_plat_vars = self._make_platform_vars(
            plat_wrap,
            self._platforms_from_vars(self.platform_vars),
        )
        plat_checks = tk.Frame(plat_wrap)
        plat_checks.pack(fill="x", pady=(4, 0))
        for idx, pid in enumerate(PLATFORM_ORDER):
            tk.Checkbutton(
                plat_checks,
                text=PLATFORM_LABELS[pid],
                variable=dialog_plat_vars[pid],
                font=(FONT, 10),
            ).grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 12))

        tk.Label(dialog, text="标题", font=(FONT, 10), anchor="w").pack(fill="x", padx=16, pady=(8, 4))
        title_var = tk.StringVar(value=str(work.get("title") or ""))
        tk.Entry(dialog, textvariable=title_var, font=(FONT, 10)).pack(fill="x", padx=16)
        tk.Label(dialog, text="正文", font=(FONT, 10), anchor="w").pack(fill="x", padx=16, pady=(12, 4))
        body = tk.Text(dialog, height=12, wrap="word", font=(FONT, 10))
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        body.insert("1.0", str(work.get("body") or ""))

        def save_and_open():
            platforms = self._platforms_from_vars(dialog_plat_vars)
            if not platforms:
                messagebox.showwarning("编辑并重备稿", "请至少勾选一个发布平台。", parent=dialog)
                return
            payload = {
                "title": title_var.get().strip(),
                "body": body.get("1.0", "end-1c").strip(),
                "platforms": platforms,
            }
            try:
                result = self._prepare_request(work["work_id"], payload)
            except GatewayError as exc:
                messagebox.showerror("保存失败", str(exc), parent=dialog)
                return
            dialog.destroy()
            self._load()
            cards = list(result.get("cards") or [])
            if cards and self.on_show_cards:
                self.on_show_cards(cards)
            messagebox.showinfo("已重备稿", "作品内容已更新，发布确认卡已在主对话区打开。", parent=self)

        tk.Button(dialog, text="保存并打开发布确认卡", command=save_and_open, relief="flat", padx=12, pady=8).pack(
            pady=(0, 12)
        )

    def _copy_id(self):
        wid = self.selected_work_id.get().strip()
        if not wid:
            messagebox.showinfo("作品库", "请先选择一条作品。", parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append(wid)
        messagebox.showinfo("已复制", f"work_id：{wid}", parent=self)

    def _prompt_compare(self):
        wid = self.selected_work_id.get().strip()
        if not wid:
            messagebox.showinfo("作品库", "请先选择作品。", parent=self)
            return
        text = f"compare_publish_work work_id={wid}"
        if self.on_chat_prompt:
            self.on_chat_prompt(text)
            messagebox.showinfo("已填入对话", "已在主窗口输入框填入对比指令，请发送。", parent=self)
        else:
            self.clipboard_clear()
            self.clipboard_append(f"请对作品 {wid} 做四平台对比图")
            messagebox.showinfo("提示", "对比指令已复制到剪贴板，可在对话中粘贴。", parent=self)

    def _infer_audience(self):
        try:
            result = self.client.json(
                "/api/publish/personas/infer",
                method="POST",
                data={"days": 90, "hit_percentile": 70, "apply": True},
            )
        except GatewayError as exc:
            messagebox.showerror("推断失败", str(exc), parent=self)
            return
        lines = [str(result.get("summary") or "推断完成。")]
        for block in result.get("platforms") or []:
            if not block.get("has_data"):
                continue
            lines.append("")
            lines.append(f"【{block.get('platform_name')}】")
            lines.append(str(block.get("audience_persona") or "")[:320])
        if result.get("applied"):
            lines.append("\n已写回 publish_personas.json，后续分平台改稿会自动使用。")
        messagebox.showinfo("观众画像推断", "\n".join(lines)[:2000], parent=self)

    def _mark_done(self):
        work = self._selected_work()
        if not work:
            return
        platform = self._pick_platform(work.get("platforms") or [])
        if not platform:
            return
        if platform == "xiaohongshu":
            self._register_note(work["work_id"])
            return
        try:
            self.client.json(
                self._work_path(work["work_id"]),
                method="PATCH",
                data={"platform": platform, "platform_status": "user_done"},
            )
        except GatewayError as exc:
            messagebox.showerror("更新失败", str(exc), parent=self)
            return
        self._load()

    # 打开所选小红书作品的趋势与历史数据导入窗口。
    def _open_note_trend(self):
        from .note_trend import NoteTrendWindow

        work = self._selected_work()
        if not work or "xiaohongshu" not in work.get("platforms", []):
            messagebox.showinfo("笔记趋势", "请先选中一篇小红书作品。", parent=self)
            return
        identifier = work["work_id"]
        NoteTrendWindow(
            self, self.client, work["title"], self._work_path(identifier),
            register=lambda: self._register_note(identifier), on_import=self._load,
        )

    # 登记已发布的笔记，并选择发布后的统计时间点。
    def _register_note(self, work_id):
        path = self._work_path(work_id, suffix="/note-tracking")
        try:
            tracking = self.client.json(path)
        except GatewayError as exc:
            messagebox.showerror("读取笔记记录失败", str(exc), parent=self)
            return
        publication = tracking["publication"]
        if publication:
            url = publication["post_url"]
            when = datetime.fromtimestamp(publication["published_at"]).astimezone().isoformat(timespec="seconds")
        else:
            url = simpledialog.askstring("登记小红书笔记", "输入已发布笔记的长链接", parent=self)
            if not url:
                return
            when = simpledialog.askstring(
                "实际发布时间", "输入笔记发布时间，保留末尾时区",
                initialvalue=datetime.now().astimezone().isoformat(timespec="seconds"), parent=self,
            )
            if not when:
                return
        raw = simpledialog.askstring(
            "笔记统计时间", "输入发布后第几个小时采集，以逗号分隔",
            initialvalue="1, 24, 72, 168", parent=self,
        )
        if raw is None:
            return
        try:
            hours = [int(value.strip()) for value in raw.replace("，", ",").split(",")]
            tracking = self.client.json(path, data={"post_url": url, "published_at": when.strip(), "hours": hours})
        except (ValueError, GatewayError) as exc:
            messagebox.showerror("登记失败", str(exc), parent=self)
            return
        self._load()
        if not tracking["collector_configured"]:
            messagebox.showinfo("已登记笔记", "统计时间已保存。接入小红书数据适配器后，工作台才能自动采集数据。", parent=self)

    def _pick_platform(self, platforms: list[str]) -> str | None:
        if not platforms:
            return None
        if len(platforms) == 1:
            return platforms[0]
        dialog = tk.Toplevel(self)
        dialog.title("选择平台")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        choice = tk.StringVar(value=platforms[0])
        tk.Label(dialog, text="标记哪个平台为「本人已发布」？", font=(FONT, 10), padx=16, pady=12).pack()
        box = ttk.Combobox(dialog, textvariable=choice, values=platforms, state="readonly", width=28)
        box.pack(padx=16, pady=(0, 12))
        picked: dict[str, str | None] = {"value": None}

        def ok():
            picked["value"] = choice.get()
            dialog.destroy()

        tk.Button(dialog, text="确定", command=ok, relief="flat", padx=12).pack(pady=(0, 12))
        dialog.wait_window()
        return picked["value"]