"""Audio detection reads audio amplifier and codec part numbers, not every part of a maker's range."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from domain_detectors import detect_audio_circuits  # noqa: E402


def _audio(value):
    comps = [{"reference": "U1", "type": "ic", "value": value, "lib_id": "Lib:" + value, "pins": []}]
    nets = {"GND": {"name": "GND", "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                    "pins": [dict(component="U1", pin_number="1", pin_name="GND", pin_type="power_in")]}}
    ctx = build_analysis_context(comps, nets, {}, known_power_rails={"GND"})
    return [(r["type"], r.get("amplifier_class")) for r in detect_audio_circuits(ctx)]


class AudioKeywords(unittest.TestCase):
    def test_other_max9_parts_are_not_audio(self):
        for value in ("MAX9144", "MAX9926", "MAX9918", "MAX96717", "MAX971", "MAX975"):
            self.assertEqual(_audio(value), [], value)

    def test_max97_parts_are_audio_amplifiers(self):
        for value in ("MAX97220", "MAX9717", "MAX9716"):
            self.assertEqual(_audio(value), [("audio_amplifier", "class_ab")], value)

    def test_other_audio_parts_stay(self):
        self.assertEqual(_audio("MAX98357A"), [("audio_amplifier", "class_d")])
        self.assertEqual(_audio("TLV320AIC3104")[0][0], "audio_codec")
        self.assertEqual(_audio("MAX98090")[0][0], "audio_codec")


if __name__ == "__main__":
    unittest.main()
