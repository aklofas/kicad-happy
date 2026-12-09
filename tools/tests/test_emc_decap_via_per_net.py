"""DC-003: a same-net pour connects only the pad on its own net. A cap in a board-wide GND
pour still needs a via for its supply pad, and the via that counts is one on that net, not the
nearest via of any net (issue #72)."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from emc_rules import check_decoupling_via_distance  # noqa: E402

NETS = {"1": "GND", "2": "+3V3"}
LAYERS = [{"name": n, "type": "signal"} for n in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")]
GND_POUR = {"net_name": "GND", "layers": ["F.Cu"], "filled_bbox": [0, 0, 100, 100]}


def board(vias, zones=(GND_POUR,)):
    return {"nets": NETS, "layers": LAYERS, "zones": list(zones),
            "footprints": [{"reference": "C1", "x": 50.0, "y": 50.0, "layer": "F.Cu",
                            "connected_nets": ["+3V3", "GND"]}],
            "decoupling_placement": [{"ic": "U1", "nearby_caps": [{"cap": "C1"}]}],
            "vias": {"vias": [{"x": 50.0 + dx, "y": 50.0, "net": n} for dx, n in vias]}}


def flagged(pcb):
    return [f["components"][0] for f in check_decoupling_via_distance(pcb)]


class DecapViaPerNet(unittest.TestCase):
    def test_gnd_pour_does_not_excuse_the_supply_pad(self):
        self.assertEqual(flagged(board([(0.5, 1), (6.0, 2)])), ["C1"])

    def test_supply_via_close_passes(self):
        self.assertEqual(flagged(board([(6.0, 1), (1.0, 2)])), [])

    def test_a_close_via_on_another_net_does_not_count(self):
        self.assertEqual(flagged(board([(0.5, 1), (6.0, 2)], zones=())), ["C1"])

    def test_both_nets_poured_is_skipped(self):
        vcc = dict(GND_POUR, net_name="+3V3")
        self.assertEqual(flagged(board([(9.0, 1), (9.0, 2)], zones=(GND_POUR, vcc))), [])

    def test_without_a_net_map_any_via_counts(self):
        # Legacy output has no net names: fall back to the nearest via of any net.
        near, far = board([(1.0, 2)]), board([(6.0, 2)])
        for pcb in (near, far):
            del pcb["nets"]
            pcb["zones"] = []
        self.assertEqual(flagged(near), [])
        self.assertEqual(flagged(far), ["C1"])


if __name__ == "__main__":
    unittest.main()
