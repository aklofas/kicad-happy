"""Pins of built-in symbols on a KiCad 5 schematic whose libraries are missing.

Each drawing is cut from a corpus project: the part as placed there, the wires at its pins, and a
label with the net's name.  Oracle: the KiCad 5 `.net` of the project."""
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic  # noqa: E402

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A2 23386 16535\n$EndDescr\n"


def part(lib_id, ref, x, y, matrix):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 {x:04X}{y:04X}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "V" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t{matrix}\n$EndComp\n")


def wire(x1, y1, x2, y2, name=None):
    """A wire, with a label at its first end when *name* is given."""
    label = f"Text Label {x1} {y1} 0    50   ~ 0\n{name}\n" if name else ""
    return f"Wire Wire Line\n\t{x1} {y1} {x2} {y2}\n" + label


def pin_nets(body):
    """{reference: {pin number: net name}}"""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "t.sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(HEAD + body + "$EndSCHEMATC\n")
        with redirect_stderr(StringIO()):
            result = analyze_legacy_schematic(path)
    nets = {}
    for name, net in result["nets"].items():
        for p in net["pins"]:
            nets.setdefault(p["component"], {})[p["pin_number"]] = name
    return nets


class BuiltinTransistorRows(unittest.TestCase):
    def test_p_channel_mosfet_source_and_drain(self):
        # high-side switch: source on the supply, above the drain
        body = (part("Device:Q_PMOS_GSD", "Q1", 5475, 1675, "1    0    0    1")
                + wire(5175, 1675, 5275, 1675, "GATE") + wire(5575, 1325, 5575, 1475, "LDO_IN")
                + wire(5575, 1925, 5575, 1875, "SWITCHED"))
        self.assertEqual(pin_nets(body)["Q1"], {"1": "GATE", "2": "LDO_IN", "3": "SWITCHED"})

    def test_pnp_emitter_and_collector(self):
        body = (part("Q_PNP_BEC", "Q2", 4000, 2100, "1    0    0    1")
                + wire(3550, 2100, 3800, 2100, "BASE") + wire(4100, 1700, 4100, 1900, "EMITTER")
                + wire(4100, 2600, 4100, 2300, "COLLECTOR"))
        self.assertEqual(pin_nets(body)["Q2"], {"1": "BASE", "2": "EMITTER", "3": "COLLECTOR"})

    def test_pnp_turned_a_quarter(self):
        body = (part("Device:Q_PNP_BEC", "Q7", 5050, 7350, "0    -1   -1   0")
                + wire(5300, 7550, 5050, 7550, "BASE") + wire(5300, 7250, 5250, 7250, "EMITTER")
                + wire(4500, 7250, 4850, 7250, "+BATT"))
        self.assertEqual(pin_nets(body)["Q7"], {"1": "BASE", "2": "EMITTER", "3": "+BATT"})

    def test_n_type_neighbours_keep_their_pins(self):
        # format-derived: pin 3 is the upper one of an upright symbol
        for lib_id in ("Device:Q_NMOS_GSD", "Device:Q_NPN_BEC"):
            with self.subTest(lib_id=lib_id):
                body = (part(lib_id, "Q1", 5000, 3000, "1    0    0    -1")
                        + wire(4700, 3000, 4800, 3000, "ONE") + wire(5100, 3300, 5100, 3200, "TWO")
                        + wire(5100, 2700, 5100, 2800, "THREE"))
                self.assertEqual(pin_nets(body)["Q1"], {"1": "ONE", "2": "TWO", "3": "THREE"})


if __name__ == "__main__":
    unittest.main()
