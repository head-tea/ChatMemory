#!/usr/bin/env python3
"""
3-Layer Thread Disentanglement (v1.3).

Replaces single-thread model with:
  L1: Fragment merge (reuse Phase 2 output)
  L2: Reply-link candidate scoring (rule-based, high confidence auto-accept)
  L3: Claude resolves only low-confidence ambiguous cases

Based on findings from IJCAI 2021 and ChatEO/ISPY research.
"""

import re
from datetime import datetime, timedelta
from collections import defaultdict

# ── Configuration ──
_WINDOW_SECONDS = 900          # 15 min window for reply candidates
_LOW_CONFIDENCE = 0.35         # Below this: auto-reject
_HIGH_CONFIDENCE = 0.70        # Above this: auto-accept
_MAX_CANDIDATES_PER_MSG = 5


def merge_message_fragments(messages: list[dict], max_gap_seconds: int = 120,
                            max_buffer_size: int = 3) -> list[dict]:
    """Merge same-sender short fragments before thread assignment.

    This is typically done in Phase 2. Included here for standalone use.
    """
    if not messages:
        return []
    merged = []
    buffer = []
    for msg in messages:
        if not buffer:
            buffer = [msg]
            continue
        last = buffer[-1]
        ts_diff = float('inf')  # Default: don't merge when timestamps unknown
        try:
            if isinstance(msg.get("timestamp"), datetime) and isinstance(last.get("timestamp"), datetime):
                ts_diff = (msg["timestamp"] - last["timestamp"]).total_seconds()
        except (TypeError, AttributeError):
            pass
        if (msg.get("sender") == last.get("sender")
                and ts_diff <= max_gap_seconds
                and len(buffer) < max_buffer_size):
            buffer.append(msg)
        else:
            merged.append(_join_fragments(buffer))
            buffer = [msg]
    if buffer:
        merged.append(_join_fragments(buffer))
    return merged


def generate_reply_link_candidates(messages: list[dict],
                                   window_seconds: int = _WINDOW_SECONDS,
                                   max_candidates: int = _MAX_CANDIDATES_PER_MSG) -> list[dict]:
    """Generate candidate reply links between messages.

    Returns list of ReplyLinkCandidate dicts.
    """
    candidates = []
    for i, msg in enumerate(messages):
        ts = msg.get("timestamp")
        if ts is None:
            continue
        scored = []
        for j in range(max(0, i - 20), i):
            prev = messages[j]
            prev_ts = prev.get("timestamp")
            if prev_ts is None:
                continue
            try:
                gap = (ts - prev_ts).total_seconds()
            except (TypeError, AttributeError):
                continue
            if gap > window_seconds or gap < 0:
                continue

            result = score_reply_link(i, j, msg, prev)
            if result["confidence"] > _LOW_CONFIDENCE:
                scored.append(result)

        scored.sort(key=lambda x: x["confidence"], reverse=True)
        candidates.extend(scored[:max_candidates])

    return candidates


def score_reply_link(source_idx: int, target_idx: int,
                     source_msg: dict, target_msg: dict) -> dict:
    """Score a potential reply link between two messages.

    Uses explicit indices for reliable thread construction.

    Returns dict with source_idx, target_idx, confidence, reasons, status.
    """
    score = 0.0
    reasons = []

    # Explicit @mention (strongest signal)
    content = source_msg.get("content", "") or ""
    sender = source_msg.get("sender", "")
    target_sender = target_msg.get("sender", "")
    at_pattern = re.escape(target_sender)
    if re.search(rf'@{at_pattern}', content, re.IGNORECASE):
        score = max(score, 0.95)
        reasons.append("explicit_at_mention")

    # Question-answer pattern
    if target_msg.get("is_question") and not source_msg.get("is_question"):
        score = max(score, 0.75)
        reasons.append("qa_pattern")

    # Term overlap (Jaccard bigram similarity)
    tc = target_msg.get("content", "") or ""
    sc = content or ""
    if tc and sc:
        sim = _jaccard_bigrams(tc, sc)
        if sim >= 0.20:
            score = max(score, 0.60 + sim * 0.3)
            reasons.append(f"term_overlap_{sim:.2f}")

    # Same sender continuation (within 2 min)
    gap = _gap_seconds(target_msg, source_msg)
    if sender == target_sender and gap <= 120:
        score = max(score, 0.50)
        reasons.append("same_sender")

    # Temporal proximity alone (within 5 min)
    if gap <= 300 and score < 0.40:
        score = max(score, 0.40)
        reasons.append("temporal_proximity")

    confidence = min(1.0, score)

    return {
        "source_msg_idx": source_idx,
        "source_content": sc[:80],
        "target_msg_idx": target_idx,
        "target_content": tc[:80],
        "confidence": round(confidence, 3),
        "reasons": reasons,
        "status": _classify_confidence(confidence),
    }


def select_low_confidence_links(reply_candidates: list[dict],
                                low: float = _LOW_CONFIDENCE,
                                high: float = _HIGH_CONFIDENCE) -> list[dict]:
    """Filter candidates to only those needing Claude resolution."""
    return [c for c in reply_candidates
            if low <= c.get("confidence", 0) < high
            and c.get("status") == "llm_required"]


def build_threads_from_reply_links(messages: list[dict],
                                   reply_links: list[dict]) -> list[dict]:
    """Build thread components from the final reply-link graph.

    Uses union-find on accepted links to form connected components.
    Returns [] (empty) when no threads found — caller should fallback to legacy.
    """
    # Accept only resolved links. llm_pending links are NOT auto-accepted —
    # they must be resolved by Claude first. This prevents false thread merges.
    valid_statuses = {"accepted", "llm_resolved"}
    accepted = [l for l in reply_links if l.get("status") in valid_statuses]
    if not accepted:
        return []  # Empty → caller falls back to legacy disentanglement

    parent = {i: i for i in range(len(messages))}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for link in accepted:
        a, b = link.get("target_msg_idx", -1), link.get("source_msg_idx", -1)
        if 0 <= a < len(messages) and 0 <= b < len(messages):
            union(a, b)

    groups = defaultdict(list)
    for i in range(len(messages)):
        groups[find(i)].append(i)

    threads = []
    tid = 1
    for root, indices in groups.items():
        if len(indices) < 2:
            continue  # Skip single-message threads
        indices.sort()
        # Derive thread metadata from constituent messages
        msgs_in_thread = [messages[i] for i in indices if 0 <= i < len(messages)]
        threads.append({
            "thread_id": tid,
            "topic_id": 0,  # v1.3 threads span topics
            "message_indices": indices,
            "_local_indices": indices,
            "start_time": _min_ts(msgs_in_thread),
            "end_time": _max_ts(msgs_in_thread),
            "participants": set(m.get("sender", "") for m in msgs_in_thread if m.get("sender")),
            "anchor_keywords": [],
            "question_count": sum(1 for m in msgs_in_thread if m.get("is_question")),
            "decision_count": 0,
            "summary": _summarize_messages(msgs_in_thread),
            "confidence": 0.7,
            "disentangle_method": "rule" if not any(
                l.get("status") == "llm_resolved" for l in accepted
                if l.get("source_msg_idx") in indices
            ) else "rule+llm",
            "reply_links": [l for l in accepted if l.get("source_msg_idx") in indices],
            "_mention_set": set(),
            "_coref_chains": [],
            "_name_variants": {},
        })
        tid += 1

    return threads


def _min_ts(msgs: list[dict]):
    """Get minimum timestamp from message list."""
    tss = [m.get("timestamp") for m in msgs if m.get("timestamp")]
    return min(tss) if tss else None

def _max_ts(msgs: list[dict]):
    """Get maximum timestamp from message list."""
    tss = [m.get("timestamp") for m in msgs if m.get("timestamp")]
    return max(tss) if tss else None

def _summarize_messages(msgs: list[dict]) -> str:
    """Generate a brief summary from message contents."""
    contents = []
    for m in msgs[:5]:
        c = m.get("content", "") or m.get("raw_content", "")
        if c:
            contents.append(c[:80])
    return " | ".join(contents) if contents else ""


# ── Helpers ──

def _jaccard_bigrams(text_a: str, text_b: str) -> float:
    def bigrams(s):
        return set(s[i:i + 2] for i in range(len(s) - 1))
    a, b = bigrams(text_a), bigrams(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _gap_seconds(msg_a: dict, msg_b: dict) -> float:
    try:
        return abs((msg_a.get("timestamp", datetime.min) -
                     msg_b.get("timestamp", datetime.min)).total_seconds())
    except (TypeError, AttributeError):
        return float("inf")


def _classify_confidence(conf: float) -> str:
    if conf >= _HIGH_CONFIDENCE:
        return "accepted"
    elif conf < _LOW_CONFIDENCE:
        return "rejected"
    return "llm_required"


def _join_fragments(buffer: list[dict]) -> dict:
    if len(buffer) == 1:
        return buffer[0]
    merged = dict(buffer[0])
    merged["content"] = " ".join(m.get("content", "") for m in buffer)
    merged["raw_content"] = "\n".join(m.get("raw_content", "") for m in buffer)
    merged["_merged_from"] = len(buffer)
    merged["_merged_parts"] = [m.get("content", "")[:50] for m in buffer]
    return merged
