"""An IC or reference-diode output pin sources the rail it drives; a load switch's output
and an output pin named like a supply input (a symbol typing error) do not. A power mux's
output sources its rail only through a sourced input; a divider tap named like a rail is no
rail."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from kicad_core.parts import is_power_mux_part  # noqa: E402
from signal_detectors import audit_rail_sources  # noqa: E402


def _unsourced(comps, pins):
    """RS-001 nets for *pins* = {net: [(ref, number, name, type), ...]}."""
    nets = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=r, pin_number=num, pin_name=name, pin_type=t)
                         for r, num, name, t in ps]}
            for n, ps in pins.items()}
    ctx = build_analysis_context(comps, nets, {})
    return sorted(f["nets"][0] for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001")


def _rules(comps, pins, jumper=None):
    """[(rule_id, first net)] for every rail-source finding."""
    nets = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=r, pin_number=num, pin_name=name, pin_type=t)
                         for r, num, name, t in ps]}
            for n, ps in pins.items()}
    ctx = build_analysis_context(comps, nets, {})
    sj = [{"reference": "JP6", "default_state": jumper[0], "nets": list(jumper[1])}] if jumper else None
    return sorted((f["rule_id"], f["nets"][0]) for f in audit_rail_sources(ctx, solder_jumpers=sj))


def _jumper(state):
    return {"reference": "JP6", "type": "jumper", "value": f"SolderJumper_2_{state}",
            "lib_id": f"Jumper:SolderJumper_2_{state}"}


def _part(ref, typ, value, lib_id=""):
    return {"reference": ref, "type": typ, "value": value, "lib_id": lib_id}


_LOAD = ("U2", "1", "VDD", "power_in")
_GND = {"GND": [("U2", "2", "GND", "power_in")]}


class OutputPinSource(unittest.TestCase):
    def test_reference_diode_output_sources_its_rail(self):
        comps = [_part("D1", "diode", "LM4040"), _part("U2", "ic", "ADC")]
        self.assertEqual(_unsourced(comps, {"+2V5": [("D1", "1", "K", "output"), _LOAD], **_GND}), [])

    def test_ic_output_pin_sources_its_rail(self):
        comps = [_part("U1", "ic", "W5500"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"+1V2": [("U1", "10", "1V2O", "output"), _LOAD], **_GND}), [])

    def test_output_pin_named_like_a_supply_input_is_not_a_source(self):
        comps = [_part("U1", "ic", "CH340G"), _part("U2", "ic", "MCU")]
        for name in ("VCC", "VDD", "AVDD", "VDDIO", "VCC_IO", "VCCQ2", "VIO", "VIN", "IN", "VS"):
            self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", name, "output"), _LOAD], **_GND}),
                             ["+3V3"], name)

    def test_output_pin_of_a_connector_or_resistor_is_not_a_source(self):
        comps = [_part("J1", "connector", "Conn"), _part("R1", "resistor", "10k"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"+5V": [("J1", "1", "OUT", "output"), _LOAD],
                                            "+12V": [("R1", "1", "OUT", "output"),
                                                     ("U2", "3", "VCC", "power_in")], **_GND}),
                         ["+12V", "+5V"])

    def test_load_switch_output_with_an_unsourced_input_is_not_a_source(self):
        comps = [_part("U1", "ic", "MT9700", "Power_Management:MT9700"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"+5V": [("U1", "1", "VIN", "power_in")],
                                            "+5V_SW": [("U1", "2", "VOUT", "output"), _LOAD],
                                            "GND": [("U1", "3", "GND", "power_in"),
                                                    ("U2", "2", "GND", "power_in")]}),
                         ["+5V", "+5V_SW"])


class StrapAndJumperSources(unittest.TestCase):
    def test_strap_named_output_tied_to_a_rail_is_not_its_source(self):
        comps = [_part("U1", "ic", "BNO086"), _part("U2", "ic", "MCU")]
        for name in ("XOUT32/CLKSEL1", "EN", "OE", "~{CLR}", "~{RESET}", "LATCH", "SEL1", "CLKOUT",
                     "PGFB", "*OD", "VSENSE", "FLG1", "~{OVRCUR1}", "~DIS", "COM", "COM1", "~{COM}", "~COM"):
            self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", name, "output"), _LOAD], **_GND}),
                             ["+3V3"], name)

    def test_output_with_com_inside_a_longer_name_still_sources_the_rail(self):
        comps = [_part("U1", "ic", "REG"), _part("U2", "ic", "MCU")]
        for name in ("VOUT_COM", "V_COM", "OUT_COM", "COM_1"):
            self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", name, "output"), _LOAD], **_GND}),
                             [], name)

    def test_strap_named_output_on_a_signal_net_still_sources_it(self):
        comps = [_part("U1", "ic", "74HC00"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"SUP": [("U1", "1", "NRST", "output"), _LOAD], **_GND}), [])

    def test_ordinary_output_on_a_rail_still_sources_it(self):
        comps = [_part("U1", "ic", "W5500"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", "3V3OUT", "output"), _LOAD], **_GND}), [])

    def test_data_output_on_a_rail_that_feeds_a_supply_pin_is_not_its_source(self):
        comps = [_part("U1", "ic", "BMI160"), _part("U2", "ic", "MCU")]
        for name in ("SDO", "SDI", "SO", "ASCX"):
            self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", name, "output"), _LOAD], **_GND}),
                             ["+3V3"], name)

    def test_logic_output_behind_an_open_jumper_is_no_supply(self):
        comps = [_part("U1", "ic", "74HC00"), _part("U3", "ic", "MCU"), _jumper("Open")]
        pins = {"VCC": [("U3", "1", "VCC", "power_in"), ("JP6", "1", "A", "passive")],
                "__unnamed_3": [("U1", "3", "Y", "output"), ("JP6", "2", "B", "passive")], **_GND}
        self.assertEqual(_rules(comps, pins, ("open", ("VCC", "__unnamed_3"))), [("RS-001", "VCC")])

    def test_power_output_behind_an_open_jumper_is_still_rs002(self):
        comps = [_part("U1", "ic", "LDO"), _part("U3", "ic", "MCU"), _jumper("Open")]
        pins = {"VCC": [("U3", "1", "VCC", "power_in"), ("JP6", "1", "A", "passive")],
                "__unnamed_3": [("U1", "3", "VOUT", "power_out"), ("JP6", "2", "B", "passive")], **_GND}
        self.assertEqual(_rules(comps, pins, ("open", ("VCC", "__unnamed_3"))), [("RS-002", "VCC")])

    def test_output_behind_a_bridged_jumper_is_still_rs003(self):
        comps = [_part("U1", "ic", "LM358"), _part("U3", "ic", "MCU"), _jumper("Bridged")]
        pins = {"VCC": [("U3", "1", "VCC", "power_in"), ("JP6", "1", "A", "passive")],
                "__unnamed_3": [("U1", "1", "OUT", "output"), ("JP6", "2", "B", "passive")], **_GND}
        self.assertEqual(_rules(comps, pins, ("bridged", ("VCC", "__unnamed_3"))), [("RS-003", "VCC")])

    def test_rail_with_a_strap_output_is_sourced_through_a_bridged_jumper(self):
        comps = [_part("U1", "ic", "USB3343"), _part("U2", "ic", "REG"), _part("U3", "ic", "MCU"),
                 _jumper("Bridged")]
        pins = {"ULIP_VDDIO": [("U1", "1", "CLKOUT", "output"), ("U3", "1", "VDDIO", "power_in"),
                               ("JP6", "1", "A", "passive")],
                "VOUT": [("U2", "1", "VOUT", "power_out"), ("JP6", "2", "B", "passive")], **_GND}
        self.assertEqual(_rules(comps, pins, ("bridged", ("ULIP_VDDIO", "VOUT"))), [("RS-003", "ULIP_VDDIO")])

    def test_clock_output_tied_to_a_rail_is_not_its_source(self):
        # TUSB2036 EECLK (the EEPROM clock) tied to +3V3 beside a supply pin
        comps = [_part("U1", "ic", "TUSB2036"), _part("U2", "ic", "MCU")]
        self.assertEqual(_unsourced(comps, {"+3V3": [("U1", "1", "EECLK", "output"), _LOAD], **_GND}),
                         ["+3V3"])


_REG = _part("U3", "ic", "AMS1117-5.0", "Regulator_Linear:AMS1117-5.0")


def _mux_pins(inputs, output=("VOUT", "power_out")):
    """U1's input pins [(name, net)] typed power_in, its output pin on SYS_5V; U3's power_out
    VOUT on +5V; a connector pin on every other input net."""
    pins = {"SYS_5V": [("U1", "9", output[0], output[1])],
            "+5V": [("U3", "2", "VOUT", "power_out")],
            "GND": [("U1", "8", "GND", "power_in"), ("U3", "1", "GND", "power_in")]}
    for i, (name, net) in enumerate(inputs, 1):
        pins.setdefault(net, [("J1", str(i), "", "passive")]).append(("U1", str(i), name, "power_in"))
    return pins


class PowerMuxOutput(unittest.TestCase):
    def test_power_mux_parts(self):
        for value, mpn, symbol in (("TPS2116DRL", "", ""), ("TPS2113A", "", ""), ("TPS2121RUXR", "", ""),
                                   ("LM66100DCKR", "", ""), ("LM66200", "", ""), ("LTC4417CGN", "", ""),
                                   ("AP2151AW-7", "", ""), ("AP2152", "", ""), ("U19", "TPS2115APWR", ""),
                                   ("", "", "TPS2117")):
            self.assertTrue(is_power_mux_part(value, symbol, mpn), value or mpn or symbol)
        for value, symbol in (("TPS2051", ""), ("LTC4412", ""), ("AP2171W", ""), ("MT9700", ""),
                              ("AMS1117-3.3", "TPS2116"), ("STPS2116", "")):
            self.assertFalse(is_power_mux_part(value, symbol), value)

    def test_mux_output_with_a_sourced_input_is_sourced(self):
        # TPS2116: VIN1 on a regulator output, VIN2 from a connector
        comps = [_part("U1", "ic", "TPS2116DRL"), _REG, _part("J1", "connector", "Conn")]
        unsourced = _unsourced(comps, _mux_pins([("VIN1", "+5V"), ("VIN2", "VBAT")]))
        self.assertNotIn("SYS_5V", unsourced)

    def test_mux_output_with_only_unsourced_inputs_is_not_a_source(self):
        comps = [_part("U1", "ic", "TPS2116DRL"), _REG, _part("J1", "connector", "Conn")]
        self.assertEqual(_unsourced(comps, _mux_pins([("VIN1", "VBUS"), ("VIN2", "VBAT")])),
                         ["SYS_5V", "VBAT", "VBUS"])

    def test_mux_output_typed_output_follows_its_inputs_too(self):
        comps = [_part("U1", "ic", "LM66100DCKR"), _REG, _part("J1", "connector", "Conn")]
        self.assertIn("SYS_5V", _unsourced(comps, _mux_pins([("VIN", "VBAT")], ("VOUT", "output"))))
        self.assertNotIn("SYS_5V", _unsourced(comps, _mux_pins([("VIN", "+5V")], ("VOUT", "output"))))

    def test_ltc4417_numbered_inputs_feed_its_output(self):
        comps = [_part("U1", "ic", "LTC4417CGN"), _REG, _part("J1", "connector", "Conn")]
        self.assertNotIn("SYS_5V", _unsourced(comps, _mux_pins([("V1", "VBUS"), ("V2", "+5V"),
                                                                ("V3", "VBAT")])))
        self.assertIn("SYS_5V", _unsourced(comps, _mux_pins([("V1", "VBUS"), ("V2", "+12V"),
                                                             ("V3", "VBAT")])))

    def test_load_switch_power_output_still_sources_its_rail(self):
        comps = [_part("U1", "ic", "TPS2051"), _REG, _part("J1", "connector", "Conn")]
        self.assertNotIn("SYS_5V", _unsourced(comps, _mux_pins([("IN", "VBUS")], ("OUT", "power_out"))))


def _tap(feed_ohms, extra=()):
    """RS-001 nets for a rail-named node REV2V5 with R1 (*feed_ohms*) from +5V, R2 10k to GND and
    C1 to GND; +5V is a regulator output. *extra* = more pins on REV2V5."""
    comps = [_part("R1", "resistor", feed_ohms), _part("R2", "resistor", "10k"),
             _part("C1", "capacitor", "100n"), _REG, _part("U2", "ic", "LM358")]
    pins = {"REV2V5": [("R1", "2", "", "passive"), ("R2", "1", "", "passive"),
                       ("C1", "1", "", "passive"), *extra],
            "+5V": [("U3", "2", "VOUT", "power_out"), ("R1", "1", "", "passive"),
                    ("U2", "8", "V+", "power_in")],
            "GND": [("R2", "2", "", "passive"), ("C1", "2", "", "passive"), ("U3", "1", "GND", "power_in"),
                    ("U2", "4", "V-", "power_in")]}
    return _unsourced(comps, pins)


class DividerTap(unittest.TestCase):
    def test_divider_tap_named_like_a_rail_is_not_a_rail(self):
        self.assertEqual(_tap("10k"), [])
        self.assertEqual(_tap("10k", [("U2", "3", "+", "input")]), [])

    def test_low_ohm_feed_from_a_rail_keeps_the_rail(self):
        # 4.7 ohm from +5V and a resistor to ground: a filtered supply, not a bias tap
        self.assertEqual(_tap("4.7"), ["REV2V5"])

    def test_tap_feeding_a_supply_pin_keeps_the_rail(self):
        self.assertEqual(_tap("10k", [("U2", "5", "VDD", "power_in")]), ["REV2V5"])


if __name__ == "__main__":
    unittest.main()
