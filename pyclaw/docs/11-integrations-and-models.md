# 集成与模型

桌面左侧的「集成与模型」包含社交渠道和模型与用量两个标签。

## 社交渠道

平台目录按国内、海外、用途分类。打开支持原生接入的平台卡片，点「绑定账号」，填写平台签发的访问令牌、机器人令牌或应用凭据。PyClaw 网关直接调用官方接口，验证通过后才保存绑定。可在相同卡片重新验证、解除绑定，以及在支持的渠道手动发送单条文本。

- 国内原生接入包括飞书、企业微信、钉钉、QQ 机器人、微信公众号、抖音。
- 海外原生接入包括 Telegram、Slack、Discord、LINE、WhatsApp Cloud、Matrix、Mastodon、Bluesky、Reddit、X、LinkedIn、Pinterest、TikTok、YouTube、Facebook、Instagram、Microsoft Teams、Google Chat。
- Telegram、Slack、Discord、LINE 支持通过绑定的账号发送文本。Telegram 的个人模式收信机器人仍通过「配置机器人收信」启动。
- 渠道目录里标记「等待原生接入」的条目目前仅有官方说明。已接入的平台仍需按官方要求创建应用或取得令牌。权限范围不足时，平台可能允许验证账号但拒绝发送。
- 微信公众号使用公众号 App ID 和 App Secret。抖音使用带 user_info 授权的 Access Token 和 Open ID。YouTube 需要带有 YouTube 读取范围的 OAuth 令牌。Microsoft Teams 使用工作或学校账号的 Graph 令牌，包含 User.Read 和 Team.ReadBasic.All。Google Chat 令牌既要能访问 OpenID Connect 用户信息，也要能列出 Chat 空间。Matrix 和 Mastodon 分别连接 matrix.org 与 mastodon.social。Bluesky 使用应用密码，访问令牌过期时可重新绑定或更新凭据。

团队成员能管理本人绑定的只读账号，其他渠道操作由管理员控制。Windows 网关通过 DPAPI 以当前运行账号加密保存凭据。其他系统的渠道绑定保存在网关进程内，重启后需要重新绑定。客户端只接收账号名称、标识和验证时间。解除绑定清除 PyClaw 的凭据存储，平台侧授权管理仍在平台完成。

渠道 API 使用 GET /api/integrations、POST /api/integrations/accounts，以及 POST /api/integrations/accounts/{id}/verify、/send、/disconnect。

## 用模型读取 Gmail 和其他渠道

1. 在「集成与模型 → 社交渠道 → Gmail」选择「绑定账号 → 使用 Google 授权」。Google Cloud 项目需启用 Gmail API，并创建桌面应用型 OAuth 客户端；填写该客户端的 Client ID 和 Client Secret。PyClaw 打开 Google 官方授权页面，只申请 gmail.readonly。也可以手动导入已有的 Gmail 只读访问令牌。
2. 授权成功后，在主聊天输入区的「外部账号」下拉框选择已绑定的 Gmail，再发送问题，例如「找出最近 7 天的报销邮件并总结」。选定的账号只对本轮生效，下轮默认不读取。
3. Slack、Discord、Google Chat、Microsoft Teams 和 Matrix 也通过该下拉框读取已授权的频道或房间。Slack 和 Discord 需提供频道 ID，Google Chat 可以先列空间，Teams 可以先列加入的团队，Matrix 需提供房间 ID。具体可见内容取决于平台授予的权限。

团队成员只能让模型读取本人绑定的账号。支持读取的平台可以各自建立私人绑定，团队渠道的发送仍由管理员操作。以前未关联用户的团队绑定继续由管理员管理，重新绑定到个人账号后才能用于模型读取。

读取工具与发送工具隔离。外部原文仅用于本轮，PyClaw 会话历史保存工具占位和模型的最终回复。模型可能在回复里引用邮件内容。所选模型如果部署在外部，获准的资料会发送给该模型提供方。Gmail 当前读标题、发件人、日期、摘要和正文；附件、发送、删除和标记操作没有开放。

Google Cloud 配置和授权说明见 [桌面 OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) 与 [Gmail API 权限](https://developers.google.com/workspace/gmail/api/auth/scopes)。通过客户端完成的授权支持令牌续期，手工导入令牌到期后需要重新绑定。

对话 API 可提供 channel_account_id，值来自 GET /api/integrations 的 readable_accounts 列表。

## 模型选择与用量

默认清单包含当前网关模型。管理员在 config.json 的 models.selectable 中加入额外条目，provider 必须是现有 providers 中的名称。按服务要求设置环境变量、兼容接口和实际模型 ID，再重启网关。

~~~json
{
  "models": {
    "selectable": [
      { "id": "local-chat", "provider": "ollama", "model": "填写本机已部署的模型" },
      { "id": "demo", "provider": "mock", "model": "mock-alt" }
    ]
  }
}
~~~

桌面下拉框只显示网关允许选择的模型。选择立即用于接下来发出的对话请求。面板按模型展示近 7 天、近 30 天和全部的对话请求数、模型调用数、输入和输出 Token、估算调用数及失败数。统计从功能启用后开始。服务有返回用量时采用回执，缺少回执时使用估算。统计记录的是 PyClaw 对话调用，服务内部重试和其他应用的账单不计入。团队成员只能查询自己的统计。

HTTP 接口包括 GET /api/models、GET /api/model-usage?days=30、GET /api/integrations。对话请求可附带 model_id。
