# tools/tests/test_pcb_polygon_arcs.py
"""Arcs inside (pts ...) lists of polygons are read whole, as KiCad's parseOutlinePoints does."""
import contextlib, io, math, os, sys, tempfile, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.sexp import parse as parse_sexp  # noqa: E402
from pcb.geometry import pts_coords, arc_points  # noqa: E402
from pcb.pipeline import read_board  # noqa: E402
from pcb.reader import extract_footprint_rule_areas  # noqa: E402

PTS = ('(pts (arc (start 0 5) (mid 1.4645 1.4645) (end 5 0)) (xy 45 0) '
       '(arc (start 45 0) (mid 48.5355 1.4645) (end 50 5)) (xy 50 55) (xy 0 55))')


def _board(body):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "b.kicad_pcb")
        with open(p, "w", encoding="utf-8") as f:
            f.write('(kicad_pcb (version 20240108) (generator "pcbnew")\n'
                    '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
                    '(net 0 "")\n' + body + ')\n')
        return read_board(p)


class TestPolygonArcs(unittest.TestCase):
    def test_pts_coords_expands_arcs_in_order(self):
        c = pts_coords(parse_sexp(PTS))
        self.assertEqual(c[0], (0.0, 5.0))
        self.assertIn((50.0, 55.0), c)
        self.assertEqual(c[-1], (0.0, 55.0))
        self.assertGreater(len(c), 8)
        xs = [p[0] for p in c]
        self.assertAlmostEqual(min(xs), 0.0, places=6)
        self.assertAlmostEqual(max(xs), 50.0, places=6)

    def test_duplicate_joint_dropped(self):
        c = pts_coords(parse_sexp('(pts (xy 5 0) (arc (start 5 0) (mid 6 1) (end 7 0)))'))
        self.assertEqual(c.count((5.0, 0.0)), 1)

    def test_arc_points_on_circle(self):
        for x, y in arc_points((10, 0), (0, 10), (-10, 0)):
            self.assertAlmostEqual(math.hypot(x, y), 10.0, places=6)

    def test_outline_gr_poly_with_arcs(self):
        body = '(gr_poly %s (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts"))\n' % PTS
        o = _board(body).outline
        self.assertTrue(o["edges"])
        bb = o["bounding_box"]
        self.assertAlmostEqual(bb["max_x"] - bb["min_x"], 50.0, places=2)
        self.assertAlmostEqual(bb["max_y"] - bb["min_y"], 55.0, places=2)

    def test_zone_outline_arc_corner_area(self):
        # 10 x 10 square whose (10,0) corner is rounded by a quarter circle of radius 4
        r = 4.0
        mx = 6 + r * math.sin(math.radians(45))
        my = 4 - r * math.cos(math.radians(45))
        body = ('(zone (net 0) (net_name "") (layer "F.Cu") (hatch edge 0.5)\n'
                '(polygon (pts (xy 0 0) (xy 6 0) (arc (start 6 0) (mid %.6f %.6f) (end 10 4)) '
                '(xy 10 10) (xy 0 10))))\n' % (mx, my))
        z = _board(body).zones[0]
        expected = 100.0 - r * r * (1 - math.pi / 4)
        self.assertAlmostEqual(z["outline_area_mm2"], expected, delta=0.01)

    @staticmethod
    def _courtyard(pts):
        body = ('(footprint "X" (layer "F.Cu") (at 100 100) (property "Reference" "U1")\n'
                '(fp_poly %s (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd")))\n' % pts)
        return _board(body).footprints[0]

    def test_courtyard_fp_poly_with_an_arc(self):
        # a semicircle of radius 1 about the footprint origin closes the right side
        fp = self._courtyard('(pts (xy -2 -1) (xy 0 -1) (arc (start 0 -1) (mid 1 0) (end 0 1)) (xy -2 1))')
        cy = fp["courtyard"]
        self.assertEqual((cy["min_x"], cy["min_y"], cy["max_y"]), (98.0, 99.0, 101.0))
        self.assertAlmostEqual(cy["max_x"], 101.0, delta=0.01)  # the arc's chords, not its end points
        poly = fp["courtyard_poly"][0]
        self.assertGreater(len(poly), 5)
        for vx, vy in poly:
            if vx > 100:
                self.assertAlmostEqual(math.hypot(vx - 100, vy - 100), 1.0, places=3)

    def test_courtyard_fp_poly_xy_only_unchanged(self):
        fp = self._courtyard('(pts (xy -2 -1) (xy 2 -1) (xy 2 1) (xy -2 1))')
        self.assertEqual(fp["courtyard_poly"], [[[98.0, 99.0], [102.0, 99.0], [102.0, 101.0], [98.0, 101.0]]])


SQUARE = '(pts (xy 0 0) (xy 6 0) %s (xy 10 10) (xy 0 10))'
CHORD, LEFT_OUT = "arc read as a straight segment", "arc left out of the polygon"
# (arc children, effect, message, the points the arc is read as)
INCOMPLETE = (
    ("(start 6 0) (end 10 4)", CHORD, "polygon arc at (6, 0) has no mid", "(xy 6 0) (xy 10 4)"),
    ("(mid 9 1) (end 10 4)", LEFT_OUT, "polygon arc at (10, 4) has no start", ""),
    ("(start 6 0) (mid 9 1)", LEFT_OUT, "polygon arc at (6, 0) has no end", ""),
    ("(mid 9 1)", LEFT_OUT, "polygon arc at (9, 1) has no start or end", ""),
    ("", LEFT_OUT, "polygon arc has no start or mid or end", ""),
)
ZONE = '(zone (net 0) (net_name "") (layer "F.Cu") (hatch edge 0.5) %s (polygon {pts}))\n'
SHAPES = {
    "zone": ZONE % "",
    # its outline is read a second time for the keepout shape
    "keepout zone": ZONE % ("(keepout (tracks not_allowed) (vias not_allowed) (pads allowed)"
                            " (copperpour allowed) (footprints allowed))"),
    "zone fill": ('(zone (net 0) (net_name "") (layer "F.Cu") (hatch edge 0.5) (fill yes)'
                  ' (polygon (pts (xy 0 0) (xy 20 0) (xy 20 20) (xy 0 20)))'
                  ' (filled_polygon (layer "F.Cu") {pts}))\n'),
    "gr_poly": '(gr_poly {pts} (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts"))\n',
    "courtyard fp_poly": ('(footprint "X" (layer "F.Cu") (at 100 100) (property "Reference" "U1")'
                          ' (fp_poly {pts} (stroke (width 0.05) (type solid)) (fill none)'
                          ' (layer "F.CrtYd")))\n'),
    "Edge.Cuts fp_poly": ('(footprint "X" (layer "F.Cu") (at 100 100) (property "Reference" "U1")'
                          ' (fp_poly {pts} (stroke (width 0.05) (type solid)) (fill none)'
                          ' (layer "Edge.Cuts")))\n'),
    "copper gr_poly": ('(net 1 "A") (gr_poly {pts} (stroke (width 0) (type solid)) (fill solid)'
                       ' (layer "F.Cu") (net 1))\n'),
    # read once as a drawn shape and once for the pad's copper area
    "custom pad primitive": ('(footprint "X" (layer "F.Cu") (at 100 100) (property "Reference" "U1")'
                             ' (pad "1" smd custom (at 0 0) (size 1 1) (layers "F.Cu")'
                             ' (primitives (gr_poly {pts} (width 0) (fill yes)))))\n'),
    "footprint keepout": ('(footprint "X" (layer "F.Cu") (at 100 100) (property "Reference" "U1")'
                          ' (zone (net 0) (net_name "") (layer "F.Cu") (hatch edge 0.5)'
                          ' (keepout (tracks not_allowed) (vias not_allowed) (pads allowed)'
                          ' (copperpour allowed) (footprints allowed)) (polygon {pts})))\n'),
}


class TestIncompletePolygonArcs(unittest.TestCase):
    """KiCad's parseOutlinePoints refuses an arc without start, mid or end; the reader keeps
    what it can of the polygon and says so."""

    @staticmethod
    def _read(shape, arc):
        """(board, its geometry, what reading it printed on stderr)"""
        printed = io.StringIO()
        with contextlib.redirect_stderr(printed):
            b = _board(SHAPES[shape].format(pts=SQUARE % arc))
        with contextlib.redirect_stderr(io.StringIO()):
            rule_areas = extract_footprint_rule_areas(b.root)
        return b, (b.zones, b.zone_fills._fills, b.outline, b.footprints, b.graphics,
                   rule_areas), printed.getvalue()

    def test_each_incomplete_arc_is_reported_once_and_read_as_before(self):
        for shape in SHAPES:
            for arc, effect, message, read_as in INCOMPLETE:
                with self.subTest(shape=shape, arc=arc):
                    b, geometry, printed = self._read(shape, "(arc %s)" % arc)
                    self.assertEqual(b.diagnostics, [{
                        "source": "pcb.geometry.pts_coords", "exception": "ValueError",
                        "message": message, "effect": effect}])
                    self.assertEqual(printed.count(message), 1)
                    self.assertEqual(geometry, self._read(shape, read_as)[1])

    def test_complete_arc_is_not_reported(self):
        for shape in SHAPES:
            with self.subTest(shape=shape):
                b, _, printed = self._read(shape, "(arc (start 6 0) (mid 8.828427 1.171573) (end 10 4))")
                self.assertEqual((b.diagnostics, printed), ([], ""))

    def test_two_incomplete_arcs_are_reported_separately(self):
        b, _, _ = self._read("zone", "(arc (start 100.00001 0) (end 9 1)) (arc (start 100.00002 0) (end 10 4))")
        self.assertEqual([d["message"] for d in b.diagnostics],
                         ["polygon arc at (100.00001, 0) has no mid",
                          "polygon arc at (100.00002, 0) has no mid"])


if __name__ == "__main__":
    unittest.main()
