"""在发送前显示附件缩略图，并支持在客户端放大查看。"""

from __future__ import annotations

import base64
import tkinter as tk
from io import BytesIO
from pathlib import Path

from .theme import FONT, PALETTE


# 创建按比例缩放的预览，避免把剪贴板图像写到临时目录。
def _photo(parent, data_url: str, size: int):
    header, _, encoded = data_url.partition(",")
    if not header.startswith("data:image/") or not encoded:
        return None
    try:
        from PIL import Image, ImageOps, ImageTk

        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            return ImageTk.PhotoImage(image, master=parent)
    except (ImportError, OSError, ValueError, tk.TclError):
        try:
            photo = tk.PhotoImage(master=parent, data=encoded)
            factor = max(1, (max(photo.width(), photo.height()) + size - 1) // size)
            return photo.subsample(factor, factor)
        except tk.TclError:
            return None


# 读取本地图片，生成保持比例的 Tk 缩略图或大图。
def photo_from_path(parent, path: Path, size: int):
    try:
        if path.stat().st_size > 20_000_000:
            return None
        try:
            from PIL import Image, ImageOps, ImageTk

            try:
                with Image.open(path) as source:
                    if source.width * source.height > 50_000_000:
                        return None
                    image = ImageOps.exif_transpose(source)
                    image.thumbnail((size, size), Image.Resampling.LANCZOS)
                    return ImageTk.PhotoImage(image, master=parent)
            except Image.DecompressionBombError:
                return None
        except ImportError:
            photo = tk.PhotoImage(master=parent, file=str(path))
            factor = max(1, (max(photo.width(), photo.height()) + size - 1) // size)
            return photo.subsample(factor, factor)
    except (OSError, ValueError, tk.TclError):
        return None


class AttachPreviewStrip:
    # 初始化待发送附件的缩略图区域。
    def __init__(self, parent: tk.Frame, *, above: tk.Widget, on_change) -> None:
        self._above = above
        self._on_change = on_change
        self._images: list[str] = []
        self._photos: list = []
        self.frame = tk.Frame(parent, bg=PALETTE["white"])
        self._inner = tk.Frame(self.frame, bg=PALETTE["white"])
        self._inner.pack(fill="x", padx=10, pady=(8, 0))

    # 更新附件并重新创建缩略图。
    def set_images(self, images: list[str]) -> None:
        self._images = list(images)
        self._rebuild()

    # 返回待发送附件。
    def images(self) -> list[str]:
        return list(self._images)

    # 移除指定附件并通知输入区。
    def _remove(self, index: int) -> None:
        self._images.pop(index)
        self._on_change(self._images)
        self._rebuild()

    # 在独立窗口放大查看图像。
    def _open(self, index: int) -> None:
        dialog = tk.Toplevel(self.frame)
        dialog.title(f"图片预览 · {index + 1}")
        size = min(860, int(dialog.winfo_screenheight() * .75))
        photo = _photo(dialog, self._images[index], size)
        if not photo:
            dialog.destroy()
            return
        label = tk.Label(dialog, image=photo, padx=12, pady=12)
        label.image = photo
        label.pack()
        dialog.bind("<Escape>", lambda event: dialog.destroy())

    # 为待发送的每张图片创建预览和移除按钮。
    def _rebuild(self) -> None:
        for child in self._inner.winfo_children():
            child.destroy()
        self._photos.clear()
        if not self._images:
            self.frame.pack_forget()
            return
        self.frame.pack(fill="x", before=self._above)
        for index, data_url in enumerate(self._images):
            cell = tk.Frame(self._inner, bg=PALETTE["paper"], highlightbackground=PALETTE["line"], highlightthickness=1)
            cell.pack(side="left", padx=(0, 8), pady=4)
            photo = _photo(cell, data_url, 90)
            if photo:
                self._photos.append(photo)
                tk.Button(cell, image=photo, command=lambda i=index: self._open(i), cursor="hand2",
                          relief="flat", bg=PALETTE["paper"]).pack(padx=4, pady=3)
            else:
                tk.Label(cell, text=f"图片 {index + 1}", bg=PALETTE["paper"], font=(FONT, 9)).pack(padx=8, pady=8)
            tk.Button(cell, text="移除", command=lambda i=index: self._remove(i), bg=PALETTE["paper"],
                      fg=PALETTE["error"], relief="flat", cursor="hand2").pack(pady=(0, 3))
