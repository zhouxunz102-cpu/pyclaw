"""离线剧本模型：不需要网络和 API Key，也能完整体验 agent 的「工具循环」。

它为什么重要？
    学习 agent 最难的地方是「看不见模型在想什么」。真实模型有网络延迟、要花钱、
    行为还不确定。MockProvider 用确定性规则模拟一次工具调用与最终回答，
    让 `python -m pyclaw chat` 开箱即用，也让单元测试可以断言完整循环。

它怎么工作？
    看最后一条消息：
        - 是 user：按关键词决定「先调哪个工具」；没有关键词就直接回复。
        - 是 tool：把工具结果整理成一句人类可读的总结（这一步相当于模型的
          「读完工具结果再回答」）。
    这样一轮用户请求会自然走完 user → assistant(tool_call) → tool → assistant(text)。
"""

from __future__ import annotations

import json
import re
import threading

from ..agent.types import LLMResponse, Message, ToolCall
from ..orders.router import classify_message
from .base import DeltaCallback, LLMProvider

_HELP = """我是 PyClaw 的**离线演示模型**（mock provider），没有连接真实大模型。

我可以演示完整的工具调用循环，你可以试试：
  - `列出当前目录`            → 调 list_dir
  - `读一下 README.md`        → 调 read_file
  - `搜索 python asyncio`     → 调 web_search（需要联网）
  - `记住 我的项目叫 PyClaw`   → 调 memory_write
  - `查一下最近快递`          → 调 lookup_orders（物流卡片）
  - `帮我把这篇发小红书`      → 调 prepare_publish（发布前确认卡）
  - `现在几点`                → 调 exec

要接真实模型，把配置里的 agent.provider 改成 deepseek（或 openai/ollama），
并设置对应环境变量即可，详见 README「接入真实模型」一节。"""


class MockProvider(LLMProvider):
    """确定性剧本模型。"""

    name = "mock"

    # 设置离线模型的名称和生成参数。
    def __init__(self, model: str = "mock-1", temperature: float = 0.0, max_tokens: int = 2048):
        super().__init__(model=model, temperature=temperature, max_tokens=max_tokens)

    # 报告当前模型提供方是否支持流式输出。
    @property
    def supports_stream(self) -> bool:
        return True

    # 根据固定规则生成离线文本回复或工具请求。
    def complete(
        self,
        messages: list[Message],
        tools: list[dict] | None = None,
        *,
        request_extras: dict | None = None,
        on_delta: DeltaCallback | None = None,
        on_reasoning: DeltaCallback | None = None,
        on_search_event: object | None = None,
        abort: threading.Event | None = None,
    ) -> LLMResponse:
        available = {self._tool_name(t) for t in (tools or [])}
        last = messages[-1] if messages else Message.user("")

        if last.role == "tool":
            if last.name == "channel_search" and "gmail_read" in available:
                query = next((item.content for item in reversed(messages) if item.role == "user"), "")
                if re.search(r"正文|总结|\bread\b|summari[sz]e", query, re.IGNORECASE):
                    try:
                        rows = json.loads(last.content)
                        identifier = rows[0]["id"] if rows else ""
                    except (ValueError, IndexError, TypeError, KeyError):
                        identifier = ""
                    if identifier:
                        call = ToolCall(id="mock_gmail_read", name="gmail_read", arguments={"message_id": identifier})
                        return self._maybe_stream("", [call], on_delta)
            reply = self._summarize_tool_output(last)
        elif last.role == "user":
            call = self._decide_tool(last.content, available)
            if call is not None:
                # 先「说一句」再调用工具，模拟真实模型的行为
                return self._maybe_stream("好的，我来处理。", [call], on_delta)
            reply = self._plain_reply(last.content)
        else:
            reply = "（mock）我收到了上下文，但这是演示模型，只能做简单回应。"

        return self._maybe_stream(reply, [], on_delta)

    # -- 内部 ---------------------------------------------------------------

    # 从工具描述中提取名称。
    @staticmethod
    def _tool_name(spec: dict) -> str:
        return str((spec.get("function") or {}).get("name") or "")

    # 按小块回调，模拟流式输出；无回调时一次性返回。
    def _maybe_stream(
        self, text: str, tool_calls: list[ToolCall], on_delta: DeltaCallback | None
    ) -> LLMResponse:
        """按小块回调，模拟流式输出；无回调时一次性返回。"""
        if on_delta and text:
            # 按标点/换行切块，看起来更像真流式
            for piece in re.findall(r"[^\n。！？!?]{1,12}[。！？!?]?|\n", text):
                if piece:
                    on_delta(piece)
        return LLMResponse(
            content=text,
            tool_calls=tool_calls,
            finish_reason="tool_calls" if tool_calls else "stop",
            usage={},
            model=self.model,
        )

    # 按关键词挑一个工具。故意做得很朴素——它只是演示用。
    def _decide_tool(self, text: str, available: set[str]) -> ToolCall | None:
        """按关键词挑一个工具。故意做得很朴素——它只是演示用。"""
        text_l = (text or "").lower()

        # 在指定工具可用时构建调用。
        def pick(name: str, args: dict) -> ToolCall | None:
            if name not in available:
                return None
            return ToolCall(id=f"mock_{name}", name=name, arguments=args, raw_arguments="")

        if "xiaohongshu_read_notes" in available and "小红书" in text and re.search("数据|统计|阅读量|读取|表现|查看|同步|分析",text):
            return pick("xiaohongshu_read_notes",{"refresh":True})
        decision = classify_message(text)
        if decision.kind == "orders":
            if decision.action in ("confirm_receipt", "cancel", "pay"):
                args: dict = {"action": decision.action}
                if decision.order_number:
                    args["order_number"] = decision.order_number
                chosen = pick("order_action", args)
            elif decision.action == "sign_in":
                chosen = pick("lookup_orders", {"query": text, "source": "browser"})
            elif decision.action == "email":
                chosen = pick("search_mail", {"query": text})
            else:
                chosen = pick("lookup_orders", {"query": text, "source": "auto"})
            if chosen is not None:
                return chosen

        if "channel_search" in available:
            query = re.sub(r"^(?:搜索|搜一下|查询|search)\s*", "", text).strip()
            return pick("channel_search", {"query": query})
        if "knowledge_search" in available:
            query = re.sub(r"^(?:搜索|搜一下|查询|search)\s*", "", text).strip()
            return pick("knowledge_search", {"query": query})
        if any(k in text_l for k in ("列出", "目录", "ls", "文件列表")):
            return pick("list_dir", {"path": "."})
        m = re.search(r"(?:读一下|读取|打开|read|cat)\s*[《\"']?([^\s，。\"'》]+)", text)
        if m:
            return pick("read_file", {"path": m.group(1)})
        m = re.search(r"(?:搜索|搜一下|search)\s*(.+)", text)
        if m:
            return pick("web_search", {"query": m.group(1).strip()})
        m = re.search(r"(?:记住|记一下|remember)\s*(.+)", text)
        if m:
            return pick("memory_write", {"text": m.group(1).strip()})
        if any(k in text_l for k in ("几点", "时间", "date", "time")):
            return pick("exec", {"command": "echo %DATE% %TIME%"})
        pub = _publish_call(text, pick)
        if pub is not None:
            return pub
        if "compare_publish_work" in available and re.search(
            r"四平台对比|同一作品|对比图|平台对比图",
            text or "",
        ):
            return pick("compare_publish_work", {"work_id": "demo-work-001", "include_demo": True})
        if "analyze_publish_heat" in available and re.search(
            r"热度|数据复盘|哪个平台更火|发布表现|播放.*变化|点赞.*变化",
            text or "",
        ):
            return pick("analyze_publish_heat", {"days": 30, "include_demo": True})
        if "infer_audience_from_hits" in available and re.search(
            r"爆款|观众画像|推断.*观众|画像.*数据|从历史.*画像",
            text or "",
        ):
            return pick(
                "infer_audience_from_hits",
                {"days": 90, "include_demo": True, "apply": bool(re.search(r"写回|更新|保存", text or ""))},
            )
        return None

    # 工具结果 → 回答。真实模型在这里会做归纳，mock 只做转述。
    def _summarize_tool_output(self, msg: Message) -> str:
        """工具结果 → 回答。真实模型在这里会做归纳，mock 只做转述。"""
        body = (msg.content or "").strip()
        if not body:
            return "工具没有返回内容。"
        if body.startswith("错误："):
            return f"{body}\n\n（演示模型不会自动重试；真实模型通常会根据错误调整参数再试一次。）"
        if msg.name == "xiaohongshu_read_notes":
            data=json.loads(body)
            lines=["**小红书作品** · 数据时间 "+data["as_of"],"","| 笔记 | 阅读 | 点赞 | 收藏 | 评论 | 分享 |","|---|---:|---:|---:|---:|---:|"]
            for item in data["notes"]:
                title=re.sub(r"[\\|\[\]\n]"," ",item["title"])
                values=[str(item["metrics"].get(k,"—")) for k in ("views","likes","collects","comments","shares")]
                lines.append("| "+" | ".join([title,*values])+" |")
            return "\n".join(lines)
        if msg.name == "compare_publish_work" or "publish_compare" in body[:800]:
            return "四平台对比图已展示：柱形是最新热度/阅读/点赞，折线是近几日走势。用同一 work_id 持续录入会更准。"
        if msg.name == "analyze_publish_heat" or "publish_heat" in body[:800]:
            return (
                "各平台热度对比已生成在卡片里。数据来自本地快照记录；"
                "发布后可在各平台后台抄数据，用 record_publish_metrics 继续追加曲线。"
            )
        if msg.name == "prepare_publish" or "publish_confirm" in body[:800] or "publish_work" in body[:800]:
            return (
                "已生成发布前确认卡（多平台会并排展示）。请每个平台分别勾选核对，再点「去打开发布页」；"
                "最后一步要在平台界面本人点击发布，我不会代发。"
            )
        if msg.name == "order_action" or "needs_approval" in body[:800]:
            return "确认收货、取消订单和付款需要你本人在商家页面操作。我没有代为执行。"
        if msg.name in ("lookup_orders", "get_shipment_status") and "needs_sign_in" in body[:800]:
            return "查看真实订单页需要你本人登录（扫码或验证码）。我没有登录，也没有编造物流。"
        if msg.name in ("lookup_orders", "get_shipment_status", "search_mail"):
            bullets = [ln for ln in body.splitlines() if ln.startswith("- ")]
            head = body.split("```", 1)[0].strip()
            if bullets:
                return (
                    "查到这些物流。聊天里的卡片是同一份数据；以 DEMO- 开头的单号是演示数据，不是实时淘宝订单：\n\n"
                    + "\n".join(bullets)
                )
            return head or "没有查到物流记录，我不会编造运单号。"
        lines = body.splitlines()
        shown = "\n".join(lines[:20])
        more = f"\n…（共 {len(lines)} 行，已截断展示）" if len(lines) > 20 else ""
        return f"我调用了工具 `{msg.name}`，结果如下：\n\n```\n{shown}\n```{more}\n\n以上就是结果。"

    # 为未匹配工具的消息生成离线回复。
    @staticmethod
    def _plain_reply(text: str) -> str:
        if not text.strip():
            return _HELP
        return _HELP


def _publish_call(text: str, pick) -> ToolCall | None:
    """离线演示：识别发稿意图并生成发布前确认卡。"""
    if not re.search(
        r"发布|发稿|发一篇|发到|发微博|发抖音|发小红书|发b站|发B站|bilili|分平台|差异化",
        text or "",
        re.I,
    ):
        return None
    adapt = bool(
        re.search(r"人设|画像|分平台|差异化|观众|平台人设", text or "", re.I)
    )
    platform = "xiaohongshu"
    if re.search(r"微博|weibo", text, re.I):
        platform = "weibo"
    elif re.search(r"抖音|douyin", text, re.I):
        platform = "douyin"
    elif re.search(r"b站|bilibili|哔哩", text, re.I):
        platform = "bilibili"
    elif re.search(r"小红书|xhs|xiaohongshu", text, re.I):
        platform = "xiaohongshu"
    args = {
        "platforms": [platform, "weibo", "douyin", "bilibili"],
        "title": "演示稿件标题",
        "body": "这是离线演示用的正文。真实使用时请把要发的标题与正文交给模型。",
        "account": "@演示账号",
        "tags": ["演示", "PyClaw"],
    }
    if adapt:
        args["adapt_from_personas"] = True
    return pick("prepare_publish", args)
