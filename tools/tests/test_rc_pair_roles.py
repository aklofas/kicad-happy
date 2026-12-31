# tools/tests/test_rc_pair_roles.py
"""Which resistors and capacitors that share a node are an RC filter. A resistor of a divider,
any link of a series chain included, is not a filter's resistor."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402
from schematic.presentation import _flatten_signal_findings  # noqa: E402
import signal_detectors as sd  # noqa: E402

_LIB = {"resistor": "Device:R", "capacitor": "Device:C"}


def _ctx(parts, pins=(), rails=("+5V",)):
    """Two-pin *parts* [(ref, type, value, net1, net2)] and other *pins*
    [(ref, type, pin, name, net, pin_type)]."""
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
        comps.append({"reference": ref, "lib_id": f"Lib:{ref}", "value": ref, "type": own[0][1], "footprint": "",
                      "pins": [{"number": p[2], "name": p[3]} for p in own]})
        for _, _, pin, name, net, kind in own:
            add(ref, pin, name, net, kind)
    return build_analysis_context(comps, nets, {}, known_power_rails=set(rails))


def _in(net, ref="U2", name="IN", pin="1"):
    return (ref, "ic", pin, name, net, "input")


def _r(ref, value, n1, n2):
    return (ref, "resistor", value, n1, n2)


def _c(ref, value, n1, n2):
    return (ref, "capacitor", value, n1, n2)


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


if __name__ == "__main__":
    unittest.main()
