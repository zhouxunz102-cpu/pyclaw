# 功能模块与解耦

PyClaw 把业务能力拆成**可开关的功能模块**，而不是把所有工具、路由和 UI 写死在一处。

## 模块划分

| 模块 ID | 内容 | 后端 | 桌面 / Web |
|---|---|---|---|
| `core` | 文件、网络、记忆、会话、子代理 | Agent 工具 | 对话主区 |
| `publish` | 作品库、素材、人设、发稿确认 | `publish/*` + `publish/http_api.py` | 侧栏稿/材、`PublishApi` |
| `orders` | 物流 / 订单演示 | `orders/*` | 对话内物流卡片 |
| `automation` | 定时任务 | `automation/cron.py` | — |
| `skills` | SKILL.md | `skills/*` | — |
| `webchat` | 浏览器单页聊天 | `gateway/webchat.py` | —（默认关） |
| `team` | 多用户 / 团队网关 | `gateway/managed.py` | 团队登录（默认关） |

集成（Telegram、Gmail 等）仍在 `gateway/integrations.py`，与「功能模块」并列，按渠道扩展。

默认配置下 **`features.webchat` 与 `features.team` 为 false**：`python -m pyclaw run` 根路径显示 API 说明页；`install-desktop` 与 `desktop` 仅个人工作台。

## 配置开关

在 `config.json` 中：

```json
"features": {
  "core": true,
  "publish": true,
  "orders": true,
  "automation": true,
  "skills": true
}
```

设为 `false` 时：

- **不注册**该模块的 Agent 工具（`tools/build_registry` → `features.collect_tools`）；
- **不挂载**该模块的 HTTP 路由（Gateway 按 `enabled_modules` 派发）；
- 桌面 UI 仍可见入口时，调用 API 会得到 404（后续可按模块隐藏侧栏）。

## 扩展新功能

1. 在 `pyclaw/features/` 增加 `your_feature.py`，定义 `MODULE = FeatureModule(...)`；
2. 在 `features/load_builtin_modules()` 中 `register_module`；
3. 领域逻辑放在独立包（如 `publish/`），HTTP 用 `dispatch_http` 指向 `your_package/http_api.py`；
4. 桌面共用 API 可放在 `desktop/api/`。

## 尚未完全解耦的部分

- `desktop/window.py` 仍集中组装壳层与对话流（发稿卡片、物流卡片可继续迁到 `desktop/features/`）。
- `gateway/webchat.py` 侧栏 JS 与桌面侧栏逻辑平行，共用 REST，未共用 UI 代码。
- Agent 提示词未按模块裁剪（关闭 `publish` 后模型仍可能从文档里看到发稿概念）。