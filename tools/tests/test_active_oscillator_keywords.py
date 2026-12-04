# tools/tests/test_active_oscillator_keywords.py
"""Only oscillator parts are reported as active oscillators. Category words (the stock
Oscillator library, TCXO, VCXO) are read anywhere in the value or library id; part-number
stems are read at a word start in the value and the symbol name, so a library nickname
(gsg-symbols, Luckfox) or an order suffix (-50SG-13) names no oscillator.

Stems: SiTime SiT2xxx / SiT8xxx; Microchip DSC1xxx / DSC6xxx; Epson SG- plus a digit 2-9
(SG-8018 series, SG-210STF datasheets); Abracon ASFL / ASCO / ASDM; Fox FOXnnn; ECS-
(ECS-TXO series)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
import signal_detectors as sd  # noqa: E402


def _active(value, lib_id, ctype="ic"):
    comps = [{"reference": "U1", "type": ctype, "value": value, "lib_id": lib_id,
              "footprint": "", "pins": []}]
    ctx = build_analysis_context(comps, {}, {}, known_power_rails={"+3V3", "GND"})
    return [c for c in sd.detect_crystal_circuits(ctx) if c.get("type") == "active_oscillator"]


class ActiveOscillatorKeywords(unittest.TestCase):
    def test_library_nickname_is_not_an_oscillator(self):
        self.assertEqual(_active("SKY13453", "gsg-symbols:SKY13453"), [])
        self.assertEqual(_active("LuckFox Pico Mini", "Luckfox:Pico_Mini"), [])

    def test_order_suffix_sg_is_not_epson(self):
        self.assertEqual(_active("AP1509-50SG-13", "Regulator_Switching:AP1509-50SG-13"), [])
        self.assertEqual(_active("STPS20M100SG-TR", "Diode:STPS20M100SG-TR"), [])

    def test_sega_sg1000_is_not_epson(self):
        self.assertEqual(_active("SG-1000-Cart", "Connector:SG-1000-Cart"), [])

    def test_real_oscillators_keep_their_record(self):
        for value, lib, ctype in (
                ("SG-8002DC", "Custom:SG-8002DC", "ic"),
                ("SG-210STF", "Custom:SG-210STF", "ic"),
                ("SiT8008B", "Custom:SiT8008B", "ic"),
                ("DSC1123CI2-125.0000", "Custom:DSC1123", "ic"),
                ("ECS-TXO-2520-33-250-AN-TR", "Custom:ECS-TXO", "ic"),
                ("ASDMB-25.000MHZ", "Custom:ASDMB", "ic"),
                ("ASG-D-V-A-100.000MHZ", "OSC_LVDS_VCXO:ASG-D", "ic"),
                ("25 MHz", "Oscillator:ASCO", "crystal"),
                ("X", "Custom:X", "oscillator")):
            with self.subTest(value=value):
                self.assertEqual(len(_active(value, lib, ctype)), 1)


if __name__ == "__main__":
    unittest.main()
