"""A bus never merges two nets that each have a global driver (connection_graph.cpp
propagateToNeighbors keeps a neighbour of PRIORITY::POWER_PIN or higher on its own net).
Every expected grouping is the kicad-cli 10.0 netlist of the same generated schematic."""
import unittest
from unittest import mock

from tools.tests import test_bus_conformance as c

BUS = "{SCL SDA}"
POWER_LIB = (f' (symbol "power:PX" (power) (in_bom yes) (on_board yes)'
             f' (property "Reference" "#PWR" (at 0 0 0) {c.FONT}) (property "Value" "PX" (at 0 0 0) {c.FONT})'
             f' (symbol "PX_1_1" (pin power_in line (at 0 0 90) (length 0)'
             f' (name "" {c.FONT}) (number "1" {c.FONT})))))')


def _power(net, ref, x, y, path):
    return (f'(symbol (lib_id "power:PX") (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (uuid "{c._uuid()}") (property "Reference" "{ref}" (at {x} {y} 0) {c.FONT})'
            f' (property "Value" "{net}" (at {x} {y} 0) {c.FONT}) (pin "1" (uuid "{c._uuid()}"))'
            f' (instances (project "t" (path "{path}" (reference "{ref}") (unit 1)))))')


def _driver(spec, ref, path):
    if spec is None:
        return []
    kind, net = spec
    if kind == "global":
        return [c.label("global_label", net, 112.54, 104.54)]
    return [c.wire(112.54, 112.54, 117.62, 112.54), _power(net, ref, 117.62, 112.54, path)]


def _groups(root_driver, child_driver):
    """R1 taps SCL on the root sheet, R2 taps SCL in the child, joined by a sheet-pin bus."""
    root = ([c.bus(100, 100, 150, 100), c.label("label", BUS, 102, 100),
             c.sheet_block(BUS, 150, 90, 30, 30, 100)] + c.tap(110, 100, "SCL", "R1")
            + _driver(root_driver, "#PWR01", f"/{c.ROOT_UUID}"))
    child = ([c.bus(100, 100, 150, 100), c.label("hierarchical_label", BUS, 100, 100)]
             + c.tap(110, 100, "SCL", "R2", c.CHILD_PATH)
             + _driver(child_driver, "#PWR02", c.CHILD_PATH))
    with mock.patch.object(c, "R_LIB", c.R_LIB[:-1] + POWER_LIB):
        files = {"t.kicad_sch": c.doc(root), "child.kicad_sch": c.doc(child, c.CHILD_FILE_UUID, False)}
    result = c.analyze(files)
    out = {}
    for name, net in result["nets"].items():
        refs = sorted(p["component"] for p in net["pins"]
                      if p["pin_number"] == "1" and p["component"] in ("R1", "R2"))
        if refs:
            out[name] = refs
    return out


def _tip_on_two_wires(first, second, member_on_first, joined):
    """One bus-entry tip on two wires, GA to R1 and GB to R2. Each wire ends at the tip or passes
    through it. R3 taps SCL elsewhere on the bus."""
    path, x, y = f"/{c.ROOT_UUID}", 112.54, 102.54
    top, left = (y if first == "end" else y - 1.27), (x if second == "end" else x - 5.08)
    items = [c.bus(100, 100, 160, 100), c.label("label", BUS, 102, 100),
             f'(bus_entry (at 110 100) (size 2.54 2.54) (stroke (width 0) (type default)) (uuid "{c._uuid()}"))',
             c.wire(x, top, x, y + 10), c.label("global_label", "GA", x, y + 7), c.resistor("R1", x, y + 13.81, path),
             c.wire(left, y, x + 10, y), c.wire(x + 10, y, x + 10, y + 10),
             c.label("global_label", "GB", x + 6, y), c.resistor("R2", x + 10, y + 13.81, path),
             c.label("label", "SCL", *((x, y + 4) if member_on_first else (x + 3, y)))]
    items += c.tap(140, 100, "SCL", "R3") + ([c.junction(x, y)] if joined else [])
    return c.pin1_groups(c.analyze({"t.kicad_sch": c.doc(items)}))


class GlobalNetsOnOneBusMember(unittest.TestCase):
    def test_different_global_drivers_stay_apart(self):
        for a, b in ((("global", "GA"), ("global", "GB")), (("power", "VX"), ("global", "GB")),
                     (("global", "GA"), ("power", "VX")), (("power", "VX"), ("power", "VY"))):
            with self.subTest(root=a, child=b):
                self.assertEqual(_groups(a, b), {a[1]: ["R1"], b[1]: ["R2"]})

    def test_one_or_the_same_global_driver_still_joins(self):
        for a, b, name in ((("global", "GA"), ("global", "GA"), "GA"), (None, ("global", "GB"), "GB"),
                           (("global", "GA"), None, "GA"), (None, None, "SCL")):
            with self.subTest(root=a, child=b):
                self.assertEqual(_groups(a, b), {name: ["R1", "R2"]})

    def test_a_bus_entry_tip_does_not_join_two_global_wires(self):
        for first, second in (("end", "mid"), ("mid", "end"), ("mid", "mid")):
            for on_first, groups in ((True, {("R1", "R3"), ("R2",)}), (False, {("R1",), ("R2", "R3")})):
                with self.subTest(first=first, second=second, member_on_first=on_first):
                    self.assertEqual(_tip_on_two_wires(first, second, on_first, False),
                                     {frozenset(g) for g in groups})

    def test_wires_that_meet_at_the_tip_are_joined(self):
        for first, second, joined in (("end", "end", False), ("end", "mid", True), ("mid", "end", True),
                                      ("mid", "mid", True)):
            for on_first in (True, False):
                with self.subTest(first=first, second=second, member_on_first=on_first):
                    self.assertEqual(_tip_on_two_wires(first, second, on_first, joined),
                                     {frozenset(("R1", "R2", "R3"))})


if __name__ == "__main__":
    unittest.main()
