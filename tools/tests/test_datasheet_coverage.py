"""Datasheet coverage (DS-001/DS-002/DS-003) counts the PDF files in the
project's datasheets folder: JSON beside them (extractions, a sync index)
and a second link to the same PDF are not more datasheets."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.audits import audit_datasheet_coverage  # noqa: E402


def _part(ref, value, mpn=""):
    return {"reference": ref, "value": value, "footprint": "R_0603",
            "type": "resistor", "in_bom": True, "dnp": False, "mpn": mpn}


def _write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


class DatasheetCoverageCountsPdfs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Nested so the parent/grandparent search stays inside the temp tree.
        self.proj = Path(tmp.name) / "repo" / "board"
        self.ds = self.proj / "datasheets"
        self.ds.mkdir(parents=True)

    def _rules(self, parts):
        return [(f["rule_id"], f["datasheet_file_count"])
                for f in audit_datasheet_coverage(parts, str(self.proj))]

    def _json_only(self):
        _write(self.ds / "index.json", '{"parts": {}}')
        _write(self.ds / "extracted" / "a.json", "{}")

    def test_json_only_folder_without_mpns_is_no_coverage(self):
        self._json_only()
        self.assertEqual(self._rules([_part("R1", "10k"), _part("R2", "1k")]),
                         [("DS-001", 0)])

    def test_json_only_folder_with_mpns_asks_for_sync(self):
        self._json_only()
        parts = [_part("R1", "10k", "RC0603-10K"), _part("R2", "1k")]
        self.assertEqual(self._rules(parts), [("DS-002", 0)])

    def test_pdf_and_a_link_to_it_count_once(self):
        _write(self.ds / "a.pdf")
        _write(self.ds / "a.json", "{}")
        _write(self.ds / "extracted" / "b.pdf")
        try:
            os.symlink(self.ds / "a.pdf", self.ds / "a-copy.pdf")
            os.symlink(self.ds / "missing.pdf", self.ds / "dangling.pdf")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        parts = [_part("R1", "10k", "RC0603-10K"), _part("R2", "1k")]
        self.assertEqual(self._rules(parts), [("DS-003", 1)])

    def _findings(self, parts):
        return audit_datasheet_coverage(parts, str(self.proj))

    def test_folder_without_pdf_is_named(self):
        self._json_only()
        f = self._findings([_part("R1", "10k"), _part("R2", "1k")])[0]
        self.assertEqual(f["rule_id"], "DS-001")
        self.assertTrue(f["summary"].startswith(
            "Datasheets directory ./datasheets holds no PDF"), f["summary"])
        self.assertEqual(f["datasheets_dir"], str(self.ds))
        self.assertEqual(f["datasheet_file_count"], 0)

    def test_folder_without_pdf_is_named_when_parts_have_mpns(self):
        self._json_only()
        parts = [_part("R1", "10k", "RC0603-10K"), _part("R2", "1k")]
        f = self._findings(parts)[0]
        self.assertEqual(f["rule_id"], "DS-002")
        self.assertTrue(f["summary"].startswith(
            "Datasheets directory ./datasheets holds no PDF (1/2"),
            f["summary"])
        self.assertEqual(f["datasheets_dir"], str(self.ds))

    def test_no_folder_keeps_the_absent_wording(self):
        self.ds.rmdir()
        f = self._findings([_part("R1", "10k")])[0]
        self.assertEqual(f["rule_id"], "DS-001")
        self.assertTrue(f["summary"].startswith(
            "No datasheets directory found and no BOM parts"))
        self.assertIsNone(f["datasheets_dir"])
        f = self._findings([_part("R1", "10k", "X1")])[0]
        self.assertEqual(f["rule_id"], "DS-002")
        self.assertTrue(f["summary"].startswith(
            "No datasheets directory found (1/1"))
        self.assertIsNone(f["datasheets_dir"])

    def test_empty_folder_does_not_hide_a_populated_one(self):
        _write(self.proj / "docs" / "datasheets" / "a.pdf")
        for parts in ([_part("R1", "10k", "RC0603-10K")],
                      [_part("R1", "10k"), _part("R2", "1k")]):
            rules = [f["rule_id"] for f in self._findings(parts)]
            self.assertNotIn("DS-001", rules)
            self.assertNotIn("DS-002", rules)
        f = self._findings([_part("R1", "10k")])[0]
        self.assertEqual(f["rule_id"], "DS-003")
        self.assertEqual(f["datasheets_dir"],
                         str(self.proj / "docs" / "datasheets"))

    def test_populated_folder_is_the_one_counted(self):
        _write(self.proj.parent / "datasheets" / "b.pdf")
        _write(self.proj.parent / "datasheets" / "c.pdf")
        parts = [_part("R%d" % i, "v%d" % i) for i in range(5)]
        f = self._findings(parts)[0]
        self.assertEqual(f["rule_id"], "DS-003")
        self.assertEqual(f["datasheet_file_count"], 2)
        self.assertEqual(f["datasheets_dir"],
                         str(self.proj.parent / "datasheets"))

    def test_nearest_populated_folder_wins(self):
        _write(self.ds / "a.pdf")
        _write(self.proj.parent / "datasheets" / "b.pdf")
        _write(self.proj.parent / "datasheets" / "c.pdf")
        parts = [_part("R%d" % i, "v%d" % i) for i in range(5)]
        f = self._findings(parts)[0]
        self.assertEqual(f["datasheet_file_count"], 1)
        self.assertEqual(f["datasheets_dir"], str(self.ds))

    def test_parent_folder_without_pdf_is_named_relative(self):
        self.ds.rmdir()
        (self.proj.parent / "datasheets").mkdir()
        f = self._findings([_part("R1", "10k")])[0]
        self.assertIn("directory ../datasheets holds no PDF", f["summary"])
        self.assertEqual(f["datasheets_dir"],
                         str(self.proj.parent / "datasheets"))

    def test_first_of_several_empty_folders_is_named(self):
        (self.proj.parent / "datasheets").mkdir()
        f = self._findings([_part("R1", "10k")])[0]
        self.assertIn("directory ./datasheets holds no PDF", f["summary"])

    def test_folder_text_uses_forward_slashes(self):
        real = os.path.relpath

        def win_relpath(path, start=os.curdir):
            return real(path, start).replace("/", "\\")

        with mock.patch("os.path.relpath", win_relpath):
            f = self._findings([_part("R1", "10k")])[0]
            self.assertIn("directory ./datasheets holds no PDF", f["summary"])
            self.ds.rmdir()
            (self.proj.parent / "datasheets").mkdir()
            f = self._findings([_part("R1", "10k")])[0]
            self.assertIn("directory ../datasheets holds no PDF", f["summary"])

    def test_folder_text_uses_the_spelling_on_disk(self):
        # A case-insensitive filesystem (macOS, Windows) finds "datasheets" for "Datasheets/"
        real = os.path.isdir

        def isdir_any_case(path):
            parent, name = os.path.split(os.path.normpath(path))
            try:
                entries = os.listdir(parent)
            except OSError:
                return False
            match = next((e for e in entries if e.lower() == name.lower()), None)
            return match is not None and real(os.path.join(parent, match))

        self.ds.rmdir()
        (self.proj / "Datasheets").mkdir()
        with mock.patch("os.path.isdir", isdir_any_case):
            f = self._findings([_part("R1", "10k")])[0]
        self.assertIn("directory ./Datasheets holds no PDF", f["summary"])
        self.assertEqual(f["datasheets_dir"], str(self.proj / "Datasheets"))


class DatasheetFolderNames(unittest.TestCase):
    """Which folders count as the project's datasheets folder, and which one wins."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # <top>/repo/hw/board: the search reaches repo, not top.
        self.top = Path(tmp.name)
        self.repo = self.top / "repo"
        self.hw = self.repo / "hw"
        self.proj = self.hw / "board"
        self.proj.mkdir(parents=True)

    def _finding(self, project=None):
        parts = [_part("R%d" % i, "v%d" % i) for i in range(3)]
        (f,) = audit_datasheet_coverage(parts, str(project or self.proj))
        return f

    def _found(self, folder, count=1, project=None):
        f = self._finding(project)
        self.assertEqual((f["rule_id"], f["datasheets_dir"], f["datasheet_file_count"]),
                         ("DS-003", str(folder), count))

    def _not_found(self, project=None):
        f = self._finding(project)
        self.assertEqual((f["rule_id"], f["datasheets_dir"]), ("DS-001", None))

    def _check(self, folders, check):
        for folder in folders:
            with self.subTest(folder=str(folder.relative_to(self.top))):
                _write(folder / "a.pdf")
                try:
                    check(folder)
                finally:
                    top = folder
                    while top.parent not in (self.proj, self.hw, self.repo, self.top):
                        top = top.parent
                    shutil.rmtree(top)

    def test_spellings_and_prefixes(self):
        names = ("datasheets", "Datasheets", "datasheet", "Datasheet", "DataSheets", "DATASHEETS",
                 "Data Sheets", "data_sheets", "data-sheet", "30_Datasheets", "#Datasheets",
                 "IP2368-datasheets", "30Datasheets", "Component Data Sheets")
        self._check([base / n for base in (self.proj, self.hw, self.repo) for n in names],
                    self._found)

    def test_one_level_under_a_docs_folder(self):
        self._check([base / docs / n for base in (self.proj, self.hw, self.repo)
                     for docs in ("docs", "doc", "document", "Documents", "Documentation")
                     for n in ("datasheets", "Datasheets", "02_datasheets")], self._found)

    def test_other_names_are_not_datasheet_folders(self):
        self._check([self.proj / n for n in (
            "15_lr_p3a_datasheet_design", "datasheet_pdfs", "AddKicadDatasheet", "sheets",
            ".datasheets", "docs/sub/datasheets", "ÉDatasheets", "docs-old/datasheets", "hardware/datasheets")],
            lambda _folder: self._not_found())

    def test_a_file_with_the_name_is_not_a_folder(self):
        _write(self.proj / "30_Datasheets")
        self._not_found()

    def test_the_search_ends_two_folders_up(self):
        for name in ("datasheets", "30_Datasheets"):
            _write(self.top / name / "a.pdf")
        self._not_found()

    def test_the_nearest_folder_wins_and_the_plain_name_in_a_tie(self):
        _write(self.repo / "datasheets" / "a.pdf")
        _write(self.hw / "docs" / "Datasheets" / "a.pdf")
        self._found(self.hw / "docs" / "Datasheets")
        _write(self.proj / "00_Datasheets" / "a.pdf")
        self._found(self.proj / "00_Datasheets")
        _write(self.proj / "Datasheets" / "a.pdf")
        self._found(self.proj / "Datasheets")
        try:
            (self.proj / "datasheets").mkdir()
        except FileExistsError:
            self.skipTest("case-insensitive file system")
        self._found(self.proj / "Datasheets")      # the empty one does not hide it
        _write(self.proj / "datasheets" / "a.pdf")
        self._found(self.proj / "datasheets")

    def test_an_empty_folder_is_named(self):
        (self.proj / "30_Datasheets").mkdir()
        f = self._finding()
        self.assertEqual((f["rule_id"], f["datasheets_dir"]),
                         ("DS-001", str(self.proj / "30_Datasheets")))
        self.assertIn("directory ./30_Datasheets holds no PDF", f["summary"])

    def test_the_folder_of_another_project_is_not_used(self):
        other = self.hw / "charger"
        _write(other / "charger.kicad_pro", "{}")
        _write(other / "datasheets" / "a.pdf")
        self._not_found()

    def test_outside_the_repository_only_the_plain_names_count(self):
        git = self.hw / ".git"
        for make in (git.mkdir, lambda: git.write_text("gitdir: x", encoding="utf-8")):
            make()
            self._check([self.repo / "charger-datasheets", self.repo / "Data Sheets",
                         self.repo / "Documents" / "Datasheets"], lambda _folder: self._not_found())
            self._check([self.repo / "datasheets", self.repo / "Datasheet",
                         self.repo / "docs" / "datasheets", self.hw / "30_Datasheets"], self._found)
            if git.is_dir():
                git.rmdir()

    def test_in_the_home_folder_only_the_plain_names_count(self):
        home = {"HOME": str(self.hw), "USERPROFILE": str(self.hw)}
        # A project below the home folder, and a schematic saved straight into it.
        for project in (self.proj, self.hw):
            with self.subTest(project=project.name), mock.patch.dict(os.environ, home):
                self._check([self.hw / "Documents" / "Datasheets", self.hw / "Work Datasheets",
                             self.repo / "30_Datasheets"],
                            lambda _folder: self._not_found(project))
                self._check([self.hw / "datasheets", self.hw / "docs" / "datasheets"],
                            lambda folder: self._found(folder, project=project))
        with mock.patch.dict(os.environ, home):
            self._check([self.proj / "30_Datasheets"], self._found)

    def test_at_the_root_only_the_plain_names_count(self):
        root = os.path.abspath(os.sep)
        for name, found in (("30_Datasheets", None), ("Datasheets", os.path.join(root, "Datasheets"))):
            for project in (root, os.path.join(root, "proj")):
                with self.subTest(name=name, project=project), \
                        mock.patch("os.listdir", lambda p: ["proj", name] if p == root else []), \
                        mock.patch("os.path.isdir", lambda p: os.path.basename(p) != "extracted"):
                    self.assertEqual(self._finding(project)["datasheets_dir"], found)

    def test_hidden_folders_are_not_counted(self):
        ds = self.proj / "datasheets"
        _write(ds / ".sync-abc123" / "a.pdf")
        _write(ds / "vendor" / ".cache" / "b.pdf")
        f = self._finding()
        self.assertEqual((f["rule_id"], f["datasheet_file_count"]), ("DS-001", 0))
        _write(ds / "a.pdf")
        _write(ds / "vendor" / "b.pdf")
        self._found(ds, count=2)

    def test_a_folder_that_cannot_be_listed(self):
        _write(self.hw / "datasheets" / "a.pdf")
        real = os.listdir

        def listdir(path):
            if Path(path) == self.hw:
                raise PermissionError(path)
            return real(path)

        with mock.patch("os.listdir", listdir):
            self._found(self.hw / "datasheets")
        shutil.rmtree(self.hw / "datasheets")
        with mock.patch("os.listdir", side_effect=PermissionError):
            self._not_found()

    def test_the_root_folder_is_searched_once(self):
        root = os.path.abspath(os.sep)
        with mock.patch("os.listdir", return_value=[]) as listdir:
            self._not_found(root)
        self.assertEqual({c.args[0] for c in listdir.call_args_list}, {root})

    def test_a_pdf_in_the_extracted_folder_counts_when_it_is_the_only_one(self):
        _write(self.proj / "Datasheets" / "extracted" / "a.pdf")
        self._found(self.proj / "Datasheets" / "extracted")


if __name__ == "__main__":
    unittest.main()
