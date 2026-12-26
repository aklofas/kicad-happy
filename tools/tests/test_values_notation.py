"""Value notation as KiCad's simulator reads R/L/C values (sim_model.cpp value inference)."""
import contextlib, io, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.values import ambiguous_separator, parse_value  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


class ValueNotation(unittest.TestCase):
    def check(self, cases):
        for text, ctype, want in cases:
            got = parse_value(text, component_type=ctype)
            self.assertIsNotNone(got, msg=text)
            self.assertAlmostEqual(got / want, 1.0, places=9, msg=text)

    def test_micro_and_ohm_signs(self):
        # Both micro signs map to "u"; the ohm signs are a unit.
        self.check([("10μF", "capacitor", 1e-5), ("10 μF", "capacitor", 1e-5),
                    ("1 μH", "inductor", 1e-6), ("1μH", "inductor", 1e-6),
                    ("10µF", "capacitor", 1e-5), ("10 µF", "capacitor", 1e-5),
                    ("10kΩ", "resistor", 1e4), ("4.7kΩ", "resistor", 4700.0),
                    ("4.7kΩ", "resistor", 4700.0), ("1KΩ", "resistor", 1e3)])

    def test_meg_is_mega(self):
        self.check([("1Meg", "resistor", 1e6), ("1MEG", "resistor", 1e6), ("1 Meg", "resistor", 1e6),
                    ("2Meg", "resistor", 2e6), ("5Meg6", "resistor", 5.6e6), ("1M", "resistor", 1e6)])

    def test_unambiguous_decimal_comma_and_grouping(self):
        self.check([("4,7k", "resistor", 4700.0), ("4,7uF", "capacitor", 4.7e-6),
                    ("0,1uF", "capacitor", 1e-7), ("2,2u", "capacitor", 2.2e-6),
                    ("0,100", "resistor", 0.1), ("1,000.5", "resistor", 1000.5),
                    ("1.000,5", "resistor", 1000.5), ("1,000,000", "resistor", 1e6),
                    ("19,6 kΩ", "resistor", 19600.0), ("4,7 µH", "inductor", 4.7e-6),
                    ("78 182", "resistor", 78182.0),
                    ("1 000 000", "resistor", 1e6), ("824 500 500", "diode", 824500500.0), (".022uF", "capacitor", 2.2e-8)])

    def test_a_package_code_does_not_start_a_digit_group(self):
        # The joined groups must form one mantissa; a 4-digit package code is not its first group.
        self.check([("1 000.5", "resistor", 1000.5)])
        for text in ("0402 270 OHM 5%", "0603 470 1%", "3296 104"):
            got = parse_value(text, component_type="resistor")
            self.assertLess(got, 1e4, msg=text)

    def test_dot_with_three_digits_is_decimal(self):
        self.check([("1.000", "resistor", 1.0), ("4.700k", "resistor", 4700.0),
                    ("32.768k", "crystal", 32768.0)])
        self.assertFalse(ambiguous_separator("1.000"))
        self.assertFalse(ambiguous_separator("4.700k"))

    def test_lone_comma_with_three_digits_is_ambiguous(self):
        for text in ("1,000", "4,700k", "10,000"):
            self.assertIsNone(parse_value(text, component_type="resistor"), msg=text)
            self.assertTrue(ambiguous_separator(text), msg=text)

    def test_comma_separated_field_list_reads_the_leading_value(self):
        self.check([("0.1uF, 50V", "capacitor", 1e-7), ("100nF, X7R, 10%", "capacitor", 1e-7)])
        self.assertIsNone(parse_value("0402,100nF,50V,X7R", component_type="capacitor"))
        self.assertFalse(ambiguous_separator("0402,100nF,50V,X7R"))

    def test_trailing_e_on_a_resistor_is_ohms(self):
        self.check([("100E", "resistor", 100.0), ("4.7E", "resistor", 4.7),
                    ("33E 1%", "resistor", 33.0), ("220e", "resistor", 220.0),
                    ("39.2E_1%", "resistor", 39.2)])
        self.assertEqual(parse_value("0E", component_type="resistor"), 0.0)

    def test_e_between_digits_on_a_resistor_is_the_decimal_mark(self):
        self.check([("4E7", "resistor", 4.7), ("0E05", "resistor", 0.05), ("0E12 1W", "resistor", 0.12),
                    ("4E7", None, 4e7)])

    def test_lowercase_exponent_keeps_its_reading(self):
        self.check([("4e7", "resistor", 4e7), ("1e-3", "resistor", 0.001), ("1e6", "resistor", 1e6),
                    ("10e3", "resistor", 1e4), ("1E-12", "resistor", 1e-12), ("1E3", None, 1000.0)])
        self.assertIsNone(parse_value("4E7", component_type="capacitor"))

    def test_e_stays_unread_off_a_resistor(self):
        for text, ctype in (("49E", None), ("49E", "ic"), ("106E_16V", "capacitor"), ("120E", "ferrite_bead")):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_plain_number_fields_on_a_resistor_are_ohms(self):
        self.check([("R_100", "resistor", 100.0), ("R_68", "resistor", 68.0), ("R_4.7", "resistor", 4.7),
                    ("49.9_1%", "resistor", 49.9), ("100_0402", "resistor", 100.0),
                    ("330_0402", "resistor", 330.0), ("10_1W", "resistor", 10.0),
                    ("100_ohm_resistor", "resistor", 100.0)])
        self.assertEqual(parse_value("R_0_0402", component_type="resistor"), 0.0)

    def test_plain_number_fields_that_are_names_stay_unread(self):
        for text, ctype in (("R_0603", "resistor"), ("R_1206", "resistor"), ("R_1", "resistor"),
                            ("R_4", "resistor"), ("9_R_01X10", "resistor"), ("0_LINK", "resistor"),
                            ("R_Small", "resistor"), ("4_100K", "resistor_network"),
                            ("32768_1206_12.5pF", "crystal"), ("1_3", None),
                            ("104_Ceramic", "capacitor"), ("C_100", "capacitor")):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_unchanged_notations(self):
        self.check([("10k 1%", "resistor", 1e4), ("4K7", "resistor", 4700.0), ("0R1", "resistor", 0.1),
                    ("u1", "capacitor", 1e-7), ("4.7uF film", "capacitor", 4.7e-6),
                    ("10k fq", "resistor", 1e4)])

    def test_impedance_with_current_or_frequency_is_not_a_value(self):
        for text in ("600R/200mA", "220R/1.0A", "60R/3A5", "600\u03a9/100MHz", "120Ohm / 100Mhz",
                     "600OHM/2A/UPZ2012E-601-2R0TF/0805"):
            self.assertIsNone(parse_value(text), msg=text)

    def test_slash_notations_that_are_values_stay(self):
        self.check([("10k/1%", "resistor", 1e4), ("49.9R/1%/R0402", "resistor", 49.9),
                    ("100n/50V", "capacitor", 1e-7), ("2.2uH/4.3A", "inductor", 2.2e-6),
                    ("0R1/2W", "resistor", 0.1), ("4.7uH/0R900", "inductor", 4.7e-6),
                    ("1k/0.1A", "resistor", 1e3)])

    def test_impedance_at_a_test_frequency_is_not_a_value(self):
        for text in ("600 Ohm @ 100MHz", "330 OHM@100MHZ", "600 R @ 100 MHz", "220\u03a9 @ 100MHz"):
            self.assertIsNone(parse_value(text, component_type="inductor"), msg=text)

    def test_at_without_a_frequency_keeps_the_value(self):
        self.check([("10R @ 1%", "resistor", 10.0)])

    def test_link_below_one_ohm_with_a_current_rating_keeps_its_value(self):
        self.assertEqual(parse_value("0R/2A", component_type="resistor"), 0.0)
        self.check([("0.1R/3A", "resistor", 0.1), ("0R1/3A", "resistor", 0.1), (".05R/1A", "resistor", 0.05)])
        for text in ("1R/2A", "120R/2A"):
            self.assertIsNone(parse_value(text), msg=text)

    def test_a_comma_between_fields_is_not_a_decimal_mark(self):
        self.assertIsNone(parse_value("X7R, 50V", component_type="capacitor"))
        self.check([("100nF,50V", "capacitor", 1e-7), ("10k,1%", "resistor", 1e4),
                    ("4,7uF,50V", "capacitor", 4.7e-6), ("4.7uF 10%", "capacitor", 4.7e-6)])

    def test_comma_field_list_without_a_space_on_a_typed_passive(self):
        self.check([("10k,1%,63mW", "resistor", 1e4), ("6.8uH,5.2A,8A(Isat)", "inductor", 6.8e-6),
                    ("20p,0603", "capacitor", 2e-11), ("470nH,15mOhm", "inductor", 4.7e-7)])

    def test_comma_field_lists_that_stay_unparsed(self):
        for text, ctype in (("50V,10uF", "capacitor"), ("0603,68nF,50V,X7R", "capacitor"),
                            ("1,000", "resistor"), ("40V,10A", "diode"), ("100nF,50V", None)):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_uppercase_prefix_on_typed_capacitor_and_inductor(self):
        self.check([("100N", "capacitor", 1e-7), ("1U", "capacitor", 1e-6), ("4U7", "capacitor", 4.7e-6),
                    ("22P", "capacitor", 22e-12), ("100NF", "capacitor", 1e-7), ("0.1U", "capacitor", 1e-7),
                    ("1P5", "capacitor", 1.5e-12), ("10UF", "capacitor", 1e-5),
                    ("2U2", "inductor", 2.2e-6), ("2.2UH 4.7A", "inductor", 2.2e-6),
                    ("3.5N", "inductor", 3.5e-9), ("4U7H", "inductor", 4.7e-6)])

    def test_part_numbers_with_N_U_P_stay_unparsed(self):
        for text, ctype in (("1N4148", None), ("1N4148", "diode"), ("1N4148", "capacitor"),
                            ("2N7002", "capacitor"), ("1N60", "diode"), ("50N06", "transistor"),
                            ("4N35", "ic"), ("7406N", "ic"), ("1U", "switch"), ("100N", None),
                            ("100N", "resistor"), ("22P", "inductor"), ("1U", "ferrite_bead")):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_uppercase_prefix_with_a_voltage_field_reads_the_capacitance(self):
        self.check([("10U/16V", "capacitor", 1e-5), ("100N 50V", "capacitor", 1e-7),
                    ("100N,50V", "capacitor", 1e-7), ("100P NP0", "capacitor", 1e-10)])

    def test_glued_voltage_is_a_rating(self):
        self.check([("1n50V", "capacitor", 1e-9), ("10u16V", "capacitor", 1e-5),
                    ("220u25V", "capacitor", 2.2e-4), ("10U16V", "capacitor", 1e-5),
                    ("100N50V", "capacitor", 1e-7), ("0.1u16v", "capacitor", 1e-7),
                    ("2.2u100v", "capacitor", 2.2e-6)])
        self.assertIsNone(parse_value("1n50V", component_type="resistor"))
        self.assertAlmostEqual(parse_value("1n50V") / 1.5e-9, 1.0)
        self.check([("4u7V", "capacitor", 4.7e-6), ("10u16", "capacitor", 1.016e-5)])

    def test_part_numbers_on_a_capacitor(self):
        for text in ("7406N", "50N06", "600R/200mA"):
            self.assertIsNone(parse_value(text, component_type="capacitor"), msg=text)
        self.check([("1000U", "capacitor", 1e-3), ("2200U", "capacitor", 2.2e-3),
                    ("1U0", "capacitor", 1e-6), ("100N", "capacitor", 1e-7)])

    def test_decimal_mantissa_with_uppercase_prefix_on_a_capacitor(self):
        self.check([("1.234N", "capacitor", 1.234e-9), ("2.205U", "capacitor", 2.205e-6),
                    ("10000U", "capacitor", 1e-2), ("4700N", "capacitor", 4.7e-6),
                    ("1050P", "capacitor", 1.05e-9)])
        for text in ("1234U", "10N05", "10U05"):
            self.assertIsNone(parse_value(text, component_type="capacitor"), msg=text)

    def test_exponent_capacitor_plausibility(self):
        self.assertIsNone(parse_value("1e3", component_type="capacitor"))
        self.check([("1e3F", "capacitor", 1000.0), ("1e-6", "capacitor", 1e-6),
                    ("10e-12", "capacitor", 1e-11), ("1F", "capacitor", 1.0),
                    ("0.47F", "capacitor", 0.47), ("1e3", "resistor", 1000.0)])

    def test_lowercase_prefixes_unchanged_on_a_capacitor(self):
        self.check([("100n", "capacitor", 1e-7), ("4u7", "capacitor", 4.7e-6), ("1M", "capacitor", 1e6),
                    ("22p", "capacitor", 22e-12)])

    def test_resistor_with_a_current_rating_keeps_its_value(self):
        self.check([("1R/2A", "resistor", 1.0), ("10R/0.5A", "resistor", 10.0)])
        for text, ctype in (("600R/100MHz", "resistor"), ("600R/2A", "ferrite_bead"),
                            ("1R/2A", "inductor"), ("1R/2A", None)):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_grouped_mantissa_with_a_prefix_or_unit(self):
        self.check([("1 000k", "resistor", 1e6), ("4 700pF", "capacitor", 4.7e-9),
                    ("1 000 000pF", "capacitor", 1e-6), ("4 700R", "resistor", 4700.0)])

    def test_grouped_digits_before_a_rating_do_not_join(self):
        self.check([("100 750mW", "resistor", 100.0), ("600 200ma", "ferrite_bead", 600.0),
                    ("47 100V", "capacitor", 47e-12)])

    def test_symbol_name_value_forms(self):
        self.check([("R5k1", "resistor", 5100.0), ("R_5k1_0402", "resistor", 5100.0),
                    ("R-5k1-0402", "resistor", 5100.0), ("R10K", "resistor", 1e4),
                    ("R_100R_0603", "resistor", 100.0), ("R_0R01_1206", "resistor", 0.01),
                    ("10k_0603", "resistor", 1e4), ("C_100n_0402", "capacitor", 1e-7),
                    ("100n_0402", "capacitor", 1e-7), ("C10nF", "capacitor", 1e-8),
                    ("C_22u_10V_0402", "capacitor", 22e-6), ("0.1uF_0603_16V", "capacitor", 1e-7),
                    ("L_10u", "inductor", 1e-5), ("6.8uH_0.6A_4018", "inductor", 6.8e-6)])

    def test_prefix_then_ohm_R(self):
        self.check([("5.1kR", "resistor", 5100.0), ("5k1R 1%", "resistor", 5100.0),
                    ("12kR 1%", "resistor", 12000.0), ("4k7R", "resistor", 4700.0),
                    ("100mR", "resistor", 0.1), ("1MR", "resistor", 1e6), ("12kR", None, 12000.0)])

    def test_symbol_name_forms_that_stay_unread(self):
        for text, ctype in (("R_0603", "resistor"), ("R_Small", "resistor"),
                            ("R2R", "resistor"), ("C0G", "capacitor"), ("R_10k_0402", "capacitor"),
                            ("C_100n", "resistor"), ("9_R_01X10", "resistor"), ("9_R_01X10", None)):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_r_then_ohms(self):
        self.check([("R470", "resistor", 470.0), ("R22", "resistor", 22.0),
                    ("R49.9", "resistor", 49.9), ("R330Ω", "resistor", 330.0),
                    ("R0.56", "resistor", 0.56)])
        # A leading zero keeps the European reading, as does an SI prefix after the letter.
        self.check([("R003", "resistor", 0.003), ("R05", "resistor", 0.05),
                    ("R010", "resistor", 0.01), ("R10K", "resistor", 1e4),
                    ("R5k1", "resistor", 5100.0), ("0R1", "resistor", 0.1)])

    def test_e_forms_on_a_typed_resistor_are_deliberate(self):
        self.check([("1E3", "resistor", 1.3), ("10E3", "resistor", 10.3),
                    ("1.5E3", "resistor", 1500.0)])

    def test_package_only_symbol_names_read_no_value(self):
        for text, ctype in (("R_0603", "resistor"), ("C_0805_2012Metric", "capacitor"),
                            ("L_1210", "inductor")):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_underscore_is_not_a_digit_separator(self):
        for text, ctype in (("4_100K", "resistor_network"),
                            ("32768_1206_12.5pF", "crystal"), ("1_3", "test_point"), ("1_3", None)):
            self.assertIsNone(parse_value(text, component_type=ctype), msg=(text, ctype))

    def test_notations_the_symbol_name_reader_leaves_alone(self):
        self.check([("10k", "resistor", 1e4), ("4k7", "resistor", 4700.0), ("600R", "ferrite_bead", 600.0),
                    ("4.7uF/16V", "capacitor", 4.7e-6), ("100nF,50V", "capacitor", 1e-7),
                    ("10k", None, 1e4), ("4R7", "resistor", 4.7)])
        self.assertEqual(parse_value("0R", component_type="resistor"), 0.0)

    def test_inductor_with_impedance_value_makes_no_lc_filter(self):
        from signal_detectors import detect_lc_filters
        comps = [{"reference": "L2", "type": "inductor", "value": "120Ohm / 100Mhz", "lib_id": "Device:L"},
                 {"reference": "C205", "type": "capacitor", "value": "4.7u", "lib_id": "Device:C"}]
        nets = {"IN": {"name": "IN", "pins": [{"component": "L2", "pin_number": "1"}]},
                "OUT": {"name": "OUT", "pins": [{"component": "L2", "pin_number": "2"},
                                                 {"component": "C205", "pin_number": "1"}]},
                "GND": {"name": "GND", "pins": [{"component": "C205", "pin_number": "2"}]}}
        with contextlib.redirect_stderr(io.StringIO()):
            ctx = build_analysis_context(comps, nets, {})
        self.assertEqual(detect_lc_filters(ctx), [])
        comps[0]["value"] = "120u"
        with contextlib.redirect_stderr(io.StringIO()):
            ctx = build_analysis_context(comps, nets, {})
        self.assertEqual(len(detect_lc_filters(ctx)), 1)


class CrystalFrequency(unittest.TestCase):
    def test_decimal_comma_and_trailing_dot(self):
        from signal_detectors import _parse_crystal_frequency
        for text, want in (("9,84375 MHz", 9.84375e6), ("32,768kHz", 32768.0), ("25.MHz", 25e6),
                           ("12,000MHz", 12e6), ("13,5600 MHz", 13.56e6), ("ABM8-25.000MHZ", 25e6),
                           ("YIC-12M20P2", 12e6), ("16MHz,20pF", 16e6), ("20pF,16MHz", 16e6)):
            got = _parse_crystal_frequency(text)
            self.assertIsNotNone(got, msg=text)
            self.assertAlmostEqual(got / want, 1.0, places=9, msg=text)
        self.assertIsNone(_parse_crystal_frequency("X7R, 50V"))
        self.assertIsNone(parse_value("20pF,16MHz"))

    def test_package_code_before_a_comma_is_not_the_integer_part(self):
        from signal_detectors import _parse_crystal_frequency
        for text, want in (("HC49,16MHz", 16e6), ("3225,16MHz", 16e6), ("HC-49S,16MHz", 16e6)):
            got = _parse_crystal_frequency(text)
            self.assertIsNotNone(got, msg=text)
            self.assertAlmostEqual(got / want, 1.0, places=9, msg=text)


class CapacitorCodes(unittest.TestCase):
    def test_code_with_tolerance_letter_is_picofarads(self):
        for text, want in [("104K", 100e-9), ("472K", 4.7e-9), ("101J", 100e-12), ("272M", 2.7e-9),
                           ("100J", 10e-12), (" 333K ", 33e-9), ("106M", 10e-6), ("107M", 100e-6)]:
            got = parse_value(text, component_type="capacitor")
            self.assertIsNotNone(got, msg=text)
            self.assertAlmostEqual(got / want, 1.0, places=9, msg=text)

    def test_other_spellings_and_types_keep_their_reading(self):
        # A lower-case k and a two-digit number are a prefix, not a tolerance letter.
        for text, ctype, want in [("104k", "capacitor", 104e3), ("47K", "capacitor", 47e3),
                                  ("104K", "resistor", 104e3), ("472K", "resistor", 472e3),
                                  ("104K", None, 104e3), ("220M", "resistor", 220e6)]:
            self.assertAlmostEqual(parse_value(text, component_type=ctype) / want, 1.0, places=9,
                                   msg=(text, ctype))


def _ctx(components):
    with contextlib.redirect_stderr(io.StringIO()):
        return build_analysis_context(components, {}, {})


class AmbiguousValueDiagnostics(unittest.TestCase):
    def test_one_record_for_an_ambiguous_resistor(self):
        ctx = _ctx([{"reference": "R1", "value": "10,000", "type": "resistor"},
                    {"reference": "R2", "value": "4,7k", "type": "resistor"}])
        recs = [d for d in ctx.diagnostics if d["exception"] == "AmbiguousValueSeparator"]
        self.assertEqual(len(recs), 1)
        self.assertIn("R1", recs[0]["message"])
        self.assertNotIn("R1", ctx.parsed_values)
        self.assertAlmostEqual(ctx.parsed_values["R2"], 4700.0)

    def test_no_record_outside_r_c_l(self):
        ctx = _ctx([{"reference": "Y1", "value": "32,768", "type": "crystal"},
                    {"reference": "D1", "value": "1,000", "type": "diode"}])
        self.assertEqual([d for d in ctx.diagnostics if d["exception"] == "AmbiguousValueSeparator"], [])

    def test_capped_at_twenty_plus_a_summary(self):
        ctx = _ctx([{"reference": f"C{i}", "value": "1,000", "type": "capacitor"} for i in range(25)])
        recs = [d for d in ctx.diagnostics if d["exception"] == "AmbiguousValueSeparator"]
        self.assertEqual(len(recs), 21)
        self.assertIn("5 more", recs[-1]["message"])


if __name__ == "__main__":
    unittest.main()
