import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context
from signal_detectors import audit_power_pin_dc_paths


def _pp001(components, nets, flagged=(), labels=None, standalone_sheet=False, **kw):
    # A pin is (ref, number, type) or (ref, number, type, name); *flagged* nets carry a PWR_FLAG.
    full = {n: {"name": n, "point_count": 0, "no_connect": False, "has_pwr_flag": n in flagged,
                "labels": (labels or {}).get(n, []),
                "pins": [dict(component=p[0], pin_number=p[1], pin_name=p[3] if len(p) > 3 else "",
                              pin_type=p[2]) for p in pins]}
            for n, pins in nets.items()}
    ctx = build_analysis_context(components, full, {}, known_power_rails={"+5V"})
    ctx.standalone_sheet = standalone_sheet
    return [f for f in audit_power_pin_dc_paths(ctx, **kw) if f["rule_id"] == "PP-001"]


U = {"reference": "U1", "type": "ic", "value": "RTC"}
C = {"reference": "C1", "type": "capacitor", "value": "100n"}


class BatteryEntry(unittest.TestCase):
    def test_battery_on_the_pin_net_feeds_it(self):
        bt = {"reference": "BT1", "type": "battery", "value": "CR2032"}
        nets = {"Net-(BT1-Pad1)": [("U1", "1", "power_in"), ("BT1", "1", "passive"), ("C1", "1", "passive")],
                "GND": [("BT1", "2", "passive"), ("C1", "2", "passive")]}
        self.assertEqual(_pp001([U, C, bt], nets), [])

    def test_battery_behind_a_ferrite_feeds_the_pin(self):
        bt = {"reference": "BT1", "type": "battery", "value": "18650"}
        fb = {"reference": "FB1", "type": "ferrite_bead", "value": "600R"}
        nets = {"N_CELL": [("BT1", "1", "passive"), ("FB1", "1", "passive")],
                "N_U1": [("U1", "1", "power_in"), ("FB1", "2", "passive"), ("C1", "1", "passive")],
                "GND": [("BT1", "2", "passive"), ("C1", "2", "passive")]}
        self.assertEqual(_pp001([U, C, bt, fb], nets), [])


class RegulatorOutputRail(unittest.TestCase):
    NETS = {"__unnamed_4": [("U3", "2", "output"), ("F1", "1", "passive")],
            "N_U1": [("U1", "1", "power_in"), ("F1", "2", "passive"), ("C1", "1", "passive")],
            "GND": [("C1", "2", "passive")]}
    PARTS = [U, C, {"reference": "U3", "type": "ic", "value": "LM317"},
             {"reference": "F1", "type": "fuse", "value": "500mA"}]

    def test_unnamed_regulator_output_feeds_the_pin_through_a_fuse(self):
        self.assertEqual(_pp001(self.PARTS, self.NETS, power_regulators=[{"output_rail": "__unnamed_4"}]), [])

    def test_the_same_net_without_a_regulator_record_is_fed_by_its_output_pin(self):
        self.assertEqual(_pp001(self.PARTS, self.NETS), [])
        undriven = dict(self.NETS, __unnamed_4=[("U3", "2", "passive"), ("F1", "1", "passive")])
        self.assertEqual(len(_pp001(self.PARTS, undriven)), 1)

    def test_a_regulator_record_naming_ground_does_not_make_ground_a_rail(self):
        nets = {"GND": [("U3", "2", "output"), ("F1", "1", "passive"), ("C1", "2", "passive")],
                "N_U1": [("U1", "1", "power_in"), ("F1", "2", "passive"), ("C1", "1", "passive")]}
        self.assertEqual(len(_pp001(self.PARTS, nets, power_regulators=[{"output_rail": "GND"}])), 1)


class SeriesResistorSupply(unittest.TestCase):
    def _fed_through(self, r):
        nets = {"+5V": [("R1", "1", "passive")],
                "N_U1": [("U1", "1", "power_in"), ("R1", "2", "passive"), ("C1", "1", "passive")],
                "GND": [("C1", "2", "passive")]}
        return _pp001([U, C, dict({"reference": "R1", "type": "resistor"}, **r)], nets)

    def test_a_filter_resistor_straight_from_a_rail_feeds_the_pin(self):
        for value in ("10", "100", "1k"):
            self.assertEqual(self._fed_through({"value": value}), [], value)

    def test_a_filter_resistor_written_with_e_feeds_the_pin(self):
        for value in ("0E", "100E", "4E7"):
            self.assertEqual(self._fed_through({"value": value}), [], value)

    def test_a_large_resistor_from_a_rail_does_not(self):
        self.assertEqual(len(self._fed_through({"value": "10k"})), 1)

    def test_an_unfitted_resistor_does_not(self):
        self.assertEqual(len(self._fed_through({"value": "100", "dnp": True})), 1)
        self.assertEqual(len(self._fed_through({"value": "100", "on_board": False})), 1)

    def test_the_walk_does_not_go_on_past_the_resistor(self):
        # The pin's own net has no capacitor; one sits past the 240 ohm resistor.
        nets = {"N_ZQ": [("U1", "1", "power_in"), ("R1", "2", "passive")],
                "N_FAR": [("R1", "1", "passive"), ("C1", "1", "passive")],
                "GND": [("C1", "2", "passive")]}
        self.assertEqual(_pp001([U, C, {"reference": "R1", "type": "resistor", "value": "240"}], nets), [])

    def test_a_resistor_to_ground_does_not_feed_even_with_a_connector_on_ground(self):
        parts = [U, C, {"reference": "J1", "type": "connector", "value": "Conn_01x02"},
                 {"reference": "R1", "type": "resistor", "value": "470"}]
        nets = {"N_U1": [("U1", "1", "power_in"), ("R1", "2", "passive"), ("C1", "1", "passive")],
                "GND": [("R1", "1", "passive"), ("C1", "2", "passive"), ("J1", "2", "passive")]}
        self.assertEqual(len(_pp001(parts, nets)), 1)

    def test_a_resistor_to_a_net_that_is_not_a_rail_does_not_feed(self):
        parts = [U, C, {"reference": "C2", "type": "capacitor", "value": "1u"},
                 {"reference": "R1", "type": "resistor", "value": "100"}]
        nets = {"N_FAR": [("R1", "1", "passive"), ("C2", "1", "passive")],
                "N_U1": [("U1", "1", "power_in"), ("R1", "2", "passive"), ("C1", "1", "passive")],
                "GND": [("C1", "2", "passive"), ("C2", "2", "passive")]}
        self.assertEqual(len(_pp001(parts, nets)), 1)


class OwnSourceOnTheNet(unittest.TestCase):
    """A net with its own source is a rail whatever its name."""
    U3 = {"reference": "U3", "type": "ic", "value": "LM393"}

    def test_a_power_output_pin_feeds_a_net_without_a_rail_name(self):
        # A logic input strapped to the net keeps it from being a rail by its pins alone.
        parts = [C, self.U3, {"reference": "U1", "type": "ic", "value": "L78L05"},
                 {"reference": "U9", "type": "ic", "value": "74HC74"}]
        nets = {"V5": [("U1", "3", "power_out", "OUT"), ("U3", "8", "power_in", "VDD"), ("C1", "1", "passive"),
                       ("U9", "2", "input", "D1")],
                "GND": [("C1", "2", "passive")]}
        self.assertEqual(_pp001(parts, nets), [])
        nets["V5"][0] = ("U1", "3", "passive", "OUT")
        self.assertEqual(len(_pp001(parts, nets)), 1)

    def test_a_power_output_pin_on_ground_does_not_make_ground_a_rail(self):
        parts = [U, C, self.U3, {"reference": "F1", "type": "fuse", "value": "500mA"}]
        nets = {"N_U1": [("U1", "1", "power_in"), ("F1", "2", "passive"), ("C1", "1", "passive")],
                "GND": [("F1", "1", "passive"), ("C1", "2", "passive"), ("U3", "4", "power_out", "GND")]}
        self.assertEqual(len(_pp001(parts, nets)), 1)

    def test_a_strap_or_supply_named_output_is_not_a_source(self):
        for pin_name in ("~{RESET}", "EN", "VCC"):
            nets = {"__unnamed_5": [("U3", "3", "output", pin_name), ("U1", "1", "power_in", "VDD"),
                                    ("C1", "1", "passive")],
                    "GND": [("C1", "2", "passive")]}
            self.assertEqual(len(_pp001([U, C, self.U3], nets)), 1, pin_name)


class PowerFlagSource(unittest.TestCase):
    """A PWR_FLAG marks a supply only beside something that can bring DC in."""

    def test_pwr_flag_beside_a_diode_is_fed(self):
        parts = [U, C, {"reference": "D1", "type": "diode", "value": "SS34"}]
        nets = {"__unnamed_3": [("U1", "1", "power_in", "VIN"), ("C1", "1", "passive"), ("D1", "1", "passive")],
                "__unnamed_2": [("D1", "2", "passive")],
                "GND": [("C1", "2", "passive")]}
        self.assertEqual(len(_pp001(parts, nets)), 1)
        self.assertEqual(_pp001(parts, nets, flagged={"__unnamed_3"}), [])

    def test_pwr_flag_on_capacitor_only_net_keeps_the_error(self):
        # The supply reaches VCC through a series capacitor; the flag only quiets ERC.
        series = {"/5V": [("C3", "1", "passive"), ("J1", "1", "passive")],
                  "__unnamed_1": [("U10", "1", "power_in", "VCC"), ("C3", "2", "passive")]}
        parts = [{"reference": "U10", "type": "ic", "value": "ATtiny1616"},
                 {"reference": "C3", "type": "capacitor", "value": "100n"},
                 {"reference": "J1", "type": "connector", "value": "Conn_01x02"}]
        self.assertEqual(len(_pp001(parts, series, flagged={"__unnamed_1"})), 1)
        # Supply pins and a decoupling capacitor alone, VDDIO left unconnected.
        floating = {"__unnamed_7": [("U1", "3", "power_in", "VDD"), ("U1", "28", "power_in", "VDDIO"),
                                    ("C1", "1", "passive")],
                    "GND": [("C1", "2", "passive")]}
        self.assertEqual(len(_pp001([U, C], floating, flagged={"__unnamed_7"})), 2)
        # An LED beside the capacitor brings no supply either.
        led = {"__unnamed_9": [("U1", "1", "power_in", "GND"), ("C1", "1", "passive"), ("D1", "1", "passive")],
               "__unnamed_8": [("D1", "2", "passive")],
               "GND": [("C1", "2", "passive")]}
        parts = [U, C, {"reference": "D1", "type": "led", "value": "RED"}]
        self.assertEqual(len(_pp001(parts, led, flagged={"__unnamed_9"})), 1)

    def test_pwr_flag_with_hierarchical_label_is_fed(self):
        # A sub-sheet read alone: its supply arrives through the sheet's label.
        parts = [U, C, {"reference": "U8", "type": "ic", "value": "TPS62840"}]
        for kind in ("hierarchical_label", "global_label"):
            nets = {"SYS": [("U1", "2", "power_in", "SYS"), ("C1", "1", "passive"), ("U8", "10", "power_in", "VIN"),
                            ("U8", "3", "input", "EN")],
                    "GND": [("C1", "2", "passive")]}
            labels = {"SYS": [{"name": "SYS", "type": kind}]}
            self.assertEqual(len(_pp001(parts, nets, labels=labels)), 2, kind)
            self.assertEqual(_pp001(parts, nets, flagged={"SYS"}, labels=labels), [], kind)

    def test_pwr_flag_with_connector_is_fed(self):
        parts = [U, C, {"reference": "J1", "type": "connector", "value": "Conn_01x02"}]
        nets = {"__unnamed_2": [("U1", "1", "power_in", "VCC"), ("C1", "1", "passive"), ("J1", "1", "passive")],
                "GND": [("C1", "2", "passive"), ("J1", "2", "passive")]}
        self.assertEqual(_pp001(parts, nets, flagged={"__unnamed_2"}), [])

    def test_pwr_flag_reached_only_through_the_walked_part_keeps_the_error(self):
        # The flag sits on a net the walk reaches through a ferrite, a feed resistor or a
        # switch, and that part leads back to the pin's own net: nothing brings DC in.
        for part in ({"reference": "FB1", "type": "ferrite_bead", "value": "600R"},
                     {"reference": "FB1", "type": "resistor", "value": "100"},
                     {"reference": "FB1", "type": "switch", "value": "SW_SPST"}):
            nets = {"__unnamed_0": [("U1", "12", "power_in", "VCC"), ("C1", "1", "passive"), ("FB1", "2", "passive")],
                    "__unnamed_7": [("FB1", "1", "passive")],
                    "GND": [("C1", "2", "passive")]}
            with self.subTest(part["type"]):
                self.assertEqual(len(_pp001([U, C, part], nets, flagged={"__unnamed_7"})), 1)

    def test_pwr_flag_reached_through_a_part_is_fed_by_another_feed_beside_it(self):
        fb = {"reference": "FB1", "type": "ferrite_bead", "value": "600R"}
        nets = {"__unnamed_0": [("U1", "12", "power_in", "VCC"), ("C1", "1", "passive"), ("FB1", "2", "passive")],
                "__unnamed_7": [("FB1", "1", "passive"), ("D1", "1", "passive")],
                "__unnamed_8": [("D1", "2", "passive")],
                "GND": [("C1", "2", "passive")]}
        parts = [U, C, fb, {"reference": "D1", "type": "diode", "value": "SS34"}]
        self.assertEqual(_pp001(parts, nets, flagged={"__unnamed_7"}), [])
        nets["__unnamed_7"] = [("FB1", "1", "passive")]
        labels = {"__unnamed_7": [{"name": "VBUS_IN", "type": "global_label"}]}
        self.assertEqual(_pp001([U, C, fb], nets, flagged={"__unnamed_7"}, labels=labels), [])


class PowerSwitchSupply(unittest.TestCase):
    SW = {"reference": "SW1", "type": "switch", "value": "SW_SPDT"}
    C2 = {"reference": "C2", "type": "capacitor", "value": "10u"}

    def test_supply_through_an_on_off_switch_is_fed(self):
        bt = {"reference": "BT1", "type": "battery", "value": "2xAA"}
        # The switched supply also biases an op-amp input through R2 to ground.
        r2 = {"reference": "R2", "type": "resistor", "value": "10k"}
        from_battery = {"BT+": [("BT1", "1", "passive"), ("SW1", "2", "passive")],
                        "BP": [("U1", "8", "power_in", "V+"), ("C1", "1", "passive"), ("C2", "1", "passive"),
                               ("SW1", "1", "passive"), ("R2", "1", "passive")],
                        "__unnamed_6": [("SW1", "3", "passive")],
                        "GND": [("BT1", "2", "passive"), ("C1", "2", "passive"), ("C2", "2", "passive"),
                                ("R2", "2", "passive")]}
        self.assertEqual(_pp001([U, C, self.C2, self.SW, bt, r2], from_battery), [])
        from_rail = {"+5V": [("SW1", "2", "passive")],
                     "BP": [("U1", "8", "power_in", "V+"), ("C1", "1", "passive"), ("SW1", "1", "passive"),
                            ("R2", "1", "passive")],
                     "GND": [("C1", "2", "passive"), ("R2", "2", "passive")]}
        self.assertEqual(_pp001([U, C, self.SW, r2], from_rail), [])

    def test_a_switch_to_a_net_of_capacitors_is_not_a_supply(self):
        # The walk does not cross the switch: no capacitor behind it is the pin's.
        nets = {"__unnamed_10": [("U1", "1", "power_in", "VCC"), ("SW1", "1", "passive")],
                "__unnamed_9": [("SW1", "2", "passive"), ("C2", "1", "passive")],
                "GND": [("C2", "2", "passive")]}
        self.assertEqual(_pp001([U, self.C2, self.SW], nets), [])
        nets["__unnamed_10"].append(("C1", "1", "passive"))
        nets["GND"].append(("C1", "2", "passive"))
        self.assertEqual(len(_pp001([U, C, self.C2, self.SW], nets)), 1)


U2 = {"reference": "U2", "type": "ic", "value": "74HC74"}
FB = {"reference": "FB1", "type": "ferrite_bead", "value": "600R"}
# A logic input on a net keeps it from being a rail by its pins alone.
LOGIC = ("U2", "2", "input", "D")


class PowerSymbolRail(unittest.TestCase):
    """A net with a power symbol is a rail even when its name is not read as one."""

    PARTS = [U, C, U2, FB]

    def _nets(self, *symbol):
        return {"VSOLAR": [("U1", "1", "power_in", "VIN"), ("C1", "1", "passive"), LOGIC, *symbol],
                "GND": [("C1", "2", "passive")]}

    def test_a_power_symbol_on_the_pin_net_feeds_it(self):
        self.assertEqual(_pp001(self.PARTS, self._nets(("#PWR01", "1", "power_in", "VSOLAR"))), [])

    def test_a_power_symbol_behind_a_ferrite_feeds_the_pin(self):
        nets = {"VSOLAR": [("FB1", "1", "passive"), ("#PWR01", "1", "power_in", "VSOLAR")],
                "N_U1": [("U1", "1", "power_in", "VIN"), ("FB1", "2", "passive"), ("C1", "1", "passive"), LOGIC],
                "GND": [("C1", "2", "passive")]}
        self.assertEqual(_pp001(self.PARTS, nets), [])
        nets["VSOLAR"].pop()
        self.assertEqual(len(_pp001(self.PARTS, nets)), 1)

    def test_the_same_net_without_a_symbol_or_with_a_flag_alone_is_not_fed(self):
        self.assertEqual(len(_pp001(self.PARTS, self._nets())), 1)
        self.assertEqual(len(_pp001(self.PARTS, self._nets(("#FLG01", "1", "power_in", "pwr")))), 1)

    def test_a_ground_symbol_does_not_feed_a_supply_pin(self):
        nets = {"N_U1": [("U1", "1", "power_in", "VIN"), ("FB1", "2", "passive"), ("C1", "1", "passive"), LOGIC],
                "GND": [("FB1", "1", "passive"), ("C1", "2", "passive"), ("#PWR02", "1", "power_in", "GND")]}
        self.assertEqual(len(_pp001(self.PARTS, nets)), 1)


class SupplyLabelOnASheetReadAlone(unittest.TestCase):
    """The supply may come through a global or hierarchical label from a sheet that was not read."""

    PARTS = [U, C, U2, FB]
    DIRECT = {"CORE": [("U1", "1", "power_in", "VDD"), ("C1", "1", "passive"), LOGIC],
              "GND": [("C1", "2", "passive")]}
    BEHIND_FERRITE = {"CORE": [("FB1", "1", "passive")],
                      "N_U1": [("U1", "1", "power_in", "VDD"), ("FB1", "2", "passive"), ("C1", "1", "passive"), LOGIC],
                      "GND": [("C1", "2", "passive")]}

    def _count(self, nets, kind, *, alone, on="CORE"):
        return len(_pp001(self.PARTS, nets, labels={on: [{"name": on, "type": kind}]}, standalone_sheet=alone))

    def test_a_label_that_leaves_the_sheet_feeds_the_pin(self):
        for nets in (self.DIRECT, self.BEHIND_FERRITE):
            for kind in ("hierarchical_label", "global_label"):
                self.assertEqual(self._count(nets, kind, alone=True), 0, kind)

    def test_the_same_label_on_a_whole_design_keeps_the_error(self):
        for nets in (self.DIRECT, self.BEHIND_FERRITE):
            for kind in ("hierarchical_label", "global_label"):
                self.assertEqual(self._count(nets, kind, alone=False), 1, kind)

    def test_the_port_of_a_child_sheet_that_was_read_keeps_the_error(self):
        # A child's hierarchical label carries its sheet's path; both ends of it were read.
        label = {"name": "/0e77ea5f-a8d9-4cb8-9c5e-0bb418b0c4fd/CORE", "type": "hierarchical_label"}
        self.assertEqual(len(_pp001(self.PARTS, self.DIRECT, labels={"CORE": [label]}, standalone_sheet=True)), 1)
        own = {"name": "CORE", "type": "hierarchical_label"}
        self.assertEqual(_pp001(self.PARTS, self.DIRECT, labels={"CORE": [label, own]}, standalone_sheet=True), [])

    def _behind(self, part, kind, *, alone):
        """CORE, labelled, reaches the pin's net only through *part*."""
        nets = {"CORE": [(part["reference"], "1", "passive")],
                "N_U1": [("U1", "1", "power_in", "VDD"), (part["reference"], "2", "passive"), ("C1", "1", "passive"), LOGIC],
                "GND": [("C1", "2", "passive")]}
        return len(_pp001([U, C, U2, part], nets, labels={"CORE": [{"name": "CORE", "type": kind}]},
                          standalone_sheet=alone))

    def test_a_label_behind_a_filter_resistor_feeds_the_pin(self):
        for kind in ("hierarchical_label", "global_label"):
            r = {"reference": "R1", "type": "resistor", "value": "100"}
            self.assertEqual(self._behind(r, kind, alone=True), 0, kind)
            self.assertEqual(self._behind(r, kind, alone=False), 1, kind)
            self.assertEqual(self._behind({**r, "value": "10k"}, kind, alone=True), 1, kind)

    def test_a_label_behind_a_switch_feeds_the_pin(self):
        for kind in ("hierarchical_label", "global_label"):
            sw = {"reference": "SW1", "type": "switch", "value": "SW_SPST"}
            self.assertEqual(self._behind(sw, kind, alone=True), 0, kind)
            self.assertEqual(self._behind(sw, kind, alone=False), 1, kind)

    def test_a_local_label_or_none_keeps_the_error(self):
        self.assertEqual(self._count(self.DIRECT, "label", alone=True), 1)
        self.assertEqual(len(_pp001(self.PARTS, self.DIRECT, standalone_sheet=True)), 1)

    def test_a_ground_label_does_not_feed_a_supply_pin(self):
        nets = {"N_U1": [("U1", "1", "power_in", "VDD"), ("FB1", "2", "passive"), ("C1", "1", "passive"), LOGIC],
                "GND": [("FB1", "1", "passive"), ("C1", "2", "passive")]}
        self.assertEqual(self._count(nets, "global_label", alone=True, on="GND"), 1)

    def test_a_label_behind_a_capacitor_keeps_the_error(self):
        nets = {"CORE": [("C1", "2", "passive")],
                "N_U1": [("U1", "1", "power_in", "VDD"), ("C1", "1", "passive")]}
        self.assertEqual(self._count(nets, "global_label", alone=True), 1)


class GroundPinPath(unittest.TestCase):
    """A ground pin needs a path to ground, not to a supply."""

    PARTS = [U, C, U2, FB]

    def _through_ferrite(self, pin_name, far="GND"):
        nets = {"N_U1": [("U1", "4", "power_in", pin_name), ("FB1", "2", "passive"), ("C1", "1", "passive"), LOGIC],
                "GND": [("C1", "2", "passive")]}
        nets.setdefault(far, []).append(("FB1", "1", "passive"))
        return len(_pp001(self.PARTS, nets))

    def test_a_ground_pin_reaches_ground_through_a_ferrite(self):
        for name in ("GND", "AGND", "PGND", "DGND", "VSS", "VSSA", "GND_1", "GND2", "EP", "PAD", "EPAD"):
            self.assertEqual(self._through_ferrite(name), 0, name)

    def test_a_supply_pin_that_reaches_only_ground_keeps_the_error(self):
        for name in ("VDD", "VCC", "VIN", "V+", "VEE", ""):
            self.assertEqual(self._through_ferrite(name), 1, name)

    def test_a_ground_pin_that_does_not_reach_ground_keeps_the_error(self):
        self.assertEqual(self._through_ferrite("GND", far="N_X"), 1)
        ac = {"N_U1": [("U1", "4", "power_in", "GND"), ("C1", "1", "passive")], "GND": [("C1", "2", "passive")]}
        self.assertEqual(len(_pp001(self.PARTS, ac)), 1)


if __name__ == "__main__":
    unittest.main()
