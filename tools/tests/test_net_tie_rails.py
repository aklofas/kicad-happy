"""Nets joined by a net tie are one conductor: a supply or ground with no voltage of its own
takes the one the others agree on. The netlist still keeps the nets apart, and a signal or an
earth net tied to a rail gets no voltage."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.netnames import parse_voltage_from_net_name  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.net_analysis import _estimate_rail_voltage  # noqa: E402
from schematic.pipeline import build_rail_map  # noqa: E402
from schematic.system_analyses import analyze_sleep_current  # noqa: E402
from tools.tests.test_ground_evidence import _part, _pin  # noqa: E402


def _ctx(ties, loads=(), config=None, earth_symbol=None, dnp=False):
    """*ties*: (reference, net, net, ...). *loads*: nets each on a supply pin of U1. U1 also has
    a ground pin on GND. *earth_symbol*: a net a ``power:Earth`` symbol sits on."""
    comps, nets = [], {}

    def add(net, pin):
        nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                              "has_pwr_flag": False, "labels": []})["pins"].append(pin)

    add("GND", _pin("U1", "99", "GND", "power_in"))
    for i, net in enumerate(loads, 1):
        add(net, _pin("U1", str(i), "VDD", "power_in"))
    comps.append(_part("U1", "ic", "X", "L:X", [("99", "GND")]
                       + [(str(i), "VDD") for i, _ in enumerate(loads, 1)]))
    for ref, *joined in ties:
        part = _part(ref, "net_tie", f"NetTie_{len(joined)}", f"Device:NetTie_{len(joined)}",
                     [(str(i), str(i)) for i, _ in enumerate(joined, 1)])
        comps.append({**part, "dnp": dnp})
        for i, net in enumerate(joined, 1):
            add(net, _pin(ref, str(i), str(i)))
    if earth_symbol:
        comps.append(_part("#PWR01", "power_symbol", "Earth", "power:Earth", [("1", "~")]))
        add(earth_symbol, _pin("#PWR01", "1", "~", "power_in"))
    return build_analysis_context(comps, nets, {}, source="test", power_rails_config=config)


def _mapped(ctx, regulators=()):
    ctx.rail_by_net = build_rail_map(ctx, list(regulators))
    return ctx.rail_by_net


class Conductor(unittest.TestCase):
    def test_nets_joined_through_ties_sorted(self):
        ctx = _ctx([("NT2", "VDDA", "VBAT"), ("NT1", "+3V3", "VDDA")])
        for net in ("+3V3", "VBAT", "VDDA"):
            self.assertEqual(ctx.conductor(net), ("+3V3", "VBAT", "VDDA"))
        self.assertEqual(ctx.conductor("GND"), ("GND",))
        self.assertEqual(ctx.conductor("no such net"), ("no such net",))

    def test_netlist_keeps_the_nets_apart(self):
        ctx = _ctx([("NT1", "+3V3", "VDDA")])
        self.assertEqual([p["component"] for p in ctx.nets["VDDA"]["pins"]], ["NT1"])

    def test_tie_with_more_pins_joins_them_all(self):
        self.assertEqual(_ctx([("NT1", "VDDA", "+3V3", "VBAT")]).conductor("VDDA"),
                         ("+3V3", "VBAT", "VDDA"))

    def test_do_not_populate_tie_is_still_copper(self):
        ctx = _ctx([("NT1", "+3V3", "VDDA")], dnp=True)
        self.assertEqual(ctx.conductor("VDDA"), ("+3V3", "VDDA"))
        self.assertEqual(_mapped(ctx).get("VDDA"), 3.3)

    def test_two_ties_with_one_reference_join_nothing(self):
        ctx = _ctx([("NT?", "+3V3", "VDDA"), ("NT?", "+5V", "VDDIO")])
        self.assertEqual(ctx.conductor("VDDA"), ("VDDA",))
        self.assertNotIn("VDDA", _mapped(ctx))
        self.assertIsNone(ctx.rail_voltage_or("VDDIO", parse_voltage_from_net_name))


class RailMap(unittest.TestCase):
    def test_agreed_voltage_crosses(self):
        by_net = _mapped(_ctx([("NT1", "+3V3", "VDDA"), ("NT2", "VDDA", "VBAT")]))
        self.assertEqual((by_net["VDDA"], by_net["VBAT"]), (3.3, 3.3))

    def test_regulator_output_named_like_a_signal_gives_its_voltage(self):
        ctx = _ctx([("NT1", "REG_OUT", "VDDA")])
        self.assertFalse(ctx.is_power_net("REG_OUT"))
        self.assertEqual(_mapped(ctx, [{"output_rail": "REG_OUT", "estimated_vout": 2.5}])["VDDA"], 2.5)

    def test_signal_tied_to_a_rail_gets_none(self):
        ctx = _ctx([("NT7", "+3V3", "NRST")])
        self.assertNotIn("NRST", _mapped(ctx))
        self.assertIsNone(ctx.rail_voltage("NRST"))
        self.assertIsNone(ctx.tied_voltage("NRST", ctx.rail_by_net.get))

    def test_two_voltages_leave_the_net_unset(self):
        ctx = _ctx([("NT1", "+3V3", "VDDA"), ("NT2", "VDDA", "+5V")])
        by_net = _mapped(ctx)
        self.assertNotIn("VDDA", by_net)
        self.assertEqual((by_net["+3V3"], by_net["+5V"]), (3.3, 5.0))
        self.assertIsNone(ctx.rail_voltage("VDDA"))

    def test_own_voltage_stays(self):
        by_net = _mapped(_ctx([("NT1", "+3V3", "VDD_1V8")]))
        self.assertEqual((by_net["+3V3"], by_net["VDD_1V8"]), (3.3, 1.8))

    def test_analog_ground_tied_to_ground_is_0_v(self):
        ctx = _ctx([("NT1", "GND", "AVSS")])
        self.assertEqual(_mapped(ctx)["AVSS"], 0)
        self.assertEqual(ctx.rail_voltage_or("AVSS", _estimate_rail_voltage), 0)

    def test_negative_vss_supply_takes_no_positive_voltage(self):
        ctx = _ctx([("NT1", "AVSS", "VEE_12V")])
        ctx.vss_supply_rails = frozenset({"AVSS"})
        self.assertNotIn("AVSS", _mapped(ctx))
        self.assertIsNone(ctx.rail_voltage("AVSS"))


class Config(unittest.TestCase):
    def test_override_crosses(self):
        ctx = _ctx([("NT1", "VBAT", "VDDA")], config={"voltage_overrides": {"VBAT": 17.5}})
        self.assertEqual(ctx.rail_voltage_or("VDDA", parse_voltage_from_net_name), 17.5)
        self.assertEqual(_mapped(ctx)["VDDA"], 17.5)

    def test_override_beats_the_name_of_the_tied_net(self):
        ctx = _ctx([("NT1", "+3V3", "VDDA")], config={"voltage_overrides": {"+3V3": 3.0}})
        self.assertEqual(ctx.rail_voltage_or("VDDA", parse_voltage_from_net_name), 3.0)
        self.assertEqual(_mapped(ctx)["VDDA"], 3.0)

    def test_override_on_a_tied_signal_crosses(self):
        ctx = _ctx([("NT1", "TAP", "VDDA")], config={"voltage_overrides": {"TAP": 2.5}})
        self.assertEqual(ctx.rail_voltage_or("VDDA", parse_voltage_from_net_name), 2.5)
        self.assertEqual(_mapped(ctx)["VDDA"], 2.5)

    def test_ignored_net_neither_gives_nor_takes(self):
        ctx = _ctx([("NT1", "+5V", "VDDA"), ("NT2", "+3V3", "VBAT")],
                   config={"ignore": ["+5V", "VBAT"]})
        by_net = _mapped(ctx)
        for net in ("VDDA", "VBAT"):
            with self.subTest(net=net):
                self.assertNotIn(net, by_net)
                self.assertIsNone(ctx.rail_voltage_or(net, parse_voltage_from_net_name))
                self.assertIsNone(ctx.tied_voltage(net, parse_voltage_from_net_name))


class EstimateFromTheName(unittest.TestCase):
    def test_tied_rail_gives_its_estimate(self):
        ctx = _ctx([("NT1", "+3V3", "VDDA")])
        self.assertEqual(ctx.rail_voltage_or("VDDA", parse_voltage_from_net_name), 3.3)
        self.assertIsNone(_ctx([], loads=["VDDA"]).rail_voltage_or("VDDA", parse_voltage_from_net_name))

    def test_signal_gets_none(self):
        self.assertIsNone(_ctx([("NT1", "+3V3", "NRST")]).rail_voltage_or(
            "NRST", parse_voltage_from_net_name))

    def test_name_of_a_tied_signal_is_no_voltage(self):
        # USB in a shield's name, 3V3 in an enable's: neither net is a supply
        for signal in ("USB_SHIELD", "EN_3V3"):
            with self.subTest(signal=signal):
                ctx = _ctx([("NT1", signal, "VDDA")])
                self.assertFalse(ctx.is_power_net(signal))
                self.assertIsNotNone(_estimate_rail_voltage(signal))
                self.assertIsNone(ctx.rail_voltage_or("VDDA", _estimate_rail_voltage))

    def test_net_named_after_its_own_pin(self):
        # V2P3 on pin 3 of V2 is not 2.3 V: it gives none, and takes that of a tied rail
        def ctx(other):
            c = _ctx([("NT1", "V2P3", other)], loads=["V2P3"])
            c.nets["V2P3"]["pins"].append(_pin("V2", "3", "A"))
            return c
        self.assertIsNone(ctx("VDDA").rail_voltage_or("VDDA", parse_voltage_from_net_name))
        tied = ctx("+5V")
        self.assertEqual(_mapped(tied)["V2P3"], 5.0)
        self.assertEqual(tied.rail_voltage_or("V2P3", parse_voltage_from_net_name), 5.0)


def _regulator(rail, volts):
    return {"ref": "U9", "value": "X", "output_rail": rail, "estimated_vout": volts}


class NameReadersAgreeWithTheMap(unittest.TestCase):
    """A reader that estimates from the net's name gets the rail map's answer for a tied net."""
    SHAPES = (
        # ties, regulators, config, {net: voltage}
        ([("NT1", "+3V3", "VDDA"), ("NT2", "VDDA", "VBAT")], (), None,
         {"+3V3": 3.3, "VDDA": 3.3, "VBAT": 3.3}),
        ([("NT1", "+3V3", "VDDA"), ("NT2", "VDDA", "+5V")], (), None, {"VDDA": None}),
        ([("NT1", "+3V3", "VDDA"), ("NT2", "VDDA", "VCORE")], [_regulator("VCORE", 1.8)], None,
         {"+3V3": 3.3, "VDDA": None, "VCORE": 1.8}),
        ([("NT1", "VCORE", "+3V3")], [_regulator("VCORE", 1.8)], None, {"+3V3": 3.3, "VCORE": 1.8}),
        ([("NT1", "REG_OUT", "VDDA")], [_regulator("REG_OUT", 2.5)], None,
         {"REG_OUT": 2.5, "VDDA": 2.5}),
        ([("NT1", "GND", "PGND_5V")], (), None, {"GND": 0, "PGND_5V": 0}),
        ([("NT1", "GND", "AVSS")], (), None, {"GND": 0, "AVSS": 0}),
        ([("NT1", "+3V3", "NRST")], (), None, {"+3V3": 3.3, "NRST": None}),
        ([("NT1", "Earth", "GND")], (), None, {"Earth": None, "GND": 0}),
        ([("NT1", "+3V3", "VDDA")], (), {"voltage_overrides": {"+3V3": 3.0}},
         {"+3V3": 3.0, "VDDA": 3.0}),
        ([("NT1", "+5V", "VDDA")], (), {"ignore": ["+5V"]}, {"+5V": None, "VDDA": None}),
    )

    def test_one_answer(self):
        for ties, regulators, config, want in self.SHAPES:
            ctx = _ctx(ties, config=config)
            by_net = _mapped(ctx, regulators)
            for net, volts in want.items():
                for estimate in (parse_voltage_from_net_name, _estimate_rail_voltage):
                    with self.subTest(ties=ties, net=net, estimate=estimate.__name__):
                        self.assertEqual(by_net.get(net), volts)
                        self.assertEqual(ctx.rail_voltage(net), volts)
                        self.assertEqual(ctx.rail_voltage_or(net, estimate), volts)


class SleepCurrent(unittest.TestCase):
    def _currents(self, resistor, *ties, led=None):
        """The sleep audit's entries: R1 (100 ohm) between two nets, an LED from *led* to GND."""
        ctx = _ctx(ties, loads=["+3V3"])
        parts = [("R1", "resistor", "100", resistor)]
        if led:
            parts.append(("D1", "led", "RED", (led, "GND")))
        for ref, typ, value, joined in parts:
            ctx.components.append(_part(ref, typ, value, "L:X", [("1", "~"), ("2", "~")]))
            for i, net in enumerate(joined, 1):
                ctx.nets.setdefault(net, {"name": net, "pins": [], "labels": []})["pins"].append(
                    _pin(ref, str(i), "~"))
        ctx = build_analysis_context(ctx.components, ctx.nets, {}, source="test")
        _mapped(ctx)
        audit = analyze_sleep_current(ctx)
        return [(e["ref"], e["type"]) for r in audit.get("rails", {}).values()
                for e in r["current_paths"]]

    def test_none_through_a_resistor_beside_a_tie(self):
        self.assertEqual(self._currents(("+3V3", "FB_SENSE"), ("NT1", "+3V3", "FB_SENSE")), [])
        self.assertEqual(self._currents(("+3V3", "FB_SENSE")), [("R1", "pull_up")])

    def test_none_through_a_rail_to_ground_resistor_beside_a_tie(self):
        self.assertEqual(self._currents(("+3V3", "GND"), ("NT1", "+3V3", "GND")), [])
        self.assertEqual(self._currents(("+3V3", "GND")), [("R1", "resistor_to_gnd")])

    def test_led_resistor_beside_a_tie_sets_no_led_current(self):
        self.assertEqual(self._currents(("+3V3", "LED_A"), ("NT1", "+3V3", "LED_A"), led="LED_A"), [])
        self.assertEqual(self._currents(("+3V3", "LED_A"), led="LED_A"), [("D1", "led_indicator")])


class EarthAcrossATie(unittest.TestCase):
    def test_earth_tied_to_ground(self):
        ctx = _ctx([("NT1", "Earth", "GND")], earth_symbol="Earth")
        self.assertEqual(_mapped(ctx), {"GND": 0})
        self.assertFalse(ctx.is_power_net("Earth") or ctx.is_ground("Earth"))
        self.assertIsNone(ctx.rail_voltage("Earth"))
        self.assertIsNone(ctx.rail_voltage_or("Earth", _estimate_rail_voltage))
        self.assertEqual(ctx.conductor("GND"), ("Earth", "GND"))

    def test_earth_tied_to_a_supply(self):
        ctx = _ctx([("NT1", "Earth", "+5V")], earth_symbol="Earth")
        self.assertNotIn("Earth", _mapped(ctx))
        self.assertFalse(ctx.is_power_net("Earth"))
        self.assertIsNone(ctx.rail_voltage_or("Earth", _estimate_rail_voltage))


if __name__ == "__main__":
    unittest.main()
