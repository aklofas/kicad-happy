"""What assembly_complexity counts: footprints, and through-hole connector footprints."""
import os, sys, unittest

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "skills", "kicad", "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))
from schematic.system_analyses import (  # noqa: E402
    analyze_assembly_complexity, analyze_bom_optimization)


def _parts(*footprints, ctype="connector"):
    return [{"reference": "J%d" % i, "value": "x", "type": ctype, "footprint": fp}
            for i, fp in enumerate(footprints, 1)]


class UniqueFootprintsTest(unittest.TestCase):
    PARTS = (_parts("Resistor_SMD:R_0402_1005Metric", "Resistor_SMD:R_0402_1005Metric",
                    "Capacitor_SMD:C_0402_1005Metric", "mylib:C_0402_1005Metric", "")
             + _parts("Resistor_SMD:R_1206_3216Metric", ctype="power_symbol"))

    def test_counts_footprints_not_package_classes(self):
        a = analyze_assembly_complexity(self.PARTS)
        self.assertEqual(a["package_breakdown"], {"0402": 4, "unknown": 1})
        self.assertEqual(a["unique_footprints"], 3)
        self.assertEqual(a["unique_footprints"],
                         analyze_bom_optimization(self.PARTS)["total_unique_footprints"])

    def test_no_footprint_is_no_footprint(self):
        self.assertEqual(analyze_assembly_complexity(_parts("", ""))["unique_footprints"], 0)

    def test_score_penalty_still_follows_package_classes(self):
        a = analyze_assembly_complexity(
            _parts(*["lib:R%d_0603_1608Metric" % i for i in range(20)]))
        self.assertEqual(a["unique_footprints"], 20)
        self.assertEqual(a["complexity_score"], 40)


class ThroughHoleConnectorTest(unittest.TestCase):
    THT = ("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
           "Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
           "Pin_Headers:Pin_Header_Straight_1x03_Pitch2.54mm",
           "TerminalBlock:TerminalBlock_bornier-2_P5.08mm",
           "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal",
           "Connectors_Terminal_Blocks:TerminalBlock_Pheonix_MPT-2.54mm_2pol",
           "Mlab_Pin_Headers:Straight_2x01",
           "PINHEADER_127_2X1",
           "lib:PinHeader_1x02_Ledge")
    NOT_THT = ("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical_SMD_Pin1Left",
               "Pin_Headers:Pin_Header_Straight_SMT_02x05",
               "wifi-sensor:Pinheader_01x04_Edge_SMT",
               "lib:PinSocket_1x02_Surface_Mount",
               "serial:PinSocket_2x04_P2.54mm_Edge",
               "Connector_PinHeader_2.54mm:2.54mm 1x4 header edge - no silks",
               "Connector_PinHeader_2.54mm:IDC12_edge",
               "Connector_PinHeader_1.00mm:GoldFingers_1x07_P2.50mm",
               "keyswitches:Kailh_socket_MX",
               "Package_LCC:PLCC-68_SMD-Socket",
               "digikey-footprints:MicroSDSocket_GCT_MEM2061-01-188-00-A",
               "Connector_USB:USB_C_Receptacle_Socket",
               "lib:FFC_Socket_1x10",
               "Battery:BatteryHolder_Terminal")

    def test_header_socket_and_terminal_block_footprints_are_through_hole(self):
        for fp in self.THT:
            with self.subTest(fp=fp):
                a = analyze_assembly_complexity(_parts(fp))
                self.assertEqual((a["tht_count"], a["smd_count"]), (1, 0))
                self.assertEqual(a["package_breakdown"], {"THT": 1})
                self.assertEqual(a["complexity_score"], 10)

    def test_surface_mount_and_other_sockets_are_not(self):
        for fp in self.NOT_THT:
            with self.subTest(fp=fp):
                a = analyze_assembly_complexity(_parts(fp))
                self.assertEqual((a["tht_count"], a["smd_count"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
