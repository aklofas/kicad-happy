"""A bus is where a bus driver is: bus-named labels, hierarchical labels and sheet pins on
ordinary wires or on no wire, sheet pins and hierarchical labels linked by name, bus wires
with no bus label, and bus wires that a plain-named label drives, as KiCad 10 resolves them
(connection_graph.cpp ResolveDrivers, processSubGraphs, propagateToNeighbors,
matchBusMember).  Every expected grouping is the kicad-cli 10.0.8 netlist of the same
generated schematic; each test's docstring gives it."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from tools.tests import test_bus_conformance as base  # noqa: E402
from tools.tests.test_bus_conformance import (  # noqa: E402
    CHILD_FILE_UUID, CHILD_PATH, CHILD_SHEET_UUID, FILE_B_UUID, FONT, ROOT_UUID, SHEET_B_UUID,
    analyze, bus, doc, groups, junction, label, pin1_groups, resistor, sheet_block, tap, wire)
from schematic.connectivity import BusGraph, match_ports, pair_onto_driver  # noqa: E402

SHEETS = {"cpu": (CHILD_SHEET_UUID, CHILD_FILE_UUID, 2), "io": (SHEET_B_UUID, FILE_B_UUID, 3)}
GND_LIB = (' (symbol "power:GND" (power) (pin_names (offset 0)) (in_bom yes) (on_board yes)'
           f' (property "Reference" "#PWR" (at 0 0 0) {FONT})'
           f' (property "Value" "GND" (at 0 0 0) {FONT})'
           ' (symbol "GND_0_1" (pin power_in line (at 0 0 270) (length 0) hide'
           f' (name "GND" {FONT}) (number "1" {FONT}))))')
IC_LIB = (' (symbol "t:IC" (pin_names (offset 0)) (in_bom yes) (on_board yes)'
          f' (property "Reference" "U" (at 0 0 0) {FONT})'
          f' (property "Value" "IC" (at 0 0 0) {FONT})'
          ' (symbol "IC_1_1" (pin power_in line (at 0 0 270) (length 0) hide'
          f' (name "VCC" {FONT}) (number "1" {FONT}))'
          ' (pin passive line (at 0 -5.08 90) (length 0)'
          f' (name "X" {FONT}) (number "2" {FONT}))))')


def sheet_path(sname):
    return f"/{ROOT_UUID}/{SHEETS[sname][0]}"


def sheet_symbol(sname, y, pins):
    """Sheet ``sname`` (cpu or io) at (150, y), 30 x 30; ``pins`` are (name, shape, y) on its
    left edge."""
    suuid, _fuuid, page = SHEETS[sname]
    pin_text = "".join(f' (pin "{name}" {shape} (at 150 {py} 180) {FONT} (uuid "{base._uuid()}"))'
                       for name, shape, py in pins)
    return (f'(sheet (at 150 {y}) (size 30 30) (uuid "{suuid}")'
            f' (property "Sheetname" "{sname}" (at 150 {y} 0) {FONT})'
            f' (property "Sheetfile" "{sname}.kicad_sch" (at 150 {y} 0) {FONT})'
            f'{pin_text} (instances (project "t" (path "/{ROOT_UUID}" (page "{page}")))))')


def stub(x, y, name, ref, path=f"/{ROOT_UUID}"):
    """A wire from (x, y) down to ``ref`` pin 1, labelled ``name``; no bus entry."""
    return [wire(x, y, x, y + 10), label("label", name, x, y + 5), resistor(ref, x, y + 13.81, path)]


def net_end(kind, name, ref, path):
    """Label ``name`` of ``kind`` at (40, 50) on a wire to ``ref`` pin 1."""
    return [wire(40, 50, 60, 50), label(kind, name, 40, 50), resistor(ref, 60, 53.81, path)]


def child_bus(kind_names, members, first, path, x2=140):
    """A bus from (40, 50) carrying the (kind, name) labels and tapped to R<first>.."""
    items = [bus(40, 50, x2, 50)]
    items += [label(kind, name, 40 + 45 * i, 50) for i, (kind, name) in enumerate(kind_names)]
    for k, m in enumerate(members):
        items += tap(45 + 10 * k, 50, m, f"R{first + k}", path)
    return items


def one_child(root_items, child_items):
    return {"t.kicad_sch": doc(root_items),
            "child.kicad_sch": doc(child_items, CHILD_FILE_UUID, root=False)}


def two_children(root_items, cpu_items, io_items):
    return {"t.kicad_sch": doc(root_items),
            "cpu.kicad_sch": doc(cpu_items, SHEETS["cpu"][1], root=False),
            "io.kicad_sch": doc(io_items, SHEETS["io"][1], root=False)}


def root_bus_between_sheets(cpu_pin, io_pin):
    """One root bus with no label from sheet cpu's pin to sheet io's pin; a pin is (name, shape)."""
    return [bus(100, 50, 150, 50), bus(100, 50, 100, 120), bus(100, 120, 150, 120),
            sheet_symbol("cpu", 40, [(*cpu_pin, 50)]), sheet_symbol("io", 110, [(*io_pin, 120)])]


def labels_on_a_net_wire(names, global_label=None, ground=False, ic=None):
    """A plain wire to R9 pin 1 carrying local labels ``names`` (and an optional global label,
    GND power symbol, or U1 with its power-input pin VCC, ``ic`` "hidden" or "visible", on the
    wire's end); wires labelled D0, E0, D1, E1 end on R1..R4."""
    base._n[0] = 0
    items = [wire(100, 50, 160, 50), resistor("R9", 160, 53.81, f"/{ROOT_UUID}")]
    items += [label("label", name, 105 + 10 * i, 50) for i, name in enumerate(names)]
    if global_label:
        items.append(label("global_label", global_label, 100, 50))
    if ground:
        items.append(
            f'(symbol (lib_id "power:GND") (at 100 50 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (uuid "{base._uuid()}") (property "Reference" "#PWR01" (at 100 50 0) {FONT})'
            f' (property "Value" "GND" (at 100 50 0) {FONT}) (pin "1" (uuid "{base._uuid()}"))'
            f' (instances (project "t" (path "/{ROOT_UUID}" (reference "#PWR01") (unit 1)))))')
    if ic:
        items.append(
            f'(symbol (lib_id "t:IC") (at 100 50 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (uuid "{base._uuid()}") (property "Reference" "U1" (at 100 50 0) {FONT})'
            f' (property "Value" "IC" (at 100 50 0) {FONT}) (pin "1" (uuid "{base._uuid()}"))'
            f' (pin "2" (uuid "{base._uuid()}"))'
            f' (instances (project "t" (path "/{ROOT_UUID}" (reference "U1") (unit 1)))))')
    for k, m in enumerate(("D0", "E0", "D1", "E1")):
        items += stub(100 + 10 * k, 70, m, f"R{k + 1}")
    text = doc(items)
    if ground:
        text = text.replace(base.R_LIB, base.R_LIB[:-1] + GND_LIB + ")")
    if ic:
        lib = IC_LIB if ic == "hidden" else IC_LIB.replace("(length 0) hide", "(length 0)")
        text = text.replace(base.R_LIB, base.R_LIB[:-1] + lib + ")")
    return {"t.kicad_sch": text}


def unresolved(result):
    return [(u["reason"], u["name"]) for u in result["bus_topology"]["unresolved"]]


class Case(unittest.TestCase):
    def check(self, files, expected):
        result = analyze(files)
        # a netlist lists no power symbol
        got = {frozenset(r for r in g if not r.startswith("#")) for g in pin1_groups(result)}
        self.assertEqual(got, expected)
        return result


class BusWithoutABusWireTest(Case):
    def test_bus_label_on_a_sheet_pin_pairs_by_position(self):
        """Local label P[0..1] placed on sheet pin D[0..1], no bus wire.
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        base._n[0] = 0
        p = [label("label", "P[0..1]", 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += stub(100, 70, "P0", "R1") + stub(110, 70, "P1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        result = self.check(one_child(p, c), groups({"R1", "R11"}, {"R2", "R12"}))
        self.assertEqual(unresolved(result), [])

    def test_two_bus_labels_on_a_net_wire_alias_by_position(self):
        """Local labels D[0..1] and E[0..1] on one plain wire.
        kicad-cli 10.0.8: {R1, R2} {R3, R4} {R9}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]"]),
                   groups({"R1", "R2"}, {"R3", "R4"}, {"R9"}))

    def test_plain_local_label_of_a_lower_name_keeps_the_wire_a_net(self):
        """The same wire with local label A as well: A sorts before D[0..1] and drives.
        kicad-cli 10.0.8: {R1} {R2} {R3} {R4} {R9}."""
        result = self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]", "A"]),
                            groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R9"}))
        self.assertEqual(unresolved(result), [])

    def test_plain_local_label_of_a_higher_name_leaves_it_a_bus(self):
        """The same wire with local label Z instead: D[0..1] sorts first and drives.
        kicad-cli 10.0.8: {R1, R2} {R3, R4} {R9}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]", "Z"]),
                   groups({"R1", "R2"}, {"R3", "R4"}, {"R9"}))

    def test_plain_global_label_outranks_a_local_bus_label(self):
        """The same wire with global label Z: a global label outranks a local one.
        kicad-cli 10.0.8: {R1} {R2} {R3} {R4} {R9}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]"], global_label="Z"),
                   groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R9"}))

    def test_power_symbol_outranks_a_local_bus_label(self):
        """The same wire with a GND power symbol on its end.
        kicad-cli 10.0.8: {R1} {R2} {R3} {R4} {R9}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]"], ground=True),
                   groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R9"}))

    def test_hidden_power_input_pin_outranks_a_local_bus_label(self):
        """The same wire ending on U1's hidden power-input pin VCC: the net is VCC.
        kicad-cli 10.0.8: {R1} {R2} {R3} {R4} {R9, U1}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]"], ic="hidden"),
                   groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R9", "U1"}))

    def test_visible_power_input_pin_leaves_it_a_bus(self):
        """The same with the pin visible: an ordinary pin, which a label outranks.
        kicad-cli 10.0.8: {R1, R2} {R3, R4} {R9, U1}."""
        self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]"], ic="visible"),
                   groups({"R1", "R2"}, {"R3", "R4"}, {"R9", "U1"}))

    def test_name_with_a_text_variable_is_not_a_bus_off_a_bus_wire(self):
        """Local label A_${#} beside D[0..1] and E[0..1]: KiCad reads it as A_1, a plain name
        that sorts first.  kicad-cli 10.0.8: {R1} {R2} {R3} {R4} {R9}."""
        result = self.check(labels_on_a_net_wire(["D[0..1]", "E[0..1]", "A_${#}"]),
                            groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R9"}))
        self.assertEqual(unresolved(result), [])

    def test_dangling_hierarchical_bus_label_is_a_port(self):
        """Child hierarchical label D[0..1] on no wire; the child's D0, D1 are labelled wires.
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "P[0..1]", 105, 50)]
        p += tap(110, 50, "P0", "R1") + tap(120, 50, "P1", "R2")
        p.append(sheet_block("D[0..1]", 150, 40, 30, 30, 50))
        c = [label("hierarchical_label", "D[0..1]", 50, 50)]
        c += stub(60, 70, "D0", "R11", CHILD_PATH) + stub(70, 70, "D1", "R12", CHILD_PATH)
        self.check(one_child(p, c), groups({"R1", "R11"}, {"R2", "R12"}))

    def test_sheet_pin_on_a_net_wire_with_a_plain_local_label_is_a_net(self):
        """Sheet pin D[0..1] on a plain wire that carries local label ZZ: a local label
        outranks a sheet pin.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        base._n[0] = 0
        p = [wire(130, 50, 150, 50), label("label", "ZZ", 135, 50),
             sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += stub(100, 70, "D0", "R1") + stub(110, 70, "D1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        self.check(one_child(p, c), groups({"R1"}, {"R2"}, {"R11"}, {"R12"}))


class PortsLinkByNameTest(Case):
    def test_plain_named_pin_links_two_buses(self):
        """Sheet pin CW and hierarchical label CW, each on a bus labelled {A B}.
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "{A B}", 105, 50)]
        p += tap(110, 50, "A", "R1") + tap(120, 50, "B", "R2")
        p.append(sheet_block("CW", 150, 40, 30, 30, 50))
        c = child_bus([("hierarchical_label", "CW"), ("label", "{A B}")], ["A", "B"], 11, CHILD_PATH)
        result = self.check(one_child(p, c), groups({"R1", "R11"}, {"R2", "R12"}))
        self.assertEqual(unresolved(result), [])

    def test_every_hierarchical_label_of_the_name_is_linked(self):
        """The child carries hierarchical label BUS on two buses, labelled A[0..1] and B[0..1].
        kicad-cli 10.0.8: {R1, R11, R21} {R2, R12, R22}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "P[0..1]", 105, 50)]
        p += tap(110, 50, "P0", "R1") + tap(120, 50, "P1", "R2")
        p.append(sheet_block("BUS", 150, 40, 30, 30, 50))
        c = child_bus([("hierarchical_label", "BUS"), ("label", "A[0..1]")], ["A0", "A1"], 11,
                      CHILD_PATH)
        c += [bus(40, 120, 140, 120), label("hierarchical_label", "BUS", 40, 120),
              label("label", "B[0..1]", 85, 120)]
        c += tap(45, 120, "B0", "R21", CHILD_PATH) + tap(55, 120, "B1", "R22", CHILD_PATH)
        result = self.check(one_child(p, c), groups({"R1", "R11", "R21"}, {"R2", "R12", "R22"}))
        self.assertEqual(unresolved(result), [])

    def test_narrower_local_label_drives_the_child_bus(self):
        """Child bus with hierarchical label D[0..3] and local label Q[0..1]: Q drives it, so
        the parent's P2, P3 reach nothing.
        kicad-cli 10.0.8: {R1, R11} {R2, R12} {R3} {R4} {R13} {R14}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "P[0..3]", 105, 50)]
        for k in range(4):
            p += tap(110 + 8 * k, 50, f"P{k}", f"R{k + 1}")
        p.append(sheet_block("D[0..3]", 150, 40, 30, 30, 50))
        c = child_bus([("hierarchical_label", "D[0..3]"), ("label", "Q[0..1]")],
                      ["Q0", "Q1", "D2", "D3"], 11, CHILD_PATH)
        self.check(one_child(p, c),
                   groups({"R1", "R11"}, {"R2", "R12"}, {"R3"}, {"R4"}, {"R13"}, {"R14"}))

    def test_vector_maps_onto_a_group_by_position(self):
        """Parent bus {A B C}, sheet pin and child bus V[0..1].
        kicad-cli 10.0.8: {R1, R11} {R2, R12} {R3}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "{A B C}", 105, 50)]
        for k, m in enumerate("ABC"):
            p += tap(110 + 10 * k, 50, m, f"R{k + 1}")
        p.append(sheet_block("V[0..1]", 150, 40, 30, 30, 50))
        c = child_bus([("hierarchical_label", "V[0..1]")], ["V0", "V1"], 11, CHILD_PATH)
        self.check(one_child(p, c), groups({"R1", "R11"}, {"R2", "R12"}, {"R3"}))

    def test_vector_maps_onto_a_group_by_member_name_first(self):
        """Parent bus {V1 X V0}, sheet pin and child bus V[0..1].
        kicad-cli 10.0.8: {R1, R12} {R3, R11} {R2}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "{V1 X V0}", 105, 50)]
        for k, m in enumerate(("V1", "X", "V0")):
            p += tap(110 + 10 * k, 50, m, f"R{k + 1}")
        p.append(sheet_block("V[0..1]", 150, 40, 30, 30, 50))
        c = child_bus([("hierarchical_label", "V[0..1]")], ["V0", "V1"], 11, CHILD_PATH)
        self.check(one_child(p, c), groups({"R1", "R12"}, {"R3", "R11"}, {"R2"}))

    def test_bus_wire_with_only_plain_named_pins_is_one_net(self):
        """A root bus wire from pin SIG (sheet cpu) to pin OUT (sheet io), with a bus entry to a
        wire labelled X; each child's hierarchical label is on a plain wire.
        kicad-cli 10.0.8: {R11, R21} {R1}."""
        base._n[0] = 0
        p = root_bus_between_sheets(("SIG", "bidirectional"), ("OUT", "bidirectional"))
        p += tap(110, 50, "X", "R1")
        files = two_children(p, net_end("hierarchical_label", "SIG", "R11", sheet_path("cpu")),
                             net_end("hierarchical_label", "OUT", "R21", sheet_path("io")))
        result = self.check(files, groups({"R11", "R21"}, {"R1"}))
        self.assertEqual(unresolved(result), [])

    def test_plain_named_pins_between_two_child_buses_chain_them(self):
        """The same root bus wire; each child's hierarchical label is on a bus, labelled
        D[0..1] in cpu and E[0..1] in io.  kicad-cli 10.0.8: {R11, R21} {R12, R22}."""
        base._n[0] = 0
        p = root_bus_between_sheets(("SIG", "bidirectional"), ("OUT", "bidirectional"))
        files = two_children(
            p, child_bus([("hierarchical_label", "SIG"), ("label", "D[0..1]")], ["D0", "D1"], 11,
                         sheet_path("cpu")),
            child_bus([("hierarchical_label", "OUT"), ("label", "E[0..1]")], ["E0", "E1"], 21,
                      sheet_path("io")))
        self.check(files, groups({"R11", "R21"}, {"R12", "R22"}))

    def test_bus_wire_stays_a_bus_when_one_pin_leads_to_a_child_bus(self):
        """The same root bus wire; cpu's label is on a bus labelled D[0..1], io's on a plain
        wire.  kicad-cli 10.0.8: {R11} {R12} {R21}."""
        base._n[0] = 0
        p = root_bus_between_sheets(("SIG", "bidirectional"), ("OUT", "bidirectional"))
        files = two_children(
            p, child_bus([("hierarchical_label", "SIG"), ("label", "D[0..1]")], ["D0", "D1"], 11,
                         sheet_path("cpu")),
            net_end("hierarchical_label", "OUT", "R21", sheet_path("io")))
        result = self.check(files, groups({"R11"}, {"R12"}, {"R21"}))
        # The two pins are not one net: no net carries both names.
        for net in result["nets"].values():
            names = {lbl["name"].rsplit("/", 1)[-1] for lbl in net.get("labels", [])}
            self.assertFalse({"SIG", "OUT"} <= names, net["name"])
        self.assertEqual([f for f in result["findings"] if f.get("rule_id") == "LB-001"], [])


class BusesMeetingMidSpanTest(Case):
    """Two buses that touch away from their ends are joined by a junction, a label or a
    sheet pin exactly on the point, not by a bare end or a bus entry.  Every case here is
    KiCad's answer too.  Not followed: KiCad also joins at a net-class directive label, and
    picks the bus at a sheet pin by its own ordering (the code takes the first bus wire in
    the file)."""

    JOINED = groups({"R1", "R11"}, {"R2", "R12"})
    APART = groups({"R1"}, {"R2"}, {"R11"}, {"R12"})

    def stem(self, *extra, a_label_at=45, first=((40, 50, 140, 50),)):
        """Bus A[0..1] along y = 50, tapped to R1 (A0) and R2 (A1); a second bus starts on it
        at (100, 50) and runs to the child's pin D[0..1]; the child's D0, D1 end on R11, R12.
        ``first`` are the segments of the A bus."""
        base._n[0] = 0
        p = [bus(*seg) for seg in first]
        p += [bus(100, 50, 100, 120), bus(100, 120, 150, 120),
              sheet_block("D[0..1]", 150, 110, 30, 30, 120)]
        if a_label_at is not None:
            p.append(label("label", "A[0..1]", a_label_at, 50))
        p += tap(50, 50, "A0", "R1") + tap(60, 50, "A1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        return one_child(p + list(extra), c)

    def test_bare_bus_end_on_a_mid_span_does_not_join(self):
        """kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.stem(), self.APART)

    def test_junction_on_the_point_joins(self):
        """Guard.  kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.stem(junction(100, 50)), self.JOINED)

    def test_junction_just_off_the_point_does_not_join(self):
        """The junction is 0.03 mm along the A bus from the point.
        kicad-cli 10.0.8 and 10.0.9: {R1} {R2} {R11} {R12}."""
        self.check(self.stem(junction(100.03, 50)), self.APART)

    def test_three_bus_ends_on_one_point_join(self):
        """Guard: the A bus is two segments that end on the point.
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.stem(first=((40, 50, 100, 50), (100, 50, 140, 50))), self.JOINED)

    def test_bus_label_on_the_point_joins(self):
        """Guard: label A[0..1] sits on the point.  kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.stem(a_label_at=100), self.JOINED)

    def test_plain_local_label_on_the_point_joins(self):
        """Guard: local label FOO on the point.  kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.stem(label("label", "FOO", 100, 50)), self.JOINED)

    def test_plain_global_label_on_the_point_makes_the_buses_one_net(self):
        """Global label FOO on the point: it joins the two buses and outranks A[0..1], so
        neither bus has members.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.stem(label("global_label", "FOO", 100, 50)), self.APART)

    def test_local_label_of_a_lower_name_on_the_point_makes_the_buses_one_net(self):
        """Local label A0 on the point: A0 sorts before A[0..1].
        kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.stem(label("label", "A0", 100, 50)), self.APART)

    def test_plain_global_label_on_a_bus_joined_by_a_junction_makes_both_one_net(self):
        """A junction on the point and global label FOO further down the second bus.
        kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.stem(junction(100, 50), label("global_label", "FOO", 100, 90)),
                   self.APART)

    def test_plain_hierarchical_label_on_the_point_joins(self):
        """Guard: hierarchical label FOO on the point.
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.stem(label("hierarchical_label", "FOO", 100, 50)), self.JOINED)

    def test_bus_entry_on_the_point_does_not_join(self):
        """A bus entry at the point taps A0 to R3.
        kicad-cli 10.0.8: {R1, R3} {R2} {R11} {R12}."""
        self.check(self.stem(*tap(100, 50, "A0", "R3")),
                   groups({"R1", "R3"}, {"R2"}, {"R11"}, {"R12"}))

    def test_two_ends_meeting_on_a_mid_span_join_each_other_only(self):
        """A third bus, labelled E[0..1], also ends on the point; wires E0 (R3), E1 (R4).
        kicad-cli 10.0.8: {R3, R11} {R4, R12} {R1} {R2}."""
        extra = [bus(100, 50, 100, 30), bus(100, 30, 60, 30), label("label", "E[0..1]", 70, 30)]
        extra += stub(40, 90, "E0", "R3") + stub(50, 90, "E1", "R4")
        self.check(self.stem(*extra), groups({"R3", "R11"}, {"R4", "R12"}, {"R1"}, {"R2"}))

    def crossing(self, *extra):
        """The A bus crossed at (100, 50) by the bus that runs to the child's pin."""
        base._n[0] = 0
        p = [bus(40, 50, 140, 50), label("label", "A[0..1]", 45, 50), bus(100, 30, 100, 120),
             bus(100, 120, 150, 120), sheet_block("D[0..1]", 150, 110, 30, 30, 120)]
        p += tap(50, 50, "A0", "R1") + tap(60, 50, "A1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        return one_child(p + list(extra), c)

    def test_bare_crossing_does_not_join(self):
        """Guard.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.crossing(), self.APART)

    def test_label_on_a_crossing_joins(self):
        """Local label B[0..1] on the crossing.  kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        self.check(self.crossing(label("label", "B[0..1]", 100, 50)), self.JOINED)

    def test_plain_global_label_on_a_crossing_makes_the_buses_one_net(self):
        """Global label FOO on the crossing.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12}."""
        self.check(self.crossing(label("global_label", "FOO", 100, 50)), self.APART)

    def test_label_just_off_a_crossing_does_not_join(self):
        """Local label FOO on the A bus, 0.03 mm from the crossing.
        kicad-cli 10.0.8 and 10.0.9: {R1} {R2} {R11} {R12}."""
        self.check(self.crossing(label("label", "FOO", 100.03, 50)), self.APART)

    def at_a_sheet_pin(self, buses):
        """The child's pin D[0..1] at (150, 50) with the A bus running through it and a bus
        labelled E[0..1]; wires E0 (R3), E1 (R4).  ``buses`` in file order."""
        base._n[0] = 0
        p = [bus(*seg) for seg in buses]
        p += [label("label", "A[0..1]", 45, 50), label("label", "E[0..1]", 110, 20),
              sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += tap(50, 50, "A0", "R1") + tap(60, 50, "A1", "R2")
        p += stub(40, 90, "E0", "R3") + stub(50, 90, "E1", "R4")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        return one_child(p, c)

    A_BUS, E_END, E_ARM = (40, 50, 200, 50), (150, 50, 150, 20), (150, 20, 100, 20)

    def test_sheet_pin_joins_a_bus_end_to_the_bus_through_it(self):
        """Guard: the E bus ends on the pin, the A bus comes first in the file.
        kicad-cli 10.0.8: {R1, R3, R11} {R2, R4, R12}."""
        self.check(self.at_a_sheet_pin([self.A_BUS, self.E_END, self.E_ARM]),
                   groups({"R1", "R3", "R11"}, {"R2", "R4", "R12"}))

    def test_sheet_pin_on_a_bus_end_leaves_a_later_bus_through_it_apart(self):
        """The same with the E bus first in the file: the pin is on the E bus only.
        kicad-cli 10.0.8: {R3, R11} {R4, R12} {R1} {R2}."""
        self.check(self.at_a_sheet_pin([self.E_END, self.E_ARM, self.A_BUS]),
                   groups({"R3", "R11"}, {"R4", "R12"}, {"R1"}, {"R2"}))

    def test_sheet_pin_on_a_crossing_joins_one_bus_only(self):
        """Guard: the E bus runs on through the pin's point; the pin is on the A bus.
        kicad-cli 10.0.8: {R1, R11} {R2, R12} {R3} {R4}."""
        self.check(self.at_a_sheet_pin([self.A_BUS, (150, 80, 150, 20), self.E_ARM]),
                   groups({"R1", "R11"}, {"R2", "R12"}, {"R3"}, {"R4"}))

    def test_sheet_pin_just_inside_a_bus_end_is_on_a_crossing(self):
        """The E bus stops 0.03 mm past the pin's point, so it runs through the point and
        does not end on it.  kicad-cli 10.0.8 and 10.0.9: {R1, R11} {R2, R12} {R3} {R4}."""
        self.check(self.at_a_sheet_pin([self.A_BUS, (150, 50.03, 150, 20), self.E_ARM]),
                   groups({"R1", "R11"}, {"R2", "R12"}, {"R3"}, {"R4"}))

    def between_sheets(self, cpu_pin, io_pin, cpu_items, io_items):
        """A root bus to sheet cpu's pin; a second bus starts on its mid-span and runs to
        sheet io's pin.  No label, no junction."""
        base._n[0] = 0
        p = [bus(40, 50, 150, 50), bus(100, 50, 100, 120), bus(100, 120, 150, 120),
             sheet_symbol("cpu", 40, [(cpu_pin, "bidirectional", 50)]),
             sheet_symbol("io", 110, [(io_pin, "bidirectional", 120)])]
        return two_children(p, cpu_items, io_items)

    def test_plain_named_pins_across_a_bare_mid_span_end_are_not_one_net(self):
        """Plain-named pins SIG and OUT, each child's label on a wire to a resistor.
        kicad-cli 10.0.8: {R11} {R21}."""
        files = self.between_sheets(
            "SIG", "OUT", net_end("hierarchical_label", "SIG", "R11", sheet_path("cpu")),
            net_end("hierarchical_label", "OUT", "R21", sheet_path("io")))
        self.check(files, groups({"R11"}, {"R21"}))

    def test_pin_driven_buses_across_a_bare_mid_span_end_stay_apart(self):
        """Pins A[0..1] and B[0..1].  kicad-cli 10.0.8: {R11} {R12} {R21} {R22}."""
        files = self.between_sheets(
            "A[0..1]", "B[0..1]",
            child_bus([("hierarchical_label", "A[0..1]")], ["A0", "A1"], 11, sheet_path("cpu")),
            child_bus([("hierarchical_label", "B[0..1]")], ["B0", "B1"], 21, sheet_path("io")))
        self.check(files, groups({"R11"}, {"R12"}, {"R21"}, {"R22"}))

    def test_net_wire_end_on_a_net_wire_mid_span_is_not_a_bus_matter(self):
        """Guard: the rule is about bus wires.  A net wire from R3 ends on the mid-span of
        the net wire from R1 to R2.  kicad-cli 10.0.8: {R1, R2} {R3} bare, {R1, R2, R3}
        with a junction or a label on the point."""
        def net_t(*extra):
            base._n[0] = 0
            root = f"/{ROOT_UUID}"
            p = [wire(100, 50, 160, 50), resistor("R1", 100, 53.81, root),
                 resistor("R2", 160, 53.81, root), wire(130, 50, 130, 90),
                 resistor("R3", 130, 93.81, root), bus(40, 20, 90, 20)]
            return {"t.kicad_sch": doc(p + list(extra))}
        self.check(net_t(), groups({"R1", "R2"}, {"R3"}))
        self.check(net_t(junction(130, 50)), groups({"R1", "R2", "R3"}))
        self.check(net_t(label("label", "N", 130, 50)), groups({"R1", "R2", "R3"}))


def named(kind, name, ref, x, path=f"/{ROOT_UUID}", y=70):
    """A wire from (x, y) down to ``ref`` pin 1 carrying label ``name`` of ``kind``."""
    return [wire(x, y, x, y + 10), label(kind, name, x, y + 5), resistor(ref, x, y + 13.81, path)]


class PlainLabelOnABusWireTest(Case):
    """A bus wire is typed by its strongest driver, as an ordinary wire is: a global label,
    a local label, a hierarchical label, then a sheet pin, and at equal rank the lower name.
    Where a plain-named label drives, the wire is a net: no bus member joins it on its sheet,
    by name or by bus entry, and the plain-named items on it are one net.  Not followed: the
    buses that such a wire's sheet pins and hierarchical labels lead to still pass through
    it, where KiCad makes the whole chain one net when the plain label also outranks them;
    a component pin on the end of a bus wire, and a net wire that a junction or a pin joins
    to it, are not part of the net; a bus-named sheet pin and a plain-named one are not
    ranked against each other, so a bus wire with no label between two such pins stays a bus
    where KiCad ranks the plain-named one first (an output-shaped pin, then the lower name)
    and makes it a net."""

    DEAD = groups({"R1"}, {"R2"}, {"R11"}, {"R12"})
    LIVE = groups({"R1", "R11"}, {"R2", "R12"})

    def probe(self, *extra, bus_label=("label", "D[0..1]")):
        """A root bus wire from (100, 50) to the child's pin D[0..1], tapped to R1 (D0) and
        R2 (D1), carrying ``bus_label`` (kind, name); the child's bus, hierarchical label
        D[0..1], is tapped to R11 (D0) and R12 (D1)."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        if bus_label:
            p.append(label(*bus_label, 105, 50))
        p += tap(110, 50, "D0", "R1") + tap(120, 50, "D1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        return one_child(p + list(extra), c)

    def test_local_label_of_a_lower_name_makes_the_wire_a_net(self):
        """Local label A on the wire (and on a wire to R5): A sorts before D[0..1].
        kicad-cli 10.0.8: {R1} {R2} {R11} {R12} {R5}."""
        files = self.probe(label("label", "A", 135, 50), *named("label", "A", "R5", 40))
        result = self.check(files, self.DEAD | groups({"R5"}))
        self.assertEqual(unresolved(result), [])

    def test_label_drives_the_wire_only_within_one_unit_of_it(self):
        """Local label A beside the wire, not on it (and on a wire to R5).
        kicad-cli 10.0.8 and 10.0.9: 0.0001 mm off, one internal unit, {R1} {R2} {R11} {R12}
        {R5}; 0.0005 mm off and 0.002 mm off, {R1, R11} {R2, R12} {R5}."""
        for y, expected in ((50.0001, self.DEAD), (50.0005, self.LIVE), (50.002, self.LIVE)):
            with self.subTest(y=y):
                files = self.probe(label("label", "A", 135, y),
                                   *named("label", "A", "R5", 40))
                self.check(files, expected | groups({"R5"}))

    def test_local_label_of_a_higher_name_leaves_it_a_bus(self):
        """Guard: local label Z instead.  kicad-cli 10.0.8: {R1, R11} {R2, R12} {R5}."""
        files = self.probe(label("label", "Z", 135, 50), *named("label", "Z", "R5", 40))
        self.check(files, self.LIVE | groups({"R5"}))

    def test_global_label_outranks_a_local_bus_label(self):
        """Global label Z on the wire.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12} {R5}."""
        files = self.probe(label("global_label", "Z", 135, 50),
                           *named("global_label", "Z", "R5", 40))
        self.check(files, self.DEAD | groups({"R5"}))

    def test_hierarchical_label_does_not_outrank_a_local_bus_label(self):
        """Guard: hierarchical label A on the wire.
        kicad-cli 10.0.8: {R1, R11} {R2, R12} {R5}."""
        files = self.probe(label("hierarchical_label", "A", 135, 50),
                           *named("hierarchical_label", "A", "R5", 40))
        self.check(files, self.LIVE | groups({"R5"}))

    def test_hierarchical_labels_tie_on_the_name(self):
        """The bus label is hierarchical: hierarchical label A sorts before D[0..1] and
        drives, Z does not.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12} {R5} with A,
        {R1, R11} {R2, R12} {R5} with Z."""
        for name, expected in (("A", self.DEAD), ("Z", self.LIVE)):
            with self.subTest(name=name):
                files = self.probe(label("hierarchical_label", name, 135, 50),
                                   *named("hierarchical_label", name, "R5", 40),
                                   bus_label=("hierarchical_label", "D[0..1]"))
                self.check(files, expected | groups({"R5"}))

    def test_a_label_outranks_a_bus_sheet_pin(self):
        """No bus label on the wire, only the pin D[0..1]; hierarchical label Z on it.
        kicad-cli 10.0.8: {R1} {R2} {R11} {R12} {R5}."""
        files = self.probe(label("hierarchical_label", "Z", 135, 50),
                           *named("hierarchical_label", "Z", "R5", 40), bus_label=None)
        result = self.check(files, self.DEAD | groups({"R5"}))
        self.assertEqual(unresolved(result), [])

    def test_local_label_beside_the_hierarchical_bus_label_cuts_a_child_bus(self):
        """Two children joined by a root bus with no label, pins {X} (alias X = X_A X_B).
        Each child's bus carries hierarchical label {X} and, beside it, local label "{X",
        a plain name: a local label outranks a hierarchical one, so neither child's wire
        is a bus.  kicad-cli 10.0.8: {R11} {R12} {R21} {R22}."""
        base._n[0] = 0

        def child(first, path):
            items = child_bus([("hierarchical_label", "{X}")], ["X_A", "X_B"], first, path)
            return items + [label("label", "{X", 41.27, 50)]

        files = two_children(root_bus_between_sheets(("{X}", "input"), ("{X}", "input")),
                             child(11, sheet_path("cpu")), child(21, sheet_path("io")))
        alias = '(bus_alias "X" (members "X_A" "X_B"))\n'
        files = {name: text[:text.rstrip().rfind(")")] + alias + ")\n"
                 for name, text in files.items()}
        result = self.check(files, groups({"R11"}, {"R12"}, {"R21"}, {"R22"}))
        self.assertEqual(unresolved(result), [])

    def test_plain_labels_on_the_net_are_one_net(self):
        """Local labels A and Y and global label Z on the wire, each on a wire of its own
        too.  kicad-cli 10.0.8: {R1} {R2} {R11} {R12} {R5, R6, R7}."""
        files = self.probe(
            label("label", "A", 130, 50), label("label", "Y", 136, 50),
            label("global_label", "Z", 142, 50), *named("label", "A", "R5", 40),
            *named("label", "Y", "R6", 50), *named("global_label", "Z", "R7", 60))
        self.check(files, self.DEAD | groups({"R5", "R6", "R7"}))

    def test_plain_labels_beside_a_bus_label_that_drives_stay_apart(self):
        """Guard: local labels Y and Z on the wire.
        kicad-cli 10.0.8: {R1, R11} {R2, R12} {R5} {R6}."""
        files = self.probe(label("label", "Y", 130, 50), label("label", "Z", 140, 50),
                           *named("label", "Y", "R5", 40), *named("label", "Z", "R6", 50))
        self.check(files, self.LIVE | groups({"R5"}, {"R6"}))

    def test_two_plain_labels_on_a_bus_wire_with_no_bus_item_are_one_net(self):
        """A bus wire that carries local labels A and B and nothing else.
        kicad-cli 10.0.8: {R5, R6}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "A", 110, 50), label("label", "B", 130, 50)]
        p += named("label", "A", "R5", 40) + named("label", "B", "R6", 50)
        self.check({"t.kicad_sch": doc(p)}, groups({"R5", "R6"}))

    def test_plain_label_on_a_wire_of_plain_named_pins_joins_their_net(self):
        """A root bus wire from pin SIG (sheet cpu) to pin OUT (sheet io) with local label
        NETX on it; each child's hierarchical label is on a plain wire.
        kicad-cli 10.0.8: {R1, R11, R21}."""
        base._n[0] = 0
        p = root_bus_between_sheets(("SIG", "bidirectional"), ("OUT", "bidirectional"))
        p += [label("label", "NETX", 100, 80)] + named("label", "NETX", "R1", 60)
        files = two_children(p, net_end("hierarchical_label", "SIG", "R11", sheet_path("cpu")),
                             net_end("hierarchical_label", "OUT", "R21", sheet_path("io")))
        self.check(files, groups({"R1", "R11", "R21"}))

    def test_bus_named_port_carries_the_net_between_two_such_wires(self):
        """The root wire has no bus label and carries local label A; the child's bus carries
        hierarchical label D[0..1] and local label B.  Both are nets, and the pin links
        them by name.  kicad-cli 10.0.8: {R5, R15} {R11} {R12}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50),
             label("label", "A", 130, 50)] + named("label", "A", "R5", 40)
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        c += [label("label", "B", 100, 50)] + named("label", "B", "R15", 30, CHILD_PATH, 80)
        self.check(one_child(p, c), groups({"R5", "R15"}, {"R11"}, {"R12"}))

    def test_bus_named_port_carries_the_net_to_an_ordinary_wire(self):
        """The root wire as before; the child's hierarchical label D[0..1] is on a plain
        wire to R15.  kicad-cli 10.0.8: {R5, R15}.  The other way round, a root plain wire
        from R9 to the pin and a child bus with hierarchical label D[0..1] and local label
        B: {R9, R15}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50),
             label("label", "A", 130, 50)] + named("label", "A", "R5", 40)
        c = net_end("hierarchical_label", "D[0..1]", "R15", CHILD_PATH)
        self.check(one_child(p, c), groups({"R5", "R15"}))
        base._n[0] = 0
        p = [wire(130, 50, 150, 50), resistor("R9", 130, 53.81, f"/{ROOT_UUID}"),
             sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        c = [bus(40, 50, 140, 50), label("hierarchical_label", "D[0..1]", 40, 50),
             label("label", "B", 100, 50)] + named("label", "B", "R15", 30, CHILD_PATH, 80)
        self.check(one_child(p, c), groups({"R9", "R15"}))

    def test_two_such_wires_with_one_port_name_are_one_net_in_a_child_only(self):
        """Two bus wires, each with hierarchical label D[0..1] and a local label: A on one
        (and on a wire to R15), B on the other (R16).  In the root sheet, where the label
        has no pin: kicad-cli 10.0.8 {R15} {R16}.  In a child whose pin D[0..1] is on a root
        bus labelled D[0..1], tapped to R1 and R2: {R1} {R2} {R15, R16}."""
        def two(path):
            items = []
            for y, name, ref, x in ((50, "A", "R15", 30), (120, "B", "R16", 50)):
                items += [bus(40, y, 140, y), label("hierarchical_label", "D[0..1]", 40, y),
                          label("label", name, 100, y)] + named("label", name, ref, x, path, 160)
            return items

        base._n[0] = 0
        self.check({"t.kicad_sch": doc(two(f"/{ROOT_UUID}"))}, groups({"R15"}, {"R16"}))
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "D[0..1]", 105, 50),
             sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += tap(110, 50, "D0", "R1") + tap(120, 50, "D1", "R2")
        self.check(one_child(p, two(CHILD_PATH)), groups({"R1"}, {"R2"}, {"R15", "R16"}))

    def test_child_buses_still_pass_through_a_wire_a_hierarchical_label_drives(self):
        """Guard: a root bus wire with no bus label between pins D[0..1] of cpu and io,
        carrying hierarchical label H; each child's bus carries local label D[0..1], which
        outranks H along the chain.  kicad-cli 10.0.8: {R11, R21} {R12, R22}."""
        base._n[0] = 0
        p = root_bus_between_sheets(("D[0..1]", "bidirectional"), ("D[0..1]", "bidirectional"))
        p.append(label("hierarchical_label", "H", 100, 80))
        kinds = [("hierarchical_label", "D[0..1]"), ("label", "D[0..1]")]
        files = two_children(p, child_bus(kinds, ["D0", "D1"], 11, sheet_path("cpu")),
                             child_bus(kinds, ["D0", "D1"], 21, sheet_path("io")))
        self.check(files, groups({"R11", "R21"}, {"R12", "R22"}))


class NetOnABusOfTheSameNameTest(Case):
    """A net that carries a bus label it outranked becomes the first member of a bus on its
    sheet that carries that name (KiCad records the net under the whole bus, and resolves
    the whole bus to member 0), unless a global label or a global power pin drives the net."""

    def sheet(self, plain=("label", "C7"), first="D[0..1]", second=("label", "D[0..1]"),
              second_taps=("D0", "D1"), through_a_wire=False, extra=None, lib=""):
        """Bus wire 1 carries local bus label ``first`` and the ``plain`` label, tapped to R1
        (D0) and R2 (D1); R5 is on a wire of the plain name, (40, 70) to (40, 80), or on a
        net wire that ends on the plain label's point.  Bus wire 2 carries ``second``,
        tapped to R3 and R4.  ``extra()`` gives more items, ``lib`` their library symbol."""
        base._n[0] = 0
        kind, name = plain
        p = [bus(100, 50, 150, 50), label("label", first, 105, 50), label(kind, name, 135, 50)]
        p += tap(110, 50, "D0", "R1") + tap(120, 50, "D1", "R2")
        if through_a_wire:
            p += [wire(135, 50, 135, 40), resistor("R5", 135, 43.81, f"/{ROOT_UUID}")]
        else:
            p += named(kind, name, "R5", 40)
        if second:
            p += [bus(100, 120, 150, 120), label(*second, 105, 120)]
            p += tap(110, 120, second_taps[0], "R3") + tap(120, 120, second_taps[1], "R4")
        text = doc(p + (extra() if extra else []))
        return {"t.kicad_sch": text.replace(base.R_LIB, base.R_LIB[:-1] + lib + ")")}

    def name_of(self, result, ref):
        return next(net["name"] for net in result["nets"].values()
                    if any(pin["component"] == ref for pin in net.get("pins", [])))

    def test_net_joins_the_first_member_of_the_other_bus(self):
        """Local label C7 sorts before D[0..1]; a second bus wire carries D[0..1].
        kicad-cli 10.0.8: {R1, R3, R5} {R2, R4}, the net named /D0."""
        result = self.check(self.sheet(), groups({"R1", "R3", "R5"}, {"R2", "R4"}))
        self.assertEqual(self.name_of(result, "R5"), "D0")

    def test_plain_label_where_a_net_wire_ends_on_the_bus(self):
        """The same with R5 on a net wire that ends on the bus at label C7.
        kicad-cli 10.0.8: {R1, R3, R5} {R2, R4}, the net named /D0."""
        result = self.check(self.sheet(through_a_wire=True),
                            groups({"R1", "R3", "R5"}, {"R2", "R4"}))
        self.assertEqual(self.name_of(result, "R5"), "D0")

    def test_no_other_bus_of_the_name_no_member(self):
        """Guard: no second bus wire.  kicad-cli 10.0.8: {R1} {R2} {R5}.  A second bus of
        another name, E[0..1]: {R1} {R2} {R3} {R4} {R5}.  One of another width, D[0..3]:
        {R1, R3} {R2, R4} {R5}."""
        self.check(self.sheet(second=None), groups({"R1"}, {"R2"}, {"R5"}))
        self.check(self.sheet(second=("label", "E[0..1]"), second_taps=("E0", "E1")),
                   groups({"R1"}, {"R2"}, {"R3"}, {"R4"}, {"R5"}))
        self.check(self.sheet(second=("label", "D[0..3]")),
                   groups({"R1", "R3"}, {"R2", "R4"}, {"R5"}))

    def test_net_a_global_label_drives_is_no_member(self):
        """Guard: global label GZ instead of C7.  kicad-cli 10.0.8: {R1, R3} {R2, R4} {R5}."""
        self.check(self.sheet(plain=("global_label", "GZ")),
                   groups({"R1", "R3"}, {"R2", "R4"}, {"R5"}))

    def test_net_with_a_global_driver_elsewhere_is_no_member(self):
        """Guard: the wire that carries C7 to R5 also carries global label GZ, then a GND
        power symbol, then U1's hidden power-input pin VCC.  kicad-cli 10.0.8:
        {R1, R3} {R2, R4} {R5} with the label and with the symbol, {R1, R3} {R2, R4}
        {R5, U1} with the pin."""
        def symbol(lib_id, ref, pins):
            return [f'(symbol (lib_id "{lib_id}") (at 40 80 0) (unit 1) (in_bom yes) (on_board yes)'
                    f' (uuid "{base._uuid()}") (property "Reference" "{ref}" (at 40 80 0) {FONT})'
                    f' (property "Value" "{lib_id.split(":")[1]}" (at 40 80 0) {FONT})'
                    + "".join(f' (pin "{n}" (uuid "{base._uuid()}"))' for n in pins)
                    + f' (instances (project "t" (path "/{ROOT_UUID}" (reference "{ref}")'
                    ' (unit 1)))))']

        apart = groups({"R1", "R3"}, {"R2", "R4"}, {"R5"})
        self.check(self.sheet(extra=lambda: [label("global_label", "GZ", 40, 70)]), apart)
        self.check(self.sheet(extra=lambda: symbol("power:GND", "#PWR01", "1"), lib=GND_LIB),
                   apart)
        self.check(self.sheet(extra=lambda: symbol("t:IC", "U1", "12"), lib=IC_LIB),
                   groups({"R1", "R3"}, {"R2", "R4"}, {"R5", "U1"}))

    def test_first_member_of_a_vector_that_starts_above_zero(self):
        """Both bus labels are D[4..5]; the second wire's taps are D4 and D5.
        kicad-cli 10.0.8: {R1} {R2} {R3, R5} {R4}.  With both taps D5, so that no wire is
        labelled D4: {R1} {R2} {R3, R4} {R5}, R5's net named /D4."""
        files = self.sheet(first="D[4..5]", second=("label", "D[4..5]"),
                           second_taps=("D4", "D5"))
        self.check(files, groups({"R1"}, {"R2"}, {"R3", "R5"}, {"R4"}))
        files = self.sheet(first="D[4..5]", second=("label", "D[4..5]"),
                           second_taps=("D5", "D5"))
        result = self.check(files, groups({"R1"}, {"R2"}, {"R3", "R4"}, {"R5"}))
        self.assertEqual(self.name_of(result, "R5"), "D4")

    def test_sheet_pin_on_the_net_does_not_make_it_a_member(self):
        """Bus wire 1 carries the pin D[0..1] of a child and local label C7 (R5), no bus
        label; bus wire 2 carries local label D[0..1], tapped to R3 and R4; the child's
        bus, hierarchical label D[0..1], is tapped to R11 and R12.
        kicad-cli 10.0.8: {R3} {R4} {R5} {R11} {R12}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50),
             label("label", "C7", 135, 50)] + named("label", "C7", "R5", 40)
        p += [bus(100, 120, 150, 120), label("label", "D[0..1]", 105, 120)]
        p += tap(110, 120, "D0", "R3") + tap(120, 120, "D1", "R4")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        self.check(one_child(p, c), groups({"R3"}, {"R4"}, {"R5"}, {"R11"}, {"R12"}))

    def test_other_bus_under_a_global_or_a_hierarchical_label(self):
        """The second bus wire's label D[0..1] is global, then hierarchical.
        kicad-cli 10.0.8: {R1, R3, R5} {R2, R4} both times."""
        for kind in ("global_label", "hierarchical_label"):
            with self.subTest(kind=kind):
                self.check(self.sheet(second=(kind, "D[0..1]")),
                           groups({"R1", "R3", "R5"}, {"R2", "R4"}))

    def test_member_reaches_the_parent_sheet(self):
        """In a child sheet: a bus wire with local labels D[0..1] and C7, C7 on a wire to
        R15, and a second bus wire with hierarchical label D[0..1] and no tap.  The root
        bus D[0..1] is tapped to R1 (D0) and R2 (D1).  kicad-cli 10.0.8: {R1, R15} {R2}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), label("label", "D[0..1]", 105, 50),
             sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += tap(110, 50, "D0", "R1") + tap(120, 50, "D1", "R2")
        c = [bus(40, 50, 140, 50), label("hierarchical_label", "D[0..1]", 40, 50),
             bus(40, 100, 140, 100), label("label", "D[0..1]", 45, 100),
             label("label", "C7", 100, 100)] + named("label", "C7", "R15", 30, CHILD_PATH, 120)
        self.check(one_child(p, c), groups({"R1", "R15"}, {"R2"}))


class PinDrivenBusTest(Case):
    def shaped(self, cpu_shape, io_shape):
        base._n[0] = 0
        p = root_bus_between_sheets(("A[0..1]", cpu_shape), ("B[0..1]", io_shape))
        p += stub(60, 70, "A0", "R1") + stub(70, 70, "B0", "R2")
        return two_children(
            p, child_bus([("hierarchical_label", "A[0..1]")], ["A0", "A1"], 11, sheet_path("cpu")),
            child_bus([("hierarchical_label", "B[0..1]")], ["B0", "B1"], 21, sheet_path("io")))

    def test_output_shaped_pin_drives_over_a_lower_name(self):
        """Pins A[0..1] (input) and B[0..1] (output) on one root bus wire with no label; root
        wires labelled A0 (R1) and B0 (R2).  kicad-cli 10.0.8: {R2, R11, R21} {R12, R22} {R1}."""
        self.check(self.shaped("input", "output"),
                   groups({"R2", "R11", "R21"}, {"R12", "R22"}, {"R1"}))

    def test_lower_name_drives_between_pins_of_one_shape(self):
        """Both pins input.  kicad-cli 10.0.8: {R1, R11, R21} {R12, R22} {R2}."""
        self.check(self.shaped("input", "input"),
                   groups({"R1", "R11", "R21"}, {"R12", "R22"}, {"R2"}))

    def ranged(self, cpu_pin, io_pin, first, stubs):
        """Pins ``cpu_pin`` (two members) and ``io_pin`` (four, the cpu pin's among them) on
        one root bus wire with no label, each a (name, shape); the io members start at
        X<first>; root wires labelled ``stubs`` end on R1, R2.."""
        base._n[0] = 0
        p = root_bus_between_sheets(cpu_pin, io_pin)
        for k, m in enumerate(stubs):
            p += stub(40 + 10 * k, 70, m, f"R{k + 1}")
        lo = int(cpu_pin[0][2:].split("..")[0])
        return two_children(
            p, child_bus([("hierarchical_label", cpu_pin[0])], [f"X{lo}", f"X{lo + 1}"], 11,
                         sheet_path("cpu")),
            child_bus([("hierarchical_label", io_pin[0])], [f"X{first + k}" for k in range(4)],
                      21, sheet_path("io")))

    def test_output_shaped_pin_drives_over_a_pin_that_names_more_members(self):
        """Pins X[2..3] (output) and X[0..3] (input); root wires labelled X0 (R1), X2 (R2).
        The output pin drives: io's X0 lands on X2.
        kicad-cli 10.0.8: {R2, R11, R21} {R12, R22} {R1} {R23} {R24}."""
        self.check(self.ranged(("X[2..3]", "output"), ("X[0..3]", "input"), 0, ["X0", "X2"]),
                   groups({"R2", "R11", "R21"}, {"R12", "R22"}, {"R1"}, {"R23"}, {"R24"}))

    def test_output_shaped_pin_that_names_more_members_drives(self):
        """The shapes swapped: X[2..3] (input), X[0..3] (output).
        kicad-cli 10.0.8: {R1, R11, R21} {R12, R22} {R2} {R23} {R24}."""
        self.check(self.ranged(("X[2..3]", "input"), ("X[0..3]", "output"), 0, ["X0", "X2"]),
                   groups({"R1", "R11", "R21"}, {"R12", "R22"}, {"R2"}, {"R23"}, {"R24"}))

    def test_lower_name_drives_over_a_pin_that_names_more_members(self):
        """Pins X[10..11] and X[9..12], both input; root wires labelled X10 (R1), X9 (R2),
        X11 (R3).  X[10..11] sorts first and drives: io's X9 lands on X10.
        kicad-cli 10.0.8: {R1, R11, R21} {R3, R12, R22} {R2} {R23} {R24}."""
        self.check(self.ranged(("X[10..11]", "input"), ("X[9..12]", "input"), 9,
                               ["X10", "X9", "X11"]),
                   groups({"R1", "R11", "R21"}, {"R3", "R12", "R22"}, {"R2"}, {"R23"}, {"R24"}))

    def test_pin_driven_vector_joins_the_sheets_nets_by_member_name(self):
        """Pin D[0..1] on a root bus wire with no label; root wires labelled D0 (R1), D1 (R2).
        kicad-cli 10.0.8: {R1, R11} {R2, R12}."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block("D[0..1]", 150, 40, 30, 30, 50)]
        p += stub(60, 70, "D0", "R1") + stub(70, 70, "D1", "R2")
        c = child_bus([("hierarchical_label", "D[0..1]")], ["D0", "D1"], 11, CHILD_PATH)
        self.check(one_child(p, c), groups({"R1", "R11"}, {"R2", "R12"}))

    def same_name_elsewhere(self, pin, kind, members):
        """Pin ``pin`` on a root bus wire with no label, tapped by a wire labelled
        ``members[0]`` to R3; a second root bus carries a ``kind`` label of the same name and
        is tapped to R1, R2; the child's bus to R11, R12."""
        base._n[0] = 0
        p = [bus(100, 50, 150, 50), sheet_block(pin, 150, 40, 30, 30, 50),
             bus(40, 100, 90, 100), label(kind, pin, 40, 100)]
        p += tap(50, 100, members[0], "R1") + tap(60, 100, members[1], "R2")
        p += tap(110, 50, members[0], "R3")
        c = child_bus([("hierarchical_label", pin)], members, 11, CHILD_PATH)
        return one_child(p, c)

    def test_pin_driven_group_named_like_another_bus_joins_nothing_by_name(self):
        """Group pin C{TX RX}; the second root bus carries a root hierarchical label C{TX RX}.
        The root's C.TX wires join each other and stay off the pin's bus.
        kicad-cli 10.0.8: {R1, R3} {R2} {R11} {R12}."""
        self.check(self.same_name_elsewhere("C{TX RX}", "hierarchical_label", ["C.TX", "C.RX"]),
                   groups({"R1", "R3"}, {"R2"}, {"R11"}, {"R12"}))

    def test_pin_driven_vector_named_like_another_bus_still_joins(self):
        """Vector pin D[0..1]; the second root bus carries local label D[0..1].
        kicad-cli 10.0.8: {R1, R3, R11} {R2, R12}."""
        self.check(self.same_name_elsewhere("D[0..1]", "label", ["D0", "D1"]),
                   groups({"R1", "R3", "R11"}, {"R2", "R12"}))

    def test_global_bus_of_the_pins_name_blocks_the_join(self):
        """Vector pin D[0..1]; the second root bus carries global label D[0..1].
        kicad-cli 10.0.8: {R1, R3} {R2} {R11} {R12}."""
        self.check(self.same_name_elsewhere("D[0..1]", "global_label", ["D0", "D1"]),
                   groups({"R1", "R3"}, {"R2"}, {"R11"}, {"R12"}))


class InternalKeysTest(unittest.TestCase):
    def test_no_output_label_carries_the_pin_shape(self):
        base._n[0] = 0
        p = root_bus_between_sheets(("A[0..1]", "input"), ("B[0..1]", "output"))
        files = two_children(
            p, child_bus([("hierarchical_label", "A[0..1]")], ["A0", "A1"], 11, sheet_path("cpu")),
            child_bus([("hierarchical_label", "B[0..1]")], ["B0", "B1"], 21, sheet_path("io")))
        result = analyze(files)
        self.assertTrue(any(lbl["name"].endswith("B[0..1]") for lbl in result["labels"]))
        for lbl in result["labels"]:
            self.assertFalse([k for k in lbl if k.startswith("_pin")], lbl)
        for net in result["nets"].values():
            for lbl in net.get("labels", []):
                self.assertFalse([k for k in lbl if k.startswith("_pin")], lbl)


class PairOntoDriverTest(unittest.TestCase):
    def test_vector_onto_a_group_by_name_then_flat_position(self):
        pairs, reason = pair_onto_driver("{V1 X V0}", ["V1", "X", "V0"], "V[0..1]", ["V0", "V1"])
        self.assertEqual(pairs, [("V0", "V0"), ("V1", "V1")])
        self.assertIsNone(reason)
        pairs, reason = pair_onto_driver("{A B C}", ["A", "B", "C"], "V[0..3]", ["V0", "V1", "V2", "V3"])
        self.assertEqual(pairs, [("A", "V0"), ("B", "V1"), ("C", "V2")])
        self.assertIsNone(reason)

    def test_other_kinds_pair_as_across_a_sheet_pin(self):
        self.assertEqual(pair_onto_driver("P[0..3]", ["P0", "P1", "P2", "P3"], "D[0..1]", ["D0", "D1"]),
                         ([("P0", "D0"), ("P1", "D1")], None))
        self.assertEqual(pair_onto_driver("V[0..1]", ["V0", "V1"], "{A B C}", ["A", "B", "C"]),
                         ([], "bus_width_mismatch"))


def _port(role, name, members, cluster, **extra):
    return dict({"role": role, "ns": "/s1", "name": name, "members": members, "cluster": cluster,
                 "sheet": 0 if role == "pin" else 1}, **extra)


class MatchPortsTest(unittest.TestCase):
    def test_both_hierarchical_labels_of_one_name_pair_and_leave_no_note(self):
        notes = []
        pairs = match_ports([_port("pin", "D[0..1]", ["D0", "D1"], "p")],
                            [_port("hier", "D[0..1]", ["D0", "D1"], "h1"),
                             _port("hier", "D[0..1]", ["D0", "D1"], "h2")], notes)
        self.assertEqual(pairs, [((0, "p", "D0"), (1, "h1", "D0")), ((0, "p", "D1"), (1, "h1", "D1")),
                                 ((0, "p", "D0"), (1, "h2", "D0")), ((0, "p", "D1"), (1, "h2", "D1"))])
        self.assertEqual(notes, [])

    def test_plain_named_port_pairs_only_between_two_buses(self):
        pin = _port("pin", "CW", [], "p", net_port=True, parent_ordered=["A", "B"],
                    parent_name="{A B}", parent_rank=1)
        bus_child = _port("hier", "CW", [], "h", net_port=True, child_ordered=["A", "B"],
                          child_name="{A B}", child_rank=1)
        net_child = _port("hier", "CW", [], "h", net_port=True, child_ordered=None,
                          child_name=None, child_rank=3)
        notes = []
        self.assertEqual(match_ports([pin], [bus_child], notes),
                         [((0, "p", "A"), (1, "h", "A")), ((0, "p", "B"), (1, "h", "B"))])
        self.assertEqual(match_ports([pin], [net_child], notes), [])
        self.assertEqual(match_ports([pin], [], notes), [])
        self.assertEqual(match_ports([], [net_child], notes), [])
        self.assertEqual(notes, [])

    def test_stronger_child_label_drives_the_pair(self):
        # A local group label in the child outranks the parent's hierarchical vector label:
        # the vector maps onto the group by position.
        pin = _port("pin", "X", [], "p", net_port=True, parent_ordered=["V0", "V1"],
                    parent_name="V[0..1]", parent_rank=2)
        child = _port("hier", "X", [], "h", net_port=True, child_ordered=["A", "B", "C"],
                      child_name="{A B C}", child_rank=1)
        self.assertEqual(match_ports([pin], [child], []),
                         [((0, "p", "V0"), (1, "h", "A")), ((0, "p", "V1"), (1, "h", "B"))])


def _pins(*pins):
    g = BusGraph(0, [{"x1": 0, "y1": 0, "x2": 100, "y2": 0}], [], {})
    for i, (name, shape) in enumerate(pins):
        g.add_bus_label(name, 5 + 10 * i, 0, role="pin", shape=shape)
    g.finalize()
    return g, g.cluster_at(0, 0)


class PinDriverTest(unittest.TestCase):
    def test_output_shape_then_name(self):
        g, cid = _pins(("A[0..1]", "input"), ("B[0..1]", "output"))
        self.assertEqual(g.pin_driver(cid)["name"], "B[0..1]")
        g, cid = _pins(("B[0..1]", "input"), ("A[0..1]", "input"))
        self.assertEqual(g.pin_driver(cid)["name"], "A[0..1]")
        # the pin that names more members does not drive for that
        g, cid = _pins(("X[2..3]", "output"), ("X[0..3]", "input"))
        self.assertEqual(g.pin_driver(cid)["name"], "X[2..3]")
        g, cid = _pins(("X[10..11]", "input"), ("X[9..12]", "input"))
        self.assertEqual(g.pin_driver(cid)["name"], "X[10..11]")

    def test_no_pin_drives_a_labelled_bus(self):
        g = BusGraph(0, [{"x1": 0, "y1": 0, "x2": 100, "y2": 0}], [], {})
        g.add_bus_label("X[0..1]", 5, 0, role="pin", shape="output")
        g.add_bus_label("D[0..1]", 15, 0, role="hier")
        g.finalize()
        self.assertIsNone(g.pin_driver(g.cluster_at(0, 0)))

    def test_label_off_every_bus_wire_is_a_bus_of_its_point_only_on_request(self):
        g = BusGraph(0, [], [], {})
        self.assertFalse(g.add_bus_label("D[0..1]", 5, 5))
        self.assertTrue(g.add_bus_label("D[0..1]", 5, 5, point_ok=True))
        self.assertTrue(g.add_bus_label("E[0..1]", 9, 5, point_ok=True))
        g.join_points(5, 5, 9, 5)
        g.finalize()
        self.assertEqual(g.cluster_at(5, 5), g.cluster_at(9, 5))
        self.assertEqual(g.cluster_driver(g.cluster_at(5, 5))["name"], "D[0..1]")


def _net(*items, aliases=None):
    """A bus wire carrying ``items``: (kind, name), kind "bus" for a bus-named local label."""
    g = BusGraph(0, [{"x1": 0, "y1": 0, "x2": 100, "y2": 0}], [], aliases or {})
    for i, (kind, name) in enumerate(items):
        x = 5 + 10 * i
        if kind.startswith("bus"):
            g.add_bus_label(name, x, 0, role=kind[4:] or "local")
        elif kind in ("pin", "hier"):
            g.add_net_port(name, x, 0, role=kind)
        else:
            g.add_net_label(name, x, 0, role=kind)
    g.finalize()
    return g, g.cluster_at(0, 0)


class NetDriverTest(unittest.TestCase):
    def test_kind_then_name(self):
        for items, driver in (
                ([("bus", "D[0..1]"), ("local", "A")], "A"),
                ([("bus", "D[0..1]"), ("local", "Z")], None),
                ([("bus", "D[0..1]"), ("hier", "A")], None),
                ([("bus", "D[0..1]"), ("global", "Z")], "Z"),
                ([("bus:global", "D[0..1]"), ("global", "Z")], None),
                ([("bus:global", "D[0..1]"), ("local", "A")], None),
                ([("bus:hier", "D[0..1]"), ("local", "Z")], "Z"),
                ([("bus:hier", "D[0..1]"), ("hier", "A")], "A"),
                ([("bus:hier", "D[0..1]"), ("hier", "Z")], None),
                ([("bus:pin", "D[0..1]"), ("hier", "Z")], "Z"),
                # KiCad ranks these two pins (an output-shaped one first, then the lower
                # name) and can answer A; they are not ranked against each other here.
                ([("bus:pin", "D[0..1]"), ("pin", "A")], None),
                ([("bus", "D[0..1]"), ("local", "Z"), ("global", "Y")], "Y"),
                ([("local", "B"), ("local", "A")], "A")):
            with self.subTest(items=items):
                g, cid = _net(*items)
                got = g.net_driver(cid)
                self.assertEqual(got and got["name"], driver)
                has_bus = any(kind.startswith("bus") for kind, _name in items)
                self.assertEqual(g.net_driven(cid), driver is not None and has_bus)

    def test_bus_name_without_members_is_not_a_plain_label(self):
        """G{AL} with an empty alias AL is a bus name with no members: KiCad does not take
        it for a net label (kicad-cli 10.0.8: on a bus wire beside local label ZZ, the nets
        of the two names stay apart)."""
        g, cid = _net(("local", "G{AL}"), ("local", "ZZ"), aliases={"AL": []})
        self.assertEqual(g.net_driver(cid)["name"], "ZZ")
        self.assertEqual([points for _cid, _drv, points in g.net_wires()], [[(15, 0)]])

    def test_label_within_one_unit_is_on_the_wire(self):
        """On the wire means within one KiCad internal unit (0.0001 mm) of it; the drawings
        and their kicad-cli partitions are in
        PlainLabelOnABusWireTest.test_label_drives_the_wire_only_within_one_unit_of_it."""
        for off, on_the_wire in ((0.0001, True), (0.0005, False), (0.002, False)):
            with self.subTest(off=off):
                g = BusGraph(0, [{"x1": 0, "y1": 0, "x2": 100, "y2": 0}], [], {})
                g.add_bus_label("D[0..1]", 5, 0)
                g.add_net_label("A", 15, off, role="local")
                g.finalize()
                got = g.net_driver(g.cluster_at(0, 0))
                self.assertEqual(got and got["name"], "A" if on_the_wire else None)

    def test_plain_named_ports_alone_are_left_to_the_port_rule(self):
        g, cid = _net(("pin", "SIG"), ("hier", "OUT"))
        self.assertEqual(g.net_wires(), [])
        self.assertEqual(len(g.net_port_wires()), 1)

    def test_same_named_bus_is_named_with_its_first_member(self):
        def graph(*plain):
            g = BusGraph(0, [{"x1": 0, "y1": 0, "x2": 100, "y2": 0},
                             {"x1": 0, "y1": 50, "x2": 100, "y2": 50},
                             {"x1": 0, "y1": 90, "x2": 100, "y2": 90}], [], {})
            g.add_bus_label("D[4..5]", 5, 0)
            for i, (name, role) in enumerate(plain):
                g.add_net_label(name, 15 + 10 * i, 0, role=role)
            g.add_bus_label("A[0..1]", 5, 50)
            g.add_bus_label("D[4..5]", 15, 50)
            g.add_bus_label("D[4..7]", 5, 90)
            g.finalize()
            return g

        g = graph(("C7", "local"))
        self.assertEqual(g.same_named_buses(g.cluster_at(0, 0)), [(g.cluster_at(0, 50), "A0")])
        self.assertEqual(g.same_named_buses(g.cluster_at(0, 50)), [])
        g = graph(("C7", "local"), ("GZ", "global"))
        self.assertEqual(g.same_named_buses(g.cluster_at(0, 0)), [])


if __name__ == "__main__":
    unittest.main()
