"""EMC net classes: a supply label (VUSB, V_IN, VBUS1) and earth are not signals in the EMC rules;
a virtual ground is one, unless its pour is a reference plane; clock and high-speed nets by their own names."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from emc_rules import (_ground_fill_layers, _ground_via_positions, _is_clock_net,  # noqa: E402
                       _is_high_speed_net, _is_power_or_ground, _reference_plane_layers, _split_crossing_findings,
                       check_clock_near_connector, check_connector_filtering, check_connector_ground_pins,
                       check_crosstalk_3h_rule, check_crystal_guard_ring, check_esd_protection_path,
                       check_ground_pour_ring, check_ground_zone_coverage, check_layer_transition_stitching,
                       check_return_path_coverage, check_trace_near_board_edge, check_via_stitching,
                       is_emc_ground_name)
from pcb.routing import virtual_ground_planes  # noqa: E402
from test_pcb_return_path_reference import analyze, board, coverage, zone  # noqa: E402

SUPPLIES = ["VUSB", "/VUSB", "V_USB", "V_IN", "/pwr/V_BAT", "V_BATT", "V_SYS", "V_SUPPLY", "VBUS1", "VBUS2_F", "V_IN_MAIN"]
NOT_SUPPLIES = ["V_SW", "V_EN", "V_REF", "V_MID", "V5", "VBUS1_EN_N", "V_SUPPLY_ADC", "VUSB_DET", "VUSB-DET", "V_INT", "/io/SDA{slash}VUSB"]


class SupplyLabels(unittest.TestCase):
    def test_supplies(self):
        for name in SUPPLIES:
            with self.subTest(name=name):
                self.assertTrue(_is_power_or_ground(name))

    def test_look_alikes_stay_signals(self):
        for name in NOT_SUPPLIES:
            with self.subTest(name=name):
                self.assertFalse(_is_power_or_ground(name))

    def test_usb_data_line_named_after_the_supply(self):
        for name in ("VUSB_D+", "VUSB_DP", "VUSB_DM", "V_USB_D-", "V_USB_DM", "/usb/VUSB-D+",
                     "VBUS_D+", "VBUS_DP", "VBUS_DM", "VBUS1_D-", "+VUSB_D+", "/usb/+VBUS_DM"):
            with self.subTest(name=name):
                self.assertFalse(_is_power_or_ground(name))
                self.assertTrue(_is_high_speed_net(name))
        for name in ("VUSB_D", "VUSB_DCDC", "VBUS_DCDC", "VBUS_DN", "VUSB_DN"):
            with self.subTest(name=name):
                self.assertTrue(_is_power_or_ground(name))


class CoverageSkipsSupplies(unittest.TestCase):
    def found(self, *nets):
        pcb = {"return_path_continuity": [{"net": n, "reference_plane_coverage_pct": 40.0, "total_trace_mm": 30.0}
                                          for n in nets]}
        return {n for f in check_return_path_coverage(pcb) for n in f["nets"]}

    def test_supply_and_earth_nets_are_not_signals(self):
        self.assertEqual(self.found("VUSB", "/pwr/V_IN", "Earth", "/CHASSIS", "SDA"), {"SDA"})

    def test_lines_about_a_supply_are_still_checked(self):
        self.assertEqual(self.found("VUSB_DET", "VBUS1_EN_N", "V_REF"), {"VUSB_DET", "VBUS1_EN_N", "V_REF"})


class CrosstalkSkipsSupplies(unittest.TestCase):
    def found(self, *pairs):
        pcb = {"trace_proximity": {"grid_size_mm": 0.5, "proximity_pairs": [
                   {"net_a": a, "net_b": b, "layer": "F.Cu", "shared_cells": 40, "approx_coupling_mm": 20.0}
                   for a, b in pairs]},
               "setup": {"stackup": [{"type": "core", "thickness": 0.2}]}}
        return [tuple(f["nets"]) for f in check_crosstalk_3h_rule(pcb)]

    def test_a_supply_beside_a_signal_is_no_pair(self):
        self.assertEqual(self.found(("SDA", "VUSB"), ("Earth", "SDA"), ("SCL", "SDA")), [("SCL", "SDA")])

    def test_usb_data_line_named_after_the_supply_is_checked(self):
        self.assertEqual(self.found(("SDA", "VUSB_D+"), ("SDA", "VBUS_D+")), [("SDA", "VUSB_D+"), ("SDA", "VBUS_D+")])

    def test_the_two_halves_of_a_pair_belong_together(self):
        self.assertEqual(self.found(("/D+", "/D-"), ("USB_D-", "USB_D+"), ("Net-(U1-D+)", "Net-(U1-D-)"),
                                    ("/F Row/fr_d+", "/F Row/fr_d-"), ("Net-(J1-D+-PadA6)", "Net-(J1-D--PadA7)"),
                                    ("/RS-485/D+", "/RS-485/D-"), ("TXD+", "TXD-")), [])

    def test_halves_of_different_pairs_are_reported(self):
        pairs = [("D1+", "D2-"), ("USB1_D+", "USB2_D-"), ("/A/D+", "/B/D-"), ("D+", "SDA"), ("D+", "D"),
                 ("Net-(J1-D+)", "Net-(J2-D-)"), ("Net-(J1-D+-PadA6)", "Net-(J2-D--PadA7)"), ("D+_A", "D-_B")]
        self.assertEqual(self.found(*pairs), pairs)


class ClampOnASupply(unittest.TestCase):
    """A TVS that sits only on the connector's supply protects none of its signals."""
    def found(self, clamped):
        pads = {str(i): {"net": n} for i, n in enumerate((clamped, "OUT1", "OUT2", "GND"), 1)}
        pcb = {"footprints": [
            {"reference": "J1", "value": "Conn_01x04", "library": "Connector:Conn_01x04", "x": 0, "y": 0, "pad_nets": pads},
            {"reference": "D1", "value": "SMAJ5.0A", "library": "Diode_SMD:D_SMA", "x": 5, "y": 0,
             "pad_nets": {"1": {"net": clamped}, "2": {"net": "GND"}}}]}
        schematic = {"components": [], "findings": [
            {"detector": "detect_protection_devices", "type": "diode", "ref": "D1", "protected_net": clamped}]}
        return [f["rule_id"] for f in check_connector_filtering(pcb, schematic)]

    def test_supply_does_not_clear_the_connector(self):
        for net in ("VUSB", "V_IN", "VBUS1"):
            with self.subTest(net=net):
                self.assertEqual(self.found(net), ["IO-001"])

    def test_signal_clears_the_connector(self):
        self.assertEqual(self.found("OUT3"), [])


def cap(ref="C1", nets=("GND", "VGND"), **extra):
    return {"reference": ref, "library": "Capacitor_SMD:C_0603", "value": "100n", "connected_nets": list(nets), **extra}


def pour(net="VGND", filled=True):
    return {"net_name": net, "layers": ["B.Cu"], "is_filled": filled, "filled_layers": {"B.Cu": 900.0},
            "filled_area_mm2": 900.0}


class NetClasses(unittest.TestCase):
    def test_virtual_ground_is_not_ground(self):
        for name in ("GND", "AGND", "VEE", "AGND{slash}VGND"):
            with self.subTest(name=name):
                self.assertTrue(is_emc_ground_name(name))
        for name in ("VGND", "/HP_VGND", "Vgnd", "HP-VGND"):
            with self.subTest(name=name):
                self.assertFalse(is_emc_ground_name(name))
                self.assertFalse(_is_power_or_ground(name))


class VirtualGroundPlane(unittest.TestCase):
    def planes(self, *parts, zones=None, rails=None):
        return set(virtual_ground_planes([pour()] if zones is None else zones, list(parts), rails))

    def test_filled_and_bypassed_pour_is_a_plane(self):
        self.assertEqual(self.planes(cap()), {"VGND"})
        self.assertEqual(self.planes(cap(nets=("+9V", "VGND"))), {"VGND"})
        self.assertEqual(self.planes(cap(nets=("SYSRAIL", "VGND")), rails={"SYSRAIL"}), {"VGND"})
        for name in ("Earth", "/CHASSIS"):
            for rails in (None, {name}):
                with self.subTest(earth=name, rails=rails):
                    self.assertEqual(self.planes(cap(nets=(name, "VGND")), rails=rails), {"VGND"})

    def test_other_spellings(self):
        for name in ("Vgnd", "/HP_VGND", "VGND1", "Virtual_Ground"):
            with self.subTest(name=name):
                self.assertEqual(self.planes(cap(nets=("GND", name)), zones=[pour(name)]), {name})

    def test_parser_parts_with_pads(self):
        part = cap(pads=[{"net_name": "GND"}, {"net_name": "VGND"}])
        del part["connected_nets"]
        self.assertEqual(self.planes(part), {"VGND"})

    def test_not_a_plane(self):
        for why, parts, zones in (
                ("no capacitor", [], None),
                ("not filled", [cap()], [pour(filled=False)]),
                ("not fitted", [cap(dnp=True)], None),
                ("resistor", [cap("R1", library="Resistor_SMD:R_0603")], None),
                ("to a signal", [cap(nets=("OUT", "VGND"))], None),
                ("bias input of its buffer", [cap(nets=("GND", "VGND_V+"))], [pour("VGND_V+")]),
                ("not a ground", [cap(nets=("GND", "Virtual_Switch"))], [pour("Virtual_Switch")])):
            with self.subTest(why=why):
                self.assertEqual(self.planes(*parts, zones=zones), set())

    def test_the_virtual_ground_is_not_its_own_supply(self):
        self.assertEqual(self.planes(cap(nets=("OUT", "VGND")), rails={"VGND"}), set())
        self.assertEqual(self.planes(cap(nets=("VGND1", "VGND2")), zones=[pour("VGND1"), pour("VGND2")],
                                     rails={"VGND1"}), set())


class VirtualGroundInTheRules(unittest.TestCase):
    """A poured and bypassed virtual ground keeps its place as a ground in the rules on copper;
    any other one is a signal there."""
    def pcb(self, *parts, **extra):
        return {"zones": [pour()], "footprints": list(parts), "layers": [
                    {"name": "F.Cu", "type": "signal"}, {"name": "B.Cu", "type": "signal"}],
                "nets": {"1": "VGND", "2": "SDA"},
                "vias": {"vias": [{"net": 1, "x": 0, "y": 0}, {"net": 2, "x": 20, "y": 20}]}, **extra}

    def rules(self, findings):
        return [f["rule_id"] for f in findings]

    def test_ground_plane_present(self):
        self.assertNotIn("GP-002", self.rules(check_ground_zone_coverage(self.pcb(cap()))))
        self.assertIn("GP-002", self.rules(check_ground_zone_coverage(self.pcb())))

    def test_vias_and_fill(self):
        self.assertEqual(_ground_via_positions(self.pcb(cap())), [(0, 0)])
        self.assertEqual(_ground_fill_layers(self.pcb(cap())), {"B.Cu"})
        self.assertEqual((_ground_via_positions(self.pcb()), _ground_fill_layers(self.pcb())), ([], set()))

    def test_vias_of_the_plane_stitch(self):
        vias = {"vias": [{"net": 1, "x": x, "y": y} for x in range(0, 40, 4) for y in range(0, 40, 4)]}
        size = {"vias": vias, "statistics": {"board_width_mm": 40, "board_height_mm": 40}}
        self.assertEqual(self.rules(check_via_stitching(self.pcb(cap(), **size))), [])

    def test_layer_change(self):
        change = {"layer_transitions": [{"net": "VGND", "copper_layers": ["F.Cu", "B.Cu"],
                                         "via_positions": [{"x": 5, "y": 5}]}]}
        ground = {"vias": {"vias": [{"net": 3, "x": 30, "y": 30}]}, "nets": {"1": "VGND", "3": "GND"}}
        self.assertEqual(self.rules(check_layer_transition_stitching(self.pcb(cap(), **change, **ground))), [])
        self.assertEqual(self.rules(check_layer_transition_stitching(self.pcb(**change, **ground))), ["RP-001"])

    def boxed(self, *parts, **extra):
        return self.pcb(*parts, zones=[{**pour(), "filled_bbox": [0, 0, 30, 30]}], **extra)

    def test_crystal_over_the_pour(self):
        crystal = {"findings": [{"detector": "detect_crystal_circuits", "reference": "Y1", "frequency": 16e6}]}
        y1 = {"reference": "Y1", "x": 10, "y": 10}
        self.assertEqual(self.rules(check_crystal_guard_ring(self.boxed(cap(), y1), crystal)), [])
        self.assertEqual(self.rules(check_crystal_guard_ring(self.boxed(y1), crystal)), ["CK-004"])

    def test_inner_layer_is_a_plane(self):
        inner = {"zones": [{**pour(), "layers": ["In1.Cu"], "filled_layers": {"In1.Cu": 900.0}}],
                 "layers": [{"name": n, "type": "signal"} for n in ("F.Cu", "In1.Cu", "B.Cu")],
                 "statistics": {"board_area_mm2": 1000.0}}
        self.assertEqual(_reference_plane_layers(self.pcb(cap(), **inner)), {"In1.Cu"})
        self.assertEqual(_reference_plane_layers(self.pcb(**inner)), set())

    EDGES = {"edges": [{"type": "line", "start": a, "end": b} for a, b in (
        ([0, 0], [30, 0]), ([30, 0], [30, 30]), ([30, 30], [0, 30]), ([0, 30], [0, 0]))]}

    def test_track_at_the_board_edge(self):
        near = {"board_outline": self.EDGES, "tracks": {"segments": [
            {"net": 1, "layer": "F.Cu", "x1": 5, "y1": 0.05, "x2": 25, "y2": 0.05}]}}
        self.assertEqual(self.rules(check_trace_near_board_edge(self.pcb(cap(), **near))), [])
        self.assertEqual(self.rules(check_trace_near_board_edge(self.pcb(**near))), ["BE-001"])

    def test_pour_along_the_board_edge(self):
        half = {"zones": [{**pour(), "filled_bbox": [0, 0, 30, 10]}], "board_outline": self.EDGES}
        self.assertEqual(self.rules(check_ground_pour_ring(self.boxed(cap(), board_outline=self.EDGES))), [])
        self.assertEqual(self.rules(check_ground_pour_ring(self.pcb(cap(), **half))), ["BE-002"])

    def esd(self, *parts, kind="diode", clamp="VGND", board_net="VGND", d1_net=None, vias=()):
        """D1 from LINE to d1_net (the poured board_net unless given), 5 mm from J1."""
        d1_net = d1_net or board_net
        pcb = self.pcb({"reference": "J1", "value": "Conn_01x04", "library": "Connector:Conn_01x04", "x": 0, "y": 0},
                       {"reference": "D1", "x": 5, "y": 0, "connected_nets": ["LINE", d1_net]}, *parts,
                       zones=[pour(board_net)], nets={"1": d1_net},
                       vias={"vias": [{"net": 1, "x": x, "y": y} for x, y in (*vias, (40, 40))]})
        schematic = {"findings": [{"detector": "detect_protection_devices", "type": kind, "ref": "D1",
                                   "protected_net": "LINE", "clamp_net": clamp}]}
        return [(f["rule_id"], f["severity"]) for f in check_esd_protection_path(pcb, schematic)]

    def test_clamp_to_the_plane_needs_vias(self):
        bypass = cap(nets=("+5V", "VGND"))
        for kind in ("diode", "varistor", "esd_ic"):
            with self.subTest(kind=kind):
                self.assertEqual(self.esd(bypass, kind=kind), [("ES-002", "error")])
                self.assertEqual(self.esd(bypass, kind=kind, vias=[(5, 1), (6, 0)]), [])

    def test_schematic_and_board_can_name_the_plane_differently(self):
        bypass = cap(nets=("+5V", "/A/VGND"))
        self.assertEqual(self.esd(bypass, board_net="/A/VGND"), [("ES-002", "error")])
        self.assertEqual(self.esd(bypass, board_net="/A/VGND", vias=[(5, 1), (6, 0)]), [])

    def test_clamp_to_another_sheets_virtual_ground(self):
        self.assertEqual(self.esd(cap(nets=("+5V", "/A/VGND")), board_net="/A/VGND", d1_net="/B/VGND",
                                  clamp="/B/VGND", vias=[(5, 1)]), [])

    def test_clamp_to_a_bias_voltage_has_no_ground_return(self):
        self.assertEqual(self.esd(), [])


class VirtualGroundPin(unittest.TestCase):
    """At a connector a virtual ground is a return (a headphone jack, a split supply), poured or not."""
    def connector(self, *nets):
        return {"reference": "J1", "value": "Conn", "library": "Connector:Conn", "x": 0, "y": 0,
                "pad_nets": {str(i): {"net": n} for i, n in enumerate(nets, 1)}}

    def test_counts_as_a_ground_pin(self):
        pcb = {"footprints": [self.connector("A", "B", "C", "VGND", "VGND")]}
        self.assertEqual(check_connector_ground_pins(pcb), [])

    def test_summing_nodes_do_not(self):
        pcb = {"footprints": [self.connector("A", "B", "C", "VGND1", "Virtual_Switch")]}
        self.assertEqual([f["rule_id"] for f in check_connector_ground_pins(pcb)], ["IO-002"])

    def test_split_supply_connector_is_power_only(self):
        (f,) = check_connector_filtering({"footprints": [self.connector("+9V", "VGND", "-9V")]})
        self.assertEqual((f["rule_id"], f["severity"]), ("IO-001", "info"))
        self.assertIn("power-only", f["recommendation"])

    def test_clamp_to_the_virtual_ground_protects(self):
        clamp = {"reference": "D1", "value": "SMAJ5.0A", "library": "Diode_SMD:D_SMA", "x": 5, "y": 0,
                 "pad_nets": {"1": {"net": "LINE"}, "2": {"net": "VGND"}}}
        self.assertEqual(check_connector_filtering({"footprints": [self.connector("LINE", "GND"), clamp]}), [])


class VirtualGroundBoard(unittest.TestCase):
    """SIG and a VGND track over a VGND pour on B.Cu, through the board analyzer."""
    def text(self, other="GND"):
        cap_ = ('(footprint "Capacitor_SMD:C_0603" (layer "F.Cu") (at 30 30) (attr smd)\n'
                '(property "Reference" "C1" (at 0 0) (layer "F.SilkS"))\n(property "Value" "100n" (at 0 0) (layer "F.Fab"))\n'
                f'(pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu") (net 7 "VGND"))\n'
                f'(pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") (net {dict(GND=2, SIG2=3, Earth=8)[other]} "{other}")))\n')
        track = '(segment (start 30 40) (end 45 40) (width 0.2) (layer "F.Cu") (net 7))\n'
        plane = zone("GND", "B.Cu").replace('(net 2) (net_name "GND")', '(net 7) (net_name "VGND")')
        return board(cap_ + track + plane).replace('(net 6 "+5V")\n', '(net 6 "+5V")\n(net 7 "VGND")\n(net 8 "Earth")\n')

    def plane_findings(self, out):
        return [f["rule_id"] for f in check_return_path_coverage(out) + check_ground_zone_coverage(out)]

    def test_bypassed_pour_is_the_reference_plane(self):
        for other in ("GND", "Earth"):
            with self.subTest(other=other):
                out = analyze(self.text(other))
                self.assertEqual(out["return_path_continuity"], [])
                self.assertEqual(self.plane_findings(out), [])

    def test_pour_without_bypass_is_not(self):
        text = self.text("SIG2")
        self.assertEqual(coverage(text), 0.0)
        out = analyze(text)
        self.assertEqual({e["net"] for e in out["return_path_continuity"]}, {"SIG", "VGND"})
        self.assertEqual(set(self.plane_findings(out)), {"GP-001", "GP-002"})


# The net's own name decides; a sheet or part name only backs up a name shaped like one of its lines.
CLOCKS = ["CLK", "SWCLK", "SPI_SCK", "LED_CLK", "cLK", "SWCLK_BOOT0", "/D13_SCK1_LED1", "/3V3_JOY1_CLK", "/PWR_SPI_CLK",
          "Net-(U1-PB3{slash}SCK)", "Net-(U1-XIN)", "/SCK/CFG2", "/Clock/OUT0", "OSC32_IN"]
NOT_CLOCKS = ["OSC_EN", "CLK_EN", "PCIE_CLKREQ#", "PULSE", "FALSE_TRIG", "HSENSE", "MIXOUT", "AUXOUT1", "MAXIN",
              "/Clock/I2C1.SDA", "VSSOSC", "3V3CLK", "Net-(A1-ROSC_SEL)"]
FAST = ["USB_D+", "USB_PWR_D+", "HDMI_D0_P", "ETH_TX_EN", "/USB/D+", "/DDR/DQ0", "/DDR3/DRAM_ADDR4", "/DDR3/SDQS0N",
        "/ETH/TXD1", "/Ethernet, SDCARD/SD_DAT1", "CLK"]
SLOW = ["ADDR0", "/ADDRESS14", "USB_EN", "ETH_EN", "USBOTG_ID", "USB_CC1", "HDMI_SCL", "HDMI_HPD", "ETH_MDC", "ETH_LED1_N",
        "USB_BOOT", "DDR3_RESET", "ETH_VCC1V0", "/usb/power/TDO", "/usb/power/LED1", "/USB/VBUS_SENSE"]


class ClockAndHighSpeedNames(unittest.TestCase):
    def check(self, test, expected, *names):
        for name in names:
            with self.subTest(name=name):
                self.assertIs(test(name), expected)

    def test_clocks(self):
        self.check(_is_clock_net, True, *CLOCKS)

    def test_not_clocks(self):
        self.check(_is_clock_net, False, *NOT_CLOCKS)

    def test_high_speed(self):
        self.check(_is_high_speed_net, True, *FAST)

    def test_slow(self):
        self.check(_is_high_speed_net, False, *SLOW)

        self.check(_is_high_speed_net, False, "PCIE_CLKREQ#", "ETH_CLKREQ_N")

    def test_sheet_that_lists_a_bus_does_not_make_its_slow_lines_fast(self):
        self.check(_is_high_speed_net, False, "/Ethernet, GPIO, SDCARD/PWR_BUT", "/WT32-ETH01/PWR_ON_LV")

    def test_pin_label_alternatives(self):
        self.check(_is_clock_net, True, "PB1(SCK)", "Net-(U1-PB3{slash}SCK-Pad4)", "I2C_SCK_VCCA")
        self.check(_is_clock_net, False, "Net-(U1-PB3{slash}MISO-Pad4)")
        self.check(_is_high_speed_net, True, "Net-(J_USB1-Pad2)", "Net-(USB1-D+)")
        self.check(_is_high_speed_net, False, "Net-(USB1-CC1)", "Net-(USB1-SHIELD)")

    def test_clock_of_a_display_or_led_driver(self):
        self.check(_is_clock_net, True, "CLK_LED", "/LED Driver/SCLK_LED", "sclkLED", "sclkLED-f",
                   "Net-(U1-13_SCK_LED)", "SCK_LED2")
        self.check(_is_clock_net, False, "OSC_LED", "XTAL_LED", "USB_LED", "ETH_LED1", "PCIE_CLKREQ_LED", "CLK_EN_LED")
        self.check(_is_high_speed_net, False, "OSC_LED", "USB_LED", "ETH_LED1", "PCIE_CLKREQ_LED")
        self.check(_is_clock_net, False, "CLK_LED_EN", "SCLK_LED_OE", "CLK_LED_PWR", "CLK_LED1_EN")

    def test_active_low_request_of_a_clock(self):
        for test in (_is_clock_net, _is_high_speed_net):
            self.check(test, False, "PCIE_CLK_nREQ", "/M2 SSD/PCIE_CLK_nREQ", "CLK_nEN", "CLK_nOE",
                       "unconnected-(Module1B-PCIe_CLK_nREQ-Pad102)")
        self.check(_is_clock_net, True, "CLK_N", "CLKn", "CLK_n", "PCIE_CLK_n", "nCLK", "CLK_N_R")

    def test_pad_named_by_its_function(self):
        self.check(_is_clock_net, True, "Net-(XA1-PadSCK)", "Net-(U2-PadCLK)", "unconnected-(M2-GPIO6-PadCLK)")
        self.check(_is_clock_net, False, "Net-(U1-Pad3)", "Net-(U1-PadA3)", "Net-(XA1-PadMISO)")
        self.check(_is_high_speed_net, True, "Net-(USB1-PadDP)", "Net-(USB1-PadB6)")
        self.check(_is_high_speed_net, False, "Net-(U1-Pad3)", "unconnected-(USB1-PadGND)", "unconnected-(USB1-PadVBUS)")

    def test_clock_lines_named_by_their_sheet(self):
        self.check(_is_clock_net, True, "/Clock/25.175 MHz", "/Clock Generator/BC16M", "/A523 Clocks/DXOUT",
                   "/Clock/XB", "/Clock/IF_REF")
        self.check(_is_clock_net, False, "/Clock Display/SDI", "/Clock/CLR", "CLKVCC")

    def test_bus_lines_named_by_their_sheet(self):
        self.check(_is_high_speed_net, True, "/DDR/DRAM_CAS_B", "/SDRAM/FMC_SDNWE", "/USB3/SSTXP_C", "/USB Hub/TX_{D}+",
                   "/Ethernet/RX_CTL", "/PCIe Switch/TX_D0_R", "/SDRAM, SD card/SDMMC1_CMD", "/USB/PWR_D+")
        self.check(_is_high_speed_net, False, "/DDR3 SDRAM/VREF", "/USB/JTAG_TDI", "/Ethernet/MISO", "/USB/OVCUR")

    def test_usb_data_lines(self):
        self.check(_is_high_speed_net, True, "D+", "/D-", "d+", "Net-(J1-D+)", "Net-(J1-D+-PadA6)", "MCU_D-", "USB-C.D+",
                   "PB4 D+", "DPLUS", "/USB/DMINUS", "/Connectors/D+", "SCAN_D+", "/Scanner/D-", "/CANDLE/D+")
        self.check(_is_high_speed_net, False, "LED-", "AD+", "SD-", "D1+", "HOLD-", "RTD+", "VUSB_DIV", "VUSB_DET", "D", "+")
        self.check(_is_clock_net, False, "D+", "MCU_D-")

    def test_unused_pin_carries_no_usb_data(self):
        self.check(_is_high_speed_net, False, "unconnected-(J1-D--Pad2)_1", "unconnected-(J1-D+-PadA6)",
                   "/io/unconnected-(U1-D+-Pad31)")

    def test_data_pair_of_a_slow_bus(self):
        self.check(_is_high_speed_net, False, "/RS-422/D+", "/RS-485/D-", "/RS 485/D+", "DMX_D+", "CAN_D+", "RS485_D+",
                   "rs422_d-", "RS_485_D+", "CAN1_D-", "DMX512_D+", "/CAN Bus/D+", "/power/CAN/D-", "Net-(J_RS485-D+)",
                   "D+{slash}CAN", "CANBUS_D+", "/canbus/D-", "FDCAN1_D-", "FDCAN_D+", "CANFD_D+", "/t1l_d+",
                   "/t1s_phy_d-", "/10BASE-T1L/D+")
        self.check(_is_high_speed_net, True, "/CAN/USB_D+", "/RS485/USB/D+", "USB_RS485_D+")

    def test_lvds_lanes(self):
        self.check(_is_high_speed_net, True, "RXIN_0_P", "/RxIN1+", "TXOUT_3_N")
        self.check(_is_high_speed_net, False, "RXIN", "TXOUT")


class ClassesInTheRules(unittest.TestCase):
    """The grade or the finding itself goes by the class of the net."""
    def test_coverage_grade(self):
        pcb = {"return_path_continuity": [{"net": n, "reference_plane_coverage_pct": 90.0, "total_trace_mm": 30.0}
                                          for n in ("USB_D+", "USB_EN", "SPI_SCK", "/WT32-ETH01/PWR_ON_LV")]}
        self.assertEqual({f["nets"][0]: f["severity"] for f in check_return_path_coverage(pcb)},
                         {"USB_D+": "error", "USB_EN": "warning", "SPI_SCK": "error", "/WT32-ETH01/PWR_ON_LV": "warning"})

    def test_plane_split(self):
        pcb = {"reference_plane_changes": [{"net": n, "net_a": "+3V3", "net_b": "+5V", "x": 5, "y": 5}
                                           for n in ("USB_D+", "USB_CC1", "/io/D-", "/RS-485/D-", "/USB/TX+")]}
        self.assertEqual([f["nets"] for f in _split_crossing_findings(pcb, set())], [["/io/D-"], ["USB_D+"]])

    def test_layer_change_grade(self):
        nets = ("/Ethernet, GPIO, SDCARD/nRPIBOOT", "/Ethernet, GPIO, SDCARD/SD_DAT1")
        pcb = {"layer_transitions": [{"net": n, "copper_layers": ["F.Cu", "B.Cu"], "via_positions": [{"x": 5, "y": 5}]}
                                     for n in nets],
               "vias": {"vias": [{"net": 3, "x": 30, "y": 30}]}, "nets": {"3": "GND"}}
        self.assertEqual([f["severity"] for f in check_layer_transition_stitching(pcb)], ["warning", "error"])

    def test_crosstalk_grade(self):
        pcb = {"trace_proximity": {"grid_size_mm": 0.5, "proximity_pairs": [
                   {"net_a": a, "net_b": "OUT1", "layer": "F.Cu", "shared_cells": 40, "approx_coupling_mm": 20.0}
                   for a in ("SPI_SCK", "PULSE")]},
               "setup": {"stackup": [{"type": "core", "thickness": 0.2}]}}
        self.assertEqual({f["nets"][0]: f["severity"] for f in check_crosstalk_3h_rule(pcb)},
                         {"SPI_SCK": "warning", "PULSE": "info"})

    def test_only_a_clock_near_a_connector_is_reported(self):
        pcb = {"footprints": [{"reference": "J1", "value": "USB_C", "library": "Connector_USB:USB_C", "x": 0, "y": 0}],
               "nets": {"1": "SPI_SCK", "2": "CLK_EN"},
               "tracks": {"segments": [{"net": n, "layer": "F.Cu", "x1": 1, "y1": n, "x2": 4, "y2": n} for n in (1, 2)]}}
        self.assertEqual([f["nets"] for f in check_clock_near_connector(pcb)], [["SPI_SCK"]])


if __name__ == "__main__":
    unittest.main()
