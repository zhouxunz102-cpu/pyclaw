"""小红书创作平台的独立浏览器会话，只查看用户自己的笔记列表。"""

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

ORIGIN = "https://creator.xiaohongshu.com"
EXT = Path(__file__).with_name("xhs_extension")


# 仅在官方创作平台页面运行字段读取器，逐页读取且避免重复。
def read_pages(page):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    script = (EXT / "read.js").read_text(encoding="utf-8")
    notes = []
    account = ""
    seen = set()
    # 新版笔记管理采用滚动加载，等到卡片数量变化后再检查下一批。
    cards = page.locator(".notes-container .note-card")
    for _ in range(20):
        count = cards.count()
        if not count or count >= 200:
            break
        total = page.get_by_text(re.compile(r"^全部\s*\d+$")).first
        if total.count() and count >= int(re.search(r"\d+", total.inner_text()).group()):
            break
        cards.last.scroll_into_view_if_needed(timeout=3000)
        try:
            cards.nth(count).wait_for(state="attached", timeout=6000)
        except BrowserTimeout:
            break
    for _ in range(20):
        if urlsplit(page.url).netloc != "creator.xiaohongshu.com" or not page.url.startswith(
            ORIGIN + "/"
        ):
            raise ValueError("创作平台已跳转，请重新登录")
        result = page.evaluate("() => {" + script + ";return readCreator()}")
        if result.get("error"):
            raise ValueError(result["error"])
        if result.get("account") and account and result["account"] != account:
            raise ValueError("翻页时账号变化，已停止")
        account = result.get("account") or account
        rows = result.get("notes", [])
        signature = str(rows)
        if signature in seen or not rows:
            break
        seen.add(signature)
        notes.extend(rows)
        nxt = page.locator(
            'button[aria-label="下一页"],button[title="下一页"],.ant-pagination-next:not(.ant-pagination-disabled) button'
        ).first
        if not nxt.is_visible() or not nxt.is_enabled():
            break
        nxt.click(timeout=3000)
        page.wait_for_timeout(1500)
    return {"account": account, "notes": notes}


# 只截取创作中心已渲染的封面，不保存第三方图片链接或登录参数。
def cache_covers(page, home, notes):
    folder = home / "xhs-covers"
    folder.mkdir(exist_ok=True)
    deadline = time.monotonic() + 30
    for note in notes:
        nid = note.get("id") or ""
        if time.monotonic() > deadline:
            break
        if not re.fullmatch("[a-f0-9]{24}", nid):
            continue
        target = folder / (nid + ".jpg")
        if target.exists():
            continue
        cover = page.locator(f'.note-card[data-impression*="{nid}"] .note-card__cover img').first
        try:
            if not cover.count():
                continue
            cover.scroll_into_view_if_needed(timeout=1200)
            if not cover.evaluate("e => e.complete && e.naturalWidth > 30"):
                cover.evaluate("e => Promise.race([e.decode().catch(()=>{}), new Promise(r=>setTimeout(r,2000))])")
            if cover.evaluate("e => e.complete && e.naturalWidth > 30"):
                raw = cover.screenshot(type="jpeg", quality=90, timeout=1500)
                target.with_suffix(".tmp").write_bytes(raw)
                target.with_suffix(".tmp").replace(target)
        except Exception:
            continue


# 打开独立的 Edge 用户目录，仅在本人主动绑定时显示交互窗口。
def _browse(home, interactive, stop):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("未安装工作台浏览器组件 playwright") from exc
    try:
        with sync_playwright() as driver:
            context = driver.chromium.launch_persistent_context(
                str((home / "xhs-browser").resolve()),
                channel="msedge",
                headless=not interactive,
                accept_downloads=False,
                timezone_id="Asia/Shanghai",
                locale="zh-CN",
                timeout=20000,
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(ORIGIN + "/new/note-manager", wait_until="domcontentloaded", timeout=25000)
                until = time.monotonic() + (300 if interactive else 40)
                navigated = False
                while time.monotonic() < until and not stop.is_set():
                    page.wait_for_timeout(1200)
                    if page.is_closed():
                        break
                    if not page.url.startswith(ORIGIN + "/"):
                        if interactive:
                            continue
                        raise ValueError("登录失效，请重新登录")
                    if (
                        re.search(r"登录|验证", page.title())
                        or page.get_by_text(
                            re.compile(r"^(扫码登录|验证码登录|安全验证|请先登录)$")
                        ).count()
                    ):
                        if interactive:
                            continue
                        raise ValueError("请重新登录或完成验证")
                    if not navigated and "/new/note-manager" not in page.url:
                        link = page.get_by_text(re.compile("^(笔记管理|作品管理|内容管理)$")).first
                        if link.is_visible():
                            link.click(timeout=4000)
                            navigated = True
                            page.wait_for_timeout(2000)
                            continue
                    if not navigated and not re.search("note|manage|data", urlsplit(page.url).path):
                        continue
                    result = read_pages(page)
                    if result["notes"] and result["account"]:
                        try:
                            cache_covers(page, home, result["notes"])
                        except OSError:
                            pass
                        return result
                raise ValueError("未识别账号或作品，请在登录窗口进入笔记管理，或使用 Chrome 扩展")
            finally:
                context.close()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("创作平台窗口已关闭、被占用或网络不可用，请重试") from exc


# 子进程限定缓存目录，避免系统临时目录权限异常影响工作台。
def browse(home, interactive, stop):
    cache = (home / "xhs-browser-tmp").resolve()
    cache.mkdir(exist_ok=True, parents=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "COMSPEC",
            "SYSTEMDRIVE",
            "USERDOMAIN",
            "USERNAME",
            "PROGRAMDATA",
            "HOMEDRIVE",
            "HOMEPATH",
            "PROCESSOR_ARCHITECTURE",
        }
    }
    env.update(TEMP=str(cache), TMP=str(cache), PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            str(Path(__file__).resolve()),
            str(home.resolve()),
            str(int(interactive)),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        while not stop.is_set():
            try:
                raw, _ = proc.communicate(timeout=1)
                payload = json.loads(raw.decode())
                if payload.get("error"):
                    raise ValueError(payload["error"])
                return payload
            except subprocess.TimeoutExpired:
                continue
        raise ValueError("采集已停止")
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait()


if __name__ == "__main__":
    try:
        print(json.dumps(_browse(Path(sys.argv[1]), sys.argv[2] == "1", threading.Event())))
    except ValueError as error:
        print(json.dumps({"error": str(error)}))

