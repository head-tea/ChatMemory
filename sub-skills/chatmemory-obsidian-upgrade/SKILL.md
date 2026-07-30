---
name: chatmemory-obsidian-upgrade
description: >-
  Update an existing project/chat to the Obsidian knowledge graph vault.
  Runs the full KG pipeline (candidate extraction → Claude analysis →
  calibration → vault generation) without producing NotebookLM output.
  Equivalent to chat_cleaner.py --obsidian-only.
  Use when you want to refresh a project's knowledge graph without touching NotebookLM.
---

# ChatMemory — 更新项目到知识图谱

将已有项目的聊天记录更新到 Obsidian 知识图谱 vault。
不产出 NotebookLM 输入文件，专注图谱更新。

## 工作流程

```
chat_cleaner.py input.txt --obsidian-only
    │
    ├─ Phase 0-3: 解析 + 清洗 + 碎片合并 + 链接展开
    ├─ Phase 4: 主题聚类
    ├─ Phase 4-NEW: 候选抽取
    ├─ Phase 4.5-NEW: v1.3 候选生成
    ├─ Phase 5-NEW: Claude 语义分析 → graph.json (schema v4)
    ├─ Phase 5.5-NEW: 双轴校准 (maturity_state + freshness_weight)
    ├─ Phase 5.6-NEW: 矛盾检测 + Schema 校验
    └─ Phase 6-NEW: Obsidian vault (.md + MOC + _timeline_)
```

## 使用方式

```bash
# 更新项目到图谱（不产出 NotebookLM 文件）
python scripts/chat_cleaner.py input.txt --obsidian-only

# 增量更新（默认）
python scripts/chat_cleaner.py input.txt --obsidian-only

# 强制全量重建
python scripts/chat_cleaner.py input.txt --obsidian-only --no-incremental

# 更新 + 装配项目背景
python scripts/chat_cleaner.py input.txt --obsidian-only --assemble "项目描述"
```

## 触发方式
- "/chatmemory-obsidian-upgrade"
- "更新项目到图谱"
- "刷新知识图谱"
- "把聊天记录更新到 Obsidian"

## 相关子命令
- `/chatmemory-obsidian` — 建图谱 + 保留 NotebookLM 文件
- `/chatmemory-obsidian-then-notebooklm` — 建图谱 + 自动上传 NotebookLM
- `/cm-obsidian-search` — 图谱搜索
