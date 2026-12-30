"""A check does not report on a part that is not built. An LED, pull-up, IC, regulator or USB
connector marked DNP, left off the board or valued as not fitted gets no finding of its own, and an
unfitted IC is not an LED's driver or a current-sense amplifier. A pull-up whose only resistor is
unfitted still counts as drawn, so no missing pull-up is reported for it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
import signal_detectors as sd  # noqa: E402
import validation_detectors as vd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_usb_compliance, analyze_voltage_derating  # noqa: E402

P = "passive"


def _kinds(value_marked):
    """The three ways a part is not fitted; *value_marked* is the Value that says so."""
    return ({"dnp": True}, {"on_board": False}, {"value": value_marked})


def _part(ref, ctype, value, fit=None, **extra):
    return dict({"reference": ref, "type": ctype, "value": value}, **extra, **(fit or {}))


def _ctx(comps, wiring, rails=("+3V3", "+5V", "VBUS", "GND"), flagged=()):
    """*comps* in order (a reference may repeat); *wiring*: ``{net: [(ref, number, name, type)]}``;
    *flagged* nets carry a PWR_FLAG."""
    comps = [dict({"lib_id": "", "footprint": "", "dnp": False, "on_board": True, "pins": []}, **c)
             for c in comps]
    first = {}
    for c in comps:
        first.setdefault(c["reference"], c)
    nets = {}
    for net, pins in wiring.items():
        entry = nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                      "has_pwr_flag": net in flagged, "labels": []})
        for ref, num, name, ptype in pins:
            entry["pins"].append({"component": ref, "pin_number": num, "pin_name": name, "pin_type": ptype})
            first[ref]["pins"].append({"number": num, "name": name, "type": ptype})
    return build_analysis_context(comps, nets, {}, known_power_rails=set(rails))


class LedResistor(unittest.TestCase):
    def test_unfitted_led_gets_no_led_resistor_check(self):
        def lr001(fit):
            comps = [_part("D1", "led", "Red", fit, lib_id="Device:LED"), _part("C1", "capacitor", "100n")]
            wiring = {"+3V3": [("D1", "2", "A", P), ("C1", "1", "~", P)],
                      "GND": [("D1", "1", "K", P), ("C1", "2", "~", P)]}
            return sorted((f["rule_id"], f["severity"]) for f in vd.validate_led_resistors(_ctx(comps, wiring)))

        self.assertEqual(lr001(None), [("LR-001", "error")])
        for fit in _kinds("DNP") + ({"value": "Red DNP"},):
            with self.subTest(fit=fit):
                self.assertEqual(lr001(fit), [])


def _pu001(r1=None, ic_value="TPS3808", ic_fit=None):
    """PU-001 records on U1's open-collector INT pin; *r1* = (value, fit) puts R1 from it to +3V3."""
    comps = [_part("U1", "ic", ic_value, ic_fit), _part("J1", "connector", "Conn_01x02")]
    wiring = {"IRQ": [("U1", "1", "INT", "open_collector"), ("J1", "1", "Pin_1", P)], "+3V3": [("U1", "2", "VDD", "power_in")],
              "GND": [("U1", "3", "GND", "power_in")]}
    if r1:
        comps.append(_part("R1", "resistor", r1[0], r1[1]))
        wiring["IRQ"].append(("R1", "1", "~", P))
        wiring["+3V3"].append(("R1", "2", "~", P))
    return sorted((f["severity"], f["summary"]) for f in vd.validate_pullups(_ctx(comps, wiring))
                  if f["rule_id"] == "PU-001")


def _i2c(sda, scl=(("R9", "4.7k", None),)):
    """PU-001 and PR-001 records for a PCA9555 whose SDA / SCL lines carry the pull-ups
    (ref, value, fit) given, each to +3V3."""
    comps = [_part("U1", "ic", "PCA9555"), _part("J1", "connector", "Conn_01x02")]
    wiring = {"SDA": [("U1", "1", "SDA", "bidirectional"), ("J1", "1", "Pin_1", P)],
              "SCL": [("U1", "2", "SCL", "input"), ("J1", "2", "Pin_2", P)],
              "+3V3": [("U1", "3", "VDD", "power_in")], "GND": [("U1", "4", "VSS", "power_in")]}
    for line, pullups in (("SDA", sda), ("SCL", scl)):
        for ref, value, fit in pullups:
            comps.append(_part(ref, "resistor", value, fit))
            wiring[line].append((ref, "1", "~", P))
            wiring["+3V3"].append((ref, "2", "~", P))
    ctx = _ctx(comps, wiring)
    return sorted((f["rule_id"], f["severity"], f["summary"])
                  for f in vd.validate_pullups(ctx) + vd.validate_i2c_bus(ctx))


class PullUps(unittest.TestCase):
    def test_unfitted_pull_up_is_not_sized(self):
        self.assertEqual(_pu001(("1M", None)), [("info", "U1 pin INT: pull-up R1 value too high (1000k)")])
        for fit in _kinds("1M DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(_pu001(("1M", fit)), [])

    def test_unfitted_only_pull_up_still_counts_as_present(self):
        # The footprint is drawn: fitting it is an assembly choice, not a missing part.
        self.assertEqual(_pu001(), [("warning", "U1 pin INT (IRQ) missing pull-up resistor")])
        self.assertEqual(_i2c((), ()), [("PR-001", "warning", "I2C bus SDA/SCL: SCL missing pull-up"),
                                        ("PR-001", "warning", "I2C bus SDA/SCL: SDA missing pull-up"),
                                        ("PU-001", "warning", "U1 pin SCL (SCL) missing pull-up resistor"),
                                        ("PU-001", "warning", "U1 pin SDA (SDA) missing pull-up resistor")])
        for fit in _kinds("10k DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(_pu001(("10k", fit)), [])
                self.assertEqual(_i2c((("R1", "10k", fit),), (("R2", "10k", fit),)), [])

    def test_fitted_pull_up_beside_an_unfitted_option_is_sized_alone(self):
        # SDA: R1 4.7k fitted, R2 10k the unfitted option. No missing pull-up, and only R1 is
        # judged: at 470R it is reported, R2 never is.
        for fit in _kinds("10k DNP"):
            r2 = ("R2", "10k", fit)
            with self.subTest(fit=fit):
                self.assertEqual(_i2c((("R1", "4.7k", None), r2)), [])
                self.assertEqual(_i2c((("R1", "470", None), r2)), [
                    ("PR-001", "info", "I2C SDA pull-up R1 out of range (470R)"),
                    ("PU-001", "info", "U1 pin SDA: pull-up R1 value too low (470R)")])


def _vm001(u2_value, u2_fit=None):
    comps = [_part("U1", "ic", "A5V"), _part("U2", "ic", u2_value, u2_fit)]
    wiring = {"+5V": [("U1", "1", "VCC", "power_in")], "+3V3": [("U2", "1", "VDD", "power_in")],
              "SIG": [("U1", "2", "OUT", "output"), ("U2", "2", "MR", "input")],
              "GND": [("U1", "9", "GND", "power_in"), ("U2", "9", "GND", "power_in")]}
    with patch.object(vd, "get_regulator_features", return_value=None):
        return [f["summary"] for f in vd.validate_voltage_levels(_ctx(comps, wiring)) if f["rule_id"] == "VM-001"]


class UnfittedIc(unittest.TestCase):
    def test_ic_valued_nc_gets_no_checks(self):
        self.assertEqual(_pu001(ic_value="TPS3808"), [("warning", "U1 pin INT (IRQ) missing pull-up resistor")])
        self.assertEqual(len(_vm001("TPS3808")), 1)
        for fit in _kinds("NC/TPS3808"):
            with self.subTest(fit=fit):
                self.assertEqual(_pu001(ic_value="TPS3808", ic_fit=fit), [])
                self.assertEqual(_vm001("TPS3808", fit), [])
        # a part number that starts with NC is a fitted part
        self.assertEqual(_pu001(ic_value="NC7SZ125"), [("warning", "U1 pin INT (IRQ) missing pull-up resistor")])

    def test_unfitted_bus_devices_get_no_protocol_checks(self):
        def bus(fit):
            comps = [_part("U1", "ic", "PCA9555", fit), _part("U2", "ic", "W25Q32", fit),
                     _part("U3", "ic", "MCP2562", fit), _part("J2", "connector", "CAN", fit),
                     _part("J1", "connector", "USB_B_Micro", fit, lib_id="Connector:USB_B_Micro")]
            wiring = {"SDA": [("U1", "1", "SDA", "bidirectional")], "SCL": [("U1", "2", "SCL", "input")],
                      "FLASH_CS": [("U2", "1", "CS", "input")],
                      "CANH": [("U3", "7", "CANH", "bidirectional"), ("J2", "1", "1", P)],
                      "CANL": [("U3", "6", "CANL", "bidirectional"), ("J2", "2", "2", P)],
                      "USB_DP": [("J1", "3", "D+", P)], "USB_DM": [("J1", "2", "D-", P)],
                      "+3V3": [("U1", "9", "VDD", "power_in"), ("U2", "8", "VCC", "power_in"),
                               ("U3", "3", "VDD", "power_in")],
                      "GND": [("U1", "10", "VSS", "power_in"), ("U2", "4", "GND", "power_in"),
                              ("U3", "2", "VSS", "power_in"), ("J1", "5", "GND", P)]}
            ctx = _ctx(comps, wiring)
            found = (vd.validate_i2c_bus(ctx) + vd.validate_spi_bus(ctx) + vd.validate_can_bus(ctx)
                     + vd.validate_usb_bus(ctx))
            return sorted(f["rule_id"] for f in found)

        self.assertEqual(bus(None), ["PR-001", "PR-001", "PR-002", "PR-003", "PR-004", "PR-004"])
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(bus(fit), [])

    def test_unfitted_ic_gets_no_power_pin_check(self):
        # U1's supply reaches it only through C1 to ground: PP-001 on the built board only.
        def pp001(fit):
            comps = [_part("U1", "ic", "RTC", fit), _part("U3", "ic", "LM317"), _part("C1", "capacitor", "100n"),
                     _part("F1", "fuse", "500mA")]
            wiring = {"__unnamed_4": [("U3", "2", "", P), ("F1", "1", "~", P)],
                      "N_U1": [("U1", "1", "", "power_in"), ("F1", "2", "~", P), ("C1", "1", "~", P)],
                      "GND": [("C1", "2", "~", P)]}
            return [f["components"] for f in sd.audit_power_pin_dc_paths(_ctx(comps, wiring, rails=("+5V",)))
                    if f["rule_id"] == "PP-001"]

        self.assertEqual(pp001(None), [["U1"]])
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(pp001(fit), [])

    def test_unfitted_ic_gets_no_absolute_maximum_check(self):
        def vd002(fit, project_dir):
            comp = _part("U1", "ic", "XA100", fit, mpn="XA100", pins=[{"number": "1"}])
            ctx = SimpleNamespace(
                components=[comp], nets={}, pin_net={("U1", "1"): ("+12V", None)},
                is_power_net=lambda n: n == "+12V", is_ground=lambda n: False, rail_by_net={},
                rail_voltage_or=lambda n, f: 12.0, rail_source_fields=lambda *a: {}, diagnostics=[])
            return [f["summary"] for f in analyze_voltage_derating(ctx, {}, project_dir=project_dir)
                    if f["rule_id"] == "VD-002"]

        with tempfile.TemporaryDirectory() as tmp:
            ex = Path(tmp) / "datasheets" / "extracted"
            ex.mkdir(parents=True)
            (ex / "XA100.json").write_text(json.dumps({
                "meta": {"extraction_score": 8}, "absolute_maximum_ratings": {"vin_max_v": 5}}), encoding="utf-8")
            (ex / "manifest.json").write_text(json.dumps({"extractions": {"XA100": {"file": "XA100.json"}}}),
                                              encoding="utf-8")
            self.assertEqual(vd002(None, tmp),
                             ["U1 exceeds datasheet absolute-max voltage on +12V (12.0V > 5.0V)"])
            for fit in _kinds("DNP"):
                with self.subTest(fit=fit):
                    self.assertEqual(vd002(fit, tmp), [])

    def test_unfitted_ic_is_not_a_current_sense_amplifier(self):
        # R1 senses VIN_S -> LOAD; U1 reads both sides (IN+ / IN-) or one through a CSP pin.
        def cs_det(fit, pins):
            comps = [_part("R1", "resistor", "0.01"), _part("U1", "ic", "INA181A1", fit)]
            wiring = {"VIN_S": [("R1", "1", "~", P)], "LOAD": [("R1", "2", "~", P)],
                      "GND": [("U1", "2", "GND", "power_in")], "+3V3": [("U1", "5", "VS", "power_in")]}
            for num, name, net in pins:
                wiring[net].append(("U1", num, name, "input"))
            return [e["sense_ic"]["ref"] for e in sd.detect_current_sense(_ctx(comps, wiring))]

        for pins in ([("3", "IN+", "VIN_S"), ("4", "IN-", "LOAD")], [("3", "CSP", "VIN_S")]):
            self.assertEqual(cs_det(None, pins), ["U1"])
            for fit in _kinds("DNP"):
                with self.subTest(pins=pins, fit=fit):
                    self.assertEqual(cs_det(fit, pins), [])


class UsbConnector(unittest.TestCase):
    J1 = _part("J1", "connector", "USB4105-GF-A", lib_id="Connector:USB_C_Receptacle_USB2.0")
    UC = [("UC-001", "No decoupling capacitor on VBUS at J1"), ("UC-002", "No ESD/TVS protection on VBUS at J1"),
          ("UC-003", "CC1 missing 5.1k pull-down at J1"), ("UC-003", "CC2 missing 5.1k pull-down at J1")]

    @staticmethod
    def _uc(comps):
        wiring = {"VBUS": [("J1", "1", "VBUS", P)], "USB_DM": [("J1", "2", "D-", P)],
                  "USB_DP": [("J1", "3", "D+", P)], "GND": [("J1", "4", "GND", P)],
                  "CC1": [("J1", "A5", "CC1", P)], "CC2": [("J1", "B5", "CC2", P)]}
        return sorted((f["rule_id"], f["summary"])
                      for f in analyze_usb_compliance(_ctx(comps, wiring), {}).get("findings", []))

    def test_unfitted_usb_connector_is_not_audited(self):
        self.assertEqual(self._uc([self.J1]), self.UC)
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(self._uc([dict(self.J1, **fit)]), [])

    def test_usb_connector_with_a_duplicate_ref_keeps_its_finding(self):
        # Two parts annotated J1: the first one is the one judged, as before. A fitted USB-C
        # receptacle keeps its findings beside an unfitted part of the same reference, and an
        # unfitted part read first does not hand J1 to the next one.
        header = _part("J1", "connector", "Conn_01x02", lib_id="Connector:Conn_01x02")
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(self._uc([self.J1, dict(header, **fit)]), self.UC)
                self.assertEqual(self._uc([dict(header, **fit), self.J1]), [])


class RegulatorObservation(unittest.TestCase):
    def test_unfitted_regulator_gets_no_output_voltage_observation(self):
        def do_det(fit):
            comps = [_part("U1", "ic", "TPS62130", fit)]
            wiring = {"+5V": [("U1", "1", "VIN", "power_in")], "+3V3": [("U1", "2", "SW", "power_out")],
                      "GND": [("U1", "3", "GND", "power_in")]}
            regs = [{"ref": "U1", "value": "TPS62130", "topology": "switching", "estimated_vout": 3.3,
                     "input_rail": "+5V", "output_rail": "+3V3"}]
            return [f["summary"] for f in sd.detect_design_observations(_ctx(comps, wiring), {"power_regulators": regs})
                    if f.get("category") == "regulator_voltage"]

        self.assertEqual(do_det(None), ["Regulator U1 estimated Vout=3.3V"])
        for fit in _kinds("NC/TPS62130"):
            with self.subTest(fit=fit):
                self.assertEqual(do_det(fit), [])


class LedDriver(unittest.TestCase):
    def test_unfitted_ic_is_not_the_led_driver(self):
        # A: GPIO -> D1 -> R1 -> GND (U1 on the LED's other node); B: +3V3 -> D1 -> R1 -> GPIO
        # (U1 past the resistor); C: GPIO -> D1 -> GND (U1 on the LED's own node).
        shapes = {
            "A": ({"GPIO": [("U1", "5", "PA5", "bidirectional"), ("D1", "2", "A", P)],
                   "NODE": [("D1", "1", "K", P), ("R1", "1", "~", P)],
                   "GND": [("R1", "2", "~", P), ("U1", "2", "VSS", "power_in")],
                   "+3V3": [("U1", "1", "VDD", "power_in")]}, "resistor_limited", "resistor_limited"),
            "B": ({"+3V3": [("D1", "2", "A", P), ("U1", "1", "VDD", "power_in")],
                   "NODE": [("D1", "1", "K", P), ("R1", "1", "~", P)],
                   "GPIO": [("R1", "2", "~", P), ("U1", "5", "PA5", "bidirectional")],
                   "GND": [("U1", "2", "VSS", "power_in")]}, "resistor_limited", "resistor_limited"),
            "C": ({"GPIO": [("U1", "5", "PA5", "bidirectional"), ("D1", "2", "A", P)],
                   "GND": [("D1", "1", "K", P), ("U1", "2", "VSS", "power_in")],
                   "+3V3": [("U1", "1", "VDD", "power_in")]}, "ic_direct", "direct_drive"),
        }

        def la_aud(wiring, fit):
            comps = [_part("U1", "ic", "STM32F030", fit), _part("D1", "led", "Red")]
            if "NODE" in wiring:
                comps.append(_part("R1", "resistor", "330"))
            return [(e["drive_method"], e.get("driver_source"))
                    for e in dd.audit_led_circuits(_ctx(comps, wiring), []) if e["rule_id"] == "LA-AUD"]

        for name, (wiring, fitted, unfitted) in shapes.items():
            self.assertEqual(la_aud(wiring, None), [(fitted, "U1")], name)
            for fit in _kinds("DNP"):
                with self.subTest(shape=name, fit=fit):
                    self.assertEqual(la_aud(wiring, fit), [(unfitted, None)])


class PowerPinFeeds(unittest.TestCase):
    def test_unfitted_capacitor_is_no_bootstrap_capacitor(self):
        # MCP16331 BOOST - C1 - SW: a bootstrap pin only while C1 is fitted.
        def bootstrap(fit):
            comps = [_part("U1", "ic", "MCP16331"), _part("C1", "capacitor", "100n", fit)]
            wiring = {"BOOT_NODE": [("U1", "4", "BOOST", "power_in"), ("C1", "1", "~", P)],
                      "SW": [("U1", "5", "SW", "power_out"), ("C1", "2", "~", P)]}
            return sd._is_bootstrap_pin(_ctx(comps, wiring), "U1", "BOOT_NODE", "BOOST")

        self.assertTrue(bootstrap(None))
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertFalse(bootstrap(fit))

    def test_unfitted_switch_does_not_feed_a_power_pin(self):
        def pp001(fit):
            comps = [_part("U1", "ic", "RTC"), _part("C1", "capacitor", "100n"),
                     _part("SW1", "switch", "SW_SPDT", fit)]
            wiring = {"+5V": [("SW1", "2", "~", P)],
                      "N_U1": [("U1", "8", "", "power_in"), ("C1", "1", "~", P), ("SW1", "1", "~", P)],
                      "GND": [("C1", "2", "~", P)]}
            return [f["components"] for f in sd.audit_power_pin_dc_paths(_ctx(comps, wiring, rails=("+5V",)))
                    if f["rule_id"] == "PP-001"]

        self.assertEqual(pp001(None), [])
        for fit in _kinds("DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(pp001(fit), [["U1"]])

    def test_selector_fed_pin_keeps_no_power_pin_error(self):
        # A CAN transceiver's VDD on a flagged net fed by a 3-pin 5 V / 3.3 V selector the symbol
        # types "other", with an unfitted resistor to STBY beside it: no PP-001, as before.
        def pp001(r48_value, fit):
            comps = [_part("U6", "ic", "SIT1050T"), _part("C25", "capacitor", "100nF"),
                     _part("C26", "capacitor", "10uF"),
                     _part("5.0V/3.3V1", "other", "Closed(1-2)/Opened(2-3)"),
                     _part("R48", "resistor", r48_value, fit), _part("R49", "resistor", "10k")]
            wiring = {"__unnamed_54": [("U6", "3", "VDD", "power_in"), ("C25", "2", "~", P),
                                       ("C26", "2", "~", P), ("5.0V/3.3V1", "2", "2", P), ("R48", "2", "~", P)],
                      "STBY": [("U6", "8", "STBY", "input"), ("R48", "1", "~", P), ("R49", "1", "~", P)],
                      "+5V": [("5.0V/3.3V1", "1", "1", P)], "+3V3": [("5.0V/3.3V1", "3", "3", P)],
                      "GND": [("U6", "2", "GND", "power_in"), ("C25", "1", "~", P), ("C26", "1", "~", P),
                              ("R49", "2", "~", P)]}
            ctx = _ctx(comps, wiring, flagged=("__unnamed_54",))
            return [f for f in sd.audit_power_pin_dc_paths(ctx) if f["rule_id"] == "PP-001"]

        for value, fit in (("NA/R0603", None), ("10k", {"dnp": True}), ("10k", {"on_board": False}),
                           ("10k", None)):
            with self.subTest(value=value, fit=fit):
                self.assertEqual(pp001(value, fit), [])


if __name__ == "__main__":
    unittest.main()
