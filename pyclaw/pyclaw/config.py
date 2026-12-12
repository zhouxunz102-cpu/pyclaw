"""配置系统：默认值 → 配置文件 → 环境变量 → 命令行，逐层覆盖。

设计原则（也是 OpenClaw `~/.openclaw/openclaw.json` 的做法）：
    1. **一切可覆盖**：代码里只放默认值，用户配置放 JSON，密钥放环境变量；
    2. **配置即文档**：`onboard` 生成一份带注释说明的 `pyclaw.json`；
    3. **失败要友好**：配置缺失/写错时给出可操作的错误，而不是 KeyError。

目录约定（`<home>` 默认 `~/.pyclaw`，可用 `--home` 或 `PYCLAW_HOME` 改）：
    <home>/config.json     用户配置
    <home>/state.db        SQLite：会话、消息、记忆、cron
    <home>/workspace/      agent 的文件沙箱 + 人格/记忆 Markdown
    <home>/logs/           日志
    <home>/workspace/skills/*/SKILL.md   技能

环境变量优先级（后者覆盖前者）：
    内置默认 < config.json < 进程环境变量 < CLI 参数
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .util import deep_merge, ensure_dir, load_dotenv, short_id

#: 版本 0.1 的默认配置。注意：这里不写死任何密钥，只用 `*_env` 指向环境变量。
DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "agent": {
        # 多 agent 时用 id 区分；教学版默认只有一个 main。
        "id": "main",
        "name": "PyClaw",
        "provider": "mock",
        "model": "mock-1",
        "temperature": 0.3,
        "max_tokens": 2048,
        # 单轮对话最多允许「模型调用 + 工具执行」循环多少次，防止死循环烧钱。
        "max_steps": 24,
        # 送给模型的最近消息条数上限（更早的会被裁掉并提示）。
        "max_history_messages": 100,
        # 单次请求的上下文 token 预算（按字符估算，见 util.estimate_tokens）。
        "max_context_tokens": 65536,
        # 工具输出进上下文前的字符上限。
        "tool_output_limit": 6000,
        "system_extra": "",
    },
    "providers": {
        # 离线演示用：不需要网络和密钥，内置一个小型「剧本模型」。
        "mock": {"type": "mock"},
        # OpenAI 兼容协议覆盖了 DeepSeek / OpenAI / Ollama / LM Studio / vLLM 等。
        "deepseek": {
            "type": "openai",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_env": "DEEPSEEK_API_KEY",
            "model": "deepseek-flash",
        },
        "qwen": {
            "type": "openai",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "api_key_env": "DASHSCOPE_API_KEY",
            "model": "qwen-plus",
        },
        "siliconflow": {
            "type": "openai",
            "base_url": "https://api.siliconflow.cn/v1",
            "api_key_env": "SILICONFLOW_API_KEY",
            "model": "deepseek-ai/DeepSeek-V3.2-Exp",
        },
        "openai": {
            "type": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key_env": "OPENAI_API_KEY",
            "model": "gpt-4o-mini",
        },
        "ollama": {
            "type": "openai",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_key": "ollama",  # 本地服务不校验，但协议要求非空
            "model": "qwen2.5:7b",
        },
    },
    "gateway": {
        "managed_access": False,
        "host": "127.0.0.1",  # 默认只监听本机；暴露公网前先读安全文档
        "port": 18789,
        "token": "",  # 空表示不校验；onboard 会生成随机 token
        "cors_origin": "",  # 需要跨域时填具体 origin，不要用 *
    },
    "security": {
        # readonly: 只能读；workspace: 只能写 workspace（默认）；full: 不限制
        "mode": "workspace",
        "exec_enabled": True,
        # exec 的「免审批」前缀白名单。注意这是前缀匹配，不是正则。
        "exec_allowlist": ["dir", "ls", "pwd", "echo", "git status", "git diff", "python --version"],
        # 即使 full 模式也一律拒绝的危险命令片段。
        "exec_denylist": ["rm -rf /", "format ", "shutdown", "reboot", "dd if="],
        "exec_timeout_sec": 60,
        # 无人值守（Gateway/Telegram）时，需要审批的工具直接拒绝还是等待？
        "unattended_approval": "deny",
        "max_read_bytes": 256 * 1024,
        "max_write_bytes": 512 * 1024,
    },
    "memory": {
        "enabled": True,
        # 每次对话前自动召回多少条记忆（0 表示关闭自动召回）。
        "recall_k": 5,
    },
    "skills": {
        "enabled": True,
        # 额外技能目录（相对 workspace 或绝对路径）。
        "extra_dirs": [],
    },
    "orders": {
        # 为 true 时，lookup_orders 的 auto 会先读演示/已连接邮箱里的发货通知。
        "email_connected": False,
        # auto：邮箱 → 店铺连接器 → 演示数据。browser 只在用户明确要求打开订单页时用。
        "default_source": "auto",
    },
    "channels": {
        "telegram": {
            "enabled": False,
            "token_env": "TELEGRAM_BOT_TOKEN",
            # 空列表 = 任何人可用；生产环境务必填自己的 user id。
            "allow_from": [],
        }
    },
    "cron": {"enabled": True, "check_interval_sec": 20},
    "logging": {"level": "INFO", "file": "pyclaw.log"},
    # 联网：llm=走当前大模型厂商自带搜索/MCP；local=PyClaw web_search（必应/SearXNG）
    "search": {
        "mode": "llm",
        "provider": "bing_cn",
        "bing_host": "cn.bing.com",
        "searxng_url": "",
        "timeout_sec": 20,
        "fallback_provider": "",
    },
    # 功能模块开关（false 时不注册对应工具与 HTTP 路由）
    "features": {
        "core": True,
        "publish": True,
        "orders": True,
        "automation": True,
        "skills": True,
        "webchat": False,
        "team": False,
    },
}

#: 需要审批的动作类型（工具名 → 人类可读说明）。工具可通过 `requires_approval` 覆盖。
APPROVAL_DENIED_HINT = (
    "该操作需要人工审批，但当前会话是无人值守的，已按安全策略拒绝。"
    "如确需执行，请在 CLI 交互模式中确认，或在配置中调整 security 策略。"
)


@dataclass(frozen=True)
class Paths:
    """所有落盘路径的唯一来源，便于测试时整体重定向到临时目录。"""

    home: Path
    config_file: Path
    workspace: Path
    db: Path
    logs: Path
    skills: Path

    # 根据数据目录构造项目所用的路径。
    @classmethod
    def build(cls, home: Path, config_file: Path | None = None) -> "Paths":
        home = Path(home).expanduser().resolve()
        config_path = (Path(config_file).expanduser().resolve() if config_file else home / "config.json")
        return cls(
            home=home,
            config_file=config_path,
            workspace=home / "workspace",
            db=home / "state.db",
            logs=home / "logs",
            skills=home / "workspace" / "skills",
        )


class Config:
    """配置对象。用 `cfg.get("gateway.port", 18789)` 这种点路径读取。

    为什么不用纯 dataclass 层层嵌套？
        配置项会随功能增长，dataclass 每次加字段都要改三处；而 dict + 访问器
        在教学项目里更灵活，也方便原样打印给用户看。
    """

    # 保存配置数据并初始化项目路径。
    def __init__(self, raw: dict[str, Any], home: Path, config_file: Path | None = None):
        self.raw = raw
        self.paths = Paths.build(home, config_file)

    # -- 构造 ---------------------------------------------------------------

    # 按优先级加载配置。
    @classmethod
    def load(
        cls,
        home: str | Path | None = None,
        config_file: str | Path | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> "Config":
        """按优先级加载配置。

        home 的确定顺序：参数 > PYCLAW_HOME 环境变量 > `~/.pyclaw`。
        config 文件：参数 > PYCLAW_CONFIG > `<home>/config.json`。
        """
        home_path = Path(home or os.environ.get("PYCLAW_HOME") or (Path.home() / ".pyclaw"))
        home_path = home_path.expanduser()
        ensure_dir(home_path)

        # 习惯上项目根目录的 .env 会被自动加载，省去每次手动设置密钥。
        load_dotenv(Path.cwd() / ".env")
        load_dotenv(home_path / ".env")

        cfg_file = Path(config_file).expanduser() if config_file else (home_path / "config.json")
        user_cfg: dict[str, Any] = {}
        if cfg_file.is_file():
            try:
                user_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise SystemExit(
                    f"配置文件不是合法 JSON：{cfg_file}\n  {exc}\n"
                    f"提示：可以删掉它重新执行 `python -m pyclaw onboard --home {home_path}`"
                ) from exc
        elif config_file is not None:
            # 显式指定了配置文件却不存在，通常是路径写错，应该报错而不是静默用默认值。
            raise SystemExit(f"找不到配置文件：{cfg_file}")

        # 先合并文件配置，再合并调用方（CLI）显式指定的覆盖项。
        raw = deep_merge(copy.deepcopy(DEFAULT_CONFIG), user_cfg)
        raw = _apply_env(raw)
        if overrides:
            raw = deep_merge(raw, overrides)
        return cls(raw, home_path, cfg_file)

    # -- 读取 ---------------------------------------------------------------

    # 点路径读取，例如 `cfg.get("agent.max_steps", 24)`。
    def get(self, path: str, default: Any = None) -> Any:
        """点路径读取，例如 `cfg.get("agent.max_steps", 24)`。"""
        node: Any = self.raw
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    # 点路径写入（内存中），配合 `save()` 落盘。
    def set(self, path: str, value: Any) -> None:
        """点路径写入（内存中），配合 `save()` 落盘。"""
        parts = path.split(".")
        node = self.raw
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise TypeError(f"配置路径冲突：{path}")
        node[parts[-1]] = value

    # -- 便捷属性 -----------------------------------------------------------

    # 返回配置的数据目录。
    @property
    def home(self) -> Path:
        return self.paths.home

    # 返回助手工作区路径。
    @property
    def workspace(self) -> Path:
        return self.paths.workspace

    # 返回助手的配置标识。
    @property
    def agent_id(self) -> str:
        return str(self.get("agent.id", "main"))

    # 返回助手的显示名称。
    @property
    def agent_name(self) -> str:
        return str(self.get("agent.name", "PyClaw"))

    # 返回当前选用的模型提供方名称。
    @property
    def provider_name(self) -> str:
        return str(self.get("agent.provider", "mock"))

    # 返回当前选用的模型名称。
    @property
    def model(self) -> str:
        # provider 里也可以声明 model；agent.model 优先。
        name = self.get("agent.model")
        if name:
            return str(name)
        return str(self.provider_spec().get("model", "mock-1"))

    # 取出某个 provider 的配置；未知名会报错并列出可用项。
    def provider_spec(self, name: str | None = None) -> dict[str, Any]:
        """取出某个 provider 的配置；未知名会报错并列出可用项。"""
        name = name or self.provider_name
        providers = self.get("providers", {})
        if name not in providers:
            raise SystemExit(
                f"未知 provider: {name}\n可用：{', '.join(sorted(providers)) or '（无）'}"
            )
        return dict(providers[name])

    # 按 `api_key` → `api_key_env` → 通用环境变量 的顺序取密钥。
    def resolve_api_key(self, spec: dict[str, Any] | None = None) -> str:
        """按 `api_key` → `api_key_env` → 通用环境变量 的顺序取密钥。"""
        spec = spec or self.provider_spec()
        if spec.get("api_key"):
            return str(spec["api_key"])
        env_name = spec.get("api_key_env")
        if env_name and os.environ.get(env_name):
            return os.environ[env_name]
        # 兜底：常见通用变量名，方便临时切换 provider
        for fallback in ("PYCLAW_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
            if os.environ.get(fallback):
                return os.environ[fallback]
        return ""

    # -- 写回 ---------------------------------------------------------------

    # 把当前配置写回 config.json（保留用户自定义字段）。
    def save(self) -> Path:
        """把当前配置写回 config.json（保留用户自定义字段）。"""
        ensure_dir(self.paths.config_file.parent)
        text = json.dumps(self.raw, ensure_ascii=False, indent=2) + "\n"
        self.paths.config_file.write_text(text, encoding="utf-8")
        return self.paths.config_file

    # 返回 (键, 值) 列表，供 `pyclaw doctor` 打表格。
    def describe(self) -> list[tuple[str, str]]:
        """返回 (键, 值) 列表，供 `pyclaw doctor` 打表格。"""
        spec = self.provider_spec()
        key = self.resolve_api_key(spec)
        masked = (key[:4] + "…" + key[-4:]) if len(key) > 8 else ("已设置" if key else "未设置")
        return [
            ("home", str(self.home)),
            ("workspace", str(self.workspace)),
            ("config", str(self.paths.config_file)),
            ("provider", f"{self.provider_name} ({spec.get('type', '?')})"),
            ("model", self.model),
            ("base_url", str(spec.get("base_url", "-"))),
            ("api_key", masked),
            ("security.mode", str(self.get("security.mode", "workspace"))),
            ("gateway", f"http://{self.get('gateway.host')}:{self.get('gateway.port')}"),
            ("gateway.token", "已设置" if self.get("gateway.token") else "未设置"),
        ]


# 环境变量覆盖。
def _apply_env(raw: dict[str, Any]) -> dict[str, Any]:
    """环境变量覆盖。

    只覆盖几个「部署时最常改」的项：provider/model/gateway 地址，
    其余仍以配置文件为准，避免环境变量太多导致排查困难。
    """
    env = os.environ
    if env.get("PYCLAW_PROVIDER"):
        raw.setdefault("agent", {})["provider"] = env["PYCLAW_PROVIDER"]
    if env.get("PYCLAW_MODEL"):
        raw.setdefault("agent", {})["model"] = env["PYCLAW_MODEL"]
    if env.get("PYCLAW_PORT"):
        try:
            raw.setdefault("gateway", {})["port"] = int(env["PYCLAW_PORT"])
        except ValueError:
            pass
    if env.get("PYCLAW_HOST"):
        raw.setdefault("gateway", {})["host"] = env["PYCLAW_HOST"]
    if env.get("PYCLAW_GATEWAY_TOKEN"):
        raw.setdefault("gateway", {})["token"] = env["PYCLAW_GATEWAY_TOKEN"]
    if env.get("PYCLAW_SECURITY_MODE"):
        raw.setdefault("security", {})["mode"] = env["PYCLAW_SECURITY_MODE"]
    return raw


# 生成 Gateway 访问令牌（够长、URL 安全）。
def new_gateway_token() -> str:
    """生成 Gateway 访问令牌（够长、URL 安全）。"""
    return short_id("") + short_id("")  # 16 hex 字符，教学够用；生产建议 32+ 字节随机
