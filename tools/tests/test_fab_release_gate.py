"""The fab release gate reads the keys analyzers write and exits by verdict."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

from tools.tests._fixtures import fixture

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fab_release_gate as gate  # noqa: E402


def _run(script, *args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                          capture_output=True, text=True, encoding="utf-8", cwd=cwd,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


def _dump(tmp, name, data):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


PASS_SCH = {"statistics": {"total_components": 1, "total_nets": 2, "dnp_parts": 0}}
PASS_PCB = {"connectivity": {"total_nets_with_pads": 2, "unrouted_count": 0,
                             "routing_complete": True},
            "dfm_summary": {"dfm_tier": "standard"},
            "statistics": {"footprint_count": 1, "net_count": 2},
            "silkscreen": {"documentation_warnings": []}}


def _completeness(gerber_data, pcb=None):
    return [c for c in gate.check_gerbers(gerber_data, pcb)
            if c["check_id"] == "layer_completeness"][0]


HOLELESS_PCB = {"statistics": {"via_count": 0, "tht_count": 0},
                "dfm_summary": {"dfm_tier": "standard", "metrics": {}}}


class GerberCompletenessTest(unittest.TestCase):
    def _analyze_without(self, *names):
        src = fixture("simple-project", "gerbers")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = os.path.join(tmp, "gerbers")
        shutil.copytree(src, dst)
        for n in names:
            os.remove(os.path.join(dst, n))
        r = _run("analyze_gerbers.py", dst, "--output", os.path.join(tmp, "g.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(tmp, "g.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_missing_edge_cuts_gbrjob_fails(self):
        c = _completeness(self._analyze_without("simple-Edge_Cuts.gm1"))
        self.assertEqual(c["status"], "fail")
        self.assertIn("Edge.Cuts", c["message"])

    def test_missing_edge_cuts_defaults_fails(self):
        c = _completeness(self._analyze_without("simple-Edge_Cuts.gm1", "simple-job.gbrjob"))
        self.assertEqual(c["status"], "fail")
        self.assertIn("Edge.Cuts", c["message"])

    def test_missing_silk_only_warns(self):
        c = _completeness(self._analyze_without("simple-F_Silkscreen.gto"))
        self.assertEqual(c["status"], "warn")

    def test_missing_inner_copper_fails(self):
        c = _completeness({"completeness": {"source": "gbrjob", "missing": ["In2.Cu"]}})
        self.assertEqual(c["status"], "fail")
        self.assertIn("In2.Cu", c["message"])

    def test_legacy_missing_layers_still_read(self):
        c = _completeness({"completeness": {"missing_layers": ["F.Mask"]}})
        self.assertEqual(c["status"], "fail")

    def test_defaults_recommended_only_warns(self):
        c = _completeness({"completeness": {"source": "defaults", "missing_required": [],
                                            "missing_recommended": ["F.SilkS"]}})
        self.assertEqual(c["status"], "warn")

    def _simple_pcb(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        r = _run("analyze_pcb.py", fixture("simple-project", "simple.kicad_pcb"), cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_missing_drill_fails_when_pcb_has_holes(self):
        c = _completeness(self._analyze_without("simple.drl"), self._simple_pcb())
        self.assertEqual(c["status"], "fail")
        self.assertIn("drill", c["message"].lower())

    def test_missing_drill_and_job_fails_when_pcb_has_holes(self):
        c = _completeness(self._analyze_without("simple.drl", "simple-job.gbrjob"),
                          self._simple_pcb())
        self.assertEqual(c["status"], "fail")
        self.assertIn("drill", c["message"].lower())

    def test_missing_drill_holeless_pcb_not_failed(self):
        c = _completeness(self._analyze_without("simple.drl"), HOLELESS_PCB)
        self.assertNotEqual(c["status"], "fail")

    def test_missing_drill_unknown_holes_warns(self):
        c = _completeness(self._analyze_without("simple.drl"), PASS_PCB)
        self.assertEqual(c["status"], "warn")
        c = _completeness(self._analyze_without("simple.drl"))
        self.assertEqual(c["status"], "warn")

    def test_empty_drill_file_fails_when_pcb_has_holes(self):
        g = {"completeness": {"source": "gbrjob", "missing": []},
             "findings": [{"rule_id": "GR-003", "severity": "info",
                           "summary": "Drill file has 0 holes"}]}
        pcb = {"statistics": {"via_count": 3, "tht_count": 0}}
        self.assertEqual(_completeness(g, pcb)["status"], "fail")
        self.assertEqual(_completeness(g, HOLELESS_PCB)["status"], "pass")

    def test_missing_drill_message_uses_the_smallest_drill_when_counts_are_zero(self):
        g = {"completeness": {"source": "gbrjob", "missing": []},
             "findings": [{"rule_id": "GR-003", "severity": "info",
                           "summary": "No drill file"}]}
        pcb = {"statistics": {"via_count": 0, "tht_count": 0},
               "dfm_summary": {"dfm_tier": "standard", "metrics": {"min_drill_mm": 3.2}}}
        c = _completeness(g, pcb)
        self.assertEqual(c["status"], "fail")
        self.assertIn("3.2", c["message"])
        self.assertNotIn("0 via", c["message"])

    def test_open_outline_fails(self):
        g = {"completeness": {"source": "gbrjob", "missing": []},
             "findings": [{"rule_id": "GR-005", "severity": "error",
                           "category": "gerber_completeness"}]}
        for pcb in (None, HOLELESS_PCB):
            c = _completeness(g, pcb)
            self.assertEqual(c["status"], "fail")
            self.assertIn("outline", c["message"])


class DfmTierTest(unittest.TestCase):
    def _pcb(self, *findings):
        return {**PASS_PCB, "dfm_summary": {"dfm_tier": "standard",
                                            "metrics": {"min_drill_mm": 0.3}},
                "findings": list(findings)}

    def _f(self, rule_id, severity, **kw):
        return {"rule_id": rule_id, "category": "dfm", "severity": severity,
                "summary": "x", **kw}

    def test_standard_tier_warning_warns(self):
        c = gate.check_dfm(self._pcb(self._f("VP-001", "warning")))[0]
        self.assertEqual(c["status"], "warn")
        self.assertIn("VP-001", c["message"])

    def test_strict_fails_on_standard_tier_warning(self):
        r = gate.run_gate(PASS_SCH, self._pcb(self._f("BV-001", "warning")),
                          strict=True)
        self.assertEqual(r["overall_status"], "FAIL")
        r = gate.run_gate(PASS_SCH, self._pcb(self._f("BV-001", "warning")))
        self.assertEqual(r["overall_status"], "WARN")

    def test_info_only_passes(self):
        c = gate.check_dfm(self._pcb(self._f("DFM-001", "info")))[0]
        self.assertEqual(c["status"], "pass")

    def test_suppressed_warning_passes(self):
        c = gate.check_dfm(self._pcb(self._f("SK-001", "warning", suppressed=True)))[0]
        self.assertEqual(c["status"], "pass")


class EmcThermalTest(unittest.TestCase):
    def _findings(self, n_active, n_suppressed=0):
        return ([{"severity": "error"}] * n_active
                + [{"severity": "error", "suppressed": True}] * n_suppressed)

    def test_emc_counts_active_errors(self):
        c = gate.check_emc({"findings": self._findings(4, 1),
                            "summary": {"by_severity": {"error": 5}}})[0]
        self.assertEqual(c["status"], "warn")
        self.assertEqual(c["details"]["error_count"], 4)

    def test_emc_summary_fallbacks(self):
        c = gate.check_emc({"summary": {"critical": 2}})[0]
        self.assertEqual(c["status"], "warn")
        c = gate.check_emc({"summary": {"by_severity": {"error": 3}}})[0]
        self.assertEqual(c["status"], "warn")

    def test_emc_zero_errors_passes(self):
        c = gate.check_emc({"findings": [{"severity": "warning"}] + self._findings(0, 2),
                            "summary": {"by_severity": {"error": 2}}})[0]
        self.assertEqual(c["status"], "pass")

    def test_thermal_null_score_skips(self):
        c = gate.check_thermal({"summary": {"thermal_score": None,
                                            "skipped_reason": "no power data"},
                                "findings": []})[0]
        self.assertEqual(c["status"], "skip")
        self.assertIn("no power data", c["message"])
        self.assertNotIn("None", c["message"])

    def test_thermal_real_output_null_score_skips(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        sch = _run("analyze_schematic.py", fixture("simple-project", "simple.kicad_sch"), cwd=tmp)
        pcb = _run("analyze_pcb.py", fixture("simple-project", "simple.kicad_pcb"), cwd=tmp)
        self.assertEqual((sch.returncode, pcb.returncode), (0, 0))
        sp = _dump(tmp, "s.json", json.loads(sch.stdout))
        pp = _dump(tmp, "p.json", json.loads(pcb.stdout))
        r = _run("analyze_thermal.py", "--schematic", sp, "--pcb", pp, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        th = json.loads(r.stdout)
        if (th.get("summary") or {}).get("thermal_score") is not None:
            self.skipTest("fixture now has a thermal score")
        c = gate.check_thermal(th)[0]
        self.assertEqual(c["status"], "skip")
        self.assertNotIn("None", c["message"])

    def test_thermal_empty_components(self):
        c = gate.check_thermal({"findings": [{"severity": "error", "components": []}]})[0]
        self.assertEqual(c["status"], "fail")
        self.assertIn("?", c["message"])


def _rt001(net, summary):
    return {"rule_id": "RT-001", "detector": "analyze_connectivity", "category": "connectivity",
            "severity": "error", "nets": [net], "summary": summary}


class RoutingTest(unittest.TestCase):
    # The PCB analyzer pops connectivity.unrouted into findings[] as RT-001 entries:
    # "Unrouted net" (no copper, default path) and "Incompletely routed net" (--full graph).
    PCB = {"connectivity": {"total_nets_with_pads": 60, "unrouted_count": 2,
                            "routing_complete": False},
           "findings": [_rt001("/SW_MAIN", "Incompletely routed net /SW_MAIN (2 copper islands hold its 4 pads)"),
                        _rt001("+BATT", "Unrouted net +BATT (3 pads)")]}

    def test_fail_lists_unrouted_nets(self):
        c = gate.check_routing(self.PCB)[0]
        self.assertEqual(c["status"], "fail")
        self.assertEqual(c["details"]["unrouted_nets"], ["+BATT", "/SW_MAIN"])


    def test_drc_ignored_unconnected_warns(self):
        pcb = {"connectivity": {"total_nets_with_pads": 60, "unrouted_count": 3,
                                "routing_complete": False}, "findings": []}
        c = gate.check_routing(pcb)[0]
        self.assertEqual(c["status"], "warn")
        self.assertIn("without an RT-001 finding; does the board's DRC ignore unconnected items?",
                      c["message"])
        self.assertEqual(c["details"]["unrouted_count"], 3)

    def test_suppressed_rt001_still_fails(self):
        f = dict(_rt001("+BATT", "Unrouted net +BATT"), suppressed=True)
        pcb = {"connectivity": {"total_nets_with_pads": 5, "unrouted_count": 1,
                                "routing_complete": False}, "findings": [f]}
        self.assertEqual(gate.check_routing(pcb)[0]["status"], "fail")

    def test_plain_mode_pass_wording(self):
        c = gate.check_routing(PASS_PCB)[0]
        self.assertEqual(c["status"], "pass")
        self.assertNotIn("All nets routed", c["message"])
        self.assertIn("--full", c["message"])
        self.assertIn("(2 nets have pads)", c["message"])
        c = gate.check_routing(dict(PASS_PCB, connectivity_graph={}))[0]
        self.assertEqual(c["message"],
                         "Every net with two or more pads is routed (2 nets have pads)")
        one = {"connectivity": {"total_nets_with_pads": 1, "unrouted_count": 0, "routing_complete": True}}
        self.assertIn("(1 net has pads)", gate.check_routing(one)[0]["message"])

    def test_pass_wording_does_not_count_single_pad_nets_as_routed(self):
        from pcb.routing import analyze_connectivity
        fps = [{"reference": "R1", "pads": [{"number": "1", "net_number": 1},
                                            {"number": "2", "net_number": 2}]},
               {"reference": "R2", "pads": [{"number": "1", "net_number": 1}]}]
        conn = analyze_connectivity(fps, {"segments": [{"net": 1}]}, {}, {1: "A", 2: "B"})
        self.assertEqual((conn["total_nets_with_pads"], conn["routed_nets"]), (2, 1))
        c = gate.check_routing({"connectivity": conn, "connectivity_graph": {}})[0]
        self.assertEqual(c["status"], "pass")
        self.assertNotIn("2/2", c["message"])
        self.assertNotIn("All nets", c["message"])


class ConsistencyCountTest(unittest.TestCase):
    SCH = {"statistics": {"total_components": 52, "dnp_parts": 0, "total_nets": 2}}

    def _count(self, sch, pcb):
        return [c for c in gate.check_consistency(sch, pcb)
                if c["check_id"] == "component_count"][0]

    def test_board_only_footprints_not_counted(self):
        fps = ([{"reference": "R%d" % i, "pad_count": 2} for i in range(52)]
               + [{"reference": "G***", "pad_count": 0, "board_only": True}] * 4)
        c = self._count(self.SCH, {"statistics": {"footprint_count": 56},
                                   "footprints": fps})
        self.assertEqual(c["status"], "pass")
        self.assertIn("4 board-only", c["message"])

    def test_dnp_footprints_reported_separately(self):
        sch = {"statistics": {"total_components": 10, "dnp_parts": 2, "total_nets": 2}}
        fps = ([{"reference": "R%d" % i} for i in range(8)]
               + [{"reference": "D%d" % i, "dnp": True} for i in range(2)])
        c = self._count(sch, {"statistics": {"footprint_count": 10}, "footprints": fps})
        self.assertEqual(c["status"], "pass")
        self.assertIn("2 DNP", c["message"])

    def test_real_mismatch_still_fails(self):
        sch = {"statistics": {"total_components": 10, "dnp_parts": 0, "total_nets": 2}}
        fps = [{"reference": "R%d" % i} for i in range(14)]
        c = self._count(sch, {"statistics": {"footprint_count": 14}, "footprints": fps})
        self.assertEqual(c["status"], "fail")

    def test_count_only_input_unchanged(self):
        sch = {"statistics": {"total_components": 5, "dnp_parts": 0, "total_nets": 2}}
        c = self._count(sch, {"statistics": {"footprint_count": 5}, "footprints": []})
        self.assertEqual(c["status"], "pass")


class NullDrillTest(unittest.TestCase):
    GR003 = {"findings": [{"rule_id": "GR-003", "summary": "No drill file"}],
             "statistics": {}}

    def test_null_min_drill_never_printed(self):
        pcb = {"statistics": {"via_count": 0, "tht_count": 0},
               "dfm_summary": {"metrics": {"min_drill_mm": None}}}
        c = _completeness(self.GR003, pcb)
        self.assertNotIn("None", c["message"])
        self.assertNotEqual(c["status"], "fail")

    def test_null_drill_without_counts_is_unknown(self):
        pcb = {"statistics": {}, "dfm_summary": {"metrics": {"min_drill_mm": None}}}
        c = _completeness(self.GR003, pcb)
        self.assertIn("hole count unknown", c["message"])


class ThermalWordingTest(unittest.TestCase):
    def test_thermal_pass_wording(self):
        c = gate.check_thermal({"summary": {"thermal_score": 80}, "findings": []})[0]
        self.assertTrue(c["message"].endswith("no error/warning findings"))


class ExitCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_missing_gerbers_path_is_a_usage_error(self):
        sch = _dump(self.tmp, "s.json", PASS_SCH)
        pcb = _dump(self.tmp, "p.json", PASS_PCB)
        r = _run("fab_release_gate.py", "-s", sch, "-p", pcb,
                 "--gerbers", os.path.join(self.tmp, "nope.json"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("nope.json", r.stderr)
        self.assertIn("usage:", r.stderr)

    def test_wrong_analyzer_output_is_a_usage_error(self):
        sch = _dump(self.tmp, "s.json", PASS_SCH)
        pcb = _dump(self.tmp, "p.json", PASS_PCB)
        g = _dump(self.tmp, "g.json", {"analyzer_type": "gerber"})
        r = _run("fab_release_gate.py", "-s", sch, "-p", pcb, "--thermal", g)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("gerber", r.stderr)

    def test_empty_schematic_is_a_usage_error(self):
        sch = _dump(self.tmp, "s.json", {})
        pcb = _dump(self.tmp, "p.json", PASS_PCB)
        r = _run("fab_release_gate.py", "-s", sch, "-p", pcb)
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_empty_optional_input_is_a_usage_error(self):
        sch = _dump(self.tmp, "s.json", PASS_SCH)
        pcb = _dump(self.tmp, "p.json", PASS_PCB)
        empty = _dump(self.tmp, "e.json", {})
        for flag in ("--gerbers", "--thermal", "--emc"):
            with self.subTest(flag=flag):
                r = _run("fab_release_gate.py", "-s", sch, "-p", pcb, flag, empty)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(f"{flag} {empty}: empty", r.stderr)

    def test_pass_verdict_exits_0(self):
        sch = _dump(self.tmp, "s.json", PASS_SCH)
        pcb = _dump(self.tmp, "p.json", PASS_PCB)
        r = _run("fab_release_gate.py", "-s", sch, "-p", pcb)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["overall_status"], "PASS")

    def test_fail_verdict_exits_1(self):
        proj = fixture("simple-project")
        sch = os.path.join(self.tmp, "s.json")
        pcb = os.path.join(self.tmp, "p.json")
        self.assertEqual(_run("analyze_schematic.py", str(proj / "simple.kicad_sch"),
                              "--output", sch).returncode, 0)
        self.assertEqual(_run("analyze_pcb.py", str(proj / "simple.kicad_pcb"), "--full",
                              "--output", pcb).returncode, 0)
        r = _run("fab_release_gate.py", "-s", sch, "-p", pcb)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["overall_status"], "FAIL")


class RefdesVisibilityTest(unittest.TestCase):
    """Counts as the PCB analyzer writes them: hidden_refs is sorted, holds at most 30 names
    and leaves out empty references, which refs_hidden_on_silk counts."""

    def _pcb(self, visible, hidden):
        return {**PASS_PCB,
                "footprints": [{"reference": r} for r in visible + hidden],
                "silkscreen": {"documentation_warnings": [],
                               "refs_visible_on_silk": len(visible),
                               "refs_hidden_on_silk": len(hidden),
                               **({"hidden_refs": sorted(r for r in hidden if r)[:30]}
                                  if any(hidden) else {})}}

    def _row(self, pcb):
        return [c for c in gate.check_documentation(pcb)
                if c["check_id"] == "refdes_visibility"][0]

    def _refs(self, n, prefix="R"):
        return ["%s%d" % (prefix, i) for i in range(1, n + 1)]

    def test_no_counts_skips(self):
        for silk in (None, {}, {"refs_visible_on_silk": None, "refs_hidden_on_silk": None}):
            with self.subTest(silk=silk):
                self.assertEqual(self._row({"silkscreen": silk} if silk is not None else {})
                                 ["status"], "skip")

    def test_counts_that_do_not_match_the_footprints_skip(self):
        pcb = self._pcb(self._refs(2), ["C1"])
        del pcb["footprints"]
        self.assertEqual(self._row(pcb)["status"], "skip")

    def test_nine_of_ten_visible_passes(self):
        c = self._row(self._pcb(self._refs(9), ["C1"]))
        self.assertEqual(c["status"], "pass")
        self.assertIn("(9/10)", c["message"])

    def test_eight_of_ten_visible_warns_and_lists_the_hidden(self):
        c = self._row(self._pcb(self._refs(8), ["U1", "C1"]))
        self.assertEqual(c["status"], "warn")
        self.assertIn("2 of 10", c["message"])
        self.assertEqual(c["details"], {"hidden_refs": ["C1", "U1"]})

    def test_hidden_references_warn_without_failing_the_gate(self):
        r = gate.run_gate(PASS_SCH, self._pcb([], ["C1"]))
        self.assertEqual((r["overall_status"], r["summary"]["fail"]), ("WARN", 0))

    def test_strict_fails_on_hidden_references(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        args = ["-s", _dump(tmp, "s.json", PASS_SCH),
                "-p", _dump(tmp, "p.json", self._pcb([], ["C1"]))]
        self.assertEqual(_run("fab_release_gate.py", *args).returncode, 0)
        self.assertEqual(_run("fab_release_gate.py", *args, "--strict").returncode, 1)

    def test_empty_references_are_not_counted(self):
        c = self._row(self._pcb(self._refs(2), [""] * 5))
        self.assertEqual(c["status"], "pass")
        self.assertIn("(2/2)", c["message"])
        c = self._row(self._pcb(["R1"], ["", "C1", "REF**"]))
        self.assertEqual(c["status"], "warn")
        self.assertIn("1 of 2", c["message"])
        self.assertEqual(c["details"], {"hidden_refs": ["C1"]})
        self.assertEqual(self._row(self._pcb([""], ["", ""]))["status"], "skip")

    def test_hidden_placeholders_are_not_counted(self):
        c = self._row(self._pcb(self._refs(2), ["REF**"] * 5 + ["G***"]))
        self.assertEqual(c["status"], "pass")
        self.assertIn("(2/2)", c["message"])

    def test_placeholders_are_left_out_of_the_hidden_list(self):
        c = self._row(self._pcb(["R1"], ["REF**", "C1"]))
        self.assertEqual(c["status"], "warn")
        self.assertEqual(c["details"], {"hidden_refs": ["C1"]})

    def test_visible_placeholders_do_not_hide_a_warning(self):
        c = self._row(self._pcb(["REF**"] * 20, ["R1", "R2"]))
        self.assertEqual(c["status"], "warn")
        self.assertIn("2 of 2", c["message"])

    def test_no_annotated_footprint_skips(self):
        for visible, hidden in (([], []), ([], ["REF**", "G***"]), (["REF**"] * 3, []),
                                ([], ["REF**"] * 40)):
            with self.subTest(visible=visible, hidden=hidden):
                self.assertEqual(self._row(self._pcb(visible, hidden))["status"], "skip")

    def test_placeholders_past_the_listed_thirty_are_not_counted(self):
        # C1..C30 fill the list, so the ten REF** show only in footprints[]
        c = self._row(self._pcb([], self._refs(30, "C") + ["REF**"] * 10))
        self.assertEqual(c["status"], "warn")
        self.assertIn("30 of 30", c["message"])
        c = self._row(self._pcb([], self._refs(30, "C") + [""] * 10))
        self.assertEqual(c["status"], "warn")
        self.assertIn("30 of 30", c["message"])
        c = self._row(self._pcb(self._refs(2), ["REF**"] * 40 + [""] * 3))
        self.assertEqual(c["status"], "pass")
        self.assertIn("(2/2)", c["message"])

    def test_visible_placeholders_do_not_cancel_listed_hidden_references(self):
        # ten hidden names are not listed; from the counts they could be REF** as well
        c = self._row(self._pcb(["REF**"] * 40, self._refs(40)))
        self.assertEqual(c["status"], "warn")
        self.assertEqual(c["message"],
                         "At least 30 of 40 reference designators hidden on silkscreen")

    def test_unprovable_split_passes_and_states_the_range(self):
        # C1..C45 are hidden, but from the counts 15 of them could be the visible REF**
        c = self._row(self._pcb(self._refs(300) + ["REF**"] * 40, self._refs(45, "C")))
        self.assertEqual(c["status"], "pass")
        self.assertEqual(c["message"], "Between 30 and 45 of 345 reference designators "
                                       "hidden on silkscreen")

    def test_cut_list_without_placeholders_is_exact(self):
        c = self._row(self._pcb(self._refs(10), self._refs(60, "C")))
        self.assertEqual(c["message"], "60 of 70 reference designators hidden on silkscreen")

    def test_text_tail_states_no_count_for_the_cut_list(self):
        text = gate.format_text_report(gate.run_gate(
            PASS_SCH, self._pcb([], self._refs(60, "C"))))
        self.assertIn("60 of 60 reference designators hidden", text)
        self.assertRegex(text, r"hidden_refs: (C\d+, ){8}\.\.\.\n")
        self.assertNotIn("more)", text)

    def test_default_pcb_run_has_the_counts(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        r = _run("analyze_pcb.py", fixture("simple-project", "simple.kicad_pcb"), cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(self._row(json.loads(r.stdout))["status"], "skip")


class TextReportTest(unittest.TestCase):
    NOT_CHECKED = ("  Not checked here: hole clearance, hole-to-hole and most other "
                   "KiCad DRC rules; run KiCad DRC before ordering")

    def _lines(self, *args, **kw):
        return gate.format_text_report(gate.run_gate(*args, **kw)).splitlines()

    def test_every_report_points_to_kicad_drc(self):
        fail_pcb = {**PASS_PCB, "dfm_summary": {"dfm_tier": "challenging"}}
        for pcb in (PASS_PCB, HOLELESS_PCB, fail_pcb):
            self.assertIn(self.NOT_CHECKED, self._lines(PASS_SCH, pcb))

    def test_pass_headline_claims_only_the_checks_that_ran(self):
        lines = self._lines(PASS_SCH, PASS_PCB)
        self.assertEqual(lines[1], "FABRICATION RELEASE GATE — PASS — Every check that ran passed")

    def test_checks_not_run_are_named(self):
        # documentation ran in part, so only its skipped row is named
        self.assertIn("  Not run: documentation (refdes_visibility), gerbers, thermal, emc "
                      "(see SKIP below)", self._lines(PASS_SCH, PASS_PCB))

    def test_no_not_run_line_when_every_check_ran(self):
        pcb = {**PASS_PCB, "footprints": [{"reference": "R1"}],
               "silkscreen": {"refs_visible_on_silk": 1, "refs_hidden_on_silk": 0}}
        lines = self._lines(PASS_SCH, pcb,
                            gerber_data={"completeness": {"missing": []}},
                            thermal_data={"summary": {"thermal_score": 90}, "findings": []},
                            emc_data={"summary": {"emc_risk_score": 5}, "findings": []})
        self.assertFalse([ln for ln in lines if "Not run" in ln])

    def test_dfm_pass_names_its_checks(self):
        c = gate.check_dfm(PASS_PCB)[0]
        self.assertEqual(c["status"], "pass")
        for what in ("track width", "track spacing", "drill size", "via annular ring",
                     "tombstoning", "silkscreen-on-pad or IPC-class via warning",
                     "run KiCad DRC"):
            self.assertIn(what, c["message"])
        self.assertNotIn("via-in-pad", c["message"])
        full = gate.check_dfm({**PASS_PCB, "connectivity_graph": {}})[0]
        self.assertIn("via-in-pad or board-edge via warning", full["message"])
        self.assertNotIn("board size", c["message"])  # reported as info, never part of the tier


class OutputModeTest(unittest.TestCase):
    """--text and --output are independent; the verdict sets the exit code in every mode."""
    PCBS = {"PASS": (PASS_PCB, 0),
            "WARN": ({**PASS_PCB, "silkscreen": {
                "documentation_warnings": [{"type": "missing_revision"}]}}, 0),
            "FAIL": ({**PASS_PCB, "dfm_summary": {"dfm_tier": "challenging"}}, 1)}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sch = _dump(self.tmp, "s.json", PASS_SCH)

    def test_verdict_and_exit_code_in_every_mode(self):
        for verdict, (data, code) in self.PCBS.items():
            pcb = _dump(self.tmp, "p.json", data)
            for text in (False, True):
                for output in (False, True):
                    with self.subTest(verdict=verdict, text=text, output=output):
                        out = os.path.join(self.tmp, f"{verdict}-{text}.json")
                        r = _run("fab_release_gate.py", "-s", self.sch, "-p", pcb,
                                 *(["--text"] if text else []),
                                 *(["--output", out] if output else []))
                        self.assertEqual(r.returncode, code, r.stderr)
                        if text:
                            self.assertIn(f"FABRICATION RELEASE GATE — {verdict} — ", r.stdout)
                            self.assertNotIn('"overall_status"', r.stdout)
                        elif output:
                            self.assertEqual(r.stdout, "")
                        else:
                            self.assertEqual(json.loads(r.stdout)["overall_status"], verdict)
                        self.assertEqual(os.path.exists(out), output)
                        if output:
                            with open(out, encoding="utf-8") as f:
                                self.assertEqual(json.load(f)["overall_status"], verdict)
                            self.assertIn(out, r.stderr)

    def test_output_that_cannot_be_written_is_one_line_and_exit_2(self):
        """Oracle: the exit code of the gate's other argument errors, which no verdict uses."""
        missing = os.path.join(self.tmp, "nowhere", "gate.json")
        folder = os.path.join(self.tmp, "folder")
        os.mkdir(folder)
        for verdict in ("PASS", "FAIL"):
            pcb = _dump(self.tmp, "p.json", self.PCBS[verdict][0])
            for text in (False, True):
                mode = ["--text"] if text else []
                printed = _run("fab_release_gate.py", "-s", self.sch, "-p", pcb, *mode).stdout
                for out in (missing, folder):
                    with self.subTest(verdict=verdict, text=text, out=os.path.basename(out)):
                        r = _run("fab_release_gate.py", "-s", self.sch, "-p", pcb, *mode, "--output", out)
                        self.assertEqual(r.returncode, 2, r.stderr)
                        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
                        self.assertTrue(r.stderr.startswith(f"Error: cannot write {out}: "), r.stderr)
                        self.assertEqual(r.stdout, printed if text else "")
        self.assertFalse(os.path.exists(os.path.dirname(missing)))
        self.assertEqual(os.listdir(folder), [])


if __name__ == "__main__":
    unittest.main()
