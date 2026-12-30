"""PP-001 and RS-002 on a KiCad 5 schematic that was not read completely: a warning, not an error.
Either it holds parts with no pins, and such a part may be the missing source or path, or it is a
sub-sheet read without its project, which may hold them.  RS-001 (rail has no declared source) is a
warning on any schematic; in both cases it is also heuristic.  A missing I2C pull-up (PR-001) is a
warning for that reason only on the sub-sheet read without its project, also when the bus is on a
connector.

Oracle: format-derived.  U1.1 (VDD) has only C1 on it, whose other end is the +5V rail (PP-001);
+3V3 feeds U3 and reaches the source on VBUS only through the open jumper JP1 (RS-002).  +1V8 feeds U4
and nothing sources it (RS-001).  U5 is an I2C part with no resistor on SDA or SCL (PR-001).  X1 is a
part that no library defines."""
import copy, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import analyze_schematic as cli  # noqa: E402
from finding_schema import compute_trust_summary  # noqa: E402
from schematic.pipeline import _qualify_absence_findings, analyze_schematic, finalize_for_cli  # noqa: E402

NOTE = "a part with no pins may be the missing source or path."


def _def(name, ref, *pins):
    """A symbol whose pins (number, name, type) end 200 mil apart, downwards from its origin."""
    rows = "".join(f"X {label} {num} 0 {-200 * i} 100 R 50 50 1 1 {kind}\n"
                   for i, (num, label, kind) in enumerate(pins))
    return f'DEF {name} {ref} 0 40 Y Y 1 F N\nF0 "{ref}" 0 0 50 H V C CNN\nDRAW\n{rows}ENDDRAW\nENDDEF\n'


CACHE = ("EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
         + _def("CHIP", "U", ("1", "VDD", "W"), ("2", "GND", "W"))
         + _def("SOURCE", "U", ("1", "OUT", "w"), ("2", "GND", "W"))
         + _def("PCA9555", "U", ("1", "SDA", "B"), ("2", "SCL", "I"))
         + _def("RES", "R", ("1", "~", "P"), ("2", "~", "P"))
         + _def("CAP", "C", ("1", "~", "P"), ("2", "~", "P"))
         + _def("Conn_01x02", "J", ("1", "Pin_1", "P"), ("2", "Pin_2", "P"))
         + _def("SolderJumper_2_Open", "JP", ("1", "A", "P"), ("2", "B", "P"))
         + "#End Library\n")


def _part(symbol, ref, x, *nets, kind="GLabel"):
    """A part at (x, 2000) with a label on each pin: global, or *kind* (GLabel, HLabel, Label)."""
    ts = f"5F{x:06d}"
    shape = "" if kind == "Label" else "Input "
    labels = "".join(f"Text {kind} {x} {2000 + 200 * i} 0    50   {shape}~ 0\n{net}\n"
                     for i, net in enumerate(nets))
    return (f"$Comp\nL {symbol} {ref}\nU 1 1 {ts}\nP {x} 2000\n"
            f'F 0 "{ref}" H {x} 2000 50  0000 C CNN\nF 1 "{symbol}" H {x} 2000 50  0000 C CNN\n'
            f"\t1    {x} 2000\n\t1    0    0    -1\n$EndComp\n{labels}")


PP001 = _part("CHIP", "U1", 1000, "CORE", "GND") + _part("CAP", "C1", 2000, "CORE", "+5V")
# The same wiring with a local label on CORE, or with a hierarchical one
PP001_LOCAL, PP001_HIER = (_part("CHIP", "U1", 1000, "CORE", "GND", kind=k) + _part("CAP", "C1", 2000, "CORE", "+5V", kind=k)
                           for k in ("Label", "HLabel"))
RS002, RS002_LOCAL, RS002_HIER = (
    _part("CHIP", "U3", 3000, "+3V3", "GND", kind=k) + _part("SOURCE", "U2", 4000, "VBUS", "GND", kind=k)
    + _part("SolderJumper_2_Open", "JP1", 5000, "+3V3", "VBUS", kind=k) for k in ("GLabel", "Label", "HLabel"))
RS001 = _part("CHIP", "U4", 7000, "+1V8", "GND")
PR001 = _part("PCA9555", "U5", 8000, "SDA", "SCL")
PULLUPS = _part("RES", "R1", 9000, "+3V3", "SDA") + _part("RES", "R2", 9500, "+3V3", "SCL")
ON_J1 = _part("Conn_01x02", "J1", 10000, "SDA", "SCL")
UNREAD = _part("NOT_IN_ANY_LIBRARY", "X1", 6000)


def _write(folder, body):
    path = os.path.join(folder, "t.sch")
    with open(path, "w", encoding="utf-8") as f:
        f.write("EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n"
                f"$Descr A4 11693 8268\n$EndDescr\n{body}$EndSCHEMATC\n")
    with open(os.path.join(folder, "t-cache.lib"), "w", encoding="utf-8") as f:
        f.write(CACHE)
    return path


def _run(body, *, extra=(), stage=None):
    """The finished output; *extra* findings join the detectors' own before the last phase."""
    with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
        path = _write(tmp, body)
        result = analyze_schematic(path)
        result["findings"].extend(copy.deepcopy(list(extra)))
        finalize_for_cli(result, {}, schematic_path=path, lifecycle=False, stage=stage)
    return result


def _only(result, rule_id):
    (found,) = [f for f in result["findings"] if f["rule_id"] == rule_id]
    return found


def _error(rule_id):
    return {"detector": "test", "rule_id": rule_id, "severity": "error", "confidence": "deterministic",
            "evidence_source": "topology", "category": "power", "summary": f"{rule_id} record",
            "description": "As found.", "components": ["U1"], "nets": [], "pins": [],
            "provenance": {"confidence": "deterministic"}}


class LegacyAbsenceSeverity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.read = _run(PP001 + RS002)
        cls.unread = _run(PP001 + RS002 + UNREAD)

    def test_the_two_drawings_differ_by_one_unread_part(self):
        for result, count in ((self.read, 0), (self.unread, 1)):
            coverage = result["legacy_analysis_quality"]["pin_source_coverage"]
            self.assertEqual(coverage["unresolved"], count)

    def test_pp001_error_becomes_warning_with_unresolved_parts(self):
        found = _only(self.unread, "PP-001")
        self.assertEqual((found["severity"], found["confidence"]), ("warning", "heuristic"))
        self.assertEqual(found["provenance"], _only(self.read, "PP-001")["provenance"])

    def test_rs002_error_becomes_warning(self):
        self.assertEqual(_only(self.unread, "RS-002")["severity"], "warning")

    def test_lowered_rs002_is_heuristic(self):
        found = _only(self.unread, "RS-002")
        self.assertEqual((found["confidence"], found["provenance"]["confidence"]), ("heuristic", "heuristic"))

    def test_no_unresolved_parts_keeps_error(self):
        for rule_id in ("PP-001", "RS-002"):
            found = _only(self.read, rule_id)
            self.assertEqual(found["severity"], "error")
            self.assertNotIn(NOTE, found["description"])

    def test_rs002_error_stays_deterministic_without_unresolved_parts(self):
        found = _only(self.read, "RS-002")
        self.assertEqual((found["confidence"], found["provenance"]["confidence"]),
                         ("deterministic", "deterministic"))

    def test_reason_is_one_sentence_at_the_end_of_the_description(self):
        for rule_id in ("PP-001", "RS-002"):
            before, after = _only(self.read, rule_id), _only(self.unread, rule_id)
            self.assertTrue(after["description"].startswith(before["description"] + " Reported as a warning"))
            self.assertTrue(after["description"].endswith(NOTE))

    def test_a_second_pass_adds_nothing(self):
        again = copy.deepcopy(self.unread)
        _qualify_absence_findings(again, "t.sch")
        self.assertEqual(again, self.unread)

    def test_finding_id_unchanged(self):
        for rule_id in ("PP-001", "RS-002"):
            before, after = _only(self.read, rule_id), _only(self.unread, rule_id)
            for key in ("finding_id", "summary", "recommendation", "components", "nets", "pins"):
                self.assertEqual(after[key], before[key], (rule_id, key))

    def test_vm001_error_stays(self):
        self._stays("VM-001")

    def test_pr001_error_stays(self):
        self._stays("PR-001")
        found = [f for f in _run(PR001 + UNREAD)["findings"] if f["rule_id"] == "PR-001"]
        self.assertEqual([f["severity"] for f in found], ["error"] * 2)

    def _stays(self, rule_id):
        found = _only(_run(UNREAD, extra=[_error(rule_id)]), rule_id)
        self.assertEqual((found["severity"], found["confidence"], found["description"]),
                         ("error", "deterministic", "As found."))

    def test_every_absence_rule_is_covered(self):
        """RS-001 and PU-001 report no errors today; the records here are made up."""
        for rule_id in ("PP-001", "RS-001", "RS-002", "PU-001"):
            found = _only(_run(UNREAD, extra=[_error(rule_id)]), rule_id)
            self.assertEqual(found["severity"], "warning", rule_id)
            self.assertEqual(found["confidence"], "heuristic" if rule_id in ("RS-001", "RS-002") else "deterministic")

    def test_warning_and_info_records_are_left_alone(self):
        for severity in ("warning", "info"):
            record = {**_error("PP-001"), "severity": severity}
            found = _only(_run(UNREAD, extra=[record]), "PP-001")
            self.assertEqual((found["severity"], found["description"]), (severity, "As found."))


def _confidences(finding):
    return finding["confidence"], finding["provenance"]["confidence"]


class RailSourceConfidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.read, cls.unread = _run(RS001), _run(RS001 + UNREAD)

    def test_heuristic_with_an_unread_part(self):
        self.assertEqual(_confidences(_only(self.unread, "RS-001")), ("heuristic", "heuristic"))

    def test_deterministic_when_every_part_is_read(self):
        self.assertEqual(_confidences(_only(self.read, "RS-001")), ("deterministic", "deterministic"))

    def test_nothing_else_in_the_finding_changes(self):
        before, after = copy.deepcopy(_only(self.read, "RS-001")), _only(self.unread, "RS-001")
        self.assertEqual(before["severity"], "warning")
        before["confidence"] = before["provenance"]["confidence"] = "heuristic"
        self.assertEqual(after, before)

    def test_every_severity(self):
        for severity in ("error", "warning", "info"):
            found = _only(_run(UNREAD, extra=[{**_error("RS-001"), "severity": severity}]), "RS-001")
            self.assertEqual(_confidences(found), ("heuristic", "heuristic"), severity)

    def test_other_rules_keep_their_confidence(self):
        for rule_id in ("PP-001", "RS-002", "RS-003", "PU-001", "VM-001"):
            found = _only(_run(UNREAD, extra=[{**_error(rule_id), "severity": "warning"}]), rule_id)
            self.assertEqual(_confidences(found), ("deterministic", "deterministic"), rule_id)

    def test_trust_summary_follows(self):
        self.assertEqual(self.unread["trust_summary"],
                         compute_trust_summary(self.unread["findings"], bom=self.unread["bom"]))
        as_read = copy.deepcopy(self.unread["findings"])
        _only({"findings": as_read}, "RS-001")["confidence"] = "deterministic"
        self.assertEqual(self.unread["trust_summary"]["by_confidence"]["heuristic"],
                         compute_trust_summary(as_read)["by_confidence"]["heuristic"] + 1)


def _sheet(name, y=5000):
    return f"$Sheet\nS 1000 {y} 1000 500\nU 5E{y:06d}\nF0 \"{name}\" 50\nF1 \"{name}\" 50\n$EndSheet\n"


class SubSheetReadAlone(unittest.TestCase):
    """root.sch, with root-cache.lib, uses child.sch: the child read by itself reads that cache,
    and what it misses may be on the root or on another of its sheets."""
    ALONE = "this KiCad 5 sheet was read without the rest of its project, which may hold the missing source or path"
    PULLUP = ("Reported as a warning, not an error: this KiCad 5 sheet was read without the rest of its project, "
              "which may hold the missing pull-up.")

    def _files(self, folder, **bodies):
        """<name>.sch per body, with <name>-cache.lib when the name starts with root."""
        for name, body in bodies.items():
            path = _write(folder, body)
            os.replace(path, os.path.join(folder, f"{name}.sch"))
            if name.startswith("root"):
                os.replace(os.path.join(folder, "t-cache.lib"), os.path.join(folder, f"{name}-cache.lib"))
            else:
                os.remove(os.path.join(folder, "t-cache.lib"))

    def _read(self, target, extra=(), **bodies):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            self._files(tmp, **bodies)
            path = os.path.join(tmp, f"{target}.sch")
            result = analyze_schematic(path)
            result["findings"].extend(copy.deepcopy(list(extra)))
            finalize_for_cli(result, {}, schematic_path=path, lifecycle=False, stage=None)
        return result

    def _project(self, target, body=PP001_LOCAL + RS002_LOCAL, extra=()):
        return self._read(target, extra, root=_sheet("child.sch"), child=body)

    def test_a_supply_that_enters_by_a_label_is_not_reported(self):
        # CORE leaves the sheet by a global or hierarchical label: its supply may be on a sheet that was not read.
        for body in (PP001, PP001_HIER):
            child, root = self._project("child", body), self._project("root", body)
            self.assertEqual([f["severity"] for f in root["findings"] if f["rule_id"] == "PP-001"], ["error"])
            self.assertEqual([f for f in child["findings"] if f["rule_id"] == "PP-001"], [])

    def test_a_rail_that_enters_by_a_label_beside_an_open_jumper_is_rs001(self):
        for body in (RS002, RS002_HIER):
            root = _only(self._project("root", body), "RS-002")
            self.assertEqual((root["severity"], root["confidence"]), ("error", "deterministic"))
            child = self._project("child", body)["findings"]
            self.assertEqual([f for f in child if f["rule_id"] == "RS-002"], [])
            (rail,) = [f for f in child if f["rule_id"] == "RS-001" and f["nets"][0].endswith("+3V3")]
            self.assertEqual((rail["severity"], _confidences(rail)), ("warning", ("heuristic",) * 2))
            self.assertIn("via JP1); if nothing else supplies this net, the jumper must be closed.", rail["description"])

    def test_a_supply_net_without_such_a_label_is_still_a_warning(self):
        self.assertEqual(_only(self._project("child", PP001_LOCAL), "PP-001")["severity"], "warning")

    def test_sub_sheet_of_a_found_project_reports_warnings(self):
        child, root = self._project("child"), self._project("root")
        self.assertEqual(child["legacy_analysis_quality"]["pin_source_coverage"]["unresolved"], 0)
        for rule_id in ("PP-001", "RS-002"):
            before, after = _only(root, rule_id), _only(child, rule_id)
            self.assertEqual((before["severity"], after["severity"]), ("error", "warning"))
            self.assertEqual(after["description"], before["description"]
                             + f" Reported as a warning, not an error: {self.ALONE}.")
            for key in ("finding_id", "summary", "recommendation", "components", "nets", "pins"):
                self.assertEqual(after[key], before[key], (rule_id, key))

    def test_lowered_rs002_is_heuristic(self):
        for target, confidence in (("child", "heuristic"), ("root", "deterministic")):
            found = _only(self._project(target), "RS-002")
            self.assertEqual((found["confidence"], found["provenance"]["confidence"]), (confidence,) * 2)

    def test_rs001_is_heuristic(self):
        before, after = (_only(self._project(target, RS001), "RS-001") for target in ("root", "child"))
        self.assertEqual((before["severity"], _confidences(before)), ("warning", ("deterministic",) * 2))
        before["confidence"] = before["provenance"]["confidence"] = "heuristic"
        self.assertEqual(after, before)

    def _pullup_findings(self, target, **bodies):
        return {f["summary"].split(": ")[1]: f for f in self._read(target, **bodies)["findings"]
                if f["rule_id"] == "PR-001"}

    def test_missing_i2c_pullup_is_a_warning(self):
        bodies = {"root": _sheet("child.sch"), "child": PR001}
        before, after = self._pullup_findings("root", **bodies), self._pullup_findings("child", **bodies)
        self.assertEqual(set(before), {"SDA missing pull-up", "SCL missing pull-up"})
        self.assertEqual(set(after), set(before))
        for line, error in before.items():
            self.assertEqual(error["severity"], "error")
            self.assertEqual(after[line], {**error, "severity": "warning",
                                           "description": f"{error['description']} {self.PULLUP}"})

    def test_pullups_on_the_root_are_not_missing_there(self):
        bodies = {"root": _sheet("child.sch") + PULLUPS, "child": PR001}
        self.assertEqual(self._pullup_findings("root", **bodies), {})
        self.assertEqual([f["severity"] for f in self._pullup_findings("child", **bodies).values()], ["warning"] * 2)

    def test_missing_i2c_pullup_of_a_bus_on_a_connector(self):
        """Read whole, the pull-ups may be on the other side of J1. Read alone, the rest of the project
        is the reason given, and J1 is not."""
        whole = self._pullup_findings("root", root=_sheet("child.sch"), child=PR001 + ON_J1)
        alone = self._pullup_findings("child", root=_sheet("child.sch"), child=PR001 + ON_J1)
        no_connector = self._pullup_findings("child", root=_sheet("child.sch"), child=PR001)
        self.assertEqual(len(whole), 2)
        for finding in whole.values():
            self.assertEqual(finding["severity"], "warning")
            self.assertIn("leaves the board at J1", finding["description"])
        self.assertEqual(alone, no_connector)

    def test_missing_i2c_pullup_names_only_the_unread_project(self):
        """A part with no pins does not lower it, so it is not given as a reason."""
        found = self._pullup_findings("child", root=_sheet("child.sch"), child=PR001 + UNREAD)
        self.assertEqual(len(found), 2)
        for finding in found.values():
            self.assertTrue(finding["description"].endswith(self.PULLUP), finding["description"])
            self.assertNotIn("no pins", finding["description"])

    def test_both_reasons_in_one_sentence(self):
        for rule_id in ("PP-001", "RS-002"):
            text = _only(self._project("child", PP001_LOCAL + RS002_LOCAL + UNREAD), rule_id)["description"]
            self.assertEqual(text.count("Reported as a warning"), 1)
            self.assertTrue(text.endswith(f"{NOTE[:-1]}; {self.ALONE}."), text)

    def test_a_second_pass_adds_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            self._files(tmp, root=_sheet("child.sch"), child=PP001_LOCAL + RS002_LOCAL + PR001)
            path = os.path.join(tmp, "child.sch")
            result = analyze_schematic(path)
            _qualify_absence_findings(result, path)
            once = copy.deepcopy(result)
            _qualify_absence_findings(result, path)
        self.assertIn(self.ALONE, _only(once, "PP-001")["description"])
        self.assertEqual(result, once)

    def test_no_project_found_keeps_errors(self):
        # no other schematic; one that uses no sheet; one that uses another sheet
        for files in ({}, {"root": ""}, {"root": _sheet("other.sch"), "other": ""}):
            result = self._read("child", [_error(r) for r in ("PP-001", "PR-001", "RS-001")], child="", **files)
            for rule_id in ("PP-001", "PR-001", "RS-001"):
                found = _only(result, rule_id)
                expected = ("error", "deterministic", "As found.")
                self.assertEqual((found["severity"], found["confidence"], found["description"]), expected, rule_id)

    def test_a_sheet_with_its_own_cache_is_its_own_project(self):
        # root_b is a project of its own and a sheet of root_a: read alone it is read as root_b.
        result = self._read("root_b", root_a=_sheet("root_b.sch"), root_b=PP001 + RS002)
        for rule_id in ("PP-001", "RS-002"):
            found = _only(result, rule_id)
            self.assertEqual(found["severity"], "error")
            self.assertNotIn("Reported as a warning", found["description"])

    def test_sheet_of_two_projects_reports_warnings(self):
        result = self._read("child", root_a=_sheet("child.sch"), root_b=_sheet("child.sch"), child=PP001_LOCAL + RS002_LOCAL)
        self.assertEqual([_only(result, r)["severity"] for r in ("PP-001", "RS-002")], ["warning"] * 2)

    def test_only_the_absence_rules_are_lowered(self):
        """RS-001 and PU-001 report no errors today; the records here are made up."""
        for rule_id, severity in (("VM-001", "error"), ("PR-003", "error"), ("RS-001", "warning"),
                                  ("PU-001", "warning"), ("PR-001", "warning")):
            found = _only(self._project("child", "", [_error(rule_id)]), rule_id)
            confidence = "heuristic" if rule_id == "RS-001" else "deterministic"
            self.assertEqual((found["severity"], found["confidence"]), (severity, confidence), rule_id)
            self.assertEqual("Reported as a warning" in found["description"], severity == "warning")

    def test_rollups_follow(self):
        result = self._project("child")
        counts = {s: sum(f["severity"] == s for f in result["findings"]) for s in ("error", "warning", "info")}
        self.assertEqual(counts["error"], 0)
        self.assertEqual(result["summary"]["by_severity"], counts)
        self.assertEqual(result["audience_summary"]["designer"]["by_severity"], counts)
        self.assertEqual(result["audience_summary"]["manager"]["blocker_count"], 0)
        self.assertEqual(result["trust_summary"], compute_trust_summary(result["findings"], bom=result["bom"]))

    def test_output_has_the_same_keys_as_the_root(self):
        child, root = self._project("child"), self._project("root")
        self.assertEqual(set(child), set(root))
        self.assertEqual(set(child["legacy_analysis_quality"]), set(root["legacy_analysis_quality"]))
        for rule_id in ("PP-001", "RS-002"):
            self.assertEqual(set(_only(child, rule_id)), set(_only(root, rule_id)))


class RollupsFollow(unittest.TestCase):
    def test_summary_counts_follow(self):
        read, unread = _run(PP001 + RS002), _run(PP001 + RS002 + UNREAD)
        self.assertEqual(read["summary"]["by_severity"]["error"], 2)
        for result in (read, unread):
            counts = {s: sum(f["severity"] == s for f in result["findings"]) for s in ("error", "warning", "info")}
            self.assertEqual(result["summary"]["by_severity"], counts)
            audience = result["audience_summary"]
            self.assertEqual(audience["designer"]["by_severity"], counts)
            self.assertEqual((audience["manager"]["blocker_count"], audience["manager"]["warning_count"]),
                             (counts["error"], counts["warning"]))
            for view in ("designer", "reviewer"):
                top = {i["rule_id"]: i["severity"] for i in audience[view]["top_issues"]}
                self.assertEqual(top["RS-002"], _only(result, "RS-002")["severity"])
        self.assertEqual(unread["summary"]["by_severity"]["error"], 0)
        self.assertEqual(read["audience_summary"]["manager"]["stage_readiness"]["schematic"], "needs_work")
        self.assertEqual(unread["audience_summary"]["manager"]["stage_readiness"]["schematic"], "needs_review")

    def test_trust_summary_counts_follow(self):
        result = _run(PP001 + RS002 + UNREAD)
        counts = {c: sum(f["confidence"] == c for f in result["findings"]) for c in ("deterministic", "heuristic")}
        by_confidence = result["trust_summary"]["by_confidence"]
        self.assertEqual({c: by_confidence[c] for c in counts}, counts)
        as_error = copy.deepcopy(result["findings"])
        _only({"findings": as_error}, "RS-002")["confidence"] = "deterministic"
        self.assertEqual(by_confidence["heuristic"],
                         compute_trust_summary(as_error)["by_confidence"]["heuristic"] + 1)


class CommandLine(unittest.TestCase):
    def _cli(self, path, *args):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            self.assertEqual(cli.main([path, "--analysis-dir", os.path.join(os.path.dirname(path), "a"), *args]), 0)
        return out.getvalue()

    def test_stage_compact_and_text_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(tmp, PP001 + RS002 + UNREAD)
            for args in ((), ("--compact",), ("--stage", "schematic")):
                out = os.path.join(tmp, "o.json")
                self._cli(path, "-o", out, *args)
                with open(out, encoding="utf-8") as f:
                    result = json.load(f)
                self.assertEqual(result["summary"]["by_severity"]["error"], 0, args)
                for rule_id in ("PP-001", "RS-002"):
                    found = _only(result, rule_id)
                    self.assertEqual((found["severity"], found["description"].count(NOTE)), ("warning", 1), args)
            for audience, notes in (("designer", 2), ("reviewer", 0), ("manager", 0)):
                text = self._cli(path, "-o", os.path.join(tmp, "o.json"), "--text", "--audience", audience)
                self.assertEqual(text.count(NOTE), notes, audience)
                self.assertNotIn("ERROR", text)
                self.assertIn("Blockers:      0" if audience == "manager" else "(0 errors", text)


class KiCad6File(unittest.TestCase):
    def test_kicad6_file_untouched(self):
        self._check(sub_sheet=False)

    def test_kicad6_sub_sheet_read_alone(self):
        # CORE leaves the sheet by a global label: its supply may be on a sheet that was not read.
        self._check(sub_sheet=True)

    def _check(self, sub_sheet):
        # U1.1 has only C1 on it, whose other end is +5V; X1's symbol is not in lib_symbols.
        font = "(effects (font (size 1.27 1.27)))"

        def symbol(name, ref, *pins):
            rows = " ".join(f'(pin {kind} line (at 0 {-5.08 * i} 0) (length 2.54) (name "{label}" {font})'
                            f' (number "{i + 1}" {font}))' for i, (label, kind) in enumerate(pins))
            return (f'(symbol "t:{name}" (in_bom yes) (on_board yes) (property "Reference" "{ref}" (at 0 0 0) {font})'
                    f' (property "Value" "{name}" (at 0 0 0) {font}) (symbol "{name}_1_1" {rows}))')

        def place(name, ref, x, *nets):
            labels = " ".join(f'(global_label "{net}" (shape input) (at {x} {50.8 + 5.08 * i} 0) {font}'
                              f' (uuid "00000000-0000-0000-{i + 1:04d}-{int(x * 100):012d}"))' for i, net in enumerate(nets))
            return (f'(symbol (lib_id "t:{name}") (at {x} 50.8 0) (unit 1) (in_bom yes) (on_board yes) (dnp no)'
                    f' (uuid "00000000-0000-0000-0000-{int(x * 100):012d}")'
                    f' (property "Reference" "{ref}" (at 0 0 0) {font}) (property "Value" "{name}" (at 0 0 0) {font})'
                    f' (instances (project "t" (path "/00000000-0000-0000-0000-0000000000aa" (reference "{ref}")'
                    f' (unit 1))))) {labels}')

        text = ('(kicad_sch (version 20231120) (generator "eeschema") (uuid "00000000-0000-0000-0000-0000000000aa")'
                f' (paper "A4") (lib_symbols {symbol("CHIP", "U", ("VDD", "power_in"), ("GND", "power_in"))}'
                f' {symbol("CAP", "C", ("~", "passive"), ("~", "passive"))})'
                f' {place("CHIP", "U1", 25.4, "CORE", "GND")} {place("CAP", "C1", 50.8, "CORE", "+5V")}'
                f' {place("MISSING", "X1", 76.2)} (sheet_instances (path "/" (page "1"))))')
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            path = os.path.join(tmp, "t.kicad_sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            if sub_sheet:
                with open(os.path.join(tmp, "root.kicad_sch"), "w", encoding="utf-8") as f:
                    f.write('(kicad_sch (version 20231120) (generator "eeschema")'
                            ' (uuid "00000000-0000-0000-0000-0000000000bb") (paper "A4")'
                            ' (sheet (at 10 10) (size 20 20) (uuid "00000000-0000-0000-0000-0000000000cc")'
                            f' (property "Sheetname" "t" (at 0 0 0) {font})'
                            f' (property "Sheetfile" "t.kicad_sch" (at 0 0 0) {font})))')
            result = analyze_schematic(path, no_hierarchy=True)
            result["findings"].append(_error("RS-002"))
            finalize_for_cli(result, {}, schematic_path=path, lifecycle=False, stage=None)
        self.assertNotIn("legacy_analysis_quality", result)
        self.assertEqual([c.get("pins") or [] for c in result["components"] if c["reference"] == "X1"], [[]])
        rules = [r for r in ("PP-001", "RS-002") if any(f["rule_id"] == r for f in result["findings"])]
        self.assertEqual(rules, ["RS-002"] if sub_sheet else ["PP-001", "RS-002"])
        for rule_id in rules:
            found = _only(result, rule_id)
            self.assertEqual(found["severity"], "error")
            self.assertNotIn(NOTE, found["description"])
        self.assertEqual(_only(result, "RS-002")["confidence"], "deterministic")
        (core,) = [f for f in result["findings"] if f["rule_id"] == "RS-001" and f["nets"] == ["CORE"]]
        self.assertEqual(_confidences(core), ("deterministic", "deterministic"))


if __name__ == "__main__":
    unittest.main()
