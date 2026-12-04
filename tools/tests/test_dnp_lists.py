"""Capacitor lists name only fitted parts: a capacitor marked DNP or left off the board is not on a
regulator's input or output, and decouples no IC pin; the neighbour list still shows it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.ic_analysis import analyze_ic_pinouts  # noqa: E402
from signal_detectors import detect_power_regulators  # noqa: E402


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
