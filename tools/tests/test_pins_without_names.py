"""Level shifters and power switches whose pins have no name, or share one name.

Every connected pin counts, whatever its name; a no-connect pin does not.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

RAILS = {"+5V", "+3V3", "+1V8", "VDD_USB", "VOUT_SW", "GND"}
NC = "no_connect"


def ctx_of(parts, marked=(), wired=()):
    """*parts*: ``[(ref, value, [(number, name, type, net), ...]), ...]``, one entry per unit.
    *marked*: nets with a no-connect flag. *wired*: ``(ref, number, name, type, net)`` pins of
    other parts."""
    nets, comps = {}, []

    def add(ref, number, name, pin_type, net):
        nets.setdefault(net, {"name": net, "pins": [], "point_count": 0,
                              "no_connect": net in marked, "has_pwr_flag": False,
                              "labels": []})["pins"].append(
            dict(component=ref, pin_number=number, pin_name=name, pin_type=pin_type))

    for unit, (ref, value, pins) in enumerate(parts, 1):
        for pin in pins:
            add(ref, *pin)
        comps.append({"reference": ref, "type": "ic", "value": value, "lib_id": "", "footprint": "",
                      "unit": unit, "pins": [{"number": n, "name": m, "type": t} for n, m, t, _ in pins]})
    for ref, *pin in wired:
        add(ref, *pin)
        comps.append({"reference": ref, "type": "connector", "value": "", "lib_id": "",
                      "footprint": "", "unit": 1, "pins": []})
    return build_analysis_context(comps, nets, {}, known_power_rails=RAILS)


def shifter(pins, value="TXB0102", **kw):
    records = dd.detect_level_shifters(ctx_of([("U1", value, pins)], **kw))
    assert len(records) == 1, records
    return records[0]


def switch(value, pins, **kw):
    records = dd.detect_power_path(ctx_of([("U1", value, pins)], **kw))
    assert len(records) == 1, records
    return records[0]


NAMED = [("1", "A1", "bidirectional", "SDA_L"), ("2", "A2", "bidirectional", "SCL_L"),
         ("3", "B1", "bidirectional", "SDA_H"), ("4", "B2", "bidirectional", "SCL_H"),
         ("5", "VCCA", "power_in", "+1V8"), ("6", "VCCB", "power_in", "+3V3"),
         ("7", "OE", "input", "SHIFT_EN"), ("8", "GND", "power_in", "GND")]
SIGNALS = ["SCL_H", "SCL_L", "SDA_H", "SDA_L"]


def unnamed(pins):
    return [(n, "", t, net) for n, _, t, net in pins]


class LevelShifterChannels(unittest.TestCase):

    def test_named_pins(self):
        r = shifter(NAMED)
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))
        self.assertEqual((r["side_a"]["supply_net"], r["side_b"]["supply_net"]), ("+1V8", "+3V3"))

    def test_pins_without_names(self):
        r = shifter(unnamed([p for p in NAMED if p[1] != "OE"]))
        self.assertEqual((r["shifted_nets"], r["nets"], r["channel_count"]), (SIGNALS, SIGNALS, 2))

    def test_only_the_channel_pins_without_names(self):
        r = shifter(unnamed(NAMED[:4]) + NAMED[4:])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))
        self.assertEqual((r["side_a"]["supply_net"], r["side_b"]["supply_net"]), ("+1V8", "+3V3"))

    def test_pins_that_share_a_name(self):
        r = shifter([("1", "IO", "bidirectional", "SDA_L"), ("2", "IO", "bidirectional", "SCL_L"),
                     ("3", "IO", "bidirectional", "SDA_H"), ("4", "IO", "bidirectional", "SCL_H"),
                     *NAMED[4:]])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_repeated_supply_ground_enable_and_nc_pins_are_no_channels(self):
        r = shifter(NAMED + [("9", "GND", "power_in", "GND"), ("10", "VCCA", "power_in", "VLOW"),
                             ("11", "VCCB", "power_in", "VHIGH"), ("12", "OE", "input", "SHIFT_EN2"),
                             ("13", "DIR", "input", "DIR1"), ("14", "DIR", "input", "DIR2"),
                             ("15", "NC", "passive", "n15"), ("16", "NC", "passive", "n16"),
                             ("17", "N/C", "passive", "n17"), ("18", "n.c.", "passive", "n18")])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_pin_numbers_that_are_not_numbers(self):
        r = shifter([(n, "", t, net) for n, (_, _, t, net) in
                     zip(("A1", "B1", "C1", "D1", "A2", "B2"), NAMED)]
                    + [("EP", "", "power_in", "GND")])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_unnamed_no_connect_pins_are_no_channels(self):
        r = shifter(unnamed(NAMED[:4]) + NAMED[4:]
                    + [("9", "", NC, "n9"), ("10", "", "unconnected", "n10"),
                       ("11", "", "bidirectional", "n11"), ("12", "", "bidirectional", "n12")],
                    marked={"n11", "n12"})
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_named_channel_with_a_no_connect_marker_is_not_counted(self):
        r = shifter(NAMED, marked={"SCL_L", "SCL_H"})
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (["SDA_H", "SDA_L"], 1))

    def test_no_connect_pin_of_another_part_keeps_the_channel(self):
        r = shifter(NAMED, marked={"SCL_L"}, wired=[("J1", "3", "", NC, "SCL_L")])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_two_own_pins_on_a_marked_net_are_no_channel(self):
        r = shifter(NAMED + [("9", "", "bidirectional", "n9"), ("10", "", "bidirectional", "n9")],
                    marked={"n9"})
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_two_channel_pins_on_one_net_count_once(self):
        r = shifter(unnamed(NAMED[:4]) + NAMED[4:] + [("9", "", "bidirectional", "SCL_H")])
        self.assertEqual((r["shifted_nets"], r["channel_count"]), (SIGNALS, 2))

    def test_units_of_one_part_give_one_record(self):
        ctx = ctx_of([("U1", "TXB0102", unnamed(NAMED[:2])), ("U1", "TXB0102", unnamed(NAMED[2:4])),
                      ("U1", "TXB0102", NAMED[4:])])
        records = dd.detect_level_shifters(ctx)
        self.assertEqual([(r["shifted_nets"], r["channel_count"]) for r in records], [(SIGNALS, 2)])

    def test_pins_known_only_from_the_nets(self):
        ctx = ctx_of([("U1", "TXB0102", unnamed(NAMED[:4]) + NAMED[4:])])
        for comp in ctx.components:
            comp["pins"] = []
        self.assertEqual(dd.detect_level_shifters(ctx)[0]["shifted_nets"], SIGNALS)

    def test_parts_sharing_a_reference_count_each_pin_number_once(self):
        ctx = ctx_of([("U?", "TXB0102", unnamed(NAMED[:4]) + NAMED[4:]),
                      ("U?", "TXB0102", unnamed(NAMED[:4]) + NAMED[4:])])
        records = dd.detect_level_shifters(ctx)
        self.assertEqual([(r["shifted_nets"], r["channel_count"]) for r in records], [(SIGNALS, 2)])


class PowerSwitchRails(unittest.TestCase):

    def test_named_rails(self):
        r = switch("TPS22965", [("1", "VIN", "power_in", "+3V3"), ("2", "VOUT", "power_out", "VOUT_SW"),
                                ("3", "", "passive", "+5V"), ("4", "GND", "power_in", "GND")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+3V3", "VOUT_SW"))

    def test_a_pin_named_as_input_or_output_never_reaches_the_guess(self):
        for value in ("NCP380", "LTC4412"):
            for name in ("VIN", "VIN1", "IN", "VOUT", "VOUT2", "OUT"):
                with self.subTest(value=value, name=name), \
                        patch.object(dd, "_rails_without_pin_names", side_effect=AssertionError):
                    switch(value, [("1", name, "passive", "+3V3"), ("2", "", "output", "+5V"),
                                   ("3", "", "power_out", "VDD_USB")])

    def test_doubled_input_pins_are_not_the_output(self):
        r = switch("TPS22965", [("1", "V_{IN}", "bidirectional", "+5V"),
                                ("2", "VBIAS", "bidirectional", "+5V"),
                                ("3", "V_{OUT}", "passive", "VOUT_SW"),
                                ("4", "GND", "power_in", "GND")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+5V", "VOUT_SW"))

    def test_load_switch_without_pin_names(self):
        r = switch("NCP380", [("6", "", "input", "+3V3"), ("1", "", "output", "VDD_USB"),
                              ("2", "", NC, "n2"), ("5", "GND", "input", "GND")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+3V3", "VDD_USB"))

    def test_output_type_beats_the_net_order(self):
        pins = [("1", "", "output", "VDD_USB"), ("2", "", NC, "n2"), ("3", "PG", "input", "n3"),
                ("4", "", "input", "WP"), ("5", "GND", "input", "GND"), ("6", "", "input", "+3V3")]
        r = switch("NCP380", pins)
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+3V3", "VDD_USB"))
        r = switch("LTC4412", pins)
        self.assertEqual((r["input_rails"], r["output_rail"]), (["+3V3"], "VDD_USB"))

    def test_numbered_inputs_and_outputs(self):
        pins = [("1", "GND", "power_in", "GND"), ("2", "IN1", "input", "n1"),
                ("3", "IN2", "input", "n1"), ("4", "EN", "passive", "DRV"),
                ("6", "OUT1", "power_out", "+5V"), ("7", "OUT2", "passive", "+5V")]
        r = switch("TPS2051BD", pins)
        self.assertEqual((r["input_rail"], r["output_rail"]), ("n1", "+5V"))

    def test_output_rail_alone_is_not_the_input(self):
        r = switch("TPS2051BD", [("1", "GND", "power_in", "GND"), ("4", "EN", "passive", "DRV"),
                                 ("6", "OUT1", "power_out", "+5V")])
        self.assertEqual((r["input_rail"], r["output_rail"]), (None, "+5V"))

    def test_power_mux_inputs_and_doubled_output(self):
        # TI TPS2121 (SLVSEA3F, p. 4): IN1, IN2 power inputs, OUT power output
        for in1, in2, out in (("IN1", "IN2", "OUT"), ("IN_1", "IN_2", "OUT_1"), ("V_{IN1}", "V_{IN2}", "V_{OUT}")):
            with self.subTest(in1=in1):
                r = switch("TPS2121", [("7", in1, "power_in", "VDD_USB"), ("2", in2, "power_in", "+5V"),
                                       ("1", out, "power_out", "SYS"), ("8", "OUT_2", "power_out", "SYS"),
                                       ("6", "PR1", "input", "+3V3"), ("5", "OV1", "input", "n1")])
                self.assertEqual((r["input_rails"], r["output_rail"]), (["VDD_USB", "+5V"], "SYS"))

    def test_marked_up_rail_names_of_a_load_switch(self):
        r = switch("TPS22965", [("1", "V_{IN}", "passive", "n1"), ("7", "V_{OUT}", "passive", "n2"),
                                ("4", "VBIAS", "passive", "+5V"), ("3", "ON", "input", "DRV")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("n1", "n2"))

    def test_two_outputs_of_a_dual_switch_are_not_one_rail(self):
        r = switch("TPS2052B", [("2", "IN", "power_in", "+5V"), ("3", "EN1", "input", "DRV"),
                                ("4", "EN2", "input", "DRV2"), ("7", "OUT1", "power_out", "n1"),
                                ("6", "OUT2", "power_out", "n2")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+5V", None))

    def test_numbered_pins_leave_no_rail_to_guess(self):
        # two inputs on two nets: the second is not the output
        dual = [("1", "IN1", "power_in", "+5V"), ("2", "IN2", "power_in", "+3V3"),
                ("7", "OUT1", "power_out", "VDD_USB"), ("6", "OUT2", "power_out", "VOUT_SW")]
        r = switch("TPS2052B", dual)
        self.assertEqual((r["input_rail"], r["output_rail"]), (None, None))
        for one, two in (("OUT1", "OUT2"), ("out_1", "out_2"), ("V_{OUT1}", "V_{OUT2}")):
            with self.subTest(one=one):
                r = switch("TPS2121", [("1", one, "power_out", "+5V"), ("2", two, "power_out", "VOUT_SW")])
                self.assertEqual((r["input_rails"], r["output_rail"]), ([], None))

    def test_unwired_numbered_pin_leaves_no_rail_to_guess(self):
        ctx = ctx_of([("U1", "TPS2052B", [("8", "FLG", "output", "+3V3"), ("5", "PG", "output", "+5V")])])
        self.assertIsNotNone(dd.detect_power_path(ctx)[0]["output_rail"])
        for name in ("IN1", "OUT2"):
            with self.subTest(name=name):
                ctx.components[0]["pins"].append({"number": "2", "name": name, "type": "power_in"})
                (r,) = dd.detect_power_path(ctx)
                self.assertEqual((r["input_rail"], r["output_rail"]), (None, None))
                ctx.components[0]["pins"].pop()

    def test_pins_without_a_number_leave_the_net_order(self):
        for name in ("IN", "OUTA", "SENSE1", "1N1"):
            with self.subTest(name=name):
                ctx = ctx_of([("U1", "NCP380", [("1", "", "passive", "+5V"), ("2", "", "passive", "+3V3")])])
                ctx.components[0]["pins"].append({"number": "9", "name": name, "type": "passive"})
                (r,) = dd.detect_power_path(ctx)
                self.assertEqual((r["input_rail"], r["output_rail"]), ("+5V", "+3V3"))

    def test_names_that_only_start_like_a_rail_pin(self):
        r = switch("TPS2121", [("1", "1N1", "power_in", "VDD_USB"), ("2", "INT", "output", "+3V3"),
                               ("3", "OUT", "power_out", "SYS"), ("4", "IN_OK", "output", "n1")])
        self.assertEqual((r["input_rails"], r["output_rail"]), ([], "SYS"))

    def test_status_output_on_a_rail_leaves_the_net_order(self):
        for name in ("FLG", "~{FAULT}"):
            with self.subTest(name=name):
                r = switch("NCP380", [("6", "", "input", "+3V3"), ("1", "", "output", "VDD_USB"),
                                      ("3", name, "output", "+5V")])
                self.assertEqual((r["input_rail"], r["output_rail"]), ("+3V3", "VDD_USB"))

    def test_two_output_nets_leave_the_net_order(self):
        pins = [("1", "", "power_out", "VDD_USB"), ("2", "", "power_out", "VOUT_SW"),
                ("3", "", "input", "+5V")]
        r = switch("NCP380", pins)
        self.assertEqual((r["input_rail"], r["output_rail"]), ("VDD_USB", "VOUT_SW"))
        r = switch("LTC4412", pins)
        self.assertEqual((r["input_rails"], r["output_rail"]), (["VDD_USB", "VOUT_SW"], "+5V"))

    def test_no_output_type_leaves_the_net_order(self):
        r = switch("NCP380", [("1", "", "passive", "+5V"), ("2", "", "input", "VDD_USB")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+5V", "VDD_USB"))
        r = switch("NCP380", [("1", "", "passive", "+5V")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+5V", None))

    def test_no_connect_pin_on_a_rail_is_no_output(self):
        r = switch("NCP380", [("6", "", "input", "+3V3"), ("2", "", NC, "+5V"),
                              ("3", "NC", "passive", "+1V8"), ("5", "GND", "input", "GND")])
        self.assertEqual((r["input_rail"], r["output_rail"]), ("+3V3", None))

    def test_ideal_diode_without_pin_names(self):
        r = switch("LTC4412", [("1", "", "passive", "+5V"), ("2", "", "passive", "+5V"),
                               ("3", "", "passive", "VOUT_SW"), ("4", "", "passive", "GND")])
        self.assertEqual((r["input_rails"], r["output_rail"]), (["+5V"], "VOUT_SW"))


if __name__ == "__main__":
    unittest.main()
