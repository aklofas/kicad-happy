"""The Action entrypoint runs its inline Python isolated from the checked-out workspace."""
import json, os, re, shutil, subprocess, tempfile, unittest
from pathlib import Path

from tools.tests._fixtures import fixture_path, have

ROOT = Path(__file__).resolve().parents[2]
SCH = ('(kicad_sch (version 20231120) (generator "eeschema") '
       '(uuid "11111111-1111-1111-1111-111111111111") (paper "A4") (lib_symbols))\n')


def run_entrypoint(tmp, files, **env):
    """Run action/entrypoint.sh from a copy of the Action in tmp, with `files` as the workspace.
    Returns (CompletedProcess, GITHUB_OUTPUT as a dict)."""
    tmp = Path(tmp)
    ws = tmp / "ws"
    ap = tmp / "action-path"
    (tmp / "t").mkdir(exist_ok=True)
    ws.mkdir(exist_ok=True)
    for rel, text in files.items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "action", ap / "action", ignore=ignore)
    shutil.copytree(ROOT / "skills" / "kicad" / "scripts", ap / "skills" / "kicad" / "scripts", ignore=ignore)
    gh_out, gh_env = tmp / "github_output", tmp / "github_env"
    gh_out.write_text("", encoding="utf-8")
    gh_env.write_text("", encoding="utf-8")
    full_env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "TMPDIR": str(tmp / "t"),
                "ACTION_PATH": str(ap), "GITHUB_OUTPUT": str(gh_out), "GITHUB_ENV": str(gh_env),
                "INPUT_SPICE": "false", "DIGIKEY_CLIENT_ID": "", "DIGIKEY_CLIENT_SECRET": "",
                "ELEMENT14_API_KEY": "", "MOUSER_SEARCH_API_KEY": "", **env}
    r = subprocess.run(["bash", str(ap / "action" / "entrypoint.sh")], cwd=ws, env=full_env,
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    out = {}
    for line in gh_out.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return r, out


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "runs the bash entrypoint")
class EntrypointIsolationTest(unittest.TestCase):
    def test_workspace_json_module_is_not_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sentinel = tmp / "SENTINEL"
            planted = f'open({str(sentinel)!r}, "w").close()\nraise ImportError("planted")\n'
            r, out = run_entrypoint(tmp, {"top.kicad_sch": SCH, "json.py": planted})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(sentinel.exists())
            self.assertIn("Components: 0, Nets: 0", r.stdout)
            self.assertEqual(out["has-critical"], "false")


PCB = '(kicad_pcb (version 20240108) (generator "pcbnew") (general (thickness 1.6)) (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user)))\n'


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "runs the bash entrypoint")
class EntrypointFailedAnalysisTest(unittest.TestCase):
    def test_only_selected_analysis_failed_fails_the_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(Path(tmp), {"top.kicad_sch": ""})
            self.assertEqual(r.returncode, 1)
            self.assertEqual(out["has-critical"], "false")
            self.assertIn("Incomplete review", Path(out["report-path"]).read_text(encoding="utf-8"))

    def test_missing_configured_path_counts_as_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(Path(tmp), {"x": ""}, INPUT_SCHEMATIC="nope.kicad_sch")
            self.assertEqual(r.returncode, 1)
            self.assertIn("Schematic analysis failed", Path(out["report-path"]).read_text(encoding="utf-8"))

    def test_failed_schematic_beside_a_pcb_posts_an_error_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "bin").mkdir()
            curl = tmp / "bin" / "curl"
            curl.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp / "curl.args"}\n', encoding="utf-8")
            curl.chmod(0o755)
            r, out = run_entrypoint(tmp, {"top.kicad_sch": "", "top.kicad_pcb": PCB},
                                    PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                    GITHUB_TOKEN="t", GITHUB_REPOSITORY="o/r", GITHUB_SHA="abc")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('"state":"error"', (tmp / "curl.args").read_text(encoding="utf-8"))
            self.assertIn("pcb-json", out)

    def test_both_selected_analyses_failed_fails_the_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "bin").mkdir()
            curl = tmp / "bin" / "curl"
            curl.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp / "curl.args"}\n', encoding="utf-8")
            curl.chmod(0o755)
            r, out = run_entrypoint(tmp, {"top.kicad_sch": "", "top.kicad_pcb": ""},
                                    PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                    GITHUB_TOKEN="t", GITHUB_REPOSITORY="o/r", GITHUB_SHA="abc")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn('"state":"error"', (tmp / "curl.args").read_text(encoding="utf-8"))
            report = Path(out["report-path"]).read_text(encoding="utf-8")
            self.assertIn("Incomplete review", report)
            self.assertIn("Schematic, PCB analysis failed", report)

    def test_failed_pcb_beside_a_schematic_is_listed_and_does_not_fail_the_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(Path(tmp), {"top.kicad_sch": SCH, "top.kicad_pcb": ""})
            self.assertEqual(r.returncode, 0, r.stderr)
            report = Path(out["report-path"]).read_text(encoding="utf-8")
            self.assertIn("Incomplete review", report)
            self.assertIn("PCB analysis failed", report)
            self.assertNotIn("Schematic analysis failed", report)
            self.assertNotIn("Schematic, ", report)


SIMPLE = fixture_path("simple-project")


def _simple_files():
    return {n: (SIMPLE / n).read_text(encoding="utf-8")
            for n in ("simple.kicad_sch", "simple.kicad_pcb", "simple.kicad_pro")}


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "runs the bash entrypoint")
@unittest.skipUnless(have(SIMPLE / "simple.kicad_pcb"), "needs the simple-project fixture")
class EntrypointPcbSchematicTest(unittest.TestCase):
    def test_pcb_analysis_reads_the_schematic_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(Path(tmp), _simple_files())
            self.assertEqual(r.returncode, 0, r.stderr)
            pcb = json.loads(Path(out["pcb-json"]).read_text(encoding="utf-8"))
            self.assertEqual(pcb["power_net_resolution"]["source"], "schematic")

    def test_base_pcb_reads_the_base_schematic(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            files = _simple_files()
            git = ["git", "-c", "user.name=t", "-c", "user.email=t"]
            origin = tmp / "origin.git"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
            ws = tmp / "ws"
            ws.mkdir()
            for n, text in files.items():
                (ws / n).write_text(text, encoding="utf-8")
            for cmd in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "base"],
                        ["remote", "add", "origin", str(origin)], ["push", "-q", "origin", "main"]):
                subprocess.run(git + cmd, cwd=ws, check=True, capture_output=True)
            r, out = run_entrypoint(tmp, files, INPUT_DIFF_BASE="true", GITHUB_BASE_REF="main")
            self.assertEqual(r.returncode, 0, r.stderr)
            base = Path(out["pcb-json"]).parent / "base" / "pcb.json"
            self.assertTrue(base.is_file(), r.stderr)
            self.assertEqual(json.loads(base.read_text(encoding="utf-8"))["power_net_resolution"]["source"],
                             "schematic")

    def test_failed_schematic_pcb_runs_without_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(Path(tmp), {"top.kicad_sch": "", "top.kicad_pcb": PCB})
            self.assertEqual(r.returncode, 0, r.stderr)
            pcb = json.loads(Path(out["pcb-json"]).read_text(encoding="utf-8"))
            self.assertEqual(pcb["power_net_resolution"]["source"], "heuristic")
            self.assertNotIn("PCB analysis failed", Path(out["report-path"]).read_text(encoding="utf-8"))

    def _base_repo(self, tmp, base_files, head_files):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t"]
        origin = tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        ws = tmp / "ws"
        ws.mkdir()
        for n, text in base_files.items():
            (ws / n).write_text(text, encoding="utf-8")
        for cmd in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "base"],
                    ["remote", "add", "origin", str(origin)], ["push", "-q", "origin", "main"]):
            subprocess.run(git + cmd, cwd=ws, check=True, capture_output=True)
        return run_entrypoint(tmp, head_files, INPUT_DIFF_BASE="true", GITHUB_BASE_REF="main")

    def test_pcb_diff_is_skipped_when_only_the_head_schematic_analyzed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            head = _simple_files()
            base = {**head, "simple.kicad_sch": ""}
            r, out = self._base_repo(tmp, base, head)
            self.assertEqual(r.returncode, 0, r.stderr)
            outdir = Path(out["pcb-json"]).parent
            self.assertFalse((outdir / "diff_pcb.json").exists())
            self.assertIn("::notice::PCB diff skipped", r.stdout)

    def test_base_pcb_ignores_its_schematic_when_the_head_had_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = _simple_files()
            head = {**base, "simple.kicad_sch": ""}
            r, out = self._base_repo(tmp, base, head)
            outdir = Path(out["pcb-json"]).parent
            pcb = json.loads((outdir / "base" / "pcb.json").read_text(encoding="utf-8"))
            self.assertEqual(pcb["power_net_resolution"]["source"], "heuristic")
            self.assertNotIn("PCB diff skipped", r.stdout)


def detect(tmp, files, schematic="", pcb=""):
    """Source action/detect_project.sh as entrypoint.sh does, in a workspace of empty `files`.
    Returns (CompletedProcess, schematic, pcb)."""
    for rel in files:
        p = Path(tmp) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("", encoding="utf-8")
    r = subprocess.run(["bash", "-c", 'set -euo pipefail; SCHEMATIC="$2"; PCB="$3"; . "$1"; '
                        'printf "%s\\n" "$SCHEMATIC" "$PCB"', "_",
                        str(ROOT / "action" / "detect_project.sh"), schematic, pcb],
                       cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=60)
    sch, board = r.stdout.splitlines() if r.returncode == 0 else ("", "")
    return r, sch, board


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "runs the bash entrypoint")
class DetectProjectTest(unittest.TestCase):
    """Oracle: the selection order documented in github-action.md, "Which files are reviewed"."""

    def _picks(self, files, want_sch, want_pcb, **inputs):
        with tempfile.TemporaryDirectory() as tmp:
            r, got_sch, got_pcb = detect(tmp, files, **inputs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((got_sch, got_pcb), (want_sch, want_pcb))

    def _stops(self, files, listed, needs, **inputs):
        with tempfile.TemporaryDirectory() as tmp:
            r, _, _ = detect(tmp, files, **inputs)
        self.assertEqual(r.returncode, 1, r.stdout)
        first, *rest = r.stderr.splitlines()
        self.assertTrue(first.startswith("::error::"), first)
        self.assertIn(needs, first)
        self.assertEqual(rest, listed)

    def test_repository_without_kicad_files_warns_and_passes(self):
        for files in (["README.md"], ["x.kicad_pro"], ["backups/old.kicad_sch", "backup/old.kicad_pcb"]):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                r, out = run_entrypoint(tmp, dict.fromkeys(files, ""))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("::warning::No KiCad files found", r.stdout)
                self.assertNotIn("::error::", r.stdout + r.stderr)
                self.assertEqual(out, {"findings-count": "0", "has-critical": "false"})

    def test_pcb_only_repository_stops_and_lists_the_pcbs(self):
        needs = "'schematic' or 'pcb'"
        self._stops(["b.kicad_pcb"], ["./b.kicad_pcb"], needs)
        self._stops(["b.kicad_pcb", "a/a.kicad_pcb"], ["./a/a.kicad_pcb", "./b.kicad_pcb"], needs)

    def test_several_schematics_stop_and_list_every_candidate(self):
        self._stops(["a/a.kicad_sch", "b/b.kicad_sch", "b/b.kicad_pcb"],
                    ["./a/a.kicad_sch", "./b/b.kicad_pcb", "./b/b.kicad_sch"], "'schematic' or 'pcb'")

    def test_only_pcb_beside_the_schematic_is_taken_whatever_its_name(self):
        self._picks(["p.kicad_pro", "p.kicad_sch", "z.kicad_pcb"], "./p.kicad_sch", "./z.kicad_pcb")
        self._picks(["p.kicad_sch", "z.kicad_pcb"], "p.kicad_sch", "./z.kicad_pcb", schematic="p.kicad_sch")
        self._picks(["p.kicad_sch"], "./p.kicad_sch", "")

    def test_pcb_with_the_schematics_name_is_taken_among_several(self):
        two = ["p.kicad_sch", "p.kicad_pcb", "a.kicad_pcb"]
        self._picks(["p.kicad_pro", *two], "./p.kicad_sch", "./p.kicad_pcb")
        self._picks(two, "./p.kicad_sch", "./p.kicad_pcb")
        self._picks(two, "p.kicad_sch", "./p.kicad_pcb", schematic="p.kicad_sch")
        self._picks(["a/a.kicad_sch", "b/b.kicad_sch", "b/b.kicad_pcb", "b/a panel.kicad_pcb"],
                    "b/b.kicad_sch", "b/b.kicad_pcb", schematic="b/b.kicad_sch")

    def test_several_pcbs_without_the_schematics_name_stop(self):
        files = ["p.kicad_pro", "p.kicad_sch", "y.kicad_pcb", "z z.kicad_pcb"]
        listed = ["./y.kicad_pcb", "./z z.kicad_pcb"]
        self._stops(files, listed, "'pcb' input")
        self._stops(files, listed, "'pcb' input", schematic="p.kicad_sch")

    def test_missing_schematic_beside_several_pcbs_is_named_first(self):
        files = ["p.kicad_pcb", "a.kicad_pcb"]
        self._stops(files, ["./a.kicad_pcb", "./p.kicad_pcb"],
                    "::error::Schematic not found: renamed.kicad_sch; correct the 'schematic' input",
                    schematic="renamed.kicad_sch")

    def test_missing_schematic_still_finds_its_pcb(self):
        # entrypoint.sh reports the missing schematic and reviews the PCB
        self._picks(["z.kicad_pcb"], "p.kicad_sch", "./z.kicad_pcb", schematic="p.kicad_sch")
        self._picks(["p.kicad_pcb", "a.kicad_pcb"], "p.kicad_sch", "./p.kicad_pcb", schematic="p.kicad_sch")

    def test_autosave_pcb_is_not_a_candidate(self):
        saved = ["p.kicad_sch", "z.kicad_pcb", "_autosave-z.kicad_pcb"]
        for inputs in ({}, {"schematic": "./p.kicad_sch"}):
            with self.subTest(inputs=inputs):
                self._picks(saved, "./p.kicad_sch", "./z.kicad_pcb", **inputs)
        self._stops([*saved, "y.kicad_pcb"], ["./y.kicad_pcb", "./z.kicad_pcb"], "'pcb' input")
        self._picks(["p.kicad_sch", "p.kicad_pcb", "_autosave-p.kicad_pcb"], "./p.kicad_sch", "./p.kicad_pcb")
        self._picks(["p.kicad_sch", "_autosave-p.kicad_pcb"], "./p.kicad_sch", "")

    def test_autosave_pcb_alone_leaves_a_schematic_only_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = run_entrypoint(tmp, {"p.kicad_sch": SCH, "_autosave-p.kicad_pcb": PCB})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("PCB: not found", r.stdout)
            self.assertIn("schematic-json", out)
            self.assertNotIn("pcb-json", out)

    def test_pcb_input_wins(self):
        files = ["p.kicad_sch", "p.kicad_pcb", "y.kicad_pcb", "z.kicad_pcb"]
        self._picks(files, "./p.kicad_sch", "z.kicad_pcb", pcb="z.kicad_pcb")
        self._picks(files, "p.kicad_sch", "z.kicad_pcb", schematic="p.kicad_sch", pcb="z.kicad_pcb")
        self._picks(files[1:], "", "z.kicad_pcb", pcb="z.kicad_pcb")


class EntrypointStaticTest(unittest.TestCase):
    def test_no_inline_python_reads_the_workspace(self):
        for name in ("entrypoint.sh", "diff_base.sh", "detect_project.sh"):
            text = (ROOT / "action" / name).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"python3 -c\b", text), [], name)
        text = (ROOT / "action" / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"python3 -I -c ", text)), 12)
