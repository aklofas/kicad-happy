"""Text variables in labels and sheet pins are resolved on the sheet instance that holds them,
as KiCad names the nets, and ``${#}`` follows the page numbers KiCad 10 settles on load.
Expected nets and values are kicad-cli 10.0.8 netlist exports of the same files (10.0.9 gives
the same), unless a test says otherwise."""
import json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_schematic  # noqa: E402

LIB = ('(lib_symbols (symbol "Device:R" (pin_numbers (hide yes)) (pin_names (offset 0)) (in_bom yes)'
       ' (on_board yes) (property "Reference" "R" (at 0 0 0)) (property "Value" "R" (at 0 0 0))'
       ' (property "Footprint" "" (at 0 0 0)) (property "Datasheet" "" (at 0 0 0))'
       ' (symbol "R_1_1"'
       ' (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))'
       ' (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2")))))')
ROOT_PAGE = ' (sheet_instances (path "/" (page "1")))'


class _Ids:
    def __init__(self):
        self.n = 5000

    def __call__(self, n=None):
        if n is None:
            self.n += 1
            n = self.n
        return f"00000000-0000-4000-8000-{n:012d}"


def _resistor(u, ref, x, instances, project, value="1k", y=50):
    """A resistor at (x, y): pin 1 at (x, y - 3.81), pin 2 at (x, y + 3.81)."""
    inst = " ".join(f'(path "{p}" (reference "{r}") (unit 1))' for p, r in instances)
    return (f'(symbol (lib_id "Device:R") (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (dnp no) (uuid "{u()}") (property "Reference" "{ref}" (at {x} {y} 0))'
            f' (property "Value" "{value}" (at {x} {y + 2} 0)) (property "Footprint" "" (at {x} {y} 0))'
            f' (property "Datasheet" "" (at {x} {y} 0))'
            f' (pin "1" (uuid "{u()}")) (pin "2" (uuid "{u()}"))'
            f' (instances (project "{project}" {inst})))')


def _wire(u, x1, y1, x2, y2):
    return f'(wire (pts (xy {x1} {y1}) (xy {x2} {y2})) (stroke (width 0) (type default)) (uuid "{u()}"))'


def _label(u, kind, name, x, y):
    shape = "" if kind == "label" else " (shape input)"
    return f'({kind} "{name}"{shape} (at {x} {y} 0) (effects (font (size 1.27 1.27))) (uuid "{u()}"))'


def _pin1(u, kind, name, x, y=50):
    """A wire from pin 1 of the resistor at (x, y) to a label."""
    return _wire(u, x, y - 3.81, x + 10, y - 3.81) + " " + _label(u, kind, name, x + 10, y - 3.81)


def _pin2(u, kind, name, x, y=50):
    return _wire(u, x, y + 3.81, x + 10, y + 3.81) + " " + _label(u, kind, name, x + 10, y + 3.81)


def _sheet(u, uuid, name, fname, y, project, parent_path, page, pins=(), fields=(), paths=None):
    """A sheet block at (140, y); *pins* are (name, y) on its left edge.  *page* None writes an
    instance with no page; *paths* replaces the instance list with (path, page) pairs."""
    ps = " ".join(f'(pin "{n}" input (at 140 {py} 180) (effects (font (size 1.27 1.27))) (uuid "{u()}"))'
                  for n, py in pins)
    extra = " ".join(f'(property "{k}" "{v}" (at 140 {y} 0))' for k, v in fields)
    paths = paths if paths is not None else [(parent_path, page)]
    inst = " ".join(f'(path "{p}"' + (f' (page "{pg}")' if pg is not None else "") + ")"
                    for p, pg in paths)
    return (f'(sheet (at 140 {y}) (size 20 10) (stroke (width 0) (type solid)) (fill (color 0 0 0 0))'
            f' (uuid "{uuid}") (property "Sheetname" "{name}" (at 140 {y - 1} 0)) {extra}'
            f' (property "Sheetfile" "{fname}" (at 140 {y + 11} 0)) {ps}'
            f' (instances (project "{project}" {inst})))')


def _sch(uuid, body, tail=ROOT_PAGE):
    return (f'(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0")'
            f' (uuid "{uuid}") (paper "A4") {LIB} {" ".join(body)}{tail})\n')


def _pro(name, **extra):
    return json.dumps({"meta": {"filename": f"{name}.kicad_pro", "version": 3},
                       "schematic": extra.pop("schematic", {}), **extra}) + "\n"


def _analyze(files, root, **kwargs):
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_schematic(os.path.join(tmp, root), **kwargs)


def _leaf(name):
    """A net's name without its sheet path; "" for a net with no label."""
    if name.startswith(("__unnamed", "unconnected-(", "Net-(")):
        return ""
    return name.rsplit("/", 1)[-1]


def _nets(result):
    return {(_leaf(name), " ".join(sorted(f"{p['component']}.{p['pin_number']}" for p in net["pins"])))
            for name, net in result["nets"].items()}


def _kicad(nets):
    return {(_leaf(name), " ".join(sorted(pins.split()))) for name, pins in nets.items()}


def _values(result):
    return {c["reference"]: c["value"] for c in result["components"]}


# ---------------------------------------------------------------------------
# Three instances of one sheet: pages 2, 3 and none
# ---------------------------------------------------------------------------

def pages_project():
    u = _Ids()
    P, FR = "pg", u(201)
    root = []
    for i, (su, name, page, y) in enumerate(((u(211), "chA", "2", 41.19), (u(212), "chB", "3", 91.19),
                                             (u(213), "chC", None, 141.19))):
        ref, yy = f"R{i + 1}", y + 8.81
        root += [_resistor(u, ref, 110, [(f"/{FR}", ref)], P, y=yy),
                 _wire(u, 110, yy - 3.81, 140, yy - 3.81), _pin2(u, "global_label", "SIG", 110, yy),
                 _sheet(u, su, name, "ch.kicad_sch", y, P, f"/{FR}", page, pins=[("IN_${#}", yy - 3.81)])]
    root += [_resistor(u, "R9", 50, [(f"/{FR}", "R9")], P, value="pg${#}of${##}"),
             _pin1(u, "label", "ROOT_${#}", 50), _pin2(u, "global_label", "SIG", 50)]

    def refs(n):
        return [(f"/{FR}/{u(210 + k)}", f"R{n}{k}") for k in (1, 2, 3)]

    child = [_resistor(u, "R?", 50, refs(1), P, value="OUT${#}_L"),
             _wire(u, 50, 46.19, 60, 46.19), _label(u, "hierarchical_label", "IN_${#}", 60, 46.19),
             _pin2(u, "global_label", "LDOO_${#}", 50),
             _resistor(u, "R?", 80, refs(2), P),
             _pin1(u, "label", "LOC_${#}", 80), _pin2(u, "global_label", "G_${SHEETNAME}", 80),
             _resistor(u, "R?", 110, refs(3), P),
             _pin1(u, "global_label", "CNT_${##}", 110), _pin2(u, "global_label", "SIG", 110)]
    return {"pg.kicad_sch": _sch(FR, root), "ch.kicad_sch": _sch(u(202), child),
            "pg.kicad_pro": _pro(P)}


PAGES_NETS = {
    "/ROOT_1": "R9.1",
    "/chA/IN_2": "R1.1 R11.1", "/chA/LOC_2": "R21.1",
    "/chB/IN_3": "R12.1 R2.1", "/chB/LOC_3": "R22.1",
    "/chC/IN_4": "R13.1 R3.1", "/chC/LOC_4": "R23.1",
    "CNT_4": "R31.1 R32.1 R33.1",
    "G_chA": "R21.2", "G_chB": "R22.2", "G_chC": "R23.2",
    "LDOO_2": "R11.2", "LDOO_3": "R12.2", "LDOO_4": "R13.2",
    "SIG": "R1.2 R2.2 R3.2 R31.2 R32.2 R33.2 R9.2",
}
PAGES_VALUES = {"R9": "pg1of4", "R11": "OUT2_L", "R12": "OUT3_L", "R13": "OUT4_L"}
# kicad-cli on ch.kicad_sch alone: page 1 of 1, the root sheet is "Root"
PAGES_CHILD_ALONE_NETS = {
    "/IN_1": "R11.1", "/LOC_1": "R21.1", "CNT_1": "R31.1", "G_Root": "R21.2", "LDOO_1": "R11.2",
    "SIG": "R31.2",
}


class RepeatedSheetPagesTest(unittest.TestCase):

    def test_each_instance_names_its_own_nets(self):
        result = _analyze(pages_project(), "pg.kicad_sch")
        self.assertEqual(_nets(result), _kicad(PAGES_NETS))

    def test_page_tokens_in_values(self):
        values = _values(_analyze(pages_project(), "pg.kicad_sch"))
        self.assertEqual({ref: values[ref] for ref in PAGES_VALUES}, PAGES_VALUES)

    def test_sheet_read_alone_is_page_one_of_one(self):
        result = _analyze(pages_project(), "ch.kicad_sch", no_hierarchy=True)
        self.assertEqual(_nets(result), _kicad(PAGES_CHILD_ALONE_NETS))
        self.assertEqual(_values(result)["R11"], "OUT1_L")

    def test_no_internal_key_in_the_output(self):
        result = _analyze(pages_project(), "pg.kicad_sch")

        def keys(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    yield key
                    yield from keys(value)
            elif isinstance(node, list):
                for item in node:
                    yield from keys(item)

        self.assertNotIn("inst_path", set(keys(result)))

    def test_directive_label_keeps_its_text(self):
        """Guard: a directive label names no net in KiCad; its text is left as written."""
        files = pages_project()
        flag = ('(directive_label "D_${#}" (shape round) (at 60 46.19 0)'
                ' (effects (font (size 1.27 1.27))) (uuid "00000000-0000-4000-8000-000000000299"))')
        files["pg.kicad_sch"] = files["pg.kicad_sch"].replace(ROOT_PAGE, " " + flag + ROOT_PAGE)
        result = _analyze(files, "pg.kicad_sch")
        self.assertEqual([lbl["name"] for lbl in result["labels"] if lbl["type"] == "directive_label"],
                         ["D_${#}"])

    def test_text_annotations_keep_their_tokens(self):
        """Guard: only labels, sheet pins and symbol fields are expanded."""
        files = pages_project()
        note = '(text "page ${#} of ${##}" (at 20 20 0) (effects (font (size 1.27 1.27))))'
        files["pg.kicad_sch"] = files["pg.kicad_sch"].replace(ROOT_PAGE, " " + note + ROOT_PAGE)
        result = _analyze(files, "pg.kicad_sch")
        self.assertIn("page ${#} of ${##}", json.dumps(result["text_annotations"]))


# ---------------------------------------------------------------------------
# Page numbers as KiCad 10 repairs them on load
# ---------------------------------------------------------------------------

def _paged_project(name, pages, root_page="1", version=None, listed=None, full_paths=False):
    """A root with one instance of ch.kicad_sch per entry of *pages*, top to bottom; the child's
    resistor R1<i>1 has pin 2 on the global label LDOO_${#}.  *listed* replaces the root's
    (sheet_instances) entries with (sheet index or None for the root, page), their paths
    written as KiCad 6 did ("/", "/<sheet>") or, with *full_paths*, with the root's uuid in
    front; *version* is the file format version of both files."""
    u = _Ids()
    FR = u(301)
    # the sheet uuids are not in position order
    ids = [u(390 - 7 * i % 60) for i in range(len(pages))]
    root = [_sheet(u, su, f"k{i}", "ch.kicad_sch", 20 + 20 * i, name, f"/{FR}", page)
            for i, (su, page) in enumerate(zip(ids, pages))]
    root += [_resistor(u, "R9", 50, [(f"/{FR}", "R9")], name, value="pg${#}of${##}"),
             _pin2(u, "global_label", "SIG", 50)]
    child = [_resistor(u, "R?", 50, [(f"/{FR}/{su}", f"R1{i}1") for i, su in enumerate(ids)], name),
             _pin2(u, "global_label", "LDOO_${#}", 50), _pin1(u, "global_label", "SIG", 50)]
    tail = f' (sheet_instances (path "/" (page "{root_page}")))' if root_page is not None else ""
    if listed is not None:
        front = f"/{FR}" if full_paths else ""
        paths = [(front + (f"/{ids[i]}" if i is not None else "")) or "/" for i, _page in listed]
        tail = " (sheet_instances " + " ".join(
            f'(path "{path}" (page "{page}"))' for path, (_i, page) in zip(paths, listed)) + ")"
    files = {f"{name}.kicad_sch": _sch(FR, root, tail), "ch.kicad_sch": _sch(u(302), child, "")}
    if version is not None:
        files = {fn: text.replace("(version 20250114)", f"(version {version})")
                 for fn, text in files.items()}
    return dict(files, **{f"{name}.kicad_pro": _pro(name)})


def _pages_shown(result):
    """Sheet index -> the page its LDOO_${#} label shows; "root" -> the root's page / count."""
    shown = {"root": _values(result)["R9"]}
    for name, net in result["nets"].items():
        if name.startswith("LDOO_"):
            for pin in net["pins"]:
                shown[int(pin["component"][2:-1])] = name[len("LDOO_"):]
    return shown


def _kicad6_project(listed):
    """KiCad 6 format: three instances of ch.kicad_sch (kA, kB, kC top to bottom); pages only
    in the root's (sheet_instances), *listed* being its (sheet index or None for the root, page)
    entries."""
    u = _Ids()
    FR, ids = u(701), [u(713), u(711), u(712)]

    def sym(uid, ref, x, value="1k"):
        return (f'(symbol (lib_id "Device:R") (at {x} 50 0) (unit 1) (in_bom yes) (on_board yes)'
                f' (uuid "{uid}") (property "Reference" "{ref}" (id 0) (at {x} 50 0))'
                f' (property "Value" "{value}" (id 1) (at {x} 52 0))'
                f' (property "Footprint" "" (id 2) (at {x} 50 0))'
                f' (property "Datasheet" "" (id 3) (at {x} 50 0))'
                f' (pin "1" (uuid "{u()}")) (pin "2" (uuid "{u()}")))')

    def block(uid, name, y):
        return (f'(sheet (at 140 {y}) (size 20 10) (stroke (width 0) (type solid))'
                f' (fill (color 0 0 0 0)) (uuid "{uid}")'
                f' (property "Sheet name" "{name}" (id 0) (at 140 {y - 1} 0))'
                f' (property "Sheet file" "ch.kicad_sch" (id 1) (at 140 {y + 11} 0)))')

    r9, c1 = u(), u()
    root = [block(ids[0], "kA", 20), block(ids[1], "kB", 40), block(ids[2], "kC", 60),
            sym(r9, "R9", 50, "pg${#}of${##}"), _pin2(u, "global_label", "SIG", 50)]
    child = [sym(c1, "R?", 50), _pin2(u, "global_label", "LDOO_${#}", 50),
             _pin1(u, "global_label", "SIG", 50)]
    entries = " ".join(f'(path "/{ids[i] if i is not None else ""}" (page "{page}"))'
                       for i, page in listed)
    symbols = [f'(path "/{r9}" (reference "R9") (unit 1) (value "pg${{#}}of${{##}}") (footprint ""))']
    symbols += [f'(path "/{su}/{c1}" (reference "R1{i}1") (unit 1) (value "1k") (footprint ""))'
                for i, su in enumerate(ids)]
    head = '(kicad_sch (version 20211123) (generator eeschema) (uuid "{}") (paper "A4") {} {}'
    return {"pg6.kicad_sch": head.format(FR, LIB, " ".join(root))
            + f' (sheet_instances {entries}) (symbol_instances {" ".join(symbols)}))\n',
            "ch.kicad_sch": head.format(u(702), LIB, " ".join(child)) + ")\n",
            "pg6.kicad_pro": _pro("pg6")}


def _nested_project():
    """root (page 1) -> mid twice (mA page 5, mB page 2) -> leaf in each (page 3 below mA, none
    below mB)."""
    u = _Ids()
    P, FR, MA, MB, LF = "pgnest", u(601), u(611), u(612), u(613)
    root = [_sheet(u, MA, "mA", "mid.kicad_sch", 20, P, f"/{FR}", "5"),
            _sheet(u, MB, "mB", "mid.kicad_sch", 60, P, f"/{FR}", "2"),
            _resistor(u, "R9", 50, [(f"/{FR}", "R9")], P, value="pg${#}of${##}"),
            _pin2(u, "global_label", "SIG", 50)]
    mid = [_sheet(u, LF, "lf", "leaf.kicad_sch", 20, P, None, None,
                  paths=[(f"/{FR}/{MA}", "3"), (f"/{FR}/{MB}", None)]),
           _resistor(u, "R?", 50, [(f"/{FR}/{MA}", "R21"), (f"/{FR}/{MB}", "R22")], P),
           _pin1(u, "global_label", "MID_${#}", 50), _pin2(u, "global_label", "SIG", 50)]
    leaf = [_resistor(u, "R?", 50, [(f"/{FR}/{MA}/{LF}", "R31"), (f"/{FR}/{MB}/{LF}", "R32")], P),
            _pin1(u, "global_label", "LEAF_${#}", 50), _pin2(u, "global_label", "SIG", 50)]
    return {"pgnest.kicad_sch": _sch(FR, root), "mid.kicad_sch": _sch(u(602), mid, ""),
            "leaf.kicad_sch": _sch(u(603), leaf, ""), "pgnest.kicad_pro": _pro(P)}


class PageNumberRepairTest(unittest.TestCase):
    """SCH_SHEET_LIST::RepairPageNumbers (KiCad 10.0.5 and later): the first sheet in page order
    keeps a number; a sheet with none, or with one already taken, gets the lowest free integer."""

    def shown(self, pages, **kwargs):
        return _pages_shown(_analyze(_paged_project("pgx", pages, **kwargs), "pgx.kicad_sch"))

    def test_missing_and_repeated_pages(self):
        # the root keeps 1; the first "3" in sheet order keeps it; negative and zero pages stand
        self.assertEqual(self.shown([None, "3", "3", "0", "-2", "3"]),
                         {"root": "pg1of7", 0: "5", 1: "3", 2: "2", 3: "0", 4: "-2", 5: "4"})

    def test_a_sheet_that_repeats_the_roots_page(self):
        self.assertEqual(self.shown(["1", "3", "3", None, "A", None, "1.1"]),
                         {"root": "pg1of8", 0: "2", 1: "3", 2: "4", 3: "5", 4: "A", 5: "6", 6: "1.1"})
        self.assertEqual(self.shown(["2", "1", None], root_page="2"),
                         {"root": "pg2of4", 0: "3", 1: "1", 2: "4"})

    def test_text_pages(self):
        # text pages sort after the sheets with no page, case-sensitive with numbers by value;
        # an empty page is "#" and blanks are dropped (the sheet block parser)
        self.assertEqual(
            self.shown(["B", "a", "B", "a", None, "A10", "A9", "A9", "", " 7 "]),
            {"root": "pg1of11", 0: "B", 1: "a", 2: "4", 3: "5", 4: "2", 5: "A10", 6: "A9", 7: "3",
             8: "#", 9: "7"})

    def test_no_page_anywhere_counts_in_sheet_order(self):
        # SCH_SHEET_LIST::SetInitialPageNumbers
        self.assertEqual(self.shown([None, None, None], root_page=None),
                         {"root": "pg1of4", 0: "2", 1: "3", 2: "4"})

    def test_page_belongs_to_the_instance_path(self):
        result = _analyze(_nested_project(), "pgnest.kicad_sch")
        self.assertEqual(_nets(result), _kicad({
            "LEAF_3": "R31.1", "LEAF_4": "R32.1", "MID_2": "R22.1", "MID_5": "R21.1",
            "SIG": "R21.2 R22.2 R31.2 R32.2 R9.2", "unconnected-(R9-Pad1)": "R9.1"}))
        self.assertEqual(_values(result)["R9"], "pg1of5")

    def test_kicad6_root_lists_the_pages(self):
        result = _analyze(_kicad6_project([(None, "5"), (1, "9")]), "pg6.kicad_sch")
        self.assertEqual(_pages_shown(result), {"root": "pg5of4", 0: "1", 1: "9", 2: "2"})

    def test_kicad6_pages_are_repaired_in_sheet_order(self):
        # KiCad applies a KiCad 6 root's page list after it has ordered the sheets, so the
        # sheet with no entry is served before the second "7"
        result = _analyze(_kicad6_project([(None, "1"), (0, "7"), (2, "7")]), "pg6.kicad_sch")
        self.assertEqual(_pages_shown(result), {"root": "pg1of4", 0: "7", 1: "2", 2: "3"})

    def test_root_page_list_by_file_version(self):
        """A root's (sheet_instances) entry sets the page of the sheet whose full path it
        equals.  KiCad puts the root's uuid in front of a listed path only in a file older
        than 20221002; from 20221110 the entry "/" is the root's own page.
        (SCH_IO_KICAD_SEXPR_PARSER::parseSchSheetInstances, SCH_SHEET_LIST::UpdateSheetInstanceData)"""
        applied = {"root": "pg5of4", 0: "1", 1: "9", 2: "2"}
        ignored = {"root": "pg1of4", 0: "2", 1: "3", 2: "4"}
        root_only = {"root": "pg5of4", 0: "1", 1: "2", 2: "3"}
        for version, full_paths, want in ((20221001, False, applied), (20221001, True, ignored),
                                          (20221002, False, ignored), (20221002, True, applied),
                                          (20221109, False, ignored), (20221109, True, applied),
                                          (20221110, False, root_only), (20221110, True, applied)):
            with self.subTest(version=version, full_paths=full_paths):
                self.assertEqual(self.shown([None, None, None], version=version,
                                            listed=[(None, "5"), (1, "9")], full_paths=full_paths), want)

    def test_listed_pages_are_applied_after_the_sheets_are_ordered(self):
        # as in a KiCad 6 file: the sheet with no entry is served before the second "7"
        for version in (20221002, 20221110):
            with self.subTest(version=version):
                self.assertEqual(self.shown([None, None, None], version=version, full_paths=True,
                                            listed=[(None, "1"), (0, "7"), (2, "7")]),
                                 {"root": "pg1of4", 0: "7", 1: "2", 2: "3"})


# ---------------------------------------------------------------------------
# A child file that cannot be read, below a sheet pin with a variable
# ---------------------------------------------------------------------------

def _one_sheet_project(pin_name, child):
    """A root whose one sheet block (chA, ch.kicad_sch) has the pin *pin_name* wired to R1;
    *child* is the child file's text, None for no file."""
    u = _Ids()
    P, FR = "one", u(901)
    root = [_resistor(u, "R1", 110, [(f"/{FR}", "R1")], P), _wire(u, 110, 46.19, 140, 46.19),
            _pin2(u, "global_label", "SIG", 110),
            _sheet(u, u(911), "chA", "ch.kicad_sch", 41.19, P, f"/{FR}", "2", pins=[(pin_name, 46.19)])]
    files = {"one.kicad_sch": _sch(FR, root), "one.kicad_pro": _pro(P)}
    if child is not None:
        files["ch.kicad_sch"] = child
    return files


class UnreadableChildSheetTest(unittest.TestCase):
    """A sheet pin with a variable reads the child file's title block before the hierarchy walk
    reaches the file.  A file the walk skips or reads in part gives the same result and the
    same diagnostics as below a pin with a plain name.  (Analyzer behaviour, no KiCad oracle.)"""

    def outcome(self, pin_name, child):
        result = _analyze(_one_sheet_project(pin_name, child), "one.kicad_sch")
        return (_nets(result), [(d["source"], d["effect"]) for d in result.get("diagnostics", [])],
                result.get("missing_sheets"))

    def test_child_file_that_does_not_read(self):
        for case, child in (("0 bytes", ""), ("blanks only", " \r\n\t\n"),
                            ("broken", "(kicad_sch (version 20250114) (uuid"),
                            ("not an S-expression", ")("), ("missing", None)):
            with self.subTest(case=case):
                nets, diagnostics, missing = self.outcome("IN_${SHEETNAME}", child)
                self.assertEqual((nets, diagnostics, missing), self.outcome("IN_chA", child))
                self.assertIn(("IN_chA", "R1.1"), nets)

    def test_empty_child_is_reported_once(self):
        for child in ("", " \r\n\t\n"):
            _nets_, diagnostics, _missing = self.outcome("IN_${SHEETNAME}", child)
            self.assertEqual(diagnostics,
                             [("schematic.hierarchy.parse_all_sheets", "empty sheet skipped")])


# ---------------------------------------------------------------------------
# Sheet fields, project variables, title blocks, sheet pins, ${SHORT_NET_NAME(pin)}
# ---------------------------------------------------------------------------

def vars_project():
    u = _Ids()
    P, FR, SA, SB = "vars", u(801), u(811), u(812)
    pin_names = ("${Instance}.D+", "P_${REVISION}", "Q_${SHEETNAME}", "N_${#}")
    root, n = [], 0
    for i, (su, name, y, inst, chan) in enumerate(((SA, "chA", 20, "1", "7"), (SB, "chB", 60, "2", "x/y"))):
        root.append(_sheet(u, su, name, "ch.kicad_sch", y, P, f"/{FR}", None,
                           pins=[(pn, y + 2 * k + 2) for k, pn in enumerate(pin_names)],
                           fields=[("Instance", inst), ("Channel", chan)]))
        for k in range(len(pin_names)):
            n += 1
            ref, x, py = f"R{i + 1}{k}", 20 + 12 * n, y + 2 * k + 2
            root += [_resistor(u, ref, x, [(f"/{FR}", ref)], P, y=150),
                     _wire(u, x, 146.19, x, py), _wire(u, x, py, 140, py)]

    def tp(ref, x, value):
        return _resistor(u, ref, x, [(f"/{FR}", ref)], P, value=value, y=250)

    root += [tp("TP1", 50, "${SHORT_NET_NAME(1)}"),
             _pin1(u, "label", "ROOT_${RAIL}", 50, 250), _pin2(u, "global_label", "SIG", 50, 250),
             tp("TP2", 90, "${SHORT_NET_NAME(1)}"), _pin2(u, "global_label", "SIG", 90, 250),
             tp("TP3", 130, "${SHORT_NET_NAME(1)}|${SHORT_NET_NAME(7)}|${NET_NAME(1)}"),
             _pin1(u, "global_label", "S_${SL}", 130, 250), _pin2(u, "label", "U_${NOPE}", 130, 250),
             tp("TP4", 170, "${SHORT_NET_NAME(1)}"), _wire(u, 170, 246.19, 180, 246.19),
             tp("TP5", 180, "x")]

    def refs(stem):
        return [(f"/{FR}/{SA}", stem + "1"), (f"/{FR}/{SB}", stem + "2")]

    child = []
    for k, (name, x) in enumerate(zip(pin_names, (30, 60, 90, 120))):
        child += [_resistor(u, "R?", x, refs(f"RC{k}"), P), _wire(u, x, 46.19, x + 10, 46.19),
                  _label(u, "hierarchical_label", name, x + 10, 46.19), _pin2(u, "global_label", "SIG", x)]
    child += [_resistor(u, "R?", 150, refs("RG"), P),
              _pin1(u, "global_label", "_CV_${Channel}", 150), _pin2(u, "label", "L_${RAIL}", 150),
              _resistor(u, "TP?", 180, refs("TC"), P, value="${SHORT_NET_NAME(1)}"),
              _pin1(u, "label", "LOC_${Instance}", 180), _pin2(u, "global_label", "T_${REVISION}", 180)]
    return {"vars.kicad_sch": _sch(FR, ['(title_block (title "RootT") (rev "B"))'] + root),
            "ch.kicad_sch": _sch(u(802), ['(title_block (rev "C"))'] + child, ""),
            "vars.kicad_pro": _pro(P, text_variables={"RAIL": "3V3", "SL": "A/B"})}


VARS_NETS = {
    "/ROOT_3V3": "TP1.1", "/U_${NOPE}": "TP3.2",
    "/chA/1.D+": "R10.1 RC01.1", "/chA/P_C": "R11.1 RC11.1", "/chA/Q_chA": "R12.1 RC21.1",
    "/chA/N_2": "R13.1 RC31.1", "/chA/LOC_1": "TC1.1", "/chA/L_3V3": "RG1.2",
    "/chB/2.D+": "R20.1 RC02.1", "/chB/P_C": "R21.1 RC12.1", "/chB/Q_chB": "R22.1 RC22.1",
    "/chB/N_3": "R23.1 RC32.1", "/chB/LOC_2": "TC2.1", "/chB/L_3V3": "RG2.2",
    "Net-(TP4-Pad1)": "TP4.1 TP5.1",
    "SIG": "RC01.2 RC02.2 RC11.2 RC12.2 RC21.2 RC22.2 RC31.2 RC32.2 TP1.2 TP2.2",
    "S_A{slash}B": "TP3.1", "T_C": "TC1.2 TC2.2", "_CV_7": "RG1.1", "_CV_x{slash}y": "RG2.1",
    "unconnected-(R10-Pad2)": "R10.2", "unconnected-(R11-Pad2)": "R11.2",
    "unconnected-(R12-Pad2)": "R12.2", "unconnected-(R13-Pad2)": "R13.2",
    "unconnected-(R20-Pad2)": "R20.2", "unconnected-(R21-Pad2)": "R21.2",
    "unconnected-(R22-Pad2)": "R22.2", "unconnected-(R23-Pad2)": "R23.2",
    "unconnected-(TP2-Pad1)": "TP2.1", "unconnected-(TP4-Pad2)": "TP4.2",
    "unconnected-(TP5-Pad2)": "TP5.2",
}
# kicad-cli on ch.kicad_sch alone: no sheet above it and no project of its own name, so sheet
# fields and project variables stay as written
VARS_CHILD_ALONE_NETS = {
    "/${Instance}.D+": "RC01.1", "/LOC_${Instance}": "TC1.1", "/L_${RAIL}": "RG1.2",
    "/N_1": "RC31.1", "/P_C": "RC11.1", "/Q_Root": "RC21.1",
    "SIG": "RC01.2 RC11.2 RC21.2 RC31.2", "T_C": "TC1.2", "_CV_${Channel}": "RG1.1",
}


class LabelVariablesTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.result = _analyze(vars_project(), "vars.kicad_sch")

    def test_nets_as_kicad(self):
        """Sheet pins meet the child's labels (a sheet field, the child's title block, its name
        and page); a slash in a value is escaped; an unknown variable stays as written."""
        self.assertEqual(_nets(self.result), _kicad(VARS_NETS))

    def test_short_net_name_values(self):
        values = _values(self.result)
        # a local label's name without its sheet path; a slash shown as typed
        self.assertEqual({ref: values[ref] for ref in ("TP1", "TC1", "TC2")},
                         {"TP1": "ROOT_3V3", "TC1": "LOC_1", "TC2": "LOC_2"})
        self.assertEqual(values["TP3"].split("|")[0], "S_A/B")

    def test_short_net_name_without_a_net_name_stays(self):
        """Not KiCad's text: it shows "NC" for an unconnected pin and its generated Net-(...)
        name for a net with no label; the analyzer has no such names."""
        values = _values(self.result)
        self.assertEqual(values["TP2"], "${SHORT_NET_NAME(1)}")
        self.assertEqual(values["TP4"], "${SHORT_NET_NAME(1)}")

    def test_other_pin_tokens_and_plain_values_are_left_alone(self):
        values = _values(self.result)
        # a pin the symbol does not have, and a pin function that is not resolved
        self.assertEqual(values["TP3"].split("|")[1:], ["${SHORT_NET_NAME(7)}", "${NET_NAME(1)}"])
        self.assertEqual(values["TP5"], "x")
        self.assertEqual(values["R10"], "1k")

    def test_sheet_read_alone_keeps_what_it_cannot_know(self):
        files = vars_project()
        del files["vars.kicad_pro"]
        result = _analyze(files, "ch.kicad_sch", no_hierarchy=True)
        self.assertEqual(_nets(result), _kicad(VARS_CHILD_ALONE_NETS))

    def test_unannotated_reference_keeps_the_token(self):
        """Guard: two symbols that share a reference on different nets cannot say which net a
        pin is on."""
        files = vars_project()
        files["ch.kicad_sch"] = files["ch.kicad_sch"].replace('(reference "TC2")', '(reference "TC1")')
        values = [c["value"] for c in _analyze(files, "vars.kicad_sch")["components"]
                  if c["reference"] == "TC1"]
        self.assertEqual(values, ["${SHORT_NET_NAME(1)}"] * 2)


class MultiRootGuardTest(unittest.TestCase):

    def test_page_tokens_stay_as_written(self):
        """Guard: page numbers and the sheet count run over every top-level sheet of a
        multi-root project; they are not worked out there."""
        u = _Ids()
        P, D1, D2 = "tr", u(111), u(112)

        def top(decl, ref):
            return [_resistor(u, ref, 50, [(f"/{decl}", ref)], P, value="${#}|${##}"),
                    _pin1(u, "label", "X_${#}", 50), _pin2(u, "global_label", "C_${##}", 50)]

        files = {"tr.kicad_sch": _sch(u(101), top(D1, "R1")),
                 "second.kicad_sch": _sch(u(102), top(D2, "R2"), ' (sheet_instances (path "/" (page "7")))'),
                 "tr.kicad_pro": _pro(P, schematic={"top_level_sheets": [
                     {"filename": "tr.kicad_sch", "name": "Main", "uuid": D1},
                     {"filename": "second.kicad_sch", "name": "Aux", "uuid": D2}]})}
        result = _analyze(files, "tr.kicad_sch")
        self.assertEqual({_leaf(name) for name in result["nets"]}, {"X_${#}", "C_${##}"})
        self.assertEqual(_values(result), {"R1": "${#}|${##}", "R2": "${#}|${##}"})


if __name__ == "__main__":
    unittest.main()
