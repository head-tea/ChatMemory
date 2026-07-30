#!/usr/bin/env python3
"""
Graph JSON Schema Validator (v1.3).

Validates graph.json against the v1.3 schema. Catches malformed Claude output,
missing required fields, invalid relation types, and schema version mismatches.
"""

import json
from pathlib import Path
from typing import Optional

from relation_registry import validate_relation_type, get_all_relation_types

# ── Schema version constants ──
SCHEMA_VERSION = 4          # Current v1.3 schema
SUPPORTED_VERSIONS = {3}    # v1.2 is also readable

VALID_ENTITY_TYPES = {"tool", "person", "concept", "decision", "resource"}
VALID_MATURITY_STATES = {"seed", "sprout", "evergreen", "archived"}
VALID_RELATIONSHIP_STATES = {"preferred", "normal", "deprecated"}


class SchemaValidationError(Exception):
    """Raised when graph.json fails schema validation."""
    pass


def validate_graph(graph: dict, strict: bool = True) -> list[str]:
    """Validate a graph dict against the v1.3 schema.

    Args:
      graph: The parsed graph.json dict.
      strict: If True, errors are raised. If False, only returned as list.

    Returns:
      List of validation error messages (empty if valid).

    Raises:
      SchemaValidationError: If strict=True and validation fails.
    """
    errors = []

    # Schema version check
    sv = graph.get("schema_version")
    if sv is None:
        errors.append("Missing 'schema_version' field")
    elif sv != SCHEMA_VERSION and sv not in SUPPORTED_VERSIONS:
        errors.append(
            f"Unsupported schema_version {sv} "
            f"(supported: {SCHEMA_VERSION}, readable: {SUPPORTED_VERSIONS})"
        )
    elif sv < SCHEMA_VERSION and strict:
        errors.append(
            f"Schema version {sv} is below current {SCHEMA_VERSION}. "
            "Consider upgrading through graph_calibrator."
        )

    # Required top-level fields
    for field in ["entities", "relationships"]:
        if field not in graph:
            errors.append(f"Missing required field '{field}'")
        elif not isinstance(graph[field], list):
            errors.append(f"'{field}' must be a list")

    # Validate entities
    if "entities" in graph:
        entity_ids = set()
        for i, entity in enumerate(graph["entities"]):
            if not isinstance(entity, dict):
                errors.append(f"entities[{i}]: must be dict, got {type(entity).__name__}")
                continue
            prefix = f"entities[{i}]"
            eid = entity.get("entity_id", "")
            if not eid:
                errors.append(f"{prefix}: missing 'entity_id'")
            elif not isinstance(eid, str):
                errors.append(f"{prefix}: 'entity_id' must be string")
            elif eid in entity_ids:
                errors.append(f"{prefix}: duplicate entity_id '{eid}'")
            else:
                entity_ids.add(eid)

            _check_str(errors, entity, "name", prefix)
            _check_str(errors, entity, "type", prefix)
            if entity.get("type") not in VALID_ENTITY_TYPES:
                errors.append(
                    f"{prefix}: invalid type '{entity.get('type')}' "
                    f"(allowed: {sorted(VALID_ENTITY_TYPES)})"
                )

            if "maturity_state" in entity:
                ms = entity["maturity_state"]
                if ms not in VALID_MATURITY_STATES:
                    errors.append(
                        f"{prefix}: invalid maturity_state '{ms}' "
                        f"(allowed: {sorted(VALID_MATURITY_STATES)})"
                    )

            # v1.2 backward compat
            if "maturity" in entity:
                legacy_m = entity["maturity"]
                if legacy_m not in VALID_MATURITY_STATES:
                    errors.append(
                        f"{prefix}: invalid maturity '{legacy_m}' "
                        f"(allowed: {sorted(VALID_MATURITY_STATES)})"
                    )

            _check_number(errors, entity, "confidence", prefix, 0.0, 1.0)
            _check_number(errors, entity, "freshness_weight", prefix, 0.0, 1.0, required=False)
            _check_str(errors, entity, "description", prefix, required=False)
            _check_str(errors, entity, "vault_directory", prefix, required=False)

    # Validate relationships
    if "relationships" in graph:
        rel_ids = set()
        for i, rel in enumerate(graph["relationships"]):
            if not isinstance(rel, dict):
                errors.append(f"relationships[{i}]: must be dict, got {type(rel).__name__}")
                continue
            prefix = f"relationships[{i}]"
            _check_str(errors, rel, "source", prefix)
            _check_str(errors, rel, "target", prefix)
            _check_str(errors, rel, "type", prefix)

            if rel.get("type"):
                try:
                    validate_relation_type(rel["type"])
                except ValueError as e:
                    errors.append(f"{prefix}: {e}")

            _check_number(errors, rel, "confidence", prefix, 0.0, 1.0)
            _check_number(errors, rel, "freshness_weight", prefix, 0.0, 1.0, required=False)

            if "state" in rel:
                if rel["state"] not in VALID_RELATIONSHIP_STATES:
                    errors.append(
                        f"{prefix}: invalid state '{rel['state']}' "
                        f"(allowed: {sorted(VALID_RELATIONSHIP_STATES)})"
                    )

            # v1.3 relationship_id (optional but recommended)
            rid = rel.get("relationship_id", "")
            if rid:
                if rid in rel_ids:
                    errors.append(f"{prefix}: duplicate relationship_id '{rid}'")
                rel_ids.add(rid)

            # Verify source/target entities exist
            if "entities" in graph and entity_ids:
                if rel.get("source") and rel["source"] not in entity_ids:
                    errors.append(f"{prefix}: source '{rel['source']}' not in entities")
                if rel.get("target") and rel["target"] not in entity_ids:
                    errors.append(f"{prefix}: target '{rel['target']}' not in entities")

    # Validate moc_updates (optional)
    if "moc_updates" in graph and isinstance(graph["moc_updates"], list):
        for i, moc in enumerate(graph["moc_updates"]):
            prefix = f"moc_updates[{i}]"
            _check_str(errors, moc, "moc_file", prefix)

    # Validate contradiction_groups (v1.3)
    if "contradiction_groups" in graph and isinstance(graph["contradiction_groups"], list):
        for i, cg in enumerate(graph["contradiction_groups"]):
            prefix = f"contradiction_groups[{i}]"
            _check_str(errors, cg, "group_id", prefix)

    if strict and errors:
        raise SchemaValidationError(
            f"Graph validation failed with {len(errors)} error(s):\n  " +
            "\n  ".join(errors)
        )

    return errors


def validate_graph_file(graph_path: Path, strict: bool = True) -> list[str]:
    """Validate a graph.json file against the v1.3 schema."""
    if not graph_path.is_file():
        return [f"File not found: {graph_path}"]

    try:
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"Invalid JSON in {graph_path}: {e}"]
    except IOError as e:
        return [f"Cannot read {graph_path}: {e}"]

    return validate_graph(graph, strict=strict)


# ── Helpers ──

def _check_str(errors, obj, field, prefix, required=True):
    val = obj.get(field)
    if required and not val:
        errors.append(f"{prefix}: missing '{field}'")
    elif val is not None and not isinstance(val, str):
        errors.append(f"{prefix}: '{field}' must be string, got {type(val).__name__}")


def _check_number(errors, obj, field, prefix, min_val=None, max_val=None, required=True):
    val = obj.get(field)
    if required and val is None:
        errors.append(f"{prefix}: missing '{field}'")
        return
    if val is not None:
        if not isinstance(val, (int, float)):
            errors.append(f"{prefix}: '{field}' must be number, got {type(val).__name__}")
        elif min_val is not None and val < min_val:
            errors.append(f"{prefix}: '{field}'={val} below minimum {min_val}")
        elif max_val is not None and val > max_val:
            errors.append(f"{prefix}: '{field}'={val} above maximum {max_val}")


# ── CLI ──
if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print(f"Usage: python schema_validator.py <graph.json> [--lenient]")
        sys.exit(1)

    path = Path(sys.argv[1])
    strict = "--lenient" not in sys.argv
    errors = validate_graph_file(path, strict=strict)
    if errors:
        print(f"Validation FAILED ({len(errors)} errors):")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)
    else:
        print(f"Validation OK: {path} conforms to schema v{SCHEMA_VERSION}")
