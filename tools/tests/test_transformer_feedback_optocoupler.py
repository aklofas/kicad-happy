"""An isolated SMPS controller's feedback optocoupler is found by its part type as well as its name."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from domain_detectors import detect_transformer_feedback  # noqa: E402


def _opto_found(opto_ref, opto_type, opto_lib="Lib:Part", opto_value="X"):
    comps = [
        {"reference": "U1", "type": "ic", "value": "UC3842", "lib_id": "Lib:UC3842",
         "pins": [{"number": "1", "name": "COMP", "type": "output"}]},
        {"reference": opto_ref, "type": opto_type, "value": opto_value, "lib_id": opto_lib,
         "pins": [{"number": "4", "name": "C", "type": "passive"}]},
    ]
    nets = {"FB": {"name": "FB", "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                   "pins": [dict(component="U1", pin_number="1", pin_name="COMP", pin_type="output"),
                            dict(component=opto_ref, pin_number="4", pin_name="C", pin_type="passive")]}}
    ctx = build_analysis_context(comps, nets, {}, known_power_rails=set())
    res = detect_transformer_feedback(ctx)
    return res[0]["optocoupler"] if res else None


class OptocouplerType(unittest.TestCase):
    def test_optocoupler_typed_part_is_found(self):
        self.assertEqual(_opto_found("OK1", "optocoupler"), {"ref": "OK1", "value": "X"})

    def test_named_optocoupler_stays_found(self):
        self.assertEqual(_opto_found("U5", "ic", "Isolator:PC817", "PC817"), {"ref": "U5", "value": "PC817"})

    def test_other_part_on_the_feedback_net_is_not_an_optocoupler(self):
        self.assertIsNone(_opto_found("U6", "ic"))


if __name__ == "__main__":
    unittest.main()
