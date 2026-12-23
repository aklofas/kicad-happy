"""An RF trace on an inner layer needs a ground or power plane as the first copper on both sides.

A buried RF line is a stripline, whose field lies between two planes (Pozar, Microwave
Engineering, section 3.7). The PCB analyzer lists each RF line on an inner layer in
rf_inner_layer_planes with the length over which another net's copper comes before any plane,
above and below it. EMC GP-006 reports a line where that length reaches 1/20 wavelength at
2.45 GHz in FR-4 (2.9 mm).

Each case routes RF_OUT on In1.Cu of a 4-layer board from x=2 to x=18 at y=10: 16 mm."""
import os, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from emc_rules import check_rf_inner_layer_planes, run_all_checks  # noqa: E402
from pcb.pipeline import analyze_pcb  # noqa: E402

LAYERS = '(0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)'
NETS = ["RF_OUT", "GND", "SDA", "+3V3", "RF_EN"]


def track(net, layer, x0=2, x1=18, y=10):
    return (f'(segment (start {x0} {y}) (end {x1} {y}) (width 0.2) (layer "{layer}")'
            f' (net {NETS.index(net) + 1}))\n')


def zone(net, layer, x0=0, x1=20, y0=5, y1=15):
    pts = f'(pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) (xy {x0} {y1}))'
    return (f'(zone (net {NETS.index(net) + 1}) (net_name "{net}") (layer "{layer}") (hatch edge 0.5)'
            ' (connect_pads (clearance 0.2)) (min_thickness 0.25)'
            ' (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))'
            f' (polygon {pts}) (filled_polygon (layer "{layer}") {pts}))\n')


def analyze(*body, full=True):
    nets = '(net 0 "")\n' + "".join(f'(net {i + 1} "{n}")\n' for i, n in enumerate(NETS))
    text = ('(kicad_pcb (version 20240108) (generator "pcbnew")\n(general (thickness 1.6))\n'
            f'(layers {LAYERS} (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user))\n'
            '(setup (pad_to_mask_clearance 0))\n' + nets
            + '(gr_rect (start 0 0) (end 50 50) (stroke (width 0.05) (type default)) (fill none)'
            ' (layer "Edge.Cuts"))\n' + "".join(body) + ')\n')
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "b.kicad_pcb"
        p.write_text(text, encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            return analyze_pcb(str(p), include_trace_segments=full)
        finally:
            os.chdir(cwd)


RF = track("RF_OUT", "In1.Cu")
GND_ABOVE = zone("GND", "F.Cu")


class PlanesAroundAnRfLine(unittest.TestCase):
    def assertUnshielded(self, above, below, *body):
        """Compare to 0.5 mm: the other trace's round ends and the line's own width count too."""
        (entry,) = analyze(*body)["rf_inner_layer_planes"]
        self.assertAlmostEqual(entry["unshielded_above_mm"], above, delta=0.5 if above else 0)
        self.assertAlmostEqual(entry["unshielded_below_mm"], below, delta=0.5 if below else 0)

    def test_a_plane_on_both_sides(self):
        out = analyze(RF, GND_ABOVE, zone("GND", "In2.Cu"), track("SDA", "B.Cu"))
        self.assertEqual(out["rf_inner_layer_planes"],
                         [{"net": "RF_OUT", "layer": "In1.Cu", "length_mm": 16.0,
                           "unshielded_above_mm": 0.0, "unshielded_below_mm": 0.0}])

    def test_a_power_plane_is_a_plane(self):
        self.assertUnshielded(0, 0, RF, GND_ABOVE, zone("+3V3", "In2.Cu"))

    def test_a_trace_met_before_the_plane(self):
        self.assertUnshielded(0, 8, RF, GND_ABOVE, track("SDA", "In2.Cu", 6, 14), zone("GND", "B.Cu"))

    def test_a_signal_pour_met_before_the_plane(self):
        self.assertUnshielded(0, 8, RF, GND_ABOVE, zone("SDA", "In2.Cu", 0, 10), zone("GND", "B.Cu"))

    def test_a_trace_above(self):
        self.assertUnshielded(16, 0, RF, track("SDA", "F.Cu"), zone("GND", "In2.Cu"))

    def test_an_empty_layer_is_looked_through(self):
        self.assertUnshielded(0, 0, RF, GND_ABOVE, zone("GND", "B.Cu"))
        self.assertUnshielded(0, 16, RF, GND_ABOVE, track("SDA", "B.Cu"))

    def test_the_nearest_layer_comes_first_on_each_side(self):
        self.assertUnshielded(0, 0, track("RF_OUT", "In2.Cu"), track("SDA", "F.Cu"),
                              zone("GND", "In1.Cu"), zone("GND", "B.Cu"))
        self.assertUnshielded(0, 0, RF, GND_ABOVE, zone("GND", "In2.Cu"), track("SDA", "B.Cu"))

    def test_no_copper_up_to_the_surface_is_an_embedded_microstrip(self):
        self.assertUnshielded(0, 0, RF, GND_ABOVE)

    def test_its_own_copper_is_not_a_gap(self):
        self.assertUnshielded(0, 0, RF, GND_ABOVE, track("RF_OUT", "B.Cu"))
        self.assertUnshielded(0, 0, RF, GND_ABOVE, zone("RF_OUT", "B.Cu"))

    def test_a_trace_beside_the_line_is_not_over_it(self):
        self.assertUnshielded(0, 0, RF, GND_ABOVE, track("SDA", "In2.Cu", y=10.5))


class LinesListed(unittest.TestCase):
    def test_outer_layer_line_is_not_listed(self):
        out = analyze(track("RF_OUT", "F.Cu"), zone("GND", "In1.Cu"))
        self.assertEqual(out["rf_inner_layer_planes"], [])

    def test_other_nets_are_not_listed(self):
        out = analyze(track("RF_EN", "In1.Cu"), track("SDA", "In1.Cu", y=12), GND_ABOVE)
        self.assertEqual(out["rf_inner_layer_planes"], [])

    def test_only_with_full_and_zone_fills(self):
        self.assertNotIn("rf_inner_layer_planes", analyze(RF, GND_ABOVE, full=False))
        self.assertNotIn("rf_inner_layer_planes", analyze(RF))


class Gp006(unittest.TestCase):
    def _findings(self, *body):
        return check_rf_inner_layer_planes(analyze(*body))

    def test_a_trace_along_the_line_is_one_error(self):
        (f,) = self._findings(RF, GND_ABOVE, track("SDA", "In2.Cu"), zone("GND", "B.Cu"))
        self.assertEqual((f["rule_id"], f["detector"], f["severity"], f["confidence"], f["nets"], f["layer"]),
                         ("GP-006", "emc_ground_plane", "error", "heuristic", ["RF_OUT"], "In1.Cu"))
        self.assertIn("16.0 mm below", f["description"])
        self.assertNotIn("above", f["description"])

    def test_both_sides_are_named(self):
        (f,) = self._findings(RF, track("SDA", "F.Cu"), track("SDA", "In2.Cu"), zone("GND", "B.Cu"))
        self.assertIn("16.0 mm above and 16.0 mm below", f["description"])

    def test_a_crossing_trace_is_no_finding(self):
        crossing = ('(segment (start 10 2) (end 10 18) (width 0.2) (layer "In2.Cu") (net 3))\n')
        self.assertEqual(self._findings(RF, GND_ABOVE, crossing, zone("GND", "B.Cu")), [])

    def test_threshold_is_a_twentieth_of_a_wavelength(self):
        def count(mm):
            return len(self._findings(RF, GND_ABOVE, track("SDA", "In2.Cu", 6, 6 + mm)))
        self.assertEqual((count(2), count(3)), (0, 1))

    def test_no_finding_between_planes_or_without_the_data(self):
        self.assertEqual(self._findings(RF, GND_ABOVE, zone("GND", "In2.Cu")), [])
        self.assertEqual(check_rf_inner_layer_planes({}), [])

    def test_the_emc_run_includes_the_rule(self):
        found = run_all_checks(None, analyze(RF, GND_ABOVE, track("SDA", "In2.Cu")))
        self.assertEqual([f["nets"] for f in found if f["rule_id"] == "GP-006"], [["RF_OUT"]])


if __name__ == "__main__":
    unittest.main()
