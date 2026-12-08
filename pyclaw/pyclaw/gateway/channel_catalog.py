"""按地区和用途组织桌面渠道目录。"""

from __future__ import annotations

from .channel_providers import PROVIDERS


GUIDES = {
    "telegram": "https://core.telegram.org/bots/api",
    "whatsapp": "https://developers.facebook.com/docs/whatsapp/cloud-api",
    "slack": "https://docs.slack.dev/authentication/tokens/",
    "discord": "https://discord.com/developers/docs/topics/oauth2",
    "feishu": "https://open.feishu.cn/",
    "qqbot": "https://q.qq.com/",
    "signal": "https://signal.org/",
    "line": "https://developers.line.biz/en/docs/messaging-api/",
    "imessage": "https://support.apple.com/messages",
    "matrix": "https://spec.matrix.org/latest/client-server-api/",
    "msteams": "https://learn.microsoft.com/en-us/microsoftteams/platform/",
    "googlechat": "https://developers.google.com/workspace/chat",
    "mattermost": "https://api.mattermost.com/",
}

DOMESTIC = (
    ("feishu", "飞书", "办公协作", "飞", ""),
    ("wecom", "企业微信", "办公协作", "企", "https://work.weixin.qq.com/"),
    ("dingtalk", "钉钉", "办公协作", "钉", "https://www.dingtalk.com/"),
    ("qqbot", "QQ 机器人", "即时通讯", "QQ", ""),
    ("weibo", "微博", "社交微博", "微", "https://weibo.com/"),
    ("douyin", "抖音", "短视频", "抖", "https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/account-permission/get-account-open-info"),
    ("kuaishou", "快手", "短视频", "快", "https://open.kuaishou.cn/"),
    ("bilibili", "哔哩哔哩", "视频平台", "B", "https://member.bilibili.com/open"),
    ("wechat-channels", "微信视频号", "短视频", "视", "https://channels.weixin.qq.com/"),
    ("xiaohongshu", "小红书", "图文社区", "红", "https://creator.xiaohongshu.com/"),
    ("wechat-official", "微信公众号", "长文与专栏", "公", "https://mp.weixin.qq.com/"),
    ("zhihu", "知乎", "长文与专栏", "知", "https://www.zhihu.com/"),
    ("taobao", "淘宝", "购物", "淘", "https://developer.alibaba.com/docs/api.htm?apiId=45"),
)

OVERSEAS = (
    ("gmail", "Gmail", "电子邮件", "G", "https://developers.google.com/workspace/gmail/api/auth/scopes"),
    ("telegram", "Telegram", "即时通讯", "TG", ""),
    ("whatsapp", "WhatsApp", "即时通讯", "WA", ""),
    ("signal", "Signal", "即时通讯", "SG", ""),
    ("line", "LINE", "即时通讯", "LN", ""),
    ("imessage", "iMessage", "即时通讯", "iM", ""),
    ("discord", "Discord", "群组社区", "DC", ""),
    ("matrix", "Matrix", "群组社区", "MX", ""),
    ("reddit", "Reddit", "群组社区", "R", "https://www.reddit.com/"),
    ("slack", "Slack", "办公协作", "SL", ""),
    ("msteams", "Microsoft Teams", "办公协作", "MT", ""),
    ("googlechat", "Google Chat", "办公协作", "GC", ""),
    ("mattermost", "Mattermost", "办公协作", "MM", ""),
    ("x", "X (Twitter)", "社交微博", "X", "https://x.com/"),
    ("bluesky", "Bluesky", "社交微博", "BS", "https://bsky.app/"),
    ("mastodon", "Mastodon", "社交微博", "M", "https://joinmastodon.org/"),
    ("tiktok", "TikTok", "短视频", "TT", "https://www.tiktok.com/"),
    ("youtube", "YouTube", "视频平台", "YT", "https://studio.youtube.com/"),
    ("instagram", "Instagram", "图文社区", "IG", "https://www.instagram.com/"),
    ("facebook", "Facebook", "图文社区", "FB", "https://www.facebook.com/"),
    ("pinterest", "Pinterest", "图文社区", "P", "https://www.pinterest.com/"),
    ("medium", "Medium", "长文与专栏", "M", "https://medium.com/"),
    ("substack", "Substack", "长文与专栏", "S", "https://substack.com/"),
    ("linkedin", "LinkedIn", "职场", "in", "https://www.linkedin.com/"),
)


# 生成地区、类别和接入能力明确的平台列表。
def channel_catalog() -> list[dict[str, str]]:
    return [
        {"id": key, "name": name, "region": region, "category": category, "mark": mark,
         "integration": "native" if key in PROVIDERS else "directory",
         "guide": address or GUIDES.get(key, "")}
        for region, items in (("domestic", DOMESTIC), ("overseas", OVERSEAS))
        for key, name, category, mark, address in items
    ]
