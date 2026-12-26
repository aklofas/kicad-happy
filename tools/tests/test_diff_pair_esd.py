# tools/tests/test_diff_pair_esd.py
"""A differential pair's ESD credit comes from protection parts on each leg (TVS/ESD diodes and
arrays, varistors); an MCU, bridge or clock buffer wired to both lines is the protected device."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from schematic.net_analysis import _detect_differential_pairs  # noqa: E402


def _comp(ref, ctype, value, lib_id, pins=()):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id,
            "pins": [{"number": n, "name": nm, "type": t} for n, nm, t in pins]}


def _pairs(components, nets):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(components, full, {}, known_power_rails={"+5V", "VBUS"})
    return {(p["positive"], p["negative"]): p for p in _detect_differential_pairs(ctx)}


MCU = _comp("U1", "ic", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx",
            [("1", "PA12", "bidirectional"), ("2", "PA11", "bidirectional"), ("3", "VSS", "power_in"),
             ("4", "PA0", "bidirectional"), ("5", "PA1", "bidirectional")])
USBLC6 = _comp("U_esd", "ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6",
               [("1", "I/O1", "passive"), ("2", "GND", "passive"), ("3", "I/O2", "passive"),
                ("5", "VBUS", "passive")])
CH340 = _comp("U2", "ic", "CH340G", "Interface_USB:CH340G",
              [("5", "UD+", "bidirectional"), ("6", "UD-", "bidirectional"), ("1", "GND", "power_in"),
               ("2", "TXD", "output")])


def _usb(extra_dp=(), extra_dm=(), extra_gnd=()):
    return {"USB_D+": [("U1", "1", "PA12", "bidirectional"), *extra_dp],
            "USB_D-": [("U1", "2", "PA11", "bidirectional"), *extra_dm],
            "GND": [("U1", "3", "VSS", "power_in"), *extra_gnd],
            "LED": [("U1", "4", "PA0", "bidirectional")],
            "BOOT": [("U1", "5", "PA1", "bidirectional")]}


class DiffPairEsdCredit(unittest.TestCase):
    def test_esd_array_on_both_legs_is_credited_mcu_is_not(self):
        nets = _usb([("U_esd", "1", "I/O1", "passive")], [("U_esd", "3", "I/O2", "passive")],
                    [("U_esd", "2", "GND", "passive")])
        nets["VBUS"] = [("U_esd", "5", "VBUS", "passive")]
        p = _pairs([MCU, USBLC6], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U_esd"])

    def test_mcu_and_usb_bridge_only_are_not_protection(self):
        nets = _usb([("U2", "5", "UD+", "bidirectional")], [("U2", "6", "UD-", "bidirectional")],
                    [("U2", "1", "GND", "power_in")])
        p = _pairs([MCU, CH340], nets)[("USB_D+", "USB_D-")]
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)
        self.assertEqual(p["shared_ics"], ["U1", "U2"])

    def test_one_tvs_diode_per_leg_is_credited(self):
        d1 = _comp("D1", "diode", "ESD5Z5.0T1G", "Diode:ESD5Zxx", [("1", "K", "passive"), ("2", "A", "passive")])
        d2 = _comp("D2", "diode", "ESD5Z5.0T1G", "Diode:ESD5Zxx", [("1", "K", "passive"), ("2", "A", "passive")])
        nets = _usb([("D1", "1", "K", "passive")], [("D2", "1", "K", "passive")],
                    [("D1", "2", "A", "passive"), ("D2", "2", "A", "passive")])
        p = _pairs([MCU, d1, d2], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["D1", "D2"])

    def _diode_per_leg(self, value, lib_id, **fields):
        ds = [dict(_comp(r, "diode", value, lib_id, [("1", "K", "passive"), ("2", "A", "passive")]), **fields)
              for r in ("D1", "D2")]
        nets = _usb([("D1", "1", "K", "passive")], [("D2", "1", "K", "passive")],
                    [("D1", "2", "A", "passive"), ("D2", "2", "A", "passive")])
        return _pairs([MCU, *ds], nets)[("USB_D+", "USB_D-")]["has_esd"]

    def test_tvs_series_or_description_per_leg_is_credited(self):
        self.assertTrue(self._diode_per_leg("SMF5.0A", "Device:D"))
        self.assertTrue(self._diode_per_leg("SM6T6V8A", "Device:D"))
        self.assertTrue(self._diode_per_leg("D", "Device:D", description="TVS diode"))

    def test_rectifier_per_leg_is_not_credited(self):
        self.assertFalse(self._diode_per_leg("BAT54", "Diode:BAT54"))
        self.assertFalse(self._diode_per_leg("SD103AWS", "Diode:1.5KExxA", description="Schottky Barrier Diode"))

    def test_tvs_on_one_leg_only_is_not_credited(self):
        d1 = _comp("D1", "diode", "ESD5Z5.0T1G", "Diode:ESD5Zxx", [("1", "K", "passive"), ("2", "A", "passive")])
        nets = _usb([("D1", "1", "K", "passive")], (), [("D1", "2", "A", "passive")])
        p = _pairs([MCU, d1], nets)[("USB_D+", "USB_D-")]
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_usb_filter_with_esd_clamps_between_connector_and_mcu_is_credited(self):
        # USBUF02W6 (ST): series filter with clamps; its connector-side nets carry no pair suffix.
        filt = _comp("U5", "ic", "USBUF02W6", "project_library:USBUF",
                     [("1", "D1", "bidirectional"), ("2", "GND", "power_in"), ("3", "D2", "bidirectional"),
                      ("4", "D3", "bidirectional"), ("6", "D4", "bidirectional")])
        nets = _usb([("U5", "6", "D4", "bidirectional")], [("U5", "4", "D3", "bidirectional")],
                    [("U5", "2", "GND", "power_in")])
        nets["USB_M"] = [("U5", "3", "D2", "bidirectional")]
        nets["USB_P"] = [("U5", "1", "D1", "bidirectional")]
        p = _pairs([MCU, filt], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U5"])

    def test_usbulc6_array_is_credited_by_name(self):
        # USBULC6-2M6 (ST): its name does not contain "usblc", and its VBUS pin carries a cap.
        arr = _comp("U3", "ic", "USBULC6-2M6", "libs:USBULC6-2M6",
                    [("1", "1", "unspecified"), ("2", "2", "unspecified"), ("3", "3", "unspecified"),
                     ("4", "4", "unspecified"), ("5", "5", "unspecified"), ("6", "6", "unspecified")])
        cap = _comp("C10", "capacitor", "100n", "Device:C", [("1", "~", "passive"), ("2", "~", "passive")])
        nets = _usb([("U3", "4", "4", "unspecified")], [("U3", "6", "6", "unspecified")],
                    [("U3", "2", "2", "unspecified"), ("C10", "2", "~", "passive")])
        nets["USBC_D+"] = [("U3", "3", "3", "unspecified")]
        nets["USBC_D-"] = [("U3", "1", "1", "unspecified")]
        nets["__unnamed_0"] = [("U3", "5", "5", "unspecified"), ("C10", "1", "~", "passive")]
        p = _pairs([MCU, arr, cap], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U3"])

    def test_unnamed_array_with_open_vp_pin_is_credited(self):
        # AOZ8904-style four-line array: VP left on an unnamed net no other part touches.
        arr = _comp("U4", "ic", "ARRAY4", "custom:ARRAY4",
                    [("1", "CH1", "bidirectional"), ("2", "VN", "unspecified"), ("3", "CH2", "bidirectional"),
                     ("4", "CH3", "bidirectional"), ("5", "VP", "unspecified"), ("6", "CH4", "bidirectional")])
        nets = {"TRD0_P": [("U4", "1", "CH1", "bidirectional")],
                "TRD0_N": [("U4", "3", "CH2", "bidirectional")],
                "TRD1_P": [("U4", "4", "CH3", "bidirectional")],
                "TRD1_N": [("U4", "6", "CH4", "bidirectional")],
                "GND": [("U4", "2", "VN", "unspecified")],
                "__unnamed_98": [("U4", "5", "VP", "unspecified")]}
        pairs = _pairs([arr], nets)
        for key in (("TRD0_P", "TRD0_N"), ("TRD1_P", "TRD1_N")):
            self.assertTrue(pairs[key]["has_esd"], key)
            self.assertEqual(pairs[key]["esd_protection"], ["U4"])

    def test_spice_source_on_a_pair_is_not_protection(self):
        # A Simulation_SPICE:VSIN typed varistor (as older outputs have it) is a source.
        srcs = [dict(_comp(r, "varistor", "VSIN", "Simulation_SPICE:VSIN",
                           [("1", "~", "passive"), ("2", "~", "passive")]), in_bom=False)
                for r in ("V1", "V2")]
        nets = {"VOUTL+": [("V1", "1", "~", "passive")], "VOUTL-": [("V2", "1", "~", "passive")],
                "GND": [("V1", "2", "~", "passive"), ("V2", "2", "~", "passive")]}
        p = _pairs(srcs, nets)[("VOUTL+", "VOUTL-")]
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def _usblc6_pair(self, **flags):
        nets = _usb([("U_esd", "1", "I/O1", "passive")], [("U_esd", "3", "I/O2", "passive")],
                    [("U_esd", "2", "GND", "passive")])
        nets["VBUS"] = [("U_esd", "5", "VBUS", "passive")]
        return _pairs([MCU, dict(USBLC6, **flags)], nets)[("USB_D+", "USB_D-")]

    def test_dnp_clamp_in_the_bom_is_not_credited(self):
        p = self._usblc6_pair(dnp=True, in_bom=True, on_board=True)
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_fitted_clamp_on_a_bom_excluded_sheet_is_credited(self):
        p = self._usblc6_pair(dnp=False, in_bom=False, on_board=True)
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U_esd"])

    def _transceiver_pair(self, comp, a, b):
        nets = {"RS485+": [(comp["reference"], a, "A", "bidirectional")],
                "RS485-": [(comp["reference"], b, "B", "bidirectional")],
                "GND": [(comp["reference"], "5", "GND", "power_in")],
                "RX": [(comp["reference"], "1", "R", "output"), ("U1", "4", "PA0", "bidirectional")]}
        return _pairs([MCU, comp], nets)[("RS485+", "RS485-")]

    def test_rs485_transceiver_with_esd_rating_is_not_protection(self):
        thvd = dict(_comp("U5", "ic", "THVD1420DRLR", "Interface_UART:THVD1420D",
                          [("1", "R", "output"), ("2", "~{RE}", "input"), ("3", "DE", "input"),
                           ("4", "D", "input"), ("5", "GND", "power_in"), ("6", "A", "bidirectional"),
                           ("7", "B", "bidirectional"), ("8", "VCC", "power_in")]),
                    description="Half duplex RS-485/RS-422, 12 Mbps, 3V - 5.5V supply, ±12kV "
                                "electro-static discharge (ESD) protection, with receiver/driver "
                                "enable, 32 receiver drive capacity, SOIC-8")
        p = self._transceiver_pair(thvd, "6", "7")
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_can_transceiver_with_esd_protection_is_not_protection(self):
        tcan = dict(_comp("U6", "ic", "TCAN1042", "Interface_CAN_LIN:TCAN1042",
                          [("1", "R", "output"), ("2", "GND", "power_in"), ("3", "VCC", "power_in"),
                           ("4", "TXD", "input"), ("5", "VIO", "power_in"), ("6", "CANL", "bidirectional"),
                           ("7", "CANH", "bidirectional"), ("8", "STB", "input")]),
                    description="CAN transceiver with ESD protection")
        nets = {"CAN_P": [("U6", "7", "CANH", "bidirectional")],
                "CAN_N": [("U6", "6", "CANL", "bidirectional")],
                "GND": [("U6", "2", "GND", "power_in")],
                "RX": [("U6", "1", "R", "output"), ("U1", "4", "PA0", "bidirectional")]}
        p = _pairs([MCU, tcan], nets)[("CAN_P", "CAN_N")]
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_array_described_as_esd_protection_is_credited(self):
        # No keyword in its name, and connector-side nets without a pair suffix: only the
        # description identifies it.
        arr = dict(_comp("U7", "ic", "XA2", "custom:XA2",
                         [("1", "IO1", "passive"), ("2", "GND", "passive"), ("3", "IO2", "passive"),
                          ("4", "IO3", "passive"), ("6", "IO4", "passive")]),
                   description="2-line ESD protection array")
        conn = _comp("J1", "connector", "USB_B", "Connector:USB_B",
                     [("2", "D-", "bidirectional"), ("3", "D+", "bidirectional")])
        nets = _usb([("U7", "4", "IO3", "passive")], [("U7", "6", "IO4", "passive")],
                    [("U7", "2", "GND", "passive")])
        nets["CONN1"] = [("U7", "1", "IO1", "passive"), ("J1", "3", "D+", "bidirectional")]
        nets["CONN2"] = [("U7", "3", "IO2", "passive"), ("J1", "2", "D-", "bidirectional")]
        p = _pairs([MCU, arr, conn], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U7"])

    def _four_line(self, ref, value, io_type):
        part = _comp(ref, "ic", value, "custom:" + value,
                     [("1", "GND", "passive"), ("2", "IO1", io_type), ("3", "IO2", io_type),
                      ("4", "IO3", io_type), ("5", "IO4", io_type)])
        nets = _usb([(ref, "2", "IO1", io_type)], [(ref, "3", "IO2", io_type)],
                    [(ref, "1", "GND", "passive")])
        nets["ETH_TX+"] = [(ref, "4", "IO3", io_type)]
        nets["ETH_TX-"] = [(ref, "5", "IO4", io_type)]
        return _pairs([MCU, part], nets)

    def test_unnamed_array_with_only_ground_and_pair_lines_is_credited(self):
        pairs = self._four_line("U3", "BDFN3310A056R", "passive")
        for key in (("USB_D+", "USB_D-"), ("ETH_TX+", "ETH_TX-")):
            self.assertTrue(pairs[key]["has_esd"], key)
            self.assertEqual(pairs[key]["esd_protection"], ["U3"])

    def test_clock_buffer_with_output_pins_is_not_credited(self):
        # Same topology, but the part drives its pair pins: a fan-out buffer, not a clamp.
        pairs = self._four_line("U4", "SY75602", "output")
        for key in (("USB_D+", "USB_D-"), ("ETH_TX+", "ETH_TX-")):
            self.assertFalse(pairs[key]["has_esd"], key)
            self.assertNotIn("esd_protection", pairs[key])

    def _switch_pair(self, comp, steered=True):
        r = comp["reference"]
        nets = _usb([(r, "1", "D+", "bidirectional")], [(r, "2", "D-", "bidirectional")],
                    [(r, "3", "GND", "power_in")])
        if steered:
            nets["LED"].append((r, "4", "SEL", "input"))
        return _pairs([MCU, comp], nets)[("USB_D+", "USB_D-")]

    def test_usb_switch_with_esd_protection_in_its_description_is_not_a_clamp(self):
        gt = dict(_comp("U8", "ic", "GT4227", "project:GT4227",
                        [("1", "D+", "bidirectional"), ("2", "D-", "bidirectional"),
                         ("3", "GND", "power_in")]),
                  description="USB 2.0 high speed switch with ESD protection")
        p = self._switch_pair(gt)
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_power_protection_library_part_is_a_clamp(self):
        arr = _comp("U9", "ic", "D3V3XA4B10LP", "Power_Protection:D3V3XA4B10LP",
                    [("1", "IO1", "passive"), ("2", "IO2", "passive"), ("3", "GND", "passive")])
        nets = _usb([("U9", "1", "IO1", "passive")], [("U9", "2", "IO2", "passive")],
                    [("U9", "3", "GND", "passive")])
        p = _pairs([MCU, arr], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U9"])

    def test_tvs_array_by_description_is_a_clamp(self):
        arr = dict(_comp("U10", "ic", "XA4", "custom:XA4",
                         [("1", "IO1", "passive"), ("2", "IO2", "passive"), ("3", "GND", "passive")]),
                   description="Transient voltage suppressor array, 2 lines")
        nets = _usb([("U10", "1", "IO1", "passive")], [("U10", "2", "IO2", "passive")],
                    [("U10", "3", "GND", "passive")])
        p = _pairs([MCU, arr], nets)[("USB_D+", "USB_D-")]
        self.assertTrue(p["has_esd"])
        self.assertEqual(p["esd_protection"], ["U10"])

    def test_mux_on_the_pair_is_not_an_unnamed_array(self):
        mux = dict(_comp("U11", "ic", "74HC4052", "74xx:74HC4052",
                         [("1", "1Y0", "passive"), ("2", "1Y1", "passive"), ("3", "GND", "passive")]),
                   description="Dual 4-channel analog multiplexer")
        # Only ground and the two pair lines touch it, as for an array; its name says otherwise.
        p = self._switch_pair(mux, steered=False)
        self.assertFalse(p["has_esd"])
        self.assertNotIn("esd_protection", p)

    def test_part_keywords_for_clock_buffer_usb_switch_and_isolator_are_not_clamps(self):
        # Only ground and the two pair lines touch each part, as for an unnamed array.
        for ref, value, lib in (("U12", "Si53322-B-GM", "project:Si53322"),
                                ("U13", "FSUSB42UMX", "project:FSUSB42"),
                                ("U14", "ADUM4160BRWZ", "project:ADUM4160")):
            p = self._switch_pair(_comp(ref, "ic", value, lib,
                                        [("1", "D+", "passive"), ("2", "D-", "passive"),
                                         ("3", "GND", "passive")]), steered=False)
            self.assertFalse(p["has_esd"], value)
            self.assertNotIn("esd_protection", p)


if __name__ == "__main__":
    unittest.main()
