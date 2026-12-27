"""The mandatory fields are read as KiCad 10.0.9 and 11 read them: the name matches in any case,
the first property to claim one keeps it, and a later one is the user field "<name>_1".  In a
library symbol the last one wins.  A KiCad 6 instance value or
footprint of only spaces sets the field empty.  Expected values are kicad-cli 10.0.9 netlist
exports and KiCad's source (sch_io_kicad_sexpr_parser.cpp, sch_sheet_path.cpp)."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from kicad_core.sexp import parse as parse_sexp  # noqa: E402
from schematic.hierarchy import parse_all_sheets  # noqa: E402
from schematic.reader import _symbol_fields, extract_lib_symbols, mandatory_property  # noqa: E402
from tools.tests.test_symbol_instances import (  # noqa: E402
    ROOT_UUID, CHILD_UUID, sch, sheet, sym, u, write)

INST = f' (instances (project "t" (path "/{ROOT_UUID}" (reference "R1") (unit 1))))'


def parse(files, root):
    with tempfile.TemporaryDirectory() as tmp:
        write(tmp, files)
        with redirect_stderr(StringIO()):
            return parse_all_sheets(os.path.join(tmp, root))


def prop(name, text):
    return f' (property "{name}" "{text}" (at 0 0 0))'


def one(extra, value="1k", version=20231120, ds=""):
    body = sym(u(10), "R1", value, 50, ds=ds, inst=extra + INST)
    files = {"t.kicad_sch": sch(version, ROOT_UUID, body,
                                tail='(sheet_instances (path "/" (page "1")))')}
    return parse(files, "t.kicad_sch")["components"][0]


class PlacedFieldCaseTest(unittest.TestCase):
    def test_first_value_is_kept(self):
        # GoodEarthWeather capacitors: Value "0.22uF" then Value "710-885012206073"
        for name in ("Value", "VALUE"):
            with self.subTest(name):
                self.assertEqual(one(prop(name, "710-885012206073"), value="0.22uF")["value"], "0.22uF")
                self.assertEqual(one(prop(name, ""), value="100nF")["value"], "100nF")
                self.assertEqual(one(prop(name, "100nF"), value="")["value"], "")

    def test_first_datasheet_is_kept(self):
        c = one(prop("datasheet", "https://x/b.pdf"), ds="https://x/a.pdf")
        self.assertEqual(c["datasheet"], "https://x/a.pdf")

    def test_first_footprint_and_reference_are_kept(self):
        body = (f'(symbol (lib_id "Device:R") (at 50 50 0) (unit 1) (in_bom yes) (on_board yes)'
                f' (uuid "{u(10)}")' + prop("reference", "R7") + prop("Reference", "R8") + prop("Value", "1k")
                + prop("footprint", "R:R_0603") + prop("Footprint", "R:R_0402") + ")")
        c = parse({"t.kicad_sch": sch(20231120, ROOT_UUID, body)}, "t.kicad_sch")["components"][0]
        self.assertEqual((c["reference"], c["footprint"]), ("R7", "R:R_0603"))

    def test_later_duplicate_is_a_numbered_user_field(self):
        c = one(prop("VALUE", "v2") + prop("value", "v3") + prop("Value", "v4") + prop("Value", "v5"),
                value="[${VALUE_1} ${value_1} ${Value_2}]")
        # variables match in any case, the first field of the name first
        self.assertEqual(c["value"], "[v2 v2 v5]")

    def test_a_name_in_another_case_is_the_field_when_it_comes_first(self):
        c = one(prop("DESCRIPTION", " Chip ") + prop("Description", "d2"))
        self.assertEqual(c["description"], "Chip")
        node = parse_sexp('(symbol (property "footprint" "R:R_0603") (property "Footprint" "x"))')
        self.assertEqual(mandatory_property(node, "Footprint"), "R:R_0603")

    def test_reference_keeps_its_first_entry(self):
        c = one(prop("reference", "D601") + prop("Reference", "R9"))
        self.assertEqual(c["reference"], "R1")

    def test_tilde_first_entry_is_empty_in_old_files(self):
        self.assertEqual(one(prop("DATASHEET", "https://x/a.pdf"), ds="~")["datasheet"], "")

    def test_symbol_without_value_takes_the_last_lib_value_any_case(self):
        lib = ('(symbol "Device:R" (in_bom yes) (on_board yes)'
               ' (property "Reference" "R" (at 0 0 0)) (property "Value" "LibOld" (at 0 0 0))'
               ' (property "VALUE" "LibVal" (at 0 0 0))'
               ' (symbol "R_1_1" (pin passive line (at 0 3.81 270) (length 1.27) (name "~")'
               ' (number "1"))))')
        body = (f'(symbol (lib_id "Device:R") (at 50 50 0) (unit 1) (in_bom yes) (on_board yes)'
                f' (uuid "{u(10)}") (property "Reference" "R1" (at 0 0 0)) {INST})')
        files = {"t.kicad_sch": sch(20231120, ROOT_UUID, body, libs=(lib,),
                                    tail='(sheet_instances (path "/" (page "1")))')}
        self.assertEqual(parse(files, "t.kicad_sch")["components"][0]["value"], "LibVal")


class LibraryFieldTest(unittest.TestCase):
    def test_last_description_and_value_win(self):
        root = parse_sexp('(kicad_sch (version 20231120) (lib_symbols (symbol "Device:R"'
                          ' (property "Description" "old") (property "DESCRIPTION" "new")'
                          ' (property "Value" "v1") (property "VALUE" "v2"))))')
        lib = extract_lib_symbols(root)["Device:R"]
        self.assertEqual((lib["description"], lib["value"]), ("new", "v2"))


class SymbolFieldListTest(unittest.TestCase):
    def test_later_case_variant_is_a_user_field(self):
        node = parse_sexp('(symbol (property "Reference" "R1") (property "reference" "X")'
                          ' (property "Datasheet" "a") (property "DATASHEET" "b")'
                          ' (property "MPN" "P1"))')
        fields = _symbol_fields(node, "1k", "fp", False)
        self.assertEqual(fields, [("Reference", "R1"), ("Value", "1k"), ("Footprint", "fp"),
                                  ("Datasheet", "a"), ("Description", ""),
                                  ("reference_1", "X"), ("DATASHEET_1", "b"), ("MPN", "P1")])

    def test_only_the_field_itself_is_trimmed(self):
        node = parse_sexp('(symbol (property "Datasheet" " a ") (property "Datasheet" " b "))')
        self.assertEqual(_symbol_fields(node, "", "", False)[3:],
                         [("Datasheet", "a"), ("Description", ""), ("Datasheet_1", " b ")])

    def test_number_skips_a_name_already_taken(self):
        node = parse_sexp('(symbol (property "DATASHEET_1" "u") (property "Datasheet" "")'
                          ' (property "DATASHEET" "b"))')
        self.assertEqual(_symbol_fields(node, "", "", False)[5:],
                         [("DATASHEET_1", "u"), ("DATASHEET_2", "b")])


class Kicad6SpaceValueTest(unittest.TestCase):
    def test_instance_value_of_spaces_empties_value(self):
        si = (f'(symbol_instances (path "/{u(10)}" (reference "R1") (unit 1) (value " ")'
              f' (footprint " ")))')
        body = sym(u(10), "R1", "1k", 50, fp="Resistor_SMD:R_0603")
        files = {"k.kicad_sch": sch(20211123, ROOT_UUID, body,
                                    tail=f'(sheet_instances (path "/" (page "1"))) {si}')}
        c = parse(files, "k.kicad_sch")["components"][0]
        self.assertEqual((c["value"], c["footprint"]), ("", ""))

    def test_instance_empty_value_keeps_symbol_value(self):
        si = f'(symbol_instances (path "/{u(10)}" (reference "R1") (unit 1) (value "")))'
        body = sym(u(10), "R1", "1k", 50)
        files = {"k.kicad_sch": sch(20211123, ROOT_UUID, body,
                                    tail=f'(sheet_instances (path "/" (page "1"))) {si}')}
        self.assertEqual(parse(files, "k.kicad_sch")["components"][0]["value"], "1k")

    def test_spaces_on_last_repeated_sheet_empty_every_instance(self):
        a, b = u(170), u(180)
        si = (f'(symbol_instances (path "/{a}/{u(23)}" (reference "R10") (unit 1) (value "10k")'
              f' (footprint "")) (path "/{b}/{u(23)}" (reference "R11") (unit 1) (value " ")'
              f' (footprint "")))')
        tail = (f'(sheet_instances (path "/" (page "1")) (path "/{a}" (page "2"))'
                f' (path "/{b}" (page "3"))) {si}')
        root = sheet(a, "child.kicad_sch", 100) + " " + sheet(b, "child.kicad_sch", 140)
        files = {"rep.kicad_sch": sch(20211123, ROOT_UUID, root, tail=tail),
                 "child.kicad_sch": sch(20211123, CHILD_UUID, sym(u(23), "R1", "1k", 50))}
        got = sorted((c["reference"], c["value"])
                     for c in parse(files, "rep.kicad_sch")["components"])
        self.assertEqual(got, [("R10", ""), ("R11", "")])


if __name__ == "__main__":
    unittest.main()
