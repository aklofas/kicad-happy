"""A part whose reference starts with an unusual letter, an A or VC prefix or a block prefix takes
its type from its symbol or from its own designator: MT.C1 on Device:C is a capacitor, A_R52 on
Device:R a resistor, RS.U1 an IC. Where nothing names the part, the reference decides as before."""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.classify import classify_component  # noqa: E402


class ReferenceLetterFallback(unittest.TestCase):
    def check(self, *rows):
        for ref, lib, val, want in rows:
            with self.subTest(ref=ref, lib=lib, value=val):
                self.assertEqual(classify_component(ref, lib, val), want)

    def test_symbol_types_a_part_on_an_unmapped_letter(self):
        self.check(("MT.C1", "Device:C", "100n", "capacitor"), ("bC3", "Device:C", "", "capacitor"),
                   ("E_RTS_R1", "Device:R", "10k", "resistor"), ("1K1", "R", "R", "resistor"),
                   ("N1", "Device:Q_NMOS_GSD", "", "transistor"), ("Z1", "Device:D_Zener", "5V1", "diode"),
                   ("E1", "Device:LED", "RED", "led"), ("E2", "Device:L", "10uH", "inductor"))

    def test_varistor_value_on_an_unmapped_letter(self):
        self.check(("Z1", "Device:R", "S14K275", "varistor"))

    def test_unmapped_letter_on_an_unnamed_symbol_stays_other(self):
        self.check(("E1", "MyLib:ELECTRODE", "", "other"), ("N1", "MyLib:NOZZLE", "", "other"))

    def test_cable_and_breaker_symbols_stay_other(self):
        self.check(("W1", "cables:C_3x1.5mm2", "", "other"), ("E1", "panel:Q_1A", "", "other"),
                   ("E2", "panel:D_16A", "", "other"), ("E3", "panel:Q_25A_2F2O", "", "other"),
                   ("W2", "cables:C_3G1.5mm2", "", "other"), ("E4", "panel:Q_3P_16A", "", "other"),
                   ("E5", "panel:Q_Breaker", "", "other"))

    def test_symbol_name_that_only_starts_with_a_part_word_names_no_part(self):
        names = ("LED_Driver", "LED_DRIVER_LINEAR_BCR421U", "LED1642GWTTR", "LED1642", "LED2000DR", "LED_Matrix",
                 "led_matrix_8x8_32mm", "LED_Cube_5mm_4x4x4", "LED_Strip", "LED_Bar", "MOSFET_Driver",
                 "NMOS_Driver", "MOSFET_Module", "D_AMP", "D_Flipflop", "D_Sub_9", "R_Pi", "C_Cable")
        for name in names:
            self.check(("A1", "MyLib:" + name, "", "ic"), ("RS.U1", "MyLib:" + name, "", "ic"))
            if not name.startswith("MOSFET"):  # that word types an unmapped letter by itself
                self.check(("M1", "MyLib:" + name, "", "other"))

    def test_kicad_variants_of_a_part_symbol_name_the_part(self):
        for name, want in (("C_Polarized_Small_US", "capacitor"), ("CP", "capacitor"), ("C_0603", "capacitor"),
                           ("C_Feedthrough", "capacitor"), ("R_Network08_US", "resistor"),
                           ("R_Potentiometer (Alpha_9mm)", "resistor"), ("R_Pack04_SIP_Split", "resistor"),
                           ("L_Coupled_1243", "inductor"), ("D_Bridge_+-AA", "diode"),
                           ("D_Schottky_Dual_CommonCathode_AKA_Parallel", "diode"),
                           ("D_Dual_Series_AKC", "diode"), ("LED0805_NOOUTLINE", "led"),
                           ("LED3MM", "led"), ("LED_0805_GREEN", "led"), ("LED_SK6803MINI_E", "led"),
                           ("LED_RGBA", "led"), ("Q_Dual_NMOS_S1G1D2S2G2D1", "transistor"),
                           ("NMOS_OR1", "transistor"), ("BJT_NPN_GENERAL", "transistor")):
            self.check(("A1", "MyLib:" + name, "", want), ("M1", "MyLib:" + name, "", want))

    def test_empty_and_hash_references_stay_other(self):
        self.check(("", "Device:C", "100n", "other"), ("#C1", "Device:C", "100n", "other"),
                   ("#SYM.C1", "Device:C", "100n", "other"))

    def test_passive_symbol_outranks_an_a_prefix(self):
        self.check(("A_C43", "Device:C", "100nF", "capacitor"), ("A_R52", "Device:R", "3.3k", "resistor"),
                   ("A_D1", "Device:LED", "RED", "led"), ("A27", "Device:R_Network08", "4.7k x 8", "resistor"))

    def test_a_prefix_keeps_ic_elsewhere(self):
        self.check(("A1", "Transistor_Array:ULN2003A", "ULN2003A", "ic"),
                   ("A1", "MCU_Module:Arduino_Nano_v3.x", "Arduino_Nano", "ic"))

    def test_vc_on_a_logic_symbol_is_an_ic(self):
        self.check(("VC4", "74xx:74LS00", "74LS00", "ic"), ("VC21", "jt74:74LS32", "74LS32", "ic"))

    def test_vc_on_a_resistor_symbol_is_a_resistor(self):
        self.check(("VC1", "Device:R", "10k", "resistor"))

    def test_vc_variable_capacitor_stays_a_capacitor(self):
        self.check(("VC1", "Device:C_Variable", "", "capacitor"), ("VC2", "MyLib:TZC3", "5-30pF", "capacitor"),
                   ("VC3", "MyLib:TZC3P300A110R00", "TZC3P300A110R00", "capacitor"),
                   ("VC4", "MyLib:TRIM", "10pF", "capacitor"))

    def test_dotted_reference_is_read_by_its_own_designator(self):
        self.check(("RS.U1", "74xx:74HC04", "74HC04", "ic"), ("RS.U2", "Interface_UART:MAX485E", "MAX485E", "ic"),
                   ("SF.J1", "Device:R", "0", "resistor"), ("RS.JP1", "MyLib:LINK", "", "jumper"),
                   ("RS.U1A", "74xx:74HC04", "74HC04", "ic"))

    def test_dotted_reference_on_a_spelled_out_symbol_name(self):
        self.check(("D.R2", "MyLib:RESISTOR_GENERAL", "182", "resistor"),
                   ("L.R1", "MyLib:RESISTOR_GENERAL_2U_REAL-VIRTUAL", "X", "resistor"),
                   ("F.C1", "MyLib:CAPACITOR_NON-POLARIZED", "X", "capacitor"),
                   ("L.C2", "MyLib:CAPACITOR_POLARIZED", "475", "capacitor"),
                   ("OC.J4", "MyLib:JUMPER_SB_2", "OC.J4", "jumper"))

    def test_spelled_out_word_in_a_longer_name_leaves_the_own_designator(self):
        self.check(("RS.U1", "MyLib:Capacitor_Sensor", "", "ic"), ("RS.U2", "MyLib:Inductor_Driver", "", "ic"),
                   ("RS.J1", "MyLib:Header_with_Jumper", "", "connector"))

    def test_dotted_reference_whose_last_segment_is_no_designator_keeps_its_first(self):
        self.check(("DA.A107", "MyLib:WL-SMCC", "WL-SMCC", "diode"), ("DS.A", "MyLib:WL-SMCC", "WL-SMCC", "diode"),
                   ("DS.C", "MyLib:WL-SMCC", "WL-SMCC", "diode"), ("DS.A", "Switch:SW_DIP_x01", "", "switch"),
                   ("R-78E5.0", "MyLib:MODULE", "R-78E5.0", "resistor"))

    def test_dotted_one_letter_passive_segment_needs_its_symbol(self):
        self.check(("RS.C1", "MyLib:AFH34", "AFH34", "resistor"), ("RS.C1", "Device:C", "1u", "capacitor"))


if __name__ == "__main__":
    unittest.main()
