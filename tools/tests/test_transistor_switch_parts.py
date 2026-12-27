"""What hangs on a MOSFET switch: its snubber, its gate pull and the drain's rail flag."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import signal_detectors as sd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

TYPES = {"R": "resistor", "C": "capacitor", "Q": "transistor", "U": "ic", "J": "connector", "TP": "test_point",
         "L": "inductor", "K": "relay", "M": "motor", "T": "transformer", "SW": "switch", "D": "led"}
NMOS = {"value": "2N7002", "lib_id": "Device:Q_NMOS_GSD"}
PMOS = {"value": "AO3401", "lib_id": "Device:Q_PMOS_GSD"}


def _switch(values, nets, fet=NMOS, source="GND", drain="DRAIN", gate="GATE", labels=None):
    """Q1's record, with *nets* ({name: [(ref, pin, pin name)]}) added to its *gate*, *drain* and
    *source*; a pin may have a type as its fourth item. *values* gives a part's value or fields,
    *labels* {net: label type}."""
    full = {gate: [("Q1", "1", "G")]}
    full.setdefault(drain, []).append(("Q1", "3", "D"))
    full.setdefault(source, []).append(("Q1", "2", "S"))
    for net, pins in nets.items():
        full.setdefault(net, []).extend(pins)
    comps = []
    for ref in sorted({p[0] for pins in full.values() for p in pins}):
        value = values.get(ref, fet if ref == "Q1" else "10k")
        fields = value if isinstance(value, dict) else {"value": value}
        comps.append({"reference": ref, "type": TYPES[ref.rstrip("0123456789")], "lib_id": "", "footprint": "",
                      "pins": [], **fields})
    full = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": False,
                "labels": [{"name": n, "type": labels[n]}] if n in (labels or {}) else [],
                "pins": [dict(component=p[0], pin_number=p[1], pin_name=p[2] if len(p) > 2 else "~",
                              pin_type=p[3] if len(p) > 3 else "passive") for p in pins]} for n, pins in full.items()}
    ctx = build_analysis_context(comps, full, {}, known_power_rails={"VCC", "+5V", "GND"})
    _, matched, fet_pins = sd.detect_bridge_circuits(ctx)
    return next(r for r in sd.detect_transistor_circuits(ctx, matched, fet_pins) if r["reference"] == "Q1")


class Snubber(unittest.TestCase):
    def _data(self, r="10", c="1n", node=(), far="GND", labels=None, **more):
        values = {"R1": r, "C1": c, **more.pop("values", {})}
        nets = {"DRAIN": [("R1", "1")], "M": [("R1", "2"), ("C1", "1"), *node]}
        nets.setdefault(far, []).append(("C1", "2"))
        for net, pins in more.items():
            nets.setdefault(net, []).extend(pins)
        record = _switch(values, nets, labels=labels)
        self.assertEqual(record["has_snubber"], record["snubber_data"] is not None)
        return record["snubber_data"]

    def test_series_rc_across_the_switch(self):
        self.assertEqual(self._data(), {"resistor_ref": "R1", "resistor_ohms": 10.0,
                                        "capacitor_ref": "C1", "capacitor_farads": 1e-9})

    def test_resistance_limit(self):
        self.assertIsNotNone(self._data(r="1k"))
        for r in ("1.02k", "10k", "0", "SEL"):
            with self.subTest(r=r):
                self.assertIsNone(self._data(r=r))

    def test_node_with_a_reader_is_a_filter(self):
        for reader in (("U1", "4", "NRST"), ("Q2", "1", "G"), ("J1", "1"), ("R2", "1")):
            with self.subTest(reader=reader):
                self.assertIsNone(self._data(r="100", c="100n", node=[reader]))

    def test_test_point_and_parallel_parts_keep_it(self):
        self.assertIsNotNone(self._data(node=[("TP1", "1")]))
        # the value is the group's, as the limit reads it
        data = self._data(r="1.5k", node=[("R2", "2"), ("C2", "1")], DRAIN=[("R2", "1")], GND=[("C2", "2")],
                          values={"R2": "1.5k", "C2": "1n"})
        self.assertEqual((data["resistor_ohms"], data["capacitor_farads"]), (750.0, 2e-9))

    def test_node_that_leaves_the_sheet_is_a_filter(self):
        for kind, credited in (("hierarchical_label", False), ("global_label", False), ("label", True)):
            with self.subTest(kind=kind):
                self.assertEqual(self._data(labels={"M": kind}) is not None, credited)

    def test_coupling_capacitor_on_the_node_is_a_signal_path(self):
        self.assertIsNone(self._data(node=[("C2", "1")], values={"C2": "100n"}, NEXT=[("C2", "2")]))

    def test_capacitor_to_another_net_is_no_snubber(self):
        self.assertIsNone(self._data(far="VCC"))

    def test_compensation_pin_on_the_drain_net(self):
        # a charger's loop compensation, with a FET that pulls the pin low to stop it
        for name in ("COM", "COMP", "ITH", "VC", "COMP1", "COM_2", "comp"):
            with self.subTest(name=name):
                self.assertIsNone(self._data(r="120", c="220n", DRAIN=[("U1", "5", name)]))
        self.assertIsNone(self._data(DRAIN=[("U1", "5", "COMP"), ("J1", "1")]))

    def test_common_pin_of_a_part_that_is_no_ic(self):
        for ref in ("K1", "SW1", "J1"):
            with self.subTest(ref=ref):
                self.assertIsNotNone(self._data(DRAIN=[(ref, "1", "COM")]))
        self.assertIsNotNone(self._data(DRAIN=[("J1", "1", "COMP")]))

    def test_other_ic_pins_on_a_switch_node(self):
        for name in ("SW", "VCC", "COMMON", "COMPARE", "VCOM", ""):
            with self.subTest(name=name):
                self.assertIsNotNone(self._data(DRAIN=[("U1", "5", name)]))
        for load in ("L1", "K1", "M1", "T1", "J1", "D1"):
            for name in ("COM", "COM1", "VC"):
                with self.subTest(load=load, name=name):
                    self.assertIsNotNone(self._data(DRAIN=[("U1", "5", name), (load, "1")]))

    def test_vc_that_is_a_supply(self):
        self.assertIsNotNone(self._data(DRAIN=[("U1", "5", "VC", "power_in")]))
        nets = {"+5V": [("R1", "1"), ("U1", "5", "VC")], "M": [("R1", "2"), ("C1", "1")], "GND": [("C1", "2")]}
        self.assertTrue(_switch({"R1": "10", "C1": "1n"}, nets, drain="+5V")["has_snubber"])

    def test_capacitor_without_a_readable_value(self):
        nets = {"DRAIN": [("R1", "1")], "M": [("R1", "2"), ("C1", "1")], "GND": [("C1", "2")]}
        record = _switch({"R1": "10", "C1": "TBD"}, nets)
        self.assertEqual((record["has_snubber"], record["snubber_data"]), (True, None))

    def test_parts_that_are_not_fitted(self):
        for ref, value in (("R1", "10"), ("C1", "1n")):
            with self.subTest(ref=ref):
                self.assertIsNone(self._data(values={ref: {"value": value, "dnp": True}}))
        self.assertIsNotNone(self._data(values={"R1": {"value": "10", "dnp": True},
                                                "C1": {"value": "1n", "dnp": True}, "Q1": {**NMOS, "dnp": True}}))


class GatePull(unittest.TestCase):
    def _pull(self, nets, fet=PMOS, values=None, **kw):
        record = _switch({"R1": "18k", "R2": "100k", **(values or {})}, nets, fet=fet, **kw)
        return (record["gate_pulldown"] or {}).get("reference")

    def test_the_resistor_to_the_source_is_the_pull(self):
        both = [("R1", "1"), ("R2", "1")]
        for drive in ("GND", "/Left2040/VBUS_EN_SINK"):
            with self.subTest(drive=drive):
                self.assertEqual(self._pull({"GATE": both, drive: [("R1", "2")], "VCC": [("R2", "2")]},
                                            source="VCC"), "R2")

    def test_source_without_a_rail_name(self):
        self.assertEqual(self._pull({"GATE": [("R2", "1")], "N1": [("R2", "2")]}, source="N1"), "R2")

    def test_pull_shared_by_two_back_to_back_fets(self):
        nets = {"GATE": [("R2", "1"), ("Q2", "1", "G")], "N1": [("R2", "2"), ("Q2", "2", "S")],
                "VCC": [("Q2", "3", "D")]}
        self.assertEqual(self._pull(nets, source="N1", values={"Q2": PMOS}), "R2")

    def test_series_gate_resistor_is_no_pull(self):
        for fet, source in ((PMOS, "VCC"), (NMOS, "GND")):
            with self.subTest(fet=fet["value"]):
                self.assertIsNone(self._pull({"GATE": [("R1", "1")], "DRV": [("R1", "2"), ("U1", "3", "PA0")]},
                                             fet=fet, source=source))

    def test_pull_to_a_supply_other_than_the_source(self):
        self.assertEqual(self._pull({"GATE": [("R2", "1")], "VCC": [("R2", "2")]}, source="N1"), "R2")

    def test_n_channel_pull_is_the_resistor_to_ground(self):
        nets = {"GATE": [("R1", "1"), ("R2", "1")], "VCC": [("R1", "2")], "GND": [("R2", "2")]}
        self.assertEqual(self._pull(nets, fet=NMOS), "R2")
        beside = {"GATE": [("R1", "1"), ("R2", "1")], "N1": [("R1", "2"), ("J1", "1")], "GND": [("R2", "2")]}
        self.assertEqual(self._pull(beside, fet=NMOS, source="N1"), "R2")

    def test_gate_tied_to_ground_has_no_pull(self):
        # reverse-polarity switches: a load from source to ground, and a link between two grounds
        for source, far in (("N1", "N1"), ("VCC", "VCC"), ("VCC", "GNDA")):
            with self.subTest(source=source, far=far):
                self.assertIsNone(self._pull({"GND": [("R2", "1")], far: [("R2", "2")]}, gate="GND", source=source))

    def test_gate_tied_to_a_supply(self):
        # a backup switch that the main supply turns off, its gate held at the source or at ground without it
        for far in ("N1", "GND"):
            with self.subTest(far=far):
                self.assertEqual(self._pull({"+5V": [("R2", "1")], far: [("R2", "2")]}, gate="+5V", source="N1"), "R2")
        # an N-channel level shifter's pull-up
        self.assertIsNone(self._pull({"VCC": [("R2", "1")], "SDA": [("R2", "2")]}, fet=NMOS, gate="VCC", source="SDA"))

    def test_gate_signal_named_like_a_supply_or_ground(self):
        self.assertEqual(self._pull({"PWR_SW": [("R2", "1"), ("U1", "4", "PB1")], "N1": [("R2", "2")]},
                                    gate="PWR_SW", source="N1"), "R2")
        self.assertEqual(self._pull({"OUT_CGND": [("R2", "1")], "GND": [("R2", "2")]}, fet=NMOS, gate="OUT_CGND"), "R2")

    def test_resistor_that_is_not_fitted_is_no_pull(self):
        nets = {"GATE": [("R2", "1")], "VCC": [("R2", "2")]}
        self.assertIsNone(self._pull(nets, source="VCC", values={"R2": {"value": "100k", "dnp": True}}))
        self.assertIsNone(self._pull({"GATE": [("R2", "1")], "GND": [("R2", "2")]}, fet=NMOS,
                                     values={"R2": {"value": "100k", "dnp": True}}))


class DrainRail(unittest.TestCase):
    def test_p_channel_drain_on_ground_is_no_rail(self):
        for drain, expected in (("GND", False), ("OUT", True), ("VSS", True)):
            with self.subTest(drain=drain):
                self.assertEqual(_switch({}, {}, fet=PMOS, source="VCC", drain=drain)["drain_is_power"], expected)


if __name__ == "__main__":
    unittest.main()
