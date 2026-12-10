"""RS-001 on a rail whose only power_in pins are bootstrap pins is name-based, not deterministic.
BTST, VBST and CBOOT pins are bootstrap pins: fed by their capacitor, so no PP-001 or RS-001.
HB, CB, BS, BOOST and VB pins are bootstrap pins only with a capacitor to their own part's
switch node."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import audit_power_pin_dc_paths, audit_rail_sources  # noqa: E402


def _rs001(nets):
    comps = [{"reference": "U1", "type": "ic", "value": "BUCK"}]
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+5V"})
    return {f["nets"][0]: f for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001"}


class BootstrapOnlyRail(unittest.TestCase):
    def test_bootstrap_only_rail_is_heuristic_with_its_own_wording(self):
        f = _rs001({"19V_BST": [("U1", "4", "BST", "power_in")]})["19V_BST"]
        self.assertEqual(f["confidence"], "heuristic")
        self.assertEqual(f["provenance"]["confidence"], "heuristic")
        self.assertIn("only power_in pins are bootstrap pins", f["description"])
        self.assertEqual(f["pins"], ["U1.4"])

    def test_supply_pin_keeps_the_rail_deterministic(self):
        f = _rs001({"19V_BST": [("U1", "4", "BST", "power_in"),
                                ("U1", "1", "VIN", "power_in")]})["19V_BST"]
        self.assertEqual(f["confidence"], "deterministic")
        self.assertIn("carries power_in pins", f["description"])

    def test_power_symbol_pin_named_after_a_boot_net_is_not_bootstrap(self):
        f = _rs001({"+5V_USB_BOOT": [("#PWR1", "1", "+5V_USB_BOOT", "power_in")]})["+5V_USB_BOOT"]
        self.assertEqual(f["confidence"], "heuristic")
        self.assertIn("carries only power-symbol pins (no part's power input)", f["description"])
        self.assertNotIn("bootstrap", f["description"])

    def test_power_symbol_only_rail_is_heuristic(self):
        f = _rs001({"+5V": [("#PWR1", "1", "+5V", "power_in"),
                            ("R1", "1", "1", "passive")]})["+5V"]
        self.assertEqual(f["confidence"], "heuristic")
        self.assertEqual(f["provenance"]["confidence"], "heuristic")
        self.assertIn("carries only power-symbol pins (no part's power input)", f["description"])
        self.assertEqual(f["pins"], ["#PWR1.1"])

    def test_real_power_in_pin_stays_deterministic(self):
        f = _rs001({"+5V": [("#PWR1", "1", "+5V", "power_in"),
                            ("U1", "1", "VDD", "power_in")]})["+5V"]
        self.assertEqual(f["confidence"], "deterministic")
        self.assertIn("carries power_in pins", f["description"])

    def test_one_vin_pin_rail_is_unchanged(self):
        f = _rs001({"+5V_X": [("U1", "1", "VIN", "power_in")]})["+5V_X"]
        self.assertEqual(f["confidence"], "deterministic")

    def test_rail_of_bootstrap_pins_is_heuristic(self):
        # HB with its capacitor to HS, its own switch node: both rails are named like rails and
        # their only power_in pins are the bootstrap supply's
        comps = [{"reference": "U1", "type": "ic", "value": "UCC27211"},
                 {"reference": "C1", "type": "capacitor", "value": "100n"}]
        nets = {"12V_HB1": [("U1", "2", "HB", "power_in"), ("C1", "1", "", "passive")],
                "12V_SW1": [("U1", "4", "HS", "power_in"), ("C1", "2", "", "passive")]}
        full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                        for r, p, pn, t in pins],
                    "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
                for n, pins in nets.items()}
        ctx = build_analysis_context(comps, full, {}, known_power_rails=set())
        found = {f["nets"][0]: f for f in audit_rail_sources(ctx) if f["rule_id"] == "RS-001"}
        for net in nets:
            with self.subTest(net):
                self.assertEqual(found[net]["confidence"], "heuristic")
                self.assertIn("its only power_in pins are bootstrap pins", found[net]["description"])


def _bootstrap_pin(pin_name, value="BQ25798", far="switch", switch_pin="SW1", series=None):
    """PP-001 and RS-001 records on BOOT_NODE, where U1 (*value*) has its power_in *pin_name*
    and C1 47 nF leaves for *far*: "switch" = SW, U1's *switch_pin*, which L1 joins to +5V;
    "other" = U2's output Y; "ground" = GND; "own" = BOOT_NODE itself. *series* puts a resistor
    of that value between the pin and C1."""
    comps = [{"reference": "U1", "type": "ic", "value": value},
             {"reference": "U2", "type": "ic", "value": "74HC04"},
             {"reference": "C1", "type": "capacitor", "value": "47n"},
             {"reference": "L1", "type": "inductor", "value": "2.2u"}]
    pins = {"BOOT_NODE": [("U1", "4", pin_name, "power_in")],
            "SW": [("U1", "5", switch_pin, "power_out"), ("L1", "1", "", "passive")],
            "+5V": [("L1", "2", "", "passive"), ("U1", "1", "VBUS", "power_in"),
                    ("U2", "14", "VCC", "power_in")],
            "Y": [("U2", "2", "Y", "output")],
            "GND": [("U1", "6", "GND", "power_in"), ("U2", "7", "GND", "power_in")]}
    cap_net = "BOOT_NODE"
    if series:
        comps.append({"reference": "R1", "type": "resistor", "value": series})
        pins["BOOT_NODE"].append(("R1", "1", "", "passive"))
        pins["BOOT_RC"] = [("R1", "2", "", "passive")]
        cap_net = "BOOT_RC"
    pins[cap_net].append(("C1", "1", "", "passive"))
    pins[{"switch": "SW", "other": "Y", "ground": "GND", "own": "BOOT_NODE"}[far]].append(
        ("C1", "2", "", "passive"))
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=pn, pin_name=nm, pin_type=t)
                                    for r, pn, nm, t in pp],
                "point_count": 0, "no_connect": False, "has_pwr_flag": n == "+5V", "labels": []}
            for n, pp in pins.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+5V"})
    found = [f for f in audit_power_pin_dc_paths(ctx) + audit_rail_sources(ctx)
             if f["rule_id"] in ("PP-001", "RS-001") and "BOOT_NODE" in (f.get("nets") or [])]
    return sorted(f["rule_id"] for f in found)


class BootstrapPinNames(unittest.TestCase):
    def test_charger_and_converter_bootstrap_pins_need_no_rail(self):
        for name in ("BTST1", "BTST2", "VBST", "CBOOT", "CBOOT2"):
            self.assertEqual(_bootstrap_pin(name), [], name)

    def test_other_names_with_those_letters_keep_their_records(self):
        # A 6522's CB1 and a 6809's BS are bus lines, a TMC5160's HB1 a gate-drive output and
        # WF_HB8 a bridge output: with no capacitor to another pin of their own part they are
        # not bootstrap pins. A capacitor to the part's own switch pin does not make VDD one.
        for value, name, far in (("W65C22", "CB1", "ground"), ("MC6809", "BS", "ground"),
                                 ("TMC5160", "HB1", "ground"), ("DRV8908", "WF_HB8", "ground"),
                                 ("BQ25798", "VDD", "switch")):
            self.assertEqual(_bootstrap_pin(name, value, far), ["PP-001", "RS-001"], name)


class BootstrapPinByItsCapacitor(unittest.TestCase):
    def test_bootstrap_pins_with_a_capacitor_to_their_own_switch_node_need_no_rail(self):
        # Each datasheet's bootstrap capacitor: HB-HS, CB-SW, CB1-BMB1, VB-VS, BOOST-SW
        for value, name, switch_pin in (("UCC27211", "HB", "HS"), ("LMR51430", "CB", "SW"),
                                        ("TMC5160", "CB1", "BMB1"), ("IR2110", "VB", "VS"),
                                        ("MCP16331", "BOOST", "SW")):
            self.assertEqual(_bootstrap_pin(name, value, switch_pin=switch_pin), [], name)

    def test_bootstrap_capacitor_behind_a_small_series_resistor_counts(self):
        # TX4138: BS - 5.1 ohm - C1 - SW
        self.assertEqual(_bootstrap_pin("BS", "TX4138", switch_pin="SW", series="5.1"), [])

    def test_capacitor_behind_a_larger_resistor_is_not_a_bootstrap(self):
        self.assertEqual(_bootstrap_pin("BS", "TX4138", switch_pin="SW", series="1k"), ["RS-001"])

    def test_capacitor_to_another_parts_pin_is_not_a_bootstrap(self):
        self.assertEqual(_bootstrap_pin("BS", "TX4138", far="other"), ["PP-001", "RS-001"])

    def test_capacitor_across_the_series_resistor_is_not_a_bootstrap(self):
        # VB - (10 ohm in parallel with C1) - a node with no other pin of U1: C1 returns to the
        # pin's own net, which is not the part's switch node.
        self.assertEqual(_bootstrap_pin("VB", "IR2110", far="own", series="10"), ["PP-001", "RS-001"])


if __name__ == "__main__":
    unittest.main()
