"""A part's own Value that only repeats its reference reads no value."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.values import component_value  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


class ComponentValue(unittest.TestCase):
    def test_value_repeating_the_reference_reads_none(self):
        self.assertIsNone(component_value({"reference": "R7", "value": "R7"}, "resistor"))

    def test_the_comparison_ignores_case(self):
        self.assertIsNone(component_value({"reference": "R7", "value": "r7"}, "resistor"))

    def test_a_value_naming_another_reference_still_reads(self):
        self.assertEqual(component_value({"reference": "R5", "value": "R22"}, "resistor"), 22.0)

    def test_an_ordinary_value_reads(self):
        self.assertEqual(component_value({"reference": "R1", "value": "4k7"}, "resistor"), 4700.0)

    def test_led_series_resistor_valued_its_reference_gives_no_current_record(self):
        from validation_detectors import validate_led_resistors
        pins = {"+5V": [("D1", "2")], "N1": [("D1", "1"), ("R7", "1")], "GND": [("R7", "2")]}
        nets = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="", pin_type="passive")
                                        for r, p in ps],
                    "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
                for n, ps in pins.items()}
        comps = [{"reference": "D1", "type": "led", "value": "LED_RED", "lib_id": "Device:LED"},
                 {"reference": "R7", "type": "resistor", "value": "R7"}]
        ctx = build_analysis_context(comps, nets, {}, known_power_rails={"+5V", "GND"})
        summaries = [f["summary"] for f in validate_led_resistors(ctx) if f.get("rule_id") == "LR-001"]
        self.assertFalse([s for s in summaries if "R7" in s], summaries)

    def test_source_sense_resistor_valued_its_reference_is_not_a_sense_resistor(self):
        from signal_detectors import detect_bridge_circuits, detect_transistor_circuits
        def run(value):
            pins = {"G": [("Q1", "1", "G", "input")], "D": [("Q1", "3", "D", "passive")],
                    "S": [("Q1", "2", "S", "passive"), ("R1", "1", "~", "passive")],
                    "GND": [("R1", "2", "~", "passive")]}
            nets = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                            for r, p, pn, t in ps],
                        "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
                    for n, ps in pins.items()}
            comps = [{"reference": "Q1", "type": "transistor", "value": "2N7002",
                      "lib_id": "Device:Q_NMOS_GDS", "pins": [], "footprint": ""},
                     {"reference": "R1", "type": "resistor", "value": value, "lib_id": "Device:R",
                      "pins": [], "footprint": ""}]
            ctx = build_analysis_context(comps, nets, {}, known_power_rails={"GND"})
            _, matched, fet_pins = detect_bridge_circuits(ctx)
            out = detect_transistor_circuits(ctx, matched, fet_pins)
            return [c.get("source_sense_resistor") for c in out if c["reference"] == "Q1"]
        self.assertEqual([r["reference"] for r in run("0.1")], ["R1"])
        self.assertEqual(run("R1"), [None])


if __name__ == "__main__":
    unittest.main()
