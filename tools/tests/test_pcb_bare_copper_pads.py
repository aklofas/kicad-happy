# tools/tests/test_pcb_bare_copper_pads.py
"""SM-001: a soldered SMD pad inside a filled zone on a mask layer, with bare copper of another
net within 0.5 mm.

kicad-cli 10.0.4 plots such a zone as an opening in the mask Gerber, and its DRC reports no
solder_mask_bridge for it; the same area drawn as a filled gr_rect gets solder_mask_bridge errors."""
import json, os, sys, tempfile, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import analyze_pcb  # noqa: E402

STRIP = (100, 100, 130, 107)  # the bare area: R1 at y 103 is inside it, R2 at y 115 is not


def _pts(box):
    x1, y1, x2, y2 = box
    return f"(pts (xy {x1} {y1}) (xy {x2} {y1}) (xy {x2} {y2}) (xy {x1} {y2}))"


def zone(layer, box, net=0, name="", filled=True):
    fill = f'(filled_polygon (layer "{layer}") {_pts(box)})' if filled else ""
    return (f'(zone (net {net}) (net_name "{name}") (layer "{layer}") (hatch edge 0.5)'
            f' (min_thickness 0.1) (filled_areas_thickness no) (fill yes) (polygon {_pts(box)}) {fill})')


def part(ref, y, side="F", paste=True, nets=((1, "A"), (2, "B")), extra=""):
    layers = f'"{side}.Cu" "{side}.Mask"' + (f' "{side}.Paste"' if paste else "")
    pads = "".join(f'(pad "{i}" smd rect (at {x} 0) (size 0.8 0.9) (layers {layers}) (net {n} "{name}"))'
                   for i, x, (n, name) in ((1, -0.8, nets[0]), (2, 0.8, nets[1])))
    return (f'(footprint "L:R" (layer "{side}.Cu") (at 115 {y}) (property "Reference" "{ref}")'
            f' (property "Value" "1k") {pads} {extra})')


def ground(gap, side="F"):
    """GND copper left of pad 1 of both parts, `gap` mm from it (its edge is at x 113.8)."""
    return zone(f"{side}.Cu", (101, 101, 113.8 - gap, 119), 3, "GND")


def run(*items, severities=None, full=False):
    text = ('(kicad_pcb (version 20221018) (generator pcbnew) (general (thickness 1.6))'
            ' (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (34 "B.Paste" user) (35 "F.Paste" user)'
            ' (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user))'
            ' (net 0 "") (net 1 "A") (net 2 "B") (net 3 "GND")'
            ' (gr_rect (start 100 100) (end 130 120) (layer "Edge.Cuts") (width 0.1))'
            + "\n".join(items) + ")")
    with tempfile.TemporaryDirectory() as tmp:
        board = os.path.join(tmp, "b.kicad_pcb")
        with open(board, "w", encoding="utf-8") as f:
            f.write(text)
        with open(os.path.join(tmp, "b.kicad_pro"), "w", encoding="utf-8") as f:
            json.dump({"board": {"design_settings": {"rule_severities": severities or {}}}}, f)
        result = analyze_pcb(board, include_trace_segments=full)
    return [(f["component"], f["pads"], f["nets"]) for f in result["findings"] if f["rule_id"] == "SM-001"]


PARTS = part("R1", 103) + part("R2", 115)
HIT = [("R1", ["1"], ["GND"])]


class BareCopperPads(unittest.TestCase):
    def test_only_the_part_in_the_mask_zone_is_reported(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.assertEqual(run(PARTS, ground(0.2), zone("F.Mask", STRIP), full=full), HIT)

    def test_no_mask_zone(self):
        self.assertEqual(run(PARTS, ground(0.2)), [])

    def test_unfilled_mask_zone_plots_nothing(self):
        self.assertEqual(run(PARTS, ground(0.2), zone("F.Mask", STRIP, filled=False)), [])

    def test_back_side(self):
        back = part("R1", 103, "B")
        self.assertEqual(run(back, ground(0.2, "B"), zone("B.Mask", STRIP)), HIT)
        self.assertEqual(run(back, ground(0.2, "B"), zone("F.Mask", STRIP)), [])

    def test_copper_out_of_reach(self):
        self.assertEqual(run(PARTS, ground(0.4), zone("F.Mask", STRIP)), HIT)
        self.assertEqual(run(PARTS, ground(0.55), zone("F.Mask", STRIP)), [])

    def test_copper_on_the_pads_own_net(self):
        same = part("R1", 103, nets=((3, "GND"), (2, "B")))
        self.assertEqual(run(same, ground(0.2), zone("F.Mask", STRIP)), [])

    def test_copper_near_the_pad_but_under_mask(self):
        # the opening covers the pad and stops 0.05 mm from its edge
        self.assertEqual(run(PARTS, ground(0.2), zone("F.Mask", (113.75, 100, 130, 107))), [])

    def test_pads_without_paste(self):
        self.assertEqual(run(part("R1", 103, paste=False), ground(0.2), zone("F.Mask", STRIP)), [])

    def test_paste_on_a_separate_pad(self):
        split = '(pad "" smd rect (at -0.8 0) (size 0.4 0.4) (layers "F.Paste"))'
        self.assertEqual(run(part("R1", 103, paste=False, extra=split), ground(0.2),
                             zone("F.Mask", STRIP)), HIT)

    def test_track_arc_and_via_of_another_net(self):
        for name, item in (
                ("track", '(segment (start 113.5 101) (end 113.5 106) (width 0.2) (layer "F.Cu") (net 3))'),
                ("arc", '(arc (start 113.5 101) (mid 113.4 103) (end 113.5 105) (width 0.2) (layer "F.Cu") (net 3))'),
                ("via", '(via (at 113.3 103) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 3))')):
            with self.subTest(name):
                self.assertEqual(run(PARTS, item, zone("F.Mask", STRIP)), HIT)
        own = '(segment (start 113.5 103) (end 110 103) (width 0.2) (layer "F.Cu") (net 1))'
        other_side = '(segment (start 113.5 101) (end 113.5 106) (width 0.2) (layer "B.Cu") (net 3))'
        self.assertEqual(run(PARTS, own, other_side, zone("F.Mask", STRIP)), [])

    def test_follows_the_drc_severity(self):
        items = (PARTS, ground(0.2), zone("F.Mask", STRIP))
        self.assertEqual(run(*items, severities={"solder_mask_bridge": "ignore"}), [])
        self.assertEqual(run(*items, severities={"solder_mask_bridge": "error"}), HIT)


if __name__ == "__main__":
    unittest.main()
