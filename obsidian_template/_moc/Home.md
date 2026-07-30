---
tags: [moc, index, home]
---

# ChatMemory Knowledge Graph

由群聊记录自动生成的知识网络。每个节点代表一个知识点、人物、工具或决策。

## 导航
- [[Tools|工具与平台]] — 讨论中涉及的工具、框架、平台
- [[People|参与者]] — 群聊成员及其贡献
- [[Concepts|概念与模式]] — 技术概念、设计模式、方法论
- [[Decisions|决策记录]] — 群聊中做出的技术决策
- [[Resources|链接与资源]] — 分享的链接、论文、代码仓库

---

## 最近动态
```dataview
TABLE date, topic_count AS "话题数", thread_count AS "线程数"
FROM "_timeline"
SORT date DESC
LIMIT 7
```

---

## 知识库统计
```dataviewjs
const tools = dv.pages('"tools"');
const people = dv.pages('"people"');
const concepts = dv.pages('"concepts"');
const decisions = dv.pages('"decisions"');
const resources = dv.pages('"resources"');
const total = tools.length + people.length + concepts.length + decisions.length + resources.length;

const evergreen = dv.pages().where(e => e.maturity === "evergreen").length;
const sprout = dv.pages().where(e => e.maturity === "sprout").length;
const seed = dv.pages().where(e => e.maturity === "seed").length;

dv.paragraph(`**实体总数**: ${total}`);
dv.paragraph(`**成熟度分布**: ${evergreen} 常青 | ${sprout} 生长中 | ${seed} 种子`);

const highConf = dv.pages().where(e => e.confidence >= 0.8).length;
const medConf = dv.pages().where(e => e.confidence >= 0.5 && e.confidence < 0.8).length;
const lowConf = dv.pages().where(e => e.confidence < 0.5).length;

dv.paragraph(`**置信度分布**: ${highConf} 高 | ${medConf} 中 | ${lowConf} 低`);
```

---

## 孤岛检测
```dataviewjs
// Notes with 0 incoming links (potential orphans)
const allPages = dv.pages('"tools" or "people" or "concepts" or "decisions" or "resources"');
const homeLinks = dv.page('Home').file.inlinks;
const orphans = allPages.filter(p => p.file.inlinks.length === 0);
if (orphans.length > 0) {
  dv.paragraph(`⚠️ **${orphans.length} 个孤立节点**: 未被任何笔记引用`);
  dv.list(orphans.map(p => dv.fileLink(p.file.path)));
} else {
  dv.paragraph("✅ 没有孤立节点");
}
```

---

## 过期种子
```dataviewjs
const thirtyDaysAgo = dv.date("now").minus({days: 30});
const staleSeeds = dv.pages()
  .where(p => p.maturity === "seed")
  .where(p => p.last_updated && dv.date(p.last_updated) < thirtyDaysAgo);
if (staleSeeds.length > 0) {
  dv.paragraph(`🌱 **${staleSeeds.length} 个过期种子** (30天未更新):`);
  dv.list(staleSeeds.map(p => dv.fileLink(p.file.path)));
}
```

---

*由 ChatMemory v1.2 自动生成 | 增量更新模式*
