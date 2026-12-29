# tools/tests/test_closed_jumper_state.py
"""A two-pin solder jumper whose name says it is closed, a shorting link, and a fitted 0 ohm part on
chip resistor pads conduct as built. An unfitted 0 ohm part, a selector, a removable jumper and a name that also says open keep their state."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.classify import classify_component, classify_jumper_default_state  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import audit_power_pin_dc_paths, audit_rail_sources, detect_solder_jumpers  # noqa: E402


R_0402 = "Resistor_SMD:R_0402_1005Metric"


def _board(ref, lib_id, value, footprint="", pads=2, dnp=False, flag=False):
    """+3V3 - jumper - the supply pin of U1, which has only a capacitor besides. The jumper detections and the context."""
    comps = [{"reference": "U1", "type": "ic", "value": "MCU"},
             {"reference": "C1", "type": "capacitor", "value": "100n"},
             {"reference": ref, "type": classify_component(ref, lib_id, value, False, footprint),
              "value": value, "lib_id": lib_id, "footprint": footprint, "dnp": dnp}]
    nets = {"+3V3": [(ref, "1", "passive")],
            "N_U1": [("U1", "1", "power_in"), (ref, "2", "passive"), ("C1", "1", "passive")],
            "GND": [("C1", "2", "passive")] + [(ref, str(n), "passive") for n in range(3, pads + 1)]}
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="", pin_type=t) for r, p, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": flag and n == "+3V3", "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+3V3"})
    return detect_solder_jumpers(ctx), ctx


def _supply(*args, **kw):
    """The jumper's state, and the number of PP-001 on U1's pin."""
    jumpers, ctx = _board(*args, **kw)
    dc = [f for f in audit_power_pin_dc_paths(ctx, solder_jumpers=jumpers) if f["rule_id"] == "PP-001"]
    return [j["default_state"] for j in jumpers], len(dc)


def _rail(*args, **kw):
    """The rail-source rules reported on the net of U1's pin, with a source declared on +3V3."""
    jumpers, ctx = _board(*args, flag=True, **kw)
    return [f["rule_id"] for f in audit_rail_sources(ctx, solder_jumpers=jumpers) if f["nets"][0] == "N_U1"]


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

    def test_closed_symbol_counts_by_the_footprint_it_is_drawn_on(self):
        jumper = ("Jumper_Closed", "MyLib:Jumper_Closed")
        self.check("unknown", *(jumper + (fp,) for fp in (
            "MyLib:CONN-TH_2P-P2.54", "MyLib:HDR-2", "MyLib:SIP-2", "MyLib:TSW-102", "Connector_PinHeader_2.54mm:P2.54_2pin",
            "Connector_PinHeader_2.54mm:SJ_2", "MyLib:HDR-2_Closed", "MyLib:Jumper_Closed", "MyLib:HDR-2_shorted",
            "MyLib:MSB_2", "MyLib:Shorting_Block", "MyLib:TSW-102_Short")))
        self.check("bridged", *(jumper + (fp,) for fp in (
            "", "~", "MyLib:SJ_1_SMALLER_TIED", "MyLib:SB_2", "MyLib:Solder_Bridge", "MyLib:SOLDER-JUMPER_1-WAY",
            "MyLib:JP_0603_Closed", "MyLib:SHORT_NOHOLE", "MyLib:xess-JSHORT")))
        for name in ("SB_Closed", "SHORTNOHOLE"):
            self.check("unknown", (name, "MyLib:" + name, "MyLib:HDR-2"), (name, "MyLib:Link", "MyLib:CONN-TH_2P-P2.54"))
        for fp, expect in (("MyLib:CONN-TH_2P-P2.54", (["unknown"], 1)), ("MyLib:SJ_2", (["bridged"], 0))):
            with self.subTest(fp=fp):
                self.assertEqual(_supply("JP1", "MyLib:Jumper_Closed", "Jumper_Closed", fp), expect)

    def test_link_on_a_chip_footprint_stays_undecided_fitted_or_not(self):
        for value, dnp in (("Jumper_Closed", False), ("Jumper_Closed", True), ("DNP", False)):
            for fp in ("Resistor_SMD:R_0402_1005Metric", "MyLib:0603"):
                with self.subTest(value=value, dnp=dnp, fp=fp):
                    self.assertEqual(_supply("JP1", "MyLib:Jumper_Closed", value, fp, dnp=dnp), (["unknown"], 1))

    def test_copper_bridge_marked_dnp_stays_closed(self):
        for fp in ("MyLib:SJ_2", "Jumper:SolderJumper-2_P1.3mm", "MyLib:JP_0603_Closed"):
            for dnp in (False, True):
                with self.subTest(fp=fp, dnp=dnp):
                    self.assertEqual(_supply("JP1", "MyLib:Jumper_Closed", "Jumper_Closed", fp, dnp=dnp), (["bridged"], 0))

    def test_negated_name_stays_undecided(self):
        self.check("unknown", ("", "MyLib:SB_Not_Closed", ""), ("SB_Not_Closed", "MyLib:Link", ""),
                   ("SolderJumperNotClosed", "MyLib:Link", ""), ("", "MyLib:JP2 not shorted", ""),
                   ("Not_Closed", "MyLib:Jumper", "MyLib:SJ_Closed"), ("JP2", "MyLib:JP2", "MyLib:JP2 not shorted"))

    def test_selector_stays_undecided(self):
        self.check("unknown", ("SJ2W", "MyLib:SJ2W_Closed(1-2)", "MyLib:SJ_2_SMALL_12_TIED"),
                   ("SCL_HW:Open/SCL_SW:Close", "MyLib:JUMPER_SJ2W", ""), ("closed / opened", "JUMPER3", "JUMP3"))
        self.assertEqual(_supply("JP1", "MyLib:JP3_Closed", "JP3_Closed", pads=3)[0], ["unknown"])

    def test_names_that_only_hold_the_word(self):
        self.check("unknown", ("", "MyLib:Jumper_Enclosed", ""), ("", "MyLib:Jumper_Shortcut", ""),
                   ("Closed for 3V3", "MyLib:Jumper", ""), ("short to reset", "MyLib:Jumper", ""),
                   ("Jumper", "Closed_Parts:Jumper", "Closed_Parts:Jumper"))

    def test_normally_closed_symbol(self):
        solder = "Lib:SOLDER-JUMPER_1-WAY"
        self.check("bridged", ("JP1", "Jumper_NC_Small", ""), ("JP1", "Device:Jumper_NC", "~"),
                   ("JP1", "Device:Jumper_NC_Small", solder), ("JP1", "Board-rescue:Jumper_NC_Small-Device", ""),
                   ("JP1", "MyLib:Link", "MyLib:R_0805_HandSolder_Jumper_NC"))
        self.check("open", ("JP1", "Device:Jumper_NC_Small", "Jumper:SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm"))
        self.check("unknown", ("JP1", "Device:Jumper_NC_Small", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"),
                   ("JP1", "Device:Jumper_NC_Small", "MyLib:JUMPER"), ("JP1", "Device:Jumper_NC_Small", R_0402),
                   ("JP1", "Device:Jumper_NC_Dual", ""), ("JP1", "Device:Jumper_NO_Small", ""),
                   ("Normally open", "Device:Jumper_NC_Small", ""), ("JP1", "MyLib:Jumper_NCT", ""),
                   ("JP1", "MyLib:Jumper_NC_Smaller", ""), ("Jumper_NC", "MyLib:Jumper", ""))
        self.assertEqual(_supply("JP1", "Device:Jumper_NC_Small", "JP1"), (["bridged"], 0))
        self.assertEqual(_supply("JP1", "Device:Jumper_NC_Small", "JP1", pads=3)[0], ["unknown"])

    def test_zero_ohm_part_on_chip_resistor_pads(self):
        pads = ("Resistor_SMD:R_0402_1005Metric_Pad0.72x0.64mm_HandSolder", "Resistors_SMD:R_1206", "MyLib:R0603")
        for value in ("0", "0R", "0r", "0R0", "0.0", "0 ohm", "0Ohms", "0\u03a9", "0\u2126", " 0R "):
            self.check("bridged", *((value, lib_id, fp) for lib_id in ("Jumper:SolderJumper_2_Open", "Device:R", "Jumper_NC_Small")
                                    for fp in pads))
        for value in ("0R(NC)", "0/110ohm", "0x18", "0R1", "0.1", "0.01R", "10", "10R", "01", "0-7", "", "JP1"):
            self.check("open", *((value, "Jumper:SolderJumper_2_Open", fp) for fp in pads))
            self.check("unknown", *((value, "Device:R", fp) for fp in pads))

    def test_zero_ohm_value_elsewhere_keeps_the_state(self):
        self.check("open", ("0", "Jumper:SolderJumper_2_Open", "Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm"),
                   ("0", "Jumper:Jumper_2_Open", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"),
                   ("0R", "Jumper:SolderJumper_2_Open", ""), ("0R", "Jumper:SolderJumper_2_Open", "MyLib:CR_0402"),
                   ("0R", "Jumper:SolderJumper_2_Open", "R_0402:Pads"))
        self.assertEqual(_supply("JP1", "Jumper:SolderJumper_3_Open", "0R", "MyLib:R_0402_3way", pads=3)[0], ["open"])

    def test_zero_ohm_part_conducts_only_when_fitted(self):
        jumper = ("JP1", "Jumper:SolderJumper_2_Open", "0R", R_0402)
        self.assertEqual(_supply(*jumper), (["bridged"], 0))
        self.assertEqual(_supply(*jumper, dnp=True), (["open"], 1))
        self.assertEqual(_rail(*jumper), ["RS-003"])
        self.assertEqual(_rail(*jumper, dnp=True), ["RS-002"])

    def _links(self, *links, on="MODE", lib_id="Device:R", fp="Resistor_SMD:R_1206_3216Metric", **marks):
        """The state of each jumper in *links* = (ref, far net[, value]), all of them on the net *on*."""
        comps, nets = [], {on: []}
        for ref, far, *value in links:
            value = value[0] if value else "0"
            comps.append({"reference": ref, "type": classify_component(ref, lib_id, value, False, fp), "value": value,
                          "lib_id": lib_id, "footprint": fp, "dnp": marks.get(ref) == "dnp"})
            for net, pin in ((far, "1"), (on, "2")):
                nets.setdefault(net, []).append(dict(component=ref, pin_number=pin, pin_name="", pin_type="passive"))
        full = {n: {"name": n, "pins": pins, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
                for n, pins in nets.items()}
        return {j["reference"]: j["default_state"]
                for j in detect_solder_jumpers(build_analysis_context(comps, full, {}, known_power_rails={"+12V"}))}

    def test_zero_ohm_choice_between_ground_and_another_net_is_not_closed(self):
        pair = (("JP1", "+12V"), ("JP2", "GND"))
        self.assertEqual(self._links(*pair), {"JP1": "unknown", "JP2": "unknown"})
        self.assertEqual(self._links(*pair[::-1]), {"JP1": "unknown", "JP2": "unknown"})
        self.assertEqual(self._links(*pair, lib_id="Jumper:SolderJumper_2_Open"), {"JP1": "open", "JP2": "open"})
        self.assertEqual(self._links(pair[0], ("R1", "GND")), {"JP1": "unknown"})
        self.assertEqual(self._links(("JP1", "SignalV+"), pair[1]), {"JP1": "unknown", "JP2": "unknown"})

    def test_zero_ohm_link_that_is_no_such_choice_is_closed(self):
        self.assertEqual(self._links(("JP1", "+12V")), {"JP1": "bridged"})
        self.assertEqual(self._links(("JP1", "GND")), {"JP1": "bridged"})
        self.assertEqual(self._links(("JP1", "GND"), ("JP2", "AGND")), {"JP1": "bridged", "JP2": "bridged"})
        self.assertEqual(self._links(("JP1", "+12V"), ("JP2", "GND"), JP2="dnp"), {"JP1": "bridged", "JP2": "unknown"})
        self.assertEqual(self._links(("JP1", "+12V"), ("JP2", "GND"), JP1="dnp"), {"JP1": "unknown", "JP2": "bridged"})
        self.assertEqual(self._links(("JP1", "+12V"), ("R1", "GND", "10k")), {"JP1": "bridged"})
        self.assertEqual(self._links(("JP1", "+12V"), ("JP2", "+5V")), {"JP1": "bridged", "JP2": "bridged"})
        self.assertEqual(self._links(("JP1", "+12V"), ("JP2", "SIG")), {"JP1": "bridged", "JP2": "bridged"})

    def test_zero_ohm_straps_beside_a_link_between_two_grounds_stay_closed(self):
        self.assertEqual(self._links(("JP1", "ADDR0"), on="GND", lib_id="Jumper:SolderJumper_2_Open"), {"JP1": "bridged"})
        self.assertEqual(self._links(("JP1", "ADDR0"), ("R1", "AGND"), on="GND", lib_id="Jumper:SolderJumper_2_Open"),
                         {"JP1": "bridged"})
        self.assertEqual(self._links(("JP1", "ADDR0"), ("JP2", "ADDR1"), ("JP3", "AGND"), on="GND"),
                         {"JP1": "bridged", "JP2": "bridged", "JP3": "bridged"})

    def test_unfitted_mark_leaves_the_other_values_alone(self):
        for value, state in (("Closed", "bridged"), ("Open", "open")):
            self.assertEqual(_supply("JP1", "MyLib:Jumper", value, "MyLib:SJ_2", dnp=True)[0], [state])


if __name__ == "__main__":
    unittest.main()
