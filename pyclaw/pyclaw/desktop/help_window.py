"""工作台帮助与快捷方式。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

from . import copy as ui

from .theme import FONT, PALETTE
DOCS_ROOT = Path(__file__).resolve().parents[2] / "docs"


class DocViewerWindow(tk.Toplevel):
    """在应用内阅读文档，避免唤起外部编辑器（如 Typora）报错。"""

    def __init__(self, owner: tk.Misc, path: Path, *, title: str):
        super().__init__(owner)
        self.title(f"{title} · PyClaw")
        self.geometry("720x560")
        self.minsize(480, 320)
        self.configure(bg=PALETTE["paper"])
        self.transient(owner)

        bar = ttk.Frame(self, padding=(12, 10))
        bar.pack(fill="x")
        ttk.Label(bar, text=str(path), foreground="#6f6f6c", wraplength=520).pack(side="left", fill="x", expand=True)

        def open_external():
            try:
                if sys.platform == "win32":
                    subprocess.Popen(["notepad.exe", str(path)])
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-t", str(path)])
                else:
                    subprocess.Popen(["xdg-open", str(path)])
            except OSError as exc:
                messagebox.showerror(ui.DOC_OPEN_FAIL_TITLE, str(exc), parent=self)

        ttk.Button(bar, text=ui.HELP_OPEN_EXT, command=open_external).pack(side="right")

        frame = ttk.Frame(self, padding=(12, 0, 12, 12))
        frame.pack(fill="both", expand=True)
        text = tk.Text(
            frame, wrap="word", font=(FONT, 10), relief="flat", padx=8, pady=8,
            bg=PALETTE["white"], fg=PALETTE["text"],
        )
        scroll = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        try:
            body = path.read_text(encoding="utf-8")
        except OSError as exc:
            body = f"{ui.HELP_READ_FAIL}\n{exc}"
        text.insert("1.0", body)
        text.configure(state="disabled")


class HelpWindow(tk.Toplevel):
    def __init__(self, owner: tk.Misc, *, data_home: Path):
        super().__init__(owner)
        self.title(ui.HELP_TITLE)
        self.geometry("520x480")
        self.minsize(420, 360)
        self.configure(bg=PALETTE["paper"])
        self.transient(owner)

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text=ui.HELP_SHORTCUTS, font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        for key, desc in ui.SHORTCUT_ROWS:
            row = ttk.Frame(body)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=key, width=14, font=(FONT, 10, "bold")).pack(side="left")
            ttk.Label(row, text=desc).pack(side="left")

        ttk.Separator(body).pack(fill="x", pady=14)
        ttk.Label(body, text=ui.HELP_WORKBENCH, font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Label(
            body,
            text=ui.HELP_WORKBENCH_BODY,
            wraplength=460,
            justify="left",
        ).pack(anchor="w")

        ttk.Separator(body).pack(fill="x", pady=14)
        ttk.Label(body, text=ui.HELP_DOCS, font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))

        def open_doc(name: str, label: str):
            path = DOCS_ROOT / name
            if not path.is_file():
                messagebox.showinfo(ui.HELP_DOC_MISSING, f"未找到：\n{path}", parent=self)
                return
            DocViewerWindow(self, path, title=label)

        links = (
            ("10-desktop.md", ui.DOC_DESKTOP),
            ("11-integrations-and-models.md", ui.DOC_MODELS),
            ("01-architecture.md", ui.DOC_ARCH),
        )
        for filename, label in links:
            ttk.Button(
                body, text=label, command=lambda f=filename, lb=label: open_doc(f, lb),
            ).pack(anchor="w", pady=2)

        ttk.Label(body, text=f"{ui.HELP_DATA_LABEL}{data_home}", wraplength=460, foreground="#6f6f6c").pack(
            anchor="w", pady=(16, 0)
        )