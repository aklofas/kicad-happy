"""Isolation parts are found by part number or by a category word; a switch, a non-isolated
regulator, a shield can, a mains connector or a power symbol is not an isolation part."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from domain_detectors import detect_isolation_barriers  # noqa: E402


def _isolation_refs(value, lib_id, ctype="ic", ref="U9"):
    names = ["GND", "AGND"]
    comps = [{"reference": ref, "type": ctype, "value": value, "lib_id": lib_id, "pins": []}]
    nets = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=ref, pin_number=str(i), pin_name=n, pin_type="passive")]}
            for i, n in enumerate(names, 1)}
    ctx = build_analysis_context(comps, nets, {}, known_power_rails=set(names))
    return [c["reference"] for b in detect_isolation_barriers(ctx) for c in b["isolation_components"]]


class IsolationKeywords(unittest.TestCase):
    def test_parts_that_are_not_isolators_are_ignored(self):
        for value, lib_id, ctype in (
            ("TMUX4051", "Analog_Switch:TMUX4051", "ic"),
            ("traco_TSR_0.5-2433", "STM_Custom_Lib:traco_TSR_0.5-2433", "ic"),
            ("TSR 1-2433", "traco:TSR_1-2433", "ic"),
            ("TracoChoke", "TracoChoke:TCK-141", "inductor"),
            ("RF_Shield_Two_Pieces", "Device:RF_Shield_Two_Pieces", "ic"),
            ("IEC_60320_C13", "Connector:IEC_60320_C13_Plug", "connector"),
        ):
            self.assertEqual(_isolation_refs(value, lib_id, ctype), [], value)

    def test_power_symbols_are_never_isolation_parts(self):
        self.assertEqual(_isolation_refs("+3V3", "proj_isolated-rescue:+3.3V-power", "power_symbol", "#PWR1"), [])
        self.assertEqual(_isolation_refs("GND_ISO7", "power:GND", "power_symbol", "#PWR2"), [])

    def test_rescue_library_nickname_is_not_a_category_word(self):
        self.assertEqual(_isolation_refs("LDO", "proj_isolated-rescue:LDO"), [])
        self.assertEqual(_isolation_refs("MCU", "recom-rescue:MCU"), [])
        self.assertEqual(_isolation_refs("LDO", "proj_isolated_rescue:LDO"), [])

    def test_isolators_stay(self):
        for value, lib_id in (
            ("ADuM1201", "Isolator:ADuM1201"),
            ("ISO7741", "Isolator:ISO7741"),
            ("TRACO_TEN5WI_S", "TRACO_TEN5WI_S"),
            ("TMR 2-0511WISM", "traco:TMR_2-0511WISM"),
            ("TMA 0505S", "traco:TMA_0505S"),
            ("TME 0505S", "traco:TME_0505S"),
            ("THM 3-0511", "traco:THM_3-0511"),
            ("TEL 5-2411", "traco:TEL_5-2411"),
            ("TES 1-0511", "traco:TES_1-0511"),
            ("B0505S-1WR2", "Converter_DCDC_Isolated:CRE1S0505SC"),
            ("ADuM1201", "myproj-rescue:ADuM1201"),
        ):
            self.assertEqual(_isolation_refs(value, lib_id), ["U9"], value)


if __name__ == "__main__":
    unittest.main()
