#!/usr/bin/env python3
"""
Contradiction Resolver (v1.3).

Detects competing claims on the same subject/relation slot and assigns
preferred/normal/deprecated states. Inspired by Wikidata's rank system
and multi-perspective KG research.

Does NOT delete contradictory claims — preserves them with state metadata.
"""

from relation_registry import is_contradiction_relevant, get_priority


def detect_contradictions(entities: list[dict], relationships: list[dict],
                          candidates: dict = None, config: dict = None) -> list[dict]:
    """Detect competing claims for the same subject-relation slot.

    Returns list of contradiction groups.
    """
    # Build claim index: (source, type, target) → list of relationships
    claim_slots = {}
    for rel in relationships:
        if not isinstance(rel, dict):
            continue
        rel_type = rel.get("type", "")
        try:
            if not is_contradiction_relevant(rel_type):
                continue
        except ValueError:
            continue  # Unknown relation type → skip
        key = _build_claim_key(rel)
        if key not in claim_slots:
            claim_slots[key] = []
        claim_slots[key].append(rel)

    # Find slots with multiple claims → potential contradictions
    groups = []
    gid = 1
    for key, rels in claim_slots.items():
        if len(rels) < 2:
            continue

        group = {
            "group_id": f"CG_{gid:04d}",
            "claim_key": list(key),
            "relationship_ids": [r.get("relationship_id", "") for r in rels],
            "claims": [
                {
                    "relationship_id": r.get("relationship_id", ""),
                    "confidence": r.get("confidence", 0),
                    "freshness_weight": r.get("freshness_weight", 0),
                    "source_msgs": r.get("evidence_msgs", []),
                }
                for r in rels
            ],
            "resolution": None,
        }

        # Attempt automatic resolution
        group = _auto_resolve_group(group, rels, config)
        groups.append(group)
        gid += 1

    return groups


def resolve_contradiction_group(group: dict, policy: dict = None) -> dict:
    """Assign preferred/normal/deprecated to claims in a group."""
    if group.get("resolution"):
        return group  # Already resolved

    claims = group.get("claims", [])
    if len(claims) < 2:
        group["resolution"] = "single_claim"
        return group

    policy = policy or {}
    prefer_newer = policy.get("prefer_newer_days", True)
    prefer_higher_conf = policy.get("prefer_higher_confidence", True)
    prefer_relation_prio = policy.get("prefer_relation_types", [])

    # Sort claims by composite score
    scored = []
    for claim in claims:
        score = claim.get("confidence", 0) * 0.4
        score += claim.get("freshness_weight", 0) * 0.3
        score += 0.3  # base
        scored.append((score, claim))
    scored.sort(reverse=True, key=lambda x: x[0])

    # Assign states
    resolved = []
    for rank, (score, claim) in enumerate(scored):
        claim_copy = dict(claim)
        if rank == 0:
            claim_copy["state"] = "preferred"
        elif rank == 1:
            claim_copy["state"] = "normal"
        else:
            claim_copy["state"] = "deprecated"
        resolved.append(claim_copy)

    group["claims"] = resolved
    group["resolution"] = "auto_ranked"
    return group


def apply_contradiction_states(graph: dict,
                               contradiction_groups: list[dict]) -> dict:
    """Annotate relationships with states from contradiction groups."""
    rel_map = {}
    for i, rel in enumerate(graph.get("relationships", [])):
        rid = rel.get("relationship_id", f"rel_{i}")
        rel_map[rid] = i

    for group in contradiction_groups:
        for claim in group.get("claims", []):
            rid = claim.get("relationship_id", "")
            if rid in rel_map:
                idx = rel_map[rid]
                graph["relationships"][idx]["state"] = claim.get("state", "preferred")
                graph["relationships"][idx]["contradiction_group_id"] = group["group_id"]

    graph["contradiction_groups"] = contradiction_groups
    return graph


def _build_claim_key(relationship: dict) -> tuple:
    """Build a comparable claim slot: (source, type, target)."""
    src = relationship.get("source", "")
    rtype = relationship.get("type", "")
    tgt = relationship.get("target", "")
    return (src, rtype, tgt)


def _auto_resolve_group(group: dict, relationships: list[dict],
                        config: dict = None) -> dict:
    """Attempt automatic resolution using explicit supersedes and priority."""
    for r in relationships:
        if not isinstance(r, dict):
            continue
        if r.get("type") == "supersedes":
            group["resolution"] = "explicit_supersedes"
            group = resolve_contradiction_group(group, config)
            for claim in group.get("claims", []):
                if claim.get("relationship_id") == r.get("target", ""):
                    claim["state"] = "deprecated"
                elif claim.get("relationship_id") == r.get("source", ""):
                    claim["state"] = "preferred"
            return group
        if r.get("type") == "decides":
            group["resolution"] = "explicit_decision"
            group = resolve_contradiction_group(group, config)
            for claim in group.get("claims", []):
                if claim.get("relationship_id") == r.get("source", ""):
                    claim["state"] = "preferred"
            return group
    return resolve_contradiction_group(group, config)
