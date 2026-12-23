"""Which .kicad_sch file is a sub-sheet, and which root it is analysed from: a sheet belongs to
the design whose sheet blocks reach it, and a file with a project and no sheets of its own is a
root."""
import json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.project import discover_root_schematic  # noqa: E402
from schematic.pipeline import analyze_schematic  # noqa: E402

LIB = ('(lib_symbols'
       ' (symbol "Device:R" (pin_numbers hide) (in_bom yes) (on_board yes)'
       ' (property "Reference" "R" (at 0 0 0)) (property "Value" "R" (at 0 0 0))'
       ' (symbol "R_1_1" (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))'
       ' (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))))'
       ' (symbol "power:VBUS" (power) (in_bom yes) (on_board yes)'
       ' (property "Reference" "#PWR" (at 0 0 0)) (property "Value" "VBUS" (at 0 0 0))'
       ' (symbol "VBUS_1_1" (pin power_in line (at 0 0 90) (length 0) hide'
       ' (name "VBUS") (number "1")))))')


def symbol(lib, ref, value, x, y):
    return (f'(symbol (lib_id "{lib}") (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (property "Reference" "{ref}" (at 0 0 0)) (property "Value" "{value}" (at 0 0 0)))')


def sch(ref, sheets=(), extra=""):
    """A schematic with resistor *ref*, a VBUS power symbol on its pin 1, and a sheet block per
    file name in *sheets*."""
    blocks = " ".join(f'(sheet (at {50 + 30 * i} 80) (size 20 10)'
                      f' (uuid "00000000-0000-4000-8000-{i:012d}")'
                      f' (property "Sheetname" "s{i}" (at 0 0 0))'
                      f' (property "Sheetfile" "{name}" (at 0 0 0)))'
                      for i, name in enumerate(sheets))
    return (f'(kicad_sch (version 20211123) (generator eeschema) (paper "A4") {LIB}'
            f' {symbol("Device:R", ref, "1k", 50, 50)}'
            f' {symbol("power:VBUS", "#PWR0" + ref[1:], "VBUS", 50, 46.19)}'
            f' {blocks} {extra})\n')


SYMBOL_INSTANCES = '(symbol_instances)'
GLOBAL_LABEL = '(global_label "SIG" (shape input) (at 50 53.81 0))'
HIER_LABEL = '(hierarchical_label "SIG" (shape input) (at 50 53.81 0))'
PRO = "{}"


def declaring(*names):
    return json.dumps({"schematic": {"top_level_sheets": [
        {"filename": n, "name": n, "uuid": ""} for n in names]}})


class SubSheetRootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def write(self, files):
        for rel, text in files.items():
            path = os.path.join(self.tmp, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def run_on(self, name, **kwargs):
        with redirect_stderr(StringIO()):
            return analyze_schematic(os.path.join(self.tmp, name), **kwargs)

    def assert_analysed_from(self, result, name, root):
        self.assertEqual(result.get("_redirected_from"), name)
        self.assertEqual(os.path.basename(result["sheets"][0]), root)
        self.assertNotIn("hierarchy_warning", result)
        self.assertNotIn("_stale_file_warning", result)

    def assert_partial(self, result, name, root):
        """Redirected to a root that looks like a sub-sheet itself."""
        self.assertEqual(result["_redirected_from"], name)
        self.assertIn(f"read from {root}, which looks like a sheet of a larger design",
                      result["hierarchy_warning"])
        self.assertNotIn("--no-hierarchy", result["hierarchy_warning"])

    def assert_read_alone(self, result, ref, warned):
        self.assertNotIn("_redirected_from", result)
        self.assertNotIn("_stale_file_warning", result)
        self.assertEqual([c["reference"] for c in result["components"]], [ref])
        self.assertEqual("hierarchy_warning" in result, warned)

    def assert_sub_sheet(self, name, root):
        """Redirected by default; under --no-hierarchy warned about, with no PWR_FLAG warning
        on the rail that leaves the sheet."""
        self.assert_analysed_from(self.run_on(name), name, root)
        alone = self.run_on(name, no_hierarchy=True)
        self.assertIn("--no-hierarchy", alone["hierarchy_warning"])
        self.assertEqual(alone["pwr_flag_warnings"], [])

    def assert_root(self, name, ref):
        for no_hierarchy in (False, True):
            with self.subTest(no_hierarchy=no_hierarchy):
                result = self.run_on(name, no_hierarchy=no_hierarchy)
                self.assert_read_alone(result, ref, warned=False)
                self.assertEqual([w["net"] for w in result["pwr_flag_warnings"]], ["VBUS"])

    # A sibling names the file

    def test_a_kicad6_sheet_saved_on_its_own_is_a_sub_sheet(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R2", extra=SYMBOL_INSTANCES)})
        self.assert_sub_sheet("leaf.kicad_sch", "p.kicad_sch")

    def test_a_leaf_with_only_global_labels_is_a_sub_sheet(self):
        self.write({"top.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R2", extra=GLOBAL_LABEL)})
        self.assert_sub_sheet("leaf.kicad_sch", "top.kicad_sch")

    def test_a_file_with_its_own_project_is_a_root(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "leaf.kicad_pro": PRO, "leaf.kicad_sch": sch("R2")})
        self.assert_root("leaf.kicad_sch", "R2")

    def test_a_declared_top_level_sheet_is_a_root(self):
        self.write({"p.kicad_pro": declaring("main.kicad_sch"),
                    "main.kicad_sch": sch("R1"),
                    "old.kicad_sch": sch("R2", ["main.kicad_sch"])})
        self.assert_root("main.kicad_sch", "R1")

    # The root is the one whose sheet tree reaches the file

    def test_an_unreferenced_sheet_beside_a_project_is_read_alone(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R2"),
                    "stale.kicad_sch": sch("R3", extra=HIER_LABEL)})
        self.assert_read_alone(self.run_on("stale.kicad_sch"), "R3", warned=True)

    def test_a_flat_schematic_is_warned_about_only_beside_a_project(self):
        self.write({"flat.kicad_sch": sch("R3", extra=GLOBAL_LABEL)})
        self.assert_root("flat.kicad_sch", "R3")
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1")})
        self.assert_read_alone(self.run_on("flat.kicad_sch"), "R3", warned=True)

    def test_the_warning_claims_no_labels_the_file_does_not_have(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1"), "flat.kicad_sch": sch("R3")})
        warning = self.run_on("flat.kicad_sch")["hierarchy_warning"]
        self.assertNotIn("hierarchical labels", warning)
        self.assertIn("--project-root", warning)

    def test_project_root_still_redirects_and_reports_a_stale_file(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1"), "stale.kicad_sch": sch("R3")})
        result = self.run_on("stale.kicad_sch",
                             project_root=os.path.join(self.tmp, "p.kicad_sch"))
        self.assertEqual(result["_redirected_from"], "stale.kicad_sch")
        self.assertEqual([c["reference"] for c in result["components"]], ["R1"])
        self.assertIn("stale.kicad_sch is not referenced", result["_stale_file_warning"])

    def test_the_climb_reaches_the_sheet_no_sibling_names(self):
        self.write({"top.kicad_sch": sch("R1", ["mid.kicad_sch"]),
                    "mid.kicad_sch": sch("R2", ["low.kicad_sch"]),
                    "low.kicad_sch": sch("R3", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R4")})
        for name in ("leaf.kicad_sch", "low.kicad_sch", "mid.kicad_sch"):
            with self.subTest(name=name):
                self.assert_sub_sheet(name, "top.kicad_sch")

    def test_of_two_roots_that_use_a_sheet_the_first_by_name_is_taken(self):
        self.write({"b.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "a.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        listdir = os.listdir
        with mock.patch("os.listdir", lambda p: sorted(listdir(p), reverse=True)):
            self.assert_sub_sheet("leaf.kicad_sch", "a.kicad_sch")

    def test_a_root_comes_before_its_copy(self):
        self.write({"main-old.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "main.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        self.assert_sub_sheet("leaf.kicad_sch", "main.kicad_sch")

    def test_an_open_top_sheet_is_warned_about(self):
        self.write({"module.kicad_sch": sch("R1", ["leaf.kicad_sch"], extra=HIER_LABEL),
                    "leaf.kicad_sch": sch("R2")})
        result = self.run_on("leaf.kicad_sch")
        self.assertEqual(result["_redirected_from"], "leaf.kicad_sch")
        self.assertIn("read from module.kicad_sch", result["hierarchy_warning"])
        self.assertNotIn("--no-hierarchy", result["hierarchy_warning"])

    def test_a_project_root_with_hierarchical_labels_is_not_warned_about(self):
        self.write({"board.kicad_pro": PRO,
                    "board.kicad_sch": sch("R1", ["leaf.kicad_sch"], extra=HIER_LABEL),
                    "leaf.kicad_sch": sch("R2")})
        self.assert_analysed_from(self.run_on("leaf.kicad_sch"), "leaf.kicad_sch",
                                  "board.kicad_sch")

    def test_a_top_sheet_without_ports_is_not_warned_about(self):
        self.write({"top.kicad_sch": sch("R1", ["leaf.kicad_sch"], extra=GLOBAL_LABEL),
                    "leaf.kicad_sch": sch("R2", extra=HIER_LABEL)})
        self.assert_analysed_from(self.run_on("leaf.kicad_sch"), "leaf.kicad_sch",
                                  "top.kicad_sch")

    def test_an_autosave_copy_is_not_the_root(self):
        self.write({"main.kicad_sch": sch("R1", ["leaf.kicad_sch"]),
                    "_autosave-main.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        self.assert_sub_sheet("leaf.kicad_sch", "main.kicad_sch")

    def test_a_file_only_an_autosave_copy_names_is_not_a_sub_sheet_by_that(self):
        self.write({"_autosave-main.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        self.assert_root("leaf.kicad_sch", "R3")

    def found_root(self, *parts):
        found = discover_root_schematic(os.path.join(self.tmp, *parts))
        return os.path.relpath(found, self.tmp).replace(os.sep, "/")

    def test_a_project_one_folder_up_wins_over_the_sibling_that_names_the_sheet(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["sub/mid.kicad_sch"]),
                    "sub/mid.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "sub/leaf.kicad_sch": sch("R3")})
        self.assertEqual(self.found_root("sub", "leaf.kicad_sch"), "p.kicad_sch")
        result = self.run_on(os.path.join("sub", "leaf.kicad_sch"))
        self.assert_analysed_from(result, "leaf.kicad_sch", "p.kicad_sch")
        self.assertEqual(sorted(c["reference"] for c in result["components"]
                                if c["type"] != "power_symbol"), ["R1", "R2", "R3"])

    def test_a_leftover_sibling_the_project_does_not_use_is_not_the_root(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["sub/leaf.kicad_sch"]),
                    "sub/leftover.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "sub/leaf.kicad_sch": sch("R3")})
        self.assertEqual(self.found_root("sub", "leaf.kicad_sch"), "p.kicad_sch")

    def test_a_project_one_folder_up_that_does_not_reach_the_sheet_is_passed_over(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1"),
                    "sub/mid.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "sub/leaf.kicad_sch": sch("R3")})
        self.assertEqual(self.found_root("sub", "leaf.kicad_sch"), "sub/mid.kicad_sch")

    def test_a_project_in_the_sheets_own_folder_wins_over_one_above(self):
        self.write({"p.kicad_pro": PRO, "p.kicad_sch": sch("R1", ["sub/leaf.kicad_sch"]),
                    "sub/q.kicad_pro": PRO, "sub/q.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "sub/leaf.kicad_sch": sch("R3")})
        self.assertEqual(self.found_root("sub", "leaf.kicad_sch"), "sub/q.kicad_sch")

    def test_of_two_projects_that_reach_a_sheet_the_first_by_name_is_taken(self):
        listdir = os.listdir
        for folder in ("", "sub/"):
            self.write({f"{name}.kicad_{ext}": text for name in ("b", "a", "c")
                        for ext, text in (("pro", PRO),
                                          ("sch", sch("R1", [folder + "leaf.kicad_sch"])))})
            self.write({folder + "leaf.kicad_sch": sch("R3")})
            for backwards in (False, True):
                with self.subTest(folder=folder, backwards=backwards), mock.patch(
                        "os.listdir", lambda p: sorted(listdir(p), reverse=backwards)):
                    self.assertEqual(self.found_root(*(folder + "leaf.kicad_sch").split("/")),
                                     "a.kicad_sch")

    def test_a_project_comes_before_its_copies(self):
        for folder in ("", "sub/"):
            self.write({f"{name}.kicad_{ext}": text for name in ("p-backup", "p copy", "p")
                        for ext, text in (("pro", PRO),
                                          ("sch", sch("R1", [folder + "leaf.kicad_sch"])))})
            self.write({folder + "leaf.kicad_sch": sch("R3")})
            with self.subTest(folder=folder):
                self.assertEqual(self.found_root(*(folder + "leaf.kicad_sch").split("/")),
                                 "p.kicad_sch")

    def test_a_used_sheet_with_a_project_and_sheets_of_its_own_is_a_sub_sheet(self):
        self.write({"top.kicad_sch": sch("R1", ["board.kicad_sch"]),
                    "board.kicad_pro": PRO,
                    "board.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        self.assert_sub_sheet("board.kicad_sch", "top.kicad_sch")
        self.assert_partial(self.run_on("leaf.kicad_sch"), "leaf.kicad_sch", "board.kicad_sch")

    def test_a_given_root_that_is_a_sub_sheet_is_warned_about(self):
        self.write({"top.kicad_sch": sch("R1", ["mid.kicad_sch"]),
                    "mid.kicad_sch": sch("R2", ["leaf.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3"),
                    # beside a project that does not use it, and used by no schematic
                    "other/p.kicad_pro": PRO, "other/p.kicad_sch": sch("R4"),
                    "other/lone.kicad_sch": sch("R5")})
        for given in ("mid.kicad_sch", "other/lone.kicad_sch"):
            with self.subTest(given=given):
                path = os.path.join(self.tmp, *given.split("/"))
                self.assert_partial(self.run_on("leaf.kicad_sch", project_root=path),
                                    "leaf.kicad_sch", os.path.basename(path))

    def test_a_reference_cycle_ends(self):
        self.write({"a.kicad_sch": sch("R1", ["b.kicad_sch", "leaf.kicad_sch"]),
                    "b.kicad_sch": sch("R2", ["a.kicad_sch"]),
                    "leaf.kicad_sch": sch("R3")})
        for name, root in (("leaf", "b"), ("a", "b"), ("b", "a")):
            with self.subTest(name=name):
                found = discover_root_schematic(os.path.join(self.tmp, name + ".kicad_sch"))
                self.assertEqual(os.path.basename(found), root + ".kicad_sch")
        self.assert_partial(self.run_on("leaf.kicad_sch"), "leaf.kicad_sch", "b.kicad_sch")


if __name__ == "__main__":
    unittest.main()
