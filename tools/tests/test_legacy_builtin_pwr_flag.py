"""PWR_FLAG on a KiCad 5 schematic read without the library that holds it.

KiCad's own PWR_FLAG has one power-output pin at the symbol's origin.  Oracle: the PWR_FLAG
definitions in the symbol caches of corpus projects, KiCad 4 and 5."""
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic, analyze_schematic  # noqa: E402

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
# one IC with a power input at its origin
IC = ('DEF brd_IC U 0 40 Y Y 1 F N\nF0 "U" 0 100 50 H V C CNN\nDRAW\n'
      "X VIN 1 0 0 100 R 50 50 1 1 W\nENDDRAW\nENDDEF\n")
UPRIGHT, QUARTER_TURN = "1    0    0    -1", "0    1    1    0"


def part(lib_id, ref, value, x, y, matrix=UPRIGHT):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 5F{x:03X}{y:03X}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "{value}" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t{matrix}\n$EndComp\n")


def wire(x1, y1, x2, y2):
    return f"Wire Wire Line\n\t{x1} {y1} {x2} {y2}\n"


def analyze(body, cache=IC):
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (("t.sch", HEAD + body + "$EndSCHEMATC\n"), ("t-cache.lib", LIB_HEAD + cache)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))


# U1's power input on a wire from 3000 to 4000, labelled VBAT
RAIL = part("brd:IC", "U1", "IC", 3000, 3000) + wire(3000, 3000, 4000, 3000) + (
    "Text Label 3500 3000 0    50   ~ 0\nVBAT\n")


def flagged(result):
    return sorted(name for name, net in result["nets"].items() if net.get("has_pwr_flag") and net["pins"])


def undriven(result):
    return [e for e in result["design_analysis"]["erc_warnings"] if e["type"] == "power_pin_not_driven"]


class BuiltinPwrFlag(unittest.TestCase):
    def test_flag_without_library_marks_the_net_at_its_point(self):
        for lib_id in ("power:PWR_FLAG", "PWR_FLAG", "board_power:PWR_FLAG"):
            for matrix in (UPRIGHT, QUARTER_TURN):
                with self.subTest(lib_id=lib_id, matrix=matrix):
                    result = analyze(RAIL + part(lib_id, "#FLG01", "PWR_FLAG", 4000, 3000, matrix))
                    self.assertEqual(flagged(result), ["VBAT"])
                    self.assertEqual(undriven(result), [])

    def test_flag_between_the_ends_of_a_wire_needs_a_junction(self):
        body = RAIL + part("power:PWR_FLAG", "#FLG01", "PWR_FLAG", 3700, 3000)
        self.assertEqual(flagged(analyze(body)), [])
        self.assertEqual(flagged(analyze(body + "Connection ~ 3700 3000\n")), ["VBAT"])

    def test_flag_off_every_wire_marks_nothing(self):
        for x, y in ((4100, 3000), (4000, 2950), (6000, 6000)):
            with self.subTest(x=x, y=y):
                result = analyze(RAIL + part("power:PWR_FLAG", "#FLG01", "PWR_FLAG", x, y))
                self.assertEqual(flagged(result), [])
                self.assertEqual(len(undriven(result)), 1)

    def test_part_of_that_name_that_is_no_power_symbol_marks_nothing(self):
        # format-derived: a power symbol's reference starts with "#"
        for x in (4000, 4100):
            with self.subTest(x=x):
                result = analyze(RAIL + part("mylib:PWR_FLAG", "FLG1", "PWR_FLAG", x, 3000))
                self.assertEqual(flagged(result), [])
                self.assertEqual(len(undriven(result)), 1)

    def test_flag_is_no_net_member_and_no_unread_part(self):
        plain = analyze(RAIL)
        result = analyze(RAIL + part("power:PWR_FLAG", "#FLG01", "PWR_FLAG", 4000, 3000))
        members = [(p["component"], p["pin_number"]) for net in result["nets"].values() for p in net["pins"]]
        self.assertEqual(members, [("U1", "1")])
        self.assertEqual(result["legacy_analysis_quality"], plain["legacy_analysis_quality"])

    def test_flag_joins_nothing_by_its_value(self):
        body = (RAIL + wire(3000, 5000, 4000, 5000) + part("brd:IC", "U2", "IC", 3000, 5000)
                + part("power:PWR_FLAG", "#FLG01", "PWR_FLAG", 4000, 3000)
                + part("power:PWR_FLAG", "#FLG02", "PWR_FLAG", 4000, 5000))
        nets = [[p["component"] for p in net["pins"]] for net in analyze(body)["nets"].values() if net["pins"]]
        self.assertEqual(sorted(nets), [["U1"], ["U2"]])

    def test_cached_flag_is_read_from_the_cache(self):
        # a project's own flag symbol with its pin 100 mil to the right of the origin
        own = ('DEF power_PWR_FLAG #FLG 0 0 N N 1 F P\nF0 "#FLG" 0 0 50 H I C CNN\nDRAW\n'
               "X pwr 1 100 0 0 L 50 50 0 0 w\nENDDRAW\nENDDEF\n")
        for x, expected in ((3900, ["VBAT"]), (4000, [])):
            with self.subTest(x=x):
                result = analyze(RAIL + part("power:PWR_FLAG", "#FLG01", "PWR_FLAG", x, 3000), IC + own)
                self.assertEqual(flagged(result), expected)

    def test_kicad6_flag_without_its_symbol_marks_nothing(self):
        text = ('(kicad_sch (version 20211123) (generator eeschema) (uuid "a") (paper "A4") (lib_symbols)\n'
                '(wire (pts (xy 50 50) (xy 60 50)) (uuid "b"))\n(label "VBAT" (at 55 50 0) (uuid "c"))\n'
                '(symbol (lib_id "power:PWR_FLAG") (at 60 50 0) (unit 1) (in_bom yes) (on_board yes) (uuid "d")\n'
                '(property "Reference" "#FLG01" (id 0) (at 60 50 0))\n'
                '(property "Value" "PWR_FLAG" (id 1) (at 60 50 0))))\n')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.kicad_sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            with redirect_stderr(StringIO()):
                result = analyze_schematic(path)
        self.assertFalse(any(net.get("has_pwr_flag") for net in result["nets"].values()))


if __name__ == "__main__":
    unittest.main()
