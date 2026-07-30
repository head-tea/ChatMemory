# ChatMemory v1.4 Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将完整 ChatMemory v1.4 源码同步到 GitHub 历史分支，并交付具有私人知识库产品定位的新版 README。

**Architecture:** 以 GitHub `master` 为提交历史基线，以 `E:\cmversionmanage\cmv1.3` 为完整源码来源。先同步受版本控制的源码与模板，再重写 README，最后执行语法、配置、安全与 Git 差异验证后推送预览分支。

**Tech Stack:** Python 3、Markdown、Mermaid、Obsidian Vault、Git、Git LFS、GitHub CLI

---

### Task 1: 同步完整 v1.4 源码

**Files:**
- Source: `E:\cmversionmanage\cmv1.3\**`
- Modify/Create: repository root source, scripts, templates, sub-skills and documentation
- Preserve: `assets/**`, `deps/**`, `.gitattributes`

- [ ] **Step 1: 生成发布源文件清单**

运行：

```powershell
Get-ChildItem E:\cmversionmanage\cmv1.3 -Recurse -File
```

预期：确认约 70 个有效文件，排除 `__pycache__` 与 `*.pyc`。

- [ ] **Step 2: 将发布源覆盖到 GitHub 工作副本**

使用 PowerShell 逐文件复制，保留工作副本的 `.git`、`assets`、`deps` 和 `.gitattributes`，并确保目标文件为 UTF-8 原始内容。

- [ ] **Step 3: 审查同步差异**

运行：

```powershell
git status --short
git diff --stat
git diff --name-status
```

预期：新增 v1.4 图谱与 Obsidian 模块，不出现缓存、聊天记录、Vault 数据或密钥。

### Task 2: 重写产品发布型 README

**Files:**
- Modify: `README.md`

- [ ] **Step 1: 创建产品首屏**

首屏必须包含：ChatMemory v1.4、私人知识库定位、Local First、Obsidian Native、Knowledge Graph 徽章，以及“让每一次对话，都成为长期知识资产”的核心主张。

- [ ] **Step 2: 编写产品价值与版本升级**

明确四个转变：聊天记录到私人知识库、关键词检索到语义网络、一次性报告到持续知识资产、平台数据到用户长期记忆。

- [ ] **Step 3: 编写源码可验证的核心能力**

覆盖微信/QQ 导出、清洗、线程分离、语义分析、实体归并、矛盾处理、图谱校准、Schema 校验、Obsidian Vault、图遍历、项目上下文装配和 NotebookLM。

- [ ] **Step 4: 添加 Mermaid 全链路架构图**

图中数据流固定为：

```text
微信/QQ → 导出 → 清洗 → 线程分离 → 语义图谱 → 校准与校验 → Obsidian Vault → 搜索/装配/NotebookLM
```

- [ ] **Step 5: 校准快速开始与能力边界**

所有命令必须来自实际 CLI；产品描述使用“文件型知识数据库”，不宣称 SQLite、向量数据库或云数据库已经实现。

### Task 3: 验证发布内容

**Files:**
- Validate: `scripts/*.py`
- Validate: `*.json`, `obsidian_template/**/*.json`
- Validate: `README.md`

- [ ] **Step 1: 编译 Python 源码**

运行：

```powershell
python -m compileall -q scripts
```

预期：退出码 0。

- [ ] **Step 2: 解析 JSON 配置**

运行 Python 遍历仓库受控 JSON 文件并调用 `json.load`。

预期：全部 JSON 解析成功。

- [ ] **Step 3: 检查隐私与密钥**

扫描 `.env`、Token、聊天导出路径、缓存与生成 Vault 文件，确认没有个人运行数据进入差异。

- [ ] **Step 4: 检查 README 引用**

验证 README 中的相对文件链接存在，Mermaid 代码块成对闭合，主要命令对应源码参数。

### Task 4: 提交并推送预览分支

**Files:**
- Stage: all reviewed release files

- [ ] **Step 1: 暂存并检查**

运行：

```powershell
git add --all
git diff --cached --check
git diff --cached --stat
```

预期：无空白错误，无隐私数据和无关文件。

- [ ] **Step 2: 创建发布提交**

运行：

```powershell
git commit -m "发布 ChatMemory v1.4 私人知识库"
```

预期：提交成功。

- [ ] **Step 3: 推送预览分支**

运行：

```powershell
git push -u origin codex/chatmemory-v1.4-release
```

预期：远端分支创建成功。

- [ ] **Step 4: 创建 Draft PR 并确认远端**

使用 `gh pr create --draft` 创建面向 `master` 的预览 PR，并通过 `gh pr view` 核对分支、提交和页面地址。
