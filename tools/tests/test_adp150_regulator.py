"""ADP150 and ADP151 are LDOs also where their output net is not named like a rail."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402

_PINS = [("1", "VIN", "+5.5V"), ("2", "GND", "GND"), ("3", "EN", "+5.5V"), ("4", "NC", "N4"), ("5", "VOUT", "AVDDOSC")]


def _records(value, lib_id):
    comp = {"reference": "U1", "lib_id": lib_id, "value": value, "type": "ic",
            "pins": [{"number": n, "name": name} for n, name, _ in _PINS]}
    nets = {}
    for n, name, net in _PINS:
        nets.setdefault(net, {"pins": []})["pins"].append({"component": "U1", "pin_number": n, "pin_name": name})
    return detect_power_regulators(build_analysis_context([comp], nets, {}), [])


class Adp150(unittest.TestCase):
    def test_recorded_as_an_ldo(self):
        for value, lib_id in (("ADP150", "Lib:ADP150"), ("ADP151AUJZ-3.3-R7", "Lib:SOT23-5"), ("U14", "Lib:ADP150"),
                              ("adp151-1.8", "Lib:X")):
            with self.subTest(value):
                self.assertEqual([(r["ref"], r["topology"], r["input_rail"], r["output_rail"])
                                  for r in _records(value, lib_id)], [("U1", "LDO", "+5.5V", "AVDDOSC")])

    def test_a_longer_number_or_a_library_named_after_it_is_not(self):
        for value, lib_id in (("ADP1500", "Lib:X"), ("ADP1510", "Lib:X"), ("ADP152", "Lib:X"), ("XADP150", "Lib:X"),
                              ("BUF1", "ADP150_board:BUF1")):
            with self.subTest(value):
                self.assertEqual(_records(value, lib_id), [])


if __name__ == "__main__":
    unittest.main()
