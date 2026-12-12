"""为 Windows 用户安装个人版 PyClaw 桌面客户端。"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from ..util import write_text_atomic
from . import copy as ui
LAUNCHER = '''from pathlib import Path
from tkinter import messagebox

from pyclaw.desktop.installation import launch_profile

try:
    launch_profile(Path(__file__).with_name("desktop-profile.json"))
except Exception as error:
    messagebox.showerror("PyClaw", str(error))
'''


# 返回当前 Windows 用户的默认安装目录。
def default_directory() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "PyClaw"


# 校验模式和安装路径、复制程序，并保存供启动器使用的配置。
def install(mode: str, directory: Path, url: str = "") -> Path:
    del url
    if mode != "personal":
        raise ValueError("当前仅支持个人使用安装")
    profile = {"mode": "personal"}
    source = Path(__file__).resolve().parents[1]
    destination = directory.expanduser().resolve()
    target = (destination / "pyclaw").resolve()
    if destination == source.parent or source.parent in destination.parents or target in source.parents:
        raise ValueError("请选择源码目录之外的安装位置")

    shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    from .studio import executable, UI
    binary = executable()
    if binary:
        studio = destination / "workbench"
        shutil.copytree(UI / "dist", studio / "dist", dirs_exist_ok=True)
        shutil.copy2(binary, studio / binary.name)
    launcher = destination / "PyClaw.pyw"
    write_text_atomic(launcher, LAUNCHER)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if pythonw.is_file():
        write_text_atomic(
            destination / "Start-PyClaw.cmd",
            f'@echo off\nstart "" "{pythonw}" "%~dp0PyClaw.pyw"\n',
        )
    write_text_atomic(destination / "desktop-profile.json", json.dumps(profile, indent=2) + "\n")
    return launcher


# 显示安装选项，填写团队地址后安装到当前用户目录。
def show_installer(directory: Path) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title(ui.INSTALL_TITLE)
    root.resizable(False, False)
    body = ttk.Frame(root, padding=22)
    body.pack(fill="both", expand=True)
    target = tk.StringVar(value=str(directory))
    ttk.Label(body, text=ui.INSTALL_HEAD, font=("Microsoft YaHei UI", 14, "bold")).pack(
        anchor="w", pady=(0, 8)
    )
    ttk.Label(
        body,
        text=ui.INSTALL_BODY,
        wraplength=420,
    ).pack(anchor="w", pady=(0, 12))
    ttk.Label(body, text=ui.INSTALL_DIR).pack(anchor="w", pady=(4, 4))
    ttk.Entry(body, textvariable=target, width=52).pack(fill="x")

    def complete():
        try:
            launcher = install("personal", Path(target.get()))
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror(ui.INSTALL_FAIL, str(exc), parent=root)
            return
        messagebox.showinfo(ui.INSTALL_OK, ui.INSTALL_OK_BODY.format(launcher=launcher), parent=root)
        root.destroy()

    ttk.Button(body, text=ui.INSTALL_BTN, command=complete).pack(anchor="e", pady=(16, 0))
    root.mainloop()
