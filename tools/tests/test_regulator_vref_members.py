# tools/tests/test_regulator_vref_members.py
"""MP1xxx, MP9486A and AP6320x regulators: each listed member has its own reference or fixed output voltage,
and a member without a data sheet row takes none."""
import sys
import unittest
from pathlib import Path

_SKILLS = Path(__file__).resolve().parents[2] / "skills"
for _dir in ("kicad", "spice"):
    sys.path.insert(0, str(_SKILLS / _dir / "scripts"))

from kicad_core.parts import (  # noqa: E402
    fixed_vout_is_explicit, fixed_vout_is_table_code, lookup_regulator_vref, regulator_vref_key, vref_key_covers_part)
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_power_regulators, detect_voltage_dividers  # noqa: E402
from spice_results import evaluate_regulator_feedback  # noqa: E402
from what_if import _scan_fixable  # noqa: E402

_NONE = (None, "")


class Lookup(unittest.TestCase):
    def _reads(self, part, expected):
        with self.subTest(part):
            self.assertEqual(lookup_regulator_vref(part, ""), expected)
            self.assertEqual(lookup_regulator_vref("", f"Lib:{part}"), expected)

    def test_adjustable_members(self):
        # MP1482 Rev. 1.31 p3, MP1584 Rev. 1.0 p3, MP9486A Rev. 1.1 p4 and p13, AP6320x DS41326 Rev. 3-2 p5
        for part, vref in (("MP1482", 0.923), ("MP1482DS", 0.923), ("MP1482DS-LF-Z", 0.923),
                           ("MP1584", 0.8), ("MP1584EN", 0.8), ("MP1584EN-LF-Z", 0.8),
                           ("MP9486A", 0.2), ("MP9486AGN-Z", 0.2),
                           ("AP63200", 0.8), ("AP63200WU-7", 0.8), ("AP63201WU", 0.8)):
            self._reads(part, (vref, "lookup"))
            self.assertTrue(vref_key_covers_part(*regulator_vref_key(part, "")), part)

    def test_fixed_members(self):
        # DS41326 Rev. 3-2 p5 and p12
        for part, volts in (("AP63203", 3.3), ("AP63203WU", 3.3), ("AP63203WU-7", 3.3),
                            ("AP63205", 5.0), ("AP63205WU", 5.0), ("AP63205WU-7", 5.0)):
            self._reads(part, (volts, "fixed_suffix"))
            self.assertTrue(fixed_vout_is_explicit(part, ""), part)
            self.assertTrue(fixed_vout_is_table_code(part, ""), part)

    def test_neighbours_take_nothing(self):
        for part in ("MP1", "MP1469", "MP1470", "MP1475DJ-LF-P", "MP1484EN", "MP1495DJ", "MP1907", "MP14820", "MP15840",
                     "MP9486", "MP9486GN", "MP9488GS-Z", "XMP1584",
                     "AP632", "AP6320", "AP63202WU", "AP63204", "AP63206", "AP6321", "AP632000", "AP632010",
                     "AP632030", "AP632050"):
            self._reads(part, _NONE)

    def test_other_rows_stay(self):
        for part, vref in (("MP2315", 0.8), ("MP2307DN", 0.925), ("AP63301WU-7", 0.8), ("AP63356", 0.8)):
            self._reads(part, (vref, "lookup"))

    def test_value_and_symbol_name_different_members(self):
        for value, symbol, expected in (("AP63205", "AP63203WU", (5.0, "fixed_suffix")),
                                        ("AP63200WU-7", "AP63205WU", (0.8, "lookup")),
                                        ("AP63203WU-7", "AP63200WU", (3.3, "fixed_suffix")),
                                        ("AP63301", "AP63205WU", (0.8, "lookup")),
                                        ("MP1484", "MP1584EN", _NONE)):
            with self.subTest((value, symbol)):
                self.assertEqual(lookup_regulator_vref(value, f"Regulator_Switching:{symbol}"), expected)

    def test_label_value_takes_the_symbols_member(self):
        self.assertEqual(lookup_regulator_vref("Buck", "Regulator_Switching:AP63203WU"), (3.3, "fixed_suffix"))
        # a label that writes out another voltage
        self.assertEqual(lookup_regulator_vref("5V", "Regulator_Switching:AP63203WU"), _NONE)

    def test_blank_value_reads_the_mpn_before_the_symbol(self):
        symbol = "Regulator_Switching:AP63205WU"
        for value in ("", "  "):
            self.assertEqual(lookup_regulator_vref(value, symbol, "AP63200WU-7"), (0.8, "lookup"))
            self.assertFalse(fixed_vout_is_explicit(value, symbol, "AP63200WU-7"))
        self.assertEqual(lookup_regulator_vref("", "Regulator_Switching:AP63200WU", "AP63205WU-7"),
                         (5.0, "fixed_suffix"))

    def test_blank_value_without_a_readable_mpn_takes_the_symbols_member(self):
        for mpn in ("", "C2071056"):
            self.assertEqual(lookup_regulator_vref("", "Regulator_Switching:AP63205WU", mpn), (5.0, "fixed_suffix"))

    def test_mpn_field_that_only_holds_digits_like_a_voltage_leaves_a_blank_value_to_the_symbol(self):
        # distributor numbers, a resistor's and a connector's part number
        for mpn in ("296-33-1-ND", "296-3.3-1-ND", "CRCW0805-33K", "CRCW0805-3V3", "TYPE-C-31-M-12"):
            with self.subTest(mpn):
                self.assertEqual(lookup_regulator_vref("", "Regulator_Switching:AP63205WU", mpn), (5.0, "fixed_suffix"))
                self.assertTrue(fixed_vout_is_table_code("", "Regulator_Switching:AP63205WU", mpn))

    def test_blank_value_reads_a_listed_mpn_and_its_voltage_code(self):
        symbol = "Regulator_Switching:AP63205WU"
        for mpn, volts in (("AMS1117-3.3", 3.3), ("AMS1117-33", 3.3), ("LM2596S-12", 12.0),
                           ("NCP1117ST33T3G", 3.3), ("LM7812CT", 12.0), ("L78L33", 3.3), ("TPS61025", 3.3)):
            with self.subTest(mpn):
                self.assertEqual(lookup_regulator_vref("", symbol, mpn), (volts, "fixed_suffix"))

    def test_unlisted_mpn_is_read_when_the_symbol_gives_nothing(self):
        self.assertEqual(lookup_regulator_vref("", "Custom:REG", "XYZ1234-3.3"), (3.3, "fixed_suffix"))

    def test_value_outranks_the_mpn(self):
        self.assertEqual(lookup_regulator_vref("AP63205", "Regulator_Switching:AP63205WU", "AP63200WU-7"),
                         (5.0, "fixed_suffix"))


def _buck(value, divider=None, rail="VBUCK", lib_id="", mpn=""):
    """U1's record and the voltage dividers of a buck from +12V to *rail*. FB is on *rail*, or on the tap of
    *divider* (r_top, r_bottom)."""
    parts = [("U1", value, "ic", {"1": ("FB", "FB" if divider else rail), "2": ("EN", "+12V"), "3": ("VIN", "+12V"),
                                  "4": ("GND", "GND"), "5": ("SW", "SWN"), "6": ("BST", "BST")}),
             ("L1", "4.7uH", "inductor", {"1": ("", "SWN"), "2": ("", rail)})]
    if divider:
        parts += [("R1", divider[0], "resistor", {"1": ("", rail), "2": ("", "FB")}),
                  ("R2", divider[1], "resistor", {"1": ("", "FB"), "2": ("", "GND")})]
    comps, nets = [], {}
    for ref, val, typ, pins in parts:
        comps.append({"reference": ref, "lib_id": lib_id if ref == "U1" else "", "value": val, "type": typ,
                      "mpn": mpn if ref == "U1" else "",
                      "pins": [{"number": n, "name": name} for n, (name, _) in pins.items()]})
        for num, (name, net) in pins.items():
            nets.setdefault(net, {"pins": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_name": name})
    ctx = build_analysis_context(comps, nets, {})
    dividers = detect_voltage_dividers(ctx)["voltage_dividers"]
    return next(r for r in detect_power_regulators(ctx, dividers) if r["ref"] == "U1"), dividers


class OutputVoltage(unittest.TestCase):
    def test_divider_uses_the_members_reference(self):
        for value, divider, volts in (("MP1482DS", ("26.1k", "10k"), 3.332), ("MP9486A", ("240k", "10k"), 5.0),
                                      ("MP1584EN", ("210k", "40.2k"), 4.979), ("AP63200WU", ("158k", "30.1k"), 4.999)):
            with self.subTest(value):
                reg, _ = _buck(value, divider)
                self.assertEqual((reg["estimated_vout"], reg["vref_source"]), (volts, "lookup"))

    def test_fixed_member_with_fb_on_its_output(self):
        for value, volts in (("AP63203WU-7", 3.3), ("AP63205WU", 5.0)):
            with self.subTest(value):
                reg, _ = _buck(value)
                self.assertEqual((reg["estimated_vout"], reg["vref_source"], reg["output_rail"]),
                                 (volts, "fixed_suffix", "VBUCK"))

    def test_divider_on_a_fixed_members_fb_pin_is_listed_not_used(self):
        reg, dividers = _buck("AP63203WU", ("22k", "22k"), rail="+3V3")
        self.assertEqual(reg["estimated_vout"], 3.3)
        self.assertNotIn("assumed_vref", reg)
        self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R1")
        self.assertEqual(_scan_fixable({"power_regulators": [reg], "voltage_dividers": dividers}), [])

    def test_blank_value_uses_the_divider_of_the_part_its_mpn_names(self):
        reg, _ = _buck("", ("71.5k", "5.1k"), lib_id="Regulator_Switching:AP63205WU", mpn="AP63200WU-7")
        self.assertEqual((reg["estimated_vout"], reg["vref_source"]), (12.016, "lookup"))

    def test_member_without_a_row_is_marked_heuristic(self):
        for value in ("MP1484EN", "MP9486", "AP63202WU"):
            with self.subTest(value):
                reg, _ = _buck(value, ("26.1k", "10k"))
                self.assertEqual(reg["vref_source"], "heuristic")


class SpiceFeedback(unittest.TestCase):
    def test_divider_is_compared_with_the_members_reference(self):
        for value, divider, rail, vfb in (("MP1482DS-LF-Z", ("26.1k", "10k"), "+3V3", 0.9141),
                                          ("MP9486A", ("240k", "10k"), "+5V", 0.2)):
            with self.subTest(value):
                reg, _ = _buck(value, divider, rail)
                volts = {"+3V3": 3.3, "+5V": 5.0}[rail]
                result = evaluate_regulator_feedback(
                    reg, {"vfb_sim": vfb, "expected": str(vfb), "vin": str(volts), "vin_from": "rail_name"})
                self.assertEqual(result["status"], "pass", result)


if __name__ == "__main__":
    unittest.main()
