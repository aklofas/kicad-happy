"""VM-001 takes the level of a net from the pins that drive it and compares it with the pins that
read it.

- An input drives nothing when another part on the net can: by its type, or by its name where the
  symbol types it passive or types every pin input. With inputs alone the driver is unknown.
- A push-pull output reads nothing, unless a pull-up to a rail above its supply reaches its pin.
- A sink array (ULN2003A) has no logic supply: COM is the common cathode of its clamp diodes, and its
  outputs only sink (TI SLRS027T). The TBD62783 is a high-side driver.
- An I2C pin only pulls low, so on a bus pulled up to the lower rail it is at that rail: a pin named SDA
  or SCL and not typed output, or a bidirectional pin on a net named so.
- A CAN transceiver's TXD is an input and its RXD an output, but an RXD typed input on a symbol that types
  some output is an input. A part known only by its few pins and its bus nets can be a serial-to-CAN
  board, so there a TX typed as an output is one.
- The TPS2116 / TPS2121 status output ST is open-drain (TI SLVSFG1A, SLVSEA3F).
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import validation_detectors as vd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

RAILS = {"+1V8", "+3V3", "+5V", "+12V", "GND"}


def vm001(*parts, net="SIG", pull_up=None, u1_pins=()):
    """VM-001 on *net*. *parts*: ``(value, rail, pin name, pin type)``, each an IC with one pin on the
    net; *pull_up* names the rail of a 4.7k resistor on it; *u1_pins*: ``(pin name, net, pin type)``
    of more pins on the first part."""
    comps = [{"reference": f"U{i}", "type": "ic", "value": value, "lib_id": "", "footprint": "", "pins": []}
             for i, (value, *_) in enumerate(parts, 1)]
    nets = {"GND": [], net: []}
    for i, (_, rail, name, pin_type) in enumerate(parts, 1):
        nets.setdefault(rail, []).append((f"U{i}", "1", "VDD", "power_in"))
        nets["GND"].append((f"U{i}", "2", "GND", "power_in"))
        nets[net].append((f"U{i}", "3", name, pin_type))
    for number, (name, other, pin_type) in enumerate(u1_pins, 4):
        nets.setdefault(other, []).append(("U1", str(number), name, pin_type))
    if pull_up:
        comps.append({"reference": "R1", "type": "resistor", "value": "4.7k", "lib_id": "", "footprint": "",
                      "pins": []})
        nets.setdefault(pull_up, []).append(("R1", "2", "~", "passive"))
        nets[net].append(("R1", "1", "~", "passive"))
    full = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t) for r, p, pn, t in pins]}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails=RAILS)
    with patch.object(vd, "get_regulator_features", return_value=None):
        return [(f["severity"], f["summary"].split(": ")[1].split(" domain")[0])
                for f in vd.validate_voltage_levels(ctx) if f["rule_id"] == "VM-001"]


def gpio(rail, pin_type="bidirectional"):
    return ("MCU", rail, "PA4", pin_type)


ERROR_5V = [("error", "5.0V / 3.3V")]


class Inputs(unittest.TestCase):
    # (pin name, pin type) of an input by type, by name or as an output enable.
    PINS = (("~{CS}", "unspecified"), ("SCLK", "passive"), ("DIN", "passive"), ("nLDAC", "passive"),
            ("CS#", "input"), ("A1", "input"), ("1OE", "bidirectional"), ("~{OE}", "bidirectional"))

    def test_input_of_the_higher_domain_is_not_a_source(self):
        for name, pin_type in self.PINS:
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("PART", "+5V", name, pin_type), gpio("+3V3")), [])

    def test_the_same_input_in_the_lower_domain_is_overdriven(self):
        for name, pin_type in self.PINS:
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("PART", "+3V3", name, pin_type), gpio("+5V")), ERROR_5V)

    def test_names_that_do_not_tell_an_input_keep_driving(self):
        for name, pin_type in (("PB5", "input"), ("GPIO4", "input"), ("D7", "input"), ("1Y", "input"),
                               ("TXD", "input"), ("DO", "input"), ("R1OUT", "input"), ("SDA", "input"),
                               ("A1", "passive"), ("SDIO", "passive"), ("CS", "bidirectional")):
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("PART", "+5V", name, pin_type), gpio("+3V3")), ERROR_5V)

    def test_inputs_alone_on_a_net_all_count_as_drivers(self):
        self.assertEqual(vm001(("PART", "+5V", "CS", "passive"), ("PART2", "+3V3", "CS", "passive")), ERROR_5V)

    def test_a_pull_up_to_the_higher_rail_still_drives(self):
        self.assertEqual(vm001(("PART", "+5V", "CS", "passive"), gpio("+3V3"), pull_up="+5V"), ERROR_5V)

    def test_a_3v3_output_into_a_5v_cmos_input_is_under_driven_not_overdriven(self):
        self.assertEqual(vm001(("74HC14", "+5V", "1A", "input"), gpio("+3V3")), [("warning", "5.0V / 3.3V")])


class Outputs(unittest.TestCase):
    PINS = (("PA3", "output"), ("MISO", "tri_state"), ("SDO", "passive"), ("~{DRDY}", "unspecified"),
            ("1Y", "passive"))

    def test_output_of_the_lower_domain_is_not_overdriven(self):
        for name, pin_type in self.PINS:
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("PART", "+3V3", name, pin_type), gpio("+5V")), [])

    def test_output_of_the_higher_domain_overdrives(self):
        for name, pin_type in self.PINS:
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("PART", "+5V", name, pin_type), gpio("+3V3")), ERROR_5V)

    def test_a_pull_up_above_its_supply_reaches_an_output(self):
        for name, pin_type in self.PINS:
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("74HC595", "+3V3", name, pin_type), ("CD4066", "+5V", "A", "input"),
                                       pull_up="+5V"), ERROR_5V)

    def test_a_pull_up_to_its_own_supply_does_not(self):
        self.assertEqual(vm001(("PART", "+3V3", "MISO", "tri_state"), gpio("+5V"), pull_up="+3V3"), [])

    def test_a_tri_state_data_pin_reads_too(self):
        for name in ("A1", "D0", "B8"):
            with self.subTest(name=name):
                self.assertEqual(vm001(("74HC245", "+3V3", name, "tri_state"), gpio("+5V")), ERROR_5V)

    def test_an_analog_switch_channel_named_like_an_output_is_overdriven(self):
        for name, pin_type in (("Y0", "passive"), ("1Y", "tri_state"), ("Z", "output")):
            with self.subTest(name=name, pin_type=pin_type):
                self.assertEqual(vm001(("74HC4051", "+3V3", name, pin_type), gpio("+5V")), ERROR_5V)


class SinkArrays(unittest.TestCase):
    ARRAYS = ("ULN2003A", "ULN2003ADR", "ULQ2004A", "ULN2803A", "ULN2803CDWR", "ULN2003LV", "TPL7407LAPWR",
              "MC1413")

    def test_diode_common_is_no_logic_supply(self):
        for value in self.ARRAYS:
            for name, pin_type in (("1B", "passive"), ("I1", "input"), ("4C", "passive"), ("O4", "open_collector")):
                with self.subTest(value=value, name=name):
                    self.assertEqual(vm001((value, "+12V", name, pin_type), gpio("+3V3")), [])

    def test_an_unlisted_array_keeps_its_supply(self):
        for value in ("ULQ2803A", "ULQ2002A"):
            with self.subTest(value=value):
                self.assertEqual(vm001((value, "+12V", "4C", "passive"), gpio("+3V3")), [("error", "12.0V / 3.3V")])

    def test_output_pulled_above_its_reader_is_still_an_error(self):
        for name in ("4C", "OUT4"):
            with self.subTest(name=name):
                self.assertEqual(vm001(("ULN2803A", "+12V", name, "passive"), gpio("+3V3"), pull_up="+5V"), ERROR_5V)

    def test_a_high_side_array_drives_at_its_supply(self):
        self.assertEqual(vm001(("TBD62783A", "+5V", "O1", "output"), gpio("+3V3")), ERROR_5V)

    def test_other_parts_on_an_array_net_are_still_compared(self):
        self.assertEqual(vm001(("ULN2803A", "+12V", "1B", "passive"), gpio("+3V3"), ("MCU2", "+5V", "PB1", "output")),
                         ERROR_5V)


class I2cBus(unittest.TestCase):
    def test_bus_pulled_to_the_lower_rail_is_silent(self):
        for net, pins in (("SDA", ("PC4", "PB7")), ("/I2C1_SCL", ("PC5", "PB6")), ("BUS", ("PC4/SDA", "PB7"))):
            with self.subTest(net=net):
                self.assertEqual(vm001(("MCU", "+5V", pins[0], "bidirectional"), ("MCU2", "+3V3", pins[1], "bidirectional"),
                                       net=net, pull_up="+3V3"), [])
        self.assertEqual(vm001(("RTC", "+5V", "SDA", "passive"), gpio("+3V3"), pull_up="+3V3"), [])

    def test_a_passive_pin_with_another_name_keeps_its_supply(self):
        self.assertEqual(vm001(("MCU", "+5V", "PC4", "passive"), ("SENSOR", "+3V3", "SDA", "bidirectional"),
                               net="SDA", pull_up="+3V3"), ERROR_5V)

    def test_a_lower_reader_than_the_pull_up_is_still_an_error(self):
        self.assertEqual(vm001(("MCU", "+5V", "PC4", "bidirectional"), ("SENSOR", "+1V8", "SDA", "bidirectional"),
                               net="SDA", pull_up="+3V3"), [("error", "3.3V / 1.8V")])

    def test_without_a_pull_up_or_pulled_to_the_higher_rail_it_is_still_an_error(self):
        for pull_up in (None, "+5V"):
            with self.subTest(pull_up=pull_up):
                self.assertEqual(vm001(gpio("+5V"), ("MCU2", "+3V3", "PB7", "bidirectional"), net="SDA",
                                       pull_up=pull_up), ERROR_5V)

    def test_a_push_pull_output_on_the_bus_keeps_its_level(self):
        for name in ("2Y", "SCL"):
            with self.subTest(name=name):
                self.assertEqual(vm001(("74HC04", "+5V", name, "output"), gpio("+3V3"), net="SCL", pull_up="+3V3"),
                                 ERROR_5V)

    def test_a_pull_up_on_another_net_does_not_lower_a_gpio(self):
        self.assertEqual(vm001(gpio("+5V"), ("MCU2", "+3V3", "PB7", "bidirectional"), net="LED", pull_up="+3V3"),
                         ERROR_5V)


class CanTransceiver(unittest.TestCase):
    def test_transmit_line_is_an_input(self):
        for pin_type in ("input", "passive", "bidirectional"):
            with self.subTest(pin_type=pin_type):
                self.assertEqual(vm001(("TJA1050", "+5V", "TXD", pin_type), gpio("+3V3")), [])
                self.assertEqual(vm001(("SN65HVD230", "+3V3", "TXD", pin_type), gpio("+5V")), ERROR_5V)

    def test_receive_line_is_an_output(self):
        for pin_type in ("output", "passive"):
            with self.subTest(pin_type=pin_type):
                self.assertEqual(vm001(("TJA1050", "+5V", "RXD", pin_type), gpio("+3V3")), ERROR_5V)
                self.assertEqual(vm001(("SN65HVD230", "+3V3", "RXD", pin_type), gpio("+5V")), [])

    def test_unlisted_transceiver_is_known_by_its_bus_pins(self):
        bus = (("H", "CAN_H", "passive"), ("L", "CAN_L", "passive"))
        for name, bus_pins, expected in (("TX", bus, []), ("RX", bus, ERROR_5V), ("TX", bus[:1], ERROR_5V),
                                         ("TX", bus + tuple((f"P{i}", f"N{i}", "passive") for i in range(4)), ERROR_5V)):
            with self.subTest(name=name, bus_pins=bus_pins):
                self.assertEqual(vm001(("BD4104", "+5V", name, "unspecified"), gpio("+3V3"), u1_pins=bus_pins),
                                 expected)

    def test_pin_type_of_an_unlisted_part_on_the_bus_wins(self):
        bus = (("CANH", "CANH", "passive"), ("CANL", "CANL", "passive"))
        typed = bus + (("TX", "TXNET", "output"),)
        for rail, name, pin_type, other, pins, expected in (
                ("+5V", "TX", "output", "+3V3", bus, ERROR_5V), ("+3V3", "TX", "output", "+5V", bus, []),
                ("+5V", "RX", "input", "+3V3", typed, []), ("+3V3", "RX", "input", "+5V", typed, ERROR_5V),
                ("+5V", "TX", "input", "+3V3", bus, []), ("+5V", "RX", "output", "+3V3", bus, ERROR_5V)):
            with self.subTest(rail=rail, name=name, pin_type=pin_type):
                self.assertEqual(vm001(("SERIAL-CAN", rail, name, pin_type), gpio(other), u1_pins=pins), expected)

    def test_an_input_type_tells_nothing_when_the_symbol_types_every_pin_input(self):
        pins = (("TXD", "TXNET", "input"), ("CANH", "CANH", "input"), ("CANL", "CANL", "input"))
        for value in ("IFX1050GVIO", "TJA1050"):
            with self.subTest(value=value):
                self.assertEqual(vm001((value, "+5V", "RXD", "input"), gpio("+3V3"), u1_pins=pins), ERROR_5V)
                self.assertEqual(vm001((value, "+3V3", "RXD", "input"), gpio("+5V"), u1_pins=pins), [])

    def test_receive_line_typed_input_beside_a_typed_output_is_an_input(self):
        pins = (("CANH", "CANH", "bidirectional"), ("CANL", "CANL", "bidirectional"))
        for value in ("IFX1050GVIO", "TJA1050"):
            with self.subTest(value=value):
                self.assertEqual(vm001((value, "+5V", "RXD", "input"), gpio("+3V3"), u1_pins=pins), [])
                self.assertEqual(vm001((value, "+3V3", "RXD", "input"), gpio("+5V"), u1_pins=pins), ERROR_5V)


class PowerMuxStatus(unittest.TestCase):
    def test_status_with_a_pull_up_is_at_the_pull_up_rail(self):
        for value in ("TPS2116DRLR", "TPS2121RUXR"):
            with self.subTest(value=value):
                self.assertEqual(vm001((value, "+5V", "ST", "output"), gpio("+3V3"), pull_up="+3V3"), [])
                self.assertEqual(vm001((value, "+5V", "ST", "output"), gpio("+3V3"), pull_up="+5V"), ERROR_5V)

    def test_st_of_another_part_is_at_its_supply(self):
        self.assertEqual(vm001(("XYZ1", "+5V", "ST", "output"), gpio("+3V3"), pull_up="+3V3"), ERROR_5V)


if __name__ == "__main__":
    unittest.main()
