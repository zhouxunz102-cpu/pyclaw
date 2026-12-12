"""在隔离的临时目录中测试桌面应用，使用模拟模型与示例作品。"""

import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pyclaw.agent.session import SessionStore
from pyclaw.agent.types import Message
from pyclaw.config import Config
from pyclaw.desktop.installation import personal_gateway
from pyclaw.desktop.studio import UI, serve
from pyclaw.publish.works_store import PublishWorksStore


# 建立只用于验收的本地样例，不请求第三方发布接口。
def seed(c, home):
    assert c.json("/api/status")["provider"]["name"] == "mock"
    store = SessionStore(Config.load(home=home).paths.db)
    titles = [
        "海边散步的三个取景点",
        "傍晚的城市漫游指南",
        "一周创作计划",
        "用自然光拍好一杯咖啡",
        "把书桌留给清晨",
        "周末市集的观察笔记",
    ]
    for i, title in enumerate(titles):
        key = "agent:main:desktop-demo" + str(i)
        store.ensure_session(key)
        store.set_title(key, title)
        store.append(key, Message.user("帮我把这周的灵感排成一份发布计划，标出每篇的重点。"))
        store.append(
            key,
            Message.assistant(
                "建议把本周主题定为 **城市里的慢生活**。从日常空间写起，周末再把镜头带到海边。\n\n### 本周发布安排\n\n| 时间 | 选题 | 内容重点 |\n|---|---|---|\n| 周二 · 08:30 | 把书桌留给清晨 | 窗边光线、桌面布置 |\n| 周四 · 19:00 | 傍晚的城市漫游 | 路线、街景、咖啡店 |\n| 周六 · 10:00 | 海边散步指南 | 潮汐、取景点、交通 |\n\n**先准备周二的图文。** 拍摄一张窗边全景和两张物件细节，正文从清晨的第一件小事写起。"
            ),
        )
        body = [
            "沿着海岸走，经过防波堤、灯塔和一小片浅滩。",
            "日落前一小时，从旧车站出发，沿途记录三个街角的光。",
            "留出周三做选题复盘，周六发布路线笔记。",
            "窗户在杯子侧后方，白纸做反光板。",
            "晨光落在键盘旁。让桌面只留下今天需要的三件东西。",
            "摊主的手写价签、鲜花和刚刚出炉的面包。",
        ][i]
        c.json(
            "/api/publish/creative",
            data=dict(
                kind="idea" if i == 2 else "material",
                title=title,
                body=body,
                tags=["摄影", "生活"],
                category="城市漫游" if i % 2 else "灵感手记",
            ),
        )
        PublishWorksStore(home).upsert_from_prepare(
            work_id="sample-" + str(i),
            title=title,
            body=body,
            platforms=["xiaohongshu", "weibo" if i % 2 else "douyin"],
        )
    base = "/api/publish/works/sample-0/note-"
    start = datetime.now(timezone.utc) - timedelta(hours=20)
    c.json(
        base + "tracking",
        data={
            "published_at": start.isoformat(),
            "post_url": "https://www.xiaohongshu.com/explore/" + "a" * 24,
            "hours": [24, 48, 72],
        },
    )
    c.json(
        base + "snapshots",
        data={
            "snapshots": [
                dict(
                    at=(start + timedelta(hours=i * 2)).isoformat(),
                    views=v,
                    likes=v // 12,
                    comments=v // 147,
                    shares=v // 86,
                    collects=v // 25,
                )
                for i, v in enumerate([62, 418, 1270, 1980, 2260, 2780, 5020, 7280, 8310, 8962])
            ]
        },
    )
    store.set_title("agent:main:desktop-demo5", "本周内容发布安排")
    from tests.test_creator import fixture
    c.creator.fixture=True
    c.creator.reader=fixture
    c.creator.sync(True)


# 为登录验收创建独立的团队网关。
@contextmanager
def team_gateway(home):
    from pyclaw.desktop.client import GatewayClient
    from pyclaw.gateway.server import GatewayServer
    from pyclaw.runtime import Runtime

    cfg = Config.load(
        home=home,
        overrides={
            "gateway": {"managed_access": True},
            "features": {"team": True, "webchat": True},
        },
    )
    runtime = Runtime(cfg, unattended=True)
    gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
    gateway.managed.store.bootstrap("管理员")
    gateway.start(block=False)
    try:
        yield GatewayClient(gateway.url)
    finally:
        gateway.stop()
        runtime.stop()


# 启动专用 WebView2 测试进程，测试结束关闭该进程。
def run(team=False, snapshot=None):
    os.environ.pop("PYCLAW_XHS_METRICS_PORT", None)
    from tests.helpers import temp_dir

    with temp_dir() as tmp:
        home = Path(tmp).resolve()
        # 仅复制作品和统计库，独立验收时不读取登录会话和模型密钥。
        if snapshot:
            import shutil
            if (snapshot / "xhs-covers").is_dir():
                shutil.copytree(snapshot / "xhs-covers", home / "xhs-covers")
            import sqlite3
            from contextlib import closing
            for name in ("publish_analytics.db", "publish_works.db"):
                with closing(sqlite3.connect((snapshot / name).resolve().as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(home / name)) as dst:
                    src.backup(dst)
        with (team_gateway if team else personal_gateway)(home) as c, serve(c, home, team) as url:
            if snapshot:
                c.creator.stop.set()
                ids = [n["work_id"] for n in c.creator.status()["notes"] if n.get("work_id")]
                work = next((wid for wid in ids if not wid.startswith("xhs-")), ids[0])
            elif not team:
                seed(c, home)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = {
                **os.environ,
                "PYCLAW_UI_URL": url,
                "WEBVIEW2_USER_DATA_FOLDER": str(home / "wv"),
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={port}",
            }
            env["PYCLAW_WEBVIEW_DIR"] = str(home / "wv")
            p = subprocess.Popen([UI / "src-tauri/target/debug/pyclaw-workbench.exe"], env=env)
            try:
                time.sleep(2)
                if p.poll() is not None:
                    raise RuntimeError(f"桌面进程提前退出 {p.returncode}")
                subprocess.run(
                    ["node", "smoke.mjs", str(port), "live" if snapshot else "team" if team else "personal", work if snapshot else ""],
                    cwd=UI,
                    env={**os.environ, "PYCLAW_UI_URL": url, "TEMP": str(home), "TMP": str(home)},
                    check=True,
                    timeout=110,
                )
                assert p.poll() is None
                if snapshot:
                    return
                if team:
                    assert c.json("/api/me")["name"] == "工作台测试"
                    return
                assert any(
                    i["inline_images"] and i["inline_images"][0]["offset"] == 4
                    for i in c.json("/api/publish/creative")["items"]
                )
            finally:
                p.terminate()
                p.wait()


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--snapshot":
    run(snapshot=Path(sys.argv[2]))
elif __name__ == "__main__":
    run()
    run(True)
