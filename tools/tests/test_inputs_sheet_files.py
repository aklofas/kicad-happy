"""The schematic analyzer's `inputs` block names every sheet file of a multi-sheet design: the file
as given first, then the others once each in parse order, with a SHA-256 for each."""
import hashlib, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import analyze_schematic  # noqa: E402
from analysis_cache import load_manifest  # noqa: E402
from tools.tests import test_legacy_hierarchy as legacy  # noqa: E402
from tools.tests.test_sheet_order import nested_project, project  # noqa: E402
from tools.tests.test_top_level_sheets_kicad10 import NIL, pro, resistor, sch, sheet, u  # noqa: E402

UNCHANGED = "Design files are unchanged"
CANNOT_TELL = "Cannot tell whether the design changed"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)

    def write(self, files, folder=""):
        for name, text in files.items():
            path = os.path.join(self.tmp, folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    def cli(self, script, *args, cwd=None):
        r = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *args],
                           cwd=cwd or self.tmp, capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, CLAUDECODE="1", PYTHONDONTWRITEBYTECODE="1",
                                    PYTHONIOENCODING="utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def document(self, *args, cwd=None):
        return json.loads(self.cli("analyze_schematic.py", *args, cwd=cwd).stdout)

    def check(self, given, expected, *args, cwd=None):
        """source_files is *expected* (paths below the temporary folder), each with its hash."""
        doc = self.document(given, *args, cwd=cwd)
        expected = [os.path.join(self.tmp, p) for p in expected]
        inputs = doc["inputs"]
        self.assertEqual(inputs["source_files"], expected)
        self.assertEqual(inputs["source_hashes"], {p: sha(p) for p in expected})
        self.assertEqual(inputs["run_id"], doc["capability_mode_ref"]["run_id"])
        return doc


class SheetFilesListed(Case):
    def test_two_sheet_project_lists_both(self):
        files = {"p.kicad_sch": sch(u(1), sheet(u(2), "child.kicad_sch", 100)),
                 "child.kicad_sch": sch(u(3), "")}
        self.write(files)
        self.check(os.path.join(self.tmp, "p.kicad_sch"), ["p.kicad_sch", "child.kicad_sch"])

    def test_single_sheet_lists_the_file_alone(self):
        self.write({"p.kicad_sch": sch(u(1), "")})
        self.check("p.kicad_sch", ["p.kicad_sch"])

    def test_sheets_are_in_parse_order(self):
        self.write(nested_project())
        doc = self.check("p.kicad_sch", ["p.kicad_sch", "video.kicad_sch", "amp.kicad_sch",
                                         "inner.kicad_sch"])
        self.assertEqual(doc["inputs"]["source_files"], doc["sheets"])

    def test_sheets_in_other_folders(self):
        # The analyzer makes the path it is given absolute, so the sheet paths are too.
        body = sheet(u(2), "sub/child.kicad_sch", 100) + sheet(u(3), "../lib/shared.kicad_sch", 150)
        self.write({"p.kicad_sch": sch(u(1), body),
                    os.path.join("sub", "child.kicad_sch"): sch(u(4), "")}, "proj")
        self.write({"shared.kicad_sch": sch(u(5), "")}, "lib")
        root = os.path.join("proj", "p.kicad_sch")
        expected = [root, os.path.join("proj", "sub", "child.kicad_sch"),
                    os.path.join("lib", "shared.kicad_sch")]
        self.check(os.path.join(self.tmp, root), expected)
        self.check(root, expected)
        self.check("p.kicad_sch", expected, cwd=os.path.join(self.tmp, "proj"))

    def test_sheet_used_twice_is_listed_once(self):
        body = sheet(u(2), "child.kicad_sch", 100) + sheet(u(3), "child.kicad_sch", 150)
        self.write({"p.kicad_sch": sch(u(1), body), "child.kicad_sch": sch(u(4), "")})
        doc = self.check("p.kicad_sch", ["p.kicad_sch", "child.kicad_sch"])
        self.assertEqual(len(doc["sheets"]), 3)

    def test_missing_sheet_file_is_not_listed(self):
        body = sheet(u(2), "gone.kicad_sch", 100) + sheet(u(3), "child.kicad_sch", 150)
        self.write({"p.kicad_sch": sch(u(1), body), "child.kicad_sch": sch(u(4), "")})
        self.check("p.kicad_sch", ["p.kicad_sch", "child.kicad_sch"])

    def test_redirected_sub_sheet_comes_first_then_its_root(self):
        self.write(dict(project(), **{"p.kicad_pro": "{}"}))
        self.check("video.kicad_sch", ["video.kicad_sch", "p.kicad_sch", "amp.kicad_sch"])

    def test_other_top_level_sheets_are_listed(self):
        self.write({"p.kicad_pro": pro("p", [("p.kicad_sch", "p", NIL),
                                             ("second.kicad_sch", "second", u(9))]),
                    "p.kicad_sch": sch(u(1), ""), "second.kicad_sch": sch(u(2), "")})
        self.check("p.kicad_sch", ["p.kicad_sch", "second.kicad_sch"])

    def test_legacy_sheets(self):
        def page(body):
            return legacy.HEAD + body + "$EndSCHEMATC\n"
        self.write({"p.sch": page(legacy.sheet("5D000001", "a", "child.sch")
                                  + legacy.sheet("5D000002", "b", "child.sch")
                                  + legacy.sheet("5D000003", "c", "gone.sch")),
                    "child.sch": page(legacy.CHILD_R2)})
        self.check("p.sch", ["p.sch", "child.sch"])

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_folder_named_through_a_link_keeps_that_name(self):
        self.write({"p.kicad_sch": sch(u(1), sheet(u(2), "child.kicad_sch", 100)),
                    "child.kicad_sch": sch(u(3), "")}, "real")
        os.symlink(os.path.join(self.tmp, "real"), os.path.join(self.tmp, "link"))
        self.check(os.path.join("link", "p.kicad_sch"),
                   [os.path.join("link", "p.kicad_sch"), os.path.join("link", "child.kicad_sch")])

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_sheet_beside_the_target_of_a_linked_file_is_named_there(self):
        self.write({"p.kicad_sch": sch(u(1), sheet(u(2), "child.kicad_sch", 100)),
                    "child.kicad_sch": sch(u(3), "")}, "real")
        self.write({"child.kicad_sch": sch(u(4), "")}, "links")  # not the file that is read
        link = os.path.join("links", "p.kicad_sch")
        os.symlink(os.path.join(self.tmp, "real", "p.kicad_sch"), os.path.join(self.tmp, link))
        self.check(link, [link, os.path.join("real", "child.kicad_sch")])

    @unittest.skipUnless(os.name == "nt", "only Windows has drives")
    def test_sheet_on_another_drive(self):
        given = "C:\\proj\\p.kicad_sch"
        other = "Q:\\lib\\child.kicad_sch"
        self.assertEqual(analyze_schematic._other_sheet_files(given, {"sheets": [given, other]}),
                         [os.path.realpath(other)])

    @unittest.skipUnless(os.name == "nt", "only Windows ignores case and takes both separators")
    def test_case_and_separator_do_not_repeat_a_file(self):
        self.write({"p.kicad_sch": "", "child.kicad_sch": ""})
        given = os.path.join(self.tmp, "p.kicad_sch")
        child = os.path.join(self.tmp, "child.kicad_sch")
        sheets = [given.upper(), child, child.upper(), child.replace("\\", "/")]
        self.assertEqual(analyze_schematic._other_sheet_files(given, {"sheets": sheets}), [child])


class DiffStatesTheCause(Case):
    """What diff_analysis says about two real outputs of one project when the output differs.
    An old output is the same document with the hash of the given file only."""

    def output(self, name, value="1k", old=False):
        """Analyze the project now; R1 reads *value*, whatever the sheet says."""
        doc = self.document(name)
        next(c for c in doc["components"] if c["reference"] == "R1")["value"] = value
        if old:
            inputs = doc["inputs"]
            inputs["source_files"] = inputs["source_files"][:1]
            inputs["source_hashes"] = {p: inputs["source_hashes"][p] for p in inputs["source_files"]}
        return doc

    def append_blank_line(self, name):
        with open(os.path.join(self.tmp, name), "a", encoding="utf-8", newline="\n") as f:
            f.write("\n")

    def assert_says(self, note, base, head):
        """*note* is the one note given (None: no note), in the text report and, with JSON
        output, on stderr only."""
        self.write({"base.json": json.dumps(base), "head.json": json.dumps(head)})
        text = self.cli("diff_analysis.py", "base.json", "head.json", "--text").stdout
        r = self.cli("diff_analysis.py", "base.json", "head.json")
        for channel in (text, r.stderr):
            self.assertEqual([n for n in (UNCHANGED, CANNOT_TELL) if n in channel],
                             [note] if note else [])
        self.assertEqual("analyzer change only" in text, note == UNCHANGED)
        self.assertNotIn("Cannot tell", r.stdout)
        return text

    def pair(self, old_base, old_head, edit=None):
        self.write(project())
        base = self.output("p.kicad_sch", old=old_base)
        if edit:
            self.append_blank_line(edit)
        return base, self.output("p.kicad_sch", value="2k", old=old_head)

    def test_old_and_new_unchanged(self):
        self.assert_says(CANNOT_TELL, *self.pair(True, False))
        self.assert_says(CANNOT_TELL, *reversed(self.pair(True, False)))

    def test_old_and_new_sub_sheet_edited(self):
        self.assert_says(CANNOT_TELL, *self.pair(True, False, "amp.kicad_sch"))

    def test_old_and_old_sub_sheet_edited(self):
        self.assert_says(CANNOT_TELL, *self.pair(True, True, "amp.kicad_sch"))

    def test_new_and_new_sub_sheet_edited(self):
        self.assert_says(None, *self.pair(False, False, "amp.kicad_sch"))

    def test_new_and_new_unchanged(self):
        self.assert_says(UNCHANGED, *self.pair(False, False))

    def test_old_and_new_root_edited(self):
        self.assert_says(None, *self.pair(True, False, "p.kicad_sch"))

    def test_other_config_is_a_change(self):
        base, head = self.pair(True, False)
        head["inputs"]["config_hash"] = "c2"
        self.assert_says(None, base, head)

    def test_equal_output_gets_no_note(self):
        self.write(project())
        text = self.assert_says(None, self.output("p.kicad_sch", old=True), self.output("p.kicad_sch"))
        self.assertIn("No changes detected.", text)

    def test_legacy_old_and_new(self):
        self.write({"p.sch": legacy.HEAD + legacy.sheet("5D000001", "a", "child.sch") + "$EndSCHEMATC\n",
                    "child.sch": legacy.HEAD + legacy.CHILD_R2.replace("R2", "R1") + "$EndSCHEMATC\n"})
        self.assert_says(CANNOT_TELL, self.output("p.sch", old=True), self.output("p.sch", value="2k"))

    def test_one_sheet_file_is_known_whole(self):
        body = resistor(u(7), "R1", 50, [(f"/{u(1)}", "R1")])
        for files, name in (({"p.kicad_sch": sch(u(1), body)}, "p.kicad_sch"),
                            ({"p.sch": legacy.HEAD + legacy.CHILD_R2.replace("R2", "R1")
                              + "$EndSCHEMATC\n"}, "p.sch")):
            with self.subTest(name=name):
                self.write(files)
                self.assert_says(UNCHANGED, self.output(name, old=True), self.output(name, value="2k"))

    def test_sheet_used_twice_counts_once(self):
        body = (resistor(u(7), "R1", 50, [(f"/{u(1)}", "R1")]) + sheet(u(2), "child.kicad_sch", 100)
                + sheet(u(3), "child.kicad_sch", 150))
        self.write({"p.kicad_sch": sch(u(1), body), "child.kicad_sch": sch(u(4), "")})
        base = self.output("p.kicad_sch")
        self.assertGreater(len(base["sheets"]), len(base["inputs"]["source_files"]))
        self.assert_says(UNCHANGED, base, self.output("p.kicad_sch", value="2k"))


class SubSheetEdit(Case):
    def edit(self, name, old, new):
        path = os.path.join(self.tmp, name)
        text = Path(path).read_text(encoding="utf-8")
        self.assertIn(old, text)
        Path(path).write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def test_diff_analysis_sees_a_changed_design(self):
        self.write(project())
        for out in ("base.json", "same.json"):
            self.cli("analyze_schematic.py", "p.kicad_sch", "-o", out)
        # The rerun reads the same files; a changed value alone would be the analyzer's doing.
        doc = json.loads(Path(self.tmp, "same.json").read_text(encoding="utf-8"))
        next(c for c in doc["components"] if c["reference"] == "R1")["value"] = "2k"
        Path(self.tmp, "same.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertIn(UNCHANGED, self.cli("diff_analysis.py", "base.json", "same.json", "--text").stdout)

        self.edit("amp.kicad_sch", '"Value" "1k"', '"Value" "2k"')
        self.cli("analyze_schematic.py", "p.kicad_sch", "-o", "head.json")
        text = self.cli("diff_analysis.py", "base.json", "head.json", "--text").stdout
        self.assertIn("R1: value 1k", text)
        self.assertNotIn(UNCHANGED, text)

    def test_cached_run_records_the_sheets_and_drops_results_built_before_an_edit(self):
        self.write(project())
        args = ("p.kicad_sch", "--analysis-dir", "analysis")
        self.cli("analyze_schematic.py", *args)
        adir = os.path.join(self.tmp, "analysis")
        run_id = load_manifest(adir)["current"]
        self.assertEqual(load_manifest(adir)["runs"][run_id]["source_hashes"],
                         {n: "sha256:" + sha(os.path.join(self.tmp, n)) for n in project()})
        emc = os.path.join(adir, run_id, "emc.json")
        upstream = {"schematic": {"sha256": sha(os.path.join(adir, run_id, "schematic.json"))}}
        Path(emc).write_text(json.dumps({"inputs": {"upstream_artifacts": upstream}}), encoding="utf-8")

        self.cli("analyze_schematic.py", *args)
        self.assertTrue(os.path.exists(emc))
        self.edit("amp.kicad_sch", '"Value" "1k"', '"Value"  "1k"')  # the analysis reads the same
        self.assertIn("emc.json dropped", self.cli("analyze_schematic.py", *args).stderr)
        self.assertFalse(os.path.exists(emc))

    def test_sheet_with_the_roots_file_name_leaves_the_roots_hash(self):
        self.write({"p.kicad_sch": sch(u(1), sheet(u(2), "sub/p.kicad_sch", 100)),
                    os.path.join("sub", "p.kicad_sch"): sch(u(3), "")})
        self.check("p.kicad_sch", ["p.kicad_sch", os.path.join("sub", "p.kicad_sch")])
        self.cli("analyze_schematic.py", "p.kicad_sch", "--analysis-dir", "analysis")
        manifest = load_manifest(os.path.join(self.tmp, "analysis"))
        self.assertEqual(manifest["runs"][manifest["current"]]["source_hashes"],
                         {"p.kicad_sch": "sha256:" + sha(os.path.join(self.tmp, "p.kicad_sch"))})


if __name__ == "__main__":
    unittest.main()
