"""A net tie is copper: a capacitor across it decouples the pin, and a supply net whose rail or
capacitor sits across it is a rail. A sense input tied to a rail stays a signal."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import (  # noqa: E402
    _attach_regulator_capacitors, detect_decoupling, detect_design_observations,
)
from tools.tests.test_ground_evidence import _part, _pin  # noqa: E402


def _ic(ref, *pins, value="X"):
    """An IC with (pin name, pin type, net) *pins* and a ground pin on GND."""
    return ref, "ic", value, [*pins, ("GND", "power_in", "GND")]


def _two(ref, kind, a, b, value):
    return ref, kind, value, [("~", "passive", a), ("~", "passive", b)]


def _cap(ref, net, other="GND"):
    return _two(ref, "capacitor", net, other, "100n")


def _tie(ref, *nets):
    return ref, "net_tie", f"NetTie_{len(nets)}", [(str(i), "passive", n) for i, n in enumerate(nets, 1)]


def _ctx(*parts, unfitted=()):
    comps, nets = [], {}
    for ref, kind, value, pins in parts:
        comps.append({**_part(ref, kind, value, "L:" + value, [(str(i), p[0]) for i, p in enumerate(pins, 1)]),
                      "dnp": ref in unfitted})
        for i, (name, typ, net) in enumerate(pins, 1):
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                  "has_pwr_flag": False, "labels": []})["pins"].append(_pin(ref, str(i), name, typ))
    return build_analysis_context(comps, nets, {}, source="test")


def _notes(*parts, regulators=(), unfitted=()):
    ctx = _ctx(*parts, unfitted=unfitted)
    return detect_design_observations(ctx, {"decoupling_analysis": detect_decoupling(ctx),
                                            "power_regulators": list(regulators)})


def _undecoupled(*parts, **kw):
    return [r for f in _notes(*parts, **kw) if f["category"] == "decoupling" for r in f["rails_without_caps"]]


def _missing(*parts, **kw):
    return [f["missing_caps"] for f in _notes(*parts, **kw) if f["category"] == "regulator_caps"]


def _rails(*parts, **kw):
    return sorted(_ctx(*parts, **kw).topology_rails)


class CapacitorAcrossTheTie(unittest.TestCase):
    U1 = _ic("U1", ("VDD", "power_in", "VDDA"))

    def test_it_counts(self):
        self.assertEqual(_undecoupled(self.U1, _tie("NT1", "VDDA", "+3V3"), _cap("C1", "+3V3")), [])

    def test_it_counts_over_two_ties_and_on_a_signal_name(self):
        self.assertEqual(_undecoupled(self.U1, _tie("NT1", "VDDA", "+3V3"), _tie("NT2", "+3V3", "STAR"),
                                      _cap("C1", "STAR")), [])

    def test_rail_is_listed_with_a_capacitor(self):
        u1 = _ic("U1", ("VDD", "power_in", "VDDA"), ("VIO", "power_in", "+1V8"))
        note, = [f for f in _notes(u1, _tie("NT1", "VDDA", "+3V3"), _cap("C1", "+3V3"))
                 if f["category"] == "decoupling"]
        self.assertEqual((note["rails_without_caps"], note["rails_with_caps"]), (["+1V8"], ["VDDA"]))

    def test_no_capacitor_on_any_of_the_nets(self):
        self.assertEqual(_undecoupled(self.U1, _tie("NT1", "VDDA", "+3V3")), ["VDDA"])

    def test_capacitor_without_a_tie(self):
        self.assertEqual(_undecoupled(self.U1, _cap("C1", "+3V3")), ["VDDA"])

    def test_unfitted_or_shorted_capacitor_does_not_count(self):
        tie = _tie("NT1", "VDDA", "+3V3")
        self.assertEqual(_undecoupled(self.U1, tie, _cap("C1", "+3V3"), unfitted=("C1",)), ["VDDA"])
        self.assertEqual(_undecoupled(self.U1, tie, _cap("C1", "+3V3", "VDDA")), ["VDDA"])
        self.assertEqual(_undecoupled(self.U1, tie, _cap("C1", "+3V3", "SIG")), ["VDDA"])

    def test_earth_on_the_tie_gives_no_capacitor(self):
        self.assertEqual(_undecoupled(self.U1, _tie("NT1", "VDDA", "Earth"), _cap("C1", "Earth")), ["VDDA"])

    def test_far_side_reaches_ground_over_a_tie(self):
        for far in (_tie("NT1", "PVSS1", "GND"), _tie("NT1", "Earth", "PVSS1", "GND")):
            self.assertEqual(_undecoupled(self.U1, far, _cap("C1", "VDDA", "PVSS1")), [])
        self.assertEqual(_undecoupled(self.U1, _tie("NT1", "VDDA", "+3V3"), _tie("NT2", "PVSS1", "GND"),
                                      _cap("C1", "+3V3", "PVSS1")), [])

    def test_far_side_tied_to_no_ground(self):
        for far in ("SIG", "Earth", "+1V8"):
            with self.subTest(far=far):
                self.assertEqual(_undecoupled(self.U1, _tie("NT1", "PVSS1", far), _cap("C1", "VDDA", "PVSS1")),
                                 ["VDDA"])
        self.assertEqual(_undecoupled(self.U1, _cap("C1", "VDDA", "PVSS1")), ["VDDA"])

    def test_far_side_of_a_regulator_capacitor(self):
        reg = {"ref": "U9", "value": "LDO", "topology": "LDO", "output_rail": "REG_OUT"}
        u9 = "U9", "ic", "X", [("VOUT", "power_out", "REG_OUT"), ("GND", "power_in", "RTN")]
        cap = _cap("C1", "REG_OUT", "PRTN")
        self.assertEqual(_missing(u9, cap, _tie("NT1", "PRTN", "GND"), regulators=[dict(reg)]), [])
        self.assertEqual(_missing(u9, cap, _tie("NT1", "PRTN", "RTN"), regulators=[dict(reg)]), [])
        self.assertEqual(_missing(u9, cap, regulators=[dict(reg)]), [{"output": "REG_OUT"}])

    def test_capacitor_with_both_ends_tied_to_ground_does_not_count(self):
        reg = {"ref": "U9", "value": "LDO", "topology": "LDO", "output_rail": "REG_OUT"}
        u9 = _ic("U9", ("VOUT", "power_out", "REG_OUT"))
        self.assertEqual(_missing(u9, _tie("NT1", "REG_OUT", "GND", "PVSS1"), _cap("C1", "REG_OUT", "PVSS1"),
                                  regulators=[reg]), [{"output": "REG_OUT"}])

    def test_regulator_capacitors(self):
        reg = {"ref": "U9", "value": "LDO", "topology": "LDO", "input_rail": "VIN_U9", "output_rail": "REG_OUT"}
        u9 = _ic("U9", ("VIN", "power_in", "VIN_U9"), ("VOUT", "power_out", "REG_OUT"))
        ties = _tie("NT1", "VIN_U9", "+5V"), _tie("NT2", "REG_OUT", "+3V3")
        self.assertEqual(_missing(u9, *ties, _cap("C1", "+5V"), _cap("C2", "+3V3"), regulators=[dict(reg)]), [])
        self.assertEqual(_missing(u9, *ties, _cap("C1", "+5V"), regulators=[dict(reg)]), [{"output": "REG_OUT"}])

    def test_capacitors_at_the_inductor_end_are_still_attached(self):
        ctx = _ctx(_ic("U9", ("SW", "output", "SW")), _two("L1", "inductor", "SW", "L_END", "10u"),
                   _two("R1", "resistor", "L_END", "+3V3", "0.01"), _cap("C1", "L_END"),
                   _tie("NT1", "+3V3", "VDDA"), _cap("C2", "VDDA"),
                   _tie("NT2", "PVSS1", "GND"), _cap("C3", "+3V3", "PVSS1"))
        reg = {"ref": "U9", "value": "BUCK", "topology": "switching", "output_rail": "+3V3", "_inductor_end": "L_END"}
        _attach_regulator_capacitors(ctx, [reg])
        self.assertEqual([c["ref"] for c in reg.get("output_capacitors", [])], ["C1"])


class NoNoteBelowGround(unittest.TestCase):
    """Two separate reasons to ask for no capacitor: a rail tied to ground, and only return pins."""
    def test_supply_pin_on_a_rail_tied_to_ground(self):
        u1 = _ic("U1", ("VSS", "power_in", "VBUS_RTN"))
        self.assertEqual(_undecoupled(u1, _tie("NT1", "VBUS_RTN", "GND")), [])
        self.assertEqual(_undecoupled(u1), ["VBUS_RTN"])

    def test_return_pin_on_a_rail_without_a_tie(self):
        self.assertEqual(_undecoupled(_ic("U1", ("AGND", "power_in", "VBUS_RTN"))), [])

    def test_rail_tied_to_earth_keeps_its_note(self):
        self.assertEqual(_undecoupled(_ic("U1", ("VDD", "power_in", "+5V")), _tie("NT1", "+5V", "Earth")), ["+5V"])


class SupplyNetAcrossTheTie(unittest.TestCase):
    U1 = _ic("U1", ("VDD", "power_in", "CHIP_A"))

    def test_tied_to_a_rail(self):
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "+3V3")), ["CHIP_A"])

    def test_tied_to_a_net_with_a_capacitor(self):
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "STAR"), _cap("C1", "STAR")), ["CHIP_A"])

    def test_needs_the_tie_and_a_rail_or_capacitor(self):
        self.assertEqual(_rails(self.U1, _cap("C1", "STAR")), [])
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "STAR")), [])
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "STAR"), _cap("C1", "STAR", "SIG")), [])

    def test_sense_input_and_strap_tied_to_a_rail_stay_signals(self):
        for pin, kind in (("SENSE", "input"), ("IN+", "input"), ("NRST", "bidirectional"), ("IN-", "passive")):
            with self.subTest(pin=pin):
                self.assertEqual(_rails(_ic("U1", (pin, kind, "TAP")), _tie("NT1", "TAP", "+3V3"),
                                        _cap("C1", "+3V3")), [])

    def test_net_without_a_supply_pin_stays_a_signal(self):
        self.assertEqual(_rails(_tie("NT1", "TAP", "+3V3"), _cap("C1", "+3V3")), [])

    def test_supply_switched_by_a_logic_output_stays_a_signal(self):
        gpio = _ic("U2", ("PA4", "bidirectional", "STAR"))
        self.assertEqual(_rails(self.U1, gpio, _tie("NT1", "CHIP_A", "STAR"), _cap("C1", "STAR")), [])

    def test_divider_across_the_tie_stays_a_signal(self):
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "STAR"), _cap("C1", "STAR"),
                                _two("R1", "resistor", "STAR", "GND", "10k")), [])

    def test_own_capacitor_needs_nothing_across_the_tie(self):
        gpio = _ic("U2", ("PA4", "bidirectional", "STAR"))
        self.assertEqual(_rails(self.U1, gpio, _tie("NT1", "CHIP_A", "STAR"), _cap("C1", "CHIP_A")), ["CHIP_A"])

    def test_tied_to_ground_is_no_rail(self):
        self.assertEqual(_rails(self.U1, _cap("C1", "CHIP_A")), ["CHIP_A"])
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "GND"), _cap("C1", "CHIP_A")), [])

    def test_earth_across_the_tie_gives_nothing(self):
        self.assertEqual(_rails(self.U1, _tie("NT1", "CHIP_A", "Earth"), _cap("C1", "Earth")), [])

    def test_earth_that_is_the_circuit_ground_is_ground(self):
        u1 = ("U1", "ic", "X", [("VDD", "power_in", "CHIP_A"), ("GND", "power_in", "Earth")])
        ctx = _ctx(u1, _tie("NT1", "CHIP_A", "Earth"), _cap("C1", "CHIP_A", "Earth"))
        self.assertTrue(ctx.is_ground("Earth"))
        self.assertEqual(sorted(ctx.topology_rails), [])


if __name__ == "__main__":
    unittest.main()
