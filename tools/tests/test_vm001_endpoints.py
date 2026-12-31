"""VM-001 takes a net's level only from the pins that can drive it.

- IRS2304 HIN / LIN are logic inputs with VIH 2.5 V whatever VCC is; an input pin has no output
  stage and cannot put its part's supply level on a net.
- A symbol that types every pin input does not tell its inputs from its outputs: its pins keep
  being read at the part's supply.
- A pull-up to the higher rail puts that level on the net whatever the pins are.
- KiCad 5 libraries type their pins too (the legacy reader maps the .lib codes), so a legacy symbol
  follows the same rule as a KiCad 6+ one.
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import validation_detectors as vd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.legacy_reader import _parse_legacy_lib  # noqa: E402
from schematic import net_analysis as na  # noqa: E402
from schematic.pipeline import detect_topologies  # noqa: E402


def ctx_of(components, nets, rails):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    for c in components:
        c.setdefault("lib_id", "")
        c.setdefault("footprint", "")
        c["pins"] = [{"number": p, "name": pn, "type": t}
                     for pins in nets.values() for r, p, pn, t in pins if r == c["reference"]]
    return build_analysis_context(components, full, {}, known_power_rails=set(rails))


def ic(ref, value):
    return {"reference": ref, "type": "ic", "value": value}


def res(ref):
    return {"reference": ref, "type": "resistor", "value": "10k"}


def vm001(ctx, protection=None):
    with patch.object(vd, "get_regulator_features", return_value=None):
        found = (vd.validate_voltage_levels(ctx, None, protection) if protection
                 else vd.validate_voltage_levels(ctx))
        return [f for f in found if f["rule_id"] == "VM-001"]


def board(high_rail, high_pins, sig_extra=(), parts=(), value="IRS2304", extra_nets=None):
    """U1 (*value*) runs from *high_rail*; U2, a 3.3 V MCU, drives or reads SIG."""
    comps = [ic("U1", value), ic("U2", "MCU3V3"), *parts]
    nets = {high_rail: [("U1", "1", "VCC", "power_in")],
            "+3V3": [("U2", "1", "VDD", "power_in")],
            "GND": [("U1", "2", "GND", "power_in"), ("U2", "2", "GND", "power_in")],
            "SIG": [("U2", "3", "PA0", "bidirectional"), *sig_extra]}
    for number, name, pin_type, net in high_pins:
        nets.setdefault(net, []).append(("U1", number, name, pin_type))
    for n, pins in (extra_nets or {}).items():
        nets.setdefault(n, []).extend(pins)
    return ctx_of(comps, nets, {high_rail, "+3V3", "GND"})


def legacy_pins(symbol, lib_body):
    """Pins of *symbol* as the KiCad 5 reader types them from a .lib definition:
    ``[(number, name, type), ...]``."""
    text = ("EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
            f"DEF {symbol} U 0 40 Y Y 1 F N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
            f"{lib_body}ENDDRAW\nENDDEF\n#End Library\n")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "board-cache.lib"
        path.write_text(text, encoding="utf-8")
        sym = _parse_legacy_lib(str(path))[symbol]
    return [(p["number"], p["name"], p["type"]) for p in sym["pins"]]


class DriverPins(unittest.TestCase):
    GATE = [("3", "HIN", "input", "SIG"), ("4", "HO", "output", "HO")]

    def test_logic_input_of_a_higher_domain_is_not_a_driver(self):
        self.assertEqual(vm001(board("+12V", self.GATE)), [])

    def test_output_of_the_higher_domain_is_still_reported(self):
        (f,) = vm001(board("+12V", [("3", "FAULT_OUT", "output", "SIG")]))
        self.assertEqual(f["summary"], "Net SIG: 12.0V / 3.3V domain crossing without level shifter")

    def test_symbol_that_types_every_pin_input_keeps_its_finding(self):
        (f,) = vm001(board("+5V", [("3", "Y1", "input", "SIG"), ("4", "A1", "input", "A1")],
                           value="74HCT125"))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_pull_up_to_the_higher_rail_keeps_the_finding(self):
        ctx = board("+12V", self.GATE, sig_extra=[("R1", "1", "~", "passive")], parts=[res("R1")],
                    extra_nets={"+12V": [("R1", "2", "~", "passive")]})
        (f,) = vm001(ctx)
        self.assertEqual(f["summary"], "Net SIG: 12.0V / 3.3V domain crossing without level shifter")

    def test_pull_up_never_raises_the_level_above_the_endpoints(self):
        # A pull-up to +24V on a 12 V output: the finding names the 12 V level, as before.
        ctx = board("+12V", [("3", "OUT", "output", "SIG")], sig_extra=[("R1", "1", "~", "passive")],
                    parts=[res("R1")], extra_nets={"+24V": [("R1", "2", "~", "passive")]})
        ctx.known_power_rails.add("+24V")
        (f,) = vm001(ctx)
        self.assertEqual(f["summary"], "Net SIG: 12.0V / 3.3V domain crossing without level shifter")

    def test_remaining_driver_names_its_own_level(self):
        ctx = board("+12V", self.GATE, sig_extra=[("U3", "3", "Q", "output")],
                    parts=[ic("U3", "LOGIC5V")], extra_nets={"+5V": [("U3", "1", "VCC", "power_in")]})
        (f,) = vm001(ctx)
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_symbol_that_types_only_passive_and_input_pins_keeps_its_finding(self):
        (f,) = vm001(board("+5V", [("3", "Y1", "input", "SIG"), ("4", "A1", "passive", "A1")],
                           value="74HCT125"))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_symbol_typing_only_an_open_collector_pin_counts_as_typing_a_driver(self):
        for kind in ("open_collector", "bidirectional"):
            with self.subTest(kind=kind):
                self.assertEqual(vm001(board("+12V", [("3", "HIN", "input", "SIG"), ("4", "ST", kind, "ST")])), [])

    def test_legacy_symbol_that_types_an_output_follows_the_driver_rule(self):
        pins = legacy_pins("IRS2304", "X VCC 1 -300 200 100 R 50 50 1 1 W\n"
                                      "X HIN 3 -300 0 100 R 50 50 1 1 I\n"
                                      "X HO 4 300 0 100 L 50 50 1 1 O\n")
        self.assertEqual([t for _, _, t in pins], ["power_in", "input", "output"])
        nets = {"1": "+12V", "3": "SIG", "4": "HO"}
        ctx = board("+12V", [(n, name, t, nets[n]) for n, name, t in pins if n != "1"])
        self.assertEqual(vm001(ctx), [])

    def test_legacy_symbol_that_types_every_pin_input_keeps_its_finding(self):
        pins = legacy_pins("74HCT125", "X VCC 14 0 300 100 D 50 50 1 1 W\n"
                                       "X A1 2 -300 0 100 R 50 50 1 1 I\n"
                                       "X Y1 3 300 0 100 L 50 50 1 1 I\n")
        self.assertEqual([t for _, _, t in pins], ["power_in", "input", "input"])
        nets = {"14": "+5V", "2": "A1", "3": "SIG"}
        ctx = board("+5V", [(n, name, t, nets[n]) for n, name, t in pins if n != "14"],
                    value="74HCT125")
        (f,) = vm001(ctx)
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")


class AnalogSwitchPins(unittest.TestCase):
    # One example and its evidence per family of analog_switch regex.
    CITATIONS = {
        "4xxx": (("CD4051B", "4066", "MC14053"),
                 "KiCad 4xxx:4016/4051/4052/4053/4066 'Analog Switches/Multiplexer'; Analog_Switch:CD4051B..CD4097B, HEF4051BT..HEF4067BT"),
        "74HC/HCT/LV": (("74HCT4053D", "CD74HC4067SM96", "74HC4851"),
                        "KiCad 74xx:74HC4051, CD74HC4067M; TI CD74HC405x SCHS122O p. 1; CD74HC4067 SCHS209D p. 1; SN74HC4851 SCLS542C p. 1"),
        "74LVC/AUC single gate": (("74LVC1G3157", "74AUC2G66", "NC7SB3157", "FSA3357L8X"),
                                  "KiCad 74xGxx:74LVC1G3157, 74LVC1G66, 74AUC2G53/2G66; Analog_Switch:NC7SB3157, FSA3157; TI SN74LVC1G3157 SCES424O p. 1; onsemi FSA3357"),
        "TI muxes": (("TMUX4051PWR", "TMUXHS4212IRKSR", "TS5A23166", "TS3A27518E", "TS3USB221RSER", "MUX508"),
                     "TI TMUX405x SCDS445E, TMUXHS4212 SLASEP7A, TS5A23166 SCDS196J, TS3A27518E SCDS260F, TS3USB221 SCDS220M, MUX508/509 SBAS758C, all p. 1"),
        "DG": (("DG442DY-T1-E3", "DG468"),
               "Vishay DG467/DG468 doc. 74413 S12-2269 Rev. D p. 1; DG408/409 doc. 70062 p. 1; KiCad Analog_Switch:DG308..DG9422"),
        "ADG": (("ADG1408YRUZ", "ADG506A"),
                "ADI ADG441/442/444 Rev. B p. 1; ADG506A/507A Rev. C p. 1; KiCad Analog_Switch:ADG1207..ADG884"),
        "ADG44x placeholder": (("ADG44X",),
                               "ADI ADG441/442/444 Rev. B p. 1 (the family symbol's value ADG44x)"),
        "Belling": (("BL1551B", "BL1550"),
                    "Belling BL1551B v1.0 p. 1 (SPDT analog switch: B, A1, A2 are data pins, ENB is the control)"),
        "MAX": (("MAX306", "MAX314CSE", "MAX4678"),
                "Maxim MAX306/307 19-0270 Rev 5 p. 1; MAX4677-4679 19-1713 Rev 1 p. 1; KiCad Analog_Switch:MAX312..MAX394"),
    }
    NOT_SWITCHES = ("MAX4080", "MAX4466", "MAX4410", "MAX471", "MAX40200AUK", "MAX485", "ADG3304",
                    "74HCT157", "74HC138", "74HC4050", "CD4050", "CD4060", "LTC4053", "XC4016", "LM4051")

    def test_channel_pin_is_not_a_driver_even_on_an_untyped_symbol(self):
        ctx = board("+15V", [("3", "COM", "input", "SIG"), ("4", "NO", "input", "NO")], value="DG468")
        self.assertEqual(vm001(ctx), [])

    def test_channel_pin_is_not_a_driver_even_when_typed_as_an_output(self):
        ctx = board("+15V", [("3", "COM", "output", "SIG"), ("4", "NO", "passive", "NO")], value="DG468")
        self.assertEqual(vm001(ctx), [])

    def test_serial_data_output_of_a_switch_still_drives(self):
        (f,) = vm001(board("+5V", [("3", "SDO", "output", "SIG")], value="ADG1414"))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_higher_level_into_a_switch_is_still_reported(self):
        comps = [ic("U1", "TS5A3159"), ic("U2", "MCU5V")]
        nets = {"+3V3": [("U1", "1", "V+", "power_in")], "+5V": [("U2", "1", "VDD", "power_in")],
                "SIG": [("U1", "3", "IN", "input"), ("U2", "3", "PA0", "output")]}
        (f,) = vm001(ctx_of(comps, nets, {"+3V3", "+5V"}))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_family_names(self):
        from kicad_core.parts import names_analog_switch
        for family, (names, _evidence) in self.CITATIONS.items():
            for name in names:
                self.assertTrue(names_analog_switch(name), f"{family}: {name}")
        for name in self.NOT_SWITCHES:
            self.assertFalse(names_analog_switch(name), name)

    def test_symbol_name_names_the_part(self):
        from kicad_core.parts import names_analog_switch
        self.assertTrue(names_analog_switch("~", "", "DG468"))

    def test_bl1551b_channel_pins_pass_the_signal(self):
        ctx = board("+5V", [("3", "B", "input", "SIG"), ("4", "A1", "passive", "A1")], value="BL1551B")
        self.assertEqual(vm001(ctx), [])


class ReferenceAndRelayPins(unittest.TestCase):
    ERROR = "Net SIG: 5.0V / 3.3V domain crossing without level shifter"

    def test_reference_output_is_not_a_logic_level(self):
        ctx = board("+5V", [("3", "OUTPUT", "output", "SIG")], value="REF192")
        self.assertEqual(vm001(ctx), [])

    def test_reference_shutdown_pin_is_still_checked(self):
        comps = [ic("U1", "REF3033"), ic("U3", "74HC04"), ic("U2", "MCU3V3")]
        nets = {"+3V3": [("U1", "1", "VIN", "power_in"), ("U2", "1", "VDD", "power_in")],
                "+5V": [("U3", "1", "VCC", "power_in")],
                "GND": [("U1", "2", "GND", "power_in"), ("U2", "2", "GND", "power_in"),
                        ("U3", "2", "GND", "power_in")],
                "SIG": [("U1", "3", "~{SHDN}", "input"), ("U3", "3", "Y", "output")]}
        (f,) = vm001(ctx_of(comps, nets, {"+3V3", "+5V", "GND"}))
        self.assertEqual(f["summary"], self.ERROR)

    def test_ssr_input_is_not_a_logic_level(self):
        comps = [ic("U1", "G3MB-202P"), ic("U2", "MCU3V3")]
        comps[0]["lib_id"] = "Relay_SolidState:G3MB-202P"
        nets = {"+5V": [("U1", "1", "IN+", "input")],
                "+3V3": [("U2", "1", "VDD", "power_in")],
                "GND": [("U2", "2", "GND", "power_in")],
                "SIG": [("U1", "2", "IN-", "input"), ("U2", "3", "PA0", "output")]}
        self.assertEqual(vm001(ctx_of(comps, nets, {"+5V", "+3V3", "GND"})), [])

    def test_opamp_output_keeps_its_record(self):
        comps = [ic("U1", "TL074"), ic("U2", "MCP6001"), ic("U3", "MCU3V3")]
        nets = {"+12V": [("U1", "1", "V+", "power_in")], "-12V": [("U1", "2", "V-", "power_in")],
                "+3V3": [("U2", "1", "VDD", "power_in"), ("U3", "1", "VDD", "power_in")],
                "GND": [("U2", "2", "VSS", "power_in"), ("U3", "2", "GND", "power_in")],
                "SIG": [("U1", "3", "OUT", "output"), ("U2", "3", "+", "input")]}
        (f,) = vm001(ctx_of(comps, nets, {"+12V", "-12V", "+3V3", "GND"}))
        self.assertEqual(f["summary"], "Net SIG: 12.0V / 3.3V domain crossing without level shifter")


class OpenDrainStatus(unittest.TestCase):
    FAULT = [("3", "nFAULT", "output", "SIG"), ("4", "OUT1", "output", "OUT1")]

    def test_fault_flag_with_a_pull_up_is_read_at_the_pull_up_rail(self):
        ctx = board("+12V", self.FAULT, sig_extra=[("R1", "1", "~", "passive")], parts=[res("R1")],
                    extra_nets={"+3V3": [("R1", "2", "~", "passive")]}, value="DRV8873")
        self.assertEqual(vm001(ctx), [])

    def test_fault_flag_without_a_pull_up_keeps_its_supply_level(self):
        (f,) = vm001(board("+12V", self.FAULT, value="DRV8873"))
        self.assertEqual(f["severity"], "error")

    def test_fault_flag_typed_input_with_a_pull_up_keeps_its_supply_level(self):
        # Typed input it is a reader at its own supply, not an open-drain output at the pull-up's.
        comps = [ic("U1", "DRV8873"), ic("U2", "MCU5V"), res("R1")]
        for pin_type, reported in (("input", 1), ("output", 0)):
            with self.subTest(pin_type=pin_type):
                nets = {"+3V3": [("U1", "1", "VCC", "power_in"), ("R1", "2", "~", "passive")],
                        "+5V": [("U2", "1", "VDD", "power_in")],
                        "GND": [("U1", "2", "GND", "power_in"), ("U2", "2", "GND", "power_in")],
                        "SIG": [("U1", "3", "nFAULT", pin_type), ("U2", "3", "PA0", "output"),
                                ("R1", "1", "~", "passive")]}
                self.assertEqual(len(vm001(ctx_of(comps, nets, {"+5V", "+3V3", "GND"}))), reported)

    def test_charger_standby_pin_is_open_drain(self):
        ctx = board("+5V", [("3", "~{STDBY}", "output", "SIG")], sig_extra=[("R1", "1", "~", "passive")],
                    parts=[res("R1")], extra_nets={"+3V3": [("R1", "2", "~", "passive")]}, value="TP4056")
        self.assertEqual(len(vm001(ctx)), 1)             # not known as a charger: read at its supply
        ctx.charger_refs = frozenset({"U1"})
        self.assertEqual(vm001(ctx), [])


class Mcp73831Status(unittest.TestCase):
    # Microchip MCP73831/2 (DS20001984H, section 3.3): STAT "is a tri-state logic output on the
    # MCP73831 and an open-drain output on the MCP73832"; a high state drives to VDD.
    PIN = ("3", "STAT", "output", "SIG")

    def _board(self, value, pin=PIN, pull_up="+3V3"):
        return board("+5V", [pin], sig_extra=[("R1", "1", "~", "passive")], parts=[res("R1")],
                     extra_nets={pull_up: [("R1", "2", "~", "passive")]}, value=value)

    def test_mcp73831_stat_is_judged_at_its_supply(self):
        (f,) = vm001(self._board("MCP73831T-2ACI/OT"))
        self.assertEqual(f["severity"], "error")

    def test_mcp73831_stat_restores_the_level_shifter_flag(self):
        ctx = self._board("MCP73831T-2ACI/OT")
        pd = na._map_power_domains(ctx)["ic_power_rails"]
        (entry,) = [e for e in na._detect_cross_domain_signals(ctx, pd) if e["net"] == "SIG"]
        self.assertTrue(entry["needs_level_shifter"])

    def test_mcp73831_stat_typed_open_collector_is_still_judged_at_its_supply(self):
        self.assertEqual(len(vm001(self._board("MCP73831", pin=("3", "STAT", "open_collector", "SIG")))), 1)

    def test_part_number_match_is_anchored(self):
        self.assertEqual(vm001(self._board("MCP738310")), [])
        self.assertEqual(len(vm001(self._board("MCP73831-2-OT"))), 1)

    def test_mcp73832_stat_stays_open_drain(self):
        self.assertEqual(vm001(self._board("MCP73832T-2ACI/OT")), [])

    def test_tp4056_status_pin_stays_open_drain(self):
        self.assertEqual(vm001(self._board("TP4056", pin=("3", "~{CHRG}", "output", "SIG"))), [])


class EsdArrays(unittest.TestCase):
    # USBLC6-2 (ST DS2814): the I/O pins are clamp diodes to VBUS and GND; nothing drives them.
    ESD = [{"ref": "U1", "type": "esd_ic"}]

    def test_clamp_pin_of_an_esd_array_is_no_endpoint(self):
        ctx = board("+5V", [("3", "I/O1", "passive", "SIG")], value="USBLC6-2SC6")
        self.assertEqual(len(vm001(ctx)), 1)                 # without the protection record: checked
        self.assertEqual(vm001(ctx, self.ESD), [])

    def test_other_parts_on_the_net_are_still_compared(self):
        ctx = board("+5V", [("3", "I/O1", "passive", "SIG")], value="USBLC6-2SC6",
                    sig_extra=[("U3", "3", "TX", "output")], parts=[ic("U3", "MCU5V")],
                    extra_nets={"+5V": [("U3", "1", "VDD", "power_in")]})
        (f,) = vm001(ctx, self.ESD)
        self.assertEqual(f["components"], ["U2", "U3"])


def soc_with_internal_regulator():
    """U1, a 20-pin SoC with a VOUT pin and an EN input on SIG (an ESP32-class part: the regulator
    detector records it as an IC with an internal regulator); U2, a 3.3 V MCU, on SIG."""
    pins = [("1", "VIN", "power_in", "+5V"), ("2", "VOUT", "power_out", "+3V3"),
            ("3", "EN", "input", "SIG"), ("4", "GND", "power_in", "GND")]
    pins += [(str(5 + i), f"IO{i}", "bidirectional", f"IO{i}") for i in range(16)]
    nets = {"+3V3": [("U2", "1", "VDD", "power_in")], "GND": [("U2", "2", "GND", "power_in")],
            "SIG": [("U2", "3", "PA0", "bidirectional")]}
    for number, name, pin_type, net in pins:
        nets.setdefault(net, []).append(("U1", number, name, pin_type))
    return ctx_of([ic("U1", "SOC_WIFI"), ic("U2", "MCU3V3")], nets, {"+5V", "+3V3", "GND"})


class DetectedRegulators(unittest.TestCase):
    # XC6220 (a Torex LDO with a CE enable pin) is a part number the regulator-family prefixes
    # do not name, so only the regulator detector's record makes it regulator-like.
    REG = [("5", "VOUT", "power_out", "+3V3"), ("3", "CE", "input", "SIG"), ("4", "VIN", "power_in", "+12V")]

    def test_enable_of_a_detected_regulator_is_a_compatible_endpoint(self):
        ctx = board("+1V8", [("3", "CE", "input", "SIG")], value="XC6220B331MR")
        self.assertEqual(len(vm001(ctx)), 1)            # not known as a regulator: checked
        ctx.regulator_refs = frozenset({"U1"})
        self.assertEqual(vm001(ctx), [])

    def test_overbar_enable_name(self):
        for name in ("~{SHDN}", "~SHDN", "/SHDN", "~{EN}"):
            with self.subTest(name=name):
                self.assertEqual(vm001(board("+12V", [("3", name, "input", "SIG")], value="TPS62130")), [])

    def test_pipeline_records_a_detected_regulator(self):
        ctx = board("+12V", self.REG, value="XC6220B331MR")
        (reg,) = detect_topologies(ctx)["power_regulators"]
        self.assertEqual(reg["topology"], "LDO")
        self.assertEqual(ctx.regulator_refs, frozenset({"U1"}))
        self.assertEqual(vm001(ctx), [])

    def test_ic_with_an_internal_regulator_is_not_regulator_like(self):
        ctx = soc_with_internal_regulator()
        (reg,) = detect_topologies(ctx)["power_regulators"]
        self.assertEqual(reg["topology"], "ic_with_internal_regulator")
        self.assertEqual(ctx.regulator_refs, frozenset())
        self.assertFalse(vd._is_regulator_like(ctx, "U1"))


class CrossDomainOpenDrain(unittest.TestCase):
    """``needs_level_shifter`` reads an open-drain output at its pull-up rail: the reader must
    run from that rail or a higher one."""

    def _needs(self, pull_up, value="TPS62130", pin=("3", "PG", "open_collector", "SIG")):
        extra = {pull_up: [("R1", "2", "~", "passive")]} if pull_up else None
        ctx = board("+12V", [pin], sig_extra=[("R1", "1", "~", "passive")], parts=[res("R1")],
                    extra_nets=extra, value=value)
        if pull_up:
            ctx.known_power_rails.add(pull_up)
        pd = na._map_power_domains(ctx)["ic_power_rails"]
        (entry,) = [e for e in na._detect_cross_domain_signals(ctx, pd) if e["net"] == "SIG"]
        return entry["needs_level_shifter"]

    def test_power_good_pulled_above_its_reader_needs_a_shifter(self):
        self.assertTrue(self._needs("+5V"))

    def test_power_good_pulled_to_the_reader_rail_needs_none(self):
        self.assertFalse(self._needs("+3V3"))

    def test_power_good_pulled_below_its_reader_rail_needs_none(self):
        self.assertFalse(self._needs("+2V5"))

    def test_open_collector_output_pulled_to_the_reader_rail_needs_none(self):
        self.assertFalse(self._needs("+3V3", value="LM393", pin=("3", "OUT", "open_collector", "SIG")))

    def test_open_collector_output_with_no_pull_up_drives_nothing_high(self):
        self.assertFalse(self._needs(None, value="LM393", pin=("3", "OUT", "open_collector", "SIG")))

    def test_pull_up_to_a_rail_of_unknown_voltage_keeps_the_flag(self):
        self.assertTrue(self._needs("VAUX", value="LM393", pin=("3", "OUT", "open_collector", "SIG")))

    def test_push_pull_output_keeps_the_flag(self):
        self.assertTrue(self._needs("+3V3", value="LM393", pin=("3", "OUT", "output", "SIG")))

    def test_two_open_drain_outputs_on_one_net_need_none(self):
        # Neither part drives INT high: the pull-up alone sets its level.
        ctx = board("+12V", [("3", "PG", "open_collector", "INT")], parts=[res("R1")], value="TPS62130",
                    extra_nets={"INT": [("U2", "4", "~{INT}", "open_collector"), ("R1", "1", "~", "passive")],
                                "+5V": [("R1", "2", "~", "passive")]})
        ctx.known_power_rails.add("+5V")
        pd = na._map_power_domains(ctx)["ic_power_rails"]
        (entry,) = [e for e in na._detect_cross_domain_signals(ctx, pd) if e["net"] == "INT"]
        self.assertFalse(entry["needs_level_shifter"])


class CrossDomainDividedPullUp(unittest.TestCase):
    """``needs_level_shifter`` reads an open-drain output at the level its pull-up and pull-down
    hold, as VM-001 does; a level a pull-down lowers may exceed the reader's supply by 0.3 V."""

    def _board(self, pull_up=("+12V", "13k"), pull_down="5.11k", reader="+3V3",
               pin=("~{FLT}", "open_collector"), value="MCU", **pull_down_fields):
        rail, r_up = pull_up
        comps = [ic("U1", "TPS26600RHFT"), ic("U2", value),
                 {"reference": "R1", "type": "resistor", "value": r_up}]
        nets = {"+24V": [("U1", "1", "IN", "power_in")],
                reader: [("U2", "1", "VDD", "power_in")],
                "GND": [("U1", "2", "GND", "power_in"), ("U2", "2", "GND", "power_in")],
                "SIG": [("U1", "3", *pin), ("U2", "3", "PA0", "bidirectional"),
                        ("R1", "1", "~", "passive")]}
        nets.setdefault(rail, []).append(("R1", "2", "~", "passive"))
        if pull_down is not None:
            comps.append({"reference": "R2", "type": "resistor", "value": pull_down, **pull_down_fields})
            nets["SIG"].append(("R2", "1", "~", "passive"))
            nets["GND"].append(("R2", "2", "~", "passive"))
        return ctx_of(comps, nets, {"+24V", rail, reader, "GND"})

    def _verdicts(self, **board_args):
        """(needs_level_shifter, VM-001 reports the net)."""
        ctx = self._board(**board_args)
        pd = na._map_power_domains(ctx)["ic_power_rails"]
        (entry,) = [e for e in na._detect_cross_domain_signals(ctx, pd) if e["net"] == "SIG"]
        return entry["needs_level_shifter"], bool(vm001(ctx))

    def test_level_divided_to_the_reader_supply_needs_none(self):
        self.assertEqual(self._verdicts(), (False, False))          # 12 V over 13k / 5.11k = 3.39 V

    def test_divided_level_must_reach_the_reader_vih(self):
        for reader, pull_up, pull_down, needs in (
                ("+5V", ("+12V", "10k"), "4.1k", True),             # 3.49 V, VIH 3.5 V
                ("+5V", ("+12V", "10k"), "4.2k", False),            # 3.55 V
                ("+3V3", ("+5V", "10k"), "6.6k", True),             # 1.99 V, VIH 2.0 V
                ("+3V3", ("+5V", "10k"), "6.8k", False)):           # 2.02 V
            with self.subTest(reader=reader, pull_down=pull_down):
                self.assertEqual(self._verdicts(reader=reader, pull_up=pull_up, pull_down=pull_down)[0], needs)

    def test_reader_of_a_known_logic_family_has_its_own_vih(self):
        for value, reader, pull_down, needs in (
                ("74LVC1G97", "+5V", "5.11k", False),               # 3.39 V, VT+ about 3.04 V
                ("74HC04", "+5V", "5.11k", True),                   # 3.39 V, VIH 3.5 V
                ("74HC04", "+3V3", "2.9k", True)):                  # 2.19 V, VIH 2.31 V
            with self.subTest(value=value, reader=reader):
                self.assertEqual(self._verdicts(value=value, reader=reader, pull_down=pull_down)[0], needs)

    def test_without_the_pull_down_it_needs_a_shifter(self):
        self.assertEqual(self._verdicts(pull_down=None), (True, True))

    def test_divided_level_at_the_margin(self):
        self.assertEqual(self._verdicts(pull_up=("+12V", "7k"), pull_down="3k"), (False, False))     # 3.60 V
        self.assertEqual(self._verdicts(pull_up=("+12V", "10k"), pull_down="4.3k"), (True, True))    # 3.61 V

    def test_margin_is_0v3(self):
        for pull_down, needs in (("3.79k", False), ("3.87k", True)):   # 3.30 V and 3.35 V into 3.0 V
            with self.subTest(pull_down=pull_down):
                self.assertEqual(self._verdicts(reader="+3V0", pull_up=("+12V", "10k"),
                                                pull_down=pull_down)[0], needs)

    def test_level_divided_too_little_needs_a_shifter(self):
        self.assertEqual(self._verdicts(pull_down="10k"), (True, True))                              # 5.22 V

    def test_margin_never_exceeds_the_vm001_maximum(self):
        # 2.06 V into 1.8 V logic: within 0.3 V of the supply, above the 2.0 V maximum
        self.assertEqual(self._verdicts(pull_down="2.7k", reader="+1V8"), (True, True))

    def test_undivided_pull_up_gets_no_margin(self):
        self.assertEqual(self._verdicts(pull_up=("+3V6", "10k"), pull_down=None)[0], True)

    def test_pull_down_that_does_not_lower_the_level(self):
        for fields in ({"dnp": True}, {"pull_down": "DNP 5.11k"}, {"pull_down": ""}):
            with self.subTest(fields=fields):
                self.assertEqual(self._verdicts(**fields), (True, True))

    def test_push_pull_output_is_not_read_at_the_divided_level(self):
        self.assertEqual(self._verdicts(pin=("OUT", "output"))[0], True)


class OpenDrainLevel(unittest.TestCase):
    """An open-drain output sits at the level its pull-up and pull-down resistors set; a logic
    optocoupler's output is an open collector."""

    @staticmethod
    def _resistor(ref, value):
        return {"reference": ref, "type": "resistor", "value": value}

    def _power_good(self, pull_down="10k", **pull_down_fields):
        parts = [self._resistor("R1", "10k")]
        extra = {"+5V": [("R1", "2", "~", "passive")]}
        sig = [("R1", "1", "~", "passive")]
        if pull_down is not None:
            parts.append({**self._resistor("R2", pull_down), **pull_down_fields})
            sig.append(("R2", "1", "~", "passive"))
            extra["GND"] = [("R2", "2", "~", "passive")]
        ctx = board("+12V", [("3", "PG", "open_collector", "SIG")], sig_extra=sig, parts=parts,
                    extra_nets=extra, value="TPS54331")
        ctx.known_power_rails.add("+5V")
        return ctx

    def test_divided_open_drain_level_is_judged(self):
        self.assertEqual(vm001(self._power_good()), [])

    def test_undivided_open_drain_keeps_its_pull_up_level(self):
        (f,) = vm001(self._power_good(None))
        self.assertEqual((f["severity"], f["summary"]),
                         ("error", "Net SIG: 5.0V / 3.3V domain crossing without level shifter"))

    def test_unfitted_pull_down_does_not_lower_the_level(self):
        for fields in ({"dnp": True}, {"value": "DNP 10k"}):
            with self.subTest(fields=fields):
                (f,) = vm001(self._power_good(**fields))
                self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_valueless_divider_falls_back_to_the_pull_up_rail(self):
        (f,) = vm001(self._power_good(""))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def _opto(self, pull_up_rail):
        comps = [{"reference": "U5", "type": "ic", "value": "6N138", "lib_id": "Isolator:6N138"},
                 {"reference": "U6", "type": "ic", "value": "RP2040", "lib_id": "MCU_RaspberryPi:RP2040"},
                 self._resistor("R1", "470")]
        nets = {"+5V": [("U5", "8", "VCC", "power_in")],
                "+3V3": [("U6", "1", "IOVDD", "power_in")],
                "GND": [("U5", "5", "GND", "power_in"), ("U6", "2", "GND", "power_in")],
                "SIG": [("U5", "6", "VO2", "passive"), ("U6", "3", "GPIO2", "bidirectional"),
                        ("R1", "1", "~", "passive")]}
        nets[pull_up_rail].append(("R1", "2", "~", "passive"))
        return ctx_of(comps, nets, {"+5V", "+3V3", "GND"})

    def test_opto_output_pulled_to_the_lower_rail(self):
        self.assertEqual(vm001(self._opto("+3V3")), [])

    def test_opto_output_pulled_to_the_higher_rail_keeps_its_error(self):
        (f,) = vm001(self._opto("+5V"))
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")

    def test_opto_part_numbers_are_open_collector_only_where_cited(self):
        for value, expected in (("6N137", True), ("HCPL-2630", True), ("HCPL2730", True), ("H11L1", True),
                                ("HCPL-3120", False), ("HCPL-7800", False)):
            with self.subTest(value=value):
                self.assertEqual(bool(vd._OPTO_LOGIC_PN.search(value)), expected)


def parts_ctx(parts):
    """*parts*: ``(ref, value, lib_id, [(pin number, pin name, pin type, net), ...])``, all ICs;
    every net named ``+...`` or ``GND`` carries a power symbol."""
    comps, nets = [], {}
    for ref, value, lib_id, pins in parts:
        comps.append({"reference": ref, "type": "ic", "value": value, "lib_id": lib_id, "description": "",
                      "keywords": "", "mpn": "", "in_bom": True, "dnp": False, "on_board": True, "unit": 1,
                      "pin_nets": {p[0]: p[3] for p in pins}, "_unit_pins": {p[0] for p in pins}})
        for number, name, pin_type, net in pins:
            nets.setdefault(net, {"name": net, "pins": []})["pins"].append(
                {"component": ref, "pin_number": number, "pin_name": name, "pin_type": pin_type})
    for i, net in enumerate(sorted(n for n in nets if n.startswith("+") or n == "GND")):
        nets[net]["pins"].append({"component": f"#PWR{i:02d}", "pin_number": "1", "pin_name": net,
                                  "pin_type": "power_in"})
    return build_analysis_context(comps, nets, {}, no_connects=[], source="test")


def stm32(sig=(("10", "PA0", "bidirectional", "SIG"),)):
    return ("U9", "STM32F103C8T6", "MCU_ST_STM32F1:STM32F103C8Tx",
            [("1", "VDD", "power_in", "+3V3"), ("2", "VSS", "power_in", "GND"), *sig])


def atmega(pin_name):
    return ("U2", "ATmega328P-AU", "MCU_Microchip_ATmega:ATmega328P-AU",
            [("4", "VCC", "power_in", "+5V"), ("3", "GND", "power_in", "GND"),
             ("12", pin_name, "bidirectional", "SIG")])


class SupplyEnableAndBankReaders(unittest.TestCase):

    def assert_one_error(self, found, levels):
        (f,) = found
        self.assertEqual((f["severity"], f["summary"]),
                         ("error", f"Net SIG: {levels} domain crossing without level shifter"))

    def test_power_module_on_off_is_an_enable(self):
        # Murata MYMGK00504ERSR (A07): ON/OFF takes -0.3 to 6.3 V whatever VIN is.
        module = ("U2", "MYMGK00504ERSR", "Converter_DCDC:MYMGK00504ERSR",
                  [("1", "VIN", "power_in", "+12V"), ("2", "GND", "power_in", "GND"),
                   ("3", "ON/OFF", "input", "SIG"), ("4", "VOUT", "power_out", "+1V0")])
        self.assertEqual(vm001(parts_ctx([stm32(), module])), [])

    def test_mcu_pin_named_on_off_keeps_its_record(self):
        self.assert_one_error(vm001(parts_ctx([stm32(), atmega("ON/OFF")])), "5.0V / 3.3V")

    def test_mcu_pin_named_en_uvlo_keeps_its_record(self):
        self.assert_one_error(vm001(parts_ctx([stm32(), atmega("EN/UVLO")])), "5.0V / 3.3V")

    def test_comparator_vcco_is_not_its_io_supply(self):
        comparator = ("U1", "ADCMP600", "Comparator:ADCMP600",
                      [("1", "VCCI", "power_in", "+12V"), ("2", "VCCO", "power_in", "+2V5"),
                       ("3", "GND", "power_in", "GND"), ("4", "IN_N", "input", "VREF"),
                       ("5", "IN_P", "input", "INP"), ("6", "Q", "output", "QO")])
        dac = ("U2", "MCP4726A0", "Analog_DAC:MCP4726A0",
               [("1", "VDD", "power_in", "+5V"), ("3", "VSS", "power_in", "GND"), ("2", "VOUT", "output", "VREF")])
        self.assertEqual(vm001(parts_ctx([comparator, dac])), [])

    def test_fpga_bank_vcco_is_still_read(self):
        fpga = ("U1", "XC7Z020-1CLG400C", "FPGA_Xilinx_Zynq:XC7Z020-CLG400",
                [("1", "VCCO_34", "power_in", "+1V8"), ("2", "GND", "power_in", "GND"),
                 ("3", "VCCINT", "power_in", "+1V0"), ("4", "IO_L1P_T0_34", "bidirectional", "SIG")])
        inverter = ("U2", "74HC04", "74xx:74HC04",
                    [("14", "VCC", "power_in", "+3V3"), ("7", "GND", "power_in", "GND"), ("2", "1Y", "output", "SIG")])
        self.assert_one_error(vm001(parts_ctx([inverter, fpga])), "3.3V / 1.8V")

    def test_fpga_named_only_by_its_part_number_keeps_its_bank_level(self):
        fpga = ("U1", "XC7Z020-1CLG400C", "project:XC7Z020-CLG400",
                [("1", "VCCO_34", "power_in", "+1V8"), ("2", "GND", "power_in", "GND"),
                 ("3", "VCCINT", "power_in", "+1V0"), ("4", "IO_L1P_T0_34", "bidirectional", "SIG")])
        inverter = ("U2", "74HC04", "74xx:74HC04",
                    [("14", "VCC", "power_in", "+3V3"), ("7", "GND", "power_in", "GND"), ("2", "1Y", "output", "SIG")])
        self.assertTrue(vd._is_fpga({"lib_id": "project:XC7Z020-CLG400", "value": "XC7Z020-1CLG400C"}))
        self.assert_one_error(vm001(parts_ctx([inverter, fpga])), "3.3V / 1.8V")

    def test_battery_and_analog_supply_pins_are_supply_inputs(self):
        for name in ("VBATT", "VSUP", "VPWR", "AVIN", "PVIN", "VBAT", "VIN"):
            with self.subTest(name=name):
                self.assertTrue(vd._SUPPLY_INPUT_PIN.fullmatch(vd._compact_pin_name(name)))

    def test_supply_status_pin_is_a_signal_endpoint(self):
        # The supervisor's symbol types no power pin, so a supply-named pin is skipped as a supply.
        supervisor = ("U2", "SUP1", "legacy:SUP1",
                      [("1", "VDD", "input", "+5V"), ("2", "GND", "input", "GND"), ("3", "VDD_PG", "output", "SIG")])
        self.assert_one_error(vm001(parts_ctx([stm32(), supervisor])), "5.0V / 3.3V")

    def test_signed_input_named_like_a_supply_is_a_signal_endpoint(self):
        amplifier = ("U2", "AMP1", "legacy:AMP1",
                     [("1", "VDD", "input", "+1V8"), ("2", "GND", "input", "GND"), ("3", "VIN+", "input", "SIG")])
        self.assert_one_error(vm001(parts_ctx([stm32(), amplifier])), "3.3V / 1.8V")

    def test_supply_pin_of_an_untyped_symbol_is_still_no_endpoint(self):
        part = ("U2", "PART1", "legacy:PART1",
                [("1", "VDD", "input", "+5V"), ("2", "GND", "input", "GND"), ("3", "VBATT", "input", "SIG")])
        self.assertEqual(vm001(parts_ctx([stm32(), part])), [])


class TolerantInputs(unittest.TestCase):
    """An input that its data sheet rates above its own supply is not overdriven up to that rating."""

    ERROR = "Net SIG: {}V / {}V domain crossing without level shifter"

    def net(self, value, pin="A1", kind="input", drive="+5V", supply="+3V3", pull=None, peers=(), **part):
        """The findings on SIG: an output of U1 at *drive* into *pin* of U3 (*value*) at *supply*."""
        comps = [ic("U1", "LOGIC"), {**ic("U3", value), **part}, *(ic(r, v) for r, v, *_ in peers)]
        nets = {drive: [("U1", "1", "VCC", "power_in")], "GND": [("U1", "2", "GND", "power_in")],
                "SIG": [("U1", "3", "OUT", "output"), ("U3", "3", pin, kind)]}
        nets.setdefault(supply, []).append(("U3", "1", "VCC", "power_in"))
        for r, _, rail, name, t in peers:
            nets.setdefault(rail, []).append((r, "1", "VCC", "power_in"))
            nets["SIG"].append((r, "3", name, t))
        if pull:
            comps.append(res("R1"))
            nets["SIG"].append(("R1", "1", "~", "passive"))
            nets.setdefault(pull, []).append(("R1", "2", "~", "passive"))
        return vm001(ctx_of(comps, nets, {n for n in nets if n != "SIG"}))

    def assertCrossing(self, found, high, low):
        self.assertEqual([(f["severity"], f["summary"]) for f in found], [("error", self.ERROR.format(high, low))])

    def test_5v_into_a_rated_logic_family(self):
        for value in ("74LVC245", "74LVC1G08GM", "74LVC2G126", "74LVCH245APW", "74LVC06ABQ", "74LVC1G0832",
                      "74AHC125D", "SN74AHC1G125DBVR", "74AHC1GU04GW,125", "74VHC541", "MC74VHC1G14", "74LVX32MTCX",
                      "74LV125AN", "SN74LV245APWR", "SN74LVTH245APWR", "SN74LVT125", "74HC4050D", "CD74HC4050PWR",
                      "CD4050BDR", "CD4049UBE", "MC14050BCP", "4050"):
            with self.subTest(value=value):
                self.assertEqual(self.net(value), [])

    def test_5v_into_a_part_that_is_not_rated_for_it(self):
        for value in ("74HC125", "74HCT125", "74LV125", "74LV125D", "74LVC161", "74LVC1G3157", "74LVC1G66",
                      "74LVC4066D", "74LVC21", "74LVC2457", "74LVC1G079", "74AHCT125", "74AHC245", "74AHC4066", "74VHC245",
                      "74VHC4053AFT", "74LVX245", "74ALVC16245", "SN74LV1T34", "SN74LV4051A", "74LVTH2952",
                      "EPM3064ALC44", "XC9572-PC44", "XC9536XV", "XC2C256", "HEF4050B", "LM4050", "4050A", "40501",
                      "CD40500", "74HCT4050", "LVC Breakout", "MCU3V3"):
            with self.subTest(value=value):
                self.assertCrossing(self.net(value), "5.0", "3.3")

    def test_bare_4050_needs_a_logic_library_or_none(self):
        self.assertEqual(self.net("4050", lib_id="4xxx:4050"), [])
        self.assertCrossing(self.net("4050", lib_id="Reference_Voltage:LM4050"), "5.0", "3.3")

    def test_mpn_or_symbol_names_a_part_without_a_value(self):
        self.assertEqual(self.net("", mpn="74LVC125APW"), [])
        self.assertEqual(self.net("", lib_id="74xx:74LVC125"), [])

    def test_mpn_of_another_logic_part_speaks_against_the_value(self):
        self.assertCrossing(self.net("74LVC245", mpn="SN74HC245N"), "5.0", "3.3")
        self.assertEqual(self.net("74LVC245", mpn="74LVC245APW"), [])

    def test_rating_does_not_depend_on_the_supply(self):
        self.assertEqual(self.net("74LVC1G08", drive="+3V3", supply="+1V8"), [])

    def test_above_the_rating_is_still_an_error(self):
        for value, drive in (("74LVC245", "+6V"), ("74AHC125", "+12V"), ("XC9572XL", "+6V"), ("CD4050B", "+24V")):
            with self.subTest(value=value):
                self.assertCrossing(self.net(value, drive=drive), f"{float(drive[1:-1])}", "3.3")
        self.assertEqual(self.net("CD4050B", drive="+12V"), [])

    def test_pull_up_above_the_rating_is_still_an_error(self):
        self.assertEqual(self.net("74LVC245", pull="+5V"), [])
        self.assertCrossing(self.net("74LVC245", pull="+12V"), "5.0", "3.3")

    def test_pin_types_that_can_read(self):
        for pin, kind in (("A0", "tri_state"), ("B7", "tri_state"), ("2A", "bidirectional"), ("D", "passive"),
                          ("~{OE}", "bidirectional"), ("CLK", "passive"), ("", "input")):
            with self.subTest(pin=pin, kind=kind):
                self.assertEqual(self.net("74LVC245", pin=pin, kind=kind), [])

    def test_output_pulled_above_its_supply_is_still_an_error(self):
        for value in ("74LVC125", "74AHC125", "CD4050B"):
            for pin, kind in (("Y", "output"), ("1Y", "tri_state"), ("Q0", "bidirectional"), ("Y", "input"),
                              ("O3", "tri_state"), ("", "tri_state"), ("~", "passive")):
                with self.subTest(value=value, pin=pin, kind=kind):
                    self.assertCrossing(self.net(value, pin=pin, kind=kind, pull="+5V"), "5.0", "3.3")

    def test_output_that_the_symbol_does_not_type_as_one_is_still_an_error(self):
        for value, pin, kind in (("74AHC244", "B0", "tri_state"), ("74LVC244", "1B1", "tri_state"),
                                 ("74LVC244", "O0a", "input"), ("CD4049UBE", "G", "input"), ("4050", "L", "input")):
            with self.subTest(value=value, pin=pin, kind=kind):
                self.assertCrossing(self.net(value, pin=pin, kind=kind, pull="+5V"), "5.0", "3.3")
        for value, pin, kind in (("74LVC2G157", "G", "input"), ("SN74LV245APWR", "B0", "tri_state"),
                                 ("74LVC16245A", "1B1", "tri_state"), ("CD4050B", "F", "input")):
            with self.subTest(value=value, pin=pin, kind=kind):
                self.assertEqual(self.net(value, pin=pin, kind=kind, pull="+5V"), [])

    def test_tri_state_type_on_a_buffer_or_flip_flop_input(self):
        """A, C and D are inputs whatever their type; B is the output of a buffer drawn from A to B."""
        for value, pin in (("74LVC1G125", "A"), ("74LVC125", "1A"), ("74LVC244", "1A1"), ("74LVC1G79", "D"),
                           ("74LVC374", "D0"), ("74LVC1G79", "C"), ("74LVC245", "A0"), ("74LVC245", "B0")):
            with self.subTest(value=value, pin=pin):
                self.assertEqual(self.net(value, pin=pin, kind="tri_state"), [])
        for value, pin in (("74LVC1G125", "B"), ("74LVC125", "1B"), ("74LVC244", "1B1"), ("74LVC1G125", "Y"),
                           ("74LVC374", "Q0"), ("74LVC374", "O0")):
            with self.subTest(value=value, pin=pin):
                self.assertCrossing(self.net(value, pin=pin, kind="tri_state", pull="+5V"), "5.0", "3.3")

    def test_another_input_on_the_net_is_still_overdriven(self):
        found = self.net("74LVC245", peers=[("U4", "MCU3V3", "+3V3", "PA0", "input")])
        self.assertCrossing(found, "5.0", "3.3")

    def test_a_rated_part_at_5v_still_overdrives_a_3v3_input(self):
        self.assertCrossing(self.net("MCU3V3", drive="+5V",
                                     peers=[("U4", "74AHC125", "+5V", "Y", "output")]), "5.0", "3.3")

    def test_weak_drive_into_a_rated_input_is_still_a_warning(self):
        for value in ("74LVC245", "74AHC125", "CD4050B"):
            with self.subTest(value=value):
                (f,) = self.net(value, drive="+3V3", supply="+5V")
                self.assertEqual((f["severity"], f["summary"]), ("warning", self.ERROR.format("5.0", "3.3")))

    def test_cpld_with_5v_tolerant_pins(self):
        for value in ("XC9572XL-VQ64", "XC95288XL-10TQG144C", "XCR3032XL-VQ44", "LC4032V-75TN48C", "LC4256ZE-XXTN100"):
            for pin, kind in (("IO3", "bidirectional"), ("A12", "passive"), ("GCK1", "input")):
                with self.subTest(value=value, pin=pin):
                    self.assertEqual(self.net(value, pin=pin, kind=kind), [])

    def test_cpld_outputs_are_not_covered(self):
        for pin, kind in (("TDO", "passive"), ("IO3", "output")):
            with self.subTest(pin=pin):
                self.assertCrossing(self.net("XC9572XL-VQ64", pin=pin, kind=kind, pull="+5V"), "5.0", "3.3")

    def test_ispmach_4000_needs_a_3v3_bank(self):
        for supply, level in (("+2V5", "2.5"), ("+1V8", "1.8")):
            with self.subTest(supply=supply):
                self.assertCrossing(self.net("LC4256ZE", pin="A12", kind="passive", supply=supply), "5.0", level)
        two_banks = ctx_of([ic("U1", "LOGIC"), ic("U3", "LC4256ZE")], {
            "+5V": [("U1", "1", "VCC", "power_in")], "+3V3": [("U3", "1", "VCCO0", "power_in")],
            "+1V8": [("U3", "2", "VCCO1", "power_in")],
            "SIG": [("U1", "3", "OUT", "output"), ("U3", "3", "A12", "passive")]}, {"+5V", "+3V3", "+1V8"})
        self.assertEqual([f["severity"] for f in vm001(two_banks)], ["error"])


if __name__ == "__main__":
    unittest.main()
