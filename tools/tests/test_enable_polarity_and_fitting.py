"""A regulator's enable is read from fitted parts only, with the part's own polarity, on the
charger's enable pin rather than its numbered mode pins.

An unfitted resistor neither pulls an enable up nor drives it; an unfitted regulator has no
enable to read. XL1509 / XL7015 EN and BQ25628 / BQ25629 CE are active-low (ground or a
pull-down turns the part on). A charger's ~{CE} is its enable and its EN1 / EN2 select the input
current limit; a ~{CE} with nothing on it is held on by the charger's internal pull-down. A
resistor to a negative supply does not pull an enable up.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from domain_detectors import build_power_sequencing_graph  # noqa: E402
from kicad_core.classify import is_active_low_enable  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_power_sequencing  # noqa: E402

_RAILS = {"+12V", "+5V", "-12V", "GND"}


def _build(regs, parts=()):
    """Context and regulator records. *regs*: ``(ref, value, [(pin_name, net)], dnp)``, pins
    numbered in order after VIN (+12V), GND and VOUT (OUT_<ref>). *parts*: two-pin
    ``(ref, type, net1, net2, dnp)``."""
    comps, nets = [], {}

    def add(net, ref, num, name, ptype):
        nets.setdefault(net, []).append(dict(component=ref, pin_number=num, pin_name=name,
                                             pin_type=ptype))

    for ref, value, en_pins, dnp in regs:
        pins = [("VIN", "+12V", "power_in"), ("GND", "GND", "power_in"),
                ("VOUT", "OUT_" + ref, "power_out")] + [(n, net, "input") for n, net in en_pins]
        comps.append({"reference": ref, "type": "ic", "value": value, "lib_id": "Regulator:" + value,
                      "footprint": "", "properties": {}, "dnp": dnp,
                      "pins": [{"number": str(i), "name": n} for i, (n, _, _) in enumerate(pins, 1)]})
        for i, (name, net, ptype) in enumerate(pins, 1):
            add(net, ref, str(i), name, ptype)
    for ref, kind, n1, n2, dnp in parts:
        comps.append({"reference": ref, "type": kind, "value": "100k" if kind == "resistor" else "1u",
                      "lib_id": "Device:" + ref[0], "footprint": "", "properties": {}, "dnp": dnp,
                      "pins": [{"number": "1", "name": "~"}, {"number": "2", "name": "~"}]})
        add(n1, ref, "1", "~", "passive")
        add(n2, ref, "2", "~", "passive")
    full = {n: {"name": n, "pins": ps, "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                "labels": []} for n, ps in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails=_RAILS, source="test")
    return ctx, [{"ref": ref, "value": value, "input_rail": "+12V", "output_rail": "OUT_" + ref}
                 for ref, value, _, _ in regs]


def _sequencing(regs, parts=()):
    ctx, records = _build(regs, parts)
    return analyze_power_sequencing(ctx, {"power_regulators": records})


def _dep(regs, parts=(), ref="U1"):
    deps = {d["regulator"]: d for d in _sequencing(regs, parts).get("dependencies", [])}
    return deps.get(ref)


class UnfittedPartsOnTheEnable(unittest.TestCase):
    def test_enable_held_only_by_an_unfitted_pull_up_is_floating(self):
        out = _sequencing([("U1", "TPS54331", [("EN", "EN1_NET")], False)],
                          [("R1", "resistor", "EN1_NET", "+12V", True)])
        dep = out["dependencies"][0]
        self.assertEqual(dep["en_source"], "floating")
        self.assertNotIn("has_pull_up", dep)
        self.assertEqual([w["regulator"] for w in out["floating_en_warnings"]], ["U1"])

    def test_overbar_enable_with_an_unfitted_pull_up_and_a_fitted_pull_down_is_always_on(self):
        dep = _dep([("U1", "AP2161W", [("~{EN}", "EN_N")], False)],
                   [("R1", "resistor", "EN_N", "+5V", True), ("R2", "resistor", "EN_N", "GND", False)])
        self.assertEqual(dep["en_source"], "always_on")
        self.assertEqual(dep["en_driven_by"], ["R2"])
        self.assertNotIn("has_pull_up", dep)

    def test_fitted_pull_up_beside_an_unfitted_pull_down_is_always_on(self):
        dep = _dep([("U1", "TPS54331", [("EN", "EN1_NET")], False)],
                   [("R1", "resistor", "EN1_NET", "+12V", False),
                    ("R2", "resistor", "EN1_NET", "GND", True)])
        self.assertEqual(dep["en_source"], "always_on")
        self.assertEqual(dep["en_driven_by"], ["R1"])
        self.assertTrue(dep.get("has_pull_up"))

    def test_unfitted_regulator_has_no_dependency_and_no_floating_warning(self):
        out = _sequencing([("U1", "TPS54331", [("EN", "EN1_NET")], True),
                           ("U2", "TPS54331", [("EN", "+12V")], False)])
        self.assertEqual([d["regulator"] for d in out["dependencies"]], ["U2"])
        self.assertNotIn("floating_en_warnings", out)


class PartPolarity(unittest.TestCase):
    def test_xl1509_enable_on_ground_is_always_on(self):
        dep = _dep([("U1", "XL1509-5.0E1", [("EN", "GND")], False)])
        self.assertEqual(dep["en_source"], "always_on")
        self.assertEqual(dep["en_driven_by"], "GND")

    def test_xl7015_enable_held_by_a_pull_down_is_always_on(self):
        dep = _dep([("U1", "XL7015E1", [("EN", "EN_X")], False)],
                   [("R1", "resistor", "EN_X", "GND", False)])
        self.assertEqual(dep["en_source"], "always_on")

    def test_bq25628_ce_held_by_a_pull_down_is_always_on(self):
        dep = _dep([("U1", "BQ25628RYKR", [("CE", "CHG_CE")], False)],
                   [("R1", "resistor", "CHG_CE", "GND", False)])
        self.assertEqual(dep["en_pin"], "CE")
        self.assertEqual(dep["en_source"], "always_on")

    def test_plain_enable_on_ground_of_another_part_stays_tied_to_ground(self):
        dep = _dep([("U1", "TPS54331", [("EN", "GND")], False)])
        self.assertEqual(dep["en_source"], "tied_to_ground")

    def test_power_tree_reads_the_part_polarity_too(self):
        ctx, records = _build([("U1", "XL1509-ADJE1", [("EN", "GND")], False),
                               ("U2", "TPS54331", [("EN", "GND")], False)])
        tree = {e["source"]: e for e in build_power_sequencing_graph(ctx, records, [], [])["power_tree"]}
        self.assertEqual(tree["U1"]["enable_type"], "always_on")
        self.assertEqual(tree["U2"]["enable_type"], "tied_to_ground")

    def test_listed_parts_match_their_family_only(self):
        self.assertTrue(is_active_low_enable("EN", "XL1509-5.0E1"))
        self.assertTrue(is_active_low_enable("EN", "xl7015e1"))
        self.assertTrue(is_active_low_enable("CE", "BQ25629RYKR"))
        self.assertFalse(is_active_low_enable("CE", "BQ25620RYKR"))
        self.assertFalse(is_active_low_enable("EN", "TPS54331"))
        self.assertFalse(is_active_low_enable("FB", "XL1509-5.0E1"))
        self.assertFalse(is_active_low_enable("EN", "MY-XL1509"))


class ChargerEnablePin(unittest.TestCase):
    def test_ce_is_chosen_over_the_input_limit_pins(self):
        # BQ24075: EN1 / EN2 select the input current limit; ~{CE} on ground enables charging
        dep = _dep([("U1", "BQ24075RGTR", [("EN2", "ILIM_SEL2"), ("EN1", "ILIM_SEL1"), ("~{CE}", "GND")],
                     False)],
                   [("R1", "resistor", "ILIM_SEL1", "GND", False), ("R2", "resistor", "ILIM_SEL2", "+5V", False)])
        self.assertEqual(dep["en_pin"], "~{CE}")
        self.assertEqual(dep["en_source"], "always_on")

    def test_open_ce_is_not_read_as_a_floating_enable(self):
        # BQ25883: ~{CE} is pulled low inside the charger
        out = _sequencing([("U1", "BQ25883RGER", [("~{CE}", "CE_OPEN")], False)])
        self.assertIsNone(next((d for d in out.get("dependencies", []) if d["regulator"] == "U1"), None))
        self.assertNotIn("floating_en_warnings", out)

    def test_numbered_enables_alone_keep_the_first(self):
        dep = _dep([("U1", "TPS62410", [("EN1", "EN_A"), ("EN2", "EN_B")], False)],
                   [("R1", "resistor", "EN_A", "+5V", False), ("R2", "resistor", "EN_B", "+5V", False)])
        self.assertEqual(dep["en_pin"], "EN1")
        self.assertEqual(dep["en_source"], "always_on")


class NegativeSupply(unittest.TestCase):
    def test_resistor_to_a_negative_supply_is_not_a_pull_up(self):
        dep = _dep([("U1", "LM2991", [("EN", "EN_NEG")], False)],
                   [("R1", "resistor", "EN_NEG", "-12V", False)])
        self.assertNotIn("has_pull_up", dep)
        self.assertEqual(dep["en_source"], "controlled")

    def test_pull_up_to_the_input_alone_stays_always_on(self):
        dep = _dep([("U1", "LM2991", [("EN", "EN_POS")], False)],
                   [("R1", "resistor", "EN_POS", "+12V", False)])
        self.assertTrue(dep.get("has_pull_up"))
        self.assertEqual(dep["en_source"], "always_on")


if __name__ == "__main__":
    unittest.main()
