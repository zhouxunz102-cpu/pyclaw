"""只读渠道操作，返回本轮问答需要的少量文本。"""

from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import quote, urlencode

from ..util import html_to_text, truncate
from .channel_providers import ChannelError, _call, top_call


TAOBAO_STATUS = {
    "待付款": "WAIT_BUYER_PAY",
    "待发货": "WAIT_SELLER_SEND_GOODS",
    "待收货": "WAIT_BUYER_CONFIRM_GOODS",
    "已签收": "TRADE_BUYER_SIGNED",
    "已完成": "TRADE_FINISHED",
    "已关闭": "TRADE_CLOSED",
    "交易关闭": "TRADE_CLOSED_BY_TAOBAO",
}


GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_ITEMS = 6
BODY_LIMIT = 3500
READ_CHANNELS = {
    "taobao": "查询近三个月内、当前授权买家的淘宝订单。query 可留空，或填写待付款、待发货、待收货、已完成、已关闭，也可填写商品标题中的词。",
    "gmail": "按 Gmail 搜索语法查找邮件，例如 from:billing@example.com newer_than:14d；再用消息 ID 读正文。",
    "slack": "在 query 中填写 Slack 频道或会话 ID，查看近期消息。",
    "discord": "在 query 中填写 Discord 数字频道 ID，查看近期消息。",
    "googlechat": "留空列出 Google Chat 空间，或在 query 中填写 spaces/…，查看近期消息。",
    "msteams": "留空列出已加入的团队，或在 query 中填写 team_id/channel_id，查看近期消息。",
    "matrix": "在 query 中填写 Matrix 房间 ID（以 ! 开头），查看近期消息。",
}


# 只从 MIME 文本部分取正文，不获取附件或外部资源。
def _gmail_body(part: dict, depth: int = 0) -> tuple[str, str]:
    if depth > 5 or not isinstance(part, dict) or part.get("filename"):
        return "", ""
    mime = part.get("mimeType", "")
    body = part.get("body", {})
    raw = body.get("data") if isinstance(body, dict) else None
    if mime in {"text/plain", "text/html"} and isinstance(raw, str):
        chunk = raw[:32768]
        try:
            decoded = base64.urlsafe_b64decode(chunk + "=" * (-len(chunk) % 4)).decode("utf-8", "replace")
        except (ValueError, binascii.Error):
            return "", ""
        return (decoded, "") if mime == "text/plain" else ("", html_to_text(decoded))
    plain, html = [], []
    for child in (part.get("parts") or [])[:16]:
        text, fallback = _gmail_body(child, depth + 1)
        if text:
            plain.append(text)
        if fallback:
            html.append(fallback)
    return "\n".join(plain), "\n".join(html)


# 将 Gmail 响应投影为允许模型读取的字段。
def _gmail_message(token: str, identifier: str, *, full: bool) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", identifier):
        raise ValueError("请输入有效的 Gmail 邮件 ID")
    projection = "full" if full else "metadata"
    response = _call(f"{GMAIL}/messages/{identifier}?format={projection}", token=token)
    payload = response.get("payload") or {}
    header_map = {item.get("name", "").lower(): item.get("value", "")
                  for item in payload.get("headers") or [] if isinstance(item, dict)}
    result = {key: truncate(str(header_map.get(key, "")), 400) for key in ("from", "subject", "date")}
    result.update(id=identifier, snippet=truncate(str(response.get("snippet") or ""), 280))
    if full:
        text, fallback = _gmail_body(payload)
        result["body"] = truncate((text or fallback or result["snippet"]).strip(), BODY_LIMIT)
    return result


# 读取 Gmail 搜索结果，每条仅附必要的元数据和摘要。
def _gmail_search(token: str, query: str, limit: int) -> list[dict]:
    args = {"maxResults": limit}
    if query:
        args["q"] = query
    response = _call(GMAIL + "/messages?" + urlencode(args), token=token)
    return [
        _gmail_message(token, str(item["id"]), full=False)
        for item in (response.get("messages") or [])[:limit]
        if isinstance(item, dict) and item.get("id")
    ]


# 生成固定目标的历史读取请求，用户输入只进入编码后的参数。
def _messages(channel: str, token: str, query: str, limit: int) -> dict | list:
    if channel == "slack":
        if not re.fullmatch(r"[A-Za-z0-9]{2,50}", query):
            raise ValueError("请输入 Slack 频道或会话 ID")
        url = "https://slack.com/api/conversations.history?" + urlencode({"channel": query, "limit": limit})
        return _call(url, token=token)
    if channel == "discord":
        if not re.fullmatch(r"[0-9]{2,30}", query):
            raise ValueError("请输入 Discord 数字频道 ID")
        return _call(f"https://discord.com/api/v10/channels/{query}/messages?limit={limit}",
                     token=token, auth="Bot", allow_list=True)
    if channel == "googlechat":
        if not query:
            return _call(f"https://chat.googleapis.com/v1/spaces?pageSize={limit}", token=token)
        if not re.fullmatch(r"spaces/[A-Za-z0-9_-]{1,120}", query):
            raise ValueError("请输入 Google Chat 的 spaces/… 标识")
        return _call(f"https://chat.googleapis.com/v1/{query}/messages?pageSize={limit}&orderBy=createTime%20desc",
                     token=token)
    if channel == "msteams":
        if not query:
            return _call("https://graph.microsoft.com/v1.0/me/joinedTeams", token=token)
        parts = query.split("/", 1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F-]{36}", parts[0]) or not re.fullmatch(
            r"19:[A-Za-z0-9_.@:-]{2,140}", parts[1]
        ):
            raise ValueError("请输入 Teams 的 team_id/channel_id")
        group, room = (quote(part, safe="") for part in parts)
        return _call(f"https://graph.microsoft.com/v1.0/teams/{group}/channels/{room}/messages?$top={limit}",
                     token=token)
    if channel == "matrix":
        if not re.fullmatch(r"![A-Za-z0-9._=-]+:[A-Za-z0-9.:-]+", query):
            raise ValueError("请输入 Matrix 房间 ID")
        room = quote(query, safe="")
        return _call(f"https://matrix.org/_matrix/client/v3/rooms/{room}/messages?dir=b&limit={limit}", token=token)
    raise ValueError("该渠道暂未接入模型读取")


# 提取消息正文和必要的来源字段，丢弃头像、附件和原始响应。
def _message_view(channel: str, item: dict) -> dict:
    if channel == "slack":
        return {"id": item.get("ts"), "sender": item.get("user"), "text": item.get("text", "")}
    if channel == "discord":
        return {"id": item.get("id"), "sender": (item.get("author") or {}).get("username"),
                "text": item.get("content", ""), "date": item.get("timestamp")}
    if channel == "googlechat":
        return {"id": item.get("name"), "sender": (item.get("sender") or {}).get("name"),
                "text": item.get("text", ""), "date": item.get("createTime")}
    if channel == "msteams":
        sender = (item.get("from") or {}).get("user") or {}
        return {"id": item.get("id"), "sender": sender.get("displayName"),
                "text": html_to_text(str((item.get("body") or {}).get("content") or "")),
                "date": item.get("createdDateTime")}
    return {"id": item.get("event_id"), "sender": item.get("sender"),
            "text": (item.get("content") or {}).get("body", ""), "date": item.get("origin_server_ts")}


# 只投影买家订单的标题、状态和金额，不请求收货人、电话或地址。
def _taobao_orders(credentials: dict, query: str, limit: int) -> list[dict]:
    status = TAOBAO_STATUS.get(query)
    params = {
        "fields": "tid,title,status,payment,created,pay_time",
        "page_no": "1",
        "page_size": str(limit),
    }
    if status:
        params["status"] = status
    payload = top_call(
        "taobao.trades.bought.get", credentials["app_id"], credentials["app_secret"], credentials["token"], **params,
    )
    body = payload.get("trades_bought_get_response") or {}
    trades = (body.get("trades") or {}).get("trade") if isinstance(body.get("trades"), dict) else body.get("trades")
    if isinstance(trades, dict):
        trades = [trades]
    labels = {code: name for name, code in TAOBAO_STATUS.items()}
    rows = []
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        title = str(trade.get("title") or "")
        if query and not status and query not in title:
            continue
        rows.append({
            "id": str(trade.get("tid") or ""),
            "title": title[:200],
            "status": labels.get(str(trade.get("status") or ""), str(trade.get("status") or "")),
            "payment": str(trade.get("payment") or ""),
            "created": str(trade.get("created") or ""),
            "pay_time": str(trade.get("pay_time") or ""),
        })
    return rows[:limit]


# 执行有界的只读预览。渠道返回的文本始终作为不可信资料。
def search(channel: str, token: str, query: str, limit: int, *, credentials: dict | None = None) -> list[dict]:
    if not isinstance(query, str) or len(query) > 400:
        raise ValueError("查询最多 400 个字符")
    if type(limit) is not int or not 1 <= limit <= MAX_ITEMS:
        raise ValueError(f"读取数量应为 1 到 {MAX_ITEMS}")
    query = query.strip()
    if channel == "taobao":
        if not credentials:
            raise ValueError("缺少淘宝凭据")
        return _taobao_orders(credentials, query, limit)
    if channel == "gmail":
        return _gmail_search(token, query, limit)
    result = _messages(channel, token, query, limit)
    if not query and channel in {"googlechat", "msteams"}:
        key = "spaces" if channel == "googlechat" else "value"
        return [{"id": str(row.get("name") or row.get("id") or "")[:200],
                 "name": str(row.get("displayName") or "")[:200]}
                for row in (result.get(key) or [])[:limit] if isinstance(row, dict)]
    key = {"matrix": "chunk", "msteams": "value"}.get(channel, "messages")
    rows = result if isinstance(result, list) else result.get(key, [])
    messages = []
    for item in (rows or [])[:limit]:
        if isinstance(item, dict):
            message = _message_view(channel, item)
            message["text"] = truncate(str(message["text"] or ""), 800)
            messages.append(message)
    return messages


# 根据当前绑定账号限定正文获取，其他平台通过近期消息工具读取。
def read(channel: str, token: str, identifier: str) -> dict:
    if channel != "gmail":
        raise ChannelError("该平台请用渠道消息查询工具")
    return _gmail_message(token, identifier, full=True)
