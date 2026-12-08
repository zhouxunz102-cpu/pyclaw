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
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .. import __version__
from ..agent.types import Event
from ..runtime import Runtime
from .webchat import webchat_page

logger = logging.getLogger("pyclaw.gateway")

MAX_BODY_BYTES = 4 * 1024 * 1024


class GatewayServer:
    """Gateway 的启动/停止封装。"""

    def __init__(self, runtime: Runtime, host: str | None = None, port: int | None = None):
        self.runtime = runtime
        self.config = runtime.config
        self.host = host or str(self.config.get("gateway.host", "127.0.0.1"))
        self.port = int(port if port is not None else self.config.get("gateway.port", 18789))
        self.token = str(self.config.get("gateway.token") or "")
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._shutdown = threading.Event()

    # -- 生命周期 -----------------------------------------------------------

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        suffix = f"?token={self.token}" if self.token else ""
        return f"http://{host}:{self._actual_port}{suffix}"

    @property
    def _actual_port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.port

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

    def _serve(self) -> None:
        assert self._httpd is not None
        try:
            self._httpd.serve_forever(poll_interval=0.5)
        except Exception:  # noqa: BLE001
            logger.exception("Gateway 异常退出")

    def stop(self) -> None:
        self._shutdown.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)


def _make_handler(gateway: GatewayServer):
    """为每个 Gateway 生成 handler 类（把 gateway 作为闭包变量）。"""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"PyClaw/{__version__}"

        # -- 日志：默认太吵，降到 debug ---------------------------------
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
            logger.debug("%s - %s", self.address_string(), fmt % args)

        # -- HTTP 方法入口 ----------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._send_status(HTTPStatus.NO_CONTENT)

        # -- 分发 -------------------------------------------------------
        def _dispatch(self, method: str) -> None:
            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            segments = [urllib.parse.unquote(s) for s in parsed.path.split("/") if s]

            if not self._authorized(query):
                self._json({"error": "未授权：缺少或错误的 token"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                self._route(method, segments, query)
            except BrokenPipeError:
                logger.debug("客户端提前断开")
            except Exception as exc:  # noqa: BLE001 - 任何异常都要变成 500，而不是断连接
                logger.exception("处理请求失败：%s %s", method, self.path)
                try:
                    self._json({"error": f"{type(exc).__name__}: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
                except OSError:
                    pass

        def _route(self, method: str, segments: list[str], query: dict) -> None:
            rt = gateway.runtime
            path = "/" + "/".join(segments)

            # 静态页面
            if method == "GET" and path == "/":
                self._html(webchat_page())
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
                self._json(rt.status())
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

            self._json({"error": f"没有这个接口：{method} {path}"}, HTTPStatus.NOT_FOUND)

        # -- 对话实现 ---------------------------------------------------

        def _chat_params(self) -> tuple[str, str] | None:
            try:
                payload = self._read_json()
            except ValueError as exc:
                self._json({"error": f"请求体不是合法 JSON：{exc}"}, HTTPStatus.BAD_REQUEST)
                return None
            text = str(payload.get("message") or "").strip()
            session = str(payload.get("session") or gateway.runtime.default_session)
            if not text:
                self._json({"error": "message 不能为空"}, HTTPStatus.BAD_REQUEST)
                return None
            if len(text) > 20000:
                self._json({"error": "消息过长（>20000 字符）"}, HTTPStatus.BAD_REQUEST)
                return None
            return session, text

        def _chat_sync(self) -> None:
            params = self._chat_params()
            if params is None:
                return
            session, text = params
            result = gateway.runtime.chat(
                text,
                session_key=session,
                channel="webchat",
                stream=False,
                unattended=True,
            )
            self._json(
                {
                    "session": session,
                    "reply": result.reply,
                    "error": result.error,
                    "steps": result.steps,
                    "tool_calls": result.tool_calls,
                    "duration_sec": result.duration_sec,
                }
            )

        def _chat_stream(self) -> None:
            params = self._chat_params()
            if params is None:
                return
            session, text = params
            self._sse_headers()
            abort = threading.Event()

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
                result = gateway.runtime.chat(
                    text,
                    session_key=session,
                    channel="webchat",
                    on_event=emit,
                    abort=abort,
                    stream=True,
                    unattended=True,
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

        def _event_stream(self) -> None:
            """全局事件 SSE：适合做「活动日志」面板。"""
            self._sse_headers()
            bus = gateway.runtime.bus
            q: queue.Queue[Event] = queue.Queue(maxsize=500)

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

        def _cors_headers(self) -> None:
            origin = str(gateway.config.get("gateway.cors_origin") or "")
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

        def _send_status(self, status: HTTPStatus | int) -> None:
            self.send_response(int(status))
            self._cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _json(self, data: Any, status: HTTPStatus | int = HTTPStatus.OK) -> None:
            body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)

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

        def _sse_headers(self) -> None:
            self.send_response(int(HTTPStatus.OK))
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self._cors_headers()
            self.end_headers()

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
