"""PR-003 on a sheet read without the rest of its project: when a CAN line leaves the sheet by a
global or hierarchical label, "no termination found" says that only this sheet was read.

Oracle: format-derived.  U1 is a CAN transceiver with a label on each bus pin and no resistor."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_schematic, finalize_for_cli  # noqa: E402

NOTE = ("A bus line leaves this sheet by a label and only this sheet was read, so the terminator may be on "
        "another sheet.")
UID = "00000000-0000-4000-8000-%012d"


def _symbol(ref, x, pins):
    """(library symbol, placed symbol) of a part whose pins end at (x, 100 - 2.54 * i)."""
    rows = "".join(f'(pin passive line (at 0 {2.54 * i} 0) (length 0) (name "{name}") (number "{num}"))'
                   for i, (num, name) in enumerate(pins))
    lib = f'(symbol "t:{ref}" (property "Reference" "U" (at 0 0 0)) (symbol "{ref}_1_1" {rows}))'
    value = "MCP2562" if ref == "U1" else "Conn"
    return lib, (f'(symbol (lib_id "t:{ref}") (at {x} 100 0) (unit 1) (uuid "{UID % x}")'
                 f'(property "Reference" "{ref}" (at 0 0 0)) (property "Value" "{value}" (at 0 0 0)))')


def _sheet(kind):
    parts = [_symbol("U1", 50, (("7", "CANH"), ("6", "CANL"))), _symbol("J1", 150, (("1", "1"), ("2", "2")))]
    shape = "" if kind == "label" else "(shape bidirectional)"
    labels = "".join(f'({kind} "{net}" {shape} (at {x} {y} 0) (uuid "{UID % (x * 10 + i)}"))'
                     for x in (50, 150) for i, (net, y) in enumerate((("BUS_P", 100), ("BUS_N", 97.46))))
    return ('(kicad_sch (version 20250114) (generator "eeschema") (paper "A4")'
            f'(lib_symbols {"".join(p[0] for p in parts)}) {labels} {"".join(p[1] for p in parts)})')


def _legacy(kind):
    def part(symbol, ref, x):
        labels = "".join(f"Text {kind} {x} {2000 + 200 * i} 0    50   {'Input ' if kind != 'Label' else ''}~ 0\n{net}\n"
                         for i, net in enumerate(("BUS_P", "BUS_N")))
        return (f"$Comp\nL {symbol} {ref}\nU 1 1 5F{x:06d}\nP {x} 2000\n"
                f'F 0 "{ref}" H {x} 2000 50  0000 C CNN\nF 1 "{symbol}" H {x} 2000 50  0000 C CNN\n'
                f"\t1    {x} 2000\n\t1    0    0    -1\n$EndComp\n{labels}")
    return ("EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
            f"{part('MCP2562', 'U1', 1000)}{part('CONN', 'J1', 3000)}$EndSCHEMATC\n")


CACHE = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n" + "".join(
    f'DEF {name} {ref} 0 40 Y Y 1 F N\nF0 "{ref}" 0 0 50 H V C CNN\nDRAW\n'
    f"X {a} {n} 0 0 100 R 50 50 1 1 B\nX {b} {m} 0 -200 100 R 50 50 1 1 B\nENDDRAW\nENDDEF\n"
    for name, ref, a, n, b, m in (("MCP2562", "U", "CANH", 7, "CANL", 6), ("CONN", "J", "1", 1, "2", 2))
) + "#End Library\n"


class CanLineLeavesTheSheet(unittest.TestCase):
    def _record(self, files, name="leaf.kicad_sch"):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            for rel, text in files.items():
                Path(tmp, rel).write_text(text, encoding="utf-8")
            path = os.path.join(tmp, name)
            result = analyze_schematic(path, no_hierarchy=True)
            finalize_for_cli(result, {}, schematic_path=path, lifecycle=False, stage=None)
        (found,) = [f for f in result["findings"] if f["rule_id"] == "PR-003"]
        self.assertIn("no termination found", found["summary"])
        return found

    def _pair(self, alone, whole):
        self.assertTrue(alone["description"].endswith(" " + NOTE))
        self.assertEqual(alone["description"], whole["description"] + " " + NOTE)
        self.assertEqual({k: v for k, v in alone.items() if k != "description"},
                         {k: v for k, v in whole.items() if k != "description"})

    def test_sheet_of_a_kicad_6_project_read_alone(self):
        for kind in ("hierarchical_label", "global_label"):
            with self.subTest(kind):
                self._pair(self._record({"leaf.kicad_sch": _sheet(kind), "p.kicad_pro": "{}"}),
                           self._record({"leaf.kicad_sch": _sheet(kind), "leaf.kicad_pro": "{}"}))

    def test_a_whole_design_with_global_labels_gets_no_note(self):
        self.assertNotIn(NOTE, self._record({"leaf.kicad_sch": _sheet("global_label")})["description"])

    def test_lines_that_stay_on_the_sheet_get_no_note(self):
        self.assertNotIn(NOTE, self._record({"leaf.kicad_sch": _sheet("label"), "p.kicad_pro": "{}"})["description"])

    def test_a_sheet_read_with_the_sheets_below_it_gets_no_note(self):
        """The text says that only one sheet was read."""
        child = '(sheet (at 200 50) (size 20 20) (uuid "%s") (property "Sheetname" "c" (at 0 0 0)) ' \
                '(property "Sheetfile" "c.kicad_sch" (at 0 0 0)))' % (UID % 900)
        files = {"leaf.kicad_sch": _sheet("global_label")[:-1] + child + ")", "p.kicad_pro": "{}",
                 "c.kicad_sch": _sheet("label").replace("U1", "U2").replace("J1", "J2").replace("BUS_", "C_"),
                 "p.kicad_sch": f'(kicad_sch (version 20250114) {child.replace("c.kicad_sch", "leaf.kicad_sch")})'}
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            for rel, text in files.items():
                Path(tmp, rel).write_text(text, encoding="utf-8")
            path = os.path.join(tmp, "leaf.kicad_sch")
            result = analyze_schematic(path, no_hierarchy=True)
            finalize_for_cli(result, {}, schematic_path=path, lifecycle=False, stage=None)
        self.assertIn("hierarchy_warning", result)
        self.assertEqual(len(result["sheets"]), 2)
        found = [f for f in result["findings"] if f["rule_id"] == "PR-003"]
        self.assertTrue(found)
        self.assertFalse([f for f in found if NOTE in f["description"]])

    def test_sheet_of_a_kicad_5_project_read_alone(self):
        for kind in ("HLabel", "GLabel"):
            with self.subTest(kind):
                leaf = {"leaf.sch": _legacy(kind)}
                root = ("EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
                        '$Sheet\nS 1000 5000 1000 500\nU 5E005000\nF0 "leaf" 50\nF1 "leaf.sch" 50\n$EndSheet\n$EndSCHEMATC\n')
                self._pair(self._record({**leaf, "p.sch": root, "p-cache.lib": CACHE}, "leaf.sch"),
                           self._record({**leaf, "leaf-cache.lib": CACHE}, "leaf.sch"))


if __name__ == "__main__":
    unittest.main()
