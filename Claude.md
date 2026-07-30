# ChatMemory — Claude Code Project Context (v1.3)

## What This Project Is

ChatMemory 是微信/QQ 聊天记录的完整自动化处理流水线：
导出 → 清洗 → 知识图谱 (Obsidian vault) → NotebookLM 深度分析 → 跨平台图谱合并检索。
v1.3 新增：微信 QQ 双平台知识图谱合并、双轴成熟度/新鲜度校准、项目背景装配器。

## Mandatory Skill Rules

以下规则**必须**在每次会话中遵守。对应场景必须调用对应技能，不得跳过。

### 调研阶段（写任何代码之前）
| 触发条件 | 必须调用的技能 | 顺序 |
|----------|---------------|------|
| 新功能开发、技术选型、依赖引入 | `search-first` | 第 1 步 |
| 需要了解最新 API/库文档 | `documentation-lookup` | 第 2 步 |
| 需要多源深度搜索 | `deep-research` | 第 3 步 |

### 文档阶段
| 触发条件 | 必须调用的技能 | 作用 |
|----------|---------------|------|
| 写 README、TUTORIAL、CHANGELOG | `article-writing` | 一次性高质量长文产出 |
| 首次创建项目文档 | `brand-voice` | 建立风格档案 |
| 文档初稿完成后 | `humanizer` | 去掉 AI 味 |
| GitHub 仓库操作 | `github-ops` | 自动处理细节 |

### 代码审查/审计阶段
| 触发条件 | 必须调用的技能 | 作用 |
|----------|---------------|------|
| 提交前审查 | `security-review` | 安全漏洞扫描 |
| 代码重构后 | `simplify` | 消除冗余、检查质量 |
| 多文件大改动后 | `verification-loop` | 编译→类型→测试→安全→diff |
| 全面审计 | `codex:rescue` + 手动最高思考 | 双通道独立审计 |

### 版本迭代工作流
新版本开发遵循 `/init-talk-gpt-achieve-check` 工作流：
讨论→GPT研究→双AI方案→逐步执行→集成审计→同步上线

## How to Use

```
在 Claude Code 中说:
  "导出微信最近一周的聊天记录"
  "把 Agent 群的聊天记录清洗并生成技术周报"
  "导出QQ群聊并构建知识图谱"
  "合并微信和QQ的知识图谱"
  "审核跨平台实体合并"
```

## Sub-Commands

| 子命令 | 功能 | 平台 |
|--------|------|:---:|
| `/chatmemory-wechat` | 导出微信聊天 → 清洗 → 分析 | 微信 |
| `/chatmemory-qq` | 导出 QQ 群聊 → 清洗 → 分析 | QQ |
| `/chatmemory-obsidian` | 清洗 + 构建知识图谱 vault | 双平台 |
| `/chatmemory-obsidian-upgrade` | 仅更新图谱（不产出 NotebookLM 文件） | 双平台 |
| `/chatmemory-obsidian-then-notebooklm` | 图谱 + 自动上传 NotebookLM (KG 增强) | 双平台 |
| `/cm-obsidian-search` | 语义搜索知识图谱 | 双平台 |
| `/cm-obsidian-fd-expert` | 专家发现 | 双平台 |
| `/cm-obsidian-weak` | 知识缺口检测 | 双平台 |
| `/cm-obsidian-init` | 项目背景装配 | 双平台 |
| `/cmv-check-wx-qq` | 跨平台实体审核（双层 AI+人工） | 双平台 |

### Pipeline Commands

```bash
# === 导出 ===
python wechat_export.py --all --days 7                      # 微信导出
python wechat_export.py --contact "群名" --exact             # 指定群
python qq_export.py --all --days 7                           # QQ导出
python qq_export.py --contact "群名"                         # 指定QQ群

# === 清洗 ===
python chat_cleaner.py input.txt                              # 清洗
python chat_cleaner.py input.txt --sender "name"              # 过滤某人
python chat_cleaner.py input.txt --skip-links                 # 跳过链接

# === 知识图谱 (v1.2+) ===
python chat_cleaner.py input.txt --obsidian                   # KG + NotebookLM文件
python chat_cleaner.py input.txt --obsidian-only              # 仅KG
python chat_cleaner.py input.txt --obsidian --no-incremental  # 全量重建
python chat_cleaner.py input.txt --obsidian --vault-path "D:/MyVault"

# === 知识图谱 + NotebookLM (v1.3) ===
python chat_cleaner.py input.txt --obsidian-then-notebooklm   # 全自动
python chat_cleaner.py input.txt --obsidian --assemble "项目描述"  # +项目背景

# === 多源合并 (v1.3) ===
python chat_cleaner.py wx.txt --obsidian --platform wechat --group-id "Agent群"
python chat_cleaner.py qq.txt --obsidian --platform qq --group-id "TAAC群"
python vault_merger.py merge                                   # 合并per-group graphs
python vault_merger.py merge --generate-vault                  # 合并+同步vault
python vault_merger.py candidates -v                           # 查看审核候选项

# === NotebookLM ===
python chatmemory_notebooklm.py inspect                        # 扫描群组
python chatmemory_notebooklm.py upload --group "群名"          # 上传
python chatmemory_notebooklm.py upload --group "群名" --notebooklm-enrich  # KG增强
python chatmemory_notebooklm.py weekly --group "群名"          # 周报PDF
python chatmemory_notebooklm.py deep --group "群名" --anchor "keyword"  # 专题
python chatmemory_notebooklm.py mind-map --group "群名"        # 导图JSON
```

## Prerequisites

| # | 条件 | 说明 |
|---|------|------|
| 1 | WeFlow.exe | `E:\chatmemory\tool\WeFlow\WeFlow.exe` |
| 2 | QCE (QQ) | `E:\chatmemory\tool\QCE\NapCat-QCE-Windows-x64\launcher-user.bat` |
| 3 | `CHATMEMORY_WEFLOW_TOKEN` | 环境变量 |
| 4 | WeChat / QQ 已登录 | WeFlow / QCE 界面可见聊天记录 |
| 5 | `notebooklm login` | 一次性浏览器认证 |
| 6 | `pip install -r requirements.txt` | fpdf2, hanlp 等 |
| 7 | Obsidian (可选) | 打开生成的 vault |

## Key Paths

| 路径 | 用途 |
|------|------|
| `E:\chatmemory\` | 项目根 |
| `E:\chatmemory\cache\raw_exports\` | 原始导出 TXT |
| `E:\chatmemory\cache\cleaned\` | 清洗输出 + per-group graphs + merged_graph.json |
| `E:\chatmemory\cache\cleaned\merge_candidates.jsonl` | 跨平台实体合并候选项 |
| `E:\chatmemory\exports\wechat\{群名}\{run_id}\` | NotebookLM 报告 |
| `E:\chatmemory\vaults\default\` | Obsidian 知识图谱 vault |
| `E:\chatmemory\config.json` | 统一配置 |
| `E:\chatmemory\cleaning_rules.json` | 清洗规则 |

## Scripts

| 脚本 | 行数 | 职责 |
|------|------|------|
| `config_loader.py` | ~110 | 统一配置入口 (← config.json) |
| `utils.py` | ~70 | 共享工具 + safe_filename |
| `wechat_launch.py` | ~50 | WeFlow 自动启动 |
| `wechat_export.py` | ~340 | 微信 HTTP API 导出 (分页+去重+停滞检测) |
| `qq_launch.py` | ~70 | QCE 自动启动, 轮询 OneBot API |
| `qq_export.py` | ~300 | QQ OneBot API 导出, 复刻 wechat_export 模式 |
| `chat_cleaner.py` | ~1050 | 6阶段清洗 + Obsidian KG 管线集成 |
| `message_normalizer.py` | ~380 | 共享消息解析器 |
| `link_expander.py` | ~590 | URL 展开 (SSRF 防护 + 并发) |
| `graph_extractor.py` | ~800 | Phase 4-NEW 候选抽取 + Phase 5 Claude 自动化 |
| `graph_calibrator.py` | ~260 | 双轴校准 (maturity_state + freshness_weight) |
| `contradiction_resolver.py` | ~200 | preferred/normal/deprecated 矛盾检测 |
| `schema_validator.py` | ~200 | graph.json schema v4 校验 |
| `relation_registry.py` | ~310 | 17种关系类型真相源 (半衰期/hop/优先级) |
| `thread_disentangler.py` | ~280 | v1.3 三层线程分离 (merge→reply-link→LLM) |
| `candidate_generator.py` | ~170 | 候选生成 (Phase 5 Stage 1) |
| `graph_traversal.py` | ~210 | 类型化多跳遍历 (per-relation hop budgets) |
| `obsidian_writer.py` | ~1150 | Phase 6-NEW vault写入 (.md+MOC+timeline) |
| `entity_resolver.py` | ~370 | 跨源实体匹配 + 合并 (7阶段) |
| `vault_merger.py` | ~250 | 多源图谱合并编排 (merge/sync/candidates) |
| `context_assembler.py` | ~320 | 项目背景装配器 (混合召回→子图→校准→文档) |
| `chatmemory_notebooklm.py` | ~1500 | NotebookLM 管道 (6 命令) |

## v1.3 Graph Schema (schema_version 4)

```json
{
  "schema_version": 4,
  "graph_type": "merged",
  "entities": [{
    "entity_id": "src_id/local_id",
    "name": "Display Name",
    "type": "tool|person|concept|decision|resource",
    "aliases": [],
    "description": "",
    "maturity_state": "seed|sprout|evergreen|archived",
    "freshness_weight": 0.0-1.0,
    "confidence": 0.0-1.0,
    "evidence_count": 0,
    "half_life_days": 120,
    "sources": [{"source_id": "...", "platform": "wechat|qq", "group_name": "..."}]
  }],
  "relationships": [{
    "relationship_id": "rel_xxx",
    "source": "entity_id", "target": "entity_id",
    "type": "17 relations",
    "state": "preferred|normal|deprecated"
  }],
  "merge_metadata": {"total_sources": 0, "auto_merged": 0, "review_needed": 0}
}
```

## v1.3 Multi-Source Vault Merge

WeChat 和 QQ 的知识图谱共存于同一个 Obsidian vault：

```
per-group graph (微信) ─┐
per-group graph (QQ)   ─┼→ vault_merger.py → merged_graph.json → obsidian_writer → vault
```

## Security

- Token: 环境变量 `CHATMEMORY_WEFLOW_TOKEN`，无回退
- Token 传输: `Authorization: Bearer` header
- URL 展开: SSRF 防护
- 路径安全: `_assert_project_path()` 强制边界
- 文件名: CON/NUL/PRN 保留名检测
- YAML/Wikilink 注入: 全部消毒

## Notes

- v1.3 累计修复 54 个 bug (P0:12, P1:19, P2:19, P3:4)
- 微信/QQ 管道完全独立，清洗管道通用
- 双轴校准: maturity_state (证据质量) ≠ freshness_weight (时间新鲜度)
- 关系遍历: 17 种关系各有独立 hop budget
- 实体匹配: 7 阶段渐进式，≥0.85 自动合并，0.60-0.85 AI 审核
- QQ 与微信在实体匹配中权重完全平等
