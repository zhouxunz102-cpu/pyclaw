"""发送前压缩剪贴板/附件图片，避免 vision 请求瞬间超 token。"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path

_MAX_DIM = 1024
_TARGET_BYTES = 180_000


def compress_image_data_url(data_url: str) -> str:
    if not data_url.startswith("data:image/"):
        return data_url
    match = re.match(r"data:image/([^;]+);base64,(.+)", data_url, re.I | re.S)
    if not match:
        return data_url
    raw = match.group(2).strip()
    try:
        from PIL import Image, ImageOps

        original = base64.b64decode(raw, validate=True)
        with Image.open(BytesIO(original)) as opened:
            if max(opened.size) <= _MAX_DIM and len(original) <= _TARGET_BYTES:
                return data_url
            image = ImageOps.exif_transpose(opened).convert("RGBA")
            image.thumbnail((_MAX_DIM, _MAX_DIM), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", image.size, "white")
            canvas.paste(image, mask=image.getchannel("A"))
            for quality in (88, 75, 62, 48):
                output = BytesIO()
                canvas.save(output, format="JPEG", quality=quality, optimize=True)
                if output.tell() <= _TARGET_BYTES or quality == 48:
                    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    except (ImportError, OSError, ValueError):
        pass
    if os.name != "nt":
        return data_url
    if len(raw) <= _TARGET_BYTES * 4 // 3:
        return data_url
    tin = Path(tempfile.gettempdir()) / f"pyclaw-in-{os.getpid()}.bin"
    tout = Path(tempfile.gettempdir()) / f"pyclaw-out-{os.getpid()}.jpg"
    try:
        tin.write_bytes(base64.b64decode(raw))
        ps = f"""
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile("{tin.as_posix().replace("/", "\\\\")}")
$max = {_MAX_DIM}
$w, $h = $img.Width, $img.Height
if ($w -gt $max -or $h -gt $max) {{
  if ($w -ge $h) {{ $nw = $max; $nh = [int]($h * $max / $w) }} else {{ $nh = $max; $nw = [int]($w * $max / $h) }}
}} else {{ $nw, $nh = $w, $h }}
$bmp = New-Object System.Drawing.Bitmap $nw, $nh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.DrawImage($img, 0, 0, $nw, $nh)
$bmp.Save("{tout.as_posix().replace("/", "\\\\")}", [System.Drawing.Imaging.ImageFormat]::Jpeg)
"""
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Sta", "-Command", ps],
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not tout.is_file():
            return data_url
        out = tout.read_bytes()
        if len(out) > _TARGET_BYTES:
            return data_url
        return "data:image/jpeg;base64," + base64.b64encode(out).decode("ascii")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return data_url
    finally:
        tin.unlink(missing_ok=True)
        tout.unlink(missing_ok=True)
