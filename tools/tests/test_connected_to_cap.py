"""connected_to lists the first 16 neighbours of a pin's net; what is judged from the net reads all."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.ic_analysis import analyze_ic_pinouts  # noqa: E402


def _ctx(wiring):
    """wiring: {net: [(ref, type, pin number, pin name, pin type)]}."""
    comps, nets = {}, {}
    for net, pins in wiring.items():
        nets[net] = {"name": net, "pins": [], "no_connect": False}
        for ref, ctype, num, name, ptype in pins:
            comp = comps.setdefault(ref, {"reference": ref, "type": ctype, "value": ref + "v",
                                          "lib_id": "", "pins": []})
            comp["pins"].append({"number": num, "name": name, "type": ptype, "x": 0, "y": 0})
            nets[net]["pins"].append({"component": ref, "pin_number": num, "pin_name": name,
                                      "pin_type": ptype})
    return build_analysis_context(list(comps.values()), nets, {})


def _part(ref, ctype, num="1"):
    return (ref, ctype, num, "", "passive")


# 30 test points ahead of the capacitor and the resistor, so both fall past the first 16
_FILLER = [_part(f"TP{i}", "test_point") for i in range(1, 31)]


class ConnectedToCap(unittest.TestCase):
    def test_a_long_net_lists_its_first_16_neighbours(self):
        rail = [("U1", "ic", "1", "VCC", "power_in")] + _FILLER + [_part("C1", "capacitor")]
        rail += [_part(f"TP{i}", "test_point") for i in range(31, 40)]
        row = analyze_ic_pinouts(_ctx({"+3V3": rail}))[0]
        pin = row["pins"][0]
        self.assertEqual([n["ref"] for n in pin["connected_to"]], [f"TP{i}" for i in range(1, 17)])
        self.assertEqual(row["power_pins"][0]["connected_to"], pin["connected_to"])
        self.assertTrue(pin["has_decoupling_cap"])
        self.assertEqual(pin["decoupling_caps"], [{"ref": "C1", "value": "C1v"}])
        self.assertEqual(row["decoupling_caps_by_rail"], {"+3V3": [{"ref": "C1", "value": "C1v"}]})

    def test_a_resistor_past_the_first_16_is_still_a_pull_up(self):
        sig = [("U1", "ic", "1", "EN", "input")] + _FILLER + [_part("R1", "resistor")]
        row = analyze_ic_pinouts(_ctx({"SIG": sig, "+3V3": [_part("R1", "resistor", "2")]}))[0]
        pin = row["signal_pins"][0]
        self.assertEqual(len(pin["connected_to"]), 16)
        self.assertEqual([(r["ref"], r["direction"]) for r in pin["resistors"]], [("R1", "pull-up")])

    def test_transistor_pins_are_capped_too(self):
        net = [("Q1", "transistor", "1", "G", "input")] + _FILLER
        row = analyze_ic_pinouts(_ctx({"G": net}), target_types={"transistor"})[0]
        self.assertEqual([n["ref"] for n in row["pins"][0]["connected_to"]],
                         [f"TP{i}" for i in range(1, 17)])

    def test_a_short_net_lists_every_neighbour(self):
        net = [("U1", "ic", "1", "A", "input"), _part("TP1", "test_point"), _part("TP2", "test_point")]
        row = analyze_ic_pinouts(_ctx({"N": net}))[0]
        self.assertEqual([n["ref"] for n in row["pins"][0]["connected_to"]], ["TP1", "TP2"])


if __name__ == "__main__":
    unittest.main()
