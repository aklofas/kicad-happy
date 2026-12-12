# tools/tests/test_escaped_slash_readers.py
"""Readers that split a net name into words read it as KiCad shows it: an escaped
``{slash}`` is a '/' between two words, not the letters SLASH glued to the next word."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from schematic.net_analysis import _is_chip_select_net  # noqa: E402


class ChipSelectWords(unittest.TestCase):
    def test_escaped_slash_separates_chip_select_words(self):
        for name in ("GPIO8{slash}CS", "{slash}SS0_GPIO0", "P0.22{slash}CS"):
            with self.subTest(name=name):
                self.assertTrue(_is_chip_select_net(name))
        for name in ("DAC_VSS", "SSP1_SCK"):
            with self.subTest(name=name):
                self.assertFalse(_is_chip_select_net(name))


if __name__ == "__main__":
    unittest.main()
