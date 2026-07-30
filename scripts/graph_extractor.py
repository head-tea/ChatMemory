#!/usr/bin/env python3
"""
Phase 4-NEW: Knowledge Graph Candidate Extraction (ChatMemory v1.2)

From Phase 4 topic clusters, extract:
  1. Thread-disentangled sub-conversations
  2. Co-reference mention chains
  3. Subject-predicate-object candidate triples
  4. Timeline index for daily entries

Output: candidates.json — structured data for Claude Code semantic analysis.

Design rationale:
  - Rule-based thread separation (5-min windows + keyword overlap) for speed
  - Regex co-reference marking for common Chinese patterns
  - Q&A + declarative pattern matching for triple candidates
  - Date-aggregated timeline with dedup
"""

import os
import re
import json
import hashlib
from datetime import datetime, timedelta
from collections import defaultdict, deque


# ═══════════════════════════════════════════════════════════════════════════════
# Configuration
# ═══════════════════════════════════════════════════════════════════════════════

_THREAD_WINDOW_MINUTES = 5
_THREAD_SIMILARITY_THRESHOLD = 0.15

# Chinese pronouns and demonstratives for co-reference marking
_COREF_PATTERNS = [
    (re.compile(r'(?:这个|那个|它|其|该|这|那)(?:种|个|些|里|样)?(?:方法|方案|问题|机制|工具|框架|模型|概念|想法|思路|做法|东西)'), 'anaphoric_np'),
    (re.compile(r'上面(?:的|提到[的的]?|说[的的]?)?(?:那个|这个|方法|方案|问题|内容)'), 'definite_ref'),
    (re.compile(r'(?:刚才|之前|前面|上面)(?:说[的的]?|提到[的的]?|讨论[的的]?)'), 'temporal_ref'),
    (re.compile(r'(?:回复|回答|针对|关于)(?:上面|前面|.*?)(?:的[问话]题|这个)'), 'reply_ref'),
]

# Patterns for detecting declarative knowledge statements
_KNOWLEDGE_PATTERNS = [
    (re.compile(r'((?:是|就是|指的是|意思是|即)[\s\S]{4,80}?(?:。|；|\n|$))'), 'definition'),
    (re.compile(r'((?:用|使用|通过|基于|利用)[\s\S]{4,60}?(?:可以|能[够]?|实现|完成|做到)[\s\S]{4,60}?(?:。|；|\n|$))'), 'method'),
    (re.compile(r'((?:原因|问题).{2,20}?(?:是|在[于]).{4,80}?(?:。|；|\n|$))'), 'causation'),
    (re.compile(r'((?:分为|包括|包含|有[以]下).{2,20}?(?:步|种|类|个|层|方面).{4,120}?(?:。|；|\n|$))'), 'classification'),
]

# Decision patterns
_DECISION_PATTERNS = [
    re.compile(r'(?:决定|确定|就这样|定下来|那就|咱们|我们就?)(?:用|选|采用|按照|按|做|搞)[\s\S]{4,60}?(?:吧|了|。|！|\n|$)'),
    re.compile(r'(?:结论|共识|总结一下|归纳).{2,20}?(?:是|：|:)'),
]


def _jaccard_bigrams(text_a: str, text_b: str) -> float:
    """Jaccard similarity on character bigrams for Chinese text."""
    def bigrams(s):
        return set(s[i:i + 2] for i in range(len(s) - 1))
    a, b = bigrams(text_a), bigrams(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _kw_match(kw: str, text: str) -> bool:
    """Flexible keyword match supporting dot-wrapped variants."""
    base = kw.replace('.', '')
    text_clean = text.lower().replace('-', '').replace('_', '').replace(' ', '')
    return base in text_clean


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 4a: Thread Disentanglement
# ═══════════════════════════════════════════════════════════════════════════════

# ── Global message index attachment (used by disentangle_threads) ──

def _timestamp_key(ts):
    return ts.isoformat() if hasattr(ts, 'isoformat') else str(ts)


def _message_signature(msg: dict) -> tuple:
    return (_timestamp_key(msg.get('timestamp')), msg.get('sender', ''),
            msg.get('content', ''), msg.get('raw_content', ''))


def _attach_global_message_indices(topics: list[dict], messages: list[dict]) -> None:
    """Attach _global_index to every message in every topic by matching
    against the global messages list. Uses object identity first, then
    content signature fallback."""
    from collections import deque
    by_id = {id(msg): i for i, msg in enumerate(messages)}
    by_sig = defaultdict(deque)
    for i, msg in enumerate(messages):
        by_sig[_message_signature(msg)].append(i)
    for topic in topics:
        for msg in topic.get('messages', []):
            idx = by_id.get(id(msg))
            if idx is None:
                bucket = by_sig.get(_message_signature(msg))
                idx = bucket.popleft() if bucket else -1
            msg['_global_index'] = idx


# ── Thread disentanglement ──

def disentangle_threads(topics: list[dict], messages: list[dict] = None) -> list[dict]:
    """Separate each topic cluster into sub-threads using a multi-thread pool.

    Maintains a pool of active threads per topic. Each new message is scored
    against all active threads and joins the best match above threshold (0.50),
    otherwise starts a new thread. Threads inactive for >15 min are closed.

    If messages is provided, global message indices are attached first.

    Returns list of thread dicts with global message_indices.
    """
    if messages is not None:
        _attach_global_message_indices(topics, messages)

    threads = []
    tid_counter = 1

    for topic_idx, topic in enumerate(topics):
        msgs = topic.get('messages', [])
        if len(msgs) < 2:
            continue

        anchors = topic.get('anchors', [])
        msgs_sorted = sorted(msgs, key=lambda m: m.get('timestamp', datetime.min))
        active_threads = []

        for msg in msgs_sorted:
            ts = msg.get('timestamp')
            if ts is None:
                continue

            # Close expired threads (inactive > 15 min)
            still_active = []
            for t in active_threads:
                gap = (ts - t['end_time']).total_seconds()
                if gap <= _THREAD_WINDOW_MINUTES * 60 * 3:
                    still_active.append(t)
                else:
                    if len(t['message_indices']) >= 2:
                        t['summary'] = _summarize_thread(t, msgs_sorted)
                        threads.append(t)
            active_threads = still_active

            # Score message against all active threads
            best_thread = None
            best_score = 0.0
            for t in active_threads:
                score = _score_thread_match(t, msg, msgs_sorted)
                if score > best_score:
                    best_thread = t
                    best_score = score

            if best_thread and best_score >= 0.50:
                _extend_thread(best_thread, msg, msgs_sorted)
            else:
                t = _new_thread(tid_counter, topic_idx, anchors, msg, msgs_sorted)
                tid_counter += 1
                active_threads.append(t)

        # Flush remaining active threads
        for t in active_threads:
            if len(t['message_indices']) >= 2:
                t['summary'] = _summarize_thread(t, msgs_sorted)
                threads.append(t)

    return threads


# ── Thread helper functions ──

def _new_thread(tid: int, topic_idx: int, anchors: list, msg: dict,
                msgs_sorted: list) -> dict:
    """Create a new thread from a message."""
    return {
        'thread_id': tid,
        'topic_id': topic_idx,
        'start_time': msg.get('timestamp'),
        'end_time': msg.get('timestamp'),
        'participants': {msg.get('sender', '')},
        'message_indices': [_global_or_local_index(msgs_sorted, msg)],
        '_local_indices': [_local_msg_index(msgs_sorted, msg)],
        'anchor_keywords': list(anchors),
        'question_count': 1 if msg.get('is_question') else 0,
        'decision_count': 0,
        'summary': '',
        '_mention_set': set(msg.get('_mentions', set())),
    }


def _extend_thread(thread: dict, msg: dict, msgs_sorted: list) -> None:
    """Extend an existing thread with a new message."""
    thread['end_time'] = msg.get('timestamp')
    thread['participants'].add(msg.get('sender', ''))
    thread['message_indices'].append(_global_or_local_index(msgs_sorted, msg))
    thread.setdefault('_local_indices', []).append(_local_msg_index(msgs_sorted, msg))
    if msg.get('is_question'):
        thread['question_count'] = thread.get('question_count', 0) + 1
    if msg.get('_mentions'):
        thread.setdefault('_mention_set', set()).update(msg.get('_mentions', set()))


def _score_thread_match(thread: dict, msg: dict, msgs_sorted: list) -> float:
    """Score how well a message matches a thread. Returns 0.0-1.0."""
    ts = msg.get('timestamp')
    gap = (ts - thread['end_time']).total_seconds()
    if gap < -300 or gap > _THREAD_WINDOW_MINUTES * 60 * 3:
        return 0.0

    content = msg.get('content', '') or msg.get('raw_content', '')
    sender = msg.get('sender', '')
    mentions = msg.get('_mentions', set())
    score = 0.0

    # Jaccard similarity (within 5 min)
    last_content = _last_thread_content(thread, msgs_sorted)
    sim = _jaccard_bigrams(content, last_content)
    if gap <= _THREAD_WINDOW_MINUTES * 60 and sim >= _THREAD_SIMILARITY_THRESHOLD:
        score = max(score, 0.65 + sim * 0.3)

    # @mention overlap (within 15 min)
    thread_mentions = thread.get('_mention_set', set()) | thread.get('participants', set())
    if mentions and mentions & thread_mentions:
        score = max(score, 0.80)

    # Same sender (within 10 min)
    if gap <= _THREAD_WINDOW_MINUTES * 60 * 2 and sender == _last_thread_sender(thread, msgs_sorted):
        score = max(score, 0.55)

    return score


# ── Message indexing ──

def _global_or_local_index(sorted_msgs: list, msg: dict) -> int:
    """Return global index if available, otherwise local index."""
    if '_global_index' in msg:
        return msg['_global_index']
    return _local_msg_index(sorted_msgs, msg)


def _local_msg_index(sorted_msgs: list, msg: dict) -> int:
    """Find message's index within the sorted list. Returns -1 if not found.

    Uses identity (id()) first for speed, falls back to content signature
    to avoid matching duplicate messages at the wrong position.
    """
    mid = id(msg)
    for i, m in enumerate(sorted_msgs):
        if id(m) == mid:
            return i
    # Fallback: content-based matching (less reliable for duplicates)
    try:
        return sorted_msgs.index(msg)
    except ValueError:
        return -1


def _last_thread_content(thread: dict, msgs: list) -> str:
    """Get content of the last message in a thread.
    Uses _local_indices for content lookup (local indices access the sorted topic msg list)."""
    indices = thread.get('_local_indices', thread.get('message_indices', []))
    if not indices:
        return ''
    last_idx = indices[-1]
    if 0 <= last_idx < len(msgs):
        return msgs[last_idx].get('content', '') or msgs[last_idx].get('raw_content', '')
    return ''


def _last_thread_sender(thread: dict, msgs: list) -> str:
    """Get sender of the last message in a thread."""
    indices = thread.get('_local_indices', thread.get('message_indices', []))
    if not indices:
        return ''
    last_idx = indices[-1]
    if 0 <= last_idx < len(msgs):
        return msgs[last_idx].get('sender', '')
    return ''


def _summarize_thread(thread: dict, msgs: list) -> str:
    """Generate a short summary of a thread from its messages.

    Uses _local_indices to index into the topic-local sorted message list.
    """
    indices = thread.get('_local_indices', thread.get('message_indices', []))
    contents = []
    for idx in indices[:5]:  # First 5 messages max
        if 0 <= idx < len(msgs):
            c = msgs[idx].get('content', '') or ''
            if c:
                contents.append(c[:80])
    return ' | '.join(contents)


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 4b: Co-reference Marking
# ═══════════════════════════════════════════════════════════════════════════════

def mark_coreferences(threads: list[dict]) -> list[dict]:
    """Mark co-reference metadata for each thread.

    NOTE: The actual co-reference RESOLUTION (pronoun → entity) is handled
    by Claude Code in Phase 5-NEW. This function only prepares metadata:
      - Builds _name_variants map for each thread's participants
      - Stores _coref_patterns metadata for Claude to use

    The structured _coref_patterns on each thread include:
      [{'mention': str, 'referent': str, 'ref_msg_idx': int, 'confidence': float}]
    but are currently empty — full detection requires the complete message
    list and NLP pipeline (HanLP). This is a Phase 5-NEW responsibility.
    """
    for thread in threads:
        # Build name variant map for Claude's entity normalization
        participants = list(thread.get('participants', []))
        name_variants = _build_name_variant_map(participants)

        # Store empty coref chain template; Claude fills in during analysis
        thread['_coref_chains'] = []
        thread['_name_variants'] = name_variants

    return threads


def _build_name_variant_map(participants: list[str]) -> dict:
    """Build map of possible name variants for each participant.

    e.g. '张三丰' -> {zhang, sanfeng, zsf, 老张, 张工}
    """
    variants = {}
    for name in participants:
        if not name:
            continue
        name_variants = {name, name.lower()}
        # Common Chinese short forms
        if len(name) >= 2:
            name_variants.add(name[:2])
            name_variants.add('老' + name[0])
            name_variants.add('小' + name[0])
            name_variants.add(name[0] + '工')
            name_variants.add(name[0] + '总')
        # Pinyin initials (crude approximation)
        variants[name] = list(name_variants)
    return variants


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 4c: Candidate Triple Extraction
# ═══════════════════════════════════════════════════════════════════════════════

def extract_candidate_triples(threads: list[dict]) -> list[dict]:
    """Extract (subject, predicate, object) candidates from threads.

    For each thread:
      - Q&A patterns: is_question messages + following non-question messages
      - Declarative knowledge: definition/method/causation/classification patterns
      - Decision statements: decision regex patterns
      - Shared links: messages containing URLs

    Returns list of candidate dicts.
    """
    candidates = []
    cid_counter = 1

    for thread in threads:
        indices = thread.get('message_indices', [])
        thread_ts = thread.get('start_time')
        ts_str = thread_ts.strftime('%Y-%m-%dT%H:%M:%S') if thread_ts else ''
        participants = list(thread.get('participants', []))
        anchors = thread.get('anchor_keywords', [])

        # We need message content. For now, store thread-level candidates
        # and mark them for Claude to resolve from context.
        # The thread summary already captures key content.

        # Type 1: Thread as a whole → candidate based on Q&A count
        if thread.get('question_count', 0) > 0 and len(indices) >= 3:
            candidates.append({
                'candidate_id': f'C{cid_counter:04d}',
                'thread_id': thread['thread_id'],
                'type': 'qa_pair',
                'subject': '',  # Claude fills in
                'predicate': '',  # Claude fills in
                'object': '',  # Claude fills in
                'context_msg_indices': indices,
                'participants': participants,
                'timestamp': ts_str,
                'topic_anchors': anchors,
                'urls': [],
                'coreferences': [],
                '_hint': f"Q&A thread: {thread.get('summary', '')[:120]}",
            })
            cid_counter += 1

        # Type 2: Every thread gets a declarative candidate
        if len(indices) >= 2:
            candidates.append({
                'candidate_id': f'C{cid_counter:04d}',
                'thread_id': thread['thread_id'],
                'type': 'declarative',
                'subject': '',
                'predicate': '',
                'object': '',
                'context_msg_indices': indices,
                'participants': participants,
                'timestamp': ts_str,
                'topic_anchors': anchors,
                'urls': [],
                'coreferences': [],
                '_hint': f"Discussion: {thread.get('summary', '')[:120]}",
            })
            cid_counter += 1

        # Type 3: Decision — check summary for decision markers
        summary = thread.get('summary', '')
        for pat in _DECISION_PATTERNS:
            if pat.search(summary):
                candidates.append({
                    'candidate_id': f'C{cid_counter:04d}',
                    'thread_id': thread['thread_id'],
                    'type': 'decision',
                    'subject': '',
                    'predicate': 'decides',
                    'object': '',
                    'context_msg_indices': indices,
                    'participants': participants,
                    'timestamp': ts_str,
                    'topic_anchors': anchors,
                    'urls': [],
                    'coreferences': [],
                    '_hint': f"Decision: {summary[:120]}",
                })
                cid_counter += 1
                thread['decision_count'] = 1
                break

        # Type 4: Shared link — if any messages in the thread have URLs
        # (Will be enriched when messages are available)

    return candidates


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 4d: Timeline Index
# ═══════════════════════════════════════════════════════════════════════════════

def build_timeline_index(topics: list[dict]) -> list[dict]:
    """Build daily timeline index from topic clusters.

    Aggregates topics by date and extracts key events.

    Returns list of daily entries:
      {
        'date': 'YYYY-MM-DD',
        'topic_count': int,
        'thread_count': int,
        'key_events': [str],
        'participants': [str],
        'new_entities': [str],
        'decisions': [str],
      }
    """
    # Aggregate by date
    by_date = defaultdict(list)
    for topic in topics:
        ts = topic.get('start_time')
        if ts is None:
            continue
        date_str = ts.strftime('%Y-%m-%d')
        by_date[date_str].append(topic)

    timeline = []
    for date_str in sorted(by_date.keys()):
        day_topics = sorted(by_date[date_str], key=lambda t: t.get('start_time') or datetime.min)
        participants = set()
        key_events = []
        decisions = []
        seen_anchors = set()
        all_anchors = []

        for topic in day_topics:
            participants.update(topic.get('participants', []))
            for anchor in topic.get('anchors', []):
                if anchor not in seen_anchors:
                    seen_anchors.add(anchor)
                    all_anchors.append(anchor)

            # Generate a short event description
            anchors = topic.get('anchors', [])
            msg_count = len(topic.get('messages', []))
            if anchors and msg_count >= 2:
                event = f"讨论了 {', '.join(anchors[:3])} ({msg_count}条消息)"
                key_events.append(event)

        # Deduplicate and limit
        key_events = list(dict.fromkeys(key_events))[:8]
        # First-occurrence order for deterministic new_entities
        new_entities = all_anchors[:10]

        timeline.append({
            'date': date_str,
            'topic_count': len(day_topics),
            'thread_count': 0,  # Filled after disentanglement
            'key_events': key_events,
            'participants': sorted(participants),
            'new_entities': new_entities,
            'decisions': decisions,
        })

    return timeline


# ═══════════════════════════════════════════════════════════════════════════════
# Orchestrator
# ═══════════════════════════════════════════════════════════════════════════════

def run_phase4_new(topics: list[dict], messages: list[dict],
                   link_info: dict) -> dict:
    """Orchestrate Phase 4-NEW: candidate extraction.

    Args:
      topics: Phase 4 topic clusters from cluster_topics()
      messages: merged message list from Phase 2
      link_info: link info dict from Phase 3

    Returns:
      candidates.json structure ready for Claude Code analysis.
    """
    # 4a: Thread disentanglement (v1.3: try new 3-layer, fallback to legacy)
    try:
        from thread_disentangler import (
            generate_reply_link_candidates,
            select_low_confidence_links,
            build_threads_from_reply_links,
        )
        # Use v1.3 reply-link based disentanglement
        reply_candidates = generate_reply_link_candidates(messages)
        pending = select_low_confidence_links(reply_candidates)
        if pending:
            # Low-confidence candidates are resolved later by Claude
            for p in pending:
                p["status"] = "llm_pending"  # Marked for Claude resolution; not auto-accepted
        threads_v13 = build_threads_from_reply_links(messages, reply_candidates)
        if threads_v13 and len(threads_v13) > 0:
            threads = threads_v13
        else:
            threads = disentangle_threads(topics, messages)
    except ImportError:
        threads = disentangle_threads(topics, messages)

    # 4b: Co-reference marking
    threads = mark_coreferences(threads)

    # 4c: Candidate extraction
    candidates = extract_candidate_triples(threads)

    # 4d: Timeline index
    timeline = build_timeline_index(topics)

    # Update thread counts in timeline
    for t_entry in timeline:
        date_str = t_entry['date']
        t_entry['thread_count'] = sum(
            1 for th in threads
            if th.get('start_time') and th['start_time'].strftime('%Y-%m-%d') == date_str
        )

    # Gather URL candidates from link_info
    if link_info:
        wechat_urls = link_info.get('wechat_articles', 0)
        github_urls = link_info.get('github_links', 0)
        total_expandable = link_info.get('total_expandable', 0)
    else:
        wechat_urls = github_urls = total_expandable = 0

    return {
        'schema_version': 1,
        'generated_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'threads': [
            {
                'thread_id': th['thread_id'],
                'topic_id': th.get('topic_id', 0),
                'start_time': th['start_time'].strftime('%Y-%m-%dT%H:%M:%S') if th.get('start_time') else '',
                'end_time': th['end_time'].strftime('%Y-%m-%dT%H:%M:%S') if th.get('end_time') else '',
                'participants': sorted(th.get('participants', [])),
                'message_indices': th.get('message_indices', []),
                'anchor_keywords': th.get('anchor_keywords', []),
                'question_count': th.get('question_count', 0),
                'decision_count': th.get('decision_count', 0),
                'summary': th.get('summary', ''),
                '_name_variants': th.get('_name_variants', {}),
                '_coref_chains': th.get('_coref_chains', []),
            }
            for th in threads
        ],
        'candidates': candidates,
        'timeline': timeline,
        'link_summary': {
            'wechat_articles': wechat_urls,
            'github_links': github_urls,
            'total_expandable': total_expandable,
        },
        'stats': {
            'total_threads': len(threads),
            'total_candidates': len(candidates),
            'total_timeline_days': len(timeline),
            'avg_thread_messages': round(
                sum(len(th.get('message_indices', [])) for th in threads) / max(1, len(threads)), 1
            ) if threads else 0,
        }
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 5-NEW: Automated Claude Analysis (v1.2)
# ═══════════════════════════════════════════════════════════════════════════════

import subprocess
import tempfile

_CLAUDE_BIN = "claude"

# Minimal prompt instructing Claude to analyze candidates.json using the rules
# in Claude.md. The actual analysis rules live in Claude.md's "Obsidian Knowledge
# Graph Analysis (v1.2)" section.
_ANALYSIS_PROMPT_TEMPLATE = """You are performing Phase 5-NEW of the ChatMemory v1.3 pipeline.

## Your Task
Read the candidates files and produce a knowledge graph
at {graph_path} following the Obsidian Knowledge Graph Analysis rules.

## How to proceed
1. Read the candidates file at {candidates_path}
2. If available, also read the richer v2 candidates at {candidates_v2_path}
   (contains entity mentions with candidate_type/method metadata)
3. Read Claude.md at {claude_md_path} — follow the rules in the
   "Obsidian Knowledge Graph Analysis (v1.2 → v1.3 upgraded)" section:
   - Entity normalization
   - Co-reference resolution
   - Object fission (split compound answers into atomic units)
   - Implicit relationship discovery
   - Dual-axis assessment (maturity_state + freshness_weight)
   - Directory assignment + MOC updates
4. Write the result as valid JSON to {graph_path}

## Output schema (graph.json v1.3, schema_version 4)
The output must conform to this schema:
{{
  "schema_version": 4,
  "generated_at": "ISO timestamp",
  "entities": [
    {{
      "entity_id": "unique_id", "name": "Display Name",
      "type": "tool|person|concept|decision|resource",
      "aliases": [], "description": "",
      "maturity_state": "seed|sprout|evergreen|archived",
      "maturity": "seed",
      "freshness_weight": 0.85,
      "confidence": 0.0-1.0,
      "evidence_count": 3,
      "first_seen": "YYYY-MM-DD", "last_updated": "YYYY-MM-DD",
      "last_evidence_at": "YYYY-MM-DD",
      "reference_count": 0, "vault_directory": "tools/name",
      "tags": [], "source_messages": [] }}
  ],
  "relationships": [
    {{
      "relationship_id": "rel_xxx",
      "source": "entity_id", "target": "entity_id",
      "type": "uses|depends_on|implements|configured_in|has_field|mentions|compares|shares|decides|discovered|alternative_to|supersedes|example_of|part_of|related_to|contradicts|contextualizes",
      "state": "preferred",
      "confidence": 0.0-1.0, "freshness_weight": 0.85,
      "evidence_msgs": [], "description": "" }}
  ],
  "moc_updates": [
    {{
      "moc_file": "Tools.md",
      "add_links": ["[[entity_name]]"],
      "add_sections": {{"Category": ["entity_name"]}} }}
  ],
  "contradiction_groups": []
}}

## Important
- Read the candidates files first, then produce graph.json
- Do NOT skip entities or relationships that have clear evidence
- For each entity, provide aliases for known synonyms
- Provide entity fields: maturity_state AND maturity (backward compat)
- Provide relationship fields: state AND freshness_weight
- Include relationship_id for each relationship
- Low-confidence entities (< 0.4) should still be included but marked
- Use exactly this file path for output: {graph_path}
"""


def _build_analysis_prompt(candidates_path: str, graph_path: str,
                           candidates_v2_path: str = "") -> str:
    """Build the analysis prompt for Claude, referencing file paths.

    Returns the prompt string with paths filled in.
    """
    # Resolve Claude.md: try E:\chatmemory first (runtime), then relative to script
    claude_md = r"E:\chatmemory\Claude.md"
    if not os.path.isfile(claude_md):
        claude_md = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Claude.md")
    return _ANALYSIS_PROMPT_TEMPLATE.format(
        candidates_path=candidates_path,
        candidates_v2_path=candidates_v2_path or candidates_path,
        graph_path=graph_path,
        claude_md_path=claude_md,
    )


def _run_claude_analysis(prompt: str, graph_path: str,
                         timeout_seconds: int = 600,
                         candidates_v2_path: str = "") -> str:
    """Run Claude CLI to analyze candidates and produce graph.json.

    Falls back to rule-based graph generation when CLI is unavailable
    (e.g. inside a Claude Code session where nested CLI calls fail).

    Args:
      prompt: The analysis prompt to pass to claude.
      graph_path: Path where graph.json should be written.
      timeout_seconds: Max time to wait for Claude.
      candidates_v2_path: Explicit path to candidates_v2.json (fallback needs this).

    Returns:
      "ok"       — Claude CLI produced a valid graph.json
      "fallback" — Rule-based fallback produced the graph
      "stale"    — All methods failed, restored previous backup (do NOT calibrate)
      "fail"     — No graph could be produced at all
    """
    # ── safety net: backup existing graph ──
    bak_path = graph_path + ".bak"
    if os.path.exists(bak_path):
        try:
            os.remove(bak_path)
        except OSError:
            pass
    if os.path.exists(graph_path):
        try:
            import shutil
            shutil.copy2(graph_path, bak_path)
        except (OSError, shutil.Error):
            pass

    # ── attempt 1: Claude CLI ──
    try:
        result = subprocess.run(
            [_CLAUDE_BIN, "-p", prompt, "--max-turns", "50"],
            capture_output=True, text=True,
            timeout=timeout_seconds,
            cwd=os.path.dirname(os.path.dirname(__file__)),
        )
        if result.stderr:
            import logging
            log = logging.getLogger('chatmemory.cleaner')
            log.warning(f"Claude stderr: {result.stderr[:500]}")

        # Validate CLI output
        if (result.returncode == 0 and
                os.path.exists(graph_path) and
                os.path.getsize(graph_path) > 0):
            try:
                with open(graph_path, 'r', encoding='utf-8') as f:
                    json.load(f)
                if os.path.exists(bak_path):
                    os.remove(bak_path)
                return "ok"
            except (json.JSONDecodeError, IOError):
                import logging
                log = logging.getLogger('chatmemory.cleaner')
                log.warning("Claude output is invalid JSON")
        else:
            import logging
            log = logging.getLogger('chatmemory.cleaner')
            log.warning(f"Claude CLI failed (exit={result.returncode})")
    except subprocess.TimeoutExpired:
        import logging
        log = logging.getLogger('chatmemory.cleaner')
        log.warning("Claude CLI timed out")
    except FileNotFoundError:
        import logging
        log = logging.getLogger('chatmemory.cleaner')
        log.info("Claude CLI not available — using rule-based fallback")
    except Exception as e:
        import logging
        log = logging.getLogger('chatmemory.cleaner')
        log.warning(f"Claude CLI error: {e}")

    # ── attempt 2: restore backup if CLI left bad/corrupt output ──
    if os.path.exists(graph_path):
        try:
            with open(graph_path, 'r', encoding='utf-8') as f:
                json.load(f)
        except (json.JSONDecodeError, IOError):
            # Bad file — remove so fallback can write fresh
            if os.path.exists(bak_path):
                import shutil
                shutil.copy2(bak_path, graph_path)
                os.remove(bak_path)
            elif os.path.exists(graph_path):
                os.remove(graph_path)

    # ── attempt 3: rule-based fallback (must not return False) ──
    import logging
    log = logging.getLogger('chatmemory.cleaner')
    log.info("Phase 5-NEW (Fallback): generating graph.json from candidates_v2 rules")
    try:
        # v1.4: prefer semantic analyzer over old rule-based fallback
        ok = _semantic_fallback_generate_graph(graph_path, candidates_v2_path)
        if not ok:
            ok = _fallback_generate_graph(graph_path, candidates_v2_path)
        if ok:
            if os.path.exists(bak_path):
                os.remove(bak_path)
            return "fallback"
    except Exception as e:
        log.warning(f"Rule-based fallback failed: {e}")

    # ── last resort: restore original backup (but mark as stale) ──
    if os.path.exists(bak_path):
        import shutil
        shutil.copy2(bak_path, graph_path)
        os.remove(bak_path)
        log.warning("Phase 5-NEW: all methods failed — restored previous backup (stale)")
        return "stale"
    return "fail"


def _semantic_fallback_generate_graph(graph_path: str,
                                       candidates_v2_path: str = "") -> bool:
    """v1.4: Use semantic_analyzer for high-quality graph generation.

    Extracts concepts from transcript, deduplicates by case, filters noise,
    builds relationships from thread co-occurrence.
    """
    try:
        from semantic_analyzer import semantic_analyze

        # Derive transcript path from graph_path
        transcript_path = graph_path.replace('_graph.json', '_cleaned.txt')
        # Also try without group_id suffix
        if not os.path.exists(transcript_path):
            import re as _re
            base = _re.sub(r'_[A-Za-z0-9一-鿿]+_graph\.json$', '_cleaned.txt', graph_path)
            if os.path.exists(base):
                transcript_path = base
        if not os.path.exists(transcript_path):
            transcript_path = graph_path.replace('_graph.json', '_cleaned.txt')

        # Derive candidates path
        if not candidates_v2_path or not os.path.exists(candidates_v2_path):
            candidates_v2_path = graph_path.replace('_graph.json', '_candidates_v2.json')

        graph = semantic_analyze(
            candidates_v2_path,
            transcript_path,
            platform="unknown",
            group_name="",
            source_id="semantic",
        )

        # Write
        os.makedirs(os.path.dirname(graph_path), exist_ok=True)
        tmp_path = graph_path + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(graph, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, graph_path)

        import logging
        log = logging.getLogger('chatmemory.cleaner')
        log.info(f"Phase 5-NEW (Semantic): {len(graph['entities'])} entities, "
                 f"{len(graph['relationships'])} relationships")
        return True
    except ImportError:
        return False
    except Exception:
        return False


def _fallback_generate_graph(graph_path: str,
                             candidates_v2_path: str = "") -> bool:
    """Rule-based graph.json generation from candidates_v2 when Claude is unavailable.

    Extracts entity_candidates and relation_candidates from the v2 file
    matching the graph_path, and produces a minimal but valid graph.json.

    Args:
      graph_path: Where to write the generated graph.json.
      candidates_v2_path: Explicit path to candidates_v2.json. If empty,
        derived from graph_path by name convention.
    """
    import re
    from datetime import datetime

    # Use explicit path if provided, otherwise derive from graph_path
    if not candidates_v2_path or not os.path.exists(candidates_v2_path):
        candidates_v2_path = graph_path.replace('_graph.json', '_candidates_v2.json')
        if not os.path.exists(candidates_v2_path):
            base = re.sub(r'_[A-Za-z0-9一-鿿]+_graph\.json$', '_candidates_v2.json', graph_path)
            if os.path.exists(base):
                candidates_v2_path = base

    if not os.path.exists(candidates_v2_path):
        import logging
        log = logging.getLogger('chatmemory.cleaner')
        log.warning(f"Fallback: candidates_v2 not found (tried: {candidates_v2_path})")
        return False

    try:
        with open(candidates_v2_path, 'r', encoding='utf-8') as f:
            cv2 = json.loads(f.read())
    except (json.JSONDecodeError, IOError):
        return False

    ecs = cv2.get('entity_candidates', [])
    rcs = cv2.get('relation_candidates', [])

    type_map = {
        'person': 'person', 'tool': 'tool', 'concept': 'concept',
        'decision': 'decision', 'resource': 'resource', 'link': 'resource',
        'term': 'concept', 'url': 'resource',
    }

    entities = []
    entity_ids = {}
    seen_names = set()

    for i, ec in enumerate(ecs):
        mention = ec.get('mention', f'entity_{i}')
        if not mention or not isinstance(mention, str):
            continue
        # Filter HTML/XML fragments
        if re.search(r'[<>]', mention) and len(mention) < 5:
            continue
        mention_clean = re.sub(r'<[^>]+>', '', mention).strip()
        if not mention_clean or mention_clean in seen_names:
            continue
        seen_names.add(mention_clean)

        etype = type_map.get(ec.get('candidate_type', 'concept'), 'concept')
        eid = f"fb_{i:04d}"
        entity_ids[mention] = eid
        entities.append({
            'entity_id': eid,
            'name': mention_clean,
            'type': etype,
            'aliases': ec.get('aliases', []) if isinstance(ec.get('aliases'), list) else [],
            'description': '',
            'maturity_state': 'sprout',
            'maturity': 'sprout',          # v1.2 compat
            'freshness_weight': 1.0,
            'confidence': ec.get('confidence', 0.7),
            'evidence_count': 1,
            'half_life_days': 120,
            'first_seen': datetime.now().strftime('%Y-%m-%d'),
            'last_updated': datetime.now().strftime('%Y-%m-%d'),
            'last_evidence_at': datetime.now().strftime('%Y-%m-%d'),
            'reference_count': 1,
            'source_messages': [ec.get('source_msg_idx', 0)],
            'tags': [],
            'sources': [],
        })

    relationships = []
    seen_rels = set()
    for j, rc in enumerate(rcs):
        subj = rc.get('subject_hint', '')
        obj = rc.get('object_hint', '')
        pred = rc.get('predicate_hint', 'related_to')

        # Try all mentions for partial match
        src_eid = None
        tgt_eid = None
        for mention, eid in entity_ids.items():
            if mention and subj and mention in subj:
                src_eid = eid
            if mention and obj and mention in obj:
                tgt_eid = eid

        if not src_eid or not tgt_eid or src_eid == tgt_eid:
            continue

        try:
            from relation_registry import validate_relation_type
            validate_relation_type(pred)
        except (ImportError, ValueError):
            pred = 'related_to'

        key = (src_eid, tgt_eid, pred)
        if key not in seen_rels:
            seen_rels.add(key)
            relationships.append({
                'relationship_id': f'rel_fb_{j:04d}',
                'source': src_eid,
                'target': tgt_eid,
                'type': pred,
                'state': 'normal',
                'confidence': rc.get('confidence', 0.7),
                'evidence': [{'method': rc.get('method', 'fallback'),
                              'msg_indices': rc.get('source_msg_indices', [])}],
            })

    graph = {
        'schema_version': 4,
        'generated_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'graph_type': 'per_group',
        'entities': entities,
        'relationships': relationships,
        'moc_updates': [],
        'contradiction_groups': [],
        'merge_metadata': {
            'total_sources': 1,
            'auto_merged': 0,
            'review_needed': 0,
            'total_canonical': len(entities),
        },
        'calibration': {
            'method': 'rule_fallback',
            'total_entities': len(entities),
            'total_relationships': len(relationships),
        },
    }

    try:
        os.makedirs(os.path.dirname(graph_path), exist_ok=True)
        # Write to tmp first, then atomic rename
        tmp_path = graph_path + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(graph, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, graph_path)
        return True
    except (IOError, OSError):
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# CLI entry point (for testing standalone)
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print("Usage: python graph_extractor.py <topics.json> [messages.json] [link_info.json]")
        print("  Reads Phase 4 topic clusters and writes candidates.json to stdout.")
        sys.exit(1)

    with open(sys.argv[1], 'r', encoding='utf-8') as f:
        topics = json.load(f)

    messages = []
    if len(sys.argv) > 2:
        with open(sys.argv[2], 'r', encoding='utf-8') as f:
            messages_data = json.load(f)
            # Convert string timestamps back to datetime
            for m in messages_data:
                if 'timestamp' in m and isinstance(m['timestamp'], str):
                    try:
                        m['timestamp'] = datetime.fromisoformat(m['timestamp'])
                    except ValueError:
                        pass
                messages.append(m)

    link_info = {}
    if len(sys.argv) > 3:
        with open(sys.argv[3], 'r', encoding='utf-8') as f:
            link_info = json.load(f)

    result = run_phase4_new(topics, messages, link_info)
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
