"""Every command-line script writes UTF-8 to a pipe under a legacy code page (Windows cp1252)."""
import io
import os
import re
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MAIN = re.compile(r'^if __name__ == ["\']__main__["\']:', re.M)
# A library module whose __main__ block is a debug aid that takes a file, not --help.
NOT_A_CLI = {"skills/kicad/scripts/kicad_core/sexp.py"}


def entry_points():
    for path in sorted((REPO / "skills").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        if path.name.startswith("test_") or rel in NOT_A_CLI:
            continue
        if MAIN.search(path.read_text(encoding="utf-8")):
            yield rel


class Cp1252Pipe(unittest.TestCase):
    def test_help_is_utf8_under_cp1252(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
        for rel in entry_points():
            with self.subTest(script=rel):
                r = subprocess.run([sys.executable, str(REPO / rel), "--help"],
                                   capture_output=True, env=env, timeout=60, cwd=REPO)
                err = r.stderr.decode("utf-8", "replace")
                self.assertEqual(r.returncode, 0, err[-400:])
                r.stdout.decode("utf-8")
                r.stderr.decode("utf-8")

    def test_smoke_script_help_is_usage_and_runs_no_test(self):
        script = REPO / "skills" / "datasheets" / "scripts" / "_smoke_v14_roundtrip.py"
        for args, code in ((["--help"], 0), (["--unknown"], 2), ([], 0)):
            with self.subTest(args=args):
                r = subprocess.run([sys.executable, str(script), *args], capture_output=True, timeout=60, cwd=REPO,
                                   env=dict(os.environ, PYTHONIOENCODING="cp1252:strict"))
                out = r.stdout.decode("utf-8")
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertEqual("PASS" in out, not args)
                self.assertEqual("usage:" in out + r.stderr.decode("utf-8"), bool(args))

    def test_non_cp1252_text_reaches_the_pipe(self):
        code = ("import sys; sys.path.insert(0, %r); from kicad_core.cli import utf8_stdio; "
                "utf8_stdio(); print('\\u2192 \\u03a9 \\u2264'); "
                "print('\\u2014', file=sys.stderr)" % str(REPO / "skills" / "kicad" / "scripts"))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60,
                           env=dict(os.environ, PYTHONIOENCODING="cp1252:strict"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.decode("utf-8").strip(), "→ Ω ≤")
        self.assertEqual(r.stderr.decode("utf-8").strip(), "—")

    def test_every_entry_point_sets_utf8_stdio(self):
        # A new script must not reintroduce the cp1252 crash: its __main__ block
        # calls utf8_stdio() or reconfigures both streams itself.
        for rel in entry_points():
            with self.subTest(script=rel):
                text = (REPO / rel).read_text(encoding="utf-8")
                block = text[MAIN.search(text).end():]
                self.assertTrue("utf8_stdio()" in block or
                                ("sys.stdout, sys.stderr" in block and "reconfigure(" in block),
                                rel)


class InlineStdoutSetup(unittest.TestCase):
    def test_inline_copies_write_lf(self):
        for rel in entry_points():
            text = (REPO / rel).read_text(encoding="utf-8")
            block = text[MAIN.search(text).end():]
            if "utf8_stdio()" in block:
                continue
            with self.subTest(script=rel):
                self.assertIn('{"newline": "\\n"}', block)

    def test_inline_copy_reconfigures_crlf_stream(self):
        src = (REPO / "skills/datasheets/scripts/merge_results.py").read_text(encoding="utf-8")
        block = src[MAIN.search(src).end():].split("\n    sys.exit", 1)[0]
        buf = io.BytesIO()
        w = io.TextIOWrapper(buf, encoding="utf-8", newline="\r\n")
        with mock.patch.object(sys, "stdout", w), mock.patch.object(sys, "stderr", io.StringIO()):
            exec(block.replace("\n    ", "\n").lstrip(), {"sys": sys})
            print("a")
            w.flush()
        self.assertEqual(buf.getvalue(), b"a\n")


class StdoutLineEndings(unittest.TestCase):
    def _run(self, helper, encoding, text, newline="\r\n"):
        sys.path.insert(0, str(REPO / "skills" / "kicad" / "scripts"))
        try:
            from kicad_core import cli
        finally:
            sys.path.pop(0)
        buf = io.BytesIO()
        w = io.TextIOWrapper(buf, encoding=encoding, newline=newline)
        e = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline=newline)
        with mock.patch.object(sys, "stdout", w), mock.patch.object(sys, "stderr", e):
            getattr(cli, helper)()
            print(text)
            w.flush()
        return buf.getvalue(), w

    def test_crlf_stream_becomes_lf(self):
        for helper in ("utf8_stdio", "utf8_text_stdout"):
            with self.subTest(helper=helper):
                self.assertEqual(self._run(helper, "utf-8", "a")[0], b"a\n")

    def test_cp1252_crlf_stream_becomes_utf8_lf(self):
        for helper in ("utf8_stdio", "utf8_text_stdout"):
            with self.subTest(helper=helper):
                self.assertEqual(self._run(helper, "cp1252", "\u03a9")[0], b"\xce\xa9\n")

    def test_subprocess_stdout_is_lf(self):
        code = ("import sys; sys.path.insert(0, %r); from kicad_core.cli import utf8_stdio; "
                "utf8_stdio(); print('a')" % str(REPO / "skills" / "kicad" / "scripts"))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
        self.assertEqual(r.stdout, b"a\n")

    def test_lf_utf8_stream_unchanged(self):
        out, w = self._run("utf8_stdio", "utf-8", "a", newline=None)
        self.assertEqual(out, b"a\n")
        self.assertEqual((w.encoding, w.errors), ("utf-8", "strict"))

    def test_stream_without_reconfigure_is_left_alone(self):
        sys.path.insert(0, str(REPO / "skills" / "kicad" / "scripts"))
        try:
            from kicad_core import cli
        finally:
            sys.path.pop(0)
        with mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            cli.utf8_stdio()
            cli.utf8_text_stdout()


if __name__ == "__main__":
    unittest.main()
