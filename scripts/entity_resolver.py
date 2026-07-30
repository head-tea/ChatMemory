#!/usr/bin/env python3
"""
Entity Resolver (v1.3) — cross-source entity identity matching.

Resolves whether two entities from different groups/platforms are the same
real-world concept. Uses multi-stage matching: exact name → alias overlap →
normalized name → fuzzy → manual review.
"""

import re
import json
from pathlib import Path
from datetime import datetime


def normalize_name(name: str) -> str:
    """Normalize entity name for comparison."""
    if not name:
        return ""
    name = name.lower().strip()
    name = re.sub(r'[^a-z0-9一-鿿]', '', name)  # keep CJK+alnum
    name = re.sub(r'\s+', '', name)
    return name


def match_score(entity_a: dict, entity_b: dict) -> dict:
    """Score how likely two entities are the same concept.

    Returns {"score": 0.0-1.0, "method": "...", "reasons": [...]}
    """
    reasons = []
    score = 0.0

    name_a = entity_a.get("name", "")
    name_b = entity_b.get("name", "")
    aliases_a = set(entity_a.get("aliases", []))
    aliases_b = set(entity_b.get("aliases", []))

    # Stage 1: Exact canonical match (same entity_id)
    if entity_a.get("entity_id") == entity_b.get("entity_id"):
        return {"score": 1.0, "method": "exact_id_match", "reasons": ["same entity_id"]}

    # Stage 1.5: Type compatibility gate
    type_a = entity_a.get("type", "")
    type_b = entity_b.get("type", "")
    if type_a and type_b and type_a != type_b:
        return {"score": 0.0, "method": "type_mismatch", "reasons": [f"type mismatch: {type_a} vs {type_b}"]}

    # Stage 2: Exact name match
    if name_a and name_b and name_a.lower().strip() == name_b.lower().strip():
        return {"score": 1.0, "method": "exact_name_match", "reasons": ["identical name"]}

    # Stage 3: Cross-alias match (A's name in B's aliases, or vice versa)
    if name_a and name_b:
        if name_a.lower().strip() in {a.lower().strip() for a in aliases_b}:
            return {"score": 0.95, "method": "cross_alias", "reasons": [f"{name_a} is alias of {name_b}"]}
        if name_b.lower().strip() in {a.lower().strip() for a in aliases_a}:
            return {"score": 0.95, "method": "cross_alias", "reasons": [f"{name_b} is alias of {name_a}"]}

    # Stage 4: Alias overlap
    if aliases_a and aliases_b:
        overlap = aliases_a & aliases_b
        if overlap:
            return {"score": 0.90, "method": "alias_overlap", "reasons": [f"shared aliases: {overlap}"]}

    # Stage 5: Normalized name match
    norm_a = normalize_name(name_a)
    norm_b = normalize_name(name_b)
    if norm_a and norm_b and len(norm_a) >= 3 and len(norm_b) >= 3:
        if norm_a == norm_b:
            return {"score": 0.85, "method": "normalized_match", "reasons": ["normalized names equal"]}

        # Partial contains
        if norm_a in norm_b or norm_b in norm_a:
            shorter = min(len(norm_a), len(norm_b))
            longer = max(len(norm_a), len(norm_b))
            if shorter >= 3 and shorter / longer >= 0.5:
                return {"score": 0.70, "method": "partial_contains", "reasons": ["one name contains the other"]}

    # Stage 6: Description similarity (type already checked at Stage 1.5)
    # Skip description matching when descriptions are template-generated
    # (e.g. "群成员，参与 N 条讨论" or "技术概念，讨论中出现 N 次")
    # Template detection: short descriptions with numeric patterns are likely auto-generated
    TEMPLATE_PATTERNS = [
        r'群成员.*\d+\s*条',
        r'技术工具.*\d+\s*次',
        r'技术概念.*\d+\s*次',
        r'参与\s*\d+\s*条',
        r'出现\s*\d+\s*次',
    ]
    desc_a = entity_a.get("description", "") or ""
    desc_b = entity_b.get("description", "") or ""
    is_template_a = any(re.search(p, desc_a) for p in TEMPLATE_PATTERNS)
    is_template_b = any(re.search(p, desc_b) for p in TEMPLATE_PATTERNS)
    if is_template_a or is_template_b:
        return {"score": 0.0, "method": "no_match",
                "reasons": ["template description — not used for matching"]}

    if desc_a and desc_b and len(desc_a) > 30 and len(desc_b) > 30:
        words_a = set(re.findall(r'\w+', desc_a.lower()))
        words_b = set(re.findall(r'\w+', desc_b.lower()))
        overlap = words_a & words_b
        if len(overlap) >= 4:
            ratio = len(overlap) / min(len(words_a), len(words_b))
            if ratio >= 0.5:
                return {"score": 0.50 + ratio * 0.3, "method": "desc_overlap",
                        "reasons": [f"description keywords overlap: {ratio:.1%}"]}

    return {"score": 0.0, "method": "no_match", "reasons": ["no matching signal found"]}


def resolve_entities(source_graphs: list[dict], auto_threshold: float = 0.85,
                     review_threshold: float = 0.60) -> dict:
    """Resolve entities across multiple source graphs.

    Returns:
      {
        "canonical_entities": [...],  // merged entities with sources
        "merge_candidates": [...],     // uncertain merges for manual review
        "auto_merged": int,
        "review_needed": int,
      }
    """
    canonical = {}      # entity_id → canonical entity
    merge_candidates = []
    auto_merged = 0
    review_needed = 0

    for src_idx, src_graph in enumerate(source_graphs):
        source_id = src_graph.get("source", {}).get("source_id", f"src_{src_idx}")
        platform = src_graph.get("source", {}).get("platform", "unknown")
        group_name = src_graph.get("source", {}).get("group_name", "unknown")

        for entity in src_graph.get("entities", []):
            eid = entity.get("entity_id", "")
            ename = entity.get("name", eid)

            # Try to match against existing canonical entities
            best_match = None
            best_score = 0.0
            for cid, cent in canonical.items():
                result = match_score(entity, cent)
                if result["score"] > best_score:
                    best_score = result["score"]
                    best_match = (cid, cent, result)

            if best_score >= auto_threshold and best_match:
                # Auto-merge
                cid, cent, result = best_match
                # Merge: add source, update aggregated stats
                cent.setdefault("sources", []).append({
                    "source_id": source_id,
                    "platform": platform,
                    "group_name": group_name,
                    "name": ename,
                    "entity_id": eid,
                    "confidence": entity.get("confidence", 0),
                    "maturity_state": entity.get("maturity_state", "seed"),
                    "reference_count": entity.get("reference_count", 0),
                    "first_seen": entity.get("first_seen", ""),
                    "last_updated": entity.get("last_updated", ""),
                })
                cent["confidence"] = max(cent.get("confidence", 0), entity.get("confidence", 0))
                cent["freshness_weight"] = max(cent.get("freshness_weight", 0),
                                               entity.get("freshness_weight", 0))
                cent["reference_count"] = cent.get("reference_count", 0) + entity.get("reference_count", 0)
                # Use most mature state
                ms_map = {"seed": 0, "sprout": 1, "evergreen": 2, "archived": 3}
                cur_ms = ms_map.get(cent.get("maturity_state", "seed"), 0)
                new_ms = ms_map.get(entity.get("maturity_state", "seed"), 0)
                if new_ms > cur_ms:
                    cent["maturity_state"] = entity["maturity_state"]
                    cent["maturity"] = entity["maturity_state"]
                # Update last_updated if newer
                if entity.get("last_updated", "") > cent.get("last_updated", ""):
                    cent["last_updated"] = entity["last_updated"]
                # Merge source_messages
                existing_sms = set(cent.get("source_messages", []))
                new_sms = entity.get("source_messages", [])
                cent["source_messages"] = sorted(existing_sms | set(new_sms))
                # Merge tags
                cent["tags"] = sorted(set(cent.get("tags", []) + entity.get("tags", [])))
                auto_merged += 1

            elif best_score >= review_threshold and best_match:
                # Uncertain — add to review queue
                cid, cent, result = best_match
                merge_candidates.append({
                    "candidate_id": f"MC_{len(merge_candidates):04d}",
                    "entity_a": {
                        "entity_id": cent["entity_id"],
                        "name": cent["name"],
                        "type": cent.get("type", ""),
                        "sources": [s["source_id"] for s in cent.get("sources", [])],
                    },
                    "entity_b": {
                        "entity_id": eid,
                        "name": ename,
                        "type": entity.get("type", ""),
                        "source_id": source_id,
                    },
                    "score": best_score,
                    "method": result["method"],
                    "reasons": result["reasons"],
                    "decision": None,
                    "reviewed_at": None,
                })
                # Still add as new canonical for now (can be merged later)
                _add_new_canonical(canonical, entity, source_id, platform, group_name)
                review_needed += 1

            else:
                # No match — add as new canonical entity
                _add_new_canonical(canonical, entity, source_id, platform, group_name)

    # Also compare within canonical for potential dedup
    cids = list(canonical.keys())
    for i in range(len(cids)):
        for j in range(i + 1, len(cids)):
            r = match_score(canonical[cids[i]], canonical[cids[j]])
            if review_threshold <= r["score"] < auto_threshold:
                merge_candidates.append({
                    "candidate_id": f"MC_{len(merge_candidates):04d}",
                    "entity_a": {
                        "entity_id": canonical[cids[i]]["entity_id"],
                        "name": canonical[cids[i]]["name"],
                        "type": canonical[cids[i]].get("type", ""),
                        "sources": [s["source_id"] for s in canonical[cids[i]].get("sources", [])],
                    },
                    "entity_b": {
                        "entity_id": canonical[cids[j]]["entity_id"],
                        "name": canonical[cids[j]]["name"],
                        "type": canonical[cids[j]].get("type", ""),
                        "sources": [s["source_id"] for s in canonical[cids[j]].get("sources", [])],
                    },
                    "score": r["score"],
                    "method": r["method"],
                    "reasons": r["reasons"],
                    "decision": None,
                    "reviewed_at": None,
                })
                review_needed += 1

    return {
        "canonical_entities": list(canonical.values()),
        "merge_candidates": merge_candidates,
        "auto_merged": auto_merged,
        "review_needed": review_needed,
    }


def _add_new_canonical(canonical: dict, entity: dict, source_id: str,
                       platform: str, group_name: str) -> None:
    """Add entity as a new canonical entry with namespaced ID."""
    eid = entity.get("entity_id", "")
    if not eid:
        return
    # Namespace entity_id by source to prevent cross-source collisions
    # Always namespace unless already namespaced by this source_id
    already_ns = eid.startswith(f"{source_id}/")
    namespaced_id = eid if already_ns else f"{source_id}/{eid}" if source_id else eid
    entity_copy = dict(entity)
    entity_copy["entity_id"] = namespaced_id
    entity_copy["sources"] = [{
        "source_id": source_id,
        "platform": platform,
        "group_name": group_name,
        "name": entity.get("name", eid),
        "entity_id": eid,
        "confidence": entity.get("confidence", 0),
        "maturity_state": entity.get("maturity_state", "seed"),
        "reference_count": entity.get("reference_count", 0),
        "first_seen": entity.get("first_seen", ""),
        "last_updated": entity.get("last_updated", ""),
    }]
    canonical[namespaced_id] = entity_copy


def merge_graphs(graph_paths: list[Path], auto_threshold: float = 0.85,
                 review_threshold: float = 0.60, output_path: Path = None) -> dict:
    """Load per-group source graphs, resolve entities, produce merged graph."""
    source_graphs = []
    for item in graph_paths:
        # Accept both Path objects and pre-loaded dicts
        if isinstance(item, dict):
            source_graphs.append(item)
        elif hasattr(item, 'is_file') and item.is_file():
            try:
                source_graphs.append(json.loads(item.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, IOError):
                continue

    result = resolve_entities(source_graphs, auto_threshold, review_threshold)

    # Build old_id → canonical_id mapping for relationship remapping
    # Keys are (source_id, local_entity_id) to prevent cross-source ID collisions
    id_map = {}  # (source_id, local_id) → canonical entity_id
    for ent in result["canonical_entities"]:
        canonical_id = ent.get("entity_id", "")
        for src in ent.get("sources", []):
            src_id = src.get("source_id", "")
            local_id = src.get("entity_id", "")
            if local_id and local_id != canonical_id:
                # Map both scoped and unscoped forms
                id_map[(src_id, local_id)] = canonical_id
                id_map[local_id] = canonical_id  # unscoped fallback
        # Map canonical to itself
        id_map[canonical_id] = canonical_id

    # Build source_id lookup per source graph
    source_id_per_graph = {}
    for sg in source_graphs:
        src_info = sg.get("source", {})
        src_id = src_info.get("source_id", "")
        for entity in sg.get("entities", []):
            source_id_per_graph[entity.get("entity_id", "")] = src_id

    # Build merged graph in v1.3 schema format
    merged = {
        "schema_version": 4,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "graph_type": "merged",
        "entities": [],
        "relationships": [],
        "moc_updates": [],
        "contradiction_groups": [],
        "merge_metadata": {
            "total_sources": len(source_graphs),
            "auto_merged": result["auto_merged"],
            "review_needed": result["review_needed"],
            "total_canonical": len(result["canonical_entities"]),
        },
    }

    # Collect entities
    for ent in result["canonical_entities"]:
        chatmemory_id = ent.get("entity_id", "")
        merged["entities"].append({
            "entity_id": chatmemory_id,
            "name": ent.get("name", chatmemory_id),
            "type": ent.get("type", "concept"),
            "aliases": ent.get("aliases", []),
            "description": ent.get("description", ""),
            "maturity_state": ent.get("maturity_state", "seed"),
            "maturity": ent.get("maturity", "seed"),
            "freshness_weight": ent.get("freshness_weight", 0),
            "confidence": ent.get("confidence", 0),
            "evidence_count": ent.get("evidence_count", 0),
            "first_seen": ent.get("first_seen", ""),
            "last_updated": ent.get("last_updated", ""),
            "reference_count": ent.get("reference_count", 0),
            "source_messages": ent.get("source_messages", []),
            "tags": ent.get("tags", []),
            "sources": ent.get("sources", []),
        })

    # Collect and remap relationships with source-scoped ID lookup
    seen_rels = set()
    for sg in source_graphs:
        src_info = sg.get("source", {})
        src_id = src_info.get("source_id", "")
        for rel in sg.get("relationships", []):
            old_src = rel.get("source", "")
            old_tgt = rel.get("target", "")
            # Prefer scoped lookup: (source_id, local_id) → canonical
            src_scoped_key = (src_id, old_src)
            tgt_scoped_key = (src_id, old_tgt)
            new_src = id_map.get(src_scoped_key, id_map.get(old_src, old_src))
            new_tgt = id_map.get(tgt_scoped_key, id_map.get(old_tgt, old_tgt))
            key = (new_src, new_tgt, rel.get("type", ""))
            if key not in seen_rels:
                seen_rels.add(key)
                remapped = dict(rel)
                remapped["source"] = new_src
                remapped["target"] = new_tgt
                # v1.3.1: namespace relationship_id to prevent collisions
                # across per-group graphs (e.g. fallback generates rel_fb_0000)
                old_rid = remapped.get("relationship_id", "")
                if src_id and old_rid:
                    remapped["relationship_id"] = f"{src_id}/{old_rid}"
                merged["relationships"].append(remapped)

    # Collect moc_updates
    for sg in source_graphs:
        merged["moc_updates"].extend(sg.get("moc_updates", []))

    if output_path:
        output_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False),
                               encoding="utf-8")

    return merged


def write_merge_candidates(candidates: list[dict], output_path: Path) -> None:
    """Write merge candidates to JSONL file for manual review."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        for c in candidates:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def load_merge_candidates(path: Path) -> list[dict]:
    """Load merge candidates from JSONL file."""
    candidates = []
    if not path.is_file():
        return candidates
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    candidates.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return candidates
