# tools/tests/test_regulator_phases.py
"""Pins detect_power_regulators behaviour across its screen/build phases and post-loop passes."""
import contextlib, copy, hashlib, io, json, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.parts import lookup_regulator_vref  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.pipeline import build_rail_map  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402
from validation_detectors import validate_feedback_stability  # noqa: E402
from what_if import _scan_fixable  # noqa: E402
from lookup_helpers import get_facts  # noqa: E402
from detection_schema import _recalc_regulator_feedback  # noqa: E402

EXAMPLE_EXTRACTION = SCRIPTS.parents[1] / "datasheets" / "examples" / "lm2596-adj.json"

_TYPES = {"U": "ic", "L": "inductor", "R": "resistor", "RV": "resistor", "C": "capacitor", "D": "diode"}


def _ctx(parts, mpn=None, cache_dir=None):
    """Build a context from ``(ref, lib_id, value, {pin_num: (pin_name, net)})`` tuples."""
    components, nets = [], {}
    for ref, lib_id, value, pins in parts:
        components.append({
            "reference": ref, "lib_id": lib_id, "value": value,
            "type": _TYPES[ref.rstrip("0123456789")],
            "pins": [{"number": n, "name": name} for n, (name, _) in pins.items()],
        })
        if mpn and ref.startswith("U"):
            components[-1]["mpn"] = mpn
        for num, (name, net) in pins.items():
            nets.setdefault(net, {"pins": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_name": name})
    return build_analysis_context(components, nets, {}, cache_dir=cache_dir)


def _fb_divider(top, r_top, r_bottom, mid="FB", refs=("R1", "R2")):
    return {"r_top": {"ref": refs[0], "ohms": r_top, "value": str(r_top)},
            "r_bottom": {"ref": refs[1], "ohms": r_bottom, "value": str(r_bottom)},
            "top_net": top, "mid_net": mid, "bottom_net": "GND",
            "ratio": r_bottom / (r_top + r_bottom)}


def _adj_ldo(value, out, lib_id="Custom:Adjustable"):
    return ("U1", lib_id, value,
            {"1": ("VIN", "+12V"), "2": ("VOUT", out), "3": ("FB", "FB"), "4": ("GND", "GND")})


def _extraction_cache(root, mpn, vref, with_pdf, local_path=None):
    """A v1.4 extraction cache for *mpn* whose feedback reference is *vref*; untrusted without its PDF."""
    data = json.loads(EXAMPLE_EXTRACTION.read_text(encoding="utf-8"))
    data["source"]["mpn"] = mpn
    data["source"]["local_path"] = local_path or mpn + ".pdf"
    data["regulator"]["reference_voltage"][0].update(typ=vref, min=None, max=None)
    pdf = b"%PDF-1.4 test"
    data["source"]["sha256"] = "sha256:" + hashlib.sha256(pdf).hexdigest()
    cache = Path(root) / "datasheets" / "extracted"
    cache.mkdir(parents=True)
    (cache / (mpn + ".json")).write_text(json.dumps(data), encoding="utf-8")
    if with_pdf:
        (cache.parent / (mpn + ".pdf")).write_bytes(pdf)
    return cache


def _divider(top, mid, bottom):
    return {"r_top": {"ref": "R1", "ohms": 10000.0, "value": "10k"},
            "r_bottom": {"ref": "R2", "ohms": 10000.0, "value": "10k"},
            "top_net": top, "mid_net": mid, "bottom_net": bottom, "ratio": 0.5}


def _three_terminal(value, out, vin="VIN_RAW"):
    """An LM317-style adjustable: ADJ, VO, VI and no ground pin."""
    return ("U1", "Regulator_Linear:" + value, value,
            {"1": ("ADJ", "ADJ"), "2": ("VO", out), "3": ("VI", vin)})


_BUCK_PINS = {"1": ("SW", "SW_NODE"), "2": ("FB", "FB"), "3": ("VIN", "+12V")}


def _switcher(value, out):
    """A buck on a custom symbol: SW drives L2 to *out*, FB on the "FB" net."""
    return [("U1", "Custom:" + value, value,
             {"1": ("VIN", "+24V"), "2": ("SW", "SW_NODE"), "3": ("FB", "FB"), "4": ("GND", "GND")}),
            ("L2", "Device:L", "33uH", {"1": ("1", "SW_NODE"), "2": ("2", out)})]


_INDUCTOR = ("L1", "Device:L", "10uH", {"1": ("1", "SW_NODE")})


class RegulatorPhases(unittest.TestCase):
    def test_keyword_pmic_without_pins_yields_keyword_only_record(self):
        ctx = _ctx([("U1", "Regulator_Linear:AMS1117-3.3", "LDO PMIC", {})])
        regs = detect_power_regulators(ctx, [])
        self.assertEqual([r["ref"] for r in regs], ["U1"])
        self.assertEqual(regs[0]["detector"], "detect_power_regulators")
        self.assertEqual(regs[0]["rule_id"], "PR-DET")
        self.assertEqual(regs[0]["topology"], "unknown")
        self.assertNotIn("vref_source", regs[0])

    def test_fixed_suffix_ldo_estimates_vout_and_ldo_topology(self):
        ctx = _ctx([("U2", "Regulator_Linear:AMS1117-3.3", "AMS1117-3.3",
                     {"1": ("GND", "GND"), "2": ("VOUT", "+3V3"), "3": ("VIN", "+5V")})])
        r = detect_power_regulators(ctx, [])[0]
        self.assertEqual(r["topology"], "LDO")
        self.assertEqual(r["estimated_vout"], 3.3)
        self.assertEqual(r["vref_source"], "fixed_suffix")
        self.assertEqual(r["input_rail"], "+5V")
        self.assertEqual(r["output_rail"], "+3V3")

    def test_recom_r78_module_on_a_plain_symbol_is_switching(self):
        # R-78 modules are switching regulators (RECOM R-78C-1.0 REV 3/2019 p1)
        ctx = _ctx([("U1", "lsts-regul:REG_Recom", "R-78C3.3-1.0",
                     {"1": ("Vin", "+12V"), "2": ("GND", "GND"), "3": ("Vout", "+3V3")})])
        r = detect_power_regulators(ctx, [])[0]
        self.assertEqual(r["topology"], "switching")
        self.assertEqual(r["estimated_vout"], 3.3)
        self.assertEqual(r["output_rail"], "+3V3")

    def test_78xx_footprint_modules_are_switching_and_78xx_regulators_linear(self):
        pins = {"1": ("VI", "+12V"), "2": ("GND", "GND"), "3": ("VO", "+5V")}
        for lib_id, value, topology in [
                ("myLib:R-78E5.0-0.5", "IC1", "switching"),
                ("Regulator_Linear:LM7805_TO220", "OKI-78SR-5", "switching"),
                ("Regulator_Linear:LM7805_TO220", "LM7805", "LDO"),
                ("murata-ml:OKI-78SR-5", "L7805CV", "LDO")]:
            r = detect_power_regulators(_ctx([("U1", lib_id, value, pins)]), [])[0]
            self.assertEqual(r["topology"], topology, (lib_id, value))

    def test_inverting_regulator_negates_vout_and_fb_at_top_cross_reference(self):
        # the divider's mid net X never returns to U3: FB senses its top rail, the divider is not feedback
        ctx = _ctx([("U3", "Regulator_Switching:LT3581", "LT3581", _BUCK_PINS), _INDUCTOR])
        r = detect_power_regulators(ctx, [_divider("FB", "X", "GND")])[0]
        self.assertEqual(r["topology"], "switching")
        self.assertEqual(r["inductor"], "L1")
        self.assertNotIn("feedback_divider", r)
        self.assertEqual(r["output_rail"], "FB")

        ctx = _ctx([("U3", "Regulator_Switching:LT3581", "LT3581 inverting", _BUCK_PINS), _INDUCTOR])
        r = detect_power_regulators(ctx, [_divider("OUT", "FB", "GND")])[0]
        self.assertTrue(r["inverting"])
        self.assertLess(r["estimated_vout"], 0)

    def test_uuid_sheet_path_does_not_make_an_output_inverting(self):
        # TPS54040 Vref 0.8 V: 0.8 x (31.6k + 10k) / 10k = 3.328 V
        out = "/1b2c3d4e-5f60-4a1b-9c2d-3e4f5a6b7c8d/+3V3"
        r = detect_power_regulators(_ctx([_adj_ldo("TPS54040", out)]), [_fb_divider(out, 31600.0, 10000.0)])[0]
        self.assertNotIn("inverting", r)
        self.assertEqual(r["estimated_vout"], 3.328)

    def test_output_named_v_minus_is_inverting(self):
        ctx = _ctx([("U1", "Regulator_SwitchedCapacitor:TC7660", "TC7660",
                     {"1": ("V+", "+5V"), "2": ("CAP+", "CP"), "3": ("GND", "GND"),
                      "4": ("CAP-", "CN"), "5": ("VOUT", "V-")})])
        r = detect_power_regulators(ctx, [])[0]
        self.assertTrue(r.get("inverting"))

    def test_table_vref_for_tps82085(self):
        # SLVSCN4D eq. 3: VOUT = 0.8 V x (1 + R1/R2) = 0.8 x 673/162 = 3.323 V
        r = detect_power_regulators(_ctx([_adj_ldo("TPS82085SILR", "3V3")]),
                                    [_fb_divider("3V3", 511000.0, 162000.0)])[0]
        self.assertEqual(r["estimated_vout"], 3.323)
        self.assertEqual(r["vref_source"], "lookup")
        self.assertEqual(r["_estimated_vout_provenance"]["source"], "divider_plus_lookup")

    def test_fixed_suffix_part_keeps_vout_with_divider_on_fb(self):
        # LM2596S-12 is the fixed 12 V part (SNVS124E); a divider on its FB pin is listed, not used
        r = detect_power_regulators(_ctx(_switcher("LM2596S-12", "+12V")),
                                    [_fb_divider("+12V", 10000.0, 1000.0)])[0]
        self.assertEqual(r["estimated_vout"], 12.0)
        self.assertEqual(r["vref_source"], "fixed_suffix")
        self.assertEqual(r["_estimated_vout_provenance"]["source"], "fixed_suffix")
        self.assertEqual(r["feedback_divider"]["r_top"]["ref"], "R1")
        self.assertNotIn("assumed_vref", r)

    def test_adjustable_value_on_a_fixed_symbol_takes_its_divider(self):
        # the adjustable LM2596 drawn with the LM2596S-12 symbol: 1.23 V x (1 + 3k / 1k) = 4.92 V
        ctx = _ctx([("U1", "Regulator_Switching:LM2596S-12", "LM2596S-ADJ",
                     {"1": ("VIN", "+24V"), "2": ("SW", "SW_NODE"), "3": ("FB", "FB"), "4": ("GND", "GND")}),
                    ("L2", "Device:L", "33uH", {"1": ("1", "SW_NODE"), "2": ("2", "+5V")})])
        r = detect_power_regulators(ctx, [_fb_divider("+5V", 3000.0, 1000.0)])[0]
        self.assertEqual(r["estimated_vout"], 4.92)
        self.assertEqual(r["vref_source"], "lookup")
        self.assertEqual(r["_estimated_vout_provenance"]["source"], "divider_plus_lookup")

    def test_reel_code_suffix_keeps_divider_estimate(self):
        # AP64501SP-13 is the adjustable AP64501 on a 13-inch reel (DS41980 Rev. 5-2, Ordering
        # Information): 0.8 V x (1 + 31.6k / 10k) = 3.328 V, not 1.3 V
        r = detect_power_regulators(_ctx(_switcher("AP64501SP-13", "+3V3")),
                                    [_fb_divider("+3V3", 31600.0, 10000.0)])[0]
        self.assertNotEqual(r["vref_source"], "fixed_suffix")
        self.assertEqual(r["estimated_vout"], 3.328)
        self.assertEqual(r["assumed_vref"], 0.8)

    def test_unknown_part_vref_chosen_by_rail_name(self):
        # 0.6 V would give 2.493 V; 0.8 V gives 3.323 V, within 10 % of the 3V3 name
        r = detect_power_regulators(_ctx([_adj_ldo("MYBUCK", "3V3")]),
                                    [_fb_divider("3V3", 511000.0, 162000.0)])[0]
        self.assertEqual(r["estimated_vout"], 3.323)
        self.assertEqual(r["assumed_vref"], 0.8)
        self.assertEqual(r["vref_source"], "heuristic")
        self.assertEqual(r["_estimated_vout_provenance"],
                         {"source": "divider_plus_rail_name", "confidence": "heuristic"})

    def test_unknown_part_without_rail_voltage_keeps_first_fit(self):
        r = detect_power_regulators(_ctx([_adj_ldo("MYBUCK", "VOUT")]),
                                    [_fb_divider("VOUT", 511000.0, 162000.0)])[0]
        self.assertEqual(r["assumed_vref"], 0.6)
        self.assertEqual(r["estimated_vout"], 2.493)
        self.assertEqual(r["_estimated_vout_provenance"]["source"], "divider_plus_heuristic")

    def test_mpn_gives_vref(self):
        # TPS54040 Vref 0.8 V, equal divider: 1.6 V
        r = detect_power_regulators(_ctx([_adj_ldo("BUCK", "VOUT_ADJ")], mpn="TPS54040"),
                                    [_fb_divider("VOUT_ADJ", 10000.0, 10000.0)])[0]
        self.assertEqual(r["estimated_vout"], 1.6)
        self.assertEqual(r["vref_source"], "lookup")

    def test_table_vref_beats_a_disagreeing_rail_name(self):
        # A divider that does not make the named voltage is the design's problem, not the Vref's.
        r = detect_power_regulators(_ctx([_adj_ldo("BUCK", "+3V3")], mpn="TPS54040"),
                                    [_fb_divider("+3V3", 10000.0, 10000.0)])[0]
        self.assertEqual(r["estimated_vout"], 1.6)
        self.assertEqual(r["assumed_vref"], 0.8)

    def test_trusted_extraction_vref_wins_over_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _extraction_cache(tmp, "TPS54040", 0.765, with_pdf=True)
            r = detect_power_regulators(_ctx([_adj_ldo("BUCK", "VOUT_ADJ")], mpn="TPS54040", cache_dir=cache),
                                        [_fb_divider("VOUT_ADJ", 10000.0, 10000.0)])[0]
        self.assertEqual(r["estimated_vout"], 1.53)
        self.assertEqual(r["vref_source"], "datasheet")
        self.assertEqual(r["_estimated_vout_provenance"],
                         {"source": "divider_plus_datasheet", "confidence": "deterministic"})

    def test_copied_project_extraction_stays_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _extraction_cache(tmp, "TPS54040", 0.765, with_pdf=True,
                                      local_path="/nonexistent/old-checkout/datasheets/TPS54040.pdf")
            ctx = _ctx([_adj_ldo("BUCK", "VOUT_ADJ")], mpn="TPS54040", cache_dir=cache)
            r = detect_power_regulators(ctx, [_fb_divider("VOUT_ADJ", 10000.0, 10000.0)])[0]
        self.assertEqual(r["vref_source"], "datasheet")
        self.assertEqual(r["estimated_vout"], 1.53)
        self.assertEqual(ctx.diagnostics, [])

    def test_stale_extraction_is_named_once_in_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _extraction_cache(tmp, "TPS54040", 0.765, with_pdf=False)
            ctx = _ctx([_adj_ldo("BUCK", "VOUT_ADJ")], mpn="TPS54040", cache_dir=cache)
            with contextlib.redirect_stderr(io.StringIO()):
                detect_power_regulators(ctx, [_fb_divider("VOUT_ADJ", 10000.0, 10000.0)])
                get_facts("TPS54040", cache_dir=cache, diagnostics=ctx.diagnostics)
        entries = [d for d in ctx.diagnostics if d["source"] == "lookup_helpers.get_facts"]
        self.assertEqual(len(entries), 1, ctx.diagnostics)
        self.assertEqual(entries[0]["exception"], "StaleExtraction")
        self.assertIn("TPS54040", entries[0]["message"])
        self.assertIn("pdf_missing", entries[0]["message"])

    def test_low_or_missing_score_is_named_once_in_diagnostics(self):
        """Oracle: trust_gating.FACTS_MIN_SCORE, 60; one entry a part however often it is read."""
        for quality, why in ((40, "quality 40 below 60"), (59, "quality 59 below 60"), (None, "not scored")):
            sink = []
            facts = SimpleNamespace(quality=quality, stale=False, _cache_context=None)
            with self.subTest(quality=quality), patch("datasheet_types.lookup", return_value=facts), \
                    contextlib.redirect_stderr(io.StringIO()):
                get_facts("TPS1", cache_dir="cache", diagnostics=sink)
                get_facts("TPS1", cache_dir="cache", diagnostics=sink)
                get_facts("TPS2", cache_dir="cache", diagnostics=sink)
                self.assertEqual([(d["exception"], d["message"]) for d in sink],
                                 [("LowScoreExtraction", f"TPS1: extraction {why}"),
                                  ("LowScoreExtraction", f"TPS2: extraction {why}")])

    def test_score_of_60_adds_no_diagnostic(self):
        """Oracle: trust_gating.FACTS_MIN_SCORE, 60, is itself trusted."""
        sink = []
        facts = SimpleNamespace(quality=60, stale=False, _cache_context=None)
        with patch("datasheet_types.lookup", return_value=facts):
            get_facts("TPS1", cache_dir="cache", diagnostics=sink)
        self.assertEqual(sink, [])

    def test_trusted_or_absent_cache_adds_no_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _extraction_cache(tmp, "TPS54040", 0.765, with_pdf=True)
            sink = []
            self.assertIsNotNone(get_facts("TPS54040", cache_dir=cache, diagnostics=sink))
            self.assertIsNone(get_facts("TPS54040", cache_dir=None, diagnostics=sink))
        self.assertEqual(sink, [])

    def test_untrusted_extraction_falls_back_to_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = _extraction_cache(tmp, "TPS54040", 0.765, with_pdf=False)
            r = detect_power_regulators(_ctx([_adj_ldo("BUCK", "VOUT_ADJ")], mpn="TPS54040", cache_dir=cache),
                                        [_fb_divider("VOUT_ADJ", 10000.0, 10000.0)])[0]
        self.assertEqual(r["estimated_vout"], 1.6)
        self.assertEqual(r["vref_source"], "lookup")

    def test_fixed_output_from_mpn(self):
        ctx = _ctx([("U1", "Custom:LDO", "AP7313",
                     {"1": ("VIN", "+5V"), "2": ("VOUT", "+3V3"), "3": ("GND", "GND")})], mpn="AP7313-33SAG-7")
        r = detect_power_regulators(ctx, [])[0]
        self.assertEqual(r["estimated_vout"], 3.3)
        self.assertEqual(r["vref_source"], "fixed_suffix")

    def test_lookup_table_entries(self):
        self.assertEqual(lookup_regulator_vref("TPS63020DSJR", ""), (0.5, "lookup"))
        self.assertEqual(lookup_regulator_vref("TPS82084SILR", ""), (0.8, "lookup"))
        # value keeps precedence over the MPN
        self.assertEqual(lookup_regulator_vref("TPS54040", "", "AP7313-33SAG-7"), (0.8, "lookup"))

    def test_regulator_output_takes_its_sheet_voltage_without_an_estimate(self):
        # TPS630701 with FB strapped to VOUT: no divider, no estimate; the sheet is "5V_regulator".
        ctx = _ctx([("U1", "Custom:TPS630701", "TPS630701RNMR",
                     {"1": ("VIN", "/5V_regulator/VIN_PROT"), "2": ("VOUT", "/5V_regulator/VOUT_SEN"),
                      "3": ("L1", "/5V_regulator/L1"), "4": ("L2", "/5V_regulator/L2"), "5": ("GND", "GND")}),
                    ("U2", "Custom:TPS630701", "TPS630701RNMR",
                     {"1": ("VIN", "/5V_regulator#2/VIN_PROT"), "2": ("VOUT", "/3V3_sheet/+5V"),
                      "5": ("GND", "GND")})])
        regs = [{"ref": "U1", "input_rail": "/5V_regulator/VIN_PROT", "output_rail": "/5V_regulator/VOUT_SEN"},
                {"ref": "U2", "input_rail": "/5V_regulator#2/VIN_PROT", "output_rail": "/3V3_sheet/+5V"},
                {"ref": "U3", "input_rail": "/5V_regulator#3/VOUT", "output_rail": "/5V_regulator#3/VOUT"},
                {"ref": "U4", "topology": "switching", "sw_net": "/3v3_buck/SW", "output_rail": "/3v3_buck/L"},
                # an MCU read as a regulator whose "output" is the buck's switch node, and a core-voltage pin
                {"ref": "U5", "topology": "ic_with_internal_regulator", "output_rail": "/3v3_buck/SW"},
                {"ref": "U6", "topology": "ic_with_internal_regulator", "output_rail": "/3v3_mcu/VCAP"}]
        by_net = build_rail_map(ctx, regs)
        self.assertEqual(by_net.get("/5V_regulator/VOUT_SEN"), 5.0)
        self.assertNotIn("/5V_regulator/VIN_PROT", by_net)
        self.assertNotIn("/5V_regulator/L1", by_net)
        self.assertEqual(by_net.get("/3V3_sheet/+5V"), 5.0)       # the rail's own name wins
        self.assertNotIn("/5V_regulator#3/VOUT", by_net)          # an input is never an output
        self.assertNotIn("/3v3_buck/SW", by_net)
        self.assertNotIn("/3v3_mcu/VCAP", by_net)
        self.assertEqual(by_net.get("/3v3_buck/L"), 3.3)
        self.assertEqual(regs[0]["_output_rail_voltage_provenance"], {"source": "sheet name", "voltage": 5.0})
        self.assertNotIn("_output_rail_voltage_provenance", regs[1])

    def test_sheet_naming_two_voltages_gives_no_stem_voltage(self):
        # "12V_to_5V" names the input and the output; the first token is not the output.
        ctx = _ctx([("U1", "Custom:TPS630701", "TPS630701RNMR",
                     {"1": ("VIN", "/12V_to_5V/VIN"), "2": ("VOUT", "/12V_to_5V/VOUT_SEN"),
                      "5": ("GND", "GND")})])
        regs = [{"ref": "U1", "input_rail": "/12V_to_5V/VIN", "output_rail": "/12V_to_5V/VOUT_SEN"}]
        by_net = build_rail_map(ctx, regs)
        self.assertNotIn("/12V_to_5V/VOUT_SEN", by_net)
        self.assertNotIn("_output_rail_voltage_provenance", regs[0])

    def test_boost_output_is_the_divider_top_not_the_input(self):
        # MT3608: L1 from +5V to SW, D1 SW -> +12V, 19k/1k feedback; Vref 0.6 V: 0.6 x 20 = 12.0 V
        ctx = _ctx([("U1", "Regulator_Switching:MT3608", "MT3608",
                     {"1": ("SW", "SW"), "2": ("GND", "GND"), "3": ("FB", "FB"),
                      "4": ("EN", "+5V"), "5": ("IN", "+5V")}),
                    ("L1", "Device:L", "22uH", {"1": ("1", "+5V"), "2": ("2", "SW")}),
                    ("D1", "Device:D_Schottky", "SS34", {"1": ("K", "+12V"), "2": ("A", "SW")})])
        regs = detect_power_regulators(ctx, [_fb_divider("+12V", 19000.0, 1000.0)])
        r = regs[0]
        self.assertEqual(r["input_rail"], "+5V")
        self.assertEqual(r["output_rail"], "+12V")
        self.assertEqual(r["estimated_vout"], 12.0)
        by_net = build_rail_map(ctx, regs)
        self.assertEqual(by_net.get("+5V"), 5.0)
        self.assertEqual(by_net.get("+12V"), 12.0)

    def test_boost_output_with_a_hyphenated_name_is_positive(self):
        # SX1308 from PSOUT, 73.2k/10k, Vref 0.6 V: 0.6 x 83.2 / 10 = 4.992 V on VCC-5V
        ctx = _ctx([("U1", "Regulator_Switching:SX1308", "SX1308",
                     {"1": ("SW", "SW"), "2": ("GND", "GND"), "3": ("FB", "FB"),
                      "4": ("EN", "PSOUT"), "5": ("IN", "PSOUT")}),
                    ("L1", "Device:L", "4.7uH", {"1": ("1", "PSOUT"), "2": ("2", "SW")})])
        r = detect_power_regulators(ctx, [_fb_divider("VCC-5V", 73200.0, 10000.0)])[0]
        self.assertEqual(r["output_rail"], "VCC-5V")
        self.assertNotIn("inverting", r)
        self.assertEqual(r["estimated_vout"], 4.992)

    def test_inverting_stage_with_inductor_on_the_input_has_no_output_rail(self):
        # LT1617: L1 from +5V to SW, the negative output sits behind a coupling cap; NFB is not an FB pin
        ctx = _ctx([("U1", "Regulator_Switching:LT1617", "LT1617",
                     {"1": ("SW", "SW"), "2": ("GND", "GND"), "3": ("NFB", "NFB"),
                      "4": ("~{SHDN}", "+5V"), "5": ("VIN", "+5V")}),
                    ("L1", "Device:L", "10uH", {"1": ("1", "+5V"), "2": ("2", "SW")})])
        r = detect_power_regulators(ctx, [])[0]
        self.assertEqual(r["input_rail"], "+5V")
        self.assertFalse(r.get("output_rail"))

    def test_led_boost_sense_node_is_not_an_output_rail(self):
        # CAT4139: L1 from +5V to SW; FB is the LED string's current-sense node (FB-at-top divider)
        ctx = _ctx([("U1", "Driver_LED:CAT4139", "CAT4139",
                     {"1": ("SW", "SW"), "2": ("GND", "GND"), "3": ("FB", "FB"),
                      "4": ("SHDN", "+5V"), "5": ("VIN", "+5V")}),
                    ("L1", "Device:L", "22uH", {"1": ("1", "+5V"), "2": ("2", "SW")})])
        r = detect_power_regulators(ctx, [_divider("FB", "X", "GND")])[0]
        self.assertNotIn("feedback_divider", r)
        self.assertFalse(r.get("output_rail"))
        self.assertNotIn("_far_side_is_input", r)

    def test_divider_hanging_from_sensed_rail_is_not_feedback(self):
        # FB tied to +1V5; R1/R2 1k/1k make the DDR reference for U2, not U1's feedback
        ctx = _ctx([("U1", "Custom:Buck", "TPS54202",
                     {"1": ("VIN", "+12V"), "2": ("SW", "SW_NODE"), "3": ("FB", "+1V5"), "4": ("GND", "GND")}),
                    ("L1", "Device:L", "4.7uH", {"1": ("1", "SW_NODE"), "2": ("2", "+1V5")}),
                    ("R1", "Device:R", "1k", {"1": ("~", "+1V5"), "2": ("~", "DDR_VREF")}),
                    ("R2", "Device:R", "1k", {"1": ("~", "DDR_VREF"), "2": ("~", "GND")}),
                    ("U2", "Memory_RAM:MT41K256M16", "MT41K256M16",
                     {"M8": ("VREFCA", "DDR_VREF"), "A9": ("VSS", "GND")})])
        regs = detect_power_regulators(ctx, [_fb_divider("+1V5", 1000.0, 1000.0, mid="DDR_VREF")])
        r = next(r for r in regs if r["ref"] == "U1")
        self.assertNotIn("feedback_divider", r)
        self.assertEqual(r["output_rail"], "+1V5")
        self.assertEqual([f for f in validate_feedback_stability(ctx, regs) if f["rule_id"] == "FS-001"], [])

    def test_def_pin_divider_is_fb_at_top_feedback(self):
        # TPS62410 (SLVS737A pin functions): FB1 connects directly to VOUT1; DEF_1 takes the
        # external resistor network that sets the adjustable output
        ctx = _ctx([("U5", "Regulator_Switching:TPS62410", "TPS62410",
                     {"1": ("VIN", "+5V"), "2": ("SW1", "SW_NODE"), "3": ("FB1", "VCC"),
                      "4": ("DEF_1", "DEF1"), "5": ("GND", "GND")}),
                    ("L1", "Device:L", "2.2uH", {"1": ("1", "SW_NODE"), "2": ("2", "VCC")}),
                    ("R1", "Device:R", "100k", {"1": ("~", "VCC"), "2": ("~", "DEF1")}),
                    ("R2", "Device:R", "56k", {"1": ("~", "DEF1"), "2": ("~", "GND")})])
        divider = _fb_divider("VCC", 100000.0, 56000.0, mid="DEF1")
        r = detect_power_regulators(ctx, [divider])[0]
        self.assertEqual(r["feedback_divider"]["topology"], "fb_at_top")
        self.assertEqual((r["feedback_divider"]["r_top"]["ref"], r["feedback_divider"]["r_bottom"]["ref"]),
                         ("R1", "R2"))
        self.assertEqual(r["output_rail"], "VCC")

    def test_three_terminal_adjustable_uses_the_out_adj_resistor(self):
        # LM317 datasheet: Vout = 1.25 V x (1 + R2/R1), R1 between OUT and ADJ
        r = detect_power_regulators(_ctx([_three_terminal("LM317", "+15V")]),
                                    [_fb_divider("+15V", 249.0, 2730.0, mid="ADJ")])[0]
        self.assertEqual(r["estimated_vout"], 14.955)        # 1.25 x 2979 / 249
        self.assertEqual(r["feedback_divider"]["reference"], "out_adj")
        r = detect_power_regulators(_ctx([_three_terminal("LM337", "-12V")]),
                                    [_fb_divider("-12V", 124.0, 1070.0, mid="ADJ")])[0]
        self.assertEqual(r["estimated_vout"], -12.036)       # -1.25 x 1194 / 124
        r = detect_power_regulators(_ctx([_three_terminal("LM317L", "+3V3_ISO")]),
                                    [_fb_divider("+3V3_ISO", 240.0, 390.0, mid="ADJ")])[0]
        self.assertEqual(r["estimated_vout"], 3.281)         # 1.25 x 630 / 240

    def test_three_terminal_adjustable_without_a_table_entry_uses_1v25(self):
        # AZ1117-ADJ: 1.25 V x (100 + 750) / 100 = 10.625 V (the rail-name sweep would pick 0.6 V)
        r = detect_power_regulators(_ctx([_three_terminal("AZ1117-ADJ", "VDDA")]),
                                    [_fb_divider("VDDA", 100.0, 750.0, mid="ADJ")])[0]
        self.assertEqual(r["estimated_vout"], 10.625)
        self.assertEqual(r["assumed_vref"], 1.25)
        self.assertEqual(r["vref_source"], "heuristic")

    def test_what_if_recalculates_out_adj_with_its_formula(self):
        # R12 2.73k -> 2.7k: 1.25 x (249 + 2700) / 249 = 14.804 V
        r = detect_power_regulators(_ctx([_three_terminal("LM317", "+15V")]),
                                    [_fb_divider("+15V", 249.0, 2730.0, mid="ADJ")])[0]
        r["feedback_divider"]["r_bottom"]["ohms"] = 2700.0
        _recalc_regulator_feedback(r)
        self.assertEqual(r["estimated_vout"], 14.804)

    def test_three_terminal_adjustable_with_a_potentiometer_has_no_estimate(self):
        r = detect_power_regulators(_ctx([_three_terminal("LM317", "+12V")]),
                                    [_fb_divider("+12V", 560.0, 10000.0, mid="ADJ", refs=("R2", "RV1"))])[0]
        self.assertNotIn("estimated_vout", r)
        self.assertEqual(r["output_rail"], "+12V")
        ctx = _ctx([_three_terminal("LM317", "+12V"),
                    ("R5", "Device:R_Potentiometer_Trim", "10k", {"1": ("1", "ADJ"), "2": ("2", "GND")})])
        r = detect_power_regulators(ctx, [_fb_divider("+12V", 560.0, 10000.0, mid="ADJ", refs=("R2", "R5"))])[0]
        self.assertNotIn("estimated_vout", r)
        self.assertEqual(build_rail_map(ctx, [r]).get("+12V"), 12.0)

    def test_adj_pin_with_a_ground_pin_keeps_the_feedback_formula(self):
        # MIC29302: ADJ is a ground-referenced feedback input, Vout = 1.24 V x (1 + R1/R2)
        ctx = _ctx([("U1", "Regulator_Linear:MIC29302", "MIC29302",
                     {"1": ("EN", "+5V"), "2": ("IN", "+5V"), "3": ("GND", "GND"),
                      "4": ("OUT", "+3V3"), "5": ("ADJ", "ADJ")})])
        r = detect_power_regulators(ctx, [_fb_divider("+3V3", 16900.0, 10000.0, mid="ADJ")])[0]
        self.assertEqual(r["estimated_vout"], 3.336)         # 1.24 x 26.9 / 10
        self.assertNotIn("reference", r["feedback_divider"])

    def test_what_if_targets_the_out_adj_ratio(self):
        # 1.25 V x (Rtop + Rbot) / Rtop = 15 V  =>  Rbot / (Rtop + Rbot) = 1 - 1.25 / 15
        vd = _fb_divider("+15V", 249.0, 2500.0, mid="ADJ")
        reg = {"ref": "U1", "output_rail": "+15V", "estimated_vout": 13.8, "assumed_vref": 1.25,
               "vref_source": "lookup",
               "feedback_divider": {"r_top": vd["r_top"], "r_bottom": vd["r_bottom"],
                                    "ratio": vd["ratio"], "reference": "out_adj"}}
        issues = _scan_fixable({"power_regulators": [reg], "voltage_dividers": [vd]})
        self.assertAlmostEqual(issues[0]["target_value"], 1 - 1.25 / 15)

    def test_phase_functions_are_the_only_mutators(self):
        ctx = _ctx([("U2", "Regulator_Linear:AMS1117-3.3", "AMS1117-3.3",
                     {"1": ("GND", "GND"), "2": ("VOUT", "+3V3"), "3": ("VIN", "+5V")})])
        components, nets = copy.deepcopy(ctx.components), copy.deepcopy(ctx.nets)
        detect_power_regulators(ctx, [])
        self.assertEqual(ctx.components, components)
        self.assertEqual(ctx.nets, nets)


if __name__ == "__main__":
    unittest.main()
