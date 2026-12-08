# 06 · 技能系统（Skills）

> 对应代码：`pyclaw/skills/loader.py`、`pyclaw/tools/skill_tools.py`。
> 一句话：**技能是「按需加载的操作手册」，用 Markdown 教 agent 做事，而不是改代码。**

## 1. 为什么需要技能

假设你的 agent 有这些能力：

- 部署静态站点（5 步，有坑）
- 每周复盘（读 3 个文件，按固定模板写）
- 排查线上 502（先看什么、再看什么）
- 你的团队代码规范

这些**不是工具**（没有一次函数调用能完成），也**不该塞进系统提示词**
（30 个技能 = 几千 token，每轮都付费，还互相干扰）。

技能解决的正是：**平时只占一行索引，用到时才读全文。**

## 2. 格式规范

```
workspace/skills/weekly-review/SKILL.md
```

```markdown
---
name: weekly-review
description: 生成周报时使用。当用户说「写周报」「本周总结」时加载。
version: 0.1.0
tags: [report, routine]
---

# 每周复盘

## 输入
- `workspace/notes/` 下本周的日志
- `workspace/MEMORY.md` 的项目记忆

## 步骤
1. 用 `glob` 找到 `notes/*-*.md` 中本周的文件
2. 用 `read_file` 逐个读取，提取「完成/阻塞/学到」
3. 按模板输出到 `workspace/reports/weekly-<日期>.md`
4. 用 `memory_write` 记下本周的关键决定

## 模板

    ## 本周完成
    ## 遇到的阻塞
    ## 下周计划

## 注意
- 不要编造没写在日志里的事
- 如果日志缺失，先问用户，不要猜
```

### 字段说明

| 字段 | 必填 | 作用 |
|---|---|---|
| `name` | 是 | 技能 id，建议与目录名一致 |
| `description` | **是** | 模型决定「是否加载」的唯一依据 |
| `version` | 否 | 你自己的工作流用 |
| `tags` | 否 | 便于 `skills_list` 分类 |

`description` 写不好，技能等于不存在——因为模型看不到正文。

### 对比：好的 description vs 坏的

```
坏：这是一个关于周报的技能。
好：生成周报时使用。当用户说「写周报」「本周总结」「weekly」时加载。
```

规则：**写「何时用」+「触发词」**，不要写「是什么」。

## 3. 渐进式披露的 token 账

假设 30 个技能，每个正文 2000 字：

| 方案 | 每轮消耗 | 说明 |
|---|---|---|
| 全量塞进 system prompt | ~60,000 字（≈30k token） | 每轮都付费，还会超窗口 |
| 只放索引（当前方案） | ~1,500 字（≈600 token） | 30 行 `- name: description` |
| 按需读取 | 索引 + 1 个技能正文 | 只有真正用到的才进上下文 |

这就是 OpenClaw 的 skill 机制、以及 Anthropic「Agent Skills」的核心思想：
**元数据常驻，正文按需**。

## 4. 加载流程

```
启动 (Runtime.__init__)
  │
  ├─ SkillLoader([workspace/skills, *extra_dirs]).discover()
  │    ├─ 扫描 skills/*/SKILL.md 与 skills/SKILL.md
  │    ├─ 解析 frontmatter（只认 name/description/…）
  │    ├─ 缺 description → 记 error，跳过（不能让坏技能拖垮全部）
  │    └─ 重名 → 保留第一个，记 error
  │
  ├─ 系统提示词只放 index_text()
  │
  └─ 模型需要时调用 skill_read(name) → 正文进入当前轮上下文
```

注意：技能**不是代码**，不会被 import、不会执行。
它是给模型看的说明书；真正干活的是工具。

## 5. 技能 vs 工具 vs Hook vs 人格

| 你想要的 | 用什么 | 位置 |
|---|---|---|
| 一个新的原子能力（查天气、发邮件） | **工具** | `pyclaw/tools/` + Python |
| 一套多步流程（部署、周报、排障） | **技能** | `workspace/skills/` + Markdown |
| 在事件上挂逻辑（日志、通知、额外拦截） | **Hook** | `<home>/hooks/*.py` |
| 改变语气/身份/规则 | **人格文件** | `workspace/*.md` |
| 长期事实 | **记忆** | `MEMORY.md` / `memory_write` |

判断方法：**需要新权限或新 API → 工具；只是「怎么组合已有工具」→ 技能。**

## 6. 写一个好技能的 5 条原则

1. **写步骤，不写口号**
   「先 glob 找文件，再 read_file 读第一个」比「认真分析」有用一万倍。

2. **写失败分支**
   「如果文件不存在，问用户路径，不要新建空文件」。

3. **给模板**
   输出格式直接用代码块给出，模型会照抄。

4. **控制长度**
   正文 50–200 行最佳。太长会挤占上下文，也会让模型漏读。

5. **可验证**
   最后一步写「用 read_file 读回确认」或「运行测试」，让 agent 有验收动作。

## 7. 完整示例：排查 502

`workspace/skills/debug-502/SKILL.md`：

```markdown
---
name: debug-502
description: 网站返回 502/504 时使用。用户说「挂了」「502」「打不开」时加载。
---

# 排查 502 / 504

## 先分清
- 502 = 网关收到上游的无效响应（上游挂了/超时/崩溃）
- 504 = 网关等上游超时

## 步骤
1. 读 `workspace/ops/services.md`，确认架构（nginx → app → db）
2. `exec` 运行 `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/health`
   - 返回 200 → 问题在网关层
   - 返回 000/502 → 问题在应用层
3. 应用层：`exec` 查最近日志（命令写在 ops/services.md 里，不要猜）
4. 把发现按「现象 / 证据 / 结论 / 下一步」四段写清楚

## 禁止
- 不要重启服务（除非用户明确要求）
- 不要改配置文件
- 不要执行 `kill -9`

## 输出模板

    现象：
    证据：
    结论：
    建议：
```

注意最后三行「禁止」——**负面约束要具体**，模型对「不要做坏事」无感，
对「不要执行 kill -9」有反应。

## 8. 让 agent 自己写技能（自学习）

OpenClaw 有「自学习」类技能的方向：agent 完成一次复杂任务后，把过程沉淀成
`SKILL.md`，下次直接复用。本项目的实现路径很短：

1. 技能目录在工作区内，`write_file` 本来就能写；
2. 给一个技能教它「怎么写技能」（元技能）：

```markdown
---
name: write-skill
description: 完成一个可复用的多步流程后，用户说「记成技能」时使用。
---

1. 用 `write_file` 在 `skills/<slug>/SKILL.md` 写文件
2. frontmatter 必须有 name/description；description 写触发场景
3. 正文按「何时用 / 步骤 / 模板 / 禁止」四段
4. 写完用 `skill_read` 读回验证
```

3. 下次对话 `SkillLoader.discover()` 在 Runtime 初始化时重新扫描
   （当前是启动时扫描；要热更新需每轮 reload，见练习 2）。

风险：agent 写的技能可能有错，甚至会写「执行 rm -rf」。所以：
- 技能只是「说明书」，执行仍要过工具策略；
- 建议给「写技能」加审批，或写到 `skills/_draft/` 人工审核后移动。

## 9. 测试技能

```python
loader = SkillLoader([skills_dir]).discover()
assert loader.get("weekly-review") is not None
assert "weekly-review" in loader.index_text()
assert loader.errors == []
```

坏技能必须被记录而不是崩溃：缺 `description`、正文空、YAML 头没闭合、
重名——本项目的 `tests/test_skills.py` 覆盖了这些。

## 10. 内置技能

`pyclaw/bundled_skills/` 里的技能随代码一起加载，不依赖用户已经跑过 `onboard`。
工作区 `skills/` 里的同名技能优先，且不会因为内置副本再报「重名」。

当前内置：`orders-tracking`（查快递 / 订单物流）。用法见 [09 订单与物流](09-orders-and-tracking.md)。

## 11. 练习

1. 给项目写 3 个技能：`code-review`、`release`、`daily-standup`。
2. 实现热加载：每轮 `build_context` 前对比目录 mtime，变了就 `discover()`。
3. 给技能加 `allowed_tools` 字段，加载后只允许该技能声明的工具子集。
4. 做一个 `/skills` 网页列表（读 `loader.list()` 即可）。
5. 实现「技能依赖」：技能 A 引用技能 B 时自动加载 B。

下一站：[07 学习路径](07-learning-path.md)。
