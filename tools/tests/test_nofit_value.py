"""A part whose Value marks it not fitted is left out like a DNP part: a do-not-fit word anywhere
in the Value, a leading DO NOT / NOT / NO phrase, or a two-letter mark (NC, NA, NF, NI, NM, NP) as
the first word. An underscore joins a word, so library and part names stay fitted. NC on a jumper,
switch or relay, or listed with COM / NO contacts, is a normally closed contact; NP on a
transistor names an NPN / PNP model. The reader's `dnp` field still follows the attribute."""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from detector_helpers import is_fitted  # noqa: E402
from schematic import legacy_reader  # noqa: E402


def _part(value, ctype="resistor"):
    return {"reference": "X1", "type": ctype, "value": value, "dnp": False, "on_board": True}


class NofitValueTest(unittest.TestCase):
    def _assert_fitted(self, values, fitted, ctype="resistor"):
        for value in values:
            with self.subTest(value=value, ctype=ctype):
                self.assertIs(is_fitted(_part(value, ctype)), fitted)

    def test_do_not_fit_words_anywhere(self):
        self._assert_fitted(("DNP", "0R DNP", "120,DNF", "220pF (DNI)", "DNP-MCP1700-18", "24LC00/DNP",
                             "NOLOAD", "NOSTUFF", "Not used", "DO NOT POPULATE"), False)

    def test_two_letter_mark_as_first_word(self):
        self._assert_fitted(("NC", "NA(10k/R0402)", "N~{C}10pF", "NI/0.3pF", "NC/RT9013-33"), False)

    def test_part_numbers_and_values_stay_fitted(self):
        self._assert_fitted(("NC7SZ125", "NCP1117-3.3", "10uF NP", "NP0 10pF", "100 nF", "Jumper_NC_Small",
                             "DNP_10k", "NA_SW_PUSH", ""), True)

    def test_normally_closed_contact_and_transistor_model_stay_fitted(self):
        for ctype in ("jumper", "switch", "relay"):
            self._assert_fitted(("NC",), True, ctype)
        self._assert_fitted(("NP",), True, "transistor")
        self._assert_fitted(("NC",), False, "resistor")

    def test_relay_contact_labels_on_a_connector_stay_fitted(self):
        # a screw terminal wired to a relay's contacts, labelled with their names
        self._assert_fitted(("NC | COM | NO", "NC/COM", "NC NO"), True, "connector")
        self._assert_fitted(("NC",), False, "resistor")


HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"


class LegacyReaderTest(unittest.TestCase):
    def test_legacy_part_valued_na_reads_unfitted(self):
        body = ('$Comp\nL Device:R R1\nU 1 1 5F000001\nP 1000 1000\n'
                'F 0 "R1" H 0 0 50  0000 C CNN\nF 1 "NA(10k)" H 0 0 50  0000 C CNN\n$EndComp\n')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(HEAD + body + "$EndSCHEMATC\n")
            (comp,) = legacy_reader._parse_legacy_single_sheet(path)[0]
        self.assertFalse(comp["dnp"])
        self.assertIs(is_fitted(comp), False)


if __name__ == "__main__":
    unittest.main()
