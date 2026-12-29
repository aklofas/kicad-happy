"""PP-001 on a supply pin fed through a diode, a transistor's channel or a selector jumper."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_core.netquery import build_ref_pins
from kicad_types import build_analysis_context
import signal_detectors
from signal_detectors import audit_power_pin_dc_paths


def _part(ref, kind, value, *pins, **fields):
    """A part whose pins are (net, name) or (net, name, type), numbered from 1."""
    comp = {"reference": ref, "type": kind, "value": value, "lib_id": "", **fields}
    return comp, [(ref, str(i), p[1], p[2] if len(p) > 2 else "passive", p[0]) for i, p in enumerate(pins, 1)]


def _conn(ref, *nets):
    return _part(ref, "connector", "Conn", *[(n, f"Pin_{i}") for i, n in enumerate(nets, 1)])


def _diode(ref, anode, cathode, value="BAT60A", lib_id="Device:D_Schottky", **fields):
    return _part(ref, "diode", value, (cathode, "K"), (anode, "A"), lib_id=lib_id, **fields)


def _two(ref, kind, value, a, b):
    return _part(ref, kind, value, (a, ""), (b, ""))


def _cap(ref, a, b="GND"):
    return _two(ref, "capacitor", "10u", a, b)


def _fuse(ref, a, b):
    return _two(ref, "fuse", "500mA", a, b)


def _resistor(ref, a, b, value):
    return _two(ref, "resistor", value, a, b)


def _fet(ref, drain, source, gate="GATE", **fields):
    return _part(ref, "transistor", "AO3401A", (gate, "G"), (source, "S"), (drain, "D"), **fields)


def _ic(ref, net, pin="VIN", *more, value="RTC"):
    return _part(ref, "ic", value, (net, pin, "power_in"), *more)


def _context(parts, labels=None, flagged=(), alone=False):
    """A net named +... / -... or GND gets a power symbol, unless *labels* gives it a label of
    that type instead."""
    labels, nets = labels or {}, {}
    for _comp, pins in parts:
        for ref, number, name, kind, net in pins:
            nets.setdefault(net, {"name": net, "point_count": 0, "no_connect": False,
                                  "has_pwr_flag": net in flagged, "labels": [], "pins": []})["pins"].append(
                {"component": ref, "pin_number": number, "pin_name": name, "pin_type": kind})
    for i, (net, info) in enumerate(nets.items()):
        if net in labels:
            info["labels"].append({"name": net, "type": labels[net]})
        elif net[0] in "+-" or net == "GND":
            info["pins"].append({"component": f"#PWR{i}", "pin_number": "1", "pin_name": net, "pin_type": "power_in"})
    ctx = build_analysis_context([comp for comp, _pins in parts], nets, {})
    ctx.standalone_sheet = alone
    return ctx


def _reported(parts, regulators=None, jumpers=None, **kw):
    """The pins PP-001 reports."""
    found = audit_power_pin_dc_paths(_context(parts, **kw), solder_jumpers=jumpers, power_regulators=regulators)
    return sorted(f["pins"][0].split(" ")[0] for f in found if f["rule_id"] == "PP-001")


RAIL = "OR_5V"
J5 = _conn("J1", "+5V", "GND")
J12 = _conn("J1", "+12V", "GND")
J5_IN = _conn("J1", "+5V_IN", "GND")
J_NEG = _conn("J1", "-5V", "GND")
J_AUX = _conn("J1", "VAUX", "GND")
CIN = _cap("C1", RAIL)
LDO = _part("U2", "ic", "AMS1117-5.0", ("GND", "GND", "power_in"), ("+5V", "VO", "power_out"), ("+12V", "VI", "power_in"))

# What feeds the converter's input rail, and the PP-001 count: (three-pin symbol, full symbol)
# without a PWR_FLAG on the rail, then the same with one. A flag beside a part that can bring
# DC in counts as the source, also when that part is a wrong one.
SILENT, REPORTED = (0, 0, 0, 0), (1, 1, 1, 1)
UNLESS_FLAGGED = (1, 1, 0, 0)
CASES = {
    "fed: diode from a rail": ([J5, _diode("D1", "+5V", RAIL), CIN], SILENT),
    "fed: two diodes from two rails": (
        [J5, _conn("J2", "VBUS", "GND"), _diode("D1", "+5V", RAIL), _diode("D2", "VBUS", RAIL), CIN], SILENT),
    "fed: a fuse before the diode": ([J5_IN, _fuse("F1", "+5V_IN", "N_A"), _diode("D1", "N_A", RAIL), CIN], SILENT),
    "fed: diode from a regulator output": (
        [J12, _cap("C4", "+12V"), LDO, _cap("C3", "+5V"), _diode("D1", "+5V", RAIL), CIN], SILENT),
    "fed: two diodes in series": ([J5_IN, _diode("D2", "+5V_IN", "+5V_B"), _diode("D1", "+5V_B", RAIL), CIN], SILENT),
    "diode missing": ([J5, CIN], REPORTED),
    "diode reversed": ([J5, _diode("D1", RAIL, "+5V"), CIN], UNLESS_FLAGGED),
    "series capacitor": ([J5, _cap("C5", "+5V", RAIL), CIN], REPORTED),
    "anode on ground": ([J5, _diode("D1", "GND", RAIL), CIN], UNLESS_FLAGGED),
    "anode on a negative rail": ([J_NEG, _diode("D1", "-5V", RAIL), CIN], UNLESS_FLAGGED),
    "anode on ground through a fuse": ([J5, _fuse("F1", "GND", "N_A"), _diode("D1", "N_A", RAIL), CIN], UNLESS_FLAGGED),
    "anode on a negative rail through a fuse": (
        [J_NEG, _fuse("F1", "-5V", "N_A"), _diode("D1", "N_A", RAIL), CIN], UNLESS_FLAGGED),
    "TVS clamp only": ([J5, _diode("D1", "GND", RAIL, "SMAJ5.0A", "Device:D_TVS"), CIN], UNLESS_FLAGGED),
    "zener clamp only": ([J5, _diode("D1", "GND", RAIL, "BZX84C5V6", "Device:D_Zener"), CIN], UNLESS_FLAGGED),
    "bleed resistor only": ([J5, _resistor("R9", RAIL, "GND", "100k"), CIN], UNLESS_FLAGGED),
    # The full symbol types its output, so the diode from it is known to come from the part itself.
    "bypass diode from the part's own output": ([J5, _diode("D1", "+3V3", RAIL), CIN], (0, 1, 0, 0)),
    # The far net is a rail by its name: whether that rail has a source is RS-001's question.
    "anode on a named net": ([J_AUX, _diode("D1", "+5V", RAIL), CIN], SILENT),
    "second diode reversed behind a named net": (
        [J5_IN, _diode("D2", "+5V_B", "+5V_IN"), _diode("D1", "+5V_B", RAIL), CIN], SILENT),
}


def _converter(vin, full, en=None):
    """A buck converter: EN, GND and VIN, or also SW and FB with the output parts."""
    pins = [(en or vin, "EN", "input"), ("GND", "GND", "power_in"), (vin, "VIN", "power_in")]
    if not full:
        return [_part("U1", "ic", "TLV62569DBV", *pins)], []
    return ([_part("U1", "ic", "TLV62569DBV", *pins, ("SW", "SW", "power_out"), ("FB", "FB", "input")),
             _two("L1", "inductor", "2.2u", "SW", "+3V3"), _cap("C2", "+3V3"),
             _resistor("R1", "+3V3", "FB", "450k"), _resistor("R2", "FB", "GND", "100k")],
            [{"ref": "U1", "output_rail": "+3V3", "sw_net": "SW"}])


class DiodeFeedCases(unittest.TestCase):
    """A converter's input rail behind a diode: two forms of the symbol, with and without a flag."""

    def _counts(self, parts, *, vin=RAIL, en=None, flag_also=(), **kw):
        counts = []
        for flagged in ((), (vin,)):
            for full in (False, True):
                own, regulators = _converter(vin, full, en)
                if any(comp["reference"] == "U2" for comp, _pins in parts):
                    regulators = regulators + [{"ref": "U2", "output_rail": "+5V"}]
                counts.append(len(_reported(parts + own, regulators, flagged=(*flagged, *flag_also), **kw)))
        return tuple(counts)

    def test_cases(self):
        for name, (parts, expected) in CASES.items():
            with self.subTest(name):
                self.assertEqual(self._counts(parts), expected)

    def test_the_rail_under_test_carries_a_global_label(self):
        for name in ("fed: diode from a rail", "diode missing"):
            with self.subTest(name):
                parts, expected = CASES[name]
                # A flag beside a label counts as a source.
                self.assertEqual(self._counts(parts, labels={RAIL: "global_label"}), (*expected[:2], 0, 0))

    def test_enable_behind_a_resistor(self):
        # The rail is known by its pins alone and is not AC-coupled: no PP-001 at any time.
        parts = [J5, _diode("D1", "+5V", RAIL), CIN, _resistor("R9", RAIL, "EN", "100k")]
        self.assertEqual(self._counts(parts, en="EN"), SILENT)

    def test_flagged_nets_behind_the_diode(self):
        # A flagged named net is a rail; a net whose only part is the diode is none, flag or not.
        for anode, expected in (("+5V_B", SILENT), ("N_A", UNLESS_FLAGGED)):
            with self.subTest(anode):
                self.assertEqual(self._counts([J_AUX, _diode("D1", anode, RAIL), CIN], flag_also=(anode,)), expected)
        for name in ("fed: two diodes in series", "second diode reversed behind a named net"):
            with self.subTest(name):
                self.assertEqual(self._counts(CASES[name][0], flag_also=("+5V_B",)), SILENT)

    def test_rails_with_a_capacitor_only(self):
        self.assertEqual(self._counts([J5, _cap("C1", "+5V_AUX")], vin="+5V_AUX"), SILENT)
        self.assertEqual(self._counts([J5, _cap("C1", "AUX_SUP")], vin="AUX_SUP", en="+5V"), SILENT)
        coupled = [J5, _cap("C1", "AUX_SUP"), _cap("C5", "+5V", "AUX_SUP")]
        self.assertEqual(self._counts(coupled, vin="AUX_SUP", en="+5V"), UNLESS_FLAGGED)


# A logic input keeps the pin's net from being a rail by its pins alone.
LOGIC = _part("U9", "ic", "74HC74", ("N_U1", "D", "input"))


def _pin(*parts, pin="VIN", value="RTC", **kw):
    """The PP-001 count of U1's supply pin on N_U1, decoupled by C1."""
    return len(_reported([_ic("U1", "N_U1", pin, value=value), _cap("C1", "N_U1"), LOGIC, *parts], **kw))


class DiodeDirection(unittest.TestCase):
    def test_a_negative_pin_is_fed_against_the_positive_direction(self):
        for name in ("V-", "VEE", "AVEE", "-VS", "VS-", "VCC-", "VNEG"):
            with self.subTest(name):
                self.assertEqual(_pin(_diode("D1", "N_U1", "-12V"), pin=name), 0)
                self.assertEqual(_pin(_diode("D1", "-12V", "N_U1"), pin=name), 1)

    def test_a_rail_of_the_other_polarity_feeds_nothing(self):
        self.assertEqual(_pin(_diode("D1", "N_U1", "+12V"), pin="V-"), 1)
        for rail in ("-12V", "VEE", "V_NEG"):
            with self.subTest(rail):
                self.assertEqual(_pin(_diode("D1", rail, "N_U1")), 1)

    def test_the_input_of_a_negative_regulator_is_a_negative_pin(self):
        for value in ("LM337", "L7912", "79L05", "LT3015", "TPS7A3001"):
            with self.subTest(value):
                self.assertEqual(_pin(_diode("D1", "N_U1", "-12V"), pin="VI", value=value), 0)
                self.assertEqual(_pin(_diode("D1", "-12V", "N_U1"), pin="VI", value=value), 1)
        for value in ("LM317", "L7812", "L7983"):
            with self.subTest(value):
                self.assertEqual(_pin(_diode("D1", "+12V", "N_U1"), pin="VI", value=value), 0)

    def test_a_ground_pin_reaches_ground_through_a_forward_diode(self):
        self.assertEqual(_pin(_diode("D1", "N_U1", "GND"), pin="GND"), 0)
        self.assertEqual(_pin(_diode("D1", "GND", "N_U1"), pin="GND"), 1)

    def test_a_zener_in_series_drops_the_supply(self):
        zener = dict(value="BZX84C3V0", lib_id="Device:D_Zener")
        self.assertEqual(_pin(_diode("D1", "N_U1", "+12V", **zener)), 0)
        self.assertEqual(_pin(_diode("D1", "-12V", "N_U1", **zener), pin="V-"), 0)

    def test_a_tvs_from_a_supply_is_no_feed(self):
        for ends in (("N_U1", "+12V"), ("+12V", "N_U1")):
            with self.subTest(ends):
                self.assertEqual(_pin(_diode("D1", *ends, "SMBJ58A", "Device:D_Zener")), 1)


class DiodeParts(unittest.TestCase):
    def test_a_connector_net_behind_the_diode_is_a_supply(self):
        self.assertEqual(_pin(_diode("D1", "N_IN", "N_U1"), _conn("J1", "N_IN")), 0)
        self.assertEqual(_pin(_diode("D1", "N_IN", "N_U1")), 1)

    def test_an_unfitted_diode_does_not_feed(self):
        self.assertEqual(_pin(_diode("D1", "+5V", "N_U1", dnp=True)), 1)

    def test_a_diode_with_unknown_ends_does_not_feed(self):
        self.assertEqual(_pin(_two("D1", "diode", "D", "+5V", "N_U1")), 1)
        for source in ("builtin", "snapped_to_wire"):
            with self.subTest(source):
                self.assertEqual(_pin(_diode("D1", "+5V", "N_U1", _pin_source=source)), 1)

    def test_an_led_does_not_feed(self):
        comp, pins = _diode("D1", "+5V", "N_U1", "RED")
        self.assertEqual(_pin(({**comp, "type": "led"}, pins)), 1)

    def test_a_common_cathode_pair(self):
        named = _part("D1", "diode", "BAT54C", ("N_X", "A1"), ("+5V", "A2"), ("N_U1", "K"))
        self.assertEqual(_pin(named), 0)
        unnamed = _part("D1", "diode", "BAT54C", ("N_X", ""), ("+5V", ""), ("N_U1", ""))
        self.assertEqual(_pin(unnamed), 0)
        self.assertEqual(_pin(_part("D1", "diode", "BAT54S", ("N_X", ""), ("+5V", ""), ("N_U1", ""))), 1)

    def test_a_dual_diode_is_read_diode_by_diode(self):
        dual = lambda first, second: _part("D1", "diode", "BAS40-07", (first, "A1"), (second, "A2"),
                                           ("N_X", "K2"), ("N_U1", "K1"))
        self.assertEqual(_pin(dual("+5V", "N_Y")), 0)
        self.assertEqual(_pin(dual("N_Y", "+5V")), 1)

    def test_a_series_pair_that_clamps_a_connector_signal_does_not_feed(self):
        clamp = _part("D1", "diode", "BAT54S", ("GND", "A"), ("N_U1", "K"), ("SIG", "COM"))
        self.assertEqual(_pin(clamp, _conn("J1", "SIG")), 1)

    def test_a_rectifier_bridge(self):
        for plus, ac in (("+", "~"), ("+", "")):
            bridge = _part("D1", "diode", "DB107", ("AC1", ac), ("AC2", ac), ("N_U1", plus), ("N_NEG", "-"))
            with self.subTest(ac):
                self.assertEqual(_pin(bridge, _conn("J1", "AC1", "AC2")), 0)
                self.assertEqual(_pin(bridge, _part("T1", "transformer", "6V", ("AC1", "SA"), ("AC2", "SB"))), 0)
                self.assertEqual(_pin(bridge), 1)
        # The negative output feeds a negative regulator, not a positive pin.
        minus = _part("D1", "diode", "DB107", ("AC1", "~"), ("AC2", "~"), ("N_POS", "+"), ("N_U1", "-"))
        self.assertEqual(_pin(minus, _conn("J1", "AC1"), pin="VI", value="LM337"), 0)
        self.assertEqual(_pin(minus, _conn("J1", "AC1")), 1)

    def test_a_rectifier_on_a_transformer_winding(self):
        winding = _part("T1", "transformer", "6V", ("N_SEC", "SA"), ("GND", "SB"))
        self.assertEqual(_pin(_diode("D1", "N_SEC", "N_U1"), winding), 0)
        self.assertEqual(_pin(_diode("D1", "N_U1", "N_SEC"), winding), 1)

    def test_the_part_s_own_output_does_not_feed_its_input(self):
        own = _part("U1", "ic", "LM7805", ("N_U1", "VI", "power_in"), ("+5V", "VO", "power_out"))
        for back in (_diode("D1", "+5V", "N_U1"), _fet("Q1", "+5V", "N_U1")):
            with self.subTest(back[0]["type"]):
                self.assertEqual(_reported([own, _cap("C1", "N_U1"), LOGIC, back]), ["U1.1"])


class TransistorChannel(unittest.TestCase):
    def test_a_fet_or_bipolar_channel_to_a_rail_or_connector_feeds_the_pin(self):
        self.assertEqual(_pin(_fet("Q1", "+12V", "N_U1")), 0)
        self.assertEqual(_pin(_fet("Q1", "N_U1", "+12V")), 0)
        self.assertEqual(_pin(_fet("Q1", "N_BAT", "N_U1"), _conn("J1", "N_BAT")), 0)
        npn = _part("Q1", "transistor", "BC847", ("N_B", "B"), ("+12V", "C"), ("N_U1", "E"))
        self.assertEqual(_pin(npn), 0)
        named = _part("Q1", "transistor", "SI4435", ("N_G", "GATE"), ("+12V", "SOURCE"), ("N_U1", "DRAIN"))
        self.assertEqual(_pin(named), 0)

    def test_the_far_net_must_be_a_supply(self):
        self.assertEqual(_pin(_fet("Q1", "N_FAR", "N_U1")), 1)
        self.assertEqual(_pin(_fet("Q1", "N_U1", "GND")), 1)
        self.assertEqual(_pin(_fet("Q1", "-12V", "N_U1")), 1)
        self.assertEqual(_pin(_fet("Q1", "-12V", "N_U1"), pin="V-"), 0)

    def test_the_gate_brings_no_supply(self):
        self.assertEqual(_pin(_fet("Q1", "N_FAR", "N_U1", gate="+12V")), 1)
        self.assertEqual(_pin(_fet("Q1", "+12V", "N_FAR", gate="N_U1")), 1)

    def test_an_unfitted_transistor_does_not_feed(self):
        self.assertEqual(_pin(_fet("Q1", "+12V", "N_U1", dnp=True)), 1)

    def test_a_dual_transistor_is_read_channel_by_channel(self):
        dual = lambda first, second: _part("Q1", "transistor", "SI4925", ("N_U1", "D1"), (first, "S1"), ("N_G1", "G1"),
                                           ("N_X", "D2"), (second, "S2"), ("N_G2", "G2"))
        self.assertEqual(_pin(dual("+12V", "N_Y")), 0)
        self.assertEqual(_pin(dual("N_Y", "+12V")), 1)

    def test_a_ground_pin_reaches_ground_through_a_low_side_switch(self):
        self.assertEqual(_pin(_fet("Q1", "N_U1", "GND"), pin="VSS"), 0)

    def test_a_high_side_return_or_switch_node_pin_is_not_fed_by_a_transistor(self):
        for name in ("HS", "HSA", "SW", "PH"):
            with self.subTest(name):
                self.assertEqual(_pin(_fet("Q1", "+12V", "N_U1"), pin=name), 1)

    def test_a_load_of_an_unfed_net_does_not_feed_it(self):
        # The P-channel FET switches the net to the converter's own inductor.
        load = [_fet("Q1", "N_L", "N_U1"), _two("L1", "inductor", "4.7u", "N_L", "N_SW")]
        self.assertEqual(_pin(*load), 1)

    def test_channel_nets_helper(self):
        nets = lambda comp_pins, net: signal_detectors._transistor_channel_nets(
            ctx := _context([comp_pins]), comp_pins[0]["reference"], net, build_ref_pins(ctx.nets))
        self.assertEqual(nets(_fet("Q1", "N_D", "N_S"), "N_D"), {"N_S"})
        self.assertEqual(nets(_fet("Q1", "N_D", "N_S"), "N_S"), {"N_D"})
        self.assertEqual(nets(_fet("Q1", "N_D", "N_S"), "GATE"), set())
        self.assertEqual(nets(_fet("Q1", "N_D", "N_S", dnp=True), "N_D"), set())
        self.assertEqual(nets(_diode("D1", "N_D", "N_S"), "N_D"), set())
        # Two drains are not joined by the channel.
        self.assertEqual(nets(_part("Q1", "transistor", "X", ("N_1", "D"), ("N_2", "D"), ("N_S", "S")), "N_1"), {"N_S"})


class SupplyLabelBehindASeriesPart(unittest.TestCase):
    """A label that brings the supply into a sheet read alone, before a diode or a transistor."""

    def test_a_label_behind_a_diode_or_a_transistor_feeds_the_pin(self):
        for part in (_diode("D1", "CORE", "N_U1"), _fet("Q1", "CORE", "N_U1")):
            for kind in ("hierarchical_label", "global_label"):
                with self.subTest(part=part[0]["type"], kind=kind):
                    self.assertEqual(_pin(part, labels={"CORE": kind}, alone=True), 0)
                    self.assertEqual(_pin(part, labels={"CORE": kind}), 1)
            with self.subTest(part=part[0]["type"], kind="label"):
                self.assertEqual(_pin(part, labels={"CORE": "label"}, alone=True), 1)

    def test_a_label_behind_a_reversed_diode_does_not(self):
        self.assertEqual(_pin(_diode("D1", "N_U1", "CORE"), labels={"CORE": "global_label"}, alone=True), 1)


class SelectorJumper(unittest.TestCase):
    def _jumper(self, *nets, state="unknown", **fields):
        part = _part("JP1", "jumper", "JUMPER", *[(n, str(i)) for i, n in enumerate(nets, 1)], **fields)
        return _pin(part, jumpers=[{"reference": "JP1", "nets": list(nets), "default_state": state}])

    def test_a_three_pad_selector_from_a_supply_feeds_the_pin(self):
        self.assertEqual(self._jumper("+24V", "N_U1", "N_X"), 0)

    def test_a_selector_known_open_between_nets_that_are_no_supply_or_unfitted_does_not(self):
        self.assertEqual(self._jumper("+24V", "N_U1", "N_X", state="open"), 1)
        self.assertEqual(self._jumper("N_Y", "N_U1", "N_X"), 1)
        self.assertEqual(self._jumper("GND", "N_U1", "N_X"), 1)
        self.assertEqual(self._jumper("+24V", "N_U1", "N_X", dnp=True), 1)

    def test_a_two_pad_jumper_of_unknown_state_does_not(self):
        self.assertEqual(self._jumper("+24V", "N_U1"), 1)


if __name__ == "__main__":
    unittest.main()
