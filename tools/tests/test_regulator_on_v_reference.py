# tools/tests/test_regulator_on_v_reference.py
"""A regulator on a V or VR reference, or from a KiCad 5 rescue copy of a regulator symbol, is an ic.

V and VR references read as varistors or SPICE sources; the symbol library, footprint,
description or a part number the regulator tables know says it is a regulator. A voltage source
or a valve on a V reference stays what it was."""
import sys, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.classify import classify_component  # noqa: E402


class RegulatorOnVReference(unittest.TestCase):
    def test_rescue_copy_of_a_switching_regulator_symbol_is_an_ic(self):
        self.assertEqual(classify_component(
            "VR1", "Horticulture-rescue:TPS560430X3FDBV-Regulator_Switching", "TPS560430"), "ic")

    def test_regulator_part_number_on_a_vr_reference_is_an_ic(self):
        self.assertEqual(classify_component("VR1", "mylib:TPS560430", "TPS560430"), "ic")

    def test_regulator_footprint_on_a_vr_reference_is_an_ic(self):
        self.assertEqual(classify_component(
            "VR1", "LM3940IMP-3.3_NOPB:LM3940IMP-3.3_NOPB", "LM3940IMP-3.3_NOPB",
            footprint="x:VREG_LM3940"), "ic")

    def test_ldo_word_in_the_description_is_an_ic(self):
        self.assertEqual(classify_component(
            "VR2", "mylib:X1", "X1", description="3.3V LDO voltage regulator"), "ic")

    def test_rescue_regulator_on_an_unmapped_reference_is_an_ic(self):
        self.assertEqual(classify_component(
            "Z1", "proj-rescue:LM2596S-5-Regulator_Switching", "LM2596S-5"), "ic")

    def test_regulator_order_code_on_a_v_reference_is_an_ic(self):
        for ref, lib, val in (("VR802", "custom:MC78M08CDTRKG", ""), ("VR301", "custom:ME6211A33M3G-N", ""),
                              ("VR1", "78L05", "78L05"), ("V1", "4ms-vreg:KA78L05", "KA78L05")):
            with self.subTest(ref=ref):
                self.assertEqual(classify_component(ref, lib, val), "ic")

    def test_regulator_symbols_on_reg_ps_and_v_references(self):
        for ref, lib, val in (("REG1", "Regulator_Switching:LM2596S-5", "LM2596S-5"),
                              ("PS1", "Regulator_Linear:AMS1117-3.3", "AMS1117-3.3"),
                              ("V1", "Regulator_Linear:AMS1117-3.3", "AMS1117-3.3")):
            with self.subTest(ref=ref):
                self.assertEqual(classify_component(ref, lib, val), "ic")

    def test_voltage_sources_valves_and_varistors_keep_their_type(self):
        self.assertEqual(classify_component("V1", "Simulation_SPICE:VDC", "5"), "other")
        self.assertEqual(classify_component("V2", "pspice:VDC", "-15V"), "other")
        self.assertEqual(classify_component("V3", "Valve:ECC83", "ECC83"), "other")
        self.assertEqual(classify_component("VR5", "Device:Varistor", "14D561K"), "varistor")

    def test_diode_and_varistor_symbols_keep_their_type_whatever_the_description_says(self):
        self.assertEqual(classify_component(
            "V2", "Device:D_Zener", "BZX84C5V1", description="Zener diode, voltage regulator"), "diode")
        self.assertEqual(classify_component("MOV1", "Device:Varistor", "MP1584"), "varistor")

    def test_transistor_varistor_source_and_diode_keep_their_type_beside_a_regulator_word(self):
        for ref, lib, val, desc, want in (
                ("VT1", "Device:Q_NPN_BEC", "BD139", "Series pass transistor of the 5V regulator", "transistor"),
                ("V1", "Device:Q_NPN_BEC", "BD139", "regulator pass transistor", "transistor"),
                ("RV1", "x:RV_DISC", "14D561K", "Varistor, regulator input surge protection", "varistor"),
                ("RV2", "x:SIOV", "S14K275", "Metal oxide varistor ahead of the LDO", "varistor"),
                ("V3", "Simulation_SPICE:VDC", "5", "regulator input source", "other"),
                ("VD2", "x:ZENER", "BZX55C5V1", "Zener voltage regulator", "diode"),
                ("VD8", "x:KD522", "KD522", "Diode for LDO reverse protection", "diode"),
                ("VR3", "x:TVS", "SMAJ15A", "TVS diode protecting the regulator", "other")):
            with self.subTest(ref=ref, value=val):
                self.assertEqual(classify_component(ref, lib, val, description=desc), want)

    def test_regulator_part_on_a_vd_or_vt_reference_stays_an_ic(self):
        for ref, lib, val, fp in (("VT2", "x:LM317T", "LM317T", ""), ("VD4", "x:AMS1117", "AMS1117-3.3", ""),
                                  ("VT8", "x:REG", "X", "myfp:REGULATOR_TO220")):
            with self.subTest(ref=ref, value=val):
                self.assertEqual(classify_component(ref, lib, val, footprint=fp), "ic")


if __name__ == "__main__":
    unittest.main()
