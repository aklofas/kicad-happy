"""what_if on a divider arm made of parallel parts: changing any member recomputes the arm's
equivalent from that member and the unchanged ones; --suggest-fixes gives the equivalent the
group needs and names the group instead of its first ref."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

WHAT_IF = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts" / "what_if.py"

# 10k / (R2 || R3, 10k each = 5k), as detect_voltage_dividers emits it
DIVIDER = {"detector": "detect_voltage_dividers", "rule_id": "VD-DET",
           "detection_id": "voltage_dividers:000000000001",
           "r_top": {"ref": "R1", "value": "10k", "ohms": 10000.0},
           "r_bottom": {"ref": "R2", "value": "2 resistors parallel", "ohms": 5000.0,
                        "parallel_refs": ["R2", "R3"]},
           "top_net": "+3V3", "mid_net": "FB", "bottom_net": "GND", "ratio": 0.333333,
           "components": ["R1", "R2", "R3"]}
REGULATOR = {"detector": "detect_power_regulators", "rule_id": "PR-DET", "ref": "U1",
             "detection_id": "power_regulators:000000000002",
             "value": "TPS54040", "output_rail": "+3V3", "estimated_vout": 2.4,
             "assumed_vref": 0.8, "vref_source": "lookup", "fb_net": "FB",
             "feedback_divider": {"r_top": {"ref": "R1", "ohms": 10000.0, "value": "10k"},
                                  "r_bottom": {"ref": "R2", "ohms": 5000.0, "value": "2 resistors parallel",
                                               "parallel_refs": ["R2", "R3"]},
                                  "ratio": 0.333333}}
COMPONENTS = [{"reference": r, "type": "resistor", "value": "10k"} for r in ("R1", "R2", "R3", "R13", "R14", "R15")]


# R13 + R14 in series from the output, named for R14
OPAMP = {"detector": "detect_opamp_circuits", "rule_id": "OA-DET", "reference": "U6", "unit": 1,
         "detection_id": "opamp_circuits:000000000003", "configuration": "inverting",
         "feedback_resistor": {"ref": "R14", "ohms": 147000.0, "path_components": ["R13", "R14"]},
         "input_resistor": {"ref": "R15", "ohms": 3000.0}, "gain": -49.0, "gain_dB": 33.8,
         "components": ["U6"]}


def _run(*args, patched=False):
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "sch.json")
        out = os.path.join(tmp, "patched.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"analyzer_type": "schematic", "findings": [DIVIDER, REGULATOR, OPAMP],
                       "components": COMPONENTS}, f)
        extra = ["--output", out] if patched else []
        r = subprocess.run([sys.executable, str(WHAT_IF), p, *args, *extra], capture_output=True,
                           text=True, encoding="utf-8", cwd=tmp)
        if patched:
            with open(out, encoding="utf-8") as f:
                return r, json.load(f)
    return r


class FeedbackPath(unittest.TestCase):
    def test_a_part_of_the_path_recomputes_no_gain(self):
        for change in ("R13=100k", "R14=100k", "R14=200k"):
            with self.subTest(change=change):
                r = _run(change)
                self.assertEqual(r.returncode, 0, r.stderr)
                (stage,) = json.loads(r.stdout)["affected_subcircuits"]
                self.assertEqual(stage["delta"], [])
                self.assertIn("the gain of U6 is not recomputed", r.stderr)

    def test_the_input_resistor_still_does(self):
        r = _run("R15=1.5k")
        (stage,) = json.loads(r.stdout)["affected_subcircuits"]
        self.assertEqual(stage["after"]["gain"], -98.0)
        self.assertNotIn("not recomputed", r.stderr)


class ParallelArm(unittest.TestCase):
    def _ratio_after(self, change):
        r = _run(change)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        vd = [s for s in out["affected_subcircuits"] if s["type"] == "voltage_dividers"]
        self.assertEqual(len(vd), 1, out)
        return vd[0]["after"]["ratio"]

    def test_changing_the_first_member_keeps_the_other(self):
        # 20k || 10k = 6.667k; ratio 6.667 / 16.667 = 0.4
        self.assertEqual(self._ratio_after("R2=20k"), 0.4)

    def test_changing_the_second_member_is_found(self):
        self.assertEqual(self._ratio_after("R3=20k"), 0.4)

    def test_recomputed_arm_value_names_the_new_equivalent(self):
        # 20k || 10k = 6.667k; the arm no longer reads "2 resistors parallel"
        r, out = _run("R2=20k", patched=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        vd = next(f for f in out["findings"] if f["rule_id"] == "VD-DET")
        self.assertEqual(vd["r_bottom"]["value"], "6.67k\u03a9")
        self.assertAlmostEqual(vd["r_bottom"]["ohms"], 20000.0 * 10000.0 / 30000.0, places=6)

    def test_unchanged_arm_keeps_its_group_value(self):
        r, out = _run("R1=20k", patched=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        vd = next(f for f in out["findings"] if f["rule_id"] == "VD-DET")
        self.assertEqual(vd["r_bottom"]["value"], "2 resistors parallel")
        self.assertEqual(vd["r_top"]["value"], "20k")

    def test_suggest_fixes_names_the_group(self):
        # +3V3 at Vref 0.8 V: target ratio 0.8/3.3; bottom equivalent = 10k * t / (1 - t) = 3200 ohms
        r = _run("--suggest-fixes")
        self.assertEqual(r.returncode, 0, r.stderr)
        fix = json.loads(r.stdout)["fix_suggestions"][0]
        best = fix["suggestions"][0]
        self.assertEqual(best["ref"], "R2")
        self.assertAlmostEqual(best["ideal"], 3200.0, places=6)
        self.assertEqual(best["combined_refs"], ["R2", "R3"])
        self.assertIn("parallel group R2, R3", best["note"])
        # the E24 value (3.3k) replaces the equivalent: 3.3k / 13.3k
        ratio = [d for d in fix["delta_with_e24"] if d["field"] == "ratio"][0]
        self.assertEqual(ratio["after"], round(3300 / 13300, 6))
        text = _run("--suggest-fixes", "--text").stdout
        self.assertIn("combined R2+R3", text)


if __name__ == "__main__":
    unittest.main()
