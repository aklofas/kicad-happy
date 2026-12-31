"""Protective earth and chassis (``Earth``, ``PE``, ``CHASSIS``) are no supply. They are the circuit
ground only in a design with no other ground, where a part's ground pin sits on them. A clamp to
them protects its line. Anywhere else an Earth net is no signal: not at a part's pin or a connector, in
a key matrix, between two supplies, in a circuit of parts or on a board, where its pour is a
reference plane."""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from detector_helpers import is_protection_part  # noqa: E402
from domain_detectors import (  # noqa: E402
    _wired_to, audit_connector_ground_distribution, audit_esd_protection, audit_led_circuits,
    build_power_sequencing_graph, detect_adc_circuits, detect_audio_circuits, detect_buzzer_speakers,
    detect_clock_distribution, detect_ethernet_interfaces, detect_hdmi_dvi_interfaces, detect_headphone_jack,
    detect_key_matrices, detect_led_driver_ics, detect_level_shifters, detect_memory_interfaces,
    detect_motor_drivers, detect_rf_chains, detect_rf_matching, is_single_supply_lvc,
)
from kicad_core.netnames import is_power_net_name  # noqa: E402
from pcb.pipeline import analyze_pcb  # noqa: E402
from pcb.routing import analyze_current_capacity  # noqa: E402
from schematic.ic_analysis import identify_subcircuits  # noqa: E402
from schematic.net_analysis import (  # noqa: E402
    _detect_cross_domain_signals, _detect_i2c_buses, _detect_spi_buses, _map_power_domains,
)
from schematic.system_analyses import (  # noqa: E402
    _enable_can_switch, analyze_power_sequencing, analyze_sleep_current,
)
from signal_detectors import (  # noqa: E402
    _is_bridge_leg, _led_return_resistor, audit_rail_sources, detect_crystal_circuits, detect_current_sense,
    detect_design_observations, detect_lc_filters, detect_opamp_circuits, detect_protection_devices,
    detect_rc_filters, detect_voltage_dividers, enrich_transistor_led_drivers,
)
from tools.tests.test_ground_evidence import _cap, _ctx, _part, _pin, _sym_pin, _symbol  # noqa: E402
from tools.tests.test_pcb_return_path_reference import SIG_TRACK, board, zone  # noqa: E402
from validation_detectors import (  # noqa: E402
    _parallel_strings, _unfitted_load_caps, validate_pullups, validate_spi_bus, validate_voltage_levels,
)

EARTHS = ("Earth", "Earth_Protective", "PE", "/power/CHASSIS")


def _design(earth="Earth", pin="GND", pin_type="power_in", ground=None, tie=False):
    """U1 on +5V with its ground pin on *earth*; *ground* adds a second net, *tie* joins it to
    *earth* with a net tie."""
    parts = [_symbol("#PWR01", "Earth", "power:Earth"), _cap("C1"),
             _part("U1", "ic", "X", "L:X", [("1", pin), ("2", "VCC")])]
    nets = {earth: [_sym_pin("#PWR01"), _pin("U1", "1", pin, pin_type), _pin("C1", "2", "~")],
            "+5V": [_pin("C1", "1", "~"), _pin("U1", "2", "VCC", "power_in")]}
    if ground:
        parts += [_symbol("#PWR02", ground, f"power:{ground}"), _cap("C2")]
        nets[ground] = [_sym_pin("#PWR02"), _pin("C2", "1", "~")]
        nets["+5V"].append(_pin("C2", "2", "~"))
    if tie:
        parts.append(_part("NT1", "net_tie", "NetTie_2", "Device:NetTie_2", [("1", "1"), ("2", "2")]))
        nets[earth].append(_pin("NT1", "1", "1"))
        nets[ground].append(_pin("NT1", "2", "2"))
    return _ctx(parts, nets)


class EarthIsNoSupply(unittest.TestCase):
    def test_no_rail_with_or_without_another_ground(self):
        for name in EARTHS:
            for ground in (None, "GND"):
                with self.subTest(name=name, ground=ground):
                    ctx = _design(name, ground=ground)
                    self.assertFalse(ctx.is_power_net(name))
                    self.assertNotIn(name, ctx.known_power_rails)

    def test_a_rail_set_that_lists_earth_does_not_make_it_one(self):
        self.assertFalse(is_power_net_name("Earth", {"Earth", "+5V"}))
        self.assertTrue(is_power_net_name("HV", {"Earth", "HV"}))

    def test_no_missing_source_is_reported(self):
        for ground in (None, "GND"):
            with self.subTest(ground=ground):
                nets = {n for f in audit_rail_sources(_design(ground=ground)) for n in f["nets"]}
                self.assertNotIn("Earth", nets)
                self.assertIn("+5V", nets)

    def test_not_a_rail_by_its_supply_pins_either(self):
        # A positive-ground circuit: the supply pin sits on Earth, a capacitor goes to ground.
        ctx = _ctx([_symbol("#PWR01", "Earth", "power:Earth"), _symbol("#PWR02", "GND", "power:GND"),
                    _cap("C1"), _part("U1", "ic", "X", "L:X", [("1", "VCC")])],
                   {"Earth": [_sym_pin("#PWR01"), _pin("U1", "1", "VCC", "power_in"), _pin("C1", "1", "~")],
                    "GND": [_sym_pin("#PWR02"), _pin("C1", "2", "~")]})
        self.assertFalse(ctx.is_power_net("Earth"))

    def test_no_voltage_mismatch_on_earth(self):
        parts, nets = [_symbol("#PWR01", "Earth", "power:Earth"), _symbol("#PWR02", "GND", "power:GND")], {
            "Earth": [_sym_pin("#PWR01")], "GND": [_sym_pin("#PWR02")], "+5V": [], "+3V3": [], "SIG": []}
        for ref, rail in (("U1", "+5V"), ("U2", "+3V3")):
            parts.append(_part(ref, "ic", "X", "L:X", [("1", "VCC"), ("2", "GND"), ("3", "A0"), ("4", "IO1")]))
            nets[rail].append(_pin(ref, "1", "VCC", "power_in"))
            nets["GND"].append(_pin(ref, "2", "GND", "power_in"))
            for net, num, kind in (("Earth", "3", "bidirectional"), ("SIG", "4", "bidirectional")):
                nets[net].append(_pin(ref, num, "IO" + num, kind))
        ctx = _ctx(parts, nets)
        ctx.rail_by_net.update({"+5V": 5.0, "+3V3": 3.3})
        found = [f["nets"] for f in validate_voltage_levels(ctx)]
        self.assertTrue(any("SIG" in n for n in found))
        self.assertFalse(any("Earth" in n for n in found))


class EarthAsTheCircuitGround(unittest.TestCase):
    def test_only_where_no_other_ground_exists(self):
        for name in EARTHS:
            with self.subTest(name=name):
                self.assertTrue(_design(name).is_ground(name))
                self.assertFalse(_design(name, ground="GND").is_ground(name))

    def test_a_net_tie_to_the_ground_does_not_change_that(self):
        ctx = _design(ground="GND", tie=True)
        self.assertFalse(ctx.is_ground("Earth"))
        self.assertFalse(ctx.is_power_net("Earth"))
        self.assertTrue(ctx.is_ground("GND"))

    def test_a_ground_known_only_by_its_symbol_counts_as_another(self):
        for value, lib_id in (("0", "Simulation_SPICE:0"), ("COM", "power:COM")):
            with self.subTest(value=value):
                ctx = _ctx([_symbol("#PWR01", "Earth", "power:Earth"), _symbol("#PWR02", value, lib_id),
                            _cap("C1"), _part("U1", "ic", "X", "L:X", [("1", "GND")])],
                           {"Earth": [_sym_pin("#PWR01"), _pin("U1", "1", "GND", "power_in")],
                            value: [_sym_pin("#PWR02"), _pin("C1", "1", "~")]})
                self.assertTrue(ctx.is_ground(value))
                self.assertFalse(ctx.is_ground("Earth"))

    def test_needs_a_ground_pin_of_a_part(self):
        self.assertFalse(_design(pin="SHIELD", pin_type="passive").is_ground("Earth"))
        ctx = _ctx([_symbol("#PWR01", "Earth", "power:Earth", [("1", "GND")]), _cap("C1")],
                   {"Earth": [_pin("#PWR01", "1", "GND", "power_in"), _pin("C1", "1", "~")]})
        self.assertFalse(ctx.is_ground("Earth"))


class ClampToEarth(unittest.TestCase):
    def _found(self, value, lib_id, line, clamp="Earth", typ="diode"):
        parts = [_symbol("#PWR01", "Earth", "power:Earth"), _symbol("#PWR02", "GND", "power:GND"),
                 _part("D1", typ, value, lib_id, [("1", "K"), ("2", "A")]),
                 _part("J1", "connector", "Conn", "Connector:Conn", [("1", "~"), ("2", "~")])]
        nets = {"Earth": [_sym_pin("#PWR01")], "GND": [_sym_pin("#PWR02"), _pin("J1", "2", "~")],
                line: [_pin("D1", "1", "K"), _pin("J1", "1", "~")]}
        nets[clamp].append(_pin("D1", "2", "A"))
        return [(d["type"], d["protected_net"], d["clamp_net"]) for d in detect_protection_devices(_ctx(parts, nets))]

    def test_tvs_protects_a_supply_or_a_signal(self):
        for line in ("+24V", "CANH"):
            with self.subTest(line=line):
                self.assertEqual(self._found("SMBJ30A", "Diode:SMBJ30A", line), [("diode", line, "Earth")])

    def test_varistor_protects_its_line(self):
        self.assertEqual(self._found("V275LA", "Device:Varistor", "MAINS_L", typ="varistor"),
                         [("varistor", "MAINS_L", "Earth")])

    def test_schottky_from_a_supply(self):
        self.assertEqual(self._found("SS34", "Device:D_Schottky", "+24V"),
                         [("reverse_polarity", "+24V", "Earth")])


def _with_ground(parts, nets, circuit_ground):
    """*parts* and *nets* plus an IC and its ground: Earth itself when *circuit_ground*, else a
    GND net beside Earth."""
    gnd = "Earth" if circuit_ground else "GND"
    nets = {n: list(pins) for n, pins in nets.items()}
    nets.setdefault("Earth", []).append(_sym_pin("#PWR01"))
    nets.setdefault(gnd, []).append(_pin("U1", "1", "GND", "power_in"))
    return _ctx([_symbol("#PWR01", "Earth", "power:Earth"),
                 _part("U1", "ic", "X", "L:X", [("1", "GND")]), *parts], nets)


class EarthBetweenICs(unittest.TestCase):
    def _two_supplies(self, circuit_ground):
        """U2 on +5V and U3 on +3V3, joined by SIG and by Earth."""
        parts, nets = [], {"Earth": [], "+5V": [], "+3V3": [], "SIG": []}
        for ref, rail in (("U2", "+5V"), ("U3", "+3V3")):
            parts.append(_part(ref, "ic", "X", "L:X", [("1", "VCC"), ("2", "A0"), ("3", "IO1")]))
            nets[rail].append(_pin(ref, "1", "VCC", "power_in"))
            nets["Earth"].append(_pin(ref, "2", "A0", "bidirectional"))
            nets["SIG"].append(_pin(ref, "3", "IO1", "bidirectional"))
        ctx = _with_ground(parts, nets, circuit_ground)
        ctx.rail_by_net.update({"+5V": 5.0, "+3V3": 3.3})
        return ctx

    def test_earth_is_no_signal_between_supplies(self):
        for circuit_ground in (False, True):
            with self.subTest(circuit_ground=circuit_ground):
                ctx = self._two_supplies(circuit_ground)
                domains = _map_power_domains(ctx)["ic_power_rails"]
                self.assertEqual([(e["net"], e["needs_level_shifter"])
                                  for e in _detect_cross_domain_signals(ctx, domains)], [("SIG", True)])

    def test_earth_joins_no_parts_into_a_subcircuit(self):
        for circuit_ground in (False, True):
            with self.subTest(circuit_ground=circuit_ground):
                parts = [_part("U2", "ic", "X", "L:X", [("1", "A0"), ("2", "IO1")]), _cap("C1"), _cap("C2")]
                ctx = _with_ground(parts, {"Earth": [_pin("U2", "1", "A0"), _pin("C1", "1", "~")],
                                           "SIG": [_pin("U2", "2", "IO1"), _pin("C2", "1", "~")]}, circuit_ground)
                found = {s["center_ic"]: [n["ref"] for n in s["neighbor_components"]]
                         for s in identify_subcircuits(ctx)}
                self.assertEqual(found["U2"], ["C2"])


class EarthAmongPassives(unittest.TestCase):
    """Parts that only share Earth, beside a GND, form no circuit there."""

    def _design(self, parts, nets, circuit_ground=False):
        """*parts*: (ref, type, value); *nets*: {net: ["R1.2", ...]}."""
        comps = [_part(ref, typ, value, "Device:X", [("1", "~"), ("2", "~")]) for ref, typ, value in parts]
        pins = {n: [_pin(*p.split("."), "~") for p in ps] for n, ps in nets.items()}
        return _with_ground(comps, pins, circuit_ground)

    def test_no_divider_with_its_midpoint_on_earth(self):
        ctx = self._design([("R1", "resistor", "5.1k"), ("R2", "resistor", "1M"), ("R3", "resistor", "5.1k")],
                           {"CC": ["R1.1"], "CC2": ["R3.1"], "Earth": ["R1.2", "R2.1", "R3.2", "J1.1"],
                            "GND": ["R2.2"]})
        found = detect_voltage_dividers(ctx)
        self.assertEqual(found["voltage_dividers"] + found["feedback_networks"], [])

    def test_no_filter_with_its_node_on_earth(self):
        parts = [("R1", "resistor", "10k"), ("C1", "capacitor", "100n")]
        nets = {"SIG": ["R1.1"], "Earth": ["R1.2", "C1.1"], "GND": ["C1.2"]}
        self.assertEqual(detect_rc_filters(self._design(parts, nets), []), [])
        nets = {"SIG": ["R1.1"], "OUT": ["R1.2", "C1.1"], "GND": ["C1.2"]}
        self.assertEqual(len(detect_rc_filters(self._design(parts, nets), [])), 1)

    def test_no_pull_up_to_earth_in_the_sleep_current(self):
        for net, expected in (("Earth", 0), ("SIG", 1)):
            with self.subTest(net=net):
                ctx = self._design([("R1", "resistor", "4.7k"), ("R2", "resistor", "1M")],
                                   {"+5V": ["R1.1", "R2.1"], net: ["R1.2"], "GND": ["R2.2"]})
                paths = analyze_sleep_current(ctx)["rails"]["+5V"]["current_paths"]
                self.assertEqual([p["ref"] for p in paths if p["type"] == "pull_up"], ["R1"] * expected)

    def test_a_leg_to_earth_is_no_input_of_an_op_amp(self):
        for leg, expected in (("Earth", False), ("SIG", True)):
            with self.subTest(leg=leg):
                amp = _part("U2", "ic", "LM358", "Amplifier_Operational:LM358",
                            [("1", "~"), ("2", "-"), ("3", "+"), ("8", "V+"), ("4", "V-")])
                resistors = [_part(ref, "resistor", value, "Device:R", [("1", "~"), ("2", "~")])
                             for ref, value in (("R1", "10k"), ("R2", "14k"))]
                nets = {"IN": [_pin("U2", "3", "+", "input")],
                        "FB": [_pin("U2", "2", "-", "input"), _pin("R1", "1", "~"), _pin("R2", "1", "~")],
                        "OUT": [_pin("U2", "1", "~", "output"), _pin("R2", "2", "~")],
                        "+5V": [_pin("U2", "8", "V+", "power_in")], "GND": [_pin("U2", "4", "V-", "power_in")],
                        leg: [_pin("R1", "2", "~")]}
                found = detect_opamp_circuits(_with_ground([amp, *resistors], nets, False))
                self.assertEqual([c["configuration"] == "inverting" for c in found], [expected])

    def test_an_ic_on_earth_does_not_drive_the_led(self):
        for circuit_ground in (False, True):
            with self.subTest(circuit_ground=circuit_ground):
                parts = [_part("D1", "led", "LED", "Device:LED", [("1", "K"), ("2", "A")]),
                         _part("R1", "resistor", "1k", "Device:R", [("1", "~"), ("2", "~")]),
                         _part("U2", "ic", "Y", "L:Y", [("1", "A0")])]
                nets = {"Earth": [_pin("U2", "1", "A0"), _pin("D1", "1", "K")],
                        "LED_A": [_pin("D1", "2", "A"), _pin("R1", "2", "~")], "+5V": [_pin("R1", "1", "~")]}
                found = audit_led_circuits(_with_ground(parts, nets, circuit_ground), [])
                self.assertEqual([(c["drive_method"], c.get("driver_source")) for c in found],
                                 [("resistor_limited", None)])

    def test_one_pin_on_earth_is_no_loose_signal(self):
        # PE carries no earth symbol here: it may be a logic line
        for net, expected in (("Earth", False), ("PE", True), ("SIG", True)):
            with self.subTest(net=net):
                ctx = _with_ground([_part("U2", "ic", "Y", "L:Y", [("1", "A0")])],
                                   {net: [_pin("U2", "1", "A0")]}, False)
                found = [f for f in detect_design_observations(ctx, {}) if f["summary"].startswith("Single-pin")]
                self.assertEqual(any(net in f["nets"] for f in found), expected)


class EarthOnAPart(unittest.TestCase):
    """A part's pin strapped to Earth, or two parts that share it, is read the same beside a GND
    as where Earth is the circuit ground; on a signal net the same parts read otherwise."""

    def _check(self, parts, nets, read, expected):
        """*parts*: ``_part`` records or (ref, type, value) of two-pin parts. *nets*: {net: ["U2.1.CS.input", ...]};
        E is the net under test."""
        parts = [_part(*p, "Device:X", [("1", "~"), ("2", "~")]) if isinstance(p, tuple) else p for p in parts]
        for net, circuit_ground in (("Earth", False), ("Earth", True), ("SIG", False)):
            with self.subTest(net=net, circuit_ground=circuit_ground):
                made = {"Earth": []}
                for name, pins in nets.items():
                    name = net if name == "E" else "Earth" if name == "GND" and circuit_ground else name
                    made.setdefault(name, []).extend(_pin(*(p.split(".") + ["~"])[:4]) for p in pins)
                found = read(_with_ground(parts, made, circuit_ground), net)
                (self.assertNotEqual if net == "SIG" else self.assertEqual)(found, expected)

    def test_spi_chip_select(self):
        flash = _part("U2", "ic", "W25Q128", "Memory_Flash:W25Q128JVS", [("1", "CS"), ("8", "VCC")])
        self._check([flash], {"E": ["U2.1.CS.input"], "+3V3": ["U2.8.VCC.power_in"]},
                    lambda ctx, _: [f["rule_id"] for f in validate_spi_bus(ctx)], [])

    def test_lc_filter_node(self):
        self._check([("L1", "inductor", "10uH"), ("C1", "capacitor", "100n")],
                    {"IN": ["L1.1"], "E": ["L1.2", "C1.1"], "GND": ["C1.2"]},
                    lambda ctx, _: [f["shared_net"] for f in detect_lc_filters(ctx)], [])

    def test_rf_matching(self):
        jack = _part("J2", "connector", "U.FL", "Connector:U.FL", [("1", "In"), ("2", "Ext")])
        # parts on the shield alone, then a shunt whose Earth end carries other parts
        self._check([jack, ("C1", "capacitor", "10p"), ("L1", "inductor", "3n3")],
                    {"RF": ["J2.1.In"], "E": ["J2.2.Ext", "C1.1", "L1.1"], "X": ["C1.2"], "Y": ["L1.2"]},
                    lambda ctx, _: len(detect_rf_matching(ctx)), 0)
        self._check([jack, ("C1", "capacitor", "10p"), ("L1", "inductor", "3n3"), ("C2", "capacitor", "10p")],
                    {"RF": ["J2.1.In", "C1.1", "L1.1"], "E": ["C1.2", "C2.1"], "OUT": ["L1.2"], "X": ["C2.2"]},
                    lambda ctx, _: [len(m["components"]) for m in detect_rf_matching(ctx)], [2])

    def test_rf_chain(self):
        parts = [_part("U2", "ic", "SX1278", "RF:SX1278", [("1", "GND")]),
                 _part("U3", "ic", "PE4259", "RF_Switch:PE4259", [("1", "GND")])]
        self._check(parts, {"E": ["U2.1.GND", "U3.1.GND"]},
                    lambda ctx, _: [len(c["connections"]) for c in detect_rf_chains(ctx)], [0])

    def test_memory_and_processor(self):
        parts = [_part("U2", "ic", "W25Q128", "Memory_Flash:W25Q128JVS", [("4", "GND")]),
                 _part("U3", "ic", "STM32F103", "MCU_ST:STM32F103", [("1", "VSS")])]
        self._check(parts, {"E": ["U2.4.GND.power_in", "U3.1.VSS.power_in"]},
                    lambda ctx, _: len(detect_memory_interfaces(ctx)), 0)

    def test_level_shifter_channels(self):
        shifter = _part("U2", "ic", "TXB0104", "Logic_LevelTranslator:TXB0104D",
                        [("1", "VCCA"), ("2", "A1"), ("3", "A2"), ("13", "B1"), ("14", "VCCB")])
        self._check([shifter], {"+3V3": ["U2.1.VCCA.power_in"], "+5V": ["U2.14.VCCB.power_in"],
                                "A": ["U2.2.A1"], "E": ["U2.3.A2"], "B": ["U2.13.B1"]},
                    lambda ctx, _: [s["shifted_nets"] for s in detect_level_shifters(ctx)], [["A", "B"]])

    def test_unused_buffer_input(self):
        buffer = _part("U2", "ic", "SN74LVC245", "74xx:SN74LVC245", [("1", "A1"), ("3", "VCC")])
        self._check([buffer, ("R1", "resistor", "10k")],
                    {"E": ["U2.1.A1.input", "R1.1"], "+5V": ["R1.2"], "+3V3": ["U2.3.VCC.power_in"]},
                    lambda ctx, _: is_single_supply_lvc(ctx, buffer), True)

    def test_adc_reference_and_input(self):
        ref = _part("U2", "ic", "LM4040", "Reference_Voltage:LM4040DBZ-3", [("2", "A"), ("1", "K")])
        self._check([ref], {"E": ["U2.2.A"], "REF": ["U2.1.K"]},
                    lambda ctx, _: [a["output_net"] for a in detect_adc_circuits(ctx, [], [])], ["REF"])
        adc = _part("U2", "ic", "ADS1115", "Analog_ADC:ADS1115", [("1", "AIN0"), ("2", "AIN1")])
        self._check([adc], {"E": ["U2.1.AIN0"], "A": ["U2.2.AIN1"]},
                    lambda ctx, _: [a["input_channels"] for a in detect_adc_circuits(ctx, [], [])], [["AIN1"]])

    def _amp(self, parts, nets, key, expected):
        amp = _part("U2", "ic", "LM358", "Amplifier_Operational:LM358",
                    [("1", "~"), ("2", "-"), ("3", "+"), ("8", "V+"), ("4", "V-")])
        nets = {"OUT": ["U2.1.~.output"], "+5V": ["U2.8.V+.power_in"], "GND": ["U2.4.V-.power_in"], **nets}
        self._check([amp, *parts], nets, lambda ctx, _: [c.get(key) for c in detect_opamp_circuits(ctx)], expected)

    def test_op_amp_input(self):
        parts = [("R1", "resistor", "1k"), ("R2", "resistor", "10k"), ("C1", "capacitor", "100n")]
        nets = {"FB": ["U2.2.-.input", "R1.1", "R2.1"], "OUT": ["U2.1.~.output", "R2.2"],
                "GND": ["U2.4.V-.power_in", "R1.2"]}
        self._amp(parts[:2], {**nets, "E": ["U2.3.+.input"]}, "gain", [None])
        nets["GND"].append("C1.2")
        self._amp(parts, {**nets, "E": ["U2.3.+.input", "C1.1"]}, "warnings", [None])

    def test_op_amp_leg_with_three_ends(self):
        leg = _part("R1", "resistor", "1k", "Device:X", [("1", "~"), ("2", "~"), ("3", "~")])
        self._amp([leg, ("R2", "resistor", "10k")],
                  {"IN": ["U2.3.+.input"], "FB": ["U2.2.-.input", "R1.1", "R2.1"],
                   "OUT": ["U2.1.~.output", "R2.2"], "S": ["R1.2"], "E": ["R1.3"]}, "configuration", ["unknown"])

    def test_op_amp_loop(self):
        self._amp([("R1", "resistor", "1k"), ("R3", "resistor", "10k"), ("R4", "resistor", "10k")],
                  {"IN": ["U2.3.+.input"], "FB": ["U2.2.-.input", "R1.1", "R4.1"],
                   "OUT": ["U2.1.~.output", "R3.1"], "E": ["R3.2", "R4.2"], "GND": ["U2.4.V-.power_in", "R1.2"]},
                  "configuration", ["comparator_or_open_loop"])

    def test_differential_amplifier_input(self):
        amp = _part("U2", "ic", "THS4521", "Amplifier_Difference:THS4521",
                    [("1", "IN-"), ("2", "VOCM"), ("4", "VOUT+"), ("5", "VOUT-")])
        parts = [amp, *(_part(ref, typ, value, "Device:X", [("1", "~"), ("2", "~")])
                        for ref, typ, value in (("R2", "resistor", "10k"), ("C1", "capacitor", "100n")))]
        nets = {"OP": [_pin("U2", "4", "VOUT+", "output")], "OM": [_pin("U2", "5", "VOUT-", "output")],
                "CM": [_pin("U2", "2", "VOCM")], "MID": [_pin("R2", "1", "~"), _pin("C1", "1", "~")],
                "GND": [_pin("C1", "2", "~")]}
        # an input on Earth makes no loop resistor of R2, which stays a filter's
        for net, expected in (("Earth", 1), ("SIG", 0)):
            with self.subTest(net=net):
                ctx = _with_ground(parts, {**nets, net: [_pin("U2", "1", "IN-", "input"), _pin("R2", "2", "~")]}, False)
                self.assertEqual(len(detect_rc_filters(ctx, [])), expected)

    def test_ethernet_termination_and_walk(self):
        phy = _part("U2", "ic", "LAN8720A", "Interface_Ethernet:LAN8720A", [("1", "TXP")])
        mags = [_part(ref, "transformer", "HX1188", "Transformer:HX1188", [("1", "TD+"), ("3", "SH")])
                for ref in ("T1", "T2")]
        self._check([phy, mags[0], ("R1", "resistor", "75"), ("C1", "capacitor", "1n")],
                    {"TXP": ["U2.1.TXP", "T1.1.TD+"], "E": ["T1.3.SH", "R1.1"], "M": ["R1.2", "C1.1"],
                     "GND": ["C1.2"]},
                    lambda ctx, _: [e["bob_smith_termination"] for e in detect_ethernet_interfaces(ctx)], [None])
        self._check([phy, *mags, ("C1", "capacitor", "1n")],
                    {"TXP": ["U2.1.TXP", "T1.1.TD+", "C1.1"], "E": ["C1.2", "T2.3.SH"]},
                    lambda ctx, _: [len(e["magnetics"]) for e in detect_ethernet_interfaces(ctx)], [1])
        self._check([phy, mags[0]], {"E": ["U2.1.TXP", "T1.3.SH"]},
                    lambda ctx, _: [len(e["magnetics"]) for e in detect_ethernet_interfaces(ctx)], [0])

    def test_wired_to(self):
        parts = [_part("T1", "transformer", "X", "L:X", [("1", "A"), ("2", "SH")]),
                 _part("J1", "connector", "RJ45", "Connector:RJ45", [("1", "~"), ("2", "SH")]),
                 ("C1", "capacitor", "1n")]
        for nets in ({"E": ["T1.2.SH", "J1.2.SH"]}, {"A": ["T1.1.A", "C1.1"], "E": ["C1.2", "J1.2.SH"]}):
            self._check(parts, nets, lambda ctx, _: _wired_to(ctx, "T1", {"J1"}), False)

    def test_crystal_pin_and_case(self):
        caps = [(f"C{i}", "capacitor", "18p") for i in (1, 2, 3)]
        mcu = _part("U2", "ic", "MCU", "L:MCU", [("1", "XTAL1"), ("2", "XTAL2")])
        self._check([mcu, *caps[:2]],
                    {"E": ["U2.1.XTAL1", "C1.1"], "X2": ["U2.2.XTAL2", "C2.1"], "GND": ["C1.2", "C2.2"]},
                    lambda ctx, _: len(detect_crystal_circuits(ctx)), 0)
        crystal = _part("Y1", "crystal", "16MHz", "Device:Crystal_GND3", [("1", "1"), ("2", "2"), ("3", "3")])
        nets = {"X1": ["Y1.1.1", "C1.1"], "X2": ["Y1.2.2", "C2.1"], "E": ["Y1.3.3", "C3.1"],
                "GND": ["C1.2", "C2.2", "C3.2"]}
        self._check([crystal, *caps], nets,
                    lambda ctx, _: [sorted(c["ref"] for c in x["load_caps"]) for x in detect_crystal_circuits(ctx)],
                    [["C1", "C2"]])
        unfitted = [{**_part(*c, "Device:X", [("1", "~"), ("2", "~")]), "dnp": True} for c in caps]
        self._check([crystal, *unfitted], nets,
                    lambda ctx, _: [f["components"] for f in _unfitted_load_caps(ctx, {"reference": "Y1"})],
                    [["Y1", "C1", "C2"]])

    def test_current_shunt(self):
        self._check([_part("U2", "ic", "MCU", "L:MCU", [("1", "A0"), ("2", "A1")]), ("R1", "resistor", "0.01")],
                    {"S": ["U2.1.A0", "R1.1"], "E": ["U2.2.A1", "R1.2"]},
                    lambda ctx, _: len(detect_current_sense(ctx)), 0)

    def test_transistor_on_earth(self):
        q1, q2 = (_part(ref, "transistor", "IRF540", "Device:Q_NMOS", [("1", "G"), ("2", "D"), ("3", "S")])
                  for ref in ("Q1", "Q2"))
        self._check([q1, q2], {"A": ["Q1.2.D"], "E": ["Q1.3.S", "Q2.2.D"], "B": ["Q2.3.S"]},
                    lambda ctx, net: _is_bridge_leg(ctx, "Q1", "A", net), False)
        driver = _part("U2", "ic", "DRV8301", "Driver_Motor:DRV8301", [("1", "LO1")])
        self._check([driver, q1, ("D1", "diode", "SS34")],
                    {"GL": ["U2.1.LO1.output", "Q1.1.G"], "M": ["Q1.2.D"], "E": ["Q1.3.S", "D1.1"]},
                    lambda ctx, _: [len(d["freewheeling_diodes"]) for d in detect_motor_drivers(ctx)], [0])

    def test_leds(self):
        led = [_part(ref, "led", "LED", "Device:LED", [("1", "K"), ("2", "A")]) for ref in ("D1", "D2")]
        npn = _part("Q1", "transistor", "MMBT3904", "Device:Q_NPN_BEC", [("1", "B"), ("2", "E"), ("3", "C")])
        self._check([*led, ("R1", "resistor", "1k")],
                    {"A": ["D1.2.A", "D2.2.A", "R1.2"], "E": ["D1.1.K"], "GND": ["D2.1.K"]},
                    lambda ctx, net: _parallel_strings(ctx, "A", ["D1"], net), 2)
        self._check([npn, led[0]], {"B": ["Q1.1.B"], "E": ["Q1.2.E"], "K": ["Q1.3.C", "D1.1.K"]},
                    lambda ctx, net: _led_return_resistor(
                        ctx, {"reference": "Q1", "type": "bjt", "emitter_net": net, "base_net": "B",
                              "collector_net": "K"}, False, set()), (True, None))

        def driven(ctx, _):
            tc = {"reference": "Q1", "type": "bjt", "emitter_net": "G", "base_net": "B", "collector_net": "K"}
            enrich_transistor_led_drivers(ctx, [tc])
            return "led_driver" in tc
        self._check([npn, led[0], ("R1", "resistor", "1k")],
                    {"B": ["Q1.1.B"], "G": ["Q1.2.E"], "K": ["Q1.3.C", "R1.1"], "E": ["R1.2", "D1.1.K"],
                     "Z": ["D1.2.A"]}, driven, False)
        driver = _part("U2", "ic", "PCA9685", "Driver_LED:PCA9685", [("1", "LED0"), ("2", "LED1")])
        self._check([driver], {"E": ["U2.1.LED0"], "A": ["U2.2.LED1"]},
                    lambda ctx, _: [d["channels"] for d in detect_led_driver_ics(ctx)], [1])

    def test_strapped_pins(self):
        part = _part("U2", "ic", "X", "L:X", [("1", "EN"), ("2", "SDA"), ("3", "MISO"), ("4", "SCK")])
        self._check([part, ("C1", "capacitor", "100n")], {"E": ["U2.1.EN.input", "C1.1"]},
                    lambda ctx, _: [f["rule_id"] for f in validate_pullups(ctx)], [])
        self._check([part], {"E": ["U2.2.SDA"]}, lambda ctx, _: len(_detect_i2c_buses(ctx)), 0)
        self._check([part], {"E": ["U2.3.MISO"], "CK": ["U2.4.SCK"]}, lambda ctx, _: len(_detect_spi_buses(ctx)), 0)

    def test_regulator_enable(self):
        reg = _part("U2", "ic", "TPS", "L:TPS", [("1", "EN"), ("2", "VIN"), ("3", "VOUT")])
        jack = _part("J1", "connector", "RJ45", "Connector:RJ45", [("2", "SH")])
        rows = [{"ref": "U2", "topology": "LDO", "input_rail": "+5V", "output_rail": "+3V3"}]
        nets = {"E": ["U2.1.EN.input", "J1.2.SH"], "+5V": ["U2.2.VIN.power_in"], "+3V3": ["U2.3.VOUT.power_out"]}
        self._check([reg, jack], nets, lambda ctx, _: [
            d["en_source"] for d in analyze_power_sequencing(ctx, {"power_regulators": rows})["dependencies"]],
            ["tied_to_ground"])
        self._check([reg, jack], nets, lambda ctx, _: [
            t["enable_type"] for t in build_power_sequencing_graph(ctx, rows, [], [])["power_tree"]],
            ["tied_to_ground"])
        self._check([reg, jack, ("R1", "resistor", "10k")], {"EN": ["U2.1.EN.input", "R1.1"], "E": ["R1.2", "J1.2.SH"]},
                    lambda ctx, _: _enable_can_switch(ctx, "U2", "EN", set(), False), False)

    def test_audio_video_and_clock(self):
        codec = _part("U2", "ic", "WM8960", "Audio:WM8960", [("1", "GND")])
        jack = _part("J1", "connector", "HEADPHONE_JACK", "Connector_Audio:HEADPHONE_JACK", [("1", "S")])
        self._check([codec, jack], {"E": ["U2.1.GND", "J1.1.S"]},
                    lambda ctx, _: [h["associated_codec"] for h in detect_headphone_jack(ctx)], [None])
        amp = _part("U2", "ic", "MAX98357", "Audio:MAX98357", [("1", "OUT-"), ("2", "OUT+")])
        self._check([amp], {"E": ["U2.1.OUT-"], "A": ["U2.2.OUT+"]},
                    lambda ctx, _: [a["output_nets"] for a in detect_audio_circuits(ctx)], [["A"]])
        hdmi = _part("J1", "connector", "HDMI_A", "Connector:HDMI_A", [("1", "D0+"), ("2", "SH")])
        self._check([hdmi], {"E": ["J1.1.D0+"]},
                    lambda ctx, _: [h.get("termination") for h in detect_hdmi_dvi_interfaces(ctx)], [None])
        self._check([hdmi, *((f"R{i}", "resistor", "100") for i in range(8))],
                    {"E": ["J1.2.SH"] + [f"R{i}.1" for i in range(8)]},
                    lambda ctx, _: [h["type"] for h in detect_hdmi_dvi_interfaces(ctx)], ["hdmi_connector"])
        clock = [_part("U2", "ic", "SI5351A", "Oscillator:SI5351A", [("2", "CLK0")]),
                 _part("U3", "ic", "CDCVF2505", "Clock:CDCVF2505", [("1", "CLKIN"), ("2", "GND")]),
                 _part("U4", "ic", "FPGA", "L:FPGA", [("1", "GND")])]
        self._check(clock, {"CK": ["U2.2.CLK0", "U3.1.CLKIN"], "E": ["U3.2.GND", "U4.1.GND"]},
                    lambda ctx, _: [o["consumers"] for c in detect_clock_distribution(ctx, [])
                                    for o in c.get("outputs") or []], [[]])

    def test_buzzer(self):
        buzzer = _part("BZ1", "buzzer", "Buzzer", "Device:Buzzer", [("1", "-"), ("2", "+")])
        mcu = _part("U2", "ic", "MCU", "L:MCU", [("2", "GND")])

        def read(ctx, _):
            return [(b["signal_net"], b.get("driver_ic")) for b in detect_buzzer_speakers(ctx, [])]
        self._check([buzzer, mcu], {"E": ["BZ1.1.-"], "N": ["BZ1.2.+"]}, read, [("N", None)])
        self._check([buzzer, mcu, ("R1", "resistor", "100")],
                    {"+5V": ["BZ1.1.-"], "N": ["BZ1.2.+", "R1.1"], "E": ["R1.2", "U2.2.GND"]}, read, [("N", None)])
        self._check([buzzer], {"P": ["BZ1.1.-"], "N": ["BZ1.2.+"], "E": ["Q1.2.E"]},
                    lambda ctx, net: [b["signal_net"] for b in detect_buzzer_speakers(
                        ctx, [{"reference": "Q1", "collector_net": "N", "emitter_net": net}])], ["N"])

    def test_unnamed_clamp_array(self):
        array = _part("U2", "ic", "XYZ", "L:XYZ", [("1", "A"), ("2", "B"), ("3", "GND"), ("4", "SH"), ("5", "VP")])
        self._check([array], {"USB_DP": ["U2.1.A"], "USB_DM": ["U2.2.B"], "GND": ["U2.3.GND.power_in"],
                              "E": ["U2.4.SH"], "V": ["U2.5.VP"]},
                    lambda ctx, _: is_protection_part(array, ctx, ("_DP", "_DM")), True)


class EarthAtAConnector(unittest.TestCase):
    """J1's pins on *pin_nets*; each signal net also reaches the IC U2."""

    def _ctx(self, pin_nets, circuit_ground, clamp=None):
        pins = [str(i + 1) for i in range(len(pin_nets))]
        parts = [_part("J1", "connector", "Conn", "Connector:Conn", [(p, "~") for p in pins]),
                 _part("U2", "ic", "Y", "L:Y", [(p, "IO" + p) for p in pins])]
        nets = {}
        for p, net in zip(pins, pin_nets):
            nets.setdefault(net, []).append(_pin("J1", p, "~"))
            if net.startswith("S"):
                nets[net].append(_pin("U2", p, "IO" + p, "bidirectional"))
        if clamp:
            parts.append(_part("D1", "diode", "SMBJ5A", "Diode:SMBJ5A", [("1", "K"), ("2", "A")]))
            nets[clamp].append(_pin("D1", "1", "K"))
            nets.setdefault("Earth", []).append(_pin("D1", "2", "A"))
        return _with_ground(parts, nets, circuit_ground)

    def _esd(self, *args, **kw):
        ctx = self._ctx(*args, **kw)
        return [(r["coverage"], r["signal_nets"]) for r in audit_esd_protection(ctx, detect_protection_devices(ctx))]

    def _grounds(self, *args):
        return [(r["severity"], r["ground_pins"], r["signal_pins"])
                for r in audit_connector_ground_distribution(self._ctx(*args))]

    def test_earth_needs_no_esd_protection(self):
        for circuit_ground in (False, True):
            with self.subTest(circuit_ground=circuit_ground):
                self.assertEqual(self._esd(["S1", "Earth"], circuit_ground, clamp="S1"), [("full", ["S1"])])
                self.assertEqual(self._esd(["S1", "Earth"], circuit_ground), [("none", ["S1"])])
                self.assertEqual(self._esd(["+5V", "Earth"], circuit_ground), [])

    def test_earth_pin_is_no_signal_pin_and_no_ground_pin(self):
        signals = ["S1", "S2", "S3", "S4"]
        self.assertEqual(self._grounds(signals + ["Earth"], False), [("warning", 0, 4)])
        self.assertEqual(self._grounds(signals + ["GND", "Earth"], False), [])
        self.assertEqual(self._grounds(signals + ["S5", "GND", "Earth"], False), [("info", 1, 5)])

    def test_connector_without_a_signal_pin_is_not_judged(self):
        self.assertEqual(self._grounds(["+5V", "+5V", "-12V", "Earth", "Earth"], False), [])

    def test_earth_pin_is_a_ground_pin_where_earth_is_the_ground(self):
        signals = ["S1", "S2", "S3", "S4", "S5"]
        self.assertEqual(self._grounds(signals + ["Earth"], True), [("info", 1, 5)])
        self.assertEqual(self._grounds(signals + ["Earth", "Earth"], True), [])


class EarthInAKeyMatrix(unittest.TestCase):
    def _matrix(self, keys, circuit_ground):
        """*keys*: (row net, column net) per key, a diode to the row and a switch to the column."""
        parts, nets = [], {}
        for i, (row, col) in enumerate(keys, 1):
            parts += [_part(f"S{i}", "switch", "SW", "Switch:SW_Push", [("1", "1"), ("2", "2")]),
                      _part(f"D{i}", "diode", "1N4148", "Diode:1N4148", [("1", "K"), ("2", "A")])]
            nets[f"K{i}"] = [_pin(f"S{i}", "1", "1"), _pin(f"D{i}", "2", "A")]
            nets.setdefault(row, []).append(_pin(f"D{i}", "1", "K"))
            nets.setdefault(col, []).append(_pin(f"S{i}", "2", "2"))
        return [(m["row_nets"], m["col_nets"])
                for m in detect_key_matrices(_with_ground(parts, nets, circuit_ground))]

    def test_earth_is_no_row_and_no_column(self):
        keys = [(r, c) for r in ("LA", "LB") for c in ("PA", "PB")]
        for circuit_ground in (False, True):
            for extra in (("LA", "Earth"), ("Earth", "PA")):
                with self.subTest(circuit_ground=circuit_ground, extra=extra):
                    self.assertEqual(self._matrix(keys + [extra], circuit_ground), [(["LA", "LB"], ["PA", "PB"])])

    def test_switches_to_earth_alone_are_no_matrix(self):
        keys = [(r, c) for r in ("LA", "LB") for c in ("PA", "Earth")]
        for circuit_ground in (False, True):
            with self.subTest(circuit_ground=circuit_ground):
                self.assertEqual(self._matrix(keys, circuit_ground), [])


def _earth_board(body, track=SIG_TRACK, schematic=None):
    """The board of the return-path tests with its GND net named Earth and its +5V net named GND."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "b.kicad_pcb")
        with open(p, "w", encoding="utf-8") as f:
            f.write(board(body, track=track).replace('"GND"', '"Earth"').replace('"+5V"', '"GND"'))
        return analyze_pcb(p, include_trace_segments=True, proximity=True, schematic_data=schematic)


# The rails as the schematic analyzer lists them: every power symbol, Earth and ground included.
SCHEMATICS = (None, {"statistics": {"power_rails": [{"name": "Earth", "voltage": None},
                                                    {"name": "+3V3", "voltage": 3.3}]}})
EARTH_TRACKS = ('(segment (start 2 10.2) (end 18 10.2) (width 0.5) (layer "F.Cu") (net 2))\n'
                '(segment (start 2 12) (end 18 12) (width 0.5) (layer "B.Cu") (net 2))\n'
                '(via (at 18 11) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))\n')


class EarthOnABoard(unittest.TestCase):
    def test_earth_pour_is_a_reference_plane(self):
        for schematic in SCHEMATICS:
            for ground in ("", zone("+5V", "B.Cu", 40, 45, 40, 45)):
                with self.subTest(schematic=bool(schematic), ground_pour=bool(ground)):
                    out = _earth_board(zone("GND", "B.Cu") + ground, schematic=schematic)
                    self.assertEqual(out["return_path_continuity"], [])

    def test_gap_in_an_earth_pour_is_still_a_gap(self):
        for schematic in SCHEMATICS:
            with self.subTest(schematic=bool(schematic)):
                (entry,) = _earth_board(zone("GND", "B.Cu", 0, 9), schematic=schematic)["return_path_continuity"]
                self.assertEqual((entry["net"], entry["samples_with_reference_plane"]), ("SIG", 4))

    def test_earth_trace_is_no_signal(self):
        for schematic in SCHEMATICS:
            with self.subTest(schematic=bool(schematic)):
                out = _earth_board(zone("+3V3", "B.Cu", 40, 45, 40, 45), SIG_TRACK + EARTH_TRACKS, schematic)
                self.assertEqual([e["net"] for e in out["return_path_continuity"]], ["SIG"])
                self.assertEqual([t["net"] for t in out.get("layer_transitions", [])], [])
                self.assertEqual(out["trace_proximity"]["proximity_pairs"], [])
                self.assertEqual([r["net"] for r in out["power_net_routing"]], ["Earth"])

    def test_current_capacity_lists_it_with_the_returns(self):
        tracks = {"segments": [{"net": 1, "width": 0.5, "layer": "F.Cu", "x1": 0, "y1": 0, "x2": 9, "y2": 0}]}
        out = analyze_current_capacity(tracks, {"vias": []}, [], {1: "Earth"}, {})
        self.assertEqual([e["net"] for e in out["power_ground_nets"]], ["Earth"])

    def test_resolution_lists_it_neither_as_power_nor_as_ground(self):
        for schematic in SCHEMATICS:
            with self.subTest(schematic=bool(schematic)):
                res = _earth_board(zone("GND", "B.Cu"), schematic=schematic)["power_net_resolution"]
                self.assertNotIn("Earth", res["power"] + res["ground"])
                self.assertIn("+3V3", res["power"])
                self.assertEqual(res["ground"], ["GND"])


if __name__ == "__main__":
    unittest.main()
