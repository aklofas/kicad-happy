"""EMC net classes: a supply label (VUSB, V_IN, VBUS1) and earth are not signals in the EMC rules."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from emc_rules import (_is_power_or_ground, check_connector_filtering, check_crosstalk_3h_rule,  # noqa: E402
                       check_return_path_coverage)

SUPPLIES = ["VUSB", "/VUSB", "V_USB", "V_IN", "/pwr/V_BAT", "V_BATT", "V_SYS", "V_SUPPLY", "VBUS1", "VBUS2_F", "V_IN_MAIN"]
NOT_SUPPLIES = ["V_SW", "V_EN", "V_REF", "V_MID", "V5", "VBUS1_EN_N", "V_SUPPLY_ADC", "VUSB_DET", "VUSB-DET", "V_INT", "/io/SDA{slash}VUSB"]


class SupplyLabels(unittest.TestCase):
    def test_supplies(self):
        for name in SUPPLIES:
            with self.subTest(name=name):
                self.assertTrue(_is_power_or_ground(name))

    def test_look_alikes_stay_signals(self):
        for name in NOT_SUPPLIES:
            with self.subTest(name=name):
                self.assertFalse(_is_power_or_ground(name))


class CoverageSkipsSupplies(unittest.TestCase):
    def found(self, *nets):
        pcb = {"return_path_continuity": [{"net": n, "reference_plane_coverage_pct": 40.0, "total_trace_mm": 30.0}
                                          for n in nets]}
        return {n for f in check_return_path_coverage(pcb) for n in f["nets"]}

    def test_supply_and_earth_nets_are_not_signals(self):
        self.assertEqual(self.found("VUSB", "/pwr/V_IN", "Earth", "/CHASSIS", "SDA"), {"SDA"})

    def test_lines_about_a_supply_are_still_checked(self):
        self.assertEqual(self.found("VUSB_DET", "VBUS1_EN_N", "V_REF"), {"VUSB_DET", "VBUS1_EN_N", "V_REF"})


class CrosstalkSkipsSupplies(unittest.TestCase):
    def found(self, *pairs):
        pcb = {"trace_proximity": {"grid_size_mm": 0.5, "proximity_pairs": [
                   {"net_a": a, "net_b": b, "layer": "F.Cu", "shared_cells": 40, "approx_coupling_mm": 20.0}
                   for a, b in pairs]},
               "setup": {"stackup": [{"type": "core", "thickness": 0.2}]}}
        return [tuple(f["nets"]) for f in check_crosstalk_3h_rule(pcb)]

    def test_a_supply_beside_a_signal_is_no_pair(self):
        self.assertEqual(self.found(("SDA", "VUSB"), ("Earth", "SDA"), ("SCL", "SDA")), [("SCL", "SDA")])


class ClampOnASupply(unittest.TestCase):
    """A TVS that sits only on the connector's supply protects none of its signals."""
    def found(self, clamped):
        pads = {str(i): {"net": n} for i, n in enumerate((clamped, "OUT1", "OUT2", "GND"), 1)}
        pcb = {"footprints": [
            {"reference": "J1", "value": "Conn_01x04", "library": "Connector:Conn_01x04", "x": 0, "y": 0, "pad_nets": pads},
            {"reference": "D1", "value": "SMAJ5.0A", "library": "Diode_SMD:D_SMA", "x": 5, "y": 0,
             "pad_nets": {"1": {"net": clamped}, "2": {"net": "GND"}}}]}
        schematic = {"components": [], "findings": [
            {"detector": "detect_protection_devices", "type": "diode", "ref": "D1", "protected_net": clamped}]}
        return [f["rule_id"] for f in check_connector_filtering(pcb, schematic)]

    def test_supply_does_not_clear_the_connector(self):
        for net in ("VUSB", "V_IN", "VBUS1"):
            with self.subTest(net=net):
                self.assertEqual(self.found(net), ["IO-001"])

    def test_signal_clears_the_connector(self):
        self.assertEqual(self.found("OUT3"), [])


if __name__ == "__main__":
    unittest.main()
