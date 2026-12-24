"""Legacy schematic reader: KiCad 5 .sch / .lib → component and wire records.

Also walks a legacy sheet hierarchy for the BOM path (walk_legacy_sheets, read_legacy_symbols).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from kicad_core.sexp import conflict_problem, find_all, net_name_escape, parse_file
from kicad_core.coords import segment_hit_iu, to_iu
from kicad_core.values import _MIL_MM, snap_to_mil_grid as _snap_mil
from kicad_core.classify import classify_component
from kicad_core.diagnostics import record
from kicad_core.project import CONFLICT_EFFECT, legacy_project_roots
from kicad_core.fields import (
    MPN_FIELD_ALIASES_PRIMARY, MPN_FIELD_ALIASES_GENERIC,
    DIGIKEY_FIELD_ALIASES, MANDATORY_STRIP, normalize_field_name,
)
from schematic.reader import (
    _ANGLE_TRANSFORM, _MANUFACTURER_KEYS, _MOUSER_KEYS, _LCSC_KEYS, _ELEMENT14_KEYS,
)


# KiCad 5 legacy .lib pin type codes → KiCad 6+ type strings
_LEGACY_PIN_TYPE_MAP = {
    "I": "input",
    "O": "output",
    "B": "bidirectional",
    "T": "tri_state",
    "P": "passive",
    "W": "power_in",
    "w": "power_out",
    "C": "open_collector",
    "E": "open_emitter",
    "N": "unconnected",
    "U": "unspecified",
}

# Built-in pin definitions for standard KiCad 4/5 library symbols that won't
# be found in project .lib files (power/device/conn libs).  Offsets are in mm
# at the connection endpoint (where wires attach), matching the output of
# _parse_legacy_lib() after mil→mm conversion.
#
# Values derived from the most common pin positions across 1292 KiCad 4/5
# cache libraries.  Different KiCad versions use slightly different offsets
# (e.g., R/C at ±100, ±150, ±200, or ±250 mils); the wire-snap fallback
# (_snap_pins_to_wires) handles version mismatches automatically.
_M = 0.0254  # 1 mil in mm — shorthand for readability

def _conn_1xN(n):
    """Generate pin list for CONN_01X{n} (single-row, n pins, x=-200 mils)."""
    half = (n - 1) * 50  # half-span in mils
    return [{"number": str(i + 1), "name": f"P{i + 1}", "type": "passive",
             "offset": [-200 * _M, (half - i * 100) * _M]} for i in range(n)]

def _conn_2xN(n):
    """Generate pin list for CONN_02X{n} (2-row, 2n pins, x=±250 mils)."""
    half = (n - 1) * 50
    pins = []
    for i in range(n):
        y = (half - i * 100) * _M
        pins.append({"number": str(2 * i + 1), "name": f"P{2*i+1}", "type": "passive",
                      "offset": [-250 * _M, y]})
        pins.append({"number": str(2 * i + 2), "name": f"P{2*i+2}", "type": "passive",
                      "offset": [250 * _M, y]})
    return pins

_STANDARD_LIB_PINS = {
    # --- Passives (most common: ±150 mils vertical) ---
    "R": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "C": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "L": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "CP": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "CP1": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "C_Polarized": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 150 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -150 * _M]},
    ],
    "INDUCTOR": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 300 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -300 * _M]},
    ],
    # --- Small passives (±100 mils vertical) ---
    "C_Small": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 100 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -100 * _M]},
    ],
    "R_Small": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 100 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -100 * _M]},
    ],
    "L_Small": [
        {"number": "1", "name": "~", "type": "passive", "offset": [0, 100 * _M]},
        {"number": "2", "name": "~", "type": "passive", "offset": [0, -100 * _M]},
    ],
    "INDUCTOR_SMALL": [
        {"number": "1", "name": "~", "type": "passive", "offset": [-250 * _M, 0]},
        {"number": "2", "name": "~", "type": "passive", "offset": [250 * _M, 0]},
    ],
    # --- Diodes (±150 mils horizontal, A=anode K=cathode) ---
    "D": [
        {"number": "1", "name": "K", "type": "passive", "offset": [-150 * _M, 0]},
        {"number": "2", "name": "A", "type": "passive", "offset": [150 * _M, 0]},
    ],
    "D_Schottky": [
        {"number": "1", "name": "K", "type": "passive", "offset": [-150 * _M, 0]},
        {"number": "2", "name": "A", "type": "passive", "offset": [150 * _M, 0]},
    ],
    "D_Zener": [
        {"number": "1", "name": "K", "type": "passive", "offset": [-150 * _M, 0]},
        {"number": "2", "name": "A", "type": "passive", "offset": [150 * _M, 0]},
    ],
    "DIODESCH": [
        {"number": "1", "name": "K", "type": "passive", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "A", "type": "passive", "offset": [200 * _M, 0]},
    ],
    "LED": [
        {"number": "1", "name": "K", "type": "passive", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "A", "type": "passive", "offset": [200 * _M, 0]},
    ],
    # --- Crystals ---
    "CRYSTAL": [
        {"number": "1", "name": "1", "type": "passive", "offset": [-300 * _M, 0]},
        {"number": "2", "name": "2", "type": "passive", "offset": [300 * _M, 0]},
    ],
    "Crystal": [
        {"number": "1", "name": "1", "type": "passive", "offset": [-150 * _M, 0]},
        {"number": "2", "name": "2", "type": "passive", "offset": [150 * _M, 0]},
    ],
    "Crystal_GND24": [
        {"number": "1", "name": "1", "type": "passive", "offset": [-150 * _M, 0]},
        {"number": "2", "name": "2", "type": "passive", "offset": [0, -200 * _M]},
        {"number": "3", "name": "3", "type": "passive", "offset": [150 * _M, 0]},
        {"number": "4", "name": "4", "type": "passive", "offset": [0, 200 * _M]},
    ],
    # --- Switches ---
    "SW_PUSH": [
        {"number": "1", "name": "1", "type": "passive", "offset": [-300 * _M, 0]},
        {"number": "2", "name": "2", "type": "passive", "offset": [300 * _M, 0]},
    ],
    "SW_Push": [
        {"number": "1", "name": "1", "type": "passive", "offset": [-300 * _M, 0]},
        {"number": "2", "name": "2", "type": "passive", "offset": [300 * _M, 0]},
    ],
    # --- Transistors ---
    "Q_NPN_BEC": [
        {"number": "1", "name": "B", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "E", "type": "passive", "offset": [100 * _M, -200 * _M]},
        {"number": "3", "name": "C", "type": "passive", "offset": [100 * _M, 200 * _M]},
    ],
    "Q_PNP_BEC": [
        {"number": "1", "name": "B", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "E", "type": "passive", "offset": [100 * _M, -200 * _M]},
        {"number": "3", "name": "C", "type": "passive", "offset": [100 * _M, 200 * _M]},
    ],
    "Q_NMOS_GSD": [
        {"number": "1", "name": "G", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "S", "type": "passive", "offset": [100 * _M, -200 * _M]},
        {"number": "3", "name": "D", "type": "passive", "offset": [100 * _M, 200 * _M]},
    ],
    "Q_PMOS_GSD": [
        {"number": "1", "name": "G", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "S", "type": "passive", "offset": [100 * _M, -200 * _M]},
        {"number": "3", "name": "D", "type": "passive", "offset": [100 * _M, 200 * _M]},
    ],
    "MOSFET_N": [
        {"number": "1", "name": "G", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "S", "type": "passive", "offset": [100 * _M, -200 * _M]},
        {"number": "3", "name": "D", "type": "passive", "offset": [100 * _M, 200 * _M]},
    ],
    "MOSFET_P": [
        {"number": "1", "name": "G", "type": "input", "offset": [-200 * _M, 0]},
        {"number": "2", "name": "S", "type": "passive", "offset": [100 * _M, 200 * _M]},
        {"number": "3", "name": "D", "type": "passive", "offset": [100 * _M, -200 * _M]},
    ],
    # --- Resistor packs ---
    "R_PACK4": [
        {"number": str(i + 1), "name": f"P{i+1}", "type": "passive",
         "offset": [-200 * _M, (150 - i * 100) * _M]} for i in range(4)
    ] + [
        {"number": str(i + 5), "name": f"R{4-i}", "type": "passive",
         "offset": [200 * _M, (-150 + i * 100) * _M]} for i in range(4)
    ],
    "R_PACK8": [
        {"number": str(i + 1), "name": f"P{i+1}", "type": "passive",
         "offset": [-200 * _M, (350 - i * 100) * _M]} for i in range(8)
    ] + [
        {"number": str(i + 9), "name": f"R{8-i}", "type": "passive",
         "offset": [200 * _M, (-350 + i * 100) * _M]} for i in range(8)
    ],
    # --- Single-row connectors (CONN_01X01 through CONN_01X20) ---
    **{f"CONN_01X{n:02d}": _conn_1xN(n) for n in range(1, 21)},
    # --- Short-form single-row connectors (CONN_1 through CONN_20) ---
    **{f"CONN_{n}": _conn_1xN(n) for n in range(1, 21)},
    # --- Dual-row connectors (CONN_02Xnn format) ---
    **{f"CONN_02X{n:02d}": _conn_2xN(n) for n in range(2, 21)},
    # --- Short-form dual-row connectors (CONN_NX2 format) ---
    **{f"CONN_{n}X2": _conn_2xN(n) for n in range(2, 21)},
    "CONN_5X2": _conn_2xN(5),
}


_FIELD_HEAD = re.compile(r'F\s*(\d+)')


def _quoted(s: str, pos: int = 0) -> "tuple[str, int] | None":
    """Read a quoted string as KiCad 5's parseQuotedString does.

    A backslash is dropped before a quote or another backslash and kept
    otherwise; the string ends at the first unescaped quote. Returns
    (text, index after the closing quote), or None when no quote starts the
    text (after blanks).
    """
    n = len(s)
    while pos < n and s[pos] in " \t":
        pos += 1
    if pos >= n or s[pos] != '"':
        return None
    pos += 1
    out = []
    while pos < n:
        c = s[pos]
        if c == "\\" and pos + 1 < n and s[pos + 1] in '"\\':
            pos += 1
            c = s[pos]
        elif c == '"':
            return "".join(out), pos + 1
        out.append(c)
        pos += 1
    return "".join(out), pos


_MATRIX_LINE = re.compile(r"-?\d+\s+-?\d+\s+-?\d+\s+-?\d+$")


def _legacy_orientation_table() -> dict:
    """Raw legacy matrix -> (angle, mirror_x, mirror_y) that places pins identically.

    KiCad's legacy loader negates the second column of the file matrix, so the
    KiCad 6 transform (x1, y1, x2, y2) corresponds to the file matrix
    (x1, -y1, x2, -y2).  Candidates are tried in KiCad's GetOrientation order,
    so an unmirrored orientation wins over an equivalent mirrored one.
    """
    table = {}
    candidates = [(a, False, False) for a in (0, 90, 180, 270)]
    candidates += [(0, True, False), (90, True, False), (270, True, False)]
    candidates += [(a, False, True) for a in (0, 90, 180, 270)]
    for angle, mx, my in candidates:
        x1, y1, x2, y2 = _ANGLE_TRANSFORM[angle]
        if mx:
            x2, y2 = -x2, -y2
        if my:
            x1, y1 = -x1, -y1
        table.setdefault((x1, -y1, x2, -y2), (angle, mx, my))
    return table


_LEGACY_ORIENTATION = _legacy_orientation_table()


def _parse_legacy_lib(path: str) -> dict:
    """Parse a KiCad 5 .lib file and return symbol definitions.

    Returns dict matching extract_lib_symbols() format:
    {symbol_name: {"pins": [...], "unit_pins": {unit: [...]}, ...}}
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return {}

    if not lines or not lines[0].startswith("EESchema-LIBRARY"):
        return {}

    MIL_TO_MM = _MIL_MM
    symbols = {}
    current_name = None
    current_aliases = []  # track ALIAS names
    current_pins = []
    current_unit_pins = {}
    current_alt_pins = []
    current_alt_unit_pins = {}
    current_has_alt = False
    current_datasheet = ""
    current_is_power = False
    current_unit_count = 1
    in_draw = False

    for line in lines:
        line = line.strip()

        if line.startswith("DEF "):
            parts = line.split()
            if len(parts) >= 2:
                current_name = parts[1].lstrip("~")
                # DEF name ref unused text_offset pin_numbers pin_names units locked power
                current_is_power = len(parts) >= 10 and parts[9] == "P"
                try:
                    current_unit_count = int(parts[7]) if len(parts) >= 8 else 1
                except ValueError:
                    current_unit_count = 1
                current_aliases = []
                current_pins = []
                current_unit_pins = {}
                current_alt_pins = []
                current_alt_unit_pins = {}
                current_has_alt = False
                current_datasheet = ""
                in_draw = False

        elif line.startswith("ALIAS ") and current_name is not None:
            # Parse ALIAS directives — alternate names for this symbol
            current_aliases.extend(line.split()[1:])

        elif line.startswith("F3 ") and current_name is not None:
            q = _quoted(line, 2)
            if q:
                current_datasheet = q[0]

        elif line == "DRAW":
            in_draw = True

        elif line == "ENDDRAW":
            in_draw = False

        elif line.startswith("X ") and in_draw and current_name is not None:
            # X name number x y length dir sz1 sz2 unit convert elec_type [shape]
            parts = line.split()
            if len(parts) >= 12:
                pin_name = parts[1]
                pin_number = parts[2]
                try:
                    px = int(parts[3]) * MIL_TO_MM
                    py = int(parts[4]) * MIL_TO_MM
                    unit_num = int(parts[9])
                except (ValueError, IndexError):
                    continue
                body_style = int(parts[10]) if parts[10].isdigit() else 0
                elec_code = parts[11]
                pin_type = _LEGACY_PIN_TYPE_MAP.get(elec_code, "unspecified")

                pin = {
                    "number": pin_number,
                    "name": pin_name if pin_name != "~" else "",
                    "type": pin_type,
                    "shape": "",
                    "offset": [round(px, 4), round(py, 4)],
                    # an N anywhere in the shape token makes the pin invisible
                    "hidden": len(parts) >= 13 and "N" in parts[12],
                }
                # body style 0 is common to both bodies, 2 is the De Morgan alternate
                if body_style != 2:
                    current_pins.append(pin)
                    current_unit_pins.setdefault(unit_num, []).append(pin)
                if body_style != 1:
                    current_has_alt = current_has_alt or body_style == 2
                    current_alt_pins.append(pin)
                    current_alt_unit_pins.setdefault(unit_num, []).append(pin)

        elif line == "ENDDEF" and current_name is not None:
            # Check if multi-unit: has pins in more than one non-zero unit
            non_zero_units = {u for u in current_unit_pins if u != 0}
            has_multi_unit = len(non_zero_units) > 1

            sym_def = {
                "pins": current_pins,
                "unit_pins": current_unit_pins if has_multi_unit else None,
                "description": "",
                "keywords": "",
                "is_power": current_is_power,
                "ki_fp_filters": "",
                "alternates": None,
                "unit_count": current_unit_count,
            }
            if current_datasheet:
                sym_def["datasheet"] = current_datasheet
            if current_has_alt:
                sym_def["alt_unit_pins"] = current_alt_unit_pins if has_multi_unit else None
                sym_def["alt_pins"] = current_alt_pins
            symbols[current_name] = sym_def
            # Register same definition under each alias name
            for alias in current_aliases:
                symbols[alias.lstrip("~")] = sym_def
            current_name = None

    return symbols


# KiCad's own PWR_FLAG: one power-output pin at the symbol's origin, in KiCad 4 and 5 alike.
# Not a _STANDARD_LIB_PINS row: the length of that table is part of the output.
PWR_FLAG_SYMBOL = {
    "pins": [{"number": "1", "name": "pwr", "type": "power_out", "shape": "",
              "offset": [0.0, 0.0], "hidden": False}],
    "unit_pins": None, "description": "", "keywords": "", "is_power": True,
    "ki_fp_filters": "", "alternates": None, "_builtin": True,
}


def _stock_symbol(lib_id: str) -> dict | None:
    """The KiCad 5.1 stock symbol with exactly this library id, as _parse_legacy_lib returns a
    symbol and marked built-in, or None.

    The whole id must match, nickname and name: the same name without a nickname or under
    another nickname may be another symbol.
    """
    # loaded on first use: only a part that no library supplies gets here
    from schematic.legacy_stock_symbols import STOCK_REGULATOR_PINS
    rows = STOCK_REGULATOR_PINS.get(lib_id)
    if rows is None:
        return None
    return {
        "pins": [{"number": number, "name": name, "type": pin_type, "shape": "",
                  "offset": [round(x * _MIL_MM, 4), round(y * _MIL_MM, 4)], "hidden": hidden}
                 for number, name, pin_type, x, y, hidden in rows],
        "unit_pins": None, "description": "", "keywords": "", "is_power": False,
        "ki_fp_filters": "", "alternates": None, "_builtin": True,
    }


def _read_sym_lib_table(base_dir: Path, missing: list | None = None,
                        nicknames: set | None = None) -> list:
    """Legacy-type entries of the project sym-lib-table as (nickname, existing lib path).

    ${KIPRJMOD} / $(KIPRJMOD) is the project directory and relative paths start there; any
    other variable leaves the entry out.  A missing or malformed table, or an unreadable
    library, yields nothing.  Each skipped entry adds a (nickname, reason) pair to *missing*.
    *nicknames*, when a set, receives the nickname of every row, whatever its type and
    whether or not its library can be read.
    """
    table = base_dir / "sym-lib-table"
    if not table.exists():
        return []
    entries = []
    try:
        root = parse_file(str(table))
        lib_nodes = find_all(root, "lib")
    except (ValueError, IndexError, KeyError, OSError):
        return []  # Don't crash on malformed sym-lib-table
    for lib_entry in lib_nodes:
        try:
            nick = lib_type = lib_uri = ""
            for child in lib_entry:
                if isinstance(child, list) and len(child) >= 2:
                    if child[0] == "name":
                        nick = str(child[1])
                    elif child[0] == "type":
                        lib_type = str(child[1])
                    elif child[0] == "uri":
                        lib_uri = str(child[1])
            if nicknames is not None and nick:
                nicknames.add(nick)
            if lib_type != "Legacy" or not lib_uri:
                continue
            # KiCad expands ${VAR} and $(VAR) alike (ExpandEnvVarSubstitutions)
            lib_uri = lib_uri.replace("${KIPRJMOD}", str(base_dir)).replace("$(KIPRJMOD)", str(base_dir))
            if "${" in lib_uri or "$(" in lib_uri:
                if missing is not None:
                    missing.append((nick, f"path variable not set in {lib_uri}"))
                continue
            lib_path = base_dir / lib_uri  # an absolute URI replaces base_dir
            if lib_path.is_file():
                entries.append((nick, lib_path))
            elif missing is not None:
                missing.append((nick, f"{lib_uri} not found"))
        except (ValueError, IndexError, KeyError, OSError):
            continue
    return entries


def _pro_libraries(base_dir: Path, stem: str, missing: list | None = None) -> list[Path]:
    """The `.pro` [eeschema/libraries] LibName<n> list, in order, as existing .lib paths.

    Each name is tried in the project directory, then in each LibDir entry; a name found
    nowhere adds a (name, reason) pair to *missing*.
    """
    try:
        text = (base_dir / f"{stem}.pro").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    names = [m.group(1).strip() for m in re.finditer(r"(?m)^LibName\d+=(.*)$", text)]
    dirs = [""]
    for m in re.finditer(r"(?m)^LibDir=(.*)$", text):
        dirs.extend(d.strip() for d in m.group(1).split(";") if d.strip())
    found = []
    for name in names:
        if not name:
            continue
        file_name = name if name.endswith(".lib") else name + ".lib"
        for d in dirs:
            lib_path = base_dir / d / file_name
            if lib_path.is_file():
                found.append(lib_path)
                break
        else:
            if missing is not None:
                missing.append((Path(name).name, f"{file_name} not found"))
    return found


def _legacy_lib_pin_keys(path: str) -> dict:
    """{symbol name: set of (unit, body style, x, y, number, name, type, orientation)} read from
    the raw `X` records of a .lib (aliases share their symbol's set)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return {}
    out: dict = {}
    names: list = []
    keys: set = set()
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "DEF" and len(parts) >= 2:
            names, keys = [parts[1].lstrip("~")], set()
        elif parts[0] == "ALIAS" and names:
            names.extend(a.lstrip("~") for a in parts[1:])
        elif parts[0] == "X" and names and len(parts) >= 12:
            # X name number x y length orientation sz sz unit body type [shape]
            try:
                pos = (int(parts[3]), int(parts[4]))
            except ValueError:
                continue
            keys.add((parts[9], parts[10], pos, parts[2], parts[1], parts[11], parts[6]))
        elif parts[0] == "ENDDEF" and names:
            for name in names:
                out[name] = keys
            names = []
    return out


def _pins_conflict(cache_keys: set, lib_keys: set) -> bool:
    """KiCad's rescue test (LIB_SYMBOL::PinsConflictWith from the cache copy, length not
    tested): some cache pin has no library pin with the same unit, body style, position,
    number, name, type and orientation.  Visibility and extra library pins do not count."""
    return not cache_keys <= lib_keys


def _add_folder_libs(symbols: dict, folder: Path, nicknames) -> int:
    """Add the symbols of `<nickname>.lib` in *folder* to *symbols* as nick:name, for each of
    *nicknames*; returns how many were added.

    For the library nicknames the schematic uses and the project's sym-lib-table has no row
    for.  KiCad 5 can find such a nickname only in the user's global table, which is not
    part of the project; a library of that name beside the project is taken to be the one
    meant.  A symbol *symbols* already holds under that nickname, as the cache names it
    (`nick_name`, or `nick:name` in early KiCad 5 caches), is not added, so the cache copy
    stays the one the part is read from.  A nickname ending in `-cache` names a project's
    symbol cache, which is read as a cache or not at all.
    """
    added = 0
    for nick in sorted(nicknames):
        if "/" in nick or "\\" in nick or nick.endswith("-cache"):
            continue
        lib_path = folder / f"{nick}.lib"
        # os.path.isfile is False for a name the file system cannot hold; Path.is_file raises
        if not os.path.isfile(lib_path):
            continue
        for name, sym_def in _parse_legacy_lib(str(lib_path)).items():
            if f"{nick}_{name}" not in symbols and f"{nick}:{name}" not in symbols:
                symbols[f"{nick}:{name}"] = sym_def
                added += 1
    return added


def _project_schematics(sch_path: str) -> list[Path]:
    """The schematics whose project files serve *sch_path*: the file itself when it has its
    own `<stem>-cache.lib`, else the roots of the projects that use it as a sheet."""
    base = Path(sch_path)
    if (base.parent / f"{base.stem}-cache.lib").exists():
        return [base]
    return [Path(root) for root in legacy_project_roots(sch_path)]


def _cache_conflicts(projects: list[Path], lib_ids) -> tuple[list[str], list[str]]:
    """Placed symbols whose `<stem>-cache.lib` copy differs from a `.pro` library's copy.

    *projects* is :func:`_project_schematics`' answer.  Applies to a single project with
    no sym-lib-table, which KiCad 10 opens through its rescue step; the cache copy is the
    one it keeps by default.  Returns (library names, symbol names), both sorted; empty
    when nothing differs.
    """
    if len(projects) != 1:
        return [], []
    base = projects[0]
    cache_path = base.parent / f"{base.stem}-cache.lib"
    if (base.parent / "sym-lib-table").exists():
        return [], []
    wanted = set(lib_ids)
    lib_paths = _pro_libraries(base.parent, base.stem) if wanted else []
    if not lib_paths:
        return [], []
    project: dict = {}
    for lib_path in lib_paths:
        for name, keys in _legacy_lib_pin_keys(str(lib_path)).items():
            project.setdefault(name, (lib_path.stem, keys))
    cache = _legacy_lib_pin_keys(str(cache_path))
    libs, names = set(), set()
    for name in wanted:
        if name in cache and name in project:
            lib_name, keys = project[name]
            if _pins_conflict(cache[name], keys):
                libs.add(lib_name)
                names.add(name)
    return sorted(libs), sorted(names)


def _resolve_legacy_libs(sch_path: str, all_sch_lines: dict, missing: list | None,
                         projects: list[Path], nicknames: set) -> tuple:
    """Find and parse .lib files for legacy schematics.

    Args:
        sch_path: Path to the root .sch file.
        all_sch_lines: Dict mapping sheet paths to their lines (for LIBS: extraction).
        missing: when a list, receives one (library nickname, reason) pair per library
            that is named but cannot be loaded.
        projects: :func:`_project_schematics`' answer for *sch_path*.
        nicknames: the library nicknames of the placed symbols (`nick` of `nick:name`).

    Strategy:
    1. Look for *-cache.lib alongside the root .sch file (self-contained, preferred); a
       file without one reads the cache of the project whose root schematic uses it as a
       sheet, and of several such projects only the symbols their caches define alike
    2. Parse LIBS: directives, search for each .lib in project directory tree
    3. Fall back to built-in defaults for standard KiCad symbols

    In each case a nickname of *nicknames* that the sym-lib-table has no row for is read from
    `<nickname>.lib` in the folder the table is read from (:func:`_add_folder_libs`).

    Returns:
        (symbols, resolution_info) where resolution_info describes which strategy
        was used and how many symbols came from parsed vs built-in sources.  A symbol the
        cache holds is marked ``_in_cache``, whether its definition is the cache's or that of
        a sym-lib-table library with the same pins.
    """
    base = Path(sch_path)
    base_dir = base.parent

    resolution_info = {
        "cache_lib_found": False,
        "sym_lib_table_used": False,
        "libs_directive_used": False,
        "builtin_fallback_count": 0,
        "parsed_lib_count": 0,
    }

    # Strategy 1: cache lib — if present, it contains ALL symbols
    if projects:
        project_dir = projects[0].parent
        symbols = _parse_legacy_lib(str(project_dir / f"{projects[0].stem}-cache.lib"))
        for other in projects[1:]:
            theirs = _parse_legacy_lib(str(other.parent / f"{other.stem}-cache.lib"))
            symbols = {name: sym_def for name, sym_def in symbols.items()
                       if theirs.get(name) == sym_def}
        for sym_def in symbols.values():
            sym_def["_in_cache"] = True
        # Project libraries the cache does not hold, addressed as nick:name
        table_nicks: set = set()
        for nick, lib_path in _read_sym_lib_table(project_dir, missing, table_nicks):
            for name, sym_def in _parse_legacy_lib(str(lib_path)).items():
                cached = symbols.get(f"{nick}_{name}")
                if cached and cached["pins"] == sym_def["pins"]:
                    # aliases share one definition, and the cache need not hold them all
                    sym_def = {**sym_def, "_in_cache": True}
                symbols.setdefault(f"{nick}:{name}", sym_def)
        _add_folder_libs(symbols, project_dir, nicknames - table_nicks)
        # Also add standard library fallbacks for anything missing
        for name, pins in _STANDARD_LIB_PINS.items():
            if name not in symbols:
                symbols[name] = {
                    "pins": pins, "unit_pins": None, "description": "",
                    "keywords": "", "is_power": False, "ki_fp_filters": "",
                    "alternates": None, "_builtin": True,
                }
        resolution_info["cache_lib_found"] = True
        resolution_info["parsed_lib_count"] = max(0, len(symbols) - len(_STANDARD_LIB_PINS))
        resolution_info["builtin_fallback_count"] = len(_STANDARD_LIB_PINS)
        return symbols, resolution_info

    # Strategy 2.5: Parse sym-lib-table for legacy library paths
    # KiCad 5 file version 4 uses sym-lib-table instead of LIBS: header directives
    table_nicks = set()
    slt_entries = _read_sym_lib_table(base_dir, missing, table_nicks)
    if slt_entries:
        # nick:name resolves through its own table row; a bare name takes the first row
        parsed = [(nick, _parse_legacy_lib(str(lib_path))) for nick, lib_path in slt_entries]
        slt_symbols = {}
        for _nick, lib in parsed:
            for name, sym_def in lib.items():
                slt_symbols.setdefault(name, sym_def)
        parsed_count = sum(1 for name in slt_symbols if name not in _STANDARD_LIB_PINS)
        for nick, lib in parsed:
            for name, sym_def in lib.items():
                slt_symbols[f"{nick}:{name}"] = sym_def
        if slt_symbols:
            parsed_count += _add_folder_libs(slt_symbols, base_dir, nicknames - table_nicks)
            # Add standard library fallbacks
            for name, pins in _STANDARD_LIB_PINS.items():
                if name not in slt_symbols:
                    slt_symbols[name] = {
                        "pins": pins, "unit_pins": None, "description": "",
                        "keywords": "", "is_power": False, "ki_fp_filters": "",
                        "alternates": None, "_builtin": True,
                    }
            resolution_info["sym_lib_table_used"] = True
            resolution_info["parsed_lib_count"] = parsed_count
            resolution_info["builtin_fallback_count"] = len(_STANDARD_LIB_PINS)
            return slt_symbols, resolution_info

    # Strategy 2: collect LIBS: directives from all parsed sheets
    lib_names = []
    seen_lib_names = set()
    for sheet_lines in all_sch_lines.values():
        for line in sheet_lines:
            if line.startswith("LIBS:"):
                name = line[5:].strip()
                # Skip cache lib references (they reference the missing cache)
                if name.endswith("-cache") or name.endswith("-rescue"):
                    continue
                # Skip standard KiCad libs we handle with built-in defaults
                if name in ("power", "device", "conn", "transistors",
                            "linear", "regul", "74xx", "cmos4000",
                            "adc-dac", "memory", "xilinx", "microcontrollers",
                            "dsp", "microchip", "analog_switches",
                            "motorola", "texas", "intel", "audio",
                            "interface", "digital-audio", "philips",
                            "display", "cypress", "siliconi", "opto",
                            "atmel", "contrib", "valves"):
                    continue
                if name not in seen_lib_names:
                    lib_names.append(name)
                    seen_lib_names.add(name)

    # Search for each .lib file
    # Build search dirs: from .sch dir, walk up to 4 levels
    search_dirs = []
    d = base_dir
    for _ in range(5):
        search_dirs.append(d)
        # Also check lib/ subdirectory
        lib_subdir = d / "lib"
        if lib_subdir.is_dir():
            search_dirs.append(lib_subdir)
        parent = d.parent
        if parent == d:
            break
        d = parent

    symbols = {}
    for lib_name in lib_names:
        lib_file = f"{lib_name}.lib"
        for search_dir in search_dirs:
            candidate = search_dir / lib_file
            if candidate.exists():
                parsed = _parse_legacy_lib(str(candidate))
                symbols.update(parsed)
                break
        else:
            if missing is not None:
                # LIBS: libraries serve unqualified names
                missing.append(("", f"{lib_file} not found"))

    _add_folder_libs(symbols, base_dir, nicknames - table_nicks)

    # Add standard library fallbacks
    for name, pins in _STANDARD_LIB_PINS.items():
        if name not in symbols:
            symbols[name] = {
                "pins": pins, "unit_pins": None, "description": "",
                "keywords": "", "is_power": False, "ki_fp_filters": "",
                "alternates": None, "_builtin": True,
            }

    resolution_info["libs_directive_used"] = bool(lib_names)
    resolution_info["parsed_lib_count"] = max(0, len(symbols) - len(_STANDARD_LIB_PINS))
    resolution_info["builtin_fallback_count"] = len(_STANDARD_LIB_PINS)
    return symbols, resolution_info


# Built-in two-pin symbols with no polarity: either pin may take either end.
_UNPOLARIZED_TWO_PIN = frozenset({
    "R", "C", "L", "INDUCTOR", "R_Small", "C_Small", "L_Small", "INDUCTOR_SMALL",
    "CRYSTAL", "Crystal", "SW_PUSH", "SW_Push",
})
# Half pin spans of the stock two-pin symbols across KiCad 4/5 libraries, in mils.
_TWO_PIN_HALF_SPANS = (100, 150, 200, 250, 300)


def _wire_runs(segments: list[tuple], junctions: list[tuple[int, int]]) -> dict:
    """Map each wire endpoint to one endpoint that stands for its wire run.

    Wires that meet end to end, or at a junction lying on one of them, are one
    run.  ``segments`` are (end, end) pairs and ``junctions`` points, in IU.
    """
    lead: dict[tuple[int, int], tuple[int, int]] = {}

    def find(k):
        while lead.setdefault(k, k) != k:
            k = lead[k]
        return k

    for a, b in segments:
        lead[find(a)] = find(b)
    for j in junctions:
        on = [a for a, b in segments if segment_hit_iu(j, a, b, 0)]
        for a in on[1:]:
            lead[find(a)] = find(on[0])
    return {k: find(k) for k in lead}


def _snap_pins_to_wires(components: list[dict], wires: list[dict],
                        occupied: list[dict], junctions: list[dict],
                        exact: list | tuple = ()) -> None:
    """Snap built-in fallback pins to nearby free wire endpoints.

    Legacy KiCad standard library pin offsets vary between versions (±100, ±150,
    ±200, ±250 mils for R/C/L/D).  A pin of a component whose symbol came from
    the built-in table (``_pin_source == "builtin"``) that is not exactly on a wire
    endpoint may move to the free wire endpoint nearest to it among
    those within _MAX_SNAP_DIST of the component center, roughly in the pin's
    direction.

    A built-in pin that already sits on a power symbol, a parsed-library pin, a
    label, a no-connect marker (the ``occupied`` points: dicts with x, y, _sheet)
    or a junction is where the drawing connects it, and stays.  That holds for
    a junction with no wire under it too: it marks the pin of a part that has
    no pins here.  Another built-in pin at the same point does not count:
    built-in offsets are wrong often enough that such a meeting is an accident.

    An unpolarized two-pin symbol with both pins off every connection is first
    fitted whole: along the horizontal and the vertical through its centre, at
    each stock half span, both pins must land exactly on two free wire endpoints.
    The fit is used only when exactly one such placement exists, its two
    endpoints are not on one wire run (which would short the part to itself)
    and no other component's fit wants either endpoint.

    A wire endpoint held by a parsed-library pin, a built-in pin that sits on
    it, a power symbol or one of the ``occupied`` points is never a target.  Each
    free endpoint takes at most one pin: when several pins want the same endpoint
    the nearest pin wins (ties in component order) and the others stay where they
    are.  A pin that stays on its connection takes part with the endpoint it
    would otherwise have moved to and, when it wins, keeps that endpoint empty.
    A pin nearer to an endpoint that went to a fitted part than to any free
    endpoint moves only to another endpoint of the same wire run, and otherwise
    stays.  Pins from parsed libraries are where KiCad puts them and never move.

    The built-in components in ``exact`` have the pins of their own library symbol:
    they are treated as parsed-library pins, which hold their points and never move.
    """
    _MAX_SNAP_DIST = 12.0  # mm (~470 mils) — covers all standard symbols
    def key(x, y):
        return (to_iu(x), to_iu(y))

    exact_ids = {id(comp) for comp in exact}

    def guessed(comp):
        # pins whose offsets come from the built-in table of common positions
        return comp.get("_pin_source") == "builtin" and id(comp) not in exact_ids

    wire_eps_by_sheet: dict[int, set[tuple[int, int]]] = {}
    for w in wires:
        sheet = w.get("_sheet", 0)
        for x, y in ((w["x1"], w["y1"]), (w["x2"], w["y2"])):
            wire_eps_by_sheet.setdefault(sheet, set()).add(key(x, y))

    held: dict[int, set[tuple[int, int]]] = {}
    for comp in components:
        sheet = comp.get("_sheet", 0)
        if comp.get("type") in ("power_symbol", "power_flag", "flag"):
            held.setdefault(sheet, set()).add(key(comp["x"], comp["y"]))
        elif not guessed(comp):
            for pin in comp.get("pins") or []:
                held.setdefault(sheet, set()).add(key(pin["x"], pin["y"]))
        else:
            # a built-in pin already on a wire end holds it too
            for pin in comp.get("pins") or []:
                sk = key(pin["x"], pin["y"])
                if sk in wire_eps_by_sheet.get(sheet, ()):
                    held.setdefault(sheet, set()).add(sk)
    for pt in occupied:
        held.setdefault(pt.get("_sheet", 0), set()).add(key(pt["x"], pt["y"]))
    junction_pts = {(pt.get("_sheet", 0), key(pt["x"], pt["y"])) for pt in junctions}

    def connected(sheet, pin):
        # off a wire end, a held point is a power symbol, a library pin, a label or a marker
        sk = key(pin["x"], pin["y"])
        return (sk in wire_eps_by_sheet.get(sheet, ()) or sk in held.get(sheet, ())
                or (sheet, sk) in junction_pts)

    def sq_dist(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2

    runs: dict[int, dict] = {}

    def run_of(sheet, x, y):
        # the wire run of a wire endpoint, worked out for a sheet when first asked
        if sheet not in runs:
            runs[sheet] = _wire_runs(
                [(key(w["x1"], w["y1"]), key(w["x2"], w["y2"]))
                 for w in wires if w.get("_sheet", 0) == sheet],
                [k for s, k in junction_pts if s == sheet])
        return runs[sheet][key(x, y)]

    # whole-symbol fits: (component, sheet, the endpoints of its first and second pin)
    fits = []
    claims: dict[tuple[int, tuple[int, int]], int] = {}
    for comp in components:
        pins = comp.get("pins") or []
        if (not guessed(comp) or len(pins) != 2
                or comp.get("lib_id", "").split(":")[-1] not in _UNPOLARIZED_TWO_PIN):
            continue
        sheet = comp.get("_sheet", 0)
        if connected(sheet, pins[0]) or connected(sheet, pins[1]):
            continue
        cx, cy = comp["x"], comp["y"]
        wire_set = wire_eps_by_sheet.get(sheet, ())
        blocked = held.get(sheet, ())
        found = []
        for ax, ay in ((1, 0), (0, 1)):
            for half in _TWO_PIN_HALF_SPANS:
                low, high = ((_snap_mil(cx + sign * ax * half * _M),
                              _snap_mil(cy + sign * ay * half * _M)) for sign in (-1, 1))
                if all(key(*e) in wire_set and key(*e) not in blocked for e in (low, high)):
                    found.append(((ax, ay), low, high))
        if len(found) != 1:
            continue
        (ax, ay), low, high = found[0]
        if run_of(sheet, *low) == run_of(sheet, *high):
            # both pins on one wire run would short the part to itself
            continue
        # Along the symbol's own axis the first pin keeps its side.  Across it, a symbol
        # drawn with its first pin on top has that pin on the left, one drawn with it on
        # the left has it at the bottom, and so on round: measured against board pad
        # nets, this turn is right far more often than the opposite one.
        centre, first = key(cx, cy), key(pins[0]["x"], pins[0]["y"])
        ox, oy = first[0] - centre[0], first[1] - centre[1]
        side = ox * ax + oy * ay or oy * ax - ox * ay
        ends = (high, low) if side > 0 else (low, high)
        fits.append((comp, sheet, ends))
        for e in ends:
            claims[(sheet, key(*e))] = claims.get((sheet, key(*e)), 0) + 1
    fitted: set[tuple[int, tuple[int, int]]] = set()
    for comp, sheet, ends in fits:
        if any(claims[(sheet, key(*e))] != 1 for e in ends):
            continue
        for pin, (ex, ey) in zip(comp["pins"], ends):
            pin["x"] = ex
            pin["y"] = ey
            fitted.add((sheet, key(ex, ey)))
        comp["_pin_source"] = "snapped_to_wire"

    free_pts_by_sheet: dict[int, list[tuple[float, float]]] = {}
    for w in wires:
        sheet = w.get("_sheet", 0)
        for x, y in ((w["x1"], w["y1"]), (w["x2"], w["y2"])):
            if key(x, y) not in held.get(sheet, ()):
                free_pts_by_sheet.setdefault(sheet, []).append((x, y))

    # each built-in pin off every wire end and its nearest acceptable endpoint:
    # (distance from the pin, comp index, pin index, sheet, endpoint, whether the
    # pin sits on a connection and stays)
    wanted = []
    for ci, comp in enumerate(components):
        if not guessed(comp):
            continue
        if comp.get("type") in ("power_symbol", "power_flag", "flag"):
            continue
        sheet = comp.get("_sheet", 0)
        free_list = free_pts_by_sheet.get(sheet, [])
        cx, cy = comp["x"], comp["y"]
        for pi, pin in enumerate(comp.get("pins") or []):
            at = key(pin["x"], pin["y"])
            if at in wire_eps_by_sheet.get(sheet, ()):
                continue
            opx, opy = pin["x"] - cx, pin["y"] - cy
            best = None
            # acceptable endpoints a fitted part took: (squared distance, wire run)
            gone = []
            for wx, wy in free_list:
                dx = wx - cx
                dy = wy - cy
                if (dx * dx + dy * dy) ** 0.5 >= _MAX_SNAP_DIST:
                    continue
                # only endpoints roughly in the direction of the computed pin
                if not (dx * opx + dy * opy > 0 or (opx == 0 and opy == 0)):
                    continue
                if (sheet, key(wx, wy)) in fitted:
                    gone.append((sq_dist(at, key(wx, wy)), run_of(sheet, wx, wy)))
                    continue
                d = ((wx - pin["x"]) ** 2 + (wy - pin["y"]) ** 2) ** 0.5
                if best is None or d < best[0]:
                    best = (d, (wx, wy))
            if best is None:
                continue
            if gone:
                # When an endpoint that went to a fitted part is nearer than every free
                # one, the pin may go on only to an endpoint of that same wire run, which
                # is the same net; one on another run would join it to something else,
                # so there it stays.
                near = min(d2 for d2, _run in gone)
                if (near < sq_dist(at, key(*best[1]))
                        and run_of(sheet, *best[1]) not in {run for d2, run in gone if d2 == near}):
                    continue
            wanted.append((best[0], ci, pi, sheet, best[1], connected(sheet, pin)))

    # A pin that loses its endpoint does not fall back to a farther one: the
    # winner is the likelier owner and the loser's offset is likely wrong.
    # A pin that stays on its connection takes part and wins like any other,
    # without moving, so that its endpoint is not left for a farther pin.
    taken: set[tuple[int, tuple[int, int]]] = set()
    for _d, ci, pi, sheet, (wx, wy), stays in sorted(wanted, key=lambda w: w[:3]):
        end = (sheet, key(wx, wy))
        if end in taken:
            continue
        taken.add(end)
        if stays:
            continue
        comp = components[ci]
        pin = comp["pins"][pi]
        pin["x"] = _snap_mil(wx)
        pin["y"] = _snap_mil(wy)
        comp["_pin_source"] = "snapped_to_wire"


_STOCK_MISFIT_DIST = 7.62  # mm (300 mil); a wire end farther from the part is not taken for its own


def _stock_misfits(stock_parts: list[dict], components: list[dict], wires: list[dict],
                   occupied: list[dict], junctions: list[dict]) -> list[dict]:
    """The components of ``stock_parts`` whose drawing was made with another symbol.

    A library id names the stock symbol only as far as the drawing was made with it: an
    older or an edited library may have had the pins elsewhere.  Such a drawing leaves a
    stock pin on nothing and the wire that was drawn to the pin ending in the air beside
    the part.  A part is a misfit when one of its visible pins that can connect has nothing
    at its point while, on its sheet, a loose wire end lies within _STOCK_MISFIT_DIST of
    the rectangle around its pins (the distances along the two axes added).

    A pin has something at its point when a wire ends or passes there, or when a junction,
    a label, a no-connect marker (the ``occupied`` points), a power symbol or a pin of
    another component is there.  A wire end is loose when no second wire ends or passes
    there and none of those, and no pin at all, is at it.
    """
    if not stock_parts:
        return []

    def key(x, y):
        return (to_iu(x), to_iu(y))

    segments: dict[int, list[tuple]] = {}
    for w in wires:
        segments.setdefault(w.get("_sheet", 0), []).append(
            (key(w["x1"], w["y1"]), key(w["x2"], w["y2"])))
    marked: dict[int, set[tuple[int, int]]] = {}
    for pt in list(occupied) + list(junctions):
        marked.setdefault(pt.get("_sheet", 0), set()).add(key(pt["x"], pt["y"]))
    # the components with a pin at a point
    pins_at: dict[int, dict[tuple[int, int], set[int]]] = {}
    for comp in components:
        sheet = comp.get("_sheet", 0)
        if comp.get("type") in ("power_symbol", "power_flag", "flag"):
            marked.setdefault(sheet, set()).add(key(comp["x"], comp["y"]))
        for pin in comp.get("pins") or []:
            pins_at.setdefault(sheet, {}).setdefault(key(pin["x"], pin["y"]), set()).add(id(comp))

    def wires_at(sheet, pt):
        return sum(1 for a, b in segments.get(sheet, ()) if segment_hit_iu(pt, a, b, 0))

    reach = to_iu(_STOCK_MISFIT_DIST)
    misfits = []
    for comp in stock_parts:
        sheet = comp.get("_sheet", 0)
        points = [key(pin["x"], pin["y"]) for pin in comp["pins"]]
        if not any(not pin.get("hidden") and pin.get("type") != "unconnected"
                   and at not in marked.get(sheet, ())
                   and not pins_at[sheet][at] - {id(comp)}
                   and not wires_at(sheet, at)
                   for pin, at in zip(comp["pins"], points)):
            continue
        left, right = min(x for x, _y in points), max(x for x, _y in points)
        top, bottom = min(y for _x, y in points), max(y for _x, y in points)
        for end in {end for segment in segments.get(sheet, ()) for end in segment}:
            away = max(left - end[0], 0, end[0] - right) + max(top - end[1], 0, end[1] - bottom)
            if (away <= reach
                    and end not in marked.get(sheet, ()) and end not in pins_at[sheet]
                    and wires_at(sheet, end) == 1):
                misfits.append(comp)
                break
    return misfits


_AR_LINE = re.compile(r'AR\s+Path="([^"]*)"\s+Ref="([^"]*)"\s+Part="([^"]*)"')


_STANDARD_FIELDS = ("Reference", "Value", "Footprint", "Datasheet")


def apply_instance_reference(components: list[dict], inst_path: str) -> None:
    """Pop each component's ``_ar`` records and take the reference and unit of the sheet
    instance *inst_path*. KiCad 5 keys them by the sheet timestamp path without the root,
    then the symbol's own timestamp."""
    for c in components:
        ar = c.pop("_ar", None)
        if ar and inst_path:
            hit = ar.get((inst_path + "/" + c.get("uuid", "")).upper())
            if hit:
                c["reference"] = hit[0]
                try:
                    c["unit"] = int(hit[1])
                except ValueError:
                    pass


# KiCad 5's bus label: a text with no white space that ends in a range
# (netlist_object.cpp, busLabelRe).  A label's text is stripped when it is read, so white
# space around it does not count here; KiCad keeps it and reads a plain label.
_BUS_LABEL = re.compile(r"(\S+)\[(\d+)\.+(\d+)\]\Z")


def is_legacy_bus_label(lbl: dict) -> bool:
    """True for a label or sheet pin whose text KiCad 5 reads as a bus, "D[0..7]"."""
    return bool(_BUS_LABEL.match(lbl.get("_bare_name") or lbl["name"]))


def legacy_bus_ties(labels: list[dict], bus_wires: list[dict], junctions: list[dict]) -> list[list]:
    """The labels KiCad 5 joins through bus labels, as lists of label keys that are one net.

    KiCad 5 (netlist_object_list.cpp, BuildNetListInfo) turns a bus label "D[0..7]" into one
    member per index, D0 to D7, and never into a label of its own
    (netlist_object.cpp, ConvertBusToNetListItems).  Bus lines that share an end point, or
    that a junction or a bus label lies on, are one bus.  A bus label lying on it, and a bus
    sheet pin at an end of one of its lines or at a junction on one, put their members on
    it, and two members of one bus with the same index are one net whatever their names
    (connectBusLabels).  Apart from that a bus label's member is a label of its name on its
    sheet, and a global one also joins the global members of that name on every sheet
    (labelConnect); a sheet pin's member is no label of the sheet the pin is drawn on, it
    joins the hierarchical label or member of that name in the pin's sheet
    (sheetLabelConnect).  A bus entry joins nothing.

    A key is ``(name, sheet index)`` for what carries that name on one sheet, or the
    namespaced name of a hierarchical label or sheet pin, as ``build_net_map`` keys them.
    """
    def unions():
        parent: dict = {}

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            parent[find(a)] = find(b)

        return find, union

    # The buses of each sheet.  A node is a line or a point of a sheet.
    bus_of, join_bus = unions()
    lines: dict[int, list] = {}  # sheet -> [(end, end, node)]
    ends = set()  # (sheet, point): where a sheet pin meets a bus
    for n, w in enumerate(bus_wires):
        sheet = w.get("_sheet", 0)
        a = (to_iu(w["x1"]), to_iu(w["y1"]))
        b = (to_iu(w["x2"]), to_iu(w["y2"]))
        lines.setdefault(sheet, []).append((a, b, ("line", n)))
        for pt in (a, b):
            join_bus((sheet, pt), ("line", n))
            ends.add((sheet, pt))

    def join_lines_under(sheet, pt):
        under = [node for a, b, node in lines.get(sheet, ()) if segment_hit_iu(pt, a, b, 0)]
        for node in under:
            join_bus((sheet, pt), node)
        return bool(under)

    for j in junctions:
        sheet = j.get("_sheet", 0)
        pt = (to_iu(j["x"]), to_iu(j["y"]))
        if join_lines_under(sheet, pt):
            ends.add((sheet, pt))
    bus_labels = []
    for lbl in labels:
        m = _BUS_LABEL.match(lbl.get("_bare_name") or lbl["name"])
        if m:
            sheet = lbl.get("_sheet", 0)
            pt = (to_iu(lbl["x"]), to_iu(lbl["y"]))
            if lbl.get("_is_sheet_pin"):
                on_bus = (sheet, pt) in ends
            else:
                on_bus = join_lines_under(sheet, pt)
            bus_labels.append((lbl, m, sheet, pt, on_bus))

    # The members.  A node is a label key, an index of a bus, or a name among the global
    # members.
    net_of, join = unions()
    keys: dict = {}  # the label keys, in the order of the labels
    for lbl, m, sheet, pt, on_bus in bus_labels:
        lo, hi = sorted((int(m.group(2)), int(m.group(3))))
        ns = lbl.get("_hier_ns") or ""
        for index in range(lo, hi + 1):
            name = m.group(1) + str(index)
            nodes = []
            if not lbl.get("_is_sheet_pin"):
                nodes.append((name, sheet))
            # Without a namespace the name alone would be the key of the global labels.
            if lbl["type"] == "hierarchical_label" and ns:
                nodes.append(ns + "/" + name)
            keys.update(dict.fromkeys(nodes))
            if lbl["type"] == "global_label":
                nodes.append(("global", name))
            if on_bus:
                nodes.append(("bus", bus_of((sheet, pt)), index))
            for node in nodes[1:]:
                join(nodes[0], node)

    groups: dict = {}
    for k in keys:
        groups.setdefault(net_of(k), []).append(k)
    return [g for g in groups.values() if len(g) > 1]


def walk_legacy_sheets(path: str, diagnostics: list, source: str):
    """Yield ``(sheet_path, inst_path, parsed, human_path)`` for every instance of every
    sheet below the root, breadth first; *parsed* is :func:`_parse_legacy_single_sheet`'s
    tuple, *human_path* KiCad's readable sheet path ("/", "/Power/": the sheet names below
    the root, each escaped as a net name, between plain separators). A sheet naming one of
    its own ancestors is skipped with one diagnostic, and so is a sheet file that does not
    exist. A sheet file with unresolved merge-conflict markers gets one diagnostic."""
    to_parse = [(str(Path(path).resolve()), "", (), "/")]
    parsed = set()
    skipped = set()
    scanned = set()
    while to_parse:
        sheet_path, inst_path, ancestors, human_path = to_parse.pop(0)
        if (sheet_path, inst_path) in parsed:
            continue
        parsed.add((sheet_path, inst_path))
        if sheet_path not in scanned:
            scanned.add(sheet_path)
            # Before the parse, which a marker line inside a wire item can stop
            with open(sheet_path, "r", encoding="utf-8", errors="replace") as f:
                conflict = conflict_problem(f.read(), legacy=True)
            if conflict:
                record(diagnostics, source,
                       ValueError(f"{os.path.basename(sheet_path)}: {conflict}"), CONFLICT_EFFECT)
        result = _parse_legacy_single_sheet(sheet_path)
        yield sheet_path, inst_path, result, human_path
        for missing in result[7]:
            if missing not in skipped:
                skipped.add(missing)
                record(diagnostics, source,
                       FileNotFoundError(f"sheet file {os.path.basename(missing)} named in "
                                         f"{os.path.basename(sheet_path)} does not exist"),
                       "missing sheet skipped")
        chain = ancestors + (sheet_path,)
        for sub_path, sub_ts, sub_name in result[5]:
            if sub_path in chain:
                if sub_path not in skipped:
                    skipped.add(sub_path)
                    record(diagnostics, source,
                           ValueError(f"sheet file {os.path.basename(sheet_path)} includes its own "
                                      f"ancestor {os.path.basename(sub_path)}"),
                           "recursive sheet skipped")
                continue
            child_path = inst_path + "/" + sub_ts if sub_ts else inst_path
            if (sub_path, child_path) not in parsed:
                to_parse.append((sub_path, child_path, chain,
                                 human_path + net_name_escape(sub_name) + "/"))


def read_legacy_symbols(path: str, recursive: bool = True) -> list[dict]:
    """One record per placed symbol of every sheet instance: reference and unit as the
    instance's ``AR`` record sets them, ``lib_id``, ``uuid``, ``fields`` (name -> text,
    file order, empty ones included) and ``source_file``. With *recursive* False only
    the root sheet."""
    out = []
    for sheet_path, inst_path, parsed, _human_path in walk_legacy_sheets(
            path, [], "schematic.legacy_reader.read_legacy_symbols"):
        if not recursive and inst_path:
            continue
        components = parsed[0]
        apply_instance_reference(components, inst_path)
        for c in components:
            fields = dict(c.get("_fields", {}))
            fields["Reference"] = c["reference"]
            out.append({"reference": c["reference"], "unit": c.get("unit", 1),
                        "lib_id": c["lib_id"], "uuid": c.get("uuid", ""),
                        "fields": fields, "source_file": sheet_path})
    return out


# The angle a `.kicad_sch` file gives the same item (KiCad's legacy importer and its writer):
# a local label counts its orientation field in quarter turns; a global or hierarchical label
# stores 0 for text left of the anchor and 2 for text right of it; a sheet pin takes the angle
# of the sheet side it sits on.
_LABEL_ANGLE = {"0": 0, "1": 90, "2": 180, "3": 270}
_PORT_LABEL_ANGLE = {"0": 180, "1": 90, "2": 0, "3": 270}
_SHEET_PIN_ANGLE = {"L": 180, "R": 0, "T": 90, "B": 270}


def _parse_legacy_single_sheet(path: str) -> tuple:
    """Parse a single legacy .sch file and return raw extracted data.

    Returns: (components, wires, labels, junctions, no_connects, sub_sheet_paths, lib_lines,
    missing_sheets, bus_wires) where sub_sheet_paths is a list of (resolved path, sheet
    timestamp, sheet name) for $Sheet references, lib_lines is a list of raw 'LIBS:...' lines
    from the file header, missing_sheets lists the absolute path of each sheet file named
    that does not exist, and bus_wires holds the bus lines, shaped as wires.
    Sheet pins come back as hierarchical labels carrying ``_sheet_uuid``; a component's
    ``AR`` records come back as ``_ar`` = {upper-cased path: (reference, unit)}.
    """
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    components = []
    wires = []
    labels = []
    junctions = []
    no_connects = []
    sub_sheet_paths = []
    missing_sheets = []
    bus_wires = []

    MIL_TO_MM = _MIL_MM
    base_dir = Path(path).parent

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        # Component block
        if line == "$Comp":
            comp = {
                "reference": "", "value": "", "lib_id": "", "footprint": "",
                "datasheet": "", "description": "", "mpn": "", "manufacturer": "",
                "digikey": "", "mouser": "", "lcsc": "", "element14": "",
                "x": 0, "y": 0, "angle": 0,
                "mirror_x": False, "mirror_y": False,
                "uuid": "", "in_bom": True, "dnp": False, "on_board": True,
                "pin_uuids": {}, "pins": [], "type": "other",
            }
            i += 1
            while i < len(lines) and lines[i].strip() != "$EndComp":
                cl = lines[i].strip()

                # L Library:Symbol Reference
                if cl.startswith("L "):
                    parts = cl.split()
                    if len(parts) >= 3:
                        # KiCad writes spaces in these two tokens as `~`
                        comp["lib_id"] = parts[1].replace("~", " ")
                        comp["reference"] = parts[2].replace("~", " ")

                # U unit convert timestamp
                elif cl.startswith("U "):
                    parts = cl.split()
                    if len(parts) >= 4:
                        comp["uuid"] = parts[3]
                        try:
                            comp["unit"] = int(parts[1])
                        except (ValueError, IndexError):
                            pass
                        try:
                            comp["_body_style"] = int(parts[2])
                        except ValueError:
                            pass

                # AR Path="/<sheet ts>/.../<symbol ts>" Ref="R10"  Part="1"
                elif cl.startswith("AR "):
                    am = _AR_LINE.match(cl)
                    if am:
                        comp.setdefault("_ar", {})[am.group(1).upper()] = (am.group(2), am.group(3))

                # P x y
                elif cl.startswith("P "):
                    parts = cl.split()
                    if len(parts) >= 3:
                        comp["x"] = _snap_mil(int(parts[1]) * MIL_TO_MM)
                        comp["y"] = _snap_mil(int(parts[2]) * MIL_TO_MM)

                # F N "value" orientation x y size flags visibility hjustify [font [italic bold]]
                elif cl.startswith("F "):
                    # Parse field: F N "value" ...
                    fm = _FIELD_HEAD.match(cl)
                    fq = _quoted(cl, fm.end()) if fm else None
                    if fq:
                        field_num = int(fm.group(1))
                        field_val, field_end = fq
                        if field_num < len(_STANDARD_FIELDS):
                            field_val = field_val.strip(MANDATORY_STRIP)
                            comp.setdefault("_fields", {})[_STANDARD_FIELDS[field_num]] = field_val
                        else:
                            at = cl.find('"', field_end)
                            nm = _quoted(cl, at) if at >= 0 else None
                            comp.setdefault("_fields", {})[nm[0] if nm and nm[0] else f"Field{field_num}"] = field_val
                        if field_num == 0:
                            comp["reference"] = field_val
                        elif field_num == 1:
                            comp["value"] = field_val
                        elif field_num == 2:
                            comp["footprint"] = field_val
                        elif field_num == 3:
                            comp["datasheet"] = field_val
                        # Fields 4+ are custom — try to capture them
                        elif field_num >= 4 and field_val:
                            # Check if the field has a name after the positional data
                            # Format: F N "value" H x y size flags visibility hjustify "FieldName"
                            # the name is the next quoted string; the attributes between are unquoted
                            name_at = cl.find('"', field_end)
                            name_match = _quoted(cl, name_at) if name_at >= 0 else None
                            fname = name_match[0] if name_match else f"Field{field_num}"
                            if name_match:
                                fl = normalize_field_name(fname)
                                if fl in MPN_FIELD_ALIASES_PRIMARY:
                                    # Final wave fix: a blank primary may still SET
                                    # an unset mpn (old last-wins behaviour for
                                    # blank-only symbols) but may not OVERWRITE a
                                    # populated one.
                                    if field_val.strip() or not comp.get("mpn"):
                                        comp["mpn"] = field_val
                                elif fl in MPN_FIELD_ALIASES_GENERIC:
                                    if not (comp.get("mpn") or "").strip():
                                        comp["mpn"] = field_val
                                elif fl in _MANUFACTURER_KEYS:
                                    comp["manufacturer"] = field_val
                                elif fl in DIGIKEY_FIELD_ALIASES:
                                    comp["digikey"] = field_val
                                elif fl in _MOUSER_KEYS:
                                    comp["mouser"] = field_val
                                elif fl in _LCSC_KEYS:
                                    comp["lcsc"] = field_val
                                elif fl in _ELEMENT14_KEYS:
                                    comp["element14"] = field_val
                                elif fl == "dnp":
                                    comp["dnp"] = field_val.strip() not in ("", "0", "false")
                                elif fl in ("note", "notes", "comment"):
                                    if any(dnp_kw in field_val.upper() for dnp_kw in ("DNP", "DO NOT POPULATE", "DO NOT PLACE")):
                                        comp["dnp"] = True
                                elif fl in ("description", "desc"):
                                    comp["description"] = field_val
                            # Track generic-named fields for positional fallback
                            if re.match(r'^Field\d+$', fname):
                                comp.setdefault("_generic_fields", {})[fname] = field_val

                # Orientation matrix line (after position line): four signed ints
                # a b c d; the 3-token redundant position line never matches.
                elif _MATRIX_LINE.match(cl):
                    a, b, c, d = [int(p) for p in cl.split()]
                    comp["transform_matrix"] = (a, b, c, d)
                    orient = _LEGACY_ORIENTATION.get((a, b, c, d))
                    if orient:
                        comp["angle"], comp["mirror_x"], comp["mirror_y"] = orient

                i += 1
            # Positional fallback for generic field names (Field1=manufacturer, Field2=MPN)
            gf = comp.pop("_generic_fields", {})
            if not comp.get("mpn") and gf:
                if "Field2" in gf and gf["Field2"]:
                    comp["mpn"] = gf["Field2"]
                if not comp.get("manufacturer") and "Field1" in gf and gf["Field1"]:
                    comp["manufacturer"] = gf["Field1"]

            # Legacy power symbol detection: #PWR/#FLG refs or library named "power"
            lib_prefix = comp["lib_id"].split(":")[0].lower()
            is_power = (comp["reference"].startswith("#")
                        or lib_prefix == "power"
                        or lib_prefix.endswith("_power"))
            # Check value field for DNP indication
            if not comp["dnp"] and comp["value"].upper() in ("DNP", "DO NOT POPULATE", "DO NOT PLACE", "NP"):
                comp["dnp"] = True
            comp["type"] = classify_component(comp["reference"], comp["lib_id"], comp["value"], is_power, comp.get("footprint", ""),
                                              description=comp.get("description", ""))
            components.append(comp)

        # Hierarchical sheet block — subsheet filename, timestamp and pins
        elif line == "$Sheet":
            sheet_file = None
            sheet_name = ""
            sheet_ts = ""
            sheet_pins = []
            i += 1
            while i < len(lines) and lines[i].strip() != "$EndSheet":
                sl = lines[i].strip()
                # F1 "filename.sch" size — the sheet filename field
                sq = _quoted(sl, 2) if re.match(r'F1\s', sl) else None
                if sq and sq[0].strip(MANDATORY_STRIP).endswith(".sch"):
                    sheet_file = sq[0].strip(MANDATORY_STRIP)
                nq = _quoted(sl, 2) if re.match(r'F0\s', sl) else None
                if nq:
                    sheet_name = nq[0]
                um = re.match(r'U\s+([0-9A-Fa-f]+)', sl)
                if um:
                    sheet_ts = um.group(1).upper()
                # F<n> "NAME" shape side x y size, n >= 2 — a sheet pin
                pm = _FIELD_HEAD.match(sl)
                pq = _quoted(sl, pm.end()) if pm and int(pm.group(1)) >= 2 else None
                if pq:
                    rest = sl[pq[1]:].split()
                    try:
                        sheet_pins.append((pq[0], int(rest[2]), int(rest[3]),
                                           _SHEET_PIN_ANGLE.get(rest[1], 0)))
                    except (ValueError, IndexError):
                        pass
                i += 1
            for pin_name, px, py, pin_angle in sheet_pins:
                # A '/' in the pin name is part of the net's name, as in a label (below)
                labels.append({"name": net_name_escape(pin_name), "type": "hierarchical_label",
                               "x": _snap_mil(px * MIL_TO_MM), "y": _snap_mil(py * MIL_TO_MM),
                               "angle": pin_angle, "_sheet_uuid": sheet_ts})
            if sheet_file:
                # KiCad stores a sheet file name with '/' separators (SCH_SHEET::SetFileName)
                sub_path = base_dir / sheet_file.replace("\\", "/")
                if os.path.exists(sub_path):
                    sub_sheet_paths.append((str(sub_path.resolve()), sheet_ts, sheet_name))
                else:
                    missing_sheets.append(os.path.abspath(sub_path))

        # Wire
        elif line.split()[:3] == ["Wire", "Wire", "Line"]:
            i += 1
            if i < len(lines):
                parts = lines[i].strip().split()
                if len(parts) >= 4:
                    wires.append({
                        "x1": _snap_mil(int(parts[0]) * MIL_TO_MM),
                        "y1": _snap_mil(int(parts[1]) * MIL_TO_MM),
                        "x2": _snap_mil(int(parts[2]) * MIL_TO_MM),
                        "y2": _snap_mil(int(parts[3]) * MIL_TO_MM),
                    })

        # Bus line.  A bus entry ("Entry Wire Line", "Entry Bus Bus") is drawing only in
        # KiCad 5 and is not read.
        elif line.split()[:3] == ["Wire", "Bus", "Line"]:
            # The next line holds the two ends.  A line that is not four integers is left
            # to be read as what it is.
            try:
                x1, y1, x2, y2 = (_snap_mil(int(v) * MIL_TO_MM) for v in lines[i + 1].split())
            except (IndexError, ValueError):
                pass
            else:
                i += 1
                bus_wires.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2})

        # Junction / Connection
        elif line.startswith("Connection ~"):
            parts = line.split()
            if len(parts) >= 4:
                junctions.append({
                    "x": _snap_mil(int(parts[2]) * MIL_TO_MM),
                    "y": _snap_mil(int(parts[3]) * MIL_TO_MM),
                })

        # No-connect
        elif line.startswith("NoConn ~"):
            parts = line.split()
            if len(parts) >= 4:
                no_connects.append({
                    "x": _snap_mil(int(parts[2]) * MIL_TO_MM),
                    "y": _snap_mil(int(parts[3]) * MIL_TO_MM),
                })

        # Labels. A '/' in the text is part of the net's name: KiCad names a label's net
        # EscapeString(text, CTX_NETNAME) (sch_label.cpp, SCH_LABEL_BASE), and its legacy
        # importer keeps the '/' in the text (sch_io_kicad_legacy.cpp, loadText).
        elif line.startswith("Text Label "):
            parts = line.split()
            if len(parts) >= 5:
                x = _snap_mil(int(parts[2]) * MIL_TO_MM)
                y = _snap_mil(int(parts[3]) * MIL_TO_MM)
                # Next line is the label text
                i += 1
                if i < len(lines):
                    name = net_name_escape(lines[i].strip())
                    labels.append({"name": name, "type": "label", "x": x, "y": y,
                                   "angle": _LABEL_ANGLE.get(parts[4], 0)})

        elif line.startswith("Text GLabel "):
            parts = line.split()
            if len(parts) >= 5:
                x = _snap_mil(int(parts[2]) * MIL_TO_MM)
                y = _snap_mil(int(parts[3]) * MIL_TO_MM)
                i += 1
                if i < len(lines):
                    name = net_name_escape(lines[i].strip())
                    labels.append({"name": name, "type": "global_label", "x": x, "y": y,
                                   "angle": _PORT_LABEL_ANGLE.get(parts[4], 0)})

        elif line.startswith("Text HLabel "):
            parts = line.split()
            if len(parts) >= 5:
                x = _snap_mil(int(parts[2]) * MIL_TO_MM)
                y = _snap_mil(int(parts[3]) * MIL_TO_MM)
                i += 1
                if i < len(lines):
                    name = net_name_escape(lines[i].strip())
                    labels.append({"name": name, "type": "hierarchical_label", "x": x, "y": y,
                                   "angle": _PORT_LABEL_ANGLE.get(parts[4], 0)})

        i += 1

    # Collect LIBS: directives from header for lib resolution
    lib_lines = [l.strip() for l in lines if l.strip().startswith("LIBS:")]

    return (components, wires, labels, junctions, no_connects, sub_sheet_paths, lib_lines,
            missing_sheets, bus_wires)
