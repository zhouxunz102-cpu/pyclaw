"""命令行入口：`python -m pyclaw <command>`。

命令一览：
    onboard    初始化工作区、人格文件、配置文件
    chat       交互式终端对话（支持流式、工具展示、审批）
    ask        一次性提问
    run        启动 Gateway + WebChat（可选 Telegram、cron）
    sessions   列出会话
    history    查看某个会话的记录
    tools      列出工具
    skills     列出技能
    cron       list / add / rm / run / pause / resume
    memory     list / add / search / import
    doctor     自检（配置、路径、SQLite、端口、可选联网）
    version    版本号

设计约定：
    - 所有命令共享 `--home / --config / --provider / --model / -v`；
    - 退出码：0 成功，1 运行错误，2 参数错误，130 用户中断；
    - 交互模式下 exec 会真的问你要不要批准（y/N）；
    - 非交互（管道、CI）时审批一律拒绝，避免脚本里意外执行危险命令。
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import socket
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from . import __version__
from .agent.session import make_session_key
from .bootstrap import initialize
from .config import Config, new_gateway_token
from .gateway.server import GatewayServer
from .security.access import AccessStore, required_text
from .runtime import Runtime

# ---------------------------------------------------------------------------
# 小工具：颜色 / 输出
# ---------------------------------------------------------------------------

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


# 给文本应用终端颜色或样式。
def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


# 将终端文本设为粗体。
def bold(text: str) -> str:
    return _c(text, "1")


# 降低终端文本亮度。
def dim(text: str) -> str:
    return _c(text, "2")


# 将终端文本设为绿色。
def green(text: str) -> str:
    return _c(text, "32")


# 将终端文本设为黄色。
def yellow(text: str) -> str:
    return _c(text, "33")


# 将终端文本设为红色。
def red(text: str) -> str:
    return _c(text, "31")


# 按键值对输出对齐的终端信息。
def _kv(pairs: list[tuple[str, str]], indent: str = "  ") -> None:
    width = max((len(k) for k, _ in pairs), default=0) + 2
    for key, value in pairs:
        print(f"{indent}{dim(key.ljust(width))}{value}")


# Windows 控制台默认可能是 GBK，输出中文/符号会炸；统一切到 UTF-8。
def _configure_stdio() -> None:
    """Windows 控制台默认可能是 GBK，输出中文/符号会炸；统一切到 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


# 控制台只显示警告，文件里全量记录。
def setup_logging(verbose: bool = False, log_file: str | Path | None = None) -> None:
    """控制台只显示警告，文件里全量记录。

    这样 `pyclaw chat` 不会满屏 INFO，但出问题时又能去 `<home>/logs/pyclaw.log`
    翻完整日志——可观测性和可读性各归各位。
    """
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    console.setFormatter(logging.Formatter("%(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(console)

    if log_file:
        try:
            path = Path(log_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(path, encoding="utf-8")
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
            )
            root.addHandler(file_handler)
        except OSError:
            pass  # 日志写不了不影响主功能
    logging.getLogger("urllib3").setLevel(logging.WARNING)


# 加载配置并应用命令行覆盖项。
def load_config(args: argparse.Namespace) -> Config:
    overrides: dict[str, Any] = {}
    if getattr(args, "provider", None):
        overrides.setdefault("agent", {})["provider"] = args.provider
    if getattr(args, "model", None):
        overrides.setdefault("agent", {})["model"] = args.model
    return Config.load(
        home=getattr(args, "home", None),
        config_file=getattr(args, "config", None),
        overrides=overrides or None,
    )


# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------


# 全局参数的父解析器。
def _common_parent(suppress_defaults: bool = False) -> argparse.ArgumentParser:
    """全局参数的父解析器。

    嵌套子命令（`cron add` / `memory search`）需要再挂一次 `--home` 等参数，
    否则 `pyclaw cron list --home X` 会报「unrecognized arguments」。
    但父级和子级都设默认值会互相覆盖，所以子级用 SUPPRESS：
    只有显式传入时才写入 namespace，从而同时支持
    `pyclaw cron --home X list` 与 `pyclaw cron list --home X` 两种写法。
    """
    default = argparse.SUPPRESS if suppress_defaults else None
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--home", default=default, help="数据目录（默认 ~/.pyclaw，或 PYCLAW_HOME）")
    common.add_argument("--config", default=default, help="配置文件路径（默认 <home>/config.json）")
    common.add_argument(
        "--provider", default=default, help="临时覆盖 provider（mock/deepseek/openai/ollama）"
    )
    common.add_argument("--model", default=default, help="临时覆盖模型名")
    common.add_argument(
        "-v", "--verbose", action="store_true",
        default=(argparse.SUPPRESS if suppress_defaults else False),
        help="输出调试日志",
    )
    return common


# 构建命令行参数及子命令解析器。
def build_parser() -> argparse.ArgumentParser:
    common = _common_parent()
    nested = _common_parent(suppress_defaults=True)

    parser = argparse.ArgumentParser(
        prog="pyclaw",
        description="PyClaw —— 本地优先的个人 AI 助手（Python 教学实现）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "典型用法：\n"
            "  pyclaw onboard --home .pyclaw        # 初始化\n"
            "  pyclaw chat  --home .pyclaw          # 终端聊天（默认 mock 模型）\n"
            "  pyclaw run   --home .pyclaw          # 打开网页版\n"
            "  pyclaw doctor --home .pyclaw         # 自检\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"pyclaw {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("onboard", parents=[common], help="初始化工作区与配置")
    p.add_argument("--force", action="store_true", help="覆盖已有配置文件（危险）")

    p = sub.add_parser("chat", parents=[common], help="交互式终端对话")
    p.add_argument("-s", "--session", help="会话名（默认 main）")
    p.add_argument("--no-stream", action="store_true", help="关闭流式输出")

    p = sub.add_parser("ask", parents=[common], help="一次性提问")
    p.add_argument("text", nargs="+", help="问题内容")
    p.add_argument("-s", "--session", help="会话名（默认 main）")
    p.add_argument("--json", action="store_true", help="以 JSON 输出结果")

    p = sub.add_parser("run", parents=[common], help="启动 Gateway 与 WebChat")
    p.add_argument("--port", type=int, help="覆盖监听端口")
    p.add_argument("--host", help="覆盖监听地址（默认 127.0.0.1）")
    p.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    p.add_argument("--no-cron", action="store_true", help="不启动定时任务线程")
    p.add_argument("--no-telegram", action="store_true", help="即使配置启用也不启动 Telegram")
    p.add_argument(
        "--managed-access",
        action="store_true",
        help="（已停用）多用户团队模式，见 features.team",
    )

    p = sub.add_parser("access-init", parents=[common], help="创建多用户网关的首个管理员")
    p.add_argument("name", help="管理员名称")
    p.add_argument("--password", action="store_true", help="交互设置管理员密码")

    p = sub.add_parser("access-password", parents=[common], help="在本机设置已有账号的密码")
    p.add_argument("name", help="现有账号名称")

    p = sub.add_parser("access-token", parents=[common], help="在本机重新签发管理员令牌")
    p.add_argument("name", help="现有管理员名称")
    p.add_argument("--days", type=int, default=30, help="令牌有效期（天）")

    p = sub.add_parser("desktop", parents=[common], help="打开个人桌面工作台（内置本机网关）")
    p.add_argument(
        "--ui",
        choices=("build", "tk", "tauri", "auto"),
        default="auto",
        help="优先启动已构建的 Tauri 工作台，也可显式选择 tk 或 build",
    )
    p.add_argument("--team-url", help="使用团队网关地址登录 Tauri 工作台")

    p = sub.add_parser("install-desktop", help="安装个人桌面客户端")
    p.add_argument("--mode", choices=("personal",), help="仅支持 personal")
    p.add_argument("--directory", type=Path, help="安装目录")

    p = sub.add_parser("sessions", parents=[common], help="列出会话")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("history", parents=[common], help="查看会话历史")
    p.add_argument("session", help="会话 key 或短名（如 main）")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--json", action="store_true")

    sub.add_parser("tools", parents=[common], help="列出工具")
    sub.add_parser("skills", parents=[common], help="列出技能")

    p = sub.add_parser("cron", parents=[common], help="定时任务管理")
    cron_sub = p.add_subparsers(dest="cron_command", metavar="<action>")
    pc = cron_sub.add_parser("list", parents=[nested], help="列出任务")
    pc = cron_sub.add_parser("add", parents=[nested], help="新增任务")
    pc.add_argument("expression", help="5 段 cron 表达式，如 '0 9 * * *'")
    pc.add_argument("prompt", help="到点执行的指令")
    pc.add_argument("--name", default="", help="任务名")
    pc.add_argument("-s", "--session", default="", help="投递到哪个会话")
    pc = cron_sub.add_parser("rm", parents=[nested], help="删除任务")
    pc.add_argument("id")
    pc = cron_sub.add_parser("run", parents=[nested], help="立即执行一次")
    pc.add_argument("id")
    pc = cron_sub.add_parser("pause", parents=[nested], help="暂停任务")
    pc.add_argument("id")
    pc = cron_sub.add_parser("resume", parents=[nested], help="恢复任务")
    pc.add_argument("id")

    p = sub.add_parser("memory", parents=[common], help="记忆管理")
    mem_sub = p.add_subparsers(dest="memory_command", metavar="<action>")
    pm = mem_sub.add_parser("list", parents=[nested])
    pm.add_argument("--limit", type=int, default=20)
    pm = mem_sub.add_parser("add", parents=[nested])
    pm.add_argument("text")
    pm.add_argument("--kind", default="note")
    pm = mem_sub.add_parser("search", parents=[nested])
    pm.add_argument("query")
    pm.add_argument("-k", type=int, default=5)
    pm = mem_sub.add_parser("import", parents=[nested])
    pm.add_argument("--path", default="")

    p = sub.add_parser("doctor", parents=[common], help="自检")
    p.add_argument("--network", action="store_true", help="额外检查模型服务可达性")

    return parser


# ---------------------------------------------------------------------------
# 命令实现
# ---------------------------------------------------------------------------

DEFAULT_MODELS = {
    "mock": "mock-1",
    "deepseek": "deepseek-chat",
    "openai": "gpt-4o-mini",
    "ollama": "qwen2.5:7b",
}


# 初始化配置和助手工作区。
def cmd_onboard(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    if args.force and cfg.paths.config_file.exists():
        cfg.paths.config_file.unlink()
        print(yellow(f"已删除旧配置：{cfg.paths.config_file}"))

    # 首次初始化时按环境变量自动选 provider，省一步手动改配置
    if not cfg.paths.config_file.exists():
        provider = args.provider
        if not provider:
            if os.environ.get("DEEPSEEK_API_KEY"):
                provider = "deepseek"
            elif os.environ.get("OPENAI_API_KEY"):
                provider = "openai"
            else:
                provider = "mock"
        cfg.set("agent.provider", provider)
        cfg.set("agent.model", DEFAULT_MODELS.get(provider, "mock-1"))
        cfg.set("gateway.token", new_gateway_token())

    created = initialize(cfg)
    cfg = Config.load(home=args.home, config_file=args.config)  # 重新读一遍拿到 token

    print(bold("\nPyClaw 初始化完成\n"))
    print(f"  数据目录  {cfg.home}")
    print(f"  工作区    {cfg.workspace}")
    print(f"  配置文件  {cfg.paths.config_file}\n")
    print("生成/保留的文件：")
    for rel, action in created:
        mark = green("新建") if action == "created" else dim("已存在")
        print(f"  [{mark}] {rel}")

    print("\n当前配置：")
    _kv(cfg.describe())
    if cfg.provider_name == "mock":
        print(
            yellow("\n提示：当前是离线 mock 模型，可以完整体验工具循环，但不会真的「思考」。")
            + "\n接真实模型（任选其一）："
            "\n  setx DEEPSEEK_API_KEY \"sk-...\"        # 然后重开终端"
            "\n  pyclaw onboard --provider deepseek      # 重新生成配置"
            "\n或直接改 config.json 里的 agent.provider。"
        )
    print("\n下一步：")
    print(f"  {bold('pyclaw chat --home ' + str(cfg.home))}     # 终端对话")
    print(f"  {bold('pyclaw run  --home ' + str(cfg.home))}     # 网页版")
    return 0


# 交互模式下弹 y/N；非交互返回 None（ApprovalManager 会按 deny 处理）。
def _make_approval_prompt(interactive: bool):
    """交互模式下弹 y/N；非交互返回 None（ApprovalManager 会按 deny 处理）。"""
    if not interactive:
        return None

    # 在终端询问用户是否批准操作。
    def prompt(request) -> bool:
        print()
        print(yellow("─" * 60))
        print(yellow(f"需要审批：{request.tool}"))
        print(f"  原因：{request.action}")
        print(f"  内容：{request.detail[:500]}")
        print(yellow("─" * 60))
        try:
            answer = input("允许执行？[y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return False
        return answer in ("y", "yes")

    return prompt


# CLI 的事件渲染器：文本增量直接打印，工具调用打印摘要。
def _make_event_printer(stream: bool):
    """CLI 的事件渲染器：文本增量直接打印，工具调用打印摘要。"""
    state = {"printed": 0}

    # 处理当前操作产生的事件。
    def on_event(event) -> None:
        if event.type == "message.delta":
            sys.stdout.write(event.data.get("text", ""))
            sys.stdout.flush()
            state["printed"] += 1
        elif event.type == "tool.before":
            args = json.dumps(event.data.get("args") or {}, ensure_ascii=False)
            if len(args) > 160:
                args = args[:160] + "…"
            sys.stdout.write(f"\n{dim('[tool]')} {event.data.get('tool')} {dim(args)}\n")
            sys.stdout.flush()
        elif event.type == "tool.after" and not event.data.get("ok"):
            preview = str(event.data.get("preview") or "").replace("\n", " ")[:160]
            sys.stdout.write(f"{red('[tool 失败]')} {preview}\n")
            sys.stdout.flush()
        elif event.type == "error":
            sys.stdout.write(f"\n{red('[错误]')} {event.data.get('message')}\n")
            sys.stdout.flush()

    return on_event, state


# 启动交互式终端对话。
def cmd_chat(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    interactive = sys.stdin.isatty()
    runtime = Runtime(
        cfg,
        approval_prompt=_make_approval_prompt(interactive),
        unattended=not interactive,
    )
    session = make_session_key(cfg.agent_id, args.session or "main")
    stream = not args.no_stream

    print(bold(f"\nPyClaw {__version__}"))
    _kv(
        [
            ("模型", f"{cfg.provider_name} / {runtime.provider.model}"),
            ("安全", f"{runtime.policy.mode}  ·  工作区 {cfg.workspace}"),
            ("会话", session),
            ("工具", f"{len(runtime.registry.names())} 个  ·  技能 {len(runtime.skills)} 个"),
        ]
    )
    print(dim("\n输入 /help 查看命令，/exit 退出。Ctrl-C 取消当前回答。\n"))

    while True:
        try:
            line = input(bold("你 › ")).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            return 0
        if not line:
            continue
        if line.startswith("/"):
            if _handle_slash(line, runtime, session, cfg) == "exit":
                print("再见。")
                return 0
            if line.startswith("/new"):
                session = make_session_key(cfg.agent_id, line[4:].strip() or f"chat-{int(time.time())}")
                print(dim(f"已切换到会话 {session}"))
            if line.startswith("/session "):
                session = line.split(None, 1)[1].strip()
                print(dim(f"已切换到会话 {session}"))
            continue

        on_event, state = _make_event_printer(stream)
        started = time.perf_counter()
        try:
            result = runtime.chat(
                line,
                session_key=session,
                channel="cli",
                on_event=on_event if stream else None,
                stream=stream,
            )
        except KeyboardInterrupt:
            print(yellow("\n[已中断]"))
            continue

        if stream and state["printed"]:
            print()  # 流式输出结尾补一个换行
        if result.error:
            print(red(f"错误：{result.error}"))
        elif not stream:
            print(result.reply)
        print(
            dim(
                f"  ({result.steps} 步 · {result.tool_calls} 次工具 · "
                f"{result.duration_sec:.1f}s)\n"
            )
        )


# 处理交互对话中的斜杠命令。
def _handle_slash(line: str, runtime: Runtime, session: str, cfg: Config) -> str | None:
    cmd = line.split()[0].lower()
    if cmd in ("/exit", "/quit", "/q"):
        return "exit"
    if cmd == "/help":
        print(
            "  /help            显示帮助\n"
            "  /exit            退出\n"
            "  /new [name]      新建会话\n"
            "  /session <key>   切换会话\n"
            "  /sessions        列出会话\n"
            "  /tools           列出工具\n"
            "  /skills          列出技能\n"
            "  /status          运行状态\n"
            "  /memory <query>  搜索记忆"
        )
    elif cmd == "/sessions":
        for s in runtime.sessions.list_sessions(limit=20):
            mark = "*" if s["key"] == session else " "
            print(f" {mark} {s['key']}  {s['message_count']} 条  {s.get('title') or ''}")
    elif cmd == "/tools":
        for tool in runtime.registry.describe():
            flag = "需审批" if tool["needs_approval"] else ""
            print(f"  {tool['name']:<16} {tool['description'][:56]} {dim(flag)}")
    elif cmd == "/skills":
        for skill in runtime.skills.list():
            print(f"  {skill['name']:<20} {skill['description'][:60]}")
        if not runtime.skills.list():
            print("  （没有技能，见 workspace/skills/）")
    elif cmd == "/status":
        _kv([(k, str(v)) for k, v in runtime.status().items() if not isinstance(v, dict)])
    elif cmd.startswith("/memory"):
        query = line[len("/memory") :].strip()
        if not query:
            print("  用法：/memory <关键词>")
        else:
            for item in runtime.memory.search(query, k=5):
                print(f"  #{item['id']} [{item['kind']}] {item['text']}")
    else:
        print(f"未知命令：{cmd}（/help 查看）")
    return None


# 执行一次提问并输出结果。
def cmd_ask(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg, unattended=True)
    session = make_session_key(cfg.agent_id, args.session or "main")
    text = " ".join(args.text)
    result = runtime.chat(text, session_key=session, channel="cli", stream=False)
    if args.json:
        print(
            json.dumps(
                {
                    "reply": result.reply,
                    "error": result.error,
                    "steps": result.steps,
                    "tool_calls": result.tool_calls,
                    "duration_sec": result.duration_sec,
                    "session": session,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(result.reply if not result.error else f"错误：{result.error}", file=sys.stderr if result.error else sys.stdout)
    return 1 if result.error else 0


def _reject_team_disabled(cfg: Config, *, flag: bool = False) -> None:
    from .features import team_enabled

    if (flag or cfg.get("gateway.managed_access")) and not team_enabled(cfg):
        raise SystemExit("团队/多用户模式已停用。请在 config 中设置 features.team 为 true 后再启用。")


# 启动网关及已配置的后台服务。
def cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    if args.managed_access:
        _reject_team_disabled(cfg, flag=True)
        cfg.set("gateway.managed_access", True)
    elif cfg.get("gateway.managed_access"):
        _reject_team_disabled(cfg, flag=True)
    from .features import team_enabled as _team_on

    managed = bool(cfg.get("gateway.managed_access")) and _team_on(cfg)
    runtime = Runtime(cfg, unattended=True)
    if not managed and not args.no_cron:
        runtime.start_background()

    gateway = GatewayServer(runtime, host=args.host, port=args.port).start(block=False)
    url = gateway.url
    from .features import webchat_enabled

    print(bold("\nPyClaw Gateway 已启动"))
    ui_label = green(url) if webchat_enabled(cfg) else dim("未启用（请用桌面客户端）")
    _kv(
        [
            ("地址", url),
            ("WebChat", ui_label),
            ("模型", f"{cfg.provider_name} / {runtime.provider.model}"),
            ("安全", f"{runtime.policy.mode}  ·  审批策略 {runtime.approvals.strategy}"),
            ("工作区", str(cfg.workspace)),
            ("Cron", "运行中" if runtime.cron.running else "未启动"),
        ]
    )
    print(dim("\nCtrl-C 退出。\n"))

    telegram = None
    if not managed and not args.no_telegram and cfg.get("channels.telegram.enabled"):
        telegram = _start_telegram(runtime, cfg)
        gateway.integrations.loaded_telegram = telegram

    if args.open and webchat_enabled(cfg):
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 - 打不开浏览器不影响服务
            pass
    elif args.open:
        print(dim("未启用 WebChat，已跳过 --open。请运行：python -m pyclaw desktop"))

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n正在关闭…")
    finally:
        if telegram:
            telegram.stop()
        runtime.stop()
        gateway.stop()
    return 0


# 为多用户模式建立首个管理员并输出一次个人令牌。
def cmd_access_init(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    _reject_team_disabled(cfg, flag=True)
    name = required_text({"name": args.name}, "name")
    password = _prompt_password() if args.password else None
    print(json.dumps(AccessStore(cfg.home / "access.db").bootstrap(name, password), ensure_ascii=False))
    return 0


# 在终端隐藏输入，并检查两遍密码一致。
def _prompt_password() -> str:
    password = getpass.getpass("新密码：")
    if password != getpass.getpass("确认密码："):
        raise ValueError("两次输入的密码不一致")
    return password


# 为已有账号启用密码登录，并撤销现有令牌。
def cmd_access_password(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    _reject_team_disabled(cfg, flag=True)
    name = required_text({"name": args.name}, "name")
    AccessStore(cfg.home / "access.db").set_password(name, _prompt_password())
    print("密码已设置，旧令牌已撤销。")
    return 0


# 由本机操作员重新签发管理员令牌。
def cmd_access_token(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    _reject_team_disabled(cfg, flag=True)
    name = required_text({"name": args.name}, "name")
    token = AccessStore(cfg.home / "access.db").recover_admin_token(name, args.days)
    print(json.dumps(token, ensure_ascii=False))
    return 0


# 打开个人桌面工作台（进程内本机网关）。
def cmd_desktop(args: argparse.Namespace) -> int:
    from .desktop.installation import personal_gateway
    from .desktop.studio import launch, executable
    from .desktop.client import GatewayClient

    cfg = load_config(args)
    if args.team_url:
        launch(GatewayClient(args.team_url), cfg.paths.home, team=True)
        return 0
    if args.ui == "auto":
        args.ui = "tauri" if executable() else "tk"
    with personal_gateway(cfg.paths.home) as client:
        if args.ui == "tauri":
            launch(client, cfg.paths.home)
        elif args.ui == "tk":
            from .desktop.window import launch as launch_tk

            launch_tk(client.url, local_client=client)
        else:
            from .desktop.web_shell import launch as launch_build

            launch_build(client.url, local_client=client)
    return 0


# 打开图形安装向导，或根据命令行选项安装桌面客户端。
def cmd_install_desktop(args: argparse.Namespace) -> int:
    from .desktop.installer import default_directory, install, show_installer

    directory = args.directory or default_directory()
    if args.mode and args.mode != "personal":
        raise SystemExit("仅支持个人桌面安装（--mode personal）")
    if args.mode:
        print(install("personal", directory))
    else:
        show_installer(directory)
    return 0


# 启动 Telegram 渠道并接入对话运行时。
def _start_telegram(runtime: Runtime, cfg: Config):
    token_env = str(cfg.get("channels.telegram.token_env", "TELEGRAM_BOT_TOKEN"))
    token = os.environ.get(token_env, "")
    if not token:
        print(yellow(f"Telegram 已启用但环境变量 {token_env} 为空，跳过。"))
        return None
    from .channels.telegram import TelegramChannel

    channel = TelegramChannel(
        token=token,
        allow_from=[str(x) for x in (cfg.get("channels.telegram.allow_from") or [])],
        agent_id=cfg.agent_id,
    )

    # 把收到的渠道消息转交给助手。
    def handler(text: str, session_key: str, meta: dict[str, Any]) -> str:
        result = runtime.chat(text, session_key=session_key, channel="telegram", stream=False)
        return result.reply if not result.error else f"出错了：{result.error}"

    channel.start(handler)
    print(green("Telegram 渠道已启动"))
    return channel


# 列出已保存的对话会话。
def cmd_sessions(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    rows = runtime.sessions.list_sessions(limit=args.limit)
    if not rows:
        print("还没有会话。先 `pyclaw chat` 聊一句。")
        return 0
    print(bold(f"{'会话 key':<38} {'渠道':<8} {'条数':>4}  标题"))
    for s in rows:
        print(f"{s['key']:<38} {s['channel']:<8} {s['message_count']:>4}  {s.get('title') or ''}")
    return 0


# 展示指定会话的消息历史。
def cmd_history(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    key = args.session
    if ":" not in key:
        key = make_session_key(cfg.agent_id, key)
    messages = runtime.sessions.load_messages(key, limit=args.limit)
    if not messages:
        print(f"会话不存在或为空：{key}")
        return 1
    if args.json:
        print(json.dumps([m.to_dict() for m in messages], ensure_ascii=False, indent=2))
        return 0
    for msg in messages:
        role = {"user": bold("你"), "assistant": green("PyClaw"), "tool": dim("工具")}.get(
            msg.role, msg.role
        )
        print(f"\n{role} {dim(msg.ts)}")
        for call in msg.tool_calls:
            print(dim(f"  → 调用 {call.name} {json.dumps(call.arguments, ensure_ascii=False)[:200]}"))
        print(msg.content)
    return 0


# 列出已注册的工具。
def cmd_tools(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    print(bold(f"共 {len(runtime.registry.names())} 个工具\n"))
    for tool in runtime.registry.describe():
        print(f"  {tool['name']:<18} {dim('[' + tool['category'] + ']'):<14} {tool['description'][:70]}")
    return 0


# 列出已发现的技能。
def cmd_skills(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    skills = runtime.skills.list()
    print(bold(f"共 {len(skills)} 个技能  ·  目录 {cfg.paths.skills}\n"))
    for skill in skills:
        print(f"  {skill['name']:<20} {skill['description']}")
        print(dim(f"    {skill['path']}"))
    for error in runtime.skills.errors:
        print(yellow(f"  ! {error}"))
    return 0


# 执行定时任务管理子命令。
def cmd_cron(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    action = getattr(args, "cron_command", None) or "list"
    scheduler = runtime.cron

    if action == "list":
        jobs = scheduler.list()
        if not jobs:
            print("没有定时任务。用 `pyclaw cron add '0 9 * * *' '帮我总结今天的日程'` 创建。")
            return 0
        for job in jobs:
            status = green("启用") if job["enabled"] else yellow("暂停")
            print(f"\n{bold(job['id'])}  {status}  {dim(job['cron'])}")
            print(f"  名称：{job['name']}")
            print(f"  下次：{job['next_run'] or '-'}   上次：{job['last_run'] or '-'}（{job['last_status'] or '-'}）")
            print(f"  投递：{job['session']}")
            print(f"  指令：{job['prompt'][:120]}")
        return 0

    if action == "add":
        job = scheduler.add(
            cron=args.expression,
            prompt=args.prompt,
            name=args.name,
            session_key=args.session or runtime.default_session,
        )
        print(green(f"已创建 {job['id']}，下次执行 {job['next_run']}"))
        return 0

    if action == "rm":
        print(green("已删除") if scheduler.remove(args.id) else red("没有这个任务"))
        return 0

    if action == "run":
        print(dim("执行中…"))
        print(scheduler.run_now(args.id))
        return 0

    if action in ("pause", "resume"):
        ok = scheduler.set_enabled(args.id, action == "resume")
        print(green("已更新") if ok else red("没有这个任务"))
        return 0

    print(red(f"未知动作：{action}"))
    return 2


# 执行长期记忆管理子命令。
def cmd_memory(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    runtime = Runtime(cfg)
    action = getattr(args, "memory_command", None) or "list"

    if action == "list":
        for item in runtime.memory.list_recent(limit=args.limit):
            print(f"  #{item['id']:<4} [{item['kind']:<10}] {item['text']}")
        return 0
    if action == "add":
        mem_id = runtime.memory.add(args.text, kind=args.kind)
        print(green(f"已写入 #{mem_id}（同时追加到 MEMORY.md）"))
        return 0
    if action == "search":
        results = runtime.memory.search(args.query, k=args.k)
        if not results:
            print("没有找到。")
            return 1
        for item in results:
            print(f"  #{item['id']} [{item['kind']}] {item['text']}")
        return 0
    if action == "import":
        count = runtime.memory.import_markdown(args.path or None)
        print(green(f"从 MEMORY.md 导入了 {count} 条新记忆"))
        return 0
    return 2


# 检查本地配置和运行环境。
def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config(args)
    problems: list[str] = []
    warnings: list[str] = []
    print(bold("\nPyClaw 自检\n"))

    _kv(cfg.describe())
    print()

    # 1. 目录与写权限
    for label, path in (("home", cfg.home), ("workspace", cfg.workspace), ("logs", cfg.paths.logs)):
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".pyclaw_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            print(f"  {green('OK')}   {label} 可写：{path}")
        except OSError as exc:
            problems.append(f"{label} 不可写：{exc}")
            print(f"  {red('FAIL')} {label}：{exc}")

    # 2. 关键文件
    for name in ("SOUL.md", "IDENTITY.md", "AGENTS.md", "MEMORY.md"):
        path = cfg.workspace / name
        status = green("OK") if path.is_file() else yellow("缺失")
        print(f"  {status:<12} {name}")
        if not path.is_file():
            warnings.append(f"缺少 {name}（运行 pyclaw onboard 生成）")

    # 3. SQLite 与 FTS5
    try:
        runtime = Runtime(cfg)
        stats = runtime.sessions.stats()
        print(f"  {green('OK')}   SQLite：{stats['sessions']} 会话 / {stats['messages']} 消息")
        print(
            f"  {green('OK') if runtime.memory.has_fts else yellow('WARN')} "
            f"记忆检索：{'FTS5' if runtime.memory.has_fts else 'LIKE 回退'}"
        )
        if not runtime.memory.has_fts:
            warnings.append("当前 Python 的 SQLite 未启用 FTS5，记忆检索使用 LIKE（可用但较慢）")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"数据库初始化失败：{exc}")
        print(f"  {red('FAIL')} 数据库：{exc}")

    # 4. Provider 配置
    spec = cfg.provider_spec()
    key = cfg.resolve_api_key(spec)
    if spec.get("type") == "mock":
        print(f"  {yellow('INFO')} 当前为 mock 模型（离线演示）")
    elif not key:
        problems.append(
            f"provider {cfg.provider_name} 没有 API Key（设置 {spec.get('api_key_env')}）"
        )
        print(f"  {red('FAIL')} API Key 未设置")
    else:
        print(f"  {green('OK')}   API Key 已设置（{key[:3]}…）")

    # 5. 端口
    port = int(cfg.get("gateway.port", 18789))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            in_use = sock.connect_ex(("127.0.0.1", port)) == 0
        if in_use:
            warnings.append(f"端口 {port} 已被占用（可能已有 Gateway 在跑）")
            print(f"  {yellow('WARN')} 端口 {port} 已被占用")
        else:
            print(f"  {green('OK')}   端口 {port} 可用")
    except OSError as exc:
        warnings.append(f"端口检查失败：{exc}")

    # 6. Gateway token
    if not cfg.get("gateway.token"):
        warnings.append("gateway.token 为空：本机以外的请求会被拒绝，但本机不校验身份")
        print(f"  {yellow('WARN')} Gateway 未设置 token")
    else:
        print(f"  {green('OK')}   Gateway token 已设置")

    # 7. 可选联网检查
    if args.network and spec.get("type") != "mock":
        base = str(spec.get("base_url") or "").rstrip("/")
        try:
            req = urllib.request.Request(
                base + "/models",
                headers={"Authorization": f"Bearer {key}"} if key else {},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                print(f"  {green('OK')}   模型服务可达（HTTP {resp.status}）")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"模型服务不可达：{exc}")
            print(f"  {yellow('WARN')} 模型服务：{exc}")

    print()
    if problems:
        print(red(f"发现 {len(problems)} 个问题："))
        for item in problems:
            print(f"  - {item}")
    if warnings:
        print(yellow(f"{len(warnings)} 条提醒："))
        for item in warnings:
            print(f"  - {item}")
    if not problems and not warnings:
        print(green("一切正常。"))
    print()
    return 1 if problems else 0


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

COMMANDS = {
    "onboard": cmd_onboard,
    "chat": cmd_chat,
    "ask": cmd_ask,
    "run": cmd_run,
    "access-init": cmd_access_init,
    "access-password": cmd_access_password,
    "access-token": cmd_access_token,
    "desktop": cmd_desktop,
    "install-desktop": cmd_install_desktop,
    "sessions": cmd_sessions,
    "history": cmd_history,
    "tools": cmd_tools,
    "skills": cmd_skills,
    "cron": cmd_cron,
    "memory": cmd_memory,
    "doctor": cmd_doctor,
}


# 解析参数并分派命令行子命令。
def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    _home = Path(
        getattr(args, "home", None)
        or os.environ.get("PYCLAW_HOME")
        or (Path.home() / ".pyclaw")
    )
    setup_logging(getattr(args, "verbose", False), _home / "logs" / "pyclaw.log")

    handler = COMMANDS.get(args.command)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return handler(args) or 0
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - CLI 顶层兜底，给出可读错误
        logging.getLogger("pyclaw").exception("命令执行失败")
        print(red(f"出错了：{type(exc).__name__}: {exc}"))
        if not getattr(args, "verbose", False):
            print(dim("加 -v 查看堆栈。"))
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
