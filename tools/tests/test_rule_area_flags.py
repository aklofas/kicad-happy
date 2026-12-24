"""KiCad 10 schematic rule areas: a symbol whose body, pins or visible field text touch an area
takes the area's dnp / in_bom no / on_board no / exclude_from_sim flags, in analyze_schematic
and bom_manager.

Expected values follow KiCad 10 (SCH_RULE_AREA::RefreshContainedItemsAndDirectives collides
the area polygon with SCH_SYMBOL::GetBoundingBox; SCH_ITEM::ResolveDNP and its siblings OR
the area's flags over the symbol's own) and match kicad-cli 10.0.8's netlist on the same
layouts: body graphics grown by half their stroke, a visible pin's line plus the 15 mil end
marker around its connection point (none on a no_connect or free pin), touching counts.  A
visible field of plain ASCII text in KiCad's stroke font counts by KiCad's text box
(SCH_FIELD::GetBoundingBox); any other visible field counts by its anchor point, so a symbol
that only such a text reaches stays fitted here (KiCad marks it).

In a file newer than KiCad 10 writes, the flags of an area that a sheet symbol touches reach the
sheet's symbols and a design variant can set an area's flags (kicad-cli 11.0.0-rc1 netlists)."""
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


def _field(name, text, x, y, hide=False, font=""):
    h = " (hide yes)" if hide else ""
    return f'(property "{name}" "{text}" (at {x:.4f} {y:.4f} 90){h} (effects (font{font} (size 1.27 1.27))))'


def _part(uid, ref, x, y, *, path, lib_id="Device:R", angle=0, mirror="", desc="Resistor", ref_at=None,
          dnp="no", in_bom="yes", variant="", pins=("1", "2"), value="1k", value_at=None, value_hide=False,
          value_font=""):
    """A placed symbol; its Reference / Value text sits 12 mm away unless *ref_at* / *value_at*
    say where."""
    rx, ry = ref_at if ref_at else (x + 12, y + 12)
    vx, vy = value_at if value_at else (x + 14, y + 14)
    mir = f" (mirror {mirror})" if mirror else ""
    var = f" (variant (name \"A\") {variant})" if variant else ""
    pin_list = " ".join(f'(pin "{p}" (uuid "{uid()}"))' for p in pins)
    return (f'(symbol (lib_id "{lib_id}") (at {x:.4f} {y:.4f} {angle}){mir} (unit 1) (body_style 1)'
            f' (exclude_from_sim no) (in_bom {in_bom}) (on_board yes) (in_pos_files yes) (dnp {dnp})'
            f' (uuid "{uid()}") {_field("Reference", ref, rx, ry)}'
            f' {_field("Value", value, vx, vy, value_hide, value_font)}'
            f' {_field("Footprint", FP, x, y, True)} {_field("Datasheet", "", x, y, True)}'
            f' {_field("Description", desc, x, y, True)} {pin_list}'
            f' (instances (project "ra" (path "{path}" (reference "{ref}") (unit 1){var}))))')


def _area(uid, pts, instances="", **flags):
    f = {"exclude_from_sim": "no", "in_bom": "yes", "on_board": "yes", "dnp": "no"}
    f.update(flags)
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return (f'(rule_area (exclude_from_sim {f["exclude_from_sim"]}) (in_bom {f["in_bom"]})'
            f' (on_board {f["on_board"]}) (dnp {f["dnp"]}){instances}'
            f' (polyline (pts {xy}) (stroke (width 0) (type dash)) (fill (type none)) (uuid "{uid()}")))')


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


# The format KiCad 10 writes, and one KiCad 11 writes
KICAD_10, KICAD_11 = 20260306, 20261130


def _doc(uuid, items, libs=(LIB_R,), root=True, version=KICAD_10):
    tail = '\n(sheet_instances (path "/" (page "1")))' if root else ""
    return (f'(kicad_sch (version {version}) (generator "eeschema") (generator_version "10.0")'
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

    def write(self, items, libs=(LIB_R,), files=None, version=KICAD_10):
        path = os.path.join(self.tmp, "ra.kicad_sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(_doc(ROOT_UUID, items, libs, version=version))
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

    def dnp(self, path, variant=None):
        """Reference -> dnp, which bom_manager reports the same for every part in the BOM."""
        comps, _ = self.comps(path, variant)
        self.assertEqual({ref: e["dnp"] for ref, e in self.bom(path, variant).items()},
                         {ref: c["dnp"] for ref, c in comps.items() if c["in_bom"]})
        return {ref: c["dnp"] for ref, c in comps.items()}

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

    def sheet_in_an_area(self, version, **flags):
        """R81 on a sub-sheet whose sheet symbol lies in an area with *flags*; R82 beside it in
        the same area."""
        sheet = (f'(sheet (at 360 260) (size 30 30) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)'
                 f' (uuid "{SHEET_UUID}") (property "Sheetname" "child" (at 360 259 0))'
                 f' (property "Sheetfile" "child.kicad_sch" (at 360 291 0))'
                 f' (instances (project "ra" (path "{self.rp}" (page "2")))))')
        child = _doc(CHILD_UUID, [_part(self.uid, "R81", 100, 100, path=f"{self.rp}/{SHEET_UUID}")],
                     root=False, version=version)
        return self.write([_area(self.uid, _rect(340, 240, 420, 320), **flags), sheet,
                           _part(self.uid, "R82", 400, 310, path=self.rp)],
                          files={"child.kicad_sch": child}, version=version)

    def test_sheet_symbol_in_a_dnp_area_leaves_its_children_fitted(self):
        path = self.sheet_in_an_area(KICAD_10, dnp="yes")
        comps, _ = self.comps(path)
        self.assertFalse(comps["R81"]["dnp"])
        self.assertTrue(comps["R82"]["dnp"])
        bom = self.bom(path)
        self.assertFalse(bom["R81"]["dnp"])
        self.assertTrue(bom["R82"]["dnp"])

    def test_kicad_11_sheet_symbol_in_an_area_passes_the_flags_to_its_children(self):
        # kicad-cli 11.0.0-rc1: the netlist marks R81 dnp / exclude_from_bom and leaves it out
        # when the area is on_board no
        for flag, value, key, want in (("dnp", "yes", "dnp", True), ("in_bom", "no", "in_bom", False),
                                       ("on_board", "no", "on_board", False)):
            with self.subTest(flag=flag):
                path = self.sheet_in_an_area(KICAD_11, **{flag: value})
                comps, _ = self.comps(path)
                self.assertEqual((comps["R81"][key], comps["R82"][key]), (want, want))
                self.assertEqual(self.dnp(path), dict.fromkeys(("R81", "R82"), flag == "dnp"))
                self.assertEqual(set(self.bom(path)), set() if flag == "in_bom" else {"R81", "R82"})

    def test_kicad_10_file_keeps_the_sheets_children_out_of_every_area_flag(self):
        # kicad-cli 10.0.8 on the same sheets in the format KiCad 10 writes
        for flag, value, key, want in (("dnp", "yes", "dnp", False), ("in_bom", "no", "in_bom", True),
                                       ("on_board", "no", "on_board", True)):
            with self.subTest(flag=flag):
                comps, _ = self.comps(self.sheet_in_an_area(KICAD_10, **{flag: value}))
                self.assertEqual((comps["R81"][key], comps["R82"][key]), (want, not want))

    def area_with_a_variant(self, version):
        """R51 in an area at the default flags that variant A makes dnp and in_bom no."""
        pro = json.dumps({"meta": {"filename": "ra.kicad_pro", "version": 3},
                          "schematic": {"variants": [{"name": "A", "description": "a"}]}})
        instances = (f' (instances (project "ra" (path "{self.rp}"'
                     f' (variant (name "A") (dnp yes) (in_bom no)))))')
        return self.write([_area(self.uid, _rect(150, 250, 200, 300), instances=instances),
                           _part(self.uid, "R51", 175, 275, path=self.rp),
                           _part(self.uid, "R52", 175, 320, path=self.rp)],
                          files={"ra.kicad_pro": pro}, version=version)

    def test_kicad_11_variant_sets_an_areas_flags(self):
        # kicad-cli 11.0.0-rc1 --variant: R51 is dnp and out of the BOM; without it nothing moves
        path = self.area_with_a_variant(KICAD_11)
        comps, _ = self.comps(path, variant="A")
        self.assertEqual((comps["R51"]["dnp"], comps["R51"]["in_bom"]), (True, False))
        self.assertEqual((comps["R52"]["dnp"], comps["R52"]["in_bom"]), (False, True))
        self.assertEqual(set(self.bom(path, variant="A")), {"R52"})
        comps, _ = self.comps(path)
        self.assertEqual((comps["R51"]["dnp"], comps["R51"]["in_bom"]), (False, True))
        self.assertEqual(self.dnp(path), {"R51": False, "R52": False})

    def test_file_in_the_older_format_takes_no_variant_on_an_area(self):
        # KiCad 10 does not load an area with instances: this pins the format test alone
        path = self.area_with_a_variant(KICAD_10)
        comps, _ = self.comps(path, variant="A")
        self.assertEqual((comps["R51"]["dnp"], comps["R51"]["in_bom"]), (False, True))
        self.assertFalse(self.bom(path, variant="A")["R51"]["dnp"])

    def test_triangle_whose_box_covers_the_part_but_not_its_polygon(self):
        path = self.write([_area(self.uid, [(50, 150), (100, 150), (50, 200)], dnp="yes"),
                           _part(self.uid, "R61", 92, 192, path=self.rp),
                           _part(self.uid, "R62", 60, 160, path=self.rp)])
        comps, _ = self.comps(path)
        self.assertFalse(comps["R61"]["dnp"])
        self.assertTrue(comps["R62"]["dnp"])

    def test_area_kicad_cuts_no_triangle_from_marks_nothing(self):
        # Each area crosses its part's body, the first one also its Reference text.  KiCad
        # 10.0.8, 10.0.9 and 11.0.0-rc1 leave R71-R75 alone and mark R76-R78
        rows = [("R71", [(60, 55), (90, 55), (75, 55)], False),                    # three points on a line
                ("R72", [(60, 65), (90, 65), (90, 65), (60, 65)], False),          # no height
                ("R73", _rect(60, 75, 90, 75.0031), False),
                ("R74", [(60, 85), (90, 85), (90, 85.0002)], False),               # sliver, short third side
                ("R75", [(62, 87), (88, 113), (75, 100)], False),                  # a sloped line
                ("R76", _rect(60, 115, 90, 115.0051), True),
                ("R77", [(60, 125), (90, 125), (75, 125.0001)], True),             # sliver, three long sides
                ("R78", [(60, 135), (70, 135), (80, 135), (90, 135),
                         (90, 135.0001), (80, 135.0001), (70, 135.0001), (60, 135.0001)], True)]
        items = [_area(self.uid, pts, dnp="yes") for _ref, pts, _want in rows]
        items += [_part(self.uid, ref, 75, 100 if ref == "R75" else pts[0][1], path=self.rp,
                        ref_at=(75, 55) if ref == "R71" else (200, pts[0][1]), value_at=(210, pts[0][1]))
                  for ref, pts, _want in rows]
        self.assertEqual(self.dnp(self.write(items)), {ref: want for ref, _pts, want in rows})

    def test_area_at_the_default_flags_changes_nothing(self):
        part = _part(self.uid, "R51", 175, 275, path=self.rp, desc="fit=${DNP}")
        path = self.write([_area(self.uid, _rect(150, 250, 200, 300)), part])
        comps, _ = self.comps(path)
        r51 = comps["R51"]
        self.assertEqual((r51["dnp"], r51["in_bom"], r51["on_board"], r51["description"]),
                         (False, True, True, "fit="))
        self.assertFalse(self.bom(path)["R51"]["dnp"])

    def test_field_only_overlap_marks_the_symbol(self):
        # the body is 4.86 mm right of the area; only the Reference text crosses its edge
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R3", 106, 75, path=self.rp, ref_at=(99.5, 75))])
        self.assertEqual(self.dnp(path), {"R3": True})

    def test_field_text_that_reaches_the_area_from_an_anchor_outside_it(self):
        # Vertical 1.27 mm text is 2.04 mm wide across: anchored 0.3 mm right of the area it
        # reaches in.  R4's Value is plain ASCII and is laid out; R5's has a character outside
        # ASCII, R6's an outline font, so each counts by its anchor (KiCad marks all three);
        # R7's is hidden and R8's text ends 1 mm short of the area.
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R4", 106, 55, path=self.rp, value_at=(100.3, 55)),
                           _part(self.uid, "R5", 106, 65, path=self.rp, value_at=(100.3, 65), value="1k\u03a9"),
                           _part(self.uid, "R6", 106, 75, path=self.rp, value_at=(100.3, 75),
                                 value_font=' (face "Arial")'),
                           _part(self.uid, "R7", 106, 85, path=self.rp, value_at=(99, 85), value_hide=True),
                           _part(self.uid, "R8", 106, 95, path=self.rp, value_at=(102.1, 95))])
        comps, _ = self.comps(path)
        self.assertEqual({r: comps[r]["dnp"] for r in ("R4", "R5", "R6", "R7", "R8")},
                         {"R4": True, "R5": False, "R6": False, "R7": False, "R8": False})

    def test_field_that_is_not_laid_out_counts_by_its_anchor(self):
        path = self.write([self.dnp_area(),
                           _part(self.uid, "R5", 106, 65, path=self.rp, value_at=(99.9, 65), value="1k\u03a9"),
                           _part(self.uid, "R6", 106, 75, path=self.rp, value_at=(99.9, 75),
                                 value_font=' (face "Arial")')])
        comps, _ = self.comps(path)
        self.assertEqual((comps["R5"]["dnp"], comps["R6"]["dnp"]), (True, True))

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


# A Value text per row with one edge of its box 0.03 mm inside or outside the edge at 100 mm of
# the area (50..100, 50..100), the body far outside it: (text, height, width, thickness, justify,
# text angle, symbol angle, mirror, text x, text y, symbol x, symbol y, dnp in the netlists of
# kicad-cli 10.0.8, 10.0.9 and 11.0.0-rc1)
FIELD_SWEEP = [
    ("1k", 1.27, 1.27, 0, "right", 0, 0, "", 102.43, 52, 130, 52, True),
    ("1k", 1.27, 1.27, 0, "right", 0, 0, "", 102.49, 54.5, 130, 54.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "", 105.998, 57, 130, 57, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "", 106.058, 59.5, 130, 59.5, False),
    ("10uF/25V X7R", 1.27, 1.27, 0, "right", 0, 0, "", 114.3437, 62, 130, 62, True),
    ("10uF/25V X7R", 1.27, 1.27, 0, "right", 0, 0, "", 114.4037, 64.5, 130, 64.5, False),
    ("Hello, World! (1%)", 1.27, 1.27, 0, "right", 0, 0, "", 117.7908, 67, 130, 67, True),
    ("Hello, World! (1%)", 1.27, 1.27, 0, "right", 0, 0, "", 117.8508, 69.5, 130, 69.5, False),
    ("il.il.il", 1.27, 1.27, 0, "right", 0, 0, "", 105.212, 72, 130, 72, True),
    ("il.il.il", 1.27, 1.27, 0, "right", 0, 0, "", 105.272, 74.5, 130, 74.5, False),
    ("a b  c", 1.27, 1.27, 0, "right", 0, 0, "", 106.4818, 77, 130, 77, True),
    ("a b  c", 1.27, 1.27, 0, "right", 0, 0, "", 106.5418, 79.5, 130, 79.5, False),
    ("WWWW", 2, 1.5, 0.3, "right", 0, 0, "", 107.4272, 82, 130, 82, True),
    ("WWWW", 2, 1.5, 0.3, "right", 0, 0, "", 107.4872, 84.5, 130, 84.5, False),
    ("10uF/25V X7R", 2, 1.5, 0.3, "right", 0, 0, "", 117.2844, 87, 130, 87, True),
    ("10uF/25V X7R", 2, 1.5, 0.3, "right", 0, 0, "", 117.3444, 89.5, 130, 89.5, False),
    ("1k", 1.27, 1.27, 0, "left", 90, 0, "", 92, 102.43, 92, 130, True),
    ("1k", 1.27, 1.27, 0, "left", 90, 0, "", 94.5, 102.49, 94.5, 130, False),
    ("WWWW", 1.27, 1.27, 0, "left", 90, 0, "", 52, 105.998, 52, 142, True),
    ("WWWW", 1.27, 1.27, 0, "left", 90, 0, "", 54.5, 106.058, 54.5, 142, False),
    ("Hello, World! (1%)", 1.27, 1.27, 0, "left", 90, 0, "", 57, 117.7908, 57, 142, True),
    ("Hello, World! (1%)", 1.27, 1.27, 0, "left", 90, 0, "", 59.5, 117.8508, 59.5, 142, False),
    ("Wg", 1.27, 1.27, 0, "", 0, 0, "", 62, 100.9916, 62, 142, True),
    ("Wg", 1.27, 1.27, 0, "", 0, 0, "", 64.5, 101.0516, 64.5, 142, False),
    ("Wg", 1.27, 1.27, 0, "top", 0, 0, "", 67, 100.2669, 67, 142, True),
    ("Wg", 1.27, 1.27, 0, "top", 0, 0, "", 69.5, 100.3269, 69.5, 142, False),
    ("Wg", 1.27, 1.27, 0, "bottom", 0, 0, "", 72, 101.7164, 72, 142, True),
    ("Wg", 1.27, 1.27, 0, "bottom", 0, 0, "", 74.5, 101.7764, 74.5, 142, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 90, "", 100.9916, 77, 142, 77, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 90, "", 101.0516, 79.5, 142, 79.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 90, "", 100.9916, 82, 142, 82, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 90, "", 101.0516, 84.5, 142, 84.5, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 180, "", 105.998, 87, 142, 87, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 180, "", 106.058, 89.5, 142, 89.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 180, "", 99.97, 92, 142, 92, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 180, "", 100.03, 94.5, 142, 94.5, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 270, "", 100.9917, 52, 154, 52, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 270, "", 101.0517, 54.5, 154, 54.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 270, "", 100.9917, 57, 154, 57, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 270, "", 101.0517, 59.5, 154, 59.5, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 0, "x", 99.97, 62, 154, 62, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 0, "x", 100.03, 64.5, 154, 64.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "x", 105.998, 67, 154, 67, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "x", 106.058, 69.5, 154, 69.5, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 0, "y", 105.998, 72, 154, 72, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 0, "y", 106.058, 74.5, 154, 74.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "y", 99.97, 77, 154, 77, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 0, "y", 100.03, 79.5, 154, 79.5, False),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 90, "x", 100.9916, 82, 154, 82, True),
    ("WWWW", 1.27, 1.27, 0, "left", 0, 90, "x", 101.0516, 84.5, 154, 84.5, False),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 90, "x", 100.9916, 87, 154, 87, True),
    ("WWWW", 1.27, 1.27, 0, "right", 0, 90, "x", 101.0516, 89.5, 154, 89.5, False),
]


def _swept(uid, ref, row, path):
    text, height, width, thickness, justify, text_angle, angle, mirror, fx, fy, x, y, _dnp = row
    thick = f" (thickness {thickness})" if thickness else ""
    just = f" (justify {justify})" if justify else ""
    mir = f" (mirror {mirror})" if mirror else ""
    return (f'(symbol (lib_id "Device:R") (at {x} {y} {angle}){mir} (unit 1) (body_style 1)'
            f' (exclude_from_sim no) (in_bom yes) (on_board yes) (in_pos_files yes) (dnp no) (uuid "{uid()}")'
            f' (property "Reference" "{ref}" (at {x} {y} 0) (hide yes) (effects (font (size 1.27 1.27))))'
            f' (property "Value" "{text}" (at {fx} {fy} {text_angle})'
            f' (effects (font (size {height} {width}){thick}){just}))'
            f' {_field("Footprint", FP, x, y, True)} {_field("Datasheet", "", x, y, True)}'
            f' (pin "1" (uuid "{uid()}")) (pin "2" (uuid "{uid()}"))'
            f' (instances (project "ra" (path "{path}" (reference "{ref}") (unit 1)))))')


class FieldTextSweepTest(_Sheet):
    def test_text_box_edge_matches_kicad_within_30_um(self):
        items = [self.dnp_area()]
        items += [_swept(self.uid, f"T{n}", row, self.rp) for n, row in enumerate(FIELD_SWEEP, 1)]
        self.assertEqual(self.dnp(self.write(items)), {f"T{n}": row[-1] for n, row in enumerate(FIELD_SWEEP, 1)})


# Two units, each a 2 mm square with one pin
LIB_DUAL = '''(symbol "Test:DUAL" (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "U" (at 0 2 0)) (property "Value" "DUAL" (at 0 -2 0))
  (property "Footprint" "" (at 0 0 0) (hide yes)) (property "Datasheet" "" (at 0 0 0) (hide yes))
  (symbol "DUAL_1_1" (rectangle (start -1 -1) (end 1 1) (stroke (width 0.254) (type default)) (fill (type none)))
   (pin passive line (at 0 3.81 270) (length 2.54) (name "A") (number "1")))
  (symbol "DUAL_2_1" (rectangle (start -1 -1) (end 1 1) (stroke (width 0.254) (type default)) (fill (type none)))
   (pin passive line (at 0 3.81 270) (length 2.54) (name "B") (number "2"))))'''


def _lib_box(name, left):
    """A body from x = *left* to 1 mm, 2 mm high, with one pin to the right."""
    return (f'(symbol "Test:{name}" (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)'
            f' (property "Reference" "B" (at 0 2 0)) (property "Value" "{name}" (at 0 -2 0))'
            f' (property "Footprint" "" (at 0 0 0) (hide yes)) (property "Datasheet" "" (at 0 0 0) (hide yes))'
            f' (symbol "{name}_1_1" (rectangle (start {left} -1) (end 1 1) (stroke (width 0.254) (type default))'
            f' (fill (type none))) (pin passive line (at 3.54 0 180) (length 2.54) (name "A") (number "1"))))')


BOXES = (_lib_box("BOXS", -1), _lib_box("BOXM", -10), _lib_box("BOXL", -20))
# A project that declares design variant A
PRO_A = json.dumps({"meta": {"filename": "ra.kicad_pro", "version": 3},
                    "schematic": {"variants": [{"name": "A", "description": "a"}]}})


def _shown(uid, refs, y, text_x, *, paths, field="Reference", stored=None, lib_id="Device:R", x=190, variant=""):
    """A symbol far right of the area whose one visible field, *field*, is right-justified
    horizontal text ending at *text_x*.  *refs* are its references on *paths*; the Reference
    field holds *stored* (the first reference when None) and a Value field under test holds
    *stored* too."""
    stored = refs[0] if stored is None else stored
    hidden = '(hide yes) (effects (font (size 1.27 1.27)))'
    tested = f'(property "{field}" "{stored}" (at {text_x} {y} 0) (effects (font (size 1.27 1.27)) (justify right)))'
    others = "".join(f' (property "{name}" "{refs[0] if name == "Reference" else "V"}" (at {x} {y} 0) {hidden})'
                     for name in ("Reference", "Value") if name != field)
    insts = " ".join(f'(path "{p}" (reference "{r}") (unit 1){variant})' for p, r in zip(paths, refs))
    return (f'(symbol (lib_id "{lib_id}") (at {x} {y} 0) (unit 1) (body_style 1) (exclude_from_sim no) (in_bom yes)'
            f' (on_board yes) (in_pos_files yes) (dnp no) (uuid "{uid()}") {tested}{others}'
            f' (property "Footprint" "" (at {x} {y} 0) {hidden}) (property "Datasheet" "" (at {x} {y} 0) {hidden})'
            f' (pin "1" (uuid "{uid()}")) (instances (project "ra" {insts})))')


class ShownTextTest(_Sheet):
    """The text KiCad shows in a field when it tests the areas.  Each position puts the box of
    the named text 0.03 mm inside the area's edge at 100 mm; the verdicts are the netlists of
    kicad-cli 10.0.8, 10.0.9 and 11.0.0-rc1, and a part is marked here only where all the
    builds that open the file mark it."""

    def test_text_with_a_leading_space_counts_by_its_anchor(self):
        # KiCad's box of " lead" is narrower than the five glyphs
        path = self.write([self.dnp_area(),
                           _shown(self.uid, ["X1"], 60, 105.2118, paths=[self.rp], field="Value", stored=" lead")])
        self.assertEqual(self.dnp(path), {"X1": False})

    def test_value_an_instance_replaces_counts_by_its_anchor(self):
        # Only the stored "LONG-BASE-TEXT" reaches the area; the instance carries its own value,
        # and 10.0.8, 10.0.9 and 11.0.0-rc1 leave the part alone
        path = self.write([self.dnp_area(),
                           _shown(self.uid, ["R61"], 60, 117.3071, paths=[self.rp], field="Value",
                                  stored="LONG-BASE-TEXT", variant=' (value "1")')])
        with self.subTest(program="analyze_schematic"):
            self.assertFalse(self.comps(path)[0]["R61"]["dnp"])
        with self.subTest(program="bom_manager"):
            self.assertFalse(self.bom(path)["R61"]["dnp"])

    def test_top_sheet_reference_is_the_instances_not_the_stored_text(self):
        path = self.write([self.dnp_area(),
                           _shown(self.uid, ["R777"], 60, 105.0909, paths=[self.rp], stored="R?"),
                           _shown(self.uid, ["R779"], 70, 109.8686, paths=[self.rp], stored="LONGREF9")])
        self.assertEqual(self.dnp(path), {"R777": True, "R779": False})

    def test_unit_letter_counts_only_in_a_file_newer_than_kicad_10_writes(self):
        # U191's text reaches the area as "U191A", U193's as "U193": KiCad 11 shows the letter,
        # KiCad 10 does not, and both open a file in KiCad 10's format
        for version, want in ((KICAD_10, False), (KICAD_11, True)):
            with self.subTest(version=version):
                path = self.write([self.dnp_area(),
                                   _shown(self.uid, ["U191"], 60, 106.24, paths=[self.rp], lib_id="Test:DUAL"),
                                   _shown(self.uid, ["U193"], 70, 105.1514, paths=[self.rp], lib_id="Test:DUAL")],
                                  libs=(LIB_R, LIB_DUAL), version=version)
                self.assertEqual(self.dnp(path), {"U191": want, "U193": True})

    def sub_sheets(self, parts, uuids, version=KICAD_10, files=None):
        sheets = [f'(sheet (at {300 + 40 * n} 200) (size 20 10) (exclude_from_sim no) (in_bom yes) (on_board yes)'
                  f' (dnp no) (uuid "{uuid}") (property "Sheetname" "s{n}" (at 300 199 0))'
                  f' (property "Sheetfile" "child.kicad_sch" (at 300 211 0))'
                  f' (instances (project "ra" (path "{self.rp}" (page "{n + 2}")))))' for n, uuid in enumerate(uuids)]
        child = _doc(CHILD_UUID, [self.dnp_area()] + parts, libs=(LIB_R, LIB_DUAL) + BOXES, root=False,
                     version=version)
        return self.write(sheets, files={"child.kicad_sch": child, **(files or {})}, version=version)

    def test_sub_sheet_reference_is_its_instances_without_the_unit_letter(self):
        one = [f"{self.rp}/{SHEET_UUID}"]
        path = self.sub_sheets([
            _shown(self.uid, ["RS901"], 60, 106.3004, paths=one, stored="R?"),
            _shown(self.uid, ["RS904"], 64, 109.8686, paths=one, stored="LONGREF9"),
            # as "US223A", "US224" and "US225" (0.03 mm outside)
            _shown(self.uid, ["US223"], 68, 107.4495, paths=one, lib_id="Test:DUAL"),
            _shown(self.uid, ["US224"], 72, 106.3609, paths=one, lib_id="Test:DUAL"),
            _shown(self.uid, ["US225"], 76, 106.4209, paths=one, lib_id="Test:DUAL")], [SHEET_UUID])
        self.assertEqual(self.dnp(path), {"RS901": True, "RS904": False, "US223": False, "US224": True,
                                          "US225": False})

    def test_reference_on_a_sheet_used_twice_counts_by_its_anchor(self):
        # KiCad 10 shows the first instance's reference there and KiCad 11 the last one's
        second = "00000000-0000-4000-8000-0a1f0000005f"
        path = self.sub_sheets([_shown(self.uid, ["RT231", "RT2319"], 60, 106.0585,
                                       paths=[f"{self.rp}/{SHEET_UUID}", f"{self.rp}/{second}"])],
                               [SHEET_UUID, second])
        self.assertEqual(self.dnp(path), {"RT231": False, "RT2319": False})

    def alone(self, name="child.kicad_sch"):
        """Reference -> dnp of one sheet file read on its own, the same from both programs."""
        path = os.path.join(self.tmp, name)
        comps = _quiet(analyze_schematic, path, no_hierarchy=True)["components"]
        report = _quiet(bom_manager.analyze, Path(path), recursive=True)
        self.assertEqual({ref: e["dnp"] for e in report["bom"] for ref in e["references"]},
                         {c["reference"]: c["dnp"] for c in comps})
        return {c["reference"]: c["dnp"] for c in comps}

    def test_sub_sheet_read_alone_goes_by_the_texts_kicad_shows(self):
        # "US223A" and "RT2319" reach the area, "US223" and "RT231" do not.  KiCad 10 opens the
        # sheet alone and shows the first instance's reference, without a unit letter; KiCad 11
        # opens it only below its root, where it shows the last instance's
        for version, want in ((KICAD_10, True), (KICAD_11, False)):
            with self.subTest(version=version):
                second = "00000000-0000-4000-8000-0a1f0000005f"
                paths = [f"{self.rp}/{SHEET_UUID}", f"{self.rp}/{second}"]
                self.sub_sheets([_shown(self.uid, ["US223", "US223"], 60, 107.4495, paths=paths, lib_id="Test:DUAL"),
                                 _shown(self.uid, ["RT2319", "RT231"], 70, 107.2680, paths=paths)],
                                [SHEET_UUID, second], version=version)
                self.assertEqual(self.alone(), {"US223": False, "RT2319": want})

    def test_unit_letter_follows_the_library_units_pins_or_not(self):
        # Unit 2 of the library symbol has no pin: KiCad 11 still shows "U55A", which reaches
        # the area, and "U57A", 0.03 mm short of it (11.0.0-rc1)
        lib = LIB_DUAL.replace("Test:DUAL", "Test:GAP").replace("DUAL_", "GAP_").replace(
            '\n   (pin passive line (at 0 3.81 270) (length 2.54) (name "B") (number "2"))', "")
        self.assertEqual(lib.count("(pin "), 1)
        path = self.write([self.dnp_area(),
                           _shown(self.uid, ["U55"], 60, 105.0305, paths=[self.rp], lib_id="Test:GAP"),
                           _shown(self.uid, ["U57"], 70, 105.0905, paths=[self.rp], lib_id="Test:GAP")],
                          libs=(LIB_R, lib), version=KICAD_11)
        self.assertEqual(self.dnp(path), {"U55": True, "U57": False})

    def variant_texts(self, version, sub_sheet=False):
        """Parts with a text that variant A changes; the comment names what reaches the area."""
        paths = [f"{self.rp}/{SHEET_UUID}"] if sub_sheet else [self.rp]

        def part(ref, y, text_x, stored, text, field="Value"):
            variant = f' (variant (name "A") (field (name "{field}") (value "{text}")))'
            return _shown(self.uid, [ref], y, text_x, paths=paths, field=field, stored=stored, variant=variant)
        parts = [part("V1", 55, 102.43, "1k", "LONG-VARIANT-TEXT"),      # both texts
                 part("V2", 60, 120.0287, "1k", "LONG-VARIANT-TEXT"),    # only the variant's text
                 part("V3", 65, 117.3071, "LONG-BASE-TEXT", "1"),        # only the text without it
                 part("V4", 70, 101.4019, "LONG-BASE-TEXT", "1"),        # both
                 part("V5", 75, 101.4619, "LONG-BASE-TEXT", "1"),        # "1" is 0.03 mm short
                 part("V6", 80, 117.3071, "LONG-BASE-TEXT", ""),         # only the text without it
                 part("V7", 85, 109.9291, "ABCDEFGH", "AB", "Tol")]      # the same in a user field
        if sub_sheet:
            return self.sub_sheets(parts, [SHEET_UUID], version, {"ra.kicad_pro": PRO_A})
        return self.write([self.dnp_area()] + parts, files={"ra.kicad_pro": PRO_A}, version=version)

    WITHOUT_VARIANT = {"V1": True, "V2": False, "V3": True, "V4": True, "V5": True, "V6": True, "V7": True}

    def test_kicad_11_variant_text_marks_only_where_both_texts_reach(self):
        # kicad-cli 11.0.0-rc1 --variant on a file in its own format marks a symbol of the top
        # sheet whose box reaches the area with and without the variant's text
        path = self.variant_texts(KICAD_11)
        self.assertEqual(self.dnp(path), self.WITHOUT_VARIANT)
        self.assertEqual(self.dnp(path, variant="A"), {"V1": True, "V2": False, "V3": False, "V4": True,
                                                       "V5": False, "V6": False, "V7": False})

    def test_kicad_10_file_under_a_variant_goes_by_the_text_without_it(self):
        # kicad-cli 10.0.8 and 10.0.9 --variant
        path = self.variant_texts(KICAD_10)
        self.assertEqual(self.dnp(path), self.WITHOUT_VARIANT)
        self.assertEqual(self.dnp(path, variant="A"), self.WITHOUT_VARIANT)

    def test_sub_sheet_under_a_variant_goes_by_the_text_without_it(self):
        # 10.0.8, 10.0.9 and 11.0.0-rc1 --variant, each on the format it writes
        for version in (KICAD_10, KICAD_11):
            with self.subTest(version=version):
                path = self.variant_texts(version, sub_sheet=True)
                self.assertEqual(self.dnp(path, variant="A"), self.WITHOUT_VARIANT)

    def alternates(self, rows, sub_sheet=False, version=KICAD_11):
        """Parts (ref, x, symbol, alternate) whose variant A names an alternate library symbol;
        a body edge at x - 20.097 (BOXL), x - 10.097 (BOXM) or x - 1.097 (BOXS)."""
        paths = [f"{self.rp}/{SHEET_UUID}"] if sub_sheet else [self.rp]
        parts = [_shown(self.uid, [ref], 55 + 5 * n, x, paths=paths, field="Value", stored="V", x=x,
                        lib_id=f"Test:{base}", variant=f' (variant (name "A") (symbol_override "{alt}"))'
                        ).replace("(effects (font (size 1.27 1.27)) (justify right))",
                                  "(hide yes) (effects (font (size 1.27 1.27)))")
                 for n, (ref, x, base, alt) in enumerate(rows)]
        if sub_sheet:
            return self.sub_sheets(parts, [SHEET_UUID], version, {"ra.kicad_pro": PRO_A})
        return self.write([self.dnp_area()] + parts, libs=(LIB_R,) + BOXES, files={"ra.kicad_pro": PRO_A},
                          version=version)

    def test_alternate_symbol_marks_only_where_both_bodies_reach(self):
        # kicad-cli 11.0.0-rc1 --variant, in either format (KiCad 10 loads no file that names an
        # alternate): the body edge is 0.03 mm inside the area unless noted
        rows = [("B1", 120.097, "BOXS", "Test:BOXL"),    # only the alternate's body
                ("B2", 120.097, "BOXL", "Test:BOXS"),    # only the symbol's body
                ("B3", 110.097, "BOXL", "Test:BOXM"),
                ("B4", 110.097, "BOXM", "Test:BOXL"),
                ("B5", 110.157, "BOXL", "Test:BOXM")]    # the alternate's is 0.03 mm short
        for version in (KICAD_10, KICAD_11):
            with self.subTest(version=version):
                path = self.alternates(rows, version=version)
                self.assertEqual(self.dnp(path), {"B1": False, "B2": True, "B3": True, "B4": True, "B5": True})
                self.assertEqual(self.dnp(path, variant="A"),
                                 {"B1": False, "B2": False, "B3": True, "B4": True, "B5": False})

    def test_alternate_symbol_kicad_does_not_take_leaves_the_symbols_own_body(self):
        # kicad-cli 11.0.0-rc1 --variant keeps the symbol when the alternate is not in the file,
        # has other pins or is the symbol itself; on a sub-sheet it tests the symbol's body alone
        path = self.alternates([("B6", 120.097, "BOXL", "Test:NOSUCH"),
                                ("B7", 101.097, "BOXS", "Test:NOSUCH"),
                                ("B8", 120.097, "BOXL", "Device:R"),
                                ("B9", 120.097, "BOXL", "Test:BOXL")])
        self.assertEqual(self.dnp(path, variant="A"), dict.fromkeys(("B6", "B7", "B8", "B9"), True))
        path = self.alternates([("B11", 120.097, "BOXS", "Test:BOXL"), ("B12", 120.097, "BOXL", "Test:BOXS")],
                               sub_sheet=True)
        self.assertEqual(self.dnp(path, variant="A"), {"B11": False, "B12": True})


class FormatPredicateTest(unittest.TestCase):
    def test_only_a_file_newer_than_kicad_10_writes_takes_the_kicad_11_reading(self):
        from kicad_core.instances import newer_than_kicad_10
        self.assertEqual([newer_than_kicad_10(v) for v in (20260306, 20260307, "20260307", None, "x")],
                         [False, True, True, False, False])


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
