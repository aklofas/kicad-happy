# tools/tests/test_rc_pair_roles.py
"""Which resistors and capacitors that share a node are an RC filter. A resistor of a divider,
any link of a series chain included, is not a filter's resistor. Capacitors on one node add up
only when they also share the far net; all grounds count as one, and so do supplies, whose
capacitors are kept before those to a signal. A node that an IC output
drives, a capacitor in an amplifier's feedback path and one from a transistor's gate or base to
its drain or collector make no filter, and the input of an RC network is its driven end. Nor do
a series resistor into an input with the capacitor ahead of it, an LED's resistor, a bank of
equal resistors, a split termination, or an output's coupling capacitor."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.presentation import _flatten_signal_findings  # noqa: E402
import signal_detectors as sd  # noqa: E402

_LIB = {"resistor": "Device:R", "capacitor": "Device:C", "led": "Device:LED"}


def _ctx(parts, pins=(), rails=("+5V",), units=None):
    """Two-pin *parts* [(ref, type, value, net1, net2)] and other *pins*
    [(ref, type, pin, name, net, pin_type)]. *units* {ref: [pin numbers of each placed unit]}."""
    comps, nets = [], {}

    def add(ref, pin, name, net, kind):
        nets.setdefault(net, {"name": net, "pins": [], "labels": []})["pins"].append(
            {"component": ref, "pin_number": pin, "pin_name": name, "pin_type": kind})

    for ref, typ, val, n1, n2 in parts:
        comps.append({"reference": ref, "lib_id": _LIB[typ], "value": val, "type": typ, "footprint": "",
                      "pins": [{"number": "1", "name": ""}, {"number": "2", "name": ""}]})
        add(ref, "1", "", n1, "passive")
        add(ref, "2", "", n2, "passive")
    for ref in dict.fromkeys(p[0] for p in pins):
        own = [p for p in pins if p[0] == ref]
        for unit, numbers in enumerate((units or {}).get(ref) or [[p[2] for p in own]], 1):
            comps.append({"reference": ref, "lib_id": f"Lib:{ref}", "value": ref, "type": own[0][1], "footprint": "",
                          "unit": unit, "pins": [{"number": p[2], "name": p[3], "type": p[5]} for p in own if p[2] in numbers]})
        for _, _, pin, name, net, kind in own:
            add(ref, pin, name, net, kind)
    return build_analysis_context(comps, nets, {}, known_power_rails=set(rails))


def _out(net, ref="U1", name="OUT", pin="1", kind="output"):
    return (ref, "ic", pin, name, net, kind)


def _in(net, ref="U2", name="IN", pin="1"):
    return (ref, "ic", pin, name, net, "input")


def _r(ref, value, n1, n2):
    return (ref, "resistor", value, n1, n2)


def _c(ref, value, n1, n2):
    return (ref, "capacitor", value, n1, n2)


def _rc(ctx):
    return sd.detect_rc_filters(ctx, [], [], [])


def _pairs(ctx, dividers=(), amps=()):
    return sorted((f["resistor"]["ref"], f["capacitor"]["ref"])
                  for f in sd.detect_rc_filters(ctx, list(dividers), [], list(amps)))


class SeriesChain(unittest.TestCase):
    def _dividers(self, ctx):
        found = sd.detect_voltage_dividers(ctx)
        return sd._merge_series_dividers(found["voltage_dividers"], ctx), found["feedback_networks"]

    def test_feedback_and_divider_lists_show_the_same_chain(self):
        ctx = _ctx([_r("R1", "47k", "MID", "FB"), _r("R2", "100k", "+5V", "MID"), _r("R3", "10k", "FB", "GND")],
                   [_in("FB", name="FB")])
        dividers, feedback = self._dividers(ctx)
        self.assertEqual(len(dividers), 1)
        self.assertEqual(feedback, dividers)
        vd = dividers[0]
        self.assertEqual((vd["r_top"]["ref"], vd["r_top"]["value"], vd["r_top"]["ohms"]),
                         ("R1", "2 resistors series", 147000.0))
        self.assertEqual((vd["top_net"], vd["ratio"]), ("+5V", round(10 / 157, 6)))
        self.assertEqual(vd["components"], ["R1", "R2", "R3"])
        self.assertEqual(vd["provenance"]["claimed_components"], ["R1", "R2", "R3"])

    def test_chained_feedback_divider_is_one_finding_of_the_divider_list(self):
        ctx = _ctx([_r("R1", "47k", "MID", "FB"), _r("R2", "100k", "+5V", "MID"), _r("R3", "10k", "FB", "GND")],
                   [_in("FB", name="FB")])
        dividers, feedback = self._dividers(ctx)
        # Finding ids name the list a record is tagged in: tagging one must not reach the other.
        self.assertIsNot(feedback[0], dividers[0])
        findings = _flatten_signal_findings({"voltage_dividers": dividers, "feedback_networks": feedback})
        self.assertEqual([id(f) for f in findings], [id(dividers[0])])

    def test_chain_lists_the_parallel_members_of_a_link(self):
        ctx = _ctx([_r("R1", "9k", "MID", "TAP"), _r("R2", "2k", "+5V", "MID"), _r("R3", "2k", "+5V", "MID"),
                    _r("R4", "10k", "TAP", "GND")], [_in("TAP", name="AIN")])
        (vd,), _ = self._dividers(ctx)
        self.assertEqual((vd["r_top"]["ohms"], vd["r_top"]["value"]), (10000.0, "2 resistors series"))
        self.assertEqual(vd["components"], ["R1", "R2", "R3", "R4"])
        self.assertEqual(vd["provenance"]["claimed_components"], ["R1", "R2", "R3", "R4"])

    def test_chain_resistors_form_no_rc_filter(self):
        ctx = _ctx([_r("R1", "47k", "MID", "TAP"), _r("R2", "100k", "VSNS", "MID"), _r("R3", "10k", "TAP", "GND"),
                    _c("C1", "100n", "VSNS", "GND")], [_in("TAP", name="AIN")])
        dividers, _ = self._dividers(ctx)
        self.assertEqual(_pairs(ctx, dividers), [])

    def test_resistor_behind_the_chain_keeps_its_filter(self):
        ctx = _ctx([_r("R1", "47k", "MID", "TAP"), _r("R2", "100k", "VSNS", "MID"), _r("R3", "10k", "TAP", "GND"),
                    _r("R4", "1k", "SRC", "VSNS"), _c("C1", "100n", "VSNS", "GND")],
                   [_in("TAP", name="AIN"), ("U1", "ic", "1", "OUT", "SRC", "output")])
        dividers, _ = self._dividers(ctx)
        self.assertEqual(_pairs(ctx, dividers), [("R4", "C1")])


class MergedCaps(unittest.TestCase):
    def test_only_caps_between_the_same_nets_add_up(self):
        ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "100n", "NODE", "X"), _c("C2", "100n", "NODE", "X"),
                    _c("C3", "1u", "NODE", "Y")])
        (rc,) = _rc(ctx)
        self.assertEqual((rc["type"], rc["cutoff_hz"], rc["ground_net"]), ("RC-network", 79.58, "X"))
        self.assertEqual((rc["capacitor"]["parallel_caps"], rc["capacitor"]["parallel_refs"]),
                         (["C1", "C2"], ["C1", "C2"]))
        self.assertEqual(rc["components"], ["R1", "C1", "C2"])

    def test_first_cap_keeps_the_record_when_no_other_shares_its_far_net(self):
        ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "100n", "NODE", "X"), _c("C2", "1u", "NODE", "Y"),
                    _c("C3", "1u", "NODE", "Y")])
        (rc,) = _rc(ctx)
        self.assertEqual((rc["capacitor"]["ref"], rc["capacitor"]["value"]), ("C1", "100n"))
        self.assertNotIn("parallel_caps", rc["capacitor"])
        self.assertEqual((rc["cutoff_hz"], rc["components"]), (159.15, ["R1", "C1"]))
        self.assertIn("R1/C1 at 159.15Hz", rc["summary"])

    def test_cap_to_a_supply_is_kept_before_one_to_a_signal(self):
        for supply, signal in (("C1", "C2"), ("C2", "C1")):
            with self.subTest(supply_cap=supply):
                ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c(supply, "100n", "NODE", "+5V"),
                            _c(signal, "1n", "NODE", "X")])
                (rc,) = _rc(ctx)
                self.assertEqual((rc["type"], rc["cutoff_hz"], rc["ground_net"]), ("RC-network", 159.15, "+5V"))
                self.assertEqual((rc["capacitor"]["ref"], rc["components"]), (supply, ["R1", supply]))
                self.assertEqual((rc["input_net"], rc["output_net"]), ("SIG", "NODE"))

    def test_caps_to_supplies_and_earth_add_up(self):
        for far in ("+12V", "Earth"):
            with self.subTest(far_net=far):
                ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "1n", "NODE", "X"),
                            _c("C2", "100n", "NODE", "+5V"), _c("C3", "100n", "NODE", far)], rails=("+5V", "+12V"))
                (rc,) = _rc(ctx)
                self.assertEqual((rc["capacitor"]["parallel_caps"], rc["cutoff_hz"]), (["C2", "C3"], 79.58))
                self.assertEqual(rc["components"], ["R1", "C2", "C3"])
                self.assertEqual(rc["provenance"]["claimed_components"], ["R1", "C2", "C3"])

    def test_net_with_a_return_name_is_no_supply(self):
        for far in ("RTD_RET", "POE_RTN"):
            with self.subTest(far_net=far):
                parts = [_r("R1", "10k", "SIG", "NODE"), _c("C1", "10n", "NODE", "X"), _c("C2", "1n", "NODE", far)]
                (rc,) = _rc(_ctx(parts))
                self.assertEqual((rc["components"], rc["ground_net"]), (["R1", "C1"], "X"))
                (rc,) = _rc(_ctx(parts + [_c("C3", "100n", "NODE", "+5V")]))
                self.assertEqual((rc["components"], rc["ground_net"]), (["R1", "C3"], "+5V"))

    def test_cap_to_ground_and_cap_to_a_supply_stay_two_records(self):
        ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "100n", "NODE", "GND"), _c("C2", "1u", "NODE", "+5V")])
        self.assertEqual(sorted((f["type"], f["capacitor"]["ref"], f["cutoff_hz"]) for f in _rc(ctx)),
                         [("RC-network", "C2", 15.92), ("low-pass", "C1", 159.15)])

    def test_caps_to_two_grounds_stay_one_filter(self):
        ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "100n", "NODE", "GND"), _c("C2", "100n", "NODE", "AGND")])
        self.assertEqual([(f["type"], f["capacitor"]["parallel_caps"], f["cutoff_hz"]) for f in _rc(ctx)],
                         [("low-pass", ["C1", "C2"], 79.58)])

    def test_cap_to_ground_and_cap_to_a_signal_stay_two_records(self):
        ctx = _ctx([_r("R1", "10k", "SIG", "NODE"), _c("C1", "100n", "NODE", "GND"), _c("C2", "1u", "NODE", "X")])
        self.assertEqual(sorted((f["type"], f["capacitor"]["ref"], f["cutoff_hz"]) for f in _rc(ctx)),
                         [("RC-network", "C2", 15.92), ("low-pass", "C1", 159.15)])

    def test_record_claims_every_part_it_lists(self):
        ctx = _ctx([_r("R1", "20k", "SIG", "NODE"), _r("R2", "20k", "SIG", "NODE"),
                    _c("C1", "100n", "NODE", "GND"), _c("C2", "100n", "NODE", "AGND"),
                    _r("R3", "1k", "SIG2", "NODE2"), _r("R4", "1k", "SIG2", "NODE2"), _c("C3", "1u", "NODE2", "GND")])
        got = [(f["components"], f["provenance"]["claimed_components"]) for f in _rc(ctx)]
        self.assertEqual(got, [(["R1", "R2", "C1", "C2"],) * 2, (["R3", "R4", "C3"],) * 2])


class DrivenNode(unittest.TestCase):
    R_IN = _r("R1", "10k", "SIG", "NODE")
    C_GND = _c("C1", "100n", "NODE", "GND")

    def test_resistor_from_an_output_is_a_filter(self):
        self.assertEqual(_pairs(_ctx([self.R_IN, self.C_GND], [_out("SIG"), _in("NODE")])), [("R1", "C1")])

    def test_output_on_the_node_drives_both_parts(self):
        for kind in ("output", "power_out", "output+no_connect"):
            with self.subTest(pin_type=kind):
                self.assertEqual(_pairs(_ctx([self.R_IN, self.C_GND], [_out("NODE", kind=kind), _in("SIG")])), [])

    def test_pin_that_need_not_drive_the_node_leaves_the_filter(self):
        for kind in ("bidirectional", "open_collector", "passive", "tri_state", "input"):
            with self.subTest(pin_type=kind):
                self.assertEqual(_pairs(_ctx([self.R_IN, self.C_GND], [_out("NODE", kind=kind)])), [("R1", "C1")])

    def test_output_of_a_recognized_amplifier_without_pin_types(self):
        ctx = _ctx([self.R_IN, self.C_GND], [_out("NODE", kind="passive")])
        self.assertEqual(_pairs(ctx, amps=[{"output_net": "NODE"}]), [])
        self.assertEqual(_pairs(ctx, amps=[{"output_net": "SIG"}, {"output_net": None}]), [("R1", "C1")])

    def test_resistor_between_outputs_of_two_ics_stays(self):
        # Two parts share the node (a bus line, a monitor output), so neither drives it all the time
        def pairs(kind="output", far="U2", cap=self.C_GND, loads=0):
            pins = [_out("NODE", kind=kind), _out("SIG", ref=far, pin="2")]
            return _pairs(_ctx([self.R_IN, cap], pins + [_in("NODE", ref=f"U{n}") for n in range(5, 5 + loads)]))
        self.assertEqual(pairs(), [("R1", "C1")])
        self.assertEqual(pairs(loads=3), [("R1", "C1")])
        self.assertEqual(pairs(loads=4), [])
        self.assertEqual(pairs(kind="power_out"), [])
        self.assertEqual(pairs(far="U1"), [])
        self.assertEqual(pairs(cap=_c("C1", "100n", "NODE", "X")), [])

    def test_pull_up_with_a_cap_to_ground_on_an_output_stays(self):
        pull_up = _r("R1", "10k", "+5V", "NODE")
        self.assertEqual(_pairs(_ctx([pull_up, self.C_GND], [_out("NODE", name="~{RESET}")])), [("R1", "C1")])
        self.assertEqual(_pairs(_ctx([pull_up, _c("C1", "100n", "NODE", "X")], [_out("NODE")])), [])
        self.assertEqual(_pairs(_ctx([_r("R1", "10k", "GND", "NODE"), _c("C1", "100n", "NODE", "X")],
                                     [_out("NODE")])), [])

    def test_coupling_cap_from_an_output_is_a_high_pass(self):
        ctx = _ctx([_c("C1", "1u", "SIG", "NODE"), _r("R1", "10k", "NODE", "GND")], [_out("SIG"), _in("NODE")])
        self.assertEqual([(f["type"], f["input_net"]) for f in _rc(ctx)], [("high-pass", "SIG")])

    def test_only_a_plain_input_is_a_load_of_a_divider_junction(self):
        for name, plain in (("AIN", True), ("VINP", True), ("VINN", True), ("VIN", False),
                            ("VREF", False), ("RFOUT", False)):
            with self.subTest(pin=name):
                ctx = _ctx([_r("R1", "1k", "A", "B")], [_in("B", name=name)])
                self.assertEqual(sd._feeds_inputs_only(ctx, "B", "R1"), plain)


class Direction(unittest.TestCase):
    def _ends(self, parts, pins, units=None):
        (rc,) = _rc(_ctx(parts, pins, units=units))
        self.assertEqual(rc["type"], "RC-network")
        return rc["input_net"], rc["output_net"]

    # A resistor or capacitor into a net that only an input reads is no filter; a bias keeps it one
    BIAS = _r("R8", "0", "PLUS", "VCM")

    def test_driven_capacitor_end_is_the_input(self):
        parts = [_c("C1", "1u", "SIG", "NODE"), _r("R1", "10k", "NODE", "BIAS")]
        self.assertEqual(self._ends(parts, [_out("SIG"), _in("NODE")]), ("SIG", "NODE"))

    def test_driven_resistor_end_is_the_input(self):
        parts = [_r("R1", "10k", "SIG", "NODE"), _c("C1", "1u", "NODE", "REFIN")]
        self.assertEqual(self._ends(parts, [_out("SIG"), _in("NODE")]), ("SIG", "NODE"))

    def test_cap_to_a_rail_is_a_shunt(self):
        parts = [_r("R1", "10k", "SIG", "NODE"), _c("C1", "1u", "NODE", "+5V")]
        self.assertEqual(self._ends(parts, [_in("NODE")]), ("SIG", "NODE"))
        self.assertEqual(self._ends(parts, [_out("+5V", kind="power_out")]), ("SIG", "NODE"))

    # Earth beside a circuit ground, in a library that types ground pins as outputs or not
    GND_PINS = [[("U7", "ic", "9", "GND", "GND", "power_in"), ("U8", "ic", "4", "GND", "Earth", kind)]
                for kind in ("power_in", "output")]

    def test_cap_to_earth_is_a_shunt(self):
        for far in ("SIG", "+5V"):
            parts = [_r("R1", "10k", far, "NODE"), _c("C1", "1u", "NODE", "Earth")]
            for grounds in self.GND_PINS:
                with self.subTest(far=far, earth_pin=grounds[1][5]):
                    self.assertEqual(self._ends(parts, grounds + [_in("NODE")]), (far, "NODE"))
        parts = [_r("R1", "10k", "GATE", "NODE"), _c("C1", "1u", "NODE", "Earth"), _r("R9", "0", "SIG", "NODE")]
        gate = ("Q1", "transistor", "1", "G", "GATE", "input")
        self.assertEqual(self._ends(parts, self.GND_PINS[0] + [gate]), ("NODE", "GATE"))

    def test_resistor_to_earth_is_no_source(self):
        for far, source, ends in (("+5V", [], ("+5V", "NODE")), ("SIG", [_out("SIG")], ("SIG", "NODE")),
                                  ("SIG", [], ("NODE", "Earth")), ("CHASSIS", [], ("NODE", "Earth"))):
            parts = [_r("R1", "10k", "NODE", "Earth"), _c("C1", "1u", "NODE", far)]
            for grounds in self.GND_PINS:
                with self.subTest(far=far, source=bool(source), earth_pin=grounds[1][5]):
                    self.assertEqual(self._ends(parts, grounds + source + [_in("NODE")]), ends)

    def test_regulator_on_the_resistor_rail_is_no_signal_source(self):
        parts = [_r("R1", "10k", "+5V", "NODE"), _c("C1", "1u", "NODE", "SIG")]
        reg = _out("+5V", ref="U9", kind="power_out")
        self.assertEqual(self._ends(parts, [reg, _in("NODE")]), ("NODE", "+5V"))
        self.assertEqual(self._ends(parts, [reg, _out("SIG"), _in("NODE")]), ("SIG", "NODE"))

    def test_no_evidence_or_two_drivers_keep_the_node_as_input(self):
        parts = [_r("R1", "10k", "FAR", "NODE"), _c("C1", "1u", "NODE", "OTHER")]
        self.assertEqual(self._ends(parts, [_in("NODE")]), ("NODE", "FAR"))
        self.assertEqual(self._ends(parts, [_out("FAR"), _out("OTHER", ref="U4")]), ("NODE", "FAR"))

    def test_sallen_key_stage_reads_from_the_node_to_the_plus_input(self):
        amp = [_out("AMP", ref="U3"), _in("AMP", ref="U3", name="-", pin="2"), _in("PLUS", ref="U3", name="+", pin="3")]
        for stage, parts in (
                ("low-pass", [_r("R1", "10k", "NODE", "PLUS"), _c("C1", "1n", "NODE", "AMP"), self.BIAS, _r("R9", "0", "SIG", "NODE")]),
                ("high-pass", [_r("R1", "10k", "NODE", "AMP"), _c("C1", "1n", "NODE", "PLUS"), self.BIAS, _r("R9", "0", "SIG", "NODE")])):
            with self.subTest(stage=stage):
                self.assertEqual(self._ends(parts, amp), ("NODE", "PLUS"))
                # Without a further part on the node nothing but the output can feed it
                self.assertEqual(self._ends(parts[:3], amp), ("AMP", "NODE"))
                # A library may leave the inputs without a type
                self.assertEqual(self._ends(parts, [amp[0]] + [(*p[:5], "unspecified") for p in amp[1:]]), ("NODE", "PLUS"))
                # Another IC's output is a source
                other = [_out("AMP", ref="U4"), amp[2]]
                self.assertEqual(self._ends(parts, other), ("AMP", "NODE"))

    def test_stage_in_front_in_the_same_package_is_the_input(self):
        parts = [_r("R1", "10k", "NODE", "PLUS"), _c("C1", "1n", "NODE", "AMP"), self.BIAS, _r("R9", "0", "SIG", "NODE")]
        pins = [_out("AMP", ref="U3"), _in("IN1", ref="U3", name="+", pin="3"),
                _in("PLUS", ref="U3", name="+", pin="5"), _out("AMP2", ref="U3", pin="7")]
        for units, ends in (((("1", "3"), ("5", "7")), ("AMP", "NODE")), ((("1", "5"), ("3", "7")), ("NODE", "PLUS"))):
            with self.subTest(units=units):
                self.assertEqual(self._ends(parts, pins, {"U3": units}), ends)

    def test_dual_amplifier_drawn_as_one_unit(self):
        # The library does not tell which output goes with which input
        pins = [_out("AMP", ref="U3"), _in("AMP", ref="U3", name="IN1-", pin="2"), _in("PLUS", ref="U3", name="IN1+", pin="3"),
                _in("X5", ref="U3", name="IN2+", pin="5"), _out("X7", ref="U3", pin="7")]
        cap = _c("C1", "1n", "NODE", "AMP")
        last, first = _r("R1", "10k", "NODE", "PLUS"), _r("R1", "10k", "SIG", "NODE")
        # A direct path to a + input of the package is taken as the output's own stage
        self.assertEqual(self._ends([last, cap, self.BIAS, _r("R9", "0", "SIG", "NODE")], pins), ("NODE", "PLUS"))
        # An input one part further on is not
        self.assertEqual(self._ends([first, cap, _r("R9", "0", "NODE", "PLUS")], pins), ("AMP", "NODE"))

    def test_source_side_resistor_of_a_stage_reads_from_the_source(self):
        sallen_key = [_r("R1", "10k", "SIG", "NODE"), _c("C1", "1n", "NODE", "AMP"), _r("R9", "0", "NODE", "PLUS")]
        multiple_feedback = [_r("R1", "10k", "SIG", "NODE"), _c("C1", "1n", "NODE", "AMP"), _c("C9", "x", "NODE", "SUM")]
        for stage, parts, pin in (("Sallen-Key", sallen_key, _in("PLUS", ref="U3", name="+", pin="3")),
                                  ("multiple feedback", multiple_feedback, _in("SUM", ref="U3", name="-", pin="2"))):
            with self.subTest(stage=stage):
                self.assertEqual(self._ends(parts, [_out("AMP", ref="U3"), pin]), ("SIG", "NODE"))
                self.assertEqual(self._ends(parts, [_out("AMP", ref="U4"), pin]), ("AMP", "NODE"))
                # A net with a second IC pin is a bias line, and the output drives the node
                self.assertEqual(self._ends(parts, [_out("AMP", ref="U3"), pin, _in(pin[4], ref="U4")]),
                                 ("AMP", "NODE"))

    def test_cap_to_a_rail_ahead_of_a_base_gate_or_input(self):
        parts = [_r("R1", "10k", "LOAD", "NODE"), _c("C1", "1u", "NODE", "+5V")]
        further = _r("R9", "0", "SIG", "NODE")
        for load in (("Q1", "transistor", "1", "B", "LOAD", "input"), ("Q1", "transistor", "2", "G1", "LOAD", "passive")):
            with self.subTest(load=load[3]):
                self.assertEqual(self._ends(parts + [further], [load]), ("NODE", "LOAD"))
                self.assertEqual(self._ends(parts, [load]), ("LOAD", "NODE"))
        # With a source on the node the resistor into an input is no filter
        self.assertEqual(self._ends(parts, [_in("LOAD"), _in("NODE", ref="U4")]), ("NODE", "LOAD"))
        self.assertEqual(self._ends(parts, [_in("LOAD")]), ("LOAD", "NODE"))
        for source in (_out("LOAD"), _in("LOAD", name="SDREF"), ("Q1", "transistor", "3", "D", "LOAD", "passive")):
            with self.subTest(source=source[3]):
                self.assertEqual(self._ends(parts + [further], [source]), ("LOAD", "NODE"))


class OpAmpInputSide(unittest.TestCase):
    def test_feedback_cap_of_an_amplifier_without_a_record(self):
        parts = [_r("R1", "100k", "SIG", "SUM"), _c("C1", "1n", "SUM", "AMP"), _r("R2", "33k", "SUM", "AMP")]
        amp = [_out("AMP", ref="U3"), _in("SUM", ref="U3", name="-", pin="2"), _in("GND", ref="U3", name="+", pin="3")]
        self.assertEqual(_pairs(_ctx(parts, amp)), [])
        # The same cap from another part's output couples a signal into the node
        other = [_out("AMP", ref="U4"), _in("SUM", ref="U3", name="-", pin="2")]
        self.assertEqual(_pairs(_ctx(parts, other)), [("R1", "C1")])

    def test_hysteresis_cap_of_a_single_comparator(self):
        parts = [_r("R1", "47", "RAMP", "INP"), _c("C1", "22p", "INP", "TRIG")]
        plus, out = _in("INP", ref="U1", name="+", pin="3"), _out("TRIG", pin="7")
        self.assertEqual(_pairs(_ctx(parts, [plus, out])), [])
        # A second output may be the stage that drives the cap
        self.assertEqual(_pairs(_ctx(parts, [plus, out, _out("ELSE")])), [("R1", "C1")])

    def test_feedback_cap_when_the_units_of_a_package_repeat_a_pin_number(self):
        parts = [_r("R1", "100k", "SIG", "SUM"), _c("C1", "1n", "SUM", "AMP")]
        amp = [_out("AMP", ref="U3"), _in("SUM", ref="U3", name="-", pin="2"), _out("ELSE", ref="U3")]
        self.assertEqual(_pairs(_ctx(parts, amp)), [])
        amp[1] = _in("SUM", ref="U3", name="+", pin="2")
        self.assertEqual(_pairs(_ctx(parts, amp)), [("R1", "C1")])

    def test_output_tied_to_ground_makes_no_feedback_cap(self):
        parts = [_r("R1", "39k", "SIG", "INP"), _c("C1", "100p", "INP", "GND")]
        for name in "+-":
            with self.subTest(pin=name):
                pins = [_in("INP", ref="U1", name=name, pin="3"), _out("GND", pin="7")]
                self.assertEqual(_pairs(_ctx(parts, pins)), [("R1", "C1")])

    def test_feedback_cap_leaves_the_shunt_cap_its_filter(self):
        parts = [_r("R1", "10k", "SIG", "SUM"), _c("C1", "1n", "SUM", "AMP"), _c("C2", "100n", "SUM", "VCM")]
        amp = [_out("AMP", ref="U3"), _in("SUM", ref="U3", name="-", pin="2")]
        self.assertEqual(_pairs(_ctx(parts, amp)), [("R1", "C2")])


class MillerCap(unittest.TestCase):
    R_GATE = _r("R1", "100", "DRV", "GATE")

    def _fet(self, far="LOAD", names=("G", "S", "D")):
        return [("Q1", "transistor", str(n), name, net, "passive")
                for n, (name, net) in enumerate(zip(names, ("GATE", "SRC", far)), 1)]

    def test_cap_from_control_pin_to_drain_or_collector(self):
        cap = _c("C1", "1n", "GATE", "LOAD")
        for names in (("G", "S", "D"), ("B", "E", "C"), ("G1", "S1", "D1"), ("b", "e", "c")):
            with self.subTest(pins=names):
                self.assertEqual(_pairs(_ctx([self.R_GATE, cap], self._fet(names=names))), [])

    def test_pull_down_on_the_gate_makes_no_high_pass(self):
        ctx = _ctx([_r("R1", "100k", "GATE", "GND"), _c("C1", "1n", "GATE", "LOAD")], self._fet())
        self.assertEqual(_pairs(ctx), [])

    def test_cap_to_source_stays(self):
        for source in ("SRC", "GND"):
            with self.subTest(source=source):
                ctx = _ctx([self.R_GATE, _c("C1", "1n", "GATE", source)], self._fet())
                self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_cap_to_a_drain_on_a_rail_or_ground_stays(self):
        for far in ("+5V", "GND", "Earth"):
            with self.subTest(drain=far):
                ctx = _ctx([self.R_GATE, _c("C1", "1n", "GATE", far)], self._fet(far))
                self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_cap_to_the_drain_of_another_transistor_stays(self):
        q2 = ("Q2", "transistor", "3", "D", "OTHER", "passive")
        ctx = _ctx([self.R_GATE, _c("C1", "1n", "GATE", "OTHER")], self._fet() + [q2])
        self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_gate_and_drain_of_an_ic_stay(self):
        pins = [(ref, "ic", *rest) for ref, _, *rest in self._fet()]
        self.assertEqual(_pairs(_ctx([self.R_GATE, _c("C1", "1n", "GATE", "LOAD")], pins)), [("R1", "C1")])

    def test_halves_of_a_dual_part(self):
        parts = [self.R_GATE, _c("C1", "1n", "GATE", "LOAD")]
        for gates in (("G1", "G2", "D1", "D2"), ("G", "G", "D", "D")):
            for own in (True, False):
                with self.subTest(gates=gates, own=own):
                    nets = ("GATE", "X", "LOAD", "Y") if own else ("GATE", "X", "Y", "LOAD")
                    pins = [("Q1", "transistor", str(n), name, net, "passive")
                            for n, (name, net) in enumerate(zip(gates, nets), 1)]
                    ctx = _ctx(parts, pins, units={"Q1": (("1", "3"), ("2", "4"))})
                    self.assertEqual(_pairs(ctx), [] if own else [("R1", "C1")])

    def test_another_cap_on_the_gate_keeps_its_filter(self):
        ctx = _ctx([self.R_GATE, _c("C1", "1n", "GATE", "LOAD"), _c("C2", "10n", "GATE", "SRC")], self._fet())
        self.assertEqual([(f["components"], f["cutoff_hz"]) for f in _rc(ctx)], [(["R1", "C2"], 159154.94)])


class LoadsAndTerminations(unittest.TestCase):
    JACK = ("J1", "connector", "1", "T", "JACK", "passive")

    def test_cap_on_the_source_side_of_an_input_resistor(self):
        # Two-stage ladder: R1 / C1 and R2 / C2 filter, R2 with C1 does not
        parts = [_r("R1", "10k", "SIG", "N1"), _c("C1", "100n", "N1", "GND"),
                 _r("R2", "22k", "N1", "N2"), _c("C2", "10n", "N2", "GND")]
        self.assertEqual(_pairs(_ctx(parts, [_out("SIG"), _in("N2")])), [("R1", "C1"), ("R2", "C2")])
        # The far end may be a source: a reference or a bidirectional pin
        for pin in (_in("N2", name="VREF"), _out("N2", ref="U2", name="IO", kind="bidirectional")):
            with self.subTest(pin=pin[3]):
                self.assertIn(("R2", "C1"), _pairs(_ctx(parts, [_out("SIG"), pin])))

    def test_input_resistor_with_nothing_else_on_the_node_stays(self):
        ctx = _ctx([_r("R1", "10k", "NODE", "INP"), _c("C1", "100n", "NODE", "GND")], [_in("INP")])
        self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_test_point_on_the_node_is_no_source(self):
        tp = ("TP1", "test_point", "1", "1", "NODE", "passive")
        led = ("D1", "led", "RED", "GND", "LEDA")
        for case, parts, pins in (
                ("coupling cap ahead", [_r("R1", "22k", "NODE", "INP"), _c("C1", "2u2", "SIG", "NODE")], [_out("SIG"), _in("INP")]),
                ("cap to ground", [_r("R1", "22k", "NODE", "INP"), _c("C1", "2u2", "NODE", "GND")], [_in("INP")]),
                ("coupling cap behind", [_r("R1", "22k", "SIG", "NODE"), _c("C1", "2u2", "NODE", "INP")], [_out("SIG"), _in("INP")]),
                ("LED", [_r("R1", "22k", "NODE", "LEDA"), _c("C1", "2u2", "NODE", "GND"), led], [])):
            with self.subTest(case=case):
                self.assertEqual(_pairs(_ctx(parts, pins + [tp])), [("R1", "C1")])
                fed = ("J1", "connector", "1", "1", "NODE", "passive")
                self.assertEqual(_pairs(_ctx(parts, pins + [tp, fed])), [])

    def test_second_resistor_of_a_sallen_key_stage(self):
        parts = [_r("R1", "10k", "SIG", "N1"), _r("R2", "10k", "N1", "PLUS"), _c("C1", "2n2", "N1", "AMP"),
                 _c("C2", "1n", "PLUS", "GND")]
        amp = [_out("AMP", ref="U3"), _in("AMP", ref="U3", name="-", pin="2"), _in("PLUS", ref="U3", name="+", pin="3")]
        self.assertEqual(_pairs(_ctx(parts, amp + [_out("SIG")])), [("R1", "C1"), ("R2", "C2")])

    def test_resistor_beside_a_coupling_cap_into_an_input(self):
        parts = [_r("R1", "2k2", "BIAS", "MIC"), _c("C1", "1u", "MIC", "MICIN")]
        mic = ("J1", "connector", "1", "1", "MIC", "passive")
        self.assertEqual(_pairs(_ctx(parts, [mic, _in("MICIN")])), [])
        # A bias resistor on the input side makes the high-pass
        ctx = _ctx(parts + [_r("R2", "100k", "MICIN", "GND")], [mic, _in("MICIN")])
        self.assertIn(("R2", "C1"), _pairs(ctx))

    def test_input_tied_to_ground_or_a_rail_is_no_load(self):
        for far in ("GND", "Earth", "+5V"):
            with self.subTest(far=far):
                ctx = _ctx([_r("R1", "2k2", "SIG", "NODE"), _c("C1", "1u", "NODE", far)], [_out("SIG"), _in(far), _in("NODE", ref="U4")])
                self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_output_coupling_has_no_corner_of_its_own(self):
        parts = [_r("R1", "100", "AMP", "N1"), _c("C1", "10u", "N1", "JACK")]
        self.assertEqual(_pairs(_ctx(parts, [_out("AMP"), self.JACK])), [])
        swapped = [_c("C1", "10u", "AMP", "N1"), _r("R1", "100", "N1", "JACK")]
        self.assertEqual(_pairs(_ctx(swapped, [_out("AMP"), self.JACK])), [])

    def test_series_pair_that_is_no_output_coupling_stays(self):
        parts = [_r("R1", "100", "AMP", "N1"), _c("C1", "10u", "N1", "JACK")]
        for case, more, pins in (
                ("another part on the node", [_r("R2", "10k", "N1", "GND")], [_out("AMP"), self.JACK]),
                ("an input at the far end", [], [_out("AMP"), _in("JACK")]),
                ("no output", [], [self.JACK]),
                ("outputs at both ends", [], [_out("AMP"), _out("JACK", ref="U4")])):
            with self.subTest(case=case):
                self.assertIn(("R1", "C1"), _pairs(_ctx(parts + more, pins)))
        ctx = _ctx(parts, [_out("AMP"), self.JACK])
        ctx.nets["N1"]["labels"] = [{"name": "N1", "type": "hierarchical_label"}]
        self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_network_into_a_feedback_or_compensation_pin_stays(self):
        parts = [_r("R1", "12k", "AMP", "N1"), _c("C1", "47n", "N1", "LOOP")]
        for kind in ("input", "passive", "bidirectional", "unspecified"):
            for name in ("FB", "VFB", "FB1", "COMP", "COMP2", "EROUT", "ITH"):
                with self.subTest(name=name, pin_type=kind):
                    pin = _out("LOOP", ref="U1", name=name, pin="2", kind=kind)
                    self.assertEqual(_pairs(_ctx(parts, [_out("AMP"), pin])), [("R1", "C1")])
        for name in ("BST", "FBOUT", "COMPARE"):
            with self.subTest(name=name):
                pin = _out("LOOP", ref="U1", name=name, pin="2", kind="passive")
                self.assertEqual(_pairs(_ctx(parts, [_out("AMP"), pin])), [])

    def test_led_resistor_on_a_decoupled_supply(self):
        supply = ("J1", "connector", "1", "1", "VSUP", "passive")
        parts = [_r("R1", "1k", "VSUP", "LEDA"), _c("C1", "10u", "VSUP", "GND")]
        led = ("D1", "led", "RED", "GND", "LEDA")
        self.assertEqual(_pairs(_ctx(parts + [led], [supply])), [])
        for case, more, pins in (
                ("a switched LED", [("D1", "led", "RED", "SW", "LEDA")], [supply]),
                ("a pin beside the LED", [led], [supply, _in("LEDA")]),
                ("no LED", [], [supply])):
            with self.subTest(case=case):
                self.assertEqual(_pairs(_ctx(parts + more, pins)), [("R1", "C1")])

    def test_bank_of_equal_resistors_with_one_bypass_cap(self):
        bank = [_r(f"R{i}", "4k7", "COM", f"LINE{i}") for i in range(1, 4)]
        for far in ("GND", "+5V"):
            with self.subTest(cap_to=far):
                self.assertEqual(_pairs(_ctx(bank + [_c("C1", "100n", "COM", far)])), [])
        # A cap to a signal is no bypass, and two resistors are no bank
        self.assertEqual(len(_pairs(_ctx(bank + [_c("C1", "100n", "COM", "X")]))), 3)
        self.assertEqual(len(_pairs(_ctx(bank[:2] + [_c("C1", "100n", "COM", "GND")]))), 2)

    def test_resistor_that_differs_from_the_bank_keeps_its_filter(self):
        bank = [_r(f"R{i}", "4k7", "COM", f"LINE{i}") for i in range(1, 4)]
        ctx = _ctx(bank + [_r("R9", "100", "SIG", "COM"), _c("C1", "100n", "COM", "GND")])
        self.assertEqual(_pairs(ctx), [("R9", "C1")])

    def test_resistors_without_a_readable_value_are_no_bank(self):
        for value in ("DNP", "?", ""):
            with self.subTest(value=value):
                ctx = _ctx([_r("R1", "4k7", "SIG", "NODE"), _r("R2", value, "NODE", "A"), _r("R3", value, "NODE", "B"),
                            _c("C1", "100n", "NODE", "GND")])
                self.assertEqual(_pairs(ctx), [("R1", "C1")])

    def test_split_termination_across_one_part(self):
        def pairs(value="60R4", pins=()):
            parts = [_r("R1", value, "CANH", "MID"), _r("R2", value, "MID", "CANL"), _c("C1", "4n7", "MID", "GND")]
            return _pairs(_ctx(parts, pins))
        bus = [("U1", "ic", "7", "CANH", "CANH", "bidirectional"), ("U1", "ic", "6", "CANL", "CANL", "bidirectional")]
        both = [("R1", "C1"), ("R2", "C1")]
        self.assertEqual(pairs(pins=bus), [])
        self.assertEqual(pairs(), both)
        self.assertEqual(pairs(value="10k", pins=bus), both)
        self.assertEqual(pairs(pins=bus + [_in("MID", ref="U4")]), both)


if __name__ == "__main__":
    unittest.main()
