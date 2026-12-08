# 09 · 订单与物流卡片

> 对应代码：`pyclaw/orders/`、`pyclaw/tools/order_tools.py`、`pyclaw/gateway/webchat.py`、
> `pyclaw/bundled_skills/orders-tracking/SKILL.md`。
> 一句话：**问快递时走订单工具，WebChat 把结果画成物流卡片；没有登录态就用演示数据，不编造运单。**

## 1. 怎么触发

WebChat 或 CLI 里直接说：

```
查一下最近快递
最近淘宝买的东西到了吗
我的快递到哪了
订单物流
```

离线 mock 模型会把它路由成 `lookup_orders`，而不是普通闲聊。
真实模型还会在系统提示词里看到「任务路由」一段，并可以 `skill_read` 加载 `orders-tracking`。

只看卡片、不跑模型：

```powershell
python -m pyclaw run --home .pyclaw
```

浏览器打开 `http://127.0.0.1:18789/?token=<token>&demo=orders`。

静态样例（不启动服务）：[fixtures/shipment-card.html](fixtures/shipment-card.html)。

## 2. 管道

```
用户消息
  │  classify_message()  → orders / chat
  ▼
search_mail          已连接邮箱里的发货通知（默认未连接，返回空）
  │ 没有
  ▼
店铺连接器            OrderConnector，默认一个都没注册
  │ 没有
  ▼
浏览器接口            仅 source=browser 或用户要登录/扫码/验证码
  │                    StubOrderBrowser → needs_sign_in（不保存 Cookie）
  ▼
演示数据              mock_shipments()，source = mock
```

`orders.email_connected = true` 时，`auto` 会先用内置的一封演示发货邮件（`source: email`），并且邮件里没有的运单号保持为空。

## 3. 卡片字段

每条物流是一个对象，WebChat 只渲染校验通过的那些：

| 字段 | 含义 |
|---|---|
| `merchant.name` / `url` | 商家。`url` 只能是 http(s) |
| `orderNumber` | 订单号。演示单以 `DEMO-` 开头 |
| `stage` | `placed` / `in_transit` / `arriving_today` / `delivered` / `delayed` / `cancelled` |
| `status` | 给人看的状态原文，如「待取件（中通快递）」 |
| `expectedDeliveryDate` | `YYYY-MM-DD` 或 `null` |
| `items[]` | `title`、`quantity`，可选 `imageUrl` |
| `tracking` | `carrier`、可选 `number`、可选 `url`（没有真实链接就不要这个字段） |
| `lastScan` | `place` / `time` / `summary` |
| `pickupHint` | 例如「取件后五位 57962」 |
| `source` | `mock` / `email` / `taobao_orders_page` |

阶段映射（`map_store_status`）：

| 文案 | 阶段 |
|---|---|
| 交易成功、已签收、已收货 | `delivered` |
| 卖家已发货、运输中、派送中、待收货、待取件 | `in_transit` |
| 待发货 | `placed` |
| 交易关闭、已取消 | `cancelled` |
| 今日派送，或待取件且预计日就是今天 / 文案含「今日」 | `arriving_today` |
| 延误、滞留、物流异常 | `delayed` |

认不出的文案返回 `None`，不会被猜成「已签收」。

## 4. 不会做的事

- **不编造运单号。** `get_shipment_status` 对未知号码返回空列表。
- **不确认收货、不取消、不付款。** `order_action` 的 `performed` 永远是 `false`，界面是「需要你本人确认」。
- **不代登录。** 打开淘宝订单页、扫码、验证码都返回 `needs_sign_in`。没有 Playwright，也不读取 Cookie，不调用淘宝私有接口。

## 5. 接上真实来源

1. 邮箱：把 `orders.email_connected` 设为 `true` 只能看到内置样例邮件。要接 IMAP，替换 `search_mailbox()`，仍然只输出邮件里真正写了的单号。
2. 店铺：实现 `OrderConnector.search()`，在进程启动时 `connectors.register(...)`。
3. 浏览器：实现 `OrderBrowser.fetch()`。遇到登录墙必须返回 `sign_in_gate()`，`source` 用 `taobao_orders_page` 的前提是用户已经在自己的会话里打开了页面。

## 6. 测试

```powershell
python -m unittest tests.test_orders -v
```

覆盖状态映射、卡片校验、未知运单、登录闸门、`order_action` 不执行，以及 mock 对话闭环。
