"""订单物流：状态映射、卡片结构、工具闸门、离线演示闭环。"""

from __future__ import annotations

import json
import unittest
from datetime import date

from pyclaw.agent.types import ToolCall
from pyclaw.gateway.webchat import WEBCHAT_HTML, webchat_page
from pyclaw.llm.mock import MockProvider
from pyclaw.orders.providers import (
    ConnectorHub,
    OrderConnector,
    get_shipment,
    lookup,
    mock_shipments,
    parse_model_payload,
)
from pyclaw.orders.router import classify_message
from pyclaw.orders.schema import map_store_status, validate_shipment

from .helpers import TempHome, tool_context


TODAY = "2026-12-08"


class TestStatusMapping(unittest.TestCase):
    def test_chinese_store_phrases(self) -> None:
        cases = {
            "交易成功": "delivered",
            "已签收": "delivered",
            "已收货": "delivered",
            "卖家已发货": "in_transit",
            "运输中": "in_transit",
            "派送中": "in_transit",
            "待收货": "in_transit",
            "待取件": "in_transit",
            "待发货": "placed",
            "交易关闭": "cancelled",
            "物流异常": "delayed",
            "今日派送": "arriving_today",
        }
        for status, stage in cases.items():
            self.assertEqual(map_store_status(status, today=TODAY), stage, status)

    def test_pickup_today_is_arriving(self) -> None:
        self.assertEqual(
            map_store_status("待取件（中通快递）", expected_date=TODAY, today=TODAY),
            "arriving_today",
        )
        self.assertEqual(
            map_store_status("待取件（中通快递）", context="您的包裹今日已到达代收点", today="2026-12-01"),
            "arriving_today",
        )
        self.assertEqual(
            map_store_status("待取件（中通快递）", expected_date="2026-12-10", today=TODAY),
            "in_transit",
        )

    def test_unknown_status_is_not_invented(self) -> None:
        self.assertIsNone(map_store_status("商家正在处理"))
        self.assertIsNone(map_store_status(""))

    def test_pending_receipt_is_not_delivered(self) -> None:
        self.assertNotEqual(map_store_status("待收货"), "delivered")


class TestShipmentSchema(unittest.TestCase):
    def test_mock_cards_validate(self) -> None:
        cards = mock_shipments(date(2026, 12, 8))
        self.assertEqual(len(cards), 2)
        pickup = cards[0]
        transit = cards[1]
        self.assertEqual(validate_shipment(pickup), [])
        self.assertEqual(validate_shipment(transit), [])
        self.assertEqual(pickup["stage"], "arriving_today")
        self.assertEqual(pickup["status"], "待取件（中通快递）")
        self.assertEqual(pickup["pickupHint"], "取件后五位 57962")
        self.assertIn("代收点", pickup["lastScan"]["place"])
        self.assertNotIn("number", pickup["tracking"])
        self.assertNotIn("url", pickup["tracking"])
        self.assertNotIn("javascript", json.dumps(pickup, ensure_ascii=False))
        self.assertEqual(transit["stage"], "in_transit")
        self.assertEqual(transit["tracking"]["number"], "DEMO-YT-3129084412")
        self.assertNotIn("url", transit["tracking"])
        self.assertEqual(pickup["source"], "mock")
        self.assertTrue(pickup["items"][0]["imageUrl"].startswith("data:image/"))

    def test_rejects_bad_stage_and_blank_tracking_number(self) -> None:
        card = dict(mock_shipments(date(2026, 12, 8))[1])
        card["stage"] = "shipped"
        self.assertTrue(any("stage" in err for err in validate_shipment(card)))
        broken = dict(mock_shipments(date(2026, 12, 8))[1])
        broken["tracking"] = dict(broken["tracking"])
        broken["tracking"]["number"] = "  "
        self.assertTrue(any("tracking.number" in err for err in validate_shipment(broken)))
        broken["tracking"]["url"] = "javascript:alert(1)"
        self.assertTrue(any("tracking.url" in err for err in validate_shipment(broken)))


class TestRouter(unittest.TestCase):
    def test_order_phrases(self) -> None:
        for text in ("最近淘宝买的东西到了吗", "我的快递到哪了", "订单物流", "查一下最近快递"):
            decision = classify_message(text)
            self.assertEqual(decision.kind, "orders", text)
            self.assertEqual(decision.action, "lookup", text)

    def test_gates_and_chat(self) -> None:
        self.assertEqual(classify_message("帮我确认收货").action, "confirm_receipt")
        self.assertEqual(classify_message("取消这个订单").action, "cancel")
        self.assertEqual(classify_message("这个淘宝订单帮我付款").action, "pay")
        self.assertEqual(classify_message("登录淘宝看订单").action, "sign_in")
        self.assertEqual(classify_message("看看发货邮件").action, "email")
        self.assertEqual(classify_message("列出当前目录").kind, "chat")
        self.assertEqual(classify_message("搜索 python asyncio").kind, "chat")


class _DeskConnector(OrderConnector):
    name = "desk"

    def search(self, query: str) -> list[dict]:
        return [
            {
                "merchant": {"name": "京东", "url": "https://www.jd.com"},
                "orderNumber": "DEMO-JD-1",
                "status": "待发货",
                "expectedDeliveryDate": None,
                "items": [{"title": "数据线", "quantity": 1}],
                "source": "mock",
            }
        ]


class TestLookupPipeline(unittest.TestCase):
    def test_auto_uses_mock_when_nothing_connected(self) -> None:
        payload = lookup("查一下最近快递", source="auto", email_connected=False, today=date(2026, 12, 8))
        self.assertEqual(payload["kind"], "shipments")
        self.assertEqual(payload["source"], "mock")
        self.assertEqual(len(payload["shipments"]), 2)

    def test_email_preferred_when_connected(self) -> None:
        payload = lookup("耳机", source="auto", email_connected=True, today=date(2026, 12, 8))
        self.assertEqual(payload["source"], "email")
        self.assertEqual(payload["shipments"][0]["orderNumber"], "DEMO-TB-20261208-158")
        self.assertNotIn("number", payload["shipments"][0]["tracking"])

    def test_store_connector_before_mock(self) -> None:
        hub = ConnectorHub()
        hub.register(_DeskConnector())
        payload = lookup("数据线", source="auto", hub=hub, today=date(2026, 12, 8))
        self.assertEqual(payload["shipments"][0]["orderNumber"], "DEMO-JD-1")
        self.assertEqual(payload["shipments"][0]["stage"], "placed")

    def test_browser_is_sign_in_gate(self) -> None:
        payload = lookup("打开淘宝订单页", source="browser")
        self.assertEqual(payload["kind"], "needs_sign_in")
        self.assertTrue(payload["needs_sign_in"])
        self.assertFalse(payload["performed"])
        self.assertEqual(payload["method"], "qr")
        captcha = lookup("淘宝订单验证码", source="auto")
        self.assertEqual(captcha["method"], "captcha")

    def test_mutate_is_not_performed(self) -> None:
        payload = lookup("确认收货")
        self.assertEqual(payload["kind"], "needs_approval")
        self.assertEqual(payload["action"], "confirm_receipt")
        self.assertFalse(payload["performed"])

    def test_unknown_tracking_number_is_not_invented(self) -> None:
        payload = get_shipment(tracking_number="NOT-A-REAL-WAYBILL")
        self.assertEqual(payload["shipments"], [])
        self.assertIn("不会编造", payload["note"])
        blob = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("待取件", blob)
        self.assertNotIn("运输中", blob)

    def test_known_demo_tracking_number(self) -> None:
        payload = get_shipment(tracking_number="DEMO-YT-3129084412", today=date(2026, 12, 8))
        self.assertEqual(payload["shipments"][0]["orderNumber"], "DEMO-TB-20261203-881")


class TestOrderTools(unittest.TestCase):
    def setUp(self) -> None:
        self.home = TempHome()
        self.addCleanup(self.home.cleanup)
        self.runtime = self.home.runtime()
        self.ctx = tool_context(self.runtime)
        self.events: list = []
        self.ctx.on_event = self.events.append

    def call(self, name: str, **args):
        return self.runtime.registry.execute(ToolCall(id="o1", name=name, arguments=args), self.ctx)

    def test_lookup_tool_emits_cards(self) -> None:
        result = self.call("lookup_orders", query="查一下最近快递")
        self.assertTrue(result.ok, result.content)
        self.assertEqual(result.display, "shipments")
        self.assertEqual(len(result.meta["cards"]), 2)
        for card in result.meta["cards"]:
            self.assertEqual(validate_shipment(card), [])
        payload = parse_model_payload(result.content)
        self.assertEqual(payload["kind"], "shipments")
        after = [event for event in self.events if event.type == "tool.after"]
        self.assertTrue(after)
        self.assertEqual(after[-1].data["display"], "shipments")
        self.assertEqual(after[-1].data["cards"][0]["pickupHint"], "取件后五位 57962")

    def test_search_mail_disconnected(self) -> None:
        result = self.call("search_mail", query="快递")
        self.assertTrue(result.ok)
        self.assertFalse(result.meta["connected"])
        self.assertIn("尚未连接邮箱", result.content)

    def test_order_action_does_not_execute(self) -> None:
        for action in ("confirm_receipt", "cancel", "pay"):
            result = self.call("order_action", action=action, order_number="DEMO-TB-20261208-158")
            self.assertTrue(result.ok)
            self.assertEqual(result.display, "gate")
            self.assertFalse(result.meta["gate"]["performed"])
            self.assertEqual(result.meta["gate"]["action"], action)

    def test_skill_and_route_are_wired(self) -> None:
        skill = self.runtime.skills.get("orders-tracking")
        self.assertIsNotNone(skill)
        assert skill is not None
        self.assertIn("lookup_orders", skill.body)
        self.assertIn("orders-tracking", self.runtime.skills.index_text())
        window = self.runtime.agent.build_context(
            session_key=self.runtime.default_session,
            query="查一下最近快递",
        )
        self.assertIn("任务路由", window.messages[0].content)
        self.assertIn("不要编造运单号", window.messages[0].content)

    def test_mock_loop_renders_reply(self) -> None:
        provider = MockProvider()
        call = provider._decide_tool("查一下最近快递", {"lookup_orders", "list_dir"})
        assert call is not None
        self.assertEqual(call.name, "lookup_orders")
        plain = provider._decide_tool("列出当前目录", {"lookup_orders", "list_dir"})
        assert plain is not None
        self.assertEqual(plain.name, "list_dir")

        events: list = []
        result = self.runtime.chat("查一下最近快递", on_event=events.append, stream=False)
        self.assertEqual(result.error, "")
        self.assertGreaterEqual(result.tool_calls, 1)
        self.assertIn("待取件", result.reply)
        self.assertIn("DEMO-TB-20261208-158", result.reply)
        self.assertTrue(any(event.type == "route.classified" for event in events))
        cards = [
            event.data["cards"]
            for event in events
            if event.type == "tool.after" and event.data.get("display") == "shipments"
        ]
        self.assertEqual(len(cards), 1)
        self.assertEqual(validate_shipment(cards[0][0]), [])


class TestWebChatCards(unittest.TestCase):
    def test_page_has_shipment_renderer(self) -> None:
        self.assertIn("ship-card", WEBCHAT_HTML)
        self.assertIn("renderShipments", WEBCHAT_HTML)
        self.assertIn("arriving_today", WEBCHAT_HTML)
        self.assertIn("needs_sign_in", WEBCHAT_HTML)
        page = webchat_page()
        self.assertIn("DEMO-TB-20261208-158", page)
        self.assertIn("取件后五位 57962", page)
        self.assertNotIn("const DEMO_SHIPMENTS = null;", page)


if __name__ == "__main__":
    unittest.main()
