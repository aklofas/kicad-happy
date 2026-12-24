"""Pin names of the built-in diode symbols on a KiCad 5 schematic whose libraries are missing.

KiCad 4 libraries number `LED` either way round, and `DIODESCH` the other way round from the built-in
symbol, so the built-in symbols of those two bare ids state the pin numbers and no anode / cathode
names.  Oracle: KiCad 5 `.net` of corpus projects, whose libparts name pin 1 of a bare `LED` `A` in
some projects and `K` in others, pin 1 of a bare `DIODESCH` `A`, and pin 1 of a `Device:` diode `K`."""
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
CACHE = """EESchema-LIBRARY Version 2.4
#encoding utf-8
DEF LED D 0 40 N N 1 F N
F0 "D" 0 100 50 H V C CNN
DRAW
X A 1 -200 0 100 R 50 50 1 1 P
X K 2 200 0 100 L 50 50 1 1 P
ENDDRAW
ENDDEF
"""
# The two power symbols only: the LED still comes from the built-in table
POWER = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n" + "".join(
    f'DEF {name} #PWR 0 0 Y Y 1 F P\nF0 "#PWR" 0 0 50 H I C CNN\nDRAW\n'
    f"X {name} 1 0 0 0 U 50 50 1 1 W N\nENDDRAW\nENDDEF\n" for name in ("+5V", "GND"))


def part(lib_id, ref, value, x, ts):
    return (f'$Comp\nL {lib_id} {ref}\nU 1 1 {ts}\nP {x} 3000\n'
            f'F 0 "{ref}" H {x} 3100 50  0000 C CNN\nF 1 "{value}" H {x} 2900 50  0000 C CNN\n'
            f"\t1    {x} 3000\n\t1    0    0    -1\n$EndComp\n")


def analyze(body, files=None):
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in {"t.sch": HEAD + body + "$EndSCHEMATC\n", **(files or {})}.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))


def label(x, name):
    return f"Text Label {x} 3000 0    50   ~ 0\n{name}\n"


def d1_pin_names(result):
    """{pin number: pin name} of D1."""
    return {p["pin_number"]: p["pin_name"] for net in result["nets"].values()
            for p in net["pins"] if p["component"] == "D1"}


def pin_names(lib_id, half_span, files=None):
    """D1's pin names for one part at 4000 3000 with a label on each pin."""
    return d1_pin_names(analyze(part(lib_id, "D1", "V", 4000, "5F000001")
                                + label(4000 - half_span, "LEFT") + label(4000 + half_span, "RIGHT"), files))


class BuiltinDiodeNames(unittest.TestCase):
    def test_kicad5_form_keeps_k_a(self):
        for lib_id, half_span in (("Device:LED", 200), ("Device:D", 150)):
            self.assertEqual(pin_names(lib_id, half_span), {"1": "K", "2": "A"}, lib_id)

    def test_bare_led_names_unknown(self):
        for lib_id in ("LED", "DIODESCH"):
            self.assertEqual(pin_names(lib_id, 200), {"1": "", "2": ""}, lib_id)

    def test_bare_d_keeps_names(self):
        for lib_id in ("D", "D_Schottky", "D_Zener"):
            self.assertEqual(pin_names(lib_id, 150), {"1": "K", "2": "A"}, lib_id)

    def test_library_led_untouched(self):
        self.assertEqual(pin_names("LED", 200, {"t-cache.lib": CACHE}), {"1": "A", "2": "K"})

    def test_snapped_led_names_unknown(self):
        # wire ends 50 mil beyond the built-in pin positions
        wires = ("Wire Wire Line\n\t3750 3000 3500 3000\nWire Wire Line\n\t4250 3000 4500 3000\n"
                 + label(3500, "LEFT") + label(4500, "RIGHT"))
        result = analyze(part("LED", "D1", "V", 4000, "5F000001") + wires)
        d1 = next(c for c in result["components"] if c["reference"] == "D1")
        self.assertEqual(d1["_pin_source"], "snapped_to_wire")
        self.assertEqual(d1_pin_names(result), {"1": "", "2": ""})

    def test_led_across_a_supply_is_a_polarity_warning_either_way(self):
        # pin 1 is at 3800, pin 2 at 4200: the rail on pin 1, then on pin 2
        for rail_x, ground_x in ((3800, 4200), (4200, 3800)):
            result = analyze(part("LED", "D1", "LED", 4000, "5F000001")
                             + part("+5V", "#PWR01", "+5V", rail_x, "5F000002")
                             + part("GND", "#PWR02", "GND", ground_x, "5F000003"), {"t-cache.lib": POWER})
            found = [(f["severity"], f["confidence"], "polarity unverified" in f["summary"]) for f in result["findings"]
                     if f.get("rule_id") == "LR-001" and f["components"] == ["D1"]]
            self.assertEqual(found, [("warning", "heuristic", True)], rail_x)


if __name__ == "__main__":
    unittest.main()
