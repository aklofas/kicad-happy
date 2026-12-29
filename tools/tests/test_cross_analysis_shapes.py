"""Cross-analysis rules read the keys the schematic and PCB analyzers write."""
import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.tests._fixtures import fixture

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import cross_analysis as ca  # noqa: E402


def _run(script, *args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True,
                       text=True, encoding="utf-8", env=env)
    return r


class Shapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        r = _run("analyze_schematic.py", str(fixture("determinism", "usb_dual_esd.kicad_sch")),
                 "--output", str(t / "sch.json"))
        assert r.returncode == 0, r.stderr
        r = _run("analyze_pcb.py", str(fixture("simple-project", "simple.kicad_pcb")), "--full",
                 "--output", str(t / "pcb.json"))
        assert r.returncode == 0, r.stderr
        cls.sch = json.loads((t / "sch.json").read_text(encoding="utf-8"))
        cls.pcb = json.loads((t / "pcb.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _checks(self, sch, pcb=None):
        findings, runs = ca.run_all_checks(sch, pcb)
        return findings, {r["check"] if "check" in r else r.get("rule_id"): r for r in runs}, runs

    def test_producer_shapes(self):
        for fp in self.pcb["footprints"]:
            self.assertIn("pad_nets", fp)
            self.assertNotIn("pads", fp)
        for c in self.sch["components"]:
            self.assertIn("pin_nets", c)
        u3 = [f for f in self.sch["findings"] if f.get("detector") == "detect_power_regulators"
              and f.get("output_rail") == "+3V3"][0]
        self.assertEqual(u3["power_dissipation"]["estimated_iout_A"], 0.087)
        dc = [f for f in self.sch["findings"] if f.get("detector") == "detect_decoupling"]
        self.assertTrue(dc)
        for f in dc:
            self.assertIn("rail", f)
            self.assertIn("capacitors", f)

    def test_eg001_usb_dual_esd(self):
        eg = [f for f in ca.check_esd_coverage_gaps(self.sch, None) if f["rule_id"] == "EG-001"]
        self.assertEqual(len(eg), 1)
        self.assertEqual(eg[0]["components"], ["J1"])
        self.assertEqual(set(eg[0]["nets"]), {"__unnamed_24", "__unnamed_25"})
        self.assertEqual(eg[0]["severity"], "info")

    @staticmethod
    def _usb_conn(pin_nets):
        return {"components": [{"reference": "J9", "type": "connector", "value": "USB_C",
                                "lib_id": "Connector:USB_C", "pin_nets": pin_nets}],
                "findings": []}

    def test_eg001_sheet_ground_excluded(self):
        sch = self._usb_conn({"1": "/Sheet/GND", "2": "/Sheet/CC1"})
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([f["nets"] for f in eg], [["/Sheet/CC1"]])

    def test_eg001_sheet_power_excluded(self):
        sch = self._usb_conn({"1": "/USB/VBUS", "2": "/USB/CC1", "3": "/Slider_DAC/+24V",
                              "4": "/Power/+5V"})
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([f["nets"] for f in eg], [["/USB/CC1"]])
        self.assertIn("1 unprotected", eg[0]["summary"])

    def test_eg001_rail_signal_names_are_checked(self):
        sch = self._usb_conn({"1": "VBUS", "2": "VBUS_DET", "3": "+5V_EN", "4": "5VEN"})
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([sorted(f["nets"]) for f in eg], [["+5V_EN", "5VEN", "VBUS_DET"]])

    def _series_clamp(self, clamp_type="esd_ic"):
        # USB D line: connector -> 22R -> USBLC6 clamp -> MCU.
        sch = self._usb_conn({"1": "D_CONN"})
        sch["components"].append({"reference": "R1", "type": "resistor", "value": "22",
                                  "pin_nets": {"1": "D_CONN", "2": "D_MCU"}})
        sch["findings"] = [{"detector": "detect_protection_devices", "type": clamp_type,
                            "ref": "U2", "value": "USBLC6-2SC6",
                            "protected_net": "D_MCU", "protected_nets": ["D_MCU"]}]
        sch["nets"] = {"D_CONN": {"pins": [{"component": "J9"}, {"component": "R1"}]}}
        return sch

    def test_eg001_clamp_behind_a_series_resistor(self):
        self.assertEqual(ca.check_esd_coverage_gaps(self._series_clamp(), None), [])

    def test_eg001_pull_up_to_a_clamped_rail_is_no_protection(self):
        sch = self._series_clamp()
        sch["components"][1]["pin_nets"]["2"] = "+3V3"
        sch["findings"][0]["protected_nets"] = ["+3V3"]
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([f["nets"] for f in eg], [["D_CONN"]])

    def test_eg001_fuse_behind_a_series_resistor_is_no_protection(self):
        eg = ca.check_esd_coverage_gaps(self._series_clamp("fuse"), None)
        self.assertEqual([f["nets"] for f in eg], [["D_CONN"]])

    def test_eg001_dnp_series_part_is_no_protection(self):
        sch = self._series_clamp()
        sch["components"][1]["dnp"] = True
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([f["nets"] for f in eg], [["D_CONN"]])

    def test_eg001_ic_before_the_series_part_is_unprotected(self):
        sch = self._series_clamp()
        sch["components"].append({"reference": "U1", "type": "ic", "pin_nets": {"1": "D_CONN"}})
        sch["nets"]["D_CONN"]["pins"].append({"component": "U1"})
        eg = ca.check_esd_coverage_gaps(sch, None)
        self.assertEqual([f["nets"] for f in eg], [["D_CONN"]])

    def test_da001_usb_dual_esd(self):
        rec = []

        class R:
            def record(self, check, ran, reason, items, n):
                rec.append((check, ran, items, n))
        self.assertEqual(ca.check_decoupling_adequacy(self.sch, None, recorder=R()), [])
        self.assertEqual(rec, [("DA-001", True, 3, 0)])

        sch = copy.deepcopy(self.sch)
        for f in sch["findings"]:
            if f.get("detector") == "detect_decoupling" and f["rail"] == "+3V3":
                f["capacitors"] = f["capacitors"][:1]
        out = ca.check_decoupling_adequacy(sch, None)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["severity"], "info")
        self.assertEqual(out[0]["nets"], ["+3V3"])
        self.assertIn("1 caps for 3 ICs", out[0]["summary"])

    def test_da001_skips_unfitted_ics(self):
        def ic(ref, **flags):
            return {"reference": ref, "type": "ic", "pin_nets": {"1": "+3V3", "2": "GND"}, **flags}
        sch = {"components": [ic("U1", dnp=False, on_board=True), ic("U2", dnp=True, on_board=True),
                              ic("U3", dnp=False, on_board=False)],
               "findings": [{"detector": "detect_decoupling", "rail": "+3V3",
                             "capacitors": [{"ref": "C1"}]}]}
        self.assertEqual(ca.check_decoupling_adequacy(sch, None), [])

        sch["components"].append(ic("U4", dnp=False, on_board=True))
        out = ca.check_decoupling_adequacy(sch, None)
        self.assertEqual(len(out), 1)
        self.assertIn("1 caps for 2 ICs", out[0]["summary"])
        self.assertEqual(out[0]["recommendation"], "Add 1 more 100nF caps on +3V3.")

    @staticmethod
    def _sch(load_a, in_rail, out_rail, connector=None):
        comps = [{"reference": connector, "type": "connector"}] if connector else []
        return {"components": comps, "findings": [{
            "detector": "detect_power_regulators", "input_rail": in_rail, "output_rail": out_rail}],
            "power_budget": {"rails": {out_rail: {"estimated_load_mA": load_a * 1000}}}}

    @staticmethod
    def _pcb(width, net, footprints=()):
        return {"nets": {"1": net}, "footprints": list(footprints),
                "tracks": {"segments": [{"net": 1, "width": width}]}}

    def test_tw001_interpolates(self):
        sch = self._sch(0.087, "VBUS", "+3V3")
        self.assertEqual(ca.check_trace_width_power(sch, self._pcb(0.1, "+3V3")), [])
        self.assertAlmostEqual(ca._min_trace_width_for_current(0.087), 0.0435, places=4)
        sch = self._sch(0.9, "VBUS", "+3V3")
        self.assertAlmostEqual(ca._min_trace_width_for_current(0.9), 0.45, places=6)
        fired = ca.check_trace_width_power(sch, self._pcb(0.3, "+3V3"))
        self.assertEqual([f["rule_id"] for f in fired], ["TW-001"])
        self.assertEqual(ca.check_trace_width_power(sch, self._pcb(0.4, "+3V3")), [])

    def test_tw001_names_the_power_budget(self):
        sch = self._sch(0.9, "VBUS", "+3V3")
        out = ca.check_trace_width_power(sch, self._pcb(0.1, "+3V3"))
        self.assertEqual([f["rule_id"] for f in out], ["TW-001"])
        self.assertIn("estimated from the power budget", out[0]["description"])
        del sch["power_budget"]
        self.assertEqual(ca.check_trace_width_power(sch, self._pcb(0.1, "+3V3")), [])

    def test_tw001_leaves_out_a_rail_sized_from_output_capacitance(self):
        sch = self._sch(0.9, "VBUS", "+3V3")
        self.assertEqual(len(ca.check_trace_width_power(sch, self._pcb(0.1, "+3V3"))), 1)
        rec = []

        class R:
            def record(self, check, ran, reason, items, n):
                rec.append((check, ran, reason))
        sch["findings"][0]["power_dissipation"] = {"estimated_iout_A": 2.0}
        self.assertEqual(ca.check_trace_width_power(sch, self._pcb(0.1, "+3V3"), recorder=R()), [])
        self.assertEqual(rec[0][:2], ("TW-001", False))
        self.assertIn("output capacitance", rec[0][2])
        # another rail with a budget load is still judged
        sch["findings"].append({"detector": "detect_power_regulators",
                                "input_rail": "VBUS", "output_rail": "+5V"})
        sch["power_budget"]["rails"]["+5V"] = {"estimated_load_mA": 900}
        out = ca.check_trace_width_power(sch, self._pcb(0.1, "+5V"))
        self.assertEqual([f["nets"] for f in out], [["+5V"]])

    def test_tw001_leaves_out_a_net_carried_by_a_filled_pour(self):
        sch = self._sch(0.9, "VBUS", "+3V3")
        parts = [{"reference": f"U{i}", "x": 10 * i, "y": 5, "pad_nets": {"1": {"net": "+3V3"}}}
                 for i in range(1, 5)]
        parts.append({"reference": "J9", "x": 500, "y": 5, "pad_nets": {"1": {"net": "GND"}}})
        pcb = self._pcb(0.1, "+3V3", parts)

        def fired(*zones):
            pcb["zones"] = list(zones)
            return len(ca.check_trace_width_power(sch, pcb))

        def zone(x2, **kw):
            return {"net_name": "+3V3", "filled_area_mm2": 100.0, "filled_bbox": [0, 0, x2, 10], **kw}
        self.assertEqual(fired(), 1)
        self.assertEqual(fired(zone(45)), 0)
        self.assertEqual(fired(zone(25)), 0)      # two of the net's four parts
        self.assertEqual(fired(zone(15)), 1)      # an island at one part
        self.assertEqual(fired(zone(15), {**zone(0), "filled_bbox": [35, 0, 45, 10]}), 0)
        self.assertEqual(fired(zone(45, net_name="GND")), 1)
        self.assertEqual(fired(zone(45, is_keepout=True)), 1)
        self.assertEqual(fired({"net_name": "+3V3", "outline_bbox": [0, 0, 45, 10]}), 1)   # not filled

    _CONN = {"reference": "J1", "courtyard": {"min_x": 0, "min_y": 0, "max_x": 5, "max_y": 5},
             "pad_nets": {"1": {"net": "+24V"}, "2": {"net": "+24V"},
                          "3": {"net": "+24V"}, "4": {"net": "GND"}}}

    def test_cc001_reads_pad_nets(self):
        sch = self._sch(2.1, "+24V", "+5V", connector="J1")
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["tracks"]["segments"][0].update(x1=1, y1=1, x2=30, y2=1)
        out = ca.check_connector_current(sch, pcb)
        self.assertEqual([f["rule_id"] for f in out], ["CC-001"])
        self.assertEqual(out[0]["nets"], ["+24V"])
        self.assertIn("~2.1A (est.)", out[0]["summary"])
        self.assertIn("from the power budget", out[0]["description"])
        self.assertIn("narrowest trace leaving the connector is 0.25mm", out[0]["description"])

    def test_cc001_measures_the_connector_to_regulator_path(self):
        # A thin stub elsewhere on the net does not fire when the path to the regulator is wide.
        sch = self._sch(2.1, "+24V", "+5V", connector="J1")
        sch["findings"][0]["ref"] = "U1"
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["pad_to_pad_distances"] = {
            "J1.1-U1.3": {"net": "+24V", "min_width_mm": 1.5},
            "J1.1-C4.1": {"net": "+24V", "min_width_mm": 0.25}}
        self.assertEqual(ca.check_connector_current(sch, pcb), [])
        pcb["pad_to_pad_distances"]["J1.1-U1.3"]["min_width_mm"] = 0.3
        out = ca.check_connector_current(sch, pcb)
        self.assertIn("between the connector and those regulators is 0.30mm", out[0]["description"])

    def test_cc001_falls_back_to_the_track_leaving_the_connector(self):
        # No routed path was measured: the wide track leaving the connector counts, not a
        # thin track elsewhere on the net.
        sch = self._sch(2.1, "+24V", "+5V", connector="J1")
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["tracks"]["segments"][0].update(x1=20, y1=20, x2=30, y2=20)
        pcb["tracks"]["segments"].append(
            {"net": 1, "width": 1.5, "x1": 2, "y1": 2, "x2": 20, "y2": 2})
        self.assertEqual(ca.check_connector_current(sch, pcb), [])

    def test_cc001_without_a_measured_track_does_not_fire(self):
        sch = self._sch(2.1, "+24V", "+5V", connector="J1")
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["tracks"]["segments"][0].update(x1=10, y1=10, x2=30, y2=10)
        self.assertEqual(ca.check_connector_current(sch, pcb), [])

    def test_cc001_ignores_a_current_sized_from_output_capacitance(self):
        sch = self._sch(0.1, "+24V", "+5V", connector="J1")
        sch["findings"][0]["power_dissipation"] = {"estimated_iout_A": 2.0}
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["tracks"]["segments"][0].update(x1=1, y1=1, x2=30, y2=1)
        self.assertEqual(ca.check_connector_current(sch, pcb), [])
        sch["power_budget"]["rails"]["+5V"]["estimated_load_mA"] = 2100
        self.assertIn("~2.1A (est.)", ca.check_connector_current(sch, pcb)[0]["summary"])
        del sch["power_budget"]
        self.assertEqual(ca.check_connector_current(sch, pcb), [])

    def test_regulator_input_current(self):
        sch = {"power_budget": {"rails": {n: {"estimated_load_mA": mA} for n, mA in (
            ("+3V3", 1000), ("+5V", 2000), ("VOUT", 2000))}}}
        # The regulator's own figure, sized from its output capacitance, is not read.
        ldo = {"output_rail": "+3V3", "power_dissipation": {
            "estimated_iout_A": 0.3, "vin_estimated_V": 5.0, "vout_V": 3.3}}
        self.assertEqual(ca._reg_iin(ldo, sch), 1.0)
        # 2.0 A out at +5V from 24 V at 85 %: 2 * 5 / (24 * 0.85) = 0.49 A in.
        buck = {"output_rail": "+5V", "power_dissipation": {
            "estimated_iout_A": 0.3, "vin_estimated_V": 24.0, "vout_V": 2.0,
            "efficiency_assumed": 0.85}}
        self.assertAlmostEqual(ca._reg_iin(buck, sch), 2.0 * 5 / (24 * 0.85))   # Vout from the rail name
        self.assertEqual(round(ca._reg_iin(buck, sch), 2), 0.49)
        buck["output_rail"] = "VOUT"
        self.assertAlmostEqual(ca._reg_iin(buck, sch), 2.0 * 2.0 / (24 * 0.85))

    def test_tw001_judges_the_output_rail_not_the_input_rail(self):
        sch = self._sch(2.0, "+24V", "+5V")
        self.assertEqual(ca.check_trace_width_power(sch, self._pcb(0.25, "+24V")), [])
        out = ca.check_trace_width_power(sch, self._pcb(0.25, "+5V"))
        self.assertEqual([f["summary"] for f in out],
                         ["Power net +5V: trace 0.25mm too narrow for ~2.0A (est.)"])

    def test_cc001_without_tracks_records_not_run(self):
        rec = []

        class R:
            def record(self, check, ran, reason, items, n):
                rec.append((check, ran, reason, items, n))
        sch = self._sch(2.1, "+24V", "+5V", connector="J1")
        fp = {"reference": "J1", "pad_nets": {"1": {"net": "+24V"}}}
        pcb = {"nets": {"1": "+24V"}, "footprints": [fp], "tracks": {}}
        self.assertEqual(ca.check_connector_current(sch, pcb, recorder=R()), [])
        self.assertEqual(rec, [("CC-001", False, "no PCB track segments present", 0, 0)])

        rec.clear()
        pcb = self._pcb(0.25, "+24V", [self._CONN])
        pcb["tracks"]["segments"][0].update(x1=1, y1=1, x2=30, y2=1)
        ca.check_connector_current(sch, pcb, recorder=R())
        self.assertEqual(rec, [("CC-001", True, None, 1, 1)])

    def test_xv004_skipped_parts_counted_on_stderr(self):
        def part(ref, path, mpn):
            return ({"reference": ref, "type": "resistor", "value": "10k", "unit": 1, "mpn": mpn,
                     "footprint": "Resistor_SMD:R_0603_1608Metric", "instance_path": path,
                     "uuid": path.rsplit("/", 1)[-1], "pin_nets": {}},
                    {"reference": ref, "value": "10k", "library": "Resistor_SMD:R_0603_1608Metric",
                     "footprint": "Resistor_SMD:R_0603_1608Metric", "sch_path": path})
        t = Path(self.tmp.name)

        def run(mpns):
            comps, fps = [], []
            for i, (sch_mpn, pcb_mpn) in enumerate(mpns, 1):
                c, fp = part(f"R{i}", f"/U{i}", sch_mpn)
                fp["mpn"] = pcb_mpn
                comps.append(c)
                fps.append(fp)
            (t / "xv_sch.json").write_text(json.dumps({"components": comps, "findings": []}),
                                           encoding="utf-8")
            (t / "xv_pcb.json").write_text(json.dumps({"footprints": fps}), encoding="utf-8")
            r = _run("cross_analysis.py", "--schematic", str(t / "xv_sch.json"),
                     "--pcb", str(t / "xv_pcb.json"), "--output", str(t / "xv_out.json"))
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stderr

        err = run([("RC0603", "RC0603"), ("", "RC0603"), ("RC0603", ""), ("", "")])
        self.assertIn("XV-004: 3 paired part(s) not compared (MPN blank on the schematic or the PCB)",
                      err.splitlines())
        self.assertNotIn("XV-004", run([("RC0603", "RC0603")]))

        # In process, the count goes to a caller's notes list and nothing reaches stderr.
        sch = json.loads((t / "xv_sch.json").read_text(encoding="utf-8"))
        pcb = json.loads((t / "xv_pcb.json").read_text(encoding="utf-8"))
        sch["components"][0]["mpn"] = ""
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            ca.run_all_checks(sch, pcb)
            notes = []
            ca.run_all_checks(sch, pcb, notes=notes)
        self.assertEqual(buf.getvalue(), "")
        self.assertEqual(notes, ["XV-004: 1 paired part(s) not compared (MPN blank on the schematic or the PCB)"])

    def test_dp005_dp_dm_pairs(self):
        def cls(*names):
            return {"net_classifications": {n: {"differential": True} for n in names}}
        self.assertEqual(ca._find_diff_pairs(cls("USB_DP", "USB_DM")), [("USB_DP", "USB_DM")])
        self.assertEqual(ca._find_diff_pairs(cls("USB_DP", "USB_DN")), [("USB_DP", "USB_DN")])
        self.assertEqual(ca._find_diff_pairs({"net_classifications": {"INP": {}, "INN": {}}}), [])

    def test_non_full_pcb_no_crash(self):
        t = Path(self.tmp.name)
        r = _run("analyze_pcb.py", str(fixture("simple-project", "simple.kicad_pcb")),
                 "--output", str(t / "plain.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        pcb = json.loads((t / "plain.json").read_text(encoding="utf-8"))
        sch = {"components": [], "findings": []}
        findings, runs = ca.run_all_checks(sch, pcb)
        self.assertEqual([f for f in findings if not f["rule_id"].startswith("XV-")], [])
        self.assertTrue(runs)
        for entry in runs:
            self.assertIn("ran", entry)


class EsdGapPowerSymbolRail(unittest.TestCase):
    @staticmethod
    def _sch(extra_pins):
        pins = extra_pins + [{"component": "U1", "pin_type": "input"},
                             {"component": "J1", "pin_type": "passive"}]
        return {"components": [
                    {"reference": "J1", "type": "connector", "value": "USB_C",
                     "lib_id": "Connector:USB_C_Receptacle", "pin_nets": {"1": "VPP"}},
                    {"reference": "U1", "type": "ic"}],
                "nets": {"VPP": {"pins": pins}}, "findings": []}

    def test_vpp_net_marked_as_rail_by_a_power_symbol_is_not_a_gap(self):
        sch = self._sch([{"component": "#PWR01", "pin_type": None}])
        self.assertEqual(ca.check_esd_coverage_gaps(sch, None), [])

    def test_vpp_signal_without_a_power_symbol_is_still_a_gap(self):
        eg = ca.check_esd_coverage_gaps(self._sch([]), None)
        self.assertEqual([f["nets"] for f in eg], [["VPP"]])


if __name__ == "__main__":
    unittest.main()
