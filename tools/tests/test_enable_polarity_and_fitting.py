"""A regulator's enable is read from fitted parts only, with the part's own polarity, on the
charger's enable pin rather than its numbered mode pins.

An unfitted resistor neither pulls an enable up nor drives it; an unfitted regulator has no
enable to read. XL1509 / XL7015 EN and BQ25628 / BQ25629 CE are active-low (ground or a
pull-down turns the part on). A charger's ~{CE} is its enable and its EN1 / EN2 select the input
current limit; a ~{CE} with nothing on it is held on by the charger's internal pull-down. A
resistor to a negative supply does not pull an enable up.

A charger with a battery pin that feeds its rail from the SYS or OUT pin keeps that rail on
whatever drives its CE; a boost from the battery and a charger without such an output do not.

CE#, CE_N, /CE, nCE, EN#, EN_N, /EN and nEN are active-low enables spelled without an overbar.
The power tree leaves out unfitted regulators and load switches, and an unfitted part does not
drive an enable.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from domain_detectors import build_power_sequencing_graph  # noqa: E402
from kicad_core.classify import ACTIVE_LOW_ENABLE_NAMES, is_active_low_enable  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_power_sequencing  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402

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


def _tree(regs, parts=(), switches=()):
    """Power tree entries by source, and its issues; the refs in *switches* go in as load
    switches."""
    ctx, records = _build(regs, parts)
    path = [{"ref": r["ref"], "type": "load_switch", "input_rail": r["input_rail"],
             "output_rail": r["output_rail"]} for r in records if r["ref"] in switches]
    graph = build_power_sequencing_graph(ctx, [r for r in records if r["ref"] not in switches], path, [])
    return {e["source"]: e for e in graph["power_tree"]}, graph.get("issues", [])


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


class EnablePinInTheRegulatorRecord(unittest.TestCase):
    def test_an_enable_pin_gives_the_record_nothing(self):
        def record(name):
            ctx, _ = _build([("U1", "AP2112K-3.3", [(name, "CTL")], False)])
            return detect_power_regulators(ctx, [])
        plain = record("NC")
        self.assertEqual([(r["input_rail"], r["output_rail"]) for r in plain], [("+12V", "OUT_U1")])
        for name in ("EN", "ENABLE", "ON", "~{SHDN}", "SHDN", "~{EN}", "EN1", "EN_1"):
            with self.subTest(name=name):
                self.assertEqual(record(name), plain)


def _charger_dep(ce, out_pin, bat_pin="BAT", drive="U9", value="BQ25895RTWR", vin_pin="VBUS"):
    """The dependency of charger U1 with its CE pin named *ce* on net CHG_CE; *drive* sits there too."""
    pins = [(vin_pin, "+5V", "power_in"), ("GND", "GND", "power_in"), (out_pin, "OUT_U1", "power_out"),
            (bat_pin, "CELL", "power_out"), (ce, "CHG_CE", "input")]
    comps = [{"reference": "U1", "type": "ic", "value": value, "lib_id": "Battery_Management:" + value,
              "footprint": "", "properties": {},
              "pins": [{"number": str(i), "name": n} for i, (n, _, _) in enumerate(pins, 1)]}]
    nets = {}
    for i, (name, net, ptype) in enumerate(pins, 1):
        nets.setdefault(net, []).append(dict(component="U1", pin_number=str(i), pin_name=name, pin_type=ptype))
    if drive:
        comps.append({"reference": drive, "type": "ic", "value": "MCU", "lib_id": "MCU:MCU", "footprint": "",
                      "properties": {}, "pins": [{"number": "7", "name": "PA7"}]})
        nets["CHG_CE"].append(dict(component=drive, pin_number="7", pin_name="PA7", pin_type="output"))
    full = {n: {"name": n, "pins": ps, "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                "labels": []} for n, ps in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails=_RAILS, source="test")
    out = analyze_power_sequencing(ctx, {"power_regulators": [
        {"ref": "U1", "value": value, "input_rail": "+5V", "output_rail": "OUT_U1"}]})
    return out["dependencies"][0], out


class ChargerWithAPowerPath(unittest.TestCase):
    """CE stops the charging; the system output stays on."""

    def test_ce_on_a_gpio_leaves_the_system_rail_always_on(self):
        for ce, out_pin, bat_pin in (("~{CE}", "SYS", "BAT"), ("CE", "SYS", "BAT"), ("CE#", "OUT", "VBAT"),
                                     ("nCE", "VSYS", "BAT")):
            with self.subTest(ce=ce, out_pin=out_pin):
                dep, _ = _charger_dep(ce, out_pin, bat_pin)
                self.assertEqual((dep["en_source"], dep["en_driven_by"]), ("always_on", "CHG_CE"))

    def test_open_ce_is_not_a_floating_enable(self):
        dep, out = _charger_dep("CE", "SYS", drive=None)
        self.assertEqual(dep["en_source"], "always_on")
        self.assertNotIn("floating_en_warnings", out)

    def test_charger_without_a_system_output_stays_controlled(self):
        dep, _ = _charger_dep("~{CE}", "CHG_OUT", value="BQ25171DSGR")
        self.assertEqual(dep["en_source"], "controlled")

    def test_regulator_without_a_battery_pin_stays_controlled(self):
        dep, _ = _charger_dep("CE", "OUT", bat_pin="NC", value="XC6220B331MR-G")
        self.assertEqual(dep["en_source"], "controlled")

    def test_boost_from_the_battery_pin_stays_controlled(self):
        # BAT is the converter's only supply, so CE turns the output off
        dep, _ = _charger_dep("CE", "VOUT", value="XC9141B50CMR-G", vin_pin="LX")
        self.assertEqual(dep["en_source"], "controlled")

    def test_plain_enable_of_a_part_with_a_battery_pin_stays_controlled(self):
        dep, _ = _charger_dep("EN", "SYS")
        self.assertEqual(dep["en_source"], "controlled")


class ActiveLowSpellings(unittest.TestCase):
    """Both readers: power sequencing dependencies and the power tree."""

    def test_ce_hash_on_ground_is_always_on(self):
        regs = [("U1", "BQ24078RGTR", [("CE#", "GND")], False)]
        parts = [("C1", "capacitor", "+12V", "GND", False)]
        dep = _dep(regs, parts)
        self.assertEqual((dep["en_pin"], dep["en_source"], dep["en_driven_by"]), ("CE#", "always_on", "GND"))
        entry = _tree(regs, parts)[0]["U1"]
        self.assertEqual((entry["enable_type"], entry.get("enabled_by")), ("always_on", "GND"))

    def test_ce_n_on_a_rail_is_always_on(self):
        regs = [("U1", "BQ24232RGTR", [("CE_N", "+5V")], False)]
        parts = [("C1", "capacitor", "+5V", "GND", False)]
        dep = _dep(regs, parts)
        self.assertEqual((dep["en_pin"], dep["en_source"], dep["en_driven_by"]), ("CE_N", "always_on", "+5V"))
        entry = _tree(regs, parts)[0]["U1"]
        self.assertEqual((entry["enable_type"], entry.get("enabled_by")), ("tied_to_rail", "+5V"))

    def test_spelled_ce_is_chosen_over_the_input_limit_pins(self):
        for spelling in ("CE#", "CE_N", "/CE", "nCE"):
            with self.subTest(spelling=spelling):
                regs = [("U1", "BQ24075RGTR", [("EN2", "ILIM_SEL2"), ("EN1", "ILIM_SEL1"), (spelling, "GND")],
                         False)]
                parts = [("R1", "resistor", "ILIM_SEL1", "GND", False),
                         ("R2", "resistor", "ILIM_SEL2", "+5V", False)]
                dep = _dep(regs, parts)
                self.assertEqual((dep["en_pin"], dep["en_source"]), (spelling.upper(), "always_on"))
                entry = _tree(regs, parts)[0]["U1"]
                self.assertEqual((entry["enable_type"], entry.get("enabled_by")), ("always_on", "GND"))

    def test_lower_case_nen_on_ground_is_always_on(self):
        regs = [("U1", "TPS2051BDBVR", [("nEN", "GND")], False)]
        dep = _dep(regs)
        self.assertEqual((dep["en_pin"], dep["en_source"], dep["en_driven_by"]), ("NEN", "always_on", "GND"))
        entry = _tree(regs)[0]["U1"]
        self.assertEqual((entry["enable_type"], entry.get("enabled_by")), ("always_on", "GND"))

    def test_open_ce_hash_is_not_a_floating_enable(self):
        # CE# is pulled low inside the charger
        out = _sequencing([("U1", "BQ24078RGTR", [("CE#", "CE_OPEN")], False)])
        self.assertIsNone(next((d for d in out.get("dependencies", []) if d["regulator"] == "U1"), None))
        self.assertNotIn("floating_en_warnings", out)

    def test_every_open_ce_spelling_is_not_a_floating_enable(self):
        for spelling in ("~{CE}", "CE_N", "/CE", "nCE"):
            with self.subTest(spelling=spelling):
                out = _sequencing([("U1", "BQ24078RGTR", [(spelling, "CE_OPEN")], False)])
                self.assertEqual(out.get("dependencies", []), [])
                self.assertNotIn("floating_en_warnings", out)

    def test_open_active_low_en_is_still_a_floating_enable(self):
        # only the CE spellings are a charger's pin with a pull-down inside
        for spelling in ("EN#", "EN_N", "/EN", "nEN"):
            with self.subTest(spelling=spelling):
                out = _sequencing([("U1", "TPS2051BDBVR", [(spelling, "EN_OPEN")], False)])
                self.assertEqual([w["en_pin"] for w in out["floating_en_warnings"]], [spelling.upper()])

    def test_a_ce_spelling_added_to_the_shared_list_is_read_as_open_ce_too(self):
        with mock.patch("schematic.system_analyses.ACTIVE_LOW_ENABLE_NAMES",
                        (*ACTIVE_LOW_ENABLE_NAMES, "CE_B")):
            out = _sequencing([("U1", "BQ24078RGTR", [("CE_B", "CE_OPEN")], False)])
        self.assertEqual(out.get("dependencies", []), [])
        self.assertNotIn("floating_en_warnings", out)

    def test_chip_enable_is_an_enable_to_power_sequencing(self):
        dep = _dep([("U1", "TPS54331", [("CHIP_ENABLE", "+5V")], False)])
        self.assertEqual((dep["en_pin"], dep["en_source"]), ("CHIP_ENABLE", "always_on"))

    def test_overbar_enable_on_a_rail_stays_always_on(self):
        # A rail on an active-low enable is read as always on: a charger's CE stops charging only
        # and its output stays powered; TPS560430's EN is active-high despite the symbol's overbar.
        for value, pin, rail in (("TPS560430YFDBVR", "~{EN}", "+12V"), ("BQ24075RGTR", "~{CE}", "+5V")):
            with self.subTest(value=value):
                regs = [("U1", value, [(pin, rail)], False)]
                parts = [("C1", "capacitor", rail, "GND", False)]
                dep = _dep(regs, parts)
                self.assertEqual((dep["en_source"], dep["en_driven_by"]), ("always_on", rail))
                entry = _tree(regs, parts)[0]["U1"]
                self.assertEqual((entry["enable_type"], entry.get("enabled_by")), ("tied_to_rail", rail))


class PowerTreeFitting(unittest.TestCase):
    def test_power_tree_leaves_out_unfitted_regulators_and_load_switches(self):
        tree, issues = _tree([("U1", "TPS54331", [("EN", "+12V")], False),
                              ("U2", "TPS54331", [("EN", "EN_U2")], True),
                              ("U3", "DNP", [("EN", "+12V")], False),
                              ("U4", "TPS22918", [("ON", "+12V")], True),
                              ("U5", "TPS22918", [("ON", "+12V")], False)],
                             switches=("U4", "U5"))
        self.assertEqual(sorted(tree), ["U1", "U5"])
        self.assertEqual(tree["U5"]["source_type"], "load_switch")
        self.assertEqual(issues, [])

    def test_power_tree_unfitted_driver_does_not_control_the_enable(self):
        tree, _ = _tree([("U1", "TPS54331", [("EN", "EN_A")], False),
                         ("U2", "TPS54331", [("EN", "EN_B")], False)],
                        [("J1", "connector", "EN_A", "GND", True),
                         ("J2", "connector", "EN_B", "GND", True),
                         ("J3", "connector", "EN_B", "GND", False)])
        self.assertNotEqual(tree["U1"]["enable_type"], "gpio_controlled")
        self.assertNotIn("enabled_by", tree["U1"])
        self.assertEqual((tree["U2"]["enable_type"], tree["U2"].get("enabled_by")), ("gpio_controlled", "J3"))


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
