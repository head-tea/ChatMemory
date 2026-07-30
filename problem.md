# ChatMemory v1.3 — 全量融合测试问题追踪

> 测试日期：2026-06-05
> 测试范围：微信「Agent科研交流群【1群」+「大学扛把子·5群」+ QQ「2026TAAC民间交流群」
> 测试目标：全流程（导出→清洗→知识图谱→合并→vault→NotebookLM）

---

## 问题列表

### #1 — QCE 启动终端不可见
- **阶段**：QQ 导出 > 启动 QCE
- **严重程度**：P1（影响可用性）
- **现象**：`qq_launch.py` 以 `subprocess.DEVNULL` 后台启动 QCE，用户看不到终端窗口，无法扫码登录
- **根因**：`qq_launch.py` 中 `subprocess.Popen` 使用了 `stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL`，完全静默执行。QCE 的 launcher-user.bat 需要在前台可见窗口运行，让用户看到二维码和登录状态
- **临时方案**：改用 `powershell -Command Start-Process` 显式启动
- **修复方向**：在 `qq_launch.py` 中检测平台后用 `cmd /c start` 或 `powershell Start-Process` 替代 `subprocess.Popen(..., DEVNULL)`

### #2 — QQ 进程残留冲突
- **阶段**：QQ 导出 > 启动 QCE
- **严重程度**：P1（阻塞性）
- **现象**：启动 QCE 前有 13 个 QQ.exe 残留进程。QCE 需要完全干净的 QQ 环境才能注入并弹出二维码
- **根因**：Windows QQ 客户端关闭后可能留下后台进程（托盘、通知等）
- **修复方向**：`qq_launch.py` 增加预检——检测正在运行的 QQ.exe 进程数，若 > 0 则提示用户关闭后再继续

### #3 — QQ 分页死循环 (P0)
- **阶段**：QQ 导出 > 消息分页
- **严重程度**：P0（数据丢失 + 死循环）
- **现象**：`qq_export.py` 分页逻辑陷入无限循环。第一个 batch 返回 96 条后，后续所有 batch 返回相同的 65 条消息，永无新数据
- **根因**：
  1. OneBot 的 `message_seq` 字段并非序号而是随机 message_id（如 53524472, 936371445, 2006494404）
  2. 代码用 `oldest_seq - 1` 构造不存在的 ID 做分页参数，API 返回 "消息不存在" 错误
  3. 即使用 `oldest_seq`（不减 1），API 返回结果与第一批高度重叠（52/65 条重复），因为传入 message_seq 后 API 返回的是该消息**之后**（更新）的消息而非之前（更旧）的消息
  4. `len(msgs) < batch` (65 < 100 → False) 退不出循环，`oldest_seq` 永远不变，死循环
- **影响**：最多只能获取 96 条消息（无分页的默认返回量）。311 人群无法获取全量历史
- **修复方向**：
  1. 调研 OneBot API 的真实分页参数（可能是 `message_id` 而非 `message_seq`，或需要 `get_group_msg_history` 的其他参数）
  2. 增加循环上限保护（max_iterations）
  3. 增加去重判断后退出的 stall guard（连续 N 次无新消息→退出）

### #4 — QQ 导出控制台编码乱码
- **阶段**：QQ 导出 > 输出显示
- **严重程度**：P3（仅影响显示）
- **现象**：群名 "2026TAAC民间交流群" 在控制台显示为 "2026TAAC��佻��Ⱥ"
- **根因**：Windows 控制台 GBK 编码无法正确显示部分 Unicode 字符
- **修复方向**：输出前做 `sys.stdout.encoding` 检测，必要时 encode/decode 处理

### #5 — 微信导出 contact 匹配失败（编码问题）
- **阶段**：微信导出 > contact 匹配
- **严重程度**：P1（阻塞特定群名）
- **现象**：`--contact "Agent科研交流群"` 和 `--contact "大学扛把子"` 均匹配失败（"No contact matching"），但 API 中确实存在这些群
- **根因**：控制台 GBK 编码导致中文字符乱码传递到匹配逻辑。`get_sessions()` 获取的 `displayName` 在 GBK 终端下显示为乱码
- **修复方向**：在 `main()` 中强制使用 UTF-8 编码处理 session name 匹配，或在 API 响应处理时确保 Unicode 保持正确

### #6 — 大学扛把子·5群 导出挂死
- **阶段**：微信导出 > 大学扛把子·5群
- **严重程度**：P1
- **现象**：调用 `export_session` 后程序挂死（既无输出也不退出），Agent 群 13,761 条正常导出但此群卡住
- **根因**：待排查。可能与消息的特殊类型（大量 type=47 系统表情消息）或分页逻辑的特殊边界条件有关
- **修复方向**：增加超时机制 + 详细日志

### #7 — 微信消息去重 ID 字段名不匹配
- **阶段**：微信导出 > 消息去重
- **严重程度**：P2
- **现象**：`export_session` 中用 `m.get('id') or m.get('messageId') or m.get('msgSvrId')` 获取消息 ID，但 API 实际返回的字段是 `localId` 和 `serverId`，导致所有消息走 fallback 去重（createTime+content 组合）
- **根因**：字段名不一致
- **修复方向**：改为 `m.get('localId') or m.get('serverId') or m.get('id') or m.get('messageId')`

### #8 — Phase 5 Claude Analysis 在 Claude Code 会话内失败 (P0)
- **阶段**：知识图谱 > Phase 5-NEW Claude 语义分析
- **严重程度**：P0（阻塞图谱生成）
- **现象**：`chat_cleaner.py` 的 `_run_claude_analysis()` 调用 `subprocess.run(["claude", "-p", prompt])` 在 Claude Code 会话内执行失败或超时，导致 graph.json 未生成。"claude CLI failed or timed out"
- **根因**：`claude` CLI 在 Claude Code 会话内无法嵌套调用。`_run_claude_analysis` 的设计假定了独立命令行环境
- **影响**：知识图谱管线在 Phase 5 断裂，Phase 6 vault 写入被跳过
- **临时方案**：手动编写 candidates_v2 → graph.json 转换脚本，绕过 Claude 语义分析（损失语义精炼）
- **修复方向**：
  1. 增加备选方案：当 CLI 不可用时，Python rule-based fallback 直接生成 graph.json
  2. 或改为 API 模式调用而非 CLI 模式
  3. 或设计独立微服务管道，chat_cleaner 只负责清洗+candidates，图谱生成由独立触发器完成

### #9 — candidates_v2 → graph.json 转换关系丢失
- **阶段**：知识图谱 > graph.json 生成
- **严重程度**：P2（影响图谱完整性）
- **现象**：手动转换脚本将 1,884 条 relation_candidates 缩减为仅 2 条 relationships。因为 subject_hint/object_hint 是文本片段，无法与 entity mention 精确匹配
- **根因**：relation_candidates 使用原始文本作为标识符，未在候选阶段完成实体 ID 绑定
- **修复方向**：在 candidate_generator 阶段增加实体 ID 绑定，让 relation_candidates 直接引用 entity_id

### #10 — NotebookLM KG 增强失败：graph.json 路径不匹配
- **阶段**：NotebookLM > KG enrichment
- **严重程度**：P2（功能降级）
- **现象**：`--notebooklm-enrich` 报 "KG enrichment: graph.json not found, skipping"，两个群均未获得 KG 上下文增强
- **根因**：NotebookLM 脚本查找 graph.json 的路径规则与 chat_cleaner 生成路径不一致
- **修复方向**：统一 graph.json 命名规范或增加路径搜索逻辑

### #11 — 实体候选中混入 HTML/XML 标签碎片
- **阶段**：知识图谱 > 候选生成
- **严重程度**：P2（数据质量）
- **现象**：merge_candidates 中出现名为 `><title>����` 的实体，来自 XML/HTML 解析残留
- **根因**：candidate_generator 从消息内容提取实体时未过滤 HTML/XML 标签片段。Phase 0 XML 解析有 16 条失败，可能部分 XML 未被正确清理
- **修复方向**：在 candidate_generator 中增加 HTML/XML 标签正则过滤

### #12 — 多源合并混入旧版本 graph 文件
- **阶段**：图谱合并 > source graph 发现
- **严重程度**：P3（影响准确性）
- **现象**：`vault_merger.py merge` 找到了 4 个源图谱而非预期的 2 个。其中包括旧版本导出生成的 graph.json（01:40 的 QQ export + 06-04 的 Agent export）
- **根因**：`find_source_graphs()` 使用 glob 匹配所有 `*_graph.json`，不区分新旧
- **修复方向**：增加时间戳过滤或优先使用最新版本

---

## Codex 独立审计补充发现

> Codex 以最高思考对全量代码进行独立审计，额外发现以下 6 个隐蔽问题：

### #13 — Merge 决策改 entity_id 但不改 relationships (P1)
- **阶段**：图谱合并 > 人工审核应用
- **严重程度**：P1（数据损坏）
- **文件**：`vault_merger.py:85-91`
- **现象**：应用人工 merge 决策时只修改 `entities[].entity_id`，不同步修改 `relationships[].source/target`，产生指向旧 ID 的悬空边
- **根因**：`cmd_merge()` 第 85-91 行只遍历 entities 改名，未处理 relationships 引用
- **修复方向**：merge 后重建 id_map 并遍历所有 relationships 做 source/target 重映射

### #14 — Claude 失败后留下坏 graph.json 无备份 (P1)
- **阶段**：知识图谱 > Claude 分析
- **严重程度**：P1（数据风险）
- **文件**：`graph_extractor.py:735-792`
- **现象**：atomic replace 逻辑有缺陷——让 Claude 直接写 `graph_path` 而非 `tmp_path`。JSON 无效时只返回 False 不删除坏文件
- **根因**：代码声明"temp file + atomic replace"但 Claude 实际写的是最终路径而非临时路径
- **修复方向**：让 Claude 写 `tmp_path`，验证通过后 `os.replace(tmp_path, graph_path)`

### #15 — NotebookLM 可能使用旧 graph 绕过新鲜度检查 (P2)
- **阶段**：NotebookLM > 自动上传
- **严重程度**：P2
- **文件**：`chat_cleaner.py:1041`
- **现象**：Claude 失败后 `candidates=None` 跳过了 Phase 6，但 `--obsidian-then-notebooklm` 路径只检查 `os.path.exists(graph_path)`，旧备份 graph 仍会触发上传
- **根因**：新鲜度检查仅在 sync_vault 路径，auto-upload 路径缺失
- **修复方向**：auto-upload 前检查 graph 生成时间是否匹配当前 run

### #16 — candidate_generator 关系索引无类型校验 (P2)
- **阶段**：知识图谱 > 候选生成
- **严重程度**：P2
- **文件**：`candidate_generator.py:121-123`
- **现象**：`extract_entity_mentions()` 校验了 `isinstance(idx, int)`，但 `extract_relation_candidates()` 直接用 `0 <= indices[i] < len(messages)`，若出现 -1、字符串或 None 会 TypeError
- **根因**：两处校验不一致
- **修复方向**：统一起始处做 `isinstance(idx, int) and 0 <= idx < len(messages)` 校验

### #17 — Source graph JSON 读取失败被静默吞掉 (P2)
- **阶段**：图谱合并 > 源文件加载
- **严重程度**：P2
- **文件**：`vault_merger.py:78-83`
- **现象**：`except Exception: pass` 静默跳过损坏的 JSON 文件，用户看到 "Found N" 但实际参与 merge 的可能少于 N
- **根因**：无错误日志、无计数修正
- **修复方向**：打印文件名+错误原因，修正源文件计数

### #18 — _run_claude_analysis 创建临时文件但从未使用 (P3)
- **阶段**：知识图谱 > Claude 分析
- **严重程度**：P3
- **文件**：`graph_extractor.py:750-759`
- **现象**：750-755 行写了临时 prompt 文件，但 758-759 行仍把完整 prompt 作为命令行参数传给 `claude -p`，临时文件从未被读取
- **根因**：实现与设计不一致，可能是重构残留
- **修复方向**：改为 `claude -p "$(cat prompt_file)"` 或直接移除文件创建逻辑

---

## 双通道审计最终结论

| 严重度 | 数量 | 问题编号 |
|:---:|:---:|------|
| **P0** | 2 | #3 QQ分页, #8 Claude CLI |
| **P1** | 6 | #1 QCE终端, #2 QQ残留, #5 微信匹配, #6 扛把子挂死, #13 merge悬空边, #14 坏graph残留 |
| **P2** | 7 | #7 去重字段, #9 关系绑定, #10 KG路径, #11 HTML碎片, #15 新鲜度绕过, #16 索引校验, #17 静默吞错 |
| **P3** | 3 | #4 编码乱码, #12 旧文件混入, #18 未使用tempfile |
| **合计** | **18** | Claude 发现 12 + Codex 发现 6 |

---

## 测试结果摘要

| 阶段 | 状态 | 关键指标 |
|------|:----:|------|
| QQ 启动+扫码 | ✅ | OneBot API ready, user_id=1898160 |
| QQ 导出 | ⚠️ | 96 条（分页 bug 限制） |
| 微信 Agent 导出 | ✅ | 13,761 条 → 1,673 KB |
| 微信 大学扛把子导出 | ❌ | 挂死，0 条 |
| QQ 清洗 | ✅ | 93→50 条（53.8%） |
| Agent 清洗 | ✅ | 13,007→7,846 条（60.3%） |
| KG 候选生成 | ✅ | QQ:13 entities, Agent:6,174 entities |
| Claude 语义分析 | ❌ | CLI 嵌套失败，手动 fallback |
| graph.json 生成 | ⚠️ | 实体保留，关系丢失严重 |
| 图谱合并 | ✅ | 351 实体, 5,856 auto-merged, 4 待审 |
| Vault 生成 | ✅ | 351 实体写入 Obsidian |
| NotebookLM QQ | ✅ | 9b3b0163, 1 topic |
| NotebookLM Agent | ✅ | d5c72ad0, 3 chunks, 136 topics |
| KG 增强 | ❌ | graph.json 路径不匹配 |

**总计：Claude 12 + Codex 6 = 18 个问题（P0×2, P1×6, P2×7, P3×3）**
