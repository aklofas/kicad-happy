"""LTspice backend: .meas dialect, result parsing, .log location and encoding, Wine.

No LTspice and no Wine runs here. Each test's docstring says what its expected values rest on:
- "reported LTspice 26.1.1 line": statements and log lines a user posted from
  LTspice 26.1.1 on Windows;
- "format-derived": the line shapes of native LTspice 26.0.2 and 24.0.12 logs (a space
  before "=", two spaces before AT, MAX(...)= FROM/TO, the FAIL'ed line), with our
  names and numbers;
- "analytic": the circuit's own value;
- "native LTspice log": the log a user recorded of DECK_A with LTspice 26.2.1 on Windows;
- "reported under Wine": what a contributor measured with LTspice 26.2.1 under Wine.
"""
import cmath, math, os, posixpath, re, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "skills" / "spice" / "scripts", ROOT / "skills" / "emc" / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import spice_simulator as S  # noqa: E402
import emc_spice  # noqa: E402
from spice_templates import SpiceTestbench  # noqa: E402

RECORDED = Path(__file__).resolve().parent / "fixtures" / "ltspice"


def _parse(text, meas=None, raw=None, analysis=("ac", "dec 20 1k 100Meg")):
    """Results read from a log beside the output file; meas renders a block first."""
    backend = S.LtspiceBackend()
    if meas is not None:
        backend.format_measurement_block([analysis], meas, "x.out")
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "x.log").write_bytes(raw if raw is not None else text.encode("utf-8"))
        return backend.parse_results(os.path.join(tmp, "x.out"), "", "")


REPORTED = ("fc: db(V(out))=-3 AT 15877.7527342\n"
            "g1k: mag(V(out))=(-0.0171115043446dB,0°) at 1000\n"
            "fc_sim: mag(V(out))=0.70711 AT 15915.3586193\n")
G1K = 10 ** (-0.0171115043446 / 20)


class ReportedLinesTest(unittest.TestCase):
    def test_when_reads_the_crossing_and_find_the_logged_value(self):
        """Reported LTspice 26.1.1 lines: a WHEN is its AT value, a vdb() FIND the logged dB."""
        got = _parse(REPORTED, [("fc", "when", "vdb(out)", "-3"), ("g1k", "find", "vdb(out)", "at=1k"),
                                ("fc_sim", "when", "vm(out)", "0.70711")])
        self.assertEqual(got, {"fc": 15877.7527342, "g1k": -0.0171115043446, "fc_sim": 15915.3586193})

    def test_vm_find_reads_linear_magnitude(self):
        """Reported LTspice 26.1.1 line; the linear value is 10^(dB/20) (analytic)."""
        got = _parse(REPORTED, [("g1k", "find", "vm(out)", "at=1k")])
        self.assertEqual(list(got), ["g1k"])
        self.assertAlmostEqual(got["g1k"], G1K, places=12)

    def test_vdb_is_db_in_when_and_mag_elsewhere(self):
        """Reported LTspice 26.1.1 lines: the two statements that LTspice accepted."""
        block = S.LtspiceBackend().format_measurement_block(
            [("ac", "dec 100 1 100Meg")],
            [("fc", "when", "vdb(out)", "-3"), ("g1k", "find", "vdb(out)", "at=1k")], "x.out")
        self.assertEqual(block.splitlines(), [".ac dec 100 1 100Meg", ".meas ac fc when db(V(out))=-3",
                                              ".meas ac g1k find mag(V(out)) at=1k"])


class NativeShapesTest(unittest.TestCase):
    def test_expression_threshold_and_spacing(self):
        """Format-derived: WHEN with an expression threshold, AC and transient FIND / MAX shapes."""
        got = _parse("f3: mag(V(o))=50/sqrt(2)  AT 4689770.37936\n"
                     "g: mag(V(o)) =(33.9768787662dB,0°) at 100\n"
                     "gmax: MAX(mag(V(o)) )=(33.9769343687dB,0°) FROM 10 TO 100000\n"
                     "vpk: MAX(v(out) )=1.69384336472 FROM 0.001 TO 0.004\n"
                     "vat: V(out) =0.249760389328 at 0.00125\n")
        self.assertEqual(sorted(got), ["f3", "g", "gmax", "vat", "vpk"])
        self.assertEqual(got["f3"], 4689770.37936)
        self.assertAlmostEqual(got["g"], 10 ** (33.9768787662 / 20), places=9)
        self.assertAlmostEqual(got["gmax"], 10 ** (33.9769343687 / 20), places=9)
        self.assertEqual(got["vpk"], 1.69384336472)
        self.assertEqual(got["vat"], 0.249760389328)
        # a vdb() measurement outside an AC analysis is logged as a plain magnitude
        got = _parse("vat: mag(V(out)) =0.249760389328 at 0.00125\n",
                     [("vat", "find", "vdb(out)", "at=1.25m")], analysis=("tran", "1u 4m"))
        self.assertAlmostEqual(got["vat"], 20 * math.log10(0.249760389328), places=12)

    def test_failed_measurement_is_none_never_its_threshold(self):
        """Format-derived: the FAIL'ed line of a native LTspice 24.0.12 log."""
        fail = 'Measurement "nohit" FAIL\'ed\n'
        meas = [("nohit", "when", "vdb(out)", "10")]
        self.assertEqual(_parse(fail), {"nohit": None})
        self.assertEqual(_parse(fail, meas), {"nohit": None})
        # a WHEN line without its crossing point has no result: the 10 is the threshold
        self.assertEqual(_parse(fail + "nohit: db(V(out))=10\n", meas), {"nohit": None})
        self.assertEqual(_parse("nohit: db(V(out))=10\n", meas), {})

    def test_complex_value_is_not_a_number(self):
        """Format-derived, with the complex value a user reported from LTspice 26.1.1."""
        line = "g: db(V(out))=(-5.267dB,-91.8°) at 1000\n"
        for meas in (None, [("g", "find", "v(out)", "at=1k")], [("g", "find", "vdb(out)", "at=1k")]):
            with self.subTest(meas=meas):
                self.assertEqual(_parse(line, meas), {})

    def test_number_too_large_for_a_float_is_missing(self):
        """Format-derived: the native line shapes, with numbers no float can hold."""
        log = ("a: mag(V(out))=(1e5dB,0°) at 1000\nb: mag(V(out))=(0dB,1e999°) at 1\n"
               "c: V(out) =1e999 at 1\nd: mag(V(out))=(1e999dB,0°) at 1\ne: mag(V(out))=1 AT 1e999\n")
        self.assertEqual(_parse(log), {})
        meas = [("a", "find", "vm(out)", "at=1k"), ("b", "find", "vm(out)", "at=1"),
                ("c", "find", "vdb(out)", "at=1"), ("d", "find", "vdb(out)", "at=1"),
                ("e", "when", "vm(out)", "1")]
        self.assertEqual(_parse(log, meas), {})

    def test_phase_is_degrees_and_keeps_its_sign(self):
        """Format-derived: ph() is real, so it is logged as a magnitude at 0° or 180°."""
        meas = [("p", "find", "vp(out)", "at=1k")]
        got = _parse(f"p: ph(V(out))=({20 * math.log10(3.5953)}dB,180°) at 1000\n", meas)
        self.assertAlmostEqual(got["p"], -3.5953, places=9)
        got = _parse(f"p: ph(V(out))=({20 * math.log10(44.926)}dB,0°) at 1000\n", meas)
        self.assertAlmostEqual(got["p"], 44.926, places=9)

    def test_lines_for_other_names_are_ignored(self):
        """Format-derived: only the names this backend rendered are results."""
        log = "Circuit: Z:\\tmp\\x.cir\nother: V(x)=1 at 1\ng: mag(V(o))=(0dB,0°) at 1\n" \
              'Measurement "gone" FAIL\'ed\n'
        self.assertEqual(_parse(log, [("g", "find", "vm(o)", "at=1")]), {"g": 1.0})
        # a block that rendered no measurement reads none
        self.assertEqual(_parse(log, [("t", "let", "g - 3")]), {})

    def test_names_match_whatever_their_case(self):
        """Native LTspice 26.0.2 log: every measurement name in it is lowercase. That a name
        rendered in mixed case is logged in lowercase too, and the collision, are format-derived."""
        log = "zmin: mag(V(rail))=(-20dB,0°) at 1000\n" 'Measurement "f_zmin" FAIL\'ed\n'
        got = _parse(log, [("Zmin", "find", "vm(rail)", "at=1k"), ("F_Zmin", "when", "vm(rail)", "50")])
        self.assertEqual(list(got), ["Zmin", "F_Zmin"])
        self.assertAlmostEqual(got["Zmin"], 0.1, places=12)
        self.assertIsNone(got["F_Zmin"])
        # two rendered names that differ only by case can't be told apart in the log
        both = [("Zmin", "find", "vm(rail)", "at=1k"), ("zmin", "find", "vdb(rail)", "at=1k")]
        self.assertEqual(_parse(log, both), {})

    def test_encodings(self):
        """Format-derived: native logs are UTF-8 (26.0.2) or UTF-16LE with no byte-order mark
        (XVII, 24.0.12); the lines are the reported LTspice 26.1.1 ones."""
        for raw in (REPORTED.encode("utf-8"), REPORTED.encode("utf-16-le"), REPORTED.encode("utf-16"),
                    REPORTED.encode("utf-16-be"), b"\xef\xbb\xbf" + REPORTED.encode("utf-8"),
                    REPORTED.encode("cp1252")):
            with self.subTest(raw=raw[:4]):
                got = _parse(None, raw=raw)
                self.assertEqual(sorted(got), ["fc", "fc_sim", "g1k"])
                self.assertEqual((got["fc"], got["fc_sim"]), (15877.7527342, 15915.3586193))
                self.assertAlmostEqual(got["g1k"], G1K, places=12)


class RenderTest(unittest.TestCase):
    def test_untranslatable_expressions_pass_through(self):
        """Format-derived: only a whole vdb() / vm() / vp() call is rewritten; native LTspice
        26.0.2 decks write WHEN ... FALL=1."""
        block = S.LtspiceBackend().format_measurement_block(
            [("ac", "dec 1 1 10")],
            [("d", "find", "vdb(a)-vdb(b)", "at=1"), ("w", "when", "vp(out)", "-0.78"),
             ("f", "when", "vdb(o)", "-3", "fall=1"), ("r", "when", "vm(o)", "0.5", "rise=2"),
             ("t", "let", "gain_peak - 3")], "x")
        self.assertEqual(block.splitlines()[1:], [
            ".meas ac d find vdb(a)-vdb(b) at=1", ".meas ac w when vp(out)=-0.78",
            ".meas ac f when db(V(o))=-3 fall=1", ".meas ac r when mag(V(o))=0.5 rise=2"])


# An AC deck for recording a native log: an RC low-pass and a current-driven node with two
# capacitors. fixtures/ltspice/check_a.log is the log LTspice 26.2.1 wrote for the circuit below
# with the DECK_A_MEAS lines, `.meas ac f_at_zmin when mag(V(rail))=z_min` after z_max, and .end.
# Its inductors have no Rser, so each carries LTspice's default 1 mOhm (R_LTSPICE).
#   V1 in 0 AC 1
#   R1 in out 10k
#   C1 out 0 1n
#   IAC 0 rail AC 1
#   R_esr_0 rail n_esr_0 10m
#   L_esl_0 n_esr_0 n_esl_0 1n
#   C_cap_0 n_esl_0 0 100n
#   R_esr_1 rail n_esr_1 5m
#   L_esl_1 n_esr_1 n_esl_1 2n
#   C_cap_1 n_esl_1 0 10u
#   .ac dec 20 1k 100Meg
DECK_A = [("fc", "when", "vdb(out)", "-3"), ("g1k", "find", "vm(out)", "at=1k"),
          ("p1k", "find", "vp(out)", "at=1k"), ("z_min", "min", "vm(rail)"),
          ("z_max", "max", "vm(rail)"), ("f_at_zmin", "when", "vm(rail)", "z_min"),
          ("z_f0", "find", "vm(rail)", "at=1.585k"), ("z_f1", "find", "vm(rail)", "at=1Meg"),
          ("nohit", "when", "vdb(out)", "10")]
DECK_A_MEAS = [".meas ac fc when db(V(out))=-3", ".meas ac g1k find mag(V(out)) at=1k",
               ".meas ac p1k find ph(V(out)) at=1k", ".meas ac z_min min mag(V(rail))",
               ".meas ac z_max max mag(V(rail))",
               ".meas ac z_f0 find mag(V(rail)) at=1.585k", ".meas ac z_f1 find mag(V(rail)) at=1Meg",
               ".meas ac nohit when db(V(out))=10"]
FC = 1 / (2 * math.pi * 10e3 * 1e-9)
R_LTSPICE = 1e-3


def _z_rail(f):
    w = 2 * math.pi * f
    y = sum(1 / complex(r + R_LTSPICE, w * l - 1 / (w * c)) for r, l, c in ((10e-3, 1e-9, 100e-9), (5e-3, 2e-9, 10e-6)))
    return abs(1 / y)


def _h_rc(f):
    return 1 / complex(1, f / FC)


class DeckATest(unittest.TestCase):
    def test_rendered_block_is_the_deck(self):
        """Reported LTspice 26.1.1 lines for db() in WHEN and mag() in FIND; the ph() and MIN / MAX
        statements are in the native log. A WHEN on the sweep's own minimum is not rendered: the
        native log reports it as failed."""
        block = S.LtspiceBackend().format_measurement_block([("ac", "dec 20 1k 100Meg")], DECK_A, "x")
        self.assertEqual(block.splitlines(), [".ac dec 20 1k 100Meg"] + DECK_A_MEAS)

    def test_other_simulators_keep_the_when_on_a_minimum(self):
        for backend, line in ((S.NgspiceBackend(), "meas ac f_at_zmin when vm(rail)=z_min"),
                              (S.XyceBackend(), ".measure ac f_at_zmin when vm(rail)=z_min")):
            with self.subTest(backend=backend.name):
                block = backend.format_measurement_block([("ac", "dec 20 1k 100Meg")], DECK_A, "x")
                self.assertIn(line, block.splitlines())

    def test_values(self):
        """Native LTspice log of DECK_A, checked against analytic values."""
        got = _parse(None, DECK_A, raw=(RECORDED / "check_a.log").read_bytes())
        self.assertAlmostEqual(got["fc"] / (FC * math.sqrt(10 ** 0.3 - 1)), 1, delta=5e-3)
        self.assertAlmostEqual(got["g1k"], abs(_h_rc(1e3)), delta=1e-4)
        self.assertAlmostEqual(got["p1k"], math.degrees(cmath.phase(_h_rc(1e3))), delta=0.02)
        self.assertAlmostEqual(got["z_f0"] / _z_rail(1585), 1, delta=1e-3)
        self.assertAlmostEqual(got["z_f1"] / _z_rail(1e6), 1, delta=1e-3)
        self.assertIsNone(got["nohit"])
        # MIN / MAX over the points of the deck's sweep, 20 per decade from 1 kHz to 100 MHz
        grid = [1e3 * 10 ** (i / 20) for i in range(101)]
        f_min = min(grid, key=_z_rail)
        self.assertAlmostEqual(got["z_min"] / _z_rail(f_min), 1, delta=1e-3)
        self.assertAlmostEqual(got["z_max"] / max(map(_z_rail, grid)), 1, delta=1e-3)
        self.assertNotIn("f_at_zmin", got)


class InductorSeriesResistanceTest(unittest.TestCase):
    CIRCUIT = ("* L1 a b 1n\nL_esl_0 n1 n2 1n\nl2 a b 10u \nL3 a b 1u Rser=5m\nR1 L1 L2 1k\n"
               ".model Lx D(Is=1)\nC1 a 0 1n")

    def _deck(self, backend):
        bench = SpiceTestbench(self.CIRCUIT, [("ac", "dec 1 1 10")], [("z", "find", "vm(a)", "at=1")])
        return bench.render(backend, "x.out")

    def test_ltspice_inductors_have_no_default_series_resistance(self):
        """LTspice help, "L. Inductor": 1 mOhm unless Rser is given (seen in the native log).
        An inductor that sets its own Rser, and every other line, stays as written."""
        got = self._deck(S.LtspiceBackend()).splitlines()[:7]
        self.assertEqual(got, ["* L1 a b 1n", "L_esl_0 n1 n2 1n Rser=0", "l2 a b 10u Rser=0 ",
                               "L3 a b 1u Rser=5m", "R1 L1 L2 1k", ".model Lx D(Is=1)", "C1 a 0 1n"])

    def test_other_simulators_get_the_circuit_as_written(self):
        for backend in (None, S.NgspiceBackend(), S.XyceBackend()):
            with self.subTest(backend=backend):
                self.assertTrue(self._deck(backend).startswith(self.CIRCUIT + "\n"))


class LogFileTest(unittest.TestCase):
    """The log is <deck>.log beside the deck, and only a log the run wrote is read."""

    LINE = "z: mag(V(rail))=(-20dB,0°) at 1000\n"

    def _run(self, tmp, write, backend=None, found="/opt/LTspice"):
        backend = backend or S.LtspiceBackend()
        backend.format_measurement_block([("ac", "dec 1 1 10")], [("z", "find", "vm(rail)", "at=1k")], "r.txt")

        def fake(cmd, **kw):
            if write:
                Path(kw["cwd"], "pdn.log").write_bytes(self.LINE.encode("utf-16-le"))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.object(S.LtspiceBackend, "find", return_value=found), \
                mock.patch.object(S.subprocess, "run", side_effect=fake):
            ok, out, err = backend.run("pdn.cir", timeout=5, cwd=tmp)
        return backend.parse_results(os.path.join(tmp, "r.txt"), out, err)

    def test_log_named_after_the_deck(self):
        """Format-derived: LTspice names its log after the deck, not after our output file."""
        with tempfile.TemporaryDirectory() as tmp:
            # a log named after the output file is not LTspice's
            Path(tmp, "r.log").write_text("z: mag(V(rail))=(0dB,0°) at 1000\n", encoding="utf-8")
            got = self._run(tmp, True)
        self.assertEqual(list(got), ["z"])
        self.assertAlmostEqual(got["z"], 0.1, places=12)

    def test_stale_log_is_not_read(self):
        """Format-derived: a run that writes no log reports nothing, whatever an earlier run left."""
        with tempfile.TemporaryDirectory() as tmp:
            backend = S.LtspiceBackend()
            self._run(tmp, True, backend)
            self.assertTrue(Path(tmp, "pdn.log").is_file())
            self.assertEqual(self._run(tmp, False), {})
            self.assertEqual(self._run(tmp, False, backend), {})
            self.assertEqual(self._run(tmp, False, backend, found=None), {})

    def test_parse_without_a_run_does_not_read_the_last_runs_log(self):
        """Format-derived: a block rendered after a run has no log until it is run itself."""
        with tempfile.TemporaryDirectory() as tmp:
            backend = S.LtspiceBackend()
            self.assertEqual(list(self._run(tmp, True, backend)), ["z"])
            meas = [("z", "find", "vm(rail)", "at=1k")]
            backend.format_measurement_block([("ac", "dec 1 1 10")], meas, "other.txt")
            self.assertEqual(backend.parse_results(os.path.join(tmp, "other.txt"), "", ""), {})
            Path(tmp, "other.log").write_text("z: mag(V(rail))=(-80dB,0°) at 1000\n", encoding="utf-8")
            got = backend.parse_results(os.path.join(tmp, "other.txt"), "", "")
        self.assertAlmostEqual(got["z"], 1e-4, places=12)


class WineTest(unittest.TestCase):
    EXE = "/p/LTspice.exe"

    def _run(self, deck, cwd, winepath="ok", env=None):
        """The one LTspice launch of a run: (command, cwd, WINEDEBUG), and the log it recorded."""
        launches = []

        def fake(cmd, **kw):
            if cmd[0] == "/usr/bin/winepath":
                self.assertEqual(cmd[1:], ["-w", deck])
                if winepath == "raises":
                    raise OSError("no wineserver")
                if winepath == "hangs":
                    raise subprocess.TimeoutExpired(cmd, kw["timeout"])
                # a prefix that maps another drive to /tmp, so the answer is not the fallback's
                out = {"empty": "\n", "undecodable": "T:\\x\\d\ufffdck.cir\n"}.get(winepath, "T:\\x\\deck.cir\n")
                return subprocess.CompletedProcess(cmd, 1 if winepath == "fails" else 0, out, "")
            launches.append((cmd, kw["cwd"], (kw.get("env") or {}).get("WINEDEBUG")))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        have = {"wine": "/usr/bin/wine", "winepath": None if winepath == "missing" else "/usr/bin/winepath"}
        environ = {k: v for k, v in os.environ.items() if k != "WINEDEBUG"}
        environ.update(env or {})
        backend = S.LtspiceBackend()
        # Wine runs only where paths are POSIX; "/tmp/x" is not absolute to every Python on Windows
        with mock.patch.object(S.LtspiceBackend, "find", return_value="wine:" + self.EXE), \
                mock.patch.object(S.os.path, "isabs", posixpath.isabs), \
                mock.patch.object(S, "find_executable", side_effect=have.get), \
                mock.patch.object(S.subprocess, "run", side_effect=fake), \
                mock.patch.dict(os.environ, environ, clear=True):
            backend.run(deck, timeout=5, cwd=cwd)
        self.assertEqual(len(launches), 1)
        return launches[0], backend._log_path

    def test_absolute_deck_goes_in_its_windows_form(self):
        """Reported under Wine: given a POSIX path LTspice exits 0 and writes nothing; it takes the
        winepath form, or Z: plus backslashes. The log is still looked for at the POSIX path."""
        for winepath, want in (("ok", "T:\\x\\deck.cir"), ("missing", "Z:\\tmp\\x\\deck.cir"),
                               ("fails", "Z:\\tmp\\x\\deck.cir"), ("raises", "Z:\\tmp\\x\\deck.cir"),
                               ("hangs", "Z:\\tmp\\x\\deck.cir"), ("empty", "Z:\\tmp\\x\\deck.cir"),
                               ("undecodable", "Z:\\tmp\\x\\deck.cir")):
            with self.subTest(winepath=winepath):
                launch, log = self._run("/tmp/x/deck.cir", None, winepath)
                self.assertEqual(launch, (["wine", self.EXE, "-b", want], None, "-all"))
                self.assertEqual(log, "/tmp/x/deck.log")

    def test_bare_deck_name_is_unchanged(self):
        """Format-derived: a bare name is relative to cwd, the way the EMC PDN sweep runs its deck."""
        launch, log = self._run("pdn.cir", "/tmp/w")
        self.assertEqual(launch, (["wine", self.EXE, "-b", "pdn.cir"], "/tmp/w", "-all"))
        self.assertEqual(log, os.path.join("/tmp/w", "pdn.log"))

    def test_users_winedebug_is_kept(self):
        """Format-derived: Wine's debug output is off only when the user has not set WINEDEBUG."""
        launch, _ = self._run("pdn.cir", "/tmp/w", env={"WINEDEBUG": "+relay"})
        self.assertEqual(launch[2], "+relay")

    def _find(self, env, platform="linux", wine="/usr/bin/wine"):
        environ = {k: v for k, v in os.environ.items() if k not in ("LTSPICE_PATH", "WINEPREFIX")}
        environ.update(env)
        with mock.patch.object(S, "find_executable", side_effect={"wine": wine}.get), \
                mock.patch.object(S.sys, "platform", platform), \
                mock.patch.dict(os.environ, environ, clear=True):
            return S.LtspiceBackend().find()

    def test_find_in_the_wine_prefix(self):
        """Format-derived: the install folders of an all-users and a single-user LTspice."""
        with tempfile.TemporaryDirectory() as tmp:
            def install(prefix, *parts):
                exe = Path(prefix, "drive_c", *parts, "ADI", "LTspice", "LTspice.exe")
                exe.parent.mkdir(parents=True)
                exe.touch()
                return str(exe)

            # a prefix with glob characters is a plain folder name
            prefix = os.path.join(tmp, "pfx [1]")
            install(prefix, "users", "zoe", "AppData", "Local", "Programs")
            one_user = install(prefix, "users", "amy", "AppData", "Local", "Programs")
            self.assertEqual(self._find({"WINEPREFIX": prefix}), f"wine:{one_user}")
            all_users = install(prefix, "Program Files")
            self.assertEqual(self._find({"WINEPREFIX": prefix}), f"wine:{all_users}")
            self.assertIsNone(self._find({"WINEPREFIX": prefix}, wine=None))

            default = install(os.path.join(tmp, ".wine"), "Program Files")
            home = {"HOME": tmp, "USERPROFILE": tmp}  # expanduser reads USERPROFILE on Windows
            self.assertEqual(self._find(home), f"wine:{default}")
            self.assertEqual(self._find({**home, "WINEPREFIX": ""}), f"wine:{default}")

            # an .exe named by the user runs under Wine, except on Windows or without Wine
            self.assertEqual(self._find({"LTSPICE_PATH": one_user}), f"wine:{one_user}")
            self.assertEqual(self._find({"LTSPICE_PATH": one_user}, platform="win32"), one_user)
            self.assertEqual(self._find({"LTSPICE_PATH": one_user}, wine=None), one_user)
            native = Path(tmp, "LTspice")
            native.touch()
            self.assertEqual(self._find({"LTSPICE_PATH": str(native)}), str(native))


class EmcPdnOnLtspiceTest(unittest.TestCase):
    CAPS = [{"ref": "C1", "farads": 100e-9, "esr_ohm": 0.01, "esl_h": 1e-9},
            {"ref": "C2", "farads": 10e-6, "esr_ohm": 0.005, "esl_h": 2e-9}]

    @staticmethod
    def _eng(s):
        m = re.fullmatch(r"([-+0-9.eE]+)(Meg|[TGkmunpf]?)", s)
        return float(m.group(1)) * {"T": 1e12, "G": 1e9, "Meg": 1e6, "k": 1e3, "": 1, "m": 1e-3,
                                    "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}[m.group(2)]

    def _z(self, f):
        w = 2 * math.pi * f
        y = 1e-6 + sum(1 / complex(c["esr_ohm"], w * c["esl_h"] - 1 / (w * c["farads"])) for c in self.CAPS)
        return abs(1 / y)

    def test_sweep_in_ohms(self):
        """Analytic |Z| of the PDN network, logged in the format-derived AC FIND shape as UTF-16LE:
        the EMC sweep reads it back in ohms at every probe frequency."""
        def fake(cmd, **kw):
            deck = Path(kw["cwd"], cmd[-1])
            lines = []
            for m in re.finditer(r"^\.meas ac (z_f\d+) find mag\(V\(rail\)\) at=(\S+)$", deck.read_text(encoding="utf-8"), re.M):
                f = self._eng(m.group(2))
                lines.append(f"{m.group(1)}: mag(V(rail))=({20 * math.log10(self._z(f))}dB,0°) at {f}")
            lines.append('Measurement "f_at_zmin" FAIL\'ed')
            deck.with_suffix(".log").write_bytes(("\n".join(lines) + "\n").encode("utf-16-le"))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.object(S.LtspiceBackend, "find", return_value="/opt/LTspice"), \
                mock.patch.object(S.subprocess, "run", side_effect=fake):
            ok, sweep = emc_spice.run_pdn_spice(self.CAPS, backend=S.LtspiceBackend())
        self.assertTrue(ok)
        self.assertEqual(len(sweep), 61)
        for p in sweep:
            self.assertAlmostEqual(p["impedance_ohm"] / self._z(p["freq_hz"]), 1, delta=2e-3)


if __name__ == "__main__":
    unittest.main()
