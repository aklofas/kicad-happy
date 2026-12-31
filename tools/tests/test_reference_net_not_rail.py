"""A reference or bias node (VREF, 2V5_REF) is not a rail without a source, and an
undriven one is not a rail missing decoupling; a REF net an IC takes its supply from
still is."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import audit_rail_sources, detect_design_observations  # noqa: E402


def _part(ref, typ, value):
    return {"reference": ref, "type": typ, "value": value, "lib_id": "", "footprint": "",
            "properties": {}, "pins": []}


def _run(nets, comps):
    """RS-001 findings by net and DO-DET missing-decoupling rails by IC."""
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+5V", "GND"})
    rs = {f["nets"][0] for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001"}
    obs = detect_design_observations(ctx, {"decoupling_analysis": [], "power_regulators": []})
    do = {o["component"]: o["rails_without_caps"] for o in obs if o["category"] == "decoupling"}
    return rs, do


_SUPPLY = {"+5V": [("U9", "1", "VOUT", "power_out"), ("U1", "8", "VDD", "power_in")],
           "GND": [("U1", "4", "GND", "power_in")]}
_COMPS = [_part("U1", "ic", "ADC"), _part("U9", "ic", "LDO"),
          _part("R1", "resistor", "10k"), _part("R2", "resistor", "10k")]


class ReferenceNode(unittest.TestCase):
    def test_divider_tap_into_a_vref_pin_is_not_a_rail(self):
        rs, do = _run({"+5V": _SUPPLY["+5V"] + [("R1", "1", "~", "passive")],
                       "GND": _SUPPLY["GND"] + [("R2", "2", "~", "passive")],
                       "VREF": [("R1", "2", "~", "passive"), ("R2", "1", "~", "passive"),
                                ("U1", "3", "VREF", "power_in")]}, _COMPS)
        self.assertNotIn("VREF", rs)
        self.assertEqual(do["U1"], ["+5V"])

    def test_rail_named_divider_tap_into_a_ref_input_is_not_missing_decoupling(self):
        rs, do = _run({"+5V": _SUPPLY["+5V"] + [("R1", "1", "~", "passive")],
                       "GND": _SUPPLY["GND"] + [("R2", "2", "~", "passive")],
                       "0V75_REF": [("R1", "2", "~", "passive"), ("R2", "1", "~", "passive"),
                                    ("U1", "3", "REFIN", "input")]}, _COMPS)
        self.assertNotIn("0V75_REF", rs)
        self.assertEqual(do["U1"], ["+5V"])

    def test_reference_driven_by_an_ic_output_is_sourced_and_kept_as_a_rail(self):
        rs, do = _run({**_SUPPLY,
                       "2V5_REF": [("U2", "1", "OUT", "output"),
                                   ("U1", "3", "REFIN", "input")]},
                      _COMPS + [_part("U2", "ic", "LM4040")])
        self.assertNotIn("2V5_REF", rs)
        self.assertEqual(do["U1"], ["+5V", "2V5_REF"])

    def test_reference_net_an_ic_takes_its_supply_from_stays_a_rail(self):
        rs, do = _run({**_SUPPLY,
                       "+3V3_REF": [("U3", "1", "VCC", "power_in")]},
                      _COMPS + [_part("U3", "ic", "INA4181")])
        self.assertIn("+3V3_REF", rs)
        self.assertEqual(do["U3"], ["+3V3_REF"])

    def test_refrigerator_and_refclk_names_are_not_reference_nodes(self):
        rs, do = _run({**_SUPPLY,
                       "220V_REFRIG": [("K1", "1", "~", "passive")],
                       "MIPI_REFCLK": [("U1", "5", "MIPI_REFCLK", "power_in")],
                       "+1V8_REFCLK": [("U1", "6", "CLKIN", "input")]},
                      _COMPS + [_part("K1", "relay", "RELAY")])
        self.assertIn("220V_REFRIG", rs)
        self.assertIn("MIPI_REFCLK", rs)
        self.assertEqual(do["U1"], ["+1V8_REFCLK", "+5V"])


class SenseNode(unittest.TestCase):
    def _rs(self, nets, comps, rails):
        full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                        for r, p, pn, t in pins],
                    "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
                for n, pins in nets.items()}
        ctx = build_analysis_context(comps, full, {}, known_power_rails=set(rails) | {"GND"})
        return {f["nets"][0] for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001"}

    def _comps(self, *extra):
        return [_part("U9", "ic", "LDO"), _part("U2", "ic", "USB2641"),
                _part("R1", "resistor", "68k"), _part("R2", "resistor", "100k"),
                _part("C1", "capacitor", "100n"), *extra]

    def test_rail_feeding_a_lower_voltage_sense_input_is_not_a_tap(self):
        nets = {"+5VBUS": [("R1", "1", "~", "passive"), ("R2", "1", "~", "passive")],
                "VBUS_DET_3V": [("R1", "2", "~", "passive"), ("U2", "1", "VBUS_DET", "input")],
                "GND": [("R2", "2", "~", "passive"), ("U9", "2", "GND", "power_in")]}
        rs = self._rs(nets, self._comps(), ["+5VBUS", "VBUS_DET_3V"])
        self.assertIn("+5VBUS", rs)

    def test_tap_whose_upper_rail_feeds_other_parts_stays_a_tap(self):
        nets = {"+4V": [("U9", "1", "VOUT", "power_out"), ("R1", "1", "~", "passive"),
                        ("U3", "1", "VCC", "power_in")],
                "5V_REG_ADJ": [("R1", "2", "~", "passive"), ("R2", "1", "~", "passive"),
                               ("U2", "1", "ADJ", "input")],
                "GND": [("R2", "2", "~", "passive"), ("U9", "2", "GND", "power_in")]}
        rs = self._rs(nets, self._comps(_part("U3", "ic", "OPA")), ["+4V", "5V_REG_ADJ"])
        self.assertNotIn("5V_REG_ADJ", rs)

    def _sense_tap(self, tap, far):
        nets = {tap: [("R1", "1", "~", "passive"), ("R2", "1", "~", "passive")],
                far: [("R1", "2", "~", "passive"), ("U2", "1", "SENSE", "input")],
                "GND": [("R2", "2", "~", "passive"), ("U9", "2", "GND", "power_in")]}
        return self._rs(nets, self._comps(), [tap, far])

    def test_same_voltage_sense_node_stays_a_tap(self):
        self.assertNotIn("+3V3_TAP", self._sense_tap("+3V3_TAP", "3V3_SENSE"))

    def test_higher_voltage_sense_node_stays_a_tap(self):
        self.assertNotIn("+3V3_TAP", self._sense_tap("+3V3_TAP", "+5V_SENSE"))

    def test_sense_node_with_a_filter_cap_stays_a_tap(self):
        nets = {"+5VBUS": [("R1", "1", "~", "passive"), ("R2", "1", "~", "passive")],
                "VBUS_DET_3V": [("R1", "2", "~", "passive"), ("U2", "1", "VBUS_DET", "input"),
                                ("C1", "1", "~", "passive")],
                "GND": [("R2", "2", "~", "passive"), ("C1", "2", "~", "passive"),
                        ("U9", "2", "GND", "power_in")]}
        rs = self._rs(nets, self._comps(), ["+5VBUS", "VBUS_DET_3V"])
        self.assertNotIn("+5VBUS", rs)


class TapParts(unittest.TestCase):
    """Which parts may sit on a tap or set point, by RS-001 and by the missing-decoupling note."""
    COMPS = _COMPS + [_part("TP1", "test_point", "TestPoint"), _part("U2", "ic", "TPS25210"),
                      _part("U3", "ic", "BUCK"), _part("C1", "capacitor", "100n")]
    TO_GROUND = ("R2", "1", "~", "passive")

    def _reported(self, net, pins, *far):
        """(RS-001 on *net*, *net* listed as a rail without capacitors); *far* adds pins to other nets."""
        nets = {"+5V": list(_SUPPLY["+5V"]), "GND": _SUPPLY["GND"] + [("R2", "2", "~", "passive")],
                net: pins}
        for name, pin in far:
            nets.setdefault(name, []).append(pin)
        rs, do = _run(nets, self.COMPS)
        return net in rs, any(net in rails for rails in do.values())

    def test_test_point_on_a_divider_tap(self):
        pins = [("R1", "2", "~", "passive"), self.TO_GROUND, ("U2", "1", "EN/ULVO", "input"),
                ("TP1", "1", "1", "passive")]
        self.assertEqual(self._reported("3V3D_EFUSE_EN_ULVO", pins, ("+5V", ("R1", "1", "~", "passive"))),
                         (False, False))

    def test_program_pin_on_a_divider_tap(self):
        pins = [("R1", "2", "~", "passive"), self.TO_GROUND]
        far = ("+5V", ("R1", "1", "~", "passive"))
        self.assertEqual(self._reported("5V_ISET", pins + [("U2", "1", "ISET", "passive")], far), (False, False))
        self.assertEqual(self._reported("5V_ISET", pins + [("U2", "1", "IOUT", "passive")], far), (True, True))

    def test_test_point_on_a_supply_rail(self):
        pins = [("R1", "2", "~", "passive"), self.TO_GROUND, ("U2", "1", "VIN", "power_in"),
                ("TP1", "1", "1", "passive")]
        self.assertEqual(self._reported("+3V3", pins, ("+5V", ("R1", "1", "~", "passive"))), (True, True))

    def test_resistor_to_ground_on_a_program_pin(self):
        for net, pin, typ in (("5VDAT_EFUSE_ILM", "ILM", "input"), ("VIN_FOSC", "FOSC", "passive"),
                              ("12V_RT", "RT", "output"), ("3V3_M2_MODE", "MODE/SYNC", "input"),
                              ("19V_ILIMIT", "ILIMIT", "input"), ("5V0_P_SET", "SET", "input")):
            with self.subTest(pin=pin):
                self.assertEqual(self._reported(net, [self.TO_GROUND, ("U2", "1", pin, typ)]),
                                 (False, False))

    def test_other_pin_with_a_resistor_to_ground(self):
        for pin in ("PWR_SAV", "RTS", "MODE_OUT", "EN"):
            with self.subTest(pin=pin):
                self.assertEqual(self._reported("5V_SIG", [self.TO_GROUND, ("U2", "1", pin, "input")]),
                                 (True, True))

    def test_program_pin_without_a_resistor_to_ground(self):
        self.assertEqual(self._reported("+3V3", [("U2", "1", "MODE", "input")]), (True, True))
        self.assertEqual(self._reported("+3V3", [("U2", "1", "MODE", "input"), ("R1", "2", "~", "passive")],
                                        ("SIG", ("R1", "1", "~", "passive"))), (True, True))

    def test_program_pin_on_a_net_that_feeds_a_signal(self):
        pins = [self.TO_GROUND, ("U2", "1", "MODE", "input"), ("C1", "1", "~", "passive"),
                ("R1", "2", "~", "passive")]
        self.assertEqual(self._reported("+3V3", pins, ("OUT", ("R1", "1", "~", "passive"))), (True, True))

    def test_program_pin_strapped_to_a_rail(self):
        strap = [self.TO_GROUND, ("U2", "1", "MODE", "input")]
        for name, load in (("supply typed as a supply", ("U3", "1", "VIN", "power_in")),
                           ("supply typed as an input", ("U3", "1", "VIN", "input")),
                           ("power symbol", ("#PWR01", "1", "+3V3", "power_in"))):
            with self.subTest(name):
                self.assertEqual(self._reported("+3V3", strap + [load]), (True, True))

    def test_resistor_with_both_pins_on_the_net(self):
        loop = [("R1", "1", "~", "passive"), ("R1", "2", "~", "passive")]
        sense = ("U2", "1", "SENSE", "input")
        self.assertEqual(self._reported("+3V3", loop + [self.TO_GROUND, sense]), (True, True))

    def test_looped_resistor_beside_a_divider(self):
        loop = [("C1", "1", "~", "passive"), ("R3", "1", "~", "passive"), ("R3", "2", "~", "passive")]
        pins = loop + [("R1", "2", "~", "passive"), self.TO_GROUND, ("U2", "1", "+", "input")]
        comps = self.COMPS + [_part("R3", "resistor", "10k")]
        rs, _ = _run({"+5V": _SUPPLY["+5V"] + [("R1", "1", "~", "passive")],
                      "GND": _SUPPLY["GND"] + [("R2", "2", "~", "passive"), ("C1", "2", "~", "passive")],
                      "2V5": pins}, comps)
        self.assertNotIn("2V5", rs)


if __name__ == "__main__":
    unittest.main()
