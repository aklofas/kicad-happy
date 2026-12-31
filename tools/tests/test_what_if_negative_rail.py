"""what_if --suggest-fixes compares an inverting regulator's Vout with its negative rail by magnitude."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from what_if import _scan_fixable  # noqa: E402


def _signal(rail, vout, **fb):
    r_top = {"ref": "R1", "value": "30k", "ohms": 30000.0}
    r_bottom = {"ref": "R2", "value": "10k", "ohms": 10000.0}
    return {"power_regulators": [{"ref": "U1", "estimated_vout": vout, "assumed_vref": 1.2,
                                  "output_rail": rail,
                                  "feedback_divider": {"r_top": r_top, "r_bottom": r_bottom, **fb}}],
            "feedback_networks": [{"r_top": r_top, "r_bottom": r_bottom, "ratio": 0.25}]}


def _targets(rail, vout, **fb):
    return [round(i["target_value"], 4) for i in _scan_fixable(_signal(rail, vout, **fb))]


class NegativeRailTest(unittest.TestCase):
    """Analytic: |Vout| = Vref / ratio with Vref 1.2 V, so 30k / 10k (0.25) gives 4.8 V and 5 V
    needs 0.24, or 1 - 0.24 = 0.76 where the reference sits across the upper resistor."""

    def test_negative_rail_mismatch_is_fixable(self):
        self.assertEqual(_targets("-5V", -4.8), [0.24])
        self.assertIn("error 4.0%", _scan_fixable(_signal("-5V", -4.8))[0]["issue"])

    def test_negative_rail_on_a_three_terminal_adjustable(self):
        self.assertEqual(_targets("-5V", -4.8, reference="out_adj"), [0.76])

    def test_negative_rail_within_2_percent_is_left_alone(self):
        self.assertEqual(_targets("-5V", -4.95), [])

    def test_positive_rail_is_unchanged(self):
        self.assertEqual(_targets("+5V", 4.8), [0.24])
        self.assertEqual(_targets("+5V", 4.95), [])

    def test_opposite_signs_are_skipped(self):
        """+5V with a computed -4.8 V used to get a ratio of 0.24, a fix that leaves Vout negative."""
        self.assertEqual(_targets("-5V", 4.8), [])
        self.assertEqual(_targets("+5V", -4.8), [])

    def test_a_name_without_the_sign_is_a_negative_rail(self):
        self.assertEqual(_targets("VEE_5V", -4.8), [0.24])
        self.assertIn("implies -5.0V (error 4.0%)", _scan_fixable(_signal("VEE_5V", -4.8))[0]["issue"])
        self.assertEqual(_targets("VEE_5V", -4.95), [])

    def test_zero_or_unnamed_rail_is_skipped(self):
        self.assertEqual(_targets("0V", 4.8), [])
        self.assertEqual(_targets("0V", -4.8), [])
        self.assertEqual(_targets("VOUT", -4.8), [])

    def test_cli_suggests_resistors_for_a_negative_rail(self):
        findings = [{"detector": "detect_power_regulators", **_signal("-5V", -4.8)["power_regulators"][0]},
                    {"detector": "detect_voltage_dividers", **_signal("-5V", -4.8)["feedback_networks"][0]}]
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "sch.json")
            with open(src, "w", encoding="utf-8") as f:
                json.dump({"analyzer_type": "schematic", "findings": findings, "components": []}, f)
            r = subprocess.run([sys.executable, str(SCRIPTS / "what_if.py"), src, "--suggest-fixes"],
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        fixes = json.loads(r.stdout)["fix_suggestions"]
        self.assertEqual([round(f["target_value"], 4) for f in fixes], [0.24])
        self.assertEqual({s["ref"] for s in fixes[0]["suggestions"]}, {"R1", "R2"})


if __name__ == "__main__":
    unittest.main()
