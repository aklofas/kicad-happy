"""A part marked DNP, left off the board or valued DNP is not on the built board. Capacitor lists
name only fitted parts: an unfitted capacitor is not on a regulator's input or output and
decouples no IC pin (the neighbour list still shows it). No voltage divider, LC filter, RF matching network,
current-sense shunt, crystal load or derating check is built from an unfitted part. A part left
out of the BOM but fitted keeps every record."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from domain_detectors import detect_rf_matching  # noqa: E402
from schematic.ic_analysis import analyze_ic_pinouts  # noqa: E402
from schematic.system_analyses import analyze_voltage_derating  # noqa: E402
import signal_detectors as sd  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402
from validation_detectors import validate_crystal_load_caps  # noqa: E402


def _ctx(comps, wiring, rails=("+3V3", "+5V")):
    by_ref = {c["reference"]: dict({"lib_id": "", "dnp": False, "on_board": True, "pins": []}, **c)
              for c in comps}
    nets = {}
    for net, pins in wiring:
        entry = nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                      "has_pwr_flag": False, "labels": []})
        for ref, num, name, ptype in pins:
            entry["pins"].append({"component": ref, "pin_number": num, "pin_name": name, "pin_type": ptype})
            by_ref[ref]["pins"].append({"number": num, "name": name, "type": ptype, "x": 0, "y": 0})
    return build_analysis_context(list(by_ref.values()), nets, {}, known_power_rails=set(rails))


def _ldo(in_caps=(), out_caps=()):
    """An LM1117-3.3 from +5V to +3V3 with the given capacitors (dicts) on each side."""
    comps = [{"reference": "U1", "type": "ic", "value": "LM1117-3.3",
              "lib_id": "Regulator_Linear:LM1117-3.3"}]
    vin = [("U1", "3", "VI", "power_in")]
    vout = [("U1", "2", "VO", "power_out")]
    gnd = [("U1", "1", "GND", "power_in")]
    for prefix, caps, rail in (("CI", in_caps, vin), ("CO", out_caps, vout)):
        for i, cap in enumerate(caps, 1):
            ref = f"{prefix}{i}"
            comps.append(dict({"reference": ref, "type": "capacitor", "value": "10u"}, **cap))
            rail.append((ref, "1", "", "passive"))
            gnd.append((ref, "2", "", "passive"))
    ctx = _ctx(comps, [("+5V", vin), ("+3V3", vout), ("GND", gnd)])
    return detect_power_regulators(ctx, [])[0]


class RegulatorCapLists(unittest.TestCase):
    def test_unfitted_output_capacitor_is_not_listed(self):
        reg = _ldo(out_caps=[{"value": "10u"}, {"value": "22u", "dnp": True}])
        self.assertEqual([c["ref"] for c in reg["output_capacitors"]], ["CO1"])

    def test_unfitted_input_capacitor_is_not_listed(self):
        reg = _ldo(in_caps=[{"value": "10u"}, {"value": "22u", "on_board": False}])
        self.assertEqual([c["ref"] for c in reg["input_capacitors"]], ["CI1"])

    def test_list_with_only_unfitted_capacitors_is_absent(self):
        reg = _ldo(in_caps=[{"dnp": True}], out_caps=[{"dnp": True}])
        self.assertNotIn("input_capacitors", reg)
        self.assertNotIn("output_capacitors", reg)

    def test_dissipation_proxy_reads_the_fitted_capacitance(self):
        both = _ldo(out_caps=[{"value": "10u"}, {"value": "22u"}])
        fitted_only = _ldo(out_caps=[{"value": "10u"}, {"value": "22u", "dnp": True}])
        alone = _ldo(out_caps=[{"value": "10u"}])
        self.assertEqual(fitted_only["power_dissipation"], alone["power_dissipation"])
        self.assertEqual([c["ref"] for c in both["output_capacitors"]], ["CO2", "CO1"])

    def test_fitted_capacitors_are_all_kept(self):
        reg = _ldo(in_caps=[{}, {}], out_caps=[{}, {"in_bom": False}])
        self.assertEqual(sorted(c["ref"] for c in reg["input_capacitors"]), ["CI1", "CI2"])
        self.assertEqual(sorted(c["ref"] for c in reg["output_capacitors"]), ["CO1", "CO2"])


def _mcu(cap):
    comps = [{"reference": "U1", "type": "ic", "value": "ATTINY25", "x": 0, "y": 0},
             dict({"reference": "C1", "type": "capacitor", "value": "100n"}, **cap)]
    rail = [("U1", "8", "VCC", "power_in"), ("C1", "1", "", "passive")]
    gnd = [("U1", "4", "GND", "power_in"), ("C1", "2", "", "passive")]
    ctx = _ctx(comps, [("+3V3", rail), ("GND", gnd)])
    return analyze_ic_pinouts(ctx)[0]


class IcPinDecoupling(unittest.TestCase):
    def _vcc(self, row):
        return [p for p in row["pins"] if p["pin_name"] == "VCC"][0]

    def test_unfitted_capacitor_does_not_decouple_the_pin(self):
        row = _mcu({"dnp": True})
        pin = self._vcc(row)
        self.assertFalse(pin["has_decoupling_cap"])
        self.assertEqual(pin["decoupling_caps"], [])
        self.assertNotIn("+3V3", row.get("decoupling_caps_by_rail", {}))
        self.assertEqual([n["ref"] for n in pin["connected_to"]], ["C1"])

    def test_fitted_capacitor_decouples_the_pin(self):
        row = _mcu({})
        pin = self._vcc(row)
        self.assertTrue(pin["has_decoupling_cap"])
        self.assertEqual([c["ref"] for c in pin["decoupling_caps"]], ["C1"])
        self.assertEqual([c["ref"] for c in row["decoupling_caps_by_rail"]["+3V3"]], ["C1"])

    def test_part_left_out_of_the_bom_but_fitted_still_decouples(self):
        self.assertTrue(self._vcc(_mcu({"in_bom": False}))["has_decoupling_cap"])


UNFITTED = ({"dnp": True}, {"on_board": False}, {"value": "DNP"})
P = "passive"


def _part(ref, ctype, value, fit=None, **extra):
    return dict({"reference": ref, "type": ctype, "value": value}, **extra, **(fit or {}))


def _dividers(ctx):
    # as schematic/pipeline.py: detect, merge series chains, post-filter
    found = sd.detect_voltage_dividers(ctx)
    vds = sd._merge_series_dividers(found["voltage_dividers"], ctx)
    fns = [fn for fn in found["feedback_networks"] if not fn.get("_closed_chain")]
    return sd.postfilter_vd_and_dedup(vds, fns, [], ctx.nets)[0]


def _arms(vds):
    return [(v["r_top"]["ref"], v["r_bottom"]["ref"], v["top_net"], v["ratio"],
             [c["ref"] for c in v["r_top"].get("chain_resistors", [])],
             v["r_bottom"].get("parallel_refs")) for v in vds]


def _sense_divider(fit):
    """VBAT -> R1 10k -> SENSE -> R2 10k (``fit``) -> GND, C1 100n on SENSE, an ADC input on SENSE."""
    comps = [_part("R1", "resistor", "10k"), _part("R2", "resistor", "10k", fit),
             _part("C1", "capacitor", "100n"), _part("U1", "ic", "ADS1115")]
    ctx = _ctx(comps, [("VBAT", [("R1", "1", "", P)]),
                       ("SENSE", [("R1", "2", "", P), ("R2", "1", "", P), ("C1", "1", "", P),
                                  ("U1", "4", "AIN0", "input")]),
                       ("GND", [("R2", "2", "", P), ("C1", "2", "", P), ("U1", "1", "GND", "power_in")])],
               rails=("VBAT",))
    vds = _dividers(ctx)
    rcs = sd.detect_rc_filters(ctx, vds, [], [])
    return _arms(vds), [(r["resistor"]["ref"], r["capacitor"]["ref"], r["cutoff_hz"]) for r in rcs]


def _parallel_arm(fit):
    """+3V3 -> R13 10k -> MID -> R14 10k -> GND, R15 1k (``fit``) beside R14."""
    comps = [_part("R13", "resistor", "10k"), _part("R14", "resistor", "10k"), _part("R15", "resistor", "1k", fit)]
    return _arms(_dividers(_ctx(comps, [("+3V3", [("R13", "1", "", P)]),
                                        ("MID", [("R13", "2", "", P), ("R14", "1", "", P), ("R15", "1", "", P)]),
                                        ("GND", [("R14", "2", "", P), ("R15", "2", "", P)])])))


def _chain(fit):
    """+5V -> R1 -> A -> R2 -> MID -> R3 -> GND (10k each), R4 10k (``fit``) from A to GND."""
    comps = [_part(r, "resistor", "10k") for r in ("R1", "R2", "R3")] + [_part("R4", "resistor", "10k", fit)]
    return _arms(_dividers(_ctx(comps, [("+5V", [("R1", "1", "", P)]),
                                        ("A", [("R1", "2", "", P), ("R2", "1", "", P), ("R4", "1", "", P)]),
                                        ("MID", [("R2", "2", "", P), ("R3", "1", "", P)]),
                                        ("GND", [("R3", "2", "", P), ("R4", "2", "", P)])],
                                    rails=("+5V",))))


def _lc(fit, unfitted="L1"):
    """+5V -> L1 10u -> VDDA_F -> C1 22u -> GND, ``fit`` on ``unfitted``."""
    comps = [_part("L1", "inductor", "10u", fit if unfitted == "L1" else None),
             _part("C1", "capacitor", "22u", fit if unfitted == "C1" else None)]
    ctx = _ctx(comps, [("+5V", [("L1", "1", "", P)]), ("VDDA_F", [("L1", "2", "", P), ("C1", "1", "", P)]),
                       ("GND", [("C1", "2", "", P)])], rails=("+5V",))
    return [(f["inductor"]["ref"], f["capacitor"]["ref"], f["resonant_hz"]) for f in sd.detect_lc_filters(ctx)]


def _crystal(fit, y_fit=None, ctype="crystal", value="16MHz 18pF", caps=True, middle_gnd=False):
    """A 16 MHz 18 pF crystal Y1 (``y_fit``) with 47 pF load caps (``fit``) on both legs: CL 26.5 pF,
    out of spec. ``middle_gnd`` adds a grounded third pin (a ceramic resonator)."""
    comps = [_part("Y1", ctype, value, y_fit)]
    xi, xo, gnd = [("Y1", "1", "1", P)], [("Y1", "2", "2", P)], []
    if middle_gnd:
        gnd.append(("Y1", "3", "3", P))
    if caps:
        comps += [_part("C1", "capacitor", "47p", fit), _part("C2", "capacitor", "47p", fit)]
        xi.append(("C1", "1", "", P))
        xo.append(("C2", "1", "", P))
        gnd += [("C1", "2", "", P), ("C2", "2", "", P)]
    ctx = _ctx(comps, [("XI", xi), ("XO", xo)] + ([("GND", gnd)] if gnd else []))
    xtals = sd.detect_crystal_circuits(ctx)
    return ([(x["reference"], [c["ref"] for c in x["load_caps"]], x.get("load_cap_status")) for x in xtals],
            [(f["rule_id"], f["components"]) for f in validate_crystal_load_caps(ctx, xtals)])


def _ic_crystal_pins(fit, unfitted=("C1", "C2")):
    """An MCU's OSC_IN / OSC_OUT pins with a 22 pF cap to GND on each, ``fit`` on ``unfitted``."""
    comps = [_part("U1", "ic", "MCU")] + [_part(r, "capacitor", "22p", fit if r in unfitted else None)
                                          for r in ("C1", "C2")]
    ctx = _ctx(comps, [("XI", [("U1", "1", "OSC_IN", "input"), ("C1", "1", "", P)]),
                       ("XO", [("U1", "2", "OSC_OUT", "output"), ("C2", "1", "", P)]),
                       ("GND", [("C1", "2", "", P), ("C2", "2", "", P)])])
    return [(x["reference"], x.get("type"), [c["ref"] for c in x["load_caps"]], x.get("effective_load_pF"))
            for x in sd.detect_crystal_circuits(ctx)]


def _rf_pi(fit):
    """Antenna AE1 -> C1 1p shunt, L1 3.9n series, C2 1p shunt (``fit``) -> SX1276 RFI."""
    comps = [_part("AE1", "other", "Antenna"), _part("U1", "ic", "SX1276"), _part("C1", "capacitor", "1p"),
             _part("L1", "inductor", "3.9n"), _part("C2", "capacitor", "1p", fit)]
    ctx = _ctx(comps, [("ANT", [("AE1", "1", "A", P), ("C1", "1", "", P), ("L1", "1", "", P)]),
                       ("RF", [("L1", "2", "", P), ("C2", "1", "", P), ("U1", "1", "RFI", "input")]),
                       ("GND", [("C1", "2", "", P), ("C2", "2", "", P), ("U1", "2", "GND", "power_in")])])
    return [(r["topology"], [m["ref"] for m in r["components"]], r["component_refs"])
            for r in detect_rf_matching(ctx)]


def _shunt(fit):
    """A 0.01 ohm shunt (``fit``) from +12V to LOAD across an INA219's inputs."""
    comps = [_part("U4", "ic", "INA219", lib_id="Analog_ADC:INA219"), _part("R1", "resistor", "0.01", fit)]
    ctx = _ctx(comps, [("+12V", [("R1", "1", "", P), ("U4", "1", "IN+", "input")]),
                       ("LOAD", [("R1", "2", "", P), ("U4", "2", "IN-", "input")])], rails=("+12V",))
    return [(c["shunt"]["ref"], c["sense_ic"]["ref"]) for c in sd.detect_current_sense(ctx)]


def _derating(fit):
    """On +12V: a 16 V X7R cap (marginal), a 100 V X7R cap (over-designed), 100 ohm in 0603 (overloaded)."""
    comps = [_part("C1", "capacitor", "10u/16V X7R", fit), _part("C2", "capacitor", "100n/100V X7R", fit),
             _part("R1", "resistor", "100", fit, footprint="Resistor_SMD:R_0603_1608Metric")]
    ctx = _ctx(comps, [("+12V", [("C1", "1", "", P), ("C2", "1", "", P), ("R1", "1", "", P)]),
                       ("GND", [("C1", "2", "", P), ("C2", "2", "", P), ("R1", "2", "", P)])], rails=("+12V",))
    return sorted((f["rule_id"], f["components"][0], f["severity"]) for f in analyze_voltage_derating(ctx, {}))


class UnfittedPartsFormNoCircuit(unittest.TestCase):
    def _each_unfitted(self, build, expected):
        for fit in UNFITTED:
            with self.subTest(fit=fit):
                self.assertEqual(build(fit), expected)

    def test_divider_with_an_unfitted_leg_is_not_reported(self):
        self.assertEqual(_sense_divider({})[0], [("R1", "R2", "VBAT", 0.5, [], None)])
        for fit in UNFITTED:
            with self.subTest(fit=fit):
                self.assertEqual(_sense_divider(fit)[0], [])

    def test_fitted_leg_of_an_unfitted_divider_filters_with_its_node_cap(self):
        # R1 10k into C1 100n: 1 / (2 pi 10k 100n) = 159.15 Hz
        self.assertEqual(_sense_divider({})[1], [])
        for fit in UNFITTED:
            with self.subTest(fit=fit):
                self.assertEqual(_sense_divider(fit)[1], [("R1", "C1", 159.15)])

    def test_unfitted_part_beside_a_fitted_arm_is_left_out(self):
        # 10k over 10k alone: ratio 0.5; the fitted 1k beside R14 makes the arm 909 ohm
        self.assertEqual(_parallel_arm({}), [("R13", "R14", "+3V3", 0.083333, [], ["R14", "R15"])])
        self._each_unfitted(_parallel_arm, [("R13", "R14", "+3V3", 0.5, [], None)])

    def test_chain_runs_through_a_node_whose_third_resistor_is_unfitted(self):
        # without R4, node A joins R1 and R2 only: one 20k / 10k divider from +5V
        self.assertEqual(_chain({}), [("R1", "R4", "+5V", 0.5, [], None), ("R2", "R3", "A", 0.5, [], None)])
        self._each_unfitted(_chain, [("R2", "R3", "+5V", 0.333333, ["R2", "R1"], None)])

    def test_lc_filter_with_an_unfitted_part_is_not_reported(self):
        self.assertEqual(_lc({}), [("L1", "C1", 10730.22)])
        for unfitted in ("L1", "C1"):
            with self.subTest(unfitted=unfitted):
                self._each_unfitted(lambda fit: _lc(fit, unfitted), [])

    def test_crystal_load_caps_leave_out_unfitted_caps(self):
        self.assertEqual(_crystal({}), ([("Y1", ["C1", "C2"], "out_of_spec")], [("XT-001", ["Y1", "C1", "C2"])]))
        self._each_unfitted(_crystal, ([("Y1", [], None)], [("XT-001", ["Y1", "C1", "C2"])]))

    def test_unfitted_crystal_with_unfitted_caps_is_silent(self):
        for y_fit in UNFITTED:
            with self.subTest(y_fit=y_fit):
                self.assertEqual(_crystal({"dnp": True}, y_fit)[1], [])

    def test_active_oscillator_with_an_unfitted_cap_is_silent(self):
        found, findings = _crystal({"dnp": True}, ctype="oscillator", value="SiT8008 16MHz")
        self.assertEqual(found, [("Y1", [], None)])
        self.assertEqual(findings, [])

    def test_crystal_drawn_without_caps_stays_silent(self):
        self.assertEqual(_crystal({}, caps=False)[1], [])

    def test_resonator_with_unfitted_caps_gets_the_info(self):
        found, findings = _crystal({"dnp": True}, value="RESONATOR 8MHz", middle_gnd=True)
        self.assertEqual(found, [("Y1", [], None)])
        self.assertEqual(findings, [("XT-001", ["Y1", "C1", "C2"])])

    def test_crystal_pins_of_an_ic_leave_out_unfitted_load_caps(self):
        # 22p per leg: 22 * 22 / 44 + 3 pF stray = 14 pF; one leg left is no crystal circuit
        self.assertEqual(_ic_crystal_pins({}), [("U1", "ic_crystal_pins", ["C1", "C2"], 14.0)])
        for unfitted in (("C1", "C2"), ("C2",)):
            with self.subTest(unfitted=unfitted):
                self._each_unfitted(lambda fit: _ic_crystal_pins(fit, unfitted), [])

    def test_rf_matching_network_leaves_out_an_unfitted_shunt(self):
        self.assertEqual(_rf_pi({}), [("pi_match", ["C1", "L1", "C2"], ["AE1", "U1", "C1", "L1", "C2"])])
        self._each_unfitted(_rf_pi, [("L_match", ["C1", "L1"], ["AE1", "U1", "C1", "L1"])])

    def test_unfitted_shunt_is_not_a_current_sense(self):
        self.assertEqual(_shunt({}), [("R1", "U4")])
        self._each_unfitted(_shunt, [])

    def test_unfitted_parts_are_not_derated(self):
        self.assertEqual(_derating({}), [("VD-001", "C1", "warning"), ("VD-003", "R1", "error"),
                                         ("VD-004", "C2", "info")])
        self._each_unfitted(_derating, [])

    def test_part_left_out_of_the_bom_but_fitted_is_kept(self):
        # a test point, a mechanical part or a board-edge part is out of the BOM yet on the board
        for build in (_sense_divider, _parallel_arm, _chain, _lc, lambda fit: _lc(fit, "C1"), _crystal,
                      _ic_crystal_pins, _rf_pi, _shunt, _derating):
            with self.subTest(build=build):
                fitted = build({})
                self.assertTrue(fitted)
                self.assertEqual(build({"in_bom": False}), fitted)
