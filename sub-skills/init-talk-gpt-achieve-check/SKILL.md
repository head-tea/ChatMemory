---
name: init-talk-gpt-achieve-check
description: >-
  ChatMemory 版本迭代标准工作流。7 个 Phase：初始化→讨论→GPT研究→双AI方案→逐步执行→集成审计→同步上线。
  核心原则：先讨论后编码、双AI互补盲区、逐步批准不自动、先查接入后查安全。
  Use when starting a new ChatMemory version (e.g. "开始v1.4", "新版本开发").
---

# ChatMemory 版本迭代工作流

经过 v1.2 和 v1.3 两次大版本验证的完整开发流程。

---

## Phase 0: 初始化版本

```
cp cmv<旧版本> → cmv<新版本>
```

- 新版本从旧版本**完整复制**，独立演进
- 旧版本不动，不做原地修改
- 清理 `.git` 目录（新版本独立版本控制）

---

## Phase 1: 深度讨论（不写代码）

### 做什么
- 架构概念、设计哲学、边界条件——**纯讨论**
- 先理解"要做什么"和"为什么"，不着急"怎么做"

### 触发下一个 Phase 的标志
- 所有核心设计决策达成共识
- 讨论参与者确认"可以整理成研究提示词了"

### 不要做的事
- ❌ 边讨论边写代码
- ❌ 跳过讨论直接给方案

---

## Phase 2: GPT 深度研究

### 做什么
1. 把 Phase 1 的讨论整理成 **1-N 个研究提示词**
2. 提交 GPT Deep Research，获取文献报告
3. **深度阅读每一份报告**
4. 交叉验证：不同报告之间的共识和矛盾
5. 提取对当前版本的关键输入

### 触发下一个 Phase 的标志
- 所有研究方向都有文献支撑（或明确反驳）
- 关键设计决策已被研究验证

---

## Phase 3: 双方案规划（最高思考）

### 做什么
1. **Claude** 做一个方案
2. **Codex** 用最高思考（`--effort xhigh`）做一个方案
3. **两栏对比**：逐项并排比较
4. 取长补短，融合为最终执行方案

### 触发下一个 Phase 的标志
- 融合方案获批准
- 所有 feature 有明确的实现路径

### 不要做的事
- ❌ 只用一个 AI 的方案
- ❌ 跳过对比直接执行

---

## Phase 4: 逐步执行（逐步批准）

### 做什么
1. 按**依赖关系和风险**排序执行
2. 低风险先做（基础设施、配置），高风险后做（算法改动）
3. **每完成一个模块/阶段，停下来让用户确认**
4. 确认后继续下一个模块

### 执行顺序
```
基础设施 → 低风险修复 → 模块重构 → 核心算法 → 集成连接
```

### 触发下一个 Phase 的标志
- 所有 planned modules 编译通过
- 所有功能测试通过

### 不要做的事
- ❌ 一路跑到黑不确认
- ❌ 跳过连接检查

---

## Phase 5: 集成连接审计

### 做什么
1. **全流程连通性检查**：从 export → vault，逐段验证字段合约
2. 检查新模块是否真的接入了管线（不是写了但没调用）
3. 验证每个 handoff 点的数据格式一致

### 检查点
- WeFlow/QQ TXT → parse_txt message dict
- message dict → cluster_topics → 线程分离
- candidates → Claude prompt → graph.json
- graph.json → calibrator → schema validator → obsidian_writer
- vault .md → frontmatter 字段 → wikilink 格式
- graph.json → context_assembler

### 触发下一个 Phase 的标志
- 数据从起点到终点全线贯通
- 无 P0 "写了但没接入"问题

---

## Phase 6: 双审计（最高思考）

### 做什么
1. **Claude** 做完整的逐行代码审计 + 算法正确性测试 + 边界条件测试
2. **Codex** 用最高思考做独立审计
3. 两个审计结果并排对比，互补盲区
4. 修复所有 P0 和 P1 问题
5. 再次审计确认清零

### 审计覆盖
- 安全（路径穿越、注入、权限）
- 逻辑（算法正确性、数据一致性）
- 集成（写了但没接入）
- 边界（空输入、NaN、无效日期）
- 字段合约（上下游数据格式一致）

### 触发下一个 Phase 的标志
- P0/P1 全部清零
- 两次审计结论一致

---

## Phase 7: 同步到运行时

### 做什么
1. `sub-skills/*` → `C:\Users\...\.claude\skills\`（Claude Code 子命令）
2. `scripts/*.py` → `C:\Users\...\.claude\skills\chatmemory\scripts\`（运行时脚本）
3. `config.json, Claude.md, SKILL.md, README.md, ...` → `E:\chatmemory\`（配置+文档）
4. `obsidian_template/` → `E:\chatmemory\`（vault 模板）

### 触发完成标志
- `/chatmemory-*` 和 `/cm-*` 全部在 Claude Code 中可用
- `python chat_cleaner.py --obsidian` 正常运行

---

## 核心原则

| # | 原则 | 说明 |
|---|------|------|
| 1 | **先讨论，后研究** | 不要凭直觉编码 |
| 2 | **先研究，后规划** | 不要凭猜测设计 |
| 3 | **双方案，后融合** | 两个 AI 独立规划，互补盲区 |
| 4 | **逐步批，不自动** | 每个阶段停下来确认 |
| 5 | **先查接入，后查安全** | 代码是否真的连上了比 bug 更重要 |
| 6 | **只增不改** | 新版本复制旧版本，不原地改 |

---

## 触发方式
- "/init-talk-gpt-achieve-check"
- "开始新版本开发"
- "按照标准工作流"
- "启动 ChatMemory v1.x 开发"
