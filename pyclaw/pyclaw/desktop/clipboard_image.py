"""从系统剪贴板读取图片（Windows 用 .NET，无 Pillow 依赖）。"""

from __future__ import annotations

import os
import base64
import subprocess
import tempfile
from pathlib import Path
from io import BytesIO

from .media_util import file_to_data_url


def clipboard_image_data_url(*, max_bytes: int = 4_000_000) -> str | None:
    try:
        from PIL import Image, ImageGrab

        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            image = grabbed.convert("RGB")
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            output = BytesIO()
            image.save(output, format="PNG")
            if output.tell() > max_bytes:
                output = BytesIO()
                image.save(output, format="JPEG", quality=88)
                return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
            return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        return None
    except (ImportError, OSError, ValueError, NotImplementedError):
        pass
    if os.name != "nt":
        return None
    path = Path(tempfile.gettempdir()) / f"pyclaw-clip-{os.getpid()}.png"
    ps = f"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$img = [System.Windows.Forms.Clipboard]::GetImage()
if ($null -eq $img) {{ exit 2 }}
$img.Save("{path.as_posix().replace("/", "\\\\")}", [System.Drawing.Imaging.ImageFormat]::Png)
exit 0
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Sta", "-Command", ps],
            capture_output=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not path.is_file():
        return None
    try:
        return file_to_data_url(path, max_bytes=max_bytes)
    except ValueError:
        return None
    finally:
        path.unlink(missing_ok=True)
