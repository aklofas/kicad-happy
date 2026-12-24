"""A bus-alias member that names another alias: KiCad 11 reads it as that alias's members, KiCad
10 as a net of its own, and the root file's format decides which reading applies.  The design is
the one of test_project_bus_aliases: one root bus joins sheet A's and sheet B's {DATA}, and each
sheet taps D0, D1, E0 and E1.  The expected joins are the netlists of kicad-cli 10.0.8 (KiCad 10
format) and kicad-cli 11.0.0-rc1 (KiCad 11 format) of the same files; a test says so where the
analyzer differs on purpose."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from tools.tests.test_project_bus_aliases import (  # noqa: E402
    NIL, SECOND_DECLARED, SECOND_FILE, SHEET_A, VERSION, alias, alias_names, analyze, bus_files,
    joins, pro_text)
from tools.tests.test_same_sheet_power_names import R_LIB, ROOT_UUID, Sheet  # noqa: E402

KICAD_10 = VERSION
KICAD_11 = 20260830
SHEET_C = "00000000-0000-0000-0000-0000000000d1"
FILE_C = "00000000-0000-0000-0000-0000000000d2"


def in_format(files, version, names=None):
    """*files* with the schematics (those in *names*, when given) in format *version*."""
    return {n: t.replace(f"(version {VERSION})", f"(version {version})")
            if n.endswith(".kicad_sch") and (names is None or n in names) else t
            for n, t in files.items()}


def with_alias(text, block):
    """The schematic *text* with *block* added at its end."""
    head, tail = text.rsplit(")", 1)
    return f"{head} {block}){tail}"


def result(version, table=None, root_extra="", a_extra="", b_extra=""):
    files = bus_files(root_extra=root_extra, a_extra=a_extra)
    files["b.kicad_sch"] = with_alias(files["b.kicad_sch"], b_extra)
    files["t.kicad_pro"] = pro_text() if table is None else pro_text(table)
    return analyze(in_format(files, version))


def resolved(r):
    return {a["name"]: a["resolved_nets"] for a in r["bus_topology"]["aliases"]}


class ProjectTableTest(unittest.TestCase):
    def check(self, table, kicad10, kicad11):
        for version, want in ((KICAD_10, kicad10), (KICAD_11, kicad11)):
            with self.subTest(version=version):
                self.assertEqual(joins(result(version, table)), want)

    def test_members_that_name_no_alias(self):
        self.check({"DATA": ["D0", "D1"]}, ["D0", "D1"], ["D0", "D1"])

    def test_member_that_names_an_alias(self):
        table = {"DATA": ["D0", "D1", "EX"], "EX": ["E0", "E1"]}
        self.check(table, ["D0", "D1"], ["D0", "D1", "E0", "E1"])
        self.assertEqual(resolved(result(KICAD_10, table)), {"DATA": 2, "EX": 2})
        self.assertEqual(resolved(result(KICAD_11, table)), {"DATA": 4, "EX": 2})

    def test_the_first_format_newer_than_kicad_10_reads_as_kicad_11(self):
        self.assertEqual(joins(result(VERSION + 1, {"DATA": ["D0", "EX"], "EX": ["E0"]})), ["D0", "E0"])

    def test_alias_that_names_itself_keeps_its_members(self):
        """kicad-cli 11.0.0-rc1 makes no bus of {DATA} here and joins nothing."""
        self.check({"DATA": ["DATA", "D0", "D1"]}, ["D0", "D1"], ["D0", "D1"])
        self.check({"DATA": ["DATA", "EX", "D0", "D1"], "EX": ["E0"]}, ["D0", "D1"], ["D0", "D1"])

    def test_aliases_that_name_each_other_keep_their_members(self):
        """kicad-cli 11.0.0-rc1 joins nothing here either."""
        for table in ({"DATA": ["D0", "EX"], "EX": ["E0", "DATA"]},
                      {"DATA": ["D0", "EX"], "EX": ["E0", "FX"], "FX": ["E1", "DATA"]},
                      {"DATA": ["D0", "EX"], "EX": ["E0", "EX"]},
                      {"DATA": ["D0", "EX"], "EX": ["E0", "{DATA}"]}):
            with self.subTest(table=table):
                self.check(table, ["D0"], ["D0"])

    def test_no_alias_is_expanded_beside_one_that_leads_back_to_itself(self):
        """The group member {EX} is expanded with the label, so EX must stay as written too.
        kicad-cli 11.0.0-rc1 joins nothing in the first design; in the second, where the label
        has no part in the cycle, it joins E0 as well."""
        self.check({"DATA": ["DATA", "{EX}"], "EX": ["D0", "FX"], "FX": ["E0", "E1"]}, ["D0"], ["D0"])
        self.check({"DATA": ["D0", "EX"], "EX": ["E0"], "ZZ": ["ZZ", "E1"]}, ["D0"], ["D0"])

    def test_nesting_goes_as_deep_as_the_table(self):
        table = {"DATA": ["D0", "L1"], "L1": ["L2"], "L2": ["L3"], "L3": ["L4"], "L4": ["L5"],
                 "L5": ["L6"], "L6": ["D1"]}
        self.check(table, ["D0"], ["D0", "D1"])

    def test_vector_and_shared_members(self):
        self.check({"DATA": ["EX", "D0"], "EX": ["E[0..1]"]}, ["D0"], ["D0", "E0", "E1"])
        self.check({"DATA": ["EX", "FX", "D0"], "EX": ["E0", "D1"], "FX": ["D1", "E1"]},
                   ["D0"], ["D0", "D1", "E0", "E1"])

    def test_names_with_a_slash_or_an_escaped_space(self):
        self.check({"DATA": ["D0", "A/B"], "A/B": ["E0", "E1"]}, ["D0"], ["D0", "E0", "E1"])
        self.check({"DATA": ["D0", "MY\\ BUS"], "MY BUS": ["E0", "E1"]}, ["D0"], ["D0", "E0", "E1"])


class SheetAliasTest(unittest.TestCase):
    DATA = alias("DATA", "D0", "EX")
    EX = alias("EX", "E0", "E1")

    def test_alias_of_another_sheet(self):
        for version, want in ((KICAD_10, ["D0"]), (KICAD_11, ["D0", "E0", "E1"])):
            with self.subTest(version=version):
                self.assertEqual(joins(result(version, root_extra=self.DATA, a_extra=self.EX)), want)

    def test_the_root_format_decides(self):
        """An older sub-sheet follows its root."""
        files = bus_files(root_extra=self.DATA, a_extra=self.EX)
        self.assertEqual(joins(analyze(in_format(files, KICAD_11, ["t.kicad_sch"]))), ["D0", "E0", "E1"])

    def test_alias_that_two_sheets_define_alike(self):
        same = {"a_extra": self.EX, "b_extra": self.EX}
        self.assertEqual(joins(result(KICAD_11, root_extra=self.DATA, **same)), ["D0", "E0", "E1"])

    def test_no_alias_is_expanded_beside_one_defined_in_two_ways(self):
        """kicad-cli 11.0.0-rc1 joins E1 as well in the first design and E0 in the second."""
        two = {"a_extra": alias("EX", "E0"), "b_extra": alias("EX", "E1")}
        self.assertEqual(joins(result(KICAD_11, root_extra=self.DATA, **two)), ["D0"])
        two = {"a_extra": alias("ZZ", "D1"), "b_extra": alias("ZZ", "E1")}
        self.assertEqual(joins(result(KICAD_11, root_extra=self.DATA + alias("EX", "E0"), **two)), ["D0"])

    def test_the_definition_kicad_does_not_use_meets_no_expanded_alias(self):
        """DATA is defined on sheet C, below A, and on B; kicad-cli uses B's, D0 alone, and joins
        D0 alone.  The analyzer uses C's, and must not add E1 to it: through the group member
        {EX}, or across the root bus from sheet B's pin {EX}.  (E0 is C's own, joined in the
        first design in both formats.)"""
        for c_alias, root_extra, b_bus, want in (
                (alias("DATA", "D0", "{EX}"), alias("EX", "E0", "FX") + alias("FX", "E1"), "{DATA}",
                 ["D0", "E0"]),
                (alias("DATA", "D0", "E1"), alias("EX", "FX", "D0") + alias("FX", "E1"), "{EX}", ["D0"])):
            sheet_c = (f'(sheet (at 150 150) (size 20 20) (uuid "{SHEET_C}")'
                       ' (property "Sheetname" "C" (at 150 149 0))'
                       ' (property "Sheetfile" "c.kicad_sch" (at 150 171 0))'
                       f' (instances (project "t" (path "/{ROOT_UUID}/{SHEET_A}" (page "4")))))')
            files = bus_files(root_extra=root_extra, a_extra=sheet_c)
            files["b.kicad_sch"] = with_alias(files["b.kicad_sch"].replace("{DATA}", b_bus),
                                              alias("DATA", "D0"))
            head, sheet_b = files["t.kicad_sch"].rsplit('"{DATA}"', 1)
            files["t.kicad_sch"] = f'{head}"{b_bus}"{sheet_b}'
            files["c.kicad_sch"] = with_alias(Sheet(VERSION).text([], uuid=FILE_C, root=False), c_alias)
            files["t.kicad_pro"] = pro_text()
            for version in (KICAD_10, KICAD_11):
                with self.subTest(b_bus=b_bus, version=version):
                    self.assertEqual(joins(analyze(in_format(files, version))), want)

    def test_project_table_replaces_the_sheets_aliases(self):
        """KiCad 10 reads both, KiCad 11 the table alone, unless it is empty."""
        ex, data = self.EX, alias("DATA", "D0", "E0")
        for table, extra, kicad10, kicad11 in (
                ({"ZZ": ["E1"]}, data, ["D0", "E0"], []),
                ({"DATA": ["D1"]}, data, ["D0", "E0"], ["D1"]),
                ({"DATA": ["D0", "EX"]}, ex, ["D0"], ["D0"]),
                ({"DATA": ["D0", "EX"], "EX": ["E0"]}, alias("EX", "E1"), ["D0"], ["D0", "E0"]),
                ({"DATA": ["D0", "EX"], "EX": ["E0", "{FX}"]}, alias("FX", "E1"), ["D0"], ["D0", "E0"]),
                ({}, self.DATA + ex, ["D0"], ["D0", "E0", "E1"])):
            for version, want in ((KICAD_10, kicad10), (KICAD_11, kicad11)):
                with self.subTest(table=table, version=version):
                    r = result(version, table, a_extra=extra)
                    self.assertEqual(joins(r), want)
                    if table and version == KICAD_11:
                        self.assertEqual(alias_names(r), sorted(table))

    def test_alias_of_another_top_level_sheet(self):
        second = Sheet(VERSION)
        second.items.append(self.EX)
        files = bus_files(root_extra=self.DATA)
        files["second.kicad_sch"] = second.text([R_LIB], uuid=SECOND_FILE)
        files["t.kicad_pro"] = pro_text(top_level_sheets=[
            {"filename": "t.kicad_sch", "name": "t", "uuid": NIL},
            {"filename": "second.kicad_sch", "name": "second", "uuid": SECOND_DECLARED}])
        for version, want in ((KICAD_10, ["D0"]), (KICAD_11, ["D0", "E0", "E1"])):
            with self.subTest(version=version):
                r = analyze(in_format(files, version))
                self.assertEqual(alias_names(r), ["DATA", "EX"])
                self.assertEqual(joins(r), want)


if __name__ == "__main__":
    unittest.main()
