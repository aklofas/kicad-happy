"""Pins of built-in symbols on a KiCad 5 schematic whose libraries are missing.

Unless a test says otherwise, a drawing is cut from a corpus project: the part as placed there and
the wires at its pins, each with a label (nets the project leaves unnamed get a name here).
Oracle: the KiCad 5 `.net` of the project, for R_PACK4 the pad nets of the project's board."""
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


def placed(matrix):
    """Where a library point (x, y), y up, is drawn for a part at 5000, 5000 with *matrix* "a b c d".
    Format-derived: (a*x + b*y, c*x + d*y) from the part's position, y down."""
    a, b, c, d = (int(v) for v in matrix.split())
    return lambda x, y: (5000 + a * x + b * y, 5000 + c * x + d * y)


def turned_nets(lib_id, pins, matrix):
    """Pin nets of one part when a labelled wire leaves every point of *pins* ({number: (x, y, dx, dy)}, mil:
    the library point and the direction away from the body)."""
    at = placed(matrix)
    body = part(lib_id, "U1", 5000, 5000, matrix) + "".join(
        wire(*at(x + 100 * dx, y + 100 * dy), *at(x, y), f"NET{number}")
        for number, (x, y, dx, dy) in pins.items())
    return pin_nets(body)["U1"]


# upright, half turn, the two quarter turns, both mirrors, and a quarter turn mirrored
TURNS = ("1 0 0 -1", "-1 0 0 1", "0 -1 -1 0", "0 1 1 0", "-1 0 0 -1", "1 0 0 1", "0 1 -1 0")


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

    def test_turned_and_mirrored(self):
        pins = {"1": (-200, 0, -1, 0), "2": (100, -200, 0, -1), "3": (100, 200, 0, 1)}
        for lib_id in ("Device:Q_PMOS_GSD", "Device:Q_PNP_BEC"):
            for matrix in TURNS:
                with self.subTest(lib_id=lib_id, matrix=matrix):
                    self.assertEqual(turned_nets(lib_id, pins, matrix), {n: f"NET{n}" for n in pins})


class OtherBuiltinRows(unittest.TestCase):
    def test_push_button_beside_another_wire(self):
        # the wire that ends 300 mil from the button's centre belongs to the button on the left
        body = (part("SW_Push", "SW1", 3550, 5750, "1    0    0    -1")
                + wire(3150, 5750, 3250, 5750, "OTHER") + wire(3350, 6000, 3350, 5750, "KEY")
                + wire(3800, 5750, 3750, 5750, "GND"))
        self.assertEqual(pin_nets(body)["SW1"], {"1": "KEY", "2": "GND"})

    def test_crystal_with_two_ground_pins(self):
        # pin 4 is open in this drawing, pin 2 is grounded
        body = (part("Crystal_GND24", "Y1", 1100, 1550, "0    1    1    0")
                + wire(1100, 1800, 1100, 1700, "XOUT") + wire(1100, 1300, 1100, 1400, "XIN")
                + wire(1300, 1600, 1300, 1550, "GND"))
        nets = pin_nets(body)["Y1"]
        self.assertEqual({n: nets[n] for n in "123"}, {"1": "XIN", "2": "GND", "3": "XOUT"})
        self.assertNotIn(nets["4"], ("XIN", "GND", "XOUT"))

    def test_resistor_pack_of_four(self):
        # the pins 5 to 8 share one ground net in the project; here each wire has its own name
        names = {"1": "INT_3", "2": "INT_2", "3": "INT_1", "4": "INT_0"}
        rows = {"1": 4950, "2": 5050, "3": 5150, "4": 5250}
        body = part("R_PACK4", "RP1", 2100, 5300, "-1   0    0    -1") + "".join(
            wire(2650, y, 2300, y, names[n]) + wire(1800, y, 1900, y, f"END_{names[n]}")
            for n, y in rows.items())
        ends = {str(9 - int(n)): f"END_{name}" for n, name in names.items()}
        self.assertEqual(pin_nets(body)["RP1"], {**names, **ends})

    def test_neighbours_keep_their_pins(self):
        # format-derived: SW_PUSH has its pins 300 mil from the centre, and pin 1 of R_PACK8 350 above it
        body = (part("SW_PUSH", "SW1", 3000, 3000, "1    0    0    -1")
                + wire(2500, 3000, 2700, 3000, "LEFT") + wire(3500, 3000, 3300, 3000, "RIGHT")
                + part("R_PACK8", "RP1", 6000, 3000, "1    0    0    -1")
                + wire(5600, 2650, 5800, 2650, "FIRST") + wire(5600, 3350, 5800, 3350, "EIGHTH"))
        nets = pin_nets(body)
        self.assertEqual(nets["SW1"], {"1": "LEFT", "2": "RIGHT"})
        self.assertEqual((nets["RP1"]["1"], nets["RP1"]["8"]), ("FIRST", "EIGHTH"))

    def test_turned_and_mirrored(self):
        symbols = {
            "Crystal_GND24": {"1": (-150, 0, -1, 0), "2": (0, 200, 0, 1),
                              "3": (150, 0, 1, 0), "4": (0, -200, 0, -1)},
            "R_PACK4": {**{str(i + 1): (-200, 350 - 100 * i, -1, 0) for i in range(4)},
                        **{str(i + 5): (200, 50 + 100 * i, 1, 0) for i in range(4)}},
        }
        for lib_id, pins in symbols.items():
            for matrix in TURNS:
                with self.subTest(lib_id=lib_id, matrix=matrix):
                    self.assertEqual(turned_nets(lib_id, pins, matrix), {n: f"NET{n}" for n in pins})

    def test_push_button_turned_and_mirrored(self):
        # the wires that end 300 mil from the centre belong to other parts
        for matrix in TURNS:
            with self.subTest(matrix=matrix):
                at = placed(matrix)
                body = part("SW_Push", "SW1", 5000, 5000, matrix)
                for number, side in (("1", -1), ("2", 1)):
                    body += wire(*at(200 * side, 0), *at(200 * side, 150), f"NET{number}")
                    body += wire(*at(600 * side, 0), *at(300 * side, 0), f"OTHER{number}")
                self.assertEqual(pin_nets(body)["SW1"], {"1": "NET1", "2": "NET2"})


if __name__ == "__main__":
    unittest.main()
