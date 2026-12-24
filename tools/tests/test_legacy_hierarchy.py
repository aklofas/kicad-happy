"""Legacy (KiCad 5) hierarchy: a sheet pin joins the parent wire to the child's hierarchical
label of the same name, each sheet instance namespaces its labels as /<sheet timestamp>/NAME,
and a sheet used more than once contributes every instance's components, each taking its
reference from the symbol's `AR Path="/<sheet ts>/<symbol ts>"` record (else its `L`/`F0`)."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import _LEGACY_SCOPE, analyze_legacy_schematic, analyze_schematic  # noqa: E402

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"

# Pin 1 sits 200 mil above the anchor and pin 2 200 mil below it (identity matrix 1 0 0 -1).
TWO_PIN_LIB = ("DEF T U 0 40 Y Y 1 F N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
               "X TOP 1 0 200 100 D 50 50 1 1 P\nX BOT 2 0 -200 100 U 50 50 1 1 P\n"
               "ENDDRAW\nENDDEF\n")


def comp(ref, x, y, ts, ar=()):
    ar_lines = "".join(f'AR Path="{p}" Ref="{r}"  Part="1" \n' for p, r in ar)
    return (f"$Comp\nL t:T {ref}\nU 1 1 {ts}\nP {x} {y}\n{ar_lines}"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "V" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def sheet(ts, name, filename, pins=()):
    pin_lines = "".join(f'F{n} "{pname}" I L {px} {py} 60 \n'
                        for n, (pname, px, py) in enumerate(pins, start=2))
    u_line = f"U {ts}\n" if ts else ""
    return (f"$Sheet\nS 3000 1500 1000 1000\n{u_line}"
            f'F0 "{name}" 50\nF1 "{filename}" 50\n{pin_lines}$EndSheet\n')


def wire(x1, y1, x2, y2):
    return f"Wire Wire Line\n\t{x1} {y1} {x2} {y2}\n"


def label(x, y, name):
    return f"Text Label {x} {y} 0    50   ~ 0\n{name}\n"


def hlabel(x, y, name):
    return f"Text HLabel {x} {y} 0    50   Input ~ 0\n{name}\n"


def analyze(files):
    """files: {filename: body}; the first entry is the root."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(HEAD + body + "$EndSCHEMATC\n")
        root = next(iter(files))
        with open(os.path.join(tmp, Path(root).stem + "-cache.lib"), "w", encoding="utf-8") as f:
            f.write(LIB_HEAD + TWO_PIN_LIB + "#\n#End Library\n")
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, root))


def net_of(result, ref, number):
    for name, net in result["nets"].items():
        for p in net.get("pins") or []:
            if p["component"] == ref and p["pin_number"] == number:
                return name
    return None


# A child sheet with one part whose pin 1 reaches the hierarchical label IN.
CHILD_R2 = comp("R2", 1000, 1000, "5C000001") + wire(1000, 800, 1000, 500) + hlabel(1000, 500, "IN")
CHILD_R3 = comp("R3", 1000, 1000, "5C000002") + wire(1000, 800, 1000, 500) + hlabel(1000, 500, "IN")


class SheetPinTest(unittest.TestCase):
    def test_sheet_pin_joins_parent_wire_and_child_label(self):
        root = (comp("R1", 1000, 2200, "5B000001") + wire(1000, 2000, 3000, 2000)
                + sheet("5A000001", "child", "child.sch", [("IN", 3000, 2000)]))
        r = analyze({"t.sch": root, "child.sch": CHILD_R2})
        self.assertEqual(net_of(r, "R1", "1"), "/5A000001/IN")
        self.assertEqual(net_of(r, "R2", "1"), "/5A000001/IN")

    def test_two_children_with_the_same_label_stay_apart(self):
        root = (sheet("A0000001", "c1", "c1.sch", [("IN", 3000, 2000)])
                + sheet("B0000001", "c2", "c2.sch", [("IN", 5000, 2000)]))
        r = analyze({"t.sch": root, "c1.sch": CHILD_R2, "c2.sch": CHILD_R3})
        self.assertEqual(net_of(r, "R2", "1"), "/A0000001/IN")
        self.assertEqual(net_of(r, "R3", "1"), "/B0000001/IN")

    def test_sheet_pins_without_timestamp_do_not_join_a_parent_local_label(self):
        # Parent local label IN on R1.1; two un-timestamped sheets each show an unwired
        # pin IN. A sheet pin is not a hierarchical label of the parent sheet, so the
        # local label stays on its own net.
        root = (comp("R1", 1000, 2200, "5B000001") + wire(1000, 2000, 1000, 1700)
                + label(1000, 1700, "IN")
                + sheet("", "c1", "c1.sch", [("IN", 3000, 2000)])
                + sheet("", "c2", "c2.sch", [("IN", 5000, 2000)]))
        r = analyze({"t.sch": root, "c1.sch": CHILD_R2, "c2.sch": CHILD_R3})
        self.assertIsNotNone(net_of(r, "R1", "1"))
        self.assertNotEqual(net_of(r, "R1", "1"), net_of(r, "R2", "1"))
        self.assertNotEqual(net_of(r, "R1", "1"), net_of(r, "R3", "1"))


class RepeatedSheetTest(unittest.TestCase):
    def test_each_instance_takes_its_ar_reference(self):
        child = comp("R10", 1000, 1000, "5C000001",
                     ar=[("/AAAA0001/5C000001", "R10"), ("/BBBB0001/5C000001", "R11")])
        root = (sheet("AAAA0001", "ch1", "c.sch") + sheet("BBBB0001", "ch2", "c.sch"))
        r = analyze({"t.sch": root, "c.sch": child})
        self.assertEqual(sorted(c["reference"] for c in r["components"]), ["R10", "R11"])
        self.assertEqual(len(r["bom"]), 1)
        self.assertEqual(r["bom"][0]["quantity"], 2)
        self.assertEqual(sorted(r["bom"][0]["references"]), ["R10", "R11"])
        self.assertEqual(r["sheets_parsed"], 3)

    def test_instances_without_ar_keep_the_l_reference(self):
        root = (sheet("AAAA0001", "ch1", "c.sch") + sheet("BBBB0001", "ch2", "c.sch"))
        r = analyze({"t.sch": root, "c.sch": comp("R5", 1000, 1000, "5C000001")})
        self.assertEqual([c["reference"] for c in r["components"]], ["R5", "R5"])

    def test_nested_instance_uses_the_full_sheet_path(self):
        child = comp("R1", 1000, 1000, "5C000001",
                     ar=[("/BBBB0001/5C000001", "R99"), ("/AAAA0001/BBBB0001/5C000001", "R42")])
        files = {
            "t.sch": sheet("AAAA0001", "a", "a.sch"),
            "a.sch": sheet("BBBB0001", "b", "b.sch"),
            "b.sch": child,
        }
        r = analyze(files)
        self.assertEqual([c["reference"] for c in r["components"]], ["R42"])

    def test_root_component_keeps_its_f0_reference(self):
        root = comp("R1", 1000, 1000, "5B000001", ar=[("/5B000001", "R77")])
        r = analyze({"t.sch": root})
        self.assertEqual([c["reference"] for c in r["components"]], ["R1"])

    def test_ar_match_ignores_timestamp_case(self):
        child = comp("R10", 1000, 1000, "5c000001",
                     ar=[("/aaaa0001/5C000001", "R10"), ("/BBBB0001/5c000001", "R11")])
        root = (sheet("AAAA0001", "ch1", "c.sch") + sheet("bbbb0001", "ch2", "c.sch"))
        r = analyze({"t.sch": root, "c.sch": child})
        self.assertEqual(sorted(c["reference"] for c in r["components"]), ["R10", "R11"])


class RecursionTest(unittest.TestCase):
    def _recursion_diagnostics(self, r):
        return [d for d in r["diagnostics"] if d["effect"] == "recursive sheet skipped"]

    def test_sheet_that_lists_itself(self):
        root = comp("R1", 1000, 1000, "5B000001") + sheet("5A000001", "self", "t.sch")
        r = analyze({"t.sch": root})
        self.assertEqual(r["sheets_parsed"], 1)
        self.assertEqual(len(self._recursion_diagnostics(r)), 1)
        self.assertEqual([c["reference"] for c in r["components"]], ["R1"])

    def test_cycle_of_two(self):
        files = {
            "t.sch": sheet("5A000001", "a", "a.sch"),
            "a.sch": comp("R1", 1000, 1000, "5B000001") + sheet("5A000002", "b", "b.sch"),
            "b.sch": comp("R2", 1000, 1000, "5B000002") + sheet("5A000003", "a", "a.sch"),
        }
        r = analyze(files)
        self.assertEqual(r["sheets_parsed"], 3)
        self.assertEqual(len(self._recursion_diagnostics(r)), 1)
        self.assertEqual(sorted(c["reference"] for c in r["components"]), ["R1", "R2"])


class MissingSheetTest(unittest.TestCase):
    """A sheet file that a `$Sheet` block names and that does not exist is reported once; KiCad
    keeps a sheet file name with `/` separators (KiCad 5.1 source, SCH_SHEET::SetFileName)."""

    def run_tree(self, files):
        """(result, missing-sheet diagnostics, stderr) of *files*, the first one the root."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in files.items():
                path = os.path.join(tmp, *name.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(HEAD + body + "$EndSCHEMATC\n")
            err = StringIO()
            with redirect_stderr(err):
                r = analyze_legacy_schematic(os.path.join(tmp, next(iter(files))))
        return r, [d for d in r["diagnostics"] if d["effect"] == "missing sheet skipped"], err.getvalue()

    def test_missing_sheet_is_one_diagnostic_and_one_stderr_line(self):
        r, missing, err = self.run_tree({"t.sch": comp("R1", 1000, 1000, "5B000001")
                                         + sheet("5A000001", "gone", "gone.sch")})
        self.assertEqual(missing, [{
            "source": "schematic.pipeline.analyze_legacy_schematic",
            "exception": "FileNotFoundError",
            "message": "sheet file gone.sch named in t.sch does not exist",
            "effect": "missing sheet skipped"}])
        self.assertEqual(err.count("missing sheet skipped"), 1)
        self.assertEqual(r["sheets_parsed"], 1)
        self.assertEqual([c["reference"] for c in r["components"]], ["R1"])

    def test_file_named_more_than_once_is_reported_once(self):
        # twice in the root, and by a sheet that is itself used twice
        _r, missing, err = self.run_tree({
            "t.sch": (sheet("5A000001", "g1", "gone.sch") + sheet("5A000002", "g2", "./gone.sch")
                      + sheet("5A000003", "a1", "a.sch") + sheet("5A000004", "a2", "a.sch")),
            "a.sch": sheet("5A000005", "g3", "gone.sch")})
        self.assertEqual([d["message"] for d in missing],
                         ["sheet file gone.sch named in t.sch does not exist"])
        self.assertEqual(err.count("missing sheet skipped"), 1)

    def test_each_missing_file_is_reported_in_file_order(self):
        _r, missing, _err = self.run_tree({
            "t.sch": sheet("5A000001", "z", "z.sch") + sheet("5A000002", "sub", "sub/a.sch")
                     + sheet("5A000003", "m", "m.sch"),
            "sub/a.sch": sheet("5A000004", "z", "z.sch")})
        self.assertEqual([d["message"] for d in missing],
                         ["sheet file z.sch named in t.sch does not exist",
                          "sheet file m.sch named in t.sch does not exist",
                          "sheet file z.sch named in a.sch does not exist"])

    def test_file_name_too_long_for_the_system_is_a_missing_sheet(self):
        r, missing, _err = self.run_tree({"t.sch": sheet("5A000001", "long", "x" * 300 + ".sch")})
        self.assertEqual(len(missing), 1)
        self.assertEqual(r["sheets_parsed"], 1)

    def test_existing_sheet_is_not_reported(self):
        r, missing, err = self.run_tree({"t.sch": sheet("5A000001", "a", "sub/a.sch"),
                                         "sub/a.sch": comp("R2", 1000, 1000, "5C000001")})
        self.assertEqual((missing, r["sheets_parsed"]), ([], 2))
        self.assertNotIn("does not exist", err)

    def test_backslash_in_a_sheet_file_name_is_a_separator(self):
        for name in ("sub\\a.sch", "sub\\\\a.sch"):   # as KiCad reads both: `\\` is one backslash
            with self.subTest(name=name):
                r, missing, _err = self.run_tree({"t.sch": sheet("5A000001", "a", name),
                                                  "sub/a.sch": comp("R2", 1000, 1000, "5C000001")})
                self.assertEqual((missing, r["sheets_parsed"]), ([], 2))
                self.assertEqual([c["reference"] for c in r["components"]], ["R2"])

    def test_missing_backslash_name_is_reported_by_its_file_name(self):
        _r, missing, _err = self.run_tree({"t.sch": sheet("5A000001", "a", "sub\\gone.sch")})
        self.assertEqual([d["message"] for d in missing],
                         ["sheet file gone.sch named in t.sch does not exist"])


class LegacyScopeNoteTest(unittest.TestCase):
    """A KiCad 5 run records which of the KiCad 6+ analyses it did not run."""

    NOTE = {"source": "schematic.pipeline.analyze_legacy_schematic",
            "exception": "LegacyAnalysisScope",
            "message": ("Not run on KiCad 5 .sch, among others: NT-001 audit, IC pinouts, USB compliance, "
                        "voltage derating, power budget, PDN, sleep current, inrush, sourcing, "
                        "datasheet coverage and PWR_FLAG audits"),
            "effect": "system-level analyses skipped"}

    def run_files(self, files):
        """(result, stderr) of *files*, the first one the root."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)
            err = StringIO()
            with redirect_stderr(err):
                r = analyze_schematic(os.path.join(tmp, next(iter(files))))
        return r, err.getvalue()

    def test_one_record_after_every_other_one_on_a_multi_sheet_design(self):
        root = sheet("5A000001", "a", "a.sch") + sheet("5A000002", "gone", "gone.sch")
        r, err = self.run_files({"t.sch": HEAD + root + "$EndSCHEMATC\n",
                                 "a.sch": HEAD + comp("R2", 1000, 1000, "5C000001") + "$EndSCHEMATC\n"})
        self.assertEqual(r["sheets_parsed"], 2)
        self.assertGreater(len(r["diagnostics"]), 1)
        self.assertEqual(r["diagnostics"][-1], self.NOTE)
        self.assertEqual([d for d in r["diagnostics"] if d["exception"] == "LegacyAnalysisScope"],
                         [self.NOTE])
        self.assertEqual(err.count("LegacyAnalysisScope"), 1)

    def test_message_fits_the_diagnostic_limit(self):
        self.assertLessEqual(len(_LEGACY_SCOPE), 200)

    def test_kicad_6_schematic_has_no_such_record(self):
        r, err = self.run_files({"t.kicad_sch": "(kicad_sch (version 20231120) (generator \"eeschema\"))\n"})
        self.assertEqual([d for d in r["diagnostics"] if d["exception"] == "LegacyAnalysisScope"], [])
        self.assertNotIn("LegacyAnalysisScope", err)


class ConflictMarkerTest(unittest.TestCase):
    """A KiCad 5 sheet file with unresolved merge-conflict markers is reported once."""

    CONFLICT = ("<<<<<<< HEAD\n" + comp("R2", 1000, 1000, "5C000001") + "=======\n"
                + comp("R3", 1000, 1000, "5C000002") + ">>>>>>> other\n")
    EFFECT = "file read as it stands, conflict not resolved"

    def run_files(self, files):
        """(diagnostics as (message, effect) pairs, stderr) of *files*, the first one the root."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in files.items():
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(HEAD + body + "$EndSCHEMATC\n")
            err = StringIO()
            with redirect_stderr(err):
                r = analyze_legacy_schematic(os.path.join(tmp, next(iter(files))))
        return [(d["message"], d["effect"]) for d in r["diagnostics"]], err.getvalue()

    def message(self, name, line=6):
        return f"{name}: unresolved merge conflict markers (<<<<<<< ... >>>>>>>), first at line {line}"

    def test_sheet_used_twice_gets_one_record_before_the_missing_sheet_and_the_scope_note(self):
        diags, err = self.run_files({
            "t.sch": sheet("5A000001", "a1", "a.sch") + sheet("5A000002", "a2", "a.sch"),
            "a.sch": self.CONFLICT + sheet("5A000003", "gone", "gone.sch")})
        self.assertEqual(diags[:2], [
            (self.message("a.sch"), self.EFFECT),
            ("sheet file gone.sch named in a.sch does not exist", "missing sheet skipped")])
        self.assertEqual(diags[-1], (_LEGACY_SCOPE, "system-level analyses skipped"))
        self.assertEqual([d for d in diags if d[1] == self.EFFECT], diags[:1])
        self.assertEqual(err.count("unresolved merge conflict"), 1)

    def test_each_file_with_a_conflict_gets_its_own_record(self):
        diags, _err = self.run_files({"t.sch": self.CONFLICT + sheet("5A000001", "a", "a.sch"),
                                      "a.sch": self.CONFLICT})
        self.assertEqual([d for d in diags if d[1] == self.EFFECT],
                         [(self.message("t.sch"), self.EFFECT), (self.message("a.sch"), self.EFFECT)])

    def test_conflict_is_told_before_the_sheet_is_parsed(self):
        # a marker line inside a wire item can stop the parse with a ValueError
        with mock.patch("schematic.legacy_reader._parse_legacy_single_sheet",
                        side_effect=ValueError("stopped")), tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(HEAD + self.CONFLICT + "$EndSCHEMATC\n")
            err = StringIO()
            with redirect_stderr(err), self.assertRaisesRegex(ValueError, "stopped"):
                analyze_legacy_schematic(path)
        self.assertEqual(err.getvalue().count(self.message("t.sch")), 1)

    def test_marker_text_in_text_items_is_no_conflict(self):
        diags, _err = self.run_files({"t.sch": (
            "Text Notes 1000 1000 0    50   ~ 0\n<<<<<<< IN\n"
            "Text Label 1000 2000 0    50   ~ 0\n>>>>>>> OUT\n")})
        self.assertEqual([d[1] for d in diags], ["system-level analyses skipped"])
        diags, _err = self.run_files({"t.sch": wire(1, 1, 2, 2) + (
            "Text Notes 1000 1000 0    50   ~ 0\n<<<<<<< IN, OUT >>>>>>>\n") + wire(3, 3, 4, 4)})
        self.assertEqual([d[1] for d in diags], ["system-level analyses skipped"])

    def test_conflict_on_one_part_of_a_text_item_is_reported(self):
        # as git merge leaves them when both branches move, or rename, one label
        a, b, c = (label(x, 1000, "NET_A").split("\n")[0] + "\n" for x in (1000, 1100, 1200))
        for name, body, line in (
                ("moved", f"<<<<<<< HEAD\n{b}=======\n{c}>>>>>>> o\nNET_A\n", 6),
                ("moved, diff3 style",
                 f"<<<<<<< HEAD\n{b}||||||| 0123abc\n{a}=======\n{c}>>>>>>> o\nNET_A\n", 6),
                ("renamed", f"{a}<<<<<<< HEAD\nNET_B\n=======\nNET_C\n>>>>>>> o\n", 7)):
            with self.subTest(name):
                diags, _err = self.run_files({"t.sch": body})
                self.assertEqual(diags[0], (self.message("t.sch", line), self.EFFECT))

    def test_conflict_around_whole_text_items_is_reported(self):
        diags, _err = self.run_files({"t.sch": (
            "<<<<<<< HEAD\n" + label(1000, 1000, "A") + "=======\n" + label(1000, 1000, "B")
            + ">>>>>>> other\n")})
        self.assertEqual(diags[0], (self.message("t.sch"), self.EFFECT))


class NamespaceHelperTest(unittest.TestCase):
    def test_labels_and_sheet_pins(self):
        from schematic.hierarchy import namespace_hierarchical_labels
        labels = [
            {"name": "IN", "type": "hierarchical_label"},
            {"name": "OUT", "type": "hierarchical_label", "_sheet_uuid": "u2"},
            {"name": "LOCAL", "type": "label"},
        ]
        namespace_hierarchical_labels(labels, "/u1")
        self.assertEqual([l["name"] for l in labels], ["/u1/IN", "/u1/u2/OUT", "LOCAL"])
        self.assertEqual(labels[1]["_hier_ns"], "/u1/u2")
        self.assertTrue(labels[1]["_is_sheet_pin"])
        self.assertNotIn("_sheet_uuid", labels[1])
        root_labels = [{"name": "IN", "type": "hierarchical_label"},
                       {"name": "P", "type": "hierarchical_label", "_sheet_uuid": "u9"}]
        namespace_hierarchical_labels(root_labels, "")
        self.assertEqual([l["name"] for l in root_labels], ["IN", "/u9/P"])
        no_uuid = [{"name": "Q", "type": "hierarchical_label", "_sheet_uuid": ""}]
        namespace_hierarchical_labels(no_uuid, "/u1")
        self.assertEqual(no_uuid[0]["name"], "/u1/Q")
        self.assertTrue(no_uuid[0]["_is_sheet_pin"])
        self.assertNotIn("_sheet_uuid", no_uuid[0])


if __name__ == "__main__":
    unittest.main()
