"""ESD credit at connectors: the USB VBUS and data-line checks and EMC IO-001 know the clamp parts
that protection-device detection knows, and credit one only for the lines it sits on."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from emc_rules import check_connector_filtering  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_usb_compliance  # noqa: E402


def _usb_checks(parts, data_pins=True, data_names=("D-", "D+"), pin_names=None, **part_fields):
    """USB check statuses and UC-002 count for J1. *parts*: ref -> (type, value, lib_id, {pin: net});
    "U1#2" is a second part that has the reference U1. *pin_names*: ref -> {pin: name}."""
    conn = {"1": "VBUS", "4": "GND"}
    names = {"1": "VBUS", "2": data_names[0], "3": data_names[1], "4": "GND"}
    if data_pins:
        conn.update({"2": "USB_DM", "3": "USB_DP"})
    wiring = dict({"J1": ("connector", "USB_B_Micro", "Connector:USB_B_Micro", conn)}, **parts)
    components, nets = [], {}
    for key, (ctype, value, lib_id, pins) in wiring.items():
        ref = key.split("#")[0]
        own_names = names if ref == "J1" else (pin_names or {}).get(key, {})
        comp = {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id, "footprint": "",
                "description": "", "keywords": "", "mpn": "", "dnp": False, "on_board": True,
                "pins": [{"number": n, "name": own_names.get(n, "~"), "type": "passive"}
                         for n in pins]}
        if ref != "J1":
            comp.update(part_fields)
        components.append(comp)
        for num, net in pins.items():
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                  "labels": []})["pins"].append(
                {"component": ref, "pin_number": num, "pin_type": "passive",
                 "pin_name": own_names.get(num, "~")})
    ctx = build_analysis_context(components, nets, {}, known_power_rails={"VBUS", "GND", "+3V3"})
    result = analyze_usb_compliance(ctx, {})
    checks = result["connectors"][0]["checks"]
    return (checks["vbus_esd_protection"], checks["usb_esd_ic"],
            sum(f["rule_id"] == "UC-002" for f in result.get("findings", [])))


class UsbEsdCredit(unittest.TestCase):
    def test_array_known_by_part_number_protects_vbus_and_data(self):
        pins = {"1": "USB_DP", "2": "GND", "3": "USB_DM", "5": "VBUS"}
        self.assertEqual(_usb_checks({"U1": ("ic", "SRV05-4", "Lib:SRV05-4", pins)}), ("pass", "pass", 0))

    def test_tvs_on_vbus_alone_leaves_the_data_lines_bare(self):
        self.assertEqual(_usb_checks({"D1": ("diode", "PESD5V0S1BL", "Diode:PESD5V0S1BL", {"1": "VBUS", "2": "GND"})}),
                         ("pass", "info", 0))

    def test_tvs_on_vbus_counts_where_the_connector_has_no_data_net(self):
        self.assertEqual(_usb_checks({"D1": ("diode", "PESD5V0S1BL", "Diode:PESD5V0S1BL",
                                             {"1": "VBUS", "2": "GND"})}, data_pins=False),
                         ("pass", "pass", 0))

    def test_data_pins_by_other_names_keep_vbus_from_counting(self):
        for minus, plus in (("DN1", "DP1"), ("D-B", "D+B"), ("D_{A}-", "D_{A}+"), ("A7/DN1", "A6/DP1"),
                            ("DA-", "DA+"), ("D-_A", "D+_A"), ("USBDN", "USBDP"), ("D1-", "D1+")):
            with self.subTest(plus):
                on_vbus = {"D1": ("diode", "PESD5V0S1BL", "Diode:PESD5V0S1BL", {"1": "VBUS", "2": "GND"})}
                self.assertEqual(_usb_checks(on_vbus, data_names=(minus, plus)), ("pass", "info", 0))
                on_data = {"U1": ("ic", "SRV05-4", "Lib:SRV05-4", {"1": "USB_DP", "2": "GND", "3": "USB_DM"})}
                self.assertEqual(_usb_checks(on_data, data_names=(minus, plus)), ("fail", "pass", 1))

    def test_other_pins_are_no_data_pins(self):
        on_vbus = {"D1": ("diode", "PESD5V0S1BL", "Diode:PESD5V0S1BL", {"1": "VBUS", "2": "GND"})}
        for names in (("RX1-", "TX1+"), ("SBU1", "ID"), ("D1", "D2"), ("DETECT", "-")):
            with self.subTest(names):
                self.assertEqual(_usb_checks(on_vbus, data_names=names), ("pass", "pass", 0))

    def test_array_behind_the_series_resistors_protects_the_data_lines(self):
        parts = {"R1": ("resistor", "22", "Device:R", {"1": "USB_DP", "2": "DP_R"}),
                 "R2": ("resistor", "22", "Device:R", {"1": "USB_DM", "2": "DM_R"}),
                 "U1": ("ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6", {"1": "DP_R", "2": "GND", "3": "DM_R"})}
        self.assertEqual(_usb_checks(parts), ("fail", "pass", 1))

    def test_array_behind_a_resistor_that_is_not_fitted_does_not(self):
        for value in ("DNP", "22 DNP"):
            parts = {"R1": ("resistor", value, "Device:R", {"1": "USB_DP", "2": "DP_R"}),
                     "U1": ("ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6", {"1": "DP_R", "2": "GND"})}
            self.assertEqual(_usb_checks(parts)[1], "info", value)

    def test_clamp_that_is_not_fitted_protects_nothing(self):
        pins = {"1": "USB_DP", "2": "GND", "3": "USB_DM", "5": "VBUS"}
        for fields in ({"dnp": True}, {"value": "NA(SRV05-4)"}):
            self.assertEqual(_usb_checks({"U1": ("ic", "SRV05-4", "Lib:SRV05-4", pins)}, **fields),
                             ("fail", "info", 1), fields)

    def test_array_behind_a_pull_up_resistor_does_not(self):
        parts = {"R1": ("resistor", "1k5", "Device:R", {"1": "USB_DP", "2": "PULLUP_EN"}),
                 "U1": ("ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6", {"1": "PULLUP_EN", "2": "GND"})}
        self.assertEqual(_usb_checks(parts)[1], "info")

    def test_tvs_on_the_pull_up_supply_does_not(self):
        parts = {"R1": ("resistor", "0", "Device:R", {"1": "USB_DP", "2": "+3V3"}),
                 "D1": ("diode", "PESD3V3S1BL", "Diode:PESD3V3S1BL", {"1": "+3V3", "2": "GND"})}
        self.assertEqual(_usb_checks(parts)[1], "info")

    def test_clamp_does_not_borrow_the_pins_of_a_part_that_shares_its_reference(self):
        own = {n: "uuid" for n in "123456"}
        clamp = ("ic", "TPD4E1B06DCKR", "Lib:TPD4E1B06DCKR", {"1": "SIG_A", "3": "GND", "4": "SIG_B"})
        adc = ("ic", "ADS1298IPAGR", "Lib:ADS1298IPAGR", {"34": "USB_DP", "43": "USB_DM"})
        self.assertEqual(_usb_checks({"U1": clamp, "U1#2": adc}, pin_uuids=own)[1], "info")
        on_data = clamp[:3] + ({"1": "USB_DP", "3": "GND", "4": "USB_DM"},)
        elsewhere = adc[:3] + ({"34": "SIG_A", "43": "SIG_B"},)
        self.assertEqual(_usb_checks({"U1": on_data, "U1#2": elsewhere}, pin_uuids=own)[1], "pass")

    def test_clamp_on_the_data_lines_counts_beside_a_part_with_its_reference_and_pin_numbers(self):
        clamp = ("ic", "SRV05-4", "Lib:SRV05-4", {"1": "USB_DP", "2": "GND", "3": "USB_DM"})
        other = ("ic", "LM358", "Lib:LM358", {"1": "SIG_A", "2": "SIG_B", "3": "SIG_C"})
        own = {n: "uuid" for n in "123"}
        for parts in ({"U1": clamp, "U1#2": other}, {"U1": other, "U1#2": clamp}):
            self.assertEqual(_usb_checks(parts, pin_uuids=own)[1], "pass")

    def test_clamp_does_not_borrow_a_pin_with_the_number_of_its_own(self):
        clamp = ("ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6",
                 {"1": "SIG_A", "2": "GND", "3": "SIG_B", "4": "SIG_B", "5": "+3V3", "6": "SIG_A"})
        bridge = ("ic", "CH340C", "Interface_USB:CH340C", {"1": "GND", "5": "USB_DP", "6": "USB_DM"})
        clamp_names = {"1": "I/O1", "2": "GND", "3": "I/O2", "4": "I/O2", "5": "VBUS", "6": "I/O1"}
        bridge_names = {"1": "GND", "5": "UD+", "6": "UD-"}
        for first, second, pin_names in (
                (clamp, bridge, {"U1": clamp_names, "U1#2": bridge_names}),
                (bridge, clamp, {"U1": bridge_names, "U1#2": clamp_names})):
            self.assertEqual(_usb_checks({"U1": first, "U1#2": second}, pin_names=pin_names,
                                         pin_uuids={n: "uuid" for n in "123456"})[1], "info")

    def test_clamp_with_stacked_pins_counts(self):
        # pin_uuids keeps the stacked number as the file writes it; pins and nets list each contact
        clamp = ("ic", "USBLC6-2SC6", "Lib:USBLC6-2SC6",
                 {"1": "USB_DP", "6": "USB_DP", "3": "USB_DM", "4": "USB_DM", "2": "GND"})
        self.assertEqual(_usb_checks({"U1": clamp}, pin_uuids={"[1,6]": "a", "[3,4]": "b", "2": "c"})[1], "pass")

    def test_clamp_whose_symbol_lists_only_some_pins_counts(self):
        clamp = ("ic", "SRV05-4", "Lib:SRV05-4", {"1": "USB_DP", "2": "GND", "3": "USB_DM"})
        self.assertEqual(_usb_checks({"U1": clamp}, pin_uuids={"2": "uuid"})[1], "pass")

    def test_clamp_without_a_pin_list_still_counts(self):
        clamp = ("ic", "SRV05-4", "Lib:SRV05-4", {"1": "USB_DP", "2": "GND", "3": "USB_DM"})
        self.assertEqual(_usb_checks({"U1": clamp})[1], "pass")
        self.assertEqual(_usb_checks({"U1": clamp}, pin_uuids={})[1], "pass")

    def test_schottky_on_an_esd_symbol_does_not(self):
        parts = {"D1": ("diode", "BAT54S", "Diode:ESD9B5.0ST5G", {"1": "USB_DP", "2": "GND"})}
        self.assertEqual(_usb_checks(parts)[1], "info")

    def test_array_typed_other_counts_by_its_value(self):
        pins = {"1": "USB_DP", "2": "USB_DM", "3": "GND", "5": "VBUS"}
        self.assertEqual(_usb_checks({"X1": ("other", "TPD4E05U06", "Lib:X", pins)}), ("pass", "pass", 0))
        self.assertEqual(_usb_checks({"X1": ("other", "TPD4207F", "Lib:X", pins)}), ("fail", "info", 1))

    def test_motor_driver_and_level_translator_are_no_clamps(self):
        for value in ("TPD4207F", "IP4856CX25"):
            pins = {"1": "USB_DP", "2": "USB_DM", "3": "VBUS", "4": "GND"}
            self.assertEqual(_usb_checks({"U1": ("ic", value, "Lib:X", pins)}), ("fail", "info", 1), value)


def _fp(ref, value, nets, x=0.0, library="Lib:X", **extra):
    return dict({"reference": ref, "value": value, "x": x, "y": 0.0, "library": library,
                 "pad_nets": {str(i): {"net": n} for i, n in enumerate(nets, 1)}}, **extra)


def _io001(*parts):
    conn = _fp("J1", "RJ45", ["CAN_H", "CAN_L", "+12V", "GND"], library="Connector_RJ:RJ45")
    pcb = {"footprints": [conn, *parts]}
    return [(f["components"], f["severity"]) for f in check_connector_filtering(pcb, None)
            if f["rule_id"] == "IO-001"]


REPORTED = [(["J1"], "error")]


class ConnectorFiltering(unittest.TestCase):
    def test_clamp_known_by_part_number_on_the_connector_line_counts(self):
        for value in ("NUP2105L", "SM712", "SRV05-4"):
            self.assertEqual(_io001(_fp("D1", value, ["CAN_H", "CAN_L", "GND"], x=10.0)), [], value)

    def test_it_must_be_within_reach(self):
        self.assertEqual(_io001(_fp("D1", "NUP2105L", ["CAN_H", "CAN_L", "GND"], x=30.0)), REPORTED)

    def test_clamp_on_the_supply_does_not(self):
        self.assertEqual(_io001(_fp("D1", "SMAJ12A", ["+12V", "GND"], x=5.0)), REPORTED)

    def test_clamp_of_the_neighbouring_port_does_not(self):
        self.assertEqual(_io001(_fp("U1", "SRV05-4", ["USB_DP", "USB_DM", "GND"], x=5.0)), REPORTED)

    def test_clamp_to_a_return_or_between_two_lines_counts(self):
        for nets in (["CAN_H", "GND"], ["CAN_H", "+12V"], ["CAN_H", "+5V"], ["CAN_H", "CAN_L"]):
            self.assertEqual(_io001(_fp("D1", "SMAJ24CA", nets, x=5.0)), [], nets)

    def test_clamp_to_a_net_off_the_connector_does_not(self):
        for other in ("Net-(Q1-D)", "Net-(R5-Pad1)"):
            self.assertEqual(_io001(_fp("D1", "SMAJ45A", ["CAN_H", other], x=5.0)), REPORTED, other)

    def test_clamp_on_a_panel_boards_supply_does_not(self):
        conn = _fp("J1", "Conn_01x04", ["Board_27-+3.3V", "Board_27-SDA", "Board_27-GND"])
        def reported(nets):
            pcb = {"footprints": [conn, _fp("D2", "SMAJ6.0CA", nets, x=5.0)]}
            return [f["components"] for f in check_connector_filtering(pcb, None)]
        self.assertEqual(reported(["Board_27-+3.3V", "Board_27-GND"]), [["J1"]])
        self.assertEqual(reported(["Board_27-SDA", "Board_27-GND"]), [])

    def test_clamp_that_shares_only_the_spice_ground_does_not(self):
        conn = _fp("J1", "Screw_Terminal_01x02", ["VCC", "0"])
        pcb = {"footprints": [conn, _fp("D1", "PSM712-LF-T7", ["Net-(Q1-G)", "Net-(Q1-G)", "0"], x=5.0)]}
        self.assertEqual([f["components"] for f in check_connector_filtering(pcb, None)], [["J1"]])

    def test_connector_named_ip4_is_no_clamp(self):
        conn = _fp("CN1", "iP4", ["DSI_CLK_P", "DSI_CLK_N", "GND"])
        self.assertEqual([f["components"] for f in check_connector_filtering({"footprints": [conn]}, None)],
                         [["CN1"]])
        conn["value"] = "FPC"
        clamp = _fp("D1", "IP4283CZ10", ["DSI_CLK_P", "DSI_CLK_N", "GND"], x=5.0)
        self.assertEqual(check_connector_filtering({"footprints": [conn, clamp]}, None), [])

    def test_clamp_that_is_not_fitted_does_not(self):
        for value, extra in (("NUP2105L", {"dnp": True}), ("NA(NUP2105L)", {})):
            self.assertEqual(_io001(_fp("D1", value, ["CAN_H", "CAN_L", "GND"], x=10.0, **extra)), REPORTED)

    def test_part_named_esd_counts_within_reach_whatever_its_nets(self):
        self.assertEqual(_io001(_fp("D1", "PESD5V0S1BL", ["OTHER", "GND"], x=10.0)), [])


if __name__ == "__main__":
    unittest.main()
