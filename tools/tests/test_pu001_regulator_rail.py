"""PU-001 does not ask for a pull resistor on a pin tied straight to a regulator's input or output
rail, whatever that rail's name: an enable strapped to VIN on an unnamed net, or a mode pin held
at another regulator's output. An enable on a signal net still gets its pull-up request.
"""
import unittest

from tools.tests.test_validation_w4 import ctx_of, ic, res, rule, vd


def _findings(nets, regulators, parts=()):
    comps = [ic("U1", "MT3608"), ic("U2", "AP2112K-3.3")] + list(parts)
    return [f["summary"] for f in rule(vd.validate_pullups(ctx_of(comps, nets, {"GND"}), None, regulators),
                                       "PU-001")]


_REGS = [{"ref": "U1", "input_rail": "__unnamed_9", "output_rail": "BOOST_OUT"},
         {"ref": "U2", "input_rail": "BOOST_OUT", "output_rail": "__unnamed_4"}]


class PullOnARegulatorRail(unittest.TestCase):
    def test_enable_tied_to_the_unnamed_input_rail_needs_no_pull_up(self):
        nets = {"__unnamed_9": [("U1", "1", "VIN", "power_in"), ("U1", "2", "EN", "input")]}
        self.assertEqual(_findings(nets, _REGS), [])

    def test_mode_pin_on_another_regulators_output_needs_no_pull_down(self):
        nets = {"__unnamed_4": [("U2", "5", "VOUT", "power_out"), ("U1", "3", "MODE", "input")]}
        self.assertEqual(_findings(nets, _REGS), [])

    def test_enable_on_a_signal_net_keeps_its_pull_up_request(self):
        nets = {"PWR_EN": [("U1", "2", "EN", "input"), ("J1", "1", "1", "passive")]}
        parts = [{"reference": "J1", "type": "connector", "value": "Conn_01x02"}]
        self.assertEqual(_findings(nets, _REGS, parts), ["U1 pin EN (PWR_EN) missing pull-up resistor"])

    def test_without_the_regulator_list_the_unnamed_rail_is_still_checked(self):
        nets = {"__unnamed_9": [("U1", "1", "VIN", "power_in"), ("U1", "2", "EN", "input")]}
        self.assertEqual(_findings(nets, None), ["U1 pin EN (__unnamed_9) missing pull-up resistor"])


if __name__ == "__main__":
    unittest.main()
