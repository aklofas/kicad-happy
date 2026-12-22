"""With --full, an incompletely routed net that owns a zone saved without its fill says so: the
pads may join once the zones are refilled (kicad-cli pcb drc reports such nets as unconnected
until --refill-zones).

A board whose zones carry no fill at all also gets one diagnostic (format-derived)."""
import contextlib, io, os, sys, tempfile, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import analyze_pcb  # noqa: E402

REFILL = "Its zones are not filled in the saved file: refill zones before trusting this count."


def _fp(ref, x):
    return (f'(footprint "t:X" (layer "F.Cu") (at {x} 10)\n'
            f' (property "Reference" "{ref}" (at 0 -3 0) (layer "F.SilkS"))\n (attr smd)\n'
            ' (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask") (net 1 "N")))\n')


def _zone(filled):
    pts = '(pts (xy 20 2) (xy 28 2) (xy 28 6) (xy 20 6))'
    fill = (' (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))'
            f' (polygon {pts}) (filled_polygon (layer "F.Cu") {pts})' if filled
            else f' (fill (thermal_gap 0.5) (thermal_bridge_width 0.5)) (polygon {pts})')
    return ('(zone (net 1) (net_name "N") (layer "F.Cu") (hatch edge 0.5)'
            ' (connect_pads yes (clearance 0.2)) (min_thickness 0.25)' + fill + ')\n')


def _board(filled):
    return ('(kicad_pcb (version 20240108) (generator "pcbnew")\n(general (thickness 1.6))\n'
            '(layers (0 "F.Cu" signal) (31 "B.Cu" signal) (39 "F.Mask" user) (44 "Edge.Cuts" user))\n'
            '(net 0 "")\n(net 1 "N")\n'
            '(gr_rect (start 0 0) (end 30 20) (stroke (width 0.05) (type default)) (fill none)'
            ' (layer "Edge.Cuts"))\n' + _fp("U1", 10) + _fp("U2", 14) + _zone(filled) + ')\n')


def _analyze(text, full=True):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                res = analyze_pcb(str(p), include_trace_segments=full)
        finally:
            os.chdir(cwd)
    return res, err.getvalue()


def _rt001(text):
    return [f for f in _analyze(text)[0]["findings"] if f.get("rule_id") == "RT-001"]


class UnfilledZoneNet(unittest.TestCase):
    def test_unfilled_zone_net_says_to_refill(self):
        (f,) = _rt001(_board(filled=False))
        self.assertIn("2 separate copper islands", f["description"])
        self.assertTrue(f["description"].endswith(" " + REFILL))

    def test_filled_zone_net_keeps_the_plain_description(self):
        (f,) = _rt001(_board(filled=True))
        self.assertEqual(f["description"], "Net N has 2 pads on 2 separate copper islands.")


def _unfilled_records(text, full):
    res, err = _analyze(text, full)
    records = [d for d in res["diagnostics"] if d["exception"] == "ZonesNotFilled"]
    return records, err.count("ZonesNotFilled")


class ZonesNotFilledDiagnostic(unittest.TestCase):
    def test_unfilled_zone_gives_one_record(self):
        for full in (False, True):
            with self.subTest(full=full):
                records, lines = _unfilled_records(_board(filled=False), full)
                self.assertEqual(records, [{
                    "source": "pcb.copper.analyze_copper_presence",
                    "exception": "ZonesNotFilled",
                    "message": ("the board has zones but no filled polygon data; fill all zones "
                                "in KiCad and save the board (a zone that KiCad fills with no "
                                "copper also reads this way)"),
                    "effect": "checks that need zone fill skipped"}])
                self.assertEqual(lines, 1)

    def test_no_record_without_an_unfilled_copper_zone(self):
        zone = _zone(False)
        keepout = zone.replace("(hatch edge 0.5)", "(hatch edge 0.5) (keepout (tracks not_allowed)"
                               " (vias not_allowed) (pads allowed) (copperpour not_allowed)"
                               " (footprints allowed))")
        boards = {"filled": _board(filled=True),
                  "no zones": _board(filled=False).replace(zone, ""),
                  "keepout only": _board(filled=False).replace(zone, keepout)}
        for name, text in boards.items():
            with self.subTest(board=name):
                self.assertEqual(_unfilled_records(text, full=True), ([], 0))


if __name__ == "__main__":
    unittest.main()
