"""Every CLI script runs under ``python3 -I`` (isolated mode).

Isolated mode drops the script directory from ``sys.path``, so a script that
imports its siblings must put its own directory there first.
"""
import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CREDENTIALS = ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET",
                "MOUSER_SEARCH_API_KEY", "ELEMENT14_API_KEY")


def _env():
    env = {k: v for k, v in os.environ.items() if k not in _CREDENTIALS}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _cli_scripts():
    paths = (glob.glob(os.path.join(REPO, "skills", "*", "scripts", "*.py"))
             + glob.glob(os.path.join(REPO, "skills", "kicad", "review", "scripts", "*.py")))
    out = []
    for p in sorted(paths):
        if os.path.basename(p).startswith("test_"):
            continue
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if "__name__ == '__main__'" in text or '__name__ == "__main__"' in text:
            out.append(p)
    return out


class TestIsolatedMode(unittest.TestCase):
    def test_every_cli_imports_under_python_isolated(self):
        scripts = _cli_scripts()
        self.assertGreaterEqual(len(scripts), 42)
        with tempfile.TemporaryDirectory() as tmp:
            for script in scripts:
                with self.subTest(script=os.path.relpath(script, REPO)):
                    r = subprocess.run([sys.executable, "-I", "-B", script, "--help"],
                                       cwd=tmp, env=_env(), capture_output=True,
                                       text=True, timeout=60)
                    self.assertNotIn("ModuleNotFoundError", r.stderr)
                    self.assertNotIn("ImportError", r.stderr)
                    self.assertEqual(r.returncode, 0, r.stderr[-400:])

    def test_relative_script_path_under_python_isolated(self):
        r = subprocess.run([sys.executable, "-I", "-B",
                            os.path.join("skills", "kicad", "scripts", "analyze_thermal.py"),
                            "--help"],
                           cwd=REPO, env=_env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])

    def test_thermal_runs_under_python_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, doc in (("s.json", {"components": [], "nets": {}}),
                              ("p.json", {"footprints": [], "tracks": {}, "zones": []})):
                with open(os.path.join(tmp, name), "w") as f:
                    json.dump(doc, f)
            r = subprocess.run([sys.executable, "-I", "-B",
                                os.path.join(REPO, "skills", "kicad", "scripts", "analyze_thermal.py"),
                                "--schematic", "s.json", "--pcb", "p.json", "--output", "o.json"],
                               cwd=tmp, env=_env(), capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            with open(os.path.join(tmp, "o.json")) as f:
                self.assertEqual(json.load(f)["analyzer_type"], "thermal")


if __name__ == "__main__":
    unittest.main()
