#!/usr/bin/env python3
"""
Typed Graph Traversal (v1.3).

Performs constrained multi-hop traversal of the knowledge graph,
respecting per-relation hop budgets, priority weights, and state filters.
Designed to control the super-node explosion problem identified in
ByteGraph research (VLDB 2022).
"""

from collections import defaultdict, deque
from relation_registry import get_max_hops, get_priority, get_direction


def build_adjacency(graph: dict, include_deprecated: bool = False) -> dict:
    """Build typed adjacency list from graph relationships.

    Returns:
      {
        entity_id: {
          "outgoing": [(target_id, rel_type, rel_data), ...],
          "incoming": [(source_id, rel_type, rel_data), ...],
        }
      }
    """
    adj = defaultdict(lambda: {"outgoing": [], "incoming": []})

    for rel in graph.get("relationships", []):
        if not include_deprecated and rel.get("state") == "deprecated":
            continue

        src = rel.get("source", "")
        tgt = rel.get("target", "")
        rtype = rel.get("type", "related_to")
        if not src or not tgt:
            continue

        adj[src]["outgoing"].append((tgt, rtype, rel))
        adj[tgt]["incoming"].append((src, rtype, rel))

    return dict(adj)


def traverse(
    graph: dict,
    seed_entity_ids: list[str],
    max_hops: int = 2,
    max_nodes: int = 80,
    min_confidence: float = 0.4,
    include_deprecated: bool = False,
    relation_budgets: dict = None,
) -> dict:
    """Perform typed multi-hop traversal from seed entities.

    Each relation type has an independent hop counter. When a relation
    type's budget is exhausted, edges of that type are no longer expanded.

    Args:
      graph: The graph.json dict.
      seed_entity_ids: Starting entity IDs.
      max_hops: Global max hop depth (safety cap).
      max_nodes: Max total nodes to return.
      min_confidence: Minimum edge confidence for traversal.
      include_deprecated: Whether to follow deprecated edges.
      relation_budgets: Optional dict override of relation→max_hops.

    Returns:
      {
        "nodes": {entity_id: entity_data, ...},
        "edges": [(source, target, rel_type, rel_data), ...],
        "paths": {entity_id: (parent_id, relation_type, depth)},
        "stats": {"nodes_visited": int, "edges_traversed": int, "pruned": int},
      }
    """
    adj = build_adjacency(graph, include_deprecated=include_deprecated)
    entity_map = {e["entity_id"]: e for e in graph.get("entities", []) if e.get("entity_id")}

    # State
    visited = {}       # entity_id → (parent_id, relation_type, depth)
    nodes = {}         # collected entity data
    edges = []         # collected edges
    pruned = 0

    # BFS queue: (entity_id, depth, parent_id, incoming_rel_type, hop_counters)
    # hop_counters tracks remaining hops per relation type
    queue = deque()
    for sid in seed_entity_ids:
        if sid in entity_map:
            visited[sid] = (None, None, 0)
            nodes[sid] = entity_map[sid]
            counters = _init_hop_counters(relation_budgets)
            queue.append((sid, 0, None, None, counters))

    while queue and len(nodes) < max_nodes:
        eid, depth, parent_id, parent_rel, hop_counters = queue.popleft()

        # Expand outgoing edges
        for tgt_id, rel_type, rel_data in adj.get(eid, {}).get("outgoing", []):
            if len(nodes) >= max_nodes:
                break
            if tgt_id in visited:
                continue
            if rel_data.get("confidence", 0) < min_confidence:
                pruned += 1
                continue

            # Check hop budget for this relation type
            remaining = hop_counters.get(rel_type, 0)
            if remaining <= 0:
                pruned += 1
                continue

            new_depth = depth + 1
            if new_depth > max_hops:
                pruned += 1
                continue

            visited[tgt_id] = (eid, rel_type, new_depth)
            if tgt_id in entity_map:
                nodes[tgt_id] = entity_map[tgt_id]
            edges.append((eid, tgt_id, rel_type, rel_data))

            new_counters = dict(hop_counters)
            new_counters[rel_type] = remaining - 1
            queue.append((tgt_id, new_depth, eid, rel_type, new_counters))

        # Expand incoming edges (for reverse traversal)
        for src_id, rel_type, rel_data in adj.get(eid, {}).get("incoming", []):
            if len(nodes) >= max_nodes:
                break
            if src_id in visited:
                continue
            if rel_data.get("confidence", 0) < min_confidence:
                pruned += 1
                continue

            try:
                direction = get_direction(rel_type)
            except ValueError:
                continue  # Unknown relation type → skip
            if direction == "outgoing" and parent_rel != rel_type:
                continue  # Don't reverse directed relations

            remaining = hop_counters.get(rel_type, 0)
            if remaining <= 0:
                pruned += 1
                continue

            new_depth = depth + 1
            if new_depth > max_hops:
                pruned += 1
                continue

            visited[src_id] = (eid, f"inv_{rel_type}", new_depth)
            if src_id in entity_map:
                nodes[src_id] = entity_map[src_id]
            edges.append((src_id, eid, rel_type, rel_data))

            new_counters = dict(hop_counters)
            new_counters[rel_type] = remaining - 1
            queue.append((src_id, new_depth, eid, f"inv_{rel_type}", new_counters))

    return {
        "nodes": nodes,
        "edges": edges,
        "paths": visited,
        "stats": {
            "nodes_visited": len(nodes),
            "edges_traversed": len(edges),
            "pruned": pruned,
        },
    }


def score_traversal_edge(rel_type: str, current_depth: int, remaining_hops: int) -> float:
    """Score an edge during traversal for ranking."""
    priority = get_priority(rel_type)
    depth_penalty = 0.7 ** current_depth
    hop_ratio = min(1.0, remaining_hops / max(1, get_max_hops(rel_type)))
    return priority * depth_penalty * hop_ratio


def _init_hop_counters(relation_budgets: dict = None) -> dict:
    """Initialize hop counters from config or defaults."""
    if relation_budgets:
        return dict(relation_budgets)

    # Default: use get_max_hops from registry for all types
    from relation_registry import get_all_relation_types
    return {t: get_max_hops(t) for t in get_all_relation_types()}


# ── CLI ──
if __name__ == "__main__":
    import sys, json
    from pathlib import Path

    if len(sys.argv) < 3:
        print("Usage: python graph_traversal.py <graph.json> <entity_id> [--max-hops 2] [--max-nodes 80]")
        sys.exit(1)

    graph_path = Path(sys.argv[1])
    seed = sys.argv[2]
    try:
        max_hops = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == "--max-hops" else 2
    except (ValueError, IndexError):
        max_hops = 2
    try:
        max_nodes = int(sys.argv[6]) if len(sys.argv) > 6 and sys.argv[5] == "--max-nodes" else 80
    except (ValueError, IndexError):
        max_nodes = 80

    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    result = traverse(graph, [seed], max_hops=max_hops, max_nodes=max_nodes)

    print(f"Nodes: {result['stats']['nodes_visited']}")
    print(f"Edges: {result['stats']['edges_traversed']}")
    print(f"Pruned: {result['stats']['pruned']}")
    print()
    for eid, data in result["nodes"].items():
        print(f"  {data.get('name', eid)} ({data.get('type', '?')})")
