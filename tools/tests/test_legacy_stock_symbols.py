"""KiCad 5 stock regulator symbols for schematics whose libraries are missing.

A part that no library of the project supplies and whose library id is, whole, one of the KiCad 5.1
`Regulator_Linear` / `Regulator_Switching` ids of the generated table gets that symbol's pins.  It
counts as built-in, its pins are the library's own and are not moved to wire ends, and they hold
their points against the pins of other built-in parts.  That is right for a drawing made with the
5.1 symbol; a part with a pin on nothing beside a loose wire end was drawn with another symbol of
that id and stays without pins.  The table is written by `tools/gen_legacy_stock_symbols.py`; the
generator is tested here on small libraries of its own, so no test needs the KiCad libraries.

Oracle for the pin positions asserted below: `Regulator_Linear.lib` and `Regulator_Switching.lib`
of kicad-symbols 5.1.0 to 5.1.12 (AMS1117-3.3 is an ALIAS of AP1117-15: GND 1 at 0 -300, VO 2 at
300 0, VI 3 at -300 0; LM3150MH has hidden power-input pins 9 and 15 named SGND at -100 -600, under
the visible pin 5)."""
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic  # noqa: E402
from schematic.legacy_reader import (  # noqa: E402
    _LEGACY_PIN_TYPE_MAP, _parse_legacy_lib, _stock_misfits, _stock_symbol)
from schematic import legacy_stock_symbols  # noqa: E402
from tools import gen_legacy_stock_symbols as gen  # noqa: E402

MIL = 0.0254
HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
AMS = "Regulator_Linear:AMS1117-3.3"
# where the 5.1 library puts the pins of a part at 4000 3000 (the sheet's y grows downwards)
AMS_PINS = {"1": (4000, 3300), "2": (4300, 3000), "3": (3700, 3000)}
# the same three pins 100 mil further out, as another library might have them
OTHER_LIB = """DEF {name} U 0 10 Y Y 1 F N
F0 "U" 0 0 50 H V C CNN
DRAW
X GND 1 0 -400 100 U 50 50 1 1 W
X VO 2 400 0 100 L 50 50 1 1 w
X VI 3 -400 0 100 R 50 50 1 1 W
ENDDRAW
ENDDEF
"""
OTHER_PINS = {"1": (4000, 3400), "2": (4400, 3000), "3": (3600, 3000)}


def comp(lib_id, ref, x=4000, y=3000, ts="5F000001"):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 {ts}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "V" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def wire(x1, y1, x2, y2):
    return f"Wire Wire Line\n\t{x1} {y1} {x2} {y2}\n"


def label(x, y, name):
    return f"Text Label {x} {y} 0    50   ~ 0\n{name}\n"


def analyze(body, files=None):
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in {"t.sch": HEAD + body + "$EndSCHEMATC\n", **(files or {})}.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))


def part(result, ref):
    return next(c for c in result["components"] if c["reference"] == ref)


def pin_mils(result, ref):
    return {p["number"]: (round(p["x"] / MIL), round(p["y"] / MIL)) for p in part(result, ref).get("pins") or []}


def net_of(result, ref, number):
    for name, net in result["nets"].items():
        if any(p["component"] == ref and p["pin_number"] == number for p in net.get("pins") or []):
            return name
    return None


def coverage(result):
    return result["legacy_analysis_quality"]["pin_source_coverage"]


class StockRegulator(unittest.TestCase):
    WIRED = (wire(3700, 3000, 3400, 3000) + label(3400, 3000, "VIN")
             + wire(4300, 3000, 4600, 3000) + label(4600, 3000, "VOUT")
             + wire(4000, 3300, 4000, 3500) + label(4000, 3500, "COM"))

    def test_exact_id_gets_stock_pins(self):
        result = analyze(comp(AMS, "U1") + self.WIRED)
        self.assertEqual(pin_mils(result, "U1"), AMS_PINS)
        self.assertEqual({p["number"]: (p["name"], p["type"]) for p in part(result, "U1")["pins"]},
                         {"1": ("GND", "power_in"), "2": ("VO", "power_out"), "3": ("VI", "power_in")})
        self.assertEqual([net_of(result, "U1", n) for n in "123"], ["COM", "VOUT", "VIN"])
        # it counts as built-in: not a library the analyzer read, and not a part without pins
        self.assertEqual(part(result, "U1")["_pin_source"], "builtin")
        self.assertEqual((coverage(result)["builtin_fallback"], coverage(result)["unresolved"],
                          coverage(result)["parsed_lib"]), (1, 0, 0))
        records = [d for d in result["diagnostics"] if "library 'Regulator_Linear'" in d["message"]]
        self.assertEqual([d["effect"] for d in records], ["built-in pin table used"])

    def test_library_symbol_wins(self):
        other = LIB_HEAD + OTHER_LIB.format(name="AMS1117-3.3") + "#End Library\n"
        table = ('(sym_lib_table\n  (lib (name Regulator_Linear)(type Legacy)'
                 '(uri ${KIPRJMOD}/own.lib)(options "")(descr ""))\n)\n')
        for name, files, source in (
                ("the cache", {"t-cache.lib": LIB_HEAD + OTHER_LIB.format(name="Regulator_Linear_AMS1117-3.3")
                               + "#End Library\n"}, "parsed_lib"),
                ("the cache, under the bare name", {"t-cache.lib": other}, "parsed_lib"),
                ("the cache, by its name's tail",
                 {"t-cache.lib": LIB_HEAD + OTHER_LIB.format(name="old_lib_AMS1117-3.3") + "#End Library\n"},
                 "suffix_match"),
                ("a library of the project table", {"sym-lib-table": table, "own.lib": other}, "parsed_lib"),
                ("a library beside the project", {"Regulator_Linear.lib": other}, "parsed_lib")):
            with self.subTest(name):
                result = analyze(comp(AMS, "U1"), files)
                self.assertEqual(pin_mils(result, "U1"), OTHER_PINS)
                self.assertEqual(part(result, "U1")["_pin_source"], source)

    def test_bare_name_not_matched(self):
        result = analyze(comp("AMS1117-3.3", "U1") + self.WIRED)
        self.assertEqual(pin_mils(result, "U1"), {})
        self.assertEqual(coverage(result)["unresolved"], 1)
        self.assertIsNone(_stock_symbol("AMS1117-3.3"))

    def test_other_nickname_not_matched(self):
        for lib_id in ("mylib:AMS1117-3.3", "regulator_linear:AMS1117-3.3", "Regulator_Linear:ams1117-3.3",
                       "Regulator_Switching:AMS1117-3.3", "t-rescue:AMS1117-3.3-Regulator_Linear",
                       "Regulator_Linear:AMS1117-3.3 "):
            with self.subTest(lib_id):
                self.assertIsNone(_stock_symbol(lib_id))
        result = analyze(comp("mylib:AMS1117-3.3", "U1") + self.WIRED)
        self.assertEqual(pin_mils(result, "U1"), {})
        self.assertEqual(coverage(result)["unresolved"], 1)

    def test_stock_pins_are_not_snapped(self):
        # pin 2 is on nothing and a wire ends 350 mil above it, where a guessed pin would move to
        drawing = (wire(3700, 3000, 3400, 3000) + label(3400, 3000, "VIN")
                   + wire(4000, 3300, 4000, 3500) + label(4000, 3500, "COM")
                   + wire(4300, 2650, 4300, 2400) + label(4300, 2400, "FAR"))
        alone = analyze(comp(AMS, "U1") + drawing)
        self.assertEqual(pin_mils(alone, "U1"), AMS_PINS)
        self.assertEqual(part(alone, "U1")["_pin_source"], "builtin")
        self.assertNotEqual(net_of(alone, "U1", "2"), "FAR")
        # a miss moves a pin whose offset is a guess
        result = analyze(comp(AMS, "U1") + drawing + comp("R", "R1", 6000, 3000, "5F000002")
                         + wire(6000, 2800, 6000, 2500) + comp("R", "R2", 4700, 2700, "5F000003"))
        self.assertEqual(pin_mils(result, "R1")["1"], (6000, 2800))
        self.assertEqual(part(result, "R1")["_pin_source"], "snapped_to_wire")
        # and a stock pin does not compete for a wire end: the one 350 mil from U1's pin 2 goes to
        # R2's pin, farther from it
        self.assertEqual(pin_mils(result, "U1"), AMS_PINS)
        self.assertEqual(pin_mils(result, "R2")["1"], (4300, 2650))

    def test_stock_pin_holds_its_point(self):
        # R1's upper pin lies on U1's pin 2 with no wire between them; a wire ends 100 mil above
        drawing = (comp("R", "R1", 4300, 3150, "5F000002") + wire(4300, 2900, 4300, 2500)
                   + wire(3700, 3000, 3400, 3000) + label(3400, 3000, "VIN")
                   + wire(4000, 3300, 4000, 3500) + label(4000, 3500, "COM"))
        held = analyze(comp(AMS, "U1") + drawing)
        self.assertEqual(pin_mils(held, "R1")["1"], (4300, 3000))
        self.assertEqual(part(held, "R1")["_pin_source"], "builtin")
        self.assertEqual(net_of(held, "R1", "1"), net_of(held, "U1", "2"))
        # with no pin of U1 there, R1's pin is on nothing and moves to the wire end
        free = analyze(comp("AMS1117-3.3", "U1") + drawing)
        self.assertEqual(pin_mils(free, "R1")["1"], (4300, 2900))

    def test_hidden_power_pin_joins_by_its_name(self):
        # as with the library itself: hidden power-input pins of one name are one net
        result = analyze(comp("Regulator_Switching:LM3150MH", "U1")
                         + comp("Regulator_Switching:LM3150MH", "U2", 8000, 3000, "5F000002"))
        self.assertEqual(pin_mils(result, "U1")["9"], (3900, 3600))
        self.assertEqual(net_of(result, "U1", "9"), net_of(result, "U2", "9"))
        self.assertEqual(net_of(result, "U1", "9"), net_of(result, "U1", "15"))
        self.assertNotEqual(net_of(result, "U1", "1"), net_of(result, "U2", "1"))

    def test_symbol_is_what_the_library_parser_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Regulator_Linear.lib")
            with open(path, "w", encoding="utf-8") as f:
                f.write(LIB_HEAD + "DEF AMS1117-3.3 U 0 10 Y Y 1 F N\nDRAW\nX GND 1 0 -300 100 U 50 50 1 1 W\n"
                        "X VO 2 300 0 100 L 50 50 1 1 w\nX VI 3 -300 0 100 R 50 50 1 1 W\nENDDRAW\nENDDEF\n")
            parsed = _parse_legacy_lib(path)["AMS1117-3.3"]
        stock = _stock_symbol(AMS)
        self.assertEqual(stock.pop("_builtin"), True)
        self.assertEqual(parsed.pop("unit_count"), 1)
        self.assertEqual(stock, parsed)


class StockMisfit(unittest.TestCase):
    """A stock part drawn with another symbol of its id: a pin on nothing beside a loose wire end."""
    IN_OUT = (wire(3700, 3000, 3400, 3000) + label(3400, 3000, "VIN")
              + wire(4300, 3000, 4600, 3000) + label(4600, 3000, "VOUT"))
    # a wire that ends 50 mil beside pin 1, as a symbol with its ground pin there would be drawn
    ASIDE = wire(4050, 3300, 4050, 3500) + label(4050, 3500, "COM")
    # and one that ends 100 mil below the part
    BELOW = wire(4050, 3400, 4050, 3500) + label(4050, 3500, "COM")

    def test_part_drawn_with_another_symbol_gets_no_pins(self):
        # every wire ends where OTHER_LIB has the pin, 100 mil outside the stock pin
        drawing = (wire(3600, 3000, 3400, 3000) + label(3400, 3000, "VIN")
                   + wire(4400, 3000, 4600, 3000) + label(4600, 3000, "VOUT")
                   + wire(4000, 3400, 4000, 3500) + label(4000, 3500, "COM")
                   + comp("R", "R1", 4400, 2850, "5F000002"))
        result = analyze(comp(AMS, "U1") + drawing)
        self.assertEqual(pin_mils(result, "U1"), {})
        self.assertEqual((coverage(result)["builtin_fallback"], coverage(result)["unresolved"]), (1, 1))
        records = [d for d in result["diagnostics"] if "library 'Regulator_Linear'" in d["message"]]
        self.assertEqual([d["effect"] for d in records], ["no pins; the part is left unconnected"])
        self.assertIn("(U1); the wires at U1 do not meet the pins of its KiCad 5.1 stock symbol",
                      records[0]["message"])
        # it reads as a part that no library and no table supplies: R1's lower pin, 50 mil from
        # the wire end, is not held off by a stock pin beside it
        unknown = analyze(comp("Regulator_Linear:AMS1117-9.9", "U1") + drawing)
        self.assertEqual(pin_mils(result, "R1")["2"], (4400, 3000))
        self.assertEqual(result["nets"], unknown["nets"])
        self.assertEqual([{k: v for k, v in c.items() if k != "lib_id"} for c in result["components"]],
                         [{k: v for k, v in c.items() if k != "lib_id"} for c in unknown["components"]])
        # the same drawing with the library that has the pins there reads whole
        own = analyze(comp(AMS, "U1") + drawing, {"Regulator_Linear.lib": LIB_HEAD + OTHER_LIB.format(
            name="AMS1117-3.3") + "#End Library\n"})
        self.assertEqual([net_of(own, "U1", n) for n in "123"], ["COM", "VOUT", "VIN"])

    def test_one_open_pin_beside_a_loose_wire_end_is_enough(self):
        result = analyze(comp(AMS, "U1") + self.IN_OUT + self.ASIDE)
        self.assertEqual(pin_mils(result, "U1"), {})
        self.assertEqual(coverage(result)["unresolved"], 1)

    def test_only_the_misfit_loses_its_pins(self):
        result = analyze(comp(AMS, "U1") + self.IN_OUT + self.ASIDE
                         + comp(AMS, "U2", 8000, 3000, "5F000002") + wire(7700, 3000, 7400, 3000)
                         + label(7400, 3000, "VIN"))
        self.assertEqual(pin_mils(result, "U1"), {})
        self.assertEqual(pin_mils(result, "U2"), {n: (x + 4000, y) for n, (x, y) in AMS_PINS.items()})
        self.assertEqual(net_of(result, "U2", "3"), "VIN")
        records = [d for d in result["diagnostics"] if "library 'Regulator_Linear'" in d["message"]]
        self.assertEqual([d["effect"] for d in records], ["built-in pin table used for 1; 1 left unconnected"])

    def test_open_pin_without_a_loose_wire_end_keeps_the_pins(self):
        for name, extra in (
                ("nothing drawn at the pin", ""),
                ("a wire end 350 mil below the part", wire(4000, 3650, 4000, 3900) + label(4000, 3900, "COM")),
                ("a wire end 350 mil away, both axes added", wire(4500, 3450, 4700, 3450)
                 + label(4700, 3450, "COM")),
                ("a wire end that carries a label", label(4050, 3300, "COM") + self.ASIDE),
                ("a wire end on a junction", "Connection ~ 4050 3300\n" + self.ASIDE),
                ("a wire end on a no-connect marker", "NoConn ~ 4050 3300\n" + self.ASIDE),
                ("a wire end on another wire", wire(3950, 3400, 4150, 3400) + wire(4050, 3400, 4050, 3500)
                 + label(3950, 3400, "A") + label(4150, 3400, "B") + label(4050, 3500, "COM")),
                ("a wire end where a second wire ends", wire(4050, 3400, 4050, 3500) + wire(4050, 3400, 4200, 3400)
                 + label(4050, 3500, "COM") + label(4200, 3400, "B")),
                ("a wire end on another part's pin", self.ASIDE + comp("R", "R1", 4050, 3150, "5F000002")),
                ("a wire end on a power symbol", self.ASIDE + comp("power:GND", "#PWR01", 4050, 3300, "5F000002"))):
            with self.subTest(name):
                result = analyze(comp(AMS, "U1") + self.IN_OUT + extra)
                self.assertEqual(pin_mils(result, "U1"), AMS_PINS)
                self.assertEqual(part(result, "U1")["_pin_source"], "builtin")

    def test_reach_is_300_mil_from_the_rectangle_around_the_pins(self):
        for name, extra in (
                ("below", wire(4000, 3600, 4000, 3900) + label(4000, 3900, "COM")),
                ("both axes added", wire(4500, 3400, 4700, 3400) + label(4700, 3400, "COM")),
                ("above, where the part has no pin", wire(4000, 2700, 4000, 2500) + label(4000, 2500, "COM")),
                ("beside the rectangle's far corner", wire(3400, 3300, 3200, 3300) + label(3200, 3300, "COM"))):
            with self.subTest(name):
                self.assertEqual(pin_mils(analyze(comp(AMS, "U1") + self.IN_OUT + extra), "U1"), {})

    def test_pin_with_something_at_its_point_is_not_open(self):
        for name, at_pin in (
                ("a no-connect marker", "NoConn ~ 4000 3300\n"),
                ("a label", label(4000, 3300, "COM")),
                ("a junction", "Connection ~ 4000 3300\n"),
                ("a wire that passes", wire(3900, 3300, 4100, 3300) + label(3900, 3300, "A") + label(4100, 3300, "B")),
                ("another part's pin", comp("R", "R1", 4000, 3450, "5F000002")),
                ("a power symbol", comp("power:GND", "#PWR01", 4000, 3300, "5F000002"))):
            with self.subTest(name):
                result = analyze(comp(AMS, "U1") + self.IN_OUT + at_pin + self.BELOW)
                self.assertEqual(pin_mils(result, "U1"), AMS_PINS)

    def misfit(self, pins, wires=(), points=(), others=()):
        """pins: (x, y, type, hidden) in mil; wires: (x1, y1, x2, y2[, sheet]); points: (x, y[, sheet])"""
        stock = {"type": "ic", "x": 0, "y": 0, "_sheet": 0,
                 "pins": [{"x": x * MIL, "y": y * MIL, "type": kind, "hidden": hidden} for x, y, kind, hidden in pins]}
        found = _stock_misfits(
            [stock], [stock, *others],
            [{"x1": w[0] * MIL, "y1": w[1] * MIL, "x2": w[2] * MIL, "y2": w[3] * MIL, "_sheet": (w[4:] or [0])[0]}
             for w in wires],
            [{"x": p[0] * MIL, "y": p[1] * MIL, "_sheet": (p[2:] or [0])[0]} for p in points], [])
        self.assertTrue(all(c is stock for c in found))
        return bool(found)

    def test_only_visible_pins_that_can_connect_count_as_open(self):
        # the first pin is on a wire whose other end carries a label; a second wire ends beside the part
        on_wire, labels = (-300, 0, "power_in", False), [(-600, 0)]
        near = [(-300, 0, -600, 0), (50, 300, 50, 500)]
        self.assertTrue(self.misfit([on_wire, (0, 300, "power_in", False)], near, labels))
        self.assertFalse(self.misfit([on_wire, (0, 300, "power_in", True)], near, labels))
        self.assertFalse(self.misfit([on_wire, (0, 300, "unconnected", False)], near, labels))
        # a hidden pin still widens the rectangle the wire end is measured from
        far = [(-300, 0, -600, 0), (0, 900, 0, 1100)]
        self.assertFalse(self.misfit([on_wire, (300, 0, "input", False)], far, labels))
        self.assertTrue(self.misfit([on_wire, (300, 0, "input", False), (0, 600, "passive", True)], far, labels))

    def test_other_sheets_do_not_count(self):
        pins = [(-300, 0, "power_in", False), (0, 300, "power_in", False)]
        here, labels = [(-300, 0, -600, 0)], [(-600, 0)]
        self.assertTrue(self.misfit(pins, here + [(50, 300, 50, 900)], labels))
        # the loose wire end is on another sheet
        self.assertFalse(self.misfit(pins, here + [(50, 300, 50, 900, 1)], labels))
        # a label or a wire of another sheet at the pin's point leaves it open
        self.assertTrue(self.misfit(pins, here + [(50, 300, 50, 900), (0, 300, 0, 500, 1)], labels + [(0, 300, 1)]))
        # and one at the wire end leaves that loose
        self.assertTrue(self.misfit(pins, here + [(50, 300, 50, 900), (50, 300, 200, 300, 1)],
                                    labels + [(50, 300, 1)]))
        other = {"type": "ic", "x": 0, "y": 0, "_sheet": 1,
                 "pins": [{"x": 0, "y": 300 * MIL}, {"x": 50 * MIL, "y": 300 * MIL}]}
        self.assertTrue(self.misfit(pins, here + [(50, 300, 50, 900)], labels, others=[other]))

    def test_no_stock_part_no_work(self):
        self.assertEqual(_stock_misfits([], [{"pins": None}], [{}], [{}], [{}]), [])


class StockTable(unittest.TestCase):
    TABLE = legacy_stock_symbols.STOCK_REGULATOR_PINS

    def test_pins_of_five_symbols_are_the_library_s(self):
        # read off Regulator_Linear.lib and Regulator_Switching.lib of kicad-symbols 5.1.12, pin by pin:
        # number, name, type, x and y in mil (the library's y grows upwards), "hidden" for an invisible pin
        expected = {
            # an ALIAS of AP1117-15
            "Regulator_Linear:AMS1117-3.3": "1 GND power_in 0 -300 | 2 VO power_out 300 0 | 3 VI power_in -300 0",
            # a plain three-pin part
            "Regulator_Linear:L7805": "1 IN power_in -300 0 | 2 GND power_in 0 -300 | 3 OUT power_out 300 0",
            # an ALIAS of MIC5219-2.5YMM; three hidden passive pins stacked on the ground pin
            "Regulator_Linear:MIC5219-3.3YMM":
                "1 EN input -300 0 | 2 IN power_in -300 100 | 3 OUT power_out 300 100 | 4 BP input 300 0"
                " | 5 GND power_in 0 -300 | 6 GND passive 0 -300 hidden | 7 GND passive 0 -300 hidden"
                " | 8 GND passive 0 -300 hidden",
            # hidden power-input pins 9 and 15 under the visible pin 5
            "Regulator_Switching:LM3150MH":
                "1 VCC power_out -500 -200 | 10 SW output 500 100 | 11 HG output 500 400 | 12 BST passive 500 300"
                " | 13 LG output 500 -300 | 14 PGND power_in 100 -600 | 15 SGND power_in -100 -600 hidden"
                " | 2 VIN power_in -500 300 | 3 EN input -500 400 | 4 FB input 500 -400 | 5 SGND power_in -100 -600"
                " | 6 SS passive -500 -300 | 7 RON input -500 0 | 8 ILIM input 500 -100"
                " | 9 SGND power_in -100 -600 hidden",
            # every pin is drawn for all units and both body styles (unit 0, style 0)
            "Regulator_Switching:TPS61090":
                "1 VOUT power_out 400 500 | 10 SYNC input -400 -200 | 11 EN input -400 100"
                " | 12 LBO open_collector 400 0 | 13 GND power_in -200 -600 | 14 FB input 400 100"
                " | 15 VOUT passive 400 400 | 16 VOUT passive 400 300 | 17 PAD power_in 200 -600"
                " | 2 NC unconnected 400 -200 hidden | 3 SW passive -400 500 | 4 SW passive -400 400"
                " | 5 PGND power_in -100 -600 | 6 PGND power_in 0 -600 | 7 PGND power_in 100 -600"
                " | 8 VBAT power_in -400 200 | 9 LBI input -400 0",
        }
        for lib_id, rows in expected.items():
            pins = tuple((number, name, kind, int(x), int(y), bool(hidden))
                         for number, name, kind, x, y, *hidden in (row.split() for row in rows.split(" | ")))
            self.assertEqual(self.TABLE[lib_id], pins, lib_id)

    def test_ids_are_whole_library_ids_of_the_two_libraries(self):
        names = [f"{library}:{name}" for library, names, _pins in legacy_stock_symbols._SYMBOLS for name in names]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(self.TABLE))
        for lib_id in self.TABLE:
            library, _, name = lib_id.partition(":")
            self.assertIn(library, gen.LIBRARIES)
            self.assertTrue(name and name == name.strip() and ":" not in name, lib_id)

    def test_every_pin_row_is_well_formed(self):
        types = set(_LEGACY_PIN_TYPE_MAP.values())
        for lib_id, pins in self.TABLE.items():
            self.assertTrue(pins, lib_id)
            self.assertEqual(len({row[0] for row in pins}), len(pins), lib_id)
            for number, name, pin_type, x, y, hidden in pins:
                self.assertTrue(number and isinstance(number, str) and isinstance(name, str), lib_id)
                self.assertIn(pin_type, types, lib_id)
                self.assertTrue(type(x) is int and type(y) is int and type(hidden) is bool, lib_id)

    def test_file_is_what_the_generator_writes(self):
        path = ROOT / "skills" / "kicad" / "scripts" / "schematic" / "legacy_stock_symbols.py"
        text = path.read_text(encoding="utf-8")
        source = re.search(r"\(kicad-symbols (.*?)\),\n", text).group(1)
        kept = {library: {} for library in gen.LIBRARIES}
        for library, names, pins in legacy_stock_symbols._SYMBOLS:
            for name in names:
                kept[library][name] = pins
        self.assertEqual(gen.render(kept, source), text)

    def test_file_is_the_one_generated_from_the_libraries(self):
        # sha256 of the generated file; regenerating the table means updating it
        path = ROOT / "skills" / "kicad" / "scripts" / "schematic" / "legacy_stock_symbols.py"
        self.assertEqual(hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
                         "41a196f8153847fcecc60ecaf028ed04f4be5fc9017c81150fb921265bbd0355")

    def test_notices_name_the_file_and_count_its_ids(self):
        notices = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("skills/kicad/scripts/schematic/legacy_stock_symbols.py", notices)
        count = re.search(r"of ([\d,]+) regulator symbols", notices).group(1)
        self.assertEqual(int(count.replace(",", "")), len(self.TABLE))
        self.assertIn("THIRD-PARTY-NOTICES.md beside this file", " ".join(legacy_stock_symbols.__doc__.split()))
        self.assertIn("THIRD-PARTY-NOTICES.md", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_notices_beside_the_file_are_the_top_level_ones(self):
        top = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
        beside = (Path(legacy_stock_symbols.__file__).parent / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
        for notices in (top, beside):
            self.assertEqual(len(re.findall(r"of [\d,]+ regulator symbols", notices)), 1)
            self.assertEqual(notices.count("```text\n"), 1)
        licence = [notices.split("```text\n")[1].split("```")[0] for notices in (top, beside)]
        self.assertIn("Creative Commons", licence[0])
        self.assertEqual(licence[0], licence[1])
        counts = [re.search(r"of ([\d,]+) regulator symbols", notices).group(1) for notices in (top, beside)]
        self.assertEqual(counts[0], counts[1])
        # the whole text is the same; only the way to the repository's own licence differs
        self.assertEqual(top.replace("](LICENSE)", "](../../../../LICENSE)"), beside)
        self.assertTrue((Path(legacy_stock_symbols.__file__).parent / "../../../../LICENSE").resolve().is_file())


def symbol(name, pins, aliases=(), units=1):
    """A library symbol; a pin is (name, number, x, y, type letter[, unit[, shape[, body style]]])."""
    lines = [f"DEF {name} U 0 10 Y Y {units} F N", 'F0 "U" 0 0 50 H V C CNN']
    if aliases:
        lines.append("ALIAS " + " ".join(aliases))
    lines.append("DRAW")
    for pin_name, number, x, y, letter, *rest in pins:
        unit = rest[0] if rest else 1
        shape = f" {rest[1]}" if len(rest) > 1 and rest[1] else ""
        body = rest[2] if len(rest) > 2 else 1
        lines.append(f"X {pin_name} {number} {x} {y} 100 R 50 50 {unit} {body} {letter}{shape}")
    return "\n".join(lines + ["ENDDRAW", "ENDDEF"]) + "\n"


IN_OUT = [("IN", "1", -300, 0, "W"), ("OUT", "2", 300, 0, "w")]


class Generator(unittest.TestCase):
    def run_generator(self, snapshots, switching=None):
        """snapshots: {tag: Regulator_Linear symbols}; -> (table, left out, module text)"""
        with tempfile.TemporaryDirectory() as tmp:
            folders = []
            for tag, linear in snapshots.items():
                folder = os.path.join(tmp, tag)
                os.mkdir(folder)
                for library, symbols in (("Regulator_Linear", linear),
                                         ("Regulator_Switching", switching or symbol("SW", IN_OUT))):
                    with open(os.path.join(folder, library + ".lib"), "w", encoding="utf-8") as f:
                        f.write(LIB_HEAD + symbols + "#End Library\n")
                folders.append(folder)
            out, report = os.path.join(tmp, "module.py"), os.path.join(tmp, "report.json")
            texts = []
            for _ in range(2):
                with redirect_stderr(StringIO()):
                    self.assertEqual(gen.main(["--commit", "abc123", "--output", out, "--report", report,
                                               *folders]), 0)
                with open(out, encoding="utf-8", newline="") as f:
                    texts.append(f.read())
            self.assertEqual(texts[0], texts[1])
            generated = {}
            exec(compile(texts[0], out, "exec"), generated)
            with open(report, encoding="utf-8") as f:
                self.report = json.load(f)["libraries"]
        left_out = {library: info["left_out"] for library, info in self.report.items()}
        return generated["STOCK_REGULATOR_PINS"], left_out, texts[0]

    def test_id_with_the_same_pins_in_every_snapshot_is_kept(self):
        same = symbol("REG", IN_OUT, aliases=("REG-A", "REG-B"))
        table, left_out, text = self.run_generator({"1.0": same, "1.1": same})
        rows = (("1", "IN", "power_in", -300, 0, False), ("2", "OUT", "power_out", 300, 0, False))
        self.assertEqual(table, {"Regulator_Linear:REG": rows, "Regulator_Linear:REG-A": rows,
                                 "Regulator_Linear:REG-B": rows, "Regulator_Switching:SW": rows})
        self.assertEqual(left_out, {"Regulator_Linear": {}, "Regulator_Switching": {}})
        self.assertIn("(kicad-symbols `1.0` to `1.1`, last commit `abc123`),\n", text)
        self.assertNotIn("\r", text)

    def test_id_whose_pins_differ_is_left_out(self):
        for what, changed in (("position", ("OUT", "2", 400, 0, "w")), ("name", ("VO", "2", 300, 0, "w")),
                              ("type", ("OUT", "2", 300, 0, "P")), ("number", ("OUT", "3", 300, 0, "w")),
                              ("hidden flag", ("OUT", "2", 300, 0, "w", 1, "N"))):
            with self.subTest(what):
                table, left_out, _text = self.run_generator({
                    "1.0": symbol("REG", IN_OUT, aliases=("REG-A",)) + symbol("KEPT", IN_OUT),
                    "1.1": symbol("REG", [IN_OUT[0], changed], aliases=("REG-A",)) + symbol("KEPT", IN_OUT),
                    "1.2": symbol("REG", [IN_OUT[0], changed], aliases=("REG-A",)) + symbol("KEPT", IN_OUT)})
                self.assertEqual(sorted(table), ["Regulator_Linear:KEPT", "Regulator_Switching:SW"])
                self.assertEqual(left_out["Regulator_Linear"],
                                 {"REG": "pins differ between 1.0 and 1.1", "REG-A": "pins differ between 1.0 and 1.1"})

    def test_hidden_not_connected_pin_that_moved_keeps_the_id_with_the_newest_position(self):
        def reg(*pin):
            return symbol("REG", IN_OUT + [pin], aliases=("REG-A",))
        table, left_out, _text = self.run_generator({
            "1.0": reg("NC", "3", 300, -100, "N", 1, "N"), "1.1": reg("NC", "3", 300, -100, "N", 1, "N"),
            "1.2": reg("NC", "3", 200, -100, "N", 1, "N")})
        self.assertEqual(table["Regulator_Linear:REG"],
                         (("1", "IN", "power_in", -300, 0, False), ("2", "OUT", "power_out", 300, 0, False),
                          ("3", "NC", "unconnected", 200, -100, True)))
        self.assertEqual(table["Regulator_Linear:REG-A"], table["Regulator_Linear:REG"])
        self.assertEqual(left_out["Regulator_Linear"], {})
        self.assertEqual(self.report["Regulator_Linear"]["kept_with_a_difference"],
                         {"REG": gen.MOVED, "REG-A": gen.MOVED})
        self.assertEqual(self.report["Regulator_Switching"]["kept_with_a_difference"], {})
        # only a hidden not-connected pin, and only off every visible pin's point (OUT is at 300 0)
        for what, old, new in (
                ("a visible pin", ("NC", "3", 300, -100, "N"), ("NC", "3", 200, -100, "N")),
                ("a hidden pin of another type", ("NC", "3", 300, -100, "P", 1, "N"),
                 ("NC", "3", 200, -100, "P", 1, "N")),
                ("from a visible pin's point", ("NC", "3", 300, 0, "N", 1, "N"), ("NC", "3", 200, -100, "N", 1, "N")),
                ("onto a visible pin's point", ("NC", "3", 200, -100, "N", 1, "N"), ("NC", "3", 300, 0, "N", 1, "N")),
                ("moved and renamed", ("NC", "3", 300, -100, "N", 1, "N"), ("N.C.", "3", 200, -100, "N", 1, "N")),
                ("moved and shown", ("NC", "3", 300, -100, "N", 1, "N"), ("NC", "3", 200, -100, "N"))):
            with self.subTest(what):
                table, left_out, _text = self.run_generator({"1.0": reg(*old), "1.1": reg(*new)})
                self.assertEqual(sorted(table), ["Regulator_Switching:SW"])
                self.assertEqual(left_out["Regulator_Linear"]["REG"], "pins differ between 1.0 and 1.1")

    def test_input_pin_that_is_passive_in_another_snapshot_keeps_the_id_with_the_newest_type(self):
        def reg(letter):
            return symbol("REG", IN_OUT + [("BST", "3", 300, -100, letter)])
        for old, new, newest in (("I", "P", "passive"), ("P", "I", "input")):
            with self.subTest(old + new):
                table, left_out, _text = self.run_generator({"1.0": reg(old), "1.1": reg(new)})
                self.assertEqual(table["Regulator_Linear:REG"][2], ("3", "BST", newest, 300, -100, False))
                self.assertEqual(left_out["Regulator_Linear"], {})
                self.assertEqual(self.report["Regulator_Linear"]["kept_with_a_difference"], {"REG": gen.RETYPED})

    def test_other_type_changes_leave_the_id_out(self):
        # among them the open-emitter pins that later releases type as power or passive pins
        for old, new in (("E", "W"), ("E", "w"), ("E", "P"), ("I", "O"), ("I", "U"), ("P", "W")):
            with self.subTest(old + new):
                table, left_out, _text = self.run_generator({
                    "1.0": symbol("REG", IN_OUT + [("SW", "3", 300, -100, old)]),
                    "1.1": symbol("REG", IN_OUT + [("SW", "3", 300, -100, new)])})
                self.assertEqual(sorted(table), ["Regulator_Switching:SW"])
                self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.0 and 1.1"})
        # and a pin that changes between input and passive and moves, or is hidden
        for what, changed in (("moves", ("BST", "3", 200, -100, "P")),
                              ("is hidden", ("BST", "3", 300, -100, "P", 1, "N"))):
            with self.subTest(what):
                table, left_out, _text = self.run_generator({
                    "1.0": symbol("REG", IN_OUT + [("BST", "3", 300, -100, "I")]),
                    "1.1": symbol("REG", IN_OUT + [changed])})
                self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.0 and 1.1"})

    def test_id_with_both_kinds_of_difference_is_left_out(self):
        def reg(nc_x, letter):
            return symbol("REG", IN_OUT + [("NC", "3", nc_x, -100, "N", 1, "N"), ("BST", "4", 0, -300, letter)])
        table, left_out, _text = self.run_generator({"1.0": reg(300, "I"), "1.1": reg(200, "I"),
                                                     "1.2": reg(200, "P")})
        self.assertEqual(sorted(table), ["Regulator_Switching:SW"])
        self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.1 and 1.2"})
        table, left_out, _text = self.run_generator({"1.0": reg(300, "I"), "1.1": reg(200, "P")})
        self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.0 and 1.1"})
        self.assertEqual(self.report["Regulator_Linear"]["kept_with_a_difference"], {})

    def test_id_that_gains_or_loses_a_pin_is_left_out(self):
        more = IN_OUT + [("ZZ", "9", 0, -300, "I")]
        for what, old, new in (("gains", IN_OUT, more), ("loses", more, IN_OUT)):
            with self.subTest(what):
                table, left_out, _text = self.run_generator({"1.0": symbol("REG", old), "1.1": symbol("REG", new)})
                self.assertEqual(sorted(table), ["Regulator_Switching:SW"])
                self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.0 and 1.1"})

    def test_id_left_out_stays_out_when_a_later_snapshot_agrees_again(self):
        table, left_out, _text = self.run_generator({
            "1.0": symbol("REG", IN_OUT), "1.1": symbol("REG", [IN_OUT[0], ("OUT", "2", 400, 0, "w")]),
            "1.2": symbol("REG", IN_OUT)})
        self.assertEqual(sorted(table), ["Regulator_Switching:SW"])
        self.assertEqual(left_out["Regulator_Linear"], {"REG": "pins differ between 1.0 and 1.1"})

    def test_alias_that_moves_to_another_symbol_is_left_out(self):
        other = [("IN", "1", -400, 0, "W"), ("OUT", "2", 400, 0, "w")]
        table, left_out, _text = self.run_generator({
            "1.0": symbol("REG", IN_OUT, aliases=("MOVED",)) + symbol("WIDE", other),
            "1.1": symbol("REG", IN_OUT) + symbol("WIDE", other, aliases=("MOVED",))})
        self.assertEqual(sorted(table), ["Regulator_Linear:REG", "Regulator_Linear:WIDE", "Regulator_Switching:SW"])
        self.assertEqual(left_out["Regulator_Linear"], {"MOVED": "pins differ between 1.0 and 1.1"})

    def test_id_in_some_snapshots_only_is_kept(self):
        table, _left_out, _text = self.run_generator({
            "1.0": symbol("OLD", IN_OUT) + symbol("REG", IN_OUT),
            "1.1": symbol("REG", IN_OUT) + symbol("NEW", IN_OUT)})
        self.assertEqual(sorted(table), ["Regulator_Linear:NEW", "Regulator_Linear:OLD", "Regulator_Linear:REG",
                                         "Regulator_Switching:SW"])

    def test_pin_order_does_not_count_and_the_last_snapshot_gives_it(self):
        table, left_out, _text = self.run_generator({"1.0": symbol("REG", IN_OUT),
                                                     "1.1": symbol("REG", IN_OUT[::-1])})
        self.assertEqual([row[0] for row in table["Regulator_Linear:REG"]], ["2", "1"])
        self.assertEqual(left_out["Regulator_Linear"], {})

    def test_symbol_with_more_than_one_unit_is_left_out(self):
        dual = symbol("DUAL", [("IN", "1", -300, 0, "W", 1), ("IN", "2", -300, 0, "W", 2)], aliases=("DUAL-5",),
                      units=2)
        table, left_out, _text = self.run_generator({"1.0": dual + symbol("REG", IN_OUT)})
        self.assertEqual(sorted(table), ["Regulator_Linear:REG", "Regulator_Switching:SW"])
        self.assertEqual(left_out["Regulator_Linear"], {"DUAL": "more than one unit", "DUAL-5": "more than one unit"})

    def test_symbol_with_an_alternate_body_style_or_without_pins_is_left_out(self):
        two_bodies = symbol("TWO", [IN_OUT[0], ("OUT", "2", 300, 0, "w", 1, "", 1),
                                    ("OUT", "2", 400, 0, "w", 1, "", 2)])
        table, left_out, _text = self.run_generator({"1.0": two_bodies + symbol("BARE", []) + symbol("REG", IN_OUT)})
        self.assertEqual(sorted(table), ["Regulator_Linear:REG", "Regulator_Switching:SW"])
        self.assertEqual(left_out["Regulator_Linear"], {"TWO": "alternate body style", "BARE": "no pins"})

    def test_hidden_pin_and_pin_common_to_all_units_are_read(self):
        table, _left_out, _text = self.run_generator({"1.0": symbol("REG", [
            ("IN", "1", -300, 0, "W", 0), ("~", "2", 300, 0, "N", 1, "N"), ("Q\"X", "3", 0, -300, "C", 1, "I")])})
        self.assertEqual(table["Regulator_Linear:REG"],
                         (("1", "IN", "power_in", -300, 0, False), ("2", "", "unconnected", 300, 0, True),
                          ("3", 'Q"X', "open_collector", 0, -300, False)))

    def test_library_that_cannot_be_read_stops_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "1.0"))
            with self.assertRaises(SystemExit) as stop, redirect_stderr(StringIO()):
                gen.main(["--commit", "abc123", "--output", os.path.join(tmp, "module.py"),
                          os.path.join(tmp, "1.0")])
            self.assertIn("Regulator_Linear.lib", str(stop.exception))
            self.assertFalse(os.path.exists(os.path.join(tmp, "module.py")))


if __name__ == "__main__":
    unittest.main()
