# ChatMemory Visual Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 发布新版封面、可编辑全链路架构图和 GitHub 项目简介。

**Architecture:** 在隔离分支中使用 draw.io live MCP 绘制架构图，保存可编辑源文件并导出 PNG；随后更新 README 和 GitHub 元数据，验证后合并。

**Tech Stack:** draw.io、Markdown、PNG、Git、GitHub CLI

---

### Task 1: 创建视觉资产

- [ ] 复制用户提供的新封面到 `assets/chatmemory-hero-v1.4.png`
- [ ] 使用 draw.io live 绘制全链路架构图
- [ ] 保存 `assets/chatmemory-full-pipeline.drawio`
- [ ] 导出 `assets/chatmemory-full-pipeline.png`
- [ ] 检查布局、文字、箭头与配色

### Task 2: 更新项目展示

- [ ] 更新 README 首图路径
- [ ] 用架构 PNG 替换 Mermaid
- [ ] 添加可编辑 draw.io 文件入口
- [ ] 更新 GitHub repository description

### Task 3: 验证与发布

- [ ] 验证 draw.io 结构和 PNG 尺寸
- [ ] 验证 README 相对资源链接
- [ ] 检查 Git 差异和隐私数据
- [ ] 提交、推送、创建 PR 并合并到 master
