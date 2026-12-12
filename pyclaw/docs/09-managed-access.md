# 多用户网关和资源权限

## 启用

在项目源码目录运行。管理员令牌在创建时只显示一次，请保存到安全位置。

    python -m pyclaw access-init 管理员 --password --home .pyclaw
    python -m pyclaw run --managed-access --home .pyclaw

也可以把配置文件中的 gateway.managed_access 设为 true。已有个人模式可以继续使用各自的数据目录。多用户模式使用独立的 access.db 与 managed-users 目录。旧的个人会话和记忆需要由本机操作员审查归属后另行迁移。

WebChat 和桌面客户端用账号密码登录，也可以申请账号。申请只创建普通账号并自动签发个人令牌，部门归属与资源权限由管理员另外分配。申请和密码登录签发的令牌有效期为一天。HTTP API 仍使用 Authorization: Bearer <个人令牌>。管理员可以为用户签发 1 至 365 天的 API 令牌、撤销令牌和停用账号。数据库保存带盐的密码摘要和令牌摘要。

已有账号可由本机操作员使用 `python -m pyclaw access-password 账号名 --home .pyclaw` 设置密码。设置后旧令牌会撤销。需要重新签发管理员 API 令牌时，本机操作员可运行：

    python -m pyclaw access-token 管理员 --home .pyclaw

跨主机访问时，在网关前配置 HTTPS，再传送个人令牌。

## 管理 API

所有 POST 请求体使用 JSON。管理员可跨部门管理数据。普通用户的权限来自其部门和单独授予他的资源角色。

| 方法与路径 | 用途及字段 |
|---|---|
| POST /api/auth/register | 提交 name 和 password，创建无资料权限的普通账号并返回个人令牌 |
| POST /api/auth/login | 提交 name 和 password，验证成功后签发新的个人令牌 |
| GET /api/me | 查询当前身份 |
| GET /api/admin/users、/api/admin/departments、/api/admin/members、/api/admin/tokens | 查询账号、部门、成员关系和令牌元数据 |
| POST /api/admin/users 或 /api/admin/departments | 提交 name 创建用户或部门 |
| POST /api/admin/members | 提交 user_id、department_id 和 enabled，将用户加入或移出部门 |
| POST /api/admin/user_status | 提交 user_id 和 active，启用或停用账号 |
| POST /api/admin/tokens | 提交 user_id 和可选的 days。响应中的 token 只出现一次 |
| POST /api/admin/revoke_token | 提交令牌记录的 id 撤销令牌 |
| POST /api/resources | 提交 kind、name 和可选的 content。创建 document 或 record 时还要提交 parent_id，可传 inherit: false 关闭继承 |
| POST /api/resources/{id} | 更新 name 或 content。修改 inherit 需要管理权限 |
| GET /api/resources/{id}/permissions | 有管理权限时查看该资源的直接授权 |
| POST /api/resources/{id}/permissions | 提交 principal_type（user 或 department）、principal_id 和 role。role 为 null 时撤销该条授权 |
| GET /api/resources?q=关键词 | 在有权读取的文档和数据记录中搜索，省略 q 时列出可见资源 |
| GET /api/resources/{id} | 读取一个有权访问的资源及其正文 |
| GET /api/resources/{id}/export | 导出容器内有权读取的文档或记录，返回 JSON |

资源类型使用 knowledge_base、document、dataset、record。管理员创建知识库和数据集。可以为每条数据记录单独授权，导出会逐条应用权限。

- read 允许搜索、预览、直接读取、导出和问答引用。
- write 包含 read，可更新资源内容或在获准的容器中添加内容。
- manage 包含 write，可授予或撤销权限、设置继承。
- 文档、记录默认继承父容器权限。关闭继承后，必须直接授权给用户或部门。多条允许授权取并集，无授权默认拒绝。

## 问答与撤权

问答通过 knowledge_search 访问授权的文档和数据记录。它返回来源 ID 和摘要。多用户网关中的会话按用户使用独立数据库，模型只会获得受管知识工具。共享的定时任务、审批、全局事件和配置接口在此模式下关闭。

同一轮也可以搜索公网。在 WebChat 中单独填写「公网搜索关键词」，或在 POST /api/chat 和 POST /api/chat/stream 中提供 public_query。公网客户端只把该字段发送给固定的 HTTPS 搜索服务，校验实际连接地址并拒绝跳转，只读取搜索摘要。它无法读取会话和内部资料，也不会访问搜索结果的网页。省略该字段时本轮不发起公网搜索。公网搜索失败时，内部问答仍可继续。

这套隔离在应用内约束数据流和连接目标。需要独立进程或网段隔离时，可在部署层设置单独的出站代理或服务。外部模型提供方的访问权限需要单独管理，因为它仍会收到本次问答所授权的检索内容。

撤销资源授权、移除部门成员、停用账号或关闭资源继承时，权限版本会更新。为避免重新读取旧对话里已经引用的受限正文，现有实现会让所有用户的后续会话切换到新的历史分区。旧分区留在本机数据目录供操作员保管。权限变更前已发出的响应无法收回，进行中的请求也可能已取得变更前的内容。
