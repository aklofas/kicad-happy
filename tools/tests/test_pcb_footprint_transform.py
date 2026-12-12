"""KiCad 11 writes a footprint's place as (transform (translate x y) (rotate a) (scale sx sy))
instead of (at x y a); its pads and courtyard land where KiCad puts them: scale, then rotate,
then translate."""
import os, sys, tempfile, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from pcb.pipeline import read_board  # noqa: E402


_dirs = []

SCALE_EFFECT = "positions and courtyards scaled; pad and drill sizes are the unscaled library sizes"


def _board(placement, version=20260901, pad_angle=""):
    return (f'(kicad_pcb (version {version}) (generator "pcbnew")\n'
            '(layers (0 "F.Cu" signal) (31 "B.Cu" signal))\n'
            f'(footprint "L:F" (layer "F.Cu") {placement}\n'
            '  (property "Reference" "U1") (property "Value" "v") (attr smd)\n'
            '  (fp_rect (start -2 -1) (end 2 1) (layer "F.CrtYd") (width 0.05))\n'
            f'  (pad "1" smd rect (at 1 0{pad_angle}) (size 0.5 0.5) (layers "F.Cu"))\n'
            f'  (pad "2" smd rect (at -1.5 0.5{pad_angle}) (size 0.5 0.5) (layers "F.Cu")))\n'
            ')\n')


def _read(text):
    d = tempfile.TemporaryDirectory()
    _dirs.append(d)
    p = os.path.join(d.name, "b.kicad_pcb")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return read_board(p)


def _pads(fp):
    return [(pd["number"], pd["abs_x"], pd["abs_y"]) for pd in fp["pads"]]


class FootprintTransform(unittest.TestCase):
    def tearDown(self):
        while _dirs:
            _dirs.pop().cleanup()

    def test_transform_places_pads_like_at(self):
        k11 = _read(_board("(transform (translate 10 20) (rotate 90))")).footprints[0]
        at = _read(_board("(at 10 20 90)", version=20240108)).footprints[0]
        self.assertEqual(_pads(k11)[0], ("1", 10.0, 19.0))
        self.assertEqual(_pads(k11), _pads(at))
        self.assertEqual((k11["x"], k11["y"], k11["angle"]), (at["x"], at["y"], at["angle"]))

    def test_scale_two_doubles_offsets_and_records_a_diagnostic(self):
        st = _read(_board("(transform (translate 10 20) (rotate 90) (scale 2 2))"))
        fp = st.footprints[0]
        self.assertEqual(_pads(fp)[0], ("1", 10.0, 18.0))
        self.assertEqual((fp["pads"][0]["width"], fp["pads"][0]["height"]), (0.5, 0.5))
        self.assertEqual(st.diagnostics, [{
            "source": "pcb.reader.extract_footprints", "exception": "ValueError",
            "message": "U1: footprint scaled 2 x 2", "effect": SCALE_EFFECT}])

    def test_bad_scale_reads_as_one(self):
        # pcb_io_kicad_sexpr_parser.cpp parseFOOTPRINT_unchecked: a scale that is not a
        # positive finite number reads as 1
        for scale in ("0 0", "-1 -1", "nan nan"):
            with self.subTest(scale=scale):
                st = _read(_board(f"(transform (translate 10 20) (rotate 90) (scale {scale}))"))
                self.assertEqual(_pads(st.footprints[0])[0], ("1", 10.0, 19.0))
                self.assertEqual(st.diagnostics, [])

    def test_transform_courtyard_lands_on_the_footprint(self):
        k11 = _read(_board("(transform (translate 10 20) (rotate 90) (scale 1 1))")).footprints[0]
        at = _read(_board("(at 10 20 90)", version=20240108)).footprints[0]
        cy = k11["courtyard"]
        self.assertEqual((cy["min_x"], cy["min_y"], cy["max_x"], cy["max_y"]), (9.0, 18.0, 11.0, 22.0))
        self.assertEqual(k11["courtyard_poly"], at["courtyard_poly"])

    def test_at_footprint_unchanged(self):
        # values read from this board before footprint transforms were read
        st = _read(_board("(at 10 20 90)", version=20240108, pad_angle=" 90"))
        fp = st.footprints[0]
        self.assertEqual((fp["x"], fp["y"], fp["angle"]), (10.0, 20.0, 90.0))
        self.assertEqual([(pd["number"], pd["abs_x"], pd["abs_y"], pd["angle"]) for pd in fp["pads"]],
                         [("1", 10.0, 19.0, 90.0), ("2", 10.5, 21.5, 90.0)])
        self.assertEqual(fp["courtyard"], {"min_x": 9.0, "min_y": 18.0, "max_x": 11.0, "max_y": 22.0})
        self.assertEqual(fp["courtyard_poly"], [[[9.0, 22.0], [9.0, 18.0], [11.0, 18.0], [11.0, 22.0]]])
        self.assertEqual(st.diagnostics, [])

    def test_transform_rotation_keeps_pad_angle_as_written(self):
        # a pad's (at x y angle) angle is board-absolute in KiCad 11 files too
        fp = _read(_board("(transform (translate 10 20) (rotate 90) (scale 1 1))",
                          pad_angle=" 90")).footprints[0]
        self.assertEqual([(pd["number"], pd["abs_x"], pd["abs_y"], pd["angle"]) for pd in fp["pads"]],
                         [("1", 10.0, 19.0, 90.0), ("2", 10.5, 21.5, 90.0)])


if __name__ == "__main__":
    unittest.main()
