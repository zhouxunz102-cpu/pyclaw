"""PyClaw —— 用「纯 Python + 标准库」手搓的本地优先个人 AI 助手。

这个项目是 GitHub 上 OpenClaw（TypeScript 写的本地优先 personal agent runtime）
的教学级 Python 复刻。目标不是 1:1 移植，而是把它的**架构骨架**用最少的概念、
最少的依赖讲清楚：

    ┌──────────────────────────────────────────────────────────────┐
    │  Channels（入口）: CLI / WebChat / Telegram                   │
    │        │ 一条用户消息                                       │
    │        ▼                                                     │
    │  Gateway（控制面）: HTTP API + 会话路由 + SSE 流式            │
    │        │                                                     │
    │        ▼                                                     │
    │  Agent Loop（大脑）: 组装上下文 → 调模型 → 执行工具 → 再调模型 │
    │        │            ↑                    │                    │
    │        │        Tool Registry      Security/Approvals        │
    │        ▼                                                     │
    │  Session Store (SQLite) + Memory (MEMORY.md + 检索)          │
    └──────────────────────────────────────────────────────────────┘

为什么强调「标准库」？
    1. 学习者 clone 下来只要 `python -m pyclaw` 就能跑，不卡在装依赖上；
    2. 没有框架魔法，每一个 HTTP 字节、每一次模型调用、每一轮工具循环都看得见；
    3. 想换成 FastAPI / aiohttp / LangChain 时，边界很清楚（见 docs/08-roadmap.md）。

快速开始：
    python -m pyclaw onboard --home .pyclaw     # 初始化工作区与配置
    python -m pyclaw chat --home .pyclaw        # 终端对话（离线 mock 模型即可跑）
    python -m pyclaw run  --home .pyclaw        # 起 Gateway + WebChat 网页

版本号遵循语义化版本；0.x 表示教学版，API 可能调整。
"""

__version__ = "0.1.0"

# 对外暴露最常用的几个符号，方便 `from pyclaw import Agent` 这样的写法。
# 延迟导入是为了避免 `import pyclaw` 时就把 sqlite / http 全部拉起来。
__all__ = ["__version__"]
