"""PU-001 pin-name set.

SPI MISO is driven push-pull (tri-stated when deselected) by the selected peripheral; the
SPI bus needs no pull-up on it. Interrupt outputs (INT) are commonly open-drain and keep
the missing pull-up warning.

A name that merely ends in the letters ``OD`` is not open drain. Datasheet evidence for the
pins that used to match:

- DW01A (Fortune, battery protector): ``OD`` is the discharge-control MOSFET gate drive
  output, listed under "OD output pin voltage" (page 2 of the datasheet).
- TPS22917 (TI SLVSDW8B, page 4): ``QOD``, quick output discharge, takes a resistor to
  VOUT, a tie to VOUT or no connection; it is not pulled to a rail.
- ADuM1401 (Analog Devices, Rev. M, Table 17): pin 6 ``VOD`` is "Logic Output D", a
  push-pull output (VOxH = VDD - 0.1 V at -20 uA).
- i.MX RT1020 data sheet (NXP, Table 5) and i.MX 6Dual/6Quad data sheet (ball H6):
  ``JTAG_MOD`` is an input with an on-chip 100 k pull-down (RT1020) or pull-up (i.MX 6).
- MCP73831 (Microchip, DS20001984H, section 3.3): STAT is a tri-state logic output that
  drives high to VDD, so it needs no pull-up; the MCP73832 variant is open drain.
"""
import unittest

from tools.tests.test_validation_w4 import ctx_of, ic, rule, vd
from tools.tests.test_vm001_endpoints import vm001


# The far end of each net under test: a pin alone on its net is not a pull-up question.
HEADER = {"reference": "J1", "type": "connector", "value": "Conn_01x02"}
HEADER_PIN = ("J1", "1", "Pin_1", "passive")


def _pu001(pin_name, net):
    ctx = ctx_of([ic("U1", "MCU"), dict(HEADER)],
                 {net: [("U1", "5", pin_name, "bidirectional"), HEADER_PIN]}, set())
    return rule(vd.validate_pullups(ctx), "PU-001")


def _pu001_with_pins(pin_name, net, siblings):
    part = ic("U1", "MCU")
    part["pins"] = [{"number": str(i + 1), "name": n, "type": "output"}
                    for i, n in enumerate([pin_name, *siblings])]
    ctx = ctx_of([part, dict(HEADER)], {net: [("U1", "1", pin_name, "output"), HEADER_PIN]}, set())
    return rule(vd.validate_pullups(ctx), "PU-001")


class PullUpPinNames(unittest.TestCase):
    def test_spi_miso_without_resistor_gets_no_pullup_warning(self):
        self.assertEqual(_pu001("SPI1_MISO", "MISO_LINE"), [])

    def test_bare_miso_pin_gets_no_pullup_warning(self):
        self.assertEqual(_pu001("MISO", "MISO_LINE"), [])

    def test_interrupt_pin_without_resistor_still_warns(self):
        got = _pu001("INT", "SENSOR_IRQ")
        self.assertEqual(len(got), 1)
        self.assertIn("INT", got[0]["summary"])

    def test_pins_whose_name_merely_ends_in_od_get_no_pullup_warning(self):
        for name in ("QOD", "OD", "VOD", "FOD", "LOD-", "CMOD", "JTAG_MOD", "RXTX/RF_MOD",
                     "RF_MOD", "LOADMOD"):
            with self.subTest(pin=name):
                self.assertEqual(_pu001(name, "SIG"), [])

    def test_power_good_and_open_drain_named_pins_still_warn(self):
        for name in ("PWR_GOOD", "PWRGOOD", "PGOOD", "nPG", "PWRONRSTN_OD", "INT/OD", "P903_OD"):
            with self.subTest(pin=name):
                got = _pu001(name, "SIG")
                self.assertEqual(len(got), 1)
                self.assertIn(name, got[0]["summary"])

    def test_channel_d_output_beside_channel_a_gets_no_warning(self):
        self.assertEqual(_pu001_with_pins("V_OD", "SIG", ["V_OA", "V_OB"]), [])

    def test_trailing_od_word_alone_on_its_part_still_warns(self):
        self.assertEqual(len(_pu001_with_pins("V_OD", "SIG", ["V_IA"])), 1)


def _charger_status(value, pin_type):
    led = {"reference": "D1", "type": "led", "value": "LED"}
    r1 = {"reference": "R1", "type": "resistor", "value": "1k"}
    nets = {"STAT": [("U1", "1", "STAT", pin_type), ("D1", "1", "K", "passive")],
            "LEDA": [("D1", "2", "A", "passive"), ("R1", "1", "~", "passive")],
            "+5V": [("R1", "2", "~", "passive"), ("U1", "4", "VDD", "power_in")]}
    ctx = ctx_of([ic("U1", value), led, r1], nets, {"+5V"})
    return rule(vd.validate_pullups(ctx), "PU-001")


class TwoWayAndOwnOutputPins(unittest.TestCase):
    def test_mcp73831_stat_needs_no_pull_up(self):
        self.assertEqual(_charger_status("MCP73831T-2ACI/OT", "tri_state"), [])

    def test_open_drain_stat_without_pull_up_still_warns(self):
        self.assertEqual(len(_charger_status("MCP73832T-2ACI/OT", "open_collector")), 1)

    def test_pin_tied_to_its_own_power_output_needs_no_pull_up(self):
        nets = {"BAT": [("U1", "1", "BAT", "power_out+power_in"), ("U1", "2", "CE", "input")]}
        ctx = ctx_of([ic("U1", "TP4056")], nets, set())
        self.assertEqual(rule(vd.validate_pullups(ctx), "PU-001"), [])

    def test_ce_on_another_rail_keeps_its_voltage_record(self):
        comps = [ic("U1", "TP4056"), ic("U2", "MCU5V")]
        nets = {"+3V3": [("U1", "1", "VCC", "power_in")], "+5V": [("U2", "1", "VDD", "power_in")],
                "GND": [("U1", "2", "GND", "power_in"), ("U2", "2", "GND", "power_in")],
                "SIG": [("U2", "3", "PA0", "bidirectional"), ("U1", "3", "CE", "input")]}
        (f,) = vm001(ctx_of(comps, nets, {"+3V3", "+5V", "GND"}))
        self.assertEqual(f["severity"], "error")


if __name__ == "__main__":
    unittest.main()
