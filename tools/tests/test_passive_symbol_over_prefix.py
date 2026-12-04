# tools/tests/test_passive_symbol_over_prefix.py
"""A passive part's symbol or value names its type where the reference prefix says otherwise.

KiCad's L_Ferrite / L_Core_Ferrite symbols are inductors with a ferrite core; only a bead
symbol, a bead word, or a ferrite symbol whose value states no inductance (600R, BLM18) is a
ferrite bead. A capacitor symbol outranks an RS / CR / RT / RN prefix, and a value with a
farad unit outranks an R first letter, but a bare R keeps its letter: EMC passes a footprint
library to the same classifier. A trimmer or potentiometer (R_Trim, a Potentiometer_*
footprint, a trimmer description) on an RV / V / VR reference is a resistor unless a varistor
word says otherwise; a trimmer capacitor or inductor symbol (C_Trim, L_Trim) is not a pot. An oscillator word in a resistor, capacitor or connector's symbol (an
Altium sheet name glued to the symbol) does not make it an oscillator; a crystal word still
makes a crystal on any reference."""
import sys, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.classify import classify_component  # noqa: E402


class FerriteCoreInductor(unittest.TestCase):
    def test_ferrite_core_symbol_with_an_inductance_is_an_inductor(self):
        for ref, lib, val in (("L1", "Device:L_Core_Ferrite", "22uH"),
                              ("RF-L1", "Device:L_Core_Ferrite", "22 uH"),
                              ("L5", "Device:L_Ferrite", "10uH"),
                              ("L9", "Device:L_Ferrite", "2u2"),
                              ("L10", "Device:L_Ferrite", "22u"),
                              ("L14", "Device:L_Ferrite_Small", "3n9"),
                              ("L15", "Device:L_Core_Ferrite", "1m5"),
                              ("L2", "Device:L_Core_Iron", "10uH")):
            self.assertEqual(classify_component(ref, lib, val), "inductor", (ref, lib, val))

    def test_real_ferrite_bead_stays_a_bead(self):
        self.assertEqual(classify_component("FB1", "Device:Ferrite_Bead", "600R@100MHz"),
                         "ferrite_bead")
        self.assertEqual(classify_component("L3", "Device:Ferrite_Bead", "600R@100MHz"),
                         "ferrite_bead")
        self.assertEqual(classify_component("L13", "Device:FerriteBead", "10uH"), "ferrite_bead")

    def test_ferrite_symbol_without_an_inductance_stays_a_bead(self):
        for ref, val in (("L7", "600R"), ("L8", "BLM18PG221SN1"), ("L11", "120"), ("L6", ""),
                         ("L12", "10uH/ferrite")):
            self.assertEqual(classify_component(ref, "Device:L_Ferrite", val), "ferrite_bead", val)
        self.assertEqual(classify_component("L4", "Device:L_Core_Ferrite", "BLM18PG221"),
                         "ferrite_bead")


class CapacitorSymbolOverPrefix(unittest.TestCase):
    def test_capacitor_symbol_outranks_a_resistor_or_diode_prefix(self):
        for ref, lib, val in (("RS.C3", "Device:C_Small", "100nF"),
                              ("RS1", "Device:C", "100nF"),
                              ("CR1", "Device:C", "100nF"),
                              ("RT1", "Device:C", "100nF"),
                              ("RN1", "Device:C", "100n")):
            self.assertEqual(classify_component(ref, lib, val), "capacitor", (ref, lib))

    def test_farad_value_outranks_an_r_first_letter(self):
        self.assertEqual(classify_component("RF-C10", "mylib:CAP_0402", "5pF"), "capacitor")
        self.assertEqual(classify_component("RF-C10", "", "5pF"), "capacitor")

    def test_bare_r_on_capacitor_footprint_stays_a_resistor(self):
        self.assertEqual(classify_component("R1", "Capacitor_SMD:C_0402", "100n"), "resistor")
        self.assertEqual(classify_component("R1", "Device:C", "100nF"), "resistor")

    def test_values_without_a_farad_unit_keep_the_prefix(self):
        self.assertEqual(classify_component("CR1", "Device:D", "1N4148"), "diode")
        self.assertEqual(classify_component("R1", "mylib:R_Shunt", "300µ"), "resistor")
        self.assertEqual(classify_component("RF-R2", "mylib:RES_0402", "1N4148"), "resistor")


class TrimmerOnVaristorReference(unittest.TestCase):
    def test_trim_symbol_on_rv_is_a_resistor(self):
        self.assertEqual(classify_component("RV1", "Device:R_Trim", "10k"), "resistor")

    def test_pot_footprint_or_description_on_vr_is_a_resistor(self):
        self.assertEqual(classify_component(
            "VR1", "x:3296Y", "3296Y-1-103LF",
            footprint="Potentiometer_THT:Potentiometer_Bourns_3296Y_Vertical",
            description="TRIM POT"), "resistor")
        self.assertEqual(classify_component(
            "V1", "x:T93YA", "T93YA104KT20", description="Through Hole Trimmer Pot"), "resistor")
        self.assertEqual(classify_component(
            "RV2", "x:3296W", "10k",
            footprint="Potentiometer_THT:Potentiometer_Bourns_3296W_Vertical"), "resistor")

    def test_rv_on_a_varistor_symbol_stays_a_varistor(self):
        self.assertEqual(classify_component("RV1", "Device:Varistor", "S14K275"), "varistor")
        self.assertEqual(classify_component("RV3", "Device:Varistor_US", "S10K275",
                                            footprint="Varistor:RV_Disc_D12mm"), "varistor")

    def test_a_varistor_word_wins_over_pot_evidence(self):
        self.assertEqual(classify_component("VR2", "x:3296W", "10k",
                                            footprint="Potentiometer_THT:x",
                                            description="Varistor"), "varistor")
        self.assertEqual(classify_component("RV4", "x:TRIM", "S10K275",
                                            footprint="Potentiometer_THT:x"), "varistor")

    def test_trimmer_capacitor_symbol_on_v_or_vr_stays_a_capacitor(self):
        for ref, lib, val in (("VR1", "Device:C_Trim", "10pF"), ("V1", "Device:C_Trim", "10pF"),
                              ("VR1", "Device:C_Trim_Small", "2-10p"),
                              ("VR2", "Device:C_Trim_Differential", "5-30p")):
            self.assertEqual(classify_component(ref, lib, val), "capacitor", (ref, lib))
        self.assertNotEqual(classify_component("RV1", "Device:C_Trim", "10pF"), "resistor")

    def test_trimmable_inductor_symbol_on_v_or_vr_stays_an_inductor(self):
        for ref in ("VR1", "V1"):
            self.assertEqual(classify_component(ref, "Device:L_Trim", "1uH"), "inductor", ref)
        self.assertNotEqual(classify_component("RV1", "Device:L_Trim", "1uH"), "resistor")

    def test_vr_without_pot_evidence_is_unchanged(self):
        self.assertEqual(classify_component("VR2", "T93YA104KT20:T93YA104KT20", "T93YA104KT20"),
                         "other")


class OscillatorWordOnPassive(unittest.TestCase):
    def test_sheet_named_resistor_capacitor_and_header_keep_their_type(self):
        self.assertEqual(classify_component("R16", "x:Local Oscillator_2_RES_0", "100",
                                            description="Resistor"), "resistor")
        self.assertEqual(classify_component("C35", "x:Local Oscillator_1_CAP_0", "100n"),
                         "capacitor")
        self.assertEqual(classify_component("P8", "x:Local Oscillator_0_Header 2X2", "Header 2X2"),
                         "connector")

    def test_oscillator_description_on_a_resistor_symbol_keeps_resistor(self):
        self.assertEqual(classify_component("R3", "Device:R_Small", "10k",
                                            description="Oscillator bias resistor"), "resistor")

    def test_real_oscillators_keep_their_type(self):
        self.assertEqual(classify_component("CR1", "x:Oscillator-100MHZ_TXC-7W", "100MHz"),
                         "oscillator")
        self.assertEqual(classify_component("D5", "x:OSC-DIP4", "16MHz",
                                            description="Clock oscillator"), "oscillator")

    def test_crystals_on_rs_refs_keep_their_type(self):
        self.assertEqual(classify_component("RS1", "x:CRYSTAL", "32.768KHz"), "crystal")
        self.assertEqual(classify_component("RS2", "x:Crystal_GND24", "32.768kHz"), "crystal")


if __name__ == "__main__":
    unittest.main()
