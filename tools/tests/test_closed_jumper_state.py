# tools/tests/test_closed_jumper_state.py
"""A two-pin solder jumper whose name says it is closed, and a shorting link, conduct as built.
A selector, a removable jumper and a name that also says open keep their state."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.classify import classify_component, classify_jumper_default_state  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import audit_power_pin_dc_paths, detect_solder_jumpers  # noqa: E402


def _supply(ref, lib_id, value, footprint="", pads=2):
    """+3V3 - jumper - the supply pin of U1, which has only a capacitor besides."""
    comps = [{"reference": "U1", "type": "ic", "value": "MCU"},
             {"reference": "C1", "type": "capacitor", "value": "100n"},
             {"reference": ref, "type": classify_component(ref, lib_id, value, False, footprint),
              "value": value, "lib_id": lib_id, "footprint": footprint}]
    nets = {"+3V3": [(ref, "1", "passive")],
            "N_U1": [("U1", "1", "power_in"), (ref, "2", "passive"), ("C1", "1", "passive")],
            "GND": [("C1", "2", "passive")] + [(ref, str(n), "passive") for n in range(3, pads + 1)]}
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="", pin_type=t) for r, p, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+3V3"})
    jumpers = detect_solder_jumpers(ctx)
    dc = [f for f in audit_power_pin_dc_paths(ctx, solder_jumpers=jumpers) if f["rule_id"] == "PP-001"]
    return [j["default_state"] for j in jumpers], len(dc)


class ClosedJumperState(unittest.TestCase):
    def check(self, state, *rows):
        for value, lib_id, footprint in rows:
            with self.subTest(value=value, lib_id=lib_id, footprint=footprint):
                self.assertEqual(classify_jumper_default_state(value, lib_id, footprint), state)

    def test_closed_jumper_or_link_feeds_the_supply_pin(self):
        for name, refs in (("SB_Closed", ("SB1", "JP1")), ("SolderBridge_Closed", ("SB1", "JP1")),
                           ("SHORTNOHOLE", ("SH1", "JP1"))):
            for ref in refs:
                with self.subTest(name=name, ref=ref):
                    self.assertEqual(_supply(ref, "MyLib:" + name, name), (["bridged"], 0))

    def test_closed_name_in_the_symbol_the_footprint_or_the_whole_value(self):
        self.check("bridged", ("WP", "Import:SOLDERJUMPER_CLOSED", "Import:SOLDERJUMPER_CLOSEDWIRE"),
                   ("SOLDERJUMPERCLOSED", "Import:SOLDERJUMPERCLOSED", ""), ("WP", "Jumper_NC_Small", "MyLib:JP_0603_Closed"),
                   ("", "PCB_Utils:SB_Closed", ""), ("SB_Closed", "MyLib:Link", ""), ("JP2-NOCUT", "MyLib:JP2 shorted", ""),
                   ("Sgnd to Pgnd short", "Import:SHORTNOHOLE", "Import:SHORT_NOHOLE"), ("", "JSHORTNORMAL", ""))

    def test_open_footprint_or_symbol_keeps_the_open_state(self):
        self.check("open", ("SB_Closed", "MyLib:SB_Closed", "Jumper:SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm"),
                   ("Closed: 3V3", "Jumper:SolderJumper_2_Open", ""))

    def test_removable_jumper_stays_undecided(self):
        self.check("unknown", ("H-WX-1x2-LF(Closed)", "MyLib:JP1E", "MyLib:HN1x2(SMD)_H-WX-1x2-LF"),
                   ("JP_Closed", "MyLib:JP_Closed", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"))

    def test_selector_stays_undecided(self):
        self.check("unknown", ("SJ2W", "MyLib:SJ2W_Closed(1-2)", "MyLib:SJ_2_SMALL_12_TIED"),
                   ("SCL_HW:Open/SCL_SW:Close", "MyLib:JUMPER_SJ2W", ""), ("closed / opened", "JUMPER3", "JUMP3"))
        self.assertEqual(_supply("JP1", "MyLib:JP3_Closed", "JP3_Closed", pads=3)[0], ["unknown"])

    def test_names_that_only_hold_the_word(self):
        self.check("unknown", ("", "MyLib:Jumper_Enclosed", ""), ("", "MyLib:Jumper_Shortcut", ""),
                   ("Closed for 3V3", "MyLib:Jumper", ""), ("short to reset", "MyLib:Jumper", ""),
                   ("Jumper", "Closed_Parts:Jumper", "Closed_Parts:Jumper"), ("", "Jumper_NC_Small", ""))


if __name__ == "__main__":
    unittest.main()
