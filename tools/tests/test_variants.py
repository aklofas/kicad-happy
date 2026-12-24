"""KiCad 10 design variants (--variant) in analyze_schematic and bom_manager.

Expected values follow KiCad 10 (sch_io_kicad_sexpr_parser.cpp, SCH_SYMBOL / SCH_SHEET_PATH
variant getters) and match kicad-cli 10.0.6 `sch export bom --variant A` on the same files:
a variant block of a symbol instance overrides only what it names (dnp, in_bom, on_board,
fields); a sheet's variant flags reach every symbol below it; before file version 20260306 a
variant's in_bom is stored with the inverted meaning; without --variant the default variant
(the symbol's own attributes and fields) is used.  Power nets keep the base Value: KiCad 10's
connectivity does not apply variants.

A KiCad 11 variant's symbol_override names an alternate library symbol: its non-empty fields
fill the placed fields the variant does not set, when its pins match the symbol's (number,
unit, body style, position, electrical type; no extra pins), it has at least as many units and,
when the symbol has more than one body style, at least as many body styles
(SCH_SYMBOL::GetVariantLibSymbol, variant_symbol_utils.cpp); pins and pin names stay the
symbol's.  The expected fields match kicad-cli-nightly 10.99 `sch export netlist --variant A`
and `sch export bom --variant A` on the same sheet.  A power symbol keeps its own Value under a
variant in a file of the format KiCad 10 writes; in a newer file its net takes the variant's or
the alternate's Value, as in kicad-cli 11.0.0-rc1's netlist."""
import io, json, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "bom" / "scripts"))

import analyze_schematic as analyze_schematic_cli  # noqa: E402
import bom_manager  # noqa: E402
from schematic.pipeline import analyze_schematic  # noqa: E402
from kicad_core.instances import alternate_symbol_fields  # noqa: E402
from kicad_core.sexp import find_all, find_first, parse_file  # noqa: E402

LIB = '''(lib_symbols
 (symbol "Device:R" (pin_numbers (hide yes)) (pin_names (offset 0)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "R" (at 0 0 0)) (property "Value" "R" (at 0 0 0))
  (property "Footprint" "" (at 0 0 0)) (property "Datasheet" "" (at 0 0 0))
  (symbol "R_1_1"
   (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))
   (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))))
 (symbol "power:+5V" (power) (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes)) (exclude_from_sim no)
  (in_bom yes) (on_board yes)
  (property "Reference" "#PWR" (at 0 0 0)) (property "Value" "+5V" (at 0 0 0))
  (property "Footprint" "" (at 0 0 0)) (property "Datasheet" "" (at 0 0 0))
  (symbol "+5V_1_1" (pin power_in line (at 0 0 90) (length 0) (hide yes) (name "+5V") (number "1")))))'''

ROOT_UUID = "00000000-0000-4000-8000-0281000000e0"
CHILD_UUID = "00000000-0000-4000-8000-0282000000e0"
SHEET = "00000000-0000-4000-8000-02830000005e"
SHEET2 = "00000000-0000-4000-8000-02840000005e"
CHILD2_UUID = "00000000-0000-4000-8000-0285000000e0"
FP = "Resistor_SMD:R_0603_1608Metric"


class _Ids:
    def __init__(self):
        self.n = 2800

    def __call__(self):
        self.n += 1
        return f"00000000-0000-4000-8000-{self.n:012d}"


def _prop(name, val):
    return f'(property "{name}" "{val}" (at 0 0 0))'


def _sym(uid, ref, value, path, at, *, variant="", dnp="no", in_bom="yes", lib_id="Device:R",
         fp=FP, pins=("1", "2"), extra=()):
    pl = " ".join(f'(pin "{p}" (uuid "{uid()}"))' for p in pins)
    var = f' (variant (name "A") {variant})' if variant else ""
    return (f'(symbol (lib_id "{lib_id}") (at {at[0]} {at[1]} 0) (unit 1) (exclude_from_sim no)'
            f' (in_bom {in_bom}) (on_board yes) (dnp {dnp}) (uuid "{uid()}")'
            f' {_prop("Reference", ref)} {_prop("Value", value)} {_prop("Footprint", fp)}'
            f' {_prop("Datasheet", "")} {" ".join(_prop(k, v) for k, v in extra)} {pl}'
            f' (instances (project "vt" (path "{path}" (reference "{ref}") (unit 1){var}))))')


def _doc(uuid, version, items, root=True, lib=LIB):
    tail = '\n(sheet_instances (path "/" (page "1")))' if root else ""
    return (f'(kicad_sch (version {version}) (generator "eeschema") (generator_version "10.0")'
            f' (uuid "{uuid}") (paper "A4")\n{lib}\n' + "\n".join(items) + f"{tail})\n")


def write_project(tmp, version=20260306):
    """R33 DNP, fitted in A; R70 in_bom yes, (in_bom no) in A; R71 (in_bom no), (in_bom yes)
    in A; R80 10k, Value HV in A; #PWR1 +5V, Value +12V in A; R90 on a sheet that is DNP in A;
    R91 on a sheet that is (in_bom no) in A."""
    uid = _Ids()
    rp = "/" + ROOT_UUID
    wire = f'(wire (pts (xy 20 6.19) (xy 20 0)) (stroke (width 0) (type default)) (uuid "{uid()}"))'
    root_items = [
        _sym(uid, "R33", "1k", rp, (10, 10), dnp="yes", variant="(dnp no)"),
        _sym(uid, "R70", "2k", rp, (10, 30), variant="(in_bom no)"),
        _sym(uid, "R71", "3k", rp, (10, 50), in_bom="no", variant="(in_bom yes)"),
        _sym(uid, "R80", "10k", rp, (20, 10), variant='(field (name "Value") (value "HV"))'),
        _sym(uid, "R82", "10k", rp, (20, 30),
             extra=(("MPN", "BASE-1"), ("Manufacturer", "Acme"), ("LCSC", "C1")),
             variant=('(field (name "MPN") (value "VAR-2")) (field (name "Manufacturer") (value "Other"))'
                      ' (field (name "LCSC") (value "C2"))')),
        _sym(uid, "#PWR1", "+5V", rp, (20, 0), lib_id="power:+5V", fp="", pins=("1",),
             variant='(field (name "Value") (value "+12V"))'),
        wire,
        f'(sheet (at 60 80) (size 20 10) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)'
        f' (uuid "{SHEET}") {_prop("Sheetname", "s")} {_prop("Sheetfile", "child.kicad_sch")}'
        f' (instances (project "vt" (path "{rp}" (page "2") (variant (name "A") (dnp yes))))))',
        f'(sheet (at 90 80) (size 20 10) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)'
        f' (uuid "{SHEET2}") {_prop("Sheetname", "s2")} {_prop("Sheetfile", "child2.kicad_sch")}'
        f' (instances (project "vt" (path "{rp}" (page "3") (variant (name "A") (in_bom no))))))',
    ]
    files = {
        "vt.kicad_sch": _doc(ROOT_UUID, version, root_items),
        "child.kicad_sch": _doc(CHILD_UUID, version,
                                [_sym(uid, "R90", "4k7", f"{rp}/{SHEET}", (10, 10))], root=False),
        "child2.kicad_sch": _doc(CHILD2_UUID, version,
                                 [_sym(uid, "R91", "5k6", f"{rp}/{SHEET2}", (10, 10))], root=False),
        "vt.kicad_pro": json.dumps({"meta": {"filename": "vt.kicad_pro", "version": 3},
                                    "schematic": {"variants": [{"name": "A", "description": "a"}]}}),
    }
    for name, text in files.items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)
    return os.path.join(tmp, "vt.kicad_sch")


Q_FP = "Package_TO_SOT_SMD:SOT-23"
ALT_FP = "Package_TO_SOT_SMD:SOT-323"


def _q_lib(lib_id, names=("B", "C", "E"), *, e_type="passive", e_at="2.54 -5.08 90", extra_pin="",
           footprint="", description="NPN bipolar junction transistor", units=1):
    """A library transistor with KiCad's Device:Q_NPN pins (B input, C and E passive); *units*
    above 1 adds pin-less units."""
    short = lib_id.split(":")[1]
    more = "".join(f' (symbol "{short}_{u}_1" (rectangle (start 0 0) (end 1 1)))' for u in range(2, units + 1))
    return (f'(symbol "{lib_id}" (in_bom yes) (on_board yes)'
            f' {_prop("Reference", "Q")} {_prop("Value", short)} {_prop("Footprint", footprint)}'
            f' {_prop("Datasheet", "")} {_prop("Description", description)} {_prop("ki_keywords", short)}'
            f' (symbol "{short}_1_1"'
            f' (pin input line (at -5.08 0 0) (length 2.54) (name "{names[0]}") (number "B"))'
            f' (pin passive line (at 2.54 5.08 270) (length 2.54) (name "{names[1]}") (number "C"))'
            f' (pin {e_type} line (at {e_at}) (length 2.54) (name "{names[2]}") (number "E")){extra_pin}){more})')


def _common_pins(lib_id, *, demorgan=False, **kwargs):
    """_q_lib's pins common to every body style ("<name>_1_0"); with *demorgan* the symbol
    declares (body_styles demorgan) and draws its two body styles without pins."""
    short = lib_id.split(":")[1]
    s = _q_lib(lib_id, **kwargs).replace(f'(symbol "{short}_1_1"', f'(symbol "{short}_1_0"', 1)
    if demorgan:
        s = s.replace("(in_bom yes)", "(body_styles demorgan) (in_bom yes)", 1)
        s = (s[:-1] + f' (symbol "{short}_1_1" (rectangle (start -1 -1) (end 1 1)))'
             f' (symbol "{short}_1_2" (circle (center 0 0) (radius 1))))')
    return s


ALT_NAMES = ("BASE", "COLL", "EMIT")
LIB_K11 = (LIB[:-1] + "\n " + "\n ".join([
    _q_lib("Device:Q_NPN"),
    _q_lib("Test:Q_NPN_ALT", ALT_NAMES, footprint=ALT_FP, description="Q_NPN_ALT part"),
    # refused: E power_in; E moved; an extra pin; fewer units than Test:Q_TWO
    _q_lib("Test:Q_NPN_BAD", ALT_NAMES, e_type="power_in", footprint=ALT_FP),
    _q_lib("Test:Q_NPN_MOVED", ALT_NAMES, e_at="2.54 -7.62 90", footprint=ALT_FP),
    _q_lib("Test:Q_NPN_EXTRA", ALT_NAMES, footprint=ALT_FP,
           extra_pin=' (pin passive line (at 0 -7.62 90) (length 2.54) (name "S") (number "S"))'),
    _q_lib("Test:Q_TWO", units=2),
    # accepted: E points the other way from the same position (KiCad compares positions only)
    _q_lib("Test:Q_NPN_TURNED", ALT_NAMES, e_at="2.54 -5.08 270", footprint=ALT_FP),
    # pins common to both body styles: Test:Q_DM declares a De Morgan pair, Test:Q_DM_ALT one
    _common_pins("Test:Q_DM", demorgan=True, footprint=ALT_FP),
    _common_pins("Test:Q_DM_ALT", footprint=ALT_FP),
    # a placed symbol's own copy, named by its lib_name: E power_in
    _q_lib("x:Q_NPN_1", e_type="power_in").replace('(symbol "x:Q_NPN_1"', '(symbol "Q_NPN_1"', 1),
    '(symbol "power:+12V" (power) (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes))'
    ' (exclude_from_sim no) (in_bom yes) (on_board yes)'
    f' {_prop("Reference", "#PWR")} {_prop("Value", "+12V")} {_prop("Footprint", "")} {_prop("Datasheet", "")}'
    ' (symbol "+12V_1_1" (pin power_in line (at 0 0 90) (length 0) (hide yes) (name "+12V") (number "1"))))',
]) + ")")


def write_override_project(tmp, version=20261025):
    """KiCad 11 variant A: Q10 swaps to Test:Q_NPN_ALT; Q11, Q13, Q14 to alternates whose pins
    differ (pin type, position, an extra pin); Q12 to Test:Q_NPN_ALT with its own Value field;
    Q15 (Test:Q_TWO, two units) to the one-unit Device:Q_NPN; Q16 to Test:Q_NPN_TURNED; Q17 to
    its own Device:Q_NPN; Q18 (lib_name Q_NPN_1, E power_in) to Test:Q_NPN_BAD; Q19 (De Morgan
    Test:Q_DM) to the one-body-style Test:Q_DM_ALT and Q20 the other way; #PWR2 (+5V) to
    power:+12V."""
    uid = _Ids()
    rp = "/" + ROOT_UUID
    q = {"lib_id": "Device:Q_NPN", "fp": Q_FP, "pins": ("B", "C", "E"), "extra": (("Description", ""),)}

    def swap(alt):
        return f'(symbol_override "{alt}")'

    items = [
        _sym(uid, "Q10", "Q_NPN", rp, (20, 20), variant=swap("Test:Q_NPN_ALT"), **q),
        _sym(uid, "Q11", "Q_NPN", rp, (40, 20), variant=swap("Test:Q_NPN_BAD"), **q),
        _sym(uid, "Q12", "Q_NPN", rp, (60, 20), **q,
             variant='(field (name "Value") (value "MINE")) ' + swap("Test:Q_NPN_ALT")),
        _sym(uid, "Q13", "Q_NPN", rp, (80, 20), variant=swap("Test:Q_NPN_MOVED"), **q),
        _sym(uid, "Q14", "Q_NPN", rp, (100, 20), variant=swap("Test:Q_NPN_EXTRA"), **q),
        _sym(uid, "Q15", "Q_TWO", rp, (120, 20), variant=swap("Device:Q_NPN"), **dict(q, lib_id="Test:Q_TWO")),
        _sym(uid, "Q16", "Q_NPN", rp, (140, 20), variant=swap("Test:Q_NPN_TURNED"), **q),
        _sym(uid, "Q17", "Q_NPN", rp, (180, 20), variant=swap("Device:Q_NPN"), **q),
        _sym(uid, "Q18", "Q_NPN", rp, (200, 20), variant=swap("Test:Q_NPN_BAD"), **q).replace(
            '(lib_id "Device:Q_NPN")', '(lib_name "Q_NPN_1") (lib_id "Device:Q_NPN")', 1),
        _sym(uid, "Q19", "Q_DM", rp, (220, 20), variant=swap("Test:Q_DM_ALT"), **dict(q, lib_id="Test:Q_DM")),
        _sym(uid, "Q20", "Q_DM_ALT", rp, (240, 20), variant=swap("Test:Q_DM"), **dict(q, lib_id="Test:Q_DM_ALT")),
        _sym(uid, "#PWR2", "+5V", rp, (160, 20), lib_id="power:+5V", fp="", pins=("1",),
             variant=swap("power:+12V")),
    ]
    with open(os.path.join(tmp, "vt.kicad_sch"), "w", encoding="utf-8") as f:
        f.write(_doc(ROOT_UUID, version, items, lib=LIB_K11))
    with open(os.path.join(tmp, "vt.kicad_pro"), "w", encoding="utf-8") as f:
        json.dump({"meta": {"filename": "vt.kicad_pro", "version": 3},
                   "schematic": {"variants": [{"name": "A", "description": "a"}]}}, f)
    return os.path.join(tmp, "vt.kicad_sch")


def _quiet(fn, *args, **kwargs):
    with redirect_stderr(io.StringIO()):
        return fn(*args, **kwargs)


class _Project(unittest.TestCase):
    version = 20260306

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kh-variant-")
        self.path = write_project(self.tmp, self.version)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def comps(self, variant=None):
        result = _quiet(analyze_schematic, self.path, variant=variant)
        return {c["reference"]: c for c in result["components"]}, result

    def bom(self, variant=None, path=None):
        report = _quiet(bom_manager.analyze, Path(path or self.path), recursive=True, variant=variant)
        return {ref: e for e in report["bom"] for ref in e["references"]}

    def override_path(self, version=20261025):
        k11 = os.path.join(self.tmp, "k11")
        os.makedirs(k11, exist_ok=True)
        return write_override_project(k11, version)

    def override_comps(self, variant=None, version=20261025):
        result = _quiet(analyze_schematic, self.override_path(version), variant=variant)
        return {c["reference"]: c for c in result["components"]}, result


class VariantFieldNameCaseTest(unittest.TestCase):
    def _mpn(self, variant_name):
        uid = _Ids()
        rp = "/" + ROOT_UUID
        sym = _sym(uid, "R1", "10k", rp, (10, 10), extra=(("MPN", "BASE-1"),),
                   variant=f'(field (name "{variant_name}") (value "VAR-2"))')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "vt.kicad_sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(_doc(ROOT_UUID, 20260306, [sym]))
            with open(os.path.join(tmp, "vt.kicad_pro"), "w", encoding="utf-8") as f:
                json.dump({"meta": {"filename": "vt.kicad_pro", "version": 3},
                           "schematic": {"variants": [{"name": "A", "description": "a"}]}}, f)
            result = _quiet(analyze_schematic, path, variant="A")
        return result["components"][0]["mpn"]

    def test_variant_field_with_the_same_case_overrides(self):
        self.assertEqual(self._mpn("MPN"), "VAR-2")

    def test_variant_field_differing_in_case_does_not_override(self):
        self.assertEqual(self._mpn("mpn"), "BASE-1")


class AnalyzerVariantTest(_Project):
    def test_default_variant_is_the_symbols_own_attributes(self):
        comps, result = self.comps()
        self.assertTrue(comps["R33"]["dnp"])
        self.assertTrue(comps["R70"]["in_bom"])
        self.assertFalse(comps["R71"]["in_bom"])
        self.assertEqual(comps["R80"]["value"], "10k")
        self.assertFalse(comps["R90"]["dnp"])
        self.assertTrue(comps["R91"]["in_bom"])
        self.assertNotIn("variant", result.get("project_settings", {}))

    def test_variant_overrides_what_it_names(self):
        comps, result = self.comps("A")
        self.assertFalse(comps["R33"]["dnp"])
        self.assertFalse(comps["R70"]["in_bom"])
        self.assertTrue(comps["R71"]["in_bom"])
        self.assertEqual(comps["R80"]["value"], "HV")
        self.assertEqual(comps["R80"]["footprint"], FP)
        self.assertTrue(comps["R90"]["dnp"])
        self.assertFalse(comps["R91"]["in_bom"])
        self.assertEqual(result["project_settings"]["variant"], "A")

    def test_variant_applies_sourcing_fields(self):
        base, _ = self.comps()
        self.assertEqual((base["R82"]["mpn"], base["R82"]["manufacturer"], base["R82"]["lcsc"]),
                         ("BASE-1", "Acme", "C1"))
        comps, _ = self.comps("A")
        self.assertEqual((comps["R82"]["mpn"], comps["R82"]["manufacturer"], comps["R82"]["lcsc"]),
                         ("VAR-2", "Other", "C2"))

    def test_power_net_keeps_the_base_value(self):
        _comps, result = self.comps("A")
        self.assertIn("+5V", result["nets"])
        self.assertNotIn("+12V", result["nets"])

    def test_symbol_override_supplies_the_alternates_fields(self):
        comps, result = self.override_comps("A")
        q10 = comps["Q10"]
        self.assertEqual((q10["value"], q10["footprint"], q10["description"]),
                         ("Q_NPN_ALT", ALT_FP, "Q_NPN_ALT part"))
        self.assertEqual(q10["keywords"], "Q_NPN")
        pins = {(p["pin_number"], p["pin_name"]) for net in result["nets"].values() for p in net["pins"]
                if p["component"] == "Q10"}
        self.assertEqual(pins, {("B", "B"), ("C", "C"), ("E", "E")})

    def test_variant_field_beats_the_alternate(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q12"]["value"], comps["Q12"]["footprint"], comps["Q12"]["description"]),
                         ("MINE", ALT_FP, "Q_NPN_ALT part"))

    def test_alternate_with_a_different_pin_type_is_refused(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q11"]["value"], comps["Q11"]["footprint"], comps["Q11"]["description"]),
                         ("Q_NPN", Q_FP, ""))

    def test_alternate_with_a_moved_or_extra_pin_or_fewer_units_is_refused(self):
        comps, _ = self.override_comps("A")
        for ref, value in (("Q13", "Q_NPN"), ("Q14", "Q_NPN"), ("Q15", "Q_TWO")):
            with self.subTest(ref=ref):
                self.assertEqual((comps[ref]["value"], comps[ref]["footprint"], comps[ref]["description"]),
                                 (value, Q_FP, ""))

    def test_alternate_without_the_bases_body_styles_is_refused(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q19"]["value"], comps["Q19"]["footprint"], comps["Q19"]["description"]),
                         ("Q_DM", Q_FP, ""))

    def test_alternate_with_more_body_styles_is_accepted(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q20"]["value"], comps["Q20"]["footprint"]), ("Q_DM", ALT_FP))

    def test_pins_are_matched_against_the_lib_name_copy(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q18"]["value"], comps["Q18"]["footprint"]), ("Q_NPN_BAD", ALT_FP))

    def test_override_naming_the_symbol_itself_changes_nothing(self):
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q17"]["value"], comps["Q17"]["footprint"], comps["Q17"]["description"]),
                         ("Q_NPN", Q_FP, ""))

    def test_alternate_fields_are_its_non_empty_fields(self):
        root = parse_file(self.override_path())
        lib_nodes = {n[1]: n for n in find_all(find_first(root, "lib_symbols"), "symbol")}
        self.assertEqual(alternate_symbol_fields(lib_nodes, "Device:Q_NPN", "Test:Q_NPN_ALT", False),
                         {"Value": "Q_NPN_ALT", "Footprint": ALT_FP, "Description": "Q_NPN_ALT part"})

    def test_alternate_whose_pin_points_another_way_is_accepted(self):
        # KiCad compares pin positions, not the way a pin points
        comps, _ = self.override_comps("A")
        self.assertEqual((comps["Q16"]["value"], comps["Q16"]["footprint"]), ("Q_NPN_TURNED", ALT_FP))

    def test_without_variant_the_override_is_ignored(self):
        comps, _ = self.override_comps()
        for ref in ("Q10", "Q12", "Q16"):
            with self.subTest(ref=ref):
                self.assertEqual((comps[ref]["value"], comps[ref]["footprint"], comps[ref]["description"]),
                                 ("Q_NPN", Q_FP, ""))

    def test_power_symbol_keeps_its_value_in_a_kicad_10_file(self):
        # In the format KiCad 10 writes a power net keeps the symbol's own Value under a variant
        _comps, result = self.override_comps("A", version=20260306)
        self.assertIn("+5V", result["nets"])
        self.assertNotIn("+12V", result["nets"])

    def test_power_symbol_takes_the_alternates_value_in_a_newer_file(self):
        # kicad-cli 11.0.0-rc1 names the net by the alternate symbol's Value
        _comps, result = self.override_comps("A")
        self.assertIn("+12V", result["nets"])
        self.assertNotIn("+5V", result["nets"])
        _comps, result = self.override_comps()
        self.assertIn("+5V", result["nets"])
        self.assertNotIn("+12V", result["nets"])

    def test_unknown_variant_is_a_usage_error(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                analyze_schematic_cli.main([self.path, "--variant", "Nope"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("unknown variant 'Nope' (the project defines: A)", err.getvalue())


class NewerFilePowerValueTest(_Project):
    """In a file newer than KiCad 10 writes, a variant's Value on a power symbol names its net
    (kicad-cli 11.0.0-rc1 netlist)."""
    version = 20261025

    def test_power_net_takes_the_variants_value(self):
        _comps, result = self.comps("A")
        self.assertIn("+12V", result["nets"])
        self.assertNotIn("+5V", result["nets"])

    def test_default_variant_keeps_the_base_value(self):
        _comps, result = self.comps()
        self.assertIn("+5V", result["nets"])
        self.assertNotIn("+12V", result["nets"])


class BomManagerVariantTest(_Project):
    def test_default_variant(self):
        bom = self.bom()
        self.assertTrue(bom["R33"]["dnp"])
        self.assertIn("R70", bom)
        self.assertNotIn("R71", bom)
        self.assertEqual(bom["R80"]["value"], "10k")
        self.assertFalse(bom["R90"]["dnp"])
        self.assertIn("R91", bom)

    def test_variant(self):
        bom = self.bom("A")
        self.assertFalse(bom["R33"]["dnp"])
        self.assertNotIn("R70", bom)
        self.assertIn("R71", bom)
        self.assertEqual(bom["R80"]["value"], "HV")
        self.assertTrue(bom["R90"]["dnp"])
        self.assertNotIn("R91", bom)

    def test_symbol_override(self):
        path = self.override_path()
        bom = self.bom("A", path)
        got = {ref: (bom[ref]["value"], bom[ref]["footprint"])
               for ref in ("Q10", "Q11", "Q12", "Q16", "Q17", "Q18", "Q19", "Q20")}
        self.assertEqual(got, {"Q10": ("Q_NPN_ALT", ALT_FP), "Q11": ("Q_NPN", Q_FP), "Q12": ("MINE", ALT_FP),
                               "Q16": ("Q_NPN_TURNED", ALT_FP), "Q17": ("Q_NPN", Q_FP),
                               "Q18": ("Q_NPN_BAD", ALT_FP), "Q19": ("Q_DM", Q_FP), "Q20": ("Q_DM", ALT_FP)})
        self.assertEqual((self.bom(None, path)["Q10"]["value"], self.bom(None, path)["Q10"]["footprint"]),
                         ("Q_NPN", Q_FP))

    def test_unknown_variant_is_a_usage_error(self):
        err = io.StringIO()
        argv = sys.argv
        sys.argv = ["bom_manager.py", "analyze", self.path, "--recursive", "--json", "--variant", "Nope"]
        try:
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    bom_manager.main()
        finally:
            sys.argv = argv
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("unknown variant 'Nope' (the project defines: A)", err.getvalue())


class InvertedInBomBefore20260306Test(_Project):
    """Files of 20250922..20260305 store a variant's in_bom inverted: (in_bom no) includes."""
    version = 20260101

    def test_analyzer(self):
        comps, _ = self.comps("A")
        self.assertTrue(comps["R70"]["in_bom"])
        self.assertFalse(comps["R71"]["in_bom"])
        self.assertTrue(comps["R91"]["in_bom"])

    def test_bom_manager(self):
        bom = self.bom("A")
        self.assertIn("R70", bom)
        self.assertNotIn("R71", bom)
        self.assertIn("R91", bom)


if __name__ == "__main__":
    unittest.main()
