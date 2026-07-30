---
name: cm-obsidian-weak
description: >-
  Detect knowledge gaps and weaknesses in the ChatMemory Obsidian knowledge graph.
  Scans for low-confidence, low-coverage entities and topics with insufficient
  discussion depth. Use when the user asks "what are we missing", "knowledge gaps",
  or "what needs more research".
---

# ChatMemory — 知识缺口检测

扫描知识图谱，找出讨论不足、置信度低、需要进一步研究的知识盲区。

## 检测逻辑

```
图谱扫描
    │
    ├─ maturity_state = seed + reference_count = 1
    │   → "被提到过一次但从未再讨论" → 🔴 高优先级缺口
    │
    ├─ confidence < 0.4
    │   → "有人提过但无验证" → 🟡 中优先级缺口
    │
    ├─ freshness_weight < 0.25
    │   → "超过半衰期未更新" → ⚪ 可能过时
    │
    └─ 无 person 实体关联
        → "无人认领的领域" → 🔵 组织盲区
```

## 使用方式

```bash
python scripts/context_assembler.py "知识缺口" graph.json
```

或在 Claude Code 中:
- "/cm-obsidian-weak"
- "检查知识缺口"
- "我们还有哪些不懂的"
- "图谱里缺什么"

## 输出格式

```markdown
## 知识缺口报告

### 🔴 高优先级 (仅提及1次，从未深入讨论)
- 视觉伺服 latency budget — 2026-03 首次提及, 无人跟进
- 安全急停协议 — 2026-04 提及, 0 次后续讨论

### 🟡 中优先级 (低置信度, 欠缺验证)
- Jetson Orin 实时性上限 — confidence 0.35, 仅单人推测

### ⚪ 可能过时 (超过半衰期)
- UR5 通信协议选型 — 最后更新 2025-08, freshness 0.18

### 🔵 组织盲区 (无人认领)
- 多传感器融合 — 有讨论但无明确负责人
```

## 相关子命令
- `/cm-obsidian-search` — 语义搜索
- `/cm-obsidian-fd-expert` — 专家发现
- `/cm-obsidian-init` — 项目背景装配
