"""A KiCad 10 board declares no nets and writes each net reference as the net's name, quoted, so a
net can be named like a number ("+5", "-12", "0"); an unquoted number is a net code, 0 =
unconnected (pcb_io_kicad_sexpr_parser.cpp parseNet). A board that declares its nets reads net
codes as before."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.model import PcbReaderState  # noqa: E402
from pcb.pipeline import analyze_pcb, read_board  # noqa: E402

LAYERS = ('  (general (thickness 1.6))\n'
          '  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) (25 "Edge.Cuts" user)'
          ' (31 "F.CrtYd" user) (5 "F.SilkS" user))\n'
          '  (gr_rect (start 90 90) (end 130 130) (stroke (width 0.05) (type default)) (fill no)'
          ' (layer "Edge.Cuts"))\n')
KICAD10 = '(kicad_pcb (version 20260206) (generator "pcbnew") (generator_version "10.0")\n' + LAYERS
DECLARED = ('(kicad_pcb (version 20240108) (generator "pcbnew") (generator_version "8.0")\n' + LAYERS
            + '  (net 0 "")\n  (net 5 "+5")\n')


def _fp(ref, x, y, net, children=""):
    return (f'  (footprint "t:P" (layer "F.Cu") (at {x} {y})\n'
            f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS"))\n    (attr smd)\n'
            f'    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask") {net})\n'
            f'{children}  )\n')


def _segment(x1, y1, x2, y2, net):
    return f'  (segment (start {x1} {y1}) (end {x2} {y2}) (width 0.25) (layer "F.Cu") {net})\n'


def _via(x, y, net):
    return f'  (via (at {x} {y}) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") {net})\n'


def _line(net):
    return ('  (gr_line (start 95 125) (end 105 125) (stroke (width 0.2) (type solid))'
            f' (layer "F.Cu") {net})\n')


def _poly(net):
    # an F.Cu shape bridging pads at (100, 110) and (120, 110)
    return ('  (gr_poly (pts (xy 99.5 109.5) (xy 120.5 109.5) (xy 120.5 110.5) (xy 99.5 110.5))'
            f' (stroke (width 0.1) (type solid)) (fill yes) (layer "F.Cu") {net})\n')


def _run(text, full=False):
    """(read_board's BoardData, analyze_pcb's result) for the board *text*."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                board = read_board(str(p))
                result = analyze_pcb(str(p), include_trace_segments=full)
        finally:
            os.chdir(cwd)
    return board, result


def _pad_nets(board):
    return {fp["reference"]: pad["net_number"] for fp in board.footprints for pad in fp["pads"]}


def _rt001(result):
    return [f for f in result["findings"] if f.get("rule_id") == "RT-001"]


class NumericNetNames(unittest.TestCase):
    def test_quoted_numeric_names_are_nets(self):
        text = (KICAD10 + _fp("U1", 100, 100, '(net "+5")') + _fp("U2", 110, 100, '(net "+5")')
                + _fp("U3", 100, 110, '(net "-12")') + _fp("U4", 110, 110, '(net "0")')
                + _fp("U5", 100, 120, '(net "GND")')
                + _segment(100, 100, 110, 100, '(net "+5")') + _via(120, 120, '(net "0")') + ")\n")
        board, result = _run(text)
        self.assertEqual(result["nets"], {"1": "+5", "2": "-12", "3": "0", "4": "GND"})
        self.assertEqual([s["net"] for s in board.tracks["segments"]], [1])
        self.assertEqual([v["net"] for v in board.vias["vias"]], [3])
        self.assertEqual(_pad_nets(board), {"U1": 1, "U2": 1, "U3": 2, "U4": 3, "U5": 4})
        _, full = _run(text, full=True)
        self.assertEqual([f["summary"] for f in _rt001(full) if "+5" in f.get("nets", [])], [])

    def test_unquoted_net_zero_is_unconnected(self):
        def board_text(via_net):
            return (KICAD10 + _fp("U1", 100, 100, '(net "GND")')
                    + _segment(100, 105, 110, 105, "(net 0)") + _segment(110, 105, 110, 115, "(net 0)")
                    + _via(110, 115, via_net) + ")\n")
        board, result = _run(board_text("(net 0)"))
        self.assertEqual(result["nets"], {"1": "GND"})
        self.assertEqual([s["net"] for s in board.tracks["segments"]], [0, 0])
        self.assertEqual([v["net"] for v in board.vias["vias"]], [0])
        self.assertNotIn("0", result["net_name_to_id"])
        # the same via written with its net quoted is on the net named "0"
        board, result = _run(board_text('(net "0")'))
        self.assertEqual(result["nets"], {"1": "0", "2": "GND"})
        self.assertEqual([v["net"] for v in board.vias["vias"]], [1])

    def test_declared_board_reads_net_codes_as_before(self):
        items = (_fp("U1", 100, 100, '{pad}') + _fp("U2", 110, 100, '{pad}')
                 + _segment(100, 100, 110, 100, "{code}") + _line("(net 0)") + _line("{code}"))
        board, _ = _run(DECLARED + items.format(pad='(net 5 "+5")', code="(net 5)") + ")\n")
        self.assertEqual([s["net"] for s in board.tracks["segments"]], [5])
        self.assertEqual(_pad_nets(board), {"U1": 5, "U2": 5})
        self.assertEqual([g["net"] for g in board.graphics], [5])  # the (net 0) line is skipped
        # the same items on a KiCad 10 board, nets by name: the +5 net's id from its name
        board, _ = _run(KICAD10 + items.format(pad='(net "+5")', code='(net "+5")') + ")\n")
        self.assertEqual([s["net"] for s in board.tracks["segments"]], [1])
        self.assertEqual(_pad_nets(board), {"U1": 1, "U2": 1})
        self.assertEqual([g["net"] for g in board.graphics], [1])

    def test_copper_graphic_on_the_net_named_0_is_copper(self):
        pads = _fp("U1", 100, 110, '(net "0")') + _fp("U2", 120, 110, '(net "0")')
        _, result = _run(KICAD10 + pads + _poly('(net "0")') + ")\n", full=True)
        self.assertEqual(result["connectivity_graph"]["0"]["islands"], 1)
        self.assertEqual(_rt001(result), [])
        # the same graphic written (net 0) is unconnected copper: the pads stay apart
        board, result = _run(KICAD10 + pads + _poly("(net 0)") + ")\n", full=True)
        self.assertEqual(board.graphics, [])
        self.assertEqual(result["connectivity_graph"]["0"]["islands"], 2)
        self.assertEqual([f["nets"] for f in _rt001(result)], [["0"]])

    def test_footprint_keepout_reads_net_tokens_as_the_board_does(self):
        def keepout_names(net):
            area = (f'    (zone {net} (layers "F.Cu") (name "ko") (hatch edge 0.5)\n'
                    '      (keepout (tracks not_allowed) (vias not_allowed) (pads allowed)'
                    ' (copperpour allowed) (footprints allowed))\n'
                    '      (polygon (pts (xy 98 98) (xy 102 98) (xy 102 102) (xy 98 102))))\n')
            _, result = _run(KICAD10 + _fp("U1", 100, 100, '(net "GND")', children=area) + ")\n")
            return [kz["net_name"] for kz in result["keepout_zones"]]
        self.assertEqual(keepout_names("(net 0)"), [""])
        self.assertEqual(keepout_names('(net "0")'), ["0"])


class ReaderStateLookup(unittest.TestCase):
    def test_a_name_is_looked_up_before_it_is_read_as_a_number(self):
        st = PcbReaderState()
        st.net_name_to_id["+5"] = 2
        self.assertEqual(st.net_id("+5"), 2)
        self.assertEqual(st.net_id("7"), 7)


if __name__ == "__main__":
    unittest.main()
