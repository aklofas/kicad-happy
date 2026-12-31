"""Dielectric and rated voltage of a ceramic capacitor are read from Murata, Samsung and Taiyo Yuden
part numbers; text that states them goes first, and other part numbers give nothing."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.parts import lookup_regulator_vref  # noqa: E402
from kicad_core.passives import classify_dielectric, decode_capacitor_mpn  # noqa: E402
from kicad_core.values import highest_rated_voltage  # noqa: E402
from schematic.pipeline import apply_capacitor_derating, enrich_capacitor_records  # noqa: E402

_NONE = (None, None)


class PartNumbers(unittest.TestCase):
    def _reads(self, rows):
        for mpn, expected in rows:
            with self.subTest(mpn):
                self.assertEqual(decode_capacitor_mpn(mpn), expected)

    def test_murata(self):
        self._reads((
            ("GRM155R61H104KE14D", ("X5R", 50.0)), ("GRM188R71H104KA93D", ("X7R", 50.0)),
            ("GRM21BC71E475KE11L", ("X7R", 25.0)), ("GRM155C81A105KA12D", ("X7R", 10.0)),
            ("GRM1555C1H220JA01D", ("C0G", 50.0)), ("GRM1555C1H8R2CA01D", ("C0G", 50.0)),
            ("GCM188R71C105KA64D", ("X7R", 16.0)), ("GRT155R71H104KE01J", ("X7R", 50.0)),
            ("GCJ188R72A104KA01D", ("X7R", 100.0)), ("GRJ32DC72A475KE11L", ("X7R", 100.0)),
            ("GJM1555C1HR50WB01D", ("C0G", 50.0)), ("GRM188R71H104", ("X7R", 50.0))))

    def test_murata_voltage_codes(self):
        for code, volts in (("0D", 2.0), ("0E", 2.5), ("0G", 4.0), ("0J", 6.3), ("1A", 10.0), ("1C", 16.0),
                            ("1E", 25.0), ("YA", 35.0), ("1H", 50.0), ("1J", 63.0), ("1K", 80.0), ("2A", 100.0),
                            ("2D", 200.0), ("2E", 250.0), ("BB", 350.0), ("2W", 450.0), ("2H", 500.0),
                            ("2J", 630.0), ("3A", 1000.0), ("3B", 1250.0), ("3D", 2000.0), ("3F", 3150.0)):
            self._reads(((f"GRM188R6{code}104KA01D", ("X5R", volts)),))

    def test_samsung(self):
        self._reads((
            ("CL05A106MQ5NUNC", ("X5R", 6.3)), ("CL21B104KBCNNNC", ("X7R", 50.0)),
            ("CL05C150JB5NNNC", ("C0G", 50.0)), ("CL21F104ZBCNNNC", ("Y5V", 50.0)),
            ("CL10X106MO8NRNC", ("X7R", 16.0)), ("CL32Y475MCIVPNE", ("X7R", 100.0)),
            ("CL03A104KQ3NNNC", ("X5R", 6.3)), ("CL31B226KPHNNNE", ("X7R", 10.0)),
            ("CL43B106KBJNNNE", ("X7R", 50.0)), ("CL55B106KCJNNNE", ("X7R", 100.0)),
            ("CL10C9R1BB8NNNC", ("C0G", 50.0)), ("CL02A104KQ2NNNC", ("X5R", 6.3)),
            ("CL42B102KBINNNE", ("X7R", 50.0))))

    def test_samsung_voltage_codes(self):
        for code, volts in (("S", 2.5), ("R", 4.0), ("Q", 6.3), ("P", 10.0), ("O", 16.0), ("A", 25.0),
                            ("L", 35.0), ("B", 50.0), ("C", 100.0), ("D", 200.0), ("E", 250.0), ("F", 350.0),
                            ("G", 500.0), ("H", 630.0), ("I", 1000.0), ("J", 2000.0), ("K", 3000.0)):
            self._reads(((f"CL10B104K{code}8NNNC", ("X7R", volts)),))

    def test_taiyo_yuden(self):
        self._reads((
            ("LMK107B7105KA-T", ("X7R", 10.0)), ("TMK316BBJ226ML-T", ("X5R", 25.0)),
            ("UMK105CG101JV-F", ("C0G", 50.0)), ("HMK316AC7225KL-TE", ("X7R", 100.0)),
            ("EMK105 B7104KV-F", ("X7R", 16.0))))

    def test_taiyo_yuden_voltage_codes(self):
        for code, volts in (("A", 4.0), ("J", 6.3), ("L", 10.0), ("E", 16.0), ("T", 25.0), ("G", 35.0),
                            ("U", 50.0), ("H", 100.0)):
            self._reads(((f"{code}MK107BJ105KA-T", ("X5R", volts)),))

    def test_spelling(self):
        self._reads(((" grm188r71h104ka93d ", ("X7R", 50.0)), (None, _NONE), ("", _NONE)))

    def test_an_unlisted_code_leaves_the_number_unread(self):
        self._reads(((mpn, _NONE) for mpn in (
            "GRM21BD72A225KE01L", "GRM155B11E103K", "GRM188R7EC104KA01D", "GRM188R71V104KA01D",
            "CL10E224KA84PNC", "CL32B106KMVNNWE", "CL05B104K05NNNC",
            "GMK105CC6105KV-F", "UMK105CK020CVHF", "PMK107BJ105KA-T")))

    def test_other_part_numbers(self):
        self._reads(((mpn, _NONE) for mpn in (
            "LMK04828BISQ", "LMK107", "LMK1C1104PWR", "GRM188", "GRM188R71H", "GRPB052VWVN-RC", "GRF6011",
            "CL0805FN900KPS", "CL21B104K400V", "CL21-104J-630V", "CL21B104KB", "CL22B104KB8NNNC", "CL2102C", "CL9293A12L5M", "CL2N3-G",
            "CC0402KRX5R5BB105", "CML0805Y5V104ZT50V", "C2012C0G1H104J125AA", "885012206095",
            "BLM18AG601SN1D", "LQM21PN2R2MC0D", "CIG22L2R2MNE", "RC0402FR-0710KL", "XGRM188R71H104KA93D",
            "ACL10B104KB8NNNC", "XLMK107BJ105KA-T")))


class Records(unittest.TestCase):
    def _cap(self, mpn, value="10uF", description=""):
        comp = {"reference": "C1", "value": value, "description": description, "mpn": mpn,
                "footprint": "Capacitor_SMD:C_0402_1005Metric"}
        reg = {"ref": "U1", "estimated_vout": 3.3, "output_rail": "+3V3",
               "output_capacitors": [{"ref": "C1", "value": value, "farads": 1e-5}]}
        results = {"power_regulators": [reg]}
        enrich_capacitor_records(results, SimpleNamespace(comp_lookup={"C1": comp}))
        apply_capacitor_derating(results)
        return reg["output_capacitors"][0]

    def _states(self, cap, dielectric, volts):
        self.assertEqual((cap["dielectric"], cap.get("rated_voltage_V")), (dielectric, volts))

    def test_part_number_sets_both(self):
        low, high = self._cap("CL05A106MQ5NUNC"), self._cap("CL05A106MA5NUNC")
        self._states(low, "X5R", 6.3)
        self._states(high, "X5R", 25.0)
        self.assertLess(low["derating_factor"], 0.5)
        self.assertGreater(high["derating_factor"], 0.9)

    def test_stated_voltage_goes_first(self):
        self._states(self._cap("CL05A106MQ5NUNC", value="10uF/16V"), "X5R", 16.0)
        # With a stated rating above the reader's 100 V the part number is not read at all
        self._states(self._cap("CL05A106MQ5NUNC", value="10uF/2kV"), "X7R", None)
        for value in ("10uF 250V", "10uF 50VAC", "10uF 250V 16V", "10uF X7R250V"):
            with self.subTest(value):
                self._states(self._cap("CL05A106MQ5NUNC", value=value), "X7R", None)

    def test_voltage_right_after_the_dielectric_is_a_rating(self):
        for value, volts in (("10uF X7R250V", 250.0), ("1nF X7R2kV", 2000.0), ("100pF C0G50V", 50.0),
                             ("ERJ-3EKF1001V", None), ("C1608X7R1H104K", None)):
            with self.subTest(value):
                self.assertEqual(highest_rated_voltage(value), volts)

    def test_stated_dielectric_goes_first(self):
        self._states(self._cap("CL05A106MQ5NUNC", value="10uF X7R"), "X7R", 6.3)
        self._states(self._cap("CL05B106MQ5NUNC", description="CAP CER X5R"), "X5R", 6.3)
        self.assertEqual(classify_dielectric("10uF X7R", "", "CL05A106MQ5NUNC"), "X7R")

    def test_other_part_number_changes_nothing(self):
        self._states(self._cap("CC0402KRX5R5BB105"), "X7R", None)
        self._states(self._cap(""), "X7R", None)
        self._states(self._cap(None), "X7R", None)


class ReferenceVoltage(unittest.TestCase):
    def test_tps7a73(self):
        # SBVS190F p12
        self.assertEqual(lookup_regulator_vref("TPS7A7300RGWR", ""), (0.5, "lookup"))
        self.assertEqual(lookup_regulator_vref("", "Lib:TPS7A7300"), (0.5, "lookup"))

    def test_tps63802(self):
        # SLVSEU9D p6
        self.assertEqual(lookup_regulator_vref("TPS63802DLAR", ""), (0.5, "lookup"))
        self.assertEqual(lookup_regulator_vref("", "Lib:TPS63802"), (0.5, "lookup"))
        for part in ("TPS63800", "TPS63801", "TPS63805YFFR", "TPS63806YFFR", "TPS63810YFFR", "TPS63811YFFR"):
            with self.subTest(part):
                self.assertEqual(lookup_regulator_vref(part, ""), (None, ""))


if __name__ == "__main__":
    unittest.main()
