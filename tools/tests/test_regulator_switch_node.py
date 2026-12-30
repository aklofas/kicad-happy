"""A regulator's inductor sits on one of the part's own switch pins (or, on a boost whose switch pin is
not drawn on it, runs from the input pin to the rectifier's anode); a part with a pin named SW (a PLL's
fast-lock switch) whose only inductor sits on an RF output or supply pin is not a regulator. The output
is the inductor's other end, the named rail behind a sense shunt there, the rail behind a boost's
rectifier, or a buck-boost's output pin."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import (  # noqa: E402
    audit_power_pin_dc_paths, audit_rail_sources, detect_design_observations, detect_power_regulators)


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


def _context(value, lib_id, pins, parts=(), pin_types=None, unfitted=()):
    """Context of U1 with *pins* ``[(num, name, net)]`` (*pin_types*: name -> type) and *parts*
    ``[(ref, type, value, {pin number: (pin name, net)})]`` or ``[(ref, type, value, net1, net2)]``;
    the references in *unfitted* are marked DNP."""
    comps, nets = [], {}
    def add(ref, typ, val, lib, pinout):
        comps.append({"reference": ref, "lib_id": lib, "value": val, "type": typ, "dnp": ref in unfitted,
                      "pins": [{"number": n, "name": name} for n, name, _ in pinout]})
        for num, name, net in pinout:
            nets.setdefault(net, {"pins": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_name": name,
                 "pin_type": (pin_types or {}).get(name, "passive") if ref == "U1" else "passive"})
    add("U1", "ic", value, lib_id, pins)
    for ref, typ, val, *nodes in parts:
        pinout = nodes[0] if isinstance(nodes[0], dict) else {"1": ("", nodes[0]), "2": ("", nodes[1])}
        add(ref, typ, val, "Device:" + ref[0], [(n, name, net) for n, (name, net) in pinout.items()])
    return build_analysis_context(comps, nets, {})


def _divider(top, mid, r_top="R91", r_bottom="R92", ratio=0.2):
    return {"top_net": top, "mid_net": mid, "bottom_net": "GND", "ratio": ratio,
            "r_top": {"ref": r_top, "ohms": 40000.0, "value": "40k"},
            "r_bottom": {"ref": r_bottom, "ohms": 10000.0, "value": "10k"}}


def _record(*args, dividers=(), **kw):
    """U1's regulator record, or None."""
    return next(iter(detect_power_regulators(_context(*args, **kw), list(dividers))), None)


def _diode(ref, anode, cathode):
    return (ref, "diode", "SS54", {"1": ("K", cathode), "2": ("A", anode)})


_BUCK = [("1", "VIN", "+12V"), ("2", "SW", "SWN"), ("3", "GND", "GND"), ("4", "FB", "FBN"), ("5", "BST", "BSTN")]
_BUCK_LIB = ("TPS54331", "Regulator_Switching:TPS54331")
_BUCK_CAP = ("C9", "capacitor", "100n", "BSTN", "SWN")


class InductorOnTheSwitchPin(unittest.TestCase):
    def _none_named(self, pins, parts, value="TPS54331", output=None):
        reg = _record(value, "Regulator_Switching:" + value, pins, parts)
        self.assertIsNotNone(reg)
        self.assertIsNone(reg.get("inductor"))
        self.assertIsNone(reg.get("sw_net"))
        self.assertEqual(reg.get("output_rail"), output)

    def test_an_inductor_on_another_pin_is_not_the_converters(self):
        # an inductor wired to the bootstrap pin instead of the switch pin
        self._none_named(_BUCK, [("L1", "inductor", "10u", "BSTN", "+5V"), ("C9", "capacitor", "100n", "BSTN", "SWN")])
        # an input filter
        self._none_named(_BUCK, [("L1", "inductor", "10u", "VBUS", "+12V"), ("C1", "capacitor", "10u", "+12V", "GND")])
        # a module's inductor is inside; the one on its output is a filter
        module = _BUCK + [("6", "VOUT", "+3V3")]
        self._none_named(module, [("L1", "inductor", "1u", "+3V3", "+3V3_RF")], value="LMZM33602", output="+3V3")

    def test_an_fm_transmitters_antenna_inductor_makes_no_regulator(self):
        pins = [("8", "SW", "FM_SW"), ("16", "OUT", "FMOUT"), ("5", "GND", "GND"), ("9", "VDD", "+3V3"),
                ("1", "SCL", "SCL"), ("2", "SDA", "SDA")]
        self.assertIsNone(_record("KT0803L", "Radio:KT0803L", pins, [("L5", "inductor", "100n", "FMOUT", "ANT")]))

    def test_debug_and_supply_pins_that_start_like_a_switch_pin_are_none(self):
        for name in ("SWDIO", "SWCLK", "SWO", "SWDIO/PA13", "SWIN", "SWOUT", "SWEN", "LXSNS", "VLXBST"):
            with self.subTest(name):
                self._none_named(_BUCK + [("7", name, "OTHER")], [("L1", "inductor", "10u", "OTHER", "+5V")])
        # port H of a microcontroller
        mcu = _BUCK + [("7", "PH1", "OTHER"), ("8", "PA0", "N1"), ("9", "PB1", "N2")]
        self._none_named(mcu, [("L1", "inductor", "10u", "OTHER", "+5V")], value="TPS65000")

    def test_numbered_and_lettered_switch_pins(self):
        for name in ("SW2", "SW_2", "SW1A", "SWN", "SWAB2", "LX2-1", "LX__1", "SW@1", "LX_(PAD)", "PH2", "VLX2", "SW/NC"):
            with self.subTest(name):
                reg = _record(*_BUCK_LIB, _BUCK + [("7", name, "SW_B")], [("L1", "inductor", "10u", "+5V", "SW_B")])
                self.assertEqual((reg.get("inductor"), reg.get("sw_net"), reg.get("output_rail")),
                                 ("L1", "SW_B", "+5V"))

    def test_a_grounded_channel_does_not_take_another_circuits_inductor(self):
        pins = [("1", "LX4", "GND"), ("2", "LX2", "LXB"), ("3", "GND", "GND"), ("4", "FB2", "FBN"), ("5", "VIN", "+5V")]
        reg = _record("MAX8819", "PMIC:MAX8819", pins, [
            ("L7", "inductor", "3.9n", "RF", "GND"), ("L2", "inductor", "4.7u", "LXB", "+1V8")])
        self.assertEqual((reg.get("inductor"), reg.get("sw_net"), reg.get("output_rail")), ("L2", "LXB", "+1V8"))

    def test_inductor_behind_a_shunt_on_the_switch_pin(self):
        reg = _record(*_BUCK_LIB, _BUCK, [("R1", "resistor", "0.01", "SWN", "SW_L"),
                                          ("L1", "inductor", "10u", "SW_L", "+5V")])
        self.assertEqual((reg.get("inductor"), reg.get("sw_net"), reg.get("output_rail")), ("L1", "SW_L", "+5V"))
        # nor does the search reach the inductors of a rail through one
        reg = _record(*_BUCK_LIB, _BUCK, [("R1", "resistor", "0", "SWN", "+5V"),
                                          ("L1", "inductor", "10u", "+5V", "+5V_RF")])
        self.assertIsNone(reg.get("inductor"))
        # a snubber resistor or an unfitted link is no such shunt
        for parts, unfitted in (([("R1", "resistor", "10", "SWN", "SW_L")], ()),
                                ([("R1", "resistor", "0", "SWN", "SW_L")], ("R1",))):
            reg = _record(*_BUCK_LIB, _BUCK, parts + [("L1", "inductor", "10u", "SW_L", "+5V")], unfitted=unfitted)
            self.assertIsNone(reg.get("inductor"))


class BoostInductorOnTheInput(unittest.TestCase):
    """The inductor runs from the input pin to the rectifier's anode; no switch pin is on it."""
    PINS = [("1", "GND", "GND"), ("3", "SW", "BOOST"), ("4", "VIN", "VBAT"), ("5", "FB", "FBN")]

    def _found(self, node, parts, pins=PINS, output="BOOST", **kw):
        reg = _record("TPS61040", "Regulator_Switching:TPS61040", pins,
                      [("L1", "inductor", "33u", "VBAT", node)] + parts, dividers=[_divider(output, "FBN")], **kw)
        return reg.get("inductor"), reg.get("sw_net"), reg.get("output_rail")

    def test_switch_pin_drawn_on_the_cathode_side(self):
        self.assertEqual(self._found("NODE", [_diode("D1", "NODE", "BOOST")]), ("L1", "NODE", "BOOST"))

    def test_controller_with_an_external_switch(self):
        # the controller's SW pin senses the source of the external FET
        fet = {"1": ("S", "SENSE"), "4": ("G", "NGATE"), "5": ("D", "NODE")}
        pins = [("8", "SW", "SENSE"), ("5", "NGATE", "NGATE"), ("6", "VIN", "VBAT"), ("4", "FB", "FBN"), ("2", "GND", "GND")]
        for typ in ("transistor", "other"):
            with self.subTest(typ):
                parts = [("Q1", typ, "", fet), _diode("D1", "NODE", "BOOST"), ("R4", "resistor", "20m", "SENSE", "GND")]
                self.assertEqual(self._found("NODE", parts, pins), ("L1", "NODE", "BOOST"))

    def test_an_input_filter_is_not_the_boost_inductor(self):
        filter_cap = ("C1", "capacitor", "10u", "NODE", "GND")
        fet = ("Q1", "transistor", "AO3400", {"1": ("G", "HG"), "2": ("S", "BOOST"), "3": ("D", "NODE")})
        self.assertIsNone(self._found("NODE", [filter_cap, fet])[0])
        # nor is one whose diode points the other way, or whose node only drives a gate
        self.assertIsNone(self._found("NODE", [_diode("D1", "BOOST", "NODE")])[0])
        gate = ("Q1", "transistor", "AO3400", {"1": ("G", "NODE"), "2": ("S", "GND"), "3": ("D", "BOOST")})
        self.assertIsNone(self._found("NODE", [gate])[0])


class OutputPastTheInductor(unittest.TestCase):
    def _output(self, parts, pins=_BUCK, dividers=(), **kw):
        return _record(*_BUCK_LIB, pins, parts, dividers=dividers, **kw).get("output_rail")

    def _buck(self, *parts, **kw):
        return self._output([("L1", "inductor", "10u", "SWN", "LOUT"), *parts], **kw)

    def test_a_shunt_or_link_is_crossed_to_a_named_rail(self):
        for value in ("0.006", "0R047", "0.1", "0"):
            with self.subTest(value):
                self.assertEqual(self._buck(("R5", "resistor", value, "LOUT", "+5V")), "+5V")

    def test_capacitors_ahead_of_the_link_stand_in_for_missing_ones(self):
        def caps(link, net):
            reg = _record(*_BUCK_LIB, _BUCK, [
                ("L1", "inductor", "10u", "SWN", "LOUT"), ("R5", "resistor", link, "LOUT", "+5V"),
                ("C1", "capacitor", "22u", "LOUT", "GND"), ("C2", "capacitor", "100n", net, "GND"),
                ("C3", "capacitor", "1n", "LOUT", "+5V"), ("C4", "capacitor", "10p", "LOUT", "FBN")])
            self.assertFalse([k for k in reg if k.startswith("_inductor")])
            return [c["ref"] for c in reg["output_capacitors"]], [c["role"] for c in reg["compensation_capacitors"]]
        self.assertEqual(caps("0", "+5V"), (["C2"], ["feed_forward"]))
        self.assertEqual(caps("0", "VREF"), (["C1"], ["feed_forward"]))
        self.assertEqual(caps("10", "+5V"), (["C1"], ["feed_forward"]))  # not crossed

    def test_a_rail_with_its_capacitors_ahead_of_the_link_misses_none(self):
        for c1_net, missing in (("LOUT", []), ("ELSEWHERE", [{"output": "+5V"}])):
            ctx = _context(*_BUCK_LIB, _BUCK, [
                ("L1", "inductor", "10u", "SWN", "LOUT"), ("R5", "resistor", "0", "LOUT", "+5V"),
                ("C1", "capacitor", "22u", c1_net, "GND"), ("C2", "capacitor", "10u", "+12V", "GND")])
            found = detect_design_observations(ctx, {"power_regulators": detect_power_regulators(ctx, [])})
            self.assertEqual([f["missing_caps"] for f in found if "missing_caps" in f], missing)

    def test_not_crossed(self):
        shunt = ("R5", "resistor", "0.01", "LOUT", "+5V")
        for name, parts, unfitted in (
                ("resistor", [("R5", "resistor", "1", "LOUT", "+5V")], ()),
                ("unfitted link", [shunt], ("R5",)),
                ("two rails", [shunt, ("R6", "resistor", "0", "LOUT", "+3V3")], ()),
                ("unnamed far side", [("R5", "resistor", "0", "LOUT", "TAP")], ()),
                ("second link", [("R5", "resistor", "0", "LOUT", "TAP"), ("R6", "resistor", "0", "TAP", "+5V")], ()),
                ("ground", [("R5", "resistor", "0", "LOUT", "GND")], ())):
            with self.subTest(name):
                self.assertEqual(self._buck(*parts, unfitted=unfitted), "LOUT")

    def test_a_named_output_is_not_followed_to_another_rail(self):
        self.assertEqual(self._output([("L1", "inductor", "10u", "SWN", "+5V"),
                                       ("R5", "resistor", "0", "+5V", "+5V_USB")]), "+5V")

    def test_a_zero_ohm_link_in_the_input_feed_is_not_crossed(self):
        # a buck whose own input is fed through a 0 ohm link
        pins = [(n, name, "VIN_F" if name == "VIN" else net) for n, name, net in _BUCK]
        self.assertEqual(self._output([("L1", "inductor", "10u", "SWN", "+5V"),
                                       ("R1", "resistor", "0", "+12V", "VIN_F")], pins), "+5V")

    def test_the_input_shunt_of_a_boost_is_not_crossed(self):
        # +12V -> shunt -> inductor -> switch node -> rectifier -> +24V; the controller's input pin is
        # filtered from +12V, or not known
        coil = [("R1", "resistor", "3m", "+12V", "SNS"), ("L1", "inductor", "10u", "SNS", "SWN")]
        fet = {"1": ("G", "HO"), "2": ("S", "SWN"), "3": ("D", "+24V")}
        top = [_divider("+24V", "FBN")]
        for name, parts, dividers, vin in (
                ("transistor", [("Q1", "transistor", "SQJ974", fet)], top, "VCC_F"),
                ("untyped transistor", [("Q1", "other", "SQJ974", fet)], top, "VCC_F"),
                ("diode", [_diode("D1", "SWN", "+24V")], top, "VCC_F"),
                ("LED boost, no divider", [_diode("D1", "SWN", "LED_A")], [], "VCC_F"),
                ("filtered input pin", [("Q1", "ic", "power stage", fet), ("R2", "resistor", "10", "+12V", "VCC_F")],
                 [], "VCC_F"),
                ("input pin on the rail", [("Q1", "transistor", "SQJ974", fet)], top, "+12V")):
            with self.subTest(name):
                pins = [(n, p, vin if p == "VIN" else net) for n, p, net in _BUCK]
                self.assertNotEqual(self._output(coil + parts, pins, dividers), "+12V")

    def test_no_output_when_the_shunt_may_be_on_the_input(self):
        coil = [("R1", "resistor", "3m", "+12V", "SNS"), ("L1", "inductor", "10u", "SNS", "SWN")]
        def fet(drain, name="D"):
            return ("Q1", "transistor", "SQJ974", {"1": ("G", "HO"), "2": ("S", "SWN"), "3": (name, drain)})
        low = ("Q2", "transistor", "SQJ974", {"1": ("G", "LO"), "2": ("S", "GND"), "3": ("D", "SWN")})
        dual = ("Q1", "transistor", "dual", {"1": ("", "HO"), "2": ("", "SWN"), "3": ("", "+24V"), "4": ("", "LO"),
                                             "5": ("", "GND")})
        sepic = [low, ("C1", "capacitor", "10u", "SWN", "CPL"), ("L2", "inductor", "10u", "CPL", "GND"),
                 _diode("D1", "CPL", "+5V")]
        vin_filter = ("R2", "resistor", "10", "SNS", "VCC_F")
        for name, parts, dividers in (
                ("divider not known", [fet("+24V"), low], []),
                ("dual transistor", [dual], []),
                ("divider behind an output shunt", [fet("OUT_S"), ("R3", "resistor", "5m", "OUT_S", "+24V")],
                 [_divider("+24V", "FBN")]),
                ("input filter behind the shunt", [fet("+24V"), low, vin_filter], []),
                ("SEPIC", sepic, [_divider("+5V", "FBN")])):
            with self.subTest(name):
                pins = [(n, p, "VCC_F" if p == "VIN" else net) for n, p, net in _BUCK]
                self.assertIsNone(self._output(coil + parts, pins, dividers))

    def test_a_buck_with_an_external_transistor_is_crossed(self):
        shunt = ("R5", "resistor", "5m", "LOUT", "+5V")
        high = ("Q1", "transistor", "SQJ974", {"1": ("G", "HO"), "2": ("S", "SWN"), "3": ("D", "+24V")})
        low = ("Q2", "transistor", "SQJ974", {"1": ("G", "LO"), "2": ("S", "GND"), "3": ("D", "SWN")})
        apart = [(n, p, "VCC_F" if p == "VIN" else net) for n, p, net in _BUCK]
        own = [(n, p, "+24V" if p == "VIN" else net) for n, p, net in _BUCK]
        for name, pins, parts, dividers in (
                ("input pin on its supply", own, [high, low], []),
                ("input pin filtered from it", apart, [high, low, ("R2", "resistor", "10", "+24V", "VCC_F")], []),
                ("divider on the rail", apart, [high, low], [_divider("+5V", "FBN")]),
                ("divider ahead of the shunt", apart, [high, low], [_divider("LOUT", "FBN")]),
                ("sense pin on the rail", apart + [("6", "SRN", "+5V")], [high, low], []),
                ("low side only", apart, [low], [])):
            with self.subTest(name):
                self.assertEqual(self._buck(shunt, *parts, pins=pins, dividers=dividers), "+5V")

    def test_a_catch_diode_does_not_stop_the_crossing(self):
        self.assertEqual(self._buck(_diode("D1", "GND", "SWN"), ("R5", "resistor", "20m", "LOUT", "+5V"),
                                    dividers=[_divider("+5V", "FBN")]), "+5V")

    def test_both_ends_on_one_net(self):
        self.assertNotEqual(self._output([("L1", "inductor", "10u", "SWN", "SWN"),
                                          ("R5", "resistor", "0", "SWN", "+5V")]), "+5V")

    def test_a_buck_boosts_second_switch_node_is_not_the_output(self):
        base = [("1", "SW1", "SW_A"), ("2", "SW2", "SW_B"), ("3", "GND", "GND"), ("4", "BTST1", "BT1")]
        coil = [("L1", "inductor", "2.2u", "SW_A", "SW_B")]
        for extra, output in (([("5", "SYS", "VSYS")], "VSYS"), ([("5", "PVOUT", "+5V"), ("6", "PVOUT", "+5V")], "+5V"),
                              ([("5", "VSYS", "SYS_RAIL"), ("6", "PSYS", "MON")], "SYS_RAIL"),
                              ([("5", "PVSYS", "SYS_RAIL")], "SYS_RAIL"),
                              ([("5", "VSYS", "GND"), ("6", "PSYS", "MON")], None),
                              ([], None), ([("5", "PVOUT", "+5V"), ("6", "SYS", "+3V3")], None),
                              ([("5", "SYS", "GND")], None)):
            with self.subTest(extra):
                reg = _record("BQ25792", "Battery_Management:BQ25792", base + extra, coil)
                self.assertEqual((reg.get("inductor"), reg.get("output_rail")), ("L1", output))


class BoostOutput(unittest.TestCase):
    """The rail behind the rectifier that tops the feedback divider, when the inductor's far end is not on
    the part's input pin."""
    PINS = [("1", "SW", "SWN"), ("2", "GND", "GND"), ("3", "FB", "FBN"), ("4", "VIN", "VIN_F")]
    COIL = ("L1", "inductor", "10u", "VBAT", "SWN")
    OUT = [_divider("VBOOST", "FBN")]

    def _nets(self, parts, dividers=(), pins=PINS):
        reg = _record("LM5158", "Regulator_Switching:LM5158", pins, parts, dividers=dividers)
        self.assertNotIn("_far_side_is_input", reg)
        return reg.get("output_rail"), reg.get("fb_net")

    def _output(self, *args, **kw):
        return self._nets(*args, **kw)[0]

    @staticmethod
    def _fet(drain, ref="Q1", source="SWN", typ="transistor"):
        return (ref, typ, "SQJ974", {"1": ("G", ref + "_G"), "2": ("S", source), "3": ("D", drain)})

    def test_behind_a_diode(self):
        # the input pin behind a filter, on the output (it starts through the diode), or not known
        for vin in ("VIN_F", "VBOOST", None):
            pins = self.PINS[:3] + ([("4", "VIN", vin)] if vin else [])
            self.assertEqual(self._output([self.COIL, _diode("D1", "SWN", "VBOOST")], self.OUT, pins), "VBOOST", vin)

    def test_behind_a_synchronous_rectifier(self):
        low = self._fet("SWN", "Q2", "GND")
        for typ in ("transistor", "other"):
            self.assertEqual(self._output([self.COIL, low, self._fet("VBOOST", typ=typ)], self.OUT), "VBOOST", typ)

    def test_behind_an_input_shunt_or_filter(self):
        for part in (("R1", "resistor", "0.1", "VBAT", "SNS"), ("FB1", "ferrite_bead", "600R", "VBAT", "SNS")):
            coil = ("L1", "inductor", "10u", "SNS", "SWN")
            self.assertEqual(self._output([part, coil, _diode("D1", "SWN", "VBOOST")], self.OUT), "VBOOST", part[0])

    def test_the_channel_whose_rectifier_is_on_the_switch_node(self):
        pins = self.PINS[:2] + [("3", "FB1", "FB_A"), ("4", "VIN", "VIN_F"), ("5", "FB2", "FB_B")]
        other, boost = _divider("+3V3", "FB_A"), _divider("VBOOST", "FB_B", "R93", "R94")
        for vin in ("VIN_F", "VBAT"):
            on = [(n, name, vin if name == "VIN" else net) for n, name, net in pins]
            for dividers in ([other, boost], [boost, other]):
                self.assertEqual(self._nets([self.COIL, _diode("D1", "SWN", "VBOOST")], dividers, on), ("VBOOST", "FB_B"))

    def test_a_buck_keeps_the_inductors_far_end(self):
        coil = ("L1", "inductor", "10u", "SWN", "+5V")
        for name, parts, dividers in (
                ("catch diode", [_diode("D1", "GND", "SWN")], [_divider("+5V", "FBN")]),
                ("synchronous", [self._fet("+12V"), self._fet("SWN", "Q2", "GND")], [_divider("+5V", "FBN")]),
                ("no divider found", [_diode("D1", "GND", "SWN")], []),
                ("divider behind a ferrite", [_diode("D1", "GND", "SWN"), ("FB1", "ferrite_bead", "600R", "+5V", "+5VA")],
                 [_divider("+5VA", "FBN")]),
                ("diode from the output to the switch node", [_diode("D1", "GND", "SWN"), _diode("D2", "+5VA", "SWN")],
                 [_divider("+5VA", "FBN")]),
                ("a diode to a second rail", [_diode("D1", "GND", "SWN"), _diode("D2", "SWN", "+9V")],
                 [_divider("+9V", "FBN", "R93", "R94"), _divider("+5V", "FBN")])):
            self.assertEqual(self._output([coil, *parts], dividers), "+5V", name)

    def test_a_buck_with_an_output_shunt_and_an_input_divider(self):
        # +24V - Q1 - SWN - L1 - VBAT_L - R1 (shunt) - VBAT; the second feedback pin senses the input
        pins = self.PINS[:2] + [("3", "FB", "FBN"), ("4", "VIN", "VIN_F"), ("5", "FB2", "FBI")]
        parts = [("L1", "inductor", "10u", "SWN", "VBAT_L"), ("R1", "resistor", "0.01", "VBAT_L", "VBAT"),
                 self._fet("+24V"), self._fet("SWN", "Q2", "GND")]
        out, sense = _divider("VBAT", "FBN"), _divider("+24V", "FBI", "R93", "R94")
        for dividers in ([out, sense], [sense, out]):
            self.assertNotEqual(self._output(parts, dividers, pins), "+24V")

    def test_a_sepic_is_not_read_as_a_boost(self):
        # its rectifier sits behind the coupling capacitor, not on the switch node
        sepic = [self.COIL, ("C1", "capacitor", "10u", "SWN", "CPL"), ("L2", "inductor", "10u", "CPL", "GND"),
                 _diode("D1", "CPL", "VBOOST")]
        self.assertEqual(self._output(sepic, self.OUT), "VBAT")

    def test_a_divider_the_rectifier_does_not_feed(self):
        for name, parts, dividers in (
                ("on another pin", [_diode("D1", "SWN", "VBOOST")], [_divider("VBOOST", "MON")]),
                ("from another rail", [_diode("D1", "SWN", "LED_A")], [_divider("VREF", "FBN")]),
                ("on the switch node", [_diode("D1", "SWN", "VBOOST")], [_divider("SWN", "FBN")])):
            self.assertEqual(self._output([self.COIL, *parts], dividers), "VBAT", name)

    def test_reservoir_capacitors_do_not_size_a_boosts_load(self):
        def load(farads, parts, divider, vin):
            pins = self.PINS[:3] + [("4", "VIN", vin)]
            caps = [("C1", "capacitor", farads, divider["top_net"], "GND")]
            power = _record("LM5158", "Regulator_Switching:LM5158", pins, parts + caps,
                            dividers=[divider])["power_dissipation"]
            return power["estimated_iout_A"], power["_iout_provenance"]["basis"]

        boost = [("L1", "inductor", "10u", "+5V", "SWN"), _diode("D1", "SWN", "+12V")], _divider("+12V", "FBN"), "+5V"
        buck = [("L1", "inductor", "10u", "SWN", "+5V"), _diode("D1", "GND", "SWN")], _divider("+5V", "FBN"), "+12V"
        for farads in ("200u", "1000u"):
            self.assertEqual(load(farads, *boost), load("DNP", *boost), farads)
        self.assertEqual(load("1000u", *boost)[0], 0.2)
        self.assertEqual(load("100u", *boost), (1.0, "total_cout_100uF"))
        self.assertEqual(load("1000u", *buck), (2.0, "total_cout_1000uF"))

    def test_open_jumpers_on_both_sides_are_reported(self):
        # VCC_IN (sourced) - JP1 (open) - +BATT - L1 - SWN - D1 - +48VOUT - JP2 (open) - +48V
        jumpers = [{"reference": ref, "default_state": "open", "nets": nets}
                   for ref, nets in (("JP1", ["VCC_IN", "+BATT"]), ("JP2", ["+48VOUT", "+48V"]))]
        parts = [("L1", "inductor", "10u", "+BATT", "SWN"), _diode("D1", "SWN", "+48VOUT"),
                 *((j["reference"], "jumper", "", *j["nets"]) for j in jumpers)]
        ctx = _context("LM5158", "Regulator_Switching:LM5158", self.PINS[:3] + [("4", "BIAS", "+BATT")], parts)
        ctx.nets["VCC_IN"]["has_pwr_flag"] = True
        found = audit_rail_sources(ctx, detect_power_regulators(ctx, [_divider("+48VOUT", "FBN")]), jumpers)
        self.assertEqual({(f["nets"][0], f["rule_id"]) for f in found}, {("+BATT", "RS-002"), ("+48V", "RS-002")})


class UnfittedInductor(unittest.TestCase):
    PARTS = [("L1", "inductor", "10u", "SWN", "+5V")]

    def test_not_named_but_the_rail_stays(self):
        for parts, unfitted in ((self.PARTS, ("L1",)), ([("L1", "inductor", "DNP", "SWN", "+5V")], ())):
            reg = _record(*_BUCK_LIB, _BUCK, parts, unfitted=unfitted)
            self.assertNotIn("inductor", reg)
            self.assertEqual((reg["sw_net"], reg["output_rail"]), ("SWN", "+5V"))

    def test_an_unfitted_regulator_keeps_its_unfitted_inductor(self):
        reg = _record(*_BUCK_LIB, _BUCK, self.PARTS, unfitted=("U1", "L1"))
        self.assertEqual((reg["inductor"], reg["output_rail"]), ("L1", "+5V"))

    def test_a_fitted_alternative_comes_first(self):
        reg = _record(*_BUCK_LIB, _BUCK, self.PARTS + [("L2", "inductor", "22u", "SWN", "+5V")], unfitted=("L1",))
        self.assertEqual(reg["inductor"], "L2")


class HalfBridgeOutputs(unittest.TestCase):
    PINS = [("1", "VM", "+12V"), ("2", "IN1", "PWM_A"), ("3", "IN2", "PWM_B"), ("4", "OUT1", "MOT_A"),
            ("5", "OUT2", "MOT_B"), ("6", "GND", "GND")]
    TYPES = {"IN1": "input", "IN2": "input", "OUT1": "output", "OUT2": "output", "VM": "power_in", "GND": "power_in"}
    # the library's name holds a regulator word
    LIB = ("DRV8837", "PMIC-Full-Half-Bridge-Drivers:DRV8837")

    def test_a_motor_driver_is_not_a_regulator(self):
        self.assertIsNone(_record(*self.LIB, self.PINS, pin_types=self.TYPES))

    def test_a_dual_ldo_is(self):
        named = [(n, p, {"PWM_A": "+5V", "PWM_B": "+5V", "MOT_A": "+3V3", "MOT_B": "+1V8"}.get(net, net))
                 for n, p, net in self.PINS]
        self.assertIsNotNone(_record("TLV7103318", "Regulator_Linear:TLV7103318", named, pin_types=self.TYPES))
        # its nets carry no rail name, its pins are typed as power
        types = {"IN1": "power_in", "IN2": "power_in", "OUT1": "power_out", "OUT2": "power_out"}
        self.assertIsNotNone(_record("TLV7103318", "Regulator_Linear:TLV7103318", self.PINS, pin_types=types))


class SwitchPinIsNoSupplyPin(unittest.TestCase):
    """A converter's switch pins typed power_in have no DC path of their own to prove."""
    def _pp001(self, pins, types, parts):
        ctx = _context(*_BUCK_LIB, pins, parts, pin_types=types)
        regs = detect_power_regulators(ctx, [])
        return [f["pins"] for f in audit_power_pin_dc_paths(ctx, power_regulators=regs)]

    def test_only_the_converters_own_switch_pins_are_left_out(self):
        pins = [("1", "VIN", "+12V"), ("2", "SW1", "SW_A"), ("3", "SW2", "SW_B"), ("4", "GND", "GND"),
                ("5", "FB", "FBN"), ("6", "VDDA", "ANA")]
        types = {"SW1": "power_in", "SW2": "power_in", "VDDA": "power_in", "VIN": "power_in"}
        parts = [("L1", "inductor", "10u", "SW_A", "SW_B"), ("C1", "capacitor", "100n", "SW_A", "X1"),
                 ("C2", "capacitor", "100n", "SW_B", "X2"), ("C3", "capacitor", "100n", "ANA", "X3")]
        self.assertEqual(self._pp001(pins, types, parts), [["U1.6 (VDDA)"]])
        # a supply pin wired to the switch node by mistake is still reported
        pins[-1] = ("6", "VDDA", "SW_A")
        self.assertEqual(self._pp001(pins, types, parts), [["U1.6 (VDDA)"]])


if __name__ == "__main__":
    unittest.main()
