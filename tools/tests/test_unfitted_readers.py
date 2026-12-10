"""A part marked DNP, left off the board or valued as not fitted is left out by every reader:
EMC connector filtering, the cross-check's decoupling and ESD-path checks, CAN termination,
USB-C CC resistors, shorted two-pin parts and op-amp gain judge the board as built."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

import cross_analysis as ca  # noqa: E402
import signal_detectors as sd  # noqa: E402
from emc_rules import check_connector_filtering  # noqa: E402
from finding_schema import Det  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.net_analysis import _detect_can_buses, _detect_differential_pairs  # noqa: E402
from schematic.system_analyses import analyze_protocol_compliance, analyze_usb_compliance  # noqa: E402
from validation_detectors import validate_can_bus  # noqa: E402

P = "passive"


def _kinds(value_marked):
    """The three ways a part is not fitted; *value_marked* is the Value that says so."""
    return ({"dnp": True}, {"on_board": False}, {"value": value_marked})


def _ctx(comps, wiring, rails=("+3V3", "+5V", "VBUS", "GND")):
    by_ref = {c["reference"]: dict({"lib_id": "", "footprint": "", "dnp": False, "on_board": True,
                                    "pins": []}, **c) for c in comps}
    nets = {}
    for net, pins in wiring.items():
        entry = nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                      "has_pwr_flag": False, "labels": []})
        for ref, num, name, ptype in pins:
            entry["pins"].append({"component": ref, "pin_number": num, "pin_name": name, "pin_type": ptype})
            by_ref[ref]["pins"].append({"number": num, "name": name, "type": ptype})
    return build_analysis_context(list(by_ref.values()), nets, {}, known_power_rails=set(rails))


def _part(ref, ctype, value, fit=None, **extra):
    return dict({"reference": ref, "type": ctype, "value": value, "lib_id": extra.pop("lib_id", "")},
                **extra, **(fit or {}))


class EmcConnectorFiltering(unittest.TestCase):
    """IO-001: a TVS on the connector's data line clears the connector only when it is fitted."""

    @staticmethod
    def _io001(tvs_fit):
        conn = {"reference": "J1", "value": "USB_C_Receptacle", "x": 0.0, "y": 0.0,
                "library": "Connector_USB:USB_C_Receptacle_GCT_USB4085",
                "pad_nets": {"A1": {"net": "GND"}, "A4": {"net": "VBUS"}, "A6": {"net": "USB_D+"},
                             "A7": {"net": "USB_D-"}}}
        # the TVS sits 40 mm away, outside the 25 mm footprint search: only the schematic clears it
        pcb = {"footprints": [conn, {"reference": "D2", "value": "PESD5V0S1BL", "x": 40.0, "y": 0.0}]}
        sch = {"components": [_part("D2", "diode", "PESD5V0S1BL", tvs_fit)],
               "findings": [{"detector": Det.PROTECTION_DEVICES, "rule_id": "PD-DET", "ref": "D2",
                             "type": "diode", "protected_net": "USB_D+", "protected_nets": ["USB_D+"]}]}
        return [(f["components"], f["severity"]) for f in check_connector_filtering(pcb, sch)
                if f["rule_id"] == "IO-001"]

    def test_connector_whose_tvs_is_valued_na_has_no_filtering(self):
        self.assertEqual(self._io001(None), [])
        for fit in _kinds("NA(PESD5V0S1BL)"):
            with self.subTest(fit=fit):
                self.assertEqual(self._io001(fit), [(["J1"], "error")])


class CrossChecks(unittest.TestCase):
    def test_ic_valued_dnf_needs_no_decoupling(self):
        def da001(u2_fit):
            ics = [_part(ref, "ic", "STM32G031", fit, pin_nets={"1": "+3V3", "2": "GND"})
                   for ref, fit in (("U1", None), ("U2", u2_fit))]
            sch = {"components": ics,
                   "findings": [{"detector": "detect_decoupling", "rail": "+3V3", "capacitors": [{"ref": "C1"}]}]}
            return [f["summary"] for f in ca.check_decoupling_adequacy(sch, None)]

        self.assertEqual(da001(None), ["Rail +3V3: 1 caps for 2 ICs"])
        for fit in _kinds("DNF"):
            with self.subTest(fit=fit):
                self.assertEqual(da001(fit), [])

    def test_series_resistor_valued_dnp_is_not_on_the_esd_path(self):
        # USB D line: connector -> 22R -> USBLC6 clamp -> MCU; an unfitted 22R leaves the pin open
        def eg001(r1_fit):
            sch = {"components": [_part("J9", "connector", "USB_C", lib_id="Connector:USB_C",
                                        pin_nets={"1": "D_CONN"}),
                                  _part("R1", "resistor", "22R", r1_fit, pin_nets={"1": "D_CONN", "2": "D_MCU"})],
                   "findings": [{"detector": "detect_protection_devices", "type": "esd_ic", "ref": "U2",
                                 "value": "USBLC6-2SC6", "protected_net": "D_MCU", "protected_nets": ["D_MCU"]}],
                   "nets": {"D_CONN": {"pins": [{"component": "J9"}, {"component": "R1"}]}}}
            return [f["nets"] for f in ca.check_esd_coverage_gaps(sch, None)]

        self.assertEqual(eg001(None), [])
        for fit in _kinds("22R DNP"):
            with self.subTest(fit=fit):
                self.assertEqual(eg001(fit), [["D_CONN"]])


CAN_XCVR = [("1", "TXD", "input"), ("4", "RXD", "output"), ("7", "CANH", "bidirectional"),
            ("6", "CANL", "bidirectional")]


class CanTermination(unittest.TestCase):
    @staticmethod
    def _xcvr():
        return _part("U7", "ic", "MCP2562", lib_id="Interface_CAN_LIN:MCP2562")

    def _across(self, h, l, r1_fit, value="120"):
        comps = [self._xcvr(), _part("R1", "resistor", value, r1_fit, lib_id="Device:R")]
        wiring = {h: [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", P)],
                  l: [("U7", "6", "CANL", "bidirectional"), ("R1", "2", "~", P)]}
        return _ctx(comps, wiring)

    @staticmethod
    def _observations(ctx):
        da = {"bus_analysis": {"can": _detect_can_buses(ctx)},
              "differential_pairs": _detect_differential_pairs(ctx)}
        pc = analyze_protocol_compliance(ctx.components, ctx.nets, da, {}, ctx.pin_net, ctx=ctx)
        return [(f["has_termination"], f["observations"]) for f in pc["findings"] if f["protocol"] == "can"]

    def test_can_terminator_valued_dnp_is_the_unfitted_option(self):
        ctx = self._across("CAN_H", "CAN_L", None)
        self.assertEqual({e["net"]: e["termination"] for e in _detect_can_buses(ctx)},
                         {"CAN_H": "120Ω (R1)", "CAN_L": "120Ω (R1)"})
        self.assertEqual([f for f in validate_can_bus(ctx) if f["rule_id"] == "PR-003"], [])
        for fit in _kinds("120 DNP"):
            value = fit.get("value", "120")
            with self.subTest(fit=fit):
                ctx = self._across("CAN_H", "CAN_L", fit)
                self.assertEqual({(e["net"], e["termination"], e.get("termination_dnp"))
                                  for e in _detect_can_buses(ctx)},
                                 {("CAN_H", None, "R1"), ("CAN_L", None, "R1")})
                self.assertEqual(self._observations(ctx),
                                 [(False, [f"CAN termination R1 ({value}) is DNP (fit it on the bus-end nodes)"])])
                (pr003,) = [f for f in validate_can_bus(ctx) if f["rule_id"] == "PR-003"]
                self.assertIn("R1 is placed but not fitted", pr003["description"])

                # the same terminator across a CAN pair named only as a differential pair
                ctx = self._across("CAN_P", "CAN_N", fit)
                (pair,) = _detect_differential_pairs(ctx)
                self.assertEqual((pair["has_termination"], [t.get("dnp") for t in pair["termination"]]),
                                 (False, [True]))

    def test_can_split_leg_valued_dnp_is_the_unfitted_option(self):
        def split(r1_fit):
            comps = [self._xcvr(), _part("R1", "resistor", "60", r1_fit, lib_id="Device:R"),
                     _part("R2", "resistor", "60", lib_id="Device:R"),
                     _part("C1", "capacitor", "4.7n", lib_id="Device:C")]
            wiring = {"CAN_H": [("U7", "7", "CANH", "bidirectional"), ("R1", "1", "~", P)],
                      "CAN_L": [("U7", "6", "CANL", "bidirectional"), ("R2", "1", "~", P)],
                      "SPLIT_MID": [("R1", "2", "~", P), ("R2", "2", "~", P), ("C1", "1", "~", P)],
                      "GND": [("C1", "2", "~", P)]}
            ctx = _ctx(comps, wiring)
            return ({(e["termination"], e.get("termination_dnp")) for e in _detect_can_buses(ctx)},
                    [f["description"] for f in validate_can_bus(ctx) if f["rule_id"] == "PR-003"])

        self.assertEqual(split(None), ({("120Ω split (R1+R2)", None)}, []))
        for fit in _kinds("60R DNP"):
            with self.subTest(fit=fit):
                terms, pr003 = split(fit)
                self.assertEqual(terms, {(None, "R1")})
                self.assertEqual(len(pr003), 1)
                self.assertIn("R1 is placed but not fitted", pr003[0])


class UsbCcTermination(unittest.TestCase):
    def test_cc_resistor_valued_nc_is_no_cc_termination(self):
        def type_c(r2_fit):
            j1 = _part("J1", "connector", "USB4105-GF-A", lib_id="Connector:USB_C_Receptacle_USB2.0")
            comps = [j1, _part("R1", "resistor", "5.1k", lib_id="Device:R"),
                     _part("R2", "resistor", "5.1k", r2_fit, lib_id="Device:R")]
            wiring = {"VBUS": [("J1", "1", "VBUS", P)], "USB_DM": [("J1", "2", "D-", P)],
                      "USB_DP": [("J1", "3", "D+", P)],
                      "GND": [("J1", "4", "GND", P), ("R1", "2", "~", P), ("R2", "2", "~", P)],
                      "CC1": [("J1", "A5", "CC1", P), ("R1", "1", "~", P)],
                      "CC2": [("J1", "B5", "CC2", P), ("R2", "1", "~", P)]}
            result = analyze_usb_compliance(_ctx(comps, wiring), {})
            conn = result["connectors"][0]
            return (conn["checks"]["cc2_pulldown_5k1"], "unread_resistors" in conn["usb_c_cc_status"],
                    [f["summary"] for f in result.get("findings", []) if f["rule_id"] == "UC-003"])

        self.assertEqual(type_c(None), ("pass", False, []))
        for fit in _kinds("NC") + ({"value": "5.1k DNP"},):
            with self.subTest(fit=fit):
                self.assertEqual(type_c(fit), ("fail", False, ["CC2 missing 5.1k pull-down at J1"]))


class ShortedTwoPinParts(unittest.TestCase):
    def test_unfitted_two_pin_part_is_not_reported_shorted(self):
        def sp001(c1_fit):
            ctx = _ctx([_part("C1", "capacitor", "100n", c1_fit, lib_id="Device:C")],
                       {"+3V3": [("C1", "1", "~", P), ("C1", "2", "~", P)]})
            return [f["components"] for f in sd.detect_shorted_two_pin_components(ctx)]

        self.assertEqual(sp001(None), [["C1"]])
        for fit in _kinds("NC"):
            with self.subTest(fit=fit):
                self.assertEqual(sp001(fit), [])


class OpampGain(unittest.TestCase):
    def test_opamp_resistor_valued_nc_is_no_input_resistor(self):
        # inverting stage: Rf 100k, Ri 10k, and R3 10k beside Ri. Fitted, Ri = 10k || 10k:
        # -100k / 5k = -20; unfitted, -100k / 10k = -10
        def opamp(r3_fit):
            comps = [_part("U1", "ic", "TL071", lib_id="Amplifier_Operational:TL071"),
                     _part("R1", "resistor", "100k", lib_id="Device:R"),
                     _part("R2", "resistor", "10k", lib_id="Device:R"),
                     _part("R3", "resistor", "10k", r3_fit, lib_id="Device:R")]
            wiring = {"OUT": [("U1", "1", "OUT", "output"), ("R1", "1", "~", P)],
                      "INN": [("U1", "2", "-", "input"), ("R1", "2", "~", P), ("R2", "2", "~", P),
                              ("R3", "2", "~", P)],
                      "SIG": [("R2", "1", "~", P), ("R3", "1", "~", P)],
                      "GND": [("U1", "3", "+", "input")]}
            (oa,) = sd.detect_opamp_circuits(_ctx(comps, wiring))
            return oa["configuration"], oa.get("gain"), oa.get("input_resistor")

        self.assertEqual(opamp(None), ("inverting", -20.0, {"ref": "R2", "ohms": 5000.0,
                                                           "parallel_refs": ["R2", "R3"]}))
        for fit in _kinds("NC"):
            with self.subTest(fit=fit):
                self.assertEqual(opamp(fit), ("inverting", -10.0, {"ref": "R2", "ohms": 10000.0}))


if __name__ == "__main__":
    unittest.main()
