#!/usr/bin/env python3
"""Edit KiCad schematic symbol properties — add or update BOM fields.

Reads a .kicad_sch file, applies property updates to symbols identified by
reference designator, and writes the modified file back.

Updates are provided as JSON, either from a file or stdin.

Usage:
    # Apply updates from a JSON file
    python3 edit_properties.py path/to/schematic.kicad_sch --updates updates.json

    # Pipe updates from stdin
    echo '{"R1": {"MPN": "RC0805FR-0710KL"}}' | python3 edit_properties.py schematic.kicad_sch

    # Create a backup before writing
    python3 edit_properties.py schematic.kicad_sch --updates updates.json --backup

    # Dry run — show what would change without writing
    python3 edit_properties.py schematic.kicad_sch --updates updates.json --dry-run

Update JSON format:
    {
        "R1": {
            "MPN": "RC0805FR-0710KL",
            "Manufacturer": "Yageo",
            "DigiKey": "311-10.0KCRCT-ND"
        },
        "C1": {
            "MPN": "GRM155R71C104KA88D",
            "Datasheet": "https://example.com/datasheet.pdf"
        }
    }

Each key is a reference designator. The value is a dict of property name -> value.
Properties that already exist are updated; new properties are added (hidden).
To clear a property value, set it to an empty string "".

A reference that names different parts in the sheet file (several unannotated "U?", or a name
left over from an earlier annotation) is refused: nothing is written for it, and the message
names the parts.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _core_path  # noqa: F401, E402
from kicad_core.fields import MANDATORY_STRIP, claim_mandatory_names
from kicad_core.fileio import json_load, json_loads
from kicad_core.sexp import unescape_quoted
from kicad_sexp import (atomic_write_text, block_references, direct_value, escape_kicad_string,
                        find_matching_paren, iter_placed_symbol_blocks, kicad_lock_path,
                        read_sheet_text, reference_property, resolve_project, sch_file_version,
                        symbol_instances_of)

# The head of one (property "name" "value" ...) entry
_PROPERTY_HEAD = re.compile(
    r'\(property\s+(?:private\s+)?"(?P<name>(?:[^"\\]|\\.)*)"\s+"(?P<value>(?:[^"\\]|\\.)*)"')

# KiCad's mandatory fields match in any case, the first entry winning (kicad_core.fields)
_MANDATORY_FIELDS = {"value": "Value", "footprint": "Footprint", "datasheet": "Datasheet",
                     "description": "Description"}

# First schematic format whose effects block takes "(hide yes)"; KiCad 6/7 only accept bare "hide".
_HIDE_YES_MIN_VERSION = 20231120


# ---------------------------------------------------------------------------
# Symbol finder
# ---------------------------------------------------------------------------

def find_placed_symbols(text: str) -> list[tuple[int, int, str]]:
    """Find all placed symbol blocks and their positions in the text.

    Returns list of (start_pos, end_pos, reference) tuples.
    """
    symbols = []

    for sym_start, sym_end, block in iter_placed_symbol_blocks(text):
        symbols.append((sym_start, sym_end, reference_property(block) or ""))

    return symbols


def shown_symbols(text: str, project_name: str | None = None) -> list[tuple[int, int, str, list[str]]]:
    """(start, end, file reference, references KiCad shows) of each placed symbol."""
    return [(start, end, ref, block_references(text[start:end + 1], project_name))
            for start, end, ref in find_placed_symbols(text)]


def symbols_behind(symbols: list, reference: str) -> list:
    """The entries of shown_symbols that *reference* names: by the reference KiCad shows (an
    instance reference), else by a file Reference that is stale or "R?"."""
    return [s for s in symbols if reference in s[3]] or [s for s in symbols if s[2] == reference]


def different_parts(text: str, symbols: list, reference: str,
                    project_name: str | None = None) -> list[str]:
    """The parts, as "Value (lib_id)", that *symbols* (what *reference* names) stand for when
    they are not one part; [] when they are.

    They are different parts when their Values differ, or when one unit number is placed from
    different library symbols.  Units of one part may come from different ones (74HC04 and
    74LS04 gates under one Value), but not under an unannotated name ("U?"), where unit numbers
    prove nothing."""
    if len(symbols) < 2:
        return []
    parts: dict[tuple[str, str], None] = {}
    drawn: dict[str, set[str]] = {}    # unit number -> library symbols
    for start, end, _ref, _shown in symbols:
        block = text[start:end + 1]
        found = find_property_in_block(text, start, end, "Value")
        head = _PROPERTY_HEAD.match(text, found[0]) if found else None
        # as KiCad reads a Value: ends stripped, "~" empty; "10m" and "10M" differ
        value = unescape_quoted(head["value"]).strip(MANDATORY_STRIP) if head else ""
        lib_id = unescape_quoted(direct_value(block, "lib_id") or "")
        parts[("" if value == "~" else value, lib_id)] = None
        named = [i for i in symbol_instances_of(block) if i["reference"] == reference and i["unit"]]
        mine = [i for i in named if i["project"] == project_name] or named
        for unit in {str(i["unit"]) for i in mine} or {direct_value(block, "unit") or "1"}:
            drawn.setdefault(unit, set()).add(lib_id)
    if reference.endswith("?"):
        drawn = {"any": {lib_id for _value, lib_id in parts}}
    if len({value for value, _lib_id in parts}) == 1 and all(len(ids) == 1 for ids in drawn.values()):
        return []
    return [f"{value or 'no Value'} ({lib_id})" for value, lib_id in parts]


def different_parts_message(reference: str, parts: list[str]) -> str:
    return (f"the sheet file holds different parts under {reference}: {', '.join(parts)}; nothing "
            f"written for it. KiCad may not show the name on all of them, as an earlier annotation "
            f"can leave it in the file: then set the field in KiCad. If it does, give each part its "
            f"own reference, or the units of one part one Value")


# ---------------------------------------------------------------------------
# Property editor
# ---------------------------------------------------------------------------

def symbol_properties(text: str, sym_start: int, sym_end: int) -> list[tuple[str, str, int]]:
    """(name in the file, name KiCad gives it, position) of each property of a symbol block,
    in file order (kicad_core.fields.claim_mandatory_names)."""
    heads = list(_PROPERTY_HEAD.finditer(text, sym_start, sym_end + 1))
    written = [unescape_quoted(head["name"]) for head in heads]
    shown = [name for name, _ in claim_mandatory_names((name, "") for name in written)]
    return [(w, s, head.start()) for w, s, head in zip(written, shown, heads)]


def kicad_field_name(text: str, sym_start: int, sym_end: int, prop_name: str) -> str:
    """The name KiCad gives the field an update calls *prop_name*: Value, Footprint, Datasheet
    and Description match in any case.  A property that lost its name to an earlier one
    ("reference" after "Reference") is also found by the name the file uses."""
    name = _MANDATORY_FIELDS.get(prop_name.casefold(), prop_name)
    props = symbol_properties(text, sym_start, sym_end)
    if any(shown == name for _w, shown, _pos in props):
        return name
    return next((shown for written, shown, _pos in props
                 if written == name and shown != "Reference"), name)


def find_property_in_block(text: str, sym_start: int, sym_end: int, prop_name: str) -> tuple[int, int] | None:
    """Find the property entry within a symbol block that KiCad names *prop_name*, the first
    of several.

    Returns (start, end) positions of the entire (property ...) block, or None.
    """
    for _written, shown, prop_start in symbol_properties(text, sym_start, sym_end):
        if shown == prop_name:
            return (prop_start, find_matching_paren(text, prop_start))
    return None


def find_last_property_end(text: str, sym_start: int, sym_end: int) -> int:
    """Find the end position of the last property block in a symbol.

    Returns the position right after the closing paren of the last property.
    """
    block = text[sym_start:sym_end + 1]
    last_prop_end = sym_start  # fallback

    for match in re.finditer(r'\(property\s+(?:private\s+)?"', block):
        prop_start = sym_start + match.start()
        prop_end = find_matching_paren(text, prop_start)
        if prop_end > last_prop_end:
            last_prop_end = prop_end

    return last_prop_end


def detect_indentation(text: str, sym_start: int, sym_end: int) -> str:
    """Detect the indentation used for properties in this symbol."""
    block = text[sym_start:sym_end + 1]
    match = re.search(r'\n(\s+)\(property\s+(?:private\s+)?"', block)
    if match:
        return match.group(1)
    return "\t\t"  # default to 2 tabs


def build_new_property(
    prop_name: str,
    prop_value: str,
    indent: str,
    file_version: int | None = None,
) -> str:
    """Build a new (property ...) block for insertion.

    Bare `hide` loads in every KiCad generation, so it is also the form for an unknown version.
    """
    hide = ("(hide yes)" if file_version is not None and file_version >= _HIDE_YES_MIN_VERSION
            else "hide")
    escaped_value = escape_kicad_string(prop_value)
    prop_name = escape_kicad_string(prop_name)
    inner = indent + "\t"
    return (
        f'\n{indent}(property "{prop_name}" "{escaped_value}" (at 0 0 0)\n'
        f'{inner}(effects\n'
        f'{inner}\t(font\n'
        f'{inner}\t\t(size 1.27 1.27)\n'
        f'{inner}\t)\n'
        f'{inner}\t{hide}\n'
        f'{inner})\n'
        f'{indent})'
    )


def update_property_value(
    text: str,
    prop_start: int,
    prop_end: int,
    new_value: str,
) -> str:
    """Replace the value of an existing property, preserving all formatting."""
    old_block = text[prop_start:prop_end + 1]
    escaped_value = escape_kicad_string(new_value)

    # Replace just the value string after the property's name, as the file spells it
    head = _PROPERTY_HEAD.match(old_block)
    if head is None:
        return text
    new_block = old_block[:head.start("value")] + escaped_value + old_block[head.end("value"):]

    return text[:prop_start] + new_block + text[prop_end + 1:]


# ---------------------------------------------------------------------------
# Main edit logic
# ---------------------------------------------------------------------------

def apply_updates(
    text: str,
    updates: dict[str, dict[str, str]],
    dry_run: bool = False,
    project_name: str | None = None,
) -> tuple[str, list[dict]]:
    """Apply property updates to schematic text.

    Args:
        text: Full .kicad_sch file contents
        updates: {reference: {prop_name: value, ...}, ...}
        dry_run: If True, compute changes but don't modify text
        project_name: Project whose instance references name the parts (default: any)

    Returns:
        (modified_text, change_log)
    """
    change_log = []
    symbols = shown_symbols(text, project_name)

    targets = {}  # (start, end) -> {"keys": [...], "props": {name: [(key, value)]}, "refs": [...]}
    for key, props in updates.items():
        hits = symbols_behind(symbols, key)
        if not hits:
            change_log.append({
                "reference": key,
                "action": "error",
                "message": f"Reference '{key}' not found in schematic",
            })
            continue
        parts = different_parts(text, hits, key, project_name)
        if parts:
            change_log.append({
                "reference": key,
                "action": "error",
                "message": different_parts_message(key, parts),
            })
            continue
        for start, end, _ref, shown in hits:
            t = targets.setdefault((start, end), {"keys": [], "props": {}, "refs": shown})
            t["keys"].append(key)
            for prop_name, new_value in props.items():
                # "datasheet" and "Datasheet" are one field: one edit, or one conflict
                prop_name = kicad_field_name(text, start, end, prop_name)
                t["props"].setdefault(prop_name, []).append((key, new_value))

    text, edits = write_targets(text, targets, dry_run)
    return text, change_log + edits


def write_targets(text: str, targets: dict, dry_run: bool = False) -> tuple[str, list[dict]]:
    """Write the properties of *targets*, {(start, end) of a placed symbol: {"keys": [reference],
    "props": {name: [(reference, value)]}, "refs": [references KiCad shows]}}.

    Returns (modified_text, change_log)."""
    file_version = sch_file_version(text)
    change_log = []

    # Apply updates in reverse file order so positions don't shift
    # for changes we haven't made yet
    all_edits = []  # (position, reference, prop_name, action, old_value, new_value)

    reported = set()  # conflicting (keys, property) already named in an error
    for (sym_start, sym_end), t in targets.items():
        if len(t["refs"]) > 1:
            for key in t["keys"]:
                change_log.append({
                    "reference": key,
                    "action": "warning",
                    "message": f"{key} is one symbol on a repeated sheet; the edit applies to "
                               f"every instance: {', '.join(t['refs'])}",
                })
        indent = detect_indentation(text, sym_start, sym_end)

        for prop_name, wanted in t["props"].items():
            ref, new_value = wanted[0]
            if len({v for _k, v in wanted}) > 1:
                conflict = (frozenset(k for k, _v in wanted), prop_name)
                if conflict in reported:
                    continue
                reported.add(conflict)
                change_log.append({
                    "reference": ref,
                    "property": prop_name,
                    "action": "error",
                    "message": f"{' and '.join(dict.fromkeys(k for k, _v in wanted))} are one "
                               f"symbol with different {prop_name} values; not written",
                })
                continue
            existing = find_property_in_block(text, sym_start, sym_end, prop_name)

            if existing:
                prop_start, prop_end = existing
                # Extract current value
                old_block = text[prop_start:prop_end + 1]
                old_match = _PROPERTY_HEAD.match(old_block)
                old_value = unescape_quoted(old_match["value"]) if old_match else ""

                if old_value == new_value:
                    change_log.append({
                        "reference": ref,
                        "property": prop_name,
                        "action": "unchanged",
                        "value": new_value,
                    })
                    continue

                all_edits.append({
                    "type": "update",
                    "position": prop_start,
                    "sym_start": sym_start,
                    "sym_end": sym_end,
                    "prop_start": prop_start,
                    "prop_end": prop_end,
                    "prop_name": prop_name,
                    "old_value": old_value,
                    "new_value": new_value,
                    "reference": ref,
                })
            else:
                # New property — insert after last existing property
                insert_pos = find_last_property_end(text, sym_start, sym_end)
                all_edits.append({
                    "type": "insert",
                    "position": insert_pos,
                    "insert_after": insert_pos,
                    "prop_name": prop_name,
                    "new_value": new_value,
                    "reference": ref,
                    "indent": indent,
                })

    if dry_run:
        for edit in all_edits:
            change_log.append({
                "reference": edit["reference"],
                "property": edit["prop_name"],
                "action": "would_" + edit["type"],
                "old_value": edit.get("old_value", "(new)"),
                "new_value": edit["new_value"],
            })
        return text, change_log

    # Apply edits in reverse position order so earlier edits don't
    # invalidate later positions. For multiple inserts in the same symbol,
    # they all share the same insert_after position (end of last property),
    # so reverse order stacks them correctly. Updates within the same symbol
    # are safe because each update preserves the block length of other
    # properties. Mixing updates + inserts in the same symbol works because
    # inserts go after all properties (higher position) and are applied first.
    all_edits.sort(key=lambda e: e["position"], reverse=True)

    for edit in all_edits:
        if edit["type"] == "update":
            text = update_property_value(
                text,
                edit["prop_start"],
                edit["prop_end"],
                edit["new_value"],
            )
            change_log.append({
                "reference": edit["reference"],
                "property": edit["prop_name"],
                "action": "updated",
                "old_value": edit["old_value"],
                "new_value": edit["new_value"],
            })
        elif edit["type"] == "insert":
            new_prop = build_new_property(
                edit["prop_name"],
                edit["new_value"],
                edit["indent"],
                file_version,
            )
            if "\r\n" in text:
                new_prop = new_prop.replace("\n", "\r\n")
            pos = edit["insert_after"] + 1
            text = text[:pos] + new_prop + text[pos:]
            change_log.append({
                "reference": edit["reference"],
                "property": edit["prop_name"],
                "action": "added",
                "new_value": edit["new_value"],
            })

    return text, change_log


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Edit KiCad schematic symbol properties"
    )
    parser.add_argument("schematic", type=Path, help="Path to .kicad_sch file (KiCad 5 .sch is rejected)")
    parser.add_argument(
        "--updates", type=Path,
        help="Path to JSON file with updates (or pipe via stdin)",
    )
    parser.add_argument(
        "--backup", action="store_true",
        help="Create a .bak backup file before writing changes",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would change without writing",
    )
    args = parser.parse_args()

    if not args.schematic.exists():
        print(f"Error: {args.schematic} not found", file=sys.stderr)
        sys.exit(1)
    if args.schematic.suffix.lower() == ".sch":
        print("Error: KiCad 5 .sch files are read only; edit properties in a .kicad_sch file",
              file=sys.stderr)
        sys.exit(1)

    # Check for KiCad lock file — indicates schematic is open in KiCad
    lock_path = kicad_lock_path(args.schematic)
    if lock_path.exists() and not args.dry_run:
        print(
            f"WARNING: KiCad lock file detected ({lock_path.name}).\n"
            f"The schematic appears to be open in KiCad. Changes will be\n"
            f"written to disk, but KiCad won't see them until you close and\n"
            f"reopen the schematic (File > Open Recent). If you save from\n"
            f"KiCad without reopening first, KiCad will overwrite these changes.",
            file=sys.stderr,
        )

    # Read updates
    try:
        if args.updates:
            updates = json_loads(args.updates.read_text(encoding="utf-8"))
        elif not sys.stdin.isatty():
            updates = json_load(sys.stdin)
        else:
            print("Error: provide updates via --updates file or stdin", file=sys.stderr)
            sys.exit(1)
    except ValueError as e:
        print(f"Error: updates are not valid JSON: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(updates, dict):
        print("Error: updates must be a JSON object {reference: {prop: value}}", file=sys.stderr)
        sys.exit(1)

    # Read schematic
    text = read_sheet_text(args.schematic)

    project, projects = resolve_project(args.schematic, text)
    if project is None and len(projects) > 1:
        print(f"Error: {args.schematic.name} holds instances of several projects "
              f"({', '.join(projects)}) and none has a .kicad_pro above it; nothing written. "
              f"Run this on the project's root schematic.", file=sys.stderr)
        sys.exit(1)

    # Apply updates
    modified_text, change_log = apply_updates(text, updates, dry_run=args.dry_run,
                                              project_name=project)

    # Report changes
    actions = {}
    for entry in change_log:
        action = entry["action"]
        actions[action] = actions.get(action, 0) + 1
        if action == "error":
            print(f"  ERROR: {entry['message']}", file=sys.stderr)
        elif action == "warning":
            print(f"  WARNING: {entry['message']}", file=sys.stderr)
        elif action in ("updated", "would_update"):
            print(
                f"  {entry['reference']}.{entry['property']}: "
                f"'{entry['old_value']}' -> '{entry['new_value']}'",
                file=sys.stderr,
            )
        elif action in ("added", "would_insert"):
            print(
                f"  {entry['reference']}.{entry['property']}: "
                f"(new) = '{entry['new_value']}'",
                file=sys.stderr,
            )

    total_changes = actions.get("updated", 0) + actions.get("added", 0)
    total_would = actions.get("would_update", 0) + actions.get("would_insert", 0)

    if args.dry_run:
        print(f"\nDry run: {total_would} changes would be made.", file=sys.stderr)
        # Output the change log as JSON for programmatic use
        json.dump(change_log, sys.stdout, indent=2)
        print()
        return

    if total_changes == 0:
        print("Nothing written." if "error" in actions else "No changes needed.", file=sys.stderr)
        return

    # Create backup if requested
    if args.backup:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = args.schematic.with_suffix(f".{timestamp}.bak")
        shutil.copy2(args.schematic, backup_path)
        print(f"Backup: {backup_path}", file=sys.stderr)

    # Write modified file
    atomic_write_text(args.schematic, modified_text, newline="")
    print(
        f"\nDone: {total_changes} properties changed "
        f"({actions.get('updated', 0)} updated, {actions.get('added', 0)} added).",
        file=sys.stderr,
    )


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on a cp1252 pipe (Windows)
        if hasattr(_stream, "reconfigure"):
            _kw = {"newline": "\n"}
            if (getattr(_stream, "encoding", "") or "").lower().replace("-", "") != "utf8":
                _kw.update(encoding="utf-8", errors="backslashreplace")
            _stream.reconfigure(**_kw)
    main()
