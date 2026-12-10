"""The single-pin nets design observation lists the nets it counts."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.tests._fixtures import fixture_path, have

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_design_observations  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[2] / "skills/kicad/scripts/analyze_schematic.py"
DUAL_OPAMP = fixture_path("multi-unit", "dual_opamp.kicad_sch")
MIR12 = fixture_path("mirror-oracle", "mir12.kicad_sch")


def _observations(sch):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "schematic.json")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", KICAD_HAPPY_OFFLINE="1")
        r = subprocess.run([sys.executable, str(SCRIPT), str(sch), "-o", out,
                            "--no-hierarchy", "--only-deterministic"],
                           capture_output=True, text=True, cwd=tmp, env=env)
        if not os.path.exists(out):
            raise AssertionError(r.stderr)
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
    return [x for x in data["findings"] if x.get("rule_id") == "DO-DET"]


def _single_pin(sch):
    found = [o for o in _observations(sch) if o.get("category") == "single_pin_nets"]
    return found[0] if found else None


EXPECTED_DUAL_OPAMP_OTHERS = {'category': 'decoupling',
 'component': 'U1',
 'value': 'LM358',
 'rails_without_caps': ['+5V'],
 'rails_with_caps': [],
 'detector': 'detect_design_observations',
 'rule_id': 'DO-DET',
 'severity': 'info',
 'confidence': 'heuristic',
 'evidence_source': 'topology',
 'summary': 'IC U1 missing decoupling on +5V',
 'description': 'IC power pin(s) without decoupling capacitors',
 'components': ['U1'],
 'nets': [],
 'pins': [],
 'recommendation': '',
 'report_context': {'section': 'Design Observations', 'impact': '', 'standard_ref': ''},
 'provenance': {'evidence': 'obs_topology',
                'confidence': 'heuristic',
                'claimed_components': ['U1'],
                'excluded_by': [],
                'suppressed_candidates': []},
 'detection_id': '',
 'stages': ['schematic']}


@unittest.skipUnless(have(DUAL_OPAMP) and have(MIR12), "KH_FIXTURES not set")
class SinglePinNetsObservation(unittest.TestCase):
    def test_single_pin_nets_lists_net_names(self):
        obs = _single_pin(DUAL_OPAMP)
        self.assertEqual(obs["count"], 1)
        self.assertEqual(len(obs["nets"]), 1)
        self.assertTrue(all(isinstance(n, str) and n for n in obs["nets"]))
        obs = _single_pin(MIR12)
        self.assertEqual(obs["count"], 48)
        self.assertEqual(len(obs["nets"]), 48)
        self.assertEqual(len(set(obs["nets"])), 48)

    def test_single_pin_nets_key_order(self):
        self.assertEqual(list(_single_pin(DUAL_OPAMP))[:3], ["category", "count", "nets"])

    def test_single_pin_nets_record_keeps_its_other_fields(self):
        obs = _single_pin(MIR12)
        self.assertEqual(obs["summary"], "Single-pin nets (48 nets)")
        self.assertEqual(len(obs["components"]), 48)
        self.assertEqual(obs["pins"], [])

    def test_other_design_observations_are_unchanged(self):
        def body(o):
            return {k: v for k, v in o.items() if k != "finding_id"}
        others = [body(o) for o in _observations(DUAL_OPAMP) if o["category"] != "single_pin_nets"]
        self.assertEqual(others, [EXPECTED_DUAL_OPAMP_OTHERS])
        self.assertEqual([o for o in _observations(MIR12) if o["category"] != "single_pin_nets"], [])


def _part(ref, typ, value):
    return {"reference": ref, "type": typ, "value": value, "lib_id": "", "footprint": "",
            "properties": {}, "pins": []}


def _missing_decoupling(nets, comps):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type=t)
                                    for r, p, pn, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"+12V", "GND"})
    obs = detect_design_observations(ctx, {"decoupling_analysis": [], "power_regulators": []})
    return [o for o in obs if o["category"] == "decoupling"]


_UVLO_COMPS = [_part("U1", "ic", "LM5164"), _part("C1", "capacitor", "1u"),
               _part("R1", "resistor", "100k"), _part("R2", "resistor", "20k")]
_UVLO_NETS = {
    "+12V": [("U1", "1", "VIN", "power_in"), ("R1", "1", "~", "passive")],
    "VIN_UVLO": [("R1", "2", "~", "passive"), ("R2", "1", "~", "passive"),
                 ("U1", "2", "UVLO", "input")],
    "GND": [("U1", "4", "GND", "power_in"), ("R2", "2", "~", "passive"),
            ("C1", "2", "~", "passive")],
}


class DividerTapSupply(unittest.TestCase):
    def test_divider_tap_is_not_an_undecoupled_ic_supply(self):
        nets = dict(_UVLO_NETS)
        nets["+12V"] = nets["+12V"] + [("C1", "1", "~", "passive")]
        self.assertEqual(_missing_decoupling(nets, _UVLO_COMPS), [])

    def test_undecoupled_supply_rail_keeps_its_observation(self):
        found = _missing_decoupling(_UVLO_NETS, _UVLO_COMPS)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["rails_without_caps"], ["+12V"])


if __name__ == "__main__":
    unittest.main()
