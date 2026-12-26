"""Amplifiers that are not op-amp stages, and the inputs of op-amp symbols with unusual pin names."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import signal_detectors as sd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

TYPES = {"R": "resistor", "C": "capacitor", "U": "ic"}


def _ctx(values, nets):
    """A context from {net: [(ref, pin number, pin name, pin type)]}; R and C pins need no name."""
    comps = []
    for ref in sorted({p[0] for pins in nets.values() for p in pins}):
        value = values.get(ref, "10k")
        fields = value if isinstance(value, dict) else {"value": value}
        comps.append({"reference": ref, "type": TYPES[ref[0]], "lib_id": "", "footprint": "",
                      "pins": [{"number": p[1], "name": p[2]} for pins in nets.values() for p in pins
                               if p[0] == ref and len(p) > 2], **fields})
    full = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=p[0], pin_number=p[1], pin_name=p[2] if len(p) > 2 else "",
                              pin_type=p[3] if len(p) > 3 else "passive") for p in pins]}
            for n, pins in nets.items()}
    return build_analysis_context(comps, full, {}, known_power_rails={"+5V", "GND"})


def _amp(value, **fields):
    return {"value": value, "lib_id": "Amplifier_Operational:" + value, **fields}


def _stage(amp=None, minus=("2", "-"), plus=("3", "+"), out=("6", "OUT"), values=None, pin1=None, **nets):
    """U1 inverting: R1 from OUT to the inverting input N, R2 from N to the signal S, P on the other input;
    *pin1* names an input-typed pin 1, met before the others."""
    full = {**({"Z": [("U1", "1", pin1, "input")]} if pin1 else {}), "OUT": [("U1", *out, "output"), ("R1", "1")],
            "N": [("U1", *minus, "input"), ("R1", "2"), ("R2", "1")],
            "P": [("U1", *plus, "input")], "S": [("R2", "2")]}
    for net, pins in nets.items():
        full.setdefault(net, []).extend(pins)
    ctx = _ctx({"U1": amp or _amp("TL071"), **(values or {})}, full)
    return ctx, sd.detect_opamp_circuits(ctx)


class NotAnOpAmp(unittest.TestCase):
    def test_transconductance_amplifiers(self):
        for value in ("LM13700", "LM13700M/NOPB", "LM13600N", "NJM13700", "AS13704", "CA3080", "CA3080A", "CA3280",
                      "CA3094", "NE5517", "AU5517", "OPA860", "OPA861"):
            with self.subTest(value=value):
                self.assertEqual(_stage(_amp(value))[1], [])

    def test_transconductance_amplifier_named_by_mpn_or_symbol(self):
        for amp in (_amp("OTA", mpn="LM13700MX"), {"value": "U_VCA", "lib_id": "Amplifier_Operational:LM13700"}):
            with self.subTest(amp=amp):
                self.assertEqual(_stage(amp)[1], [])

    def test_op_amps_with_a_similar_number_stay(self):
        for value in ("OPA8601", "CA3140", "CA3130", "OPA862", "TL071", "LM137001"):
            with self.subTest(value=value):
                self.assertEqual([s["gain"] for s in _stage(_amp(value))[1]], [-1.0])

    def test_output_common_mode_pin(self):
        for name in ("VOCM", "Vocm", "V_{OCM}", "VOCM1"):
            with self.subTest(name=name):
                self.assertEqual(_stage(_amp("THS4521"), V=[("U1", "9", name, "input")])[1], [])

    def test_output_of_each_polarity(self):
        for plus, minus in (("OUT+", "OUT-"), ("+OUT", "-OUT"), ("VOUT+", "VOUT-"), ("out+", "out-")):
            with self.subTest(plus=plus):
                self.assertEqual(_stage(_amp("OPA1632"), out=("5", plus), Q=[("U1", "4", minus, "output")])[1], [])

    def test_a_single_ended_part_of_the_same_family_stays(self):
        self.assertEqual([s["gain"] for s in _stage(_amp("THS4031"))[1]], [-1.0])

    def test_two_channels_are_not_two_polarities(self):
        for first, second in (("OUT1", "OUT2"), ("OUTA", "OUTB"), ("OUT-A", "OUT-B"), ("OUT", "OUT")):
            with self.subTest(first=first):
                _, stages = _stage(_amp("TL072"), out=("1", first), Q=[("U1", "7", second, "output")])
                self.assertEqual(len(stages), 1)

    def test_another_part_with_the_same_reference_does_not_count(self):
        # unannotated symbols share "U?"
        ctx, _ = _stage()
        ctx.components.append({"reference": "U1", "type": "ic", "value": "THS4521", "lib_id": "Lib:THS4521",
                               "footprint": "", "unit": 2, "pins": [{"number": "2", "name": "VOCM"}]})
        self.assertEqual([s["lib_id"] for s in sd.detect_opamp_circuits(ctx)], ["Amplifier_Operational:TL071"])


class DifferentialAmpResistors(unittest.TestCase):
    CAP = dict(OUT=[("C1", "1")], N=[("C1", "2")])

    def _filters(self, **kw):
        ctx, stages = _stage(values={"C1": "1n"}, **kw)
        return [(f["resistor"]["ref"], f["capacitor"]["ref"]) for f in sd.detect_rc_filters(ctx, [], [], stages)]

    def test_loop_resistors_form_no_rc_filter(self):
        for minus, vocm in (("IN-", "VOCM"), ("-", "V_{OCM}"), ("INN", "VOCM"), ("-IN1", "VOCM1")):
            with self.subTest(minus=minus):
                self.assertEqual(self._filters(amp=_amp("THS4521"), minus=("1", minus), V=[("U1", "2", vocm, "input")],
                                               **self.CAP), [])

    def test_part_known_by_its_output_pair(self):
        # LMH6552: the common-mode pin is VCM; a part may also leave it unnamed
        for name in ("VCM", "3"):
            with self.subTest(name=name):
                self.assertEqual(self._filters(amp=_amp("LMH6552"), out=("4", "+OUT"), minus=("1", "-IN"),
                                               plus=("8", "+IN"), Q=[("U1", "5", "-OUT", "output")],
                                               V=[("U1", "2", name, "input")], **self.CAP), [])

    def test_input_filter_of_a_class_d_amplifier_stays(self):
        # PAM8302: its loop is inside, and R3 / C1 filter the input
        ctx = _ctx({"U1": _amp("PAM8302AAS"), "C1": "1n"},
                   {"A": [("U1", "3", "IN+", "input"), ("R3", "1"), ("C1", "1")], "S": [("R3", "2")], "GND": [("C1", "2")],
                    "B": [("U1", "4", "IN-", "input")], "X": [("U1", "5", "OUT+", "output")],
                    "Y": [("U1", "8", "OUT-", "output")]})
        self.assertEqual(sd.detect_opamp_circuits(ctx), [])
        self.assertEqual([f["resistor"]["ref"] for f in sd.detect_rc_filters(ctx, [], [], [])], ["R3"])

    def test_a_filter_elsewhere_stays(self):
        self.assertEqual(self._filters(amp=_amp("THS4521"), V=[("U1", "9", "VOCM", "input"), ("R3", "1"), ("C1", "1")],
                                       X=[("R3", "2")], GND=[("C1", "2")]), [("R3", "C1")])

    def test_input_filter_of_an_amplifier_with_its_own_gain_resistors_stays(self):
        # RG pins: the loop is inside the part
        found = self._filters(amp=_amp("AD8351"), V=[("U1", "9", "VOCM", "input")],
                              G=[("U1", "4", "RG1", "input")], N=[("C1", "1")], GND=[("C1", "2")])
        self.assertIn(("R2", "C1"), found)


class InputPins(unittest.TestCase):
    def _read(self, **kw):
        _, (stage,) = _stage(**kw)
        return stage["configuration"], stage["inverting_input_net"], stage["non_inverting_input_net"]

    READ = ("inverting", "N", "P")

    def test_sign_or_polarity_in_the_name(self):
        for minus, plus in (("VIN-", "VIN+"), ("1IN-", "1IN+"), ("IN1(-)", "IN1(+)"), ("1-", "1+"),
                            ("VINN", "VINP"), ("INPN", "INPP"), ("INN", "INP")):
            for numbers in (("2", "3"), ("3", "2"), ("4", "5")):
                with self.subTest(minus=minus, numbers=numbers):
                    self.assertEqual(self._read(minus=(numbers[0], minus), plus=(numbers[1], plus)), self.READ)

    def test_one_known_input_leaves_the_other(self):
        self.assertEqual(self._read(minus=("8", "-"), plus=("9", "")), self.READ)
        self.assertEqual(self._read(minus=("8", ""), plus=("9", "+")), self.READ)

    def test_standard_pinout_tells_unnamed_inputs_apart(self):
        for out, plus, minus in (("6", "3", "2"), ("1", "3", "2"), ("7", "5", "6"), ("8", "10", "9"), ("14", "12", "13"),
                                 ("1", "3", "4"), ("4", "1", "3")):
            with self.subTest(out=out, plus=plus):
                self.assertEqual(self._read(out=(out, "OUT"), plus=(plus, ""), minus=(minus, "")), self.READ)

    def test_unnamed_follower_is_a_buffer(self):
        ctx = _ctx({"U1": _amp("MCP6002")}, {"OUT": [("U1", "2", "", "input"), ("U1", "1", "", "output")],
                                            "P": [("U1", "3", "", "input")]})
        self.assertEqual([s["configuration"] for s in sd.detect_opamp_circuits(ctx)], ["buffer"])

    def test_unnamed_inputs_in_no_known_pinout_are_unknown(self):
        _, (stage,) = _stage(out=("4", ""), plus=("1", ""), minus=("5", ""))
        self.assertEqual(stage["configuration"], "unknown")
        self.assertNotIn("gain", stage)
        self.assertEqual((stage["inverting_input_net"], stage["non_inverting_input_net"]), (None, None))
        self.assertNotIn("feedback_resistor", stage)

    def test_control_pins_are_no_inputs(self):
        for name in ("OFFSET", "OFFSET_TRIM_1", "NULL", "BAL", "COMP", "STROBE", "~{SHDN}", "EN", "~{DISABLE1}"):
            for minus, plus in (("INV_INPUT", "+"), ("-", "NON_INV_IN"), ("", "")):
                with self.subTest(name=name, minus=minus):
                    self.assertEqual(self._read(minus=("2", minus), plus=("3", plus), pin1=name), self.READ)

    def test_more_than_one_pin_beside_a_known_input(self):
        # the pinout decides where it holds the known pin
        self.assertEqual(self._read(minus=("2", "INV_INPUT"), plus=("3", "+"), pin1="AUX"), self.READ)
        _, (stage,) = _stage(minus=("8", "A"), plus=("9", "+"), pin1="AUX")
        self.assertEqual((stage["configuration"], stage["inverting_input_net"]), ("unknown", None))

    def test_signed_comp_is_an_input(self):
        for minus, plus in (("COMP-", "COMP+"), ("-COMP", "+COMP")):
            for numbers in (("2", "3"), ("3", "2"), ("8", "9")):
                with self.subTest(minus=minus, numbers=numbers):
                    self.assertEqual(self._read(minus=(numbers[0], minus), plus=(numbers[1], plus)), self.READ)

    def test_other_signed_control_pins_are_no_inputs(self):
        for name in ("NULL-", "OFFSET-", "BAL-", "VOS-", "TRIM-", "SHDN-", "EN-", "STB-", "-PD"):
            with self.subTest(name=name):
                self.assertEqual(self._read(minus=("2", ""), plus=("3", ""), pin1=name), self.READ)

    UNTOLD_PLUS = dict(minus=("8", "-"), plus=("9", "A"), pin1="AUX")

    def _untold(self, **kw):
        _, (stage,) = _stage(**self.UNTOLD_PLUS, **kw)
        self.assertEqual((stage["inverting_input_net"], stage["non_inverting_input_net"]), ("N", None))
        return stage["configuration"], stage.get("gain")

    def test_untold_plus_input_leaves_an_inverting_stage(self):
        self.assertEqual(self._untold(), ("inverting", -1.0))
        self.assertEqual(self._untold(P=[("R3", "1")], GND=[("R3", "2")]), ("inverting", -1.0))

    def test_untold_plus_input_of_a_possible_difference_amplifier(self):
        self.assertEqual(self._untold(P=[("R3", "1"), ("R4", "1")], S2=[("R3", "2")], GND=[("R4", "2")]), ("unknown", None))

    def _untold_loop(self, **nets):
        ctx = _ctx({"U1": _amp("X")}, {"Z": [("U1", "1", "AUX", "input")], "P": [("U1", "9", "A", "input")],
                                       "N": [("U1", "8", "-", "input"), *nets.pop("N", [])],
                                       "OUT": [("U1", "6", "OUT", "output"), *nets.pop("OUT", [])], **nets})
        (stage,) = sd.detect_opamp_circuits(ctx)
        self.assertIsNone(stage["non_inverting_input_net"])
        return stage["configuration"], stage.get("gain")

    def test_untold_plus_input_of_other_stages(self):
        # a ground leg makes a non-inverting stage or not by what feeds the +IN
        self.assertEqual(self._untold_loop(OUT=[("R1", "1")], N=[("R1", "2"), ("R2", "1")], GND=[("R2", "2")]), ("unknown", None))
        self.assertEqual(self._untold_loop(N=[("R2", "1")], S=[("R2", "2")]), ("unknown", None))
        self.assertEqual(self._untold_loop(OUT=[("R1", "1")], N=[("R1", "2")]), ("transimpedance_or_buffer", None))

    def test_untold_plus_input_leaves_a_follower(self):
        ctx = _ctx({"U1": _amp("X")}, {"Z": [("U1", "1", "AUX", "input")], "P": [("U1", "9", "A", "input"), ("R1", "1")],
                                      "S": [("R1", "2")], "OUT": [("U1", "8", "-", "input"), ("U1", "6", "OUT", "output")]})
        (stage,) = sd.detect_opamp_circuits(ctx)
        self.assertEqual((stage["configuration"], stage["gain"], stage["non_inverting_input_net"]), ("buffer", 1.0, None))

    def test_one_input_pin_is_no_stage(self):
        for name in ("", "+", "FB"):
            with self.subTest(name=name):
                ctx = _ctx({"U1": _amp("X")}, {"P": [("U1", "4", name, "input")], "OUT": [("U1", "2", "OUT", "output")]})
                self.assertEqual(sd.detect_opamp_circuits(ctx), [])

    def test_inputs_without_an_output_are_no_stage(self):
        # the supply and enable unit of a multi-unit part
        ctx = _ctx({"U1": _amp("X")}, {"P": [("U1", "4", "SGND", "input")], "E": [("U1", "5", "EN", "input")]})
        self.assertEqual(sd.detect_opamp_circuits(ctx), [])

    def test_unread_pin_on_the_output_is_a_follower(self):
        ctx = _ctx({"U1": _amp("X")}, {"P": [("U1", "4", "", "input")],
                                      "OUT": [("U1", "5", "", "input"), ("U1", "2", "", "output")]})
        self.assertEqual([(s["configuration"], s["non_inverting_input_net"]) for s in sd.detect_opamp_circuits(ctx)],
                         [("buffer", "P")])

    def test_hyphen_inside_a_name_is_no_sign(self):
        self.assertEqual(self._read(minus=("2", "INV"), plus=("3", "NON-INV_INPUT")), self.READ)


if __name__ == "__main__":
    unittest.main()
