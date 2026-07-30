#!/usr/bin/env python3
"""
Project Context Assembler (v1.3).

Input a project description → output a structured background document with
methodologies, lessons, risks, experts, gaps, and evidence trails.

Uses hybrid recall + typed subgraph traversal + calibration + contradiction
filtering to assemble context from the knowledge graph vault.
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from graph_traversal import traverse as typed_traverse
from graph_calibrator import _compute_freshness_weight
from relation_registry import get_priority, get_all_relation_types

# ── Readiness labels ──
READY = "ready"       # calibrated confidence >= 0.80 + multi-evidence
REVIEW = "review"     # 0.55 <= confidence < 0.80
GAP = "gap"           # confidence < 0.55 or no support


def assemble_project_context(project_description: str, graph_path: Path,
                             candidates_path: Path = None,
                             config: dict = None) -> dict:
    """Main entry point: full project context assembly pipeline.

    Returns structured context dict ready for rendering.
    """
    # Load graph with optional schema validation
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    try:
        from schema_validator import validate_graph
        errors = validate_graph(graph, strict=False)
        if errors:
            import logging
            logging.getLogger('chatmemory').warning(
                f"Graph schema warnings: {len(errors)} issue(s)")
    except ImportError:
        pass
    entities = graph.get("entities", [])
    relationships = graph.get("relationships", [])
    entity_map = {e["entity_id"]: e for e in entities if e.get("entity_id")}

    # Step 1: Hybrid recall from project description (v1.4: with graph traversal)
    hits = hybrid_recall(project_description, entities, relationships, config, graph)

    # Step 2: Select seed entities
    seeds = _select_seeds(hits, entity_map, max_seeds=12)

    # Step 3: Typed subgraph traversal
    subgraph = typed_traverse(graph, seeds,
                              max_hops=2, max_nodes=80,
                              include_deprecated=False)

    # Step 4: Calibrate for this project
    calibrated = _calibrate_for_project(subgraph, project_description, config)

    # Step 5: Build sections
    context = _build_context_sections(project_description, hits, subgraph,
                                      calibrated, entity_map, relationships)

    return context


def hybrid_recall(project_description: str, entities: list[dict],
                  relationships: list[dict], config: dict = None,
                  graph: dict = None) -> list[dict]:
    """Hybrid entity recall: lexical + alias + keyword matching.

    v1.4: after lexical recall, expands top seeds via typed graph traversal
    to find connected person/tool/decision entities reachable in ≤2 hops.
    """
    desc_lower = project_description.lower()
    hits = []
    emap = {e.get("entity_id", ""): e for e in entities}

    for entity in entities:
        score = 0.0
        name = (entity.get("name", "") or "").lower()
        aliases = [a.lower() for a in entity.get("aliases", [])]
        desc_text = (entity.get("description", "") or "").lower()

        # Exact name match
        if name and name in desc_lower:
            score += 0.9
        # Alias match
        for alias in aliases:
            if isinstance(alias, str) and alias and alias in desc_lower:
                score += 0.7
                break
        # Keyword overlap
        keywords = _extract_keywords(project_description)
        for kw in keywords:
            if kw in name or kw in desc_text:
                score += 0.3
            for alias in aliases:
                if kw in alias:
                    score += 0.2
                    break

        if score > 0:
            hits.append({
                "entity_id": entity.get("entity_id", ""),
                "name": entity.get("name", ""),
                "type": entity.get("type", ""),
                "confidence": entity.get("confidence", 0),
                "maturity_state": entity.get("maturity_state", "seed"),
                "freshness_weight": entity.get("freshness_weight", 0),
                "recall_score": min(1.0, round(score, 3)),
            })

    # v1.4: graph traversal expansion from top lexical seeds
    if graph and hits:
        seed_ids = [h["entity_id"] for h in hits[:12] if h["entity_id"] in emap]
        if seed_ids:
            try:
                from graph_traversal import traverse as typed_traverse
                subgraph = typed_traverse(
                    {"entities": entities, "relationships": relationships},
                    seed_ids, max_hops=2, max_nodes=80, include_deprecated=False)
                seen_ids = {h["entity_id"] for h in hits}
                for eid in subgraph:
                    if eid not in seen_ids and eid in emap:
                        e = emap[eid]
                        hits.append({
                            "entity_id": eid,
                            "name": e.get("name", ""),
                            "type": e.get("type", ""),
                            "confidence": e.get("confidence", 0),
                            "maturity_state": e.get("maturity_state", "seed"),
                            "freshness_weight": e.get("freshness_weight", 0),
                            "recall_score": 0.4,  # traversal bonus
                        })
            except ImportError:
                pass

    hits.sort(key=lambda h: h["recall_score"], reverse=True)
    return hits[:80]  # v1.4: return up to 80 (was 50)


def _select_seeds(hits: list[dict], entity_map: dict, max_seeds: int = 12) -> list[str]:
    """Select seed entity IDs from recall hits for graph traversal."""
    seeds = []
    seen_types = set()
    for hit in hits:
        if len(seeds) >= max_seeds:
            break
        etype = hit.get("type", "")
        if etype not in seen_types or len(seeds) < max_seeds // 2:
            seeds.append(hit["entity_id"])
            seen_types.add(etype)
    return seeds


def _calibrate_for_project(subgraph: dict, project_description: str,
                           config: dict = None) -> dict:
    """Apply project-specific calibration to subgraph entities and edges."""
    nodes = subgraph.get("nodes", {})
    edges = subgraph.get("edges", [])
    now = datetime.now().strftime("%Y-%m-%d")

    calibrated_nodes = {}
    for eid, entity in nodes.items():
        fw = entity.get("freshness_weight",
                        _compute_freshness_weight(entity.get("last_updated", now), now, 180))
        conf = entity.get("confidence", 0)
        calibrated_nodes[eid] = {
            **entity,
            "freshness_weight": fw,
            "readiness": _readiness_label(conf, fw, entity),
        }

    return {"nodes": calibrated_nodes, "edges": edges}


def _build_context_sections(project_description: str, hits: list[dict],
                            subgraph: dict, calibrated: dict,
                            entity_map: dict, relationships: list[dict]) -> dict:
    """Build the structured context document sections."""
    nodes = calibrated.get("nodes", {})
    edges = calibrated.get("edges", [])

    methodologies = []
    lessons = []
    risks = []
    experts = []
    gaps = []
    decisions = []

    for eid, entity in nodes.items():
        readiness = entity.get("readiness", REVIEW)
        item = {
            "name": entity.get("name", eid),
            "entity_id": eid,
            "description": entity.get("description", "")[:200],
            "type": entity.get("type", ""),
            "confidence": entity.get("confidence", 0),
            "freshness_weight": entity.get("freshness_weight", 0),
            "readiness": readiness,
        }

        etype = entity.get("type", "")
        maturity = entity.get("maturity_state", "seed")

        if etype == "decision":
            decisions.append(item)
        elif etype == "person":
            experts.append(item)
        elif readiness == GAP:
            gaps.append(item)
        elif etype in ("concept",) and maturity == "evergreen":
            methodologies.append(item)
        elif etype in ("tool", "resource"):
            methodologies.append(item)
        else:
            methodologies.append(item)

    return {
        "project_description": project_description,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "methodologies": methodologies[:10],
        "decisions": decisions[:5],
        "experts": experts[:5],
        "gaps": gaps[:10],
        "readiness_summary": {
            "ready": sum(1 for e in nodes.values() if e.get("readiness") == READY),
            "review": sum(1 for e in nodes.values() if e.get("readiness") == REVIEW),
            "gap": sum(1 for e in nodes.values() if e.get("readiness") == GAP),
        },
        "stats": {
            "total_hits": len(hits),
            "subgraph_nodes": len(nodes),
            "subgraph_edges": len(edges),
        },
    }


def render_context_markdown(context: dict, include_evidence: bool = True) -> str:
    """Render the project context as Obsidian-friendly Markdown."""
    md = []

    md.append(f"# 项目背景: {context.get('project_description', '')[:80]}")
    md.append(f"\n**生成时间**: {context.get('generated_at', '?')}")
    md.append(f"**数据来源**: ChatMemory v1.3 知识图谱")
    md.append("")

    rs = context.get("readiness_summary", {})
    md.append(f"> 就绪: {rs.get('ready', 0)} · 待复核: {rs.get('review', 0)} · 知识缺口: {rs.get('gap', 0)}")
    md.append("")

    # Methodologies
    methodologies = context.get("methodologies", [])
    if methodologies:
        md.append("## 一、可用方法论文档\n")
        for m in methodologies:
            label = "✅" if m["readiness"] == READY else "⚠️" if m["readiness"] == REVIEW else "❓"
            md.append(f"- {label} **{m['name']}** ({m.get('type', '?')}, freshness={m.get('freshness_weight', 0):.2f})")
            if m.get("description"):
                md.append(f"  - {m['description'][:150]}")
        md.append("")

    # Decisions
    decisions = context.get("decisions", [])
    if decisions:
        md.append("## 二、相关技术决策 🔴\n")
        md.append("| 决策 | 置信度 | 新鲜度 | 就绪 |")
        md.append("|------|:---:|:---:|:---:|")
        for d in decisions:
            label = "✅" if d["readiness"] == READY else "⚠️" if d["readiness"] == REVIEW else "❓"
            md.append(f"| {d['name']} | {d['confidence']:.1%} | {d['freshness_weight']:.2f} | {label} |")
        md.append("")

    # Experts
    experts = context.get("experts", [])
    if experts:
        md.append("## 三、可请教的人员 👤\n")
        for e in experts:
            md.append(f"- **{e['name']}** — {e.get('description', '')[:100]}")
        md.append("")

    # Gaps
    gaps = context.get("gaps", [])
    if gaps:
        md.append("## 四、知识缺口 ❓\n")
        for g in gaps:
            severity = "🔴" if g["confidence"] < 0.4 else "🟡"
            md.append(f"- {severity} **{g['name']}** — 置信度 {g['confidence']:.1%}")
        md.append("")

    # Stats
    stats = context.get("stats", {})
    md.append("---\n")
    md.append(f"*图谱统计: {stats.get('subgraph_nodes', 0)} 节点, {stats.get('subgraph_edges', 0)} 边*")

    return "\n".join(md)


def render_context_json(context: dict) -> str:
    """Machine-readable JSON context output."""
    return json.dumps(context, indent=2, ensure_ascii=False, default=str)


# ── Helpers ──

def _extract_keywords(text: str) -> list[str]:
    """Extract significant keywords from project description."""
    # Simple: words with 3+ chars, excluding stop words
    stops = {"the", "and", "for", "with", "that", "this", "from", "are", "was",
             "can", "will", "have", "has", "not", "but", "all", "our", "we", "our",
             "使用", "一个", "需要", "可以", "通过", "进行", "我们", "这个", "那个"}
    words = re.findall(r'\b\w{3,}\b', text.lower())
    return [w for w in words if w not in stops][:20]


def _readiness_label(confidence: float, freshness: float, entity: dict) -> str:
    """Assign readiness label based on calibrated confidence and freshness."""
    evidence_count = entity.get("evidence_count", 0)
    if confidence >= 0.80 and freshness >= 0.5 and evidence_count >= 2:
        return READY
    elif confidence >= 0.55:
        return REVIEW
    return GAP


# ── CLI ──
if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Usage: python context_assembler.py '<project_description>' <graph.json> [--output project_context.md]")
        sys.exit(1)

    desc = sys.argv[1]
    graph_path = Path(sys.argv[2])
    out_path = None
    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        out_path = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else None

    context = assemble_project_context(desc, graph_path)
    md = render_context_markdown(context)

    if out_path:
        Path(out_path).write_text(md, encoding="utf-8")
        print(f"Written to {out_path}")
    else:
        print(md)
