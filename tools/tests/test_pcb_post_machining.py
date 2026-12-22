"""A counterbore or countersink (front_post_machining / back_post_machining) removes a pad's or
via's copper on each layer nearer the drilled face than its depth, so KiCad joins no zone to it
there. A countersink without a depth reaches (size / 2) / tan(angle / 2), and it removes a layer
only while its diameter there is above 0. Layer distances follow the board stackup, counting
half of each inner copper layer (BOARD_STACKUP::GetLayerDistance); a board without a stackup
uses KiCad's default one.

Oracle: kicad-cli 10.0.8 and 10.0.9 `pcb drc` on the same boards. The expected island count of
the net is the DRC's unconnected items + 1. The two versions agree on every board here except
the one in test_each_side_cuts_on_its_own, which says so."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import analyze_pcb  # noqa: E402

STACKUP = ('(stackup (layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))'
           ' (layer "F.Cu" (type "copper") (thickness 0.035))'
           ' (layer "dielectric 1" (type "prepreg") (thickness 0.1))'
           ' (layer "In1.Cu" (type "copper") (thickness 0.035))'
           ' (layer "dielectric 2" (type "core") (thickness 1.2))'
           ' (layer "In2.Cu" (type "copper") (thickness 0.035))'
           ' (layer "dielectric 3" (type "prepreg") (thickness 0.1))'
           ' (layer "B.Cu" (type "copper") (thickness 0.035))'
           ' (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01)))')


def _head(stackup=True, inner=' (4 "In1.Cu" signal) (6 "In2.Cu" signal)'):
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0")'
            f' (general (thickness 1.6)) (layers (0 "F.Cu" signal){inner}'
            ' (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user)'
            ' (13 "F.Paste" user) (25 "Edge.Cuts" user) (31 "F.CrtYd" user "F.Courtyard"))'
            f' (setup {STACKUP if stackup else ""} (pad_to_mask_clearance 0))'
            ' (gr_rect (start 0 0) (end 40 20) (stroke (width 0.1) (type default)) (fill no)'
            ' (layer "Edge.Cuts"))')


def _two_pads(machining=""):
    return ('(footprint "probe:TwoPad" (layer "F.Cu") (at 20 10)'
            ' (property "Reference" "R1" (at 0 -2 0) (layer "F.Fab"))'
            ' (pad "1" smd rect (at -15 0) (size 1 1) (layers "F.Cu" "F.Mask" "F.Paste")'
            f'{machining} (net "GND"))'
            ' (pad "2" smd rect (at 15 0) (size 1 1) (layers "F.Cu" "F.Mask" "F.Paste")'
            ' (net "GND")))')


TWO_PADS = _two_pads()


def _zone(layer, x0, y0, x1, y1):
    pts = f"(xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1})"
    return (f'(zone (net "GND") (layer "{layer}") (hatch edge 0.5) (connect_pads yes'
            ' (clearance 0.2)) (min_thickness 0.2) (fill yes (thermal_gap 0.3)'
            f' (thermal_bridge_width 0.3)) (polygon (pts {pts}))'
            f' (filled_polygon (layer "{layer}") (pts {pts})))')


def _via(x, machining="", span='"F.Cu" "B.Cu"', kind=""):
    return (f'(via{kind} (at {x} 10) (size 0.6) (drill 0.3) (layers {span}) {machining}'
            ' (net "GND"))')


def _board(machining, stackup=True, link="In2.Cu", **via):
    # each pad shares an F.Cu zone with a via; only the inner zone under both vias joins them.
    # The via at x = 8 carries the machining.
    return (_head(stackup) + TWO_PADS + _via(8, machining, **via) + _via(32)
            + _zone("F.Cu", 2, 7, 10, 13) + _zone("F.Cu", 30, 7, 38, 13)
            + _zone(link, 2, 2, 38, 18) + ")\n")


def _two_layer_board(machining):
    # the same board with F.Cu and B.Cu only, no (stackup): the link is a B.Cu zone, which
    # KiCad's default stackup puts 0.035 + 1.51 + 0.035 = 1.58 mm from the front face
    return (_head(stackup=False, inner="") + TWO_PADS + _via(8, machining) + _via(32)
            + _zone("F.Cu", 2, 7, 10, 13) + _zone("F.Cu", 30, 7, 38, 13)
            + _zone("B.Cu", 2, 2, 38, 18) + ")\n")


def _smd_board(machining):
    # two surface-mount pads on F.Cu in one F.Cu zone; pad 1 carries the machining
    return _head() + _two_pads(machining) + _zone("F.Cu", 2, 7, 38, 13) + ")\n"


def _two_inner_zones_board(machining):
    # pad 1 - F.Cu zone - via (8) - In1.Cu zone - via (16) - In2.Cu zone - via (32) - F.Cu zone
    # - pad 2: the via at x = 16 carries the machining and must join both inner zones.
    return (_head() + TWO_PADS + _via(16, machining) + _via(32) + _via(8)
            + _zone("F.Cu", 2, 7, 10, 13) + _zone("F.Cu", 30, 7, 38, 13)
            + _zone("In1.Cu", 6, 7, 18, 13) + _zone("In2.Cu", 14, 7, 38, 13) + ")\n")


def _pad_board(machining):
    # two through-hole pads joined only by an In2.Cu zone; pad 1 carries the machining
    return (_head() + '(footprint "probe:TH" (layer "F.Cu") (at 20 10)'
            ' (property "Reference" "J1" (at 0 -2 0) (layer "F.Fab"))'
            ' (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8)'
            f' (layers "*.Cu" "*.Mask") {machining} (net "GND"))'
            ' (pad "2" thru_hole circle (at 12 0) (size 1.6 1.6) (drill 0.8)'
            ' (layers "*.Cu" "*.Mask") (net "GND")))'
            + _zone("In2.Cu", 2, 2, 38, 18) + ")\n")


def _cb(side, depth, size=0.5):
    return f"({side}_post_machining counterbore (size {size}) (depth {depth}))"


def _cs(side, size, depth=""):
    return f"({side}_post_machining countersink (size {size}) {depth}(angle 90))"


# name: (board text, DRC unconnected items)
BOARDS = {
    "control": (_board(""), 0),
    # In2.Cu is 0.035 + 0.1 + 0.035 / 2 = 0.1525 mm from the back face
    "stackup, back counterbore 0.15": (_board(_cb("back", 0.15)), 0),
    "stackup, back counterbore 0.16": (_board(_cb("back", 0.16)), 1),
    # no (stackup): KiCad's default for 1.6 mm and 4 copper layers puts In2.Cu 0.5325 mm deep
    "default stackup, back counterbore 0.50": (_board(_cb("back", 0.5), stackup=False), 0),
    "default stackup, back counterbore 0.54": (_board(_cb("back", 0.54), stackup=False), 1),
    # any front cut removes F.Cu, where the via meets pad 1's zone
    "default stackup, front counterbore 0.05": (_board(_cb("front", 0.05), stackup=False), 1),
    # In1.Cu is 0.1525 mm from the front face: 0.15 stops short of it, 0.16 leaves the via
    # on no zone at all
    "front counterbore 0.15, In1 link": (_board(_cb("front", 0.15), link="In1.Cu"), 1),
    "front counterbore 0.16, In1 link": (_board(_cb("front", 0.16), link="In1.Cu"), 2),
    "back countersink 0.5": (_board(_cs("back", 0.5)), 1),  # reaches 0.25 mm
    "back countersink 0.3": (_board(_cs("back", 0.3)), 0),  # reaches 0.15 mm
    # deeper, but its diameter is gone before In2.Cu
    "back countersink 0.3, depth 0.5": (_board(_cs("back", 0.3, "(depth 0.5) ")), 0),
    # KiCad keeps the angle in tenths of a degree: 0.04 is 0, a countersink with no taper,
    # and without a depth it cuts nothing; 0.06 is 0.1 degree and reaches through the board
    "back countersink 0.5, angle 0.04": (
        _board("(back_post_machining countersink (size 0.5) (angle 0.04))"), 0),
    "back countersink 0.5, angle 0.06": (
        _board("(back_post_machining countersink (size 0.5) (angle 0.06))"), 2),
    # a half rounds away from zero: 0.1525005 mm is 152501 nm, past In2.Cu at 152500 nm,
    # and an angle of 0.05 is one tenth of a degree
    "back counterbore 0.1525004": (_board(_cb("back", "0.1525004")), 0),
    "back counterbore 0.1525005": (_board(_cb("back", "0.1525005")), 1),
    "back countersink 0.5, angle 0.05": (
        _board("(back_post_machining countersink (size 0.5) (angle 0.05))"), 2),
    # KiCad holds a length within INT_MAX - 10 nm (about 2.1 m): this one reaches through
    # the board
    "back counterbore 1e305": (_board(_cb("back", "1e305")), 2),
    # that limit, not a lower one: at 179.8 degrees the cut is 1590 mm narrower at In1.Cu,
    # 1.3875 mm from the back face, so 1600 mm is still open there and 1500 mm is not
    "back countersink 1600, depth 1.5, angle 179.8, In1 link": (
        _board("(back_post_machining countersink (size 1600) (depth 1.5) (angle 179.8))",
               link="In1.Cu"), 1),
    "back countersink 1500, depth 1.5, angle 179.8, In1 link": (
        _board("(back_post_machining countersink (size 1500) (depth 1.5) (angle 179.8))",
               link="In1.Cu"), 0),
    # an angle beyond the int range is held at INT_MAX tenths of a degree
    "back countersink 0.5, angle 1e12": (
        _board("(back_post_machining countersink (size 0.5) (angle 1e12))"), 1),
    # KiCad 10's int arithmetic leaves its range and it cuts nothing: the depth derived from a
    # 2.1 m countersink at 0.1 degree, and an angle whose tenths do not fit a long long
    "back countersink 1e305, angle 0.1": (
        _board("(back_post_machining countersink (size 1e305) (angle 0.1))"), 0),
    "back countersink 0.5, angle 1e305": (
        _board("(back_post_machining countersink (size 0.5) (angle 1e305))"), 0),
    # the same angle with a depth written cuts down to that depth
    "back countersink 0.5, depth 0.16, angle 1e305": (
        _board("(back_post_machining countersink (size 0.5) (depth 0.16) (angle 1e305))"), 1),
    # 270 degrees widens with depth: at In2.Cu the diameter is past INT_MAX, and only B.Cu
    # is cut
    "back countersink 1e305, depth 0.16, angle 270": (
        _board("(back_post_machining countersink (size 1e305) (depth 0.16) (angle 270))"), 0),
    # a repeated token overwrites the values it gives and keeps the others
    "back counterbore 0.15 then 0.16": (_board(_cb("back", 0.15) + " " + _cb("back", 0.16)), 1),
    "back counterbore 0.16 then 0.15": (_board(_cb("back", 0.16) + " " + _cb("back", 0.15)), 0),
    "back counterbore 0.16 then one without a depth": (
        _board(_cb("back", 0.16) + " (back_post_machining counterbore (size 0.5))"), 1),
    "back counterbore, depth 0.15 then depth 0.16": (
        _board("(back_post_machining counterbore (size 0.5) (depth 0.15) (depth 0.16))"), 1),
    # the back-drill and the counterbore both remove In2.Cu
    "back-drill and back counterbore 0.16": (
        _board('(backdrill (size 0.4) (layers "B.Cu" "In2.Cu")) ' + _cb("back", 0.16)), 1),
    # a blind via from In1.Cu to In2.Cu never reaches pad 1's F.Cu zone; a front cut down to
    # In1.Cu leaves its In2.Cu join alone
    "blind via In1-In2, front counterbore 0.16": (
        _board(_cb("front", 0.16), span='"In1.Cu" "In2.Cu"', kind=" blind"), 1),
    "smd pad, control": (_smd_board(""), 0),
    "smd pad, front counterbore 0.05": (_smd_board(" " + _cb("front", 0.05)), 1),
    # a back cut that stops at In2.Cu does not reach a pad that is on F.Cu only
    "smd pad, back counterbore 0.16": (_smd_board(" " + _cb("back", 0.16)), 0),
    "two layers, control": (_two_layer_board(""), 0),
    "two layers, front counterbore 1.0": (_two_layer_board(_cb("front", "1.0")), 1),
    "two layers, front counterbore 1.57": (_two_layer_board(_cb("front", 1.57)), 1),
    "two layers, front counterbore 1.59": (_two_layer_board(_cb("front", 1.59)), 2),
    "two layers, back counterbore 0.03": (_two_layer_board(_cb("back", 0.03)), 1),
    "pad, control": (_pad_board(""), 0),
    "pad, back counterbore 0.15": (_pad_board(_cb("back", 0.15, size=1.2)), 0),
    "pad, back counterbore 0.16": (_pad_board(_cb("back", 0.16, size=1.2)), 1),
    "pad, back countersink 1.2": (_pad_board(_cs("back", 1.2)), 1),
    "two inner zones, control": (_two_inner_zones_board(""), 0),
    # 0 wide at both inner layers
    "two inner zones, front countersink": (
        _two_inner_zones_board(_cs("front", 0.3, "(depth 1.5) ")), 0),
    "two inner zones, back counterbore": (_two_inner_zones_board(_cb("back", 0.16)), 1),
}
# kicad-cli 10.0.9: 1 unconnected item; kicad-cli 10.0.8: 0
BOTH_SIDES = _two_inner_zones_board(_cs("front", 0.3, "(depth 1.5) ") + " " + _cb("back", 0.16))


def _run(text):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                return analyze_pcb(str(p), include_trace_segments=True)
        finally:
            os.chdir(cwd)


def _private_keys(node):
    if isinstance(node, dict):
        return [k for k in node if str(k).startswith("_")] + \
            [k for v in node.values() for k in _private_keys(v)]
    if isinstance(node, list):
        return [k for v in node for k in _private_keys(v)]
    return []


class PostMachiningKnockouts(unittest.TestCase):
    def _check(self, *names):
        for name in names:
            text, unconnected = BOARDS[name]
            with self.subTest(board=name):
                result = _run(text)
                self.assertEqual(result["connectivity_graph"]["GND"]["islands"], unconnected + 1)
                self.assertEqual(result["connectivity"]["routing_complete"], unconnected == 0)
                self.assertEqual(
                    len([f for f in result["findings"] if f.get("rule_id") == "RT-001"]),
                    1 if unconnected else 0)

    def test_control_is_one_island(self):
        self._check("control", "pad, control", "two inner zones, control")

    def test_back_counterbore_with_the_stackup(self):
        self._check("stackup, back counterbore 0.15", "stackup, back counterbore 0.16")

    def test_back_counterbore_with_the_default_stackup(self):
        self._check("default stackup, back counterbore 0.50",
                    "default stackup, back counterbore 0.54")

    def test_front_counterbore_removes_the_front_layer(self):
        self._check("default stackup, front counterbore 0.05",
                    "front counterbore 0.15, In1 link", "front counterbore 0.16, In1 link")

    def test_countersink_depth_comes_from_size_and_angle(self):
        self._check("back countersink 0.5", "back countersink 0.3",
                    "back countersink 0.3, depth 0.5")

    def test_values_are_rounded_and_limited_as_kicad_reads_them(self):
        self._check("back countersink 0.5, angle 0.04", "back countersink 0.5, angle 0.06",
                    "back counterbore 0.1525004", "back counterbore 0.1525005",
                    "back countersink 0.5, angle 0.05", "back counterbore 1e305",
                    "back countersink 0.5, angle 1e12")

    def test_length_limit_is_kicads(self):
        self._check("back countersink 1600, depth 1.5, angle 179.8, In1 link",
                    "back countersink 1500, depth 1.5, angle 179.8, In1 link")

    def test_arithmetic_beyond_the_int_range_cuts_nothing(self):
        self._check("back countersink 1e305, angle 0.1", "back countersink 0.5, angle 1e305",
                    "back countersink 1e305, depth 0.16, angle 270")

    def test_angle_beyond_the_long_long_range_cuts_to_a_written_depth(self):
        self._check("back countersink 0.5, depth 0.16, angle 1e305")

    def test_repeated_token_overwrites_value_by_value(self):
        self._check("back counterbore 0.15 then 0.16", "back counterbore 0.16 then 0.15",
                    "back counterbore 0.16 then one without a depth",
                    "back counterbore, depth 0.15 then depth 0.16")

    def test_word_value_or_unknown_mode_cuts_nothing(self):
        """KiCad refuses these files; the analyzer reads the board without the cut."""
        for machining in ("counterbore (size abc) (depth 0.16)",
                          "counterbore (size 0.5) (depth abc)",
                          "countersink (size 0.5) (angle abc)",
                          "counterbore (size 0.5) (depth (0.16))",
                          "chamfer (size 0.5) (depth 0.16)",
                          "(counterbore) (size 0.5) (depth 0.16)", ""):
            with self.subTest(machining=machining):
                result = _run(_board(f"(back_post_machining {machining})"))
                self.assertEqual(result["connectivity_graph"]["GND"]["islands"], 1)
                self.assertEqual(_private_keys(result), [])

    def test_back_drill_and_cut_on_one_via(self):
        self._check("back-drill and back counterbore 0.16")

    def test_blind_via_with_a_cut_outside_its_span(self):
        self._check("blind via In1-In2, front counterbore 0.16")

    def test_smd_pad_is_cut_on_its_own_layer_only(self):
        self._check("smd pad, control", "smd pad, front counterbore 0.05",
                    "smd pad, back counterbore 0.16")

    def test_two_layer_board_uses_the_default_stackup(self):
        self._check("two layers, control", "two layers, front counterbore 1.0",
                    "two layers, front counterbore 1.57", "two layers, front counterbore 1.59",
                    "two layers, back counterbore 0.03")

    def test_post_machined_pad_leaves_the_zone(self):
        self._check("pad, back counterbore 0.15", "pad, back counterbore 0.16",
                    "pad, back countersink 1.2")

    def test_each_side_cuts_on_its_own(self):
        """A front countersink that has closed before In2.Cu and a back counterbore that
        reaches it: the back one still cuts In2.Cu (PADSTACK::PostMachiningKnockout takes the
        larger of the two sides). kicad-cli 10.0.9: 1 unconnected item. kicad-cli 10.0.8
        reports 0 there: its front-side check returned before the back side was looked at."""
        self._check("two inner zones, front countersink", "two inner zones, back counterbore")
        self.assertEqual(_run(BOTH_SIDES)["connectivity_graph"]["GND"]["islands"], 2)

    def test_post_machining_is_not_output(self):
        for name in ("stackup, back counterbore 0.16", "pad, back counterbore 0.16"):
            with self.subTest(board=name):
                self.assertEqual(_private_keys(_run(BOARDS[name][0])), [])


if __name__ == "__main__":
    unittest.main()
