"""KiCad 11 ellipses and elliptical arcs (format 20260508 on) are read on Edge.Cuts, in
footprint courtyards and as copper graphics. KiCad evaluates centre + (a cos t cos R - b sin t
sin R, a cos t sin R + b sin t cos R) in board coordinates (shape_ellipse.cpp); the
rotation is used as written."""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.sexp import parse  # noqa: E402
from pcb import reader  # noqa: E402
from pcb.pipeline import analyze_pcb, read_board  # noqa: E402

_HEAD = ('(kicad_pcb (version 20261025) (generator "pcbnew") (generator_version "10.99") '
         '(general (thickness 1.6)) (layers (0 "F.Cu" signal) (2 "B.Cu" signal) '
         '(1 "F.Mask" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user "F.Courtyard")) ')
ELL_FULL = (_HEAD + '(gr_ellipse (center 50 40) (major_radius 20) (minor_radius 10) '
            '(rotation_angle 30) (stroke (width 0.1) (type default)) (fill no) '
            '(layer "Edge.Cuts")))')
ELL_ARC = (_HEAD + '(gr_ellipse_arc (center 50 40) (major_radius 20) (minor_radius 10) '
           '(rotation_angle 30) (start_angle 0) (end_angle 180) '
           '(stroke (width 0.1) (type default)) (layer "Edge.Cuts")) '
           '(gr_line (start 32.679492 30.000000) (end 67.320508 50.000000) '
           '(stroke (width 0.1) (type default)) (layer "Edge.Cuts")))')

_dirs = []


def _write(text):
    d = tempfile.TemporaryDirectory()
    _dirs.append(d)
    p = os.path.join(d.name, "b.kicad_pcb")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


class TestEllipse(unittest.TestCase):
    def tearDown(self):
        while _dirs:
            _dirs.pop().cleanup()

    def test_full_ellipse_sizes_the_board(self):
        # kicad-cli stats: 36.053 x 26.451
        o = reader.extract_board_outline(parse(ELL_FULL))
        self.assertEqual(o["edge_count"], 1)
        self.assertEqual((o["bounding_box"]["width"], o["bounding_box"]["height"]),
                         (36.052, 26.451))

    def test_elliptical_arc_with_its_chord_closes_the_outline(self):
        # kicad-cli stats: 35.347 x 23.225
        stats = analyze_pcb(_write(ELL_ARC))["statistics"]
        self.assertEqual((stats["board_width_mm"], stats["board_height_mm"]), (35.348, 23.228))

    def test_arc_end_before_start_sweeps_through_360(self):
        pts, closed = reader.ellipse_points(parse(
            '(gr_ellipse_arc (center 0 0) (major_radius 4) (minor_radius 2) (rotation_angle 0) '
            '(start_angle 270) (end_angle 90) (layer "Edge.Cuts"))'))
        self.assertFalse(closed)
        self.assertAlmostEqual(pts[0][1], -2.0, places=6)
        self.assertAlmostEqual(pts[-1][1], 2.0, places=6)
        self.assertGreater(min(p[0] for p in pts), -1e-9)

    def test_rotation_is_not_sign_flipped(self):
        pts, _ = reader.ellipse_points(parse(
            '(gr_ellipse (center 0 0) (major_radius 4) (minor_radius 2) (rotation_angle 90) '
            '(layer "Edge.Cuts"))'))
        self.assertAlmostEqual(pts[0][0], 0.0, places=6)
        self.assertAlmostEqual(pts[0][1], 4.0, places=6)

    def test_fp_ellipse_courtyard_in_a_rotated_footprint(self):
        fp = ('(footprint "L:F" (layer "F.Cu") (at 20 20 90)\n'
              '  (property "Reference" "U1") (property "Value" "v")\n'
              '  (fp_ellipse (center 0 0) (major_radius 4) (minor_radius 2) (rotation_angle 0) '
              '(stroke (width 0.05) (type default)) (fill no) (layer "F.CrtYd")))\n')
        cy = read_board(_write(_HEAD + fp + ")")).footprints[0]["courtyard"]
        # chords sit within 5 um of the curve
        for key, want in (("min_x", 18.0), ("max_x", 22.0), ("min_y", 16.0), ("max_y", 24.0)):
            self.assertAlmostEqual(cy[key], want, delta=0.005)

    def test_netted_ellipse_on_copper_is_a_copper_graphic(self):
        board = (_HEAD.replace('(layers', '(net 1 "N") (layers') +
                 '(gr_ellipse (center 5 5) (major_radius 3) (minor_radius 1) (rotation_angle 0) '
                 '(stroke (width 0.1) (type default)) (fill yes) (layer "F.Cu") (net 1)))')
        gfx = reader.extract_copper_graphics(parse(board))
        self.assertEqual(len(gfx), 1)
        self.assertTrue(gfx[0]["closed"] and gfx[0]["filled"])
        self.assertAlmostEqual(max(p[0] for p in gfx[0]["pts"]), 8.0, places=6)

    def test_footprint_ellipse_on_edge_cuts_is_board_outline(self):
        fp = ('(footprint "L:F" (layer "F.Cu") (at 10 10)\n'
              '  (property "Reference" "U1") (property "Value" "v")\n'
              '  (fp_ellipse (center 0 0) (major_radius 4) (minor_radius 2) (rotation_angle 0) '
              '(stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts")))\n')
        o = reader.extract_board_outline(parse(_HEAD + fp + ")"))
        self.assertAlmostEqual(o["bounding_box"]["width"], 8.0, delta=0.005)
        self.assertAlmostEqual(o["bounding_box"]["height"], 4.0, delta=0.005)

    def test_malformed_ellipses_are_skipped(self):
        fp = ('(footprint "L:F" (layer "F.Cu") (at 10 10)\n'
              '  (property "Reference" "U1") (property "Value" "v")\n'
              '  (fp_ellipse (center 1) (major_radius 4) (minor_radius 2) (rotation_angle 0) '
              '(layer "F.CrtYd")))\n')
        board = (_HEAD + '(gr_ellipse (center 1) (major_radius 4) (minor_radius 2) '
                 '(rotation_angle 0) (layer "Edge.Cuts")) ' + fp + ")")
        result = analyze_pcb(_write(board))
        self.assertEqual(result["board_outline"]["edge_count"], 0)

    def test_board_without_ellipses_is_unchanged(self):
        o = reader.extract_board_outline(parse(
            _HEAD + '(gr_rect (start 0 0) (end 10 5) (stroke (width 0.1) (type default)) '
            '(fill no) (layer "Edge.Cuts")))'))
        self.assertEqual((o["bounding_box"]["width"], o["bounding_box"]["height"]), (10.0, 5.0))


if __name__ == "__main__":
    unittest.main()
