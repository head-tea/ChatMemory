---
name: cmv-check-wx-qq
description: >-
  Two-tier review of uncertain entity merges between WeChat and QQ knowledge graphs.
  Tier 1: Claude AI auto-reviews candidates using semantic understanding —
  high-confidence decisions applied automatically.
  Tier 2: Only ambiguous cases are escalated to the user for manual approval.
  Use when vault_merger flags uncertain cross-platform entity matches.
---

# ChatMemory — 跨平台实体审核（双层）

双层审核机制：AI 先审，审不明白的再交给人。

## 工作流程

```
merge_candidates.jsonl
    │
    ▼
Tier 1: Claude AI 自动审核
    ├─ 读取每个候选的实体名称、描述、别名、类型、来源
    ├─ 用语义理解判断是否同一概念
    ├─ confidence ≥ 0.85 (AI确信)    → auto-apply merge/separate
    ├─ confidence < 0.50 (AI确信不同) → auto-apply separate
    └─ 0.50 ≤ confidence < 0.85       → escalate to Tier 2
    │
    ▼
Tier 2: 用户手动审核 (仅模糊 case)
    ├─ 逐条展示 AI 不确定的候选
    ├─ "微信 X vs QQ Y，像不像？"
    └─ 用户决定: merge / separate / skip
    │
    ▼
写回 merge_candidates.jsonl + 重新合并 vault
```

## Tier 1: AI 自动审核规则

Claude 在审核时考虑:

1. **名称语义**：两个名字是不是同一个概念的不同表述
   - "RAG" vs "RAG检索增强" → 同一概念
   - "Claude Code" vs "Codex CLI" → 不同工具
2. **别名交叉**：A 的别名是否包含 B 的名字（反之亦然）
3. **描述重叠**：描述的关键词重叠度
4. **类型一致**：都是 tool？都是 concept？跨类型→大概率不同
5. **来源上下文**：同一个群提到的 vs 不同群各自独立出现的

### AI 决策置信度

| 置信度 | AI 决策 | 含义 |
|:---:|------|------|
| ≥ 0.85 | **自动应用** | AI 非常确定，不需要人看 |
| 0.50-0.85 | **升级给人** | AI 不确定，需要人工判断 |
| < 0.50 | **自动分开** | AI 非常确定它们是不同的，直接 separate |

## Tier 2: 用户审核

只展示 AI 不确定的候选（0.50-0.85 区间）。

```markdown
### 候选 #3 / 总共 5 (AI 不确定)

**实体 A**: `RAG` (wechat/Agent科研交流群)
  - 描述: 检索增强生成技术
  - 置信度: 0.82 | 讨论次数: 18

**实体 B**: `RAG检索增强` (qq/2026TAAC民间交流群)
  - 描述: RAG检索增强
  - 置信度: 0.61 | 讨论次数: 3

**系统判断**: 相似度 0.78 | partial_alias_match
**AI 判断**: 不确定 — 名称部分重叠，但 QQ 群表述不同

你的决定？ merge / separate / skip
```

## 使用方式

```bash
# 完整审核流程（AI先审，再人工）
/cmv-check-wx-qq

# 只看 AI 审核结果（不触发人工）
/cmv-check-wx-qq --ai-only

# 只看待人工审核的
/cmv-check-wx-qq --pending
```

## 审核完成后

```
审核摘要:
  AI 自动合并: 3 个
  AI 自动分开: 2 个
  升级人工: 2 个 → 合并 1, 分开 1
  总计: 7 个候选项全部处理
```

## 相关子命令
- `/chatmemory-obsidian` — 生成知识图谱
- `/cm-obsidian-search` — 图谱搜索
