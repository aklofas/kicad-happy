"""An oscillator word in an IC's library names the sheet when the part's description names
another part (Altium import libraries carry the sheet name in every symbol name). A part whose own
Value names an oscillator is detected as one whatever its library and description."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.classify import classify_component as cc  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
import signal_detectors as sd  # noqa: E402

LIB = "rf_main-altium-import:Local Oscillator_0_"


class SheetWordOscillator(unittest.TestCase):
    def test_a_sensor_and_a_flip_flop_on_the_sheet_are_ics(self):
        self.assertEqual(cc("U10", LIB + "MCP9801_0", "MCP9801",
                            description="2-Wire High-Accuracy Temperature Sensor"), "ic")
        self.assertEqual(cc("U11", LIB + "74LCX74M_0", "PO74G74A",
                            description="Low Voltage Dual D-Type Positive Edge-Triggered Flip-Flop"), "ic")

    def test_the_sheet_oscillator_stays_one(self):
        self.assertEqual(cc("U8", LIB + "SI570_0", "SI570", description="I2C programmable XO"), "oscillator")
        self.assertEqual(cc("U9", LIB + "SPXO_0", "SPXO-25M", description="SPXO 25MHz"), "oscillator")

    def test_a_part_in_kicads_oscillator_library_is_one_whatever_its_description(self):
        self.assertEqual(cc("U1", "Oscillator:Foo", "Foo", description="3.3V 50MHz LVCMOS SMD"), "oscillator")

    def test_oscillator_library_parts_keep_their_type(self):
        for lib, value, desc in (("Oscillator:ASE-xxxMHz", "ASE-24MHz", ""),
                                 ("Oscillator:Si5351A-B-GT", "Si5351A", "I2C-programmable any-frequency CMOS clock generator"),
                                 ("dk_Clock-Timing-Programmable-Timers-and-Oscillators:NE555P", "NE555P",
                                  "IC OSC SINGLE TIMER 100KHZ 8-DIP")):
            with self.subTest(lib=lib):
                self.assertEqual(cc("U1", lib, value, description=desc), "oscillator")


def _active_oscillators(value, lib_id, description):
    comp = {"reference": "U10", "type": "ic", "value": value, "lib_id": lib_id, "description": description,
            "footprint": "", "pins": [{"number": "1", "name": "SDA"}, {"number": "2", "name": "VDD"}]}
    nets = {n: {"name": n, "pins": [dict(component="U10", pin_number=p, pin_name=pn, pin_type="passive")],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, p, pn in (("SDA", "1", "SDA"), ("+3V3", "2", "VDD"))}
    ctx = build_analysis_context([comp], nets, {}, known_power_rails={"+3V3"})
    return [x for x in sd.detect_crystal_circuits(ctx) if x.get("type") == "active_oscillator"]


class SheetWordActiveOscillator(unittest.TestCase):
    def test_an_ic_named_another_part_is_not_an_active_oscillator(self):
        self.assertEqual(_active_oscillators("MCP9801", LIB + "MCP9801_0",
                                             "2-Wire High-Accuracy Temperature Sensor"), [])

    def test_a_stock_library_part_with_a_bare_description_is_one(self):
        self.assertEqual(len(_active_oscillators("Foo", "Oscillator:Foo", "3.3V 50MHz LVCMOS SMD")), 1)

    def test_an_ic_described_as_an_oscillator_still_is(self):
        self.assertEqual(len(_active_oscillators("DSC1001", "Oscillator:DSC1001", "MEMS oscillator")), 1)

    def test_an_ic_whose_value_names_an_oscillator_is_one_whatever_its_description(self):
        for lib_id in ("Custom:SiT8008", LIB + "SiT8008_0"):
            with self.subTest(lib_id=lib_id):
                (osc,) = _active_oscillators("SiT8008BI-12-33E-25.000000", lib_id,
                                             "1-110 MHz LVCMOS output, 2.5 x 2.0 mm")
                self.assertEqual((osc["rule_id"], osc["reference"]), ("XL-DET", "U10"))

    def test_a_flip_flop_on_the_sheet_is_not_an_active_oscillator(self):
        self.assertEqual(_active_oscillators("PO74G74A", LIB + "74LCX74M_0",
                                             "Low Voltage Dual D-Type Positive Edge-Triggered Flip-Flop"), [])


if __name__ == "__main__":
    unittest.main()
