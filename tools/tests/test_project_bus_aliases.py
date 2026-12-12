"""Bus aliases a KiCad 10 project file defines (.kicad_pro schematic.bus_aliases) join their
members' nets, as KiCad 10.0.8 reads them: the project table first, in name order, names and
members stripped, empty ones dropped, an entry whose members are not a list skipped; the sheets'
own aliases after it, so a sheet's alias of the same name wins. Each fixture's kicad-cli 10.0.8
netlist is quoted in the test that uses it."""
import json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from kicad_core.project import project_bus_aliases  # noqa: E402
from schematic.hierarchy import parse_all_sheets  # noqa: E402
from schematic.pipeline import analyze_schematic  # noqa: E402
from tools.tests.test_body_style_and_hidden_pins import net_of  # noqa: E402
from tools.tests.test_bus_member_net_names import tap  # noqa: E402
from tools.tests.test_same_sheet_power_names import R_LIB, ROOT_UUID, Sheet, _uuid  # noqa: E402

VERSION = 20260306
NIL = "00000000-0000-0000-0000-000000000000"
SHEET_A = "00000000-0000-0000-0000-0000000000a1"
SHEET_B = "00000000-0000-0000-0000-0000000000b1"
FILE_A = "00000000-0000-0000-0000-0000000000a2"
FILE_B = "00000000-0000-0000-0000-0000000000b2"
SECOND_FILE = "00000000-0000-0000-0000-0000000000c2"
SECOND_DECLARED = "00000000-0000-0000-0000-0000000000c3"
BUS = "{DATA}"
TAPS_A = (("D0", "R1"), ("D1", "R2"), ("E0", "R3"), ("E1", "R4"))
TAPS_B = (("D0", "R11"), ("D1", "R12"), ("E0", "R13"), ("E1", "R14"))


def alias(name, *members):
    return f'(bus_alias "{name}" (members {" ".join(f"{chr(34)}{m}{chr(34)}" for m in members)}))'


def sheet_block(sheet_uuid, name, fname, x, pin_x, pin_angle):
    return (f'(sheet (at {x} 40) (size 20 20) (uuid "{sheet_uuid}")'
            f' (property "Sheetname" "{name}" (at {x} 39 0))'
            f' (property "Sheetfile" "{fname}" (at {x} 61 0))'
            f' (pin "{BUS}" bidirectional (at {pin_x} 45 {pin_angle}) (uuid "{_uuid()}"))'
            f' (instances (project "t" (path "/{ROOT_UUID}" (page "2")))))')


def sub_sheet(sheet_uuid, file_uuid, taps, extra=""):
    """A hierarchical bus label {DATA} on a bus, one labelled wire per tap off it, each wire
    ending on pin 1 of its resistor."""
    s = Sheet(VERSION, path=f"/{ROOT_UUID}/{sheet_uuid}")
    s.wire(50, 50, 120, 50, "bus")
    s.label("hierarchical_label", BUS, 50, 50)
    for i, (name, ref) in enumerate(taps):
        tap(s, 60 + 10 * i, name, ref)
    if extra:
        s.items.append(extra)
    return s.text([R_LIB], uuid=file_uuid, root=False)


def bus_files(root="t", root_extra="", a_extra=""):
    """Root sheet: sheets A and B whose {DATA} pins one bus joins. Each sub-sheet taps D0, D1,
    E0 and E1 off its {DATA} bus (R1-R4 on A, R11-R14 on B)."""
    r = Sheet(VERSION)
    r.wire(70, 45, 120, 45, "bus")
    if root_extra:
        r.items.append(root_extra)
    blocks = (sheet_block(SHEET_A, "A", "a.kicad_sch", 50, 70, 0) + " "
              + sheet_block(SHEET_B, "B", "b.kicad_sch", 120, 120, 180))
    return {f"{root}.kicad_sch": r.text([R_LIB], extra=blocks),
            "a.kicad_sch": sub_sheet(SHEET_A, FILE_A, TAPS_A, a_extra),
            "b.kicad_sch": sub_sheet(SHEET_B, FILE_B, TAPS_B)}


def pro_text(aliases=..., **schematic):
    """A .kicad_pro; *aliases* is the schematic.bus_aliases value (left out when ...)."""
    sch = dict(schematic)
    if aliases is not ...:
        sch["bus_aliases"] = aliases
    return json.dumps({"meta": {"filename": "t.kicad_pro", "version": 3}, "schematic": sch})


def write(tmp, files):
    for name, text in files.items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)


def analyze(files, sch="t.kicad_sch"):
    with tempfile.TemporaryDirectory() as tmp:
        write(tmp, files)
        with redirect_stderr(StringIO()):
            return analyze_schematic(os.path.join(tmp, sch), no_hierarchy=True)


def joined(result, a_ref, b_ref):
    """True when pin 1 of a_ref (sheet A) and pin 1 of b_ref (sheet B) share a net."""
    net = net_of(result, a_ref, "1")
    return net is not None and net == net_of(result, b_ref, "1")


def joins(result):
    """The tap names whose sheet-A and sheet-B wires share a net."""
    return [name for (name, a_ref), (_, b_ref) in zip(TAPS_A, TAPS_B) if joined(result, a_ref, b_ref)]


def alias_names(result):
    return [a["name"] for a in result["bus_topology"].get("aliases", [])]


class ProjectBusAliasTest(unittest.TestCase):
    def test_project_alias_joins_member_labels_across_sheets(self):
        # kicad-cli: /A/D0 = R1.1 R11.1; /A/D1 = R2.1 R12.1; E0, E1 apart (/A/E0 = R3.1,
        # /B/E0 = R13.1, ...). Without the table every tap is apart.
        files = bus_files()
        files["t.kicad_pro"] = pro_text({"DATA": ["D0", "D1"]})
        r = analyze(files)
        self.assertEqual(joins(r), ["D0", "D1"])
        self.assertNotEqual(net_of(r, "R1", "1"), net_of(r, "R2", "1"))

    def test_names_and_members_are_stripped_and_empty_or_non_list_entries_dropped(self):
        # kicad-cli: /A/D0 = R1.1 R11.1; /A/D1 = R2.1 R12.1; E0, E1 apart
        table = {" DATA ": [" D0 ", "D1", ""], "  ": ["E0"], "BAD": "E1"}
        self.assertEqual(project_bus_aliases({"schematic": {"bus_aliases": table}}),
                         [{"name": "DATA", "members": ["D0", "D1"]}])
        files = bus_files()
        files["t.kicad_pro"] = pro_text(table)
        r = analyze(files)
        self.assertEqual(joins(r), ["D0", "D1"])
        self.assertEqual(alias_names(r), ["DATA"])

    def test_names_come_in_order_and_the_first_of_two_names_that_strip_alike_stays(self):
        # project_file.cpp reads the keys in byte order into a std::map with emplace:
        # " X" comes before "X", so its members stay
        table = {"Y": ["B"], "X": ["C"], " X": ["A"]}
        self.assertEqual(project_bus_aliases({"schematic": {"bus_aliases": table}}),
                         [{"name": "X", "members": ["A"]}, {"name": "Y", "members": ["B"]}])

    def test_sheet_alias_of_the_same_name_wins(self):
        # kicad-cli: /A/E0 = R3.1 R13.1; /A/E1 = R4.1 R14.1; D0, D1 apart
        files = bus_files(a_extra=alias("DATA", "E0", "E1"))
        files["t.kicad_pro"] = pro_text({"DATA": ["D0", "D1"]})
        self.assertEqual(joins(analyze(files)), ["E0", "E1"])

    def test_empty_null_or_missing_table_changes_nothing(self):
        files = bus_files(a_extra=alias("DATA", "E0", "E1"))

        def bus_elements(pro):
            with tempfile.TemporaryDirectory() as tmp:
                write(tmp, files)
                if pro is not None:
                    write(tmp, {"t.kicad_pro": pro})
                with redirect_stderr(StringIO()):
                    return parse_all_sheets(os.path.join(tmp, "t.kicad_sch"))["bus_elements"]

        want = bus_elements(None)
        self.assertEqual([a["name"] for a in want["bus_aliases"]], ["DATA"])
        for pro in (pro_text({}), pro_text(None), pro_text(), pro_text([["DATA", ["D0"]]]),
                    '{"meta": {"version": 3}}'):
            with self.subTest(pro=pro):
                self.assertEqual(bus_elements(pro), want)

    def test_member_with_a_slash_is_escaped(self):
        self.assertEqual(project_bus_aliases({"schematic": {"bus_aliases": {"X": ["A/B"]}}}),
                         [{"name": "X", "members": ["A{slash}B"]}])

    def test_multi_root_project_reads_the_table_once(self):
        table = {"DATA": ["D0", "D1"], "P": ["P0"], "Q": ["Q0"]}

        def multi(root_extra="", second_extra=""):
            files = bus_files(root_extra=root_extra)
            second = Sheet(VERSION)
            if second_extra:
                second.items.append(second_extra)
            files["second.kicad_sch"] = second.text([R_LIB], uuid=SECOND_FILE)
            files["t.kicad_pro"] = pro_text(table, top_level_sheets=[
                {"filename": "t.kicad_sch", "name": "t", "uuid": NIL},
                {"filename": "second.kicad_sch", "name": "second", "uuid": SECOND_DECLARED}])
            return analyze(files)

        # kicad-cli: /t/A/D0 = R1.1 R11.1; /t/A/D1 = R2.1 R12.1; with DATA (E0 E1) on either
        # top-level sheet: /t/A/E0 = R3.1 R13.1; /t/A/E1 = R4.1 R14.1
        r = multi()
        self.assertEqual(alias_names(r), ["DATA", "P", "Q"])
        self.assertEqual(joins(r), ["D0", "D1"])
        r = multi(second_extra=alias("DATA", "E0", "E1"))
        self.assertEqual(alias_names(r), ["DATA", "P", "Q", "DATA"])
        self.assertEqual(joins(r), ["E0", "E1"])
        r = multi(root_extra=alias("DATA", "E0", "E1"))
        self.assertEqual(alias_names(r), ["DATA", "P", "Q", "DATA"])
        self.assertEqual(joins(r), ["E0", "E1"])

    def test_standalone_sub_sheet_reads_its_directorys_project(self):
        files = bus_files(root="mcu")
        files["board.kicad_pro"] = pro_text({"DATA": ["D0", "D1"]})
        self.assertEqual(joins(analyze(files, "mcu.kicad_sch")), ["D0", "D1"])

    def test_sub_sheet_reads_the_project_its_text_variables_read(self):
        # Neither project is named like mcu.kicad_sch: both its ${BOARD} text and its aliases
        # come from the first one sorted (find_project_settings_file).
        r99 = Sheet(VERSION)
        r99.symbol("Device:R", "R99", "${BOARD}", 200, 100, ("1", "2"))
        files = bus_files(root="mcu", root_extra=r99.items[0])
        files["alpha.kicad_pro"] = json.dumps({"text_variables": {"BOARD": "alpha"},
                                               "schematic": {"bus_aliases": {"DATA": ["D0", "D1"]}}})
        files["beta.kicad_pro"] = json.dumps({"text_variables": {"BOARD": "beta"},
                                              "schematic": {"bus_aliases": {"DATA": ["E0", "E1"]}}})
        r = analyze(files, "mcu.kicad_sch")
        self.assertEqual(joins(r), ["D0", "D1"])
        values = {c["reference"]: c["value"] for c in r["components"]}
        self.assertEqual(values["R99"], "alpha")


if __name__ == "__main__":
    unittest.main()
