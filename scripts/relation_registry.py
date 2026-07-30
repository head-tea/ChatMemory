#!/usr/bin/env python3
"""
Relation Registry — single source of truth for all relation type metadata (v1.3).

Centralizes relation definitions: directionality, half-life, hop budgets,
priority weights, and display properties. Every module that processes
relationships imports from here.
"""

import copy

# ── Complete relation type definitions ──

_RELATIONS = {
    # === Structural relations (high priority, limited hops) ===
    "supersedes": {
        "category": "structural",
        "direction": "incoming",        # A supersedes B → B was replaced by A
        "symmetric_name": "superseded_by",
        "half_life_days": 730,          # 2 years (corrections are long-lived)
        "max_hops": 3,                  # Version chains can go deep
        "priority": 1.0,
        "contradiction_relevant": True,  # Used for contradiction detection
        "juggl_color": "#C0392B",       # Deep red
        "juggl_width": 4,
        "juggl_style": "solid",
    },
    "depends_on": {
        "category": "structural",
        "direction": "outgoing",
        "symmetric_name": "dependency_of",
        "half_life_days": 180,
        "max_hops": 3,
        "priority": 0.9,
        "contradiction_relevant": True,
        "juggl_color": "#F1C40F",       # Yellow
        "juggl_width": 2,
        "juggl_style": "solid",
    },
    "part_of": {
        "category": "structural",
        "direction": "outgoing",
        "symmetric_name": "contains",
        "half_life_days": 730,          # Composition is stable
        "max_hops": 3,
        "priority": 0.9,
        "contradiction_relevant": False,
        "juggl_color": "#8E44AD",       # Deep purple
        "juggl_width": 1,
        "juggl_style": "dotted",
    },
    "implements": {
        "category": "structural",
        "direction": "outgoing",
        "symmetric_name": "implemented_by",
        "half_life_days": 180,
        "max_hops": 2,
        "priority": 0.8,
        "contradiction_relevant": True,
        "juggl_color": "#2ECC71",       # Green
        "juggl_width": 2,
        "juggl_style": "solid",
    },
    "configured_in": {
        "category": "structural",
        "direction": "outgoing",
        "symmetric_name": "configures",
        "half_life_days": 45,           # Configs change frequently
        "max_hops": 1,
        "priority": 0.7,
        "contradiction_relevant": True,
        "juggl_color": "#3498DB",       # Light blue
        "juggl_width": 1,
        "juggl_style": "dashed",
    },
    # === Semantic relations (medium priority) ===
    "uses": {
        "category": "semantic",
        "direction": "outgoing",
        "symmetric_name": "used_by",
        "half_life_days": 120,
        "max_hops": 2,
        "priority": 0.8,
        "contradiction_relevant": True,
        "juggl_color": "#4A90D9",       # Blue
        "juggl_width": 2,
        "juggl_style": "solid",
    },
    "decides": {
        "category": "semantic",
        "direction": "outgoing",
        "symmetric_name": "decided_by",
        "half_life_days": 365,          # Decisions persist
        "max_hops": 1,
        "priority": 0.7,
        "contradiction_relevant": True,
        "juggl_color": "#E74C3C",       # Red
        "juggl_width": 3,
        "juggl_style": "solid",
    },
    "compares": {
        "category": "semantic",
        "direction": "bidirectional",    # A compares B is reversible
        "symmetric_name": "compared_by",
        "half_life_days": 120,
        "max_hops": 2,
        "priority": 0.7,
        "contradiction_relevant": False,
        "juggl_color": "#9B59B6",       # Purple
        "juggl_width": 2,
        "juggl_style": "solid",
    },
    "discovered": {
        "category": "semantic",
        "direction": "outgoing",
        "symmetric_name": "discovered_by",
        "half_life_days": 90,
        "max_hops": 1,
        "priority": 0.6,
        "contradiction_relevant": False,
        "juggl_color": "#1ABC9C",       # Teal
        "juggl_width": 2,
        "juggl_style": "solid",
    },
    "mentions": {
        "category": "semantic",
        "direction": "outgoing",
        "symmetric_name": "mentioned_by",
        "half_life_days": 30,           # Mentions age fast
        "max_hops": 1,
        "priority": 0.5,
        "contradiction_relevant": False,
        "juggl_color": "#95A5A6",       # Light gray
        "juggl_width": 1,
        "juggl_style": "dashed",
    },
    "shares": {
        "category": "semantic",
        "direction": "outgoing",
        "symmetric_name": "shared_by",
        "half_life_days": 30,
        "max_hops": 1,
        "priority": 0.4,
        "contradiction_relevant": False,
        "juggl_color": "#E67E22",       # Orange
        "juggl_width": 1,
        "juggl_style": "dotted",
    },
    # === Weak associations (low priority) ===
    "alternative_to": {
        "category": "weak",
        "direction": "bidirectional",
        "symmetric_name": "alternative_to",
        "half_life_days": 180,
        "max_hops": 2,
        "priority": 0.5,
        "contradiction_relevant": True,
        "juggl_color": "#E8913A",       # Dark orange
        "juggl_width": 2,
        "juggl_style": "dashed",
    },
    "example_of": {
        "category": "weak",
        "direction": "outgoing",
        "symmetric_name": "exemplified_by",
        "half_life_days": 180,
        "max_hops": 1,
        "priority": 0.3,
        "contradiction_relevant": False,
        "juggl_color": "#27AE60",       # Dark green
        "juggl_width": 1,
        "juggl_style": "dashed",
    },
    "has_field": {
        "category": "weak",
        "direction": "outgoing",
        "symmetric_name": "field_of",
        "half_life_days": 60,
        "max_hops": 1,
        "priority": 0.3,
        "contradiction_relevant": False,
        "juggl_color": "#BDC3C7",       # Gray
        "juggl_width": 1,
        "juggl_style": "dotted",
    },
    "related_to": {
        "category": "weak",
        "direction": "bidirectional",
        "symmetric_name": "related_to",
        "half_life_days": 90,
        "max_hops": 0,                  # Don't traverse weak links
        "priority": 0.2,
        "contradiction_relevant": False,
        "juggl_color": "#BDC3C7",
        "juggl_width": 0.5,
        "juggl_style": "dashed",
        "juggl_opacity": 0.3,
    },
}

# v1.3 new relation types
_CONTRADICTION_RELATIONS = {
    "contradicts": {
        "category": "meta",
        "direction": "bidirectional",
        "symmetric_name": "contradicted_by",
        "half_life_days": 365,
        "max_hops": 0,
        "priority": 0.9,
        "contradiction_relevant": False,
        "juggl_color": "#FF0000",
        "juggl_width": 2,
        "juggl_style": "dotted",
    },
    "contextualizes": {
        "category": "meta",
        "direction": "outgoing",
        "symmetric_name": "contextualized_by",
        "half_life_days": 365,
        "max_hops": 0,
        "priority": 0.6,
        "contradiction_relevant": False,
        "juggl_color": "#8E44AD",
        "juggl_width": 1,
        "juggl_style": "dashed",
    },
}

# Combine all relation types
ALL_RELATIONS = {**_RELATIONS, **_CONTRADICTION_RELATIONS}

# ── Public API ──

def get_relation_registry() -> dict:
    """Return a deep copy of the complete relation registry."""
    return copy.deepcopy(ALL_RELATIONS)


def validate_relation_type(rel_type: str) -> None:
    """Raise ValueError if relation type is not in the registry."""
    if rel_type not in ALL_RELATIONS:
        valid = ", ".join(sorted(ALL_RELATIONS.keys()))
        raise ValueError(f"Unknown relation type '{rel_type}'. Valid types: {valid}")


def get_max_hops(rel_type: str) -> int:
    """Return the configured max traversal hops for a relation type."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["max_hops"]


def get_half_life_days(rel_type: str) -> float:
    """Return the half-life in days for a relation type."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["half_life_days"]


def get_priority(rel_type: str) -> float:
    """Return the priority weight for a relation type."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["priority"]


def get_symmetric_name(rel_type: str) -> str:
    """Return the symmetric (reverse) name for a relation type."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["symmetric_name"]


def get_direction(rel_type: str) -> str:
    """Return the directionality: 'outgoing', 'incoming', or 'bidirectional'."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["direction"]


def get_juggl_config(rel_type: str) -> dict:
    """Return Juggl visual config for a relation type."""
    validate_relation_type(rel_type)
    rel = ALL_RELATIONS[rel_type]
    cfg = {
        "color": rel["juggl_color"],
        "width": rel["juggl_width"],
        "style": rel["juggl_style"],
    }
    if "juggl_opacity" in rel:
        cfg["opacity"] = rel["juggl_opacity"]
    return cfg


def is_contradiction_relevant(rel_type: str) -> bool:
    """Check if a relation type participates in contradiction detection."""
    validate_relation_type(rel_type)
    return ALL_RELATIONS[rel_type]["contradiction_relevant"]


def is_standard_relation(rel_type: str) -> bool:
    """Check if a relation type is a standard v1.2 type (not v1.3 meta-type)."""
    return rel_type in _RELATIONS


def get_relation_types_by_category(category: str) -> list[str]:
    """Get all relation types in a given category."""
    return sorted(
        t for t, info in ALL_RELATIONS.items()
        if info.get("category") == category
    )


def get_all_relation_types() -> list[str]:
    """Return all registered relation type names."""
    return sorted(ALL_RELATIONS.keys())


def get_all_juggl_config() -> dict:
    """Return complete Juggl edge coloring configuration."""
    edge_colors = {}
    for rel_type, info in ALL_RELATIONS.items():
        edge_colors[rel_type] = {
            "color": info["juggl_color"],
            "width": info["juggl_width"],
            "style": info["juggl_style"],
        }
        if "juggl_opacity" in info:
            edge_colors[rel_type]["opacity"] = info["juggl_opacity"]
    return {"edgeColors": edge_colors, "propertyName": "link_type"}


# ── CLI ──
if __name__ == "__main__":
    import json
    print(json.dumps({
        "registry": {
            t: {k: v for k, v in d.items() if k != "juggl_opacity"}
            for t, d in ALL_RELATIONS.items()
        },
        "juggl": get_all_juggl_config(),
    }, indent=2))
