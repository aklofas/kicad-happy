"""A regulator's topology label: a known switching part with only an FB pin is a switching regulator, and pins
that are not connected inside the part do not make it an IC with an internal regulator."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402


def _record(value, lib_id, pins, description=""):
    """U1's regulator record for *pins* ``[(name, net or None, type)]``, or None."""
    comp = {"reference": "U1", "lib_id": lib_id, "value": value, "type": "ic", "description": description,
            "pins": [{"number": str(n), "name": name, "type": typ} for n, (name, _, typ) in enumerate(pins, 1)]}
    nets = {}
    for n, (name, net, typ) in enumerate(pins, 1):
        nets.setdefault(net or f"__unnamed_{n}", {"pins": []})["pins"].append(
            {"component": "U1", "pin_number": str(n), "pin_name": name, "pin_type": typ})
    return next(iter(detect_power_regulators(build_analysis_context([comp], nets, {}), [])), None)


def _topology(*args, **kw):
    return (_record(*args, **kw) or {}).get("topology")


_FB_ONLY = [("VIN", "+12V", "power_in"), ("GND", "GND", "power_in"), ("FB", "+3V3", "input"),
            ("VSW", None, "output")]
_LDO = [("IN", "+5V", "power_in"), ("OUT", "+3V3", "power_out"), ("GND", "GND", "power_in")]


class FeedbackPinOnly(unittest.TestCase):
    def test_known_switching_part(self):
        for value, lib_id in (("LM2675M-3.3", "Lib:LM2675M-3.3"), ("LM2577", "Lib:LM2577"), ("U5", "Lib:LM2577"),
                              ("R-78E3.3-0.5", "Lib:R-78E3.3-0.5"), ("OKI-78SR-3.3/1.5-W36-C", "Lib:MODULE")):
            with self.subTest(value):
                reg = _record(value, lib_id, _FB_ONLY)
                self.assertEqual(reg["topology"], "switching")
                self.assertIn("switching_frequency_hz", reg)

    def test_any_other_part_stays_unknown(self):
        for value in ("LM2676", "LM26750", "TPS7A4701", "R78K7", "LM317"):
            with self.subTest(value):
                self.assertEqual(_topology(value, "Lib:PART", _FB_ONLY), "unknown")


class PinsNotConnectedInside(unittest.TestCase):
    def _labels(self, extra, value="TPS7A7300", lib_id="Lib:TPS7A7300", **kw):
        return _topology(value, lib_id, _LDO[:2] + extra + [("GND", "GND", "power_in")], **kw)

    def test_left_out_of_the_pin_count(self):
        for name, typ in (("NC", "passive"), ("NC", "unspecified"), ("N/C", "input"), ("N.C.", "passive"),
                          ("DNC", "passive"), ("NIC", "passive"), ("NC", "free"), ("", "no_connect"),
                          ("8", "unconnected")):
            with self.subTest((name, typ)):
                self.assertEqual(self._labels([(name, None, typ)] * 12), "LDO")
        for form in ("NC{}", "NC_{}", "NC@{}", "DNC_{}"):
            with self.subTest(form):
                self.assertEqual(self._labels([(form.format(i), None, "passive") for i in range(1, 13)]), "LDO")

    def test_known_switching_part_with_many_nc_pins(self):
        pins = [("VIN", "+12V", "power_in"), ("VSW", "SWN", "output"), ("FB", "+5V", "input"), ("GND", "GND", "power_in")]
        self.assertEqual(_topology("LM2675-5-WSON-16", "Lib:LM2675-5-WSON-16", pins + [("NC", None, "no_connect")] * 9),
                         "switching")

    def test_pins_that_have_a_function_count(self):
        # unconnected on the sheet, not inside the part
        for form in ("GPIO{}", "NCS{}", "NC/PG{}", "INC{}", "SYNC{}", "ADJ/NC{}"):
            with self.subTest(form):
                self.assertEqual(self._labels([(form.format(i), None, "passive") for i in range(1, 13)]),
                                 "ic_with_internal_regulator")
        # "free" says how KiCad checks the pin, also on GND and EN pins
        self.assertEqual(self._labels([(f"P{i}", None, "free") for i in range(12)]), "ic_with_internal_regulator")

    def test_an_efuse_keeps_them(self):
        for value, lib_id, description in (
                ("TPS25921", "Power_Protection:TPS25921", ""),
                ("EFUSE1", "Lib:EFUSE1", "eFuse with overvoltage protection")):
            with self.subTest(value):
                self.assertEqual(self._labels([("NC", None, "no_connect")] * 12, value, lib_id, description=description),
                                 "ic_with_internal_regulator")

    def test_a_regulator_that_mentions_its_protection_is_no_protector(self):
        self.assertEqual(self._labels([("NC", None, "no_connect")] * 12,
                                      description="LDO regulator with overcurrent protection"), "LDO")


if __name__ == "__main__":
    unittest.main()
