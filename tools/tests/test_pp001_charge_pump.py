import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context
from signal_detectors import audit_power_pin_dc_paths


def _pp001(value, pins, caps, ref="U1", dnp=(), extra=(), lib_id="", net_names=None):
    """{pin name: severity} of a part whose *pins* (all power_in) each sit on a net of their own,
    unnamed unless *net_names* names it. *caps* are pairs of pin names, GND or +12V; the capacitors in *dnp* (C1, C2, ...) are not fitted.
    *extra* holds (reference, type, net) of parts that sit on a pin's net as well."""
    comps = [{"reference": ref, "type": "ic", "value": value, "lib_id": lib_id, "mpn": ""}]
    nets, labels = {}, dict(net_names or {})

    def _pin(net, component, number, name, pin_type):
        label = net if net in ("GND", "+12V") else labels.setdefault(net, f"__unnamed_{len(labels)}")
        nets.setdefault(label, {"name": label, "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                                "labels": [], "pins": []})["pins"].append(
            dict(component=component, pin_number=number, pin_name=name, pin_type=pin_type))

    for i, name in enumerate(pins, 1):
        _pin(name, ref, str(i), name, "power_in")
    _pin("GND", ref, "90", "GND", "power_in")
    _pin("+12V", ref, "91", "VM", "power_in")
    for i, (a, b) in enumerate(caps, 1):
        comps.append({"reference": f"C{i}", "type": "capacitor", "value": "100n", "dnp": f"C{i}" in dnp})
        _pin(a, f"C{i}", "1", "", "passive")
        _pin(b, f"C{i}", "2", "", "passive")
    for r, kind, net in extra:
        comps.append({"reference": r, "type": kind, "value": ""})
        _pin(net, r, "1", "", "passive")
    ctx = build_analysis_context(comps, nets, {}, known_power_rails={"+12V"})
    return {f["pins"][0].split("(")[1][:-1]: f["severity"] for f in audit_power_pin_dc_paths(ctx)}


RS232 = ["C1+", "C1-", "C2+", "C2-", "V+", "V-"]
RS232_CAPS = [("C1+", "C1-"), ("C2+", "C2-"), ("V+", "+12V"), ("V-", "GND")]
OLED = ["C1P", "C1N", "C2P", "C2N", "VCC"]
OLED_CAPS = [("C1P", "C1N"), ("C2P", "C2N"), ("VCC", "GND")]


class PumpPins(unittest.TestCase):
    def test_flying_capacitor_pins(self):
        for a, b in (("CP1", "CP2"), ("CPH", "CPL"), ("CP", "CN"), ("C1+", "C1-"), ("C2P", "C2N")):
            with self.subTest(a=a):
                self.assertEqual(_pp001("DRIVER", [a, b], [(a, b)]), {})

    def test_a_flying_capacitor_pin_with_its_capacitor_to_ground_stays_reported(self):
        self.assertEqual(_pp001("DRIVER", ["CP1", "CP2"], [("CP1", "GND"), ("CP2", "GND")]),
                         {"CP1": "error", "CP2": "error"})

    def test_an_unfitted_flying_capacitor_does_not_count(self):
        self.assertEqual(_pp001("DRIVER", ["CP1", "CP2"], [("CP1", "CP2")], dnp=("C1",)),
                         {"CP1": "error", "CP2": "error"})

    def test_a_capacitor_to_a_pin_of_another_name_is_no_flying_capacitor(self):
        self.assertEqual(_pp001("DRIVER", ["CP1", "VDD"], [("CP1", "VDD")]), {"CP1": "error", "VDD": "error"})

    def test_reservoir_pin_with_its_capacitor_to_the_supply(self):
        for name in ("VCP", "CP"):
            with self.subTest(name=name):
                self.assertEqual(_pp001("DRIVER", [name], [(name, "+12V")]), {})

    def test_reservoir_pin_decoupled_to_ground_needs_a_flying_capacitor(self):
        self.assertEqual(_pp001("SENSOR", ["VCP", "CP", "CN"], [("VCP", "GND"), ("CP", "CN")]), {})
        self.assertEqual(_pp001("SYNTHESIZER", ["VCP"], [("VCP", "GND")]), {"VCP": "error"})
        self.assertEqual(_pp001("SENSOR", ["VCP", "CP", "CN"], [("VCP", "GND"), ("CP", "CN")], dnp=("C2",)),
                         {"VCP": "error", "CP": "error", "CN": "error"})

    def test_a_pump_pin_with_another_part_on_its_net_stays_reported(self):
        self.assertEqual(_pp001("DRIVER", ["VCP"], [("VCP", "+12V")], extra=[("R1", "resistor", "VCP")]),
                         {"VCP": "error"})
        self.assertEqual(_pp001("DRIVER", ["VCP"], [("VCP", "+12V")], extra=[("TP1", "test_point", "VCP")]), {})

    def test_an_unannotated_part_stays_reported(self):
        self.assertEqual(_pp001("DRIVER", ["CP1", "CP2"], [("CP1", "CP2")], ref="U?"),
                         {"CP1": "error", "CP2": "error"})

    def test_rs232_reservoirs(self):
        self.assertEqual(_pp001("MAX232", RS232, RS232_CAPS), {})
        named = {"V+": "VS+", "V-": "VS-"}
        self.assertEqual(_pp001("MAX232", [named.get(p, p) for p in RS232],
                                [tuple(named.get(p, p) for p in c) for c in RS232_CAPS]), {})

    def test_rs232_reservoirs_need_both_flying_capacitors(self):
        self.assertEqual(_pp001("MAX232", RS232, RS232_CAPS, dnp=("C2",)),
                         {"C2+": "error", "C2-": "error", "V+": "error", "V-": "error"})

    def test_the_supply_of_an_inverter_with_one_flying_capacitor_stays_reported(self):
        # ICL7660: V+ is the supply input
        self.assertEqual(_pp001("ICL7660", ["CP", "CN", "V+"], [("CP", "CN"), ("V+", "GND")]), {"V+": "error"})

    def test_oled_panel_supply(self):
        self.assertEqual(_pp001("ER-OLED0.96-1W", OLED, OLED_CAPS), {})
        self.assertEqual(_pp001("DISPLAY", OLED, OLED_CAPS, lib_id="Symbols:SSD1306"), {})

    def test_an_oled_panel_is_known_by_its_name_only(self):
        self.assertEqual(_pp001("UG-2832HSWEG02", OLED, OLED_CAPS), {"VCC": "error"})
        self.assertEqual(_pp001("UG-2832HSWEG02", OLED, OLED_CAPS, lib_id="Display:OLED-128x32"), {})

    def test_oled_panel_supply_without_the_flying_capacitors_stays_reported(self):
        self.assertEqual(_pp001("ER-OLED0.96-1W", ["VCC"], [("VCC", "GND")]), {"VCC": "error"})
        self.assertEqual(_pp001("ER-OLED0.96-1W", OLED, OLED_CAPS, dnp=("C1", "C2"))["VCC"], "error")

    def test_vcc_of_another_part_with_two_flying_capacitors_stays_reported(self):
        self.assertEqual(_pp001("MAX232", RS232 + ["VCC"], RS232_CAPS + [("VCC", "GND")]), {"VCC": "error"})

    def test_drv8818_low_side_gate_drive(self):
        self.assertEqual(_pp001("DRV8818", ["VGD"], [("VGD", "GND")]), {})
        self.assertEqual(_pp001("DRIVER", ["VGD"], [("VGD", "GND")]), {"VGD": "error"})

    def test_an_internal_regulator_pin_keeps_its_info_record(self):
        self.assertEqual(_pp001("MMC5983MA", ["CAP"], [("CAP", "GND")]), {"CAP": "info"})
        # a pump pin by its wiring, on a net named as an internal rail
        self.assertEqual(_pp001("DRIVER", ["VCP"], [("VCP", "+12V")], net_names={"VCP": "VCAP_DRV"}), {"VCP": "info"})
        self.assertEqual(_pp001("DRV8353S", ["VGLS", "VCP"], [("VGLS", "GND"), ("VCP", "+12V")]), {"VGLS": "info"})


if __name__ == "__main__":
    unittest.main()
