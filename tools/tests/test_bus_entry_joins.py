"""What a bus entry joins.  An entry on a bus is an ordinary connection item at its tip
(connection_graph.cpp updateItemConnectivity): it joins no two wires that only cross there, and
it picks no member of the bus; the member labels on each sheet do.  Every expected grouping is
the kicad-cli 10.0.9 netlist of the same schematic."""
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

from tools.tests import test_bus_conformance as c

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


if __name__ == "__main__":
    unittest.main()
