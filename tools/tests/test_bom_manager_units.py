# tools/tests/test_bom_manager_units.py
"""bom_manager packages multi-unit parts and keeps DNP parts on their own lines.

Expected values follow KiCad 10.0.7: netlist_exporter_xml.cpp addSymbolFields (a part whose
library symbol has several units takes Value / Footprint / Datasheet / Description from the
lowest-numbered unit with non-blank text; single-unit parts are untouched), and the BOM export,
which lists a DNP part with the DNP flag on its own row.
"""
import contextlib, csv, io, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "bom" / "scripts"))

import bom_manager
from tools.tests._fixtures import fixture_path, have

RULE_AREA_FLAGS = fixture_path("sch-rule-areas", "flags")

LIB = '''(lib_symbols
  (symbol "74xx:74HC14" (symbol "74HC14_1_1") (symbol "74HC14_2_1") (symbol "74HC14_0_1"))
  (symbol "Device:R" (symbol "R_0_1") (symbol "R_1_1")))'''


def sym(lib, ref, unit, value, footprint="", uuid="", dnp=False, populate=None):
    extra = f'  (property "POPULATE" "{populate}" (at 0 0 0))\n' if populate is not None else ""
    return (f'(symbol (lib_id "{lib}") (at 10 10 0) (unit {unit}) (in_bom yes) (on_board yes)'
            f' (dnp {"yes" if dnp else "no"}) (uuid "{uuid}")\n'
            f'  (property "Reference" "{ref}" (at 0 0 0))\n'
            f'  (property "Value" "{value}" (at 0 0 0))\n'
            + extra +
            f'  (property "Footprint" "{footprint}" (at 0 0 0)))\n')


class UnitsAndDnp(unittest.TestCase):
    def bom(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.kicad_sch"
            p.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "r")\n'
                         + LIB + "\n" + body + ")\n", encoding="utf-8")
            return bom_manager.analyze(p)["bom"]

    def line(self, bom, ref):
        return next(e for e in bom if ref in e["references"])

    def test_footprint_from_lowest_unit_that_has_one(self):
        bom = self.bom(sym("74xx:74HC14", "U1", 2, "74HC14", "", "a")
                       + sym("74xx:74HC14", "U1", 1, "74HC14", "Package_DIP:DIP-14", "b"))
        self.assertEqual(self.line(bom, "U1")["footprint"], "Package_DIP:DIP-14")
        self.assertEqual(self.line(bom, "U1")["quantity"], 1)

    def test_conflicting_units_take_the_lowest(self):
        bom = self.bom(sym("74xx:74HC14", "U1", 3, "74HC14", "Package_SO:SO-8", "a")
                       + sym("74xx:74HC14", "U1", 1, "74HC14", "Package_SO:SOP-8", "b"))
        self.assertEqual(self.line(bom, "U1")["footprint"], "Package_SO:SOP-8")

    def test_single_unit_library_symbol_is_not_merged(self):
        # Two symbols sharing a reference whose library symbol has one unit: KiCad does not merge
        bom = self.bom(sym("Device:R", "R1", 1, "10k", "", "a")
                       + sym("Device:R", "R1", 2, "10k", "R:R_0603", "b"))
        self.assertEqual(self.line(bom, "R1")["footprint"], "")

    def test_two_unit_1_symbols_sharing_a_reference_are_not_merged(self):
        # A copied single-unit symbol keeps the reference; both are (unit 1), so the gate's
        # placed-unit fallback must not merge them either, with or without the library entry
        body = (sym("Device:R", "R1", 1, "10k", "", "a")
                + sym("Device:R", "R1", 1, "10k", "R:R_0603", "b"))
        self.assertEqual(self.line(self.bom(body), "R1")["footprint"], "")
        self.assertEqual(self.line(self.bom(body.replace("Device:R", "Lib:Unknown")), "R1")["footprint"], "")

    def test_dnp_part_does_not_join_a_fitted_line(self):
        bom = self.bom(sym("Device:R", "R1", 1, "10k", "R:R_0603", "a")
                       + sym("Device:R", "R2", 1, "10k", "R:R_0603", "b", dnp=True))
        self.assertEqual(len(bom), 2)
        self.assertFalse(self.line(bom, "R1")["dnp"])
        self.assertTrue(self.line(bom, "R2")["dnp"])
        self.assertEqual(self.line(bom, "R2")["references"], ["R2"])


class PopulateField(unittest.TestCase):
    """POPULATE is a population flag: 0/no/false = not fitted, 1/yes/true/empty = fitted."""

    def test_is_dnp_vocabulary(self):
        no = "(symbol (dnp no))"
        for val, expect in (("1", False), ("0", True), ("", False), ("yes", False),
                            ("true", False), ("no", True), ("false", True), (" 0 ", True),
                            ("DNP", True), ("dnp", True)):
            self.assertEqual(bom_manager.is_dnp(no, {"POPULATE": val}), expect, val)

    def test_is_dnp_shares_the_translator_population_vocabulary(self):
        no = "(symbol (dnp no))"
        for val, expect in (("N", True), ("n", True), ("DNF", True), ("Do not fit", True),
                            ("Not Fitted", True), ("unfitted", True), ("Do Not Populate", True),
                            ("1", False), ("OPT4003DNPRQ1", False), ("NDNP", False)):
            self.assertEqual(bom_manager.is_dnp(no, {"POPULATE": val}), expect, val)

    def test_dnp_attribute_and_dnp_field_still_win(self):
        self.assertTrue(bom_manager.is_dnp("(symbol (dnp yes))", {"POPULATE": "1"}))
        self.assertTrue(bom_manager.is_dnp("(symbol (dnp no))", {"DNP": "1"}))
        self.assertTrue(bom_manager.is_dnp("(symbol (dnp no))", {"POPULATE": "1", "DNP": "yes"}))

    def test_populate_one_is_never_dnp(self):
        self.assertFalse(bom_manager.is_dnp("", {"POPULATE": "1"}))

    def test_two_identical_parts_split_by_populate(self):
        body = (sym("Device:R", "R1", 1, "10k", "R:R_0603", "a", populate="1")
                + sym("Device:R", "R2", 1, "10k", "R:R_0603", "b", populate="0"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.kicad_sch"
            p.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "r")\n'
                         + LIB + "\n" + body + ")\n", encoding="utf-8")
            bom = bom_manager.analyze(p)["bom"]
        self.assertEqual(len(bom), 2)
        fitted = next(e for e in bom if "R1" in e["references"])
        unfitted = next(e for e in bom if "R2" in e["references"])
        self.assertFalse(fitted["dnp"])
        self.assertTrue(unfitted["dnp"])

    def test_order_file_holds_only_the_fitted_part(self):
        body = (sym("Device:R", "R1", 1, "10k", "R:R_0603", "a", populate="1")
                + sym("Device:R", "R2", 1, "10k", "R:R_0603", "b", populate="0"))
        with tempfile.TemporaryDirectory() as tmp:
            sch = Path(tmp) / "t.kicad_sch"
            sch.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "r")\n'
                           + LIB + "\n" + body + ")\n", encoding="utf-8")
            csv_path = Path(tmp) / "bom.csv"
            bom_manager.export_csv(bom_manager.analyze(sch), csv_path)
            import csv
            with open(csv_path, newline="", encoding="utf-8-sig") as f:
                rows = {r["Reference"]: r for r in csv.DictReader(f)}
            self.assertEqual(rows["R1"]["DNP"], "")
            self.assertEqual(rows["R2"]["DNP"].lower(), "yes")
            out = Path(tmp) / "orders"
            summary = bom_manager.generate_order_files(csv_path, out, distributor_filter="lcsc")
            self.assertEqual(summary.get("skipped_dnp"), ["R2"], summary)


class AnyUnitDnp(unittest.TestCase):
    """Oracle: `kicad-cli sch export bom` 10.0.8 and 10.0.9, which mark a multi-unit part DNP
    when any unit in the BOM is.  KiCad also marks a reference used twice DNP when either copy
    is; there bom_manager differs on purpose and keeps the first symbol's flag."""
    bom = UnitsAndDnp.bom

    def dnp(self, *symbols, ref="U1"):
        return [e["dnp"] for e in self.bom("".join(symbols)) if ref in e["references"]]

    def unit(self, n, dnp=False, ref="U1", lib="74xx:74HC14", in_bom=True):
        text = sym(lib, ref, n, "V", "F:F", f"{ref}-{n}-{dnp}", dnp=dnp)
        return text if in_bom else text.replace("(in_bom yes)", "(in_bom no)")

    def test_any_unit_marks_the_part(self):
        self.assertEqual(self.dnp(self.unit(1), self.unit(2, dnp=True)), [True])
        self.assertEqual(self.dnp(self.unit(2), self.unit(1, dnp=True)), [True])
        self.assertEqual(self.dnp(self.unit(1), self.unit(2)), [False])

    def test_the_part_leaves_the_fitted_line(self):
        bom = self.bom(self.unit(1) + self.unit(2, dnp=True) + self.unit(1, ref="U2"))
        self.assertEqual([(e["references"], e["quantity"], e["dnp"]) for e in bom],
                         [(["U1"], 1, True), (["U2"], 1, False)])

    def test_a_unit_left_out_of_the_bom_does_not_count(self):
        self.assertEqual(self.dnp(self.unit(1), self.unit(2, dnp=True, in_bom=False)), [False])

    def test_unannotated_reference_keeps_its_own_flag(self):
        self.assertEqual(self.dnp(self.unit(1, ref="U?"), self.unit(2, dnp=True, ref="U?"), ref="U?"),
                         [False])

    def test_duplicated_reference_keeps_its_own_flag(self):
        for name, symbols in {
            "single-unit part": (self.unit(1, lib="Device:R"), self.unit(1, dnp=True, lib="Device:R")),
            "unit placed twice": (self.unit(1), self.unit(1, dnp=True)),
            "one of two units placed twice": (self.unit(1), self.unit(2, dnp=True), self.unit(2)),
            "two parts, same unit": (self.unit(1), self.unit(1, dnp=True, lib="Device:R")),
            "two parts, different units": (self.unit(1), self.unit(2, dnp=True, lib="Lib:Other")),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.dnp(*symbols), [False])

    @unittest.skipUnless(have(RULE_AREA_FLAGS), "KH_FIXTURES not set")
    def test_matches_kicad_on_units_in_dnp_rule_areas(self):
        # kicad-cli 10.0.8 BOM: U1, U2 and U3 have one unit each inside a DNP area
        with open(RULE_AREA_FLAGS / "bom10.csv", newline="", encoding="utf-8") as f:
            kicad = {r["Ref"]: r["DNP"] == "DNP" for r in csv.DictReader(f)}
        bom = bom_manager.analyze(RULE_AREA_FLAGS / "ra_flags.kicad_sch", recursive=True)["bom"]
        ours = {ref: e["dnp"] for e in bom for ref in e["references"]}
        self.assertEqual({r: ours[r] for r in ("U1", "U2", "U3")}, {r: kicad[r] for r in ("U1", "U2", "U3")})


class ExportDistributors(unittest.TestCase):
    def export(self, *names):
        with tempfile.TemporaryDirectory() as tmp:
            sch, out = Path(tmp) / "t.kicad_sch", Path(tmp) / "bom.csv"
            sch.write_text('(kicad_sch (version 20250114) (generator "eeschema") (uuid "r")\n'
                           + LIB + "\n" + sym("Device:R", "R1", 1, "10k") + ")\n", encoding="utf-8")
            argv = ["bom_manager.py", "export", str(sch), "-o", str(out)]
            for name in names:
                argv += ["--add-distributor", name]
            err = io.StringIO()
            # A home folder without a user config
            with mock.patch.dict(os.environ, {"HOME": tmp, "USERPROFILE": tmp}), \
                    mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err):
                bom_manager.main()
            with open(out, newline="", encoding="utf-8-sig") as f:
                columns = next(csv.reader(f))
        return [ln for ln in err.getvalue().splitlines() if ln.startswith("Warning")], columns

    def test_unknown_name_warns_once_and_known_ones_get_columns(self):
        warnings, columns = self.export("Arrow", "dk", "arrow")
        self.assertEqual(len(warnings), 1, warnings)
        for word in ("arrow", "digikey", "mouser", "lcsc", "element14"):
            self.assertIn(word, warnings[0])
        self.assertIn("DigiKey", columns)

    def test_known_names_do_not_warn(self):
        self.assertEqual(self.export("digikey", "JLCPCB", "Farnell")[0], [])


class LcscOrderSummary(unittest.TestCase):
    """The LCSC order file is the JLCPCB assembly BOM: designators, no quantity."""
    ROWS = ("Reference,Qty,Value,Footprint,MPN,DigiKey,LCSC,Chosen_Distributor,DNP\n"
            '"C1,C2",2,100nF,0402,CL05B104,1276-1-ND,C1525,,\n'
            'J1,1,Header,PH,"HDR,HSG",H1-ND,"C10,C11",,\n'
            ",1,Standoff,M3,S1,S1-ND,C30,,\n"
            ",4,Screw,M3,S2,S2-ND,C31,,\n")

    def order(self, distributor):
        with tempfile.TemporaryDirectory() as tmp:
            bom = Path(tmp) / "bom.csv"
            bom.write_text(self.ROWS, encoding="utf-8")
            result = bom_manager.generate_order_files(bom, Path(tmp) / "out", boards=5, spares=2,
                                                      distributor_filter=distributor)
            with open(result["orders"][distributor]["file"], newline="", encoding="utf-8") as f:
                return result, f.read().splitlines()

    def test_counts_one_board_and_a_split_row_once(self):
        result, text = self.order("lcsc")
        self.assertEqual(result["orders"]["lcsc"]["lines"], 5)
        self.assertEqual(result["orders"]["lcsc"]["components"], 2 + 1 + 1 + 4)
        self.assertEqual(text[0], "Comment,Designator,Footprint,LCSC Part #")
        line = next(ln for ln in bom_manager.format_order_summary(result).splitlines() if "JLCPCB BOM" in ln)
        self.assertIn("8 components per board, no quantity column", line)

    def test_other_distributors_count_boards_and_spares(self):
        result, _ = self.order("digikey")
        self.assertEqual(result["orders"]["digikey"]["components"], sum(q * 5 + 2 for q in (2, 1, 1, 4)))
        self.assertNotIn("per board", bom_manager.format_order_summary(result))


if __name__ == "__main__":
    unittest.main()
