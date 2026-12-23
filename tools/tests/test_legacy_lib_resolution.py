"""Legacy (KiCad 5) symbol library resolution.

A project's sym-lib-table is read even when a <stem>-cache.lib exists: a component `nick:Name`
takes its pins from the project library, not from the built-in table.  Without a cache the table
is searched by nickname; `~` in an `L` record reads as a space; a `DEF … P` symbol's power-input
pins join by name; libraries the analyzer cannot load, and cache copies that differ from a `.pro`
library, are reported in `diagnostics`.  A sheet without a cache of its own reads the cache of the
project whose root schematic uses it.  A nickname the table has no row for is read from
`<nickname>.lib` beside the project."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic  # noqa: E402
from schematic import legacy_reader  # noqa: E402
from kicad_core import project  # noqa: E402

MIL = 0.0254
HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
RES = """DEF {name} R 0 0 N Y 1 F N
F0 "R" 0 0 50 H V C CNN
DRAW
X ~ 1 0 300 0 U 50 50 1 1 P
X ~ 2 0 -300 0 D 50 50 1 1 P
ENDDRAW
ENDDEF
"""
COMP = ("$Comp\nL proj:R R1\nU 1 1 5F000001\nP 4000 3000\n"
        'F 0 "R1" H 4000 3000 50  0000 C CNN\nF 1 "1k" H 4000 3000 50  0000 C CNN\n'
        "\t1    4000 3000\n\t1    0    0    -1\n$EndComp\n")
TABLE = '(sym_lib_table\n  (lib (name proj)(type Legacy)(uri {uri})(options "")(descr ""))\n)\n'


def analyze(uri, with_cache=True, cache_lib=None, proj_lib=None, table=None, comp=COMP,
            cwd=None):
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "t.sch"), "w", encoding="utf-8") as f:
            f.write(HEAD + comp + "$EndSCHEMATC\n")
        if with_cache:
            with open(os.path.join(tmp, "t-cache.lib"), "w", encoding="utf-8") as f:
                f.write(LIB_HEAD + (cache_lib or RES.format(name="OLIMEX_RCL_R")) + "#End Library\n")
        with open(os.path.join(tmp, "proj.lib"), "w", encoding="utf-8") as f:
            f.write(LIB_HEAD + (proj_lib or RES.format(name="R")) + "#End Library\n")
        with open(os.path.join(tmp, "sym-lib-table"), "w", encoding="utf-8") as f:
            f.write(table or TABLE.format(uri=uri))
        old = os.getcwd()
        if cwd:
            os.chdir(cwd)
        try:
            with redirect_stderr(StringIO()):
                return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))
        finally:
            os.chdir(old)


def analyze_files(files):
    """Analyze t.sch in a temp dir holding *files* ({name: text})."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, "t.sch"))


def lib_diagnostics(result):
    return [d for d in result["diagnostics"] if "librar" in d["message"]]


def pins(result):
    comp = next(c for c in result["components"] if c["reference"] == "R1")
    return comp, {p["number"]: (round(p["x"], 4), round(p["y"], 4)) for p in comp["pins"]}


class SymLibTableWithCache(unittest.TestCase):
    # Pin 1 sits 300 mil from the part origin (the built-in R would put it at 150 mil).
    EXPECTED = {"1": (round(4000 * MIL, 4), round((3000 - 300) * MIL, 4)),
                "2": (round(4000 * MIL, 4), round((3000 + 300) * MIL, 4))}

    def test_project_lib_pins_with_cache_present(self):
        comp, got = pins(analyze("${KIPRJMOD}/proj.lib"))
        self.assertEqual(got, self.EXPECTED)
        self.assertNotEqual(comp.get("_pin_source"), "builtin")

    def test_project_lib_pins_with_cache_present_has_no_library_diagnostic(self):
        self.assertEqual(lib_diagnostics(analyze("${KIPRJMOD}/proj.lib")), [])

    def test_unresolved_variable_entry_is_skipped(self):
        result = analyze("${UNSET_VAR}/proj.lib")
        comp, got = pins(result)
        self.assertEqual(comp.get("_pin_source"), "builtin")
        diags = lib_diagnostics(result)
        self.assertEqual(len(diags), 1)
        self.assertIn("'proj'", diags[0]["message"])
        self.assertIn("R1", diags[0]["message"])

    def test_missing_library_file_is_skipped(self):
        result = analyze("${KIPRJMOD}/nope.lib")
        comp, got = pins(result)
        self.assertEqual(comp.get("_pin_source"), "builtin")
        diags = lib_diagnostics(result)
        self.assertEqual(len(diags), 1)
        self.assertIn("'proj'", diags[0]["message"])

    def test_parenthesised_kiprjmod_resolves(self):
        # KiCad expands $(VAR) like ${VAR}
        result = analyze('"$(KIPRJMOD)/proj.lib"')
        comp, got = pins(result)
        self.assertEqual(got, self.EXPECTED)
        self.assertEqual(lib_diagnostics(result), [])

    def test_without_cache_unchanged(self):
        comp, got = pins(analyze("${KIPRJMOD}/proj.lib", with_cache=False))
        self.assertEqual(got, self.EXPECTED)

    def test_library_wins_over_cache_copy_of_the_same_symbol(self):
        # cache keeps the symbol as proj_R with 200 mil pins; the library has 300 mil pins
        cache = RES.format(name="proj_R").replace("300", "200")
        comp, got = pins(analyze("${KIPRJMOD}/proj.lib", cache_lib=cache))
        self.assertEqual(got, self.EXPECTED)

    def test_relative_uri_is_relative_to_the_project(self):
        comp, got = pins(analyze("proj.lib", cwd=tempfile.gettempdir()))
        self.assertEqual(got, self.EXPECTED)

    def test_bad_entry_does_not_hide_later_entries(self):
        table = ("(sym_lib_table\n  (lib (name bad)(type Legacy)(uri))\n"
                 "  (lib (name dir)(type Legacy)(uri ${KIPRJMOD}))\n"
                 "  (lib (name proj)(type Legacy)(uri ${KIPRJMOD}/proj.lib)(options \"\")(descr \"\"))\n)\n")
        comp, got = pins(analyze(None, table=table))
        self.assertEqual(got, self.EXPECTED)

    def test_table_symbols_do_not_break_a_unique_cache_suffix(self):
        # bare `Q` maps to the cache symbol OLIMEX_Q; the library's X_Q must not make it ambiguous
        q = RES.format(name="OLIMEX_Q").replace("300", "100")
        lib = RES.format(name="X_Q")
        q_comp = COMP.replace("proj:R", "Q")
        comp, got = pins(analyze("${KIPRJMOD}/proj.lib", cache_lib=q, proj_lib=lib, comp=q_comp))
        self.assertEqual(comp.get("_pin_source"), "suffix_match")
        self.assertEqual(got["1"][1], round((3000 - 100) * MIL, 4))


PIN_NAMED = """DEF {name} U 0 40 Y Y 1 F N
F0 "U" 0 0 50 H V C CNN
DRAW
X {pin1} 1 -300 0 100 R 50 50 1 1 I
X B 2 300 0 100 L 50 50 1 1 O
ENDDRAW
ENDDEF
"""


def comp_rec(lib_id, ref, x=4000, y=3000):
    return (f"$Comp\nL {lib_id} {ref}\nU 1 1 5F00{x:04d}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "V" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def legacy_table(*entries):
    return ("(sym_lib_table\n" + "".join(
        f'  (lib (name "{n}")(type Legacy)(uri "${{KIPRJMOD}}/{f}")(options "")(descr ""))\n'
        for n, f in entries) + ")\n")


class TableWithoutCache(unittest.TestCase):
    """KiCad 5 resolves `nick:name` through the table row named nick (sch_component.cpp Resolve)."""

    def test_nickname_selects_its_library(self):
        result = analyze_files({
            "t.sch": HEAD + comp_rec("coco2:74LS244", "IC11") + "$EndSCHEMATC\n",
            "coco2.lib": LIB_HEAD + PIN_NAMED.format(name="74LS244", pin1="~1G") + "#End Library\n",
            "74ls244.lib": LIB_HEAD + PIN_NAMED.format(name="74LS244", pin1="OEa") + "#End Library\n",
            "sym-lib-table": legacy_table(("coco2", "coco2.lib"), ("74ls244", "74ls244.lib")),
        })
        comp = next(c for c in result["components"] if c["reference"] == "IC11")
        self.assertEqual({p["number"]: p["name"] for p in comp["pins"]}["1"], "~1G")

    def test_tilde_in_library_id_reads_as_space(self):
        result = analyze_files({
            "t.sch": HEAD + comp_rec("OCP~Project:DM02", "U1") + "$EndSCHEMATC\n",
            "ocp.lib": LIB_HEAD + PIN_NAMED.format(name="DM02", pin1="EN") + "#End Library\n",
            "sym-lib-table": legacy_table(("OCP Project", "ocp.lib")),
        })
        comp = next(c for c in result["components"] if c["reference"] == "U1")
        self.assertEqual(comp["lib_id"], "OCP Project:DM02")
        self.assertEqual({p["number"]: p["name"] for p in comp["pins"]}["1"], "EN")


POWER_PART = """DEF {name} U 0 40 Y Y 1 F {flag}
F0 "U" 0 0 50 H V C CNN
DRAW
X VCC 1 -300 0 100 R 50 50 1 1 W{shape}
X OUT 2 300 0 100 L 50 50 1 1 O
ENDDRAW
ENDDEF
"""


def net_of(result, ref, pin):
    for name, net in result["nets"].items():
        if any(p["component"] == ref and p["pin_number"] == pin for p in net["pins"]):
            return name
    return None


class PowerFlagInDef(unittest.TestCase):
    """A power-input pin is global when its symbol is a power symbol (`DEF … P`) or the pin is
    invisible (KiCad SCH_PIN::IsGlobalPower)."""

    def build(self, flag):
        cache = (LIB_HEAD + POWER_PART.format(name="REG", flag=flag, shape="")
                 + POWER_PART.format(name="IC", flag="N", shape=" N") + "#End Library\n")
        return analyze_files({
            "t.sch": HEAD + comp_rec("REG", "U1", 2000, 2000) + comp_rec("IC", "U2", 6000, 5000)
                     + "$EndSCHEMATC\n",
            "t-cache.lib": cache,
        })

    def test_power_flagged_part_joins_by_pin_name(self):
        result = self.build("P")
        self.assertIsNotNone(net_of(result, "U1", "1"))
        self.assertEqual(net_of(result, "U1", "1"), net_of(result, "U2", "1"))

    def test_normal_part_with_visible_pin_stays_apart(self):
        result = self.build("N")
        self.assertNotEqual(net_of(result, "U1", "1"), net_of(result, "U2", "1"))

    def test_internal_key_is_not_emitted(self):
        result = self.build("P")
        comp = next(c for c in result["components"] if c["reference"] == "U1")
        self.assertFalse([k for k in comp if k.startswith("_global")])


class CacheAgainstProjectLibrary(unittest.TestCase):
    """KiCad 10 opens a pre-table project through the rescue dialog, whose default keeps the
    cache copy of a symbol that conflicts with the project library."""

    PRO = "update=0\n[eeschema]\nversion=1\nLibDir=\n[eeschema/libraries]\nLibName1=proj\n"

    def build(self, proj_offset, proj_lib=None):
        return analyze_files({
            "t.sch": HEAD + COMP.replace("proj:R", "R") + "$EndSCHEMATC\n",
            "t-cache.lib": LIB_HEAD + RES.format(name="R").replace("300", "200") + "#End Library\n",
            "proj.lib": LIB_HEAD + (proj_lib or RES.format(name="R").replace("300", proj_offset))
                        + "#End Library\n",
            "t.pro": self.PRO,
        })

    # KiCad's check (LIB_SYMBOL::PinsConflictWith from the cache copy) runs one way: every
    # cache pin needs a library pin with the same unit, body style, position, number, name,
    # type and orientation; visibility, length and extra library pins do not count.
    def test_library_superset_is_not_a_conflict(self):
        lib = RES.format(name="R").replace("300", "200").replace(
            "ENDDRAW", "X ~ 3 100 200 0 U 50 50 1 1 P\nX ~ 4 100 -200 0 D 50 50 1 1 P\nENDDRAW")
        self.assertEqual(lib_diagnostics(self.build(None, proj_lib=lib)), [])

    def test_visibility_and_length_only_difference_is_not_a_conflict(self):
        lib = RES.format(name="R").replace("300", "200").replace(
            "50 50 1 1 P\nX ~ 2", "50 50 1 1 P N\nX ~ 2").replace("-200 0 D", "-200 100 D")
        self.assertEqual(lib_diagnostics(self.build(None, proj_lib=lib)), [])

    def test_orientation_difference_is_a_conflict(self):
        lib = RES.format(name="R").replace("300", "200").replace("200 0 U", "200 0 D")
        self.assertEqual(len(lib_diagnostics(self.build(None, proj_lib=lib))), 1)

    def test_conflicting_copy_keeps_cache_pins_and_reports_once(self):
        result = self.build("300")
        comp, got = pins(result)
        self.assertEqual(got["1"][1], round((3000 - 200) * MIL, 4))
        diags = lib_diagnostics(result)
        self.assertEqual(len(diags), 1)
        self.assertIn("proj", diags[0]["message"])
        self.assertIn("cache", diags[0]["effect"])

    def test_identical_copy_has_no_diagnostic(self):
        self.assertEqual(lib_diagnostics(self.build("200")), [])


def sheet_block(file_name, stamp="5F0A0001"):
    return ("$Sheet\nS 1000 1000 500 500\n" + f"U {stamp}\n"
            + 'F0 "Sub" 50\n' + f'F1 "{file_name}" 50\n' + "$EndSheet\n")


def sch(*records):
    return HEAD + "".join(records) + "$EndSCHEMATC\n"


def lib(*symbols):
    return LIB_HEAD + "".join(symbols) + "#End Library\n"


def write_tree(top, files):
    """Write *files* ({path below *top* with `/` separators: text})."""
    for name, text in files.items():
        path = os.path.join(top, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def analyze_tree(files, target):
    with tempfile.TemporaryDirectory() as tmp:
        write_tree(tmp, files)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, *target.split("/")))


def part(result, ref):
    return next(c for c in result["components"] if c["reference"] == ref)


def pin_xy(result, ref):
    return {p["number"]: (round(p["x"], 4), round(p["y"], 4)) for p in part(result, ref)["pins"]}


def resolution(result):
    return result["legacy_analysis_quality"]["library_resolution"]


class SheetReadAloneUsesProjectCache(unittest.TestCase):
    """KiCad 5 writes one `<root>-cache.lib` per project, named after the root schematic, with
    the symbols of every sheet (format-derived).  A sheet read on its own takes it from the
    root(s) whose sheet tree reaches the sheet."""

    PRO = "update=0\n[eeschema]\nversion=1\nLibDir=\n"
    # PART is in no built-in table: without a library it has no pins
    SUB = sch(comp_rec("PART", "U1"))
    CACHE = lib(PIN_NAMED.format(name="PART", pin1="A"))
    AT_300 = {"1": (round(3700 * MIL, 4), round(3000 * MIL, 4)),
              "2": (round(4300 * MIL, 4), round(3000 * MIL, 4))}

    def test_sub_sheet_gets_root_cache(self):
        files = {"root.sch": sch(sheet_block("sub.sch")), "root-cache.lib": self.CACHE,
                 "root.pro": self.PRO, "sub.sch": self.SUB}
        alone = analyze_tree(files, "sub.sch")
        self.assertEqual(part(alone, "U1").get("_pin_source"), "parsed_lib")
        self.assertEqual(pin_xy(alone, "U1"), self.AT_300)
        self.assertEqual(pin_xy(alone, "U1"), pin_xy(analyze_tree(files, "root.sch"), "U1"))
        self.assertTrue(resolution(alone)["cache_lib_found"])

    def test_sheet_below_another_sheet_gets_root_cache(self):
        files = {"root.sch": sch(sheet_block("mid.sch")), "root-cache.lib": self.CACHE,
                 "mid.sch": sch(sheet_block("sub.sch", "5F0A0002")), "sub.sch": self.SUB}
        self.assertEqual(pin_xy(analyze_tree(files, "sub.sch"), "U1"), self.AT_300)

    def test_sheet_named_with_backslashes_gets_root_cache(self):
        # the root finds the sheet, and the sheet read alone finds the root
        for name in ("sheets\\sub.sch", "sheets\\\\sub.sch"):
            files = {"root.sch": sch(sheet_block(name)), "root-cache.lib": self.CACHE,
                     "sheets/sub.sch": self.SUB}
            for target in ("root.sch", "sheets/sub.sch"):
                with self.subTest(name=name, target=target):
                    self.assertEqual(pin_xy(analyze_tree(files, target), "U1"), self.AT_300)

    def test_own_cache_wins(self):
        own = lib(PIN_NAMED.format(name="PART", pin1="A").replace("300", "200"))
        files = {"root.sch": sch(sheet_block("sub.sch")), "root-cache.lib": self.CACHE,
                 "sub.sch": self.SUB, "sub-cache.lib": own}
        got = pin_xy(analyze_tree(files, "sub.sch"), "U1")
        self.assertEqual(got["1"], (round(3800 * MIL, 4), round(3000 * MIL, 4)))

    def test_unreferenced_sheet_unchanged(self):
        # a cache in the folder whose root names another sheet is not this sheet's
        files = {"root.sch": sch(sheet_block("other.sch")), "root-cache.lib": self.CACHE,
                 "other.sch": sch(), "sub.sch": self.SUB}
        with_project = analyze_tree(files, "sub.sch")
        self.assertEqual(part(with_project, "U1")["pins"], [])
        alone = analyze_tree({"sub.sch": self.SUB}, "sub.sch")
        self.assertFalse(resolution(with_project)["cache_lib_found"])
        self.assertEqual(resolution(with_project), resolution(alone))
        self.assertEqual([d["message"] for d in with_project["diagnostics"]],
                         [d["message"] for d in alone["diagnostics"]])

    def test_same_named_sheet_elsewhere_is_not_the_projects(self):
        # the root uses sheets/sub.sch; the sub.sch beside the root is another file
        files = {"root.sch": sch(sheet_block("sheets/sub.sch")), "root-cache.lib": self.CACHE,
                 "sheets/sub.sch": self.SUB, "sub.sch": self.SUB}
        self.assertEqual(part(analyze_tree(files, "sub.sch"), "U1")["pins"], [])
        self.assertEqual(pin_xy(analyze_tree(files, "sheets/sub.sch"), "U1"), self.AT_300)

    def test_root_in_parent_folder(self):
        files = {"root.sch": sch(sheet_block("sheets/sub.sch")), "root-cache.lib": self.CACHE,
                 "root.pro": self.PRO, "sheets/sub.sch": self.SUB}
        self.assertEqual(pin_xy(analyze_tree(files, "sheets/sub.sch"), "U1"), self.AT_300)

    def test_root_five_folders_above_is_the_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            write_tree(tmp, {"root.sch": sch(sheet_block("1/2/3/4/5/sub.sch"),
                                             sheet_block("1/2/3/4/5/6/deep.sch", "5F0A0002")),
                             "root-cache.lib": self.CACHE,
                             "1/2/3/4/5/sub.sch": self.SUB, "1/2/3/4/5/6/deep.sch": self.SUB})
            five = os.path.join(tmp, "1", "2", "3", "4", "5")
            self.assertEqual(project.legacy_project_roots(os.path.join(five, "sub.sch")),
                             [os.path.join(tmp, "root.sch")])
            self.assertEqual(project.legacy_project_roots(os.path.join(five, "6", "deep.sch")), [])

    def test_root_without_pro(self):
        files = {"root.sch": sch(sheet_block("sub.sch")), "root-cache.lib": self.CACHE,
                 "sub.sch": self.SUB}
        alone = analyze_tree(files, "sub.sch")
        self.assertEqual(part(alone, "U1").get("_pin_source"), "parsed_lib")
        self.assertEqual(pin_xy(alone, "U1"), self.AT_300)

    def test_cache_without_its_schematic_is_no_project(self):
        files = {"gone-cache.lib": self.CACHE, "sub.sch": self.SUB}
        self.assertEqual(part(analyze_tree(files, "sub.sch"), "U1")["pins"], [])

    def test_two_roots_keep_only_agreeing_symbols(self):
        same = PIN_NAMED.format(name="PART", pin1="A")
        differs = PIN_NAMED.format(name="OTHER", pin1="A")
        files = {"a.sch": sch(sheet_block("sub.sch")), "b.sch": sch(sheet_block("sub.sch")),
                 "a-cache.lib": lib(same, differs),
                 "b-cache.lib": lib(same, differs.replace("300", "200")),
                 "sub.sch": sch(comp_rec("PART", "U1"), comp_rec("OTHER", "U2", 6000, 5000))}
        result = analyze_tree(files, "sub.sch")
        self.assertEqual(pin_xy(result, "U1"), self.AT_300)
        self.assertEqual(part(result, "U2")["pins"], [])

    def test_two_roots_report_no_cache_conflict(self):
        pro = CacheAgainstProjectLibrary.PRO
        cache = lib(RES.format(name="R").replace("300", "200"))
        files = {"a.sch": sch(sheet_block("sub.sch")), "b.sch": sch(sheet_block("sub.sch")),
                 "a-cache.lib": cache, "b-cache.lib": cache,
                 "proj.lib": lib(RES.format(name="R")), "a.pro": pro, "b.pro": pro,
                 "sub.sch": sch(COMP.replace("proj:R", "R"))}
        result = analyze_tree(files, "sub.sch")
        self.assertEqual(pin_xy(result, "R1")["1"][1], round((3000 - 200) * MIL, 4))
        self.assertEqual(lib_diagnostics(result), [])

    def test_cache_conflict_follows_the_project(self):
        # the root's cache and the root's `.pro` library disagree on R, as in
        # CacheAgainstProjectLibrary; the sheet read alone reports it as the root does
        files = {"root.sch": sch(sheet_block("sub.sch")),
                 "root-cache.lib": lib(RES.format(name="R").replace("300", "200")),
                 "proj.lib": lib(RES.format(name="R")),
                 "root.pro": CacheAgainstProjectLibrary.PRO,
                 "sub.sch": sch(COMP.replace("proj:R", "R"))}
        alone = analyze_tree(files, "sub.sch")
        self.assertEqual(pin_xy(alone, "R1")["1"][1], round((3000 - 200) * MIL, 4))
        diags = lib_diagnostics(alone)
        self.assertEqual(len(diags), 1)
        self.assertIn("proj", diags[0]["message"])
        self.assertEqual([d["message"] for d in diags],
                         [d["message"] for d in lib_diagnostics(analyze_tree(files, "root.sch"))])


class SymbolTheProjectCacheLacks(unittest.TestCase):
    """A sheet read on its own with a project's cache is read as that project's root is: a
    symbol the cache does not hold is looked up as `nick:name` in the `sym-lib-table` beside
    the root and in the built-in table, and nowhere else.  The libraries beside the sheet
    (its `LIBS:` lines, a bare name in a table, a table in its own folder) are not searched,
    so the part is left without pins and named in a diagnostic; the same sheet with no
    project around it takes its pins from them."""

    ROOT = {"root.sch": sch(sheet_block("sub.sch")),
            "root-cache.lib": lib(PIN_NAMED.format(name="ELSE", pin1="A"))}
    PART_LIB = lib(PIN_NAMED.format(name="PART", pin1="A"))
    TABLE = TABLE.format(uri="${KIPRJMOD}/proj.lib")

    def check_left_without_pins(self, files, target, nick):
        alone = analyze_tree(files, target)
        self.assertEqual(part(alone, "U1")["pins"], [])
        self.assertEqual(part(analyze_tree(files, "root.sch"), "U1")["pins"], [])
        diags = lib_diagnostics(alone)
        self.assertEqual([d["message"] for d in diags],
                         [f"library '{nick}': 1 placed symbol(s) not available to the analyzer (U1)"])
        self.assertEqual(diags[0]["effect"], "no pins; the part is left unconnected")
        without_project = {name: text for name, text in files.items() if name not in self.ROOT}
        self.assertEqual(len(part(analyze_tree(without_project, target), "U1")["pins"]), 2)

    def test_libs_library_beside_the_sheet_is_not_searched(self):
        sub = HEAD.replace("EELAYER 30 0", "LIBS:mylib\nEELAYER 30 0") + comp_rec("PART", "U1")
        self.check_left_without_pins(
            {**self.ROOT, "sub.sch": sub + "$EndSCHEMATC\n", "mylib.lib": self.PART_LIB},
            "sub.sch", "(unqualified)")

    def test_bare_name_is_not_looked_up_in_the_table(self):
        self.check_left_without_pins(
            {**self.ROOT, "sub.sch": sch(comp_rec("PART", "U1")), "proj.lib": self.PART_LIB,
             "sym-lib-table": self.TABLE},
            "sub.sch", "(unqualified)")

    def test_table_in_the_sheets_own_folder_is_not_read(self):
        self.check_left_without_pins(
            {"root.sch": sch(sheet_block("sheets/sub.sch")),
             "root-cache.lib": self.ROOT["root-cache.lib"],
             "sheets/sub.sch": sch(comp_rec("proj:PART", "U1")),
             "sheets/proj.lib": self.PART_LIB, "sheets/sym-lib-table": self.TABLE},
            "sheets/sub.sch", "proj")

    def test_table_beside_the_root_serves_its_nickname(self):
        files = {"root.sch": sch(sheet_block("sheets/sub.sch")),
                 "root-cache.lib": self.ROOT["root-cache.lib"],
                 "sheets/sub.sch": sch(comp_rec("proj:PART", "U1")),
                 "proj.lib": self.PART_LIB, "sym-lib-table": self.TABLE}
        alone = analyze_tree(files, "sheets/sub.sch")
        self.assertEqual(len(part(alone, "U1")["pins"]), 2)
        self.assertEqual(pin_xy(alone, "U1"), pin_xy(analyze_tree(files, "root.sch"), "U1"))
        self.assertEqual(lib_diagnostics(alone), [])


class FolderLibrary(unittest.TestCase):
    """A library nickname the project's sym-lib-table has no row for is read from
    `<nickname>.lib` in the folder the table is read from: beside the schematic, or beside
    the root whose cache a sheet read on its own takes (format-derived; KiCad itself would
    look in the user's global table, which is not part of the project).  The cache copy of a
    symbol and a table row for the nickname both come first."""

    LIB = lib(PIN_NAMED.format(name="PART", pin1="A"))
    LIB_AT_200 = lib(PIN_NAMED.format(name="PART", pin1="A").replace("300", "200"))
    ELSE = lib(PIN_NAMED.format(name="ELSE", pin1="A"))
    SHEET = sch(comp_rec("mylib:PART", "U1"))
    AT_300 = SheetReadAloneUsesProjectCache.AT_300
    AT_200 = {"1": (round(3800 * MIL, 4), round(3000 * MIL, 4)),
              "2": (round(4200 * MIL, 4), round(3000 * MIL, 4))}

    def test_nickname_without_row_reads_sibling_lib(self):
        settings = {
            "project cache": {"t-cache.lib": self.ELSE},
            "table naming other libraries": {"other.lib": self.ELSE,
                                             "sym-lib-table": legacy_table(("other", "other.lib"))},
            "neither": {},
        }
        for label, extra in settings.items():
            with self.subTest(label):
                result = analyze_tree({"t.sch": self.SHEET, "mylib.lib": self.LIB, **extra}, "t.sch")
                self.assertEqual(part(result, "U1").get("_pin_source"), "parsed_lib")
                self.assertEqual(pin_xy(result, "U1"), self.AT_300)
                self.assertEqual(lib_diagnostics(result), [])

    def test_cache_definition_wins(self):
        # KiCad 5 caches name the copy mylib_PART; early ones wrote mylib:PART
        for cache_name in ("mylib_PART", "mylib:PART"):
            with self.subTest(cache_name):
                cache = lib(PIN_NAMED.format(name=cache_name, pin1="A").replace("300", "200"))
                result = analyze_tree({"t.sch": self.SHEET, "t-cache.lib": cache,
                                       "mylib.lib": self.LIB}, "t.sch")
                self.assertEqual(pin_xy(result, "U1"), self.AT_200)

    def test_sibling_lib_comes_before_a_cache_copy_under_the_bare_name(self):
        # the cache's PART serves mylib:PART when nothing else does; the library of that nickname
        # wins over it
        cache = lib(PIN_NAMED.format(name="PART", pin1="A").replace("300", "200"))
        files = {"t.sch": self.SHEET, "t-cache.lib": cache}
        self.assertEqual(pin_xy(analyze_tree(files, "t.sch"), "U1"), self.AT_200)
        result = analyze_tree({**files, "mylib.lib": self.LIB}, "t.sch")
        self.assertEqual(part(result, "U1").get("_pin_source"), "parsed_lib")
        self.assertEqual(pin_xy(result, "U1"), self.AT_300)

    def test_sibling_lib_comes_before_a_cache_suffix_match(self):
        # without mylib.lib the part is matched to the cache's OLIMEX_IC_PART by its name's tail
        cache = lib(PIN_NAMED.format(name="OLIMEX_IC_PART", pin1="A").replace("300", "200"))
        files = {"t.sch": self.SHEET, "t-cache.lib": cache}
        self.assertEqual(part(analyze_tree(files, "t.sch"), "U1").get("_pin_source"), "suffix_match")
        result = analyze_tree({**files, "mylib.lib": self.LIB}, "t.sch")
        self.assertEqual(part(result, "U1").get("_pin_source"), "parsed_lib")
        self.assertEqual(pin_xy(result, "U1"), self.AT_300)

    def test_unused_nickname_lib_not_loaded(self):
        files = {"t.sch": self.SHEET, "t-cache.lib": self.ELSE, "mylib.lib": self.LIB}
        used_only = resolution(analyze_tree(files, "t.sch"))["parsed_lib_count"]
        with_unused = analyze_tree({**files, "unused.lib": self.ELSE}, "t.sch")
        self.assertEqual(resolution(with_unused)["parsed_lib_count"], used_only)

    def test_used_nickname_lib_is_counted(self):
        table = {"other.lib": self.ELSE, "sym-lib-table": legacy_table(("other", "other.lib"))}
        for label, extra in (("project cache", {"t-cache.lib": self.ELSE}), ("table", table),
                             ("neither", {})):
            with self.subTest(label):
                files = {"t.sch": self.SHEET, **extra}
                without = resolution(analyze_tree(files, "t.sch"))["parsed_lib_count"]
                with_lib = resolution(analyze_tree({**files, "mylib.lib": self.LIB}, "t.sch"))
                self.assertEqual(with_lib["parsed_lib_count"], without + 1)

    def test_row_of_another_type_keeps_the_nickname(self):
        table = ('(sym_lib_table\n  (lib (name "mylib")(type "KiCad")'
                 '(uri "${KIPRJMOD}/mylib.kicad_sym")(options "")(descr ""))\n)\n')
        result = analyze_tree({"t.sch": self.SHEET, "mylib.lib": self.LIB,
                               "sym-lib-table": table}, "t.sch")
        self.assertEqual(part(result, "U1")["pins"], [])

    def test_row_with_a_missing_file_keeps_the_nickname(self):
        rows = {"alone": [("mylib", "elsewhere/mylib.lib")],
                "beside a row that loads": [("other", "other.lib"), ("mylib", "elsewhere/mylib.lib")]}
        for label, entries in rows.items():
            with self.subTest(label):
                result = analyze_tree({"t.sch": self.SHEET, "mylib.lib": self.LIB,
                                       "other.lib": self.ELSE,
                                       "sym-lib-table": legacy_table(*entries)}, "t.sch")
                self.assertEqual(part(result, "U1")["pins"], [])
                self.assertIn("'mylib'", lib_diagnostics(result)[0]["message"])

    def test_cache_named_nickname_is_not_read(self):
        # old-cache.lib is another project's symbol cache, not a library
        files = {"t.sch": sch(comp_rec("old-cache:PART", "U1")), "t-cache.lib": self.ELSE}
        without = analyze_tree(files, "t.sch")
        result = analyze_tree({**files, "old-cache.lib": self.LIB}, "t.sch")
        self.assertEqual(part(result, "U1")["pins"], [])
        self.assertEqual(resolution(result), resolution(without))

    def test_nickname_with_a_path_separator_is_not_read(self):
        files = {"up.lib": self.LIB, "sub/t.sch": sch(comp_rec("../up:PART", "U1"))}
        self.assertEqual(part(analyze_tree(files, "sub/t.sch"), "U1")["pins"], [])

    # A sheet read on its own with its root's cache: the folder is the root's, as for the table.
    ROOT = {"root.sch": sch(sheet_block("sheets/sub.sch")), "root-cache.lib": ELSE,
            "sheets/sub.sch": SHEET}

    def test_nickname_too_long_for_a_file_name_is_no_library(self):
        # `<nickname>.lib` is longer than any file name: the part stays without pins and the
        # analysis ends as for any other library that is not there
        long_nick = "n" * 300
        result = analyze_tree({"t.sch": sch(comp_rec(f"{long_nick}:PART", "U1"))}, "t.sch")
        self.assertEqual(part(result, "U1").get("pins") or [], [])
        self.assertEqual([d["effect"] for d in lib_diagnostics(result)],
                         ["no pins; the part is left unconnected"])

    def test_sheet_read_through_its_root_reads_the_lib_beside_the_root(self):
        files = {**self.ROOT, "mylib.lib": self.LIB}
        alone = analyze_tree(files, "sheets/sub.sch")
        self.assertEqual(part(alone, "U1").get("_pin_source"), "parsed_lib")
        self.assertEqual(pin_xy(alone, "U1"), self.AT_300)
        self.assertEqual(pin_xy(alone, "U1"), pin_xy(analyze_tree(files, "root.sch"), "U1"))

    def test_lib_beside_the_sheet_only_is_not_read_through_its_root(self):
        files = {**self.ROOT, "sheets/mylib.lib": self.LIB}
        self.assertEqual(part(analyze_tree(files, "sheets/sub.sch"), "U1")["pins"], [])
        self.assertEqual(part(analyze_tree(files, "root.sch"), "U1")["pins"], [])
        # the same sheet with no project around it takes the library beside it
        without_project = {name: text for name, text in files.items() if name.startswith("sheets/")}
        self.assertEqual(pin_xy(analyze_tree(without_project, "sheets/sub.sch"), "U1"), self.AT_300)

    def test_root_cache_definition_wins_for_a_sheet_read_alone(self):
        cache = lib(PIN_NAMED.format(name="mylib_PART", pin1="A").replace("300", "200"))
        files = {**self.ROOT, "root-cache.lib": cache, "mylib.lib": self.LIB}
        self.assertEqual(pin_xy(analyze_tree(files, "sheets/sub.sch"), "U1"), self.AT_200)

    def test_table_row_beside_the_root_keeps_the_nickname_for_a_sheet_read_alone(self):
        files = {**self.ROOT, "mylib.lib": self.LIB,
                 "sym-lib-table": legacy_table(("mylib", "elsewhere/mylib.lib"))}
        alone = analyze_tree(files, "sheets/sub.sch")
        self.assertEqual(part(alone, "U1")["pins"], [])
        self.assertIn("'mylib'", lib_diagnostics(alone)[0]["message"])

    def test_two_roots_read_the_lib_beside_the_nearer_root(self):
        # as the sym-lib-table: the first root's folder, and the nearer root comes first
        files = {"far.sch": sch(sheet_block("mid/sheets/sub.sch")), "far-cache.lib": self.ELSE,
                 "mid/near.sch": sch(sheet_block("sheets/sub.sch")), "mid/near-cache.lib": self.ELSE,
                 "mid/sheets/sub.sch": self.SHEET}
        near = analyze_tree({**files, "mid/mylib.lib": self.LIB, "mylib.lib": self.LIB_AT_200},
                            "mid/sheets/sub.sch")
        self.assertEqual(pin_xy(near, "U1"), self.AT_300)
        far_only = analyze_tree({**files, "mylib.lib": self.LIB_AT_200}, "mid/sheets/sub.sch")
        self.assertEqual(part(far_only, "U1")["pins"], [])


class LegacySheetRefs(unittest.TestCase):
    """The sheet files a KiCad 5 schematic names: in each `$Sheet` block the last `F1` field
    ending in `.sch`, relative to the schematic's folder (format-derived)."""

    def refs(self, tmp, text):
        path = os.path.join(tmp, "root.sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path, project._sheet_file_refs(path, text)

    def test_matches_reader_sheet_list(self):
        blocks = (sheet_block("plain.sch", "5F0A0001")
                  + sheet_block("two words.sch", "5F0A0002")
                  + sheet_block("sheets/below.sch", "5F0A0003")
                  + sheet_block("  padded.sch ", "5F0A0004")
                  + sheet_block('quo\\"te.sch', "5F0A0005")
                  + sheet_block("missing.sch", "5F0A0006")
                  + sheet_block("first.sch", "5F0A0007").replace(
                      "$EndSheet", 'F1 "second.sch" 50\n$EndSheet')
                  + sheet_block("notes.txt", "5F0A0008")
                  + sheet_block("sheets\\back.sch", "5F0A0009")
                  + sheet_block("sheets\\\\twice.sch", "5F0A000A"))
        on_disk = ["plain.sch", "two words.sch", "sheets/below.sch", "padded.sch",
                   "first.sch", "second.sch", "notes.txt", "sheets/back.sch", "sheets/twice.sch"]
        absent = {"missing.sch"}
        if os.name == "nt":   # a quote cannot be in a Windows file name
            absent.add('quo"te.sch')
        else:
            on_disk.append('quo"te.sch')
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            write_tree(tmp, {name: sch() for name in on_disk})
            path, refs = self.refs(tmp, sch(blocks))
            read = {os.path.normcase(p) for p, _stamp, _name in
                    legacy_reader._parse_legacy_single_sheet(path)[5]}
            self.assertEqual(len(read), len(on_disk) - 2)   # not first.sch, not notes.txt
            self.assertEqual({r for r in refs if os.path.isfile(r)}, read)
            # the reader leaves out a file that does not exist; the refs still name it
            self.assertEqual({os.path.basename(r) for r in refs if not os.path.isfile(r)}, absent)

    def test_backslash_in_sheet_name_is_a_separator(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            _path, refs = self.refs(tmp, sch(sheet_block("sheets\\below.sch")))
            self.assertEqual(refs, {os.path.normcase(os.path.join(tmp, "sheets", "below.sch"))})

    def test_kicad_6_file_reads_sheetfile_properties_only(self):
        text = '(kicad_sch (sheet (property "Sheetfile" "a.kicad_sch")))\n' + sheet_block("b.sch")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            _path, refs = self.refs(tmp, text)
            self.assertEqual(refs, {os.path.normcase(os.path.join(tmp, "a.kicad_sch"))})


if __name__ == "__main__":
    unittest.main()
