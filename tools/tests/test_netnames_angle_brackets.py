# tools/tests/test_netnames_angle_brackets.py
"""A net named by a label written as ``<GND>`` or ``<+3V3>`` is the same rail as ``GND`` /
``+3V3``. KiCad names the net after the label, so the .kicad_pcb carries ``"<GND>"``; the
name predicates must see through the brackets, or every ground-plane and ground-pin check
on such a board reports the ground as missing (issue #72)."""
import sys, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parents[1] / "emc" / "scripts"))

from kicad_core.netnames import (  # noqa: E402
    is_ground_name, is_power_net_name, is_vss_name, parse_voltage_from_net_name)
from emc_rules import is_emc_ground_name  # noqa: E402
from cross_analysis import _is_power_net  # noqa: E402


class AngleBracketNetNames(unittest.TestCase):
    def test_bracketed_ground_is_ground(self):
        for name in ("<GND>", "/Power/<GND>", "<AGND>"):
            self.assertTrue(is_ground_name(name), name)

    def test_bracketed_rail_is_power(self):
        for name in ("<+3V3>", "<+5V>", "<+24V>"):
            self.assertTrue(is_power_net_name(name), name)
            self.assertFalse(is_ground_name(name), name)

    def test_bracketed_vss(self):
        self.assertTrue(is_vss_name("<VSS>"))

    def test_voltage_from_bracketed_name(self):
        self.assertEqual(parse_voltage_from_net_name("<+3V3>"), 3.3)

    def test_emc_and_cross_analysis_policies(self):
        # The EMC ground-plane rules (GP-002, RP-001) and the cross-analysis rail check keep
        # their own name policies; they read the same unbracketed name.
        self.assertTrue(is_emc_ground_name("<GND>"))
        self.assertTrue(_is_power_net("<+3V3>"))
        self.assertFalse(is_emc_ground_name("<SDA>"))
        self.assertFalse(_is_power_net("<SDA>"))

    def test_only_a_whole_bracketed_name_is_unwrapped(self):
        # A pin-named net stays a signal; a bracket inside a longer name is not stripped.
        self.assertFalse(is_ground_name("Net-(U1-<GND>)"))
        self.assertFalse(is_ground_name("<>"))


if __name__ == "__main__":
    unittest.main()
