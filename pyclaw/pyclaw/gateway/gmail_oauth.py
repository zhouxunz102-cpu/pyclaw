"""Gmail 桌面 OAuth 交换和只读凭据刷新。"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

from .channel_providers import ChannelError, NoRedirect


GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CALLBACK_PATH = "/gmail/callback"
TOKEN_URL = "https://oauth2.googleapis.com/token"


# 提取 Google 桌面应用凭据，防止错误字段或控制字符进入请求。
def desktop_credentials(data: dict) -> dict[str, str]:
    if not isinstance(data, dict):
        raise ValueError("请填写 Google OAuth 桌面应用凭据")
    client_id = data.get("client_id")
    if not isinstance(client_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{8,200}\.apps\.googleusercontent\.com", client_id):
        raise ValueError("请输入 Google OAuth 桌面应用的 Client ID")
    secret = data.get("client_secret")
    if not isinstance(secret, str) or not 1 <= len(secret) <= 400 or any(ord(c) < 33 for c in secret):
        raise ValueError("请输入 Google OAuth 桌面应用的 Client Secret")
    return {"client_id": client_id, "client_secret": secret}


# 与 Google 的固定令牌服务通信，不将返回的凭据写入应用日志。
def _request(data: dict[str, str]) -> dict:
    payload = urlencode(data).encode("ascii")
    request = urllib.request.Request(TOKEN_URL, data=payload, headers={
        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
    })
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=15) as response:
            result = json.loads(response.read(64 * 1024))
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ChannelError("Google 未接受 OAuth 凭据，请重新授权 Gmail") from None
    except (OSError, ValueError):
        raise ChannelError("暂时无法访问 Google OAuth 服务") from None
    if not isinstance(result, dict) or not isinstance(result.get("access_token"), str):
        raise ChannelError("Google 未签发 Gmail 访问令牌")
    if GMAIL_SCOPE not in str(result.get("scope") or GMAIL_SCOPE).split():
        raise ChannelError("请在 Google 授权页面允许 Gmail 只读权限")
    return result


# 按到期时间保存访问令牌；刷新响应省略 refresh_token 时沿用原值。
def _tokens(result: dict, previous: dict) -> dict:
    try:
        expires = max(0, int(result.get("expires_in") or 0))
    except (TypeError, ValueError):
        raise ChannelError("Google 返回了无效的令牌期限") from None
    return {**previous, "token": result["access_token"], "expires_at": int(time.time()) + expires,
            "refresh_token": str(result.get("refresh_token") or previous.get("refresh_token") or "")}


# 使用回环回调收到的授权码及 PKCE 验证串换取 Gmail 令牌。
def exchange(data: dict) -> dict:
    client = desktop_credentials(data)
    code, verifier, redirect = (data.get(key) for key in ("code", "verifier", "redirect"))
    if not isinstance(code, str) or not 1 <= len(code) <= 2048:
        raise ValueError("Google 授权码无效")
    if not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]{43,128}", verifier):
        raise ValueError("OAuth 验证串无效")
    if not isinstance(redirect, str) or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}/gmail/callback", redirect):
        raise ValueError("Gmail OAuth 必须使用桌面本机回调")
    if not urlsplit(redirect).port:
        raise ValueError("Gmail OAuth 回调端口无效")
    result = _request({**client, "grant_type": "authorization_code", "code": code,
                       "code_verifier": verifier, "redirect_uri": redirect})
    return _tokens(result, client)


# 刷新即将失效的 OAuth 访问令牌。手动导入的令牌按原值使用。
def refresh_if_needed(credential: dict) -> dict:
    if not credential.get("refresh_token") or credential.get("expires_at", 0) > time.time() + 30:
        return credential
    client = desktop_credentials(credential)
    result = _request({**client, "grant_type": "refresh_token", "refresh_token": credential["refresh_token"]})
    return _tokens(result, credential)
