"""Gateway：用标准库 http.server 实现的本地 HTTP 控制面。

它是 OpenClaw Gateway 的极简版——不追求高性能，只追求「看得懂、跑得起来、够安全」：

    GET  /                      WebChat 单页
    GET  /health                健康检查
    GET  /api/status            运行时状态（模型/安全/会话/技能/事件计数）
    GET  /api/sessions          会话列表
    GET  /api/sessions/<key>/messages   会话历史
    GET  /api/tools             工具清单
    GET  /api/skills            技能清单
    GET  /api/cron              定时任务
    GET  /api/approvals         待审批请求
    GET  /api/events            SSE 实时事件流（全局）
    POST /api/chat              同步对话（一次性返回）
    POST /api/chat/stream       SSE 流式对话（WebChat 用）
    POST /api/sessions          新建会话
    POST /api/approvals/<id>    批准/拒绝
    DELETE /api/sessions/<key>  删除会话

安全模型：
    1. 默认只 bind 127.0.0.1（不给局域网开门）；
    2. 配置了 token 时，所有请求都要带 `Authorization: Bearer <token>`
       或 `?token=`（SSE 只能走 query，因为 EventSource 不能加 header）；
    3. 没配 token 且从非本机访问 → 一律拒绝；
    4. 不返回任何密钥、不开启任意 CORS。

并发模型：`ThreadingHTTPServer` —— 每个请求一个线程。
    优点：模型调用/工具执行是阻塞 IO，一请求一线程最简单、调试最直观。
    缺点：并发很高时会创建很多线程。生产化改造见 docs/08-roadmap.md。
"""

from __future__ import annotations

import hmac
import json
import logging
import queue
import sqlite3
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .. import __version__
from ..agent.types import Event
from ..channels.telegram import TelegramError
from ..runtime import Runtime
from ..security.access import required_text
from .channel_providers import ChannelError
from .channel_readers import READ_CHANNELS
from .channel_tools import build_read_tools
from .integrations import Integrations
from .managed import ManagedGateway
from .public_search import search_context


def _apply_public_query(config, text: str, public_query: str) -> tuple[str, str, list, str]:
    """只用单独提交的公开关键词检索，向对话返回来源与摘要。"""
    if not public_query:
        return text, "", [], ""
    context, sources, search_error = search_context(public_query, config)
    return text, context, sources, search_error
from ..features import team_enabled, webchat_enabled
from .landing import API_LANDING_HTML

logger = logging.getLogger("pyclaw.gateway")

MAX_BODY_BYTES = 4 * 1024 * 1024


class GatewayServer:
    """Gateway 的启动/停止封装。"""

    # 保存网关配置并初始化 HTTP 服务状态。
    def __init__(self, runtime: Runtime, host: str | None = None, port: int | None = None):
        self.runtime = runtime
        self.config = runtime.config
        self.host = host or str(self.config.get("gateway.host", "127.0.0.1"))
        self.port = int(port if port is not None else self.config.get("gateway.port", 18789))
        self.token = str(self.config.get("gateway.token") or "")
        use_team = team_enabled(self.config) and bool(self.config.get("gateway.managed_access"))
        if self.config.get("gateway.managed_access") and not team_enabled(self.config):
            logger.warning("gateway.managed_access 已忽略：features.team 未启用")
        self.managed = ManagedGateway(self.config, runtime.models) if use_team else None
        self.integrations = Integrations(runtime)
        self._auth_lock = threading.Lock()
        self._auth_slots = threading.BoundedSemaphore(4)
        self._auth_attempts: dict[str, int] = {}
        self._auth_minute = -1
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._shutdown = threading.Event()

    # -- 生命周期 -----------------------------------------------------------

    # 返回网关的访问地址。
    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        suffix = f"?token={self.token}" if self.token and not self.managed else ""
        return f"http://{host}:{self._actual_port}{suffix}"

    # 获取 HTTP 服务实际监听的端口。
    @property
    def _actual_port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.port

    # 启动当前组件的后台服务。
    def start(self, block: bool = True) -> "GatewayServer":
        handler = _make_handler(self)
        try:
            self._httpd = ThreadingHTTPServer((self.host, self.port), handler)
        except OSError as exc:
            raise SystemExit(
                f"无法监听 {self.host}:{self.port}：{exc}\n"
                "可能端口被占用。用 `--port 18790` 换一个，或先关掉占用进程。"
            ) from exc
        self._httpd.daemon_threads = True
        logger.info("Gateway 监听 http://%s:%s", self.host, self._actual_port)
        if block:
            try:
                self._httpd.serve_forever(poll_interval=0.5)
            except KeyboardInterrupt:
                logger.info("收到中断，关闭 Gateway")
            finally:
                self.stop()
        else:
            self._thread = threading.Thread(target=self._serve, name="pyclaw-gateway", daemon=True)
            self._thread.start()
        return self

    # 运行网关的 HTTP 服务循环。
    def _serve(self) -> None:
        assert self._httpd is not None
        try:
            self._httpd.serve_forever(poll_interval=0.5)
        except Exception:  # noqa: BLE001
            logger.exception("Gateway 异常退出")

    # 停止当前组件的后台工作。
    def stop(self) -> None:
        self._shutdown.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self.integrations.close()


# 为每个 Gateway 生成 handler 类（把 gateway 作为闭包变量）。
def _make_handler(gateway: GatewayServer):
    """为每个 Gateway 生成 handler 类（把 gateway 作为闭包变量）。"""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"PyClaw/{__version__}"

        # -- 日志：默认太吵，降到 debug ---------------------------------
        # 处理 HTTP 请求日志。
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
            logger.debug("%s - %s", self.address_string(), fmt % args)

        # -- HTTP 方法入口 ----------------------------------------------
        # 处理 HTTP GET 请求。
        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        # 处理 HTTP POST 请求。
        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        # 处理 HTTP DELETE 请求。
        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

        # 处理 HTTP OPTIONS 预检请求。
        def do_OPTIONS(self) -> None:  # noqa: N802
            self._send_status(HTTPStatus.NO_CONTENT)

        # -- 分发 -------------------------------------------------------
        # 解析请求并交给路由处理。
        def _dispatch(self, method: str) -> None:
            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            segments = [urllib.parse.unquote(s) for s in parsed.path.split("/") if s]

            self.runtime = gateway.runtime
            if gateway.managed:
                if method == "GET" and not segments:
                    if webchat_enabled(gateway.runtime.config):
                        from .webchat import webchat_page

                        self._html(webchat_page().replace("<body>", '<body data-managed-access="true">'))
                    else:
                        self._html(API_LANDING_HTML)
                    return
                if method == "GET" and segments == ["favicon.ico"]:
                    self._send_status(HTTPStatus.NO_CONTENT)
                    return
                if method == "POST" and segments in (["api", "auth", "register"], ["api", "auth", "login"]):
                    self._account_auth(segments[-1])
                    return
                header = self.headers.get("Authorization", "")
                self.actor = gateway.managed.store.authenticate(
                    header[7:].strip() if header.lower().startswith("bearer ") else ""
                )
                authorized = self.actor is not None
            else:
                authorized = self._authorized(query)
            if not authorized:
                self._json({"error": "未授权：缺少或错误的 token"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                if gateway.managed:
                    self._route_managed(method, segments, query)
                    return
                self._route(method, segments, query)
            except BrokenPipeError:
                logger.debug("客户端提前断开")
            except Exception as exc:  # noqa: BLE001 - 任何异常都要变成 500，而不是断连接
                logger.exception("处理请求失败：%s %s", method, self.path)
                try:
                    error = "请求处理失败" if gateway.managed else f"{type(exc).__name__}: {exc}"
                    self._json({"error": error}, HTTPStatus.INTERNAL_SERVER_ERROR)
                except OSError:
                    pass

        # 安全接收账号密码，限制并行密码计算后返回新令牌。
        def _account_auth(self, action: str) -> None:
            minute = int(time.monotonic() // 60)
            peer = self.client_address[0]
            with gateway._auth_lock:
                if minute != gateway._auth_minute:
                    gateway._auth_minute = minute
                    gateway._auth_attempts.clear()
                attempts = gateway._auth_attempts.get(peer, 0)
                if attempts < 30:
                    gateway._auth_attempts[peer] = attempts + 1
            if attempts >= 30 or not gateway._auth_slots.acquire(blocking=False):
                self.close_connection = True
                self._json({"error": "请求过于频繁，请稍后重试"}, HTTPStatus.TOO_MANY_REQUESTS)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= 8192:
                    self.close_connection = True
                    raise ValueError("认证请求体大小无效")
                data = self._read_json()
                store = gateway.managed.store
                if action == "register":
                    self._json(store.register(data), HTTPStatus.CREATED)
                else:
                    self._json(store.login(data))
            except PermissionError:
                self._json({"error": "账号或密码不正确"}, HTTPStatus.UNAUTHORIZED)
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except sqlite3.IntegrityError:
                self._json({"error": "该账号名称不可用"}, HTTPStatus.CONFLICT)
            finally:
                gateway._auth_slots.release()

        # 路由多用户请求并将对话绑定到当前用户的独立运行时。
        def _route_managed(self, method: str, segments: list[str], query: dict) -> None:
            store = gateway.managed.store
            actor = self.actor["id"]
            path = tuple(segments)
            try:
                if path[:3] == ("api", "integrations", "accounts") and method == "POST":
                    self._channel_account_action(segments[3:])
                    return
                if path == ("api", "me") and method == "GET":
                    self._json({key: self.actor[key] for key in ("id", "name", "admin")})
                    return
                if path[:2] == ("api", "admin") and len(path) == 3:
                    collection = path[2]
                    if method == "GET" and collection in {"users", "departments", "members", "tokens"}:
                        self._json({"items": store.directory(actor, collection)})
                        return
                    if method == "POST" and collection in {
                        "users", "departments", "members", "tokens", "revoke_token", "user_status",
                    }:
                        self._json(store.administer(actor, collection, self._read_json()))
                        return
                if path[:2] == ("api", "resources"):
                    if len(path) == 2 and method == "POST":
                        self._json(store.create(actor, self._read_json()), HTTPStatus.CREATED)
                        return
                    if len(path) == 2 and method == "GET":
                        search = (query.get("q") or [""])[0]
                        rows = store.find(actor, query=search, searchable=bool(search))
                        self._json({"items": rows})
                        return
                    if len(path) == 3 and method == "GET":
                        self._json(store.read(actor, path[2]))
                        return
                    if len(path) == 3 and method == "POST":
                        self._json(store.update(actor, path[2], self._read_json()))
                        return
                    if len(path) == 4 and path[3] == "permissions" and method == "GET":
                        self._json({"items": store.permissions(actor, path[2])})
                        return
                    if len(path) == 4 and path[3] == "permissions" and method == "POST":
                        self._json(store.grant(actor, path[2], self._read_json()))
                        return
                    if len(path) == 4 and path[3] == "export" and method == "GET":
                        self._json({"items": store.find(actor, parent_id=path[2], export=True)})
                        return
                if (
                    path[:2] == ("api", "sessions")
                    or path in {("api", "chat"), ("api", "chat", "stream"), ("api", "status"),
                                ("api", "tools"), ("api", "models"), ("api", "model-usage"),
                                ("api", "models", "connect"), ("api", "models", "priority"),
                                ("api", "models", "disconnect"), ("api", "models", "key"),
                                ("api", "integrations"), ("health",), ("api", "version")}
                ):
                    self.runtime = gateway.managed.runtime_for(self.actor)
                    self._route(method, segments, query)
                    return
            except LookupError as exc:
                self._json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
                return
            except PermissionError as exc:
                self._json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
                return
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            except sqlite3.IntegrityError:
                self._json({"error": "名称重复或引用的记录不存在"}, HTTPStatus.CONFLICT)
                return
            self._json({"error": "没有这个接口"}, HTTPStatus.NOT_FOUND)

        # 根据 HTTP 方法和路径选择处理程序。
        def _route(self, method: str, segments: list[str], query: dict) -> None:
            rt = self.runtime
            path = "/" + "/".join(segments)

            # 静态页面
            if method == "GET" and path == "/":
                if webchat_enabled(rt.config):
                    from .webchat import webchat_page

                    self._html(webchat_page())
                else:
                    self._html(API_LANDING_HTML)
                return
            if method == "GET" and path == "/build":
                if webchat_enabled(rt.config):
                    from .build_shell import build_shell_page

                    self._html(build_shell_page())
                else:
                    self._json({"error": "WebChat 未启用"}, HTTPStatus.NOT_FOUND)
                return
            if method == "GET" and path == "/favicon.ico":
                self._send_status(HTTPStatus.NO_CONTENT)
                return

            # 健康检查
            if method == "GET" and path == "/health":
                self._json({"ok": True, "version": __version__})
                return

            if method == "GET" and path == "/api/version":
                self._json({"version": __version__})
                return

            if method == "GET" and path == "/api/status":
                self._json({**rt.status(), "managed_access": bool(gateway.managed)})
                return

            if method == "GET" and path == "/api/models":
                self._json(self._model_payload(rt))
                return

            if method == "POST" and path in {"/api/models/connect", "/api/models/priority", "/api/models/disconnect", "/api/models/key"}:
                try:
                    self._require_model_admin()
                    data = self._read_json()
                    if path.endswith("/connect"):
                        payload = rt.models.connect(data)
                    elif path.endswith("/priority"):
                        payload = rt.models.set_priority(data)
                    elif path.endswith("/key"):
                        payload = rt.models.rotate_key(data.get("id"), data.get("api_key"))
                    else:
                        identifier = data.get("id")
                        if not isinstance(identifier, str):
                            raise ValueError("请指定要移除的模型")
                        payload = rt.models.disconnect(identifier)
                except PermissionError as exc:
                    self._json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
                    return
                except ValueError as exc:
                    self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                self._json(self._model_payload(rt, payload))
                return

            if method == "GET" and path == "/api/model-usage":
                days = (query.get("days") or ["30"])[0]
                if days not in {"0", "7", "30"}:
                    self._json({"error": "days 可选 0、7 或 30"}, HTTPStatus.BAD_REQUEST)
                    return
                self._json({"items": rt.model_usage.summary(int(days))})
                return

            if method == "GET" and path == "/api/integrations":
                self._json(gateway.integrations.catalog(
                    can_manage=not gateway.managed or bool(self.actor["admin"]),
                    owner=self.actor["id"] if gateway.managed else "local",
                ))
                return

            if method == "POST" and segments[:3] == ["api", "integrations", "accounts"]:
                self._channel_account_action(segments[3:])
                return

            if method == "POST" and path in (
                "/api/integrations/telegram/connect", "/api/integrations/telegram/send",
                "/api/integrations/telegram/disconnect",
            ):
                self._telegram_action(segments[-1])
                return

            if method == "GET" and path == "/api/tools":
                self._json({"tools": rt.registry.describe()})
                return

            if method == "GET" and path == "/api/skills":
                self._json({"skills": rt.skills.list(), "errors": rt.skills.errors})
                return

            if method == "GET" and path == "/api/cron":
                self._json({"jobs": rt.cron.list(), "running": rt.cron.running})
                return

            if method == "GET" and path == "/api/approvals":
                self._json({"pending": rt.approvals.pending()})
                return

            if method == "GET" and path == "/api/config":
                self._json(self._redacted_config())
                return

            if method == "GET" and path == "/api/sessions":
                limit = int((query.get("limit") or ["50"])[0])
                self._json({"sessions": rt.sessions.list_sessions(limit=max(1, min(200, limit)))})
                return

            if method == "POST" and path == "/api/sessions":
                payload = self._read_json()
                key = str(payload.get("session") or "").strip()
                if not key:
                    self._json({"error": "session 不能为空"}, HTTPStatus.BAD_REQUEST)
                    return
                session = rt.sessions.ensure_session(
                    key,
                    agent_id=rt.config.agent_id,
                    channel=str(payload.get("channel") or "webchat"),
                    title=str(payload.get("title") or ""),
                )
                self._json({"session": session})
                return

            # /api/sessions/<key>  和 /api/sessions/<key>/messages
            if segments[:2] == ["api", "sessions"] and len(segments) >= 3:
                key = segments[2]
                if method == "DELETE" and len(segments) == 3:
                    self._json({"deleted": rt.sessions.delete_session(key)})
                    return
                if method == "GET" and len(segments) == 4 and segments[3] == "messages":
                    limit = int((query.get("limit") or ["100"])[0])
                    messages = rt.sessions.load_messages(key, limit=max(1, min(500, limit)))
                    session = rt.sessions.get_session(key)
                    if query.get("include_images") == ["0"]:
                        for message in messages:
                            images = message.meta.pop("images", None)
                            if isinstance(images, list) and images:
                                message.meta["image_count"] = len(images)
                    self._json(
                        {
                            "session": session,
                            "messages": [m.to_dict() for m in messages],
                        }
                    )
                    return

            # 审批
            if method == "POST" and segments[:2] == ["api", "approvals"] and len(segments) == 3:
                payload = self._read_json()
                approved = bool(payload.get("approve"))
                ok = rt.approvals.resolve(segments[2], approved, by="api")
                self._json({"ok": ok, "approved": approved})
                return

            # 对话
            if method == "POST" and path == "/api/chat":
                self._chat_sync()
                return
            if method == "POST" and path == "/api/chat/stream":
                self._chat_stream()
                return

            # 全局事件流
            if method == "GET" and path == "/api/events":
                self._event_stream()
                return

            from ..features import enabled_modules, load_builtin_modules

            load_builtin_modules()
            for module in enabled_modules(gateway.runtime.config):
                dispatch = module.dispatch_http
                if dispatch and dispatch(gateway, self, method, path, segments, query):
                    return

            self._json({"error": f"没有这个接口：{method} {path}"}, HTTPStatus.NOT_FOUND)

        # -- 对话实现 ---------------------------------------------------

        # 处理个人模式下明确发起的 Telegram 连接或发送操作。
        def _telegram_action(self, action: str) -> None:
            try:
                # 先消费请求体，避免 Windows 关闭未读取数据的连接时重置响应。
                data = self._read_json()
                if action == "disconnect":
                    gateway.integrations.close()
                    self._json({"ok": True})
                    return
                if action == "connect":
                    self._json(gateway.integrations.connect_telegram(data.get("token"), data.get("peers")))
                else:
                    gateway.integrations.send_telegram(data.get("peer"), data.get("message"))
                    self._json({"ok": True})
            except PermissionError as exc:
                self._json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except (TelegramError, OSError):
                self._json({"error": "Telegram 拒绝请求或连接不可达"}, HTTPStatus.BAD_GATEWAY)

        # 处理桌面发起的绑定、验证、发送和解除绑定操作。
        def _channel_account_action(self, parts: list[str]) -> None:
            store = gateway.integrations.accounts
            owner = self.actor["id"] if gateway.managed else "local"
            manager = not gateway.managed or bool(self.actor["admin"])
            try:
                data = self._read_json()
                if not parts:
                    channel = required_text(data, "channel")
                    if not manager and channel not in READ_CHANNELS:
                        raise PermissionError("普通成员只能绑定本人用于只读检索的账号")
                    oauth = data.get("oauth")
                    account = store.connect_gmail_oauth(oauth, owner=owner) if (
                        channel == "gmail" and oauth is not None
                    ) else store.connect(channel, data.get("credentials"), owner=owner)
                    self._json(account, HTTPStatus.CREATED)
                    return
                if len(parts) != 2 or parts[1] not in {"verify", "send", "disconnect"}:
                    raise LookupError("渠道操作不存在")
                identifier, action = parts
                if action == "send" and not manager:
                    raise PermissionError("普通成员无渠道发送权限")
                account_owner = store.get(identifier, owner, legacy=manager)["owner"]
                if action == "verify":
                    self._json(store.check(identifier, owner=account_owner))
                    return
                if action == "send":
                    store.send(identifier, data.get("target"), data.get("message"), owner=account_owner)
                else:
                    store.disconnect(identifier, owner=account_owner)
                self._json({"ok": True})
            except LookupError as exc:
                self._json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
            except PermissionError as exc:
                self._json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except ChannelError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)

        # 解析并检查对话请求参数。
        def _chat_params(self):
            try:
                payload = self._read_json()
            except ValueError as exc:
                self._json({"error": f"请求体不是合法 JSON：{exc}"}, HTTPStatus.BAD_REQUEST)
                return None
            text = str(payload.get("message") or "").strip()
            images: list[str] = []
            for raw in payload.get("images") or []:
                if (
                    isinstance(raw, str)
                    and raw.startswith("data:image/")
                    and len(raw) <= 8_000_000
                ):
                    images.append(raw)
            if len(images) > 4:
                self._json({"error": "单次最多 4 张图片"}, HTTPStatus.BAD_REQUEST)
                return None
            session = str(payload.get("session") or self.runtime.default_session)
            if not text and not images:
                self._json({"error": "message 不能为空"}, HTTPStatus.BAD_REQUEST)
                return None
            if len(text) > 20000:
                self._json({"error": "消息过长（>20000 字符）"}, HTTPStatus.BAD_REQUEST)
                return None
            public_query = payload.get("public_query", "")
            if not isinstance(public_query, str) or len(public_query) > 500:
                self._json({"error": "public_query 必须是最多 500 字符的文本"}, HTTPStatus.BAD_REQUEST)
                return None
            model_id = payload.get("model_id", "default")
            try:
                if not isinstance(model_id, str):
                    raise ValueError("model_id 必须是模型清单中的 ID")
                self.runtime.models.get(model_id)
                route_text = text if text else "[图片]"
                if images:
                    route_text += "\n[data:image attached]"
                model_id = self.runtime.models.resolve_for_message(model_id, route_text)
                effort = payload.get("reasoning_effort", "")
                self.runtime.models.validate_reasoning(model_id, effort)
                account = payload.get("channel_account_id", "")
                if not isinstance(account, str) or len(account) > 100:
                    raise ValueError("channel_account_id 格式无效")
                tools = None
                if account:
                    owner = self.actor["id"] if gateway.managed else "local"
                    tools = build_read_tools(gateway.integrations.accounts, owner, account)
            except LookupError as exc:
                self._json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
                return None
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return None
            return (
                session, text, public_query.strip(),
                model_id, tools, images, effort,
            )

        # 同步执行对话并返回 JSON。
        def _chat_sync(self) -> None:
            params = self._chat_params()
            if params is None:
                return
            session, text, public_query, model_id, tools, images, effort = params
            text, context, sources, search_error = _apply_public_query(
                self.runtime.config, text, public_query,
            )
            result = self.runtime.chat(
                text,
                session_key=session,
                channel="webchat",
                stream=False,
                unattended=True,
                request_context=context,
                request_sources=sources if public_query else None,
                model_id=model_id,
                reasoning_effort=effort,
                read_tools=tools,
                images=images,
            )
            self._json(
                {
                    "session": session,
                    "reply": result.reply,
                    "error": result.error,
                    "steps": result.steps,
                    "tool_calls": result.tool_calls,
                    "duration_sec": result.duration_sec,
                    **({"public_search": {"sources": sources, "error": search_error}}
                       if public_query else {}),
                }
            )

        # 执行对话并通过 SSE 推送事件。
        def _chat_stream(self) -> None:
            params = self._chat_params()
            if params is None:
                return
            session, text, public_query, model_id, tools, images, effort = params
            self._sse_headers()
            abort = threading.Event()

            # 将单个对话事件写入 SSE 响应流。
            def emit(event: Event) -> None:
                if abort.is_set():
                    return
                try:
                    self.wfile.write(event.to_sse().encode("utf-8"))
                    self.wfile.flush()
                except (OSError, ValueError):
                    # 客户端关了页面：通知 agent 中断，省下后面的 token
                    abort.set()

            emit(Event("stream.open", {"session": session, "version": __version__}))
            try:
                text, context, sources, search_error = _apply_public_query(
                    self.runtime.config, text, public_query,
                )
                if public_query:
                    emit(Event("public.search", {"sources": sources, "error": search_error}))
                result = self.runtime.chat(
                    text,
                    session_key=session,
                    channel="webchat",
                    on_event=emit,
                    abort=abort,
                    stream=True,
                    unattended=True,
                    request_context=context,
                    request_sources=sources if public_query else None,
                    model_id=model_id,
                    reasoning_effort=effort,
                    read_tools=tools,
                    images=images,
                )
                emit(
                    Event(
                        "done",
                        {
                            "session": session,
                            "reply": result.reply,
                            "error": result.error,
                            "aborted": result.aborted,
                            "steps": result.steps,
                            "tool_calls": result.tool_calls,
                            "duration_sec": result.duration_sec,
                            "input_tokens": result.input_tokens,
                            "output_tokens": result.output_tokens,
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("流式对话失败")
                emit(Event("error", {"message": f"{type(exc).__name__}: {exc}"}))
            finally:
                self.close_connection = True

        # 全局事件 SSE：适合做「活动日志」面板。
        def _event_stream(self) -> None:
            """全局事件 SSE：适合做「活动日志」面板。"""
            self._sse_headers()
            bus = gateway.runtime.bus
            q: queue.Queue[Event] = queue.Queue(maxsize=500)

            # 将当前对话的运行事件转发到 SSE 流。
            def on_event(event: Event) -> None:
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass  # 客户端跟不上就丢，绝不阻塞 agent

            unsubscribe = bus.on("*", on_event)
            try:
                for item in bus.history(20):
                    self.wfile.write(
                        Event(item["type"], item["data"]).to_sse().encode("utf-8")
                    )
                self.wfile.flush()
                while not gateway._shutdown.is_set():
                    try:
                        event = q.get(timeout=15)
                        self.wfile.write(event.to_sse().encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (OSError, ValueError):
                pass
            finally:
                unsubscribe()
                self.close_connection = True

        # -- 工具方法 ---------------------------------------------------

        # 验证网关请求的令牌或本机访问权限。
        def _authorized(self, query: dict) -> bool:
            token = gateway.token
            if not token:
                client = self.client_address[0] if self.client_address else ""
                return client in ("127.0.0.1", "::1", "localhost")
            supplied = ""
            header = self.headers.get("Authorization") or ""
            if header.lower().startswith("bearer "):
                supplied = header[7:].strip()
            if not supplied:
                supplied = (query.get("token") or [""])[0]
            return bool(supplied) and hmac.compare_digest(supplied, token)

        # 个人模式可以管理模型；多用户模式只允许管理员接入和改优先模型。
        def _require_model_admin(self) -> None:
            if gateway.managed and not self.actor["admin"]:
                raise PermissionError("只有管理员可以接入模型或修改优先模型")

        def _model_payload(self, runtime, payload: dict | None = None) -> dict:
            body = payload or runtime.models.snapshot()
            body["can_manage"] = not gateway.managed or bool(self.actor["admin"])
            if not body["can_manage"]:
                for item in body["models"]:
                    item.pop("base_url", None)
            return body

        # 解析请求体中的 JSON 数据。
        def _read_json(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ValueError("Content-Length 不合法")
            if length > MAX_BODY_BYTES:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length) if length else b"{}"
            if not raw.strip():
                return {}
            data = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(data, dict):
                raise ValueError("请求体必须是 JSON 对象")
            return data

        # 设置跨域相关的 HTTP 响应头。
        def _cors_headers(self) -> None:
            origin = str(gateway.config.get("gateway.cors_origin") or "")
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

        # 发送指定状态码的 HTTP 响应。
        def _send_status(self, status: HTTPStatus | int) -> None:
            self.send_response(int(status))
            self._cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        # 写入 JSON 响应。
        def _json(self, data: Any, status: HTTPStatus | int = HTTPStatus.OK) -> None:
            body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)

        # 写入 HTML 响应。
        def _html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(int(HTTPStatus.OK))
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            # 禁止被别的站点用 iframe 嵌入（简单点击劫持防护）
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)

        # 写入 SSE 响应头。
        def _sse_headers(self) -> None:
            self.send_response(int(HTTPStatus.OK))
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self._cors_headers()
            self.end_headers()

        # 只暴露不会泄密的配置项。
        def _redacted_config(self) -> dict[str, Any]:
            """只暴露不会泄密的配置项。"""
            cfg = gateway.runtime.config
            spec = cfg.provider_spec()
            return {
                "agent": {
                    "id": cfg.agent_id,
                    "name": cfg.agent_name,
                    "provider": cfg.provider_name,
                    "model": cfg.model,
                    "max_steps": cfg.get("agent.max_steps"),
                },
                "provider": {
                    "type": spec.get("type"),
                    "base_url": spec.get("base_url"),
                    "api_key_set": bool(cfg.resolve_api_key(spec)),
                },
                "gateway": {"host": cfg.get("gateway.host"), "port": cfg.get("gateway.port")},
                "security": cfg.get("security.mode"),
                "workspace": str(cfg.workspace),
            }

    return Handler
