"""Resistor and capacitor stress on a divider's tap, on a regulator output and on an analog VSS net.

A tap sits at its top rail times the ratio whatever its name says. A net that something else may
drive is a rail with resistors on it, and keeps the voltage its name or the rail map gives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.pipeline import build_rail_map  # noqa: E402
from schematic.system_analyses import _divider_taps, analyze_voltage_derating  # noqa: E402
from signal_detectors import (  # noqa: E402
    _merge_series_dividers, detect_voltage_dividers, postfilter_vd_and_dedup)

_PREFIX_TYPES = {"R": "resistor", "C": "capacitor", "L": "inductor", "FB": "ferrite_bead", "D": "diode",
                 "J": "connector", "U": "ic", "TP": "test_point", "SW": "switch", "Q": "transistor"}


def _findings(parts, *, regulators=(), labels=None, known=("GND",), dnp=(), overrides=None):
    """Stress findings by reference. *parts*: {ref: (value, net or (net, pin name, pin type), ...)}, pins from 1."""
    comps, nets = [], {}
    for ref, (value, *pins) in parts.items():
        kind = _PREFIX_TYPES[ref.rstrip("0123456789")]
        footprint = {"resistor": "Resistor_SMD:R_0603_1608Metric",
                     "capacitor": "Capacitor_SMD:C_0603_1608Metric"}.get(kind, "")
        comps.append({"reference": ref, "type": kind, "value": value, "footprint": footprint, "lib_id": "",
                      "dnp": ref in dnp, "pins": []})
        for num, pin in enumerate(pins, 1):
            net, name, ptype = pin if isinstance(pin, tuple) else (pin, "", "passive")
            comps[-1]["pins"].append({"number": str(num), "name": name})
            nets.setdefault(net, {"name": net, "pins": [], "labels": [
                {"name": net, "type": t} for n, t in (labels or {}).items() if n == net]})["pins"].append(
                    {"component": ref, "pin_number": str(num), "pin_name": name, "pin_type": ptype})
    ctx = build_analysis_context(comps, nets, {}, known_power_rails=set(known),
                                 power_rails_config={"voltage_overrides": overrides or {}})
    dividers = detect_voltage_dividers(ctx)
    ctx.rail_by_net = build_rail_map(ctx, list(regulators))
    listed = _merge_series_dividers(dividers["voltage_dividers"], ctx)
    found = analyze_voltage_derating(ctx, {
        "power_regulators": list(regulators), "feedback_networks": dividers["feedback_networks"],
        "voltage_dividers": postfilter_vd_and_dedup(listed, [], [], ctx.nets)[0]})
    return {f["components"][0]: f for f in found}


_ADC = ("24V_Vsens", "CH1", "bidirectional")


class DividerTap(unittest.TestCase):
    def test_bottom_resistor_of_a_sense_divider_sees_the_divided_voltage(self):
        found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"),
                           "C3": ("100nF", "24V_Vsens", "GND"), "U10": ("ADC", _ADC)})
        self.assertEqual((found["R7"]["rule_id"], found["R7"]["estimated_power_w"]), ("VD-004", 0.0048))

    def test_top_resistor_sees_the_rest_of_the_rail(self):
        found = _findings({"R6": ("2k", "+24V", "24V_Vsens"), "R7": ("200", "24V_Vsens", "GND"), "U10": ("ADC", _ADC)})
        self.assertEqual((found["R6"]["rule_id"], found["R6"]["severity"]), ("VD-003", "error"))
        self.assertAlmostEqual(found["R6"]["voltage_across"], 21.818, 2)

    def test_top_arm_of_two_resistors_in_series(self):
        found = _findings({"R1": ("5k", "+24V", "MID"), "R6": ("5k", "MID", "24V_Vsens"),
                           "R7": ("1k", "24V_Vsens", "GND"), "U10": ("ADC", _ADC)})
        self.assertEqual(found["R7"]["estimated_power_w"], 0.0048)

    def test_negative_rail(self):
        found = _findings({"R6": ("10k", "-24V", "-24V_Vsens"), "R7": ("1k", "-24V_Vsens", "GND")})
        self.assertEqual(found["R7"]["estimated_power_w"], 0.0048)

    def test_capacitor_on_the_tap(self):
        found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"),
                           "C3": ("100nF/16V", "24V_Vsens", "GND")})
        self.assertEqual((found["C3"]["rule_id"], found["C3"]["rail_voltage"]), ("VD-004", 2.181816))

    def test_tap_of_a_source_without_a_known_voltage_has_none(self):
        parts = {"R6": ("10k", "AIN_1", "32V_ADC"), "R7": ("1k", "32V_ADC", "GND"), "J1": ("IN", "AIN_1")}
        self.assertNotIn("R7", _findings(parts))

    def test_part_beside_the_divider_that_does_not_set_the_tap(self):
        base = {"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND")}
        for extra in ({"R8": ("100k", "24V_Vsens", "SIG")}, {"TP1": ("TP", "24V_Vsens")},
                      {"U1": ("LM324", ("24V_Vsens", "+", "input"))}):
            with self.subTest(extra):
                self.assertEqual(_findings({**base, **extra})["R7"]["rule_id"], "VD-004")

    def test_parallel_resistors_in_both_arms(self):
        found = _findings({"R5": ("20k", "+24V", "24V_Vsens"), "R6": ("20k", "+24V", "24V_Vsens"),
                           "R7": ("2k", "24V_Vsens", "GND"), "R8": ("2k", "24V_Vsens", "GND")})
        self.assertEqual(found["R7"]["estimated_power_w"], 0.0024)

    def test_bottom_on_a_vss_net(self):
        # AVSS fed from -5V is no 0 V reference; a net named exactly VSS is 0 V by its name
        for vss, rule in (("AVSS", "VD-003"), ("VSS", "VD-004")):
            with self.subTest(vss):
                found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", vss),
                                   "R9": ("10", "-5V", vss)})
                self.assertEqual(found["R7"]["rule_id"], rule)

    def test_small_bottom_resistor_to_avss_is_not_its_feed(self):
        found = _findings({"R6": ("1k", "-24V", "-24V_Vsens"), "R7": ("100", "-24V_Vsens", "AVSS"),
                           "C1": ("100nF/16V", "-24V_Vsens", "GND")})
        self.assertEqual(found["C1"]["rail_voltage"], 2.181816)

    def test_configured_voltage_of_the_tap_wins(self):
        found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND")},
                          overrides={"24V_Vsens": 12.0})
        self.assertEqual(found["R7"]["voltage_across"], 12.0)


class RailWithABleeder(unittest.TestCase):
    """R7 is overstressed on a 24 V net that only looks like a tap."""

    def _overstressed(self, parts, **kwargs):
        found = _findings({"R7": ("1k", "24V_IN", "GND"), **parts}, **kwargs)
        self.assertIn("R7", found)
        self.assertEqual((found["R7"]["severity"], found["R7"]["voltage_across"]), ("error", 24.0))
        return found

    def test_stronger_driver_on_the_net(self):
        pull = {"R6": ("10k", "+5V", "24V_IN")}
        for driver in ({"J1": ("IN", "24V_IN")}, {"D1": ("SS34", "VRAW", "24V_IN")},
                       {"L1": ("10uH", "SWN", "24V_IN")}, {"FB1": ("600R", "VRAW", "24V_IN")},
                       {"SW1": ("SW", "VRAW", "24V_IN")}, {"Q1": ("AO3401", "VRAW", "24V_IN")},
                       {"R8": ("10", "VRAW", "24V_IN")}, {"R8": ("0", "VRAW", "24V_IN")},
                       {"R8": ("", "VRAW", "24V_IN")},
                       {"U1": ("PMIC", ("24V_IN", "PWR", "power_out"))},
                       {"U1": ("555", ("24V_IN", "Q", "output"))},
                       {"U1": ("BUCK", ("24V_IN", "PWR", "power_in"))},
                       {"U1": ("LDO", ("24V_IN", "VOUT", "passive"))},
                       {"U1": ("TL431", ("24V_IN", "K", "passive"))}):
            with self.subTest(driver):
                self._overstressed({**pull, **driver})

    def test_unfitted_driver_does_not_count(self):
        found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"),
                           "J1": ("IN", "24V_Vsens")}, dnp=("J1",))
        self.assertEqual(found["R7"]["rule_id"], "VD-004")

    def test_net_a_power_symbol_or_regulator_supplies(self):
        pull = {"R6": ("10k", "+5V", "24V_IN")}
        self._overstressed(pull, known=("GND", "24V_IN"))
        self._overstressed(pull, regulators=[{"ref": "U9", "output_rail": "24V_IN", "estimated_vout": 24.0}])

    def test_rail_beside_its_own_sense_divider(self):
        self._overstressed({"R1": ("10k", "24V_IN", "VSENSE"), "R2": ("1k", "VSENSE", "GND"),
                            "U1": ("MCU", ("VSENSE", "PA0", "bidirectional"))},
                           labels={"24V_IN": "hierarchical_label"})

    def test_rail_beside_a_sense_divider_that_does_not_count_as_a_tap(self):
        # a connector, a clamp diode or a comparator's inverting input on the sense net
        for sense in ("VSENSE", "24V_SENSE", "+24V_SENSE", "24V_Vsens", "24V_ADC", "24V_MONITOR"):
            for extra in ({"J1": ("OUT", sense)}, {"D1": ("BAT54", sense, "+3V3")},
                          {"U1": ("LM393", (sense, "IN-", "input"))}):
                with self.subTest(sense=sense, extra=extra):
                    self._overstressed({"R1": ("10k", "24V_IN", sense), "R2": ("1k", sense, "GND"), **extra},
                                       labels={"24V_IN": "hierarchical_label", sense: "global_label"})

    def test_rail_beside_a_sense_net_with_a_configured_voltage(self):
        for extra in ({}, {"J1": ("OUT", "24V_SENSE")}):
            with self.subTest(extra):
                self._overstressed({"R1": ("10k", "24V_IN", "24V_SENSE"), "R2": ("1k", "24V_SENSE", "GND"), **extra},
                                   labels={"24V_IN": "hierarchical_label"}, overrides={"24V_SENSE": 2.2})

    def test_configured_top_net_with_a_bleeder(self):
        # a power symbol makes +24V a source; a configured voltage alone does not
        parts = {"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"), "R9": ("10k", "+24V", "GND")}
        supplied = _findings(parts, known=("GND", "+24V"), overrides={"+24V": 24.0})["R7"]
        self.assertEqual((supplied["rule_id"], supplied["estimated_power_w"]), ("VD-004", 0.0048))
        configured = _findings(parts, overrides={"+24V": 24.0})["R7"]
        self.assertEqual((configured["severity"], configured["voltage_across"]), ("error", 24.0))

    def test_rail_beside_a_sense_divider_with_another_bottom_arm(self):
        for bottom in ({"R2": ("500", "24V_SENSE", "MID"), "R3": ("500", "MID", "GND")},
                       {"D1": ("BZX84", "GND", "24V_SENSE")}):
            with self.subTest(bottom):
                self._overstressed({"R1": ("10k", "24V_IN", "24V_SENSE"), **bottom, "J1": ("OUT", "24V_SENSE")},
                                   labels={"24V_IN": "hierarchical_label"})

    def test_supply_pin_typed_passive(self):
        for pin in ("VIN", "VCC", "VDD", "AVDD", "DVDD", "PVIN", "VS", "VSYS", "VBAT",
                    "V+", "VM", "VMOT", "VPP", "5V", "3V3", "+5V", "3.3V"):
            with self.subTest(pin):
                self._overstressed({"R6": ("10k", "+5V", "24V_IN"), "U1": ("BUCK", ("24V_IN", pin, "passive"))})

    def test_sensing_pin_on_the_tap(self):
        for pin in ("VBUS", "IN", "VBAT_SENSE", "IN+", "VMON", "5V_SENSE"):
            with self.subTest(pin):
                found = _findings({"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"),
                                   "U1": ("PD", ("24V_Vsens", pin, "passive"))})
                self.assertEqual(found["R7"]["rule_id"], "VD-004")

    def test_top_net_with_a_part_to_ground_that_leaves_the_tap(self):
        # +24V is known, so its bleeder says nothing; VRAW's only other resistor is not fitted
        divider = {"R6": ("10k", "+24V", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND")}
        found = _findings({**divider, "R9": ("10k", "+24V", "GND")}, known=("GND", "+24V"))
        self.assertEqual(found["R7"]["rule_id"], "VD-004")
        found = _findings({**divider, "R9": ("10k", "+24V", "GND")},
                          regulators=[{"ref": "U9", "output_rail": "+24V", "estimated_vout": 24.0}])
        self.assertEqual(found["R7"]["rule_id"], "VD-004")
        unknown = {"R6": ("10k", "VRAW", "24V_Vsens"), "R7": ("1k", "24V_Vsens", "GND"),
                   "R9": ("10k", "VRAW", "GND"), "J1": ("IN", "VRAW")}
        self.assertNotIn("R7", _findings(unknown, dnp=("R9",)))
        self.assertEqual(_findings(unknown)["R7"]["voltage_across"], 24.0)

    def test_two_taps_that_name_each_other_as_the_top_net(self):
        ctx = build_analysis_context([], {}, {}, known_power_rails=set())
        r = {"ref": "R1", "ohms": 1e3}
        pair = [{"mid_net": a, "top_net": b, "r_top": r, "r_bottom": r} for a, b in (("A", "B"), ("B", "A"))]
        self.assertEqual(_divider_taps(ctx, {"voltage_dividers": pair}), {})
        self.assertEqual(list(_divider_taps(ctx, {"voltage_dividers": pair[:1]})), ["A"])

    def test_rail_with_an_indicator_led(self):
        for label in ("label", "global_label"):
            with self.subTest(label):
                self._overstressed({"R1": ("10k", "24V_IN", "LED_A"), "D1": ("LED", "GND", "LED_A")},
                                   labels={"24V_IN": "hierarchical_label", "LED_A": label})

    def test_rail_with_a_led_or_transistor_that_a_pin_switches(self):
        for load in ({"D1": ("LED", "GPIO", "NODE")}, {"Q1": ("BC847", "NODE", "GPIO")}):
            with self.subTest(load):
                self._overstressed({"R1": ("10k", "24V_IN", "NODE"), **load},
                                   labels={"24V_IN": "hierarchical_label", "NODE": "global_label"})

    def test_leg_that_is_not_fitted(self):
        self._overstressed({"R6": ("10k", "+48V", "24V_IN")}, dnp=("R6",))

    def test_two_dividers_on_one_net(self):
        self._overstressed({"R5": ("10k", "+5V", "24V_IN"), "R6": ("10k", "+12V", "24V_IN")})

    def test_dropping_resistor_into_a_loaded_supply(self):
        # The IC's supply pin is typed as an input: 24 V * 10k / 10.1k is not on the 5 V net.
        found = _findings({"R1": ("100", "+24V", "5V_AUX"), "R2": ("10k", "5V_AUX", "GND"),
                           "U1": ("ASIC", ("5V_AUX", "VCORE", "input"))})
        self.assertEqual((found["R1"]["severity"], found["R1"]["voltage_across"]), ("error", 19.0))


class RegulatorOutput(unittest.TestCase):
    def test_reconciled_voltage_is_read_before_the_raw_estimate(self):
        found = _findings({"R1": ("470", "+5V", "GND")},
                          regulators=[{"ref": "U1", "output_rail": "+5V", "estimated_vout": 15.0}])
        self.assertEqual((found["R1"]["severity"], found["R1"]["voltage_across"]), ("warning", 5.0))

    def test_estimate_is_kept_for_an_output_the_rail_map_leaves_out(self):
        # A positive estimate on a VSS-named supply has no sign, but its size still loads the part.
        parts = {"C1": ("1uF/6.3V", "AVSS", "GND"),
                 "U1": ("NEG", ("AVSS", "OUT", "power_out"), ("GND", "GND", "power_in"))}
        found = _findings(parts, regulators=[{"ref": "U1", "output_rail": "AVSS", "estimated_vout": 5.0}])
        self.assertEqual((found["C1"]["rule_id"], found["C1"]["rail_voltage"]), ("VD-001", 5.0))


class CapacitorToAnalogVss(unittest.TestCase):
    def _cap(self, rail, feed, vss="AVSS", rating="6.3V", **parts):
        return _findings({"C1": (f"1uF/{rating}", rail, vss), **feed, **parts}, known=("GND", rail)).get("C1")

    def test_capacitor_across_the_filter_between_the_rail_and_avss(self):
        for part in ({"R1": ("10", "-5V", "AVSS")}, {"L1": ("10uH", "-5V", "AVSS")},
                     {"FB1": ("600R", "-5V", "AVSS")}):
            with self.subTest(part):
                self.assertIsNone(self._cap("-5V", part))
        self.assertIsNone(self._cap("-5V", {"R1": ("10", "-5V", "VSSA")}, vss="VSSA"))

    def test_capacitor_from_another_rail_sees_the_difference(self):
        feed = {"R1": ("10", "-2V5", "AVSS")}
        self.assertEqual(self._cap("-12V", feed, rating="10V")["rail_voltage"], 9.5)
        self.assertEqual(self._cap("+5V", feed, rating="10V")["rail_voltage"], 7.5)

    def test_avss_that_is_ground_keeps_the_full_rail(self):
        for feed in ({}, {"R1": ("1k", "-5V", "AVSS")}, {"R1": ("10", "+3V3", "AVSS")},
                     {"R1": ("10", "-5V", "AVSS"), "FB1": ("600R", "AVSS", "GND")}):
            with self.subTest(feed):
                self.assertEqual(self._cap("-5V", feed)["rail_voltage"], 5.0)

    def test_unfitted_feed_does_not_count(self):
        found = _findings({"C1": ("1uF/6.3V", "-5V", "AVSS"), "R1": ("10", "-5V", "AVSS")},
                          known=("GND", "-5V"), dnp=("R1",))
        self.assertEqual(found["C1"]["rail_voltage"], 5.0)

    def test_net_named_exactly_vss_stays_0_v(self):
        self.assertEqual(self._cap("-5V", {"R1": ("10", "-5V", "VSS")}, vss="VSS")["rail_voltage"], 5.0)


if __name__ == "__main__":
    unittest.main()
