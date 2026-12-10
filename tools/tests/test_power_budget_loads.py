"""The power budget counts each die of a multi-pin LED through its own resistor, an
addressable LED as a flat 5 mA from any pin, and loads behind a fuse on the fused rail."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_power_budget  # noqa: E402


def _ctx(comps, nets, rails):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=nm, pin_type=t)
                                    for r, p, nm, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(comps, full, {}, known_power_rails=set(rails))


def _part(ref, kind, value, lib="Device:X", n=2, **extra):
    d = {"reference": ref, "type": kind, "value": value, "lib_id": lib, "footprint": "",
         "properties": {}, "pins": [{"number": str(i + 1), "name": "~"} for i in range(n)]}
    d.update(extra)
    return d


def _rgb_board(**r3_extra):
    comps = [_part("D1", "led", "LED_RABG", "Device:LED_RABG", n=4),
             _part("R3", "resistor", "150", **r3_extra),
             _part("R4", "resistor", "110"), _part("R5", "resistor", "110")]
    nets = {"+5V": [("D1", "2", "A", "passive")],
            "NR": [("D1", "1", "RK", "passive"), ("R3", "1", "~", "passive")],
            "NG": [("D1", "3", "GK", "passive"), ("R4", "1", "~", "passive")],
            "NB": [("D1", "4", "BK", "passive"), ("R5", "1", "~", "passive")],
            "GND": [("R3", "2", "~", "passive"), ("R4", "2", "~", "passive"),
                    ("R5", "2", "~", "passive")]}
    return comps, nets


def _loads(comps, nets, rails=("+5V", "GND")):
    out = analyze_power_budget(_ctx(comps, nets, rails), {})
    return out.get("rails", {})


class LedLoads(unittest.TestCase):
    def test_rgb_led_sums_each_die_through_its_resistor(self):
        comps, nets = _rgb_board()
        led = _loads(comps, nets)["+5V"]["other_loads"][0]
        # (5-2.0)/150 + 2 x (5-3.2)/110, each die at its own colour's forward voltage
        self.assertEqual(led["ref"], "D1")
        self.assertAlmostEqual(led["estimated_mA"], 52.7, delta=0.5)

    def test_unfitted_channel_resistor_is_not_a_channel(self):
        comps, nets = _rgb_board(dnp=True)
        led = _loads(comps, nets)["+5V"]["other_loads"][0]
        self.assertAlmostEqual(led["estimated_mA"], 5 + 2 * (5 - 3.2) / 110 * 1000, delta=0.5)

    def test_addressable_led_is_five_milliamps_from_any_pin(self):
        comps = [_part("D2", "led", "WS2812B", "LED:WS2812B", n=4), _part("R1", "resistor", "330")]
        nets = {"DIN": [("D2", "4", "DIN", "input"), ("R1", "1", "~", "passive")],
                "+5V": [("D2", "1", "VDD", "power_in")],
                "GND": [("D2", "3", "VSS", "power_in"), ("R1", "2", "~", "passive")]}
        loads = _loads(comps, nets)["+5V"]["other_loads"]
        self.assertEqual([(o["ref"], o["estimated_mA"]) for o in loads], [("D2", 5)])

    def test_two_pin_led_stays_five_milliamps(self):
        comps = [_part("D3", "led", "LED"), _part("R1", "resistor", "330")]
        nets = {"+5V": [("R1", "1", "~", "passive")],
                "N1": [("R1", "2", "~", "passive"), ("D3", "1", "A", "passive")],
                "GND": [("D3", "2", "K", "passive")]}
        loads = _loads(comps, nets)["+5V"]["other_loads"]
        self.assertEqual([(o["ref"], o["estimated_mA"]) for o in loads], [("D3", 5)])

    def test_mounting_pin_is_not_a_second_die(self):
        comps = [_part("D3", "led", "IR LED", n=3), _part("R1", "resistor", "330")]
        nets = {"+3V3": [("D3", "2", "A", "passive")],
                "N1": [("D3", "1", "K", "passive"), ("R1", "1", "~", "passive")],
                "GND": [("R1", "2", "~", "passive")],
                "MNT": [("D3", "3", "MNT", "passive")]}
        loads = _loads(comps, nets, rails=("+3V3", "GND"))["+3V3"]["other_loads"]
        self.assertEqual([(o["ref"], o["estimated_mA"]) for o in loads], [("D3", 5)])

    def test_unfitted_and_off_board_leds_add_no_load(self):
        for extra in ({"dnp": True}, {"on_board": False}):
            comps = [_part("D3", "led", "LED", **extra)]
            nets = {"+5V": [("D3", "1", "A", "passive")], "GND": [("D3", "2", "K", "passive")]}
            self.assertNotIn("+5V", _loads(comps, nets), extra)

    def test_led_behind_an_unfitted_resistor_is_not_counted(self):
        comps = [_part("D3", "led", "LED"), _part("R1", "resistor", "330", dnp=True)]
        nets = {"+5V": [("R1", "1", "~", "passive")],
                "N1": [("R1", "2", "~", "passive"), ("D3", "1", "A", "passive")],
                "GND": [("D3", "2", "K", "passive")]}
        self.assertNotIn("+5V", _loads(comps, nets))


class LedFalseLoads(unittest.TestCase):
    def _led(self, pins, nets_extra, value="LED", lib="Device:LED", resistors=()):
        comps = [_part("D3", "led", value, lib, n=len(pins))] + [_part(r, "resistor", v) for r, v in resistors]
        nets = {"+5V": [("D3", "1", pins[0], "passive")]}
        nets.update(nets_extra)
        return comps, nets

    def test_thermal_pad_is_not_a_die(self):
        for pad in ("PAD", "HEAT"):
            comps = [_part("D3", "led", "LED_1W", n=3), _part("R1", "resistor", "0.1")]
            nets = {"+5V": [("D3", "1", "A", "passive"), ("R1", "1", "~", "passive")],
                    "N1": [("D3", "2", "K", "passive"), ("R1", "2", "~", "passive")],
                    "GND": [("D3", "3", pad, "passive")]}
            loads = _loads(comps, nets)["+5V"]["other_loads"]
            self.assertEqual([(o["ref"], o["estimated_mA"]) for o in loads], [("D3", 5)], pad)

    def test_pad_net_does_not_become_the_leds_rail(self):
        comps = [_part("D3", "led", "LED_Pad", n=3), _part("R1", "resistor", "330")]
        nets = {"+5V": [("R1", "1", "~", "passive")],
                "N1": [("R1", "2", "~", "passive"), ("D3", "1", "A", "passive")],
                "N2": [("D3", "2", "K", "passive")],
                "Earth": [("D3", "3", "PAD", "passive")]}
        rails = _loads(comps, nets, rails=("+5V", "Earth", "GND"))
        self.assertEqual([(o["ref"], o["estimated_mA"]) for o in rails["+5V"]["other_loads"]], [("D3", 5)])
        self.assertNotIn("Earth", rails)

    def test_resistor_pack_counts_once_per_die(self):
        # a multi-unit pack arrives as one component entry per unit under the same reference
        def board(units):
            comps = [_part("D1", "led", "LED_RGB", "Device:LED_RGB", n=4)]
            comps += [_part("R27", "resistor", "33", "Device:R_Pack04_Split") for _ in range(units)]
            nets = {"+3V3": [("D1", "1", "A", "passive")],
                    "N1": [("D1", "2", "RK", "passive"), ("R27", "1", "~", "passive")],
                    "N2": [("D1", "3", "GK", "passive")], "N3": [("D1", "4", "BK", "passive")],
                    "GND": [("R27", "2", "~", "passive")]}
            return _loads(comps, nets, rails=("+3V3", "GND"))["+3V3"]["other_loads"][0]["estimated_mA"]
        self.assertEqual(board(3), board(1))

    def test_part_typed_led_without_diode_pins_keeps_the_flat_load(self):
        comps = [_part("RGB0", "led", "Conn_01x04", "Connector_Generic:Conn_01x04", n=4)]
        nets = {"+5V": [("RGB0", "1", "Pin_1", "passive")], "N1": [("RGB0", "2", "Pin_2", "passive")],
                "N2": [("RGB0", "3", "Pin_3", "passive")], "N3": [("RGB0", "4", "Pin_4", "passive")]}
        loads = _loads(comps, nets)["+5V"]["other_loads"]
        self.assertEqual([o["estimated_mA"] for o in loads], [5])

    def _numbered(self, value, lib, desc="", ref="D1"):
        comp = _part(ref, "led", value, lib, n=4)
        comp["description"] = desc
        nets = {"N0": [(ref, "1", "1", "passive")], "N1": [(ref, "2", "2", "passive")],
                "+3V3": [(ref, "3", "3", "passive")], "N3": [(ref, "4", "4", "passive")],
                "GND": []}
        return [comp, _part("R1", "resistor", "330")], nets

    def test_led_with_only_numbered_pins_is_one_flat_load_on_the_rail_it_touches(self):
        comps, nets = self._numbered("LED_ARGB", "Device:LED_ARGB")
        loads = _loads(comps, nets, rails=("+3V3", "GND"))["+3V3"]["other_loads"]
        self.assertEqual([(o["ref"], o["estimated_mA"]) for o in loads], [("D1", 5)])

    def test_numbered_pin_led_is_found_by_its_value_or_description(self):
        for value, lib, desc in (("FixLed307", "Misc:Part", ""), ("XL-2012RGBC", "Misc:Part", ""),
                                 ("Part", "Misc:Part", "RGB LED, common anode")):
            comps, nets = self._numbered(value, lib, desc)
            loads = _loads(comps, nets, rails=("+3V3", "GND"))["+3V3"]["other_loads"]
            self.assertEqual([o["estimated_mA"] for o in loads], [5], value)

    def test_numbered_trimmer_typed_led_adds_no_load(self):
        comps, nets = self._numbered("10k", "Device:BOURNS_3362P")
        rails = _loads(comps, nets, rails=("+3V3", "GND"))
        self.assertEqual(rails.get("+3V3", {}).get("other_loads", []), [])

    def test_two_unit_numbered_led_counts_once(self):
        comps, nets = self._numbered("LED_ARGB", "Device:LED_ARGB")
        comps.append(dict(comps[0]))
        loads = _loads(comps, nets, rails=("+3V3", "GND"))["+3V3"]["other_loads"]
        self.assertEqual(len(loads), 1)

    def test_low_value_series_resistor_is_computed(self):
        comps, nets = _rgb_board()
        comps[1]["value"] = "4R7"
        led = _loads(comps, nets)["+5V"]["other_loads"][0]
        self.assertAlmostEqual(led["estimated_mA"], (5 - 2.0) / 4.7 * 1000 + 2 * (5 - 3.2) / 110 * 1000, delta=1)

    def test_milliohm_shunt_is_not_a_series_resistor(self):
        comps, nets = _rgb_board()
        comps[1]["value"] = "0.1"
        led = _loads(comps, nets)["+5V"]["other_loads"][0]
        self.assertAlmostEqual(led["estimated_mA"], 5 + 2 * (5 - 3.2) / 110 * 1000, delta=0.5)


class MultiDieLedPinNames(unittest.TestCase):
    def _rail_loads(self, pins, ohms, rail="+3V3"):
        comps = [_part("D1", "led", "LED_RGB", "Device:LED_RGB", n=len(pins))]
        nets = {rail: [("D1", "1", pins[0], "passive")], "GND": []}
        for i, (name, r) in enumerate(zip(pins[1:], ohms), start=2):
            comps.append(_part(f"R{i}", "resistor", r))
            nets[f"N{i}"] = [("D1", str(i), name, "passive"), (f"R{i}", "1", "~", "passive")]
            nets["GND"].append((f"R{i}", "2", "~", "passive"))
        return _loads(comps, nets, rails=(rail, "GND"))[rail]["other_loads"]

    def test_common_plus_pin_with_signed_die_pins_is_a_multi_die_led(self):
        led = self._rail_loads(["COM+", "R-", "G-", "B-"], ["1k", "2k7", "1k"])[0]
        # (3.3 - 2.0) / 1k + (3.3 - 3.2) / 2k7 + (3.3 - 3.2) / 1k, each die at its own colour
        self.assertAlmostEqual(led["estimated_mA"], 1.4, delta=0.2)

    def test_die_pins_named_by_anode_and_colour_letter_are_dies(self):
        led = self._rail_loads(["COM_A", "AR", "AG", "AB"], ["150", "110", "110"], "+5V")[0]
        self.assertAlmostEqual(led["estimated_mA"], 52.7, delta=0.5)

    def test_numbered_anode_pins_are_dies(self):
        led = self._rail_loads(["COMMON_ANODE", "LED_1_A", "LED_2_A", "LED_3_A"],
                               ["1k", "1k", "1k"], "+5V")[0]
        self.assertNotEqual(led["estimated_mA"], 5)

    def test_colour_word_pins_set_the_die_colour(self):
        led = self._rail_loads(["COM_A", "RED", "GRN", "BLU"], ["150", "110", "110"], "+5V")[0]
        self.assertAlmostEqual(led["estimated_mA"], 52.7, delta=0.5)


class EsdArrayAndUnfittedIcLoads(unittest.TestCase):
    def _board(self, esd_extra=None, mcu_extra=None, with_mcu=True):
        comps = [_part("U1", "ic", "USBLC6-2SC6", "Power_Protection:USBLC6-2SC6", n=2,
                       **(esd_extra or {}))]
        nets = {"+3V3": [("U1", "1", "VBUS", "power_in")], "GND": [("U1", "2", "GND", "power_in")]}
        if with_mcu:
            comps.append(_part("U2", "ic", "RP2040", "MCU_RaspberryPi:RP2040", n=2,
                               **(mcu_extra or {})))
            nets["+3V3"].append(("U2", "1", "IOVDD", "power_in"))
            nets["GND"].append(("U2", "2", "GND", "power_in"))
        return _loads(comps, nets, rails=("+3V3", "GND"))

    def test_esd_array_draws_its_leakage_not_a_supply_current(self):
        rail = self._board()["+3V3"]
        self.assertEqual({i["ref"]: i["estimated_mA"] for i in rail["ics"]},
                         {"U1": 0.005, "U2": 50})
        self.assertAlmostEqual(rail["estimated_load_mA"], 50.005)

    def test_esd_array_alone_still_makes_the_rail(self):
        rail = self._board(with_mcu=False)["+3V3"]
        self.assertEqual([(i["ref"], i["estimated_mA"]) for i in rail["ics"]], [("U1", 0.005)])

    def test_unfitted_ic_is_not_a_load(self):
        for extra in ({"dnp": True}, {"on_board": False}):
            rail = self._board(mcu_extra=extra)["+3V3"]
            self.assertEqual([i["ref"] for i in rail["ics"]], ["U1"], extra)

    def test_rail_whose_only_load_is_unfitted_leaves_the_budget(self):
        comps = [_part("U2", "ic", "RP2040", n=2, dnp=True)]
        nets = {"+3V3": [("U2", "1", "IOVDD", "power_in")], "GND": [("U2", "2", "GND", "power_in")]}
        self.assertNotIn("+3V3", _loads(comps, nets, rails=("+3V3", "GND")))

    def test_fitted_ic_keeps_its_load(self):
        rail = self._board(mcu_extra={"dnp": False})["+3V3"]
        self.assertEqual(rail["ic_count"], 2)

    def test_helper_names_arrays_by_keyword_or_library_only_for_ics(self):
        from detector_helpers import is_esd_array_ic
        self.assertTrue(is_esd_array_ic(_part("U1", "ic", "TPD4S012", "Device:X")))
        self.assertTrue(is_esd_array_ic(_part("U1", "ic", "XYZ", "Power_Protection:Foo")))
        self.assertFalse(is_esd_array_ic(_part("U1", "ic", "RP2040")))
        self.assertFalse(is_esd_array_ic(_part("D1", "diode", "PESD5V0S1BL")))


class FusePassThrough(unittest.TestCase):
    def _fused(self, far):
        comps = [_part("F1", "fuse", "500mA"),
                 _part("U1", "ic", "USBLC6-2SC6", "Power_Protection:USBLC6", n=2)]
        nets = {"VBUS": [("F1", "1", "~", "passive")],
                far: [("F1", "2", "~", "passive"), ("U1", "1", "VCC", "power_in")],
                "GND": [("U1", "2", "GND", "power_in")]}
        return _loads(comps, nets, rails=("VBUS", "GND"))

    def test_ic_behind_a_fuse_loads_the_fused_rail(self):
        rails = self._fused("N$1")
        self.assertEqual([i["ref"] for i in rails["VBUS"]["ics"]], ["U1"])

    def test_fuse_to_a_named_rail_does_not_alias_it(self):
        comps = [_part("F1", "fuse", "500mA"), _part("U1", "ic", "XYZ", n=2)]
        nets = {"VBUS": [("F1", "1", "~", "passive")],
                "+5V": [("F1", "2", "~", "passive"), ("U1", "1", "VCC", "power_in")],
                "GND": [("U1", "2", "GND", "power_in")]}
        rails = _loads(comps, nets, rails=("VBUS", "+5V", "GND"))
        self.assertEqual(rails["+5V"]["ic_count"], 1)
        self.assertNotIn("VBUS", rails)


def _shared_output(u3_extra):
    """An unfitted U3 and a fitted U1 regulate the same +3.3V net, which feeds U2."""
    comps = [_part("U1", "ic", "TPS561243", "Regulator:TPS561243", 3),
             dict(_part("U3", "ic", "TPS561243", "Regulator:TPS561243", 3), **u3_extra),
             _part("U2", "ic", "ESP32-S3", "RF:ESP32", 2)]
    nets = {"+3.3V": [("U1", "2", "OUT", "power_out"), ("U3", "2", "OUT", "power_out"),
                      ("U2", "1", "VDD", "power_in")],
            "GND": [("U2", "2", "GND", "power_in")]}
    regs = [{"ref": r, "value": "TPS561243", "output_rail": "+3.3V", "topology": "switching",
             "estimated_vout": 3.3} for r in ("U1", "U3")]
    return analyze_power_budget(_ctx(comps, nets, ("+3.3V", "GND")),
                                {"power_regulators": regs}).get("rails", {})


class UnfittedRegulators(unittest.TestCase):
    def test_rail_names_its_fitted_regulator_when_an_unfitted_one_shares_it(self):
        for extra in ({"dnp": True}, {"value": "TPS561243 DNP"}):
            self.assertEqual(_shared_output(extra)["+3.3V"]["regulator"]["ref"], "U1", extra)

    def test_unfitted_regulators_output_net_keeps_its_loads(self):
        comps = [_part("U3", "ic", "TPS561243", "Regulator:TPS561243", 3, dnp=True),
                 _part("U2", "ic", "ESP32-S3", "RF:ESP32", 2)]
        nets = {"RAIL_X": [("U3", "2", "OUT", "power_out"), ("U2", "1", "VDD", "power_in")],
                "GND": [("U2", "2", "GND", "power_in")]}
        regs = [{"ref": "U3", "value": "TPS561243", "output_rail": "RAIL_X",
                 "topology": "switching", "estimated_vout": 3.3}]
        rails = analyze_power_budget(_ctx(comps, nets, ("GND",)),
                                     {"power_regulators": regs}).get("rails", {})
        self.assertIn("RAIL_X", rails)
        self.assertNotIn("regulator", rails["RAIL_X"])
        self.assertGreater(rails["RAIL_X"]["estimated_load_mA"], 0)


if __name__ == "__main__":
    unittest.main()
