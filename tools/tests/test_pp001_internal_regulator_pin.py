import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context
from signal_detectors import audit_power_pin_dc_paths, _is_internal_regulator_pin


def _pp001(pin_name, net="__unnamed_3", value="MCU", lib_id="", mpn=""):
    comps = [{"reference": "U1", "type": "ic", "value": value, "lib_id": lib_id, "mpn": mpn},
             {"reference": "C1", "type": "capacitor", "value": "2.2u"}]
    nets = {net: {"name": net, "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                  "labels": [],
                  "pins": [dict(component="U1", pin_number="1", pin_name=pin_name, pin_type="power_in"),
                           dict(component="C1", pin_number="1", pin_name="", pin_type="passive")]},
            "GND": {"name": "GND", "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                    "labels": [],
                    "pins": [dict(component="C1", pin_number="2", pin_name="", pin_type="passive")]}}
    ctx = build_analysis_context(comps, nets, {}, known_power_rails={"+3V3"})
    return [f for f in audit_power_pin_dc_paths(ctx) if f["rule_id"] == "PP-001"]


class InternalRegulatorPin(unittest.TestCase):
    def test_internal_regulator_output_pins_are_info(self):
        for name in ("VCAP_1", "VCAP", "VDD_DR", "VDDCORE", "VDD_CORE", "VREG", "VREG12",
                     "VREG_OUT", "VREGOUT", "VREGA_OUT", "vcap_2", "VCAP1/PA0",
                     "VDDCR", "DCOUPL", "DCPL_VCO", "VR_ANA", "VR_DIG", "VR_PA", "REGN", "REG",
                     "CAP", "CAP/2.5V"):
            with self.subTest(name=name):
                self.assertEqual([x["severity"] for x in _pp001(name)], ["info"])

    def test_regulator_supply_inputs_keep_the_error(self):
        for name in ("VREG_VIN", "VREG_IN", "VREGIN", "VREG_AVDD", "VREG_PGND", "VDD",
                     "VDDCORE_IN", "VDD_CORE_VIN", "VCAP_IN", "VCAPIN"):
            f = _pp001(name)
            self.assertEqual([x["severity"] for x in f], ["error"], name)

    def test_part_qualified_regulator_outputs(self):
        # Each pin is the part's own regulator output or a bypass-only pin in its datasheet.
        for pin, part in (("VDD", "CP2102N-A02-GQFN28"), ("V3", "CH340G"), ("V3", "CH340K"),
                          ("VDD1", "ADUM4160BRWZ"), ("VDD2", "ADuM4160"),
                          ("VDD1", "ADuM3160"), ("VDD2", "ADUM3160BRWZ"),
                          ("VDD33", "USB3320C-EZK"), ("VDD18", "USB2244"), ("VDD18PLL", "USB2244-AEZG-06"),
                          ("VDD18", "USB2517-JZX"), ("VDD18PLL", "USB2517"),
                          ("VDDM", "TPSI3050QDWZRQ1"), ("VCCD", "CY8C4013LQI-411"),
                          ("VDD18", "ATM90E32AS")):
            with self.subTest(pin=pin, part=part):
                self.assertTrue(_is_internal_regulator_pin(pin, part))

    def test_same_names_on_other_parts_stay_supply_inputs(self):
        # USB3320 VDD18 is an external 1.8 V supply input (DS00001792E Table 2-1, pin 28).
        for pin, part in (("VDDM", "SX1509B"), ("VDD18", "USB3320C-EZK"), ("VDD", "STM32F103C8T6"),
                          ("V3", "CH343P"), ("VREF", "DAC8552"), ("VDD", "")):
            with self.subTest(pin=pin, part=part):
                self.assertFalse(_is_internal_regulator_pin(pin, part))

    def test_same_names_on_other_parts_keep_the_pp001_error(self):
        for pin, part in (("VDDM", "SX1509B"), ("VDD18", "USB3320C-EZK"), ("VDD", "STM32F103C8T6"),
                          ("V3", "CH343P"), ("VREF", "DAC8552")):
            with self.subTest(pin=pin, part=part):
                self.assertEqual([x["severity"] for x in _pp001(pin, value=part)], ["error"])

    def test_part_is_read_from_value_lib_id_and_mpn(self):
        for kw in ({"value": "CP2102N"}, {"value": "U_USB", "lib_id": "Interface_USB:CH340G"},
                   {"value": "ISO", "mpn": "ADUM4160BRWZ"}):
            pin = {"CP2102N": "VDD", "U_USB": "V3", "ISO": "VDD1"}[kw["value"]]
            with self.subTest(**kw):
                self.assertEqual([x["severity"] for x in _pp001(pin, **kw)], ["info"])

    def test_lan8720a_vddcr_is_an_internal_ldo_rail(self):
        f = _pp001("VDDCR", value="LAN8720A")
        self.assertEqual([x["severity"] for x in f], ["info"])
        self.assertIn("on internal-LDO rail", f[0]["summary"])


if __name__ == "__main__":
    unittest.main()
