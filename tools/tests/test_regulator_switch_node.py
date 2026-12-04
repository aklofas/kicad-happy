"""A regulator whose switch net carries no inductor finds it on another switch, input or output pin
of the part; a part with a pin named SW (a PLL's fast-lock switch) whose only inductor sits on an
RF output or supply pin is not a regulator."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402


def _regulators(value, lib_id, pins, parts=()):
    """Regulator records for U1 with *pins* ``[(num, name, net)]`` (nets in that order) and two-pin
    *parts* ``[(ref, type, value, net1, net2)]``."""
    comps = [{"reference": "U1", "lib_id": lib_id, "value": value, "type": "ic",
              "pins": [{"number": n, "name": name} for n, name, _ in pins]}]
    nets = {}
    for num, name, net in pins:
        nets.setdefault(net, {"pins": []})["pins"].append(
            {"component": "U1", "pin_number": num, "pin_name": name})
    for ref, typ, val, n1, n2 in parts:
        comps.append({"reference": ref, "lib_id": "Device:" + ref[0], "value": val, "type": typ,
                      "pins": [{"number": "1", "name": ""}, {"number": "2", "name": ""}]})
        for num, net in (("1", n1), ("2", n2)):
            nets.setdefault(net, {"pins": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_name": ""})
    return detect_power_regulators(build_analysis_context(comps, nets, {}), [])


# ADF4351 PLL: SW is the fast-lock switch to ground, RFOUTA+ is pulled up to the VCO supply
# through an inductor, AVDD is fed through a ferrite bead.
_ADF4351_PINS = [("1", "CLK", "SCK"), ("2", "DATA", "MOSI"), ("3", "LE", "PLL_LE"), ("4", "CE", "PLL_CE"),
                 ("5", "SW", "PLL_SW"), ("6", "VP", "+3V3"), ("7", "CPOUT", "CP"), ("8", "CPGND", "GND"),
                 ("10", "AVDD", "AVDD"), ("12", "RFOUTA+", "RF_OUT_A+"), ("13", "RFOUTA-", "RF_OUT_A-"),
                 ("16", "VVCO", "+3V3"), ("20", "VTUNE", "VTUNE"), ("22", "RSET", "RSET"),
                 ("26", "DVDD", "+3V3"), ("28", "MUXOUT", "MUXOUT"), ("29", "REFIN", "REFCLK")]
_ADF4351_PARTS = [("L1", "inductor", "3.9nH", "RF_OUT_A+", "+3V3"),
                  ("FB1", "ferrite_bead", "600R", "+3V3", "AVDD")]


class SwitchNodeInductor(unittest.TestCase):
    def test_pll_with_an_inductor_on_its_rf_output_is_not_a_regulator(self):
        regs = _regulators("ADF4351BCPZ", "RF_Synthesizer:ADF4351", _ADF4351_PINS, _ADF4351_PARTS)
        self.assertEqual([r["ref"] for r in regs], [])

    def test_converter_keeps_the_inductor_on_its_second_switch_pin(self):
        # SW1 and SW2 on separate nets (the symbol's two switch pins never joined); the inductor
        # sits on SW2
        pins = [("1", "VIN", "+12V"), ("2", "SW1", "SW_A"), ("3", "SW2", "SW_B"), ("4", "VBST", "BST"),
                ("5", "VFB", "FB"), ("6", "EN", "+12V"), ("7", "GND", "GND")]
        parts = [("L1", "inductor", "2.2uH", "+3V3", "SW_B"), ("C1", "capacitor", "100nF", "BST", "SW_A")]
        regs = _regulators("TPS54325", "Regulator_Switching:TPS54325", pins, parts)
        self.assertEqual([(r["ref"], r.get("inductor")) for r in regs], [("U1", "L1")])

    def test_boost_finds_its_inductor_on_its_input(self):
        # Both SW pins drawn on the output rail; the inductor runs from VIN to the diode's anode, so
        # only the input pin reaches it
        pins = [("1", "GND", "GND"), ("2", "EN", "VIN_SEL"), ("3", "SW", "BOOST_OUT"),
                ("4", "VIN", "VIN_SEL"), ("5", "FB", "FB"), ("6", "SW", "BOOST_OUT")]
        parts = [("L1", "inductor", "33uH", "VIN_SEL", "SW_A"), ("D1", "diode", "SS54", "SW_A", "BOOST_OUT"),
                 ("R1", "resistor", "47k", "BOOST_OUT", "FB"), ("R2", "resistor", "4.7k", "FB", "GND"),
                 ("C1", "capacitor", "22uF", "VIN_SEL", "GND"), ("C2", "capacitor", "22uF", "BOOST_OUT", "GND")]
        regs = _regulators("XL6019E1", "Regulator_Switching:XL6019", pins, parts)
        self.assertEqual([(r["ref"], r.get("inductor")) for r in regs], [("U1", "L1")])


if __name__ == "__main__":
    unittest.main()
