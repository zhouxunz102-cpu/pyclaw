---
name: orders-tracking
description: 查订单、快递、物流、取件时使用。用户说「快递到了吗」「我的快递到哪了」「订单物流」「最近淘宝买的东西到了吗」「查一下最近快递」「发货邮件」时加载。不要用于普通闲聊。
version: 0.1.0
tags: [orders, shipping, tracking]
---

# 订单与物流

查包裹、画物流卡片时用本技能。数据优先用结构化来源，不要打开来历不明的接口。

## 何时使用

用户在问「到了没有 / 到哪了 / 取件码 / 订单物流」，或明确要登录店铺看订单。

## 来源顺序

1. `search_mail`：已连接邮箱里的发货通知。`connected: false` 时停止猜邮件内容。
2. `lookup_orders`：`source=auto` 会在邮箱、已注册的店铺连接器之后，落到内置演示数据（`source: mock`）。
3. 只有用户明确要打开淘宝/京东订单页、扫码或输入验证码时，才 `lookup_orders` 且 `source=browser`。
   结果里的 `needs_sign_in` 要原样告诉用户。没有 Playwright，也不要索要 Cookie 或密码。

## 步骤

1. 用本技能，不要把这句话当成闲聊。
2. 问的是邮件 → `search_mail`。问的是包裹到哪了 → `lookup_orders`，`query` 用用户原话。
3. 用户给出了订单号或运单号 → `get_shipment_status`。号码只能来自用户或上一步工具结果。
4. 用卡片里的 `status`、`stage`、`pickupHint`、`lastScan` 用中文复述。演示数据要说清楚是演示，不是实时淘宝。
5. 查不到就说没有这条记录。

## 禁止

- 不要编造运单号、轨迹、签收状态或取件码。工具没给 `tracking.number` 就不要补。
- 不要给 `tracking.url`，除非工具返回了真实的 http(s) 链接。
- 不要确认收货、取消订单、付款。这些只能调用 `order_action`（`confirm_receipt` / `cancel` / `pay`），并告诉用户 `performed` 是 false。
- 不要把登录、二维码、验证码「代劳」。看到 `needs_sign_in` 就停下来等用户自己完成。

## 回复模板

    结论：<到哪了 / 今天可取 / 还在路上 / 需要你登录>
    订单：<商家> <订单号>
    状态：<status>
    最近动态：<lastScan 一句话>
    取件：<有 pickupHint 才写>
    说明：<source 是 mock 或 email 时，写明不是实时抓取>
