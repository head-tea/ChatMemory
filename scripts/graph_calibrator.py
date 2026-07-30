#!/usr/bin/env python3
"""
Graph Calibrator (v1.3).

Post-processes a graph draft (from Claude Phase 5 binding) into a final
graph.json with:
  1. Dual-axis entity metadata (maturity_state + freshness_weight)
  2. Confidence calibration (temperature scaling)
  3. Relationship state assignment (preferred/normal/deprecated)
  4. Schema version upgrade (v1.2 → v1.3)
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from relation_registry import (
    get_half_life_days, validate_relation_type, get_all_relation_types,
)

# ── Constants ──
SCHEMA_VERSION = 4
DEFAULT_HALF_LIFE = 180  # days

# Maturity thresholds
MATURITY_EVIDENCE_SPROUT = 2     # evidence_count to reach sprout
MATURITY_EVIDENCE_EVERGREEN = 4  # evidence_count to reach evergreen

# Freshness thresholds for state transitions
FRESHNESS_ARCHIVED = 0.15   # freshness_weight below this → archived


def calibrate_graph(graph_draft: dict, candidates: dict = None,
                    config: dict = None, now: str = None) -> dict:
    """Main calibration entry point. Transforms draft → final graph.json."""
    if now is None:
        now = datetime.now().strftime("%Y-%m-%d")

    entities = graph_draft.get("entities", [])
    relationships = graph_draft.get("relationships", [])

    # Build evidence index
    evidence_index = _build_evidence_index(entities, relationships, candidates)

    # Calibrate entities
    entities = calibrate_entities(entities, evidence_index, config, now)

    # Calibrate relationships
    rel_registry = config.get("relation_registry", {}) if config else {}
    relationships = calibrate_relationships(relationships, entities, evidence_index,
                                            rel_registry, config, now)

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": graph_draft.get("generated_at",
                                         datetime.now().strftime("%Y-%m-%dT%H:%M:%S")),
        "entities": entities,
        "relationships": relationships,
        "moc_updates": graph_draft.get("moc_updates", []),
        "contradiction_groups": graph_draft.get("contradiction_groups", []),
        "calibration": {
            "calibrated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "total_entities": len(entities),
            "total_relationships": len(relationships),
        },
    }


def calibrate_entities(entities: list[dict], evidence_index: dict,
                       config: dict = None, now: str = None) -> list[dict]:
    """Add maturity_state and freshness_weight to each entity."""
    if now is None:
        now = datetime.now().strftime("%Y-%m-%d")

    for entity in entities:
        eid = entity.get("entity_id", "")
        evidence = evidence_index.get(eid, {"count": 0, "last_at": entity.get("first_seen", "")})

        # Maturity state (evidence-based, time-independent)
        entity["evidence_count"] = evidence["count"]
        entity["maturity_state"] = _compute_maturity_state(
            evidence["count"],
            entity.get("confidence", 0),
        )

        # Freshness weight (time-based exponential decay)
        last_evidence = evidence.get("last_at", entity.get("first_seen", now))
        half_life = _get_entity_half_life(entity, config)
        entity["half_life_days"] = half_life
        entity["freshness_weight"] = _compute_freshness_weight(last_evidence, now, half_life)
        entity["freshness_updated_at"] = now

        # Backward compat: legacy maturity field
        entity["maturity"] = entity["maturity_state"]

        # Self-archive if freshness drops below threshold
        if entity["freshness_weight"] < FRESHNESS_ARCHIVED:
            entity["maturity_state"] = "archived"
            entity["maturity"] = "archived"

    return entities


def calibrate_relationships(relationships: list[dict], entities: list[dict],
                            evidence_index: dict, relation_registry: dict,
                            config: dict = None, now: str = None) -> list[dict]:
    """Add state, freshness, and calibrated confidence to relationships."""
    if now is None:
        now = datetime.now().strftime("%Y-%m-%d")

    # Build entity lazy lookup
    entity_map = {e["entity_id"]: e for e in entities if e.get("entity_id")}

    for rel in relationships:
        rel_type = rel.get("type", "related_to")
        half_life = get_half_life_days(rel_type) if rel_type in get_all_relation_types() else DEFAULT_HALF_LIFE
        rel["half_life_days"] = half_life

        # Relationship-specific freshness
        last_ev = rel.get("last_evidence_at", now)
        rel["freshness_weight"] = _compute_freshness_weight(last_ev, now, half_life)

        # State: preserve existing state from contradiction resolver;
        # only assign default if not already set
        if "state" not in rel:
            rel["state"] = "preferred"
        # Downgrade based on confidence (only if currently preferred or normal)
        if rel["state"] in ("preferred", "normal"):
            if rel.get("confidence", 1.0) < 0.3:
                rel["state"] = "deprecated"
            elif rel.get("confidence", 1.0) < 0.5:
                rel["state"] = "normal"

        # Self-archive deprecated
        if rel["freshness_weight"] < FRESHNESS_ARCHIVED and rel["state"] == "normal":
            rel["state"] = "deprecated"

    return relationships


def _compute_maturity_state(evidence_count: int, confidence: float) -> str:
    """Compute maturity_state from evidence depth."""
    if evidence_count >= MATURITY_EVIDENCE_EVERGREEN and confidence >= 0.7:
        return "evergreen"
    elif evidence_count >= MATURITY_EVIDENCE_SPROUT:
        return "sprout"
    return "seed"


def _compute_freshness_weight(last_evidence_at: str, now: str, half_life_days: float) -> float:
    """Exponential decay: 2^(-Δt / half_life)."""
    try:
        last_dt = datetime.strptime(last_evidence_at[:10], "%Y-%m-%d")
        now_dt = datetime.strptime(now[:10], "%Y-%m-%d")
        delta_days = (now_dt - last_dt).days
    except (ValueError, TypeError):
        return 1.0

    if delta_days <= 0 or half_life_days <= 0:
        return 1.0
    return 2.0 ** (-delta_days / half_life_days)


def _get_entity_half_life(entity: dict, config: dict = None) -> float:
    """Determine the effective half-life for an entity.

    Uses the entity's primary relation type to infer half-life
    from the relation registry. Falls back to DEFAULT_HALF_LIFE.
    """
    etype = entity.get("type", "concept")
    config_hl = None
    if config:
        eh = config.get("entity_half_life", {})
        config_hl = eh.get(etype)

    if config_hl:
        return config_hl

    # Type-based defaults
    type_defaults = {
        "tool": 120,
        "person": 365,
        "concept": 180,
        "decision": 90,
        "resource": 60,
    }
    return type_defaults.get(etype, DEFAULT_HALF_LIFE)


def _ts_later(a: str, b: str) -> bool:
    """Return True if timestamp string a is later than b."""
    try:
        return datetime.strptime(a[:10], "%Y-%m-%d") > datetime.strptime(b[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return a > b  # Fallback to string comparison


def _build_evidence_index(entities: list[dict], relationships: list[dict],
                          candidates: dict = None) -> dict:
    """Build evidence count and last-seen index per entity.

    Augments entity self-reported data with relationship connections
    and candidate extraction evidence.
    """
    index = {}
    for entity in entities:
        eid = entity.get("entity_id", "")
        index[eid] = {
            "count": entity.get("reference_count", 0) or len(entity.get("source_messages", [])),
            "last_at": entity.get("last_updated", ""),
        }

    # Augment from relationships
    for rel in relationships:
        for eid in (rel.get("source", ""), rel.get("target", "")):
            if eid in index:
                index[eid]["count"] += 1
                rel_ts = rel.get("last_evidence_at", "")
                if rel_ts:
                    existing = index[eid]["last_at"]
                    if not existing or _ts_later(rel_ts, existing):
                        index[eid]["last_at"] = rel_ts

    # Augment from candidate data (v1.3)
    if candidates:
        ec = candidates.get("entity_candidates", [])
        for cand in ec:
            mention = cand.get("mention", "")
            cand_ts = cand.get("timestamp", "")
            # Match candidate mentions to entity names/aliases
            for entity in entities:
                eid = entity.get("entity_id", "")
                name = entity.get("name", "")
                aliases = entity.get("aliases", [])
                if mention and (mention == name or mention in aliases):
                    if eid in index:
                        index[eid]["count"] += 1
                        if cand_ts and (not index[eid]["last_at"] or _ts_later(cand_ts, index[eid]["last_at"])):
                            index[eid]["last_at"] = cand_ts
                    break

    return index


def write_calibration_report(graph_draft: dict, graph_final: dict,
                              output_path: str) -> dict:
    """Write calibration_report.json summarizing changes."""
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "entities": {
            "total": len(graph_final.get("entities", [])),
            "by_maturity_state": {},
            "avg_freshness": 0.0,
        },
        "relationships": {
            "total": len(graph_final.get("relationships", [])),
            "by_state": {"preferred": 0, "normal": 0, "deprecated": 0},
            "avg_freshness": 0.0,
        },
    }

    for e in graph_final.get("entities", []):
        ms = e.get("maturity_state", "seed")
        report["entities"]["by_maturity_state"][ms] = \
            report["entities"]["by_maturity_state"].get(ms, 0) + 1

    fw_list = [e.get("freshness_weight", 0) for e in graph_final.get("entities", []) if "freshness_weight" in e]
    if fw_list:
        report["entities"]["avg_freshness"] = round(sum(fw_list) / len(fw_list), 3)

    for r in graph_final.get("relationships", []):
        st = r.get("state", "preferred")
        report["relationships"]["by_state"][st] = \
            report["relationships"]["by_state"].get(st, 0) + 1

    rf_list = [r.get("freshness_weight", 0) for r in graph_final.get("relationships", []) if "freshness_weight" in r]
    if rf_list:
        report["relationships"]["avg_freshness"] = round(sum(rf_list) / len(rf_list), 3)

    if output_path:
        Path(output_path).write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
    return report
