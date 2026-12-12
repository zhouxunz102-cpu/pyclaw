"""小红书单篇笔记的指标趋势与历史数据导入。"""

from __future__ import annotations

import csv
import io
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from ..publish.note_tracking import METRICS
from .client import GatewayError
from .theme import PALETTE

LABELS = ("阅读", "点赞", "评论", "分享", "收藏")


# 解析按时间记录的 CSV，第一行可以包含英文字段名。
def parse_snapshots(text):
    rows = []
    for number, row in enumerate(csv.reader(io.StringIO(text)), 1):
        if not row or not any(value.strip() for value in row):
            continue
        if number == 1 and tuple(value.strip().lower() for value in row) == ("at", *METRICS):
            continue
        try:
            if len(row) != 6:
                raise ValueError
            rows.append({"at": row[0].strip(), **dict(zip(METRICS, map(int, row[1:])))})
        except ValueError as exc:
            raise ValueError(f"第 {number} 行需要时间和五项整数指标") from exc
    if not rows:
        raise ValueError("请填写至少一行数据")
    return rows


class NoteTrendWindow(tk.Toplevel):
    # 构建图表、指标选择和原始快照列表。
    def __init__(self, owner, client, title, work_path, *, register, on_import):
        super().__init__(owner)
        self.title(f"笔记趋势 · {title}")
        self.geometry("800x560")
        self.minsize(600, 440)
        self.client = client
        self.path = work_path
        self.register = register
        self.on_import = on_import
        self.rows = []
        self.publication = None
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill="x")
        ttk.Button(bar, text="登记笔记", command=self._register_note).pack(side="left")
        ttk.Button(bar, text="导入后台数据", command=self._import).pack(side="left", padx=6)
        ttk.Button(bar, text="刷新", command=self._reload).pack(side="right")
        self.metric = ttk.Combobox(bar, values=LABELS, state="readonly", width=9)
        self.metric.current(0)
        self.metric.pack(side="right", padx=6)
        self.metric.bind("<<ComboboxSelected>>", self._draw)
        self.status = tk.StringVar()
        ttk.Label(self, textvariable=self.status, padding=(10, 0)).pack(anchor="w")
        self.chart = tk.Canvas(self, bg=PALETTE["white"], height=230, highlightthickness=0)
        self.chart.pack(fill="both", expand=True, padx=10, pady=8)
        self.chart.bind("<Configure>", self._draw)
        frame = ttk.Frame(self, padding=(10, 0, 10, 10))
        frame.pack(fill="both")
        cols = ("at", *METRICS, "source")
        self.table = ttk.Treeview(frame, columns=cols, show="headings", height=7)
        for key, label in zip(cols, ("统计时间", *LABELS, "来源")):
            self.table.heading(key, text=label)
            self.table.column(key, width=145 if key == "at" else 65, anchor="center")
        scrollbar = ttk.Scrollbar(frame, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self._reload()

    # 读取当前作品的所有快照和采集状态。
    def _reload(self):
        try:
            result = self.client.json(self.path + "/note-tracking")
        except GatewayError as exc:
            self.status.set(str(exc))
            return
        self.publication = result["publication"]
        self.rows = result.get("snapshots", [])
        if self.publication:
            source = "自动采集已配置" if result["collector_configured"] else "可导入创作后台数据"
            self.status.set(f"{len(self.rows)} 个快照 · {source}")
        else:
            self.status.set("请先登记已发布笔记的链接和时间")
        self.table.delete(*self.table.get_children())
        sources = {"scheduled": "定时采集", "creator_import": "后台导入", "manual": "手动录入", "api": "API"}
        for row in self.rows:
            at = datetime.fromtimestamp(row["ts"]).strftime("%Y-%m-%d %H:%M")
            self.table.insert("", "end", values=(at, *(row.get(key,"—") for key in METRICS),
                                                  sources.get(row["source"], row["source"])))
        self._draw()

    # 按真实时间间隔绘制当前所选的累计指标。
    def _draw(self, _event=None):
        canvas = self.chart
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 150 or height < 90:
            return
        if not self.rows:
            canvas.create_text(width / 2, height / 2, text="导入第一条真实数据后即可查看",
                               fill=PALETTE["muted"])
            return
        key = METRICS[self.metric.current()]
        left, right, top, bottom = 78, width - 24, 18, height - 32
        available=[row for row in self.rows if key in row]
        if not available:
            return
        ceiling = max(1, max(row[key] for row in available))
        for step in range(5):
            y = bottom - step * (bottom - top) / 4
            canvas.create_line(left, y, right, y, fill=PALETTE["line"])
            canvas.create_text(left - 7, y, text=f"{ceiling * step / 4:,.0f}", anchor="e")
        first, last = self.rows[0]["ts"], self.rows[-1]["ts"]
        points = [
            (left + (row["ts"] - first) / (last - first) * (right - left) if first != last else (left + right) / 2,
             bottom - row[key] / ceiling * (bottom - top))
            for row in available
        ]
        if len(points) > 1:
            canvas.create_line(*(coordinate for point in points for coordinate in point),
                               fill=PALETTE["accent"], width=2)
        for x, y in points:
            canvas.create_oval(x-3, y-3, x+3, y+3, fill=PALETTE["accent"], outline="")
        for x, stamp, anchor in ((left, first, "nw"), (right, last, "ne")) if first != last else (
            ((left + right) / 2, first, "n"),
        ):
            canvas.create_text(x, bottom + 8, text=datetime.fromtimestamp(stamp).strftime("%m-%d %H:%M"),
                               anchor=anchor, fill=PALETTE["muted"])

    # 登记完成后刷新趋势。
    def _register_note(self):
        self.register()
        self._reload()

    # 从创作后台粘贴一批历史快照。
    def _import(self):
        if not self.publication:
            messagebox.showinfo("导入后台数据", "请先登记笔记。", parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("导入小红书后台数据")
        dialog.transient(self)
        ttk.Label(dialog, padding=10, text="每行依次填写统计时间、阅读、点赞、评论、分享、收藏。时间保留时区。").pack()
        editor = tk.Text(dialog, width=70, height=8)
        editor.pack(padx=10, fill="both", expand=True)
        editor.insert("1.0", "at,views,likes,comments,shares,collects\n")

        def save():
            try:
                snapshots = parse_snapshots(editor.get("1.0", "end"))
                self.client.json(self.path + "/note-snapshots", data={"snapshots": snapshots})
            except (ValueError, GatewayError) as exc:
                messagebox.showerror("导入失败", str(exc), parent=dialog)
                return
            dialog.destroy()
            self._reload()
            self.on_import()

        ttk.Button(dialog, text="导入", command=save).pack(pady=10)
