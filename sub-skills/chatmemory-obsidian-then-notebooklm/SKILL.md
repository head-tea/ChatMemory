---
name: chatmemory-obsidian-then-notebooklm
description: >-
  Full automated pipeline: clean chat records → build Obsidian knowledge graph vault
  → auto-upload to NotebookLM with KG enrichment.
  Combines --obsidian and --notebooklm-enrich in one command.
  Use when the user wants the complete end-to-end KG + NotebookLM workflow.
---

# ChatMemory — Obsidian → NotebookLM 全自动管道

清洗聊天记录 → 构建 Obsidian 知识图谱 → 自动上传 NotebookLM（带 KG 增强）。

## 工作流程

```
chat_cleaner.py input.txt --obsidian-then-notebooklm
    │
    ├─ Phase 0-3: 解析 + 清洗 + 碎片合并 + 链接展开
    ├─ Phase 4: 主题聚类
    ├─ Phase 4-NEW: 候选抽取 (candidates.json + candidates_v2.json)
    ├─ Phase 4.5-NEW: v1.3 候选生成
    ├─ Phase 5-NEW: Claude 语义分析 → graph.json (schema v4)
    ├─ Phase 5.5-NEW: 双轴校准 + 矛盾检测
    ├─ Phase 5.6-NEW: Schema 校验
    ├─ Phase 6-NEW: Obsidian vault (.md + MOC + _timeline_)
    └─ 🆕 自动调用 chatmemory_notebooklm.py upload --notebooklm-enrich
         └─ graph.json → 实体列表 + 关系 + 缺口 → 注入 NotebookLM 分析
```

## 使用方式

```bash
python scripts/chat_cleaner.py input.txt --obsidian-then-notebooklm

# 附加 --assemble 可在 vault 生成后产出项目背景文档
python scripts/chat_cleaner.py input.txt --obsidian-then-notebooklm --assemble "项目描述"
```

## 触发方式
- "/chatmemory-obsidian-then-notebooklm"
- "全自动知识图谱加 NotebookLM"
- "obsidian 加 notebooklm"

## 相关子命令
- `/chatmemory-obsidian` — 仅建图谱，不上传 NotebookLM
- `/chatmemory-obsidian-upgrade` — 升级已有图谱到 v1.3
- `/cm-obsidian-init` — 项目背景装配
