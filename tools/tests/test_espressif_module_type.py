"""An Espressif module or chip on a reference no type is mapped to is an ic; a development board is not.

Also covers the KiCad 4/5 rescue forms a symbol name can carry, which must not leak words from
the project name into the type decision."""
import sys, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.classify import classify_component, _symbol_name  # noqa: E402


class EspressifModule(unittest.TestCase):
    def test_wroom_value_on_an_m_reference_is_an_ic(self):
        self.assertEqual(classify_component("M401", "esp32:WROOM32", "WROOM32"), "ic")

    def test_esp_12e_on_an_esp_reference_is_an_ic(self):
        self.assertEqual(classify_component("ESP1", "x:ESP-12E", "ESP-12E"), "ic")

    def test_chip_variants_are_ics(self):
        for value in ("ESP32-C6", "ESP32-S3", "ESP32-S3-MINI-1", "ESP32-WROVER-E"):
            self.assertEqual(classify_component("M1", "x:" + value, value), "ic", value)

    def test_dev_board_is_not_a_module(self):
        self.assertEqual(classify_component(
            "MCU1", "x:ESP32-DEVKIT-V1", "ESP32-DEVKIT-V1"), "other")
        self.assertEqual(classify_component("MCU2", "x:ESP32_Thing", "ESP32_Thing"), "other")

    def test_dev_boards_naming_a_module_or_chip_are_not_modules(self):
        for value in ("NodeMCU-ESP-12E", "D1 mini ESP-12F", "XIAO ESP32-C3", "LOLIN32 ESP32-WROOM",
                      "TTGO ESP32-S3", "M5Stack ESP32-C3", "Feather ESP32-S2",
                      "ESP32-C3-DEVKITM-1", "ESP32-S3-DEVKITC-1", "ESP32-CAM-WROVER"):
            self.assertEqual(classify_component("MCU1", "x:" + value, value), "other", value)

    def test_module_on_a_dev_board_footprint_is_not_a_module(self):
        self.assertEqual(classify_component(
            "M1", "x:ESP32-WROVER-CAM-40P", "ESP32-WROVER-CAM-40P",
            footprint="x:ESP32-WROVER-DEV_ON_HEADERS_BARE"), "other")
        self.assertEqual(classify_component(
            "M1", "x:ESP32-WROVER-40P", "ESP32-WROVER",
            footprint="x:ESP32-WROVER-DEV_ON_HEADERS_BARE"), "other")

    def test_antenna_and_crystal_keep_their_type(self):
        self.assertEqual(classify_component("ANT1", "x:WIFI_ANT_ESP8266", "WIFI_ANT"), "connector")
        self.assertEqual(classify_component("Y1", "x:ESP32_XTAL", "40MHz"), "crystal")

    def test_module_word_in_a_rescued_symbol_name_is_not_read(self):
        self.assertEqual(classify_component(
            "kbQ", "kb5-rescue:SW_Push_45deg-sw_push_45deg-ESP32-S2-WROOM-rescue", "Q"), "other")


class RescueSymbolName(unittest.TestCase):
    def test_module_word_in_a_multiply_rescued_name_is_not_read(self):
        self.assertEqual(classify_component(
            "kbQ", "kb5-rescue:SW_Push-sw_push-ESP32-S2-WROOM-rescue-other-rescue", "Q"), "other")
        self.assertEqual(_symbol_name("k:sw-a-esp32-s2-wroom-rescue-other-rescue"), ("k", "sw"))

    def test_rescue_project_suffix_is_stripped(self):
        self.assertEqual(_symbol_name("proj:c-rescue-proj"), ("proj", "c"))

    def test_twice_rescued_name_keeps_the_first_word(self):
        self.assertEqual(
            _symbol_name("kb5-rescue:sw_push_45deg-sw_push_45deg-esp32-s2-wroom-rescue"),
            ("kb5-rescue", "sw_push_45deg"))

    def test_library_rescue_and_device_suffixes_still_strip(self):
        self.assertEqual(_symbol_name("p-rescue:tps560430-regulator_switching"),
                         ("p-rescue", "tps560430"))
        self.assertEqual(_symbol_name("x:cp-device"), ("x", "cp"))

    def test_capacitor_on_a_rescue_symbol_is_a_capacitor(self):
        self.assertEqual(classify_component("RF-C30", "proj:C-RESCUE-proj", "100n"), "capacitor")


if __name__ == "__main__":
    unittest.main()
