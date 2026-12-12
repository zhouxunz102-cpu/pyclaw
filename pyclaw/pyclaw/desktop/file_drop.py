"""在 Tk 事件循环中接收系统文件拖放。"""

from tkinter import TclError


# 注册 TkDND 文件拖放，缺少可选组件时保留文件选择按钮。
def bind_file_drop(widget, on_drop, *, with_position=False):
    try:
        from tkinterdnd2 import COPY, DND_FILES, TkinterDnD

        if not widget.tk.call("package", "provide", "tkdnd"):
            TkinterDnD.require(widget.winfo_toplevel())
        widget.drop_target_register(DND_FILES)
    except (ImportError, RuntimeError, TclError):
        return False

    # 拖放完成后，在正常的 Tk 事件队列中更新附件列表。
    def receive(event):
        paths = widget.tk.splitlist(event.data)
        if with_position:
            x = event.x_root - widget.winfo_rootx()
            y = event.y_root - widget.winfo_rooty()
            widget.after_idle(on_drop, paths, (x, y))
        else:
            widget.after_idle(on_drop, paths)
        return COPY

    widget.dnd_bind("<<Drop>>", receive)
    return True
