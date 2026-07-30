---
name: cm-obsidian-init
description: >-
  Assemble a structured project background document from the ChatMemory
  Obsidian knowledge graph. Extracts relevant methodologies, historical
  decisions, known pitfalls, domain experts, and knowledge gaps for a
  given project description. Use when starting a new project or evaluating
  a technical approach.
---

# ChatMemory — 项目背景装配

启动新项目前，从知识图谱中自动提取所有相关信息，
生成一份结构化的项目背景文档。

## 装配流程

```
用户: "7自由度机械臂 视觉伺服 ROS2 Realsense"
    │
    ▼
1. 需求分解: 实体 → [UR5, ROS2, Realsense, 逆运动学, 实时控制]
2. 混合召回: 名称+别名+关键词 → 458 个候选实体
3. 类型化子图: 种子实体 → 1-2 跳类型化遍历 → 80 个核心节点
4. 校准评分: freshness + confidence → 就绪/待复核/缺口
5. 文档生成: 分 6 个章节输出
```

## 输出文档结构

```markdown
# 项目背景: 视觉伺服机械臂

## 一、可用方法论文档 ✅
- 逆运动学/解析法 (evergreen, confidence 0.95)
- 手眼标定流程 (evergreen, confidence 0.9)

## 二、相关技术决策 🔴
- UR5 通信选型: UDP (张三, 李四, 6个月后无负面)

## 三、可请教的人员 👤
- 张三: 视觉标定, UR5, 15 次讨论
- 李四: 实时控制, MPC, 12 次讨论

## 四、已知问题 / 应避开的坑 ⚠️
- D435 深度噪声: 远距离不可靠, 已有 workaround

## 五、知识缺口 ❓
- 20ms 闭环 latency budget: 🔴 图谱中无记录
- 安全急停: 🔴 完全空白

## 六、图谱统计
- 458 个相关实体, 67 evergreen, 89 sprout
```

## 使用方式

```bash
# 从 vault 或 graph.json 装配
python scripts/chat_cleaner.py input.txt --obsidian --assemble "项目描述"

# 独立使用
python scripts/context_assembler.py "项目描述" graph.json --output project_context.md
```

或在 Claude Code 中:
- "/cm-obsidian-init 视觉伺服机械臂"
- "为 XX 项目装配背景"
- "启动准备 XX"
- "assemble context for XX"

## 相关子命令
- `/cm-obsidian-search` — 语义搜索
- `/cm-obsidian-fd-expert` — 专家发现
- `/cm-obsidian-weak` — 知识缺口检测
- `/chatmemory-obsidian` — 构建知识图谱
