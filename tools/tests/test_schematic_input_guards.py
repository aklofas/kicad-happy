"""Recursive, empty and missing inputs: a sheet that includes its own ancestor, or an empty or
missing sub-sheet, is skipped with a diagnostic; a sheet file named with backslashes loads; an
empty top-level input is a usage error (exit 2); a KiCad 5 .pro resolves to its sibling
schematic; a coordinate or track width that is not a finite number is read as 0, and a pad corner
ratio that is a word as 0.25, with one diagnostic."""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from tools.tests._fixtures import fixture_path, have

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
FX = fixture_path("simple-project")


def _limit_memory():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (4 * 1024 ** 3, 4 * 1024 ** 3))
    except (ImportError, ValueError, OSError):
        pass


def _run(script, *args, cwd):
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True,
                          text=True, encoding="utf-8", cwd=cwd, env=env, timeout=120,
                          preexec_fn=_limit_memory if os.name == "posix" else None)


def _with_sheet(base, sheet_file, uuid="99999999-0000-0000-0000-000000000001"):
    """The simple fixture plus one (sheet ...) block naming *sheet_file*."""
    tail = base.rindex("\t(sheet_instances")
    block = f'''\t(sheet (at 50 50) (size 20 20) (uuid "{uuid}")
\t\t(property "Sheetname" "Sub" (at 50 49 0) (effects (font (size 1.27 1.27))))
\t\t(property "Sheetfile" "{sheet_file}" (at 50 71 0) (effects (font (size 1.27 1.27))))
\t\t(pin "IN" input (at 50 55 180) (uuid "99999999-0000-0000-0000-0000000000a1") (effects (font (size 1.27 1.27))))
\t\t(instances (project "simple" (path "/11111111-1111-1111-1111-111111111111" (page "2"))))
\t)
'''
    return base[:tail] + block + base[tail:]


@unittest.skipUnless(have(FX), "harness fixtures not present")
class SheetGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = (FX / "simple.kicad_sch").read_text(encoding="utf-8")

    def _analyze(self, tmp, root):
        out = os.path.join(tmp, "out.json")
        t0 = time.monotonic()
        r = _run("analyze_schematic.py", root, "-o", out, cwd=tmp)
        self.assertLess(time.monotonic() - t0, 60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertNotIn("Traceback", r.stderr)
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def test_self_referencing_sheet_terminates_with_one_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "self_ref.kicad_sch")
            Path(root).write_text(_with_sheet(self.base, "self_ref.kicad_sch"), encoding="utf-8")
            d = self._analyze(tmp, root)
        effects = [x for x in d["diagnostics"] if x["effect"] == "recursive sheet skipped"]
        self.assertEqual(len(effects), 1, d["diagnostics"])
        self.assertEqual(effects[0]["source"], "schematic.hierarchy.parse_all_sheets")
        self.assertGreater(len(d["components"]), 0)

    def test_mutual_recursion_terminates_with_one_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "mutual.kicad_sch")
            Path(root).write_text(_with_sheet(self.base, "b.kicad_sch"), encoding="utf-8")
            Path(tmp, "b.kicad_sch").write_text(
                _with_sheet(self.base, "mutual.kicad_sch", uuid="99999999-0000-0000-0000-000000000002"),
                encoding="utf-8")
            d = self._analyze(tmp, root)
        effects = [x for x in d["diagnostics"] if x["effect"] == "recursive sheet skipped"]
        self.assertEqual(len(effects), 1, d["diagnostics"])

    def test_empty_sub_sheet_is_skipped_with_a_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "empty_sub.kicad_sch")
            Path(root).write_text(_with_sheet(self.base, "child.kicad_sch"), encoding="utf-8")
            Path(tmp, "child.kicad_sch").write_text("", encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual([(x["source"], x["effect"]) for x in d["diagnostics"]],
                         [("schematic.hierarchy.parse_all_sheets", "empty sheet skipped")])

    def test_empty_sub_sheet_whitespace_only_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "ws_sub.kicad_sch")
            Path(root).write_text(_with_sheet(self.base, "child.kicad_sch"), encoding="utf-8")
            Path(tmp, "child.kicad_sch").write_text(" \r\n\t\n", encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual([x["effect"] for x in d["diagnostics"]], ["empty sheet skipped"])

    def test_sheet_instanced_twice_still_expands_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            single = os.path.join(tmp, "single.kicad_sch")
            Path(single).write_text(self.base, encoding="utf-8")
            child = self._analyze(tmp, single)
            root = os.path.join(tmp, "twice.kicad_sch")
            text = _with_sheet(self.base, "child.kicad_sch")
            text = _with_sheet(text, "child.kicad_sch", uuid="99999999-0000-0000-0000-000000000002")
            Path(root).write_text(text, encoding="utf-8")
            Path(tmp, "child.kicad_sch").write_text(self.base, encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual(d["diagnostics"], [])
        self.assertEqual(len(d["sheets"]), 3)
        self.assertEqual(len(d["components"]), 3 * len(child["components"]))

    def test_missing_sub_sheet_is_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "missing_sub.kicad_sch")
            text = _with_sheet(self.base, "absent.kicad_sch")
            text = _with_sheet(text, "absent.kicad_sch", uuid="99999999-0000-0000-0000-000000000002")
            Path(root).write_text(text, encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual(d["diagnostics"], [{
            "source": "schematic.hierarchy.parse_all_sheets", "exception": "FileNotFoundError",
            "message": "sheet file absent.kicad_sch named in missing_sub.kicad_sch does not exist",
            "effect": "missing sheet skipped"}])
        self.assertGreater(len(d["components"]), 0)

    def test_missing_sheet_below_a_sheet_instanced_twice_is_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "twice.kicad_sch")
            text = _with_sheet(self.base, "child.kicad_sch")
            text = _with_sheet(text, "child.kicad_sch", uuid="99999999-0000-0000-0000-000000000002")
            Path(root).write_text(text, encoding="utf-8")
            Path(tmp, "child.kicad_sch").write_text(
                _with_sheet(self.base, "absent.kicad_sch", uuid="99999999-0000-0000-0000-000000000003"),
                encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual([(x["effect"], x["message"]) for x in d["diagnostics"]],
                         [("missing sheet skipped",
                           "sheet file absent.kicad_sch named in child.kicad_sch does not exist")])
        self.assertEqual(len(d["sheets"]), 3)

    def test_sheet_file_written_with_backslashes_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            single = os.path.join(tmp, "single.kicad_sch")
            Path(single).write_text(self.base, encoding="utf-8")
            child = self._analyze(tmp, single)
            os.mkdir(os.path.join(tmp, "sub"))
            Path(tmp, "sub", "child.kicad_sch").write_text(self.base, encoding="utf-8")
            root = os.path.join(tmp, "backslash.kicad_sch")
            # the file holds sub\\child.kicad_sch, the s-expression escape of one backslash
            Path(root).write_text(_with_sheet(self.base, "sub\\\\child.kicad_sch"), encoding="utf-8")
            d = self._analyze(tmp, root)
        self.assertEqual(d["diagnostics"], [])
        self.assertEqual(len(d["components"]), 2 * len(child["components"]))
        self.assertEqual(len(d["sheets"]), 2)

    def test_acyclic_fixture_has_no_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._analyze(tmp, str(FX / "simple.kicad_sch"))
        self.assertEqual(d["diagnostics"], [])


@unittest.skipUnless(have(FX), "harness fixtures not present")
class RootInputTest(unittest.TestCase):
    def _usage_error(self, script, path, needle):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(script, path, "-o", os.path.join(tmp, "out.json"), cwd=tmp)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("usage:", r.stderr)
        self.assertIn(needle, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def _file(self, tmp, name, data):
        p = os.path.join(tmp, name)
        Path(p).write_bytes(data)
        return p

    def test_empty_inputs_are_usage_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._usage_error("analyze_schematic.py", self._file(tmp, "e.kicad_sch", b""), "file is empty")
            self._usage_error("analyze_schematic.py", self._file(tmp, "e.sch", b""), "file is empty")
            self._usage_error("analyze_pcb.py", self._file(tmp, "e.kicad_pcb", b""), "file is empty")

    def test_whitespace_only_input_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._usage_error("analyze_schematic.py", self._file(tmp, "w.kicad_sch", b" \r\n\t\n"),
                              "file is empty")

    def test_kicad5_pro_resolves_to_the_sibling_schematic(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "board.pro").write_text("update=0\n", encoding="utf-8")
            Path(tmp, "board.kicad_sch").write_bytes((FX / "simple.kicad_sch").read_bytes())
            out = os.path.join(tmp, "out.json")
            r = _run("analyze_schematic.py", os.path.join(tmp, "board.pro"), "-o", out, cwd=tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Resolved from board.pro", r.stderr)
            with open(out, encoding="utf-8") as f:
                self.assertGreater(len(json.load(f)["components"]), 0)

    def test_kicad5_pro_without_a_sibling_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            pro = self._file(tmp, "lonely.pro", b"update=0\n")
            self._usage_error("analyze_schematic.py", pro, "lonely.sch")
            self._usage_error("analyze_pcb.py", pro, "lonely.kicad_pcb")


def _strict_json(text):
    def refuse(name):
        raise ValueError(f"non-standard JSON constant {name}")
    return json.loads(text, parse_constant=refuse)


def _parse_diagnostics(d):
    """The records about the input's values; the board's zone is also saved unfilled."""
    return [x for x in d["diagnostics"] if x["exception"] != "ZonesNotFilled"]


@unittest.skipUnless(have(FX), "harness fixtures not present")
class NonFiniteCoordinateTest(unittest.TestCase):
    def _run_one(self, script, name, text, source, effect="points read as 0"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            Path(path).write_text(text, encoding="utf-8")
            out = os.path.join(tmp, "out.json")
            r = _run(script, path, "-o", out, cwd=tmp)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            self.assertNotIn("Traceback", r.stderr)
            d = _strict_json(Path(out).read_text(encoding="utf-8"))
        hits = [x for x in d["diagnostics"] if x["effect"] == effect]
        self.assertEqual(len(hits), 1, d["diagnostics"])
        self.assertEqual(hits[0]["source"], source)
        return d, hits[0]

    def test_nan_symbol_position_is_read_as_zero_with_one_diagnostic(self):
        base = (FX / "simple.kicad_sch").read_text(encoding="utf-8")
        at = '(lib_id "Device:R")\n\t\t(at 134.62 72.39 0)'
        self.assertIn(at, base)
        d, diag = self._run_one("analyze_schematic.py", "nan.kicad_sch",
                                base.replace(at, at.replace("134.62", "nan")),
                                "schematic.pipeline.analyze_schematic")
        self.assertIn("invalid coordinate (at nan 72.39 0)", diag["message"])
        r1 = [c for c in d["components"] if c["reference"] == "R1"]
        self.assertEqual(len(r1), 1)
        self.assertEqual(r1[0]["x"], 0)

    def test_nan_segment_start_is_read_as_zero_with_one_diagnostic(self):
        base = (FX / "simple.kicad_pcb").read_text(encoding="utf-8")
        seg = "(segment\n\t\t(start 130 100)"
        self.assertIn(seg, base)
        _d, diag = self._run_one("analyze_pcb.py", "nan.kicad_pcb",
                                 base.replace(seg, seg.replace("130", "nan")),
                                 "pcb.pipeline.read_board")
        self.assertIn("invalid coordinate (start nan 100)", diag["message"])

    def test_bad_track_width_and_overflowing_point_are_read_as_zero(self):
        """kicad-cli 10.0.8 refuses each of these boards; the analyzer reads the value as 0."""
        base = (FX / "simple.kicad_pcb").read_text(encoding="utf-8")
        seg = "(segment\n\t\t(start 130 100)\n\t\t(end 140 100)\n\t\t(width 0.25)"
        self.assertIn(seg, base)
        for bad in ("nan", "inf", "1e400", "1.2.3"):
            with self.subTest(width=bad):
                _d, diag = self._run_one("analyze_pcb.py", "w.kicad_pcb",
                                         base.replace(seg, seg.replace("0.25", bad)),
                                         "pcb.pipeline.read_board", effect="values read as 0")
                self.assertIn(f"invalid number (width {bad}) read as 0 (1 value(s))",
                              diag["message"])
        for bad in ("1e400", "1.2.3"):
            with self.subTest(start=bad):
                _d, diag = self._run_one("analyze_pcb.py", "s.kicad_pcb",
                                         base.replace(seg, seg.replace("130", bad, 1)),
                                         "pcb.pipeline.read_board")
                self.assertIn(f"invalid coordinate (start {bad} 100)", diag["message"])

    def test_word_as_corner_ratio_is_read_as_the_default_with_one_diagnostic(self):
        base = (FX / "simple.kicad_pcb").read_text(encoding="utf-8")
        rratio = "(roundrect_rratio 0.25)"
        self.assertIn(rratio, base)
        d, diag = self._run_one("analyze_pcb.py", "rr.kicad_pcb",
                                base.replace(rratio, "(roundrect_rratio abc)", 1),
                                "pcb.reader.extract_footprints", effect="corner ratio read as 0.25")
        self.assertEqual(diag["message"], "R1 pad 1: roundrect_rratio 'abc' is not a number")
        self.assertEqual(len(_parse_diagnostics(d)), 1)

    def test_non_finite_corner_ratio_is_reported_by_the_parser_only(self):
        base = (FX / "simple.kicad_pcb").read_text(encoding="utf-8")
        for bad in ("nan", "inf"):
            with self.subTest(rratio=bad):
                d, _diag = self._run_one("analyze_pcb.py", "rr.kicad_pcb",
                                         base.replace("(roundrect_rratio 0.25)",
                                                      f"(roundrect_rratio {bad})", 1),
                                         "pcb.pipeline.read_board", effect="values read as 0")
                self.assertEqual(len(_parse_diagnostics(d)), 1)


if __name__ == "__main__":
    unittest.main()
