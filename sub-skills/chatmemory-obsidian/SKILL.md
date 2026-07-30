---
name: chatmemory-obsidian
description: >-
  Generate an Obsidian knowledge graph vault from cleaned chat records.
  Runs candidate extraction, Claude-powered semantic analysis, calibration,
  contradiction detection, and vault file generation (v1.3).
  Turns chat discussions into a navigable knowledge network with 17 colored
  relationship types and dual-axis maturity/freshness metadata.
---

# ChatMemory — Obsidian 知识图谱 (v1.3)

将清洗后的聊天记录全自动转化为 Obsidian 知识图谱 vault。

## 工作流程

### 1. 候选提取 (Phase 4-NEW)
- 线程分离 (v1.3: reply-link 评分 + Claude 仅判低置信)
- 共指标记 + 三元组候选 + 时间线索引
- 产出: candidates.json + candidates_v2.json

### 2. Claude 语义分析 (Phase 5-NEW)
- 实体归一化 + 共指消解 + 客体裂变 + 隐式关系发现
- 17 种关系类型 (含 v1.3 新增 contradicts / contextualizes)
- 产出: graph.json (schema v4)

### 3. 校准与验证 (Phase 5.5/5.6-NEW)
- 双轴校准: maturity_state + freshness_weight (指数衰减)
- 矛盾检测: preferred / normal / deprecated 三级
- Schema 校验: 阻断不合格 graph

### 4. Vault 生成 (Phase 6-NEW)
- 实体 .md (YAML frontmatter: maturity_state, freshness_weight, evidence_count, half_life_days)
- `[link_type:: xxx]` 内联字段 (Juggl 边染色)
- _timeline/ 时间线 + _moc/ 内容地图 + 增量模式 + 过期实体归档

## 使用方式

```bash
# 全自动: 清洗 + vault + NotebookLM
python scripts/chat_cleaner.py input.txt --obsidian-then-notebooklm

# 仅 vault (不产出 NotebookLM 输出)
python scripts/chat_cleaner.py input.txt --obsidian-only

# vault + 项目背景装配
python scripts/chat_cleaner.py input.txt --obsidian --assemble "项目描述"

# 强制全量重建
python scripts/chat_cleaner.py input.txt --obsidian --no-incremental
```

## 图谱染色

- **节点**: 7 色按文件夹 (Obsidian 原生 graph.json groups)
- **边**: 17 色按关系类型 (Juggl [link_type:: xxx])
- supersedes=深红加粗, uses=蓝实线, contradicts=红虚线, related_to=灰虚半透明...

## 打开 Vault

1. 打开 [Obsidian](https://obsidian.md)
2. "Open folder as vault" → `E:/chatmemory/vaults/default`
3. 安装推荐插件: Dataview, Breadcrumbs, Juggl
4. Graph View 查看知识网络; `_moc/Home.md` 查看统计面板

## 触发方式
- "/chatmemory-obsidian"
- "生成 Obsidian 知识图谱"
- "把聊天记录转成知识图谱"
- "构建 Obsidian vault"

## 相关子命令
- `/chatmemory-wechat` — 微信数据源
- `/chatmemory-qq` — QQ 数据源
- `/cm-obsidian-search` — 图谱搜索与检索

## 核心模块
- `scripts/graph_extractor.py` — 候选抽取
- `scripts/graph_calibrator.py` — 双轴校准
- `scripts/contradiction_resolver.py` — 矛盾检测
- `scripts/obsidian_writer.py` — vault 写入
- `scripts/chat_cleaner.py` — 集成入口
