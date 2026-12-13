"""A back-drilled (backdrill) or tertiary-drilled pad or via has no barrel on the layers the drill
removes, so KiCad joins no zone to it there (connectivity_algo.cpp). Its other layers still join."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import analyze_pcb, read_board  # noqa: E402

HEAD = ('(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0")'
        ' (general (thickness 1.6)) (layers (0 "F.Cu" signal) (4 "In1.Cu" signal)'
        ' (6 "In2.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user)'
        ' (13 "F.Paste" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user "F.Courtyard"))'
        ' (setup (pad_to_mask_clearance 0))'
        ' (gr_rect (start 0 0) (end 40 20) (stroke (width 0.1) (type default)) (fill no)'
        ' (layer "Edge.Cuts"))')
FOOTPRINT = ('(footprint "probe:TwoPad" (layer "F.Cu") (at 20 10)'
             ' (property "Reference" "R1" (at 0 -2 0) (layer "F.Fab"))'
             ' (pad "1" smd rect (at -15 0) (size 1 1) (layers "F.Cu" "F.Mask" "F.Paste")'
             ' (net "GND"))'
             ' (pad "2" smd rect (at 15 0) (size 1 1) (layers "F.Cu" "F.Mask" "F.Paste")'
             ' (net "GND")))')


def _zone(layer, x0, y0, x1, y1):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    return (f'(zone (net "GND") (layer "{layer}") (hatch edge 0.5) (connect_pads yes'
            ' (clearance 0.2)) (min_thickness 0.2) (fill yes (thermal_gap 0.3)'
            f' (thermal_bridge_width 0.3)) (polygon (pts {pts}))'
            f' (filled_polygon (layer "{layer}") (pts {pts})))')


def _board(backdrill):
    # two F.Cu zones hold a via each; one In1.Cu zone spans both vias
    return (HEAD + FOOTPRINT
            + f'(via (at 8 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") {backdrill}'
              ' (net "GND"))'
            + '(via (at 32 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))'
            + _zone("F.Cu", 2, 7, 10, 13) + _zone("F.Cu", 30, 7, 38, 13)
            + _zone("In1.Cu", 2, 2, 38, 18) + ")\n")


def _run(text, full=True):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                return analyze_pcb(str(p), include_trace_segments=full)
        finally:
            os.chdir(cwd)


def _rt001(result):
    return [f for f in result["findings"] if f.get("rule_id") == "RT-001"]


class BackdrillKnockouts(unittest.TestCase):
    def test_backdrilled_via_leaves_the_inner_zone(self):
        result = _run(_board('(backdrill (size 0.5) (layers "In1.Cu" "B.Cu"))'))
        self.assertIn("Incompletely routed net GND", _rt001(result)[0]["summary"])
        self.assertIn("2 copper islands hold its 2 pads", _rt001(result)[0]["summary"])
        self.assertFalse(result["connectivity"]["routing_complete"])

    def test_tertiary_drill_is_read_the_same(self):
        result = _run(_board('(tertiary_drill (size 0.5) (layers "In1.Cu" "B.Cu"))'))
        self.assertEqual(len(_rt001(result)), 1)

    def test_zero_size_backdrill_removes_nothing(self):
        result = _run(_board('(backdrill (size 0) (layers "In1.Cu" "B.Cu"))'))
        self.assertEqual(_rt001(result), [])

    def test_backdrill_ending_off_the_board_removes_nothing(self):
        # In5.Cu is not on this 4-layer board: KiCad skips the whole drill
        # (PADSTACK::MachiningKnockout), so the via keeps its In1.Cu join
        result = _run(_board('(backdrill (size 0.3) (layers "In1.Cu" "In5.Cu"))'))
        self.assertEqual(_rt001(result), [])
        self.assertTrue(result["connectivity"]["routing_complete"])

    def test_control_without_backdrill_is_one_island(self):
        result = _run(_board(""))
        self.assertEqual(_rt001(result), [])
        self.assertTrue(result["connectivity"]["routing_complete"])

    def test_backdrilled_via_keeps_its_front_zone_join(self):
        # the drill starts below F.Cu: the via still joins pad 1 through the F.Cu zone, so the
        # two islands are {pad 1, via 0} and {pad 2, via 1}, not three
        text = _board('(backdrill (size 0.5) (layers "In1.Cu" "B.Cu"))')
        self.assertEqual(read_board_text(text).vias["vias"][0]["_knockout"], [["In1.Cu", "B.Cu"]])
        self.assertEqual(_run(text)["connectivity_graph"]["GND"]["islands"], 2)

    def test_backdrilled_pad_leaves_the_inner_zone(self):
        # a through-hole pad on the In1.Cu zone, back-drilled from In1.Cu: the zone no longer holds it
        def board(drill):
            pad = ('(footprint "probe:TH" (layer "F.Cu") (at 20 10)'
                   ' (property "Reference" "J1" (at 0 -2 0) (layer "F.Fab"))'
                   ' (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8)'
                   f' (layers "*.Cu" "*.Mask") {drill} (net "GND"))'
                   ' (pad "2" thru_hole circle (at 12 0) (size 1.6 1.6) (drill 0.8)'
                   ' (layers "*.Cu" "*.Mask") (net "GND")))')
            return HEAD + pad + _zone("In1.Cu", 2, 2, 38, 18) + ")\n"
        self.assertEqual(_rt001(_run(board(""))), [])
        drilled = _run(board('(backdrill (size 1.0) (layers "In1.Cu" "B.Cu"))'))
        self.assertEqual(len(_rt001(drilled)), 1)

    def test_knockout_is_not_output(self):
        result = _run(_board('(backdrill (size 0.5) (layers "In1.Cu" "B.Cu"))'))
        for via in result["vias"]["vias"]:
            self.assertFalse([k for k in via if k.startswith("_")])


def read_board_text(text):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            return read_board(str(p))


if __name__ == "__main__":
    unittest.main()
