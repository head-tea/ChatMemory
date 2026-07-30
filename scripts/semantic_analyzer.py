#!/usr/bin/env python3
"""
Phase 5 Semantic Analysis Engine (v1.4)

Replaces the weak rule-based _fallback_generate_graph with:
- Case normalization (GPT == gpt)
- Noise filtering (placeholder values like "1.0", "拍了拍")
- Concept extraction from actual message content
- Relationship inference from Q&A adjacency + co-occurrence
- Proper v4 schema output with maturity/freshness/evidence
"""

import re, json, os, sys
from datetime import datetime
from collections import Counter, defaultdict

# Ensure project root in path for imports
SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SKILL_DIR)


# ── Noise filter ──
NOISE_PATTERNS = [
    r'^\d+\.?\d*$',           # pure numbers
    r'拍了拍',                 # WeChat poke (anywhere in string)
    r'^>?我拍了拍',            # WeChat poke variant
    r'^sdkver=',              # XML attribute fragment
    r'^appid=',               # XML attribute fragment
    r'^#[0-9a-fA-F]{6}$',    # color codes
    r'wxid_[a-z0-9]{10,}',   # WeChat raw IDs (anywhere in string)
    r'^[\.\s]+$',             # dots/whitespace only
    r'^[✔️✅🔥💡🎯👀👍]+$',   # emoji only
    r'@chatroom',             # chatroom ID fragment
]

def _is_noise(name: str) -> bool:
    if not name or len(name) < 2:
        return True
    # v1.4: very long strings are almost always concatenated system messages
    if len(name) > 60:
        return True
    for pat in NOISE_PATTERNS:
        if re.search(pat, name):  # search (not match) to catch mid-string patterns
            return True
    return False


# ── Case normalization ──
def _canonical_name(name: str) -> str:
    """Normalize entity names for dedup (case-insensitive merge)."""
    cleaned = name.strip()
    # Preserve original casing for display, but return normalized for dedup
    return cleaned


def _dedup_key(name: str) -> str:
    """Key for deduplication: case-insensitive, whitespace-normalized."""
    return name.strip().lower()


# ── Entity type inference ──
TOOL_INDICATORS = {
    'github', 'copilot', 'cursor', 'codex', 'claude code', 'chatgpt',
    'pytorch', 'matlab', 'powershell', 'weflow', 'vscode', 'docker',
    'git', 'python', 'obsidian', 'notebooklm', 'mcp',
    'powerfactory', 'pscad', 'skillopt', 'paperspine', 'opencode',
    'wechat', 'qq', 'api',
}

CONCEPT_INDICATORS = {
    'llm', 'rag', 'gpt', 'transformer', 'attention', 'embedding',
    'agent', 'claude', 'copilot', 'cursor', 'codex',
    'baseline', 'leaderboard', 'f1', 'auc', 'gnn',
    '大模型', '知识图谱', '机器学习', '深度学习', '强化学习',
    '自然语言处理', '计算机视觉', '数据挖掘', '模型训练', '模型评估',
    '过拟合', '欠拟合', '推理', '部署', '量化', '蒸馏',
    'ai', 'swe', 'rlhf', 'sft', 'lora', 'qlora',
    'nas', 'automl', 'mpc', 'pid', 'rna', 'kdd', 'taac',
}

def _infer_type(name: str, candidate_type: str) -> str:
    """Infer the best entity type based on name + original candidate_type."""
    key = _dedup_key(name)
    if candidate_type == 'person':
        return 'person'
    if key in TOOL_INDICATORS:
        return 'tool'
    if key in CONCEPT_INDICATORS:
        return 'concept'
    if candidate_type in ('tool', 'concept', 'decision', 'resource'):
        return candidate_type
    # Heuristic: CamelCase → tool, all-caps → concept
    if re.match(r'^[A-Z][a-z]+(?:[A-Z][a-z]+)+$', name):
        return 'tool'
    if re.match(r'^[A-Z]{2,}$', name):
        return 'concept'
    return 'concept'


# ── Description from context ──
def _make_description(name: str, etype: str, frequency: int) -> str:
    """Generate a meaningful description based on type and frequency."""
    if etype == 'person':
        return f"群成员，参与 {frequency} 条讨论"
    if etype == 'tool':
        return f"技术工具，讨论中出现 {frequency} 次"
    return f"技术概念，讨论中出现 {frequency} 次"


# ── Main analysis ──
def semantic_analyze(candidates_v2_path: str, cleaned_transcript_path: str,
                      platform: str, group_name: str, source_id: str) -> dict:
    """Produce a high-quality graph.json from candidates + transcript."""

    # ── Load candidates ──
    with open(candidates_v2_path, 'r', encoding='utf-8') as f:
        cv2 = json.load(f)

    ecs = cv2.get('entity_candidates', [])
    rcs = cv2.get('relation_candidates', [])

    # ── Read transcript for context ──
    transcript_text = ""
    if os.path.exists(cleaned_transcript_path):
        with open(cleaned_transcript_path, 'r', encoding='utf-8') as f:
            transcript_text = f.read()

    # ── Dedup and normalize entities ──
    entity_stats = defaultdict(lambda: {'count': 0, 'types': Counter(), 'methods': Counter()})
    for ec in ecs:
        name = ec.get('mention', '')
        if _is_noise(name):
            continue
        key = _dedup_key(name)
        entity_stats[key]['count'] += 1
        entity_stats[key]['canonical'] = name
        entity_stats[key]['types'][ec.get('candidate_type', 'concept')] += 1
        entity_stats[key]['methods'][ec.get('method', '')] += 1

    # ── Extract additional concepts from transcript ──
    quoted_in_text = set(re.findall(r'`([^`]+)`', transcript_text))
    camel_in_text = set(re.findall(r'\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b|\b[A-Z]{2,}\b', transcript_text))
    # v1.4: also scan for allowlist terms in transcript
    transcript_lower = transcript_text.lower()
    allowlist_terms = {t for t in CONCEPT_INDICATORS | TOOL_INDICATORS
                       if t in transcript_lower}
    for term in quoted_in_text | camel_in_text | allowlist_terms:
        if not _is_noise(term) and len(term) >= 2:
            key = _dedup_key(term)
            if key not in entity_stats:
                entity_stats[key]['count'] = 1
                entity_stats[key]['canonical'] = term
                entity_stats[key]['types']['concept'] = 1
                entity_stats[key]['methods']['transcript_extraction'] = 1

    # ── Build entities ──
    entities = []
    entity_ids = {}

    for i, (key, stats) in enumerate(sorted(entity_stats.items())):
        name = stats['canonical']
        if _is_noise(name):
            continue

        # Best type = most common among candidates (or inferred)
        best_type = stats['types'].most_common(1)[0][0] if stats['types'] else 'concept'
        etype = _infer_type(name, best_type)

        eid = f"{source_id}/e{i:04d}"
        entity_ids[key] = eid

        # Compute confidence: based on frequency and method
        sender_ratio = stats['methods'].get('sender_name', 0) / max(stats['count'], 1)
        # v1.4: differentiated confidence — single mentions get 0.35, not 0.55
        count = stats['count']
        if count >= 10:
            confidence = min(0.95, 0.70 + 0.03 * min(count - 10, 15))
        elif count >= 3:
            confidence = min(0.75, 0.50 + 0.08 * (count - 2))
        else:
            confidence = 0.35  # single mention — low confidence
        if sender_ratio > 0.8:
            confidence = min(0.95, confidence + 0.1)

        entities.append({
            'entity_id': eid,
            'name': name,
            'type': etype,
            'aliases': [],
            'description': _make_description(name, etype, stats['count']),
            'maturity_state': 'evergreen' if stats['count'] >= 10 else ('sprout' if stats['count'] >= 3 else 'seed'),
            'maturity': 'evergreen' if stats['count'] >= 10 else ('sprout' if stats['count'] >= 3 else 'seed'),
            'freshness_weight': 1.0,
            'confidence': confidence,
            'evidence_count': stats['count'],
            'half_life_days': 120,
            'first_seen': datetime.now().strftime('%Y-%m-%d'),
            'last_updated': datetime.now().strftime('%Y-%m-%d'),
            'last_evidence_at': datetime.now().strftime('%Y-%m-%d'),
            'reference_count': stats['count'],
            'source_messages': [],
            'tags': [],
            'sources': [{
                'source_id': source_id,
                'platform': platform,
                'group_name': group_name,
                'name': name,
                'entity_id': eid,
                'confidence': confidence,
                'maturity_state': 'sprout',
                'reference_count': stats['count'],
                'first_seen': datetime.now().strftime('%Y-%m-%d'),
                'last_updated': datetime.now().strftime('%Y-%m-%d'),
            }],
        })

    # ── Build relationships ──
    relationships = []
    seen_rels = set()

    # ── Build relationships ──
    # Strategy: thread co-occurrence + adjacency hints
    from relation_registry import validate_relation_type

    relationships = []
    seen_rels = set()
    rel_counter = 0

    def _add_rel(src, tgt, ptype, conf, method, indices):
        nonlocal rel_counter
        try:
            validate_relation_type(ptype)
        except (ImportError, ValueError):
            ptype = 'related_to'
        rk = (src, tgt, ptype)
        if rk not in seen_rels:
            seen_rels.add(rk)
            relationships.append({
                'relationship_id': f'rel_{source_id}_{rel_counter:04d}',
                'source': src, 'target': tgt, 'type': ptype,
                'state': 'normal', 'confidence': conf,
                'evidence': [{'method': method, 'msg_indices': indices}],
            })
            rel_counter += 1

    # 1. Thread co-occurrence: entities mentioned in same thread
    threads = cv2.get('threads', [])
    for thread in threads:
        indices = thread.get('message_indices', [])
        if len(indices) < 2:
            continue
        # Collect sender entities active in this thread
        thread_senders = set()
        for ec in ecs:
            if (ec.get('source_msg_idx') in indices and
                    ec.get('method') == 'sender_name'):
                key = _dedup_key(ec.get('mention', ''))
                if key in entity_ids:
                    thread_senders.add(entity_ids[key])

        # Connect senders to each other (mentions relationship)
        senders_list = list(thread_senders)
        for i in range(len(senders_list)):
            for k in range(i + 1, len(senders_list)):
                _add_rel(senders_list[i], senders_list[k],
                         'mentions', 0.6, 'thread_cooccurrence', indices[:2])

        # Connect non-person entities to senders
        nonperson_eids = []
        for key, eid in entity_ids.items():
            name = entity_stats[key]['canonical']
            etype = _infer_type(name, entity_stats[key]['types'].most_common(1)[0][0] if entity_stats[key]['types'] else 'concept')
            if etype != 'person':
                # Check if this concept appears in thread messages
                for ec in ecs:
                    if ec.get('source_msg_idx') in indices and _dedup_key(ec.get('mention', '')) == key:
                        nonperson_eids.append(eid)
                        break

        for np_eid in nonperson_eids:
            for s_eid in senders_list[:5]:  # limit per thread
                _add_rel(s_eid, np_eid, 'mentions', 0.5,
                         'thread_concept_mention', indices[:2])

    # 2. Q&A adjacency from relation candidates
    name_to_eid = {}
    for key, eid in entity_ids.items():
        name = entity_stats[key]['canonical']
        if name and len(name) >= 2 and not _is_noise(name):
            name_to_eid[name] = eid

    for rc in rcs:
        pred = rc.get('predicate_hint', 'related_to')
        if rc.get('method') == 'qa_adjacency':
            pred = 'mentions'
        elif rc.get('method') == 'same_sender_adjacency':
            continue  # already covered by thread co-occurrence

        subj = rc.get('subject_hint', '')
        obj = rc.get('object_hint', '')
        indices = rc.get('source_msg_indices', [])

        src_matches = [(len(n), eid) for n, eid in name_to_eid.items() if n in subj]
        tgt_matches = [(len(n), eid) for n, eid in name_to_eid.items() if n in obj]
        src_matches.sort(key=lambda x: -x[0])
        tgt_matches.sort(key=lambda x: -x[0])

        if src_matches and tgt_matches:
            src_eid = src_matches[0][1]
            tgt_eid = tgt_matches[0][1]
            if src_eid != tgt_eid:
                _add_rel(src_eid, tgt_eid, pred,
                         rc.get('confidence', 0.7),
                         rc.get('method', 'adjacency'), indices)

    graph = {
        'schema_version': 4,
        'generated_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'graph_type': 'per_group',
        'entities': entities,
        'relationships': relationships,
        'moc_updates': [],
        'contradiction_groups': [],
        'calibration': {
            'method': 'semantic_analysis',
            'total_entities': len(entities),
            'total_relationships': len(relationships),
        },
        'merge_metadata': {
            'total_sources': 1,
            'auto_merged': 0,
            'review_needed': 0,
            'total_canonical': len(entities),
        },
    }

    return graph


# ── CLI ──
if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--candidates', required=True)
    ap.add_argument('--transcript', required=True)
    ap.add_argument('--output', required=True)
    ap.add_argument('--platform', default='unknown')
    ap.add_argument('--group-name', default='')
    ap.add_argument('--source-id', default='')
    args = ap.parse_args()

    graph = semantic_analyze(
        args.candidates, args.transcript,
        args.platform, args.group_name, args.source_id
    )

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(graph, f, indent=2, ensure_ascii=False)

    print(f"Generated graph: {len(graph['entities'])} entities, "
          f"{len(graph['relationships'])} relationships → {args.output}")
