"""The BOM tools read and edit Value, Footprint, Datasheet and Description as the analyzer reads them."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "bom" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import bom_manager
import edit_properties
import sync_datasheet_urls
from kicad_core.fields import claim_mandatory_names, symbol_field_map
from kicad_core.sexp import parse
from schematic.reader import _symbol_fields, mandatory_property


def _block(*props):
    return "(symbol (lib_id \"Device:R\") " + " ".join(
        f'(property "{n}" "{v}" (at 0 0 0))' for n, v in props) + ")"


class ExtractPropertiesTest(unittest.TestCase):
    def test_lowercase_mandatory_fields_read(self):
        p = bom_manager.extract_properties(_block(
            ("value", "10k"), ("footprint", "R_0603"), ("datasheet", "http://d"),
            ("DESCRIPTION", "res")))
        self.assertEqual((p["Value"], p["Footprint"], p["Datasheet"], p["Description"]),
                         ("10k", "R_0603", "http://d", "res"))
        self.assertNotIn("value", p)

    def test_first_duplicate_wins(self):
        p = bom_manager.extract_properties(_block(
            ("Reference", "R1"), ("Reference", "R9"), ("Footprint", "A"), ("footprint", "B")))
        self.assertEqual((p["Reference"], p["Footprint"]), ("R1", "A"))
        self.assertEqual((p["Reference_1"], p["footprint_1"]), ("R9", "B"))

    def test_exact_names_unchanged(self):
        p = bom_manager.extract_properties(_block(
            ("Reference", "R1"), ("Value", "10k"), ("Footprint", "F"), ("MPN", "X")))
        self.assertEqual(p, {"Reference": "R1", "Value": "10k", "Footprint": "F", "MPN": "X"})

    def test_reference_matches_in_any_case(self):
        p = bom_manager.extract_properties(_block(("reference", "X"), ("Reference", "R1")))
        self.assertEqual((p["Reference"], p["Reference_1"]), ("X", "R1"))

    def test_custom_field_last_wins(self):
        p = bom_manager.extract_properties(_block(("MPN", "A"), ("MPN", "B")))
        self.assertEqual(p["MPN"], "B")


class HelperParityTest(unittest.TestCase):
    PAIRS = [("Reference", "R1"), ("Reference", "R9"), ("value", "10k"), ("Value", "22k"),
             ("FOOTPRINT", "A"), ("footprint", "B"), ("datasheet", "http://x"),
             ("description", "d1"), ("Description", "d2")]
    EXPECTED = {"Reference": "R1", "Value": "10k", "Footprint": "A",
                "Datasheet": "http://x", "Description": "d1", "Value_1": "22k",
                "footprint_1": "B", "Description_1": "d2", "Reference_1": "R9"}

    def test_helper_matches_analyzer(self):
        mine = symbol_field_map(self.PAIRS)
        sym = parse(_block(*self.PAIRS))
        value = mandatory_property(sym, "Value")
        footprint = mandatory_property(sym, "Footprint")
        theirs = dict(_symbol_fields(sym, value, footprint, False))
        for name, expected in self.EXPECTED.items():
            self.assertEqual(mine[name], expected, name)
            self.assertEqual(theirs[name], expected, name)

    def test_helper_does_not_trim_whitespace(self):
        self.assertEqual(symbol_field_map([("Value", "  10k ")])["Value"], "  10k ")


class ClaimNamesTest(unittest.TestCase):
    """The numbers kicad-cli 10.0.9 and 11.0.0-rc1 give, read from their netlists."""

    def names(self, *names):
        return [name for name, _ in claim_mandatory_names((name, "") for name in names)]

    def test_numbering_follows_the_name_as_written(self):
        self.assertEqual(self.names("Value", "VALUE", "Value", "value"), ["Value", "VALUE_1", "Value_1", "value_1"])
        self.assertEqual(self.names("Value_1", "Value", "Value"), ["Value_1", "Value", "Value_2"])
        self.assertEqual(self.names(*["Value"] * 10), ["Value"] + [f"Value_{n}" for n in range(1, 10)])

    def test_user_fields_keep_their_names(self):
        self.assertEqual(self.names("MPN", "mpn", "MPN", "Values"), ["MPN", "mpn", "MPN", "Values"])


class AnalyzeTest(unittest.TestCase):
    def test_bom_groups_by_any_case_value(self):
        def sym(ref, value_name, uuid):
            return ('(symbol (lib_id "Device:R") (at 10 10 0) (unit 1) (in_bom yes) (on_board yes)'
                    f' (dnp no) (uuid "{uuid}")\n  (property "Reference" "{ref}" (at 0 0 0))\n'
                    f'  (property "{value_name}" "10k" (at 0 0 0))\n'
                    '  (property "Footprint" "R:R_0603" (at 0 0 0))\n)\n')
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.kicad_sch"
            p.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "r")\n'
                         + sym("R1", "Value", "a") + sym("R2", "value", "b") + ")\n",
                         encoding="utf-8")
            report = bom_manager.analyze(p)
        self.assertEqual([e["quantity"] for e in report["bom"]], [2])


class EditAnyCaseTest(unittest.TestCase):
    def edit(self, updates, *props):
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(("Reference", "R1"), *props) + ")\n"
        out, log = edit_properties.apply_updates(text, {"R1": updates})
        block = out[out.index("(symbol "):]
        fields = [(p[1], p[2]) for p in parse(block) if isinstance(p, list) and p[0] == "property"]
        return fields[1:], [(e["action"], e.get("old_value")) for e in log]

    def test_field_is_updated_under_the_name_the_file_uses(self):
        for name in ("value", "FOOTPRINT", "datasheet", "description"):
            with self.subTest(name):
                fields, log = self.edit({name.capitalize(): 'n"ew'}, (name, "old"), ("MPN", "X"))
                self.assertEqual(fields, [(name, 'n"ew'), ("MPN", "X")])
                self.assertEqual(log, [("updated", "old")])

    def test_first_duplicate_is_the_one_edited(self):
        fields, log = self.edit({"Datasheet": "new"}, ("Datasheet", "a"), ("datasheet", "b"))
        self.assertEqual(fields, [("Datasheet", "new"), ("datasheet", "b")])
        self.assertEqual(log, [("updated", "a")])

    def test_two_spellings_in_one_update_are_one_field(self):
        same, _ = self.edit({"Datasheet": "new", "datasheet": "new"}, ("Datasheet", "a"))
        self.assertEqual(same, [("Datasheet", "new")])
        differ, log = self.edit({"Datasheet": "x", "datasheet": "longer"}, ("Datasheet", "a"))
        self.assertEqual(differ, [("Datasheet", "a")])
        self.assertEqual([action for action, _ in log], ["error"])

    def test_only_the_first_entry_changes_in_the_file(self):
        head = '(kicad_sch (version 20250114) (uuid "r")\n\t(symbol (lib_id "Device:R")\n'
        tail = '\t\t(pin "1" (uuid "p"))\n\t)\n)\n'
        for first, second in (("Datasheet", "Datasheet"), ("Datasheet", "DATASHEET"),
                              ("datasheet", "Datasheet")):
            for a, b in (("", "http://b"), ("http://a", ""), ("~", "http://b"), ("http://a", "http://b")):
                with self.subTest(first=first, second=second, a=a, b=b):
                    text = (f'{head}\t\t(property "Reference" "R1" (at 0 0 0))\n'
                            f'\t\t(property "{first}" "@" (at 1 2 0) (effects (hide yes)))\n'
                            f'\t\t(property "MPN" "X" (at 0 0 0))\n'
                            f'\t\t(property "{second}" "{b}" (at 3 4 0))\n{tail}')
                    out, _ = edit_properties.apply_updates(text.replace("@", a), {"R1": {"Datasheet": "new"}})
                    self.assertEqual(out, text.replace("@", "new"))

    def test_the_later_entry_is_edited_under_the_name_kicad_gives_it(self):
        fields, log = self.edit({"DATASHEET_1": "new"}, ("Datasheet", "a"), ("DATASHEET", "b"))
        self.assertEqual(fields, [("Datasheet", "a"), ("DATASHEET", "new")])
        self.assertEqual(log, [("updated", "b")])

    def test_a_lower_case_reference_field_is_never_the_designator(self):
        fields, _ = self.edit({"reference": "new"}, ("reference", "D601"))
        self.assertEqual(fields, [("reference", "new")])
        fields, _ = self.edit({"reference": "new"}, ("MPN", "X"))
        self.assertEqual(fields, [("MPN", "X"), ("reference", "new")])
        fields, log = self.edit({"reference": "longer", "reference_1": "x"}, ("reference", "D601"))
        self.assertEqual(fields, [("reference", "D601")])
        self.assertEqual([action for action, _ in log], ["error"])
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(("reference", "R1")) + ")\n"
        out, _ = edit_properties.apply_updates(text, {"R1": {"reference": "new"}})
        self.assertIn('"reference" "R1"', out)
        self.assertIn('"reference" "new"', out)

    def test_part_is_found_by_the_property_named_exactly_reference(self):
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(
            ("reference", "X1"), ("Reference", "R1"), ("MPN", "old")) + ")\n"
        shown = text[:-len("))\n")] + ' (instances (project "p" (path "/r" (reference "R5") (unit 1))))))\n'
        for sheet, ref in ((text, "R1"), (shown, "R5")):
            out, _ = edit_properties.apply_updates(sheet, {ref: {"MPN": "new"}})
            self.assertEqual(out, sheet.replace("old", "new"))
            # X1 is another part, not on this sheet
            out, log = edit_properties.apply_updates(sheet, {"X1": {"MPN": "new"}})
            self.assertEqual((out, [e["action"] for e in log]), (sheet, ["error"]))
        self.assertEqual(list(sync_datasheet_urls.extract_symbols(text)), ["R1"])
        power = text.replace('"R1"', '"#PWR01"')
        self.assertEqual(sync_datasheet_urls.extract_symbols(power), {})

    def test_reference_in_another_case_finds_the_part_when_it_is_the_only_one(self):
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(("REFERENCE", "R1"), ("MPN", "old")) + ")\n"
        shown = text[:-len("))\n")] + ' (instances (project "p" (path "/r" (reference "R5") (unit 1))))))\n'
        for sheet, ref in ((text, "R1"), (shown, "R5")):
            out, _ = edit_properties.apply_updates(sheet, {ref: {"MPN": "new"}})
            self.assertEqual(out, sheet.replace("old", "new"))
        self.assertEqual(list(sync_datasheet_urls.extract_symbols(text)), ["R1"])

    def test_kicad6_update_reaches_only_its_own_part(self):
        # kicad-cli 10.0.9 shows R1 and D601: the root's symbol_instances name the parts
        text = ('(kicad_sch (version 20211123) (uuid "r")\n'
                + _block(("reference", "D601"), ("Reference", "R1"), ("MPN", "RES"), ("Datasheet", ""))
                    .replace('(lib_id "Device:R")', '(lib_id "Device:R") (uuid "a")') + "\n"
                + _block(("Reference", "D601"), ("MPN", "LED"), ("Datasheet", ""))
                    .replace('(lib_id "Device:R")', '(lib_id "Device:R") (uuid "b")') + "\n"
                + '(symbol_instances (path "/a" (reference "R1") (unit 1) (value "") (footprint ""))'
                  ' (path "/b" (reference "D601") (unit 1) (value "") (footprint "")))\n)\n')
        for ref, old in (("D601", '"LED"'), ("R1", '"RES"')):
            out, log = edit_properties.apply_updates(text, {ref: {"MPN": "new"}})
            self.assertEqual(out, text.replace(old, '"new"'))
            self.assertEqual([e["action"] for e in log], ["updated"])
        self.assertEqual({ref: s["keys"] for ref, (s,) in sync_datasheet_urls.extract_symbols(text).items()},
                         {"R1": ["RES"], "D601": ["LED"]})

    def test_other_names_match_exactly(self):
        fields, _ = self.edit({"MPN": "new"}, ("mpn", "old"))
        self.assertEqual(fields, [("mpn", "old"), ("MPN", "new")])


class SyncAnyCaseTest(unittest.TestCase):
    def test_symbol_fields_read_in_any_case(self):
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(
            ("Reference", "R1"), ("value", "LM1117"), ("Datasheet", ""), ("datasheet", "http://d")) + ")\n"
        (symbol,) = sync_datasheet_urls.extract_symbols(text)["R1"]
        self.assertEqual((symbol["datasheet"], symbol["keys"]), ("", ["LM1117"]))

    def test_url_is_written_to_the_first_entry(self):
        text = '(kicad_sch (version 20250114) (uuid "r")\n' + _block(
            ("Reference", "R1"), ("MPN", "LM1117"), ("Datasheet", ""), ("datasheet", "http://old")) + ")\n"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.kicad_sch"
            p.write_text(text, encoding="utf-8")
            (Path(d) / "datasheets").mkdir()
            (Path(d) / "datasheets" / "manifest.json").write_text(json.dumps(
                {"parts": {"LM1117": {"status": "ok", "datasheet_url": "http://new"}}}), encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                result = sync_datasheet_urls.sync_datasheet_urls(str(p))
            self.assertEqual((result["filled"], result["mismatched"]), (1, 0))
            self.assertEqual(p.read_text(encoding="utf-8"),
                             text.replace('"Datasheet" ""', '"Datasheet" "http://new"'))


if __name__ == "__main__":
    unittest.main()
