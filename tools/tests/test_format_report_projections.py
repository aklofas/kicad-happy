"""The compact and full Action reports project the schematic's source name, de-duplicated
protocol issues and device names; both are pinned byte-for-byte against goldens."""
import importlib.util, json, os, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = Path(__file__).resolve().parent / "fixtures"

_spec = importlib.util.spec_from_file_location("format_report_under_test", ROOT / "action" / "format-report.py")
FR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(FR)

SCHEMATIC = {
    "file": "legacy/board.kicad_sch",
    "statistics": {"total_components": 12, "unique_parts": 7, "total_nets": 9,
                   "total_no_connects": 1, "power_rails": ["+3V3", "+5V"]},
    "findings": [
        {"detector": "analyze_voltage_derating", "rule_id": "VD-001", "severity": "warning",
         "summary": "C1 (10uF) has marginal voltage derating on +5V (5.0V on 6V cap)"},
        {"detector": "analyze_voltage_derating", "rule_id": "VD-002", "severity": "error",
         "summary": "U1 exceeds datasheet absolute-max voltage on +3V3 (3.3V > 3.6V)"},
        {"detector": "analyze_voltage_derating", "rule_id": "VD-003", "severity": "warning",
         "summary": "R1 (10R) 0402 has marginal power derating (100mW / 63mW rated)"},
        {"detector": "analyze_voltage_derating", "rule_id": "VD-004", "severity": "info",
         "summary": "C2 is over-designed"},
    ],
    "protocol_compliance": {"findings": [
        {"protocol": "i2c", "sda_net": "SDA", "issues": ["pull-up too weak", "bus too long"],
         "devices": [{"ref": "U1"}, {"reference": "U2"}, "U3", {"value": "x"}, "U5", "U6"],
         "checks": {"pull_ups_present": {"status": "pass"},
                    "rise_time": {"sda": {"valid_400khz": True, "rise_time_ns": 250},
                                  "scl": {"valid_400khz": False, "rise_time_ns": 900}}}},
        {"protocol": "i2c", "sda_net": "SDA2", "issues": ["pull-up too weak", "address clash"],
         "devices": ["U7"], "checks": {"pull_ups_present": {"status": "fail"}}},
        {"protocol": "spi", "issues": ["bus too long", "no chip select"], "devices": []},
    ]},
}


def _render():
    with tempfile.TemporaryDirectory() as tmp:
        sch = os.path.join(tmp, "sch.json")
        with open(sch, "w", encoding="utf-8") as f:
            json.dump(SCHEMATIC, f)
        compact, _ = FR.format_report(sch, None, None, None, "all", "commercial")
        full = FR.format_full_report(sch, None, None, None, "commercial")
    return compact, full


class ReportProjectionsTest(unittest.TestCase):
    def test_reports_match_goldens(self):
        compact, full = _render()
        for name, text in (("compact", compact), ("full", full)):
            with open(GOLDEN / f"format_report_projections_{name}.md", encoding="utf-8", newline="") as f:
                self.assertEqual(text, f.read(), name)


class SleepTableTest(unittest.TestCase):
    """The rows of the sleep table add up to the total under it, whatever state a path is in."""

    PATHS = [("U1", "regulator_iq", 50.0, 0.0, "can be disabled via EN"),
             ("U2", "regulator_iq", 55.0, 55.0, "always-on"),
             ("R1", "pull_up", 330.0, 330.0, "worst-case (signal driven low)"),
             ("R2", "pull_up", 70.0, 0.0, "rail disabled during sleep"),
             ("R3/R4", "divider", 16.5, 16.5, "always conducting"),
             ("R5", "resistor_to_gnd", 33.0, 33.0, "always conducting"),
             ("D1", "led_indicator", 1300.0, 0.0, "GPIO off during sleep"),
             ("D2", "led_indicator", 900.0, 900.0, "always conducting"),
             ("R6", "rc_filter", 0.0, 0.0, "no DC path (shunt cap only)")]

    def test_rows_add_up_to_the_total(self):
        sleep = {"rails": {"+3V3": {"current_paths": [
                     {"ref": r, "value": "X", "type": t, "current_uA": c, "realistic_uA": s, "likely_state": st,
                      "note": "n"} for r, t, c, s, st in self.PATHS]}},
                 "total_estimated_sleep_uA": 1004.5, "conditional_pull_up_uA": 400.0, "realistic_total_uA": 1334.5}
        with tempfile.TemporaryDirectory() as tmp:
            sch = os.path.join(tmp, "sch.json")
            with open(sch, "w", encoding="utf-8") as f:
                json.dump({**SCHEMATIC, "sleep_current_audit": sleep, "findings": SCHEMATIC["findings"] + [
                    {"detector": "detect_power_regulators", "ref": "U2", "output_rail": "+3V3"}]}, f)
            lines = FR.format_full_report(sch, None, None, None, "commercial").splitlines()
            compact, _ = FR.format_report(sch, None, None, None, "all", "commercial")
        rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines if ln.startswith("| +3V3 |")]
        self.assertEqual([(r[1], r[3], r[4], r[5]) for r in rows],
                         [(f"{r} (X)", str(c), str(s), st) for r, _, c, s, st in self.PATHS])
        self.assertEqual(sum(float(r[4]) for r in rows), 1334.5)
        self.assertIn(f"**Total in sleep: {1334.5:.0f}µA** (always on: {1004.5:.0f}µA; "
                      "pull-ups, if their signals are driven low: 330µA)", lines)
        self.assertIn(f"- Sleep current: {1334.5:.0f}µA in sleep, {1004.5:.0f}µA of it always on (estimated)",
                      compact.splitlines())


if __name__ == "__main__":
    unittest.main()
