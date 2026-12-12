"""在系统浏览器 / 应用窗口中打开 Grok Build 风格工作台。"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import quote

from .client import GatewayClient

logger = logging.getLogger(__name__)


def _build_url(base: str, token: str) -> str:
    base = base.rstrip("/")
    q = f"token={quote(token)}" if token else ""
    return f"{base}/build?{q}" if q else f"{base}/build"


def _edge_chrome_candidates() -> list[Path]:
    out: list[Path] = []
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    for rel in (
        r"Microsoft\Edge\Application\msedge.exe",
        r"Google\Chrome\Application\chrome.exe",
    ):
        for root in (pf, pfx86):
            p = Path(root) / rel
            if p.is_file():
                out.append(p)
    for name in ("msedge", "chrome", "chromium"):
        found = shutil.which(name)
        if found:
            out.append(Path(found))
    seen: set[str] = set()
    unique: list[Path] = []
    for p in out:
        key = str(p.resolve()) if p.exists() else str(p)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def open_url(url: str) -> bool:
    """用系统默认方式打开 http(s) 链接；任一方式成功即返回 True。"""
    if os.name == "nt":
        try:
            import ctypes

            # 从 Tk 回调里调用时比 os.startfile / webbrowser 更可靠
            rc = ctypes.windll.shell32.ShellExecuteW(None, "open", url, None, None, 1)
            if int(rc) > 32:
                return True
        except OSError as exc:
            logger.debug("ShellExecuteW failed: %s", exc)
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        except OSError as exc:
            logger.debug("os.startfile failed: %s", exc)
        try:
            # start "" <url> → 系统默认浏览器新窗口
            subprocess.Popen(
                ["cmd", "/c", "start", "", url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError as exc:
            logger.debug("cmd start failed: %s", exc)
        for exe in _edge_chrome_candidates():
            try:
                subprocess.Popen(
                    [str(exe), url],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except OSError:
                continue
    opened = webbrowser.open(url, new=1, autoraise=True)
    return bool(opened)


def open_build_window(url: str, *, title: str = "PyClaw 工作台") -> str:
    """尝试应用窗口模式；普通标签用 open_url。"""
    for exe in _edge_chrome_candidates():
        try:
            if os.name == "nt":
                subprocess.Popen(
                    [
                        "cmd",
                        "/c",
                        "start",
                        title,
                        str(exe),
                        f"--app={url}",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                subprocess.Popen(
                    [str(exe), f"--app={url}"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return "app"
        except OSError:
            continue
    return "browser" if open_url(url) else "browser"


def _copy_clipboard(root, text: str) -> None:
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update()


def _keepalive_window(*, workbench_url: str, open_mode: str) -> None:
    """轻量托盘：关闭后结束本机网关。"""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("PyClaw 网关")
    root.geometry("460x220")
    root.configure(bg="#141414")
    root.resizable(False, False)

    status = tk.StringVar(value="")

    if open_mode == "app":
        hint = (
            "已尝试用独立应用窗口打开 Grok Build 工作台。\n"
            "若任务栏里没有聊天窗口，请点「打开工作台」。"
        )
    else:
        hint = "请点「打开工作台」在浏览器中访问聊天界面。"

    tk.Label(
        root,
        text=hint,
        bg="#141414",
        fg="#ececec",
        font=("Segoe UI", 10),
        justify="left",
        padx=16,
        pady=10,
    ).pack(fill="x")

    link = tk.Label(
        root,
        text=workbench_url,
        bg="#141414",
        fg="#6eb6ff",
        font=("Consolas", 8),
        cursor="hand2",
        wraplength=420,
        justify="left",
        padx=16,
    )
    link.pack(fill="x")

    tk.Label(
        root,
        textvariable=status,
        bg="#141414",
        fg="#4ade80",
        font=("Segoe UI", 9),
        padx=16,
        pady=2,
    ).pack(anchor="w")

    tk.Label(
        root,
        text="关闭本窗口将停止本机网关。",
        bg="#141414",
        fg="#8a8a8a",
        font=("Segoe UI", 9),
        padx=16,
        pady=4,
    ).pack(anchor="w")

    bar = tk.Frame(root, bg="#141414")
    bar.pack(fill="x", padx=16, pady=10)

    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    def _reopen() -> None:
        status.set("正在打开浏览器…")
        root.update_idletasks()
        if open_url(workbench_url):
            status.set("已请求打开，请切换到浏览器或任务栏中的新窗口。")
        else:
            _copy_clipboard(root, workbench_url)
            status.set("自动打开失败，链接已复制到剪贴板，请 Ctrl+V 粘贴到地址栏。")

    def _copy_link() -> None:
        _copy_clipboard(root, workbench_url)
        status.set("链接已复制到剪贴板。")

    link.bind("<Button-1>", lambda _e: _reopen())

    ttk.Button(bar, text="打开工作台", command=_reopen).pack(side="left", padx=6)
    ttk.Button(bar, text="复制链接", command=_copy_link).pack(side="left", padx=6)
    ttk.Button(bar, text="关闭网关", command=root.destroy).pack(side="left", padx=6)

    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.after(800, _reopen)
    root.mainloop()


def launch(url: str, *, local_client: GatewayClient | None = None, token: str | None = None) -> None:
    tok = token or (local_client.token if local_client else "")
    target = _build_url(url, tok)
    mode = open_build_window(target)
    _keepalive_window(workbench_url=target, open_mode=mode)