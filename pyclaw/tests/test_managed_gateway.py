"""真实本地 HTTP 请求覆盖多用户身份和资源权限。"""

from __future__ import annotations

import json
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import ANY, patch

from pyclaw.gateway.server import GatewayServer

from .helpers import TempHome


class TestManagedGateway(unittest.TestCase):
    # 创建两个部门与三种数据访问范围。
    def setUp(self) -> None:
        home = TempHome()
        self.addCleanup(home.cleanup)
        runtime = home.runtime(gateway={"managed_access": True, "token": "legacy"}, features={"team": True})
        self.gateway = GatewayServer(runtime, host="127.0.0.1", port=0)
        self.admin = self.gateway.managed.store.bootstrap("管理员")["token"]
        self.gateway.start(block=False)
        self.addCleanup(self.gateway.stop)
        self.base = self.gateway.url
        self.finance_dept = self.admin_post("departments", {"name": "财务"})["id"]
        ops_dept = self.admin_post("departments", {"name": "运营"})["id"]
        self.finance_id, self.finance = self.new_user("普通财务", self.finance_dept)
        self.ops_id, self.ops = self.new_user("运营用户", ops_dept)
        self.payroll_id, self.payroll = self.new_user("薪资专员", self.finance_dept)
        self.kb = self.resource("knowledge_base", "财务知识库")
        self.budget = self.resource("document", "预算汇总", self.kb, "预算 123")
        self.salary = self.resource("document", "薪资明细", self.kb, "薪资秘密 456", inherit=False)
        self.permission(self.kb, self.finance_dept, "department", "write")
        self.permission(self.salary, self.payroll_id, "user", "read")
        self.permission(self.budget, ops_dept, "department", "read")

    # 发送带个人令牌的请求并返回状态码及正文。
    def request(self, path, token=None, data=None, method=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data).encode("utf-8")
        req = urllib.request.Request(self.base + path, headers=headers, data=data, method=method)
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read().decode("utf-8")
            return response.code, json.loads(body) if "application/json" in response.headers["Content-Type"] else body

    # 通过管理端创建实体或更新成员。
    def admin_post(self, path, data):
        status, result = self.request("/api/admin/" + path, self.admin, data)
        self.assertEqual(status, 200, result)
        return result

    # 创建用户、加入部门并签发个人令牌。
    def new_user(self, name, department):
        user_id = self.admin_post("users", {"name": name})["id"]
        self.admin_post("members", {"user_id": user_id, "department_id": department})
        return user_id, self.admin_post("tokens", {"user_id": user_id})["token"]

    # 创建容器或具体资源并返回 ID。
    def resource(self, kind, name, parent=None, content="", inherit=True):
        data = {"kind": kind, "name": name, "content": content, "inherit": inherit}
        if parent:
            data["parent_id"] = parent
        status, result = self.request("/api/resources", self.admin, data)
        self.assertEqual(status, 201, result)
        return result["id"]

    # 为资源设置用户或部门角色。
    def permission(self, resource, principal, kind, role):
        status, body = self.request(f"/api/resources/{resource}/permissions", self.admin,
                                    {"principal_type": kind, "principal_id": principal, "role": role})
        self.assertEqual(status, 200, body)

    # 验证共享和 URL 令牌失效，用户身份及管理权限按个人校验。
    def test_identity_and_token_revocation(self):
        self.assertEqual(self.request("/api/me", "legacy")[0], 401)
        self.assertEqual(self.request(f"/api/me?token={self.ops}")[0], 401)
        self.assertEqual(self.request("/api/me", self.ops)[1]["id"], self.ops_id)
        self.assertEqual(self.request("/api/admin/users", self.ops)[0], 403)
        token = self.admin_post("tokens", {"user_id": self.ops_id, "days": 1})
        self.admin_post("revoke_token", {"id": token["id"]})
        self.assertEqual(self.request("/api/me", token["token"])[0], 401)
        self.admin_post("user_status", {"user_id": self.ops_id, "active": False})
        self.assertEqual(self.request("/api/me", self.ops)[0], 401)

    # 验证知识库继承、敏感文档单独授权，以及读写管理权限区别。
    def test_document_access_search_and_roles(self):
        path = f"/api/resources/{self.salary}"
        self.assertEqual(self.request(path, self.finance)[0], 404)
        self.assertEqual(self.request(path, self.ops)[0], 404)
        self.assertEqual(self.request(path, self.payroll)[1]["content"], "薪资秘密 456")
        search = "/api/resources?q=" + urllib.parse.quote("薪资")
        self.assertEqual(self.request(search, self.finance)[1]["items"], [])
        self.assertEqual([row["id"] for row in self.request(search, self.payroll)[1]["items"]],
                         [self.salary])
        budget = f"/api/resources/{self.budget}"
        self.assertEqual(self.request(budget, self.ops)[0], 200)
        self.assertEqual(self.request(budget, self.ops, {"content": "越权修改"})[0], 404)
        self.assertEqual(self.request(budget, self.finance, {"content": "已更新预算"})[0], 200)
        self.assertEqual(self.request(budget + "/permissions", self.ops)[0], 404)
        self.assertEqual(self.request(budget + "/permissions", self.admin)[1]["items"][0]["role"], "read")
        self.assertEqual(self.request(budget + "/permissions", self.finance, {
            "principal_type": "user", "principal_id": self.ops_id, "role": "manage",
        })[0], 404)

    # 验证数据集导出和直接读取应用相同的逐记录权限。
    def test_export_filters_records(self):
        dataset = self.resource("dataset", "部门数据集")
        visible = self.resource("record", "普通记录", dataset, "可见数据")
        hidden = self.resource("record", "敏感记录", dataset, "仅授权人员", inherit=False)
        self.permission(dataset, self.finance_dept, "department", "read")
        self.permission(hidden, self.payroll_id, "user", "read")
        path = f"/api/resources/{dataset}/export"
        self.assertEqual({row["id"] for row in self.request(path, self.finance)[1]["items"]}, {visible})
        self.assertEqual({row["id"] for row in self.request(path, self.payroll)[1]["items"]},
                         {visible, hidden})
        self.assertEqual(self.request(path, self.ops)[0], 404)

    # 验证问答只获得授权片段，且撤权后旧会话不会回灌已撤销内容。
    def test_agent_retrieval_isolation_and_revocation(self):
        data = {"message": "搜索预算", "session": "test-user-session"}
        _, response = self.request("/api/chat", self.finance, data)
        self.assertEqual(response["error"], "")
        self.assertIn("预算 123", response["reply"])
        self.assertEqual(response["tool_calls"], 1)
        self.assertEqual(self.request("/api/sessions/test-user-session/messages", self.ops)[1]["messages"], [])
        self.assertFalse(self.request("/api/sessions/test-user-session", self.ops, method="DELETE")[1]["deleted"])
        self.assertTrue(self.request("/api/sessions/test-user-session/messages", self.finance)[1]["messages"])
        _, restricted = self.request("/api/chat", self.finance, {"message": "搜索薪资"})
        self.assertNotIn("薪资秘密", restricted["reply"])
        _, stream = self.request("/api/chat/stream", self.payroll, {"message": "搜索薪资"})
        self.assertIn("薪资秘密", stream)
        self.admin_post("members", {"user_id": self.finance_id, "department_id": self.finance_dept,
                                    "enabled": False})
        self.assertEqual(self.request(f"/api/resources/{self.budget}", self.finance)[0], 404)
        self.assertEqual(self.request("/api/sessions/test-user-session/messages", self.finance)[1]["messages"], [])
        _, again = self.request("/api/chat", self.finance, data)
        self.assertNotIn("预算 123", again["reply"])

    # 验证受管对话不能从通用工具、共享配置或全局事件接口旁路读取。
    def test_managed_disables_bypass_surfaces(self):
        _, body = self.request("/api/tools", self.finance)
        self.assertEqual([tool["name"] for tool in body["tools"]], ["knowledge_search"])
        for path in ("/api/config", "/api/events", "/api/approvals", "/api/cron"):
            self.assertEqual(self.request(path, self.finance)[0], 404)

    # 验证同轮两类检索可用，公网只接收显式关键词且失败不会中止内部检索。
    def test_public_search_only_receives_explicit_query(self):
        source = {"title": "公开预算指南", "url": "https://example.com/guide", "snippet": "公开说明"}
        data = {"message": "搜索预算", "public_query": "公开预算标准"}
        module = "pyclaw.gateway.public_search.public_search"
        runtime = self.gateway.managed.runtime_for(self.gateway.managed.store.authenticate(self.finance))
        with patch(module, return_value=[source]) as search, patch.object(
            runtime.provider, "complete", wraps=runtime.provider.complete
        ) as complete:
            status, result = self.request("/api/chat", self.finance, data)
            self.assertEqual(status, 200)
            search.assert_called_once_with("公开预算标准", ANY)
            self.assertEqual(result["public_search"]["sources"], [source])
            self.assertIn("预算 123", result["reply"])
            inputs = complete.call_args.args[0]
            self.assertTrue(any("公开说明" in message.content for message in inputs))
            self.assertTrue(any("预算 123" in message.content for message in inputs))
        with patch(module, side_effect=OSError) as search:
            _, stream = self.request("/api/chat/stream", self.finance, data)
            search.assert_called_once_with("公开预算标准", ANY)
            self.assertIn("公网搜索暂不可用", stream)
            self.assertIn("预算 123", stream)
        with patch(module) as search:
            self.request("/api/chat", self.finance, {"message": "搜索预算"})
            search.assert_not_called()
