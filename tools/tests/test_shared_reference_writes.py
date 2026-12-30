"""The property editor and the datasheet sync write nothing for a reference that stands for
different parts, and the sync decides on each symbol's own Datasheet field."""
import contextlib
import difflib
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
import sync_datasheet_urls
from kicad_core import sexp

LM317, NE555, LM358 = "Regulator_Linear:LM317_TO-220", "Timer:NE555P", "Amplifier_Operational:LM358"
OWN = "https://user.example/own.pdf"


def url(part):
    return f"https://e.com/{part}.pdf"


def part(ref, value, lib_id, datasheet=None, unit=1, shown="", extra="", **props):
    """One placed symbol; *shown* is an optional instances body, *datasheet* None leaves the
    property out."""
    fields = {"Reference": ref, "Value": value}
    if datasheet is not None:
        fields["Datasheet"] = datasheet
    fields.update(props)
    return (f'\t(symbol\n\t\t(lib_id "{lib_id}")\n\t\t(at 10 10 0)\n\t\t(unit {unit})\n{extra}'
            + "".join(f'\t\t(property "{k}" "{v}"\n\t\t\t(at 0 0 0)\n\t\t)\n' for k, v in fields.items())
            + (f'\t\t(instances\n\t\t\t(project "p"{shown})\n\t\t)\n' if shown else "") + '\t)\n')


def at(path, ref, unit=1):
    return f'\n\t\t\t\t(path "/{path}" (reference "{ref}") (unit {unit}))'


def sheet(*symbols, tail=""):
    return ('(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(uuid "r")\n'
            + "".join(symbols) + tail + ')\n')


def links(text):
    """The Datasheet text of each placed symbol, in file order (None without the property)."""
    return [{p[1]: p[2] for p in sexp.find_all(s, "property")}.get("Datasheet")
            for s in sexp.find_all(sexp.parse(text), "symbol")]


# name -> (reference, symbols, is it one part)
SHAPES = {
    "two parts, unannotated": ("U?", [part("U?", "LM317", LM317), part("U?", "NE555", NE555)], False),
    "three parts, unannotated": ("U?", [part("U?", "LM317", LM317), part("U?", "NE555", NE555),
                                        part("U?", "LM358", LM358)], False),
    "two equal parts, unannotated": ("U?", [part("U?", "LM317", LM317)] * 2, True),
    "one reference given to two parts": ("U1", [part("U1", "LM317", LM317),
                                                part("U1", "NE555", NE555)], False),
    "two units of one symbol": ("U1", [part("U1", "LM358", LM358, unit=1),
                                       part("U1", "LM358", LM358, unit=2)], True),
    # units drawn with symbols of two libraries, one Value: one package
    "logic units of two families": ("U8", [part("U8", "74HC04", "74xx:74HC04", unit=1),
                                           part("U8", "74HC04", "74xx:74LS04", unit=2)], True),
    "dual transistor": ("Q1", [part("Q1", "BC847BPN", "Transistor_BJT:BC847BPN", unit=1),
                               part("Q1", "BC847BPN", "Transistor_BJT:BC847BDW1", unit=2)], True),
    "resistor pack": ("RN2", [part("RN2", "10k", "Device:R_Pack04_Split", unit=1),
                              part("RN2", "10k", "Device:R_Pack04_SIP_Split", unit=2),
                              part("RN2", "10k", "Device:R_Pack04_Split", unit=3)], True),
    "one unit number, two symbols, one Value": ("U?", [part("U?", "TBD", LM317),
                                                       part("U?", "TBD", NE555)], False),
    # unit numbers prove nothing before annotation
    "unannotated, other units of two symbols, one Value": ("U?", [
        part("U?", "74HC04", "74xx:74HC04", unit=1), part("U?", "74HC04", "74xx:74LS04", unit=2)], False),
    "unannotated, other units of two symbols, no Value": ("U?", [
        part("U?", "", "arcade:JAMMA_CONN", unit=1), part("U?", "", "jt74:74LS139", unit=2),
        part("U?", "", "jt74:74LS139", unit=2)], False),
    "unannotated units of one symbol": ("U?", [part("U?", "LM358", LM358, unit=1),
                                               part("U?", "LM358", LM358, unit=2),
                                               part("U?", "LM358", LM358, unit=1)], True),
    "annotated units of two symbols, no Value": ("U1", [part("U1", "", "74xx:74HC04", unit=1),
                                                        part("U1", "", "74xx:74LS04", unit=5)], True),
    "different Values, one symbol": ("R?", [part("R?", "10k", "Device:R"),
                                            part("R?", "22k", "Device:R")], False),
    "units with different Values": ("U1", [part("U1", "LM358", LM358, unit=1),
                                           part("U1", "LM358B", LM358, unit=2)], False),
    # m and M are milli and mega
    "Values that differ in case": ("R?", [part("R?", "10m", "Device:R"),
                                          part("R?", "10M", "Device:R")], False),
    "Values that differ in inner spacing": ("R?", [part("R?", "10k", "Device:R"),
                                                   part("R?", "10 k", "Device:R")], False),
    # KiCad strips the ends of a Value
    "Values that differ in outer spacing": ("R?", [part("R?", "10k", "Device:R"),
                                                   part("R?", " 10k ", "Device:R")], True),
    "an empty Value beside a set one": ("U1", [part("U1", "LM358", LM358, unit=1),
                                               part("U1", "", LM358, unit=2)], False),
    "empty Values, one symbol": ("U?", [part("U?", "", LM317), part("U?", "~", LM317)], True),
    "empty Values, two symbols": ("U?", [part("U?", "", LM317), part("U?", "", NE555)], False),
    "a part not fitted beside another": ("U1", [
        part("U1", "LM317", LM317), part("U1", "NE555", NE555, extra="\t\t(in_bom no)\n\t\t(dnp yes)\n")], False),
    "an equal part not fitted": ("U?", [
        part("U?", "LM317", LM317), part("U?", "LM317", LM317, extra="\t\t(in_bom no)\n\t\t(dnp yes)\n")], True),
    "two supplies": ("#PWR?", [part("#PWR?", "GND", "power:GND"), part("#PWR?", "+5V", "power:+5V")], False),
    "one symbol on a sheet used twice": ("U2", [part("U1", "LM317", LM317,
                                                     shown=at("r/a", "U1") + at("r/b", "U2"))], True),
    # the instance's unit is the one KiCad shows
    "units told apart by the instance": ("U1", [
        part("U1", "74HC04", "74xx:74HC04", shown=at("r", "U1", 1)),
        part("U1", "74HC04", "74xx:74LS04", shown=at("r", "U1", 2))], True),
}


class OnePartTest(unittest.TestCase):
    def test_the_editor_writes_only_for_one_part(self):
        for name, (ref, symbols, one) in SHAPES.items():
            with self.subTest(name):
                text = sheet(*symbols)
                out, log = edit_properties.apply_updates(text, {ref: {"Tolerance": "x"}})
                errors = [e for e in log if e["action"] == "error"]
                if one:
                    self.assertEqual(out.count('"Tolerance" "x"'), len(symbols))
                    self.assertEqual(errors, [])
                else:
                    self.assertEqual(out, text)
                    self.assertEqual([(e["action"], e["reference"]) for e in log], [("error", ref)])

    def test_the_message_names_the_parts(self):
        ref, symbols, _one = SHAPES["three parts, unannotated"]
        _, log = edit_properties.apply_updates(sheet(*symbols), {ref: {"MPN": "x"}}, dry_run=True)
        for text in ("U?", "LM317", LM317, "NE555", NE555, "LM358", LM358):
            self.assertIn(text, log[0]["message"])

    def test_the_message_holds_for_a_shared_and_for_a_leftover_name(self):
        shared = sheet(*SHAPES["one reference given to two parts"][1])
        leftover = sheet(part("U1", "LM317", LM317, shown=at("r", "U1")),
                         part("U1", "NE555", NE555, shown=at("old", "U1") + at("r", "U2")))
        for name, text in (("shared", shared), ("leftover", leftover)):
            with self.subTest(name):
                out, log = edit_properties.apply_updates(text, {"U1": {"MPN": "x"}})
                self.assertEqual(out, text)
                self.assertEqual(log[0]["message"], (
                    f"the sheet file holds different parts under U1: LM317 ({LM317}), NE555 ({NE555}); "
                    "nothing written for it. KiCad may not show the name on all of them, as an earlier "
                    "annotation can leave it in the file: then set the field in KiCad. If it does, give "
                    "each part its own reference, or the units of one part one Value"))

    def test_other_references_in_the_update_are_still_written(self):
        text = sheet(part("U?", "LM317", LM317), part("U?", "NE555", NE555), part("R1", "10k", "Device:R"))
        out, log = edit_properties.apply_updates(text, {"U?": {"MPN": "x"}, "R1": {"MPN": "y"}})
        self.assertEqual((out.count('"MPN"'), out.count('"MPN" "y"')), (1, 1))
        self.assertEqual([e["action"] for e in log], ["error", "added"])

    def test_a_shown_reference_is_judged_not_the_stored_one(self):
        # both symbols store "U?"; KiCad shows U1 and U2
        text = sheet(part("U?", "LM317", LM317, shown=at("r", "U1")),
                     part("U?", "NE555", NE555, shown=at("r", "U2")))
        for ref, count in (("U1", 1), ("U2", 1), ("U?", 0)):
            out, _ = edit_properties.apply_updates(text, {ref: {"MPN": "x"}})
            self.assertEqual(out.count('"MPN" "x"'), count, ref)


class EqualPartsEditTest(unittest.TestCase):
    """What an explicit edit does to several equal parts under one reference."""

    def test_every_equal_part_is_edited(self):
        text = sheet(part("U?", "LM317", LM317, OWN, MPN="A"), part("U?", "LM317", LM317, "", MPN="B"))
        out, log = edit_properties.apply_updates(text, {"U?": {"MPN": "x", "Datasheet": url("x")}})
        self.assertEqual(out, text.replace('"MPN" "A"', '"MPN" "x"').replace('"MPN" "B"', '"MPN" "x"')
                         .replace(f'"Datasheet" "{OWN}"', f'"Datasheet" "{url("x")}"')
                         .replace('"Datasheet" ""', f'"Datasheet" "{url("x")}"'))
        self.assertEqual([e["action"] for e in log], ["updated"] * 4)


class SyncCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = Path(self._td.name).resolve()
        self.sch = self.dir / "root.kicad_sch"

    def sync(self, text, *parts, **options):
        """(result, stderr, text after) of a sync with a manifest entry for each of *parts*."""
        (self.dir / "datasheets").mkdir(exist_ok=True)
        (self.dir / "datasheets" / "manifest.json").write_text(json.dumps({"parts": {
            p: {"status": "ok", "datasheet_url": url(p), "source": "local"} for p in parts}}), encoding="utf-8")
        self.sch.write_bytes(text.encode("utf-8"))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            result = sync_datasheet_urls.sync_datasheet_urls(str(self.sch), **options)
        return result, err.getvalue(), self.sch.read_bytes().decode("utf-8")


class SyncTest(SyncCase):
    def counts(self, result):
        return tuple(result[k] for k in ("filled", "overwritten", "mismatched", "already_correct",
                                         "skipped_no_index_entry", "files_modified"))

    def test_different_parts_get_nothing(self):
        text = sheet(part("U?", "LM317", LM317, OWN), part("U?", "NE555", NE555, ""))
        for overwrite in (False, True):
            with self.subTest(overwrite=overwrite):
                result, err, out = self.sync(text, "LM317", "NE555", overwrite=overwrite)
                self.assertEqual(out, text)
                self.assertEqual(self.counts(result), (0, 0, 1, 0, 0, 0))
                for said in ("U?", "LM317", "NE555", "different parts"):
                    self.assertIn(said, err)
                for unsaid in ("Filled", "OVERWRITTEN", "No changes needed"):
                    self.assertNotIn(unsaid, err)

    def test_different_parts_with_nothing_to_write_are_not_reported(self):
        text = sheet(part("U?", "LM317", LM317, url("LM317")), part("U?", "NE555", NE555, ""))
        result, err, out = self.sync(text, "LM317")
        self.assertEqual((out, self.counts(result)), (text, (0, 0, 0, 1, 1, 0)))
        self.assertNotIn("different parts", err)

    def test_a_symbol_goes_by_its_first_reference(self):
        # the sheet's root is not found, so every instance entry names the symbol
        text = sheet(part("Q3", "LM317", LM317, "", shown=at("x/s", "Q3") + at("old", "Q?")),
                     part("Q?", "NE555", NE555, "", shown=at("x/s", "Q?")))
        result, err, out = self.sync(text, "LM317", "NE555")
        self.assertEqual((links(out), result["filled"]), ([url("LM317"), ""], 1))
        self.assertIn("different parts under Q?", err)

    def test_equal_part_with_its_own_link_keeps_it(self):
        for ref, units in (("U?", (1, 1)), ("U1", (1, 2))):
            for first, second in ((OWN, ""), ("", OWN)):
                with self.subTest(ref=ref, first=first):
                    text = sheet(part(ref, "LM317", LM317, first, unit=units[0]),
                                 part(ref, "LM317", LM317, second, unit=units[1]))
                    result, _, out = self.sync(text, "LM317")
                    self.assertEqual(out, text.replace('"Datasheet" ""', f'"Datasheet" "{url("LM317")}"'))
                    self.assertEqual(self.counts(result), (1, 0, 1, 0, 0, 1))

    def test_overwrite_replaces_the_other_link(self):
        text = sheet(part("U1", "LM358", LM358, OWN, unit=1), part("U1", "LM358", LM358, "", unit=2))
        result, _, out = self.sync(text, "LM358", overwrite=True)
        self.assertEqual(links(out), [url("LM358")] * 2)
        self.assertEqual(self.counts(result), (1, 1, 1, 0, 0, 1))

    def test_each_symbol_gets_the_link_of_its_own_part_number(self):
        text = sheet(part("R?", "10k", "Device:R", "", MPN="A"), part("R?", "10k", "Device:R", "", MPN="B"),
                     part("R?", "10k", "Device:R", "", MPN="C"))
        result, _, out = self.sync(text, "A", "B")
        self.assertEqual(links(out), [url("A"), url("B"), ""])
        self.assertEqual(self.counts(result), (2, 0, 0, 0, 1, 1))

    def test_each_field_is_reported_under_its_own_part_number(self):
        text = sheet(part("R1", "10k", "Device:R", "", MPN="A"), part("R1", "10k", "Device:R", MPN="B"),
                     part("R1", "10k", "Device:R", OWN, MPN="C"))
        with unittest.mock.patch(f"{__name__}.url", return_value="https://e.com/one.pdf"):
            for dry_run in (False, True):
                with self.subTest(dry_run=dry_run):
                    result, err, _ = self.sync(text, "A", "B", "C", overwrite=True, dry_run=dry_run)
                    self.assertEqual((result["filled"], result["overwritten"]), (2, 1))
                    for key in "AB":
                        self.assertEqual(err.count(f"R1 ({key}): https://e.com/one.pdf"), 1, err)
                    if dry_run:
                        for key, action in (("A", "fill"), ("B", "fill"), ("C", "overwrite")):
                            self.assertIn(f"R1 ({key}): would {action} Datasheet", err)

    def test_what_counts_as_a_link(self):
        for datasheet in (None, "", "~", "  ", " ~ "):
            with self.subTest(empty=datasheet):
                result, _, out = self.sync(sheet(part("U1", "LM317", LM317, datasheet)), "LM317")
                self.assertEqual((links(out), result["filled"]), ([url("LM317")], 1))
        for datasheet in ("${DATASHEET}", "-", "n/a", "docs/lm317.pdf", OWN):
            with self.subTest(link=datasheet):
                text = sheet(part("U1", "LM317", LM317, datasheet))
                result, _, out = self.sync(text, "LM317")
                self.assertEqual((out, result["filled"], result["mismatched"]), (text, 0, 1))

    def test_unit_on_another_sheet(self):
        sub = self.dir / "sub.kicad_sch"
        sub.write_text(sheet(part("U1", "LM358", LM358, OWN, unit=2)), encoding="utf-8")
        before = sub.read_bytes()
        text = sheet(part("U1", "LM358", LM358, "", unit=1),
                     tail='\t(sheet\n\t\t(at 0 0)\n\t\t(uuid "s")\n'
                          '\t\t(property "Sheetfile" "sub.kicad_sch"\n\t\t\t(at 0 0 0)\n\t\t)\n\t)\n')
        result, _, out = self.sync(text, "LM358", recursive=True)
        self.assertEqual(out, text.replace('"Datasheet" ""', f'"Datasheet" "{url("LM358")}"'))
        self.assertEqual(sub.read_bytes(), before)
        self.assertEqual(self.counts(result), (1, 0, 1, 0, 0, 1))

    def test_power_symbols_are_left_alone(self):
        text = sheet(part("#PWR?", "GND", "power:GND", ""), part("#PWR?", "GND", "power:GND", ""))
        result, _, out = self.sync(text, "GND")
        self.assertEqual((out, self.counts(result)), (text, (0,) * 6))


MIXED = sheet(part("U?", "LM317", LM317, ""), part("U?", "NE555", NE555, ""),
              part("U2", "LM358", LM358, OWN, unit=1), part("U2", "LM358", LM358, "~", unit=2),
              part("U3", "LM317", LM317), part("U4", "LM317", LM317, url("LM317")),
              part("U5", "OTHER", LM317, ""))


class ReportTest(SyncCase):
    def test_counts_equal_the_fields_changed_in_the_file(self):
        for overwrite in (False, True):
            with self.subTest(overwrite=overwrite):
                result, err, out = self.sync(MIXED, "LM317", "NE555", "LM358", overwrite=overwrite)
                pairs = [(a, b) for a, b in zip(links(MIXED), links(out), strict=True) if a != b]
                filled = [b for a, b in pairs if a in (None, "~", "")]
                self.assertEqual((result["filled"], result["overwritten"]),
                                 (len(filled), len(pairs) - len(filled)))
                self.assertEqual((result["filled"], result["overwritten"]), (2, int(overwrite)))
                self.assertIn(f"Filled {len(filled)} empty Datasheet field(s)", err)
                self.assertIn(f"Done: {len(pairs)} Datasheet properties updated across 1 file(s).", err)
                self.assertEqual(err.count("OVERWRITTEN"), int(overwrite))

    def test_dry_run_counts_the_same_and_writes_nothing(self):
        for overwrite in (False, True):
            with self.subTest(overwrite=overwrite):
                wet, _, _ = self.sync(MIXED, "LM317", "NE555", "LM358", overwrite=overwrite)
                dry, err, out = self.sync(MIXED, "LM317", "NE555", "LM358", overwrite=overwrite,
                                          dry_run=True, backup=True)
                self.assertEqual(out, MIXED)
                self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["datasheets", "root.kicad_sch"])
                self.assertEqual({**dry, "files_modified": 1}, wet)
                self.assertIn(f"Dry run: {2 + overwrite} change(s) would be made.", err)
                self.assertIn("different parts", err)

    def test_what_a_script_sees_of_a_refusal(self):
        zero = {"filled": 0, "already_correct": 0, "mismatched": 0, "overwritten": 0,
                "skipped_no_index_entry": 0, "files_modified": 0, "mismatches": []}
        for name, first, options, expected in (
                ("fill", "", [], zero),
                ("overwrite", OWN, ["--overwrite"], {**zero, "mismatched": 1})):
            with self.subTest(name):
                text = sheet(part("U?", "LM317", LM317, first), part("U?", "NE555", NE555, ""))
                self.sync(text, "LM317", "NE555")    # sets the files up
                run = subprocess.run([sys.executable, "-B", str(BOM / "sync_datasheet_urls.py"), str(self.sch),
                                      "--json", *options], capture_output=True, text=True, encoding="utf-8")
                got = json.loads(run.stdout)
                self.assertEqual((run.returncode, {**got, "mismatches": []}), (0, expected))
                self.assertEqual(self.sch.read_text(encoding="utf-8"), text)
                self.assertIn("different parts under U?", run.stderr)

    def test_sheet_outside_the_project_is_not_counted(self):
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run):
                root = self.dir / "proj"
                root.mkdir(exist_ok=True)
                outside = self.dir / "other.kicad_sch"
                outside.write_text(sheet(part("U1", "LM317", LM317, "")), encoding="utf-8")
                before = outside.read_bytes()
                self.sch = root / "root.kicad_sch"
                self.sync(sheet(), "LM317")
                manifest = root / "datasheets"
                manifest.mkdir(exist_ok=True)
                (manifest / "manifest.json").write_bytes((self.dir / "datasheets" / "manifest.json").read_bytes())
                self.sch.write_text(sheet(tail='\t(sheet\n\t\t(at 0 0)\n\t\t(uuid "s")\n\t\t(property '
                                               '"Sheetfile" "../other.kicad_sch"\n\t\t\t(at 0 0 0)\n\t\t)\n\t)\n'),
                                    encoding="utf-8")
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    result = sync_datasheet_urls.sync_datasheet_urls(str(self.sch), recursive=True,
                                                                     dry_run=dry_run)
                self.assertEqual(outside.read_bytes(), before)
                self.assertEqual((result["filled"], result["files_modified"]), (0, 0))
                self.assertIn("not written", err.getvalue())
                self.assertNotIn("ill 1 empty", err.getvalue())


class FileBytesTest(SyncCase):
    """Nothing but the intended field changes in the file, line endings included."""

    TEXT = sheet(part("U1", "LM317", LM317, "", Note="5 \u03a9"), part("U2", "NE555", NE555))

    def changed(self, before, after):
        """(lines removed, lines added), each line with its ending."""
        diff = list(difflib.ndiff(before.splitlines(True), after.splitlines(True)))
        return [d[2:] for d in diff if d[0] == "-"], [d[2:] for d in diff if d[0] == "+"]

    def check(self, before, after, end):
        removed, added = self.changed(before, after)
        self.assertEqual(removed, [f'\t\t(property "Datasheet" ""{end}'])
        self.assertEqual(added[0], f'\t\t(property "Datasheet" "{url("LM317")}"{end}')
        self.assertIn(f'(property "Datasheet" "{url("NE555")}"', added[1])
        self.assertTrue(all(line.endswith(end) for line in added), added)

    def test_sync(self):
        for end in ("\n", "\r\n"):
            with self.subTest(end=end):
                text = self.TEXT.replace("\n", end)
                _, _, out = self.sync(text, "LM317", "NE555")
                self.check(text, out, end)

    def test_editor(self):
        updates = self.dir / "u.json"
        updates.write_text(json.dumps({"U1": {"Datasheet": url("LM317")}, "U2": {"Datasheet": url("NE555")}}),
                           encoding="utf-8")
        for end in ("\n", "\r\n"):
            with self.subTest(end=end):
                text = self.TEXT.replace("\n", end)
                self.sch.write_bytes(text.encode("utf-8"))
                command = [sys.executable, "-B", str(BOM / "edit_properties.py"), str(self.sch),
                           "--updates", str(updates)]
                subprocess.run(command + ["--dry-run"], check=True, capture_output=True)
                self.assertEqual(self.sch.read_bytes(), text.encode("utf-8"))
                subprocess.run(command, check=True, capture_output=True)
                self.check(text, self.sch.read_bytes().decode("utf-8"), end)

    def test_refused_edit_leaves_the_file_and_says_so(self):
        self.sch.write_text(MIXED, encoding="utf-8")
        before = self.sch.read_bytes()
        updates = self.dir / "u.json"
        updates.write_text('{"U?": {"MPN": "x"}}', encoding="utf-8")
        run = subprocess.run([sys.executable, "-B", str(BOM / "edit_properties.py"), str(self.sch),
                              "--updates", str(updates)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(self.sch.read_bytes(), before)
        self.assertIn("different parts", run.stderr)
        self.assertNotIn("No changes needed", run.stderr)


if __name__ == "__main__":
    unittest.main()
