"""The feedback path of an op-amp stage, amplifiers that are not op-amp stages, and the inputs of op-amp
symbols with unusual pin names."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import signal_detectors as sd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

TYPES = {"R": "resistor", "C": "capacitor", "U": "ic", "J": "connector", "N": "resistor_network", "D": "diode",
         "S": "switch", "T": "test_point", "X": "other"}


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

    def test_dual_op_amp_known_by_its_part_number_alone(self):
        for amp in ({"value": "AZ4558C", "lib_id": "Parts:U"}, {"value": "U_VCA", "lib_id": "Parts:AZ4558C"}):
            with self.subTest(amp=amp):
                self.assertEqual([s["gain"] for s in _stage(amp)[1]], [-1.0])
        self.assertEqual(_stage({"value": "AZ1117", "lib_id": "Parts:AZ1117"})[1], [])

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


def _loop(values=None, **nets):
    """The one stage of U1 with only R2 (10k, inverting input N to the signal S) and what *nets* adds."""
    full = {"OUT": [("U1", "6", "OUT", "output")], "N": [("U1", "2", "-", "input"), ("R2", "1")],
            "P": [("U1", "3", "+", "input")], "S": [("R2", "2")]}
    for net, pins in nets.items():
        full.setdefault(net, []).extend(pins)
    ctx = _ctx({"U1": _amp("TL071"), **(values or {})}, full)
    (stage,) = sd.detect_opamp_circuits(ctx)
    return ctx, stage


class FeedbackPath(unittest.TestCase):
    def _read(self, values=None, **nets):
        stage = _loop(values, **nets)[1]
        return stage["configuration"], stage.get("gain")

    def test_part_without_a_readable_value_closes_the_loop(self):
        for ref, value in (("R1", "R"), ("R1", "LDR"), ("N1", "20k"), ("C1", "C"), ("C1", "1n")):
            with self.subTest(ref=ref, value=value):
                config = "integrator" if value == "1n" else "unknown"
                self.assertEqual(self._read({ref: value}, OUT=[(ref, "1")], N=[(ref, "2")]), (config, None))

    def test_unread_member_of_a_parallel_group(self):
        self.assertEqual(self._read({"R1": "51k", "R3": "R"}, OUT=[("R1", "1"), ("R3", "1")],
                                    N=[("R1", "2"), ("R3", "2")]), ("unknown", None))

    def test_capacitor_alone_without_an_input_resistor(self):
        ctx = _ctx({"U1": _amp("TL071"), "C1": "1n"}, {
            "OUT": [("U1", "6", "OUT", "output"), ("C1", "1")], "N": [("U1", "2", "-", "input"), ("C1", "2")],
            "P": [("U1", "3", "+", "input")]})
        self.assertEqual([s["configuration"] for s in sd.detect_opamp_circuits(ctx)], ["unknown"])

    def test_no_loop_stays_open(self):
        self.assertEqual(self._read(), ("comparator_or_open_loop", None))
        self.assertEqual(self._read({"R1": "R"}, OUT=[("R1", "1")], P=[("R1", "2")]), ("comparator_or_open_loop", None))

    def test_two_resistors_in_series_add_up(self):
        self.assertEqual(self._read({"R1": "200k", "R3": "100k"}, OUT=[("R3", "1")], M=[("R3", "2"), ("R1", "1")],
                                    N=[("R1", "2")]), ("inverting", -30.0))

    def test_zero_ohm_beside_one_of_them_shorts_it(self):
        for zero, gain in (({"value": "0R"}, -20.0), ({"value": "0R", "dnp": True}, -30.0)):
            with self.subTest(zero=zero):
                self.assertEqual(self._read({"R1": "200k", "R3": "100k", "R4": zero}, OUT=[("R3", "1"), ("R4", "1")],
                                            M=[("R3", "2"), ("R4", "2"), ("R1", "1")], N=[("R1", "2")]),
                                 ("inverting", gain))

    T_NETWORK = dict(OUT=[("R1", "1")], M=[("R1", "2"), ("R3", "1"), ("R4", "1")], N=[("R3", "2")])

    def test_t_network(self):
        # 10k + 10k + 10k * 10k / 1k = 120k
        self.assertEqual(self._read({"R4": "1k"}, GND=[("R4", "2")], **self.T_NETWORK), ("inverting", -12.0))
        self.assertEqual(self._read({"R4": "R"}, GND=[("R4", "2")], **self.T_NETWORK), ("unknown", None))
        self.assertEqual(self._read({"R4": "1k"}, X=[("R4", "2")], **self.T_NETWORK), ("unknown", None))

    def _isolated(self, r_out="33", **nets):
        return self._read({"R1": r_out, "R3": "100k"}, OUT=[("R1", "1")], N=[("R3", "2")],
                          M=[("R1", "2"), ("R3", "1"), *nets.pop("M", [])], **nets)

    def test_isolation_resistor_inside_the_loop_is_not_the_feedback(self):
        self.assertEqual(self._isolated(M=[("J1", "1")]), ("inverting", -10.0))
        self.assertEqual(self._isolated("200k", M=[("J1", "1")]), ("unknown", None))

    def test_net_between_that_another_output_drives(self):
        self.assertEqual(self._isolated(M=[("U2", "1", "OUT", "output")]), ("unknown", None))

    def test_switch_or_diode_in_the_loop(self):
        self.assertEqual(self._isolated(M=[("S1", "1")], X=[("S1", "2")]), ("unknown", None))
        self.assertEqual(self._isolated(M=[("D1", "1")], X=[("D1", "2")]), ("inverting", -10.0))
        ctx, stage = _loop({"R1": "33", "R3": "100k"}, OUT=[("R1", "1"), ("D1", "2")], N=[("R3", "2")],
                           M=[("R1", "2"), ("R3", "1"), ("D1", "1")])
        self.assertEqual(stage["configuration"], "unknown")
        # across the feedback resistor
        self.assertEqual(self._read(OUT=[("R1", "1"), ("S1", "1")], N=[("R1", "2"), ("S1", "2")]), ("inverting", None))

    def test_capacitor_in_series_gives_no_gain(self):
        for first, second in (("R1", "C1"), ("C1", "R1")):
            with self.subTest(first=first):
                self.assertEqual(self._read({"C1": "1n"}, OUT=[(first, "1")], M=[(first, "2"), (second, "1")],
                                            N=[(second, "2")]), ("compensator", None))

    def test_no_path_through_a_supply_ground_or_the_other_input(self):
        for net in ("+5V", "GND", "P"):
            with self.subTest(net=net):
                self.assertEqual(self._read(OUT=[("R1", "1")], N=[("R3", "2")], **{net: [("R1", "2"), ("R3", "1")]}),
                                 ("comparator_or_open_loop", None))

    def test_multiple_feedback_filter_has_no_single_gain(self):
        stage = _loop({"C1": "1n", "C2": "1n"}, OUT=[("R1", "1"), ("C1", "1")], N=[("C1", "2")], GND=[("C2", "2")],
                      S=[("R1", "2"), ("R4", "1"), ("C2", "1")], IN=[("R4", "2")])[1]
        self.assertNotIn("gain", stage)

    def test_second_path_beside_the_feedback_resistor(self):
        nets = dict(OUT=[("R1", "1"), ("R3", "1")], N=[("R1", "2"), ("R4", "1")])
        self.assertEqual(self._read(M=[("R3", "2"), ("R4", "2")], **nets), ("inverting", None))
        self.assertEqual(self._read(M=[("R3", "2"), ("R4", "2"), ("U2", "1", "OUT", "output")], **nets), ("inverting", -1.0))
        # the net the gain is stated from: what else sits there does not change it
        self.assertEqual(self._read(OUT=[("R1", "1"), ("R3", "1")], N=[("R1", "2")], S=[("R3", "2")]), ("inverting", -1.0))

    def test_rheostat_in_series_keeps_the_configuration(self):
        nets = dict(OUT=[("R1", "1")], M=[("R1", "2"), ("RV1", "1")], N=[("RV1", "2")])
        self.assertEqual(self._read(X=[("RV1", "3")], **nets), ("inverting", None))
        self.assertEqual(self._read(X=[("RV1", "3"), ("J1", "1")], **nets), ("unknown", None))

    def test_unfitted_parts_set_no_gain(self):
        loop = dict(OUT=[("R1", "1")], N=[("R1", "2")])
        self.assertEqual(self._read({"R1": {"value": "10k", "dnp": True}}, **loop), ("comparator_or_open_loop", None))
        self.assertEqual(self._read({"R2": {"value": "10k", "dnp": True}}, **loop), ("transimpedance_or_buffer", None))
        # on a panel of its own, or left out with the amplifier
        self.assertEqual(self._read({"R2": {"value": "10k", "on_board": False}}, **loop), ("inverting", -1.0))
        out = {r: {"value": "10k", "dnp": True} for r in ("R1", "R2")}
        self.assertEqual(self._read({**out, "U1": {**_amp("TL071"), "dnp": True}}, **loop), ("inverting", -1.0))

    def _grounded_leg(self, **nets):
        full = {"OUT": [("U1", "6", "OUT", "output"), ("R1", "1")], "N": [("U1", "2", "-", "input"), ("R1", "2"), ("R3", "1")],
                "P": [("U1", "3", "+", "input")], "GND": [("R3", "2")]}
        for net, pins in nets.items():
            full.setdefault(net, []).extend(pins)
        (stage,) = sd.detect_opamp_circuits(_ctx({"U1": _amp("TL071")}, full))
        return stage["configuration"], stage.get("gain")

    def test_resistor_to_a_supply_beside_the_ground_leg(self):
        self.assertEqual(self._grounded_leg(), ("non_inverting", 2.0))
        self.assertEqual(self._grounded_leg(N=[("R4", "1")], **{"+5V": [("R4", "2")]}), ("non_inverting", None))

    def test_grounded_inverting_input_has_no_loop(self):
        ctx = _ctx({"U1": _amp("TL071")}, {
            "OUT": [("U1", "6", "OUT", "output"), ("R1", "1"), ("R4", "1")], "M": [("R1", "2"), ("R3", "1")],
            "GND": [("U1", "2", "-", "input"), ("R3", "2"), ("R4", "2")], "P": [("U1", "3", "+", "input")]})
        (stage,) = sd.detect_opamp_circuits(ctx)
        self.assertEqual(stage["configuration"], "comparator_or_open_loop")
        self.assertNotIn("feedback_resistor", stage)

    def test_parts_that_share_a_reference(self):
        # R? twice: the loop may run through them, and neither value is known
        ctx, _ = _loop(OUT=[("R?", "1")], M=[("R?", "2")], N=[("R?", "1")], X=[("R?", "2")])
        ctx.components.append({**ctx.comp_lookup["R?"], "value": "1k"})
        (stage,) = sd.detect_opamp_circuits(ctx)
        self.assertEqual((stage["configuration"], stage.get("gain")), ("unknown", None))

    def _bias_warnings(self, **nets):
        """Unit 1 of U1, inverting, its +IN on P with a coupling capacitor; unit 2's output is pin 7."""
        full = {"OUT": [("U1", "1", "", "output"), ("R1", "1")], "N": [("U1", "2", "-", "input"), ("R1", "2"), ("R2", "1")],
                "P": [("U1", "3", "+", "input"), ("C1", "1")], "S": [("R2", "2")], "X": [("C1", "2")]}
        for net, pins in nets.items():
            full.setdefault(net, []).extend(pins)
        ctx = _ctx({"U1": _amp("TL072", unit=1), "C1": "1n"}, full)
        ctx.lib_symbols[ctx.comp_lookup["U1"]["lib_id"]] = {
            "unit_pins": {1: [{"number": n} for n in "123"], 2: [{"number": n} for n in "567"]}}
        (stage,) = sd.detect_opamp_circuits(ctx)
        self.assertEqual((stage["configuration"], stage["output_net"]), ("inverting", "OUT"))
        return stage.get("warnings", [])

    def test_input_driven_by_another_unit_has_a_bias_path(self):
        self.assertIn("no DC bias path", self._bias_warnings()[0])
        self.assertEqual(self._bias_warnings(P=[("U1", "7", "", "output")]), [])

    def test_feedback_path_parts_form_no_rc_filter(self):
        nets = dict(OUT=[("R1", "1")], M=[("R1", "2"), ("R3", "1"), ("C1", "1")], N=[("R3", "2")], GND=[("C1", "2")])
        ctx, stage = _loop({"R1": "47k", "R3": "100k", "C1": "1n"}, **nets)
        self.assertEqual(stage["gain"], -14.7)
        self.assertEqual(sd.detect_rc_filters(ctx, [], [], [stage]), [])

    def test_path_of_several_parts_is_named_as_one(self):
        series = dict(OUT=[("R1", "1")], M=[("R1", "2"), ("R3", "1")], N=[("R3", "2")])
        for values, nets, ohms, parts in (
                ({"R1": "10M"}, series, 10010000.0, ["R1", "R3"]),
                ({"R3": "1M", "R4": "1k"}, {**series, "M": [*series["M"], ("R4", "1")], "GND": [("R4", "2")]},
                 11010000.0, ["R1", "R4", "R3"])):
            with self.subTest(parts=parts):
                stage = _loop(values, **nets)[1]
                self.assertEqual(stage["feedback_resistor"], {"ref": "R3", "ohms": ohms, "path_components": parts})
                self.assertIn(f"(through {' + '.join(parts)}, equivalent to {ohms / 1e6:.1f}MΩ)", stage["warnings"][0])
        # the feedback resistor alone: behind an isolation resistor, or across the stage
        behind = _loop({"R1": "33", "R3": "2M"}, **{**series, "M": [*series["M"], ("J1", "1")]})[1]
        self.assertEqual(behind["feedback_resistor"], {"ref": "R3", "ohms": 2e6})
        self.assertIn("(R3=2.0MΩ)", behind["warnings"][0])

    def _switched(self, kind, **fields):
        """R1 across the stage with R3 beside it, joined to the input by a part of type *kind*."""
        part = {"value": "", "type": kind, **fields}
        nets = dict(OUT=[("R1", "1"), ("R3", "1")], N=[("R1", "2"), ("X1", "2")], M=[("R3", "2"), ("X1", "1")])
        turned = {**nets, "OUT": [("R1", "1"), ("X1", "1")], "N": [("R1", "2"), ("R3", "2")],
                  "M": [("R3", "1"), ("X1", "2")]}
        across = dict(OUT=[("R1", "1"), ("X1", "1")], N=[("R1", "2"), ("X1", "2")])
        driven = {**nets, "M": [*nets["M"], ("U2", "1", "OUT", "output")]}
        return [self._read({"X1": part}, **n)[1] for n in (nets, turned, across, driven)]

    def test_switched_resistor_beside_the_feedback_resistor(self):
        for kind in ("switch", "relay", "jumper"):
            with self.subTest(kind=kind):
                self.assertEqual(self._switched(kind), [None, None, None, -1.0])

    def test_open_jumper_leaves_the_gain(self):
        self.assertEqual(self._switched("jumper", lib_id="Jumper:SolderJumper_2_Open"), [-1.0] * 4)
        self.assertEqual(self._switched("jumper", lib_id="Jumper:SolderJumper_2_Bridged"), [None, None, None, -1.0])

    def test_fitted_zero_ohm_part_under_an_open_jumper_symbol_bridges(self):
        part = dict(lib_id="Jumper:SolderJumper_2_Open", value="0R", footprint="Resistor_SMD:R_0402_1005Metric")
        self.assertEqual(self._switched("jumper", **part), [None, None, None, -1.0])
        self.assertEqual(self._switched("jumper", **part, dnp=True), [-1.0] * 4)

    def test_resistor_on_three_nets_is_a_trimmer(self):
        nets = dict(OUT=[("R1", "1")], N=[("R1", "2")])
        self.assertEqual(self._read(X=[("R1", "3")], **nets), ("inverting", None))

    def _sharing(self, ref, other, **nets):
        ctx, _ = _loop({ref: "10k"}, **nets)
        ctx.components.append({**ctx.comp_lookup[ref], "value": other})
        (stage,) = sd.detect_opamp_circuits(ctx)
        return stage["configuration"], stage.get("gain")

    def test_direct_feedback_resistor_that_shares_its_reference(self):
        nets = dict(OUT=[("R1", "1")], N=[("R1", "2")])
        self.assertEqual(self._sharing("R1", "1k", **nets), ("unknown", None))
        self.assertEqual(self._sharing("R1", "10k", **nets), ("inverting", -1.0))

    def test_leg_that_shares_its_reference(self):
        # R3 is on -IN with one contact, and on ground and a signal with others
        nets = dict(OUT=[("R1", "1")], N=[("R1", "2"), ("R3", "1")], GND=[("R3", "2")], Y=[("R3", "2"), ("J1", "1")])
        self.assertEqual(self._sharing("R3", "10k", **nets), ("unknown", None))

    def test_shared_supply_on_the_inverting_input_has_no_input_resistor(self):
        ctx = _ctx({"U1": _amp("TL071")}, {
            "OUT": [("U1", "6", "OUT", "output")], "P": [("U1", "3", "+", "input")], "X": [("R2", "2")],
            "+5V": [("U1", "2", "-", "input"), ("R2", "1")]})
        self.assertNotIn("input_resistor", sd.detect_opamp_circuits(ctx)[0])

    def test_large_nets_are_read_once(self):
        # every net between is looked up from the input's side, not scanned per output part
        n = 1500
        nets = {"OUT": [(f"R{i}", "1") for i in range(10, n)], "N": [(f"C{i}", "1") for i in range(10, n)]}
        nets.update({f"A{i}": [(f"R{i}", "2")] for i in range(10, n)}, **{f"B{i}": [(f"C{i}", "2")] for i in range(10, n)})
        start = time.process_time()
        self.assertEqual(self._read(**nets), ("comparator_or_open_loop", None))
        self.assertLess(time.process_time() - start, 5)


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
