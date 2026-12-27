"""what_if on a divider arm made of parallel parts: changing any member recomputes the arm's
equivalent from that member and the unchanged ones; --suggest-fixes gives the equivalent the
group needs and names the group instead of its first ref."""
import json, os, shutil, subprocess, sys, tempfile, unittest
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

# a crystal circuit read from the IC's own crystal pins names its feedback resistor by reference only
CRYSTAL = {"detector": "detect_crystal_circuits", "rule_id": "XL-DET", "reference": "U1", "value": "SC16IS752IPW",
           "detection_id": "crystal_circuits:000000000005", "type": "ic_crystal_pins", "ic_reference": "U1",
           "load_caps": [{"ref": "C1", "value": "36pF", "farads": 3.6e-11, "net": "XTAL1"},
                         {"ref": "C2", "value": "36pF", "farads": 3.6e-11, "net": "XTAL2"}],
           "feedback_resistor": "R5", "effective_load_pF": 21.0, "components": ["U1"]}


def _run(*args, patched=False, findings=(DIVIDER, REGULATOR, OPAMP)):
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "sch.json")
        out = os.path.join(tmp, "patched.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"analyzer_type": "schematic", "findings": list(findings),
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

    def test_the_warning_comes_once(self):
        for changes, refs in ((("R13=1k,2k,3k",), "R13"), (("R13=1k+-5%",), "R13"),
                              (("R13=1k+-5%", "R14=2k+-5%"), "R13, R14")):
            with self.subTest(changes=changes):
                r = _run(*changes)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("the gain of U6 is not recomputed"), 1, r.stderr)
                self.assertIn(f"R13 + R14; {refs}'s change is not applied there", r.stderr)

    def test_a_crystal_record_names_its_resistor_only(self):
        for change in ("C1=33p", "C1=33p+-5%", "C1=22p,33p"):
            with self.subTest(change=change):
                r = _run(change, findings=[CRYSTAL])
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("feedback_resistor", r.stderr)
                self.assertIn('"effective_load_pF"', r.stdout)

    def test_the_input_resistor_still_does(self):
        r = _run("R15=1.5k")
        (stage,) = json.loads(r.stdout)["affected_subcircuits"]
        self.assertEqual(stage["after"]["gain"], -98.0)
        self.assertNotIn("not recomputed", r.stderr)
        self.assertNotIn("gives no gain", r.stderr)


class WithheldGain(unittest.TestCase):
    """A stage the analyzer gave no gain (a trimmer, a switched resistor) gets none here."""

    def _stage(self, configuration):
        return {**{k: v for k, v in OPAMP.items() if not k.startswith("gain")}, "configuration": configuration,
                "feedback_resistor": {"ref": "R14", "ohms": 147000.0}}

    def test_a_resistor_change_writes_no_gain(self):
        for configuration in ("inverting", "non_inverting", "compensator"):
            for change in ("R15=1.5k", "R14=100k", "R15=1.5k+-5%"):
                with self.subTest(configuration=configuration, change=change):
                    r, out = _run(change, patched=True, findings=[self._stage(configuration)])
                    self.assertEqual(r.returncode, 0, r.stderr)
                    (stage,) = out["findings"]
                    self.assertNotIn("gain", stage)
                    self.assertNotIn("gain_dB", stage)
                    self.assertEqual(stage[{"R15": "input_resistor", "R14": "feedback_resistor"}[change[:3]]]["ohms"],
                                     100000.0 if change.startswith("R14") else 1500.0)
                    self.assertIn("the analysis gives no gain for U6", r.stderr)

    def test_the_warning_comes_once(self):
        for changes in (("R15=1k,2k,3k",), ("R15=1.5k+-5%",), ("R15=1.5k", "R14=100k")):
            with self.subTest(changes=changes):
                r = _run(*changes, findings=[self._stage("inverting")])
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("gives no gain for U6"), 1, r.stderr)
        # beside a feedback path of several parts, whose own warning covers only a change to its parts
        on_path = {k: v for k, v in OPAMP.items() if not k.startswith("gain")}
        for changes, refs in ((("R15=1.5k",), "R15"), (("R15=1k,2k",), "R15"), (("R15=1.5k", "R14=100k"), "R15"),
                              (("R14=100k",), None)):
            with self.subTest(changes=changes, path=True):
                r = _run(*changes, findings=[on_path])
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("gives no gain for U6"), 1 if refs else 0, r.stderr)
                if refs:
                    self.assertIn(f"none is computed from {refs}'s change", r.stderr)

    def test_fix_proposes_no_resistor(self):
        r = _run("--fix", "opamp_circuits[0]", "--target", "-10", findings=[self._stage("inverting")])
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr.count("gives no gain for U6"), 1, r.stderr)
        r = _run("--fix", "opamp_circuits[0]", "--target", "-10")
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("ngspice"), "ngspice not installed")
    def test_spice_shows_a_gain_only_where_the_record_has_one(self):
        stage = {**self._stage("inverting"), "value": "LM358", "inverting_input_net": "FB",
                 "non_inverting_input_net": "GND", "output_net": "OUT"}
        for finding, shown in ((stage, False), ({**stage, "gain": -49.0, "gain_dB": 33.8}, True)):
            for text in ((), ("--text",)):
                with self.subTest(shown=shown, text=text):
                    r = _run("R15=1.5k", "--spice", "--offline", *text, findings=[finding])
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual("SPICE gain_dB" in r.stdout if text else "spice_delta" in r.stdout, shown,
                                     r.stdout)
                    self.assertEqual(r.stderr.count("--spice shows no figures"), 0 if shown else 1, r.stderr)

    @unittest.skipUnless(shutil.which("ngspice"), "ngspice not installed")
    def test_spice_says_why_a_stage_gets_no_figures(self):
        parts = {"feedback_capacitor": {"ref": "C1", "farads": 1e-10}, "input_resistor": {"ref": "R15", "ohms": 2e6}}
        base = {**{k: v for k, v in self._stage("integrator").items() if k != "feedback_resistor"}, "value": "LM324",
                "inverting_input_net": "FB", "non_inverting_input_net": "GND", "output_net": "OUT"}
        for configuration, why in (("integrator", "no DC feedback"), ("compensator", "feedback network"),
                                   ("transimpedance", "no current"), ("inverting", "adjustable or set by more parts")):
            with self.subTest(configuration=configuration):
                r = _run("C1=1n", "--spice", "--offline", findings=[{**base, **parts, "configuration": configuration}])
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("spice_delta", r.stdout)
                (line,) = [ln for ln in r.stderr.splitlines() if "--spice shows no figures" in ln]
                self.assertIn("U6", line)
                self.assertIn(why, line)

    def test_a_tolerance_spreads_no_gain(self):
        r = _run("R15=1.5k+-5%", findings=[self._stage("inverting")])
        self.assertEqual(json.loads(r.stdout)["affected_subcircuits"][0]["tolerance"], [])


class WithheldCurrent(unittest.TestCase):
    """A motor driver's sense resistor: the analyzer gives no current, so none is computed here."""

    def _shunt(self, i50=None, i100=None):
        return {"detector": "detect_current_sense", "rule_id": "CS-DET", "detection_id": "current_sense:000000000004",
                "shunt": {"ref": "R1", "value": "0.11", "ohms": 0.11},
                "sense_ic": {"ref": "U1", "value": "TMC2209"}, "high_net": "SHUNT", "low_net": "GND",
                "max_current_50mV_A": i50, "max_current_100mV_A": i100, "components": ["R1", "U1"]}

    def test_a_change_computes_no_current_and_says_so_once(self):
        for change in ("R1=0.2", "R1=0.2+-5%", "R1=0.1,0.2,0.3"):
            with self.subTest(change=change):
                r = _run(change, findings=[self._shunt()])
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("gives no current for R1;"), 1, r.stderr)
                self.assertNotIn("max_current", r.stdout)
                self.assertIn("current sense R1 (the analysis gives no current)", r.stdout)
        _, out = _run("R1=0.2", patched=True, findings=[self._shunt()])
        (rec,) = out["findings"]
        self.assertEqual((rec["shunt"]["ohms"], rec["max_current_50mV_A"], rec["max_current_100mV_A"]),
                         (0.2, None, None))

    def test_fix_proposes_no_resistor(self):
        r = _run("--fix", "current_sense[0]", "--target", "2", findings=[self._shunt()])
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr.count("gives no current for R1"), 1, r.stderr)

    @unittest.skipUnless(shutil.which("ngspice"), "ngspice not installed")
    def test_spice_shows_a_current_only_where_the_record_has_one(self):
        r = _run("R1=0.2", "--spice", "--offline", "--text", findings=[self._shunt()])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("i_at_", r.stdout)
        r = _run("R1=0.2", "--spice", "--offline", "--text", findings=[self._shunt(0.455, 0.909)])
        self.assertIn("i_at_50mV_A", r.stdout)

    def test_a_record_with_currents_is_recomputed(self):
        shunt = self._shunt(0.455, 0.909)
        r, out = _run("R1=0.2", patched=True, findings=[shunt])
        self.assertNotIn("no current", r.stderr)
        self.assertNotIn("no current", _run("R1=0.2", "--text", findings=[shunt]).stdout)
        self.assertEqual(out["findings"][0]["max_current_100mV_A"], 0.5)
        r = _run("--fix", "current_sense[0]", "--target", "2", findings=[shunt])
        self.assertEqual(r.returncode, 0, r.stderr)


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
