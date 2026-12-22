#!/usr/bin/env python3
"""Generate skills/kicad/scripts/schematic/legacy_stock_symbols.py from KiCad 5.1 symbol libraries.

Usage:
  python3 -I tools/gen_legacy_stock_symbols.py --commit SHA --output MODULE [--report FILE] SNAPSHOT_DIR...

Each SNAPSHOT_DIR holds ``Regulator_Linear.lib`` and ``Regulator_Switching.lib`` of the kicad-symbols
repository (https://gitlab.com/kicad/libraries/kicad-symbols) at one release tag and is named after
that tag; give them oldest first.  SHA is the commit of the last one.  The libraries are read as
data, with the analyzer's own library parser, so a row of the table is what the analyzer reads from
the library file itself.

A library id is kept when its pin data (number, name, electrical type, position, hidden flag) is
the same in every snapshot that holds it; an ALIAS is an id of its own with its symbol's pins.  An
id whose pins differ between two snapshots is left out, because a schematic does not say which
release it was drawn with.  A symbol with more than one unit or with an alternate body style is
left out too: the table has no place for either.

The same input gives the same output, byte for byte.  ``--report`` writes, per library, the number
of ids kept and each id left out with the reason.  Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "skills", "kicad", "scripts"))

from schematic.legacy_reader import _MIL_MM, _parse_legacy_lib  # noqa: E402

LIBRARIES = ("Regulator_Linear", "Regulator_Switching")
_WIDTH = 118

_DOCSTRING = '''\
"""Pin numbers, names, electrical types and positions of KiCad 5.1 stock regulator symbols, for KiCad 5
schematics whose own libraries are missing. Generated from `Regulator_Linear.lib` and
`Regulator_Switching.lib` of the KiCad symbol libraries (kicad-symbols {source}),
© the KiCad Libraries Team and contributors, licensed CC-BY-SA 4.0 with KiCad's exception for designs
that use the libraries (https://www.kicad.org/libraries/license/). Only pin data was taken; graphics,
fields and documentation were not. This file stays under that licence; see THIRD-PARTY-NOTICES.md.

Written by tools/gen_legacy_stock_symbols.py; change that, not this file.  An entry of `_SYMBOLS` is
(library, names, pins): the library ids `library:name` that share one set of pins.  A pin is (number,
name, electrical type, x, y, hidden); x and y are the pin's offset in mils as the library file has it,
and hidden says whether the library hides the pin.  A library id whose pins are not the same in every
release read is not here."""
'''

_TAIL = '''
STOCK_REGULATOR_PINS = {f"{library}:{name}": pins for library, names, pins in _SYMBOLS for name in names}
'''


def _pin_rows(sym_def: dict) -> tuple:
    return tuple((pin["number"], pin["name"], pin["type"],
                  round(pin["offset"][0] / _MIL_MM), round(pin["offset"][1] / _MIL_MM), pin["hidden"])
                 for pin in sym_def["pins"])


def _unsupported(sym_def: dict) -> str | None:
    if sym_def.get("unit_pins"):
        return "more than one unit"
    if "alt_pins" in sym_def:
        return "alternate body style"
    if not sym_def["pins"]:
        return "no pins"
    return None


def collect(snapshot_dirs: list) -> tuple:
    """-> ({library: {name: pin rows}}, {library: {name: why it is left out}})"""
    kept: dict = {}
    dropped: dict = {}
    for library in LIBRARIES:
        last: dict = {}     # name -> (tag, pin rows) of the newest snapshot that holds it
        out: dict = {}
        for folder in snapshot_dirs:
            tag = os.path.basename(os.path.normpath(folder))
            path = os.path.join(folder, library + ".lib")
            symbols = _parse_legacy_lib(path)
            if not symbols:
                raise SystemExit(f"{path}: not a readable KiCad 5 symbol library")
            for name, sym_def in symbols.items():
                reason = _unsupported(sym_def)
                rows = _pin_rows(sym_def)
                if reason is None and name in last and sorted(last[name][1]) != sorted(rows):
                    reason = f"pins differ between {last[name][0]} and {tag}"
                if reason is None:
                    last[name] = (tag, rows)
                else:
                    out.setdefault(name, reason)
        kept[library] = {name: rows for name, (_tag, rows) in last.items() if name not in out}
        dropped[library] = out
    return kept, dropped


def _packed(items: list, indent: str) -> str:
    """*items* joined by ", " in lines of at most _WIDTH characters, each after the first indented."""
    lines = [""]
    for i, item in enumerate(items):
        piece = item + ("," if i < len(items) - 1 else "")
        if lines[-1] and len(indent) + len(lines[-1]) + 1 + len(piece) > _WIDTH:
            lines.append("")
        lines[-1] += (" " if lines[-1] else "") + piece
    return ("\n" + indent).join(lines)


def _tuple_text(items: list, indent: str) -> str:
    return "(" + _packed(items, indent + " ") + ("," if len(items) == 1 else "") + ")"


def render(kept: dict, source: str) -> str:
    """The module text for {library: {name: pin rows}}; *source* names the releases read."""
    text = [_DOCSTRING.format(source=source), "\n_SYMBOLS = (\n"]
    for library in LIBRARIES:
        groups: dict = {}
        for name in sorted(kept.get(library, {})):
            groups.setdefault(kept[library][name], []).append(name)
        for rows, names in sorted(groups.items(), key=lambda group: group[1]):
            pins = ["(" + ", ".join(json.dumps(v) if isinstance(v, str) else repr(v) for v in row) + ")"
                    for row in rows]
            text.append(f"    ({json.dumps(library)},\n"
                        f"     {_tuple_text([json.dumps(n) for n in names], '     ')},\n"
                        f"     {_tuple_text(pins, '     ')}),\n")
    text.append(")\n")
    text.append(_TAIL)
    return "".join(text)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("snapshots", nargs="+", metavar="SNAPSHOT_DIR")
    parser.add_argument("--commit", required=True, help="commit of the last snapshot")
    parser.add_argument("--output", required=True, help="the module to write")
    parser.add_argument("--report", help="write the ids kept and left out, as JSON")
    args = parser.parse_args(argv)

    kept, dropped = collect(args.snapshots)
    tags = [os.path.basename(os.path.normpath(folder)) for folder in args.snapshots]
    releases = f"`{tags[0]}` to `{tags[-1]}`, last" if len(tags) > 1 else f"`{tags[0]}`,"
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(render(kept, f"{releases} commit `{args.commit}`"))
    if args.report:
        report = {"snapshots": tags, "commit": args.commit,
                  "libraries": {library: {"kept": sorted(kept[library]),
                                          "left_out": dict(sorted(dropped[library].items()))}
                                for library in LIBRARIES}}
        with open(args.report, "w", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, indent=1)
            f.write("\n")
    for library in LIBRARIES:
        print(f"{library}: {len(kept[library])} ids kept, {len(dropped[library])} left out", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
