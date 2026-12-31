"""The sleep audit reads a battery rail's voltage from its battery symbols, and counts an
indicator LED wired straight to ground while a GPIO-driven LED stays off during sleep. The
always-on total counts what still conducts in sleep: nothing on a rail that is off then, whose
regulators and load switches all have an enable that something can switch."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_sleep_current  # noqa: E402


def _ctx(comps, nets, rails):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="", pin_type=t)
                                    for r, p, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(comps, full, {}, known_power_rails=set(rails))


def _part(ref, kind, value, lib="Device:X", n=2):
    return {"reference": ref, "type": kind, "value": value, "lib_id": lib, "footprint": "",
            "properties": {}, "pins": [{"number": str(i + 1), "name": "~"} for i in range(n)]}


def _bleeder_voltage(batteries, nets):
    """Rail voltage the audit reads on VBAT, loaded by a 10k bleeder to ground."""
    comps = [_part("R1", "resistor", "10k")] + batteries
    base = {"VBAT": [("R1", "1", "passive")], "GND": [("R1", "2", "passive")]}
    for k, v in nets.items():
        base.setdefault(k, []).extend(v)
    out = analyze_sleep_current(_ctx(comps, base, {"VBAT", "GND"}), {})
    return out["rails"]["VBAT"]["current_paths"][0]["rail_voltage"]


class BatteryVoltage(unittest.TestCase):
    def test_two_aa_value_is_three_volts(self):
        b = _part("BT1", "battery", "2xAA", "Device:Battery")
        self.assertEqual(_bleeder_voltage([b], {"VBAT": [("BT1", "1", "passive")],
                                                "GND": [("BT1", "2", "passive")]}), 3.0)

    def test_dual_cell_symbol_reads_two_cells(self):
        b = _part("BT1", "battery", "AA", "Device:Battery_Dual")
        self.assertEqual(_bleeder_voltage([b], {"VBAT": [("BT1", "1", "passive")],
                                                "GND": [("BT1", "2", "passive")]}), 3.0)

    def test_coin_cell_is_three_volts(self):
        b = _part("BT1", "battery", "CR2032", "Device:Battery_Cell")
        self.assertEqual(_bleeder_voltage([b], {"VBAT": [("BT1", "1", "passive")],
                                                "GND": [("BT1", "2", "passive")]}), 3.0)

    def test_stated_voltage_is_used(self):
        b = _part("BT1", "battery", "4.5v", "Device:Battery")
        self.assertEqual(_bleeder_voltage([b], {"VBAT": [("BT1", "1", "passive")],
                                                "GND": [("BT1", "2", "passive")]}), 4.5)

    def test_two_coin_cells_in_series_add(self):
        bs = [_part("BT1", "battery", "CR2032", "Device:Battery_Cell"),
              _part("BT2", "battery", "CR2032", "Device:Battery_Cell")]
        nets = {"VBAT": [("BT1", "1", "passive")], "MID": [("BT1", "2", "passive"), ("BT2", "1", "passive")],
                "GND": [("BT2", "2", "passive")]}
        self.assertEqual(_bleeder_voltage(bs, nets), 6.0)

    def test_battery_behind_a_p_fet_keeps_its_value(self):
        b = _part("BT1", "battery", "CR2032", "Device:Battery_Cell")
        q = _part("Q1", "transistor", "PFET", "Device:Q_PMOS_GSD", 3)
        nets = {"VBAT": [("Q1", "3", "passive")], "BATT_RAW": [("Q1", "2", "passive"), ("BT1", "1", "passive")],
                "GND": [("BT1", "2", "passive"), ("Q1", "1", "passive")]}
        self.assertEqual(_bleeder_voltage([b, q], nets), 3.0)

    def test_battery_without_a_readable_value_stays_li_ion(self):
        b = _part("BT1", "battery", "Battery", "Device:Battery")
        self.assertEqual(_bleeder_voltage([b], {"VBAT": [("BT1", "1", "passive")],
                                                "GND": [("BT1", "2", "passive")]}), 3.7)

    def test_symbol_with_more_than_two_terminals_stays_li_ion(self):
        b = _part("BT1", "battery", "NiCd 1.2V", "Device:Battery", 3)
        nets = {"VBAT": [("BT1", "1", "passive")], "GND": [("BT1", "2", "passive")],
                "TAP": [("BT1", "3", "passive"), ("R2", "1", "passive")]}
        self.assertEqual(_bleeder_voltage([b, _part("R2", "resistor", "1k")], nets), 3.7)


def _led_rail(cathode_net, seq=None, dnp=(), off_board=(), extra=None):
    comps = [_part("R1", "resistor", "330"), _part("D1", "led", "LED", "Device:LED"),
             _part("U1", "ic", "MCU", "MCU:X", 3)]
    nets = {"+3V3": [("R1", "1", "passive")], "N1": [("R1", "2", "passive"), ("D1", "2", "passive")],
            "GND": [("U1", "2", "power_in")]}
    nets.setdefault(cathode_net, []).append(("D1", "1", "passive"))
    if cathode_net != "GND":
        nets[cathode_net].append(("U1", "1", "output"))
    nets.update(extra or {})
    for c in comps:
        c["dnp"] = c["reference"] in dnp
        c["on_board"] = c["reference"] not in off_board
    out = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}), {}, seq)
    return [p for p in out["rails"]["+3V3"]["current_paths"] if p["type"] == "led_indicator"][0]


class IndicatorLeds(unittest.TestCase):
    def test_led_to_ground_conducts_through_sleep(self):
        p = _led_rail("GND")
        self.assertEqual(p["likely_state"], "always conducting")
        self.assertEqual(p["realistic_uA"], p["current_uA"])
        self.assertGreater(p["realistic_uA"], 0)

    def test_led_driven_by_a_gpio_is_off_during_sleep(self):
        p = _led_rail("GPIO_LED")
        self.assertEqual(p["likely_state"], "GPIO off during sleep")
        self.assertEqual(p["realistic_uA"], 0.0)

    def test_led_to_ground_on_a_controlled_rail_is_off(self):
        seq = {"dependencies": [{"en_source": "controlled", "output_rail": "+3V3", "regulator": "U9",
                                 "en_net": "EN"}]}
        p = _led_rail("GND", seq, extra={"EN": [("U1", "3", "output")]})
        self.assertEqual(p["likely_state"], "rail disabled during sleep")
        self.assertEqual(p["realistic_uA"], 0.0)

    def test_unfitted_led_or_resistor_is_not_counted(self):
        for dnp in ({"D1"}, {"R1"}):
            p = _led_rail("GND", dnp=dnp)
            self.assertEqual(p["realistic_uA"], 0.0, dnp)
            p = _led_rail("GND", off_board=dnp)
            self.assertEqual(p["realistic_uA"], 0.0, dnp)

    def test_working_flag_is_not_exposed(self):
        self.assertNotIn("_hardwired", _led_rail("GND"))


def _sleep_paths(comps, nets, regs=()):
    out = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}),
                                {"power_regulators": list(regs)})
    return out.get("rails", {}).get("+3V3", {}).get("current_paths", [])


class UnfittedParts(unittest.TestCase):
    def test_unfitted_regulator_has_no_quiescent_path(self):
        reg = {"ref": "U1", "value": "TPS62840", "lib_id": "Regulator:TPS62840",
               "output_rail": "+3V3", "topology": "switching"}
        nets = {"+3V3": [("U1", "2", "power_out")], "GND": [("U1", "1", "power_in")]}
        fitted = _sleep_paths([_part("U1", "ic", "TPS62840", "Regulator:TPS62840")], nets, [reg])
        self.assertEqual([p["ref"] for p in fitted if p["type"] == "regulator_iq"], ["U1"])
        for extra in ({"dnp": True}, {"on_board": False}, {"value": "TPS62840 DNP"}):
            u1 = dict(_part("U1", "ic", "TPS62840", "Regulator:TPS62840"), **extra)
            paths = _sleep_paths([u1], nets, [dict(reg, value=u1["value"])])
            self.assertEqual([p for p in paths if p["type"] == "regulator_iq"], [], extra)

    def test_unfitted_pull_up_draws_no_sleep_current(self):
        nets = {"+3V3": [("R1", "1", "passive")], "GND": [("R1", "2", "passive")]}
        fitted = _sleep_paths([_part("R1", "resistor", "10k")], nets)
        self.assertEqual(len(fitted), 1)
        for extra in ({"dnp": True}, {"value": "10k DNP"}):
            r1 = dict(_part("R1", "resistor", "10k"), **extra)
            self.assertEqual(_sleep_paths([r1], nets), [], extra)


def _rail_audit(regs=(), switches=(), deps=(), dnp=()):
    """The +3V3 audit entry with a pull-up R1, a divider R2 / R3 and an LED to ground D1 behind R4.
    *switches*: (ref, enable type) of the load switches feeding +3V3; *deps*: (regulator, en_source).
    U1 drives every enable net."""
    comps = [_part("R1", "resistor", "10k"), _part("R2", "resistor", "100k"), _part("R3", "resistor", "100k"),
             _part("R4", "resistor", "330"), _part("D1", "led", "LED", "Device:LED"),
             _part("U1", "ic", "MCU", "MCU:X", 3)]
    comps += [dict(_part(r, "ic", "REG"), dnp=r in dnp) for r in regs]
    nets = {"+3V3": [("R1", "1", "passive"), ("R2", "1", "passive"), ("R4", "1", "passive")],
            "SIG": [("R1", "2", "passive"), ("U1", "1", "input")],
            "TAP": [("R2", "2", "passive"), ("R3", "1", "passive"), ("U1", "3", "input")],
            "N1": [("R4", "2", "passive"), ("D1", "2", "passive")],
            "GND": [("R3", "2", "passive"), ("D1", "1", "passive"), ("U1", "2", "power_in")]}
    for r, _ in (*switches, *deps):
        nets["EN_" + r] = [(r, "1", "input"), ("U1", "9", "output")]
    sa = {"power_path": [{"ref": r, "type": "load_switch", "enable_net": "EN_" + r} for r, _ in switches],
          "power_regulators": [{"ref": r, "value": "REG", "output_rail": "+3V3"} for r in regs],
          "power_sequencing_validation": {"power_tree": [
              {"rail": "+3V3", "source": r, "source_type": "load_switch", "enable_type": t}
              for r, t in switches]}}
    seq = {"dependencies": [{"regulator": r, "output_rail": "+3V3", "en_source": e, "en_net": "EN_" + r}
                            for r, e in deps]}
    out = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}), sa, seq if deps else {})
    return out["rails"]["+3V3"], out


class AlwaysOnTotal(unittest.TestCase):
    def _assert_off(self, rail):
        self.assertEqual({p["type"]: (p["likely_state"], p["realistic_uA"]) for p in rail["current_paths"]},
                         {t: ("rail disabled during sleep", 0.0) for t in ("pull_up", "divider", "led_indicator")})
        self.assertEqual((rail["always_on_uA"], rail["realistic_uA"]), (0.0, 0.0))

    def _assert_on(self, rail):
        by_type = {p["type"]: p for p in rail["current_paths"]}
        self.assertEqual(by_type["divider"]["likely_state"], "always conducting")
        self.assertEqual(by_type["pull_up"]["likely_state"], "worst-case (signal driven low)")
        self.assertAlmostEqual(rail["always_on_uA"],
                               by_type["divider"]["current_uA"] + by_type["led_indicator"]["current_uA"], 1)

    def test_everything_on_a_rail_that_is_off_draws_nothing(self):
        rail, out = _rail_audit(deps=[("U9", "controlled")])
        self._assert_off(rail)
        self.assertEqual(out["total_estimated_sleep_uA"], 0.0)

    def test_worst_case_totals_still_count_a_rail_that_is_off(self):
        rail, out = _rail_audit(deps=[("U9", "controlled")])
        self.assertAlmostEqual(rail["total_uA"], sum(p["current_uA"] for p in rail["current_paths"]), 1)
        self.assertEqual(out["conditional_pull_up_uA"], 330.0)

    def test_led_driven_by_a_gpio_is_not_always_on(self):
        comps = [_part("R1", "resistor", "330"), _part("D1", "led", "LED", "Device:LED"),
                 _part("U1", "ic", "MCU", "MCU:X", 3)]
        nets = {"+3V3": [("R1", "1", "passive")], "N1": [("R1", "2", "passive"), ("D1", "2", "passive")],
                "GPIO_LED": [("D1", "1", "passive"), ("U1", "1", "output")], "GND": [("U1", "2", "power_in")]}
        rail = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}), {})["rails"]["+3V3"]
        self.assertEqual(rail["always_on_uA"], 0.0)
        self.assertGreater(rail["total_uA"], 0)

    def test_rail_that_stays_on_counts_its_divider_and_led(self):
        self._assert_on(_rail_audit()[0])
        self._assert_on(_rail_audit(["U9"], deps=[("U9", "always_on")])[0])

    def test_rail_behind_a_load_switch_with_a_driven_enable_is_off(self):
        for enable in ("gpio_controlled", "pg_daisy_chain"):
            with self.subTest(enable=enable):
                self._assert_off(_rail_audit(switches=[("U8", enable)])[0])

    def test_rail_behind_a_strapped_load_switch_stays_on(self):
        for enable in ("tied_to_rail", "always_on", "floating", "tied_to_ground"):
            with self.subTest(enable=enable):
                self._assert_on(_rail_audit(switches=[("U8", enable)])[0])

    def test_rail_that_another_source_holds_on_stays_on(self):
        driven, strapped = ("U8", "gpio_controlled"), ("U7", "tied_to_rail")
        self._assert_on(_rail_audit(["U9"], [driven], [("U9", "always_on")])[0])
        self._assert_on(_rail_audit(["U9"], [driven])[0])
        self._assert_on(_rail_audit(switches=[driven, strapped])[0])
        self._assert_on(_rail_audit(["U9"], [strapped], [("U9", "controlled")])[0])
        self._assert_on(_rail_audit(["U9", "U10"], deps=[("U9", "controlled"), ("U10", "always_on")])[0])

    def test_rail_with_only_driven_or_unfitted_sources_is_off(self):
        self._assert_off(_rail_audit(["U9", "U10"], deps=[("U9", "controlled"), ("U10", "controlled")])[0])
        self._assert_off(_rail_audit(["U9", "U10"], deps=[("U9", "controlled")], dnp={"U10"})[0])


class EnablePinOfTheRegulatorEntry(unittest.TestCase):
    def _entry(self, seq):
        comps = [_part("U9", "ic", "AP2112K-3.3", "Regulator_Linear:AP2112K-3.3")]
        comps[0]["pins"][0]["name"] = "~{SHDN}"
        reg = {"ref": "U9", "value": "AP2112K-3.3", "output_rail": "+3V3", "topology": "LDO"}
        nets = {"+3V3": [("U9", "2", "power_out")], "EN": [("U9", "1", "input"), ("J1", "1", "passive")]}
        comps.append(_part("J1", "connector", "Conn"))
        out = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}), {"power_regulators": [reg]}, seq)
        return out["rails"]["+3V3"]["current_paths"][0]

    def test_enable_read_by_the_sequencing_analysis_is_an_enable_pin(self):
        for en_source, state, note in (
                ("controlled", "can be disabled via EN", "estimated Iq (can be disabled via EN)"),
                ("always_on", "always-on", "estimated Iq (always-on, EN not switched)")):
            with self.subTest(en_source=en_source):
                e = self._entry({"dependencies": [{"regulator": "U9", "output_rail": "+3V3",
                                                   "en_source": en_source, "en_net": "EN"}]})
                self.assertIs(e["has_enable_pin"], True)
                self.assertEqual((e["likely_state"], e["note"]), (state, note))

    def test_regulator_with_no_enable_read_has_none(self):
        e = self._entry(None)
        self.assertIs(e["has_enable_pin"], False)
        self.assertEqual(e["note"], "estimated Iq (always-on, no EN pin detected)")


_TYPES = {"R": "resistor", "C": "capacitor", "D": "diode", "TP": "test_point", "U": "ic", "Q": "transistor",
          "J": "connector", "SW": "switch", "JP": "jumper"}


class WhatCanSwitchAnEnable(unittest.TestCase):
    """U9 feeds +3V3 from VIN; the sequencing analysis reads its enable net EN as controlled."""

    def _off(self, nets, labels=(), standalone=False, seq=True, dnp=()):
        """Whether U9 and its rail are off in sleep. *nets*: net -> (ref, pin number[, type[, name]])
        added to it; a part's type comes from its reference."""
        full = {"+3V3": [("U9", "2", "power_out", "VOUT"), ("R1", "1")], "GND": [("R1", "2")],
                "VIN": [("U9", "3", "power_in", "VIN")], "EN": [("U9", "1", "input", "EN")]}
        for net, pins in nets.items():
            full[net] = full.get(net, []) + pins
        refs = sorted({p[0] for pins in full.values() for p in pins})
        comps = [dict(_part(r, _TYPES[r.rstrip("0123456789")], "10k" if r[0] == "R" else "X"), dnp=r in dnp)
                 for r in refs]
        next(c for c in comps if c["reference"] == "U9")["pins"] = [
            {"number": "1", "name": "EN"}, {"number": "2", "name": "VOUT"}, {"number": "3", "name": "VIN"}]
        full = {n: {"name": n, "labels": [{"type": t, "name": n} for t in labels if n == "EN"],
                    "pins": [dict(component=p[0], pin_number=p[1], pin_type=(*p, "passive")[2],
                                  pin_name=(*p, "", "")[3]) for p in pins]}
                for n, pins in full.items()}
        reg = {"ref": "U9", "value": "AP2112K-3.3", "output_rail": "+3V3", "input_rail": "VIN", "topology": "LDO"}
        dep = {"regulator": "U9", "output_rail": "+3V3", "en_source": "controlled", "en_net": "EN"}
        rail = analyze_sleep_current(build_analysis_context(comps, full, {}, known_power_rails={"+3V3", "GND", "VIN"}),
                                     {"power_regulators": [reg]}, {"dependencies": [dep]} if seq else None,
                                     standalone_sheet=standalone)["rails"]["+3V3"]
        state = {p["ref"]: p["likely_state"] for p in rail["current_paths"]}
        off = state["U9"] == "can be disabled via EN"
        self.assertEqual(state["R1"] == "rail disabled during sleep", off, state)
        return off

    def test_nothing_that_can_switch_it_leaves_the_rail_on(self):
        for name, nets in {
                "test point only": {"EN": [("TP1", "1")]},
                "capacitor only": {"EN": [("C1", "1")], "GND": [("C1", "2")]},
                "divider with a clamp": {"EN": [("R2", "1"), ("R3", "1"), ("D1", "1")], "VIN": [("R2", "2")],
                                         "GND": [("R3", "2"), ("D1", "2")]},
                "another part's enable input": {"EN": [("U2", "1", "input", "EN")]},
                "sense input of a part that types no output": {"EN": [("U2", "1", "input", "IN-")]},
                "monitor input behind a resistor": {"EN": [("R2", "1")], "SOC_ADC": [("U2", "2", "output", "TXD0")],
                                                    "NODE": [("R2", "2"), ("U2", "1", "input", "SENSOR_VP")]},
                "resistor to a test point": {"EN": [("R2", "1")], "NODE": [("R2", "2"), ("TP1", "1")]},
                "pull-up to a supply that has a connector": {"EN": [("R2", "1")], "VIN": [("R2", "2"), ("J1", "1")]},
        }.items():
            for seq in (True, False):
                with self.subTest(name, seq=seq):
                    self.assertFalse(self._off(nets, seq=seq))

    def test_a_driver_on_it_switches_the_rail(self):
        for name, pin in {"MCU pin": ("U1", "1", "bidirectional", "PA0"),
                          "power good output": ("U1", "1", "open_collector", "PG"),
                          "output named like an enable": ("U1", "1", "output", "EN"),
                          "untyped IC pin": ("U1", "1", "passive", "GPIO4"),
                          "pin of a symbol that types every pin input": ("U1", "1", "input", "V_{REN}"),
                          "transistor": ("Q1", "3"), "connector": ("J1", "1"), "switch": ("SW1", "1"),
                          "jumper": ("JP1", "1")}.items():
            for seq in (True, False):
                with self.subTest(name, seq=seq):
                    self.assertTrue(self._off({"EN": [pin, ("R2", "1")], "VIN": [("R2", "2")]}, seq=seq))

    def test_an_output_or_port_pin_typed_input_still_switches_it(self):
        for name, off in (("GPIO7", True), ("PG", True), ("PRT_CTL1", True), ("SYNC", False), ("CSB", False)):
            with self.subTest(name):
                self.assertEqual(self._off({"EN": [("U1", "1", "input", name)],
                                            "TX": [("U1", "2", "output", "TXD0")]}), off)

    def test_a_driver_behind_a_resistor_or_diode_switches_the_rail(self):
        for ref in ("R2", "D1"):
            with self.subTest(ref):
                self.assertTrue(self._off({"EN": [(ref, "1")], "CTRL": [(ref, "2"), ("U1", "1", "output", "PA0")]}))

    def test_unfitted_driver_or_series_resistor_does_not_switch_it(self):
        nets = {"EN": [("R2", "1")], "CTRL": [("R2", "2"), ("U1", "1", "output", "PA0")]}
        for dnp in ("U1", "R2"):
            with self.subTest(dnp):
                self.assertFalse(self._off(nets, dnp={dnp}))

    def test_label_may_bring_a_driver_only_in_a_sheet_read_alone(self):
        for label in ("hierarchical_label", "global_label"):
            with self.subTest(label):
                self.assertTrue(self._off({}, labels=[label], standalone=True))
                self.assertFalse(self._off({}, labels=[label]))
        self.assertFalse(self._off({}, labels=["label"], standalone=True))


class LoadSwitchEnable(unittest.TestCase):
    def _off(self, enable_net, en_pins):
        comps = [_part("R1", "resistor", "1k"), _part("U8", "ic", "TPS22918"), _part("U1", "ic", "MCU")]
        nets = {"+3V3": [("U8", "2", "power_out"), ("R1", "1", "passive")], "GND": [("R1", "2", "passive")],
                "ON_NET": [("U8", "1", "input")] + en_pins}
        sa = {"power_path": [{"ref": "U8", "type": "load_switch", "enable_net": enable_net}],
              "power_sequencing_validation": {"power_tree": [
                  {"rail": "+3V3", "source": "U8", "source_type": "load_switch", "enable_type": "gpio_controlled"}]}}
        rail = analyze_sleep_current(_ctx(comps, nets, {"+3V3", "GND"}), sa, {})["rails"]["+3V3"]
        return [p["likely_state"] for p in rail["current_paths"]] == ["rail disabled during sleep"]

    def test_driven_enable_net_switches_the_rail(self):
        self.assertTrue(self._off("ON_NET", [("U1", "1", "output")]))
        self.assertFalse(self._off("ON_NET", []))

    def test_without_a_named_enable_net_the_power_tree_decides(self):
        self.assertTrue(self._off(None, [("U1", "1", "output")]))


if __name__ == "__main__":
    unittest.main()
