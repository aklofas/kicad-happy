"""Lifecycle status takes the worst status any distributor reports, whatever the
query order; discontinuation flags and DigiKey's own labels are read."""
import io, itertools, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import lifecycle_engine  # noqa: E402

NAMES = ("lcsc", "digikey", "element14", "mouser")


def audit(**replies):
    """audit_component with each named source answering the given dict (others None)."""
    fns = {n: (lambda mpn, r=replies.get(n): dict(r) if r is not None else None) for n in NAMES}
    with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", fns["lcsc"]), \
            mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", fns["digikey"]), \
            mock.patch.object(lifecycle_engine, "query_lifecycle_element14", fns["element14"]), \
            mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", fns["mouser"]):
        return lifecycle_engine.audit_component("X1", [], delay=0)


class WorstStatusTest(unittest.TestCase):
    def test_obsolete_and_active_is_a_split_obsolete(self):
        for first, second in itertools.permutations(
                [("digikey", {"status": "Obsolete"}), ("mouser", {"status": "New Product"})]):
            r = audit(**dict([first, second]))
            self.assertEqual(r["status"], "obsolete")
            self.assertTrue(r["consensus_split"])

    def test_worst_beats_nrnd_regardless_of_source_order(self):
        r = audit(digikey={"status": "Obsolete"}, element14={"status": "NRND"})
        self.assertEqual(r["status"], "obsolete")
        self.assertFalse(r["consensus_split"])
        r = audit(element14={"status": "Obsolete"}, mouser={"status": "NRND"})
        self.assertEqual(r["status"], "obsolete")

    def test_eol_label_with_active_elsewhere(self):
        r = audit(digikey={"status": "Active"}, mouser={"status": "End of Life"})
        self.assertEqual(r["status"], "obsolete")
        self.assertTrue(r["consensus_split"])


class FlagsAndLabelsTest(unittest.TestCase):
    def test_discontinued_flag_raises_an_active_label(self):
        r = audit(digikey={"status": "Active", "discontinued": True})
        self.assertEqual(r["status"], "discontinued")
        self.assertEqual(r["per_source_status"], {"digikey": "discontinued"})

    def test_flag_without_label_states_a_status(self):
        for src in ("digikey", "mouser"):
            r = audit(**{src: {"status": None, "discontinued": True}})
            self.assertEqual(r["status"], "discontinued", src)

    def test_flag_never_lowers_a_worse_label(self):
        r = audit(digikey={"status": "Obsolete", "discontinued": True})
        self.assertEqual(r["status"], "obsolete")

    def test_false_flag_changes_nothing(self):
        r = audit(digikey={"status": "Active", "discontinued": False})
        self.assertEqual(r["status"], "active")

    def test_discontinued_at_digikey_label(self):
        r = audit(digikey={"status": "Discontinued at DigiKey", "discontinued": False})
        self.assertEqual(r["status"], "discontinued")
        self.assertFalse(r["consensus_split"])

    def test_discontinued_at_digikey_demoted_when_another_source_is_active(self):
        r = audit(digikey={"status": "Discontinued at DigiKey", "discontinued": False},
                  mouser={"status": "New Product"})
        self.assertEqual(r["status"], "discontinued")
        self.assertTrue(r["consensus_split"])

    def test_end_of_life_flag_is_not_read(self):
        r = audit(digikey={"status": "Active", "discontinued": False, "end_of_life": True})
        self.assertEqual(r["status"], "active")


class UnknownSourceTest(unittest.TestCase):
    def test_unknown_source_is_not_named_as_eol(self):
        replies = {"digikey": {"status": "Obsolete"}, "mouser": {"status": "New Product"},
                   "element14": {"status": "Preliminary"}}
        fns = {n: (lambda mpn, r=replies.get(n): dict(r) if r is not None else None)
               for n in NAMES}
        analysis = {"bom": [{"mpn": "ABC12345", "references": ["U1"]}]}
        with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", fns["lcsc"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", fns["digikey"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_element14", fns["element14"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", fns["mouser"]):
            out = lifecycle_engine.audit_bom(analysis, delay=0)
        finding = next(f for f in out["findings"] if f.get("rule_id") == "LC-001")
        self.assertEqual(finding["severity"], "warning")
        self.assertIn("while digikey flag EOL", finding["description"])
        self.assertNotIn("element14", finding["description"].split("while")[1])


class UnknownStatusWordingTest(unittest.TestCase):
    def bom_audit(self, replies, mpn="RC0603FR-07330RL"):
        fns = {n: (lambda m, r=replies.get(n): dict(r) if r is not None else None)
               for n in NAMES}
        with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", fns["lcsc"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", fns["digikey"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_element14", fns["element14"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", fns["mouser"]):
            out = lifecycle_engine.audit_bom(
                {"bom": [{"mpn": mpn, "references": ["R1"]}]}, delay=0)
        return next(f for f in out["findings"] if f.get("rule_id", "").startswith("LC-0"))

    def test_no_source_answer_is_not_a_replace_order(self):
        f = self.bom_audit({})
        self.assertEqual(f["rule_id"], "LC-004")
        self.assertFalse(f["recommendation"].startswith("Replace"))
        self.assertIn("No distributor returned RC0603FR-07330RL", f["recommendation"])
        self.assertIn("credentials", f["recommendation"])

    def test_unknown_with_an_unmapped_answer(self):
        # Every source answered, none with a status it maps: no credentials hint.
        f = self.bom_audit({n: {"status": None} for n in NAMES})
        self.assertEqual(f["rule_id"], "LC-004")
        self.assertIn("No distributor returned RC0603FR-07330RL", f["recommendation"])
        self.assertNotIn("credentials", f["recommendation"])

    def test_obsolete_is_still_a_replace_order(self):
        f = self.bom_audit({"digikey": {"status": "Obsolete"}})
        self.assertEqual(f["rule_id"], "LC-001")
        self.assertEqual(f["recommendation"], "Replace RC0603FR-07330RL — part is obsolete.")


class MpnFieldAlternativesTest(unittest.TestCase):
    def run_field(self, field, answers, sources=("digikey",)):
        calls = []

        def digikey(mpn):
            calls.append(mpn)
            return answers.get(mpn)
        none = lambda mpn: None
        with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", none), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", digikey), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_element14", none), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", none):
            out = lifecycle_engine.audit_bom(
                {"bom": [{"mpn": field, "references": ["U1"]}]}, delay=0)
        return calls, out["findings"]

    def test_comma_field_is_looked_up_per_part(self):
        calls, _ = self.run_field("1012, 1012C", {})
        self.assertEqual(calls, ["1012", "1012C"])

    def test_one_alternative_found_is_no_lc004(self):
        _, findings = self.run_field("1012, 1012C", {"1012": {"status": "Active"}})
        self.assertFalse([f for f in findings if f["rule_id"] == "LC-004"])
        act = next(f for f in findings if f["rule_id"] == "LC-ACT")
        self.assertEqual(act["summary"], "1012, 1012C: active (1 ref(s))")

    def test_all_alternatives_missing_is_one_lc004(self):
        _, findings = self.run_field("1012, 1012C", {})
        lc4 = [f for f in findings if f["rule_id"] == "LC-004"]
        self.assertEqual(len(lc4), 1)
        self.assertIn("(checked as 1012, 1012C)", lc4[0]["description"])

    def test_end_of_life_alternative_is_not_hidden_by_an_active_one(self):
        _, findings = self.run_field(
            "1012, 1012C", {"1012": {"status": "Active"}, "1012C": {"status": "Obsolete"}})
        f = next(f for f in findings if f["rule_id"] == "LC-001")
        self.assertEqual(f["mpn"], "1012, 1012C")
        self.assertIn("(checked as 1012, 1012C)", f["description"])

    def test_slash_inside_a_part_number_is_not_split(self):
        calls, _ = self.run_field("BAV99/215", {})
        self.assertEqual(calls, ["BAV99/215"])

    def test_spaced_slash_and_semicolon_split(self):
        calls, _ = self.run_field("LM358 / LM2904; TL072", {})
        self.assertEqual(calls, ["LM358", "LM2904", "TL072"])

    def test_single_mpn_gets_one_call(self):
        calls, _ = self.run_field("RC0603FR-07330RL", {})
        self.assertEqual(calls, ["RC0603FR-07330RL"])

    def test_generic_values_are_not_alternatives(self):
        self.assertEqual(lifecycle_engine._mpn_alternatives("10k, 1%"), ["10k, 1%"])
        self.assertEqual(lifecycle_engine._mpn_alternatives("LM358, 10k"), ["LM358, 10k"])
        for field in ("1206, 50V", "0603, X7R", "100, 16V", "1206, 50V, X7R",
                      "X7R, 50V", "C0G, 25V", "LM358, X7R", "NP0, 1kV",
                      "100nF,50V", "10k,1%"):
            self.assertEqual(lifecycle_engine._mpn_alternatives(field), [field], field)

    def test_dielectric_and_voltage_field_is_not_looked_up(self):
        calls, findings = self.run_field("X7R, 50V", {})
        self.assertEqual((calls, findings), ([], []))

    def test_dielectric_and_voltage_tokens_are_not_part_numbers(self):
        for s, ok in (("X7R", False), ("C0G", False), ("NP0", False), ("50V", False),
                      ("6.3V", False), ("1kV", False), ("X5R-0402", True),
                      ("NP0402", True), ("LM358", True)):
            self.assertEqual(lifecycle_engine._is_real_mpn(s), ok, s)


class PartNumberFieldTest(unittest.TestCase):
    """Which MPN fields the audit asks the distributors about."""

    def run_bom(self, *rows):
        calls = []

        def ask(mpn, *_):
            calls.append(mpn)

        def ask_pn(pn, mpn):
            calls.append((pn, mpn))
        none = lambda *a: None
        err = io.StringIO()
        with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", none), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", ask), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey_pn", ask_pn), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_element14", none), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", none), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser_pn", ask_pn), \
                mock.patch.object(sys, "stderr", err):
            out = lifecycle_engine.audit_bom({"bom": list(rows)}, delay=0)
        notes = [ln for ln in err.getvalue().splitlines() if ln.startswith("Note: not checked")]
        return out, calls, notes

    def test_value_fields_are_skipped_and_named_in_one_note(self):
        out, calls, notes = self.run_bom(
            {"mpn": "100nF 50V", "references": ["C2", "C1"]},
            {"mpn": "4k7", "references": ["R1"]},
            {"mpn": "", "references": ["R9"]})
        self.assertEqual((calls, out["findings"]), ([], []))
        self.assertEqual(out["components_without_mpn"], 3)
        self.assertEqual(notes, [
            "Note: not checked, the MPN field is not recognised as a part number: C1, C2, R1"])

    def test_no_note_when_nothing_is_left_unchecked(self):
        _, calls, notes = self.run_bom({"mpn": "LM358DR", "references": ["U1"]},
                                       {"mpn": "", "references": ["R9"]})
        self.assertEqual((calls, notes), (["LM358DR"], []))

    def test_number_without_digits_is_checked_beside_a_distributor_number(self):
        for src in ("digikey", "mouser"):
            with self.subTest(src):
                out, calls, notes = self.run_bom(
                    {"mpn": "USB-A-S-RA-TSMT", src: "2057-USB-ND", "references": ["J1"]})
                self.assertIn(("2057-USB-ND", "USB-A-S-RA-TSMT"), calls)
                self.assertEqual(out["components_without_mpn"], 0)
                self.assertEqual([f["references"] for f in out["findings"]], [["J1"]])
                self.assertEqual(notes, [])

    def test_number_without_digits_alone_or_with_only_a_maker_is_named(self):
        out, calls, notes = self.run_bom(
            {"mpn": "USB-A-S-RA-TSMT", "references": ["J2"]},
            {"mpn": "TBD", "manufacturer": "Acme", "digikey": " ", "references": ["J3"]})
        self.assertEqual((calls, out["findings"]), ([], []))
        self.assertEqual(out["components_without_mpn"], 2)
        self.assertEqual(notes, [
            "Note: not checked, the MPN field is not recognised as a part number: J2, J3"])

    def test_a_value_word_or_code_beside_a_distributor_number_stays_skipped(self):
        for mpn in ("DNP", "NC", "N/A", "C0G", "COG", "NPO", "100nF 50V", "1234"):
            with self.subTest(mpn):
                _, calls, notes = self.run_bom(
                    {"mpn": mpn, "digikey": "2057-USB-ND", "references": ["J1"]})
                self.assertEqual((calls, len(notes)), ([], 1))


class DescriptionTest(unittest.TestCase):
    def rows(self, mpn, replies, temp_range=None):
        fns = {n: (lambda m, r=replies.get(n): dict(r) if r is not None else None)
               for n in NAMES}
        with mock.patch.object(lifecycle_engine, "query_lifecycle_lcsc", fns["lcsc"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_digikey", fns["digikey"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_element14", fns["element14"]), \
                mock.patch.object(lifecycle_engine, "query_lifecycle_mouser", fns["mouser"]), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            out = lifecycle_engine.audit_bom(
                {"bom": [{"mpn": mpn, "references": ["U1"]}]}, delay=0, temp_range=temp_range)
        return {f["rule_id"]: f for f in out["findings"]}

    def test_active_row_names_the_distributors_that_say_so(self):
        f = self.rows("LM358DR", {"mouser": {"status": "Active"}, "digikey": {"status": "Active"},
                                  "element14": {"status": None}})["LC-ACT"]
        self.assertEqual(f["description"], "LM358DR is active per digikey, mouser.")

    def test_active_row_of_a_field_with_alternatives(self):
        f = self.rows("1012, 1012C", {"digikey": {"status": "Active"}})["LC-ACT"]
        self.assertEqual(f["description"],
                         "1012, 1012C is active per digikey. (checked as 1012, 1012C)")

    def test_temperature_row_has_a_description_and_keeps_its_alert(self):
        f = self.rows("LM358DR", {"digikey": {"status": "Active", "temp_min_c": 0,
                                              "temp_max_c": 70}}, (-40, 85))["LT-001"]
        self.assertEqual(f["description"], "LM358DR is rated 0 to 70°C (commercial); "
                                           "the design needs -40 to 85°C.")
        self.assertEqual(f["alert"], "Commercial (0 to 70°C) component in industrial "
                                     "(-40 to 85°C) design")


if __name__ == "__main__":
    unittest.main()
