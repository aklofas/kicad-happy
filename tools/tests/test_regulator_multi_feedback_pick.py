# tools/tests/test_regulator_multi_feedback_pick.py
"""A regulator with several feedback pins estimates Vout from the divider that sets its output, whatever the pin order."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_power_regulators, detect_voltage_dividers  # noqa: E402


def _regulator(value, lib_id, pins, dividers, reverse=False):
    """The U1 record for *pins* {num: (name, net)} with resistor dividers [(top_net, mid_net, r_top, r_bottom)] to GND.

    *reverse* enumerates U1's pins in the opposite order.
    """
    comps = [{"reference": "U1", "lib_id": lib_id, "value": value, "type": "ic",
              "pins": [{"number": n, "name": name} for n, (name, _) in pins.items()]}]
    nets = {}
    pin_items = list(pins.items())
    for num, (name, net) in (reversed(pin_items) if reverse else pin_items):
        nets.setdefault(net, {"pins": []})["pins"].append(
            {"component": "U1", "pin_number": num, "pin_name": name})
    for i, (top, mid, r_top, r_bot) in enumerate(dividers):
        for ref, val, n1, n2 in ((f"R{2 * i + 1}", r_top, top, mid), (f"R{2 * i + 2}", r_bot, mid, "GND")):
            comps.append({"reference": ref, "lib_id": "Device:R", "value": val, "type": "resistor",
                          "pins": [{"number": "1", "name": ""}, {"number": "2", "name": ""}]})
            for num, net in (("1", n1), ("2", n2)):
                nets.setdefault(net, {"pins": []})["pins"].append(
                    {"component": ref, "pin_number": num, "pin_name": ""})
    ctx = build_analysis_context(comps, nets, {})
    vds = detect_voltage_dividers(ctx)["voltage_dividers"]
    regs = [r for r in detect_power_regulators(ctx, vds) if r["ref"] == "U1"]
    assert len(regs) == 1, regs
    return regs[0]


# Dual adjustable LDO with one output pin, on channel 2's rail
_DUAL_ADJ = {"1": ("IN", "+5V"), "2": ("OUT", "+3V3"), "3": ("ADJ1", "ADJ1_NET"),
             "4": ("ADJ2", "ADJ2_NET"), "5": ("GND", "GND")}

# TPS63070 buck-boost: FB2 is a mode-select pin tied to GND, FB carries the divider
_TPS63070 = {"1": ("FB2", "GND"), "2": ("VIN", "+12V"), "3": ("L1", "SW1"), "4": ("L2", "SW2"),
             "5": ("VOUT", "+5V"), "6": ("FB", "FB_NET"), "7": ("GND", "GND"), "8": ("EN", "+12V")}


# Dual part on channel 2's rail: ADJ2 senses the output directly, ADJ1 carries the other channel's divider
_DUAL_ONE_FIXED = {"1": ("IN", "+5V"), "2": ("OUT", "+3V3"), "3": ("ADJ1", "ADJ1_NET"),
                   "4": ("ADJ2", "+3V3"), "5": ("GND", "GND")}


_TYPES = {"U": "ic", "L": "inductor", "R": "resistor", "C": "capacitor", "D": "diode"}


def _record(parts):
    """The U1 record for ``(ref, value, {pin_num: (pin_name, net)})`` parts, dividers found from the nets."""
    comps, nets = [], {}
    for ref, value, pins in parts:
        comps.append({"reference": ref, "lib_id": "", "value": value, "type": _TYPES[ref.rstrip("0123456789")],
                      "pins": [{"number": n, "name": name} for n, (name, _) in pins.items()]})
        for num, (name, net) in pins.items():
            nets.setdefault(net, {"pins": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_name": name})
    ctx = build_analysis_context(comps, nets, {})
    vds = detect_voltage_dividers(ctx)["voltage_dividers"]
    return next(r for r in detect_power_regulators(ctx, vds) if r["ref"] == "U1")


def _two_pin(ref, value, net1, net2):
    return (ref, value, {"1": ("", net1), "2": ("", net2)})


# LTC3558 buck: L1 from SW to the +4V output; FB also carries a resistor-capacitor compensation leg
# (R15 to COMP_NODE, C18 from COMP_NODE to VC)
_LTC3558 = ("U1", "LTC3558", {"1": ("VIN", "+5V"), "2": ("SW", "SW"), "3": ("FB", "FB"),
                              "4": ("VC", "VC"), "5": ("GND", "GND")})
_COMP_LEG = [_two_pin("R15", "15k", "COMP_NODE", "FB"), _two_pin("C18", "10p", "COMP_NODE", "VC")]


class MultiFeedbackPick(unittest.TestCase):
    def test_feedback_pin_tied_to_the_output_rail_takes_no_other_channels_divider(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                reg = _regulator("DUAL_LDO_ADJ", "Regulator_Linear:DUAL_LDO_ADJ", _DUAL_ONE_FIXED,
                                 [("+1V2", "ADJ1_NET", "10k", "10k")], reverse=reverse)
                self.assertEqual(reg.get("output_rail"), "+3V3")
                self.assertEqual(reg.get("fb_net"), "+3V3")
                self.assertNotIn("feedback_divider", reg)
                self.assertIsNone(reg.get("estimated_vout"))

    def test_divider_on_second_adjust_pin_is_used_under_either_pin_order(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                reg = _regulator("DUAL_LDO_ADJ", "Regulator_Linear:DUAL_LDO_ADJ", _DUAL_ADJ,
                                 [("+3V3", "ADJ2_NET", "33k", "10k")], reverse=reverse)
                self.assertEqual(reg.get("fb_net"), "ADJ2_NET")
                self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R1")

    def test_divider_whose_top_is_the_output_rail_wins_over_the_first_pin_by_name(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                reg = _regulator("DUAL_LDO_ADJ", "Regulator_Linear:DUAL_LDO_ADJ", _DUAL_ADJ,
                                 [("+1V8", "ADJ1_NET", "12k", "10k"), ("+3V3", "ADJ2_NET", "33k", "10k")],
                                 reverse=reverse)
                self.assertEqual(reg.get("output_rail"), "+3V3")
                self.assertEqual(reg.get("fb_net"), "ADJ2_NET")
                self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R3")

    def test_feedback_pins_without_a_divider_pick_the_first_by_name(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                reg = _regulator("DUAL_LDO_ADJ", "Regulator_Linear:DUAL_LDO_ADJ", _DUAL_ADJ, [],
                                 reverse=reverse)
                self.assertEqual(reg.get("fb_net"), "ADJ1_NET")

    def test_buck_boost_with_mode_pin_on_ground_estimates_from_its_feedback_divider(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                reg = _regulator("TPS63070", "Regulator_Switching:TPS63070", _TPS63070,
                                 [("+5V", "FB_NET", "100k", "20k")], reverse=reverse)
                self.assertEqual(reg.get("fb_net"), "FB_NET")
                self.assertIsNotNone(reg.get("estimated_vout"))
                self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R1")

    def test_divider_topped_by_output_rail_wins(self):
        reg = _record([_LTC3558, _two_pin("L1", "2.2uH", "SW", "+4V"), *_COMP_LEG,
                       _two_pin("R11", "270k", "+4V", "FB"), _two_pin("R14", "68k", "FB", "GND")])
        self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R11")
        self.assertEqual(reg["estimated_vout"], 3.976)       # 0.8 V x (1 + 270k / 68k)

    def test_compensation_leg_is_not_a_divider(self):
        reg = _record([_LTC3558, _two_pin("L1", "2.2uH", "SW", "+4V"), *_COMP_LEG,
                       _two_pin("R14", "68k", "FB", "GND")])
        self.assertNotIn("feedback_divider", reg)
        self.assertIsNone(reg.get("estimated_vout"))

    def test_single_divider_from_unnamed_top_is_kept(self):
        reg = _record([_LTC3558, _two_pin("L1", "2.2uH", "SW", "Net-(L1-Pad2)"),
                       _two_pin("R1", "100k", "Net-(L1-Pad2)", "FB"), _two_pin("R2", "22k", "FB", "GND")])
        self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R1")
        self.assertEqual(reg["estimated_vout"], 4.436)       # 0.8 V x (1 + 100k / 22k)


def _diode(ref, anode, cathode):
    return (ref, "SS34", {"1": ("K", cathode), "2": ("A", anode)})


def _chip(value, **nets):
    """U1 with the pins *nets* (name -> net), and its GND pin."""
    return ("U1", value, {str(i): (name, net) for i, (name, net) in enumerate([*nets.items(), ("GND", "GND")], 1)})


def _divided(top, mid="FB", refs=("R1", "R2")):
    return [_two_pin(refs[0], "100k", top, mid), _two_pin(refs[1], "22k", mid, "GND")]


class DividerOnTheSwitchNode(unittest.TestCase):
    def _no_estimate(self, reg, output_rail):
        self.assertEqual(reg["feedback_divider"]["r_top"]["ref"], "R1")
        for key in ("estimated_vout", "assumed_vref", "vref_source", "_estimated_vout_provenance"):
            self.assertNotIn(key, reg)
        self.assertEqual(reg.get("output_rail"), output_rail)

    def test_buck(self):
        self._no_estimate(_record([_chip("MP1482", VIN="+12V", SW="SWN", FB="FB"),
                                   _two_pin("L1", "10uH", "SWN", "+3V3"), *_divided("SWN")]), "+3V3")

    def test_boost_does_not_take_its_switch_node_as_the_output(self):
        parts = [_chip("MT3608", IN="+3V3", SW="SWN", FB="FB"), _two_pin("L1", "22uH", "+3V3", "SWN"),
                 _diode("D1", "SWN", "Net-(D1-K)")]
        self._no_estimate(_record(parts + _divided("SWN")), None)
        reg = _record(parts + _divided("Net-(D1-K)"))
        self.assertEqual((reg["output_rail"], reg["estimated_vout"]), ("Net-(D1-K)", 3.327))   # 0.6 V x (1 + 100 / 22)

    def test_second_switch_node(self):
        self._no_estimate(_record([_chip("LTC3440", VIN="VBAT", SW1="SWA", SW2="SWB", VOUT="+3V3", FB="FB"),
                                   _two_pin("L1", "10uH", "SWA", "SWB"), *_divided("SWB")]), "+3V3")

    def test_converter_without_a_recognised_inductor(self):
        self._no_estimate(_record([_chip("MP1482", VIN="+12V", SW="Net-(U1-SW)", FB="FB"), *_divided("Net-(U1-SW)")]), None)
        # a switch pin drawn on a named rail (an inverting MC34063's emitter): the divider measures the rail
        reg = _record([_chip("MP1482", VIN="+12V", SW="+5V", FB="FB"), *_divided("+5V")])
        self.assertIsNotNone(reg.get("estimated_vout"))

    def test_switch_pin_drawn_on_the_output_side_of_the_diode(self):
        reg = _record([_chip("XL6019E1", VIN="+12V", SW="BOOST_OUT", FB="FB"), _two_pin("L1", "33uH", "+12V", "NODE"),
                       _diode("D1", "NODE", "BOOST_OUT"), *_divided("BOOST_OUT")])
        self.assertEqual((reg["sw_net"], reg["output_rail"]), ("NODE", "BOOST_OUT"))
        self.assertIsNotNone(reg.get("estimated_vout"))

    def test_switch_node_that_is_also_the_output(self):
        # both ends of the inductor drawn on one net: the divider does measure the output
        reg = _record([_chip("SD8942", VIN="+12V", SW="VREG_OUT", FB="FB"),
                       _two_pin("L1", "10uH", "VREG_OUT", "VREG_OUT"), *_divided("VREG_OUT")])
        self.assertEqual(reg["output_rail"], "VREG_OUT")
        self.assertIsNotNone(reg.get("estimated_vout"))

    def test_the_real_divider_beside_it_is_used(self):
        parts = [_chip("MT3608", IN="+3V3", SW="SWN", FB="FB"), _two_pin("L1", "22uH", "+3V3", "SWN"),
                 _diode("D1", "SWN", "Net-(D1-K)"), _two_pin("R2", "22k", "FB", "GND")]
        tops = [_two_pin("R1", "47k", "SWN", "FB"), _two_pin("R3", "100k", "Net-(D1-K)", "FB")]
        for order in (tops, tops[::-1]):
            with self.subTest([ref for ref, *_ in order]):
                reg = _record(parts + order)
                self.assertEqual((reg["output_rail"], reg["feedback_divider"]["r_top"]["ref"], reg["estimated_vout"]),
                                 ("Net-(D1-K)", "R3", 3.327))

    def test_a_bare_suffix_does_not_stand_in_for_the_estimate(self):
        buck = [_two_pin("L1", "10uH", "SWN", "+3V3"), *_divided("SWN")]
        self._no_estimate(_record([_chip("AP64501-33", VIN="+12V", SW="SWN", FB="FB"), *buck]), "+3V3")
        # a part number that writes out its output keeps it
        reg = _record([_chip("LM2596S-3.3", VIN="+12V", SW="SWN", FB="FB"), *buck])
        self.assertEqual((reg["estimated_vout"], reg["feedback_divider"]["r_top"]["ref"]), (3.3, "R1"))

    def test_a_divider_on_another_pin_is_not_the_feedback(self):
        for pin in ("EN", "UVLO", "PG", "SS"):
            with self.subTest(pin):
                reg = _record([_chip("MP1482", VIN="+12V", SW="SWN", FB="+3V3", **{pin: "MID"}),
                               _two_pin("L1", "10uH", "SWN", "+3V3"), *_divided("+12V", "MID")])
                self.assertEqual((reg["output_rail"], reg["fb_net"]), ("+3V3", "+3V3"))
                self.assertNotIn("feedback_divider", reg)
                self.assertIsNone(reg.get("estimated_vout"))


class CompensationLeg(unittest.TestCase):
    # on FB1 a compensation leg and its lower resistor, on FB2 the divider of the boost output
    _PARTS = [_chip("BOOST2", IN="+3V3", SW="SWN", FB1="FB1", FB2="FB2", COMP="VC"),
              _two_pin("L1", "22uH", "+3V3", "SWN"), _diode("D1", "SWN", "Net-(D1-K)"),
              _two_pin("R15", "15k", "COMP_NODE", "FB1"), _two_pin("C18", "10p", "COMP_NODE", "VC"),
              _two_pin("R14", "68k", "FB1", "GND")]

    def test_does_not_pick_the_feedback_pin(self):
        reg = _record(self._PARTS + _divided("Net-(D1-K)", "FB2"))
        self.assertEqual((reg["fb_net"], reg["feedback_divider"]["r_top"]["ref"], reg["output_rail"]),
                         ("FB2", "R1", "Net-(D1-K)"))

    def test_does_not_name_the_output_of_a_boost(self):
        reg = _record(self._PARTS)
        self.assertIsNone(reg.get("output_rail"))
        self.assertIsNone(reg.get("estimated_vout"))


if __name__ == "__main__":
    unittest.main()
