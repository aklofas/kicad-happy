"""A net named by a label written as ``<GND>`` or ``<+3V3>`` is the same rail as ``GND`` /
``+3V3``. KiCad names the net after the label, so the .kicad_pcb carries ``"<GND>"``; the
name predicates must see through the brackets, or every ground-plane and ground-pin check
on such a board reports the ground as missing."""
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.tests._fixtures import fixture_path, have

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parents[1] / "emc" / "scripts"))

from kicad_core.netnames import (  # noqa: E402
    is_earth_name, is_ground_name, is_pin_gated_rail_name, is_power_net_name, is_vss_name,
    parse_voltage_from_net_name, shown_leaf, unbracket)
from emc_rules import is_emc_ground_name  # noqa: E402
from cross_analysis import _is_power_net, is_cross_analysis_ground_name  # noqa: E402


class AngleBracketNetNames(unittest.TestCase):
    def test_bracketed_ground_is_ground(self):
        for name in ("<GND>", "/Power/<GND>", "<AGND>"):
            self.assertTrue(is_ground_name(name), name)
        self.assertTrue(is_ground_name("/Power/<GND>"))

    def test_bracketed_rail_is_power(self):
        for name in ("<+3V3>", "<+5V>", "<+24V>"):
            self.assertTrue(is_power_net_name(name), name)
            self.assertFalse(is_ground_name(name), name)

    def test_bracketed_vss_and_earth(self):
        self.assertTrue(is_vss_name("<VSS>"))
        self.assertTrue(is_earth_name("<Earth>"))
        self.assertTrue(is_pin_gated_rail_name("<5V_ON>"))

    def test_voltage_from_bracketed_name(self):
        self.assertEqual(parse_voltage_from_net_name("<+3V3>"), 3.3)
        self.assertEqual(parse_voltage_from_net_name("<-5V>"), -5.0)
        self.assertEqual(parse_voltage_from_net_name("/Sheet/<+3V3>"), 3.3)

    def test_emc_and_cross_analysis_policies(self):
        # The EMC ground-plane rules (GP-002, RP-001) and the cross-analysis rail check keep
        # their own name policies; they read the same unbracketed name.
        self.assertTrue(is_emc_ground_name("<GND>"))
        self.assertTrue(_is_power_net("<+3V3>"))
        self.assertTrue(is_cross_analysis_ground_name("<CHASSIS>"))
        self.assertFalse(is_emc_ground_name("<SDA>"))
        self.assertFalse(_is_power_net("<SDA>"))

    def test_only_a_whole_bracketed_name_is_unwrapped(self):
        # A pin-named net stays a signal; a bracket inside a longer name is not stripped.
        self.assertFalse(is_ground_name("Net-(U1-<GND>)"))
        self.assertFalse(is_ground_name("<>"))
        self.assertEqual(unbracket("<<GND>>"), "<<GND>>")
        self.assertEqual(unbracket("<- 5V ->"), "<- 5V ->")
        self.assertEqual(shown_leaf("/Sheet/<+3V3>"), "+3V3")

    def test_bracketed_text_that_is_no_rail_stays_no_rail(self):
        # Board and sheet text such as <->, <none>, <value> or <SRQ> names no rail.
        for name in ("<->", "<none>", "<value>", "<SRQ>", "< >", "<-OR->"):
            self.assertFalse(is_ground_name(name), name)
            self.assertFalse(is_power_net_name(name), name)
            self.assertFalse(is_emc_ground_name(name), name)
            self.assertFalse(_is_power_net(name), name)

    def test_plain_names_keep_their_reading(self):
        self.assertTrue(is_ground_name("GND"))
        self.assertTrue(is_power_net_name("+3V3"))
        self.assertFalse(is_ground_name("VGND"))
        self.assertEqual(parse_voltage_from_net_name("/Analog/-5V"), -5.0)


SIMPLE = fixture_path("simple-project")
ROOT = Path(__file__).resolve().parents[2]
_VOLATILE = {"inputs", "run_id", "elapsed_s", "timings", "total_elapsed_s", "capability_mode_ref",
             "file", "source_file"}


def _run(script, args, cwd):
    env = {k: v for k, v in os.environ.items()
           if k not in ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET", "MOUSER_SEARCH_API_KEY")}
    env.update(KICAD_HAPPY_OFFLINE="1", PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-B", str(script), *args], cwd=cwd, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode in (0, 1), r.stderr[-400:]


def _strip(o):
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if k not in _VOLATILE | {"finding_id", "detection_id"}}
    if isinstance(o, list):
        return [_strip(x) for x in o]
    return o


@unittest.skipUnless(have(SIMPLE / "simple.kicad_pcb"), "needs the simple-project fixture")
class BracketedBoard(unittest.TestCase):
    def _board(self, root, bracketed):
        root.mkdir()
        pcb = (SIMPLE / "simple.kicad_pcb").read_text(encoding="utf-8")
        if bracketed:
            pcb = pcb.replace('"GND"', '"<GND>"').replace('"+5V"', '"<+5V>"')
        (root / "simple.kicad_pcb").write_text(pcb, encoding="utf-8")
        shutil.copy(SIMPLE / "simple.kicad_pro", root / "simple.kicad_pro")
        _run(ROOT / "skills/kicad/scripts/analyze_pcb.py", ["simple.kicad_pcb", "-o", "pcb.json"], root)
        _run(ROOT / "skills/emc/scripts/analyze_emc.py",
             ["--pcb", "pcb.json", "--output", "emc.json", "--only-deterministic"], root)
        return {n: collections.Counter(f.get("rule_id") for f in json.loads(
            (root / f"{n}.json").read_text(encoding="utf-8")).get("findings", []))
            for n in ("pcb", "emc")}

    def test_bracketed_board_reads_like_the_plain_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = self._board(Path(tmp) / "plain", False)
            bracketed = self._board(Path(tmp) / "bracketed", True)
        self.assertEqual(plain, bracketed)


@unittest.skipUnless(have(SIMPLE / "simple.kicad_sch"), "needs the simple-project fixture")
class BracketedSchematic(unittest.TestCase):
    def _analyze(self, root, bracketed):
        root.mkdir()
        sch = (SIMPLE / "simple.kicad_sch").read_text(encoding="utf-8")
        if bracketed:
            for name in ("GND", "+5V"):
                sch = sch.replace(f'(property "Value" "{name}"', f'(property "Value" "<{name}>"')
        (root / "simple.kicad_sch").write_text(sch, encoding="utf-8")
        _run(ROOT / "skills/kicad/scripts/analyze_schematic.py", ["simple.kicad_sch", "-o", "out.json"], root)
        text = (root / "out.json").read_text(encoding="utf-8")
        for name in ("GND", "+5V"):
            text = text.replace(f"<{name}>", name)
        return _strip(json.loads(text))

    def test_bracketed_schematic_reads_like_the_plain_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = self._analyze(Path(tmp) / "plain", False)
            bracketed = self._analyze(Path(tmp) / "bracketed", True)
        self.assertEqual(plain, bracketed)


if __name__ == "__main__":
    unittest.main()
