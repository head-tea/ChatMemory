#!/usr/bin/env python3
"""
Phase 6-NEW: Obsidian Vault Writer (ChatMemory v1.2)

Reads graph.json + candidates.json → generates Obsidian vault .md files.

Output structure:
  {vault_path}/
    _timeline/        ← daily journal entries
    tools/            ← tool entities
    people/           ← person entities
    concepts/         ← concept entities
    decisions/        ← decision records
    resources/        ← shared links/files
    _moc/             ← Map of Content index notes (auto-updated)
    _templates/       ← copied from template vault
    _attachments/     ← future extension

Incremental mode:
  - Entities with unchanged last_updated → skip
  - Changed entities → overwrite
  - New entities → create
  - Timeline → append, dedup by content hash
  - MOC → update between CHATMEMORY_AUTO markers, preserve manual edits
"""

import os
import re
import json
import shutil
import hashlib
from pathlib import Path
from datetime import datetime


# ═══════════════════════════════════════════════════════════════════════════════
# Markers for auto-generated content sections
# ═══════════════════════════════════════════════════════════════════════════════

AUTO_START = "<!-- CHATMEMORY_AUTO_START -->"
AUTO_END = "<!-- CHATMEMORY_AUTO_END -->"

# Entity type → vault subdirectory mapping
_TYPE_DIR = {
    'tool': 'tools',
    'person': 'people',
    'concept': 'concepts',
    'decision': 'decisions',
    'resource': 'resources',
}

# MOC files for each entity type
_TYPE_MOC = {
    'tool': 'Tools',
    'person': 'People',
    'concept': 'Concepts',
    'decision': 'Decisions',
    'resource': 'Resources',
}


def safe_entity_filename(name: str) -> str:
    """Make a safe filename for an entity.

    Handles: forbidden path chars, control chars, Windows reserved names
    (including CON.txt), length limits.
    """
    if not name:
        return 'unnamed'
    # Replace forbidden chars
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    # Remove control chars
    name = re.sub(r'[\x00-\x1f]', '', name)
    # Collapse whitespace
    name = re.sub(r'\s+', ' ', name).strip()
    # Strip trailing dots and spaces
    name = name.rstrip('. ')
    # Windows reserved names: check stem before first dot
    reserved = {'CON', 'PRN', 'AUX', 'NUL', 'COM1', 'COM2', 'COM3', 'COM4',
                'COM5', 'COM6', 'COM7', 'COM8', 'COM9', 'LPT1', 'LPT2',
                'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'}
    stem = name.split('.')[0]
    if stem.upper() in reserved:
        name = '_' + name
    # Truncate long names with hash suffix
    if len(name) > 80:
        h = hashlib.md5(name.encode()).hexdigest()[:8]
        name = name[:70] + '_' + h
    return name or 'unnamed'


def _sanitize_wikilink_text(name: str) -> str:
    """Sanitize text used inside [[wikilinks]] to prevent injection.

    Escapes characters that could break wikilink syntax: [[ ]] | #
    """
    if not name:
        return 'unnamed'
    name = name.replace('[[', '(').replace(']]', ')')  # Prevent embedded wikilinks
    name = name.replace('|', '/')   # | is pipeline separator in wikilinks
    name = name.replace('#', '_')   # # is heading anchor separator
    return name


def _make_vault_path(entity: dict, vault_path: Path) -> Path:
    """Determine the full file path for an entity's .md file.

    Uses vault_directory from graph.json if present (allows subdirectories
    like tools/ai-coding/claude-code), otherwise falls back to type-based dir.

    Path traversal is blocked: components like '..' or absolute paths are rejected.
    """
    vault_dir = entity.get('vault_directory', '')
    # Normalize backslashes to forward slashes for consistent handling
    vault_dir = vault_dir.replace('\\', '/') if vault_dir else ''
    # Block dangerous characters even in single-segment vault_directory
    if vault_dir and (':' in vault_dir):
        raise ValueError(f"Dangerous character in vault_directory: {vault_dir}")
    if vault_dir and '/' in vault_dir:
        parts = vault_dir.replace('\\', '/').split('/')
        # Block path traversal and drive-letter attacks
        if '..' in parts or any(p.startswith('.') and p != '.' for p in parts):
            raise ValueError(f"Path traversal rejected in vault_directory: {vault_dir}")
        if any(':' in p for p in parts):
            raise ValueError(f"Drive/colon rejected in vault_directory: {vault_dir}")
        if any(p.startswith('//') or p == '' for p in parts):
            raise ValueError(f"Empty/absolute path segment rejected in vault_directory: {vault_dir}")
        # Validate top-level dir is one of the allowed types
        top = parts[0]
        if top not in _TYPE_DIR.values():
            raise ValueError(f"Unknown vault type directory: {top} (allowed: {list(_TYPE_DIR.values())})")
        subpath = '/'.join(parts[1:]) if len(parts) > 1 else ''
        filename = safe_entity_filename(entity.get('name', entity.get('entity_id', 'unnamed')))
        full_path = vault_path / top / (subpath or '') / f"{filename}.md"
        # Final containment check: resolved path must be within vault
        try:
            resolved = str(full_path.resolve())
            vault_resolved = str(vault_path.resolve())
            # Use os.sep to prevent prefix bypass (vault vs vault_evil)
            if resolved != vault_resolved and not resolved.startswith(vault_resolved + os.sep):
                raise ValueError(f"Path escapes vault: {vault_dir}")
        except (OSError, ValueError):
            raise ValueError(f"Path resolution failed for vault_directory: {vault_dir}")
        return full_path

    # Fallback: use entity type to determine directory
    etype = entity.get('type', 'concept')
    subdir = _TYPE_DIR.get(etype, 'concepts')
    filename = safe_entity_filename(entity.get('name', entity.get('entity_id', 'unnamed')))
    return vault_path / subdir / f"{filename}.md"


def _render_frontmatter(entity: dict) -> str:
    """Render YAML frontmatter for an entity note.

    All user-controlled values are sanitized to prevent YAML injection.
    """
    def _safe(val) -> str:
        """Sanitize a string value for YAML frontmatter.
        Replaces newlines, carriage returns, and other control chars with space.
        """
        if not isinstance(val, str):
            val = str(val)
        # Collapse all whitespace (including newlines) to single spaces
        val = re.sub(r'\s+', ' ', val).strip()
        # Remove any remaining control characters
        val = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', val)
        # Escape YAML special chars that could break double-quoted strings
        val = val.replace('"', '\\"')
        return val

    eid = json.dumps(_safe(entity.get('entity_id', '')), ensure_ascii=False)
    etype = json.dumps(_safe(entity.get('type', 'concept')), ensure_ascii=False)
    maturity = json.dumps(_safe(entity.get('maturity', 'seed')), ensure_ascii=False)
    first_seen = json.dumps(_safe(entity.get('first_seen', '')), ensure_ascii=False)
    last_updated = json.dumps(_safe(entity.get('last_updated', '')), ensure_ascii=False)
    created = json.dumps(_safe(datetime.now().strftime('%Y-%m-%dT%H:%M:%S')), ensure_ascii=False)

    aliases = json.dumps(entity.get('aliases', []), ensure_ascii=False)
    tags = json.dumps(entity.get('tags', []), ensure_ascii=False)
    # Guard numeric fields: ensure they are actually numbers
    try:
        confidence = float(entity.get('confidence', 0.0))
    except (ValueError, TypeError):
        confidence = 0.0
    try:
        ref_count = int(entity.get('reference_count', 0))
    except (ValueError, TypeError):
        ref_count = 0

    # v1.3 additional fields
    maturity_state = json.dumps(_safe(entity.get('maturity_state', entity.get('maturity', 'seed'))), ensure_ascii=False)
    try:
        freshness_weight = float(entity.get('freshness_weight', 1.0))
    except (ValueError, TypeError):
        freshness_weight = 1.0
    try:
        evidence_count = int(entity.get('evidence_count', entity.get('reference_count', 0)))
    except (ValueError, TypeError):
        evidence_count = 0
    try:
        half_life_days = float(entity.get('half_life_days', 180))
    except (ValueError, TypeError):
        half_life_days = 180.0
    last_evidence_at = json.dumps(_safe(entity.get('last_evidence_at', entity.get('last_updated', ''))), ensure_ascii=False)

    return f"""---
entity_id: {eid}
type: {etype}
aliases: {aliases}
maturity_state: {maturity_state}
maturity: {maturity}
freshness_weight: {freshness_weight}
confidence: {confidence}
evidence_count: {evidence_count}
half_life_days: {half_life_days}
first_seen: {first_seen}
last_updated: {last_updated}
last_evidence_at: {last_evidence_at}
reference_count: {ref_count}
tags: {tags}
created: {created}
---"""


def _render_relationships(entity_id: str, relationships: list[dict],
                          entities: list[dict]) -> str:
    """Render the Relationships section with [[wikilinks]] + inline fields."""
    entity_map = {e['entity_id']: e for e in entities}

    def _link_path(ent: dict) -> str:
        """Get the wikilink path for an entity, using vault_directory if present."""
        vd = ent.get('vault_directory', '')
        if vd:
            vd = vd.replace('\\', '/')
            fname = safe_entity_filename(ent.get('name', ent.get('entity_id', '')))
            return f"{vd}/{fname}"
        etype = ent.get('type', 'concept')
        subdir = _TYPE_DIR.get(etype, 'concepts')
        fname = safe_entity_filename(ent.get('name', ent.get('entity_id', '')))
        return f"{subdir}/{fname}"

    def _link_text(ent: dict) -> str:
        """Get the display text for a wikilink, sanitized against injection."""
        raw = ent.get('name', ent.get('entity_id', ''))
        return _sanitize_wikilink_text(raw)

    lines = []
    for rel in relationships:
        if rel.get('source') == entity_id:
            target_id = rel.get('target', '')
            rel_type = _sanitize_wikilink_text(rel.get('type', 'related_to'))
            target = entity_map.get(target_id, {})
            target_name = _link_text(target) if target else _sanitize_wikilink_text(target_id)
            target_path = _link_path(target) if target else target_id
            lines.append(f"- {rel_type} [[{target_path}|{target_name}]]  `[link_type:: {rel_type}]`")

        elif rel.get('target') == entity_id:
            source_id = rel.get('source', '')
            rel_type = _sanitize_wikilink_text(rel.get('type', 'related_to'))
            source = entity_map.get(source_id, {})
            source_name = _link_text(source) if source else _sanitize_wikilink_text(source_id)
            source_path = _link_path(source) if source else source_id
            rev_map = {
                'uses': 'used_by', 'depends_on': 'dependency_of',
                'implements': 'implemented_by', 'configured_in': 'configures',
                'has_field': 'field_of', 'mentions': 'mentioned_by',
                'compares': 'compared_by', 'shares': 'shared_by',
                'decides': 'decided_by', 'discovered': 'discovered_by',
                'alternative_to': 'alternative_to',
                'supersedes': 'superseded_by', 'example_of': 'exemplified_by',
                'part_of': 'contains', 'related_to': 'related_to',
            }
            rev_type = rev_map.get(rel_type, f'inv_{rel_type}')
            lines.append(f"- {rev_type} [[{source_path}|{source_name}]]  `[link_type:: {rel_type}]`")

    return '\n'.join(lines) if lines else '_No relationships yet._'


def _render_source_messages(entity_id: str, entities: list[dict],
                            candidates: list[dict]) -> str:
    """Render Source Messages section with timeline links."""
    entity = next((e for e in entities if e['entity_id'] == entity_id), {})
    source_msgs = entity.get('source_messages', [])
    if not source_msgs:
        return '_No source messages._'

    lines = []
    # Try to resolve content from candidates (supports both v1 and v2 format)
    candidate_msgs = {}
    if candidates:
        # v2 format: entity_candidates at top level
        ec_list = candidates.get("entity_candidates", [])
        # v1 format: candidates inside 'candidates' key
        if not ec_list and "candidates" in candidates:
            ec_list = candidates["candidates"]
        for cand in ec_list:
            mid = cand.get("source_msg_idx", cand.get("source_msg_indices", None))
            if isinstance(mid, list):
                mid = mid[0] if mid else None
            if mid is not None and mid in source_msgs:
                hint = cand.get("mention", "") or cand.get("candidate_type", "")
                if mid not in candidate_msgs:
                    candidate_msgs[mid] = set()
                candidate_msgs[mid].add(str(hint)[:60])

    for msg_idx in source_msgs[:10]:
        hints = candidate_msgs.get(msg_idx, set())
        hint_str = f" ({', '.join(sorted(hints))})" if hints else ""
        lines.append(f"- 消息 #{msg_idx}{hint_str}  (见 transcript 原文)")

    if len(source_msgs) > 10:
        lines.append(f"- _...及其他 {len(source_msgs) - 10} 条消息_")

    return '\n'.join(lines) if lines else '_No source messages._'


def _render_knowledge_evolution(entity: dict) -> str:
    """Render the Knowledge Evolution section from version history."""
    versions = entity.get('versions', [])
    if not versions:
        return '_No version history._'

    lines = []
    for v in sorted(versions, key=lambda x: x.get('date', ''), reverse=True):
        date = v.get('date', '?')
        content = v.get('content', '')
        confidence = v.get('confidence', 0.5)
        sup = v.get('supersedes', [])
        tag = '修正' if sup else '补充' if confidence < 0.8 else '初始'
        lines.append(f"- {date} — {tag}: {content[:120]} `[version:: {v.get('id', '?')}]`")

    return '\n'.join(lines) if lines else '_No version history._'


# ═══════════════════════════════════════════════════════════════════════════════
# Entity Note Generation
# ═══════════════════════════════════════════════════════════════════════════════

def generate_entity_note(entity: dict, graph: dict, vault_path: Path,
                         candidates: dict = None) -> Path:
    """Generate a single entity .md file with YAML frontmatter + wikilinks.

    Returns the path to the generated file.
    """
    filepath = _make_vault_path(entity, vault_path)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    entities = graph.get('entities', [])
    relationships = graph.get('relationships', [])

    name = entity.get('name', entity.get('entity_id', 'Unknown'))
    description = entity.get('description', '')
    # Sanitize body values: collapse whitespace, strip newlines that would break markdown
    name = re.sub(r'\s+', ' ', str(name)).strip()
    description = re.sub(r'\s+', ' ', str(description)).strip()
    # Minimum content gating: if description is empty, build fallback
    if not description:
        desc_parts = []
        aliases = entity.get('aliases', [])
        if aliases:
            desc_parts.append(f"别名: {', '.join(aliases[:5])}")
        etype = entity.get('type', '')
        if etype:
            desc_parts.append(f"类型: {etype}")
        ref_count = entity.get('reference_count', 0)
        if ref_count:
            desc_parts.append(f"引用次数: {ref_count}")
        if desc_parts:
            description = ' | '.join(desc_parts)
        else:
            description = f"来自 ChatMemory 知识图谱的 {entity.get('type', 'concept')} 实体"

    body = f"""{_render_frontmatter(entity)}

# {name}

{description}

## Relationships
{AUTO_START}
{_render_relationships(entity['entity_id'], relationships, entities)}
{AUTO_END}

## Source Messages
{AUTO_START}
{_render_source_messages(entity['entity_id'], entities, candidates or {})}
{AUTO_END}

## Knowledge Evolution
{AUTO_START}
{_render_knowledge_evolution(entity)}
{AUTO_END}

## Related MOCs
- [[_moc/{_TYPE_MOC.get(entity.get('type', 'concept'), 'Concepts')}|{_TYPE_MOC.get(entity.get('type', 'concept'), 'Concepts')} MOC]]
- [[_moc/Home|回到首页]]

## Notes
<!-- Manual notes go here -->
"""

    # Backup before overwrite (absorbed from obsidian-vault plugin)
    _backup_file(filepath)
    filepath.write_text(body, encoding='utf-8')
    return filepath


# ═══════════════════════════════════════════════════════════════════════════════
# Timeline Entry Generation
# ═══════════════════════════════════════════════════════════════════════════════

def generate_timeline_entry(day: dict, graph: dict, vault_path: Path,
                            incremental: bool = True) -> Path:
    """Generate or append a daily timeline note.

    Incremental mode: appends new events, deduplicates by content hash.
    """
    date_str = day.get('date', '')
    # Validate date format to prevent path traversal via timeline entries
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', date_str):
        raise ValueError(f"Invalid timeline date format: {date_str!r} (expected YYYY-MM-DD)")
    filepath = vault_path / '_timeline' / f"{date_str}.md"
    filepath.parent.mkdir(parents=True, exist_ok=True)

    key_events = day.get('key_events', [])
    decisions = day.get('decisions', [])
    new_entities = day.get('new_entities', [])
    participants = day.get('participants', [])
    topic_count = day.get('topic_count', 0)
    thread_count = day.get('thread_count', 0)

    # Build new content sections
    events_section = '\n'.join(f"- {e}" for e in key_events) if key_events else '_无关键事件_'
    decisions_section = '\n'.join(f"- {d}" for d in decisions) if decisions else '_无决策记录_'

    # Entity links — respect vault_directory for path generation
    entity_links = []
    entity_map = {e['entity_id']: e for e in graph.get('entities', [])}
    for ent_name in new_entities:
        matched = False
        for eid, ent in entity_map.items():
            if ent.get('name', '') == ent_name or ent_name in ent.get('aliases', []):
                vd = ent.get('vault_directory', '')
                etype = ent.get('type', 'concept')
                subdir = vd if vd else _TYPE_DIR.get(etype, 'concepts')
                efile = safe_entity_filename(ent.get('name', eid))
                display = _sanitize_wikilink_text(ent_name)
                entity_links.append(f"[[{subdir}/{efile}|{display}]]")
                matched = True
                break
        if not matched:
            entity_links.append(_sanitize_wikilink_text(ent_name))
    entities_section = '\n'.join(f"- {el}" for el in entity_links) if entity_links else '_无新实体_'

    # Topics with entity references
    topics_section = f"- 共 {topic_count} 个话题, {thread_count} 个线程"

    if incremental and filepath.exists():
        existing = filepath.read_text(encoding='utf-8')
        modified = False

        # Dedup per section: append only truly new items to their correct section
        for section_name, section_content in [
            ('Key Events', events_section),
            ('Decisions', decisions_section),
            ('New Entities', entities_section),
        ]:
            new_lines = []
            existing_set = set()
            for line in existing.split('\n'):
                if line.startswith('- ') and len(line) > 2:
                    existing_set.add(hashlib.md5(line[:100].encode()).hexdigest())
            for line in section_content.split('\n'):
                if line.startswith('- ') and len(line) > 2:
                    h = hashlib.md5(line[:100].encode()).hexdigest()
                    if h not in existing_set:
                        new_lines.append(line)
            if new_lines:
                existing = _append_to_section(existing, section_name, new_lines)
                modified = True

        # Update counts in frontmatter
        if modified:
            existing = re.sub(
                r'^topic_count: \d+$', f'topic_count: {topic_count}',
                existing, flags=re.MULTILINE
            )
            existing = re.sub(
                r'^thread_count: \d+$', f'thread_count: {thread_count}',
                existing, flags=re.MULTILINE
            )
            # Update participants if unchanged or add new ones
            current_parts = re.findall(r'^participants: (.*)$', existing, re.MULTILINE)
            if current_parts:
                try:
                    current_ps = set(json.loads(current_parts[0]))
                except json.JSONDecodeError:
                    current_ps = set()
                new_ps = set(participants)
                if new_ps - current_ps:
                    merged = sorted(current_ps | new_ps)
                    existing = re.sub(
                        r'^participants: .*$', f'participants: {json.dumps(merged, ensure_ascii=False)}',
                        existing, flags=re.MULTILINE
                    )

            filepath.write_text(existing, encoding='utf-8')
        return filepath

    # Full generation for new file
    content = f"""---
date: {date_str}
topic_count: {topic_count}
thread_count: {thread_count}
participants: {json.dumps(participants, ensure_ascii=False)}
tags: [daily-note]
---

# {date_str}

## Key Events
{AUTO_START}
{events_section}
{AUTO_END}

## Decisions
{AUTO_START}
{decisions_section}
{AUTO_END}

## New Entities
{AUTO_START}
{entities_section}
{AUTO_END}

## Topics
{AUTO_START}
{topics_section}
{AUTO_END}
"""
    filepath.write_text(content, encoding='utf-8')
    return filepath


def _append_to_section(content: str, section_name: str, new_items: list[str]) -> str:
    """Append items to a named section, respecting AUTO markers."""
    pattern = re.compile(
        rf'(## {re.escape(section_name)}\s*\n)'
        rf'({re.escape(AUTO_START)}\s*\n)'
        rf'(.*?)'
        rf'(\s*{re.escape(AUTO_END)})',
        re.DOTALL
    )
    match = pattern.search(content)
    if not match:
        return content

    before = content[:match.start(3)]
    after = content[match.end(3):]
    existing = match.group(3).strip()
    new_content = '\n'.join(new_items)
    combined = existing + '\n' + new_content if existing else new_content

    return before + '\n' + combined + '\n' + after


# ═══════════════════════════════════════════════════════════════════════════════
# MOC Generation
# ═══════════════════════════════════════════════════════════════════════════════

def generate_moc(moc_def: dict, graph: dict, vault_path: Path) -> Path:
    """Generate or update a Map of Content note.

    Preserves manual content outside CHATMEMORY_AUTO markers.
    """
    moc_file = moc_def.get('moc_file', '')
    # Sanitize: block path traversal and enforce _moc/ directory
    moc_file = moc_file.replace('\\', '/').split('/')[-1]  # Take only the filename
    if '..' in moc_file or moc_file.startswith('.'):
        raise ValueError(f"Invalid moc_file name: {moc_file}")
    filepath = vault_path / '_moc' / moc_file
    filepath.parent.mkdir(parents=True, exist_ok=True)

    add_links = moc_def.get('add_links', [])
    add_sections = moc_def.get('add_sections', {})

    if filepath.exists():
        content = filepath.read_text(encoding='utf-8')
        # Backup before modifying
        _backup_file(filepath)
        # Find AUTO sections and update them
        new_content = _update_moc_sections(content, add_sections, add_links)
        filepath.write_text(new_content, encoding='utf-8')
    else:
        # New MOC
        name = Path(moc_file).stem
        source_folder = name.lower()
        sections_block = ''
        for sec_name, links in add_sections.items():
            sections_block += f"\n### {sec_name}\n{AUTO_START}\n"
            sections_block += '\n'.join(f"- {l}" for l in links)
            sections_block += f"\n{AUTO_END}\n"

        body = f"""---
tags: [moc]
---

# {name}

## Overview
```dataview
TABLE aliases AS "别名", maturity AS "成熟度", reference_count AS "引用数", last_updated AS "最后更新"
FROM "{source_folder}"
SORT reference_count DESC
```

## By Category
{AUTO_START}
{sections_block}
{AUTO_END}
"""
        filepath.write_text(body, encoding='utf-8')

    return filepath


def _update_moc_sections(content: str, add_sections: dict,
                         add_links: list[str]) -> str:
    """Update MOC sections, merging new content with existing."""
    # Update By Category section
    pattern = re.compile(
        rf'({re.escape(AUTO_START)}\s*\n)(.*?)(\s*{re.escape(AUTO_END)})',
        re.DOTALL
    )
    match = pattern.search(content)
    if not match:
        return content

    existing = match.group(2).strip()
    new_links_text = '\n'.join(f"- {l}" for l in add_links)
    for sec_name, links in add_sections.items():
        new_links_text += f"\n### {sec_name}\n"
        new_links_text += '\n'.join(f"- {l}" for l in links)

    combined = existing + '\n' + new_links_text if existing else new_links_text

    # Dedup links
    seen = set()
    deduped = []
    for line in (existing + '\n' + new_links_text).split('\n'):
        stripped = line.strip()
        if stripped.startswith('- [[') and stripped not in seen:
            seen.add(stripped)
            deduped.append(line)
        elif not stripped.startswith('- [['):
            deduped.append(line)

    before = content[:match.start(2)]
    after = content[match.end(2):]
    return before + '\n' + '\n'.join(deduped) + '\n' + after


# ═══════════════════════════════════════════════════════════════════════════════
# Vault Setup
# ═══════════════════════════════════════════════════════════════════════════════

def setup_vault(vault_path: Path, template_path: Path) -> None:
    """Initialize vault from template on first run.

    Copies obsidian_template/ contents to vault_path.
    Skips if vault already has .obsidian/ directory.
    """
    if not template_path.is_dir():
        raise FileNotFoundError(f"Template vault not found: {template_path}")

    obsidian_dir = vault_path / '.obsidian'
    if obsidian_dir.is_dir():
        return  # Already initialized, skip

    vault_path.mkdir(parents=True, exist_ok=True)
    _copy_tree(template_path, vault_path)
    print(f"[obsidian] Vault initialized: {vault_path}")


def _copy_tree(src: Path, dst: Path) -> None:
    """Copy directory tree, creating directories as needed."""
    for item in src.iterdir():
        if item.name == '__pycache__':
            continue
        target = dst / item.name
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            _copy_tree(item, target)
        else:
            shutil.copy2(item, target)


# ═══════════════════════════════════════════════════════════════════════════════
# Vault Stats Tracker (for incremental mode)
# ═══════════════════════════════════════════════════════════════════════════════

def _load_vault_stats(vault_path: Path) -> dict:
    """Load previous vault_stats.json for incremental comparison."""
    stats_path = vault_path / 'vault_stats.json'
    if stats_path.is_file():
        try:
            return json.loads(stats_path.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, IOError):
            pass
    return {}


def _save_vault_stats(vault_path: Path, stats: dict) -> None:
    """Save vault stats for next incremental run."""
    stats_path = vault_path / 'vault_stats.json'
    stats_path.write_text(json.dumps(stats, indent=2, ensure_ascii=False),
                          encoding='utf-8')


# ═══════════════════════════════════════════════════════════════════════════════
# Stale Entity Cleanup (v1.2 final)
# ═══════════════════════════════════════════════════════════════════════════════

def _iter_entity_note_files(vault_path: Path):
    """Iterate over all entity .md files in type directories."""
    for subdir in set(_TYPE_DIR.values()):
        root = vault_path / subdir
        if root.is_dir():
            yield from root.rglob('*.md')


def _cleanup_stale_entity_notes(vault_path: Path, current_ids: set,
                                 current_paths: set) -> list[dict]:
    """Archive entity .md files that no longer correspond to any current entity.

    Detects two cases:
      - removed_entity: entity_id in frontmatter no longer in current_ids
      - moved_or_renamed: file path no longer matches current entity path

    Files are moved to .archive/stale_entities/{timestamp}/ preserving structure.
    """
    archived = []
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    archive_root = vault_path / '.archive' / 'stale_entities' / ts

    for md_file in _iter_entity_note_files(vault_path):
        rel = md_file.relative_to(vault_path)
        rel_str = str(rel).replace('\\', '/')

        try:
            content = md_file.read_text(encoding='utf-8')
        except (IOError, UnicodeDecodeError):
            continue

        fm = _parse_frontmatter(content)
        eid = str(fm.get('entity_id', ''))
        if not eid:
            continue  # Not a ChatMemory entity note

        reason = None
        if eid not in current_ids:
            reason = 'removed_entity'
        elif rel_str not in current_paths:
            reason = 'moved_or_renamed'

        if reason:
            _backup_file(md_file)
            dst = archive_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(md_file), str(dst))
            archived.append({'path': rel_str, 'entity_id': eid, 'reason': reason})

    return archived


# ═══════════════════════════════════════════════════════════════════════════════
# Backup (absorbed from obsidian-vault plugin)
# ═══════════════════════════════════════════════════════════════════════════════

def _backup_file(filepath: Path, backup_enabled: bool = True) -> None:
    """Create a timestamped backup before overwriting a file.

    Pattern: {filename}.bak.{YYYYMMDD-HHMMSS}
    """
    if not backup_enabled or not filepath.is_file():
        return
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup_path = filepath.with_suffix(filepath.suffix + f'.bak.{ts}')
    shutil.copy2(filepath, backup_path)


# ═══════════════════════════════════════════════════════════════════════════════
# Vault Manifest (absorbed from obsidian-vault plugin)
# ═══════════════════════════════════════════════════════════════════════════════

# Directories to skip during manifest scan
_MANIFEST_SKIP_DIRS = {'.obsidian', '.claude', '.cache', '.archive',
                        '.git', '_templates', '_attachments', '__pycache__'}

# Wikilink extraction pattern
_WIKILINK_RE = re.compile(r'\[\[([^\]|#]+)(?:[|#][^\]]+)?\]\]')


def _parse_frontmatter(content: str) -> dict:
    """Extract YAML frontmatter from markdown content. Returns empty dict on failure."""
    if not content.startswith('---'):
        return {}
    parts = content.split('---', 2)
    if len(parts) < 3:
        return {}
    try:
        import yaml
        fm = yaml.safe_load(parts[1]) or {}
        # Convert date/datetime objects to strings for JSON serialization
        from datetime import date, datetime as dt
        result = {}
        for k, v in fm.items():
            if isinstance(v, (date, dt)):
                result[k] = v.strftime('%Y-%m-%d') if isinstance(v, date) and not isinstance(v, dt) else v.isoformat()
            elif isinstance(v, (list, tuple)):
                result[k] = [x.strftime('%Y-%m-%d') if isinstance(x, date) and not isinstance(x, dt)
                            else x.isoformat() if isinstance(x, dt)
                            else x for x in v]
            else:
                result[k] = v
        return result
    except Exception:
        return {}


def _extract_wikilinks(content: str) -> list[str]:
    """Extract wikilink targets from markdown, skipping code blocks/backticks."""
    cleaned = re.sub(r'`[^`]+`', '', content)
    cleaned = re.sub(r'```[\s\S]*?```', '', cleaned)
    return [m.strip() for m in _WIKILINK_RE.findall(cleaned)]


def generate_vault_manifest(vault_path: Path) -> dict:
    """Scan the vault and produce vault-manifest.json.

    Returns a dict with:
      - generated_at: ISO timestamp
      - total_files: count of .md files indexed
      - files: list of {path, type, size, mtime, frontmatter, wikilinks, wikilink_count}
      - stats: {by_type: {...}, by_maturity: {...}, orphans: [...], dead_links: [...]}
    """
    manifest = {
        'generated_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'vault_path': str(vault_path),
        'total_files': 0,
        'files': [],
        'stats': {
            'by_type': {},
            'by_maturity': {},
            'orphans': [],
            'dead_links': [],
        }
    }

    all_files = {}  # relative_path -> wikilinks set
    all_targets = set()  # all files that exist

    for md_file in sorted(vault_path.rglob('*.md')):
        rel = md_file.relative_to(vault_path)
        rel_str = str(rel).replace('\\', '/')

        # Skip excluded dirs
        parts = rel.parts
        if any(p in _MANIFEST_SKIP_DIRS for p in parts):
            continue

        try:
            content = md_file.read_text(encoding='utf-8')
        except (IOError, UnicodeDecodeError):
            continue

        fm = _parse_frontmatter(content)
        wikilinks = _extract_wikilinks(content)
        stat = md_file.stat()

        entry = {
            'path': rel_str,
            'size': stat.st_size,
            'mtime': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%dT%H:%M:%S'),
            'frontmatter': {k: fm[k] for k in ('entity_id', 'type', 'maturity', 'confidence',
                                                'aliases', 'tags', 'date') if k in fm},
            'wikilinks': wikilinks,
            'wikilink_count': len(wikilinks),
        }
        manifest['files'].append(entry)
        all_files[rel_str] = set(wikilinks)
        all_targets.add(rel_str)

        # Stats by type
        etype = fm.get('type', 'unknown')
        manifest['stats']['by_type'][etype] = manifest['stats']['by_type'].get(etype, 0) + 1

        # Stats by maturity
        mat = fm.get('maturity', 'unknown')
        manifest['stats']['by_maturity'][mat] = manifest['stats']['by_maturity'].get(mat, 0) + 1

    manifest['total_files'] = len(manifest['files'])

    # Detect orphans (files with 0 incoming links)
    all_incoming = set()
    for rel_str, links in all_files.items():
        for link in links:
            # Resolve wikilink to potential file paths
            link_clean = link.split('/')[-1]  # Take filename part
            for target in all_targets:
                if target.endswith(link_clean + '.md') or target == link + '.md' or target == link:
                    all_incoming.add(target)
                    break

    orphans = [rel for rel in all_targets
               if rel not in all_incoming
               and not rel.startswith('_timeline/')
               and not rel.startswith('_moc/')]
    manifest['stats']['orphans'] = orphans

    # Detect dead links (wikilinks pointing to non-existent files)
    # Resolve by exact path, then by basename, then by aliases
    dead_links = []
    for rel_str, links in all_files.items():
        for link in links:
            resolved = False
            # Try exact path match first
            if f"{link}.md" in all_targets or link in all_targets:
                resolved = True
            else:
                # Try basename match (loose resolution)
                link_clean = link.split('/')[-1]
                for target in all_targets:
                    target_base = target.split('/')[-1]
                    if target_base == f"{link_clean}.md" or target_base == link_clean:
                        resolved = True
                        break
            if not resolved:
                dead_links.append({'source': rel_str, 'dead_target': link})
    manifest['stats']['dead_links'] = dead_links

    # Write manifest to vault root
    manifest_path = vault_path / 'vault-manifest.json'
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False),
                             encoding='utf-8')

    return manifest


# ═══════════════════════════════════════════════════════════════════════════════
# Export Interface (for obsidian-vault plugin or user to push KG into daily vault)
# ═══════════════════════════════════════════════════════════════════════════════

def export_to_vault(source_vault: Path, target_vault: Path,
                    entity_ids: list[str] = None,
                    entity_types: list[str] = None,
                    dry_run: bool = False) -> dict:
    """Export ChatMemory KG entities from source_vault to another vault.

    Copies entity .md files to target_vault, preserving directory structure.
    Target vault's existing files are never overwritten by default
    (use obsidian-vault plugin's Write mode for that).

    Args:
      source_vault: ChatMemory KG vault path
      target_vault: Destination Obsidian vault path
      entity_ids: Optional list of entity_ids to export (None = all)
      entity_types: Optional list of types to export (e.g. ['tool', 'concept'])
      dry_run: If True, report what would be copied without actually copying

    Returns:
      {'copied': [...], 'skipped': [...], 'errors': [...]}
    """
    result = {'copied': [], 'skipped': [], 'errors': []}

    if not source_vault.is_dir():
        result['errors'].append(f'Source vault not found: {source_vault}')
        return result

    # Load manifest for efficient discovery
    manifest_path = source_vault / 'vault-manifest.json'
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            files = manifest.get('files', [])
        except (json.JSONDecodeError, IOError):
            files = []
    else:
        files = []

    if not files:
        # Fallback: scan source vault directly
        for md_file in sorted(source_vault.rglob('*.md')):
            rel = md_file.relative_to(source_vault)
            rel_str = str(rel).replace('\\', '/')
            parts = rel.parts
            if any(p in _MANIFEST_SKIP_DIRS for p in parts):
                continue
            files.append({'path': rel_str})

    for entry in files:
        rel_str = entry.get('path', '')
        fm = entry.get('frontmatter', {})
        eid = fm.get('entity_id', '')
        etype = fm.get('type', '')

        # Apply filters
        if entity_ids and eid not in entity_ids:
            continue
        if entity_types and etype not in entity_types:
            continue

        # Validate path: block traversal and absolute paths
        if '..' in rel_str or rel_str.startswith('/') or ':' in rel_str:
            result['errors'].append(f'Path traversal rejected: {rel_str}')
            continue

        src = source_vault / rel_str
        dst = target_vault / rel_str

        # Resolved path containment check
        try:
            if not str(src.resolve()).startswith(str(source_vault.resolve())):
                result['errors'].append(f'Source path escapes vault: {rel_str}')
                continue
            if not str(dst.resolve()).startswith(str(target_vault.resolve())):
                result['errors'].append(f'Target path escapes vault: {rel_str}')
                continue
        except (OSError, ValueError):
            result['errors'].append(f'Path resolution failed: {rel_str}')
            continue

        if not src.is_file():
            result['errors'].append(f'Source missing: {rel_str}')
            continue

        if dst.is_file():
            result['skipped'].append(rel_str)
            continue

        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            _backup_file(dst)
            shutil.copy2(src, dst)

        result['copied'].append(rel_str)

    # Refresh target vault manifest after export
    if not dry_run and result['copied']:
        generate_vault_manifest(target_vault)

    return result


# ═══════════════════════════════════════════════════════════════════════════════
# Main Orchestrator
# ═══════════════════════════════════════════════════════════════════════════════

def generate_vault(graph_path: Path, candidates_path: Path,
                   vault_path: Path, template_path: Path,
                   incremental: bool = True) -> dict:
    """Main orchestrator for Phase 6-NEW.

    1. Load graph.json, candidates.json
    2. If not incremental: setup_vault()
    3. For each entity: generate_entity_note()
    4. For each timeline entry: generate_timeline_entry()
    5. For each moc_update: generate_moc()
    6. Write vault_stats.json

    Returns vault_stats dict.
    """
    # Load inputs
    graph = json.loads(graph_path.read_text(encoding='utf-8'))
    candidates = {}
    if candidates_path.is_file():
        candidates = json.loads(candidates_path.read_text(encoding='utf-8'))

    entities = graph.get('entities', [])
    relationships = graph.get('relationships', [])
    moc_updates = graph.get('moc_updates', [])
    timeline_entries = candidates.get('timeline', [])

    # Setup vault if needed
    setup_vault(vault_path, template_path)

    # Load previous stats for incremental comparison
    prev_stats = _load_vault_stats(vault_path) if incremental else {}
    prev_entities = prev_stats.get('entities', {})

    stats = {
        'generated_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'entities': {},
        'counts': {
            'created': 0, 'updated': 0, 'skipped': 0,
            'timeline_entries': 0, 'moc_updates': 0,
            'stale_archived': 0,
        }
    }

    # Build current entity tracking for stale cleanup
    current_ids = {e.get('entity_id', '') for e in entities if e.get('entity_id')}
    current_paths = {
        str(_make_vault_path(e, vault_path).relative_to(vault_path)).replace('\\', '/')
        for e in entities if e.get('entity_id')
    }

    # Process entities
    for entity in entities:
        eid = entity.get('entity_id', '')
        # Compute a content hash covering all fields that affect the note output
        entity_fingerprint = hashlib.md5(
            json.dumps({
                'last_updated': entity.get('last_updated', ''),
                'name': entity.get('name', ''),
                'description': entity.get('description', ''),
                'aliases': entity.get('aliases', []),
                'maturity': entity.get('maturity', ''),
                'confidence': entity.get('confidence', 0),
                'reference_count': entity.get('reference_count', 0),
                'tags': entity.get('tags', []),
                'vault_directory': entity.get('vault_directory', ''),
                'type': entity.get('type', ''),
                'source_messages': entity.get('source_messages', []),
                'versions': entity.get('versions', []),
                # Relationship fingerprints: hash of (target_id, type) tuples
                '_rel_targets': sorted(set(
                    (r.get('target', ''), r.get('type', ''))
                    for r in relationships
                    if r.get('source') == eid
                )),
                '_rel_sources': sorted(set(
                    (r.get('source', ''), r.get('type', ''))
                    for r in relationships
                    if r.get('target') == eid
                )),
            }, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()

        if incremental and eid in prev_entities:
            if prev_entities[eid] == entity_fingerprint:
                stats['counts']['skipped'] += 1
                stats['entities'][eid] = entity_fingerprint
                continue

        filepath = generate_entity_note(entity, graph, vault_path, candidates)
        if incremental and eid in prev_entities:
            stats['counts']['updated'] += 1
        else:
            stats['counts']['created'] += 1
        stats['entities'][eid] = entity_fingerprint

    # Cleanup stale entity files (entities removed from graph or renamed)
    stale_archived = _cleanup_stale_entity_notes(vault_path, current_ids, current_paths)
    stats['counts']['stale_archived'] = len(stale_archived)
    if stale_archived:
        stats['stale_archived'] = stale_archived[:50]

    # Process timeline entries
    for day in timeline_entries:
        generate_timeline_entry(day, graph, vault_path, incremental=incremental)
        stats['counts']['timeline_entries'] += 1

    # Process MOC updates
    for moc_def in moc_updates:
        generate_moc(moc_def, graph, vault_path)
        stats['counts']['moc_updates'] += 1

    # ── Post-write: vault manifest + dead-link check (absorbed from obsidian-vault) ──
    try:
        manifest = generate_vault_manifest(vault_path)
        stats['manifest'] = {
            'total_files': manifest['total_files'],
            'by_type': manifest['stats']['by_type'],
            'by_maturity': manifest['stats']['by_maturity'],
            'orphan_count': len(manifest['stats']['orphans']),
            'dead_link_count': len(manifest['stats']['dead_links']),
        }
        if manifest['stats']['dead_links']:
            stats['manifest']['dead_link_samples'] = manifest['stats']['dead_links'][:10]
        if manifest['stats']['orphans']:
            stats['manifest']['orphan_samples'] = manifest['stats']['orphans'][:10]
    except Exception as e:
        stats['manifest'] = {'error': str(e)}

    # Save stats for next run
    _save_vault_stats(vault_path, stats)

    return stats


# ═══════════════════════════════════════════════════════════════════════════════
# CLI entry point
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    import sys
    if len(sys.argv) < 4:
        print("Usage: python obsidian_writer.py <graph.json> <candidates.json> <vault_path> [--no-incremental]")
        print("  Generates Obsidian vault .md files from graph.json + candidates.json.")
        sys.exit(1)

    graph_path = Path(sys.argv[1])
    candidates_path = Path(sys.argv[2])
    vault_path = Path(sys.argv[3])
    incremental = '--no-incremental' not in sys.argv

    from config_loader import OBSIDIAN_TEMPLATE_PATH
    template_path = OBSIDIAN_TEMPLATE_PATH

    result = generate_vault(graph_path, candidates_path, vault_path, template_path, incremental)
    print(f"\nVault generation complete:")
    print(f"  Created: {result['counts']['created']}")
    print(f"  Updated: {result['counts']['updated']}")
    print(f"  Skipped: {result['counts']['skipped']}")
    print(f"  Timeline entries: {result['counts']['timeline_entries']}")
    print(f"  MOC updates: {result['counts']['moc_updates']}")
    print(f"  Vault: {vault_path}")
