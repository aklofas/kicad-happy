"""KiCad 5: a power symbol whose library is missing (power:GND) never takes the pins of a part whose
name ends the same way (XTAL_GND); it names its net at its own origin."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.tests.test_legacy_lib_resolution import HEAD, LIB_HEAD, RES, analyze_files  # noqa: E402

CRYSTAL = """DEF {name} Y 0 40 Y Y 1 F N
F0 "Y" 0 0 50 H V C CNN
DRAW
X 1 1 -200 0 100 R 50 50 1 1 P
X 2 2 200 0 100 L 50 50 1 1 P
X G 3 0 -200 100 U 50 50 1 1 P
ENDDRAW
ENDDEF
"""
POWER = """DEF {name} #PWR 0 0 Y Y 1 F P
F0 "#PWR" 0 0 50 H I C CNN
DRAW
X GND 1 0 0 0 D 50 50 1 1 W N
ENDDRAW
ENDDEF
"""


def part(lib_id, ref, value, x, y, n):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 5F00000{n}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "{value}" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def analyze(power_id, *symbols, extra=""):
    """R1's lower pin (4000, 3300) is wired to the power symbol at (4000, 3600)."""
    sheet = (HEAD + part("proj:R", "R1", "1k", 4000, 3000, 1)
             + part(power_id, "#PWR01", "GND", 4000, 3600, 2) + extra
             + "Wire Wire Line\n\t4000 3300 4000 3600\n$EndSCHEMATC\n")
    cache = LIB_HEAD + RES.format(name="proj_R") + "".join(symbols) + "#End Library\n"
    return analyze_files({"t.sch": sheet, "t-cache.lib": cache})


def ground_pins(result):
    return [(p["component"], p["pin_number"]) for p in result["nets"].get("GND", {}).get("pins", [])
            if not p["component"].startswith("#")]


class PowerSuffixMatchTest(unittest.TestCase):
    def test_a_part_ending_in_the_power_name_is_not_the_power_symbol(self):
        # a KiCad 5 id, and a KiCad 4 id without a library
        for power_id in ("power:GND", "GND"):
            for name in ("XTAL_GND", "SW_PUSH_GND"):
                with self.subTest(power_id=power_id, name=name):
                    result = analyze(power_id, CRYSTAL.format(name=name))
                    self.assertEqual(ground_pins(result), [("R1", "2")])

    def test_the_power_symbol_of_a_library_with_an_underscore_still_serves(self):
        for power_id, name in (("GND", "OLIMEX_GND"), ("my~lib:GND", "my_lib_GND")):
            with self.subTest(name):
                result = analyze(power_id, POWER.format(name=name))
                self.assertEqual(ground_pins(result), [("R1", "2")])
                pins = [p for p in result["nets"]["GND"]["pins"] if p["component"] == "#PWR01"]
                self.assertEqual(len(pins), 1)

    def test_the_symbols_own_cache_entry_is_used(self):
        result = analyze("power:GND", CRYSTAL.format(name="XTAL_GND"), POWER.format(name="power_GND"))
        self.assertEqual(ground_pins(result), [("R1", "2")])

    def test_a_part_still_matches_by_the_end_of_its_name(self):
        crystal = part("XTAL", "Y1", "16MHz", 7000, 3000, 3)
        result = analyze("power:GND", CRYSTAL.format(name="proj_XTAL"), extra=crystal)
        y1 = [c for c in result["components"] if c["reference"] == "Y1"][0]
        self.assertEqual(len(y1["pins"]), 3)


if __name__ == "__main__":
    unittest.main()
