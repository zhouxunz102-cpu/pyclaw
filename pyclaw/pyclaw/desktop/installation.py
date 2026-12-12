"""安装配置决定桌面应用使用本机网关还是团队网关。"""

from __future__ import annotations

import json
import secrets
from contextlib import contextmanager
from pathlib import Path

from ..bootstrap import initialize
from ..config import Config
from ..gateway.server import GatewayServer
from ..runtime import Runtime
from .client import GatewayClient


# 读取安装选项，并在启动前验证团队网关地址。
def read_profile(path: Path) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("mode") not in ("personal", "team"):
        raise ValueError("安装配置必须选择个人使用或团队使用")
    if data["mode"] == "personal":
        return {"mode": "personal"}
    raise ValueError("团队模式已停用，请重新安装个人工作台（install-desktop）")


# 启动桌面应用专用的本机网关，内部连接凭据只在本次进程中使用。
@contextmanager
def personal_gateway(home: Path):
    config = Config.load(home=home, overrides={
        "gateway": {"host": "127.0.0.1", "token": "", "managed_access": False},
        "features": {"webchat": True},
    })
    if not config.paths.config_file.exists() or not (config.workspace / "SOUL.md").exists():
        initialize(config, create_gateway_token=False)
    runtime = Runtime(config, auto_bootstrap=False)
    from .xhs import Creator, CreatorTool
    creator=Creator(runtime.note_tracking)
    runtime.registry.register(CreatorTool(creator))
    config.set("gateway.token", secrets.token_urlsafe(32))
    gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
    try:
        gateway.start(block=False)
        runtime.start_background()
        client=GatewayClient(f"http://127.0.0.1:{gateway._actual_port}", gateway.token)
        client.creator=creator
        creator.start()
        yield client
    finally:
        creator.stop.set()
        runtime.stop()
        gateway.stop()


# 根据安装选项启动个人工作台或团队登录界面。
def launch_profile(path: Path) -> None:
    from .window import launch

    path = path.resolve()
    profile = read_profile(path)
    from . import studio
    home = path.parent / "data" / "personal"
    with personal_gateway(home) as client:
        if studio.executable():
            studio.launch(client, home)
        else:
            launch(client.url, local_client=client)
