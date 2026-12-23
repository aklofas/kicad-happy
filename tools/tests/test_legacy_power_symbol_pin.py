"""Where a KiCad 5 power symbol names its net: at its pin or at its origin.

KiCad connects a symbol at its pins only (KiCad 5.1.9 source, eeschema/sch_component.cpp
GetConnectionPoints and GetNetListItem).  The reader follows it for a one-pin power symbol that the
project's symbol cache holds under the symbol's own library id; every other power symbol names the
net at its origin, because its library need not be the copy the sheet was drawn with."""
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic  # noqa: E402

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
TABLE = ('(sym_lib_table\n  (lib (name brd)(type Legacy)(uri ${KIPRJMOD}/brd.lib)(options "")(descr ""))\n)\n')
AT_PIN, AT_ORIGIN = "R1", "R2"


def symbol(name, pins, flag="P", prefix="#PWR"):
    """A .lib symbol with *pins* as (number, name, x, y)."""
    return (f'DEF {name} {prefix} 0 0 Y Y 1 F {flag}\nF0 "{prefix}" 0 0 50 H I C CNN\nDRAW\n'
            + "".join(f"X {pin_name} {number} {x} {y} 0 U 50 50 1 1 W\n" for number, pin_name, x, y in pins)
            + "ENDDRAW\nENDDEF\n")


def ground(name, y=100, **kw):
    return symbol(name, [("1", "GND", 0, y)], **kw)


# a one-pin part whose pin is at its origin
PAD = ('DEF brd_PAD R 0 0 Y Y 1 F N\nF0 "R" 0 0 50 H V C CNN\nDRAW\n'
       "X ~ 1 0 0 0 U 50 50 1 1 P\nENDDRAW\nENDDEF\n")


def part(lib_id, ref, value, x, y, ts):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 {ts}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "{value}" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def wire(y):
    return f"Wire Wire Line\n\t4000 {y} 5000 {y}\n"


def analyze(power, cache=None, files=None):
    """The analysis of a sheet with the symbol *power* at (4000, 3000): R1 is wired to the point
    100 mil above the symbol's origin, R2 to the origin."""
    text = {"t.sch": HEAD + power + part("brd:PAD", AT_PIN, "1k", 5000, 2900, "5F000002")
            + part("brd:PAD", AT_ORIGIN, "1k", 5000, 3000, "5F000003")
            + wire(2900) + wire(3000) + "$EndSCHEMATC\n", **(files or {})}
    if cache is not None:
        text["t-cache.lib"] = LIB_HEAD + PAD + cache
    with tempfile.TemporaryDirectory() as tmp:
        for name, content in text.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(content)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))


def part_nets(result):
    """{part: its net} for R1 and R2."""
    return {pin["component"]: name for name, net in result["nets"].items() for pin in net["pins"]
            if pin["component"] in (AT_PIN, AT_ORIGIN)}


def nets_of(power, cache=None, files=None):
    return part_nets(analyze(power, cache, files))


def keys(value):
    """Every dict key in *value*, at any depth."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from keys(item)


GND = part("brd:GND", "#PWR01", "GND", 4000, 3000, "5F000001")
LIBRARY = LIB_HEAD + ground("GND") + PAD.replace("brd_PAD", "PAD")


class LegacyPowerSymbolAtPin(unittest.TestCase):
    def assert_at_pin(self, nets):
        self.assertEqual(nets[AT_PIN], "GND")
        self.assertNotEqual(nets[AT_ORIGIN], "GND")

    def assert_no_internal_key(self, result):
        self.assertEqual([key for key in keys(result) if str(key).startswith("_in_cache")], [])

    def assert_at_origin(self, nets, name="GND"):
        self.assertEqual(nets[AT_ORIGIN], name)
        self.assertNotEqual(nets[AT_PIN], name)

    def test_pin_off_origin_names_the_wire(self):
        # as the cache spells the id, as early KiCad 5 caches do, and a KiCad 4 id without a library
        for lib_id, name in (("brd:GND", "brd_GND"), ("brd:GND", "brd:GND"), ("GND", "GND")):
            with self.subTest(name):
                result = analyze(part(lib_id, "#PWR01", "GND", 4000, 3000, "5F000001"), ground(name))
                self.assert_at_pin(part_nets(result))
                self.assert_no_internal_key(result)

    def test_project_library_with_the_cached_pin_names_the_wire(self):
        # the sym-lib-table library supplies the part; the cache holds the same symbol
        result = analyze(GND, ground("brd_GND"), {"sym-lib-table": TABLE, "brd.lib": LIBRARY})
        self.assert_at_pin(part_nets(result))
        self.assert_no_internal_key(result)

    def test_project_library_the_cache_does_not_back_keeps_origin(self):
        for label, cache in (("not in the cache", ""), ("pin elsewhere", ground("brd_GND", y=200))):
            with self.subTest(label):
                self.assert_at_origin(
                    nets_of(GND, cache, {"sym-lib-table": TABLE, "brd.lib": LIBRARY}))

    def test_alias_the_cache_does_not_hold_keeps_origin(self):
        # the project library defines both names in one symbol; the cache holds only the other one
        library = LIBRARY.replace("\nF0 \"#PWR\"", "\nALIAS EARTH\nF0 \"#PWR\"", 1)
        files = {"sym-lib-table": TABLE, "brd.lib": library}
        self.assert_at_pin(nets_of(GND, ground("brd_GND"), files))
        self.assert_at_origin(nets_of(part("brd:EARTH", "#PWR01", "EARTH", 4000, 3000, "5F000001"),
                                      ground("brd_GND"), files), "EARTH")

    def test_folder_library_beside_a_cache_keeps_origin(self):
        self.assert_at_origin(nets_of(GND, "", {"brd.lib": LIBRARY}))

    def test_stock_symbol_unchanged(self):
        self.assert_at_origin(nets_of(GND, ground("brd_GND", y=0)))

    def test_symbol_without_pins_uses_origin(self):
        self.assert_at_origin(nets_of(GND, symbol("brd_GND", [])))

    def test_no_cache_keeps_origin(self):
        self.assert_at_origin(nets_of(GND, None, {"brd.lib": LIBRARY}))

    def test_bare_name_match_keeps_origin(self):
        self.assert_at_origin(nets_of(part("power:GND", "#PWR01", "GND", 4000, 3000, "5F000001"),
                                      ground("GND")))

    def test_unflagged_symbol_keeps_origin(self):
        # the Value is `~`: placed at the pin it would take the wire's name away
        nets = nets_of(part("brd:GND", "#GND1", "~", 4000, 3000, "5F000001"), ground("brd_GND", flag="N"))
        self.assert_at_origin(nets, "~")

    def test_multi_pin_part_keeps_origin(self):
        pins = [(str(n), f"P{n}", 0, 100 * n) for n in range(1, 10)]
        self.assert_at_origin(nets_of(part("brd:LT3042", "#U1", "LT3042", 4000, 3000, "5F000001"),
                                      symbol("brd_LT3042", pins, prefix="#U")), "LT3042")


if __name__ == "__main__":
    unittest.main()
