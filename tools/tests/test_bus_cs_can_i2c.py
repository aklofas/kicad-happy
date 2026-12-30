# tools/tests/test_bus_cs_can_i2c.py
"""SPI chip-select conflicts count slave CS inputs only; CAN termination is judged per bus with
one protocol result per bus; an I2C line slower than Standard mode is not reported as Standard; an I2C
device fits the pull-up voltage when one of its supply rails does."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from detector_helpers import can_line, can_other_termination, can_pin_pair  # noqa: E402
from schematic.net_analysis import (  # noqa: E402
    _analyze_bus_protocols, _detect_can_buses, _detect_differential_pairs, _detect_i2c_buses, _detect_spi_buses,
    _map_power_domains, can_bus_pairs)
from schematic.ic_analysis import classify_ic_pinout_role  # noqa: E402
from schematic.system_analyses import analyze_protocol_compliance  # noqa: E402
from validation_detectors import validate_can_bus  # noqa: E402


def _comp(ref, ctype, value, lib_id, pins=()):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id,
            "pins": [{"number": n, "name": nm, "type": t} for n, nm, t in pins]}


def _res(ref, value):
    return _comp(ref, "resistor", value, "Device:R", [("1", "~", "passive"), ("2", "~", "passive")])


def _ctx(components, nets):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(components, full, {}, known_power_rails={"+3V3", "GND"})


MCU = _comp("U1", "ic", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx",
            [("1", "PA4", "bidirectional"), ("2", "PA5", "bidirectional"), ("3", "PA6", "bidirectional"),
             ("4", "PA7", "bidirectional"), ("5", "PB0", "bidirectional")])


def _flash(ref):
    return _comp(ref, "ic", "W25Q128JVS", "Memory_Flash:W25Q128JVS",
                 [("1", "~{CS}", "input"), ("2", "DO", "output"), ("5", "DI", "input"), ("6", "CLK", "input")])


def _spi_nets(cs_nets, flashes):
    """MCU SPI1 to the given flashes; ``cs_nets`` maps a CS net to (ref, pin, name, type) rows."""
    nets = {"SCK": [("U1", "2", "PA5", "bidirectional")] + [(f, "6", "CLK", "input") for f in flashes],
            "MISO": [("U1", "3", "PA6", "bidirectional")] + [(f, "2", "DO", "output") for f in flashes],
            "MOSI": [("U1", "4", "PA7", "bidirectional")] + [(f, "5", "DI", "input") for f in flashes]}
    nets.update(cs_nets)
    return nets


def _spi(components, nets):
    buses = _analyze_bus_protocols(_ctx(components, nets))["spi"]
    return next(b for b in buses if "SCK" in b["signals"])


class SpiChipSelect(unittest.TestCase):
    def test_controller_and_one_flash_on_a_cs_net_is_not_a_conflict(self):
        nets = _spi_nets({"FLASH_CS": [("U1", "1", "PA4", "bidirectional"), ("U2", "1", "~{CS}", "input")]},
                         ["U2"])
        spi = _spi([MCU, _flash("U2")], nets)
        self.assertEqual(spi["chip_select_count"], 1)
        self.assertNotIn("cs_conflicts", spi)

    def test_two_flashes_on_one_cs_net_conflict(self):
        nets = _spi_nets({"CS0": [("U1", "1", "PA4", "bidirectional"), ("U3", "1", "~{CS}", "input"),
                                  ("U2", "1", "~{CS}", "input")]}, ["U2", "U3"])
        spi = _spi([MCU, _flash("U2"), _flash("U3")], nets)
        self.assertEqual([c["devices"] for c in spi["cs_conflicts"]], [["U2", "U3"]])
        self.assertEqual(spi["cs_conflicts"][0]["net"], "CS0")

    def test_vss_and_ssp_clock_names_are_not_chip_selects(self):
        dac = _comp("U4", "ic", "MCP4921", "Analog_DAC:MCP4921",
                    [("1", "VSS", "input"), ("2", "SCK", "input")])
        adc = _comp("U5", "ic", "MCP3201", "Analog_ADC:MCP3201",
                    [("1", "VSS", "input"), ("2", "SCK", "input")])
        nets = _spi_nets({"FLASH_CS": [("U1", "1", "PA4", "bidirectional"), ("U2", "1", "~{CS}", "input")],
                          "DAC_VSS": [("U4", "1", "VSS", "input"), ("U5", "1", "VSS", "input")],
                          "SSP1_SCK": [("U4", "2", "SCK", "input"), ("U5", "2", "SCK", "input")]},
                         ["U2"])
        spi = _spi([MCU, _flash("U2"), dac, adc], nets)
        self.assertEqual(spi["chip_select_count"], 1)
        self.assertNotIn("cs_conflicts", spi)

    def test_one_part_with_two_cs_pins_is_listed_once(self):
        dual = _comp("U6", "ic", "DUAL_CS_PART", "custom:DUAL",
                     [("1", "CS1", "input"), ("2", "CS2", "input")])
        nets = _spi_nets({"CS": [("U1", "1", "PA4", "bidirectional"), ("U6", "1", "CS1", "input"),
                                 ("U6", "2", "CS2", "input"), ("U2", "1", "~{CS}", "input")]}, ["U2"])
        spi = _spi([MCU, _flash("U2"), dual], nets)
        self.assertEqual([c["devices"] for c in spi["cs_conflicts"]], [["U2", "U6"]])


    def test_latch_and_load_inputs_on_a_cs_net_are_not_slaves(self):
        # 74HC595 RCLK and MAX7219 LOAD are latch inputs, not chip selects.
        sr = _comp("U6", "ic", "74HC595", "74xx:74HC595", [("1", "RCLK", "input")])
        led = _comp("U7", "ic", "MAX7219", "Driver_LED:MAX7219", [("1", "LOAD", "input")])
        nets = _spi_nets({"LATCH_CS": [("U1", "1", "PA4", "bidirectional"), ("U6", "1", "RCLK", "input"),
                                       ("U7", "1", "LOAD", "input")]}, [])
        spi = _spi([MCU, sr, led], nets)
        self.assertNotIn("cs_conflicts", spi)

    def test_select_named_pins_still_conflict_beside_a_latch(self):
        sr = _comp("U6", "ic", "74HC595", "74xx:74HC595", [("1", "RCLK", "input")])
        nets = _spi_nets({"CS0": [("U1", "1", "PA4", "bidirectional"), ("U6", "1", "RCLK", "input"),
                                  ("U2", "1", "~{CS}", "input"), ("U3", "1", "~{CS}", "input")]},
                         ["U2", "U3"])
        spi = _spi([MCU, sr, _flash("U2"), _flash("U3")], nets)
        self.assertEqual([c["devices"] for c in spi["cs_conflicts"]], [["U2", "U3"]])

    def test_soft_start_net_is_not_a_chip_select(self):
        reg1 = _comp("U6", "ic", "TPS54331", "Regulator_Switching:TPS54331", [("1", "SS/TR", "passive")])
        reg2 = _comp("U7", "ic", "AP62600", "Regulator_Switching:AP62600", [("1", "SS", "power_in")])
        nets = _spi_nets({"FLASH_CS": [("U1", "1", "PA4", "bidirectional"), ("U2", "1", "~{CS}", "input")],
                          "CS_SS": [("U6", "1", "SS/TR", "passive"), ("U7", "1", "SS", "power_in")]},
                         ["U2"])
        spi = _spi([MCU, _flash("U2"), reg1, reg2], nets)
        self.assertEqual(spi["chip_select_count"], 1)

    def test_master_select_pin_typed_output_stays_a_chip_select(self):
        ft = _comp("U6", "ic", "FT4222H", "Interface_USB:FT4222H", [("1", "SS", "output")])
        nets = _spi_nets({"CS_N": [("U6", "1", "SS", "output"), ("U2", "1", "~{CS}", "input")]}, ["U2"])
        spi = _spi([MCU, _flash("U2"), ft], nets)
        self.assertEqual(spi["chip_select_count"], 1)
        self.assertNotIn("cs_conflicts", spi)


CAN_XCVR = [("1", "TXD", "input"), ("4", "RXD", "output"), ("7", "CANH", "bidirectional"),
            ("6", "CANL", "bidirectional")]


def _can_findings(components, nets):
    ctx = _ctx(components, nets)
    can = _detect_can_buses(ctx)
    da = {"bus_analysis": {"can": can}, "differential_pairs": _detect_differential_pairs(ctx)}
    pc = analyze_protocol_compliance(components, ctx.nets, da, {}, ctx.pin_net, ctx=ctx)
    return ({e["net"]: e["termination"] for e in can},
            [f for f in pc.get("findings", []) if f["protocol"] == "can"])


class CanTerminationPerBus(unittest.TestCase):
    def test_each_bus_gets_its_own_terminator(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        x2 = _comp("U8", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CANH1": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CANL1": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CANH2": [("U8", "7", "CANH", "bidirectional")],
                "CANL2": [("U8", "6", "CANL", "bidirectional")]}
        term, findings = _can_findings([x1, x2, _res("R1", "120")], nets)
        self.assertEqual(term, {"CANH1": "120Ω (R1)", "CANL1": "120Ω (R1)",
                                "CANH2": None, "CANL2": None})
        self.assertEqual(len(findings), 2)
        by_nets = {tuple(f["nets"]): f for f in findings}
        self.assertTrue(by_nets[("CANH1", "CANL1")]["has_termination"])
        self.assertIsNone(by_nets[("CANH1", "CANL1")]["issues"])
        self.assertFalse(by_nets[("CANH2", "CANL2")]["has_termination"])
        self.assertIsNone(by_nets[("CANH2", "CANL2")]["issues"])
        self.assertEqual(by_nets[("CANH2", "CANL2")]["observations"],
                         ["No CAN termination found on this board (a bus-end node needs 120Ω)"])

    def test_single_bus_logic_side_nets_keep_the_value_and_get_no_finding(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CAN_TX": [("U1", "1", "PA4", "bidirectional"), ("U7", "1", "TXD", "input")],
                "CAN_RX": [("U1", "2", "PA5", "bidirectional"), ("U7", "4", "RXD", "output")]}
        term, findings = _can_findings([MCU, x1, _res("R1", "120")], nets)
        self.assertEqual(set(term.values()), {"120Ω (R1)"})
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["nets"], ["CAN_H", "CAN_L"])
        self.assertTrue(findings[0]["has_termination"])

    def test_lone_resistor_side_can_net_gets_no_finding(self):
        # CAN_L_RES1 has no CANH partner and is one of two CANL candidates: its bus is ambiguous.
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_H1": [("U7", "7", "CANH", "bidirectional")],
                "CAN_L1": [("U7", "6", "CANL", "bidirectional"), ("R2", "1", "~", "passive")],
                "CAN_L_RES1": [("R2", "2", "~", "passive")]}
        term, findings = _can_findings([x1, _res("R2", "120")], nets)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["nets"], ["CAN_H1", "CAN_L1"])


    def test_bus_only_as_a_diff_pair_beside_tx_rx_is_still_judged(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional")],
                "CAN_TX": [("U1", "1", "PA4", "bidirectional"), ("U7", "1", "TXD", "input")],
                "CAN_RX": [("U1", "2", "PA5", "bidirectional"), ("U7", "4", "RXD", "output")]}
        _, findings = _can_findings([MCU, x1], nets)
        self.assertEqual([(f["nets"], f["issues"], f["observations"]) for f in findings],
                         [(["CAN_P", "CAN_N"], None,
                           ["No CAN termination found on this board (a bus-end node needs 120Ω)"])])

    def test_dnp_terminator_on_a_diff_pair_is_an_unfitted_option(self):
        # A placed-but-DNP 120 ohm is the per-node option (only the bus-end nodes fit it)
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        _, findings = _can_findings([x1, dict(_res("R1", "120"), dnp=True)], nets)
        self.assertEqual(len(findings), 1)
        self.assertFalse(findings[0]["has_termination"])
        self.assertIsNone(findings[0]["issues"])
        self.assertEqual(findings[0]["observations"],
                         ["CAN termination R1 (120) is DNP (fit it on the bus-end nodes)"])

    def test_dnp_terminator_on_a_named_pair_is_an_unfitted_option(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        term, findings = _can_findings([x1, dict(_res("R1", "120"), dnp=True)], nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})
        self.assertFalse(findings[0]["has_termination"])
        self.assertIsNone(findings[0]["issues"])
        self.assertEqual(findings[0]["observations"],
                         ["CAN termination R1 (120) is DNP (fit it on the bus-end nodes)"])

    def test_dnp_terminator_observation_names_its_own_value(self):
        # A DNP 60 ohm across a CAN differential pair is not a 120 ohm terminator.
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        _, findings = _can_findings([x1, dict(_res("R1", "60"), dnp=True)], nets)
        self.assertEqual(findings[0]["observations"],
                         ["CAN termination R1 (60) is DNP (fit it on the bus-end nodes)"])

    def test_bias_resistor_across_the_pair_is_not_a_terminator(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        _, findings = _can_findings([x1, _res("R1", "100k")], nets)
        self.assertFalse(findings[0]["has_termination"])

    def test_unparsed_value_across_the_pair_is_not_a_terminator(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        comps = [x1, _res("R1", "see note")]
        _, findings = _can_findings(comps, nets)
        self.assertFalse(findings[0]["has_termination"])
        # nor is it evidence that a terminator is missing
        (f,) = _pr003(comps, nets)
        self.assertEqual(f["summary"], "CAN transceiver U7: terminator R1 has no readable value (see note)")

    def test_unannotated_resistors_are_read_by_their_own_value(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional")] + [("R?", "1", "~", "passive")] * 2,
                "CAN_N": [("U7", "6", "CANL", "bidirectional")] + [("R?", "2", "~", "passive")] * 2}
        _, findings = _can_findings([x1, _res("R?", "120"), _res("R?", "100k")], nets)
        self.assertTrue(findings[0]["has_termination"])
        pair = _detect_differential_pairs(_ctx([x1, _res("R?", "120"), _res("R?", "100k")], nets))[0]
        self.assertEqual([(t["value"], t["ohms"]) for t in pair["termination"]], [("120", 120.0)])

    def test_fitted_beside_dnp_terminator_is_present(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        for h, l in (("CAN_H", "CAN_L"), ("CAN_P", "CAN_N")):
            nets = {h: [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive"),
                        ("R2", "1", "~", "passive")],
                    l: [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive"),
                        ("R2", "2", "~", "passive")]}
            _, findings = _can_findings([x1, dict(_res("R1", "120"), dnp=True), _res("R2", "120")], nets)
            self.assertEqual(len(findings), 1, h)
            self.assertTrue(findings[0]["has_termination"], h)
            self.assertIsNone(findings[0]["issues"], h)
            self.assertEqual(findings[0]["observations"],
                             ["CAN 120\u03a9 termination present (verify remote end has matching termination)"], h)


def _cap(ref, value="100n"):
    return _comp(ref, "capacitor", value, "Device:C", [("1", "~", "passive"), ("2", "~", "passive")])


def _can_nets(extra=None, mid_pins=(("R1", "2", "~", "passive"), ("R2", "2", "~", "passive"),
                                    ("C1", "1", "~", "passive"))):
    nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
            "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R2", "1", "~", "passive")],
            "SPLIT_MID": list(mid_pins),
            "GND": [("C1", "2", "~", "passive")]}
    nets.update(extra or {})
    return nets


def _pr003(components, nets):
    ctx = _ctx(components, nets)
    return [f for f in validate_can_bus(ctx) if f["rule_id"] == "PR-003"]


class CanSplitTermination(unittest.TestCase):
    """Split termination: two 60 ohm resistors from the bus lines to a decoupled midpoint
    (NXP TJA1042 data sheet, Rev. 12, section 7.3.1 on p. 7 and Figure 4 on p. 8, which draws
    two 60 ohm resistors from CANH and CANL to the SPLIT pin of the transceiver)."""

    def _xcvr(self):
        return _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)

    def test_two_60_ohm_resistors_to_a_decoupled_midpoint_are_a_termination(self):
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60"), _cap("C1")]
        term, findings = _can_findings(comps, _can_nets())
        self.assertEqual(term, {"CAN_H": "120\u03a9 split (R1+R2)", "CAN_L": "120\u03a9 split (R1+R2)"})
        self.assertTrue(findings[0]["has_termination"])
        self.assertIsNone(findings[0]["issues"])
        self.assertEqual(_pr003(comps, _can_nets()), [])

    def test_midpoint_on_the_transceiver_split_pin_is_still_split(self):
        split = _comp("U7", "ic", "TJA1042T", "Interface_CAN_LIN:TJA1042T",
                      CAN_XCVR + [("5", "SPLIT", "output")])
        nets = _can_nets(mid_pins=(("R1", "2", "~", "passive"), ("R2", "2", "~", "passive"),
                                   ("C1", "1", "~", "passive"), ("U7", "5", "SPLIT", "output")))
        comps = [split, _res("R1", "62"), _res("R2", "62"), _cap("C1", "4.7n")]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term["CAN_H"], "124\u03a9 split (R1+R2)")
        self.assertEqual(_pr003(comps, nets), [])

    def test_60_ohm_resistors_to_ground_are_not_split(self):
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R2", "1", "~", "passive")],
                "GND": [("R1", "2", "~", "passive"), ("R2", "2", "~", "passive")]}
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60")]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})
        self.assertEqual(len(_pr003(comps, nets)), 1)

    def test_midpoint_with_a_bias_resistor_is_not_split(self):
        nets = _can_nets(mid_pins=(("R1", "2", "~", "passive"), ("R2", "2", "~", "passive"),
                                   ("R3", "1", "~", "passive")),
                         extra={"+3V3": [("R3", "2", "~", "passive")]})
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60"), _res("R3", "1k")]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})

    def test_midpoint_with_a_choke_pin_is_not_split(self):
        choke = _comp("L1", "inductor", "CMC", "Device:L_Coupled", [("1", "1", "passive")])
        nets = _can_nets(mid_pins=(("R1", "2", "~", "passive"), ("R2", "2", "~", "passive"),
                                   ("L1", "1", "1", "passive")))
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60"), choke]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})

    def test_unfitted_split_is_an_option_not_a_termination(self):
        comps = [self._xcvr(), dict(_res("R1", "60"), dnp=True), _res("R2", "60"), _cap("C1")]
        term, findings = _can_findings(comps, _can_nets())
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})
        self.assertEqual(findings[0]["observations"],
                         ["CAN termination R1 (60) is DNP (fit it on the bus-end nodes)"])
        (f,) = _pr003(comps, _can_nets())
        self.assertIn("R1 is placed but not fitted", f["description"])

    def test_reference_pin_of_another_part_on_the_midpoint_is_not_split(self):
        adc = _comp("U9", "ic", "ADS1115", "Analog_ADC:ADS1115", [("1", "REF", "input")])
        nets = _can_nets(mid_pins=(("R1", "2", "~", "passive"), ("R2", "2", "~", "passive"),
                                   ("C1", "1", "~", "passive"), ("U9", "1", "REF", "input")))
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60"), _cap("C1"), adc]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})

    def test_dnp_pair_is_reported_unfitted_not_as_termination(self):
        comps = [self._xcvr(), dict(_res("R1", "60"), dnp=True), dict(_res("R2", "60"), dnp=True),
                 _cap("C1")]
        ctx = _ctx(comps, _can_nets())
        entries = _detect_can_buses(ctx)
        self.assertTrue(all(e["termination"] is None and e["termination_dnp"] == "R1" for e in entries))

    def test_fitted_pair_wins_over_an_unfitted_pair_on_the_same_lines(self):
        nets = _can_nets(extra={"MID2": [("R3", "2", "~", "passive"), ("R4", "2", "~", "passive")],
                                "CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R3", "1", "~", "passive"),
                                          ("R1", "1", "~", "passive")],
                                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R4", "1", "~", "passive"),
                                          ("R2", "1", "~", "passive")]})
        comps = [self._xcvr(), _res("R1", "60"), _res("R2", "60"), _cap("C1"),
                 dict(_res("R3", "60"), dnp=True), dict(_res("R4", "60"), dnp=True)]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term["CAN_H"], "120\u03a9 split (R1+R2)")

    def test_fitted_120_ohm_keeps_its_value(self):
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        comps = [self._xcvr(), _res("R1", "120")]
        term, _ = _can_findings(comps, nets)
        self.assertEqual(term["CAN_H"], "120\u03a9 (R1)")
        self.assertEqual(_pr003(comps, nets), [])


class CanTransceiverList(unittest.TestCase):
    """The bus list and PR-003 read one list of CAN transceivers."""

    def _outputs(self, value):
        """(a bus entry, a PR-003 record) for a part of that number with CANH / CANL pins."""
        x = _comp("U7", "ic", value, f"custom:{value}", CAN_XCVR)
        nets = {"BUS_A": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "BUS_B": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")]}
        comps = [x, _header("J1", 2)]
        return bool(_detect_can_buses(_ctx(comps, nets))), bool(_pr003(comps, nets))

    def test_can_transceivers_are_in_both_outputs(self):
        for value in ("TCAN332", "MCP2557FD", "ISOW1044", "MCP2542FD", "TJA1051T", "TJA1145", "TJA1462",
                      "SN65HVD230", "SN65HVD251", "SN65HVD1050", "SN65HVDA1040A", "SN65HVDA541", "MAX3051", "MAX33041E", "MAX33042E", "MAX33053E", "MCP25625", "NCV7341",
                      "ADM3053", "SIT1050T", "ATA6561"):
            self.assertEqual(self._outputs(value), (True, True), value)

    def test_other_buses_are_in_neither(self):
        # LIN, FlexRay, Ethernet PHY, RS-485 and USB parts that share a stem with a CAN family
        for value in ("TJA1021", "TJA1027", "TJA1080", "TJA1103", "TJA1100HNZ", "MAX3485", "MAX3301E", "MAX305CPE",
                      "SN65HVD75", "SN65HVD10", "SN65HVD23", "SIT1021QT"):
            self.assertEqual(self._outputs(value), (False, False), value)


    def test_the_pinout_label_follows_the_list(self):
        for value, label in (("TJA1051T", "CAN transceiver"), ("SN65HVD230", "CAN transceiver"),
                             ("TCAN332", "CAN transceiver"), ("SN65HVD75", "RS-485 transceiver"),
                             ("TJA1021", ""), ("TJA1103", "")):
            self.assertEqual(classify_ic_pinout_role(f"custom:{value}", value, ""), label, value)


class CanPinsThatReachNothing(unittest.TestCase):
    def _alone(self, label_type=None, no_connect=False):
        x = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        ctx = _ctx([x], {"BUS_A": [("U7", "7", "CANH", "bidirectional")],
                         "BUS_B": [("U7", "6", "CANL", "bidirectional")]})
        for name in ("BUS_A", "BUS_B"):
            ctx.nets[name]["labels"] = [{"type": label_type, "name": name}] if label_type else []
            ctx.nets[name]["no_connect"] = no_connect
        return ctx

    def test_a_pin_whose_net_leaves_the_sheet_by_a_label_is_a_bus(self):
        for kind in ("hierarchical_label", "global_label"):
            self.assertEqual(can_pin_pair(self._alone(kind), "U7"), ("BUS_A", "BUS_B"), kind)

    def test_a_pin_alone_or_with_a_local_label_is_no_bus(self):
        self.assertIsNone(can_pin_pair(self._alone(), "U7"))
        self.assertIsNone(can_pin_pair(self._alone("label"), "U7"))

    def test_an_unconnected_transceiver_needs_no_terminator(self):
        ctx = self._alone(no_connect=True)
        self.assertIsNone(can_pin_pair(ctx, "U7"))
        self.assertEqual(validate_can_bus(ctx), [])

    def test_a_line_that_reaches_nothing_needs_no_terminator(self):
        self.assertEqual(validate_can_bus(self._alone()), [])
        self.assertEqual(validate_can_bus(self._alone("label")), [])
        self.assertEqual(len(validate_can_bus(self._alone("global_label"))), 1)

    def test_both_bus_pins_on_one_net_get_no_record(self):
        x = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"BUS": [("U7", "7", "CANH", "bidirectional"), ("U7", "6", "CANL", "bidirectional")]}
        self.assertEqual(_pr003([x], nets), [])


def _header(ref, pins, ctype="connector", value="Conn"):
    return _comp(ref, ctype, value, "Connector:" + value, [(str(n), str(n), "passive") for n in range(1, pins + 1)])


def _p(ref, pin):
    return (ref, pin, "", "passive")


class CanOtherTermination(unittest.TestCase):
    """A terminator that is not one resistor or a plain split pair across the transceiver's lines."""

    def _run(self, parts, nets):
        """Findings with *nets* added to a transceiver's CAN_H and CAN_L."""
        x = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        full = dict(nets)
        full["CAN_H"] = [("U7", "7", "CANH", "bidirectional")] + nets.get("CAN_H", [])
        full["CAN_L"] = [("U7", "6", "CANL", "bidirectional")] + nets.get("CAN_L", [])
        for line in ("CAN_H", "CAN_L"):  # to the bus
            full[line].append(_p("J9", line))
        return _pr003([x, _comp("J9", "connector", "Bus", "Connector:Bus",
                                [("CAN_H", "", "passive"), ("CAN_L", "", "passive")]
                                + [(str(n), "", "passive") for n in range(8)])] + parts, full)

    def _switched(self, parts, nets, resistors, closed):
        (f,) = self._run(parts, nets)
        self.assertEqual(f["summary"],
                         f"CAN transceiver U7: terminator {resistors} is in circuit only when {closed} closed")
        self.assertEqual((f["severity"], f["nets"], f["components"]), ("info", ["CAN_H", "CAN_L"], ["U7"]))
        self.assertNotIn("fix_params", f)
        return f

    def _none(self, parts, nets):
        (f,) = self._run(parts, nets)
        self.assertEqual(f["summary"], "CAN transceiver U7: no termination found on this board")

    def test_resistor_behind_a_jumper_switch_or_header(self):
        nets = {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("S1", "1")], "CAN_L": [_p("S1", "2")]}
        for kind in ("jumper", "switch", "connector"):
            f = self._switched([_res("R1", "120"), _header("S1", 2, kind)], nets, "R1", "S1 is")
            self.assertEqual(f["recommendation"],
                             "Close S1 if this node is at a bus end, and leave it open otherwise.")

    def test_split_pair_with_a_jumper_in_the_middle(self):
        self._switched([_res("R1", "60"), _res("R2", "60"), _header("JP1", 2, "jumper")],
                       {"CAN_H": [_p("R1", "1")], "A": [_p("R1", "2"), _p("JP1", "1")],
                        "B": [_p("JP1", "2"), _p("R2", "1")], "CAN_L": [_p("R2", "2")]}, "R1 + R2", "JP1 is")

    def test_split_pair_with_a_jumper_on_each_line(self):
        f = self._switched([_res("R1", "60"), _res("R2", "60"), _cap("C1"), _header("JP1", 2, "jumper"),
                            _header("JP2", 2, "jumper")],
                           {"CAN_H": [_p("JP1", "1")], "A": [_p("JP1", "2"), _p("R1", "1")],
                            "MID": [_p("R1", "2"), _p("R2", "2"), _p("C1", "1")], "GND": [_p("C1", "2")],
                            "B": [_p("R2", "1"), _p("JP2", "2")], "CAN_L": [_p("JP2", "1")]},
                           "R1 + R2", "JP1 and JP2 are")
        self.assertEqual(f["recommendation"],
                         "Close JP1 and JP2 if this node is at a bus end, and leave them open otherwise.")

    def test_both_sides_through_one_two_pole_switch(self):
        self._switched([_res("R1", "60"), _res("R2", "60"), _header("SW1", 8, "switch")],
                       {"CAN_H": [_p("SW1", "1")], "A": [_p("SW1", "8"), _p("R1", "1")],
                        "MID": [_p("R1", "2"), _p("R2", "2")],
                        "B": [_p("R2", "1"), _p("SW1", "7")], "CAN_L": [_p("SW1", "2")]}, "R1 + R2", "SW1 is")

    def test_parallel_resistors_behind_a_jumper(self):
        self._switched([_res("R1", "240"), _res("R2", "240"), _header("JP1", 2, "jumper")],
                       {"CAN_H": [_p("JP1", "1")], "A": [_p("JP1", "2"), _p("R1", "1"), _p("R2", "1")],
                        "CAN_L": [_p("R1", "2"), _p("R2", "2")]}, "R1 + R2", "JP1 is")

    def test_split_pair_with_a_jumper_on_its_midpoint_is_always_in(self):
        self.assertEqual(self._run(
            [_res("R1", "60"), _res("R2", "60"), _header("JP1", 2, "jumper")],
            {"CAN_H": [_p("R1", "1")], "MID": [_p("R1", "2"), _p("R2", "2"), _p("JP1", "1")],
             "VREF_OUT": [_p("JP1", "2")], "CAN_L": [_p("R2", "1")]}), [])

    def _choke(self, far, parts):
        choke = _header("L1", 4, "inductor")
        nets = {"CAN_H": [_p("L1", "1")], "CAN_L": [_p("L1", "4")], "CON_H": [_p("L1", "2"), _p("J1", "1")],
                "CON_L": [_p("L1", "3"), _p("J1", "2")]}
        for net, pins in far.items():
            nets[net] = nets.get(net, []) + pins
        return [choke, _header("J1", 10)] + parts, nets

    def test_terminator_beyond_a_common_mode_choke_is_one(self):
        for value in ("120", "60"):  # 60 ohms: both ends of the bus on one board
            self.assertEqual(self._run(*self._choke({"CON_H": [_p("R1", "1")], "CON_L": [_p("R1", "2")]},
                                                    [_res("R1", value)])), [], value)

    def test_split_pair_beyond_a_choke_is_a_terminator(self):
        self.assertEqual(self._run(*self._choke(
            {"CON_H": [_p("R1", "1")], "MID": [_p("R1", "2"), _p("R2", "2"), _p("C1", "1")],
             "GND": [_p("C1", "2")], "CON_L": [_p("R2", "1")]},
            [_res("R1", "60"), _res("R2", "60"), _cap("C1")])), [])

    def test_jumpered_terminator_beyond_a_choke_is_switched(self):
        self._switched(*self._choke({"CON_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1")],
                                     "CON_L": [_p("JP1", "2")]},
                                    [_res("R1", "120"), _header("JP1", 2, "jumper")]), "R1", "JP1 is")

    def test_choke_with_no_terminator_beyond_it(self):
        self._none(*self._choke({}, []))

    def test_resistor_to_a_bus_connector_is_no_terminator(self):
        self._none([_res("R1", "120"), _header("J1", 10)],
                   {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("J1", "5")], "CAN_L": [_p("J1", "6")]})

    def test_jumper_that_does_not_reach_the_other_line(self):
        self._none([_res("R1", "120"), _header("JP1", 2, "jumper")],
                   {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1")], "GND": [_p("JP1", "2")]})
        self._none([_res("R1", "120"), _header("JP1", 2, "jumper")],
                   {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1")], "SENSE": [_p("JP1", "2")]})

    def test_net_with_another_signal_is_not_followed(self):
        self._none([MCU, _res("R1", "120"), _header("JP1", 2, "jumper")],
                   {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1"), _p("U1", "1")],
                    "CAN_L": [_p("JP1", "2")]})

    def test_resistors_to_ground_through_jumpers_are_no_terminator(self):
        self._none([_res("R1", "60"), _res("R2", "60"), _header("JP1", 2, "jumper")],
                   {"CAN_H": [_p("R1", "1")], "GND": [_p("R1", "2"), _p("JP1", "1")],
                    "T": [_p("JP1", "2"), _p("R2", "1")], "CAN_L": [_p("R2", "2")]})

    def test_values_that_do_not_terminate(self):
        for value in ("0", "47", "10k", "DNF"):
            self._none([_res("R1", value), _header("JP1", 2, "jumper")],
                       {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1")], "CAN_L": [_p("JP1", "2")]})
        for value in ("0R", "10k"):
            self._none([_res("R1", value)], {"CAN_H": [_p("R1", "1")], "CAN_L": [_p("R1", "2")]})

    def _unreadable(self, parts, nets, terminator, check):
        (f,) = self._run(parts, nets)
        self.assertEqual(f["summary"], f"CAN transceiver U7: terminator {terminator}")
        self.assertEqual(f["recommendation"], check)
        self.assertEqual((f["severity"], f["confidence"], f["nets"], f["components"]),
                         ("info", "deterministic", ["CAN_H", "CAN_L"], ["U7"]))
        self.assertNotIn("fix_params", f)

    def test_unreadable_resistor_in_a_terminators_place_is_named(self):
        odd = "0603WAF604JT5E"
        both = "Check that R1 and R2 make 120R between CANH and CANL."
        split = {"CAN_H": [_p("R1", "1")], "MID": [_p("R1", "2"), _p("R2", "2"), _p("C1", "1")],
                 "GND": [_p("C1", "2")], "CAN_L": [_p("R2", "1")]}
        across = {"CAN_H": [_p("R1", "1")], "CAN_L": [_p("R1", "2")]}
        self._unreadable([_res("R1", "R_1206_120")], across, "R1 has no readable value (R_1206_120)",
                         "Check that R1 is 120R.")
        self._unreadable([_res("R1", "")], across, "R1 has no readable value", "Check that R1 is 120R.")
        self._unreadable([_res("R1", odd), _res("R2", odd), _cap("C1")], split,
                         f"R1 + R2 have no readable value ({odd})", both)
        # one leg can be read
        self._unreadable([_res("R1", odd), _res("R2", "60.4"), _cap("C1")], split,
                         f"R1 has no readable value ({odd})", both)
        # 0 ohm links in the lines are no part of the terminator
        linked = {"CAN_H": [_p("R3", "1")], "A": [_p("R3", "2"), _p("R1", "1")], "MID": split["MID"],
                  "GND": split["GND"], "B": [_p("R2", "1"), _p("R4", "1")], "CAN_L": [_p("R4", "2")]}
        self._unreadable([_res("R1", odd), _res("R2", odd), _cap("C1"), _res("R3", "0R"), _res("R4", "0R")],
                         linked, f"R1 + R2 have no readable value ({odd})", both)

    def test_unreadable_resistor_elsewhere_does_not_hide_the_record(self):
        odd = "0603WAF604JT5E"
        for parts, mid in (([], []), ([_header("J1", 2)], [_p("J1", "1")]), ([_res("R3", "10k")], [_p("R3", "1")]),
                           ([MCU], [_p("U1", "1")])):
            nets = {"CAN_H": [_p("R1", "1")], "MID": [_p("R1", "2"), _p("R2", "2")] + mid, "CAN_L": [_p("R2", "1")]}
            if not mid:  # the other leg says that it is no terminator
                self._none([_res("R1", odd), _res("R2", "10k")], nets)
            else:
                self._none([_res("R1", odd), _res("R2", odd)] + parts, nets)
        self._none([_res("R1", odd)], {"CAN_H": [_p("R1", "1")], "GND": [_p("R1", "2")]})
        self._none([dict(_res("R1", odd), dnp=True)], {"CAN_H": [_p("R1", "1")], "CAN_L": [_p("R1", "2")]})

    def test_midpoint_on_the_reference_pin_may_be_named_like_a_rail(self):
        x = _comp("U7", "ic", "SN65HVD230", "Interface_CAN_LIN:SN65HVD230", CAN_XCVR + [("5", "VREF", "output")])
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), _p("R1", "1")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), _p("R2", "1")]}
        ref = ("U7", "5", "VREF", "output")
        for name, pins, credited in (("2Vref", [ref], True), ("+3V3", [], False),
                                     ("+3V3", [ref, _p("U1", "1")], False)):
            for value in ("60", "0603WAF604JT5E"):
                got = _pr003([x, MCU, _res("R1", value), _res("R2", value)],
                             {**nets, name: [_p("R1", "2"), _p("R2", "2")] + pins})
                self.assertEqual(any("no termination" in f["summary"] for f in got), not credited, (name, value))
                self.assertEqual(len(got), 0 if credited and value == "60" else 1, (name, value))

    def test_terminator_behind_0_ohm_links_is_one(self):
        self.assertEqual(self._run([_res("R1", "120"), _res("R3", "0R")],
                                   {"CAN_H": [_p("R3", "1")], "A": [_p("R3", "2"), _p("R1", "1")],
                                    "CAN_L": [_p("R1", "2")]}), [])

    def test_series_resistors_to_a_small_bus_connector_are_no_terminator(self):
        for value in ("33", "47"):
            for pins in (2, 4):
                self._none([_res("R1", value), _res("R2", value), _header("J1", pins)],
                           {"CAN_H": [_p("R1", "1")], "A": [_p("R1", "2"), _p("J1", "1")],
                            "B": [_p("R2", "2"), _p("J1", "2")], "CAN_L": [_p("R2", "1")]})

    def test_a_choke_of_another_pair_leads_nowhere(self):
        self._none([_header("L1", 4, "inductor"), _res("R1", "120")],
                   {"CAN_H": [_p("L1", "1")], "SIG": [_p("L1", "4")], "CON_H": [_p("L1", "2"), _p("R1", "1")],
                    "CON_L": [_p("L1", "3"), _p("R1", "2")]})

    def test_a_large_switch_is_searched_once(self):
        """40 pins, 38 of them free: every order of the free pins would be a way of its own."""
        nets = {f"N{i}": [_p("SW1", str(i))] for i in range(3, 41)}
        nets.update(CAN_H=[_p("SW1", "1")], CAN_L=[_p("SW1", "2")])
        entered = []

        class Nets(dict):
            def get(self, key, default=None):
                entered.append(key)
                return super().get(key, default)

        x = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets["CAN_H"].append(("U7", "7", "CANH", "bidirectional"))
        nets["CAN_L"].append(("U7", "6", "CANL", "bidirectional"))
        ctx = _ctx([x, _header("SW1", 40, "switch")], nets)
        ctx.nets = Nets(ctx.nets)
        self.assertIsNone(can_other_termination(ctx, "CAN_H", "CAN_L"))
        self.assertLess(len(entered), 2000)

    def test_unfitted_resistor_behind_a_jumper_is_no_terminator(self):
        self._none([dict(_res("R1", "120"), dnp=True), _header("JP1", 2, "jumper")],
                   {"CAN_H": [_p("R1", "1")], "T": [_p("R1", "2"), _p("JP1", "1")], "CAN_L": [_p("JP1", "2")]})


class CanNumberedLineNames(unittest.TestCase):
    def test_numbered_names_are_bus_lines(self):
        for name, side in (("CAN1_H", "H"), ("CAN1_L", "L"), ("CAN1H", "H"), ("CAN_2_L", "L"),
                           ("MCU1_CAN2_H+", "H"), ("MCAN0_L-", "L"), ("CANH", "H"), ("CAN_H", "H"),
                           ("CAN_HIGH", "H"), ("CANL", "L")):
            self.assertTrue(can_line(name, side), name)
            self.assertFalse(can_line(name, "L" if side == "H" else "H"), name)

    def test_other_can_signals_are_not_bus_lines(self):
        for name in ("CAN1_HS", "CAN0_LED", "CAN2_LOAD", "CAN_TX", "CAN1_TX"):
            self.assertFalse(can_line(name, "H"), name)
            self.assertFalse(can_line(name, "L"), name)

    def test_names_that_only_end_in_a_can_word_are_not_bus_lines(self):
        for name in ("SCAN1_H", "JTAG_SCAN3_L", "ISCAN2_H", "TCAN1_L"):
            self.assertFalse(can_line(name, "H") or can_line(name, "L"), name)

    def test_fdcan_peripheral_names_are_bus_lines(self):
        self.assertTrue(can_line("FDCAN1_H", "H"))
        self.assertTrue(can_line("FDCAN1_L", "L"))
        self.assertFalse(can_line("SCAN1_H", "H"))

    def test_high_and_low_words_after_a_bus_number_are_bus_lines(self):
        self.assertTrue(can_line("CAN1_HIGH", "H"))
        self.assertTrue(can_line("CAN1_LOW", "L"))
        self.assertFalse(can_line("CAN1_HIGH", "L"))

    def test_polarity_suffixed_numbered_buses_are_paired(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        x2 = _comp("U8", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN1_H+": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN1_L-": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CAN2_H+": [("U8", "7", "CANH", "bidirectional")],
                "CAN2_L-": [("U8", "6", "CANL", "bidirectional")]}
        term, findings = _can_findings([x1, x2, _res("R1", "120")], nets)
        self.assertEqual(term["CAN1_H+"], "120Ω (R1)")
        self.assertEqual(term["CAN1_L-"], "120Ω (R1)")
        self.assertIsNone(term["CAN2_H+"])
        self.assertEqual(sorted(tuple(f["nets"]) for f in findings),
                         [("CAN1_H+", "CAN1_L-"), ("CAN2_H+", "CAN2_L-")])

    def test_unnumbered_polarity_and_word_forms_pair_beside_numbered_ones(self):
        self.assertEqual(can_bus_pairs(["CAN_H+", "CAN2_H+"], ["CAN_L-", "CAN2_L-"]),
                         [("CAN_H+", "CAN_L-"), ("CAN2_H+", "CAN2_L-")])
        self.assertEqual(can_bus_pairs(["CAN_HIGH_1", "CAN_HIGH_2"], ["CAN_LOW_1", "CAN_LOW_2"]),
                         [("CAN_HIGH_1", "CAN_LOW_1"), ("CAN_HIGH_2", "CAN_LOW_2")])
        self.assertEqual(can_bus_pairs(["CANHIGH", "CAN2_H"], ["CANLOW", "CAN2_L"]),
                         [("CANHIGH", "CANLOW"), ("CAN2_H", "CAN2_L")])

    def test_unnumbered_polarity_bus_beside_a_numbered_one_is_judged(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        x2 = _comp("U8", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN_H+": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L-": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CAN2_H+": [("U8", "7", "CANH", "bidirectional")],
                "CAN2_L-": [("U8", "6", "CANL", "bidirectional")]}
        term, findings = _can_findings([x1, x2, _res("R1", "120")], nets)
        self.assertEqual(term, {"CAN_H+": "120Ω (R1)", "CAN_L-": "120Ω (R1)",
                                "CAN2_H+": None, "CAN2_L-": None})
        self.assertEqual(sorted((tuple(f["nets"]), f["has_termination"]) for f in findings),
                         [(("CAN2_H+", "CAN2_L-"), False), (("CAN_H+", "CAN_L-"), True)])

    def test_numbered_pair_is_one_bus_with_its_terminator(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN1_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN1_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CAN0_LED": [("U1", "1", "PA4", "bidirectional")]}
        term, findings = _can_findings([MCU, x1, _res("R1", "120")], nets)
        self.assertEqual(term["CAN1_H"], "120Ω (R1)")
        self.assertEqual(term["CAN1_L"], "120Ω (R1)")
        self.assertNotIn("CAN0_LED", term)
        self.assertEqual([f["nets"] for f in findings], [["CAN1_H", "CAN1_L"]])

    def test_two_numbered_buses_are_paired_by_number(self):
        x1 = _comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        x2 = _comp("U8", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
        nets = {"CAN1_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN1_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CAN2_H": [("U8", "7", "CANH", "bidirectional")],
                "CAN2_L": [("U8", "6", "CANL", "bidirectional")]}
        term, findings = _can_findings([x1, x2, _res("R1", "120")], nets)
        self.assertEqual(term, {"CAN1_H": "120Ω (R1)", "CAN1_L": "120Ω (R1)",
                                "CAN2_H": None, "CAN2_L": None})
        self.assertEqual(sorted(tuple(f["nets"]) for f in findings),
                         [("CAN1_H", "CAN1_L"), ("CAN2_H", "CAN2_L")])


class CanTransceiverOnUnnamedNets(unittest.TestCase):
    def _xcvr(self, ref="U7"):
        return _comp(ref, "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)

    def _nets(self, extra=()):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        nets.update(dict(extra))
        return nets

    def test_terminator_between_the_transceiver_pin_nets_is_read(self):
        term, findings = _can_findings([self._xcvr(), _res("R1", "120")], self._nets())
        self.assertEqual(term, {"CAN": "120Ω (R1)"})
        self.assertEqual([(f["nets"], f["has_termination"], f["issues"]) for f in findings],
                         [(["Net-(U7-Pad7)", "Net-(U7-Pad6)"], True, None)])

    def test_split_termination_on_the_pin_nets_is_read(self):
        nets = self._nets({"MID": [("R2", "2", "~", "passive"), ("R3", "2", "~", "passive"),
                                   ("C1", "1", "~", "passive")],
                           "GND": [("C1", "2", "~", "passive")]})
        nets["Net-(U7-Pad7)"] = [("U7", "7", "CANH", "bidirectional"), ("R2", "1", "~", "passive")]
        nets["Net-(U7-Pad6)"] = [("U7", "6", "CANL", "bidirectional"), ("R3", "1", "~", "passive")]
        comps = [self._xcvr(), _res("R2", "60"), _res("R3", "60"), _cap("C1")]
        term, findings = _can_findings(comps, nets)
        self.assertEqual(term, {"CAN": "120Ω split (R2+R3)"})
        self.assertTrue(findings[0]["has_termination"])

    def test_unterminated_transceiver_names_its_own_pin_nets(self):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")]}
        term, findings = _can_findings([self._xcvr()], nets)
        self.assertEqual(term, {"CAN": None})
        self.assertEqual([f["nets"] for f in findings], [["Net-(U7-Pad7)", "Net-(U7-Pad6)"]])
        self.assertFalse(findings[0]["has_termination"])

    def test_two_transceivers_on_one_pair_share_one_bus(self):
        nets = self._nets({"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"),
                                             ("U8", "7", "CANH", "bidirectional"),
                                             ("R1", "1", "~", "passive")],
                           "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"),
                                             ("U8", "6", "CANL", "bidirectional"),
                                             ("R1", "2", "~", "passive")]})
        term, findings = _can_findings([self._xcvr(), self._xcvr("U8"), _res("R1", "120")], nets)
        self.assertEqual(term, {"CAN": "120Ω (R1)"})
        self.assertEqual(len(findings), 1)

    def test_two_transceivers_on_two_pairs_are_two_buses(self):
        nets = self._nets({"Net-(U8-Pad7)": [("U8", "7", "CANH", "bidirectional"), ("J2", "1", "1", "passive")],
                           "Net-(U8-Pad6)": [("U8", "6", "CANL", "bidirectional"), ("J2", "2", "2", "passive")]})
        _, findings = _can_findings([self._xcvr(), self._xcvr("U8"), _res("R1", "120")], nets)
        by_nets = {tuple(f["nets"]): f["has_termination"] for f in findings}
        self.assertEqual(by_nets, {("Net-(U7-Pad7)", "Net-(U7-Pad6)"): True,
                                   ("Net-(U8-Pad7)", "Net-(U8-Pad6)"): False})

    def test_each_transceiver_on_its_own_terminated_pair_is_judged(self):
        # the pin nets are a differential pair named by polarity only, with a terminator each
        nets = {"CANA+": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CANA-": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("R2", "2", "~", "passive")]}
        comps = [self._xcvr(), self._xcvr("U8"), _res("R1", "120"), _res("R2", "120")]
        for order in (comps, comps[::-1]):
            _, findings = _can_findings(order, nets)
            self.assertEqual(sorted((tuple(f["nets"]), f["has_termination"]) for f in findings),
                             [(("CANA+", "CANA-"), True), (("CANB+", "CANB-"), True)])

    def test_unterminated_transceiver_is_not_credited_by_another_pair(self):
        nets = {"CANA+": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "CANA-": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("R2", "2", "~", "passive")]}
        _, findings = _can_findings([self._xcvr(), self._xcvr("U8"), _res("R2", "120")], nets)
        self.assertEqual(sorted((tuple(f["nets"]), f["has_termination"]) for f in findings),
                         [(("CANA+", "CANA-"), False), (("CANB+", "CANB-"), True)])

    def test_a_controller_without_bus_pins_is_not_a_second_bus(self):
        ctl = _comp("U2", "ic", "MCP2515-I/SO", "Interface_CAN_LIN:MCP2515-xSO",
                    [("1", "TXCAN", "output"), ("2", "RXCAN", "input")])
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")],
                "CTL_TXD": [("U2", "1", "TXCAN", "output"), ("U7", "1", "TXD", "input")]}
        for comps in ([ctl, self._xcvr()], [self._xcvr(), ctl]):
            _, findings = _can_findings(comps, nets)
            self.assertEqual([f["nets"] for f in findings], [["Net-(U7-Pad7)", "Net-(U7-Pad6)"]])

    def test_transceiver_bus_pins_that_go_nowhere_are_no_bus(self):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional")]}
        ctx = _ctx([self._xcvr()], nets)
        ctx.nets["Net-(U7-Pad7)"]["no_connect"] = True
        ctx.nets["Net-(U7-Pad6)"]["no_connect"] = True
        can = _detect_can_buses(ctx)
        self.assertEqual([(e["net"], e["termination"]) for e in can], [("CAN", None)])
        pc = analyze_protocol_compliance([self._xcvr()], ctx.nets,
                                         {"bus_analysis": {"can": can}, "differential_pairs": []},
                                         {}, ctx.pin_net, ctx=ctx)
        self.assertNotIn("Net-(U7-Pad7)", str(pc))

    def test_numbered_line_names_on_one_series_part_do_not_hide_the_real_pair(self):
        # an unfitted transceiver's series resistors end on labels named as numbered bus lines; the
        # fitted transceiver's pair carries the board's unfitted terminator
        nets = {"CAN_2_H": [("R8", "1", "~", "passive")],
                "CAN_2_L": [("R9", "1", "~", "passive")],
                "Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("R8", "2", "~", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("R9", "2", "~", "passive")],
                "BUS_A_CAN_P": [("U8", "7", "CANH", "bidirectional"), ("R10", "1", "~", "passive"),
                                ("J1", "1", "1", "passive")],
                "BUS_A_CAN_N": [("U8", "6", "CANL", "bidirectional"), ("R10", "2", "~", "passive"),
                                ("J1", "2", "2", "passive")]}
        comps = [dict(self._xcvr(), dnp=True), self._xcvr("U8"), dict(_res("R8", "10"), dnp=True),
                 dict(_res("R9", "10"), dnp=True), dict(_res("R10", "120"), dnp=True)]
        term, findings = _can_findings(comps, nets)
        self.assertNotIn("CAN_2_H", term)
        self.assertNotIn("CAN_2_L", term)
        self.assertEqual([(f["nets"], f["observations"]) for f in findings],
                         [(["BUS_A_CAN_P", "BUS_A_CAN_N"],
                           ["CAN termination R10 (120) is DNP (fit it on the bus-end nodes)"])])

    def test_an_unnumbered_bus_line_name_on_one_connector_pin_keeps_its_bus(self):
        nets = {"CAN_H": [("J1", "1", "1", "passive")], "CAN_L": [("J1", "2", "2", "passive")]}
        term, findings = _can_findings([_comp("J1", "connector", "Conn_01x02", "Connector:Conn_01x02",
                                              [("1", "1", "passive"), ("2", "2", "passive")])], nets)
        self.assertEqual(term, {"CAN_H": None, "CAN_L": None})
        self.assertEqual([f["nets"] for f in findings], [["CAN_H", "CAN_L"]])

    def test_a_bus_line_name_on_a_device_pin_alone_is_a_bus(self):
        # a sub-sheet read alone: the label leaves the sheet, the transceiver pin is the only pin
        nets = {"CAN1_H": [("U7", "7", "CANH", "bidirectional")],
                "CAN1_L": [("U7", "6", "CANL", "bidirectional")]}
        term, findings = _can_findings([self._xcvr()], nets)
        self.assertEqual(term, {"CAN1_H": None, "CAN1_L": None})
        self.assertEqual([f["nets"] for f in findings], [["CAN1_H", "CAN1_L"]])

    def test_a_named_bus_line_keeps_the_bus_by_name(self):
        # a choke between the transceiver and the connector: the pin nets are not a second bus
        nets = self._nets({"CAN_H": [("J1", "1", "1", "passive"), ("L1", "1", "~", "passive")],
                           "CAN_L": [("J1", "2", "2", "passive"), ("L1", "2", "~", "passive")]})
        term, findings = _can_findings([self._xcvr(), _res("R1", "120")], nets)
        self.assertNotIn("CAN", term)
        self.assertEqual([f["nets"] for f in findings], [["CAN_H", "CAN_L"]])


class CanNoTerminatorOnBoard(unittest.TestCase):
    def test_transceiver_without_a_terminator_gets_an_info_note(self):
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), _p("J1", "1")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), _p("J1", "2")]}
        comps = [_comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR), _header("J1", 2)]
        (f,) = _pr003(comps, nets)
        self.assertEqual(f["severity"], "info")
        self.assertEqual(f["summary"], "CAN transceiver U7: no termination found on this board")

    def test_dnp_120_ohm_is_named_and_not_counted_as_fitted(self):
        nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive")],
                "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")]}
        comps = [_comp("U7", "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR),
                 dict(_res("R1", "120"), dnp=True)]
        (f,) = _pr003(comps, nets)
        self.assertEqual(f["severity"], "info")
        self.assertIn("R1 is placed but not fitted", f["description"])


def _i2c_line(pullup_ohms, n_devices):
    devs = [_comp(f"U{i}", "ic", "TMP102", "Sensor_Temperature:TMP102",
                  [("1", "SDA", "bidirectional"), ("2", "V+", "power_in")]) for i in range(1, n_devices + 1)]
    nets = {"BUS_DATA": [(d["reference"], "1", "SDA", "bidirectional") for d in devs]
            + [("R1", "1", "~", "passive")],
            "+3V3": [("R1", "2", "~", "passive")] + [(d["reference"], "2", "V+", "power_in") for d in devs]}
    lines = _detect_i2c_buses(_ctx(devs + [_res("R1", pullup_ohms)], nets))
    return next(e for e in lines if e["net"] == "BUS_DATA")


def _x(ref="U7", dnp=False):
    c = _comp(ref, "ic", "MCP2562", "Interface_CAN_LIN:MCP2562", CAN_XCVR)
    return dict(c, dnp=True) if dnp else c


def _choke(ref="L1", dnp=False):
    c = _comp(ref, "inductor", "ACT45B-510-2P", "Device:L_CoupledCommonModeChoke",
              [("1", "1", "passive"), ("2", "2", "passive"), ("3", "3", "passive"), ("4", "4", "passive")])
    return dict(c, dnp=True) if dnp else c


def _conn(ref="J1", n=2):
    return _comp(ref, "connector", "Conn", "Connector:Conn_01x%02d" % n,
                 [(str(i), str(i), "passive") for i in range(1, n + 1)])


def _res_of(findings):
    return sorted((tuple(f["nets"]), f["has_termination"], tuple(f["observations"] or ())) for f in findings)


class ChokeSplit(unittest.TestCase):
    def _nets(self, term_side="bus"):
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("L1", "1", "1", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("L1", "4", "4", "passive")],
                "CAN_BUS_P": [("L1", "2", "2", "passive"), ("J1", "1", "1", "passive")],
                "CAN_BUS_N": [("L1", "3", "3", "passive"), ("J1", "2", "2", "passive")]}
        side = ("CAN_BUS_P", "CAN_BUS_N") if term_side == "bus" else ("CAN_P", "CAN_N")
        nets[side[0]].append(("R1", "1", "~", "passive"))
        nets[side[1]].append(("R1", "2", "~", "passive"))
        return nets

    def test_connector_side_terminator_is_credited_through_the_choke(self):
        _, f = _can_findings([_x(), _choke(), _conn(), _res("R1", "120")], self._nets())
        self.assertEqual([(tuple(x["nets"]), x["has_termination"]) for x in f], [(("CAN_BUS_P", "CAN_BUS_N"), True)])

    def test_chip_side_terminator_stays_on_the_own_pair(self):
        _, f = _can_findings([_x(), _choke(), _conn(), _res("R1", "120")], self._nets("chip"))
        self.assertEqual([(tuple(x["nets"]), x["has_termination"]) for x in f], [(("CAN_P", "CAN_N"), True)])

    def test_unfitted_choke_reaches_nothing(self):
        _, f = _can_findings([_x(), _choke(dnp=True), _conn(), _res("R1", "120")], self._nets())
        self.assertEqual([(tuple(x["nets"]), x["has_termination"]) for x in f], [(("CAN_P", "CAN_N"), False)])

    def test_series_resistor_then_choke_is_reached(self):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("R5", "1", "~", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("R6", "1", "~", "passive")],
                "CAN_P": [("R5", "2", "~", "passive"), ("L1", "1", "1", "passive")],
                "CAN_N": [("R6", "2", "~", "passive"), ("L1", "4", "4", "passive")],
                "CAN_BUS_P": [("L1", "2", "2", "passive"), ("J1", "1", "1", "passive"), ("R1", "1", "~", "passive")],
                "CAN_BUS_N": [("L1", "3", "3", "passive"), ("J1", "2", "2", "passive"), ("R1", "2", "~", "passive")]}
        comps = [_x(), _res("R5", "0"), _res("R6", "0"), _choke(), _conn(), _res("R1", "120")]
        _, f = _can_findings(comps, nets)
        self.assertEqual([(tuple(x["nets"]), x["has_termination"]) for x in f], [(("CAN_BUS_P", "CAN_BUS_N"), True)])

    def test_jumper_between_two_buses_credits_nothing(self):
        nets = {"CANA+": [("U7", "7", "CANH", "bidirectional"), ("JP1", "1", "1", "passive")],
                "CANA-": [("U7", "6", "CANL", "bidirectional"), ("JP2", "1", "1", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("JP1", "2", "2", "passive"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("JP2", "2", "2", "passive"), ("R2", "2", "~", "passive")]}
        jp = [_comp(r, "jumper", "SolderJumper_2_Open", "Jumper:SolderJumper_2_Open",
                    [("1", "1", "passive"), ("2", "2", "passive")]) for r in ("JP1", "JP2")]
        _, f = _can_findings([_x(), _x("U8"), _res("R2", "120")] + jp, nets)
        self.assertEqual([(n, t) for n, t, _ in _res_of(f)], [(("CANA+", "CANA-"), False), (("CANB+", "CANB-"), True)])

    def test_series_resistor_of_unknown_value_reaches_nothing(self):
        nets = {"CAN_P": [("U7", "7", "CANH", "bidirectional"), ("R5", "1", "~", "passive")],
                "CAN_N": [("U7", "6", "CANL", "bidirectional"), ("R6", "1", "~", "passive")],
                "CAN_BUS_P": [("R5", "2", "~", "passive"), ("J1", "1", "1", "passive"), ("R1", "1", "~", "passive")],
                "CAN_BUS_N": [("R6", "2", "~", "passive"), ("J1", "2", "2", "passive"), ("R1", "2", "~", "passive")]}
        comps = [_x(), _res("R5", "RC0603FR-07"), _res("R6", "RC0603FR-07"), _conn(), _res("R1", "120")]
        _, f = _can_findings(comps, nets)
        self.assertEqual([(tuple(x["nets"]), x["has_termination"]) for x in f], [(("CAN_P", "CAN_N"), False)])


class SecondTransceiver(unittest.TestCase):
    def test_unnamed_unterminated_bus_is_judged_beside_a_named_terminated_one(self):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("R2", "2", "~", "passive")]}
        comps = [_x(), _x("U8"), _conn(), _res("R2", "120")]
        for order in (comps, comps[::-1]):
            _, f = _can_findings(order, nets)
            self.assertEqual([(n, t) for n, t, _ in _res_of(f)],
                             [(("CANB+", "CANB-"), True), (("Net-(U7-Pad7)", "Net-(U7-Pad6)"), False)])

    def test_one_connector_carrying_two_buses_does_not_join_them(self):
        nets = {"CANA+": [("U7", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "CANA-": [("U7", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("J1", "3", "3", "passive"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("J1", "4", "4", "passive"), ("R2", "2", "~", "passive")]}
        _, f = _can_findings([_x(), _x("U8"), _conn(n=4), _res("R2", "120")], nets)
        self.assertEqual([(n, t) for n, t, _ in _res_of(f)], [(("CANA+", "CANA-"), False), (("CANB+", "CANB-"), True)])

    def test_dnp_terminator_on_the_unnamed_pair_is_reported(self):
        nets = {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive"), ("J1", "1", "1", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive"), ("J1", "2", "2", "passive")],
                "CANB+": [("U8", "7", "CANH", "bidirectional"), ("R2", "1", "~", "passive")],
                "CANB-": [("U8", "6", "CANL", "bidirectional"), ("R2", "2", "~", "passive")]}
        comps = [_x(), _x("U8"), _conn(), dict(_res("R1", "120"), dnp=True), _res("R2", "120")]
        _, f = _can_findings(comps, nets)
        self.assertEqual(_res_of(f), [
            (("CANB+", "CANB-"), True, ("CAN 120Ω termination present (verify remote end has matching termination)",)),
            (("Net-(U7-Pad7)", "Net-(U7-Pad6)"), False, ("CAN termination R1 (120) is DNP (fit it on the bus-end nodes)",))])


class UnfittedTransceiver(unittest.TestCase):
    def _nets(self):
        return {"Net-(U7-Pad7)": [("U7", "7", "CANH", "bidirectional"), ("R7", "1", "~", "passive"), ("J1", "1", "1", "passive")],
                "Net-(U7-Pad6)": [("U7", "6", "CANL", "bidirectional"), ("R7", "2", "~", "passive"), ("J1", "2", "2", "passive")],
                "BUS_A_CAN_P": [("U8", "7", "CANH", "bidirectional"), ("R10", "1", "~", "passive"), ("J2", "1", "1", "passive")],
                "BUS_A_CAN_N": [("U8", "6", "CANL", "bidirectional"), ("R10", "2", "~", "passive"), ("J2", "2", "2", "passive")]}

    def test_unfitted_transceiver_is_not_credited_by_the_fitted_bus(self):
        comps = [_x(dnp=True), _x("U8"), _conn(), _conn("J2"), dict(_res("R7", "120"), dnp=True),
                 dict(_res("R10", "120"), dnp=True)]
        _, f = _can_findings(comps, self._nets())
        # the fitted bus is judged on its own pair; the unfitted one is never judged on it
        self.assertIn((("BUS_A_CAN_P", "BUS_A_CAN_N"), False,
                       ("CAN termination R10 (120) is DNP (fit it on the bus-end nodes)",)), _res_of(f))
        self.assertEqual(sum(1 for x in f if tuple(x["nets"]) == ("BUS_A_CAN_P", "BUS_A_CAN_N")), 1)

    def test_a_board_whose_only_transceiver_is_unfitted_keeps_one_result(self):
        nets = {k: v for k, v in self._nets().items() if k.startswith("Net-")}
        _, f = _can_findings([_x(dnp=True), _conn(), dict(_res("R7", "120"), dnp=True)], nets)
        self.assertEqual(_res_of(f), [(("Net-(U7-Pad7)", "Net-(U7-Pad6)"), False,
                                       ("CAN termination R7 (120) is DNP (fit it on the bus-end nodes)",))])


# The transceiver families matched by part-number stem, each named a CAN transceiver by its data sheet:
#   tcan33            TI SLLSEQ7F (TCAN330 / 332 / 334 / 337)
#   tcan34            TI SLLSFS8A (TCAN3413 / 3414), SLLSFQ6A (TCAN3403 / 3404-Q1)
#   tcan10            TI SLLSES7D (TCAN1042), SLLSET0D (TCAN1051-Q1), SLLSFM8C (TCAN1057A-Q1)
#   tcan14            TI SLLSFF2B (TCAN1462-Q1)
#   iso1044           TI SLLSFB0A (ISO1044)
#   mcp2542, mcp2544  Microchip DS20005514B (MCP2542FD / MCP2544FD)
#   mcp2558           Microchip DS20005533A (MCP2557FD / MCP2558FD)
#   ncv734            onsemi NCV7342/D, NCV7344/D
#   tle925            Infineon TLE9250X data sheet Rev. 1.11
#   tja14             NXP TJA1462 product data sheet Rev. 3.0 (12 February 2025), p. 1 (the TJA146x
#                     family of CAN transceivers), Table 4 p. 6 (CANH / CANL pins)
#   adm305            ADI ADM3055E / ADM3057E data sheet Rev. D, p. 1 (isolated CAN transceivers)
#   sit104            SIT1042A data sheet (sitcores.com) REC V1.0 2022.10, p. 1 (CAN FD transceiver,
#                     the fully compatible upgrade of the SIT1042), pins p. 2
#   sit105            SIT1050 data sheet (sitcores.com) REC V1.16 2022.07, p. 1 (high-speed CAN
#                     transceiver), pinning p. 2
class CanTransceiverFamilies(unittest.TestCase):
    def _nets(self):
        return {"Net-(U1-Pad7)": [("U1", "7", "CANH", "bidirectional"), ("J1", "1", "1", "passive")],
                "Net-(U1-Pad6)": [("U1", "6", "CANL", "bidirectional"), ("J1", "2", "2", "passive")]}

    def test_listed_transceivers_give_a_bus_on_their_pins(self):
        for value in ("TCAN1042", "MCP2542FD", "ISO1044BD"):
            with self.subTest(value):
                comps = [_comp("U1", "ic", value, "Interface_CAN_LIN:" + value, CAN_XCVR), _conn()]
                can = _detect_can_buses(_ctx(comps, self._nets()))
                self.assertEqual([(e["net"], e["transceiver"]) for e in can], [("CAN", "U1")])
                _, findings = _can_findings(comps, self._nets())
                self.assertEqual([(f["nets"], f["issues"]) for f in findings],
                                 [(["Net-(U1-Pad7)", "Net-(U1-Pad6)"], None)])

    def test_rs485_transceiver_is_not_can(self):
        rs485 = _comp("U1", "ic", "SN65HVD72", "Interface_UART:SN65HVD72",
                      [("1", "R", "output"), ("4", "D", "input"), ("6", "A", "bidirectional"),
                       ("7", "B", "bidirectional")])
        nets = {"Net-(U1-Pad6)": [("U1", "6", "A", "bidirectional"), ("J1", "1", "1", "passive")],
                "Net-(U1-Pad7)": [("U1", "7", "B", "bidirectional"), ("J1", "2", "2", "passive")]}
        self.assertEqual(_detect_can_buses(_ctx([rs485, _conn()], nets)), [])

    def test_dual_channel_transceiver_pairs_no_cross_channel(self):
        # numbered bus pins (CANH1 / CANL1, CANH2 / CANL2) are not read: one bus with no pair at most
        xcvr = _comp("U1", "ic", "TCAN1046", "Interface_CAN_LIN:TCAN1046",
                     [("13", "CANH1", "bidirectional"), ("12", "CANL1", "bidirectional"),
                      ("10", "CANH2", "bidirectional"), ("9", "CANL2", "bidirectional")])
        nets = {"Net-(U1-Pad13)": [("U1", "13", "CANH1", "bidirectional"), ("R1", "1", "~", "passive"),
                                   ("J1", "1", "1", "passive")],
                "Net-(U1-Pad12)": [("U1", "12", "CANL1", "bidirectional"), ("R1", "2", "~", "passive"),
                                   ("J1", "2", "2", "passive")],
                "Net-(U1-Pad10)": [("U1", "10", "CANH2", "bidirectional"), ("R2", "1", "~", "passive"),
                                   ("J2", "1", "1", "passive")],
                "Net-(U1-Pad9)": [("U1", "9", "CANL2", "bidirectional"), ("R2", "2", "~", "passive"),
                                  ("J2", "2", "2", "passive")]}
        comps = [xcvr, _res("R1", "120"), _res("R2", "120"), _conn(), _conn("J2")]
        can = _detect_can_buses(_ctx(comps, nets))
        self.assertEqual([(e["net"], e["transceiver"]) for e in can], [("CAN", "U1")])
        _, findings = _can_findings(comps, nets)
        self.assertEqual([f["nets"] for f in findings], [[]])


class CanSpellingPairs(unittest.TestCase):
    def test_h_and_high_spellings_pair_with_their_own_low_spelling(self):
        self.assertEqual(can_bus_pairs(["CAN_H", "CAN_HIGH"], ["CAN_L", "CAN_LOW"]),
                         [("CAN_H", "CAN_L"), ("CAN_HIGH", "CAN_LOW")])

    def test_polarity_suffixed_spelling_pairs_with_its_own_partner(self):
        self.assertEqual(can_bus_pairs(["CAN_H", "CAN_H+"], ["CAN_L", "CAN_L-"]),
                         [("CAN_H", "CAN_L"), ("CAN_H+", "CAN_L-")])

    def test_buses_without_two_spellings_pair_as_before(self):
        self.assertEqual(can_bus_pairs(["CAN1_H", "CAN2_H"], ["CAN1_L", "CAN2_L"]),
                         [("CAN1_H", "CAN1_L"), ("CAN2_H", "CAN2_L")])
        self.assertEqual(can_bus_pairs(["/a/CAN_H", "/b/CAN_H"], ["/a/CAN_L", "/b/CAN_L"]),
                         [("/a/CAN_H", "/a/CAN_L"), ("/b/CAN_H", "/b/CAN_L")])
        self.assertEqual(can_bus_pairs(["CAN_H"], ["CAN_LOW"]), [("CAN_H", "CAN_LOW")])

    def test_found_terminator_is_kept(self):
        # CAN_H pairs with CAN_LOW and with CAN_L- (neither is its own spelling); the 120 ohm sits
        # across CAN_H and CAN_LOW only
        lines = {"CAN_LOW": [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", "passive")],
                 "CAN_L-": [("J1", "2", "2", "passive")]}
        for order in (["CAN_LOW", "CAN_L-"], ["CAN_L-", "CAN_LOW"]):
            with self.subTest(order):
                nets = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", "passive"),
                                  ("J1", "1", "1", "passive")]}
                nets.update((n, lines[n]) for n in order)
                term, _ = _can_findings([_x(), _res("R1", "120"), _conn()], nets)
                self.assertEqual(term["CAN_H"], "120Ω (R1)")
                self.assertEqual(term["CAN_LOW"], "120Ω (R1)")


class I2cRiseTime(unittest.TestCase):
    def test_rise_past_standard_mode_has_no_mode_and_warns(self):
        # UM10204: tr = 0.8473 * Rp * Cb = 0.8473 * 10k * 150p = 1271 ns > 1000 ns (Standard-mode limit)
        e = _i2c_line("10k", 30)
        self.assertEqual(e["rise_time_ns"], 1271.0)
        self.assertIn("max_speed_mode", e)
        self.assertIsNone(e["max_speed_mode"])
        self.assertEqual(e["rise_time_warning"], "Rise time 1271ns exceeds the Standard-mode limit (1000ns)")

    def test_fast_mode_plus_line_is_unchanged(self):
        # 0.8473 * 4.7k * 20p = 79.6 ns: within Fast-mode+ (120 ns), 34 % margin, no warning
        e = _i2c_line("4.7k", 4)
        self.assertEqual(e["max_speed_mode"], "Fast-mode+")
        self.assertNotIn("rise_time_warning", e)


def _i2c_voltage(devices, pull_up_rail, level_shifters=(), units=()):
    """The SDA result's voltage check and mismatch issues for ``devices`` given as
    (component, SDA pin, SCL pin, {power pin: rail}), with 4.7k pull-ups to ``pull_up_rail``.
    ``units`` are further placed units of those components."""
    comps = [d[0] for d in devices] + [*units, _res("R1", "4.7k"), _res("R2", "4.7k")]
    nets = {"I2C_SDA": [("R1", "1", "~", "passive")], "I2C_SCL": [("R2", "1", "~", "passive")],
            pull_up_rail: [("R1", "2", "~", "passive"), ("R2", "2", "~", "passive")]}
    for comp, sda_pin, scl_pin, power in devices:
        pins = {p["number"]: p for p in comp["pins"]}
        for net, num in (("I2C_SDA", sda_pin), ("I2C_SCL", scl_pin)):
            nets[net].append((comp["reference"], num, pins[num]["name"], pins[num]["type"]))
        for num, rail in power.items():
            nets.setdefault(rail, []).append((comp["reference"], num, pins[num]["name"], pins[num]["type"]))
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in nets.items()}
    rails = {r for d in devices for r in d[3].values()} | {pull_up_rail}
    ctx = build_analysis_context(comps, full, {}, known_power_rails=rails)
    da = {"bus_analysis": {"i2c": _detect_i2c_buses(ctx)}, "power_domains": _map_power_domains(ctx)}
    signals = {"level_shifters": [{"ref": ref} for ref in level_shifters]}
    pc = analyze_protocol_compliance(comps, ctx.nets, da, signals, ctx.pin_net, ctx=ctx)
    (f,) = [f for f in pc["findings"] if f["protocol"] == "i2c"]
    return f["checks"]["voltage_compatibility"], [i for i in f.get("issues", []) if "voltage mismatch" in i]


RP2040 = _comp("U1", "ic", "RP2040", "MCU_RaspberryPi:RP2040",
               [("1", "IOVDD", "power_in"), ("23", "DVDD", "power_in"),
                ("6", "GPIO4", "bidirectional"), ("7", "GPIO5", "bidirectional")])
PCA9306 = _comp("U2", "ic", "PCA9306DC1", "Interface:PCA9306DC1",
                [("2", "VREF1", "power_in"), ("3", "SCL1", "bidirectional"), ("4", "SDA1", "bidirectional"),
                 ("7", "VREF2", "power_in")])
TMP102 = _comp("U3", "ic", "TMP102", "Sensor_Temperature:TMP102",
               [("1", "SCL", "input"), ("4", "V+", "power_in"), ("6", "SDA", "bidirectional")])
ATMEGA328P = _comp("U4", "ic", "ATmega328P-PU", "MCU_Microchip_ATmega:ATmega328P-P",
                   [("7", "VCC", "power_in"), ("20", "AVCC", "power_in"),
                    ("27", "PC4", "bidirectional"), ("28", "PC5", "bidirectional")])
ESP32_DEVKITC = _comp("U5", "ic", "ESP32-DEVKITC-32D", "ESP32-DEVKITC-32D:ESP32-DEVKITC-32D",
                      [("1", "3V3", "power_in"), ("19", "5V", "power_in"),
                       ("33", "IO21", "bidirectional"), ("36", "IO22", "bidirectional")])


XIAO_C3 = _comp("U5", "ic", "XIAO-ESP32-C3-SMD", "Seeed:XIAO-ESP32-C3-SMD",
                [("14", "5V", "passive"), ("5", "GPIO6_D4_SDA", "passive"), ("6", "GPIO7_D5_SCL", "passive")])
ICM20948 = _comp("U6", "ic", "ICM-20948", "Sensor_Motion:ICM-20948",
                 [("8", "VDDIO", "power_in"), ("13", "VDD", "power_in"),
                  ("23", "SCL/SCLK", "input"), ("24", "SDA/SDI", "bidirectional")])
SENSOR_BOARD = _comp("U8", "ic", "GY-521", "Module:GY-521",
                     [("1", "VIN", "power_in"), ("2", "VDD", "power_in"),
                      ("3", "SDA", "bidirectional"), ("4", "SCL", "bidirectional")])
NLSX4373 = _comp("U7", "ic", "NLSX4373", "Logic_LevelTranslator:NLSX4373",
                [("1", "VL", "power_in"), ("14", "VCC", "power_in"),
                 ("12", "B2", "bidirectional"), ("13", "B1", "bidirectional")])


def _teensy(value):
    return _comp("U5", "ic", value, "teensy:" + value,
                 [("1", "VIN", "power_in"), ("2", "3V3", "power_out"),
                  ("18", "SDA", "bidirectional"), ("19", "SCL", "bidirectional")])


NANO = _comp("U5", "ic", "Arduino_Nano_v3.x", "MCU_Module:Arduino_Nano_v3.x",
             [("27", "+5V", "power_out"), ("17", "3V3", "power_out"),
              ("23", "A4", "bidirectional"), ("24", "A5", "bidirectional")])


def _stm32(**supplies):
    """An STM32 whose VDD and further supplies are pins 1, 2, ...; I2C is on PB7 / PB6."""
    return _comp("U9", "ic", "STM32L476VGTx", "MCU_ST_STM32L4:STM32L476VGTx",
                 [(num, name, "power_in") for name, num in supplies.items()]
                 + [("93", "PB7", "bidirectional"), ("92", "PB6", "bidirectional")])


class I2cVoltageCompatibility(unittest.TestCase):
    def test_five_volt_tolerant_board_fits_a_five_volt_pull_up(self):
        for value, status in (("Teensy3.2", "pass"), ("Teensy3.5", "pass"), ("Teensy3.6", "fail"),
                              ("Teensy4.1", "fail")):
            for power in ({"1": "+5V", "2": "+3V3"}, {"2": "+3V3"}):
                with self.subTest(board=value, power=power):
                    vc, issues = _i2c_voltage([(_teensy(value), "18", "19", power)], "+5V")
                    self.assertEqual((vc["status"], len(issues)), (status, int(status == "fail")))
                    self.assertEqual(vc["device_voltages"], [3.3, 5.0] if "1" in power else [3.3])
                    vc, _ = _i2c_voltage([(_teensy(value), "18", "19", power)], "+3V3")
                    self.assertEqual(vc["status"], "pass")

    def test_five_volt_board_with_its_3v3_pin_wired(self):
        vc, issues = _i2c_voltage([(NANO, "23", "24", {"27": "+5V", "17": "+3V3"})], "+3V3")
        self.assertEqual((vc["status"], len(issues)), ("fail", 1))

    def test_a_further_io_supply_does_not_decide(self):
        # VDDIO2 feeds some of the pins, and which is not known: either supply fits
        for names in (("VDDIO2",), ("VDDIO3",), ("VCCIO_2",)):
            part = _stm32(VDD="1", **{names[0]: "2"})
            for pull_up, status in (("+3V3", "pass"), ("+1V8", "pass"), ("+5V", "fail")):
                with self.subTest(names=names, pull_up=pull_up):
                    vc, issues = _i2c_voltage([(part, "93", "92", {"1": "+3V3", "2": "+1V8"})], pull_up)
                    self.assertEqual((vc["status"], len(issues)), (status, int(status == "fail")))

    def _drawn_in_units(self, part, sda, scl, power, units, pull_up):
        first, *rest = [{**part, "unit": i, "_unit_pins": set(pins)} for i, pins in enumerate(units, 1)]
        return _i2c_voltage([(first, sda, scl, power)], pull_up, units=rest)

    def test_a_further_io_supply_of_a_part_in_several_units(self):
        part = _comp("U9", "ic", "STM32L476VGTx", "MCU_ST_STM32L4:STM32L476VGTx",
                     [("1", "VDD", "power_in"), ("2", "VDDIO2", "power_in"), ("93", "PB7", "bidirectional"),
                      ("92", "PB6", "bidirectional"), ("50", "PG2", "bidirectional")])
        power = {"1": "+3V3", "2": "+1V8"}
        for name, units in (("supplies and I2C pins in one unit", (("1", "2", "93", "92"), ("50",))),
                            ("supplies in one unit, I2C pins in another", (("1", "2", "50"), ("93", "92"))),
                            ("VDDIO2 with the I2C pins, VDD in another", (("2", "93", "92"), ("1", "50"))),
                            ("VDD with the I2C pins, VDDIO2 in another", (("1", "93", "92"), ("2", "50")))):
            for pull_up, issues in (("+3V3", []), ("+1V8", []), ("+5V", [
                    "Pull-up rail +5V (5.0V) but device(s) on 1.8V, 3.3V \u2014 voltage mismatch"])):
                with self.subTest(units=name, pull_up=pull_up):
                    vc, found = self._drawn_in_units(part, "93", "92", power, units, pull_up)
                    self.assertEqual((vc["status"], found), ("fail" if issues else "pass", issues))

    def test_a_further_io_supply_in_the_unit_of_the_bus_and_a_first_one_elsewhere(self):
        part = _stm32(VDD="1", VDDIO="2", VDDIO2="3")
        power = {"1": "+3V3", "2": "+3V3", "3": "+1V8"}
        for pull_up, status in (("+3V3", "pass"), ("+1V8", "pass"), ("+5V", "fail")):
            with self.subTest(pull_up=pull_up):
                vc, _ = self._drawn_in_units(part, "93", "92", power, (("1", "3", "93", "92"), ("2",)), pull_up)
                self.assertEqual(vc["status"], status)

    def test_a_first_io_supply_of_a_part_in_several_units(self):
        part = _stm32(VDD="1", VDDIO="2")
        for units in ((("1", "2", "93", "92"), ()), (("1", "2"), ("93", "92"))):
            with self.subTest(units=units):
                vc, _ = self._drawn_in_units(part, "93", "92", {"1": "+3V3", "2": "+1V8"}, units, "+3V3")
                self.assertEqual(vc["status"], "fail")

    def test_an_fpga_is_judged_at_the_bank_of_the_bus(self):
        fpga = _comp("U9", "ic", "ICE40UP5K-SG48ITR", "FPGA_Lattice:ICE40UP5K-SG48ITR",
                     [("5", "VCC", "power_in"), ("22", "VCCIO_2", "power_in"), ("33", "VCCIO_3", "power_in"),
                      ("42", "SDA", "bidirectional"), ("43", "SCL", "bidirectional"),
                      ("23", "IOT_1", "bidirectional")])
        power = {"5": "+1V2", "22": "+1V8", "33": "+3V3"}
        for bank, units in ((3.3, (("33", "42", "43"), ("22", "23"), ("5",))),
                            (1.8, (("22", "42", "43"), ("33", "23"), ("5",)))):
            for pull_up, level in (("+3V3", 3.3), ("+1V8", 1.8)):
                with self.subTest(bank=bank, pull_up=pull_up):
                    vc, _ = self._drawn_in_units(fpga, "42", "43", power, units, pull_up)
                    self.assertEqual(vc["status"], "pass" if bank == level else "fail")

    def test_a_first_io_supply_decides(self):
        for name in ("VDDIO", "VDDIO1"):
            with self.subTest(name=name):
                part = _stm32(VDD="1", **{name: "2"})
                vc, _ = _i2c_voltage([(part, "93", "92", {"1": "+3V3", "2": "+1V8"})], "+3V3")
                self.assertEqual(vc["status"], "fail")
        # beside a first one, the further one is a second level that fits
        part = _stm32(VDD="1", VDDIO="2", VDDIO2="3")
        power = {"1": "+5V", "2": "+3V3", "3": "+1V8"}
        self.assertEqual([_i2c_voltage([(part, "93", "92", power)], r)[0]["status"] for r in ("+3V3", "+1V8", "+5V")],
                         ["pass", "pass", "fail"])

    def test_a_numbered_bank_supply_of_an_fpga_decides(self):
        fpga = _comp("U9", "ic", "ICE40UP5K-SG48ITR", "FPGA_Lattice:ICE40UP5K-SG48ITR",
                     [("5", "VCC", "power_in"), ("22", "VCCIO_2", "power_in"),
                      ("42", "SDA", "bidirectional"), ("43", "SCL", "bidirectional")])
        vc, _ = _i2c_voltage([(fpga, "42", "43", {"5": "+3V3", "22": "+1V8"})], "+3V3")
        self.assertEqual(vc["status"], "fail")

    def test_core_rail_beside_the_io_rail_passes(self):
        vc, issues = _i2c_voltage([(RP2040, "6", "7", {"1": "+3V3", "23": "+1V1"})], "+3V3")
        self.assertEqual(vc["device_voltages"], [1.1, 3.3])
        self.assertEqual(vc["status"], "pass")
        self.assertEqual(issues, [])

    def test_level_shifter_on_its_low_side_passes(self):
        vc, issues = _i2c_voltage([(PCA9306, "4", "3", {"2": "+1V8", "7": "+3V3"})], "+1V8")
        self.assertEqual(vc["device_voltages"], [1.8, 3.3])
        self.assertEqual(vc["status"], "pass")
        self.assertEqual(issues, [])

    def test_three_volt_sensor_on_a_five_volt_pull_up_fails(self):
        vc, issues = _i2c_voltage([(TMP102, "6", "1", {"4": "+3V3"})], "+5V")
        self.assertEqual(vc["status"], "fail")
        self.assertEqual(issues, ["Pull-up rail +5V (5.0V) but device(s) on 3.3V — voltage mismatch"])

    def test_only_the_unmatched_device_is_listed(self):
        vc, issues = _i2c_voltage([(ATMEGA328P, "27", "28", {"7": "+5V", "20": "+5V"}),
                                   (TMP102, "6", "1", {"4": "+3V3"})], "+5V")
        self.assertEqual(vc["device_voltages"], [3.3, 5.0])
        self.assertEqual(vc["status"], "fail")
        self.assertEqual(issues, ["Pull-up rail +5V (5.0V) but device(s) on 3.3V — voltage mismatch"])

    def test_a_device_with_a_rail_at_the_pull_up_is_not_listed(self):
        # the RP2040's 1.1 V core rail is no mismatch once its 3.3 V rail matches the pull-up
        vc, issues = _i2c_voltage([(RP2040, "6", "7", {"1": "+3V3", "23": "+1V1"}),
                                   (ATMEGA328P, "27", "28", {"7": "+5V", "20": "+5V"})], "+3V3")
        self.assertEqual(vc["status"], "fail")
        self.assertEqual(issues, ["Pull-up rail +3V3 (3.3V) but device(s) on 5.0V — voltage mismatch"])

    def test_known_board_is_judged_at_its_io_level(self):
        # the 5V pin feeds the board's regulator; its I/O runs at 3.3 V
        for board, sda, scl, power in ((ESP32_DEVKITC, "33", "36", {"1": "+3V3", "19": "+5V"}),
                                       (ESP32_DEVKITC, "33", "36", {"19": "+5V"}),
                                       (XIAO_C3, "5", "6", {"14": "+5V"})):
            with self.subTest(board=board["value"], power=power):
                vc, issues = _i2c_voltage([(board, sda, scl, power)], "+5V")
                self.assertEqual((vc["device_voltages"], vc["status"]), ([3.3, 5.0], "fail"))
                self.assertEqual(issues, ["Pull-up rail +5V (5.0V) but device(s) on 3.3V \u2014 voltage mismatch"])
                vc, issues = _i2c_voltage([(board, sda, scl, power)], "+3V3")
                self.assertEqual((vc["status"], issues), ("pass", []))

    def test_named_io_supply_decides(self):
        power = {"13": "+3V3", "8": "+1V8"}
        vc, issues = _i2c_voltage([(ICM20948, "24", "23", power)], "+3V3")
        self.assertEqual((vc["device_voltages"], vc["status"]), ([1.8, 3.3], "fail"))
        self.assertEqual(issues, ["Pull-up rail +3V3 (3.3V) but device(s) on 1.8V \u2014 voltage mismatch"])
        vc, issues = _i2c_voltage([(ICM20948, "24", "23", power)], "+1V8")
        self.assertEqual((vc["status"], issues), ("pass", []))

    def test_io_supply_of_unknown_voltage_decides_nothing(self):
        vc, issues = _i2c_voltage([(ICM20948, "24", "23", {"13": "+3V3", "8": "VIO_SEL"})], "+3V3")
        self.assertEqual((vc["status"], issues), ("pass", []))

    def test_a_regulator_input_does_not_decide(self):
        # no pin names the I/O supply and the part is no known board: any supply at the pull-up fits
        vc, issues = _i2c_voltage([(SENSOR_BOARD, "3", "4", {"1": "+5V", "2": "+3V3"})], "+5V")
        self.assertEqual((vc["device_voltages"], vc["status"], issues), ([3.3, 5.0], "pass", []))

    def test_level_shifter_is_not_judged_at_its_vl_side(self):
        devices = [(NLSX4373, "13", "12", {"1": "+3V3", "14": "+5V"})]
        vc, issues = _i2c_voltage(devices, "+5V", level_shifters=("U7",))
        self.assertEqual((vc["device_voltages"], vc["status"], issues), ([3.3, 5.0], "pass", []))


class SpiPinStrappedToARail(unittest.TestCase):
    PART = _comp("U2", "ic", "BMI270", "Sensor:BMI270",
                 [("1", "MOSI", "input"), ("2", "SCK", "input"), ("3", "MISO", "output")])

    def _signals(self, mosi_net):
        nets = {mosi_net: [("U2", "1", "MOSI", "input")], "N1": [("U2", "2", "SCK", "input")],
                "N2": [("U2", "3", "MISO", "output")]}
        return {b["bus_id"]: {k: v["net"] for k, v in b["signals"].items()}
                for b in _detect_spi_buses(_ctx([self.PART], nets))}

    def test_strapped_pin_leaves_the_entry(self):
        for rail in ("GND", "+3V3"):
            with self.subTest(rail=rail):
                self.assertEqual(self._signals(rail), {"pin_U2": {"SCK": "N1", "MISO": "N2"}})

    def test_wired_pin_stays(self):
        self.assertEqual(self._signals("N3"), {"pin_U2": {"MOSI": "N3", "SCK": "N1", "MISO": "N2"}})

    def test_a_signal_whose_name_or_symbol_reads_as_power_stays(self):
        nets = {"PWR_SPI_MOSI": [("U2", "1", "MOSI", "input")], "PWR_SPI_CLK": [("U2", "2", "SCK", "input")],
                "SPI0_MISO": [("U2", "3", "MISO", "output"), ("#PWR01", "1", "SPI0_MISO", "power_in")]}
        ctx = _ctx([self.PART], nets)
        ctx.known_power_rails.add("SPI0_MISO")
        self.assertTrue(all(ctx.is_power_net(n) for n in nets))
        entry = next(b for b in _detect_spi_buses(ctx) if b["bus_id"] == "pin_U2")
        self.assertEqual({k: v["net"] for k, v in entry["signals"].items()},
                         {"MOSI": "PWR_SPI_MOSI", "SCK": "PWR_SPI_CLK", "MISO": "SPI0_MISO"})

    def test_pin_strapped_to_an_interface_supply_leaves_the_entry(self):
        self.assertEqual(self._signals("VDD_SDIO"), {"pin_U2": {"SCK": "N1", "MISO": "N2"}})

    def test_one_signal_beside_a_strapped_pin_is_no_bus(self):
        nets = {"GND": [("U2", "1", "MOSI", "input")], "N1": [("U2", "2", "SCK", "input")]}
        self.assertEqual(_detect_spi_buses(_ctx([self.PART], nets)), [])


if __name__ == "__main__":
    unittest.main()
