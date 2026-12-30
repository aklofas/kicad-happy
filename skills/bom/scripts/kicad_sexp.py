"""Shared utilities for parsing KiCad S-expression (.kicad_sch) files.

Provides low-level helpers used by bom_manager.py, edit_properties.py,
and sync_datasheet_urls.py.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

import _core_path  # noqa: F401
from kicad_core.fields import MANDATORY_STRIP
from kicad_core.fileio import atomic_write_text  # noqa: F401  (bom scripts import it from here)
from kicad_core.instances import (index_instances, inline_instances, instance_variants,
                                  newer_than_kicad_10, resolve_indexed, resolve_instance,
                                  variant_overrides)
from kicad_core.project import (declared_top_level_sheets, discover_root_schematic,
                                expand_sheet_file, is_project_root)
from kicad_core.rule_areas import flagged_areas, sheet_box, symbol_flags
from kicad_core.sexp import get_value, parse, unescape_quoted


def kicad_lock_path(sch: Path) -> Path:
    """The lock file KiCad keeps next to an open schematic: ``~name.kicad_sch.lck``."""
    return sch.with_name(f"~{sch.name}.lck")


def read_sheet_text(path: Path) -> str:
    """The text of a sheet that is to be written back, its line endings kept as they are."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def find_matching_paren(text: str, start: int) -> int:
    """Find the index of the closing paren matching the open paren at `start`.

    Raises ValueError if the parentheses are unbalanced (truncated or
    corrupted file).
    """
    depth = 1
    i = start + 1
    in_string = False
    while i < len(text) and depth > 0:
        c = text[i]
        if in_string:
            if c == '\\':
                i += 2
                continue
            elif c == '"':
                in_string = False
        else:
            if c == '"':
                in_string = True
            elif c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
        i += 1
    if depth > 0:
        raise ValueError(
            f"Unbalanced parentheses at position {start} "
            f"(reached end of text with depth {depth})"
        )
    return i - 1


def iter_placed_symbol_blocks(text: str) -> list[tuple[int, int, str]]:
    """Find all placed symbol blocks (not lib_symbols) in a .kicad_sch file.

    Returns list of (start_pos, end_pos, block_text) tuples, in file order.
    """
    symbols = []

    # Find end of lib_symbols section to skip it
    lib_match = re.search(r'\(lib_symbols\b', text)
    search_start = 0
    if lib_match:
        lib_end = find_matching_paren(text, lib_match.start())
        search_start = lib_end + 1

    # Placed symbols start with (lib_id ...), or with (lib_name ...) then (lib_id ...) when
    # their local name differs from the library's; lib symbols have a quoted name instead.
    pattern = re.compile(r'\(symbol\s*(?:\(lib_name\s+"(?:[^"\\]|\\.)*"\)\s*)?\(lib_id\s+')
    for match in pattern.finditer(text, search_start):
        sym_start = match.start()
        sym_end = find_matching_paren(text, sym_start)
        block = text[sym_start:sym_end + 1]
        symbols.append((sym_start, sym_end, block))

    return symbols


_SCH_VERSION_RE = re.compile(r'\A\s*\(kicad_sch\s+\(version\s+(\d+)\)')


def sch_file_version(text: str) -> int | None:
    """The `(version N)` of a `.kicad_sch` text, or None when it has no such header."""
    m = _SCH_VERSION_RE.match(text)
    return int(m.group(1)) if m else None


def escape_kicad_string(s: str) -> str:
    """Escape a string for use in a KiCad S-expression property value."""
    return (s.replace('\\', '\\\\').replace('"', '\\"')
             .replace('\n', '\\n').replace('\r', '\\r'))


def direct_children(block: str):
    """Yield the text of each list that is a direct child of the s-expression *block*."""
    i = 1
    while i < len(block) - 1:
        c = block[i]
        if c == '"':
            i += 1
            while i < len(block) and block[i] != '"':
                i += 2 if block[i] == '\\' else 1
        elif c == '(':
            end = find_matching_paren(block, i)
            yield block[i:end + 1]
            i = end
        i += 1


def direct_value(block: str, token: str) -> str | None:
    """The text of the first direct child ``(token value)`` of *block* (quoted or not)."""
    pattern = re.compile(r'\(' + re.escape(token) + r'\s+(?:"((?:[^"\\]|\\.)*)"|([^\s()"]+))\s*\)$')
    for child in direct_children(block):
        m = pattern.match(child)
        if m:
            return m.group(1) if m.group(1) is not None else m.group(2)
    return None


def direct_child(block: str, token: str) -> str | None:
    """The text of the first direct child list of *block* that starts with *token*."""
    head = re.compile(r'\(' + re.escape(token) + r'[\s)]')
    for child in direct_children(block):
        if head.match(child):
            return child
    return None


# KiCad reads the sheet file property under its canonical and its KiCad 6 name, in any case.
_SHEET_FILE = re.compile(r'\(property\s+"(?i:sheetfile|sheet file)"\s+"((?:[^"\\]|\\.)*)"')
_AT = re.compile(r'\(at\s+(-?[\d.]+)\s+(-?[\d.]+)')


class SubSheet(NamedTuple):
    path: Path
    uuid: str
    at: tuple[float, float]
    in_bom: bool
    dnp: bool
    block: str = ""


def find_sub_sheet_entries(text: str, base_dir: Path,
                           sch_path: Path | None = None) -> list[SubSheet]:
    """Each ``(sheet ...)`` of a .kicad_sch whose file exists, in file order.

    File names are read as the schematic analyzer reads them: backslashes are separators and,
    given *sch_path* (the sheet *text* came from), project text variables are expanded.

    ``in_bom`` / ``dnp`` are the sheet's own attributes (KiCad 9+; direct children only, so a
    variant's ``(dnp ...)`` inside the sheet's instances does not count).
    """
    sheets = []
    for match in re.finditer(r'\(sheet\b', text):
        sheet_start = match.start()
        sheet_end = find_matching_paren(text, sheet_start)
        block = text[sheet_start:sheet_end + 1]
        file_match = _SHEET_FILE.search(block)
        if not file_match:
            continue
        name = unescape_quoted(file_match.group(1))
        if sch_path is not None:
            name = expand_sheet_file(name, str(sch_path))
        filepath = base_dir / name.replace("\\", "/")
        if not filepath.exists():
            continue
        at = _AT.match(direct_child(block, "at") or "")
        sheets.append(SubSheet(
            path=filepath,
            uuid=direct_value(block, "uuid") or "",
            at=(float(at.group(1)), float(at.group(2))) if at else (0.0, 0.0),
            in_bom=direct_value(block, "in_bom") != "no",
            dnp=direct_value(block, "dnp") == "yes",
            block=block,
        ))
    return sheets


def find_sub_sheets(text: str, base_dir: Path, sch_path: Path | None = None) -> list[Path]:
    """Find hierarchical sub-sheet files referenced in a .kicad_sch."""
    return [entry.path for entry in find_sub_sheet_entries(text, base_dir, sch_path)]


_VERSION = re.compile(r'\(version\s+(\d+)\)')
# KiCad applies a root's (symbol_instances) only when the root predates this file version.
_SYMBOL_INSTANCES_BEFORE = 20221002


def file_version(text: str) -> int | None:
    """The first ``(version N)`` anywhere in *text*, or None."""
    match = _VERSION.search(text)
    return int(match.group(1)) if match else None


def kicad6_symbol_instances(root_text: str) -> dict[str, dict]:
    """A KiCad 6 root's (symbol_instances): lowercase path below the root -> reference,
    unit, value, footprint ("~" read as empty); {} for a root KiCad does not apply it to."""
    version = file_version(root_text)
    if version is not None and version >= _SYMBOL_INSTANCES_BEFORE:
        return {}
    node = direct_child(root_text, "symbol_instances")
    if node is None:
        return {}
    out = {}
    for path_node in parse(node)[1:]:
        if not isinstance(path_node, list) or len(path_node) < 2 or path_node[0] != "path":
            continue
        unit = get_value(path_node, "unit")
        entry = {"reference": get_value(path_node, "reference") or "",
                 "unit": int(unit) if unit and unit.isdigit() else None}
        for key in ("value", "footprint"):
            text = get_value(path_node, key) or ""
            entry[key] = "" if text == "~" else text
        out[str(path_node[1]).lower()] = entry
    return out


def _sheet_instances(input_path: Path, recursive: bool, read, variant: str | None = None,
                     root_kiid: str = "", tree=None) -> list[dict]:
    """Every sheet instance below *input_path* (the root first, then breadth first in file
    order): file, path below the root (sheet uuids), the in_bom / dnp the sheets on that path
    impose (each sheet as design variant *variant* sets it, and in a file newer than KiCad 10
    writes also a rule area its symbol touches; *tree* parses a sheet that has areas), the
    parent instance, the sibling sort key and the root's KIID path.  A sheet that includes one
    of its own ancestors is skipped."""
    root = input_path.resolve()
    sheets = [{"file": input_path, "path": "", "in_bom": True, "dnp": False,
               "parent": None, "key": (), "chain": (root,), "root_kiid": root_kiid}]
    seen = {(root, "")}
    i = 0
    while recursive and i < len(sheets):
        parent = sheets[i]
        text = read(parent["file"])
        version = file_version(text)
        root_node = tree(parent["file"]) if tree and newer_than_kicad_10(version) else None
        areas = flagged_areas(root_node, root_kiid + parent["path"], variant) if root_node else []
        for sub in find_sub_sheet_entries(text, parent["file"].parent, parent["file"]):
            resolved = sub.path.resolve()
            path = parent["path"] + "/" + sub.uuid if sub.uuid else parent["path"]
            if resolved in parent["chain"] or (resolved, path.lower()) in seen:
                continue
            seen.add((resolved, path.lower()))
            var = sheet_variant(sub.block, root_kiid + parent["path"], variant, version)
            area = symbol_flags(areas, sheet_box(parse(sub.block))) if areas else {}
            sheets.append({"file": sub.path, "path": path,
                           # KiCad 9+: a sheet's attributes reach every symbol below it,
                           # OR-ed over the path; a nested sheet cannot re-include
                           "in_bom": (parent["in_bom"] and var.get("in_bom", sub.in_bom)
                                      and area.get("in_bom", True)),
                           "dnp": parent["dnp"] or var.get("dnp", sub.dnp) or area.get("dnp", False),
                           "parent": i, "key": (sub.at[0], sub.at[1], sub.uuid.lower()),
                           "chain": parent["chain"] + (resolved,), "root_kiid": root_kiid})
        i += 1
    return sheets


def top_level_sheets(input_path: Path, pro_path: str | None) -> list[tuple[Path, str]]:
    """The top-level sheets KiCad 10 loads with *input_path*, as (path, declared uuid) in the
    project's order: every one *pro_path* declares when that is more than one and *input_path*
    is among them, else [].  Paths start at *input_path*'s folder as given, as sub-sheets' do."""
    declared = declared_top_level_sheets(pro_path)
    root = input_path.resolve()
    if len(declared) < 2 or all(Path(d["path"]).resolve() != root for d in declared):
        return []
    folder = os.path.abspath(input_path.parent)

    def as_given(path: str) -> Path:
        try:
            return input_path.parent / os.path.relpath(path, folder)
        except ValueError:  # another drive (Windows)
            return Path(path)

    return [(as_given(d["path"]), d["uuid"]) for d in declared]


def design_sheets(input_path: Path, recursive: bool, read, top_level: list[tuple[Path, str]],
                  variant: str | None = None, tree=None) -> list[dict]:
    """The sheet instances (_sheet_instances) of *input_path* and, when *recursive*, of the other
    top-level sheets in *top_level* (top_level_sheets), *input_path* first."""
    root = input_path.resolve()
    roots = [(input_path, next((uuid for path, uuid in top_level if path.resolve() == root), ""))]
    if recursive:
        roots += [(path, uuid) for path, uuid in top_level if path.resolve() != root]
    sheets: list[dict] = []
    for path, uuid in roots:
        text = read(path)
        uuid = uuid or direct_value(text[text.find("("):], "uuid") or ""
        first = len(sheets)
        for sheet in _sheet_instances(path, recursive, read, variant, "/" + uuid if uuid else "", tree):
            if sheet["parent"] is not None:
                sheet["parent"] += first
            sheets.append(sheet)
    return sheets


class SheetPlace(NamedTuple):
    """Where a design places a sheet file, and what names its symbols there."""
    paths: list[str]                # full KIID path of each instance of the sheet, lowercase
    project: str
    table: dict[str, dict]          # kicad6_symbol_instances of the root, by full path
    root: Path


def find_sheet_places(sch: Path) -> dict[Path, list[SheetPlace]]:
    """The SheetPlaces of each sheet file (resolved path) of the design that *sch* belongs to: the
    one below the root discover_root_schematic finds, else its own when it is a root itself (it
    has a project, a KiCad 6 symbol table or an instance on its own path).  A sheet of that design
    with a project of its own also has its place there, second: KiCad may show other references
    in it.  {} when the root is not found or a sheet cannot be read."""
    texts: dict[Path, str] = {}

    def read(path: Path) -> str:
        key = path.resolve()
        if key not in texts:
            texts[key] = path.read_text(encoding="utf-8")
        return texts[key]

    try:
        found = discover_root_schematic(str(sch))
        root = Path(found) if found else sch
        places = _places_below(root, read) if found else {}
        if sch.resolve() not in places:
            root, places = sch, _places_below(sch, read)
            own = places[sch.resolve()]
            if not (is_project_root(str(sch)) or own.table
                    or any(entry["path"].rstrip("/").lower() in own.paths
                           for _s, _e, block in iter_placed_symbol_blocks(read(sch))
                           for entry in symbol_instances_of(block))):
                return {}
        all_places = {sheet: [place] for sheet, place in places.items()}
        for sheet, known in all_places.items():
            given = sch if sheet == sch.resolve() else sheet
            if sheet != root.resolve() and is_project_root(str(given)):
                own = _places_below(given, read)[sheet]
                if own._replace(root=known[0].root) != known[0]:    # not a top-level sheet of one project
                    known.append(own)
        return all_places
    except (OSError, ValueError):
        return {}


def _places_below(root: Path, read) -> dict[Path, SheetPlace]:
    # a top-level sheet need not carry the name of the project that declares it
    pro_files = [root.with_suffix(".kicad_pro")]
    pro_files += [pro for pro in sorted(root.parent.glob("*.kicad_pro")) if pro != pro_files[0]]
    project, top_level = root.stem, []
    for pro in pro_files:
        top_level = top_level_sheets(root, str(pro))
        if top_level:
            project = pro.stem
            break
    sheets = design_sheets(root, True, read, top_level)
    text = read(root)
    table = {(sheets[0]["root_kiid"] + path).lower(): entry
             for path, entry in kicad6_symbol_instances(text[text.find("("):]).items()}
    places: dict[Path, SheetPlace] = {}
    for sheet in sheets:
        place = places.setdefault(sheet["file"].resolve(), SheetPlace([], project, table, root))
        place.paths.append((sheet["root_kiid"] + sheet["path"]).lower())
    return places


def symbol_instances_of(symbol_block: str, tilde_empty: bool = True) -> list[dict]:
    """The ``(instances (project P (path X ...)))`` entries of a placed symbol block, in file
    order (see kicad_core.instances.inline_instances)."""
    node = direct_child(symbol_block, "instances")
    if node is None:
        return []
    return inline_instances(["symbol", parse(node)], tilde_empty)


def resolve_project(sch: Path, text: str) -> tuple[str | None, list[str]]:
    """(project, projects named in the sheet's instances) for the sheet *sch* holding *text*.

    The project is the nearest ancestor directory's .kicad_pro whose stem the instances
    name (the walk stops at a directory holding .git); failing that, the only project the
    instances name.  None when the sheet names several and none has a project file here: the
    caller must not guess which one's references apply."""
    names: list[str] = []
    for _s, _e, block in iter_placed_symbol_blocks(text):
        for entry in symbol_instances_of(block):
            if entry["project"] and entry["project"] not in names:
                names.append(entry["project"])
    folder = sch.resolve().parent
    while True:
        for pro in sorted(folder.glob("*.kicad_pro")):
            if pro.stem in names:
                return pro.stem, names
        if (folder / ".git").exists() or folder.parent == folder:
            break
        folder = folder.parent
    return (names[0] if len(names) == 1 else None), names


def reference_property(symbol_block: str) -> str | None:
    """The text of a placed symbol's property named exactly "Reference", else of the first one
    in another letter case; None without either.

    KiCad takes the first in any case, but shows it only where the symbol has no instance
    reference, and a KiCad 6 sheet keeps those in its root file.  A "reference" field written
    before "Reference" must not make the symbol answer for another part."""
    found = re.findall(r'\(property\s+"((?i:Reference))"\s+"((?:[^"\\]|\\.)*)"', symbol_block)
    if not found:
        return None
    return unescape_quoted(next((text for name, text in found if name == "Reference"), found[0][1]))


def reference_units(symbol_block: str, project_name: str | None = None,
                    place: SheetPlace | None = None) -> dict[str, set[str]]:
    """{reference KiCad shows for a placed symbol: the units it shows under it}.

    With the sheet's *place*, the reference on each of its paths: the root's KiCad 6 table entry
    for exactly that path (SCH_SHEET_LIST::UpdateSymbolInstanceData), else resolve_instance.  An
    entry an earlier annotation left on another path does not count.  Without a place, every
    instance reference in file order, those of *project_name* only when it has any (a copied sheet
    keeps other projects' entries).  The reference_property where that gives no reference."""
    entries = symbol_instances_of(symbol_block)
    if place is not None:
        uuid = (direct_value(symbol_block, "uuid") or "").lower()
        index = index_instances(entries)
        hits = [place.table.get(f"{path}/{uuid}") or resolve_indexed(index, path, place.project)
                for path in place.paths]
    else:
        named = [i for i in entries if i["reference"]]
        hits = [i for i in named if i["project"] == project_name] or named or [None]
    units: dict[str, set[str]] = {}
    for hit in hits:
        ref = (hit and hit["reference"]) or reference_property(symbol_block)
        if ref is not None:
            unit = (hit and hit["unit"]) or direct_value(symbol_block, "unit") or 1
            units.setdefault(ref, set()).add(str(unit))
    return units


def table_texts(symbol_block: str, places: list[SheetPlace]) -> dict[str, list[tuple[str, Path]]]:
    """{field: [(text, root)]} of the fields KiCad takes from a KiCad 6 root's table and not from
    the placed symbol.  An empty Value or Footprint there leaves the symbol's own."""
    uuid = (direct_value(symbol_block, "uuid") or "").lower()
    texts: dict[str, list[tuple[str, Path]]] = {}
    for place in places:
        for path in place.paths:
            entry = place.table.get(f"{path}/{uuid}", {})
            for field in ("Reference", "Value", "Footprint"):
                text = entry.get(field.lower(), "").strip(MANDATORY_STRIP)
                if text:
                    texts.setdefault(field, []).append((text, place.root))
    return texts


def roots_note(places: list[SheetPlace], opened: Path) -> str | None:
    """Which root schematics name the parts, unless it is only the file *opened* itself."""
    roots = list(dict.fromkeys(str(place.root) for place in places))
    if all(Path(root).resolve() == opened.resolve() for root in roots):
        return None
    return f"References as shown in {' and '.join(roots)}"


def stored_names_warning(sheets: list[str]) -> str:
    return (f"no root schematic was found for {', '.join(sheets)}; parts go by the references stored in "
            f"the sheet, which may be out of date. Check them in KiCad, or run this where the sheet "
            f"lies in its project, with the root .kicad_sch and .kicad_pro")


def block_references(symbol_block: str, project_name: str | None = None,
                     place: SheetPlace | None = None) -> list[str]:
    """The references KiCad shows for a placed symbol (reference_units), in order."""
    return list(reference_units(symbol_block, project_name, place))


def resolved_instance(symbol_block: str, sheet_path: str, *, project_name: str = "",
                      candidates: list[dict] | None = None) -> dict | None:
    """The instance KiCad uses for the placed symbol on *sheet_path* (the full KIID path, root
    sheet uuid first): the instance with that exact path, else the first instance of
    *project_name*, else the first instance (kicad_core.instances.resolve_instance).
    *candidates* are instances known from elsewhere (a KiCad 6 root's symbol_instances),
    tried before the block's own.  None when the symbol has no instance at all."""
    return resolve_instance(list(candidates or ()) + symbol_instances_of(symbol_block),
                            sheet_path, project_name)


def instance_of(symbol_block: str, sheet_path: str, *, project_name: str = "",
                candidates: list[dict] | None = None) -> tuple[str, int | None] | None:
    """(reference, unit) of resolved_instance; None when the symbol has no instance at all."""
    hit = resolved_instance(symbol_block, sheet_path, project_name=project_name,
                            candidates=candidates)
    if hit is None:
        return None
    return hit["reference"], hit["unit"]


def sheet_variant(sheet_block: str, parent_path: str, variant: str | None,
                  file_version) -> dict:
    """What design variant *variant* changes on a ``(sheet ...)`` block placed on the sheet
    whose full KIID path is *parent_path* (kicad_core.instances.variant_overrides)."""
    if variant is None:
        return {}
    node = direct_child(sheet_block, "instances")
    if node is None:
        return {}
    return variant_overrides(instance_variants(["sheet", parse(node)], parent_path), variant,
                             file_version)


def collect_schematic_files(root: Path, recursive: bool) -> list[Path]:
    """Collect root schematic and optionally all sub-sheets recursively."""
    files = [root.resolve()]
    if not recursive:
        return files

    visited = {root.resolve()}
    queue = [root.resolve()]
    while queue:
        current = queue.pop(0)
        text = current.read_text(encoding="utf-8")
        for sub in find_sub_sheets(text, current.parent, current):
            sub = sub.resolve()
            if sub not in visited:
                visited.add(sub)
                files.append(sub)
                queue.append(sub)
    return files
