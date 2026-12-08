"""直接调用官方接口验证渠道账号与发送文本。"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


class ChannelError(RuntimeError):
    """官方渠道接口失败，错误内容不包含凭据。"""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    # 避免渠道凭据随响应跳转发送到其他来源。
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Provider:
    fields: tuple[tuple[str, str, bool], ...]
    url: str
    identity: tuple
    name: tuple
    auth: str = "Bearer"
    action: str = ""


TOKEN = (("token", "Access Token", True),)
BOT = (("token", "Bot Token", True),)
APP = (("app_id", "App ID", False), ("app_secret", "App Secret", True))
CORP = (("app_id", "Corp ID", False), ("app_secret", "应用 Secret", True))
PHONE = (*TOKEN, ("phone_id", "Phone Number ID", False))

PROVIDERS = {
    "gmail": Provider((("token", "Gmail 只读 OAuth Access Token", True),),
                      "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                      ("emailAddress",), ("emailAddress",)),
    "telegram": Provider(BOT, "https://api.telegram.org", ("result", "id"), ("result", "username"), action="telegram"),
    "slack": Provider(TOKEN, "https://slack.com/api/auth.test", ("user_id",), ("user",), action="slack"),
    "discord": Provider(BOT, "https://discord.com/api/v10/users/@me", ("id",), ("username",), "Bot", "discord"),
    "line": Provider((("token", "Channel Access Token", True),), "https://api.line.me/v2/bot/info",
                     ("userId",), ("displayName",), action="line"),
    "matrix": Provider(TOKEN, "https://matrix.org/_matrix/client/v3/account/whoami", ("user_id",), ("user_id",)),
    "mastodon": Provider(TOKEN, "https://mastodon.social/api/v1/accounts/verify_credentials", ("id",), ("acct",)),
    "bluesky": Provider((("app_id", "Bluesky Handle", False), ("app_secret", "应用密码", True)),
                        "https://bsky.social/xrpc/com.atproto.server.createSession", ("did",), ("handle",)),
    "reddit": Provider(TOKEN, "https://oauth.reddit.com/api/v1/me", ("id",), ("name",)),
    "x": Provider(TOKEN, "https://api.x.com/2/users/me", ("data", "id"), ("data", "username")),
    "linkedin": Provider(TOKEN, "https://api.linkedin.com/v2/userinfo", ("sub",), ("name",)),
    "pinterest": Provider(TOKEN, "https://api.pinterest.com/v5/user_account", ("username",), ("username",)),
    "tiktok": Provider(TOKEN, "https://open.tiktokapis.com/v2/user/info/?fields=open_id,display_name",
                       ("data", "user", "open_id"), ("data", "user", "display_name")),
    "douyin": Provider((*TOKEN, ("open_id", "Open ID", False)), "https://open.douyin.com/oauth/userinfo/",
                       ("data", "open_id"), ("data", "nickname")),
    "youtube": Provider(TOKEN, "https://youtube.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true",
                        ("items", 0, "id"), ("items", 0, "snippet", "title")),
    "msteams": Provider(TOKEN, "https://graph.microsoft.com/v1.0/me", ("id",), ("displayName",)),
    "googlechat": Provider(TOKEN, "https://openidconnect.googleapis.com/v1/userinfo", ("sub",), ("name",)),
    "facebook": Provider(TOKEN, "https://graph.facebook.com/me?fields=id,name", ("id",), ("name",)),
    "instagram": Provider(TOKEN, "https://graph.instagram.com/me?fields=user_id,username",
                          ("user_id",), ("username",)),
    "whatsapp": Provider(PHONE, "https://graph.facebook.com", ("id",), ("display_phone_number",)),
    "feishu": Provider(APP, "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                       ("tenant_access_token",), ()),
    "wecom": Provider(CORP, "https://qyapi.weixin.qq.com/cgi-bin/gettoken", ("access_token",), ()),
    "dingtalk": Provider(APP, "https://api.dingtalk.com/v1.0/oauth2/accessToken", ("accessToken",), ()),
    "qqbot": Provider(APP, "https://bots.qq.com/app/getAppAccessToken", ("access_token",), ()),
    "wechat-official": Provider(APP, "https://api.weixin.qq.com/cgi-bin/stable_token", ("access_token",), ()),
    "taobao": Provider(
        (("app_id", "App Key", False), ("app_secret", "App Secret", True), ("token", "Session", True)),
        "https://eco.taobao.com/router/rest", ("user", "user_id"), ("user", "nick"),
    ),
}

TOP_URL = "https://eco.taobao.com/router/rest"

TELEGRAM_TOKEN = re.compile(r"^[0-9]+:[A-Za-z0-9_-]+$")


# 仅向已知服务发出 JSON 请求，屏蔽响应中的凭据和详细错误。
def _call(url: str, *, token: str = "", auth: str = "Bearer", data: dict | None = None,
          allow_list: bool = False) -> dict | list:
    headers = {"Accept": "application/json", "User-Agent": "PyClaw/1.0"}
    if token:
        headers["Authorization"] = f"{auth} {token}"
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data, ensure_ascii=False).encode()
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=15) as response:
            payload = json.loads(response.read(512 * 1024))
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise ChannelError(f"渠道接口返回 HTTP {code}，请检查凭据和授权范围") from None
    except (OSError, ValueError):
        raise ChannelError("渠道接口暂不可用") from None
    if allow_list and isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        raise ChannelError("渠道接口返回了无法验证的数据")
    error = payload.get("error")
    if (error and (not isinstance(error, dict) or error.get("code") != "ok")
            or payload.get("ok") is False
            or payload.get("errcode", 0) != 0
            or payload.get("err_no", 0) != 0
            or payload.get("code", 0) not in (0, "ok")):
        raise ChannelError("渠道未批准请求，请检查凭据和接口权限")
    return payload


# 从不同平台的返回结构中提取身份字段。
def _value(payload: dict, path: tuple) -> str:
    if not path:
        return ""
    try:
        for step in path:
            payload = payload[step]
        return str(payload)[:200] if isinstance(payload, (str, int)) and not isinstance(payload, bool) else ""
    except (KeyError, IndexError, TypeError):
        return ""


# 校验并提取适配器声明的凭据字段，拒绝额外值进入渠道请求。
def credentials_for(provider: Provider, data: dict) -> dict[str, str]:
    if not isinstance(data, dict):
        raise ValueError("凭据须为对象")
    credentials = {}
    for key, label, _ in provider.fields:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > 8192 or any(
            ord(char) < 32 for char in value
        ):
            raise ValueError(f"请填写有效的 {label}")
        credentials[key] = value.strip()
    return credentials


# 按淘宝开放平台规则对参数签名，密钥只参与摘要，不放进请求。
def top_sign(params: dict[str, str], secret: str) -> str:
    raw = secret + "".join(key + params[key] for key in sorted(params)) + secret
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


# 调用淘宝 TOP 接口。调用方只传入业务字段，签名和公共参数在这里补齐。
def top_call(method: str, app_key: str, secret: str, session: str, **fields: str) -> dict:
    params = {
        "method": method,
        "app_key": app_key,
        "session": session,
        "timestamp": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S"),
        "format": "json",
        "v": "2.0",
        "sign_method": "md5",
    }
    params.update({key: value for key, value in fields.items() if value})
    params["sign"] = top_sign(params, secret)
    body = urllib.parse.urlencode(params).encode()
    request = urllib.request.Request(
        TOP_URL, data=body, headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
            "User-Agent": "PyClaw/1.0",
        },
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=15) as response:
            payload = json.loads(response.read(512 * 1024))
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise ChannelError(f"淘宝接口返回 HTTP {code}") from None
    except (OSError, ValueError):
        raise ChannelError("淘宝接口暂不可用") from None
    if not isinstance(payload, dict):
        raise ChannelError("淘宝接口返回了无法验证的数据")
    error = payload.get("error_response")
    if isinstance(error, dict):
        message = str(error.get("sub_msg") or error.get("msg") or "淘宝未批准请求")
        raise ChannelError(f"淘宝接口未批准：{message[:180]}")
    return payload


# 从官方身份或令牌颁发接口验证账号，返回稳定标识和展示名。
def verify(channel: str, credentials: dict[str, str]) -> tuple[str, str]:
    provider = PROVIDERS[channel]
    token = credentials.get("token", "")
    app = credentials.get("app_id", "")
    secret = credentials.get("app_secret", "")
    url = provider.url
    if channel == "telegram":
        if not TELEGRAM_TOKEN.fullmatch(token):
            raise ValueError("Telegram Bot Token 格式无效")
        payload = _call(f"{url}/bot{token}/getMe")
    elif channel == "whatsapp":
        phone = credentials["phone_id"]
        if not phone.isascii() or not phone.isdecimal():
            raise ValueError("Phone Number ID 必须是数字")
        payload = _call(f"{url}/{phone}?fields=id,display_phone_number", token=token)
    elif channel == "feishu":
        payload = _call(url, data={"app_id": app, "app_secret": secret})
    elif channel == "wecom":
        payload = _call(url + "?" + urllib.parse.urlencode({"corpid": app, "corpsecret": secret}))
    elif channel == "dingtalk":
        payload = _call(url, data={"appKey": app, "appSecret": secret})
    elif channel == "qqbot":
        payload = _call(url, data={"appId": app, "clientSecret": secret})
    elif channel == "wechat-official":
        payload = _call(url, data={"appid": app, "secret": secret, "grant_type": "client_credential"})
    elif channel == "bluesky":
        payload = _call(url, data={"identifier": app, "password": secret})
    elif channel == "douyin":
        payload = _call(url, data={"access_token": token, "open_id": credentials["open_id"]})
    elif channel == "taobao":
        payload = top_call("taobao.user.buyer.get", app, secret, token, fields="user_id,nick")
        user = (payload.get("user_buyer_get_response") or {}).get("user") or {}
        account_id = str(user.get("user_id") or "")
        if not account_id:
            raise ChannelError("淘宝未返回买家标识")
        return account_id, str(user.get("nick") or account_id)
    elif channel == "msteams":
        payload = _call(url, token=token)
        _call("https://graph.microsoft.com/v1.0/me/joinedTeams", token=token)
    elif channel == "googlechat":
        payload = _call(url, token=token)
        _call("https://chat.googleapis.com/v1/spaces?pageSize=1", token=token)
    else:
        payload = _call(url, token=token, auth=provider.auth)
    account_id = _value(payload, provider.identity)
    if not account_id:
        raise ChannelError("官方接口未返回可验证的账号标识")
    if channel in {"feishu", "wecom", "dingtalk", "qqbot", "wechat-official"}:
        return app, app
    if channel == "slack" and (workspace := _value(payload, ("team_id",))):
        account_id = workspace + ":" + account_id
    return account_id, _value(payload, provider.name) or account_id


# 通过所选账号的官方接口手动发送一条文本。
def send(channel: str, credentials: dict[str, str], target: str, message: str) -> None:
    token = credentials["token"]
    if channel == "telegram":
        _call(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": target, "text": message})
    elif channel == "slack":
        _call("https://slack.com/api/chat.postMessage", token=token,
              data={"channel": target, "text": message})
    elif channel == "discord":
        if not target.isascii() or not target.isdecimal():
            raise ValueError("Discord 需填写数字频道 ID")
        _call(f"https://discord.com/api/v10/channels/{target}/messages", token=token, auth="Bot",
              data={"content": message, "allowed_mentions": {"parse": []}})
    elif channel == "line":
        _call("https://api.line.me/v2/bot/message/push", token=token,
              data={"to": target, "messages": [{"type": "text", "text": message}]})
