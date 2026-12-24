"""NT-001 counts a stacked pin once, however many contact numbers it lists:
CONNECTION_GRAPH::ercCheckLabels (KiCad eeschema/connection_graph.cpp) counts SCH_PIN items, and
a stacked pin is one.

Oracle: the ERC of kicad-cli 10.0.8, 10.0.9 and 11.0.0-rc1 on the single-sheet cases (a label or
an unwired pin alone, a shared reference, units that share a number, overlapping pins with a label)."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from schematic.pipeline import analyze_schematic  # noqa: E402

ROOT_UUID = "7c100000-0000-4000-8000-000000000001"
SHEET_UUID = "7c100000-0000-4000-8000-00000000000%d"
AT = [(-5.08, 5.08), (-5.08, 0), (-5.08, -5.08)]


def lib(name, units):
    """A library symbol; *units* maps unit -> [(number, name, type, (x, y))]."""
    subs = " ".join(
        f'(symbol "{name}_{u}_1" ' + " ".join(
            f'(pin {t} line (at {x} {y} 0) (length 2.54) (name "{nm}") (number "{n}"))'
            for n, nm, t, (x, y) in pins) + ")"
        for u, pins in units.items())
    return f'(symbol "T:{name}" (property "Reference" "U") (property "Value" "{name}") {subs})'


STACK = lib("STACK", {1: [("[3,4]", "VIN", "input", AT[0]), ("[5-7]", "EN", "input", AT[1]),
                          ("8", "FB", "input", AT[2])]})
PLAIN = lib("PLAIN", {1: [("1", "A", "passive", AT[0])]})
TWO_UNITS = lib("TWO", {1: [("6", "VDD", "input", AT[0])], 2: [("6", "VDD", "input", AT[0])]})
OVERLAP = lib("OVER", {1: [("1", "S", "passive", AT[0]), ("2", "S", "passive", AT[0])]})


class _Ids:
    n = 0

    @classmethod
    def next(cls):
        cls.n += 1
        return "7c20%04x-0000-4000-8000-%012x" % (cls.n, cls.n)


def place(name, ref, x, y, unit=1, paths=("",)):
    """A placed symbol; *paths* are the sheet paths below the root it is instanced on, each
    with its own reference when *ref* is a list."""
    refs = [ref] * len(paths) if isinstance(ref, str) else ref
    inst = " ".join(f'(path "/{ROOT_UUID}{p}" (reference "{r}") (unit {unit}))' for p, r in zip(paths, refs))
    return (f'(symbol (lib_id "T:{name}") (at {x} {y} 0) (unit {unit}) (in_bom yes) (on_board yes) (dnp no)'
            f' (uuid "{_Ids.next()}") (property "Reference" "{refs[0]}" (at {x} {y} 0))'
            f' (property "Value" "{name}" (at {x} {y} 0)) (instances (project "t" {inst})))')


def label(name, x, y, kind="label"):
    shape = "" if kind == "label" else " (shape bidirectional)"
    return f'({kind} "{name}"{shape} (at {x:g} {y:g} 0) (uuid "{_Ids.next()}"))'


def pin_label(name, x, y, slot=0, kind="label"):
    """A label on pin position *slot* of a symbol placed at (x, y)."""
    return label(name, x + AT[slot][0], y - AT[slot][1], kind)


def wire(x1, y1, x2, y2, kind="wire"):
    return f'({kind} (pts (xy {x1:g} {y1:g}) (xy {x2:g} {y2:g})) (uuid "{_Ids.next()}"))'


def entry(x, y):
    return f'(bus_entry (at {x:g} {y:g}) (size 2.54 -2.54) (uuid "{_Ids.next()}"))'


def sheet(name, uuid, x, y, pin):
    return (f'(sheet (at {x} {y}) (size 20 20) (uuid "{uuid}") (property "Sheetname" "{name}" (at {x} {y} 0))'
            f' (property "Sheetfile" "child.kicad_sch" (at {x} {y} 0))'
            f' (pin "{pin}" bidirectional (at {x} {y + 10} 180) (uuid "{_Ids.next()}")))')


def doc(libs, items, uuid=ROOT_UUID):
    pages = '(sheet_instances (path "/" (page "1")))' if uuid == ROOT_UUID else ""
    return (f'(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0") (uuid "{uuid}")'
            f' (paper "A3")\n(lib_symbols {" ".join(libs)})\n' + "\n".join(items) + f'\n{pages})\n')


def internal_keys(value):
    """Every key of *value*, at any depth, that starts with an internal pin-count key."""
    if isinstance(value, dict):
        return ({k for k in value if str(k).startswith(("_symbol_pins", "_pin"))}
                | set().union(*map(internal_keys, value.values()), set()))
    if isinstance(value, (list, tuple)):
        return set().union(*map(internal_keys, value), set())
    return set()


class _Sheets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kh-stacked-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, text, child=None):
        for name, body in (("t.kicad_sch", text), ("child.kicad_sch", child)):
            if body is not None:
                with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                    f.write(body)
        return os.path.join(self.tmp, "t.kicad_sch")

    def analyze(self, libs, items, child=None):
        with contextlib.redirect_stderr(io.StringIO()):
            return analyze_schematic(self.write(doc(libs, items), child))

    @staticmethod
    def lone(result):
        """{net: pins} of the NT-001 findings."""
        return {f["nets"][0]: f["pins"] for f in result["findings"] if f["rule_id"] == "NT-001"}

    @staticmethod
    def net_pins(result, net):
        return sorted((p["component"], p["pin_number"]) for p in result["nets"][net]["pins"])


class StackedPinCount(_Sheets):
    def test_stacked_pin_alone_is_a_single_pin_net(self):
        result = self.analyze([STACK], [place("STACK", "U1", 100, 100), pin_label("VIN", 100, 100),
                                        pin_label("EN", 100, 100, 1), pin_label("FB", 100, 100, 2)])
        # the record names the pin's first contact
        self.assertEqual(self.lone(result), {"VIN": ["U1.3"], "EN": ["U1.5"], "FB": ["U1.8"]})
        # every contact stays on the net
        self.assertEqual(self.net_pins(result, "VIN"), [("U1", "3"), ("U1", "4")])
        self.assertEqual(self.net_pins(result, "EN"), [("U1", "5"), ("U1", "6"), ("U1", "7")])
        listed = result["connectivity_issues"]["single_pin_nets"]
        self.assertEqual({e["net"] for e in listed}, {"VIN", "EN", "FB"})

    def test_unwired_stacked_pin_is_reported_like_an_ordinary_one(self):
        lone = self.lone(self.analyze([STACK], [place("STACK", "U1", 100, 100)]))
        self.assertEqual(sorted(lone.values()), [["U1.3"], ["U1.5"], ["U1.8"]])

    def test_stacked_pin_wired_to_another_pin_is_not_alone(self):
        result = self.analyze([STACK, PLAIN], [
            place("STACK", "U1", 100, 100), place("PLAIN", "R1", 150, 100),
            pin_label("VIN", 100, 100), pin_label("VIN", 150, 100),
            wire(94.92, 100, 94.92, 105.08)])  # joins the symbol's other two pins
        self.assertEqual(self.lone(result), {})

    def test_stacked_pin_with_a_no_connect_marker_is_silent(self):
        result = self.analyze([STACK], [
            place("STACK", "U1", 100, 100), pin_label("VIN", 100, 100),
            f'(no_connect (at 94.92 94.92) (uuid "{_Ids.next()}"))', wire(94.92, 100, 94.92, 105.08)])
        self.assertEqual(self.lone(result), {})

    def test_an_ordinary_single_pin_is_reported(self):
        result = self.analyze([PLAIN], [place("PLAIN", "R1", 100, 100), pin_label("SIG", 100, 100)])
        self.assertEqual(self.lone(result), {"SIG": ["R1.1"]})

    def test_two_symbols_with_one_reference_are_two_pins(self):
        for name, slots in (("PLAIN", 1), ("STACK", 3)):
            with self.subTest(symbol=name):
                items = []
                for x in (100, 150):
                    items += [place(name, "U1", x, 100)]
                    items += [pin_label(f"N{s}", x, 100, s) for s in range(slots)]
                self.assertEqual(self.lone(self.analyze([STACK, PLAIN], items)), {})

    def test_units_that_share_a_pin_number_are_two_pins(self):
        items = []
        for x, unit in ((100, 1), (150, 2)):
            items += [place("TWO", "U1", x, 100, unit), pin_label("VDD", x, 100)]
        self.assertEqual(self.lone(self.analyze([TWO_UNITS], items)), {})

    def test_overlapping_separate_pins_are_two_pins(self):
        result = self.analyze([OVERLAP], [place("OVER", "U1", 100, 100), pin_label("S", 100, 100)])
        self.assertEqual(self.lone(result), {})


class StackedPinAcrossSheets(_Sheets):
    A, B = SHEET_UUID % 2, SHEET_UUID % 3

    def test_net_joined_through_a_bus_keeps_every_pin(self):
        # Root and child each hold a stacked pin on D0 and D1; the child leaves D1 unwired.
        def bus_side(x, members):
            items = [wire(x, 90, x, 130, "bus")]
            for slot, name in members:
                y = 100 - AT[slot][1]
                items += [entry(x, y + 2.54), wire(x + 2.54, y, x + 14.92, y), label(name, x + 5, y)]
            return items
        child = doc([STACK], [place("STACK", "U2", 100, 100, paths=(f"/{self.A}",)),
                              *bus_side(80, [(0, "D0")]), label("D[0..1]", 80, 90, "hierarchical_label")], self.A)
        root = [place("STACK", "U1", 100, 100), *bus_side(80, [(0, "D0"), (1, "D1")]),
                sheet("child", self.A, 60, 120, "D[0..1]"), wire(60, 130, 80, 130, "bus")]
        result = self.analyze([STACK], root, child)
        d0 = next(n for n, i in result["nets"].items() if ("U2", "3") in self.net_pins(result, n))
        self.assertEqual(self.net_pins(result, d0), [("U1", "3"), ("U1", "4"), ("U2", "3"), ("U2", "4")])
        lone = self.lone(result)
        self.assertNotIn(d0, lone)
        self.assertIn(["U1.5"], lone.values())

    def test_one_symbol_on_two_sheet_instances_is_two_pins(self):
        child = doc([STACK], [place("STACK", ["U1", "U2"], 100, 100, paths=(f"/{self.A}", f"/{self.B}")),
                              pin_label("P", 100, 100, 0, "hierarchical_label"),
                              pin_label("Q", 100, 100, 1)], self.A)
        root = [sheet("a", self.A, 60, 40, "P"), sheet("b", self.B, 60, 80, "P"), wire(60, 50, 60, 90)]
        result = self.analyze([STACK], root, child)
        lone = list(self.lone(result).values())
        self.assertNotIn(["U1.3"], lone)
        self.assertIn(["U1.5"], lone)
        self.assertIn(["U2.5"], lone)


class NoInternalKeyInTheOutput(_Sheets):
    ITEMS = (place("STACK", "U1", 100, 100), pin_label("VIN", 100, 100), pin_label("EN", 100, 100, 1))

    def test_result(self):
        self.assertEqual(internal_keys(self.analyze([STACK], self.ITEMS)), set())

    def test_kicad_5_result(self):
        # the only output that lists each component's pins
        with open(os.path.join(self.tmp, "k5-cache.lib"), "w", encoding="utf-8") as f:
            f.write("EESchema-LIBRARY Version 2.4\n#encoding utf-8\nDEF STACK U 0 40 Y Y 1 F N\n"
                    'F0 "U" 0 300 50 H V C CNN\nF1 "STACK" 0 -300 50 H V C CNN\nDRAW\n'
                    "X VIN [3,4] -200 0 100 R 50 50 1 1 I\nENDDRAW\nENDDEF\n#\n#End Library\n")
        path = os.path.join(self.tmp, "k5.sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write("EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n"
                    "encoding utf-8\nSheet 1 1\n$EndDescr\n$Comp\nL STACK U1\nU 1 1 5E000001\nP 5000 3000\n"
                    'F 0 "U1" H 5000 3300 50  0000 C CNN\nF 1 "STACK" H 5000 2700 50  0000 C CNN\n'
                    "\t1    5000 3000\n\t1    0    0    -1\n$EndComp\n$EndSCHEMATC\n")
        with contextlib.redirect_stderr(io.StringIO()):
            result = analyze_schematic(path)
        pins = result["components"][0]["pins"]
        self.assertEqual([p["number"] for p in pins], ["3", "4"])
        self.assertEqual(internal_keys(pins) | internal_keys(result["nets"]), set())

    def test_every_output_form(self):
        path = self.write(doc([STACK], self.ITEMS))
        for flags in ([], ["--compact"], ["--stage", "schematic"], ["--audience", "designer"], ["--text"]):
            with self.subTest(flags=flags):
                run = subprocess.run([sys.executable, str(SCRIPTS / "analyze_schematic.py"), path, *flags],
                                     capture_output=True, text=True, encoding="utf-8", cwd=self.tmp,
                                     env=dict(os.environ, PYTHONIOENCODING="utf-8", KICAD_HAPPY_OFFLINE="1"))
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("U1", run.stdout)
                self.assertNotIn("_symbol_pins", run.stdout)
                if "--text" not in flags:
                    self.assertEqual(internal_keys(json.loads(run.stdout)), set())


if __name__ == "__main__":
    unittest.main()
