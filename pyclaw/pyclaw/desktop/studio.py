"""React 工作台与现有网关之间的本机会话桥。"""

import base64
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import threading
import time
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .client import GatewayClient
from .image_compress import compress_image_data_url

UI = Path(__file__).resolve().parents[2] / "workbench"
PORT_FILE = "note-collector.port"


# 验证图片格式并按内容去重，沿用旧素材库的目录。
def save_image(home, data):
    from PIL import Image

    raw = base64.b64decode(data.split(",", 1)[1], validate=True)
    if len(raw) > 20_000_000:
        raise ValueError("图片超过 20 MB")
    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "GIF"]) as im:
        if im.width * im.height > 40_000_000:
            raise ValueError("图片尺寸过大")
        suffix = im.format.lower()
        im.verify()
    dest = home / "creative-media" / hashlib.sha256(raw).hexdigest() / ("image." + suffix)
    dest.parent.mkdir(exist_ok=True, parents=True)
    if not dest.exists():
        dest.write_bytes(raw)
    return str(dest)


# 只为本机素材目录中已存在的图片生成预览。
def preview(home, path):
    from PIL import Image, ImageOps

    file = Path(path).resolve()
    if not file.is_relative_to((home / "creative-media").resolve()):
        raise ValueError("图片位于素材目录之外")
    with Image.open(file, formats=["JPEG", "PNG", "WEBP", "GIF"]) as im:
        im.thumbnail((1440, 1440))
        buf = io.BytesIO()
        ImageOps.exif_transpose(im).convert("RGB").save(buf, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# 仅向本次窗口开放接口，不把网关令牌传入 WebView。
@contextmanager
def serve(client, home, team=False):
    key = secrets.token_urlsafe(32)
    pairing = {}
    pairing_lock = threading.Lock()
    dist = UI / "dist"
    if not (dist / "index.html").exists():
        raise RuntimeError("请先在 workbench 执行 npm run build")

    class Handler(BaseHTTPRequestHandler):
        # 忽略请求日志，避免记录用户输入。
        def log_message(self, *args):
            pass

        # 限制页面资源来源，禁止远程图片和嵌套页面。
        def headers_for(self, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()

        # 返回构建目录的静态资源。
        def do_GET(self):
            name = urlsplit(self.path).path
            if name == "/":
                name = "/index.html"
            if not re.fullmatch(r"/(index.html|assets/[\w.-]+\.(css|js))", name):
                return self.send_error(404)
            file = dist / name[1:]
            if not file.is_file():
                return self.send_error(404)
            self.headers_for(
                {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8"}[
                    file.suffix
                ]
            )
            self.wfile.write(file.read_bytes())

        # 将响应编码为一行 JSON，支持连续输出对话事件。
        def emit(self, obj):
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())

        # 校验随机会话密钥、请求来源和数据量。
        def do_POST(self):
            if self.path == "/creator-live" and not team and self.headers.get("Host") == host:
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 1000000 or not self.headers.get("Origin", "").startswith(
                        "chrome-extension://"
                    ):
                        raise PermissionError
                    result = client.creator.extension(
                        self.headers.get("Authorization", "").removeprefix("Bearer "),
                        json.loads(self.rfile.read(size)),
                    )
                except (PermissionError, ValueError, AttributeError):
                    return self.send_error(403)
                self.headers_for("application/json")
                return self.emit(result)
            if self.path == "/creator-import" and not team and self.headers.get("Host") == host:
                with pairing_lock:
                    if (
                        not self.headers.get("Origin", "").startswith("chrome-extension://")
                        or time.monotonic() >= pairing.get("expires", 0)
                        or not secrets.compare_digest(
                            self.headers.get("Authorization", ""), "Bearer " + pairing["token"]
                        )
                    ):
                        return self.send_error(403)
                    pairing.clear()
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 1000000:
                        raise ValueError("接收数据量超限")
                    response = client.creator.command("import", json.loads(self.rfile.read(size)))
                except Exception as exc:
                    self.headers_for("application/json", 400)
                    return self.emit(
                        {"error": str(exc) if isinstance(exc, ValueError) else "作品数据格式错误"}
                    )
                self.headers_for("application/json")
                return self.emit(response)
            if (
                self.path != "/rpc"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or not secrets.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + key
                )
            ):
                return self.send_error(403)
            streaming = False
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 32_000_000:
                    raise ValueError("请求过大，请减少图片数量")
                req = json.loads(self.rfile.read(size))
                action = req["action"]
                data = req.get("data")
                if action == "chat":
                    data["images"] = [compress_image_data_url(s) for s in data.get("images", [])]
                    self.headers_for("application/x-ndjson")
                    streaming = True
                    for kind, event in client.stream_chat(**data):
                        self.emit([kind, event])
                    return
                result = self.route(action, data, req.get("method"))
                self.headers_for("application/json")
                self.emit(result)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:
                if streaming:
                    self.emit(["error", {"error": str(exc)}])
                else:
                    self.headers_for("application/json", 400)
                    self.emit({"error": str(exc)})

        # 团队数据只通过鉴权网关读写，本机扩展操作单独处理。
        def route(self, action, data, method):
            if action == "info":
                path = home / PORT_FILE
                return {
                    "team": team,
                    "login": team and not client.token,
                    "home": "" if team else str(home),
                    "port": ""
                    if team
                    else os.getenv("PYCLAW_XHS_METRICS_PORT")
                    or (path.read_text().strip() if path.exists() else ""),
                }
            if action == "login" and team:
                client.authenticate(**data)
                if not client.json("/api/status").get("managed_access"):
                    client.token = ""
                    raise ValueError("请连接启用团队权限的网关")
                return {}
            if action == "resource" and team:
                from urllib.parse import quote

                return client.json("/api/resources/" + quote(data, safe=""))
            if action == "open":
                url = urlsplit(data)
                if url.scheme not in ("http", "https") or not url.hostname or url.username:
                    raise ValueError("只支持网页链接")
                return webbrowser.open(data)
            if action == "voice":
                from .speech_input import transcribe_microphone

                return transcribe_microphone()
            if action == "gmail":
                from .gmail_oauth import authorize

                oauth = authorize(data["id"], data["secret"])
                return client.json(
                    "/api/integrations/accounts", data={"channel": "gmail", "oauth": oauth}
                )
            if action == "history":
                return client.history(data)
            if action == "delete":
                return client.delete_session(data)
            if action == "knowledge":
                if team:
                    from urllib.parse import quote

                    return client.json("/api/resources?q=" + quote(data.get("q", ""), safe=""))[
                        "items"
                    ]
                from ..config import Config
                from ..memory.store import MemoryStore

                cfg = Config.load(home=home)
                store = MemoryStore(cfg.paths.db, cfg.workspace / "MEMORY.md")
                if data.get("text"):
                    store.add(data["text"], prune_similar=False)
                return store.search(data["q"], 40) if data.get("q") else store.list_recent(40)
            if not team:
                if action == "xhs.pair":
                    from .xhs_browser import EXT

                    with pairing_lock:
                        pairing.update(
                            token=secrets.token_urlsafe(32), expires=time.monotonic() + 300
                        )
                        return {
                            "code": str(server.server_port) + ":" + pairing["token"],
                            "folder": str(EXT),
                        }
                if action.startswith("xhs."):
                    return client.creator.command(action[4:], data)
                if action == "upload":
                    return save_image(home, data)
                if action == "preview":
                    return preview(home, data)
                if action == "port":
                    if os.getenv("PYCLAW_XHS_METRICS_PORT"):
                        raise ValueError("环境变量已指定端口，请先移除该变量")
                    if data and not (data.isdecimal() and 1 <= int(data) <= 65535):
                        raise ValueError("端口应在 1 至 65535 之间")
                    (home / PORT_FILE).write_text(data, encoding="ascii")
                    return {}
            if re.fullmatch(
                r"/api/(status|sessions|cron|tools|skills|model-usage|models|integrations|publish)([/a-zA-Z0-9_?=&%-]*)",
                action,
            ):
                return client.json(action, data=data, method=method)
            raise ValueError("此操作不可用")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:" + str(server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield "http://" + host + "/#" + key
        finally:
            server.shutdown()


# 检测源码构建或安装程序复制的桌面程序。
def executable():
    if not (UI / "dist/index.html").is_file():
        return None
    target = UI / "src-tauri" / "target"
    return next(
        (
            path
            for path in (
                UI / "pyclaw-workbench.exe",
                target / "release/pyclaw-workbench.exe",
                target / "debug/pyclaw-workbench.exe",
            )
            if path.is_file()
        ),
        None,
    )


# 保持网关与窗口生命周期一致，退出时释放监听端口。
def launch(client: GatewayClient, home: Path, team=False):
    exe = executable()
    if not exe:
        raise RuntimeError("请先编译 workbench/src-tauri")
    with serve(client, home, team) as url:
        subprocess.run(
            [exe],
            env={
                **os.environ,
                "PYCLAW_UI_URL": url,
                "PYCLAW_WEBVIEW_DIR": str(home.resolve() / "desktop-webview"),
            },
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
