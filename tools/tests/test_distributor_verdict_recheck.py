"""A datasheet already on disk is checked against its part number again on every sync.

The file is never touched: a worse verdict is recorded with a warning, a better one with a
line, and a PDF that pdftotext did not read keeps the verdict it has, as does one whose check
fails. An MPN field that lists alternatives ("1012, 1012C") takes the best verdict among them.
A rename or a changed verdict reaches the manifest even when the run then stops.

Format-derived: the PDF text is supplied in place of pdftotext; nothing is downloaded.
"""
import io, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SKILLS = Path(__file__).resolve().parents[2] / "skills"
for _d in (SKILLS / "datasheets", SKILLS / "kicad" / "scripts", SKILLS / "kicad" / "review" / "scripts"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from deep_review_gate import find_pdf  # noqa: E402
from distributor_core import verify  # noqa: E402
from kicad_core import executables  # noqa: E402

LABELS = {"found": "Found {n} parts ({k} skipped)", "skipped_key": "skipped_no_identifier",
          "total_key": "total_identified_parts", "dry_skipped": "Skipped: {k}", "summary_skipped": "  Skipped: {k}"}
DESCRIPTION = "Dual Operational Amplifier"
MANUFACTURER = "Texas Instruments"
# The page of the part itself, of another maker's part, and of another part by the same maker
NAMES_PART = "LM358DR Dual Operational Amplifier, low power, wide supply range, Texas Instruments."
OTHER_MAKER = "NE5532 low-noise audio preamp from another maker; nothing here names the part asked for."
SAME_MAKER = "Texas Instruments NE5532 low-noise audio preamp; nothing here names the part asked for."
BATTERY_HOLDER = "Keystone 1013 / 1012C coin cell holder, through hole, for 20 mm cells, with cover."
PDF_BYTES = b"%PDF-1.4 fixture"


def _text(text):
    """Stand in for the PDF text reader: a fixed text, or a callable taking its place."""
    return mock.patch.object(verify, "_extract_pdf_text", text if callable(text) else lambda *a, **k: text)


class Alternatives(unittest.TestCase):
    def test_field_listing_alternatives_takes_the_best_verdict(self):
        with _text(BATTERY_HOLDER):
            whole = verify.verify_datasheet("x.pdf", "1012, 1012C", "Battery Holder", "Keystone")
            best = verify.verify_alternatives("x.pdf", "1012, 1012C", "Battery Holder", "Keystone")
        self.assertEqual((whole["confidence"], whole["mpn_found"]), ("likely", False))
        self.assertEqual((best["confidence"], best["mpn_found"]), ("verified", True))

    def test_single_part_number_is_checked_as_before(self):
        for text in (NAMES_PART, OTHER_MAKER, SAME_MAKER, "", "short"):
            with self.subTest(text=text), _text(text):
                self.assertEqual(verify.verify_alternatives("x.pdf", "LM358DR", DESCRIPTION, MANUFACTURER),
                                 verify.verify_datasheet("x.pdf", "LM358DR", DESCRIPTION, MANUFACTURER))

    def test_no_alternative_named_keeps_the_first_ones_verdict(self):
        with _text(OTHER_MAKER):
            vr = verify.verify_alternatives("x.pdf", "LM358DR, LM2904DR", DESCRIPTION, MANUFACTURER)
        self.assertEqual(vr, verify._verdict(OTHER_MAKER, "LM358DR", DESCRIPTION, MANUFACTURER))
        self.assertEqual(vr["confidence"], "wrong")

    def test_downloaded_entry_checks_each_alternative(self):
        part = {"value": "1012", "references": ["BT1"]}
        with tempfile.TemporaryDirectory() as d, _text(BATTERY_HOLDER), redirect_stderr(io.StringIO()):
            pdf = Path(d) / "1012.pdf"
            pdf.write_bytes(PDF_BYTES)
            entry = verify.downloaded_entry(part, pdf, "1012.pdf", verify_pn="1012, 1012C",
                                            manufacturer="Keystone", description="Battery Holder",
                                            url="https://example.com/1012.pdf", source="fake", now="t")
        self.assertEqual(entry["verification"], "verified")


class RecheckText(unittest.TestCase):
    """recheck_datasheet gives a verdict only on text that pdftotext read."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = Path(tmp.name) / "a.pdf"

    def test_text_read_by_the_tool_is_judged(self):
        self.pdf.write_bytes(PDF_BYTES)
        with _text(OTHER_MAKER):
            vr = verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER)
        self.assertEqual(vr["confidence"], "wrong")
        with _text(BATTERY_HOLDER):
            vr = verify.recheck_datasheet(str(self.pdf), "1012, 1012C", "Battery Holder", "Keystone")
        self.assertEqual(vr["confidence"], "verified")

    def test_missing_file_and_short_text_give_no_verdict(self):
        with mock.patch.object(executables, "find_executable", return_value=None):
            self.assertIsNone(verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER))
        self.pdf.write_bytes(PDF_BYTES)
        for text in ("", "LM358DR"):
            with self.subTest(text=text), _text(text):
                self.assertIsNone(verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER))

    def test_reader_that_fails_gives_no_verdict(self):
        # whatever the reader raises, the stored verdict stands
        self.pdf.write_bytes(PDF_BYTES)
        for exc in (UnicodeDecodeError("charmap", b"\x9d", 0, 1, "undefined"), AttributeError("strip"),
                    PermissionError("pdftotext")):
            with self.subTest(exc=type(exc).__name__), _text(mock.Mock(side_effect=exc)):
                self.assertIsNone(verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER))

    def test_verdict_step_that_fails_gives_no_verdict(self):
        self.pdf.write_bytes(PDF_BYTES)
        with _text(NAMES_PART), mock.patch.object(verify, "_verdict", side_effect=IndexError("list index")):
            self.assertIsNone(verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER))

    def test_only_a_regular_file_is_read(self):
        read = mock.Mock(return_value=NAMES_PART)
        with _text(read):
            for path in (self.pdf, self.pdf.parent):  # not there; a folder
                self.assertIsNone(verify.recheck_datasheet(str(path), "LM358DR", DESCRIPTION, MANUFACTURER))
        read.assert_not_called()

    def test_reader_is_handed_an_absolute_path(self):
        # pdftotext would take a bare name that begins with a dash for an option
        (self.pdf.parent / "-layout").write_bytes(PDF_BYTES)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.pdf.parent)
        read = mock.Mock(return_value=NAMES_PART)
        with _text(read):
            vr = verify.recheck_datasheet("-layout", "LM358DR", DESCRIPTION, MANUFACTURER)
        self.assertEqual(vr["confidence"], "verified")
        (handed,), _ = read.call_args
        self.assertTrue(os.path.isabs(handed))
        self.assertTrue(os.path.samefile(handed, self.pdf.parent / "-layout"))

    def test_parent_step_after_a_linked_folder_is_taken_as_the_system_does(self):
        """Oracle: the file the system opens for the same path."""
        d = self.pdf.parent
        for folder in ("real/sub", "real/ds", "ds"):
            (d / folder).mkdir(parents=True)
        try:
            os.symlink(d / "real" / "sub", d / "link", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("no symlinks here")
        (d / "ds" / "X.pdf").write_bytes(b"%PDF-1.4 beside the link")
        (d / "real" / "ds" / "X.pdf").write_bytes(b"%PDF-1.4 beside the link's target")
        given = os.path.join(str(d), "link", os.pardir, "ds", "X.pdf")
        with open(given, "rb") as f:
            opened = f.read()
        read = mock.Mock(return_value=NAMES_PART)
        with _text(read):
            verify.recheck_datasheet(given, "LM358DR", DESCRIPTION, MANUFACTURER)
        (handed,), _ = read.call_args
        self.assertEqual(Path(handed).read_bytes(), opened)

    def test_raw_byte_fallback_gives_no_verdict(self):
        # Without pdftotext the text is whatever ASCII the file's first bytes hold. In a
        # compressed PDF that is object syntax, so neither a miss nor a hit there is the page.
        for body in (OTHER_MAKER, NAMES_PART):
            self.pdf.write_bytes(b"%PDF-1.4\n" + body.encode("ascii") + b"\n%%EOF\n")
            with self.subTest(body=body), mock.patch.object(executables, "find_executable", return_value=None):
                self.assertIn(body, verify._extract_pdf_text(str(self.pdf)))
                self.assertIsNone(verify.recheck_datasheet(str(self.pdf), "LM358DR", DESCRIPTION, MANUFACTURER))


def _provider(**over):
    def never(part, out_dir, delay, ctx):
        raise AssertionError(f"{part['mpn']} was fetched again")
    base = dict(NAME="fake", DEFAULT_DELAY=0.0, ID_KEYS=("digikey",), KEY_PRIORITY=("digikey",), SEARCH_KEY="digikey",
                RENAME_PRESENT=False, FAILED_DETAIL_WITH_URL=False, LABELS=LABELS,
                preflight=lambda **kw: {}, authenticate=lambda: {"ctx": "C"}, report_tail=lambda *a: None,
                sync_one_part=never)
    base.update(over)
    return SimpleNamespace(**base)


def _snapshot(folder):
    return sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.iterdir())


class StoredVerdict(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.out = self.d / "datasheets"
        self.out.mkdir()

    def _plant(self, key="LM358DR", verification="verified", file="LM358DR.pdf", **more):
        entry = {"file": file, "manufacturer": MANUFACTURER, "description": DESCRIPTION, "value": "LM358",
                 "datasheet_url": "https://example.com/lm358.pdf", "downloaded_date": "t", "source": "fake",
                 "status": "ok", "references": ["U1"], "size_bytes": len(PDF_BYTES), **more}
        if verification is not None:
            entry["verification"] = verification
        (self.out / file).write_bytes(PDF_BYTES)
        index = {"schematic": "old", "last_sync": "t", "parts": {key: entry}}
        (self.out / "manifest.json").write_text(json.dumps(index, indent=2), encoding="utf-8", newline="\n")
        return entry

    def _sync(self, text, *, bom=None, provider=None, **kwargs):
        """(summary, stderr, the stored entries) of one sync whose PDF text is *text*."""
        from distributor_core.sync import sync_datasheets
        bom_path = self.d / "bom.json"
        bom_path.write_text(json.dumps({"bom": bom or [{"mpn": "LM358DR", "references": ["U1"],
                                                       "value": "LM358", "type": "ic"}]}), encoding="utf-8")
        err = io.StringIO()
        kwargs.setdefault("output_dir", str(self.out))
        with _text(text), redirect_stderr(err), redirect_stdout(io.StringIO()):
            summary = sync_datasheets(provider or _provider(), input_path=str(bom_path), **kwargs)
        parts = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))["parts"]
        return summary, err.getvalue(), parts

    def test_worse_verdict_is_recorded_with_a_warning_and_the_file_is_kept(self):
        self._plant()
        summary, err, parts = self._sync(OTHER_MAKER)
        details = "No MPN, manufacturer, or description keywords found in PDF (0/3 keywords)"
        self.assertEqual((parts["LM358DR"]["verification"], parts["LM358DR"]["verification_details"]),
                         ("wrong", details))
        self.assertEqual([line for line in err.splitlines() if "WARNING" in line],
                         [f"  WARNING: LM358DR: stored datasheet now checks as wrong (was verified) — {details}; "
                          f"the file is kept"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["LM358DR.pdf", "manifest.json"])
        self.assertEqual((self.out / "LM358DR.pdf").read_bytes(), PDF_BYTES)
        self.assertEqual(summary, {"downloaded": 0, "already_present": 1, "failed": 0})
        # The next run finds the verdict it stored: nothing more to say
        _, err, again = self._sync(OTHER_MAKER)
        self.assertEqual(again, parts)
        self.assertNotIn("WARNING", err)

    def test_verdict_short_of_wrong_carries_no_details(self):
        self._plant()
        _, err, parts = self._sync(SAME_MAKER)
        self.assertEqual(parts["LM358DR"]["verification"], "unverified")
        self.assertNotIn("verification_details", parts["LM358DR"])
        self.assertEqual(err.count("WARNING: LM358DR: stored datasheet now checks as unverified (was verified)"), 1)

    def test_same_verdict_changes_nothing_and_says_nothing(self):
        before = self._plant()
        _, err, parts = self._sync(NAMES_PART)
        self.assertEqual(parts["LM358DR"], before)
        self.assertNotIn("WARNING", err)

    def test_better_verdict_is_recorded_and_said_without_a_warning(self):
        for stored, more in (("unverified", {}), ("wrong", {"verification_details": "0/3 keywords"})):
            with self.subTest(stored=stored):
                before = self._plant(verification=stored, **more)
                _, err, parts = self._sync(NAMES_PART)
                before.pop("verification_details", None)
                self.assertEqual(parts["LM358DR"], {**before, "verification": "verified"})
                self.assertNotIn("WARNING", err)
                self.assertEqual([line for line in err.splitlines() if "now checks" in line],
                                 [f"  LM358DR: stored datasheet now checks as verified (was {stored})"])
                _, err, again = self._sync(NAMES_PART)
                self.assertEqual(again, parts)
                self.assertNotIn("now checks", err)

    def test_entry_without_a_verdict_gets_one(self):
        before = self._plant(verification=None)
        _, err, parts = self._sync(SAME_MAKER)
        self.assertEqual(parts["LM358DR"], {**before, "verification": "unverified"})
        self.assertNotIn("now checks", err)

    def test_text_that_cannot_be_read_keeps_the_verdict(self):
        for text in ("", "LM358DR"):
            with self.subTest(text=text):
                before = self._plant()
                _, err, parts = self._sync(text)
                self.assertEqual(parts["LM358DR"], before)
                self.assertNotIn("WARNING", err)

    def test_reader_that_fails_keeps_the_verdict_and_the_run_goes_on(self):
        before = self._plant()
        summary, err, parts = self._sync(mock.Mock(side_effect=UnicodeDecodeError("charmap", b"\x9d", 0, 1, "undefined")))
        self.assertEqual(parts["LM358DR"], before)
        self.assertNotIn("WARNING", err)
        self.assertEqual(summary, {"downloaded": 0, "already_present": 1, "failed": 0})

    def test_verdict_step_that_fails_keeps_the_verdict_and_the_run_goes_on(self):
        before = self._plant()
        with mock.patch.object(verify, "_verdict", side_effect=IndexError("list index")):
            summary, err, parts = self._sync(NAMES_PART)
        self.assertEqual(parts["LM358DR"], before)
        self.assertNotIn("now checks", err)
        self.assertEqual(summary, {"downloaded": 0, "already_present": 1, "failed": 0})

    def test_entry_with_a_manufacturer_of_blanks_does_not_stop_the_run(self):
        before = self._plant(manufacturer="  ")
        summary, err, parts = self._sync(NAMES_PART)
        self.assertEqual(parts["LM358DR"], before)
        self.assertNotIn("now checks", err)
        self.assertEqual(summary, {"downloaded": 0, "already_present": 1, "failed": 0})

    def test_entry_naming_a_folder_is_not_read(self):
        before = self._plant()
        (self.out / "LM358DR.pdf").unlink()
        (self.out / "LM358DR.pdf").mkdir()
        read = mock.Mock(side_effect=AssertionError("a folder was handed to the reader"))
        summary, err, parts = self._sync(read)
        read.assert_not_called()
        self.assertEqual(parts["LM358DR"], before)
        self.assertEqual(summary, {"downloaded": 0, "already_present": 1, "failed": 0})

    def test_file_name_with_a_leading_dash_is_not_handed_over_as_an_option(self):
        self._plant(file="-layout")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.out)
        read = mock.Mock(return_value=OTHER_MAKER)
        _, err, parts = self._sync(read, output_dir=".")
        (handed,), _ = read.call_args
        self.assertTrue(os.path.isabs(handed))
        self.assertTrue(os.path.samefile(handed, self.out / "-layout"))
        self.assertEqual(parts["LM358DR"]["verification"], "wrong")
        self.assertEqual((self.out / "-layout").read_bytes(), PDF_BYTES)

    def test_machine_without_pdftotext_keeps_the_verdict(self):
        from distributor_core.sync import sync_datasheets
        before = self._plant()
        (self.out / "LM358DR.pdf").write_bytes(b"%PDF-1.4\n" + OTHER_MAKER.encode("ascii") + b"\n%%EOF\n")
        mpns = self.d / "mpns.txt"
        mpns.write_text("LM358DR\n", encoding="utf-8")
        err = io.StringIO()
        with mock.patch.object(executables, "find_executable", return_value=None), \
                redirect_stderr(err), redirect_stdout(io.StringIO()):
            sync_datasheets(_provider(), mpn_list=str(mpns), output_dir=str(self.out))
        parts = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))["parts"]
        self.assertEqual(parts["LM358DR"], {**before, "references": []})
        self.assertNotIn("WARNING", err.getvalue())

    def test_dry_run_reads_and_writes_nothing(self):
        self._plant()
        before = _snapshot(self.out)
        read = mock.Mock(side_effect=AssertionError("a dry run read the PDF"))
        for as_json in (False, True):
            summary, err, parts = self._sync(read, dry_run=True, as_json=as_json)
            self.assertEqual(summary["already_present"], ["LM358DR"])
            self.assertNotIn("WARNING", err)
        read.assert_not_called()
        self.assertEqual(_snapshot(self.out), before)
        self.assertEqual(parts["LM358DR"]["verification"], "verified")

    def test_part_known_only_by_a_distributor_number_is_not_checked(self):
        before = self._plant(key="296-1-ND", file="296-1-ND.pdf")
        _, err, parts = self._sync(OTHER_MAKER, bom=[{"mpn": "", "digikey": "296-1-ND", "references": ["U1"],
                                                     "value": "", "type": "ic"}])
        self.assertEqual(parts["296-1-ND"], before)
        self.assertNotIn("WARNING", err)

    def test_field_listing_alternatives_keeps_a_verdict_one_of_them_earns(self):
        before = self._plant(key="1012, 1012C", file="1012.pdf", manufacturer="Keystone",
                             description="Battery Holder")
        _, err, parts = self._sync(BATTERY_HOLDER, bom=[{"mpn": "1012, 1012C", "references": ["U1"],
                                                        "value": "1012", "type": "connector"}])
        self.assertEqual(parts["1012, 1012C"], before)
        self.assertNotIn("WARNING", err)

    def test_renamed_file_is_the_one_checked(self):
        self._plant()
        seen = []

        def text_of(path, *a, **k):
            seen.append((Path(path).name, Path(path).is_file()))
            return OTHER_MAKER
        from distributor_core.sync import sync_datasheets
        mpns = self.d / "mpns.txt"
        mpns.write_text("LM358DR\n", encoding="utf-8")
        with mock.patch.object(verify, "_extract_pdf_text", text_of), \
                redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            sync_datasheets(_provider(RENAME_PRESENT=True), mpn_list=str(mpns), output_dir=str(self.out))
        renamed = "LM358DR_Dual_Operational_Amplifier.pdf"
        self.assertEqual(seen, [(renamed, True)])
        parts = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))["parts"]
        self.assertEqual((parts["LM358DR"]["file"], parts["LM358DR"]["verification"]), (renamed, "wrong"))
        self.assertEqual((self.out / renamed).read_bytes(), PDF_BYTES)

    def test_verdict_is_stored_when_other_parts_are_fetched_in_the_run(self):
        self._plant()
        fetched = []

        def one(part, out_dir, delay, ctx):
            fetched.append(part["mpn"])
            return {"status": "not_found", "error": "none", "manufacturer": "", "description": "",
                    "value": part["value"], "references": part["references"], "last_attempt": "t"}
        summary, err, parts = self._sync(OTHER_MAKER, provider=_provider(sync_one_part=one), bom=[
            {"mpn": "LM358DR", "references": ["U1"], "value": "LM358", "type": "ic"},
            {"mpn": "NE555P", "references": ["U2"], "value": "NE555", "type": "ic"}])
        self.assertEqual(fetched, ["NE555P"])
        self.assertEqual((parts["LM358DR"]["verification"], parts["NE555P"]["status"]), ("wrong", "not_found"))
        self.assertEqual((summary["already_present"], summary["verification_warnings"]), (1, 0))
        self.assertTrue((self.out / "LM358DR.pdf").is_file())

    WITH_A_NEW_PART = [{"mpn": "LM358DR", "references": ["U1"], "value": "LM358", "type": "ic"},
                       {"mpn": "NE555P", "references": ["U2"], "value": "NE555", "type": "ic"}]

    def test_rename_is_recorded_when_the_run_then_stops(self):
        """Oracle: the deep review's own lookup, which takes only the file the manifest names."""
        renamed = "LM358DR_Dual_Operational_Amplifier.pdf"
        for stop in ({"error": "Failed to authenticate"}, KeyboardInterrupt(), OSError("no route")):
            with self.subTest(stop=stop):
                self._plant()
                authenticate = mock.Mock(side_effect=[stop])
                provider = _provider(RENAME_PRESENT=True, authenticate=authenticate)
                try:
                    self._sync(NAMES_PART, provider=provider, bom=self.WITH_A_NEW_PART)
                except (KeyboardInterrupt, OSError):
                    pass
                authenticate.assert_called_once()
                parts = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))["parts"]
                self.assertEqual(parts["LM358DR"]["file"], renamed)
                self.assertEqual(find_pdf(self.out, "LM358DR"), self.out / renamed)
                (self.out / renamed).unlink()

    def test_rename_is_recorded_when_the_scan_itself_is_interrupted(self):
        """Oracle: the file on disk; an interrupt while the renamed file is read again."""
        self._plant()
        with self.assertRaises(KeyboardInterrupt):
            self._sync(mock.Mock(side_effect=KeyboardInterrupt), provider=_provider(RENAME_PRESENT=True))
        parts = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))["parts"]
        self.assertTrue((self.out / parts["LM358DR"]["file"]).is_file())

    def test_changed_verdict_is_recorded_when_authentication_fails(self):
        """Oracle: the PDF text names another part; a stored verdict is not warned about twice."""
        self._plant()
        provider = _provider(authenticate=lambda: {"error": "Failed to authenticate"})
        summary, err, parts = self._sync(OTHER_MAKER, provider=provider, bom=self.WITH_A_NEW_PART)
        self.assertIn("error", summary)
        self.assertEqual((parts["LM358DR"]["verification"], err.count("WARNING")), ("wrong", 1))
        _, err, again = self._sync(OTHER_MAKER, provider=provider, bom=self.WITH_A_NEW_PART)
        self.assertEqual((again, err.count("WARNING")), (parts, 0))

    def test_failed_authentication_with_nothing_changed_writes_no_manifest(self):
        """Oracle: the folder before the run; there is nothing to record."""
        provider = _provider(RENAME_PRESENT=True, authenticate=lambda: {"error": "Failed to authenticate"})
        renamed = "LM358DR_Dual_Operational_Amplifier.pdf"
        self._plant(file=renamed)
        before = _snapshot(self.out)
        self._sync(NAMES_PART, provider=provider, bom=self.WITH_A_NEW_PART)
        self.assertEqual(_snapshot(self.out), before)
        from distributor_core.sync import sync_datasheets
        first = self.d / "first"
        with redirect_stderr(io.StringIO()):
            sync_datasheets(provider, input_path=str(self.d / "bom.json"), output_dir=str(first))
        self.assertEqual(list(first.iterdir()), [])

    def test_dry_run_leaves_a_file_it_would_rename(self):
        """Oracle: the folder before the run; a dry run writes nothing."""
        self._plant()
        before = _snapshot(self.out)
        self._sync(OTHER_MAKER, provider=_provider(RENAME_PRESENT=True), bom=self.WITH_A_NEW_PART, dry_run=True)
        self.assertEqual(_snapshot(self.out), before)

    def test_forced_retry_of_failures_still_checks_and_never_fetches_a_present_part(self):
        self._plant()
        _, err, parts = self._sync(OTHER_MAKER, force=True)
        self.assertEqual(parts["LM358DR"]["verification"], "wrong")
        self.assertEqual(err.count("the file is kept"), 1)


if __name__ == "__main__":
    unittest.main()
