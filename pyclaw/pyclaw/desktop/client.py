"""桌面客户端使用的 HTTP 和 SSE 接口。"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator


class GatewayError(RuntimeError):
    """网关连接或请求错误。"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    # 拒绝重定向，避免把个人令牌发给另一个站点。
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# 解析完整的 SSE 事件，跳过心跳和空行。
def read_events(lines: Iterable[bytes]) -> Iterator[tuple[str, dict]]:
    event = "message"
    data = []
    for raw in lines:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if data:
                yield event, json.loads("\n".join(data))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line[6:].lstrip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield event, json.loads("\n".join(data))


class GatewayClient:
    # 校验网关来源并将令牌限制在直接请求中。
    def __init__(self, url: str, token: str = ""):
        try:
            parsed = urllib.parse.urlsplit(url.strip())
            port = parsed.port
        except ValueError as exc:
            raise GatewayError("网关地址格式有误") from exc
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise GatewayError("请输入网关的 HTTP(S) 地址，不含账号、参数或片段")
        loopback = parsed.hostname in {"127.0.0.1", "::1", "localhost"}
        if parsed.scheme != "https" and not (loopback and parsed.scheme == "http"):
            raise GatewayError("远程网关需要 HTTPS")
        if port == 0:
            raise GatewayError("网关端口无效")
        self.url = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "")
        )
        self.token = token.strip()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    # 向网关发送 JSON 请求，并将 HTTP 或网络错误转成界面可展示的提示。
    def _open(self, path: str, *, data: dict | None = None, method: str | None = None,
              stream: bool = False):
        headers = {"Accept": "text/event-stream" if stream else "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        body = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.url + path, data=body, headers=headers, method=method)
        try:
            return self.opener.open(request, timeout=120 if stream else 10)
        except urllib.error.HTTPError as exc:
            with exc:
                raw = exc.read(8192)
            try:
                message = json.loads(raw).get("error")
            except (ValueError, AttributeError):
                message = None
            raise GatewayError(f"HTTP {exc.code} · {message or exc.reason}") from exc
        except (OSError, urllib.error.URLError) as exc:
            raise GatewayError(f"无法连接网关 · {exc}") from exc

    # 读取一个 JSON 接口响应。
    def json(self, path: str, *, method: str | None = None, data: dict | None = None) -> dict:
        with self._open(path, method=method, data=data) as response:
            return json.load(response)

    # 用账号密码登录或申请账号，并把自动签发的令牌仅保留在当前客户端。
    def authenticate(self, name: str, password: str, *, register: bool = False) -> None:
        action = "register" if register else "login"
        result = self.json(f"/api/auth/{action}", data={"name": name, "password": password})
        self.token = result["token"]

    # 返回网关状态和会话清单，用于完成连接和填充侧栏。
    def overview(self) -> tuple[dict, list[dict]]:
        return self.json("/api/status"), self.sessions()

    # 读取当前用户的最近会话。
    def sessions(self) -> list[dict]:
        return self.json("/api/sessions?limit=100")["sessions"]

    # 读取指定会话的历史消息。
    def history(self, key: str) -> list[dict]:
        safe_key = urllib.parse.quote(key, safe="")
        return self.json(f"/api/sessions/{safe_key}/messages?limit=100&include_images=0")["messages"]

    # 删除指定会话并返回网关确认。
    def delete_session(self, key: str) -> bool:
        safe_key = urllib.parse.quote(key, safe="")
        return self.json(f"/api/sessions/{safe_key}", method="DELETE")["deleted"]

    # 将内部问题和可公开的关键词分别提交，逐条读取对话事件。
    def stream_chat(
        self,
        key: str,
        message: str,
        public_query: str = "",
        model_id: str = "default",
        channel_account_id: str = "",
        images: list[str] | None = None,
        reasoning_effort: str = "",
    ) -> Iterator[tuple[str, dict]]:
        data = {"session": key, "message": message}
        if images:
            data["images"] = images
        if public_query:
            data["public_query"] = public_query
        if model_id != "default":
            data["model_id"] = model_id
        if reasoning_effort:
            data["reasoning_effort"] = reasoning_effort
        if channel_account_id:
            data["channel_account_id"] = channel_account_id
        with self._open("/api/chat/stream", data=data, stream=True) as response:
            yield from read_events(response)
