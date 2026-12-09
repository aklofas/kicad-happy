"""Decoupling analysis reads a reference's letter prefix the way classify_component does: the
run of letters before a digit or separator. ``U_MCU_1`` is an IC and ``C_EMMC_1`` a capacitor,
as ``U1`` and ``C1`` are; ``USB1``, ``CON1`` and ``CR1`` are not (issue #72)."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "skills"
sys.path.insert(0, str(ROOT / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "emc" / "scripts"))

from pcb.assembly import analyze_decoupling_placement  # noqa: E402
from emc_rules import check_missing_decoupling  # noqa: E402


def pad(num, net, x):
    return {"number": num, "net_name": net, "abs_x": x, "abs_y": 0.0}


def part(ref, value, nets, x=0.0):
    return {"reference": ref, "value": value, "layer": "F.Cu", "x": x, "y": 0.0,
            "pads": [pad(str(i + 1), n, x + i) for i, n in enumerate(nets)]}


class RefdesStyles(unittest.TestCase):
    def test_underscore_refs_are_ics_and_caps(self):
        fps = [part("U_MCU_1", "STM32", ["+3V3", "GND"]),
               part("C_MCU_1", "100n", ["+3V3", "GND"], x=2.0)]
        out = analyze_decoupling_placement(fps)
        self.assertEqual([(e["ic"], [c["cap"] for c in e["nearby_caps"]]) for e in out],
                         [("U_MCU_1", ["C_MCU_1"])])

    def test_letter_words_are_not_ics_or_caps(self):
        fps = [part("USB1", "USB_C", ["+5V", "GND"]),
               part("CON1", "Conn", ["+5V", "GND"], x=2.0),
               part("CR1", "D", ["+5V", "GND"], x=4.0)]
        self.assertEqual(analyze_decoupling_placement(fps + [part("C1", "1u", ["+5V", "GND"], 6.0)]), [])

    def test_dc002_sees_underscore_ic(self):
        pcb = {"footprints": [{"reference": "U_MCU_1", "value": "STM32"},
                              {"reference": "USB1", "value": "USB_C"}],
               "decoupling_placement": []}
        flagged = [c for f in check_missing_decoupling(pcb) for c in f["components"]]
        self.assertEqual(flagged, ["U_MCU_1"])


if __name__ == "__main__":
    unittest.main()
