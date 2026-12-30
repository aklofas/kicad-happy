"""What sets a level shifter's direction: nothing (it senses the driving side), its part, or a DIR pin.

TI TXS0101 (SCES638G), TXS0102 (SCES640L), TXS0104E (SCES651K) and TXS0108E (SCES642L), p. 1: "No
direction-control signal needed"; TXS0206A (SCES833B), p. 17: the same of its SDIO lines; TXS02612
(SCES682C), pin table: the data and command pins of both ports are I/O.
TI SN74LVC1T45 (SCES515N), SN74LVC2T45 (SCES516N), SN74AVC2T45 (SCES531N), SN74LVC8T245 (SCES584D),
SN74AVC8T245 (SCES517K), SN74AVC4T245 (SCES576I), SN74AVC4T774 (SCES693I), SN74LVC4245A (SCAS375K) and
SN74LVC245A (SCAS218Y), p. 1: a direction-control (DIR) input. onsemi FXL4TD245, p. 1: the
Transmit/Receive (T/R) inputs determine the direction.
TI TXU0104 (SCES937B) and TXU0202 (SCES942A), p. 1: "Fixed Direction". TI SN74CB3T3245 (SCDS136E),
p. 1 and 3: a bidirectional bus switch, pin 1 is NC.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


def ctx_of(*parts):
    """*parts*: (reference, value, lib_id, pin names[, unit]); each pin sits on a net of its own."""
    nets, comps = {}, []
    for ref, value, lib_id, names, *unit in parts:
        pins = []
        for i, name in enumerate(names, 1 + 20 * (unit[0] - 1 if unit else 0)):
            net = {"VCCA": "+1V8", "VCCB": "+3V3", "GND": "GND"}.get(name, f"{value}_n{i}")
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                  "has_pwr_flag": False, "labels": []})["pins"].append(
                {"component": ref, "pin_number": str(i), "pin_name": name, "pin_type": "bidirectional"})
            pins.append({"number": str(i), "name": name, "type": "bidirectional"})
        comps.append({"reference": ref, "type": "ic", "value": value, "lib_id": lib_id, "footprint": "",
                      "unit": unit[0] if unit else 1, "pins": pins})
    return build_analysis_context(comps, nets, {}, known_power_rails={"+1V8", "+3V3", "GND"})


def directions(*parts):
    return [(r["ref"], r["value"], r["direction"]) for r in dd.detect_level_shifters(ctx_of(*parts))]


def direction(value, *control, lib_id=""):
    ((_, _, found),) = directions(("U1", value, lib_id, ["VCCA", "VCCB", "GND", "A1", "B1", *control]))
    return found


class LevelShifterDirection(unittest.TestCase):

    def test_txs_parts_are_bidirectional(self):
        for value in ("TXS0101DBV", "TXS0102DCU", "TXS0104EPW", "TXS0108EPW", "TXS0206A", "TXS02612RTWR"):
            with self.subTest(value=value):
                self.assertEqual(direction(value, "OE"), "bidirectional")

    def test_part_named_only_by_its_symbol(self):
        self.assertEqual(direction("", "OE", lib_id="Logic_LevelTranslator:TXS0108EPW"), "bidirectional")
        self.assertEqual(direction("", "OE", lib_id="Logic_LevelTranslator:TXU0104"), "unidirectional")

    def test_parts_with_a_dir_pin(self):
        for value, pins in (("SN74LVC1T45DBV", ["DIR"]), ("SN74AVC8T245PW", ["DIR", "~{OE}"]),
                            ("SN74AVC4T245D", ["1DIR", "2DIR"]), ("SN74AVC2T245RSWR", ["DIR1", "DIR2"]),
                            ("SN74LVC4245A", ["A->B", "CE"]), ("SN74LVC4245A", ["AB/~{BA}"]),
                            ("74LVC2T45", ["dir"]), ("FXL4TD245BQX", ["T/~{R}0", "T/~{R}1"])):
            with self.subTest(value=value, pins=pins):
                self.assertEqual(direction(value, *pins), "direction-controlled")

    def test_record_text_and_key(self):
        (rec,) = dd.detect_level_shifters(ctx_of(("U1", "SN74LVC1T45", "", ["VCCA", "VCCB", "A", "B", "DIR"])))
        self.assertEqual(rec["summary"], "Level shifter U1 (SN74LVC1T45) [direction-controlled]")
        self.assertEqual(rec["description"], "Detected direction-controlled level shifter IC U1.")

    def test_t45_part_on_a_symbol_without_pin_names(self):
        for value in ("SN74LVC1T45DCK", "SN74LVC2T45", "SN74AVC2T45DCUR"):
            with self.subTest(value=value):
                self.assertEqual(directions(("U1", value, "", [""] * 6)), [("U1", value, "direction-controlled")])

    def test_fixed_direction_parts(self):
        self.assertEqual(direction("TXU0104PWR", "OE"), "unidirectional")
        self.assertEqual(direction("TXU0104PWR", "DIR", lib_id="lib:SN74AVC4T245"), "unidirectional")
        self.assertEqual(direction("TXU0202DCUR", "OE", lib_id="lib:TXB0108"), "unidirectional")
        self.assertEqual(direction("SN74AVC2T244DQER", "~{OE}"), "unidirectional")

    def test_part_without_direction_control_on_a_245_symbol(self):
        for value in ("SN74CB3T3245PW", "TXS0108EPW"):
            for pin in ("DIR", "A->B"):
                with self.subTest(value=value, pin=pin):
                    self.assertEqual(direction(value, pin, lib_id="74xx:74HC245"), "bidirectional")

    def test_pin_names_that_only_contain_dir(self):
        for pin in ("DIRECT", "REDIR", "AB", "TR1"):
            with self.subTest(pin=pin):
                self.assertEqual(direction("SN74AVC2T244", pin), "unidirectional")

    def test_dir_pin_of_another_part_with_the_same_reference(self):
        parts = [("U?", "SN74AVC2T244", "l:SN74AVC2T244", ["VCCA", "VCCB", "A1", "B1", "GND"]),
                 ("U?", "MOTOR", "l:MOTOR", ["", "", "", "", "", "DIR"])]
        self.assertEqual(directions(*parts), [("U?", "SN74AVC2T244", "unidirectional")])

    def test_dir_pin_in_another_unit(self):
        parts = [("U1", "SN74AVC4T245", "l:SN74AVC4T245", ["1A1", "1B1", "2A1", "2B1"], 1),
                 ("U1", "SN74AVC4T245", "l:SN74AVC4T245", ["VCCA", "VCCB", "GND", "1DIR"], 2)]
        self.assertEqual(directions(*parts), [("U1", "SN74AVC4T245", "direction-controlled")])


if __name__ == "__main__":
    unittest.main()
