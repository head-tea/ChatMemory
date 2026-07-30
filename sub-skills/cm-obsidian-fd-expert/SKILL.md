---
name: cm-obsidian-fd-expert
description: >-
  Find domain experts from the ChatMemory Obsidian knowledge graph.
  Searches person-type entities ranked by reference_count and relationship
  connections. Use when the user asks "who knows X", "find expert for Y",
  or "who should I ask about Z".
---

# ChatMemory — 专家发现

从知识图谱中找出在特定领域有贡献的人员。

## 搜索逻辑

```
用户: "谁懂 ROS2 导航"
    │
    ▼
1. 混合召回: 查询 "ROS2 导航" → 匹配 person 实体的关联 topic
2. 人物排序: 按 reference_count + 关联关系数 + freshness_weight
3. 输出: 人员列表 + 贡献领域 + 活跃度 + 最近活跃时间
```

## 使用方式

```bash
python scripts/context_assembler.py "ROS2 导航专家" graph.json
```

或在 Claude Code 中:
- "/cm-obsidian-fd-expert ROS2 导航"
- "找运动控制方面的专家"
- "谁懂逆运动学"

## 输出格式

```markdown
## 专家: 张三
- 相关讨论: 12 次
- 关联领域: 逆运动学, ROS2 导航, 实时控制
- 最近活跃: 2026-06-02
- 贡献: 提出了解析法求解方案, 验证了 UR5 通信协议

## 专家: 李四
- ...
```

## 相关子命令
- `/cm-obsidian-search` — 语义搜索
- `/cm-obsidian-weak` — 知识缺口检测
- `/cm-obsidian-init` — 项目背景装配
