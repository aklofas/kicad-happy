"""The power budget lists nets joined by net ties as one rail: a regulator carries the loads
across the tie, and a part on several tied nets is counted once."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from analyze_thermal import _estimate_all_power_dissipation  # noqa: E402
from schematic.system_analyses import analyze_power_budget  # noqa: E402
from tools.tests.test_ground_evidence import _part, _pin  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


def _ic(ref, *supplies, pin="VDD", value="X"):
    """An IC with a supply pin on each of *supplies* and a ground pin on GND."""
    return ref, "ic", value, [(pin, "power_in", n) for n in supplies] + [("GND", "power_in", "GND")]


def _two(ref, kind, a, b, value="1k"):
    return ref, kind, value, [("~", "passive", a), ("~", "passive", b)]


def _tie(ref, a, b):
    return _two(ref, "net_tie", a, b, "NetTie_2")


def _ldo(ref, vin, out, vout=3.3, **extra):
    """A regulator part and the record the regulator detector makes of it."""
    return ((ref, "ic", "LDO", [("VIN", "power_in", vin), ("VOUT", "power_out", out), ("GND", "power_in", "GND")]),
            {"ref": ref, "value": "LDO", "topology": "LDO", "input_rail": vin, "output_rail": out,
             "estimated_vout": vout, **extra})


def _rails(*parts, regulators=(), config=None, unfitted=()):
    comps, nets = [], {}
    for ref, kind, value, pins in parts:
        comps.append({**_part(ref, kind, value, "L:" + value, [(str(i), p[0]) for i, p in enumerate(pins, 1)]),
                      "dnp": ref in unfitted})
        for i, (name, typ, net) in enumerate(pins, 1):
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                  "has_pwr_flag": False, "labels": []})["pins"].append(_pin(ref, str(i), name, typ))
    ctx = build_analysis_context(comps, nets, {}, source="test", power_rails_config=config)
    before = {n: [p["component"] for p in d["pins"]] for n, d in ctx.nets.items()}
    rails = analyze_power_budget(ctx, {"power_regulators": list(regulators)}).get("rails", {})
    assert before == {n: [p["component"] for p in d["pins"]] for n, d in ctx.nets.items()}
    return rails


def _refs(row):
    return [i["ref"] for i in row["ics"]]


class OneRow(unittest.TestCase):
    def test_regulator_carries_the_load_across_the_tie(self):
        part, reg = _ldo("U9", "+5V", "REG_OUT")
        rails = _rails(part, _tie("NT1", "REG_OUT", "+3V3"), _ic("U1", "+3V3"), _ic("U2", "+3V3"), regulators=[reg])
        self.assertEqual(sorted(rails), ["+5V", "REG_OUT"])
        row = rails["REG_OUT"]
        self.assertEqual((row["regulator"]["ref"], _refs(row), row["estimated_load_mA"]), ("U9", ["U1", "U2"], 20))
        self.assertEqual(row["ldo_dissipation"]["power_mW"], 34.0)

    def test_thermal_uses_the_load_across_the_tie(self):
        part, reg = _ldo("U9", "+12V", "REG_OUT", detector="detect_power_regulators", power_dissipation={
            "estimated_pdiss_W": 1.0, "dropout_V": 8.7, "vin_estimated_V": 12.0, "vout_V": 3.3,
            "estimated_iout_A": 0.115})
        rails = _rails(part, _tie("NT1", "REG_OUT", "+3V3"), _ic("U1", "+3V3", value="ESP32"), regulators=[reg])
        (found,), _ = _estimate_all_power_dissipation({"findings": [reg], "power_budget": {"rails": rails}})
        self.assertEqual(found["iout_a"], 0.24)
        self.assertNotIn("load_proxy", found)

    def test_feedback_pin_across_the_tie_is_no_load(self):
        for pin in ("FB", "FB3", "VFB"):
            with self.subTest(pin=pin):
                rails = _rails(("U9", "ic", "PMIC", [(pin, "power_in", "SENSE"), ("GND", "power_in", "GND")]),
                               _tie("NT1", "VDD", "SENSE"), _ic("U1", "VDD"))
                self.assertEqual(_refs(rails["VDD"]), ["U1"])

    def test_ic_on_four_tied_rails_counts_once(self):
        rails = _rails(_tie("NT1", "+3.3V", "VDDA"), _tie("NT2", "+3.3V", "VBAT"), _tie("NT3", "VBAT", "VDDUSB"),
                       _ic("U1", "+3.3V", "VDDA", "VBAT", "VDDUSB"))
        self.assertEqual({n: (_refs(r), r["estimated_load_mA"]) for n, r in rails.items()}, {"+3.3V": (["U1"], 10)})

    def test_first_of_two_parts_with_one_reference_is_kept(self):
        rails = _rails(_ic("U1", "+3.3V", value="STM32F103"), _ic("U1", "+3.3V", value="ESP32"))
        self.assertEqual([i["value"] for i in rails["+3.3V"]["ics"]], ["STM32F103"])

    def test_without_the_tie_each_rail_keeps_its_row(self):
        self.assertEqual(sorted(_rails(_ic("U1", "+3.3V", "VDDA"))), ["+3.3V", "VDDA"])

    def test_supply_pin_on_a_signal_tied_to_a_rail_loads_the_rail(self):
        rails = _rails(_tie("NT1", "+5V", "SHUNT_P"), _ic("U1", "SHUNT_P"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"+5V": ["U1"]})

    def test_supply_tied_to_a_signal_keeps_its_row_and_name(self):
        rails = _rails(_tie("NT1", "VDD", "NRST"), _ic("U1", "VDD"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"VDD": ["U1"]})

    def test_signals_tied_together_make_no_row(self):
        self.assertEqual(_rails(_tie("NT1", "SENSE_A", "SENSE_B"), _ic("U1", "SENSE_A")), {})


class DownstreamRegulator(unittest.TestCase):
    """U8 feeds the LDO U9, which feeds an ESP32: U8 carries the ESP32's current."""
    def _u8_load(self, feed, tie=(), out="+3V3"):
        drop = {"estimated_pdiss_W": 1.0, "dropout_V": 7.0, "vin_estimated_V": 12.0, "vout_V": 5.0,
                "estimated_iout_A": 0.15}
        a, ra = _ldo("U8", "+12V", "BUCK_OUT", 5.0, detector="detect_power_regulators", power_dissipation=drop)
        b, rb = _ldo("U9", feed, out, detector="detect_power_regulators")
        parts = [a, b, _ic("U1", out, value="ESP32"), *tie]
        rails = _rails(*parts, regulators=[ra, rb])
        nets = {}
        for ref, _, _, pins in parts:
            for i, (name, typ, net) in enumerate(pins, 1):
                nets.setdefault(net, {"pins": []})["pins"].append(_pin(ref, str(i), name, typ))
        found, _ = _estimate_all_power_dissipation({
            "findings": [ra, rb], "power_budget": {"rails": rails}, "nets": nets,
            "components": [{"reference": ref, "type": kind, "value": value} for ref, kind, value, _ in parts]})
        return next(f["iout_a"] for f in found if f["ref"] == "U8")

    def test_same_load_with_and_without_a_tie(self):
        self.assertEqual(self._u8_load("BUCK_OUT"), 0.24)
        self.assertEqual(self._u8_load("+5V", [_tie("NT1", "BUCK_OUT", "+5V")]), 0.24)

    def test_regulator_taking_only_its_bias_from_the_rail_keeps_its_flat_load(self):
        bias = ("U9", "ic", "LDO", [("VCC", "power_in", "+5V")])
        self.assertEqual(self._u8_load("RAW", [_tie("NT1", "BUCK_OUT", "+5V"), bias]), 0.01)

    def test_regulator_back_into_the_same_conductor_is_not_followed(self):
        self.assertEqual(self._u8_load("BUCK_OUT", [_tie("NT1", "BUCK_OUT", "BACK")], out="BACK"), 0.01)


class RowName(unittest.TestCase):
    def test_name_with_a_voltage_comes_before_more_supply_pins(self):
        rails = _rails(_tie("NT1", "+3V3", "VDD"), _ic("U1", "VDD"), _ic("U2", "VDD"))
        self.assertEqual(list(rails), ["+3V3"])

    def test_most_supply_pins_when_no_name_carries_a_voltage(self):
        rails = _rails(_tie("NT1", "VCC_CHG", "VDD"), _ic("U1", "VDD"), _ic("U2", "VDD"), _ic("U3", "VCC_CHG"),
                       _two("C1", "capacitor", "VCC_CHG", "GND"), _two("C2", "capacitor", "VCC_CHG", "GND"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"VDD": ["U1", "U2", "U3"]})

    def test_first_name_on_equal_supply_pins(self):
        self.assertEqual(list(_rails(_tie("NT1", "VDDIO", "VDDA"), _ic("U1", "VDDIO", "VDDA"))), ["VDDA"])

    def test_unfitted_regulator_does_not_name_the_row(self):
        part, reg = _ldo("U9", "+5V", "REG_OUT")
        rails = _rails(part, _tie("NT1", "REG_OUT", "+3V3"), _ic("U1", "+3V3"), regulators=[reg], unfitted={"U9"})
        self.assertEqual(list(rails), ["+3V3"])
        self.assertNotIn("regulator", rails["+3V3"])


class TwoRegulators(unittest.TestCase):
    def setUp(self):
        self.a, self.ra = _ldo("U8", "+5V", "VOUT_A")
        self.b, self.rb = _ldo("U9", "+5V", "VOUT_B")

    def _run(self, *parts):
        rails = _rails(self.a, self.b, *parts, regulators=[self.ra, self.rb])
        return {n: (r["regulator"]["ref"], _refs(r)) for n, r in rails.items() if "regulator" in r}

    def test_each_keeps_a_row_with_the_loads_on_its_own_net(self):
        self.assertEqual(self._run(_tie("NT1", "VOUT_A", "VOUT_B"), _ic("U1", "VOUT_A"), _ic("U2", "VOUT_B")),
                         {"VOUT_A": ("U8", ["U1"]), "VOUT_B": ("U9", ["U2"])})

    def _three_tied(self, *loads):
        return self._run(_tie("NT1", "VOUT_A", "VOUT_B"), _tie("NT2", "VOUT_B", "VDDA"), *loads)

    def test_load_on_an_output_and_a_third_net_stays_at_that_output(self):
        for own, other, row in (("VOUT_A", "VOUT_B", "VOUT_A"), ("VOUT_B", "VOUT_A", "VOUT_B")):
            with self.subTest(own=own):
                # the loads on the other output make that the row of VDDA
                rails = self._three_tied(_ic("U3", other), _ic("U4", other), _ic("U5", other),
                                         _ic("U1", own, "VDDA"), _ic("U2", "VDDA"))
                self.assertEqual(rails[row][1], ["U1"])
                self.assertEqual(rails[other][1], ["U3", "U4", "U5", "U2"])

    def test_load_on_both_outputs_is_listed_where_most_of_its_pins_are(self):
        for most, least in (("VOUT_A", "VOUT_B"), ("VOUT_B", "VOUT_A")):
            with self.subTest(most=most):
                rails = self._three_tied(_ic("U1", least, most, most))
                self.assertEqual((rails[most][1], rails[least][1]), (["U1"], []))

    def test_equal_pins_on_both_outputs_go_to_the_first_regulator_whatever_the_nets_are_called(self):
        for out8, out9 in (("VOUT_A", "VOUT_B"), ("VOUT_B", "VOUT_A")):
            with self.subTest(out8=out8):
                self.a, self.ra = _ldo("U8", "+5V", out8)
                self.b, self.rb = _ldo("U9", "+5V", out9)
                self.assertEqual(self._three_tied(_ic("U1", "VOUT_A", "VOUT_B"), _ic("U2", "VDDA")),
                                 {out8: ("U8", ["U1", "U2"]), out9: ("U9", [])})


class GroundAndEarth(unittest.TestCase):
    def test_supply_name_tied_to_ground_is_no_rail(self):
        self.assertEqual(_rails(_tie("NT1", "GND", "VCC_LOW"), _ic("U1", "VCC_LOW")), {})
        self.assertEqual(list(_rails(_ic("U1", "VCC_LOW"))), ["VCC_LOW"])

    def test_led_to_a_return_tied_to_ground_takes_no_other_resistor(self):
        rails = _rails(_tie("NT1", "GND", "PVCC_RTN"), _two("D1", "led", "DRIVE", "PVCC_RTN", "LED"),
                       _two("R1", "resistor", "PVCC_RTN", "+5V"), _ic("U1", "+5V"))
        self.assertNotIn("other_loads", rails["+5V"])

    def test_earth_tied_to_a_rail_is_no_part_of_it(self):
        rails = _rails(_tie("NT1", "+5V", "Earth"), _ic("U1", "+5V"), _ic("U2", "Earth"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"+5V": ["U1"]})


class FuseAndLed(unittest.TestCase):
    def test_fuse_beyond_a_tie(self):
        rails = _rails(_tie("NT1", "+5V", "VBUS_IN"), _two("F1", "fuse", "VBUS_IN", "FUSED"), _ic("U1", "FUSED"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"+5V": ["U1"]})

    def test_tie_beyond_a_fuse(self):
        rails = _rails(_two("F1", "fuse", "+5V", "FUSED"), _tie("NT1", "FUSED", "LOAD_IN"), _ic("U1", "LOAD_IN"))
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"+5V": ["U1"]})

    def test_ignored_far_side_of_a_fuse_does_not_move_the_rail_tied_to_it(self):
        rails = _rails(_two("F1", "fuse", "+12V", "FUSED"), _tie("NT1", "FUSED", "+5V"), _ic("U1", "+5V"),
                       config={"ignore": ["FUSED"]})
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"+5V": ["U1"]})

    def test_led_resistor_on_a_tied_net(self):
        for net in ("VDDA", "LED_FEED"):
            with self.subTest(net=net):
                rails = _rails(_tie("NT1", "+5V", net), _two("R1", "resistor", net, "N1"),
                               _two("D1", "led", "GND", "N1", "LED"))
                self.assertEqual({n: [o["ref"] for o in r["other_loads"]] for n, r in rails.items()}, {"+5V": ["D1"]})


class Ignored(unittest.TestCase):
    def test_ignored_net_names_no_row_and_hides_no_load(self):
        rails = _rails(_tie("NT1", "+5V", "VDD"), _ic("U1", "+5V", "VDD"), config={"ignore": ["+5V"]})
        self.assertEqual({n: _refs(r) for n, r in rails.items()}, {"VDD": ["U1"]})


if __name__ == "__main__":
    unittest.main()
