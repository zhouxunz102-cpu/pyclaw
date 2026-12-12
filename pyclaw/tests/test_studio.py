"""桌面工作台隔离、图片与采集配置回归测试。"""

import base64
import io
import json
import os
import unittest
import urllib.request
from unittest.mock import patch

from pyclaw.desktop.installation import personal_gateway
from pyclaw.desktop.studio import preview, save_image, serve
from pyclaw.publish.note_tracking import NoteTracking

from .helpers import temp_dir


class TestStudio(unittest.TestCase):
    # 在空目录里检查网关令牌、来源和端口持久化。
    def test_bridge(self):
        with temp_dir() as home, patch.dict(os.environ, {"PYCLAW_XHS_METRICS_PORT": ""}):
            (home / "dist").mkdir()
            (home / "dist/index.html").write_text("test")
            with (
                patch("pyclaw.desktop.studio.UI", home),
                personal_gateway(home) as c,
                serve(c, home) as url,
            ):
                origin, token = url.split("/#")

                # 以窗口相同的协议请求本地桥。
                def rpc(action, data=None, source=origin, key=token):
                    req = urllib.request.Request(
                        origin + "/rpc",
                        json.dumps(dict(action=action, data=data)).encode(),
                        headers={"Authorization": "Bearer " + key, "Origin": source},
                    )
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                        req
                    ) as res:
                        return json.load(res)

                for kw in ({"source": "https://example.org"}, {"key": "bad"}):
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        rpc("info", **kw)
                    self.assertEqual(err.exception.code, 403)
                self.assertNotIn(c.token, str(rpc("info")))
                self.assertIn("sessions", rpc("/api/sessions"))
                with self.assertRaises(urllib.error.HTTPError):
                    rpc("port", "99999")
                rpc("port", "25432")
                self.assertEqual(NoteTracking(home).port, "25432")
                rpc("port", "")
                self.assertFalse(NoteTracking(home).port)

    # 验证图片去重、预览和文件边界。
    def test_preview(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("未安装 desktop-dnd")
        with temp_dir() as home:
            raw = io.BytesIO()
            Image.new("RGB", (20, 10)).save(raw, "PNG")
            encoded = "data:image/png;base64," + base64.b64encode(raw.getvalue()).decode()
            path = save_image(home, encoded)
            self.assertEqual(path, save_image(home, encoded))
            self.assertTrue(preview(home, path).startswith("data:image/jpeg"))
            with self.assertRaises(ValueError):
                preview(home, home / "secret.png")

    # 仅独立提供的关键词交由公网检索。
    def test_personal_public_query(self):
        with temp_dir() as home, personal_gateway(home) as client:
            with patch("pyclaw.gateway.server.search_context", return_value=("", [], "")) as search:
                events = dict(client.stream_chat("agent:main:studio", "内部说明", "外部关键词"))
                self.assertIn("done", events)
                self.assertEqual(search.call_args.args[0], "外部关键词")
