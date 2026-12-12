"""在系统浏览器发起 Google 授权，接收仅绑定本机的回调。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from ..gateway.gmail_oauth import CALLBACK_PATH, GMAIL_SCOPE, desktop_credentials


# 生成 PKCE 授权请求并在回环端口等待 Google 返回的授权码。
def authorize(client_id: str, client_secret: str) -> dict:
    credentials = desktop_credentials({"client_id": client_id, "client_secret": client_secret})
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    received: dict[str, str] = {}

    class LocalCallback(BaseHTTPRequestHandler):
        # 处理与本次授权状态匹配的回调，拒绝其他本机请求。
        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            supplied = (params.get("state") or [""])[0]
            if url.path != CALLBACK_PATH or not hmac.compare_digest(supplied.encode(), state.encode()):
                self.send_error(400)
                return
            received["code"] = (params.get("code") or [""])[0]
            message = "已收到授权响应，可以回到 PyClaw。" if received["code"] else "Google 未授权，可以回到 PyClaw。"
            body = message.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # 避免将 URL 中的授权码或状态写入日志。
        def log_message(self, *args):
            return

    class LocalServer(HTTPServer):
        # 避免未发完请求的本机连接占据回调监听器。
        def get_request(self):
            connection, address = super().get_request()
            connection.settimeout(3)
            return connection, address

    with LocalServer(("127.0.0.1", 0), LocalCallback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}{CALLBACK_PATH}"
        params = {
            "client_id": client_id, "scope": GMAIL_SCOPE, "response_type": "code", "state": state,
            "redirect_uri": redirect, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent",
        }
        if not webbrowser.open("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)):
            raise ValueError("无法打开 Google 授权页面")
        server.timeout = 0.5
        deadline = time.monotonic() + 120
        while not received and time.monotonic() < deadline:
            server.handle_request()
    if not received.get("code"):
        raise ValueError("未完成 Google 授权，可以重新发起")
    return {**credentials, "code": received["code"], "verifier": verifier, "redirect": redirect}
