"""The property editor and the datasheet sync address a part by the reference KiCad shows for it:
the one of its instance on a path where the design places the sheet.  Expected names were read
back with kicad-cli 10.0.9."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOM = ROOT / "skills" / "bom" / "scripts"
sys.path.insert(0, str(BOM))
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import edit_properties
import kicad_sexp
import sync_datasheet_urls
from kicad_core import sexp


def part(uuid, ref, value, inline=(), datasheet=""):
    """A placed symbol; *inline* is (path, reference) pairs of its instances."""
    paths = "".join(f' (path "{path}" (reference "{shown}") (unit 1))' for path, shown in inline)
    return (f'\t(symbol (lib_id "Device:{value}") (at 10 10 0) (unit 1)\n\t\t(uuid "{uuid}")\n'
            f'\t\t(property "Reference" "{ref}" (at 0 0 0))\n\t\t(property "Value" "{value}" (at 0 0 0))\n'
            f'\t\t(property "Datasheet" "{datasheet}" (at 0 0 0))\n'
            + (f'\t\t(instances (project "p"{paths}))\n' if paths else "") + '\t)\n')


def sub_sheet(uuid, file):
    return (f'\t(sheet (at 50 50) (size 20 20) (uuid "{uuid}")\n'
            f'\t\t(property "Sheetfile" "{file}" (at 0 0 0))\n\t)\n')


def table(value="", footprint="", **names):
    """A KiCad 6 root's symbol_instances; keys are paths below the root with "_" for "/"."""
    return "\t(symbol_instances\n" + "".join(
        f'\t\t(path "/{path.replace("_", "/")}" (reference "{ref}") (unit 1) (value "{value}") '
        f'(footprint "{footprint}"))\n'
        for path, ref in names.items()) + "\t)\n"


def sch(*body, version=20250114, uuid="r"):
    return f'(kicad_sch (version {version}) (generator "eeschema")\n\t(uuid "{uuid}")\n' + "".join(body) + ')\n'


def written(text, field="MPN"):
    """{uuid of a placed symbol: its *field*} where it has one that is not empty."""
    out = {}
    for sym in sexp.find_all(sexp.parse(text), "symbol"):
        for prop in sexp.find_all(sym, "property"):
            if prop[1] == field and prop[2]:
                out[sexp.get_value(sym, "uuid")] = prop[2]
    return out


class _Case(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = Path(self._td.name).resolve()

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def edit(self, name, *refs, field="MPN"):
        """({uuid: *field* written}, stderr) after the editor gave each of *refs* its own name as
        *field*; the file is put back."""
        path = self.dir / name
        before = path.read_bytes()
        updates = self.write("u.json", json.dumps({ref: {field: ref} for ref in refs}))
        run = subprocess.run([sys.executable, "-B", str(BOM / "edit_properties.py"), str(path), "--updates",
                              str(updates)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        out = written(path.read_text(encoding="utf-8"), field)
        path.write_bytes(before)
        return out, run.stderr

    def sync(self, name, *values, **options):
        """(result, stderr) of a sync with a link for each of *values*."""
        self.write("datasheets/manifest.json", json.dumps({"parts": {
            v: {"status": "ok", "datasheet_url": f"https://e.com/{v}"} for v in values}}))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            result = sync_datasheet_urls.sync_datasheet_urls(str(self.dir / name), **options)
        return result, err.getvalue()


class LeftoverNameTest(_Case):
    """An instance entry on a path where the sheet is not placed names nothing."""

    def test_on_another_part(self):
        self.write("root.kicad_sch", sch(part("tvs", "D3", "TVS", [("/r", "D3")]),
                                         part("led", "D18", "LED", [("/old", "D3"), ("/r", "D18")])))
        self.assertEqual(self.edit("root.kicad_sch", "D3")[0], {"tvs": "D3"})
        self.assertEqual(self.edit("root.kicad_sch", "D18")[0], {"led": "D18"})
        result, err = self.sync("root.kicad_sch", "TVS", "LED")
        self.assertEqual(result["filled"], 2)
        self.assertNotIn("different parts", err)

    def test_on_an_equal_part(self):
        self.write("root.kicad_sch", sch(part("a", "R1", "10k", [("/r", "R1")]),
                                         part("b", "R2", "10k", [("/old", "R1"), ("/r", "R2")])))
        for refs, expected in ((["R1"], {"a": "R1"}), (["R2"], {"b": "R2"}), (["R1", "R2"], {"a": "R1", "b": "R2"})):
            out, err = self.edit("root.kicad_sch", *refs)
            self.assertEqual(out, expected)
            self.assertNotIn("WARNING", err)

    def test_on_a_sub_sheet_with_and_without_its_root(self):
        self.write("sub.kicad_sch", sch(part("tvs", "D3", "TVS", [("/r/s", "D3")]),
                                        part("led", "D18", "LED", [("/old/s", "D3"), ("/r/s", "D18")]),
                                        part("a", "R1", "10k", [("/r/s", "R1")]),
                                        part("b", "R2", "10k", [("/old/s", "R1"), ("/r/s", "R2")]), uuid="c"))
        out, err = self.edit("sub.kicad_sch", "D3", "R1")
        self.assertEqual(out, {"a": "R1", "b": "R1"})
        self.assertIn("different parts under D3", err)
        self.assertIn("earlier annotation", err)
        self.assertEqual(err.count("no root schematic was found for sub.kicad_sch"), 1, err)
        self.write("root.kicad_sch", sch(sub_sheet("s", "sub.kicad_sch")))
        out, err = self.edit("sub.kicad_sch", "D3", "R1")
        self.assertEqual(out, {"tvs": "D3", "a": "R1"})
        self.assertNotIn("WARNING", err)
        self.assertIn(f"References as shown in {self.dir / 'root.kicad_sch'}\n", err)

    def test_name_on_no_live_path_is_not_found(self):
        self.write("root.kicad_sch", sch(part("a", "R2", "10k", [("/old", "R1"), ("/r", "R2")])))
        out, err = self.edit("root.kicad_sch", "R1")
        self.assertEqual(out, {})
        self.assertIn("'R1' not found", err)

    def test_no_entry_on_the_live_path_falls_back_as_kicad_does(self):
        # the first entry of the project, not every entry
        self.write("root.kicad_sch", sch(part("a", "R9", "10k", [("/o1", "R1"), ("/o2", "R2")]),
                                         part("b", "R3", "10k", [("/r", "R3")])))
        out, err = self.edit("root.kicad_sch", "R1", "R2")
        self.assertEqual(out, {"a": "R1"})
        self.assertIn("'R2' not found", err)


class StoredNameTest(_Case):
    def test_the_property_beside_an_instance_names_nothing(self):
        text = sch(part("a", "R9", "10k", [("/r", "R1")]))
        self.write("root.kicad_sch", text)
        self.assertEqual(self.edit("root.kicad_sch", "R1")[0], {"a": "R1"})
        out, err = self.edit("root.kicad_sch", "R9")
        self.assertEqual(out, {})
        self.assertIn("'R9' not found", err)
        self.assertEqual(edit_properties.apply_updates(text, {"R9": {"MPN": "x"}})[0], text)

    def test_unannotated_property_still_reaches_its_symbol(self):
        self.write("root.kicad_sch", sch(part("a", "R?", "10k", [("/r", "R5")])))
        for ref in ("R5", "R?"):
            self.assertEqual(self.edit("root.kicad_sch", ref)[0], {"a": ref})

    def test_unannotated_parts_are_told_to_be_annotated(self):
        self.write("root.kicad_sch", sch(part("a", "U?", "X", [("/r", "U?")]),
                                         part("b", "U?", "Y", [("/r", "U?")])))
        out, err = self.edit("root.kicad_sch", "U?")
        self.assertEqual(out, {})
        self.assertIn("Annotate the schematic", err)
        for unsaid in ("one Value", "earlier annotation"):
            self.assertNotIn(unsaid, err)

    def test_annotated_parts_are_told_to_get_their_own_reference(self):
        self.write("root.kicad_sch", sch(part("a", "U1", "X", [("/r", "U1")]), part("b", "U1", "Y", [("/r", "U1")])))
        err = self.edit("root.kicad_sch", "U1")[1]
        self.assertIn("Give each part its own reference, or the units of one part one Value", err)
        self.assertNotIn("earlier annotation", err)


class KiCad6Test(_Case):
    """The root's symbol_instances names the parts; the sheets store older names."""

    def k6(self, *body, uuid="r"):
        return sch(*body, version=20211123, uuid=uuid)

    def test_names_swapped_between_property_and_table(self):
        self.write("root.kicad_sch", self.k6(part("a", "R9", "10k"), part("b", "R1", "22k"),
                                             table(a="R1", b="R9")))
        for refs, expected in ((["R1"], {"a": "R1"}), (["R9"], {"b": "R9"}), (["R1", "R9"], {"a": "R1", "b": "R9"})):
            out, err = self.edit("root.kicad_sch", *refs)
            self.assertEqual(out, expected)
            self.assertNotIn("WARNING", err)
        _, err = self.sync("root.kicad_sch", "10k")
        self.assertIn("R1 (10k)", err)

    def test_sheet_used_twice(self):
        self.write("root.kicad_sch", self.k6(sub_sheet("s1", "sub.kicad_sch"), sub_sheet("s2", "sub.kicad_sch"),
                                             table(s1_a="R1", s1_b="R2", s2_a="R11", s2_b="R12")))
        self.write("sub.kicad_sch", self.k6(part("a", "R2", "10k"), part("b", "R1", "10k"), uuid="c"))
        for ref, symbol in (("R1", "a"), ("R11", "a"), ("R2", "b"), ("R12", "b")):
            out, err = self.edit("sub.kicad_sch", ref)
            self.assertEqual(out, {symbol: ref})
            self.assertIn("repeated sheet", err)

    def test_sheet_alone_goes_by_its_stored_names_and_says_so_once(self):
        self.write("sub.kicad_sch", self.k6(part("a", "R1", "10k"), part("b", "R2", "22k"), uuid="c"))
        out, err = self.edit("sub.kicad_sch", "R1", "R2")
        self.assertEqual(out, {"a": "R1", "b": "R2"})
        self.assertEqual(err.count("WARNING"), 1, err)
        for said in ("sub.kicad_sch", "root", "out of date", "Check them in KiCad"):
            self.assertIn(said, err)

    def test_root_in_a_folder_above(self):
        self.write("p.kicad_pro", "{}")
        self.write("p.kicad_sch", self.k6(sub_sheet("s", "sheets/sub.kicad_sch"), table(s_a="R1", s_b="R9")))
        self.write("sheets/sub.kicad_sch", self.k6(part("a", "R9", "10k"), part("b", "R1", "22k"), uuid="c"))
        out, err = self.edit("sheets/sub.kicad_sch", "R1")
        self.assertEqual((out, "WARNING" in err), ({"a": "R1"}, False))

    def test_table_entry_on_another_path_does_not_count(self):
        # KiCad then shows the stored reference
        self.write("root.kicad_sch", self.k6(sub_sheet("s", "sub.kicad_sch"), table(old_a="R7")))
        self.write("sub.kicad_sch", self.k6(part("a", "R1", "10k"), uuid="c"))
        self.assertEqual(self.edit("sub.kicad_sch", "R1", "R7")[0], {"a": "R1"})

    def test_table_goes_before_an_instance_in_the_sheet(self):
        self.write("root.kicad_sch", self.k6(sub_sheet("s", "sub.kicad_sch"), table(s_a="R21")))
        self.write("sub.kicad_sch", sch(part("a", "R1", "10k", [("/r/s", "R11")]), uuid="c"))
        self.assertEqual(self.edit("sub.kicad_sch", "R1", "R11", "R21")[0], {"a": "R21"})

    def test_newer_root_does_not_apply_a_table(self):
        self.write("root.kicad_sch", sch(part("a", "R1", "10k", [("/r", "R1")]), table(a="R7")))
        self.assertEqual(self.edit("root.kicad_sch", "R1", "R7")[0], {"a": "R1"})


    def test_a_field_the_table_holds_is_said_to_stay(self):
        # KiCad takes Reference, Value and Footprint from the table, each where it is not empty
        symbol = part("a", "R1", "10k")
        self.write("root.kicad_sch", self.k6(symbol, table(a="R1", value="22k")))
        out, err = self.edit("root.kicad_sch", "R1", field="Value")
        self.assertEqual(out, {"a": "R1"})
        self.assertEqual(err.count("WARNING"), 1, err)
        for said in ("the Value of R1", "root.kicad_sch", "keeps showing '22k'"):
            self.assertIn(said, err)
        for field in ("Footprint", "Datasheet", "MPN"):
            out, err = self.edit("root.kicad_sch", "R1", field=field)
            self.assertEqual((out, "WARNING" in err), ({"a": "R1"}, False), err)
        for version, names in ((20211123, table(a="R1", value="R1 ")), (20211123, ""), (20250114, table(a="R1", value="22k"))):
            self.write("root.kicad_sch", sch(symbol, names, version=version))
            self.write("root.kicad_pro", "{}")
            self.assertNotIn("WARNING", self.edit("root.kicad_sch", "R1", field="Value")[1])

    def test_the_sync_says_nothing_of_the_table(self):
        self.write("root.kicad_sch", self.k6(part("a", "R1", "10k"), table(a="R1", value="22k", footprint="F")))
        result, err = self.sync("root.kicad_sch", "10k")
        self.assertEqual((result["filled"], "KiCad takes" in err), (1, False))


class TwoDesignsTest(_Case):
    """A sheet with its own project that another root also places."""

    def setUp(self):
        super().setUp()
        self.write("bench.kicad_pro", "{}")
        self.write("bench.kicad_sch", sch(sub_sheet("s", "control/control.kicad_sch")))
        self.write("control/control.kicad_pro", "{}")

    def control(self, *symbols):
        """*symbols*: (uuid, value, reference in its own project, reference in the bench design)."""
        return self.write("control/control.kicad_sch", sch(*(
            part(uuid, own, value, [("/c", own), ("/r/s", bench)]) for uuid, value, own, bench in symbols), uuid="c"))

    def test_a_name_for_two_symbols_is_not_written(self):
        path = self.control(("red", "RED", "D4", "D7"), ("green", "GREEN", "D5", "D4"), ("a", "10k", "R1", "R1"))
        out, err = self.edit("control/control.kicad_sch", "D4", "R1")
        self.assertEqual(out, {"a": "R1"})
        for said in (f"GREEN (Device:GREEN) in {self.dir / 'bench.kicad_sch'}", f"RED (Device:RED) in {path}",
                     "nothing written", "in KiCad"):
            self.assertIn(said, err)

    def test_equal_parts_are_two_symbols_too(self):
        self.control(("a", "10k", "R1", "R2"), ("b", "10k", "R2", "R1"))
        out, err = self.edit("control/control.kicad_sch", "R1")
        self.assertEqual((out, "not the same symbols" in err), ({}, True), err)

    def test_both_designs_are_named_when_one_shows_two_parts(self):
        path = self.control(("red", "RED", "D4", "D7"), ("green", "GREEN", "D4", "D4"))
        out, err = self.edit("control/control.kicad_sch", "D4")
        self.assertEqual(out, {})
        self.assertIn(f"RED (Device:RED), GREEN (Device:GREEN) in {path}", err)

    def test_a_name_only_one_design_knows_is_written(self):
        self.control(("red", "RED", "D4", "D7"), ("green", "GREEN", "D5", "D4"))
        for ref, symbol in (("D7", "red"), ("D5", "green")):
            out, err = self.edit("control/control.kicad_sch", ref)
            self.assertEqual((out, "ERROR" in err), ({symbol: ref}, False), err)

    def test_designs_that_agree(self):
        path = self.control(("red", "RED", "D4", "D4"), ("a", "10k", "R1", "R1"))
        out, err = self.edit("control/control.kicad_sch", "D4", "R1")
        self.assertEqual(out, {"red": "D4", "a": "R1"})
        self.assertIn(f"References as shown in {self.dir / 'bench.kicad_sch'} and {path}\n", err)
        for unsaid in ("WARNING", "ERROR"):
            self.assertNotIn(unsaid, err)

    def test_sync(self):
        path = self.control(("red", "RED", "D4", "D7"), ("green", "GREEN", "D5", "D4"), ("a", "10k", "R1", "R1"))
        text = path.read_text(encoding="utf-8")
        for start in ("control/control.kicad_sch", "bench.kicad_sch"):
            path.write_text(text, encoding="utf-8")
            self.write("control/datasheets/manifest.json", json.dumps({"parts": {
                v: {"status": "ok", "datasheet_url": f"https://e.com/{v}"} for v in ("RED", "GREEN", "10k")}}))
            result, err = self.sync(start, "RED", "GREEN", "10k", recursive=True,
                                    datasheets_dir=str(self.dir / "datasheets"))
            # the red LED goes by D7, which only the bench design shows
            self.assertEqual(result["filled"], 2)
            self.assertEqual(written(path.read_text(encoding="utf-8"), "Datasheet"),
                             {"red": "https://e.com/RED", "a": "https://e.com/10k"})
            self.assertEqual(err.count("D4 stands for"), 1, err)
        self.assertEqual(set(result), {"filled", "already_correct", "mismatched", "overwritten",
                                       "skipped_no_index_entry", "files_modified", "mismatches"})

    def test_sync_with_nothing_else_to_write(self):
        self.control(("red", "RED", "D4", "D7"), ("green", "GREEN", "D5", "D4"))
        result, err = self.sync("control/control.kicad_sch", "GREEN",
                                datasheets_dir=str(self.dir / "datasheets"))
        self.assertEqual((result["filled"], result["files_modified"]), (0, 0))
        self.assertIn("Nothing written.", err)

    def test_sync_goes_by_the_name_it_prints(self):
        # not by R7, different parts in the sheet's own project
        path = self.control(("a", "2k", "R7", "R3"), ("b", "2k", "R7", "R5"), ("c", "50k", "R7", "R13"))
        result, err = self.sync("control/control.kicad_sch", "2k", "50k",
                                datasheets_dir=str(self.dir / "datasheets"))
        self.assertEqual(result["filled"], 3)
        self.assertEqual(written(path.read_text(encoding="utf-8"), "Datasheet"),
                         {"a": "https://e.com/2k", "b": "https://e.com/2k", "c": "https://e.com/50k"})
        for said, there in (("R3 (2k)", True), ("R5 (2k)", True), ("R13 (50k)", True), ("R7", False), ("Warning", False)):
            self.assertEqual(said in err, there, err)

    def test_a_sheet_repeated_in_the_other_design(self):
        self.write("bench.kicad_sch", sch(sub_sheet("s", "control/control.kicad_sch"),
                                          sub_sheet("s2", "control/control.kicad_sch")))
        self.write("control/control.kicad_sch", sch(
            part("a", "R9", "10k", [("/c", "R9"), ("/r/s", "R1"), ("/r/s2", "R2")]),
            part("b", "R8", "22k", [("/c", "R8"), ("/r/s", "R4"), ("/r/s2", "R4")]), uuid="c"))
        for ref in ("R9", "R1"):
            out, err = self.edit("control/control.kicad_sch", ref)
            self.assertEqual(out, {"a": ref})
            self.assertIn(f"{ref} is one symbol on a repeated sheet; the edit applies to every instance: R1, R2\n", err)
        self.assertNotIn("repeated sheet", self.edit("control/control.kicad_sch", "R8")[1])


class SeveralProjectsTest(_Case):
    """Instances of several projects, none with a project file above the sheet."""

    def setUp(self):
        super().setUp()
        text = part("a", "R9", "10k", [("/old", "R3")]).replace(
            '(project "p"', '(project "q" (path "/r" (reference "R1") (unit 1))) (project "p"')
        self.write("root.kicad_sch", sch(text, uuid="r"))

    def test_the_place_decides(self):
        self.assertEqual(self.edit("root.kicad_sch", "R1", "R3")[0], {"a": "R1"})
        result, err = self.sync("root.kicad_sch", "10k")
        self.assertEqual((result["filled"], "several projects" in err), (1, False))
        self.assertIn("R1 (10k)", err)

    def test_refused_without_a_place(self):
        path = self.dir / "root.kicad_sch"
        path.write_text(path.read_text(encoding="utf-8").replace('(uuid "r")', '(uuid "other")'), encoding="utf-8")
        with self.assertRaises(AssertionError) as caught:
            self.edit("root.kicad_sch", "R1")
        self.assertIn("several projects", str(caught.exception))
        self.assertIn("several projects", self.sync("root.kicad_sch", "10k")[1])


class SyncTest(_Case):
    def test_warning_for_sheets_without_a_root_comes_once(self):
        for name in ("one", "two"):
            self.write(f"{name}.kicad_sch", sch(part(name, "R1", name), version=20211123, uuid=name))
        with unittest.mock.patch.object(sync_datasheet_urls, "find_sheet_places", return_value={}):
            self.write("main.kicad_sch", sch(sub_sheet("s1", "one.kicad_sch"), sub_sheet("s2", "two.kicad_sch"),
                                             version=20211123))
            result, err = self.sync("main.kicad_sch", "one", "two", recursive=True)
        self.assertEqual(result["filled"], 2)
        self.assertEqual(err.count("no root schematic was found"), 1, err)
        self.assertIn("one.kicad_sch, two.kicad_sch", err)

    def test_every_sheet_of_a_recursive_run_goes_by_the_root(self):
        self.write("main.kicad_sch", sch(sub_sheet("s1", "one.kicad_sch"), table(s1_a="U1", s1_b="U2"),
                                         version=20211123))
        self.write("one.kicad_sch", sch(part("a", "U2", "LM317"), part("b", "U1", "NE555"), version=20211123, uuid="c"))
        _, err = self.sync("main.kicad_sch", "LM317", "NE555", recursive=True)
        self.assertIn("U1 (LM317)", err)
        self.assertIn("U2 (NE555)", err)
        for unsaid in ("Warning", "References as shown"):
            self.assertNotIn(unsaid, err)
        _, err = self.sync("one.kicad_sch", "LM317", "NE555")
        self.assertEqual(err.count("References as shown in"), 1, err)


class PlaceTest(_Case):
    def test_top_level_sheet_goes_by_the_uuid_its_project_declares(self):
        self.write("p.kicad_pro", json.dumps({"schematic": {"top_level_sheets": [
            {"filename": "p.kicad_sch", "name": "p", "uuid": "t1"},
            {"filename": "q.kicad_sch", "name": "q", "uuid": "t2"}]}}))
        self.write("p.kicad_sch", sch(version=20260306))
        self.write("q.kicad_sch", sch(part("a", "R9", "10k", [("/old", "R3"), ("/t2", "R1")]),
                                      sub_sheet("s", "sub.kicad_sch"), version=20260306, uuid="q"))
        self.write("sub.kicad_sch", sch(part("b", "R9", "10k", [("/old", "R3"), ("/t2/s", "R2")]),
                                        version=20260306, uuid="c"))
        self.assertEqual(self.edit("q.kicad_sch", "R1", "R3")[0], {"a": "R1"})
        self.assertEqual(self.edit("sub.kicad_sch", "R2", "R3")[0], {"b": "R2"})

    def test_unreadable_root_counts_as_not_found(self):
        self.write("sub.kicad_sch", sch(part("a", "R1", "10k", [("/r/s", "R1")]), uuid="c"))
        self.write("root.kicad_sch", '(kicad_sch (version 20250114) (uuid "r")\n' + sub_sheet("s", "sub.kicad_sch")
                   + '\t(sheet (at 0 0) (uuid "t"')
        self.assertEqual(kicad_sexp.find_sheet_places(self.dir / "sub.kicad_sch"), {})
        self.assertEqual(self.edit("sub.kicad_sch", "R1")[0], {"a": "R1"})


if __name__ == "__main__":
    unittest.main()
