#!/usr/bin/env python3
"""
Vault Merger (v1.3) — multi-source knowledge graph merge tool.

Merges per-group graph.json files from WeChat and QQ into a unified
merged_graph.json, then syncs the Obsidian vault non-destructively.

Usage:
  python vault_merger.py                          # merge all found source graphs
  python vault_merger.py --groups "Agent群,TAAC群" # merge specific groups
  python vault_merger.py --generate-vault          # merge + sync vault
  python vault_merger.py --candidates              # review merge candidates
"""

import os, sys, json, glob, argparse
from pathlib import Path
from datetime import datetime

from entity_resolver import merge_graphs, write_merge_candidates, load_merge_candidates


def find_source_graphs(cleaned_dir: Path) -> list[Path]:
    """Find all per-group graph.json files in the cleaned directory.

    Excludes backup/temp files and prefers the latest file per source_id.
    """
    graphs = []
    for f in glob.glob(str(cleaned_dir / "*_graph.json")):
        p = Path(f)
        # Skip merged, backup, and temp files
        if ("merged_graph" in p.name or
                p.name.endswith('.bak') or
                p.name.endswith('.tmp')):
            continue
        # v1.3: validate JSON is readable
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            if data.get('schema_version', 0) >= 1:
                graphs.append(p)
        except (json.JSONDecodeError, IOError, KeyError):
            print(f"  WARNING: skipping unreadable graph: {p.name}")
            continue

    # v1.3: per source_id, keep only the newest file
    best_per_source = {}
    for p in graphs:
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            source_id = (data.get('source', {}) or {}).get('source_id', p.stem)
            mtime = p.stat().st_mtime
            if source_id not in best_per_source or mtime > best_per_source[source_id][1]:
                best_per_source[source_id] = (p, mtime)
        except (json.JSONDecodeError, IOError):
            continue

    return sorted([bp[0] for bp in best_per_source.values()])


def _apply_resolved_merges(merged: dict, resolved_merges: dict) -> None:
    """Post-merge: apply user-reviewed merge decisions to canonical entities.

    Works on the already-merged graph (namespaced entity_ids), using the
    raw (pre-namespace) IDs stored in the merge_candidates decisions.
    Builds a mapping from source-scoped IDs to canonical IDs, then remaps
    both entities and relationships.
    """
    # Build scoped lookup: (source_id, raw_entity_id) → canonical_entity_id
    scoped = {}
    for ent in merged.get("entities", []):
        cid = ent.get("entity_id", "")
        for src in ent.get("sources", []):
            src_id = src.get("source_id", "")
            raw_id = src.get("entity_id", "")
            if raw_id:
                scoped[(src_id, raw_id)] = cid

    # Map each resolved merge decision: raw_B → canonical_A via scoped lookup
    raw_to_canon = {}
    for raw_b, raw_a in resolved_merges.items():
        if raw_b == raw_a:
            continue
        # Find canonical ID for A and B
        cid_a = None
        cid_b = None
        for (sid, rid), cid in scoped.items():
            if rid == raw_a:
                cid_a = cid
            if rid == raw_b:
                cid_b = cid
        if cid_a and cid_b and cid_a != cid_b:
            raw_to_canon[cid_b] = cid_a

    if not raw_to_canon:
        return

    # Merge entities: remove B, merge B's sources into A
    canonical_ids = set(raw_to_canon.values())
    keep_entities = []
    for ent in merged.get("entities", []):
        eid = ent.get("entity_id", "")
        if eid in raw_to_canon:
            # B entity: merge its sources into A
            target = raw_to_canon[eid]
            for tgt_ent in merged["entities"]:
                if tgt_ent.get("entity_id") == target:
                    tgt_ent.setdefault("sources", []).extend(
                        ent.get("sources", []))
                    tgt_ent["source_messages"] = sorted(set(
                        tgt_ent.get("source_messages", []) +
                        ent.get("source_messages", [])))
                    break
            # Don't keep B
        else:
            keep_entities.append(ent)

    merged["entities"] = keep_entities

    # Remap relationships
    for rel in merged.get("relationships", []):
        src = rel.get("source", "")
        tgt = rel.get("target", "")
        if src in raw_to_canon:
            rel["source"] = raw_to_canon[src]
        if tgt in raw_to_canon:
            rel["target"] = raw_to_canon[tgt]

    merged.setdefault("merge_metadata", {})["total_canonical"] = len(keep_entities)


def cmd_merge(args):
    """Merge per-group graphs into merged_graph.json."""
    cleaned_dir = Path(args.cleaned_dir)
    source_graphs = find_source_graphs(cleaned_dir)

    if args.groups:
        names = [n.strip() for n in args.groups.split(",")]
        source_graphs = [g for g in source_graphs
                         if any(n in g.stem for n in names)]

    if not source_graphs:
        print("No source graphs found.")
        return 1

    print(f"Found {len(source_graphs)} source graph(s):")
    for g in source_graphs:
        print(f"  {g.name}")

    # Load previous review decisions
    candidates_path = cleaned_dir / "merge_candidates.jsonl"
    prev_decisions = load_merge_candidates(candidates_path)
    resolved_merges = {}    # raw_entity_id → canonical_entity_id
    resolved_separates = set()  # (entity_id_a, entity_id_b) pairs to keep separate

    for d in prev_decisions:
        if d.get("decision") == "merge":
            # Store both raw and namespaced forms for lookup
            for key in ("entity_a", "entity_b"):
                eid = d.get(key, {}).get("entity_id", "")
                if eid:
                    resolved_merges[eid] = eid  # map to self
            # Map B's raw ID → A's raw ID
            a_raw = d.get("entity_a", {}).get("entity_id", "")
            b_raw = d.get("entity_b", {}).get("entity_id", "")
            if a_raw and b_raw:
                resolved_merges[b_raw] = a_raw
        elif d.get("decision") == "separate":
            a_id = d.get("entity_a", {}).get("entity_id", "")
            b_id = d.get("entity_b", {}).get("entity_id", "")
            if a_id and b_id:
                resolved_separates.add((a_id, b_id))

    merged_path = cleaned_dir / "merged_graph.json"
    source_graphs_data = []
    for gpath in source_graphs:
        try:
            source_graphs_data.append(json.loads(gpath.read_text(encoding="utf-8")))
        except Exception as e:
            print(f"  WARNING: cannot read {gpath.name}: {e}")

    # v1.3.1: Do NOT pre-modify entity IDs before merge_graphs — this causes
    # namespace conflicts with entity_resolver._add_new_canonical().
    # Instead, apply resolved merge decisions AFTER the merge on the canonical
    # entities, using source metadata to locate the correct entities.
    merged = merge_graphs(source_graphs_data,
                          auto_threshold=args.auto_threshold,
                          review_threshold=args.review_threshold,
                          output_path=merged_path)

    # v1.3.2: Apply resolved merge decisions to the merged graph AFTER merge
    # (avoids namespace collision with entity_resolver._add_new_canonical)
    if resolved_merges:
        _apply_resolved_merges(merged, resolved_merges)
        # v1.3.2: Write back to disk so sync_vault uses the post-processed graph
        merged_path.write_text(
            json.dumps(merged, indent=2, ensure_ascii=False),
            encoding="utf-8")

    meta = merged.get("merge_metadata", {})
    print(f"\nMerged: {meta.get('total_canonical', '?')} entities "
          f"from {meta.get('total_sources', '?')} sources")
    print(f"  Auto-merged: {meta.get('auto_merged', 0)}")
    print(f"  Review needed: {meta.get('review_needed', 0)}")

    # Write merge candidates using the same source_graphs_data loaded above
    candidates_path = cleaned_dir / "merge_candidates.jsonl"
    from entity_resolver import resolve_entities
    result = resolve_entities(source_graphs_data,
                              args.auto_threshold, args.review_threshold)
    # Apply existing separate decisions to prevent re-candidacy
    if resolved_separates:
        result["merge_candidates"] = [
            c for c in result.get("merge_candidates", [])
            if (c.get("entity_a", {}).get("entity_id", ""),
                c.get("entity_b", {}).get("entity_id", "")) not in resolved_separates
            and (c.get("entity_b", {}).get("entity_id", ""),
                 c.get("entity_a", {}).get("entity_id", "")) not in resolved_separates
        ]
    if result["merge_candidates"]:
        write_merge_candidates(result["merge_candidates"], candidates_path)
        print(f"  Candidates: {candidates_path} ({len(result['merge_candidates'])} items)")
    else:
        # Clear stale candidates file
        if candidates_path.exists():
            candidates_path.unlink()
        print(f"  No uncertain merges — all entities resolved automatically")

    if args.generate_vault:
        return cmd_sync_vault(merged_path, Path(args.vault_path),
                              Path(args.template_path))

    return 0


def cmd_sync_vault(merged_path=None, vault_path=None, template_path=None,
                   cleaned_dir=None):
    """Sync vault from merged_graph.json."""
    if cleaned_dir is None:
        cleaned_dir = Path("E:/chatmemory/cache/cleaned")
    if merged_path is None:
        merged_path = Path(cleaned_dir) / "merged_graph.json"
    if not merged_path.is_file():
        print(f"Merged graph not found: {merged_path}")
        print("Run 'vault_merger.py merge' first to create it.")
        return 1

    if vault_path is None:
        vault_path = Path("E:/chatmemory/vaults/default")
    if template_path is None:
        template_path = Path("E:/chatmemory/obsidian_template")

    # Freshness check: warn if any per-group graph is newer than merged
    source_graphs = find_source_graphs(Path(cleaned_dir))
    merged_mtime = merged_path.stat().st_mtime
    stale_sources = [g for g in source_graphs
                     if g.stat().st_mtime > merged_mtime]
    if stale_sources:
        print(f"Warning: {len(stale_sources)} source graph(s) newer than merged:")
        for g in stale_sources:
            print(f"  {g.name}")
        print("Run 'vault_merger.py merge' to regenerate.")

    from obsidian_writer import generate_vault
    stats = generate_vault(merged_path, merged_path, vault_path, template_path,
                           incremental=True)  # use merged_path as fallback candidates
    c = stats.get("counts", {})
    print(f"Vault synced: {c.get('created',0)}c/{c.get('updated',0)}u/"
          f"{c.get('skipped',0)}s/{c.get('stale_archived',0)}a")
    return 0


def cmd_candidates(args):
    """Review merge candidates."""
    candidates_path = Path(args.cleaned_dir) / "merge_candidates.jsonl"
    candidates = load_merge_candidates(candidates_path)

    if not candidates:
        print("No merge candidates found.")
        return 0

    pending = [c for c in candidates if c.get("decision") is None]
    resolved = [c for c in candidates if c.get("decision") is not None]

    print(f"Merge candidates: {len(candidates)} total")
    print(f"  Pending: {len(pending)}")
    print(f"  Resolved: {len(resolved)}")

    if args.verbose and pending:
        print(f"\nPending candidates:")
        for c in pending:
            a = c.get("entity_a", {})
            b = c.get("entity_b", {})
            print(f"\n  [{c.get('candidate_id','?')}] score={c.get('score',0):.2f}")
            print(f"    A: {a.get('name','?')} ({a.get('type','?')}) — sources: {a.get('sources',[])}")
            print(f"    B: {b.get('name','?')} ({b.get('type','?')}) — source: {b.get('source_id','?')}")
            print(f"    Method: {c.get('method','?')} | Reasons: {c.get('reasons',[])}")
            print(f"    Use: /cmv-check-wx-qq to review interactively")

    return 0


def main():
    parser = argparse.ArgumentParser(description="ChatMemory Vault Merger (v1.3)")
    parser.add_argument("--cleaned-dir", default="E:/chatmemory/cache/cleaned",
                        help="Cleaned cache directory")
    parser.add_argument("--vault-path", default="E:/chatmemory/vaults/default",
                        help="Vault path")
    parser.add_argument("--template-path",
                        default="E:/chatmemory/obsidian_template",
                        help="Vault template path")

    sub = parser.add_subparsers(dest="command")

    p_merge = sub.add_parser("merge", help="Merge per-group graphs")
    p_merge.add_argument("--groups", help="Comma-separated group names to merge")
    p_merge.add_argument("--generate-vault", action="store_true",
                         help="Also sync vault after merge")
    p_merge.add_argument("--auto-threshold", type=float, default=0.85,
                         help="Auto-merge threshold (default: 0.85)")
    p_merge.add_argument("--review-threshold", type=float, default=0.60,
                         help="Review threshold (default: 0.60)")

    p_candidates = sub.add_parser("candidates", help="Review merge candidates")
    p_candidates.add_argument("--verbose", "-v", action="store_true",
                              help="Show detailed candidate info")

    p_sync = sub.add_parser("sync", help="Sync vault from merged graph")

    args = parser.parse_args()

    if args.command == "merge":
        return cmd_merge(args)
    elif args.command == "candidates":
        return cmd_candidates(args)
    elif args.command == "sync":
        return cmd_sync_vault(
            cleaned_dir=Path(args.cleaned_dir),
            vault_path=Path(args.vault_path),
            template_path=Path(args.template_path))
    elif args.command is None:
        # Default to merge
        return cmd_merge(args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
