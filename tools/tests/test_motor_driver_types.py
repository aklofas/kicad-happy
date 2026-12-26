"""MD-DET driver_type of parts whose pin names do not say what they are.

Expected types come from the makers' data sheets:
- TI ULN2003A (SLRS027T p. 1) and ULN2803C (SLRS076B p. 1): arrays of NPN Darlington pairs;
  Toshiba ULN2803AFWG p. 1: "8ch Darlington Sink Driver" for relays, hammers, lamps and LEDs.
- Allegro A4988 p. 1: "DMOS Microstepping Driver with Translator".
- Trinamic TMC2208, TMC2209 and TMC5160 p. 1: drivers for two-phase stepper motors.
- TI DRV8300 (SLVSFG5D p. 1): three-phase BLDC gate driver.
- TI DRV8833 (SLVSAR1E p. 1): dual H-bridge; MPS MP6522 p. 1: H-bridge for DC brush motors.
- Allegro A4950 p. 1: full-bridge PWM motor driver; Toshiba TB67H451FNG p. 1: DC brushed.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


def records(value, lib_id="", pin_names=("1B", "1C"), kind="ic", mpn=""):
    comp = {"reference": "U1", "type": kind, "value": value, "lib_id": lib_id, "mpn": mpn,
            "footprint": "", "pins": []}
    nets = {f"N{i}": {"name": f"N{i}", "point_count": 0, "no_connect": False,
                      "has_pwr_flag": False, "labels": [],
                      "pins": [{"component": "U1", "pin_number": str(i), "pin_name": name,
                                "pin_type": "passive"}]}
            for i, name in enumerate(pin_names, 1)}
    return dd.detect_motor_drivers(
        build_analysis_context([comp], nets, {}, known_power_rails=set()))


def driver_type(*args, **kwargs):
    (entry,) = records(*args, **kwargs)
    return entry["driver_type"]


class DriverTypes(unittest.TestCase):
    def check(self, want, parts):
        for value, lib_id in parts:
            with self.subTest(value=value, lib_id=lib_id):
                self.assertEqual(driver_type(value, lib_id), want)

    def test_sink_arrays(self):
        self.check("sink_driver_array", (
            ("ULN2003A", "Transistor_Array:ULN2003A"),
            ("ULN2003ADR", "custom:ULN2003ADR"),
            ("ULN2803CDWR", "custom:ULN2803CDWR"),
            ("ULN2004AN", "custom:ULN2003"),
            ("", "Transistor_Array:ULN2003A")))

    def test_sink_array_text_does_not_call_it_a_motor_driver(self):
        (entry,) = records("ULN2003A", "Transistor_Array:ULN2003A")
        self.assertEqual(entry["summary"], "Sink driver array U1 (ULN2003A) [sink_driver_array]")
        self.assertEqual(entry["description"], "Detected sink driver array IC U1.")

    def test_stepper_drivers(self):
        self.check("stepper", (
            ("A4983", ""), ("A4988", "Driver_Motor:A4988"), ("TMC2100-LA", ""),
            ("TMC2130-LA", ""), ("TMC2208-LA-T", ""), ("TMC2209-LA", ""),
            ("TMC5160A-TA", ""), ("TB67S109AFNG", ""), ("X_Axis", "Driver_Motor:TMC2209-LA")))

    def test_three_phase_gate_drivers(self):
        self.check("gate_driver", (
            ("DRV8301", "Driver_Motor:DRV8301"), ("DRV8302DCA", ""), ("DRV8303", ""),
            ("DRV83053PHP", ""), ("MP6530", ""), ("DRV8300N or FD6288", "")))

    def test_half_bridge_gate_drivers_keep_their_type(self):
        self.check("gate_driver", (("IR2104", ""), ("UCC21520DW", ""), ("L6384E", "")))

    def test_h_bridges_keep_their_type(self):
        self.check("dc_brushed_h_bridge", (
            ("DRV8833PWP", "Driver_Motor:DRV8833PWP"), ("DRV8835DSSR", ""), ("DRV8842PWPR", ""),
            ("DRV8871DDA", ""), ("A4950E", ""), ("TB6612FNG", ""), ("TB67H451FNG", ""),
            ("L293D", ""), ("L298N", ""), ("MP6522", "")))

    def test_stepper_pins_still_name_a_stepper(self):
        self.assertEqual(driver_type("NBC3111", "custom:TB67S149FG", ("STEP", "DIR")), "stepper")

    def test_the_value_wins_over_the_symbol_and_the_library(self):
        for value, lib_id, want in (
                ("DRV8833PWP", "a4988_carrier:DRV8833PWP", "dc_brushed_h_bridge"),
                ("L298N", "ULN2003_board:L298N", "dc_brushed_h_bridge"),
                ("M1", "ULN2003_board:L298N", "dc_brushed_h_bridge"),
                ("DRV8871", "IR2104_lib:DRV8871", "dc_brushed_h_bridge"),
                ("ULN2803A", "TMC2209_board:ULN2803A", "sink_driver_array"),
                ("A4988", "ULN2003_board:A4988", "stepper")):
            with self.subTest(value=value, lib_id=lib_id):
                self.assertEqual(driver_type(value, lib_id), want)

    def test_the_mpn_wins_over_the_value_and_the_symbol(self):
        for value, lib_id, mpn, want in (
                ("X_Axis", "custom:ULN2003A", "TMC2209-LA", "stepper"),
                ("L293D", "custom:L293D", "ULN2003ADR", "sink_driver_array"),
                ("A4988", "Driver_Motor:A4988", "296-1979-5-ND", "stepper")):
            with self.subTest(value=value, mpn=mpn):
                self.assertEqual(driver_type(value, lib_id, mpn=mpn), want)

    def test_a_gate_driver_stays_one_when_no_single_family_is_named(self):
        for value, lib_id in (("X", "IR2104:SYM"), ("L6384 / L6201", ""), ("DRV8301 or DRV8871", "")):
            with self.subTest(value=value, lib_id=lib_id):
                self.assertEqual(driver_type(value, lib_id), "gate_driver")
        self.assertEqual(driver_type("X", "ULN2003_board:SYM"), "dc_brushed_h_bridge")

    def test_parts_beside_the_lists_get_no_wrong_type(self):
        for value in ("DRV8825", "DRV8834"):
            with self.subTest(value=value):
                self.assertEqual(records(value), [])
        self.assertEqual(records("ULN2003", "Connector:Conn_01x16", kind="connector"), [])


if __name__ == "__main__":
    unittest.main()
