"""A value in the wrong unit for its part type is not read: farads and henries on a resistor,
ohms on an inductor."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import signal_detectors as sd  # noqa: E402
from kicad_core.values import parse_value  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_voltage_derating  # noqa: E402


class ValueReadings(unittest.TestCase):
    def check(self, cases):
        for text, ctype, want in cases:
            got = parse_value(text, component_type=ctype)
            self.assertIsNotNone(got, msg=text)
            self.assertAlmostEqual(got / want if want else got, 1.0 if want else 0.0, places=9, msg=text)

    def test_rkm_and_si_readings_stay(self):
        self.check([("4R7", "resistor", 4.7), ("4k7", "resistor", 4700.0), ("0R1", "resistor", 0.1),
                    ("10k 1%", "resistor", 1e4), ("100R", "resistor", 100.0),
                    ("100n", "capacitor", 1e-7), ("1µ", "capacitor", 1e-6), ("u1", "capacitor", 1e-7),
                    ("4U7", "capacitor", 4.7e-6), ("4.7uH", "inductor", 4.7e-6),
                    ("2U2", "inductor", 2.2e-6), ("600R", "ferrite_bead", 600.0),
                    ("10k", None, 1e4)])

    def test_capacitance_or_inductance_on_a_resistor_is_not_ohms(self):
        for text in ("0.1uF", "10uF", "470 nH", "22 pF", "1200uH"):
            self.assertIsNone(parse_value(text, component_type="resistor"), msg=text)

    def test_tolerance_letters_on_a_resistor_and_untyped_values_keep_their_reading(self):
        self.check([("1MF", "resistor", 1e6), ("0F", "resistor", 0.0), ("220h", "resistor", 220.0),
                    ("0.1uF", None, 1e-7)])

    def test_ohms_on_an_inductor_is_not_henries(self):
        for text in ("220r 700mA", "600R", "470Ohm", "220 ohm, 3 A", "120 ohm", "30Ω", "1.5kΩ 100MHz"):
            self.assertIsNone(parse_value(text, component_type="inductor"), msg=text)

    def test_inductances_with_a_series_resistance_stay_read(self):
        self.check([("470nH,15mOhm", "inductor", 4.7e-7), ("6.5 uH, 18 mOhm", "inductor", 6.5e-6),
                    ("16m H 0.7 R", "inductor", 0.016), ("L_22uH_2.6A_42mOhm_SMT", "inductor", 2.2e-5)])


def _nets(pairs):
    return {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="~", pin_type="passive")
                                    for r, p in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in pairs.items()}


def _lc(l_value):
    comps = [{"reference": "L1", "type": "inductor", "value": l_value, "lib_id": "Device:L",
              "footprint": "", "pins": []},
             {"reference": "C1", "type": "capacitor", "value": "100n", "lib_id": "Device:C",
              "footprint": "", "pins": []}]
    nets = _nets({"IN": [("L1", "1")], "OUT": [("L1", "2"), ("C1", "1")], "GND": [("C1", "2")]})
    ctx = build_analysis_context(comps, nets, {}, known_power_rails={"+5V"})
    return sd.detect_lc_filters(ctx)


class Consumers(unittest.TestCase):
    def test_ferrite_valued_in_ohms_on_an_inductor_symbol_forms_no_lc_filter(self):
        self.assertEqual(_lc("600R"), [])
        self.assertEqual(len(_lc("10uH")), 1)

    def test_capacitance_on_a_resistor_to_ground_has_no_dissipation_check(self):
        nets = _nets({"+12V": [("R1", "1")], "GND": [("R1", "2")]})
        comps = [{"reference": "R1", "type": "resistor", "value": "0.1uF",
                  "footprint": "Resistor_SMD:R_0402_1005Metric", "lib_id": "Device:R"}]
        ctx = build_analysis_context(comps, nets, {}, known_power_rails={"+12V"})
        found = [f for f in analyze_voltage_derating(ctx, {}) if f["rule_id"] in ("VD-003", "VD-004")]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
