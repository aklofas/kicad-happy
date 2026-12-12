"""Edge.Cuts drawn inside footprints and rounded rectangles are part of the board outline, as
KiCad builds it (convert_shape_list_to_polygon.cpp BuildBoardPolygonOutlines): a footprint's
closed loop with a pad's copper outside it is a hole in the board (added only to an outline that
holds it), a single outline around its pads is the outline, and open footprint lines join the
board's own Edge.Cuts. A rounded rectangle is four lines and four corner arcs, its radius
clamped to half the shorter side (eda_shape.cpp SetCornerRadius). The board edge clearance
check (PM-002) leaves out a footprint's own cut-out and does not check a footprint that draws
the outline."""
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
from pcb.geometry import _shoelace_area_from_coords, outline_loops  # noqa: E402
from pcb.pipeline import analyze_pcb  # noqa: E402

NOT_CLOSED = "does not close"

_LAYERS = ('(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (37 "F.SilkS" user) '
           '(44 "Edge.Cuts" user) (47 "F.CrtYd" user))')


def _gr_line(a, b):
    return (f'  (gr_line (start {a[0]:g} {a[1]:g}) (end {b[0]:g} {b[1]:g}) '
            '(stroke (width 0.05) (type default)) (layer "Edge.Cuts"))\n')


def _square(x1, y1, x2, y2):
    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    return "".join(_gr_line(a, b) for a, b in zip(pts, pts[1:] + pts[:1]))


def _gr_rect(x1, y1, x2, y2, radius=None):
    r = f" (radius {radius:g})" if radius is not None else ""
    return (f'  (gr_rect (start {x1:g} {y1:g}) (end {x2:g} {y2:g}){r} '
            '(stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))\n')


def _fp(ref, at, children="", pads=((0, 0),), courtyard=(-1, -1, 1, 1)):
    crt = ""
    if courtyard:
        cx1, cy1, cx2, cy2 = courtyard
        crt = (f'    (fp_rect (start {cx1:g} {cy1:g}) (end {cx2:g} {cy2:g}) '
               '(stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))\n')
    pad = "".join(f'    (pad "{n + 1}" smd rect (at {x:g} {y:g}) (size 0.5 0.5) '
                  '(layers "F.Cu" "F.Mask"))\n' for n, (x, y) in enumerate(pads))
    return (f'  (footprint "test:{ref}" (layer "F.Cu") (at {at})\n'
            f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS"))\n'
            f'{crt}{pad}{children}  )\n')


def _fp_rect_edge(x1, y1, x2, y2, radius=None):
    r = f" (radius {radius:g})" if radius is not None else ""
    return (f'    (fp_rect (start {x1:g} {y1:g}) (end {x2:g} {y2:g}){r} '
            '(stroke (width 0.05) (type solid)) (fill none) (layer "Edge.Cuts"))\n')


def _board(items, version=20260206):
    return (f'(kicad_pcb (version {version}) (generator "pcbnew")\n  (general (thickness 1.6))\n'
            f'  {_LAYERS}\n  (net 0 "")\n' + "".join(items) + ")\n")


def _analyze(text):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "b.kicad_pcb")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return analyze_pcb(p)


def _outline(text):
    return reader.extract_board_outline(parse(text))


def _pm002(result):
    return {f["components"][0]: f for f in result.get("findings", [])
            if f.get("rule_id") == "PM-002"}


def _not_closed(result):
    return [d for d in result.get("diagnostics", []) if NOT_CLOSED in str(d.get("message", ""))]


def _size(result):
    stats = result["statistics"]
    return stats["board_width_mm"], stats["board_height_mm"]


# A 10 x 10 cut-out drawn by H1 at the middle of a 50 x 50 board, its pads outside the loop
# (a reverse-mount LED's hole); its own courtyard crosses the cut-out's edges.
HOLE_FP = _fp("H1", "25 25", _fp_rect_edge(-5, -5, 5, 5), pads=((-7, 0), (7, 0)),
              courtyard=(-8, -2, 8, 2))


class FootprintHoles(unittest.TestCase):
    def test_cutout_with_pads_outside_is_a_hole(self):
        text = _board([_square(0, 0, 50, 50), HOLE_FP])
        [(edges, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertTrue(is_hole)
        self.assertEqual(edges[0]["points"], [[20, 20], [30, 20], [30, 30], [20, 30]])
        result = _analyze(text)
        self.assertIn({"type": "polygon", "points": [[20, 20], [30, 20], [30, 30], [20, 30]]},
                      result["board_outline"]["edges"])
        self.assertEqual(result["board_outline"]["edge_count"], 5)
        # a hole is not subtracted, as KiCad's board statistics report the area
        self.assertEqual(result["statistics"]["board_area_mm2"], 2500.0)
        self.assertEqual(_size(result), (50.0, 50.0))

    def test_hole_footprint_without_a_board_outline_adds_nothing(self):
        result = _analyze(_board([HOLE_FP]))
        self.assertEqual(result["board_outline"]["edges"], [])
        self.assertIsNone(result["board_outline"]["bounding_box"])
        self.assertEqual(_pm002(result), {})

    def test_two_loops_are_holes_even_around_the_pads(self):
        two = _fp_rect_edge(-5, -5, -1, 5) + _fp_rect_edge(1, -5, 5, 5)
        text = _board([_square(0, 0, 50, 50), _fp("H2", "25 25", two, pads=((-3, 0), (3, 0)))])
        [(_, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertTrue(is_hole)

    def test_a_ring_around_its_pads_is_one_outline(self):
        # KiCad counts outlines, not the holes nested in them: a ring is one outline
        ring = _fp_rect_edge(-20, -15, 20, 15) + _fp_rect_edge(-2, -2, 2, 2)
        text = _board([_fp("OUT", "100 100", ring, pads=((10, 0),))])
        [(_, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertFalse(is_hole)
        self.assertEqual(_size(_analyze(text)), (40.0, 30.0))

    def test_pads_on_the_loop_keep_it_the_outline(self):
        # castellated pads centred on the footprint's edge overlap it: not copper outside
        edge_pads = ((-20, -5), (-20, 5), (20, -5), (20, 5))
        text = _board([_fp("OUT", "100 100", _fp_rect_edge(-20, -15, 20, 15), pads=edge_pads)])
        [(_, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertFalse(is_hole)
        self.assertEqual(_size(_analyze(text)), (40.0, 30.0))

    def test_pad_touching_the_loop_from_outside_makes_a_hole(self):
        # the 0.5 mm pad's side lies on the loop: no overlap, so the pad is outside
        text = _board([_square(0, 0, 50, 50),
                       _fp("H3", "25 25", _fp_rect_edge(-5, -5, 5, 5), pads=((5.25, 0),))])
        [(_, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertTrue(is_hole)

    def test_cutout_outside_the_board_is_left_out(self):
        # KiCad adds a cut-out only to the outline that holds it
        text = _board([_square(0, 0, 50, 50), HOLE_FP.replace("(at 25 25)", "(at 80 25)")])
        result = _analyze(text)
        self.assertEqual(result["board_outline"]["edge_count"], 4)
        self.assertEqual(_size(result), (50.0, 50.0))


class FootprintOutlines(unittest.TestCase):
    def test_single_loop_around_its_pads_is_the_outline(self):
        text = _board([_fp("OUT", "100 100", _fp_rect_edge(-20, -15, 20, 15))])
        [(_, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertFalse(is_hole)
        result = _analyze(text)
        self.assertEqual(_size(result), (40.0, 30.0))
        self.assertEqual(result["board_outline"]["bounding_box"]["min_x"], 80.0)
        self.assertEqual(_not_closed(result), [])

    def test_open_footprint_line_closes_the_outline(self):
        sides = _gr_line((0, 50), (0, 0)) + _gr_line((0, 0), (50, 0)) + _gr_line((50, 0), (50, 50))
        edge = ('    (fp_line (start -25 0) (end 25 0) (stroke (width 0.05) (type solid)) '
                '(layer "Edge.Cuts"))\n')
        result = _analyze(_board([sides, _fp("J1", "25 50", edge, pads=((0, -2),))]))
        self.assertEqual(_not_closed(result), [])
        self.assertEqual(_size(result), (50.0, 50.0))
        self.assertEqual(result["board_outline"]["edge_count"], 4)

    def test_outline_footprint_is_not_checked(self):
        # OUT's courtyard overhangs the outline it draws; R1 sits 0.3 mm inside that outline
        out = _fp("OUT", "25 25", _fp_rect_edge(-25, -25, 25, 25),
                  courtyard=(-25.5, -25.5, 25.5, 25.5))
        result = _analyze(_board([out, _fp("R1", "48.7 25")]))
        found = _pm002(result)
        self.assertNotIn("OUT", found)
        self.assertEqual(found["R1"]["edge_clearance_mm"], 0.3)
        self.assertEqual(found["R1"]["severity"], "error")

    def test_part_near_another_footprints_cutout_is_reported(self):
        # R1's courtyard ends at y 19.7, 0.3 mm above H1's cut-out (y 20)
        result = _analyze(_board([_square(0, 0, 50, 50), HOLE_FP, _fp("R1", "25 18.7")]))
        found = _pm002(result)
        self.assertEqual(found["R1"]["edge_clearance_mm"], 0.3)
        self.assertEqual(found["R1"]["severity"], "error")
        self.assertNotIn("H1", found)

    def test_legacy_module_arc_on_edge_cuts_closes_the_outline(self):
        # a KiCad 5 corner module: centre (45, 5), first point (45, 0), +90 degrees to (50, 5)
        corner = ('  (module Corner (layer F.Cu) (tedit 0) (at 40 0)\n'
                  '    (fp_text reference MH1 (at 5 5) (layer F.SilkS))\n'
                  '    (fp_arc (start 5 5) (end 5 0) (angle 90) (layer Edge.Cuts) (width 0.05))\n'
                  '  )\n')
        sides = (_gr_line((0, 0), (45, 0)) + _gr_line((50, 5), (50, 40))
                 + _gr_line((50, 40), (0, 40)) + _gr_line((0, 40), (0, 0)))
        text = _board([sides, corner], version=20171130)
        [(edges, is_hole)] = reader._footprint_edge_cuts(parse(text))
        self.assertFalse(is_hole)
        arc = edges[0]
        self.assertEqual((arc["start"], arc["end"]), ([45, 0], [50, 5]))
        self.assertAlmostEqual(arc["mid"][0], 45 + 5 / math.sqrt(2), places=5)
        self.assertAlmostEqual(arc["mid"][1], 5 - 5 / math.sqrt(2), places=5)
        result = _analyze(text)
        self.assertEqual(_not_closed(result), [])
        self.assertEqual(_size(result), (50.0, 40.0))
        self.assertNotIn("MH1", _pm002(result))


class RoundedRectangles(unittest.TestCase):
    def test_rounded_rect_is_four_lines_and_four_arcs(self):
        edges = _outline(_board([_gr_rect(0, 0, 40, 30, radius=5)]))["edges"]
        self.assertEqual([e["type"] for e in edges], ["line", "arc"] * 4)
        arc = edges[1]
        self.assertEqual(arc["start"], [35, 0])
        self.assertAlmostEqual(arc["mid"][0], 38.536, places=3)
        self.assertAlmostEqual(arc["mid"][1], 1.464, places=3)
        self.assertEqual(arc["end"], [40, 5])
        # the corners cut (4 - pi) r^2 from the 40 x 30 box
        [loop] = outline_loops(edges)
        self.assertAlmostEqual(_shoelace_area_from_coords(loop), 1200 - (4 - math.pi) * 25,
                               delta=0.05)

    def test_radius_clamped_to_half_the_shorter_side(self):
        edges = _outline(_board([_gr_rect(0, 0, 40, 30, radius=50)]))["edges"]
        self.assertEqual(sorted(e["type"] for e in edges), ["arc"] * 4 + ["line"] * 2)
        for arc in (e for e in edges if e["type"] == "arc"):
            self.assertAlmostEqual(abs(arc["end"][0] - arc["start"][0]), 15)
            self.assertAlmostEqual(abs(arc["end"][1] - arc["start"][1]), 15)
        self.assertIsNotNone(outline_loops(edges))

    def test_radius_zero_stays_a_rectangle(self):
        edges = _outline(_board([_gr_rect(0, 0, 40, 30, radius=0)]))["edges"]
        self.assertEqual(edges, [{"type": "rect", "start": [0, 0], "end": [40, 30]}])

    def test_rounded_fp_rect_in_a_rotated_footprint(self):
        text = _board([_fp("OUT", "100 100 90", _fp_rect_edge(-20, -15, 20, 15, radius=5))])
        result = _analyze(text)
        bbox = result["board_outline"]["bounding_box"]
        self.assertEqual(tuple(round(bbox[k], 6) for k in ("min_x", "min_y", "max_x", "max_y")),
                         (85, 80, 115, 120))
        self.assertEqual(_size(result), (30.0, 40.0))
        edges = result["board_outline"]["edges"]
        arcs = [e for e in edges if e["type"] == "arc"]
        self.assertEqual(len(arcs), 4)
        self.assertEqual(len(edges), 8)
        # the local corner arc (15, -15) .. (20, -10) turns with the footprint to board
        # (85, 85) .. (90, 80), around the corner (85, 80)
        self.assertEqual((arcs[0]["start"], arcs[0]["end"]), ([85, 85], [90, 80]))
        for arc in arcs:
            chord = math.hypot(arc["end"][0] - arc["start"][0], arc["end"][1] - arc["start"][1])
            self.assertAlmostEqual(chord, 5 * math.sqrt(2), places=6)
        self.assertEqual(_not_closed(result), [])


class ClosedOutlineSize(unittest.TestCase):
    """A closed outline sizes the board by its own loops, as KiCad's board polygon BBox does:
    cut-outs and zero-length Edge.Cuts lines are not part of it, wherever they are drawn."""

    def test_cutout_and_zero_length_lines_do_not_size_a_closed_outline(self):
        stray = ('    (fp_line (start -35 -5) (end -35 -5) (stroke (width 0.05) (type solid)) '
                 '(layer "Edge.Cuts"))\n')
        # H4's cut-out runs from y 45 to 52, past the board's lower edge; its pad is outside it
        cutout = _fp("H4", "25 48", _fp_rect_edge(-3, -3, 3, 4), pads=((10, 0),))
        text = _board([_square(0, 0, 50, 50), _gr_line((60, 10), (60, 10)), cutout,
                       _fp("J2", "25 25", stray, pads=((0, 0),))])
        result = _analyze(text)
        self.assertEqual(_size(result), (50.0, 50.0))
        box = result["board_outline"]["bounding_box"]
        self.assertEqual((box["min_x"], box["min_y"], box["max_x"], box["max_y"]),
                         (0.0, 0.0, 50.0, 50.0))
        # the stray lines and the cut-out stay in the outline's edges
        self.assertEqual(result["board_outline"]["edge_count"], 7)
        self.assertIn({"type": "polygon", "points": [[22, 45], [28, 45], [28, 52], [22, 52]]},
                      result["board_outline"]["edges"])

    def test_open_outline_is_sized_by_every_edge(self):
        # KiCad falls back to the box of every Edge.Cuts shape (GetBoardEdgesBoundingBox)
        sides = _gr_line((0, 50), (0, 0)) + _gr_line((0, 0), (50, 0)) + _gr_line((50, 0), (50, 50))
        result = _analyze(_board([sides, _gr_line((60, 10), (60, 10))]))
        self.assertTrue(_not_closed(result))
        self.assertEqual(_size(result), (60.0, 50.0))


class EdgeKeysStayInternal(unittest.TestCase):
    def test_output_edges_carry_no_owner(self):
        result = _analyze(_board([_square(0, 0, 50, 50), HOLE_FP]))
        self.assertTrue(all(not k.startswith("_") for e in result["board_outline"]["edges"]
                            for k in e))


if __name__ == "__main__":
    unittest.main()
