"""Buses of a KiCad 5 schematic (oracle: KiCad 5.1.10 source, eeschema/netlist_object_list.cpp
BuildNetListInfo, connectBusLabels, labelConnect and sheetLabelConnect, and
netlist_object.cpp ConvertBusToNetListItems).

A label or sheet pin whose text ends in a range, "D[0..7]", is a bus label: it is never a
label of its own, it stands for one member per index, D0 to D7.  Bus lines that share an end
point, or that a junction or a bus label lies on, are one bus.  A bus label lying on a bus,
and a bus sheet pin at an end of one of its lines or at a junction on one, put their members
on it, and two members of one bus with the same index are one net whatever their names.
Apart from that a bus label's member is a label of its name on its sheet, a global one joins
the global members of its name on every sheet, and a sheet pin's member joins the
hierarchical label or member of its name in the pin's sheet.  A bus entry joins nothing."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from schematic import legacy_reader, pipeline  # noqa: E402
from schematic.connectivity import build_net_map  # noqa: E402
from tools.tests.test_legacy_hierarchy import (  # noqa: E402
    HEAD, analyze, comp, hlabel, label, net_of, sheet, wire)
from tools.tests.test_same_sheet_power_names import R_LIB, Sheet, run  # noqa: E402


def bus(x1, y1, x2, y2):
    return f"Wire Bus Line\n\t{x1} {y1} {x2} {y2}\n"


def entry(x1, y1, x2, y2):
    return f"Entry Wire Line\n\t{x1} {y1} {x2} {y2}\n"


def junction(x, y):
    return f"Connection ~ {x} {y}\n"


def glabel(x, y, name):
    return f"Text GLabel {x} {y} 0    50   Input ~ 0\n{name}\n"


def stub(ref, x, y, text=None, kind=label):
    """A part at (x, y) whose pin 1 has a wire up to (x, y - 400), labelled *text* at its end."""
    body = comp(ref, x, y, f"5B{int(ref[1:]):06X}") + wire(x, y - 200, x, y - 400)
    return body + (kind(x, y - 400, text) if text else "")


def part(ref, x, y):
    """A part whose pin 1 is at (x, y - 200)."""
    return comp(ref, x, y, f"5B{int(ref[1:]):06X}")


def same(result, *pins):
    nets = {net_of(result, *pin.split(".")) for pin in pins}
    return len(nets) == 1 and None not in nets


def bus_project():
    """Three sheets.  The root joins sheet "cpu" (pin D[0..3]) and sheet "mem" (pin Q[0..3])
    with one bus line that also carries the label DATA[0..3]."""
    root = (sheet("5F0000A1", "cpu", "cpu.sch",
                  [("D[0..3]", 3000, 2000), ("OUT", 3000, 2400), ("IN", 3000, 2600)])
            + sheet("5F0000A2", "mem", "mem.sch", [("Q[0..3]", 5000, 2000)])
            + bus(3000, 2000, 5000, 2000) + label(4000, 2000, "DATA[0..3]")
            + stub("R1", 4000, 4000, "DATA2")
            + part("R16", 3500, 2600) + wire(3000, 2400, 3500, 2400)
            + part("R17", 3500, 3150) + wire(3000, 2600, 3300, 2600)
            + wire(3300, 2600, 3300, 2950) + wire(3300, 2950, 3500, 2950)
            + label(3300, 2800, "ROOTL"))
    cpu = (hlabel(1000, 1000, "D[0..3]") + bus(1000, 1000, 2000, 1000)
           + stub("R2", 1500, 2000, "D2") + entry(1500, 1600, 1600, 1500)
           + stub("R5", 2500, 2000, "D3")
           # a slice: HI[4..7] on a bus that carries ADDR[0..7]
           + bus(1000, 3000, 3000, 3000) + label(1200, 3000, "ADDR[0..7]")
           + label(2800, 3000, "HI[4..7]")
           + stub("R6", 1000, 4000, "ADDR4") + stub("R7", 1500, 4000, "HI4")
           + stub("R8", 2000, 4000, "ADDR0")
           # a bus line ending on the middle of another one, with no junction
           + bus(4000, 3000, 6000, 3000) + label(4200, 3000, "X[0..1]")
           + bus(5000, 3000, 5000, 3500) + label(5000, 3400, "Y[0..1]")
           + stub("R10", 4000, 4000, "X0") + stub("R11", 4500, 4000, "Y0")
           # the same with a junction
           + bus(7000, 3000, 9000, 3000) + label(7200, 3000, "XJ[0..1]")
           + bus(8000, 3000, 8000, 3500) + label(8000, 3400, "YJ[0..1]") + junction(8000, 3000)
           + stub("R20", 7000, 4000, "XJ0") + stub("R21", 7500, 4000, "YJ0")
           # a bus label on a wire
           + part("R12", 1000, 6000) + part("R13", 2000, 6000) + wire(1000, 5800, 2000, 5800)
           + label(1500, 5800, "W[0..3]")
           # a global bus label on no bus
           + glabel(9000, 1000, "G[0..1]") + stub("R14", 3000, 6000, "G1")
           + part("R19", 5000, 6000) + wire(5000, 5800, 5000, 5600) + hlabel(5000, 5600, "OUT")
           + label(5000, 5700, "AAA")
           + stub("R22", 6000, 6000, "IN", hlabel))
    mem = (hlabel(1000, 1000, "Q[0..3]") + bus(1000, 1000, 2000, 1000)
           + stub("R3", 1500, 2000, "Q2") + stub("R4", 2500, 2000, "Q3")
           + stub("R9", 3500, 2000, "Q0")
           + glabel(9000, 1000, "G[0..1]") + stub("R15", 3000, 6000, "G1"))
    return {"t.sch": root, "cpu.sch": cpu, "mem.sch": mem}


class BusProjectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = analyze(bus_project())

    def test_same_index_is_one_net_across_two_sheet_pins_and_a_third_name(self):
        # root DATA2, cpu D2, mem Q2: index 2 of the root's one bus
        self.assertTrue(same(self.r, "R1.1", "R2.1", "R3.1"))

    def test_same_index_joins_two_sheets_with_no_label_of_that_index_on_the_root(self):
        self.assertTrue(same(self.r, "R5.1", "R4.1"))  # cpu D3, mem Q3
        self.assertFalse(same(self.r, "R5.1", "R1.1"))

    def test_member_with_no_partner_stays_alone(self):
        # mem Q0: no D0 and no DATA0 wire anywhere
        self.assertEqual(len(self.r["nets"][net_of(self.r, "R9", "1")]["pins"]), 1)

    def test_slice_pairs_by_index_not_by_position(self):
        self.assertTrue(same(self.r, "R6.1", "R7.1"))  # ADDR4 and HI4

    def test_first_member_of_a_slice_is_not_the_first_of_the_bus(self):
        self.assertFalse(same(self.r, "R8.1", "R7.1"))  # ADDR0 and HI4

    def test_bus_line_ending_on_the_middle_of_another_is_another_bus(self):
        self.assertFalse(same(self.r, "R10.1", "R11.1"))  # X0 and Y0

    def test_junction_makes_the_two_lines_one_bus(self):
        self.assertTrue(same(self.r, "R20.1", "R21.1"))  # XJ0 and YJ0

    def test_wire_carrying_a_bus_label_is_still_one_net(self):
        self.assertTrue(same(self.r, "R12.1", "R13.1"))

    def test_bus_label_names_no_wire(self):
        self.assertTrue(net_of(self.r, "R12", "1").startswith("__unnamed_"))

    def test_global_bus_label_joins_its_members_on_two_sheets(self):
        self.assertTrue(same(self.r, "R14.1", "R15.1"))  # local G1 on cpu and on mem

    def test_plain_sheet_pins_still_join(self):
        self.assertTrue(same(self.r, "R16.1", "R19.1"))  # OUT
        self.assertTrue(same(self.r, "R17.1", "R22.1"))  # IN

    def test_bus_entry_joins_nothing(self):
        # the entry at R2's wire end reaches towards the bus; only the label D2 joins it
        self.assertEqual({p["component"] for p in self.r["nets"][net_of(self.r, "R2", "1")]["pins"]},
                         {"R1", "R2", "R3"})

    def test_no_net_is_named_after_a_bus_label(self):
        self.assertEqual([n for n in self.r["nets"] if n.endswith("]")], [])
        self.assertEqual([n for n, net in self.r["nets"].items() if not net["pins"]], [])

    def test_joined_net_takes_the_name_kicad5_gives_it(self):
        # the shallowest sheet's label; among one sheet's local labels the lower text
        self.assertEqual(net_of(self.r, "R2", "1"), "DATA2")
        self.assertEqual(net_of(self.r, "R7", "1"), "ADDR4")
        # no label of index 3 on the root: cpu's D3 is before mem's Q3
        self.assertEqual(net_of(self.r, "R4", "1"), "D3")

    def test_output_labels_keep_the_bus_labels(self):
        names = [lbl["name"] for lbl in self.r["labels"]]
        for name in ("DATA[0..3]", "/5F0000A1/D[0..3]", "/5F0000A2/Q[0..3]", "ADDR[0..7]",
                     "HI[4..7]", "W[0..3]", "G[0..1]"):
            self.assertIn(name, names)
        self.assertEqual(names.count("G[0..1]"), 2)
        self.assertEqual(names.count("/5F0000A1/D[0..3]"), 2)  # the sheet pin and the label


class BusShapeTest(unittest.TestCase):
    """What makes bus lines one bus, and which labels and sheet pins are on it."""

    def test_same_index_joins_across_names(self):
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + label(1200, 3000, "A[0..7]")
                     + label(2800, 3000, "D[0..7]") + stub("R1", 1000, 4000, "A3")
                     + stub("R2", 1500, 4000, "D3") + stub("R3", 2000, 4000, "A2")})
        self.assertTrue(same(r, "R1.1", "R2.1"))
        self.assertFalse(same(r, "R1.1", "R3.1"))

    def test_lines_sharing_an_end_are_one_bus(self):
        r = analyze({"t.sch": bus(1000, 3000, 2000, 3000) + bus(2000, 3000, 2000, 2000)
                     + label(1200, 3000, "X[0..1]") + label(2000, 2500, "Y[0..1]")
                     + stub("R1", 1000, 4000, "X0") + stub("R2", 1500, 4000, "Y0")})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_two_buses_that_only_cross_are_two_buses(self):
        # no shared end and no junction at (2000, 3000)
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + bus(2000, 2000, 2000, 4000)
                     + label(1200, 3000, "X[0..1]") + label(2000, 2200, "Y[0..1]")
                     + stub("R1", 4000, 4000, "X0") + stub("R2", 4500, 4000, "Y0")})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_bus_label_where_two_lines_cross_makes_them_one_bus(self):
        # segmentToPointConnect gives every bus line under a bus label the label's bus
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + bus(2000, 2000, 2000, 4000)
                     + label(1200, 3000, "X[0..1]") + label(2000, 2200, "Y[0..1]")
                     + label(2000, 3000, "Z[0..1]")
                     + stub("R1", 4000, 4000, "X0") + stub("R2", 4500, 4000, "Y0")})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_plain_label_where_two_lines_cross_joins_no_bus(self):
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + bus(2000, 2000, 2000, 4000)
                     + label(1200, 3000, "X[0..1]") + label(2000, 2200, "Y[0..1]")
                     + label(2000, 3000, "Z0")
                     + stub("R1", 4000, 4000, "X0") + stub("R2", 4500, 4000, "Y0")})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_bus_label_off_every_bus_pairs_with_nothing_by_index(self):
        # A[0..1] lies beside the bus, not on it
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + label(1200, 3000, "D[0..1]")
                     + label(1200, 2900, "A[0..1]")
                     + stub("R1", 1000, 4000, "A0") + stub("R2", 1500, 4000, "D0")})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_two_bus_labels_off_every_bus_pair_nothing_by_index(self):
        r = analyze({"t.sch": label(1200, 3000, "A[0..1]") + label(1200, 2900, "B[0..1]")
                     + stub("R1", 1000, 4000, "A0") + stub("R2", 1500, 4000, "B0")})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_same_name_joins_on_one_sheet_without_any_bus_line(self):
        # two wires labelled D1 are one net with or without the bus label
        r = analyze({"t.sch": label(1200, 3000, "D[0..1]")
                     + stub("R1", 1000, 4000, "D1") + stub("R2", 1500, 4000, "D1")})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_two_wires_carrying_one_bus_label_text_stay_apart(self):
        # a bus label is no label of its own, so its text joins nothing
        r = analyze({"t.sch": stub("R1", 1000, 4000, "W[0..3]") + stub("R2", 1500, 4000, "W[0..3]")})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_descending_range_and_leading_zeros_name_the_same_members(self):
        r = analyze({"t.sch": bus(1000, 3000, 3000, 3000) + label(1200, 3000, "A[07..00]")
                     + label(2800, 3000, "D[0..7]")
                     + stub("R1", 1000, 4000, "A7") + stub("R2", 1500, 4000, "D7")})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_sheet_pin_on_the_middle_of_a_bus_line_is_not_on_the_bus(self):
        # pointToPointConnect: a sheet pin meets a bus line only at the line's end
        root = (sheet("5F0000A1", "cpu", "cpu.sch", [("D[0..3]", 3000, 2000)])
                + bus(3000, 1000, 3000, 3000) + label(3000, 1500, "DATA[0..3]")
                + stub("R1", 4000, 4000, "DATA2"))
        child = hlabel(1000, 1000, "D[0..3]") + stub("R2", 1500, 2000, "D2")
        r = analyze({"t.sch": root, "cpu.sch": child})
        self.assertFalse(same(r, "R1.1", "R2.1"))
        r = analyze({"t.sch": root + junction(3000, 2000), "cpu.sch": child})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_bus_sheet_pin_is_no_label_of_the_parent_sheet(self):
        # the root wire labelled D2 does not reach the child through the pin D[0..3]: the
        # pin's bus carries no other label
        root = (sheet("5F0000A1", "cpu", "cpu.sch", [("D[0..3]", 3000, 2000)])
                + bus(3000, 2000, 5000, 2000) + stub("R1", 4000, 4000, "D2"))
        child = hlabel(1000, 1000, "D[0..3]") + stub("R2", 1500, 2000, "D2")
        r = analyze({"t.sch": root, "cpu.sch": child})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_bus_sheet_pin_meets_a_plain_hierarchical_label_of_a_member(self):
        root = (sheet("5F0000A1", "cpu", "cpu.sch", [("D[0..3]", 3000, 2000)])
                + bus(3000, 2000, 5000, 2000) + label(4000, 2000, "DATA[0..3]")
                + stub("R1", 4000, 4000, "DATA2") + stub("R3", 4500, 4000, "DATA1"))
        child = stub("R2", 1500, 2000, "D2", hlabel)
        r = analyze({"t.sch": root, "cpu.sch": child})
        self.assertTrue(same(r, "R1.1", "R2.1"))
        self.assertFalse(same(r, "R3.1", "R2.1"))

    def test_plain_sheet_pin_meets_a_member_of_a_hierarchical_bus_label(self):
        root = (sheet("5F0000A1", "cpu", "cpu.sch", [("D2", 3000, 2000)])
                + part("R1", 2500, 2200) + wire(2500, 2000, 3000, 2000))
        child = hlabel(1000, 1000, "D[0..3]") + stub("R2", 1500, 2000, "D2")
        r = analyze({"t.sch": root, "cpu.sch": child})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_two_instances_of_one_sheet_keep_their_members_apart(self):
        root = (sheet("A0000001", "a", "c.sch", [("D[0..3]", 3000, 2000)])
                + sheet("B0000001", "b", "c.sch", [("D[0..3]", 3000, 5000)])
                + bus(3000, 2000, 2000, 2000) + label(2500, 2000, "P[0..3]")
                + bus(3000, 5000, 2000, 5000) + label(2500, 5000, "Q[0..3]")
                + stub("R1", 4000, 4000, "P2") + stub("R2", 4500, 4000, "Q2"))
        child = hlabel(1000, 1000, "D[0..3]") + stub("R9", 1500, 2000, "D2")
        r = analyze({"t.sch": root, "c.sch": child})
        self.assertFalse(same(r, "R1.1", "R2.1"))
        on_p2 = [p["component"] for p in r["nets"][net_of(r, "R1", "1")]["pins"]]
        self.assertEqual(sorted(on_p2), ["R1", "R9"])

    def test_global_bus_member_does_not_join_a_global_label_on_another_sheet(self):
        # labelConnect: across sheets a global bus member joins global bus members only
        root = (sheet("5F0000A1", "c", "c.sch") + glabel(9000, 1000, "G[0..1]")
                + stub("R1", 3000, 6000, "G1"))
        r = analyze({"t.sch": root, "c.sch": stub("R2", 3000, 6000, "G1", glabel)})
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_global_bus_member_joins_a_global_label_on_its_own_sheet(self):
        r = analyze({"t.sch": sheet("5F0000A1", "c", "c.sch") + glabel(9000, 1000, "G[0..1]")
                     + stub("R1", 3000, 6000, "G1", glabel),
                     "c.sch": glabel(9000, 1000, "G[0..1]") + stub("R2", 3000, 6000, "G1")})
        self.assertTrue(same(r, "R1.1", "R2.1"))

    def test_wires_that_cross_at_the_tip_of_an_entry_stay_apart(self):
        r = analyze({"t.sch": bus(1000, 1000, 6000, 1000) + label(1200, 1000, "D[0..1]")
                     + entry(2000, 1000, 2100, 1100)
                     + wire(2100, 1050, 2100, 1800) + label(2100, 1500, "D0") + part("R1", 2100, 2000)
                     + wire(1900, 1100, 3000, 1100) + wire(3000, 1100, 3000, 1800) + part("R2", 3000, 2000)
                     + stub("R3", 4000, 2000, "D0")})
        self.assertTrue(same(r, "R1.1", "R3.1"))
        self.assertFalse(same(r, "R1.1", "R2.1"))

    def test_two_global_nets_on_one_member_are_one_net(self):
        # labelConnect gives one net to a bus member and every label of its name, whatever
        # else names their nets; KiCad 10 keeps two global nets apart
        root = (sheet("5F0000A1", "cpu", "cpu.sch", [("D[0..1]", 6000, 1000)])
                + bus(1000, 1000, 6000, 1000) + label(1200, 1000, "D[0..1]")
                + stub("R1", 2000, 2000, "D0") + glabel(2000, 1700, "GA"))
        child = (hlabel(1000, 1000, "D[0..1]") + bus(1000, 1000, 2000, 1000)
                 + stub("R2", 1500, 2000, "D0") + glabel(1500, 1700, "GB"))
        self.assertTrue(same(analyze({"t.sch": root, "cpu.sch": child}), "R1.1", "R2.1"))


class BusLabelFormTest(unittest.TestCase):
    def test_which_text_is_a_bus_label(self):
        for text, want in (("D[0..7]", True), ("D[7..0]", True), ("D[0...7]", True),
                           ("D[0.7]", True), ("D[3..3]", True), ("A{slash}D[0..7]", True),
                           ("D[0..7]X", False), ("[0..7]", False), ("D0", False),
                           ("D[a..b]", False), ("D[..7]", False), ("D[0..7] B", False),
                           ("D [0..7]", False)):
            self.assertEqual(legacy_reader.is_legacy_bus_label({"name": text, "type": "label"}), want, text)

    def test_hierarchical_label_is_judged_by_its_own_text(self):
        self.assertTrue(legacy_reader.is_legacy_bus_label({"name": "/5F0000A1/D[0..7]", "_bare_name": "D[0..7]",
                                             "type": "hierarchical_label"}))
        self.assertFalse(legacy_reader.is_legacy_bus_label({"name": "/5F0000A1/D7", "_bare_name": "D7",
                                              "type": "hierarchical_label"}))


class ParserTest(unittest.TestCase):
    def parse(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.sch")
            with open(path, "w", encoding="utf-8") as f:
                f.write(HEAD + body + "$EndSCHEMATC\n")
            return legacy_reader._parse_legacy_single_sheet(path)

    def test_bus_lines_come_last_and_are_no_wires(self):
        parsed = self.parse(wire(1000, 1000, 2000, 1000) + bus(1000, 2000, 2000, 2000)
                            + entry(1500, 1900, 1600, 2000)
                            + "Entry Bus Bus\n\t3000 3000 3100 3100\n"
                            + "Wire Notes Line\n\t4000 4000 5000 4000\n")
        self.assertEqual(len(parsed), 9)
        self.assertEqual(parsed[8], [{"x1": 25.4, "y1": 50.8, "x2": 50.8, "y2": 50.8}])
        self.assertEqual(parsed[1], [{"x1": 25.4, "y1": 25.4, "x2": 50.8, "y2": 25.4}])

    def test_sheet_without_a_bus_line(self):
        self.assertEqual(self.parse(wire(1000, 1000, 2000, 1000))[8], [])

    def test_bus_line_without_its_ends_leaves_the_wire_after_it_to_be_read(self):
        parsed = self.parse("Wire Bus Line\n" + wire(1000, 1000, 2000, 1000))
        self.assertEqual(parsed[8], [])
        self.assertEqual(parsed[1], [{"x1": 25.4, "y1": 25.4, "x2": 50.8, "y2": 25.4}])

    def test_bus_line_whose_next_line_is_not_four_integers_is_no_bus_line(self):
        parsed = self.parse("Wire Bus Line\n" + label(3000, 3000, "D0")
                            + "Wire Bus Line\n\t1000 2000 2000 20x0\n"
                            + "Wire Bus Line\n\t1000 2000 2000\n"
                            + bus(1000, 3000, 2000, 3000))
        self.assertEqual([lbl["name"] for lbl in parsed[2]], ["D0"])
        self.assertEqual(parsed[8], [{"x1": 25.4, "y1": 76.2, "x2": 50.8, "y2": 76.2}])


def _lbl(name, x, y, sheet_index=0, kind="label", **more):
    return {"name": name, "type": kind, "x": x, "y": y, "_sheet": sheet_index, **more}


def _line(x1, y1, x2, y2, sheet_index=0):
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "_sheet": sheet_index}


class TiesTest(unittest.TestCase):
    """legacy_bus_ties returns lists of label keys: (name, sheet index) for the labels of one
    sheet, a namespaced name for a hierarchical label or sheet pin."""

    def ties(self, labels, lines=(), junctions=()):
        return sorted(sorted(t, key=repr) for t in legacy_reader.legacy_bus_ties(
            labels, list(lines), list(junctions)))

    def test_no_bus_label_no_tie(self):
        self.assertEqual(self.ties([_lbl("D0", 0, 0), _lbl("D1", 1, 0)], [_line(0, 0, 10, 0)]), [])

    def test_one_bus_label_ties_nothing(self):
        self.assertEqual(self.ties([_lbl("D[0..3]", 5, 0)], [_line(0, 0, 10, 0)]), [])

    def test_two_labels_on_one_line_tie_by_index(self):
        got = self.ties([_lbl("A[0..1]", 2, 0), _lbl("D[1..2]", 8, 0)], [_line(0, 0, 10, 0)])
        self.assertEqual(got, [[("A1", 0), ("D1", 0)]])

    def test_same_drawing_on_two_sheets_stays_apart(self):
        labels = [_lbl("A[0..0]", 2, 0, 0), _lbl("D[0..0]", 8, 0, 1)]
        self.assertEqual(self.ties(labels, [_line(0, 0, 10, 0, 0), _line(0, 0, 10, 0, 1)]), [])

    def test_hierarchical_member_has_a_sheet_key_and_a_namespaced_key(self):
        labels = [_lbl("/AA/D[0..0]", 0, 0, 1, "hierarchical_label", _bare_name="D[0..0]",
                       _hier_ns="/AA")]
        self.assertEqual(self.ties(labels), [["/AA/D0", ("D0", 1)]])

    def test_root_hierarchical_member_has_only_its_sheet_key(self):
        labels = [_lbl("D[0..0]", 0, 0, 0, "hierarchical_label", _bare_name="D[0..0]",
                       _hier_ns="")]
        self.assertEqual(self.ties(labels), [])

    def test_sheet_pin_member_has_only_the_namespaced_key(self):
        labels = [_lbl("/AA/D[0..0]", 0, 0, 0, "hierarchical_label", _bare_name="D[0..0]",
                       _hier_ns="/AA", _is_sheet_pin=True),
                  _lbl("P[0..0]", 5, 0)]
        self.assertEqual(self.ties(labels, [_line(0, 0, 10, 0)]), [["/AA/D0", ("P0", 0)]])

    def test_sheet_pin_without_a_namespace_gets_no_net_wide_key(self):
        # a bare name is the key of the global labels of that name
        labels = [_lbl("D[0..0]", 0, 0, 0, "hierarchical_label", _bare_name="D[0..0]",
                       _hier_ns="", _is_sheet_pin=True),
                  _lbl("P[0..0]", 5, 0)]
        self.assertEqual(self.ties(labels, [_line(0, 0, 10, 0)]), [])

    def test_global_members_tie_their_sheets(self):
        labels = [_lbl("G[0..1]", 0, 0, 0, "global_label"), _lbl("G[1..1]", 0, 0, 2, "global_label")]
        self.assertEqual(self.ties(labels), [[("G1", 0), ("G1", 2)]])

    def test_order_follows_the_labels(self):
        labels = [_lbl("B[0..1]", 2, 0), _lbl("A[0..1]", 8, 0)]
        got = legacy_reader.legacy_bus_ties(labels, [_line(0, 0, 10, 0)], [])
        self.assertEqual(got, [[("B0", 0), ("A0", 0)], [("B1", 0), ("A1", 0)]])


class KeywordTest(unittest.TestCase):
    """build_net_map joins what ``label_ties`` names and nothing else."""
    WIRES = [{"x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0},
             {"x1": 0.0, "y1": 5.0, "x2": 10.0, "y2": 5.0},
             {"x1": 0.0, "y1": 9.0, "x2": 10.0, "y2": 9.0}]
    LABELS = [{"name": "A3", "type": "label", "x": 2.0, "y": 0.0},
              {"name": "D3", "type": "label", "x": 2.0, "y": 5.0},
              {"name": "E3", "type": "global_label", "x": 2.0, "y": 9.0}]

    def test_ties_are_inert_when_absent(self):
        plain = build_net_map([], self.WIRES, self.LABELS, [], [])
        self.assertEqual(sorted(plain), ["A3", "D3", "E3"])
        for ties in (None, [], [[("Z9", 0), ("Y9", 0)]], [[("A3", 0)]], [[("A3", 0), ("Z9", 0)]],
                     [[("A3", 1), ("D3", 1)]]):
            self.assertEqual(build_net_map([], self.WIRES, self.LABELS, [], [], label_ties=ties),
                             plain, ties)

    def test_tie_joins_the_labels_it_names(self):
        nets = build_net_map([], self.WIRES, self.LABELS, [], [],
                             label_ties=[[("A3", 0), ("D3", 0)]])
        self.assertEqual(sorted(nets), ["A3", "E3"])

    def test_tie_joins_a_net_wide_name(self):
        nets = build_net_map([], self.WIRES, self.LABELS, [], [], label_ties=[[("D3", 0), "E3"]])
        self.assertEqual(sorted(nets), ["A3", "E3"])


class PipelineTest(unittest.TestCase):
    def test_bus_label_never_reaches_build_net_map(self):
        with mock.patch.object(pipeline, "build_net_map", wraps=pipeline.build_net_map) as spy:
            analyze(bus_project())
        (call,) = spy.call_args_list
        names = [lbl["name"] for lbl in call.args[2]]
        self.assertIn("DATA2", names)
        self.assertEqual([n for n in names if n.endswith("]")], [])
        self.assertTrue(call.kwargs["label_ties"])
        self.assertNotIn("bus_elements", call.kwargs)

    def test_schematic_without_a_bus_label_passes_no_tie(self):
        with mock.patch.object(pipeline, "build_net_map", wraps=pipeline.build_net_map) as spy:
            analyze({"t.sch": bus(1000, 3000, 3000, 3000) + stub("R1", 1000, 4000, "D0")})
        self.assertEqual(spy.call_args.kwargs["label_ties"], [])

    def test_kicad6_file_is_read_without_the_kicad5_bus_rules(self):
        # every label reaches build_net_map and no tie is passed; the bus label's text still
        # joins the two wires there
        s = Sheet(20250114)
        s.r("R1", 50, 50); s.wire(50, 50, 50, 40); s.label("label", "W[0..3]", 50, 45)
        s.r("R2", 80, 50); s.wire(80, 50, 80, 40); s.label("label", "W[0..3]", 80, 45)
        with mock.patch.object(pipeline, "build_net_map", wraps=pipeline.build_net_map) as spy:
            r = run({"t.kicad_sch": s.text([R_LIB])})
        self.assertNotIn("label_ties", spy.call_args.kwargs)
        self.assertEqual([lbl["name"] for lbl in spy.call_args.args[2]], ["W[0..3]", "W[0..3]"])
        self.assertTrue(same(r, "R1.1", "R2.1"))


if __name__ == "__main__":
    unittest.main()
