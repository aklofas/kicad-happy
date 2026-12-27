"""What hangs on a transistor switch: its snubber, its gate pull, the drain's rail flag and the LED it drives."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
import signal_detectors as sd  # noqa: E402
from detector_helpers import is_addressable_led  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

TYPES = {"R": "resistor", "C": "capacitor", "Q": "transistor", "U": "ic", "J": "connector", "TP": "test_point",
         "L": "inductor", "K": "relay", "M": "motor", "T": "transformer", "SW": "switch", "D": "led"}
NMOS = {"value": "2N7002", "lib_id": "Device:Q_NMOS_GSD"}
PMOS = {"value": "AO3401", "lib_id": "Device:Q_PMOS_GSD"}


def _circuits(values, nets, fet=NMOS, source="GND", drain="DRAIN", gate="GATE", labels=None, pins="GDS",
              rails=("VCC", "+5V", "GND")):
    """(context, transistor records), with *nets* ({name: [(ref, pin, pin name)]}) added to its *gate*, *drain* and
    *source*; a pin may have a type as its fourth item. *values* gives a part's value or fields,
    *labels* {net: label type}, *pins* the names of Q1's three pins,
    *rails* the nets with a power symbol."""
    full = {gate: [("Q1", "1", pins[0])]}
    full.setdefault(drain, []).append(("Q1", "3", pins[1]))
    full.setdefault(source, []).append(("Q1", "2", pins[2]))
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
    ctx = build_analysis_context(comps, full, {}, known_power_rails=set(rails))
    _, matched, fet_pins = sd.detect_bridge_circuits(ctx)
    return ctx, sd.detect_transistor_circuits(ctx, matched, fet_pins)


def _switch(*args, **kw):
    """Q1's record."""
    return next(r for r in _circuits(*args, **kw)[1] if r["reference"] == "Q1")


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


NPN = {"value": "BC847", "lib_id": "Device:Q_NPN_BEC"}
PNP = {"value": "BC857", "lib_id": "Device:Q_PNP_BEC"}
BCE = {"pins": "BCE"}


class _Led(unittest.TestCase):
    def _led(self, nets, values=None, **kw):
        """(LED, current resistor, supply) of Q1's LED driver record, or None."""
        ctx, records = _circuits(values or {}, nets, **kw)
        sd.enrich_transistor_led_drivers(ctx, records)
        self.audit = {f["ref"]: f["drive_method"] for f in dd.audit_led_circuits(ctx, records)
                      if f["rule_id"] == "LA-AUD"}
        self.record = next(r for r in records if r["reference"] == "Q1")
        driver = self.record.get("led_driver")
        self.assertEqual(self.record["rule_id"], "LD-DET" if driver else "TR-DET")
        return driver and (driver["led_ref"], driver["current_resistor"], driver["power_rail"])


class LedOnTheTerminal(_Led):
    DIRECT = {"DRAIN": [("D1", "1", "K")], "VCC": [("D1", "2", "A")]}

    def _source(self, values, source, **more):
        """D1 straight on the drain, *source* the other pins of the source net SRC."""
        return self._led({**self.DIRECT, "SRC": source, **more}, values, source="SRC")

    def test_low_side(self):
        for kw in ({}, {"fet": NPN, **BCE}):
            with self.subTest(**kw):
                self.assertEqual(self._led(self.DIRECT, **kw), ("D1", None, "VCC"))
                self.assertEqual(self.record["led_driver"]["current_resistor_value"], "")
                self.assertEqual(self.record["components"], ["Q1", "D1"])
                self.assertEqual(self.audit, {})

    def test_high_side(self):
        nets = {"DRAIN": [("D1", "2", "A")], "GND": [("D1", "1", "K")]}
        for kw in ({"fet": PMOS}, {"fet": PNP, **BCE}):
            with self.subTest(**kw):
                self.assertEqual(self._led(nets, source="VCC", **kw), ("D1", None, None))
                self.assertEqual(self._led({**nets, "SRC": [("R1", "1")], "VCC": [("R1", "2")]}, source="SRC", **kw),
                                 ("D1", "R1", None))
                self.assertNotIn("resistor_ohms", self.record["led_driver"])
                bleeder = {**nets, "SRC": [("R1", "1"), ("R2", "1")], "VCC": [("R2", "2")]}
                bleeder["GND"] = nets["GND"] + [("R1", "2")]
                self.assertEqual(self._led(bleeder, source="SRC", **kw), ("D1", "R2", None))
        # the wrong way round for the switch
        self.assertIsNone(self._led(self.DIRECT, fet=PMOS, source="+5V"))
        self.assertIsNone(self._led(nets))

    def test_emitter_follower(self):
        nets = {"OUT": [("D1", "2", "A")], "GND": [("D1", "1", "K")]}
        self.assertEqual(self._led(nets, fet=NPN, drain="VCC", source="OUT", **BCE), ("D1", None, None))
        nets["OUT"].append(("J1", "1"))
        self.assertIsNone(self._led(nets, fet=NPN, drain="VCC", source="OUT", **BCE))

    def test_what_may_share_the_net(self):
        self.assertEqual(self._led({"DRAIN": [("D1", "1", "K"), ("C1", "1"), ("TP1", "1")], "VCC": [("D1", "2", "A")],
                                    "GND": [("C1", "2")]}), ("D1", None, "VCC"))
        for other in (("J1", "1"), ("K1", "1"), ("M1", "1"), ("L1", "1"), ("U1", "4", "PA0"), ("Q2", "1", "G"),
                      ("R1", "1"), ("SW1", "1")):
            with self.subTest(other=other):
                self.assertIsNone(self._led({"DRAIN": [("D1", "1", "K"), other], "VCC": [("D1", "2", "A"), (other[0], "9")]}))
                self.assertIn("D1", self.audit)

    def test_resistor_at_the_far_side(self):
        for node in ("N1", "VBUS_LED_A"):
            with self.subTest(node=node):
                self.assertIsNone(self._led({"DRAIN": [("D1", "1", "K")], node: [("D1", "2", "A"), ("R1", "1")],
                                             "VCC": [("R1", "2")]}))
                self.assertEqual(self.audit, {"D1": "resistor_limited"})

    def test_far_side_that_is_no_supply(self):
        self.assertIsNone(self._led({"DRAIN": [("D1", "1", "K")], "N1": [("D1", "2", "A"), ("J1", "1")]}))

    def test_supply_that_a_resistor_joins_to_another(self):
        self.assertEqual(self._led({"DRAIN": [("D1", "1", "K")], "VCC": [("D1", "2", "A"), ("R1", "1")],
                                    "+5V": [("R1", "2")]}), ("D1", None, "VCC"))

    def test_multi_pin_led_is_not_read(self):
        self.assertIsNone(self._led({"DRAIN": [("D1", "1", "RK")], "VCC": [("D1", "2", "A")], "N1": [("D1", "3", "GK")]}))

    def test_supply_known_by_its_name_only(self):
        nets = {"DRAIN": [("D1", "1", "K")], "VBUS": [("D1", "2", "A"), ("R1", "1"), ("R2", "1")],
                "VCC": [("R1", "2")], "EN": [("R2", "2")]}
        self.assertEqual(self._led(nets, {"R1": "5m"}), ("D1", None, "VBUS"))
        self.assertIsNone(self._led(nets, {"R1": "10"}))

    def test_led_node_named_like_a_supply_or_ground(self):
        for node in ("VBUS_LED_A", "3V3_LED", "5V_LED", "VOUT"):
            for far in ([("Q2", "3", "D")], [("J1", "1")], []):
                with self.subTest(node=node, far=far):
                    nets = {"DRAIN": [("D1", "1", "K")], node: [("D1", "2", "A"), ("D2", "2", "A"), ("TP1", "1"),
                                                                ("R1", "1")], "N5": [("R1", "2"), *far]}
                    self.assertIsNone(self._led(nets, {"R1": "330", "Q2": PMOS}))
                    self.assertIsNone(self._led(nets, {"R1": "SEL", "Q2": PMOS}))
                    self.assertEqual(self._led(nets, {"R1": "0", "Q2": PMOS}), ("D1", None, node))
        self.assertIsNone(self._led({"DRAIN": [("D1", "2", "A")], "LED_GND": [("D1", "1", "K"), ("R1", "1")],
                                     "N5": [("R1", "2"), ("J1", "1")]}, {"R1": "330"}, fet=PMOS, source="VCC"))

    def test_supply_without_a_symbol(self):
        # a sheet read alone: other parts, or no resistor, sit on the supply
        for more in ([], [("C1", "1")], [("R1", "1"), ("R2", "1")], [("R1", "1"), ("U1", "8", "PA0")]):
            with self.subTest(more=more):
                nets = {"DRAIN": [("D1", "1", "K")], "+5V": [("D1", "2", "A"), *more],
                        "N5": [(p[0], "2") for p in more if p[0] != "U1"]}
                self.assertEqual(self._led(nets, rails=()), ("D1", None, "+5V"))

    def test_string(self):
        nets = {"DRAIN": [("D1", "1", "K")], "N1": [("D1", "2", "A"), ("D2", "1", "K")], "VCC": [("D2", "2", "A")]}
        self.assertEqual(self._led(nets), ("D1", None, "VCC"))
        self.assertIsNone(self._led(nets, {"D2": {"value": "red", "dnp": True}}))

    def test_led_that_is_not_fitted(self):
        self.assertIsNone(self._led(self.DIRECT, {"D1": {"value": "red", "dnp": True}}))
        self.assertEqual(self._led(self.DIRECT, {"D1": {"value": "red", "dnp": True}, "Q1": {**NMOS, "dnp": True}}),
                         ("D1", None, "VCC"))

    def test_resistor_in_the_source(self):
        self.assertEqual(self._source({"R1": "47"}, [("R1", "1")], GND=[("R1", "2")]), ("D1", "R1", "VCC"))
        driver = self.record["led_driver"]
        self.assertEqual((driver["current_resistor_value"], driver["resistor_ohms"]), ("47", 47.0))
        self.assertEqual(self.record["components"], ["Q1", "D1", "R1"])

    def test_current_sink_with_a_sense_line(self):
        for pins in ([("R2", "1"), ("R1", "1")], [("U1", "2", "-"), ("R1", "1"), ("R2", "1")]):
            with self.subTest(pins=pins):
                self.assertEqual(self._source({"R1": "10", "R2": "1k"}, pins, GND=[("R1", "2")],
                                              FB=[("R2", "2"), ("U1", "3", "FB")]), ("D1", "R1", "VCC"))

    def test_resistor_to_a_negative_supply(self):
        self.assertEqual(self._source({}, [("R1", "1"), ("D3", "1")], **{"-12V": [("R1", "2")]}), ("D1", "R1", "VCC"))

    def test_resistor_to_a_logic_output(self):
        self.assertEqual(self._source({}, [("R1", "1"), ("C1", "1")], ROW=[("R1", "2"), ("U1", "3", "PA0")],
                                      GND=[("C1", "2")]), ("D1", "R1", "VCC"))

    def test_resistor_without_a_readable_value_is_named(self):
        self.assertEqual(self._source({"R1": "SEL"}, [("R1", "1")], GND=[("R1", "2")]), ("D1", "R1", "VCC"))
        self.assertNotIn("resistor_ohms", self.record["led_driver"])

    def test_zero_ohm_link_limits_nothing(self):
        self.assertEqual(self._source({"R1": "0"}, [("R1", "1")], GND=[("R1", "2")]), ("D1", None, "VCC"))

    def test_resistor_behind_a_node_named_like_ground_or_supply(self):
        for node in ("LED_GND", "GND_LED", "GND_SENSE", "ISENSE_GND", "PGND_S"):
            for more in ({}, {"OTHER": [("Q2", "3", "D")], node: [("Q2", "2", "S")]},
                         {"FB": [("R2", "2"), ("U1", "3", "FB")], node: [("R2", "1")]},
                         {node: [("U1", "2", "-"), ("C1", "1")]}):
                for value in ("47", "SEL"):
                    with self.subTest(node=node, more=more, value=value):
                        nets = {**self.DIRECT, "GND": [("R1", "2")], **more}
                        nets[node] = [("R1", "1"), *more.get(node, [])]
                        self.assertEqual(self._led(nets, {"R1": value, "Q2": NMOS}, source=node), ("D1", "R1", "VCC"))
        # both nets without a symbol
        nets = {**self.DIRECT, "LED_GND": [("R1", "1"), ("Q2", "2", "S")], "GND": [("R1", "2")], "OTHER": [("Q2", "3", "D")]}
        self.assertEqual(self._led(nets, {"R1": "47", "Q2": NMOS}, source="LED_GND", rails=()), ("D1", "R1", "VCC"))
        nets = {"DRAIN": [("D1", "2", "A")], "GND": [("D1", "1", "K")], "VLED": [("R1", "1")], "VCC": [("R1", "2")]}
        self.assertEqual(self._led(nets, {"R1": "47"}, fet=PMOS, source="VLED"), ("D1", "R1", None))

    def test_resistor_to_the_ground_the_gate_is_on(self):
        for source in ("SRC", "GND_SENSE"):
            for kw in ({}, {"fet": NPN, **BCE}):
                with self.subTest(source=source, **kw):
                    nets = {**self.DIRECT, source: [("R1", "1")], "GND": [("R1", "2")]}
                    self.assertEqual(self._led(nets, {"R1": "47"}, gate="GND", source=source, **kw), ("D1", "R1", "VCC"))

    def test_source_on_a_ground_or_supply_without_a_symbol(self):
        for name, pins, more in (
                ("alone", [], {}),
                ("gate pull", [("R1", "1")], {"GATE": [("R1", "2")]}),
                ("pull on a signal", [("R1", "1")], {"SIG": [("R1", "2")]}),
                ("link", [("R1", "1")], {"AGND": [("R1", "2")]}),
                ("filter to another ground", [("R2", "1"), ("U1", "4", "PA0")], {"AGND": [("R2", "2")]})):
            with self.subTest(name):
                self.assertEqual(self._led({**self.DIRECT, "GND": pins, **more}, {"R1": "0" if name == "link" else "10k",
                                                                                "R2": "10"}, rails=()), ("D1", None, "VCC"))
        # with a symbol it is ground, whatever a resistor joins it to
        nets = {**self.DIRECT, "GND": [("R1", "1")], "AGND": [("R1", "2")]}
        self.assertEqual(self._led(nets, {"R1": "10"}), ("D1", None, "VCC"))
        high = {"DRAIN": [("D1", "2", "A")], "GND": [("D1", "1", "K")]}
        for name, pins, more in (
                ("gate pull", [("R1", "1")], {"PWR_G": [("R1", "2")]}),
                ("filter", [("R1", "1"), ("U1", "8", "PA0")], {"VCC": [("R1", "2")]}),
                ("shunt", [("R2", "1")], {"VCC": [("R2", "2")]})):
            with self.subTest(name):
                self.assertEqual(self._led({**high, "+5V": pins, **more}, {"R1": "100", "R2": "0.1"}, fet=PMOS, gate="PWR_G",
                                           source="+5V", rails=("VCC", "GND")), ("D1", None, None))

    def test_source_path_that_cannot_be_read(self):
        for name, pins, more in (
                ("another switch", [("Q2", "3", "D")], {"N2": [("Q2", "2", "S")]}),
                ("an IC", [("U1", "3", "ISET")], {}),
                ("an IC and a resistor", [("R1", "1"), ("U1", "3", "ISET")], {"FB": [("R1", "2")]}),
                ("a three-pin resistor", [("R1", "1")], {"GND": [("R1", "2")], "W": [("R1", "3")]}),
                ("nothing", [], {}),
                ("level shifter", [("R1", "1"), ("U1", "3", "SDA")], {"+5V": [("R1", "2")]}),
                ("pull-up alone", [("R1", "1")], {"+5V": [("R1", "2")]}),
                ("gate pull alone", [("R1", "1")], {"GATE": [("R1", "2")]})):
            with self.subTest(name):
                self.assertIsNone(self._source({"Q2": NMOS}, pins, **more))
        self.assertIsNone(self._source({"R1": {"value": "47", "dnp": True}}, [("R1", "1")], GND=[("R1", "2")]))


class LedBehindItsResistor(_Led):
    # pin number, name and net of each LED pin; the transistor's resistor is on net B
    def _rgb(self, *pins, value="RGB", **kw):
        nets = {"DRAIN": [("R1", "1")], "B": [("R1", "2")]}
        for number, name, net in pins:
            nets.setdefault(net, []).append(("D1", number, name))
        return self._led(nets, {"R1": "330", "D1": {"value": value, "lib_id": "Device:LED"}}, **kw)

    def test_each_channel_of_a_common_anode_led(self):
        nets = {"VCC": [("D1", "1", "A")]}
        for n, die in enumerate(("RK", "GK", "BK"), 2):
            nets[die] = [("D1", str(n), die), (f"R{n}", "2")]
            nets[f"DRAIN{n}"] = [(f"R{n}", "1"), (f"Q{n}", "3", "D")]
            nets.setdefault("GND", []).append((f"Q{n}", "2", "S"))
            nets[f"EN{n}"] = [(f"Q{n}", "1", "G")]
        ctx, records = _circuits({f"Q{n}": NMOS for n in (2, 3, 4)}, nets)
        sd.enrich_transistor_led_drivers(ctx, records)
        self.assertEqual({r["reference"]: [r["led_driver"][k] for k in ("led_ref", "current_resistor", "power_rail")]
                          for r in records if "led_driver" in r},
                         {f"Q{n}": ["D1", f"R{n}", "VCC"] for n in (2, 3, 4)})

    def test_supply_of_the_same_die(self):
        for names in (("K2", "A2", "A1", "K1"), ("GK", "GA", "RA", "RK"), ("K_GREEN", "A_GREEN", "A_RED", "K_RED"),
                      ("CATHODE_2", "ANODE_2", "ANODE_1", "CATHODE_1")):
            with self.subTest(names=names):
                own, supply, other, other_low = names
                self.assertEqual(self._rgb(("1", other, "+5V"), ("2", other_low, "GND"), ("3", supply, "VCC"),
                                           ("4", own, "B")), ("D1", "R1", "VCC"))
        # the die's own supply end is a plain net; the other die's supply is not its rail
        self.assertEqual(self._rgb(("1", "A1", "+5V"), ("2", "K1", "N1"), ("3", "A2", "ROW"), ("4", "K2", "B")),
                         ("D1", "R1", None))

    def test_common_pin(self):
        for own, common in (("R", "A"), ("C_{R}", "A"), ("GRN", "C"), ("R-", "COM+"), ("K_BLUE", "COM_A"), ("K1", "A")):
            with self.subTest(own=own):
                self.assertEqual(self._rgb(("1", own, "B"), ("2", "PAD", "GND"), ("3", common, "VCC")),
                                 ("D1", "R1", "VCC"))

    def test_pins_without_names(self):
        self.assertEqual(self._rgb(("1", "~", "N1"), ("2", "~", "VCC"), ("3", "~", "B")), ("D1", "R1", "VCC"))
        self.assertEqual(self._rgb(("1", "~", "GND"), ("2", "~", "VCC"), ("3", "~", "B")), ("D1", "R1", None))

    def test_led_with_its_own_driver(self):
        pins = (("1", "VDD", "VCC"), ("3", "VSS", "GND"), ("4", "DIN", "B"))
        for value in ("XL-5050RGBC-2812B", "WS2812B", "SMART"):
            with self.subTest(value=value):
                self.assertIsNone(self._rgb(*pins, value=value))
        self.assertIsNone(self._rgb(*((n, "~", net) for n, _, net in pins), value="WS2812B"))

    def test_parts_that_are_not_fitted(self):
        nets = {"DRAIN": [("R1", "1")], "B": [("R1", "2"), ("D1", "1", "K")], "VCC": [("D1", "2", "A")]}
        self.assertEqual(self._led(nets), ("D1", "R1", "VCC"))
        for ref in ("R1", "D1"):
            with self.subTest(ref=ref):
                self.assertIsNone(self._led(nets, {ref: {"value": "330", "dnp": True}}))

    def test_different_parts_that_share_a_reference(self):
        far = {"VCC": [("D1", "2", "A")]}
        behind = {"DRAIN": [("R1", "1")], "B": [("R1", "2"), ("D1", "1", "RK")], "N1": [("D1", "3", "GK")], **far}
        two_pin = {"DRAIN": [("R1", "1")], "B": [("R1", "2"), ("D1", "1", "K")], **far}
        direct = {"DRAIN": [("D1", "1", "K")], "SRC": [("R1", "1")], "GND": [("R1", "2")], **far}
        for ref, nets, source in (("D1", behind, "GND"), ("D1", two_pin, "GND"), ("R1", two_pin, "GND"),
                                  ("R1", direct, "SRC"), ("D1", direct, "SRC")):
            with self.subTest(ref=ref, source=source, nets=nets):
                ctx, records = _circuits({}, nets, source=source)
                ctx.components.append({**ctx.comp_lookup[ref], "value": "other"})
                sd.enrich_transistor_led_drivers(ctx, records)
                self.assertNotIn("led_driver", records[0])
                ctx.components[-1] = dict(ctx.comp_lookup[ref])
                sd.enrich_transistor_led_drivers(ctx, records)
                self.assertEqual(records[0]["led_driver"]["led_ref"], "D1")

    def test_pull_up_to_a_supply_without_a_supply_name(self):
        def led(*pin):
            return self._led({"DRAIN": [("R1", "1")], "SYS": [("R1", "2"), ("D1", "2", "A"), pin], "K": [("D1", "1", "K")]})
        self.assertIsNone(led("U1", "8", "VDD"))
        self.assertIsNone(led("SW1", "8", "VDD", "power_in"))
        self.assertEqual(led("U1", "8", "PA0"), ("D1", "R1", None))


class AddressableNames(unittest.TestCase):
    def test_names(self):
        for value, expected in (("XL-1010RGBC-2812B-S", True), ("IN-PI55TATPRPGPB", True), ("Inolux_IN-PI554FCH", True),
                                ("XL-1615RGBC-RF", False), ("LED_RGBC", False), ("IN-P55TAT", False)):
            with self.subTest(value=value):
                self.assertEqual(is_addressable_led({"value": value, "lib_id": "Device:LED"}), expected)


if __name__ == "__main__":
    unittest.main()
