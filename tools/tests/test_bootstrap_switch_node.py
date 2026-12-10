"""The pin a bootstrap capacitor returns to (the switch node: UCC27211 HS, a converter's SW) and
the A4910 / TMC5160 CA / CC bootstrap pins are fed by that capacitor, not a rail: no PP-001 and
their net is no rail for RS-001. A supply-named pin, a pin of a microcontroller, a capacitor
whose far net carries the part's own ground pin, or an unannotated reference is never read so.
  UCC27211 (TI SLUSAT7H, Table 4-1 Pin Functions, p4): HB "Connect positive side of the
    bootstrap capacitor", HS "Connect the negative side of bootstrap capacitor".
  A4910 (Allegro A4910-DS Rev. 4, Terminal List Table, p4): CA / CC "Bootstrap capacitor,
    phase A / C", SA "Motor connection".
  TMC5160 (TMC5160/TMC5160A datasheet Rev. 1.18, pin table, p14): CA1 "Bootstrap capacitor
    positive connection", BMA1 "Bridge Center and bootstrap capacitor negative connection"."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import audit_power_pin_dc_paths, audit_rail_sources  # noqa: E402


def _records(comps, nets):
    """(PP-001 records keyed by 'REF.PIN', RS-001 records keyed by net)."""
    comps = [{"reference": r, "type": t, "value": v} for r, t, v in comps]
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": n == "+12V", "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+12V", "+3V3"})
    pp = {}
    for f in audit_power_pin_dc_paths(ctx):
        if f["rule_id"] == "PP-001":
            for label in f["pins"]:
                pp[label.split(" ")[0]] = f
    rs = {f["nets"][0]: f for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001"}
    return pp, rs


def _gate_driver(cap="C1", part="U1"):
    """A UCC27211 half bridge: HB on HB_A, HS on HSA (the switch node of Q1 / Q2), *cap*
    100 nF from HB_A to HSA."""
    comps = [(part, "ic", "UCC27211"), (cap, "capacitor", "100n"),
             ("Q1", "transistor", "CSD18540"), ("Q2", "transistor", "CSD18540")]
    nets = {"+12V": [(part, "1", "VDD", "power_in"), ("Q1", "2", "D", "passive")],
            "GND": [(part, "9", "VSS", "power_in"), ("Q2", "3", "S", "passive")],
            "HB_A": [(part, "2", "HB", "power_in"), (cap, "1", "", "passive")],
            "HSA": [(part, "4", "HS", "power_in"), (cap, "2", "", "passive"),
                    ("Q1", "3", "S", "passive"), ("Q2", "2", "D", "passive")],
            "HO_A": [(part, "3", "HO", "output"), ("Q1", "1", "G", "input")],
            "LO_A": [(part, "8", "LO", "output"), ("Q2", "1", "G", "input")]}
    return comps, nets


class SwitchNodeReturn(unittest.TestCase):
    def test_gate_driver_hs_return_has_no_pp001(self):
        pp, rs = _records(*_gate_driver())
        self.assertNotIn("U1.4", pp)
        self.assertNotIn("U1.2", pp)
        self.assertNotIn("HSA", rs)
        self.assertNotIn("HB_A", rs)

    def test_ca_bootstrap_pin_has_no_pp001(self):
        # A4910 CA - C1 - SA; TMC5160 CA1 - C1 - BMA1
        for value, boot, ret in (("A4910", "CA", "SA"), ("TMC5160", "CA1", "BMA1")):
            with self.subTest(boot):
                pp, rs = _records(
                    [("U1", "ic", value), ("C1", "capacitor", "100n")],
                    {"+12V": [("U1", "1", "VBB", "power_in")],
                     "GND": [("U1", "9", "GND", "power_in")],
                     "BOOT_A": [("U1", "2", boot, "power_in"), ("C1", "1", "", "passive")],
                     "PHASE_A": [("U1", "3", ret, "output"), ("C1", "2", "", "passive")]})
                self.assertNotIn("U1.2", pp)
                self.assertNotIn("BOOT_A", rs)


class Guards(unittest.TestCase):
    def test_return_net_with_the_parts_ground_pin_keeps_pp001(self):
        # An OLED whose interface strap BS0 sits on an unnamed ground net with its GND pin:
        # the decoupling capacitors of VCC and VCOMH lead there, not to a switch node.
        pp, _ = _records(
            [("DS1", "ic", "SSD1306"), ("C7", "capacitor", "2u2"), ("C8", "capacitor", "4u7")],
            {"__unnamed_2": [("DS1", "1", "VCC", "power_in"), ("C7", "1", "", "passive")],
             "__unnamed_3": [("DS1", "4", "VCOMH", "power_in"), ("C8", "1", "", "passive")],
             "VCC_C": [("DS1", "2", "GND", "power_in"), ("DS1", "3", "BS0", "input"),
                       ("C7", "2", "", "passive"), ("C8", "2", "", "passive")]})
        self.assertEqual(pp["DS1.1"]["severity"], "error")
        self.assertEqual(pp["DS1.4"]["severity"], "error")

    def test_supply_named_return_pin_keeps_pp001(self):
        pp, _ = _records(
            [("U1", "ic", "DRV"), ("C1", "capacitor", "100n")],
            {"HBN": [("U1", "2", "HB", "power_in"), ("C1", "1", "", "passive")],
             "__unnamed_3": [("U1", "4", "VDD", "power_in"), ("C1", "2", "", "passive")]})
        self.assertEqual(pp["U1.4"]["severity"], "error")

    def test_braced_vcc_is_not_a_cc_pin(self):
        # AT89C51 V_{cc} with a capacitor to its own RST pin: CC only as the whole pin name
        pp, _ = _records(
            [("U1", "ic", "AT89C51"), ("C3", "capacitor", "10u")],
            {"__unnamed_2": [("U1", "40", "V_{cc}", "power_in"), ("C3", "1", "", "passive")],
             "RSTN": [("U1", "9", "RST", "input"), ("C3", "2", "", "passive")]})
        self.assertEqual(pp["U1.40"]["severity"], "error")

    def test_hs_without_a_capacitor_to_hb_keeps_pp001(self):
        comps, nets = _gate_driver()
        nets["HB_A"] = [("U1", "2", "HB", "power_in")]
        nets["HSA"] = [p for p in nets["HSA"] if p[0] != "C1"] + [("C1", "1", "", "passive")]
        nets["GND"].append(("C1", "2", "", "passive"))
        pp, rs = _records(comps, nets)
        self.assertEqual(pp["U1.4"]["severity"], "error")
        self.assertIn("HSA", rs)

    def test_unannotated_capacitor_is_no_bootstrap_return(self):
        for cap, part in (("C?", "U1"), ("C1", "U?")):
            with self.subTest(cap=cap, part=part):
                pp, rs = _records(*_gate_driver(cap, part))
                self.assertEqual(pp[f"{part}.4"]["severity"], "error")
                self.assertIn("HSA", rs)

    def test_mcu_pin_beside_a_boot_pin_is_no_return(self):
        # STM32 VCAP_1's capacitor to the unnamed net of its BOOT1 strap: a microcontroller's
        # boot strap is no bootstrap supply, so VCAP_1 keeps its record (info: an internal
        # regulator's output).
        pp, _ = _records(
            [("U1", "ic", "STM32F405RGTx"), ("C1", "capacitor", "2u2")],
            {"__unnamed_1": [("U1", "31", "VCAP_1", "power_in"), ("C1", "1", "", "passive")],
             "__unnamed_2": [("U1", "28", "PB2/BOOT1", "bidirectional"), ("C1", "2", "", "passive")],
             "LED": [("U1", "14", "PA0", "bidirectional")],
             "BTN": [("U1", "2", "PC13", "bidirectional")]})
        self.assertIn("U1.31", pp)

    def test_type_c_cc_pin_is_not_a_bootstrap_pin(self):
        # A Type-C port controller's CC1 / CC2 typed power_in, each with a capacitor to GND
        pp, _ = _records(
            [("U1", "ic", "FUSB302B"), ("C1", "capacitor", "200p"), ("C2", "capacitor", "200p")],
            {"+3V3": [("U1", "1", "VDD", "power_in")],
             "GND": [("U1", "9", "GND", "power_in"), ("C1", "2", "", "passive"),
                     ("C2", "2", "", "passive")],
             "CC1_N": [("U1", "4", "CC1", "power_in"), ("C1", "1", "", "passive")],
             "CC2_N": [("U1", "5", "CC2", "power_in"), ("C2", "1", "", "passive")]})
        self.assertEqual(pp["U1.4"]["severity"], "error")
        self.assertEqual(pp["U1.5"]["severity"], "error")


if __name__ == "__main__":
    unittest.main()
