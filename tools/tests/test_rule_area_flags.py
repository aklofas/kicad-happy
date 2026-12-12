"""KiCad 10 schematic rule areas: a symbol whose body or pins touch an area takes the area's
dnp / in_bom no / on_board no / exclude_from_sim flags, in analyze_schematic and bom_manager.

Expected values follow KiCad 10 (SCH_RULE_AREA::RefreshContainedItemsAndDirectives collides
the area polygon with SCH_SYMBOL::GetBoundingBox; SCH_ITEM::ResolveDNP and its siblings OR
the area's flags over the symbol's own) and match kicad-cli 10.0.8's netlist on the same
layouts: body graphics grown by half their stroke, a visible pin's line plus the 15 mil end
marker around its connection point (none on a no_connect or free pin), touching counts.  A
symbol whose only overlap with an area is its field text stays fitted here (KiCad counts the
visible fields; their extents need KiCad's stroke font)."""
import io, json, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "bom" / "scripts"))

import bom_manager  # noqa: E402
from detector_helpers import is_fitted  # noqa: E402
from schematic.pipeline import analyze_schematic  # noqa: E402

ROOT_UUID = "00000000-0000-4000-8000-0a1f000000e0"
CHILD_UUID = "00000000-0000-4000-8000-0a1f000000e1"
SHEET_UUID = "00000000-0000-4000-8000-0a1f0000005e"
FP = "Resistor_SMD:R_0603_1608Metric"

# Device:R as KiCad 10 writes it: body 2.032 x 5.08 mm with a 0.254 mm stroke, pins to y +-3.81
LIB_R = '''(symbol "Device:R" (pin_numbers (hide yes)) (pin_names (offset 0)) (exclude_from_sim no)
  (in_bom yes) (on_board yes)
  (property "Reference" "R" (at 2.032 0 90)) (property "Value" "R" (at 0 0 90))
  (property "Footprint" "" (at -1.778 0 90) (hide yes)) (property "Datasheet" "" (at 0 0 0) (hide yes))
  (property "Description" "Resistor" (at 0 0 0) (hide yes))
  (symbol "R_0_1" (rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254) (type default))
   (fill (type none))))
  (symbol "R_1_1"
   (pin passive line (at 0 3.81 270) (length 1.27) (name "") (number "1"))
   (pin passive line (at 0 -3.81 90) (length 1.27) (name "") (number "2"))))'''

# A real part kept in KiCad's power library without the (power) flag (a buck module)
LIB_PWR_PART = '''(symbol "power:DD4012SA" (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "U" (at 0 6 0)) (property "Value" "DD4012SA" (at 0 -6 0))
  (property "Footprint" "" (at 0 0 0) (hide yes)) (property "Datasheet" "" (at 0 0 0) (hide yes))
  (symbol "DD4012SA_0_1" (rectangle (start -5.08 2.54) (end 5.08 -2.54) (stroke (width 0.254) (type default))
   (fill (type none))))
  (symbol "DD4012SA_1_1" (pin power_in line (at -7.62 0 0) (length 2.54) (name "VIN") (number "1"))
   (pin power_out line (at 7.62 0 180) (length 2.54) (name "VOUT") (number "2"))
   (pin power_in line (at 0 -5.08 90) (length 2.54) (name "GND") (number "3"))))'''


def _lib_one_pin(name, pin_type, hide=False, pin_at="0 3.81 270"):
    """A 2.54 mm square body with one pin, its tip 3.81 mm from the anchor: above it by default,
    left of it with ``pin_at="-3.81 0 0"``."""
    h = " (hide yes)" if hide else ""
    return (f'(symbol "Test:{name}" (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)'
            f' (property "Reference" "U" (at 0 0 0)) (property "Value" "{name}" (at 0 0 0))'
            f' (property "Footprint" "" (at 0 0 0) (hide yes)) (property "Datasheet" "" (at 0 0 0) (hide yes))'
            f' (symbol "{name}_0_1" (rectangle (start -1.27 -1.27) (end 1.27 1.27)'
            f' (stroke (width 0.254) (type default)) (fill (type none))))'
            f' (symbol "{name}_1_1" (pin {pin_type} line (at {pin_at}) (length 2.54){h}'
            f' (name "A") (number "1"))))')


class _Ids:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f"00000000-0000-4000-8000-0a1f{self.n:08d}"


def _field(name, text, x, y, hide=False):
    h = " (hide yes)" if hide else ""
    return f'(property "{name}" "{text}" (at {x:.4f} {y:.4f} 90){h} (effects (font (size 1.27 1.27))))'


def _part(uid, ref, x, y, *, path, lib_id="Device:R", angle=0, mirror="", desc="Resistor", ref_at=None,
          dnp="no", in_bom="yes", variant="", pins=("1", "2")):
    """A placed symbol; its Reference / Value text sits 12 mm away unless *ref_at* says where."""
    rx, ry = ref_at if ref_at else (x + 12, y + 12)
    mir = f" (mirror {mirror})" if mirror else ""
    var = f" (variant (name \"A\") {variant})" if variant else ""
    pin_list = " ".join(f'(pin "{p}" (uuid "{uid()}"))' for p in pins)
    return (f'(symbol (lib_id "{lib_id}") (at {x:.4f} {y:.4f} {angle}){mir} (unit 1) (body_style 1)'
            f' (exclude_from_sim no) (in_bom {in_bom}) (on_board yes) (in_pos_files yes) (dnp {dnp})'
            f' (uuid "{uid()}") {_field("Reference", ref, rx, ry)} {_field("Value", "1k", x + 14, y + 14)}'
            f' {_field("Footprint", FP, x, y, True)} {_field("Datasheet", "", x, y, True)}'
            f' {_field("Description", desc, x, y, True)} {pin_list}'
            f' (instances (project "ra" (path "{path}" (reference "{ref}") (unit 1){var}))))')


def _area(uid, pts, **flags):
    f = {"exclude_from_sim": "no", "in_bom": "yes", "on_board": "yes", "dnp": "no"}
    f.update(flags)
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'(rule_area (exclude_from_sim {f["exclude_from_sim"]}) (in_bom {f["in_bom"]})'
            f' (on_board {f["on_board"]}) (dnp {f["dnp"]})'
            f' (polyline (pts {xy}) (stroke (width 0) (type dash)) (fill (type none)) (uuid "{uid()}")))')


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _doc(uuid, items, libs=(LIB_R,), root=True):
    tail = '\n(sheet_instances (path "/" (page "1")))' if root else ""
    return (f'(kicad_sch (version 20260306) (generator "eeschema") (generator_version "10.0")'
            f' (uuid "{uuid}") (paper "A1")\n(lib_symbols {" ".join(libs)})\n' + "\n".join(items) + f"{tail})\n")


def _quiet(fn, *args, **kwargs):
    with redirect_stderr(io.StringIO()):
        return fn(*args, **kwargs)


class _Sheet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kh-rulearea-")
        self.uid = _Ids()
        self.rp = "/" + ROOT_UUID

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, items, libs=(LIB_R,), files=None):
        path = os.path.join(self.tmp, "ra.kicad_sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(_doc(ROOT_UUID, items, libs))
        for name, text in (files or {}).items():
            with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        return path

    def comps(self, path, variant=None):
        result = _quiet(analyze_schematic, path, variant=variant)
        return {c["reference"]: c for c in result["components"]}, result

    def bom(self, path, variant=None):
        report = _quiet(bom_manager.analyze, Path(path), recursive=True, variant=variant)
        return {ref: e for e in report["bom"] for ref in e["references"]}

    def dnp_area(self):
        return _area(self.uid, _rect(50, 50, 100, 100), dnp="yes")


class RuleAreaFlagsTest(_Sheet):
    def test_resistor_inside_a_dnp_area_is_unfitted(self):
        path = self.write([self.dnp_area(), _part(self.uid, "R1", 75, 75, path=self.rp, desc="fit=${DNP}")])
        comps, _ = self.comps(path)
        self.assertTrue(comps["R1"]["dnp"])
        self.assertFalse(is_fitted(comps["R1"]))
        self.assertEqual(comps["R1"]["description"], "fit=DNP")
        self.assertTrue(self.bom(path)["R1"]["dnp"])

    def test_resistor_8mm_outside_is_unchanged(self):
        path = self.write([self.dnp_area(), _part(self.uid, "R8", 75, 112, path=self.rp, desc="fit=${DNP}")])
        comps, _ = self.comps(path)
        r8 = comps["R8"]
        self.assertEqual((r8["dnp"], r8["in_bom"], r8["on_board"]), (False, True, True))
        self.assertTrue(is_fitted(r8))
        self.assertEqual(r8["description"], "fit=")
        self.assertFalse(self.bom(path)["R8"]["dnp"])

    def test_body_edge_on_the_area_edge_counts(self):
        # Device:R body half width 1.016 + half its 0.254 stroke = 1.143 mm
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R1", 100 + 1.143, 60, path=self.rp),
                           _part(self.uid, "R2", 100.01 + 1.143, 80, path=self.rp)])
        comps, _ = self.comps(path)
        self.assertTrue(comps["R1"]["dnp"])
        self.assertFalse(comps["R2"]["dnp"])

    def test_pin_tip_inside_the_end_circle_counts(self):
        # pin 1 tip sits 3.81 mm above the anchor; the end marker reaches 0.381 mm around it
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R1", 60, 100.30 + 3.81, path=self.rp),
                           _part(self.uid, "R2", 80, 100.50 + 3.81, path=self.rp)])
        comps, _ = self.comps(path)
        self.assertTrue(comps["R1"]["dnp"])
        self.assertFalse(comps["R2"]["dnp"])

    def test_no_connect_and_free_pins_have_no_end_circle(self):
        # SCH_PIN::IsDangling is false for these pin types, so KiCad draws no end marker
        libs = (LIB_R, _lib_one_pin("PAS", "passive"), _lib_one_pin("NC", "no_connect"),
                _lib_one_pin("FREE", "free"), _lib_one_pin("HID", "passive", hide=True))
        items = [self.dnp_area()]
        for i, name in enumerate(("PAS", "NC", "FREE")):
            items.append(_part(self.uid, f"U{i + 1}", 55 + 8 * i, 100.30 + 3.81, path=self.rp,
                               lib_id=f"Test:{name}", pins=("1",)))
        # a hidden pin is not in the box: its tip 0.5 mm inside the area, the body outside
        items.append(_part(self.uid, "U4", 90, 99.5 + 3.81, path=self.rp, lib_id="Test:HID", pins=("1",)))
        comps, _ = self.comps(self.write(items, libs))
        self.assertEqual({r: comps[r]["dnp"] for r in ("U1", "U2", "U3", "U4")},
                         {"U1": True, "U2": False, "U3": False, "U4": False})

    def test_area_inside_the_body_counts(self):
        path = self.write([_area(self.uid, _rect(74.8, 74.8, 75.2, 75.2), dnp="yes"),
                           _part(self.uid, "R1", 75, 75, path=self.rp)])
        comps, _ = self.comps(path)
        self.assertTrue(comps["R1"]["dnp"])

    def test_in_bom_no_area_leaves_the_bom(self):
        path = self.write([_area(self.uid, _rect(150, 50, 200, 100), in_bom="no"),
                           _part(self.uid, "R11", 175, 75, path=self.rp),
                           _part(self.uid, "R12", 175, 120, path=self.rp)])
        comps, result = self.comps(path)
        self.assertFalse(comps["R11"]["in_bom"])
        self.assertTrue(comps["R12"]["in_bom"])
        refs = {r for line in result["bom"] for r in line["references"]}
        self.assertNotIn("R11", refs)
        self.assertIn("R12", refs)
        bom = self.bom(path)
        self.assertNotIn("R11", bom)
        self.assertIn("R12", bom)

    def test_power_library_part_in_an_in_bom_no_area_stays_a_part(self):
        # leaving the BOM changes a flag, not what the part is: KiCad keeps U1 a part, no net takes its Value
        path = self.write([_area(self.uid, _rect(50, 50, 100, 100), in_bom="no"),
                           _part(self.uid, "U1", 75, 75, path=self.rp, lib_id="power:DD4012SA", desc="buck",
                                 pins=("1", "2", "3"))],
                          libs=(LIB_R, LIB_PWR_PART))
        comps, result = self.comps(path)
        self.assertEqual(comps["U1"]["type"], "ic")
        self.assertFalse(comps["U1"]["in_bom"])
        self.assertEqual(result["power_symbols"], [])
        self.assertNotIn("1k", result["nets"])
        self.assertNotIn("U1", self.bom(path))

    def test_board_and_sim_areas_set_their_flags(self):
        path = self.write([_area(self.uid, _rect(250, 50, 300, 100), on_board="no"),
                           _area(self.uid, _rect(350, 50, 400, 100), exclude_from_sim="yes"),
                           _part(self.uid, "R21", 275, 75, path=self.rp, desc="board=${EXCLUDE_FROM_BOARD}"),
                           _part(self.uid, "R31", 375, 75, path=self.rp, desc="sim=${EXCLUDE_FROM_SIM}")])
        comps, _ = self.comps(path)
        self.assertFalse(comps["R21"]["on_board"])
        self.assertFalse(is_fitted(comps["R21"]))
        self.assertEqual(comps["R21"]["description"], "board=Excluded from board")
        self.assertEqual(comps["R31"]["description"], "sim=Excluded from simulation")
        self.assertTrue(is_fitted(comps["R31"]))

    def test_sheet_symbol_in_a_dnp_area_leaves_its_children_fitted(self):
        sheet = (f'(sheet (at 360 260) (size 30 30) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)'
                 f' (uuid "{SHEET_UUID}") (property "Sheetname" "child" (at 360 259 0))'
                 f' (property "Sheetfile" "child.kicad_sch" (at 360 291 0))'
                 f' (instances (project "ra" (path "{self.rp}" (page "2")))))')
        child = _doc(CHILD_UUID, [_part(self.uid, "R81", 100, 100, path=f"{self.rp}/{SHEET_UUID}")],
                     root=False)
        path = self.write([_area(self.uid, _rect(340, 240, 420, 320), dnp="yes"), sheet,
                           _part(self.uid, "R82", 400, 310, path=self.rp)],
                          files={"child.kicad_sch": child})
        comps, _ = self.comps(path)
        self.assertFalse(comps["R81"]["dnp"])
        self.assertTrue(comps["R82"]["dnp"])
        bom = self.bom(path)
        self.assertFalse(bom["R81"]["dnp"])
        self.assertTrue(bom["R82"]["dnp"])

    def test_triangle_whose_box_covers_the_part_but_not_its_polygon(self):
        path = self.write([_area(self.uid, [(50, 150), (100, 150), (50, 200)], dnp="yes"),
                           _part(self.uid, "R61", 92, 192, path=self.rp),
                           _part(self.uid, "R62", 60, 160, path=self.rp)])
        comps, _ = self.comps(path)
        self.assertFalse(comps["R61"]["dnp"])
        self.assertTrue(comps["R62"]["dnp"])

    def test_area_at_the_default_flags_changes_nothing(self):
        part = _part(self.uid, "R51", 175, 275, path=self.rp, desc="fit=${DNP}")
        path = self.write([_area(self.uid, _rect(150, 250, 200, 300)), part])
        comps, _ = self.comps(path)
        r51 = comps["R51"]
        self.assertEqual((r51["dnp"], r51["in_bom"], r51["on_board"], r51["description"]),
                         (False, True, True, "fit="))
        self.assertFalse(self.bom(path)["R51"]["dnp"])

    def test_field_only_overlap_stays_fitted(self):
        # the body is 4.86 mm right of the area; only the Reference text crosses its edge
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R3", 106, 75, path=self.rp, ref_at=(99.5, 75))])
        comps, _ = self.comps(path)
        self.assertFalse(comps["R3"]["dnp"])
        self.assertFalse(self.bom(path)["R3"]["dnp"])

    def test_variant_that_clears_dnp_keeps_the_area_dnp(self):
        pro = json.dumps({"meta": {"filename": "ra.kicad_pro", "version": 3},
                          "schematic": {"variants": [{"name": "A", "description": "a"}]}})
        path = self.write([self.dnp_area(), _area(self.uid, _rect(150, 50, 200, 100), in_bom="no"),
                           _part(self.uid, "R1", 75, 75, path=self.rp, dnp="yes", variant="(dnp no)"),
                           _part(self.uid, "R2", 75, 130, path=self.rp, dnp="yes", variant="(dnp no)"),
                           _part(self.uid, "R11", 175, 75, path=self.rp, in_bom="no", variant="(in_bom yes)"),
                           _part(self.uid, "R12", 175, 130, path=self.rp, in_bom="no", variant="(in_bom yes)")],
                          files={"ra.kicad_pro": pro})
        comps, _ = self.comps(path, variant="A")
        self.assertTrue(comps["R1"]["dnp"])
        self.assertFalse(comps["R2"]["dnp"])
        self.assertFalse(comps["R11"]["in_bom"])
        self.assertTrue(comps["R12"]["in_bom"])
        bom = self.bom(path, variant="A")
        self.assertTrue(bom["R1"]["dnp"])
        self.assertFalse(bom["R2"]["dnp"])
        self.assertNotIn("R11", bom)
        self.assertIn("R12", bom)

    def test_rotated_and_mirrored_symbol_touches_by_its_placed_box(self):
        # One-pin symbols, so the mirror decides which side of the body the pin is on. At 90 deg
        # mirror x the pin left of the anchor points up onto the area's bottom edge; at 270 deg
        # mirror y the pin above the anchor points left onto its right edge. Unmirrored, both
        # pins point away from the area.
        libs = (LIB_R, _lib_one_pin("PL", "passive", pin_at="-3.81 0 0"), _lib_one_pin("PU", "passive"))
        items = [self.dnp_area()]
        for ref, gap, x in (("U1", 0.30, 60), ("U2", 0.50, 70)):
            items.append(_part(self.uid, ref, x, 100 + gap + 3.81, path=self.rp, lib_id="Test:PL",
                               angle=90, mirror="x", pins=("1",)))
        for ref, gap, y in (("U3", 0.30, 60), ("U4", 0.50, 70)):
            items.append(_part(self.uid, ref, 100 + gap + 3.81, y, path=self.rp, lib_id="Test:PU",
                               angle=270, mirror="y", pins=("1",)))
        path = self.write(items, libs)
        comps, _ = self.comps(path)
        self.assertEqual({r: comps[r]["dnp"] for r in ("U1", "U2", "U3", "U4")},
                         {"U1": True, "U2": False, "U3": True, "U4": False})
        bom = self.bom(path)
        self.assertEqual({r: bom[r]["dnp"] for r in ("U1", "U2", "U3", "U4")},
                         {"U1": True, "U2": False, "U3": True, "U4": False})


class PlacedBoxTest(unittest.TestCase):
    def test_placed_box_matches_the_pin_transform_in_every_orientation(self):
        from kicad_core.rule_areas import placed_box
        from schematic.reader import compute_pin_positions
        lib = {"T": {"pins": [{"number": "1", "name": "", "type": "passive", "offset": [5.08, 2.54],
                               "hidden": False}], "unit_pins": None}}
        for angle in (0, 90, 180, 270):
            for mx, my in ((False, False), (True, False), (False, True), (True, True)):
                comp = {"lib_id": "T", "x": 20.0, "y": 30.0, "angle": angle, "mirror_x": mx, "mirror_y": my}
                pin = compute_pin_positions(comp, lib)[0]
                box = placed_box((5.08, 2.54, 5.08, 2.54), 20.0, 30.0, angle, mx, my)
                with self.subTest(angle=angle, mirror_x=mx, mirror_y=my):
                    self.assertAlmostEqual(box[0], pin["x"], places=6)
                    self.assertAlmostEqual(box[2], pin["x"], places=6)
                    self.assertAlmostEqual(box[1], pin["y"], places=6)
                    self.assertAlmostEqual(box[3], pin["y"], places=6)


if __name__ == "__main__":
    unittest.main()
