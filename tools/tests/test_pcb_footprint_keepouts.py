"""Keepout rule areas a footprint carries are read and tested like board ones: the footprint that
carries a keepout is not tested against it (drc_engine.cpp), and a footprint with pads, on a side
the area covers, but no courtyard on any side it covers goes untested, counted in one diagnostics
line."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import analyze_pcb  # noqa: E402

UNTESTED_SOURCE = "pcb.assembly.analyze_keepout_violations"
UNTESTED_EFFECT = "not tested against keepouts that disallow footprints"

_LAYERS = ('(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (37 "F.SilkS" user) '
           '(44 "Edge.Cuts" user) (46 "B.CrtYd" user) (47 "F.CrtYd" user))')


def _pts(ring):
    return "(pts " + " ".join(f"(xy {x:g} {y:g})" for x, y in ring) + ")"


def _box(x1, y1, x2, y2):
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def _area(ring, footprints="not_allowed", vias="allowed", net="(net 0) (net_name \"\")",
          pts=None, layers='"F.Cu"'):
    return (f'    (zone {net} (layers {layers}) (name "fpko") (hatch edge 0.5)\n'
            f'      (keepout (tracks allowed) (vias {vias}) (pads allowed) (copperpour allowed) '
            f'(footprints {footprints}))\n'
            f'      (polygon {pts or _pts(ring)}))\n')


def _copper_zone(ring):
    return ('    (zone (net 1) (net_name "GND") (layer "F.Cu") (name "pour") (hatch edge 0.5)\n'
            '      (connect_pads (clearance 0.2)) (min_thickness 0.25)\n'
            f'      (polygon {_pts(ring)}))\n')


def _fp(ref, place, courtyard=True, pads=True, children="", side="F"):
    crt = ('    (fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05) (type solid)) (fill none) '
           f'(layer "{side}.CrtYd"))\n') if courtyard else ""
    pad = (f'    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "{side}.Cu" "{side}.Mask"))\n'
           if pads else "")
    return (f'  (footprint "test:{ref}" (layer "{side}.Cu") {place}\n'
            f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS"))\n'
            f'{crt}{pad}{children}  )\n')


def _board(items, version=20240108, nets='(net 0 "")\n  (net 1 "GND")\n'):
    return (f'(kicad_pcb (version {version}) (generator "pcbnew")\n  (general (thickness 1.6))\n'
            f'  {_LAYERS}\n  {nets}'
            '  (gr_rect (start 60 60) (end 160 160) (stroke (width 0.1) (type default)) (fill none) '
            '(layer "Edge.Cuts"))\n' + "".join(items) + ")\n")


def _analyze(text):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "b.kicad_pcb")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return analyze_pcb(p)


def _ko001(result):
    return [f for f in result.get("findings", []) if f.get("rule_id") == "KO-001"]


def _untested(result):
    return [d for d in result.get("diagnostics", []) if d.get("source") == UNTESTED_SOURCE]


# The owner U1 sits at (100, 100) rotated 90; its keepout covers board x 96..104, y 90..100.5,
# its own courtyard (99..101, 99..101) included; R1 at (100, 93) is inside it.
KO_BOARD = _box(96, 90, 104, 100.5)
# The same area in U1's frame: a board point (bx, by) is local (100 - by, bx - 100).
KO_LOCAL = _box(-0.5, -4, 10, 4)


class FootprintKeepouts(unittest.TestCase):

    def test_footprint_keepout_reports_another_footprint(self):
        board_frame = _board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                              _fp("R1", "(at 100 93)")])
        library_frame = _board([_fp("U1", "(transform (translate 100 100) (rotate 90))",
                                    children=_area(KO_LOCAL, net="")),
                                _fp("R1", "(transform (translate 100 93))")],
                               version=20260616, nets="")
        for name, text in (("board frame", board_frame), ("library frame", library_frame)):
            with self.subTest(name):
                found = _ko001(_analyze(text))
                self.assertEqual([f["component"] for f in found], ["R1"])

    def test_library_frame_outline_arc_lands_on_the_board(self):
        # the arc bulges past local x 10, i.e. board y 89..90 above R1, where R2 sits
        arc_area = _area(None, net="", pts="(pts (xy -0.5 -4) (xy 10 -4) "
                                           "(arc (start 10 -4) (mid 11 0) (end 10 4)) (xy -0.5 4))")
        text = _board([_fp("U1", "(transform (translate 100 100) (rotate 90))", children=arc_area),
                       _fp("R1", "(transform (translate 100 93))"),
                       _fp("R2", "(transform (translate 100 88.5))")],
                      version=20260616, nets="")
        self.assertEqual(sorted(f["component"] for f in _ko001(_analyze(text))), ["R1", "R2"])

    def test_via_inside_a_footprint_keepout_is_reported(self):
        via = '  (via (at 100 92) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))\n'
        text = _board([_fp("U1", "(at 100 100 90)",
                           children=_area(KO_BOARD, footprints="allowed", vias="not_allowed")),
                       via])
        found = _ko001(_analyze(text))
        self.assertEqual([(f.get("via_x"), f.get("via_y")) for f in found], [(100.0, 92.0)])

    def test_all_violations_are_listed(self):
        fps = [_fp(f"R{i}", f"(at {65 + 3 * (i % 10)} {65 + 3 * (i // 10)})") for i in range(60)]
        # a board keepout: the cap applied to every area
        found = _ko001(_analyze(_board([_area(_box(62, 62, 96, 84))] + fps)))
        self.assertEqual(sorted(f["component"] for f in found), sorted(f"R{i}" for i in range(60)))

    def test_courtyardless_footprint_with_pads_is_counted(self):
        result = _analyze(_board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                                  _fp("R1", "(at 100 93)", courtyard=False)]))
        self.assertEqual(_ko001(result), [])
        self.assertEqual(_untested(result), [{
            "source": UNTESTED_SOURCE, "exception": "ValueError",
            "message": "1 footprint(s) without a courtyard on the keepout's side",
            "effect": UNTESTED_EFFECT}])

    def test_untested_count_leaves_the_board_diagnostics_alone(self):
        from pcb.pipeline import read_board, run_checks, run_facts
        text = _board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                       _fp("R1", "(at 100 93)", courtyard=False)])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.kicad_pcb")
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            board = read_board(p)
            for _ in range(2):
                facts = run_facts(board, include_trace_segments=False, return_path_radius_mm=2.0,
                                  gp001_debug=False, resolved_power_rails=None)
                checks = run_checks(board, facts, include_trace_segments=False)
        self.assertEqual(board.diagnostics, [])
        self.assertEqual([d["source"] for d in checks.diagnostics], [UNTESTED_SOURCE])

    def test_padless_footprint_is_not_counted(self):
        # a logo has nothing to keep out; only the courtyard-less R1 with a pad is counted
        logo = ('    (fp_poly (pts (xy -1 -1) (xy 1 -1) (xy 0 1)) (stroke (width 0.1) (type solid)) '
                '(fill solid) (layer "F.SilkS"))\n')
        result = _analyze(_board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                                  _fp("G1", "(at 100 93)", courtyard=False, pads=False,
                                      children=logo),
                                  _fp("R1", "(at 120 120)", courtyard=False)]))
        self.assertEqual(_ko001(result), [])
        self.assertEqual([d["message"] for d in _untested(result)],
                         ["1 footprint(s) without a courtyard on the keepout's side"])

    def test_part_on_the_other_side_of_a_front_keepout_is_not_counted(self):
        # R1 sits on the back with a back courtyard: the front area's test never reaches it;
        # the courtyard-less front R2 is the one counted
        result = _analyze(_board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                                  _fp("R1", "(at 100 93)", side="B"),
                                  _fp("R2", "(at 120 120)", courtyard=False)]))
        self.assertEqual(_ko001(result), [])
        self.assertEqual([d["message"] for d in _untested(result)],
                         ["1 footprint(s) without a courtyard on the keepout's side"])

    def test_front_part_under_a_back_keepout_is_not_counted(self):
        # the courtyard-less back R2 is the one counted
        result = _analyze(_board([_fp("U1", "(at 100 100 90)",
                                      children=_area(KO_BOARD, layers='"B.Cu"')),
                                  _fp("R1", "(at 100 93)", courtyard=False),
                                  _fp("R2", "(at 120 120)", courtyard=False, side="B")]))
        self.assertEqual(_ko001(result), [])
        self.assertEqual([d["message"] for d in _untested(result)],
                         ["1 footprint(s) without a courtyard on the keepout's side"])

    def test_back_part_without_a_courtyard_under_a_two_sided_keepout_is_counted(self):
        result = _analyze(_board([_fp("U1", "(at 100 100 90)",
                                      children=_area(KO_BOARD, layers='"F.Cu" "B.Cu"')),
                                  _fp("R1", "(at 100 93)", courtyard=False, side="B"),
                                  _fp("R2", "(at 120 120)", side="B")]))
        self.assertEqual(_ko001(result), [])
        self.assertEqual([d["message"] for d in _untested(result)],
                         ["1 footprint(s) without a courtyard on the keepout's side"])

    def test_footprint_copper_zone_is_not_a_keepout(self):
        # U1 carries a copper zone over R2 and a keepout over R1
        zones = _copper_zone(_box(110, 90, 118, 100)) + _area(KO_BOARD)
        result = _analyze(_board([_fp("U1", "(at 100 100 90)", children=zones),
                                  _fp("R1", "(at 100 93)"), _fp("R2", "(at 114 95)")]))
        self.assertEqual([kz["name"] for kz in result["keepout_zones"]], ["fpko"])
        self.assertEqual([f["component"] for f in _ko001(result)], ["R1"])

    def test_keepout_zones_output_has_no_internal_keys(self):
        result = _analyze(_board([_fp("U1", "(at 100 100 90)", children=_area(KO_BOARD)),
                                  _fp("R1", "(at 100 93)")]))
        self.assertEqual(len(result["keepout_zones"]), 1)
        for kz in result["keepout_zones"]:
            self.assertEqual([k for k in kz if k.startswith("_")], [])

    def test_pre_kicad10_footprint_keepout_net_zero_stays_unnamed(self):
        # a declared board writes the area's (net 0) as a code: no net, not a net named "0"
        result = _analyze(_board([_fp("U1", "(at 100 100 90)",
                                      children=_area(KO_BOARD, net="(net 0)")),
                                  _fp("R1", "(at 100 93)")]))
        self.assertEqual([(kz["net"], kz["net_name"]) for kz in result["keepout_zones"]], [(0, "")])


if __name__ == "__main__":
    unittest.main()
