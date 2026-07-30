---
name: cm-obsidian-search
description: >-
  Search and retrieve knowledge from the ChatMemory Obsidian knowledge graph vault.
  Supports typed traversal, hybrid recall, expert finding, gap detection,
  and project context assembly. Use when the user asks to search the knowledge
  graph, find experts, check knowledge gaps, or assemble project background.
---

# ChatMemory Obsidian Search (v1.3)

搜索和检索 ChatMemory Obsidian 知识图谱 vault 中的知识。
支持四种检索模式。

## 四种检索模式

### Mode 1: 语义搜索 / Semantic Search
**触发词**: "搜索"、"查找"、"找一下"、"有没有关于X的"

```
从 vault 中查找与查询相关的知识节点。
使用混合召回（名称+别名+关键词+描述匹配）。
按 freshness_weight 和 confidence 排序。
```

### Mode 2: 专家发现 / Expert Finder
**触发词**: "谁懂"、"谁会"、"找专家"、"请教谁"

```
查找在特定领域有贡献的人员。
基于 person 类型实体的 reference_count 和关联关系。
```

### Mode 3: 知识缺口 / Knowledge Gap Detection
**触发词**: "知识缺口"、"缺失"、"空白"、"还缺什么"

```
扫描 vault 找出低置信度、低覆盖度的实体。
按 gap severity (置信度 < 0.4 = 高, 0.4-0.55 = 中) 分类。
```

### Mode 4: 项目背景装配 / Project Context Assembly
**触发词**: "项目背景"、"上下文"、"启动准备"、"assemble context"

```
输入项目描述 → 装配完整的结构化背景文档。
包含: 方法论文档、技术决策、可请教人员、知识缺口、图谱统计。
```

## 使用方式

```bash
# 搜索
python scripts/context_assembler.py "ROS2 nav2 配置" E:/chatmemory/cache/cleaned/xxx_graph.json

# 专家发现
python scripts/context_assembler.py "运动学专家" E:/chatmemory/cache/cleaned/xxx_graph.json

# 项目背景
python scripts/context_assembler.py "视觉伺服机械臂" E:/chatmemory/cache/cleaned/xxx_graph.json \
    --output project_context.md

# 图遍历
python scripts/graph_traversal.py E:/chatmemory/cache/cleaned/xxx_graph.json entity_id --max-hops 2
```

或者在 Claude Code 中直接对话:
- "/cm-obsidian-search 搜索逆运动学"
- "/cm-obsidian-search 找运动控制方面的专家"
- "/cm-obsidian-search 检查知识缺口"
- "/cm-obsidian-search 为视觉伺服项目装配背景"

## 核心技术栈

| 引擎 | 说明 |
|------|------|
| `graph_traversal.py` | 类型化多跳遍历——15种关系各有独立 hop budget |
| `context_assembler.py` | 混合召回 + 子图提取 + 校准 + 文档生成 |
| `relation_registry.py` | 17种关系类型元数据（半衰期/hop预算/优先级） |
| `graph_calibrator.py` | 双轴校准（成熟度+maturity_state + 新鲜度+freshness_weight） |

## 排序策略

搜索结果按复合得分排序:
```
score = recall_match * 0.30
      + confidence * 0.25
      + freshness_weight * 0.25
      + maturity_priority * 0.20
```

- preferred 状态的关系优先
- deprecated 状态默认排除（可手动包含）
- 置信度 < 0.4 的实体标记为"低置信度"
