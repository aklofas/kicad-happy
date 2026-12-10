"""A part with an empty Value is named by its symbol in finding text."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from detector_helpers import part_label  # noqa: E402
from domain_detectors import detect_power_path  # noqa: E402
from tools.tests.test_load_switch_not_regulator import _switch_ctx  # noqa: E402
from tools.tests.test_validation_w4 import ctx_of, ic, rule, vd  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"


def _power_path_summary(value, lib_id):
    entries = detect_power_path(_switch_ctx(value, lib_id))
    return [e["summary"] for e in entries]


def _pu001(value, lib_id):
    comp = ic("U2", value)
    comp["lib_id"] = lib_id
    ctx = ctx_of([comp], {"SENSOR_IRQ": [("U2", "5", "INT", "bidirectional")]}, set())
    return rule(vd.validate_pullups(ctx), "PU-001")


class PartLabel(unittest.TestCase):
    def test_value_wins(self):
        self.assertEqual(part_label({"value": "TPS2065", "lib_id": "A:B"}), "TPS2065")

    def test_symbol_when_value_empty(self):
        self.assertEqual(part_label({"value": "", "lib_id": "Interface_USB_:HUSB238"}), "HUSB238")

    def test_nothing_readable_is_empty(self):
        self.assertEqual(part_label({"value": "", "lib_id": ""}), "")
        self.assertEqual(part_label({}), "")


class EmptyValueLabels(unittest.TestCase):
    def test_power_path_summary_names_the_symbol_when_value_is_empty(self):
        got = _power_path_summary("", "Interface_USB_:HUSB238")
        self.assertEqual(len(got), 1, got)
        self.assertIn("(HUSB238)", got[0])
        self.assertNotIn("()", got[0])

    def test_power_path_summary_keeps_a_value(self):
        got = _power_path_summary("HUSB238", "Interface_USB_:HUSB238")
        self.assertIn("U1 (HUSB238) [", got[0])

    def test_pu001_names_the_symbol_when_value_is_empty(self):
        got = _pu001("", "MCU_Test:STM32F4")
        self.assertEqual(len(got), 1)
        self.assertIn("on U2 (STM32F4)", got[0]["description"])
        self.assertNotIn("()", got[0]["description"])

    def test_pu001_keeps_a_value(self):
        got = _pu001("MCU", "MCU_Test:STM32F4")
        self.assertIn("on U2 (MCU)", got[0]["description"])


def _lr001(value):
    led = {"reference": "D1", "type": "led", "value": value, "lib_id": "Device:LED"}
    ctx = ctx_of([led], {"+3V3": [("D1", "2", "A", "passive")], "GND": [("D1", "1", "K", "passive")]},
                 {"+3V3", "GND"})
    return rule(vd.validate_led_resistors(ctx), "LR-001")


class EmptyValueLabelsElsewhere(unittest.TestCase):
    def test_lr001_names_the_symbol_when_value_is_empty(self):
        got = _lr001("")
        self.assertEqual(len(got), 1, got)
        self.assertIn("LED D1 (LED) has no series", got[0]["description"])

    def test_no_finding_text_prints_a_bare_value(self):
        # every '<ref> (<value>)' in finding text goes through part_label
        bare = re.compile(r"""\(\{\w+(?:\.get\((['"])value\1,\s*(['"])\2\)|\[(['"])value\3\])\}\)""")
        for name in ("domain_detectors.py", "validation_detectors.py", "schematic/system_analyses.py",
                     "cross_analysis.py"):
            with self.subTest(name=name):
                text = (SCRIPTS / name).read_text(encoding="utf-8")
                self.assertEqual([m.group(0) for m in bare.finditer(text)], [])


if __name__ == "__main__":
    unittest.main()
