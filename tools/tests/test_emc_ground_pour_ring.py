"""BE-002 samples each board outline edge along its own shape: a rect's sides, a circle's
circumference, a polygon's points. A circle carries no start point, and sampling it from the
board origin put points off the board."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from emc_rules import _edge_sample_points, check_ground_pour_ring  # noqa: E402

BOARD = {"type": "rect", "start": [100.0, 50.0], "end": [200.0, 110.0]}
# mounting-hole cut-outs, r 1.5 mm, near the corners
HOLES = [{"type": "circle", "center": [cx, cy], "end": [cx + 1.5, cy]}
         for cx, cy in ((105.0, 55.0), (195.0, 55.0), (105.0, 105.0), (195.0, 105.0))]
LINES = [{"type": "line", "start": [100.0, 50.0], "end": [200.0, 50.0]},
         {"type": "line", "start": [200.0, 50.0], "end": [200.0, 110.0]},
         {"type": "line", "start": [200.0, 110.0], "end": [100.0, 110.0]},
         {"type": "line", "start": [100.0, 110.0], "end": [100.0, 50.0]}]


def _pcb(edges, bbox):
    return {"board_outline": {"edges": edges},
            "zones": [{"net_name": "GND", "outline_bbox": bbox}]}


def _be002(pcb):
    return [f for f in check_ground_pour_ring(pcb) if f["rule_id"] == "BE-002"]


class GroundPourRingSampling(unittest.TestCase):
    def test_circular_cutouts_on_a_covered_board_are_not_reported(self):
        self.assertEqual(_be002(_pcb([BOARD] + HOLES, [101.0, 51.0, 199.0, 109.0])), [])

    def test_partial_pour_on_a_board_with_cutouts_is_reported(self):
        self.assertEqual(len(_be002(_pcb([BOARD] + HOLES, [101.0, 51.0, 150.0, 109.0]))), 1)

    def test_round_board_is_sampled_along_its_circumference(self):
        disc = {"type": "circle", "center": [150.0, 80.0], "end": [180.0, 80.0]}
        self.assertEqual(_be002(_pcb([disc], [120.0, 50.0, 180.0, 110.0])), [])
        self.assertEqual(len(_be002(_pcb([disc], [120.0, 50.0, 150.0, 110.0]))), 1)
        for x, y in _edge_sample_points(disc, 5.0):
            self.assertAlmostEqual(math.hypot(x - 150.0, y - 80.0), 30.0, places=2)

    def test_rect_outline_is_sampled_along_its_sides(self):
        # the pour stops 3 mm short of every side; the rect's diagonal lies inside it
        self.assertEqual(len(_be002(_pcb([BOARD], [103.0, 53.0, 197.0, 107.0]))), 1)

    def test_polygon_outline_is_sampled(self):
        poly = {"type": "polygon",
                "points": [[100.0, 50.0], [200.0, 50.0], [200.0, 110.0], [100.0, 110.0]]}
        self.assertEqual(_be002(_pcb([poly], [101.0, 51.0, 199.0, 109.0])), [])
        self.assertEqual(len(_be002(_pcb([poly], [101.0, 51.0, 150.0, 109.0]))), 1)

    def test_line_outline_keeps_its_samples(self):
        found = _be002(_pcb(LINES, [101.0, 51.0, 150.0, 109.0]))
        self.assertEqual(len(found), 1)
        self.assertIn("covers ~51% of the board perimeter (33/68 sample points",
                      found[0]["description"])

    def test_sample_count_does_not_depend_on_the_python_version(self):
        # a 2.5 mm square traced every 0.1 mm: 100 segments whose float sum falls just short of
        # 10 mm, so a compensated sum would add a sample on some Python versions only
        side = [k / 10 for k in range(25)]
        pts = ([[x, 0.0] for x in side] + [[2.5, y] for y in side]
               + [[2.5 - x, 2.5] for x in side] + [[0.0, 2.5 - y] for y in side])
        poly = {"type": "polygon", "points": pts}
        self.assertEqual([len(_edge_sample_points(poly, iv)) for iv in (5.0, 2.5, 1.0, 0.5)],
                         [2, 4, 10, 20])

    def test_edge_without_a_shape_gives_no_samples(self):
        self.assertEqual(_edge_sample_points({"type": "circle", "end": [5.0, 0.0]}, 5.0), [])
        self.assertEqual(_edge_sample_points({"type": "polygon"}, 5.0), [])


if __name__ == "__main__":
    unittest.main()
