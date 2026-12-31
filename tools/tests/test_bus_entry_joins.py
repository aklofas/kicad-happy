"""What a bus entry joins, and which global nets a bus joins.  An entry on a bus is an ordinary connection item at its tip
(connection_graph.cpp updateItemConnectivity): it joins no two wires that only cross there, and
it picks no member of the bus; the member labels on each sheet do.  An entry with neither end on
a bus joins what its two ends touch.  A bus joins two global nets
only through a net that carries two of its members (buildConnectionGraph).  Every expected grouping is
the kicad-cli 10.0.9 netlist of the same schematic."""
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

from tools.tests import test_bus_conformance as c
from tools.tests import test_bus_global_nets as g

P, BUS = f"/{c.ROOT_UUID}", "{SCL SDA}"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "bus_entry_crossing" / "t.kicad_sch"


def entry(x, y, dx=2.54, dy=2.54):
    return f'(bus_entry (at {x} {y}) (size {dx} {dy}) (stroke (width 0) (type default)) (uuid "{c._uuid()}"))'


def result(root, child=None):
    files = {"t.kicad_sch": c.doc(root)}
    if child:
        files["child.kicad_sch"] = c.doc(child, c.CHILD_FILE_UUID, False)
    return c.analyze(files)


def groups(root, child=None):
    return c.pin1_groups(result(root, child))


def expect(*names):
    return {frozenset(n.split()) for n in names}


def crossing(first, second, on_first=(), on_second=(), joined=False):
    """One entry tip where a vertical wire to R1 and a horizontal wire to R2 end ("end") or
    pass ("mid"); R3 taps SCL elsewhere on the bus."""
    x, y = 112.54, 102.54
    items = [c.bus(100, 100, 160, 100), c.label("label", BUS, 102, 100), entry(110, 100),
             c.wire(x, y if first == "end" else y - 1.27, x, y + 10), c.resistor("R1", x, y + 13.81, P),
             c.wire(x if second == "end" else x - 5.08, y, x + 10, y), c.wire(x + 10, y, x + 10, y + 10),
             c.resistor("R2", x + 10, y + 13.81, P)]
    items += [c.label("label", n, x, y + 4) for n in on_first]
    items += [c.label("label", n, x + 4, y) for n in on_second]
    return items + c.tap(140, 100, "SCL", "R3") + ([c.junction(x, y)] if joined else [])


class EntryOnABus(unittest.TestCase):
    def test_a_tip_does_not_join_wires_that_cross_there(self):
        for first, second in (("end", "mid"), ("mid", "end"), ("mid", "mid")):
            with self.subTest(first=first, second=second):
                self.assertEqual(groups(crossing(first, second, ("SCL",))), expect("R1 R3", "R2"))
                self.assertEqual(groups(crossing(first, second, (), ("SCL",))), expect("R2 R3", "R1"))
                self.assertEqual(groups(crossing(first, second)), expect("R1", "R2", "R3"))

    def test_two_members_that_cross_at_a_tip_stay_apart(self):
        self.assertEqual(groups(crossing("mid", "mid", ("SCL",), ("SDA",))), expect("R1 R3", "R2"))

    def test_wires_that_end_or_have_a_junction_at_the_tip_are_joined(self):
        for first, second, joined in (("end", "end", False), ("mid", "mid", True), ("end", "mid", True)):
            with self.subTest(first=first, second=second):
                self.assertEqual(groups(crossing(first, second, ("SCL",), (), joined)), expect("R1 R2 R3"))

    def test_a_pin_on_the_tip_does_not_join_the_wire_that_passes(self):
        items = [c.bus(100, 100, 160, 100), c.label("label", BUS, 102, 100), entry(110, 100),
                 c.resistor("R1", 112.54, 106.35, P), c.wire(107, 102.54, 120, 102.54),
                 c.label("label", "SCL", 118, 102.54), c.wire(120, 102.54, 120, 112.54),
                 c.resistor("R2", 120, 116.35, P)] + c.tap(140, 100, "SCL", "R3")
        self.assertEqual(groups(items), expect("R1", "R2 R3"))

    def test_a_label_on_another_sheet_does_not_pick_the_member(self):
        # each sheet ties its own two members to VX and VY, the other way round
        def sheet(path, first, second, refs):
            out = [c.bus(100, 100, 150, 100), c.label("label", BUS, 102, 100)]
            for x, member, net, ref in ((110, "SCL", first, refs[0]), (130, "SDA", second, refs[1])):
                out += c.tap(x, 100, member, ref, path)
                out.append(c.label("global_label", net, x + 2.54, 110))
            return out
        root = sheet(P, "VX", "VY", ("R1", "R2")) + [c.sheet_block("EN", 200, 90, 30, 30, 100)]
        child = sheet(c.CHILD_PATH, "VY", "VX", ("R3", "R4"))
        self.assertEqual(groups(root, child), expect("R1 R4", "R2 R3"))

    def test_the_reported_schematic(self):
        with redirect_stderr(StringIO()):
            r = c.analyze_schematic(str(FIXTURE))
        self.assertEqual(c.pin1_groups(r), expect("R1 R3", "R2"))


class EntryNotes(unittest.TestCase):
    """``bus_topology.unresolved`` names an entry whose wire names no member of its bus."""
    def notes(self, *args):
        return [(u["reason"], u["name"]) for u in result(*args)["bus_topology"]["unresolved"]]

    def test_a_wire_with_a_member_label_is_not_reported(self):
        for on_first, on_second in ((("SCL",), ()), ((), ("SCL",)), (("SCL",), ("SDA",))):
            with self.subTest(on_first=on_first, on_second=on_second):
                self.assertEqual(self.notes(crossing("mid", "mid", on_first, on_second)), [])

    def test_a_wire_without_a_label_and_one_with_another_name_are_reported(self):
        self.assertEqual(self.notes(crossing("mid", "mid")), [("unlabeled_entry_tap", None)])
        self.assertEqual(self.notes(crossing("end", "end", ("XX",))), [("entry_tap_name_not_in_bus", "XX")])

    def test_a_label_on_another_sheet_does_not_name_the_wire(self):
        # the root's entry lands on a wire of GA with no local label; the child calls GA "SCL"
        root = [c.bus(100, 100, 150, 100), c.label("label", BUS, 102, 100), entry(110, 100),
                c.wire(112.54, 102.54, 112.54, 112.54), c.label("global_label", "GA", 112.54, 107.54),
                c.resistor("R1", 112.54, 116.35, P), c.sheet_block("EN", 200, 90, 30, 30, 100)]
        child = [c.wire(100, 100, 100, 110), c.label("global_label", "GA", 100, 104),
                 c.label("label", "SCL", 100, 107), c.resistor("R2", 100, 113.81, c.CHILD_PATH)]
        self.assertEqual(self.notes(root, child), [("unlabeled_entry_tap", None)])


def bus_sheet(taps, path, *labels):
    """A bus with ``labels``, and one tap per (member, resistor, other labels on its wire)."""
    items = [c.bus(100, 100, 200, 100), *labels]
    for i, (member, ref, others) in enumerate(taps):
        x = 110 + 20 * i
        items += c.tap(x, 100, member, ref, path)
        items += [c.label(kind, name, x + 2.54, 104 + n) for n, (kind, name) in enumerate(others)]
    return items


class GlobalNetsOnShortedMembers(unittest.TestCase):
    """GA, GB: global labels.  "SCL", "SDA" on one wire: the net that shorts the two members."""

    GA, GB, SDA = ("global_label", "GA"), ("global_label", "GB"), ("label", "SDA")

    def nets(self, root, child, kid_b=None, root_label=True):
        hier = c.label("hierarchical_label", BUS, 100, 100)
        items = bus_sheet(root, P, *([c.label("label", BUS, 102, 100)] if root_label else []))
        items.append(c.sheet_block(BUS, 200, 90, 30, 30, 100))
        files = {"child.kicad_sch": c.doc(bus_sheet(child, c.CHILD_PATH, hier), c.CHILD_FILE_UUID, False)}
        if kid_b:
            items += [c.bus(200, 100, 200, 140),
                      c.sheet_block(BUS, 200, 130, 30, 20, 140).replace(c.CHILD_SHEET_UUID, c.SHEET_B_UUID)
                      .replace('"child"', '"kidb"').replace("child.kicad_sch", "kidb.kicad_sch")]
            files["kidb.kicad_sch"] = c.doc(bus_sheet(kid_b, f"{P}/{c.SHEET_B_UUID}", hier),
                                            c.FILE_B_UUID, False)
        return c.pin1_groups(c.analyze({"t.kicad_sch": c.doc(items), **files}))

    def test_a_net_on_two_members_joins_their_global_nets(self):
        for root_label in (True, False):  # without it the sheet pin drives the root's bus
            with self.subTest(root_label=root_label):
                self.assertEqual(
                    self.nets([("SCL", "R1", [self.SDA])],
                              [("SCL", "R2", [self.GA]), ("SDA", "R3", [self.GB])], root_label=root_label),
                    expect("R1 R2 R3"))

    def test_a_global_net_on_two_members_joins_another_global_net(self):
        self.assertEqual(self.nets([("SDA", "R1", []), ("SCL", "R2", [self.GA])],
                                   [("SDA", "R3", [("global_label", "SCL")]), ("SCL", "R4", [])]),
                         expect("R1 R2 R3 R4"))

    def test_the_net_on_two_members_may_be_on_a_third_sheet(self):
        self.assertEqual(self.nets([("SCL", "R1", [self.GA])], [("SCL", "R2", [self.GB])],
                                   [("SCL", "R3", [self.SDA])]), expect("R1 R2 R3"))

    def test_without_such_a_net_they_stay_apart_on_a_bus_the_sheet_pin_drives(self):
        self.assertEqual(self.nets([("SCL", "R1", [self.GA])], [("SCL", "R2", [self.GB])],
                                   root_label=False), expect("R1", "R2"))


class GlobalNetsBesideATie(unittest.TestCase):
    """A power net VX ties two members of a bus, on the root sheet or in the first child.  A third
    member, of that bus or of another, is VX on the root sheet and VY in the second child."""

    def nets(self, tie_on_root, tie_bus, tie, other_bus, other):
        def sheet(path, buses):
            """``buses``: (y, label kind, bus name, [(member, resistor, power net or None)])."""
            items = []
            for y, kind, name, taps in buses:
                items += [c.bus(100, y, 200, y), c.label(kind, name, 100, y)]
                for i, (member, ref, net) in enumerate(taps):
                    x = 110 + 20 * i
                    items += c.tap(x, y, member, ref, path)
                    if net:
                        items += [c.wire(x + 2.54, y + 12.54, x + 7.62, y + 12.54),
                                  g._power(net, f"#PWR{ref[1:]}", x + 7.62, y + 12.54, path)]
            return items

        ties = [(tie[0], "R1", "VX"), (tie[1], "R2", "VX")]
        untied = [(tie[0], "R1", None), (tie[1], "R2", None)]
        root_ties, child_ties = (ties, untied) if tie_on_root else (untied, ties)
        child_ties = [(m, f"R{n + 3}", net) for n, (m, _ref, net) in enumerate(child_ties)]
        if other_bus == tie_bus:
            root = [(100, "label", tie_bus, root_ties + [(other, "R5", "VX")])]
            second = c.bus(200, 100, 200, 160)
        else:
            root = [(100, "label", tie_bus, root_ties), (160, "label", other_bus, [(other, "R5", "VX")])]
            second = ""
        path_b = f"{P}/{c.SHEET_B_UUID}"
        with mock.patch.object(c, "R_LIB", c.R_LIB[:-1] + g.POWER_LIB):
            files = {
                "t.kicad_sch": c.doc(sheet(P, root) + [
                    c.sheet_block(tie_bus, 200, 90, 30, 30, 100), second,
                    c.sheet_block(other_bus, 200, 150, 30, 30, 160)
                    .replace(c.CHILD_SHEET_UUID, c.SHEET_B_UUID)
                    .replace('"child"', '"kidb"').replace("child.kicad_sch", "kidb.kicad_sch")]),
                "child.kicad_sch": c.doc(
                    sheet(c.CHILD_PATH, [(100, "hierarchical_label", tie_bus, child_ties)]),
                    c.CHILD_FILE_UUID, False),
                "kidb.kicad_sch": c.doc(
                    sheet(path_b, [(100, "hierarchical_label", other_bus, [(other, "R6", "VY")])]),
                    c.FILE_B_UUID, False)}
        groups = c.pin1_groups(c.analyze(files))
        return {frozenset(r for r in refs if r[0] == "R") for refs in groups} - {frozenset()}

    def test_they_stay_apart_on_a_member_of_another_bus(self):
        self.assertEqual(self.nets(False, BUS, ("SCL", "SDA"), "{MA MB}", "MA"),
                         expect("R1 R2 R3 R4 R5", "R6"))

    def test_they_stay_apart_on_another_member_of_the_same_bus(self):
        self.assertEqual(self.nets(False, "D[0..2]", ("D0", "D1"), "D[0..2]", "D2"),
                         expect("R1 R2 R3 R4 R5", "R6"))

    def test_a_tie_on_the_sheet_of_the_other_member_carries_that_member_too(self):
        # VX is one net on the root sheet, so the tie there has the third member as well
        for tie_bus, tie, other_bus, other in ((BUS, ("SCL", "SDA"), "{MA MB}", "MA"),
                                               ("D[0..2]", ("D0", "D1"), "D[0..2]", "D2")):
            with self.subTest(other=other):
                self.assertEqual(self.nets(True, tie_bus, tie, other_bus, other),
                                 expect("R1 R2 R3 R4 R5 R6"))

    def test_they_are_joined_on_a_member_the_tie_carries(self):
        for on_root in (True, False):
            with self.subTest(tie_on_root=on_root):
                self.assertEqual(self.nets(on_root, "D[0..2]", ("D0", "D1"), "D[0..2]", "D1"),
                                 expect("R1 R2 R3 R4 R5 R6"))


class EntryOffEveryBus(unittest.TestCase):
    """An entry from (100, 100) to (102.54, 102.54); R1 is on the wire to its first end, R2 at its second."""

    def first(self, ref="R1", path=P):
        return [c.wire(100, 100, 100, 90), c.wire(100, 90, 90, 90), c.resistor(ref, 90, 93.81, path)]

    def second(self, ref="R2", path=P, x=102.54, y=102.54):
        return [c.wire(x, y, x, y + 10), c.resistor(ref, x, y + 13.81, path)]

    def test_it_joins_the_wires_at_its_ends(self):
        for ends in ((100, 100), (102.54, 102.54, -2.54, -2.54)):
            with self.subTest(ends=ends):
                self.assertEqual(groups(self.first() + self.second() + [entry(*ends)]), expect("R1 R2"))

    def test_it_joins_a_pin_or_a_label_at_its_end(self):
        self.assertEqual(groups(self.first() + [entry(100, 100), c.resistor("R2", 102.54, 106.35, P)]),
                         expect("R1 R2"))
        self.assertEqual(groups(self.first() + [entry(100, 100), c.label("label", "NB", 102.54, 102.54),
                                                c.label("label", "NB", 150, 105)]
                                + self.second(x=150, y=100)), expect("R1 R2"))

    def test_it_joins_a_wire_it_only_touches_through_a_junction(self):
        items = self.first() + [entry(100, 100), c.wire(95, 102.54, 110, 102.54),
                                c.wire(110, 102.54, 110, 112.54), c.resistor("R2", 110, 116.35, P)]
        self.assertEqual(groups(items), expect("R1", "R2"))
        self.assertEqual(groups(items + [c.junction(102.54, 102.54)]), expect("R1 R2"))

    def test_a_local_label_with_a_bus_name_at_its_end_joins_nothing(self):
        passing = [c.wire(95, 102.54, 110, 102.54), c.wire(110, 102.54, 110, 112.54),
                   c.resistor("R2", 110, 116.35, P)]
        for name in (BUS, "M[0..2]", "B{SCL SDA}"):
            with self.subTest(name=name):
                label = c.label("label", name, 102.54, 102.54)
                self.assertEqual(groups(self.first() + [entry(100, 100), label] + passing), expect("R1", "R2"))
                self.assertEqual(groups(self.first() + [entry(100, 100), label, c.label("label", name, 150, 105)]
                                        + self.second(x=150, y=100)), expect("R1", "R2"))
                # a wire end or a junction there, or a net name, still joins
                self.assertEqual(groups(self.first() + [entry(100, 100), label] + self.second()), expect("R1 R2"))
                self.assertEqual(groups(self.first() + [entry(100, 100), label, c.junction(102.54, 102.54)]
                                        + passing), expect("R1 R2"))
        for kind, name in (("label", "NB"), ("global_label", BUS), ("hierarchical_label", BUS)):
            with self.subTest(kind=kind, name=name):
                self.assertEqual(groups(self.first() + [entry(100, 100), c.label(kind, name, 102.54, 102.54)]
                                        + passing), expect("R1 R2"))

    def test_two_entries_in_a_chain_join_through_a_junction(self):
        items = (self.first() + [entry(100, 100), entry(102.54, 102.54)]
                 + self.second(x=105.08, y=105.08))
        self.assertEqual(groups(items), expect("R1", "R2"))
        self.assertEqual(groups(items + [c.junction(102.54, 102.54)]), expect("R1 R2"))

    def test_a_no_connect_type_pin_does_not_join_two_entries(self):
        nc_pin = c.resistor("R3", 102.54, 106.35, P).replace("Device:R", "Device:N")
        lib = c.R_LIB[:-1] + (' (symbol "Device:N" (symbol "N_1_1" (pin no_connect line (at 0 3.81 270)'
                              f' (length 1.27) (name "~" {c.FONT}) (number "1" {c.FONT})))))')
        with mock.patch.object(c, "R_LIB", lib):
            self.assertEqual(groups(self.first() + [entry(100, 100), nc_pin, entry(102.54, 102.54)]
                                    + self.second(x=105.08, y=105.08)), expect("R1", "R2", "R3"))

    def test_an_entry_on_a_bus_keeps_its_two_ends_apart(self):
        # KiCad 10 takes an end within half the bus's drawn width for one on the bus
        for off, joined in ((0, False), (0.1, False), (0.15, False), (0.16, True), (1.27, True)):
            with self.subTest(off=off):
                items = ([c.bus(80, 100 - off, 120, 100 - off), c.label("label", BUS, 82, 100 - off),
                          entry(100, 100), c.label("label", "SCL", 102.54, 108)]
                         + self.first() + self.second())
                self.assertEqual(groups(items), expect("R1 R2") if joined else expect("R1", "R2"))

    def test_a_bus_on_another_sheet_does_not_count(self):
        root = [c.bus(80, 100, 120, 100), c.label("label", BUS, 82, 100),
                c.sheet_block("EN", 200, 90, 30, 30, 100)]
        child = self.first("R1", c.CHILD_PATH) + self.second("R2", c.CHILD_PATH) + [entry(100, 100)]
        self.assertEqual(groups(root, child), expect("R1 R2"))


if __name__ == "__main__":
    unittest.main()
