#!/usr/bin/env python3
"""
Phase 5 Stage 1: Candidate Generation (v1.3).

High-recall, low-precision candidate extraction before Claude binding.
Separated from Claude's semantic judgment for cost efficiency.
"""

import re
from datetime import datetime


def _clean_candidate_text(text: str) -> str:
    """Strip HTML/XML fragments from candidate text."""
    if not text:
        return ""
    # Remove XML/HTML tags and CDATA sections
    text = re.sub(r'<![^>]+>', '', text)
    text = re.sub(r'<[^>]+>', '', text)
    # Remove XML entities and common noise
    text = re.sub(r'&[a-z]+;', '', text)
    text = re.sub(r'<\?xml[^>]*\?>', '', text)
    return text.strip()


def generate_kg_candidates(threads: list[dict], messages: list[dict],
                           link_info: dict, config: dict = None) -> dict:
    """Main candidate generation entry point.

    Returns candidates.json schema v2 with threads, entity_candidates,
    relation_candidates, and timeline.
    """
    entity_candidates = []
    for thread in threads:
        candidates = extract_entity_mentions(thread, messages)
        entity_candidates.extend(candidates)

    relation_candidates = []
    for thread in threads:
        rels = extract_relation_candidates(thread, messages,
                                           config.get("relationship_types", []) if config else [])
        relation_candidates.extend(rels)

    return {
        "schema_version": 2,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "threads": threads,
        "entity_candidates": entity_candidates,
        "relation_candidates": relation_candidates,
        "stats": {
            "total_entity_candidates": len(entity_candidates),
            "total_relation_candidates": len(relation_candidates),
        }
    }


def extract_entity_mentions(thread: dict, messages: list[dict]) -> list[dict]:
    """Extract entity mention candidates from a thread.

    Returns list of mention dicts with candidate surface forms.
    """
    indices = thread.get("message_indices", [])
    candidates = []

    for idx in indices:
        if not isinstance(idx, int) or not (0 <= idx < len(messages)):
            continue
        msg = messages[idx]
        content = msg.get("content", "") or msg.get("raw_content", "")
        if not content:
            continue

        sender = msg.get("sender", "")

        # Candidate 1: sender as person entity (filter HTML/XML fragments)
        if sender and not re.search(r'[<>]', sender):
            candidates.append({
                "mention": _clean_candidate_text(sender),
                "candidate_type": "person",
                "source_msg_idx": idx,
                "confidence": 0.95,
                "method": "sender_name",
            })

        # Candidate 2: technical keywords
        # v1.4: allowlist for common AI/tech terms missed by CamelCase regex
        TECH_ALLOWLIST = {
            'agent', 'claude', 'copilot', 'cursor', 'codex', 'chatgpt',
            'deepseek', 'gpt', 'llm', 'rag', 'gnn', 'cnn', 'rnn', 'lstm',
            'transformer', 'embedding', 'baseline', 'leaderboard',
            'docker', 'python', 'pytorch', 'tensorflow', 'keras',
            'api', 'sdk', 'cli', 'mcp', 'lora', 'qlora', 'rlhf', 'sft',
            'notebooklm', 'obsidian', 'weflow', 'github', 'git',
        }
        # CamelCase or 3+ uppercase
        tech_terms = re.findall(r'\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b|\b[A-Z]{3,}\b', content)
        # Also scan for allowlist terms (case-insensitive) in content
        content_lower = content.lower()
        for term in TECH_ALLOWLIST:
            if term in content_lower and term not in {t.lower() for t in tech_terms}:
                tech_terms.append(term)
        for term in tech_terms[:5]:
            clean = _clean_candidate_text(term)
            if clean:
                candidates.append({
                    "mention": clean,
                    "candidate_type": "concept",
                    "source_msg_idx": idx,
                    "confidence": 0.6,
                    "method": "tech_term_pattern",
                })

        # Candidate 3: quoted strings (often tool/function names)
        quoted = re.findall(r'`([^`]+)`|"([^"]+)"|\'([^\']+)\'', content)
        for match_groups in quoted[:3]:
            quoted_str = next((g for g in match_groups if g), "")
            clean = _clean_candidate_text(quoted_str)
            if clean and len(clean) > 1:
                candidates.append({
                    "mention": clean,
                    "candidate_type": "tool",
                    "source_msg_idx": idx,
                    "confidence": 0.7,
                    "method": "quoted_term",
                })

        # Candidate 4: @mentions
        at_mentions = re.findall(r'@([\w一-鿿-]{1,30})', content)
        for mention in at_mentions[:5]:
            clean = _clean_candidate_text(mention)
            if clean:
                candidates.append({
                    "mention": clean,
                    "candidate_type": "person",
                    "source_msg_idx": idx,
                    "confidence": 0.9,
                    "method": "at_mention",
                })

    return candidates


def extract_relation_candidates(thread: dict, messages: list[dict],
                                relation_types: list[str] = None) -> list[dict]:
    """Extract relation candidates between entities in a thread.

    Uses Q&A patterns, temporal adjacency, and keyword triggers.
    """
    indices = thread.get("message_indices", [])
    if len(indices) < 2:
        return []

    # v1.3: normalize all indices (same validation as extract_entity_mentions)
    valid_indices = []
    for idx in indices:
        if isinstance(idx, int) and 0 <= idx < len(messages):
            valid_indices.append(idx)
    if len(valid_indices) < 2:
        return []

    candidates = []
    for i in range(len(valid_indices) - 1):
        msg_a = messages[valid_indices[i]]
        msg_b = messages[valid_indices[i + 1]]

        q_count = (1 if msg_a.get("is_question") else 0) + (1 if msg_b.get("is_question") else 0)
        subj_a = _clean_candidate_text(msg_a.get("content", ""))[:80]
        subj_b = _clean_candidate_text(msg_b.get("content", ""))[:80]
        if q_count >= 1:
            candidates.append({
                "subject_hint": subj_a,
                "object_hint": subj_b,
                "predicate_hint": "mentions",
                "source_msg_indices": [valid_indices[i], valid_indices[i + 1]],
                "confidence": 0.7 if msg_a.get("is_question") else 0.5,
                "method": "qa_adjacency",
            })

        # Same sender continuation
        if msg_a.get("sender") == msg_b.get("sender"):
            candidates.append({
                "subject_hint": subj_a,
                "object_hint": subj_b,
                "predicate_hint": "related_to",
                "source_msg_indices": [valid_indices[i], valid_indices[i + 1]],
                "confidence": 0.4,
                "method": "same_sender_adjacency",
            })

    return candidates


def build_candidate_batches(candidates: dict, max_per_batch: int = 50) -> list[dict]:
    """Split entity_candidates and relation_candidates into Claude-sized batches."""
    if max_per_batch < 1:
        max_per_batch = 50
    batches = []
    ec = candidates.get("entity_candidates", [])
    rc = candidates.get("relation_candidates", [])

    for i in range(0, len(ec), max_per_batch):
        batches.append({
            "batch_id": f"EC_{i // max_per_batch:03d}",
            "type": "entity",
            "candidates": ec[i:i + max_per_batch],
        })
    for i in range(0, len(rc), max_per_batch):
        batches.append({
            "batch_id": f"RC_{i // max_per_batch:03d}",
            "type": "relation",
            "candidates": rc[i:i + max_per_batch],
        })
    return batches
