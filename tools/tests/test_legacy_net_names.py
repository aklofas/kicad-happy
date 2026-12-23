"""Which label names a net of a KiCad 5 schematic (oracle: KiCad 5.1.10 source,
eeschema/netlist_object_list.cpp, evalLabelsPriority and findBestNetNameForEachNet, the same
from 4.0.3 on): a global label, then a power symbol, each by the lower text; among the labels
of a sheet the shallowest sheet first, there a hierarchical label before a local one, then the
lower text, then the lower sheet path.  The text is compared as written, case-sensitive.  A
sheet pin is no candidate; it names a net only when nothing else does."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from schematic.connectivity import build_net_map  # noqa: E402
from schematic.legacy_reader import walk_legacy_sheets  # noqa: E402
from tools.tests.test_legacy_hierarchy import (  # noqa: E402
    CHILD_R2, HEAD, analyze, comp, hlabel, label, net_of, sheet, wire)
from tools.tests.test_same_sheet_power_names import R_LIB, Sheet, run  # noqa: E402

# R1 pin 1 at (1000, 2000) on a wire that runs to (3000, 2000)
R1_WIRE = comp("R1", 1000, 2200, "5B000001") + wire(1000, 2000, 3000, 2000)
CHILD_PIN = sheet("5A000001", "child", "child.sch", [("IN", 3000, 2000)])


def glabel(x, y, name):
    return f"Text GLabel {x} {y} 0    50   Input ~ 0\n{name}\n"


def power(x, y, value, ts):
    return (f"$Comp\nL power:{value} #PWR{ts[-2:]}\nU 1 1 {ts}\nP {x} {y}\n"
            f'F 0 "#PWR{ts[-2:]}" H {x} {y} 50  0001 C CNN\nF 1 "{value}" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def r1_wire(*xs):
    """R1 pin 1 on a wire from x = 1000 to 3000 that is cut at each of *xs*: a power symbol
    joins a wire only at an end."""
    cuts = [1000, *xs, 3000]
    return comp("R1", 1000, 2200, "5B000001") + "".join(
        wire(a, 2000, b, 2000) for a, b in zip(cuts, cuts[1:]))


def child(ref, ts, labels):
    """A sheet whose one part's pin 1 is on a wire carrying *labels*."""
    return comp(ref, 1000, 1000, ts) + wire(1000, 800, 1000, 500) + labels


class SheetLabelOrderTest(unittest.TestCase):
    def test_hierarchical_label_names_before_a_local_one_on_the_same_sheet(self):
        r = analyze({"t.sch": R1_WIRE + label(1500, 2000, "AAA") + hlabel(2000, 2000, "PORT")})
        self.assertEqual(net_of(r, "R1", "1"), "PORT")

    def test_child_hierarchical_label_names_before_the_child_local_label(self):
        r = analyze({"t.sch": R1_WIRE + CHILD_PIN,
                     "child.sch": child("R2", "5C000001",
                                        label(1000, 650, "AAA") + hlabel(1000, 500, "IN"))})
        self.assertEqual(net_of(r, "R1", "1"), "/5A000001/IN")
        self.assertEqual(net_of(r, "R2", "1"), "/5A000001/IN")

    def test_shallower_local_label_names_before_a_deeper_hierarchical_label(self):
        # the depth is compared before the kind (KiCad 4.0.2 and older compared the kind first)
        r = analyze({"t.sch": R1_WIRE + label(1500, 2000, "ZZZ") + CHILD_PIN, "child.sch": CHILD_R2})
        self.assertEqual(net_of(r, "R2", "1"), "ZZZ")
        self.assertEqual(net_of(r, "R1", "1"), "ZZZ")

    def test_shallower_hierarchical_label_names_before_a_deeper_local_label(self):
        r = analyze({"t.sch": R1_WIRE + hlabel(2000, 2000, "PORT") + CHILD_PIN,
                     "child.sch": child("R2", "5C000001",
                                        label(1000, 650, "AAA") + hlabel(1000, 500, "IN"))})
        self.assertEqual(net_of(r, "R2", "1"), "PORT")

    def test_lower_text_names_among_labels_of_one_kind_and_depth(self):
        r = analyze({"t.sch": R1_WIRE + label(1500, 2000, "SCL1") + label(2000, 2000, "SCL")})
        self.assertEqual(net_of(r, "R1", "1"), "SCL")

    def test_text_is_compared_case_sensitive(self):
        r = analyze({"t.sch": R1_WIRE + label(1500, 2000, "aa") + label(2000, 2000, "Zb")})
        self.assertEqual(net_of(r, "R1", "1"), "Zb")

    def test_text_is_compared_as_written(self):
        # "A/B" is before "AB"; the escaped name A{slash}B, which is the net's key, is after it
        r = analyze({"t.sch": R1_WIRE + label(1500, 2000, "AB") + label(2000, 2000, "A/B")})
        self.assertEqual(net_of(r, "R1", "1"), "A{slash}B")

    def test_lower_sheet_path_names_among_equal_labels(self):
        # sheet "beta" is placed first, "alpha" second; both carry the hierarchical label X
        root = (R1_WIRE + sheet("B0000001", "beta", "b.sch", [("X", 3000, 2000)])
                + sheet("A0000001", "alpha", "a.sch", [("X", 2000, 2000)]))
        r = analyze({"t.sch": root, "b.sch": child("R2", "5C000001", hlabel(1000, 500, "X")),
                     "a.sch": child("R3", "5C000002", hlabel(1000, 500, "X"))})
        self.assertEqual(net_of(r, "R2", "1"), net_of(r, "R3", "1"))
        self.assertEqual(net_of(r, "R1", "1"), "/A0000001/X")

    def test_lower_text_names_before_the_lower_sheet_path(self):
        root = (R1_WIRE + sheet("A0000001", "alpha", "a.sch", [("ZZZ", 3000, 2000)])
                + sheet("B0000001", "beta", "b.sch", [("AAA", 2000, 2000)]))
        r = analyze({"t.sch": root, "a.sch": child("R2", "5C000001", hlabel(1000, 500, "ZZZ")),
                     "b.sch": child("R3", "5C000002", hlabel(1000, 500, "AAA"))})
        self.assertEqual(net_of(r, "R1", "1"), "/B0000001/AAA")

    def test_slash_in_a_sheet_name_does_not_deepen_the_sheet(self):
        # both sheets are one level down, so the lower text names the net
        root = (R1_WIRE + sheet("B0000001", "z", "z.sch", [("BBB", 3000, 2000)])
                + sheet("A0000001", "a/b", "ab.sch", [("AAA", 2000, 2000)]))
        r = analyze({"t.sch": root, "z.sch": child("R2", "5C000001", hlabel(1000, 500, "BBB")),
                     "ab.sch": child("R3", "5C000002", hlabel(1000, 500, "AAA"))})
        self.assertEqual(net_of(r, "R1", "1"), "/A0000001/AAA")

    def test_hierarchical_label_of_the_sheet_beside_names_before_a_local_label(self):
        # oracle: the KiCad 5 .net of a project names this net "/RS232 Isolator/RX"; sheet "UC"
        # has the hierarchical label UART_RX and the local label ICSP_SCK on it
        root = (R1_WIRE + sheet("5BA1079B", "UC", "uc.sch", [("UART_RX", 3000, 2000)])
                + sheet("5BA10795", "RS232 Isolator", "iso.sch", [("RX", 2000, 2000)]))
        uc = child("R2", "5C000001", label(1000, 650, "ICSP_SCK") + hlabel(1000, 500, "UART_RX"))
        r = analyze({"t.sch": root, "uc.sch": uc,
                     "iso.sch": child("R3", "5C000002", hlabel(1000, 500, "RX"))})
        self.assertEqual(net_of(r, "R2", "1"), net_of(r, "R3", "1"))
        self.assertEqual(net_of(r, "R2", "1"), "/5BA10795/RX")


class GlobalNameTest(unittest.TestCase):
    def test_global_label_names_before_a_power_symbol_and_any_sheet_label(self):
        r = analyze({"t.sch": r1_wire(2000) + hlabel(1500, 2000, "AAA")
                     + power(2000, 2000, "VCC", "5D000001") + glabel(2500, 2000, "ZZZ")})
        self.assertEqual(net_of(r, "R1", "1"), "ZZZ")

    def test_power_symbol_names_before_a_sheet_label(self):
        r = analyze({"t.sch": r1_wire(2000) + hlabel(1500, 2000, "AAA") + label(2500, 2000, "BBB")
                     + power(2000, 2000, "VCC", "5D000001")})
        self.assertEqual(net_of(r, "R1", "1"), "VCC")

    def test_global_label_in_a_child_names_before_a_root_label(self):
        r = analyze({"t.sch": R1_WIRE + hlabel(1500, 2000, "AAA") + CHILD_PIN,
                     "child.sch": child("R2", "5C000001",
                                        glabel(1000, 650, "ZZZ") + hlabel(1000, 500, "IN"))})
        self.assertEqual(net_of(r, "R1", "1"), "ZZZ")

    def test_lower_text_as_written_names_among_global_labels(self):
        r = analyze({"t.sch": R1_WIRE + glabel(1500, 2000, "AB") + glabel(2000, 2000, "A/B")})
        self.assertEqual(net_of(r, "R1", "1"), "A{slash}B")

    def test_lower_text_names_among_power_symbols(self):
        r = analyze({"t.sch": r1_wire(1500, 2000) + power(1500, 2000, "VCC", "5D000001")
                     + power(2000, 2000, "+5V", "5D000002")})
        self.assertEqual(net_of(r, "R1", "1"), "+5V")


class SheetPinTest(unittest.TestCase):
    def test_sheet_pin_names_a_net_that_nothing_else_names(self):
        # the child has no hierarchical label OUT
        root = R1_WIRE + sheet("5A000001", "child", "child.sch", [("OUT", 3000, 2000)])
        r = analyze({"t.sch": root, "child.sch": CHILD_R2})
        self.assertEqual(net_of(r, "R1", "1"), "/5A000001/OUT")

    def test_sheet_pin_names_only_as_a_last_resort(self):
        # Sheet a's pin AAA has no label behind it.  It sits on the root and is before IN in
        # text, and still the label IN one level down names the net.
        root = (R1_WIRE + sheet("A0000001", "a", "a.sch", [("AAA", 2000, 2000)])
                + sheet("5A000001", "child", "child.sch", [("IN", 3000, 2000)]))
        r = analyze({"t.sch": root, "a.sch": child("R3", "5C000002", ""), "child.sch": CHILD_R2})
        self.assertEqual(net_of(r, "R1", "1"), "/5A000001/IN")
        self.assertEqual(net_of(r, "R2", "1"), "/5A000001/IN")


class SheetPathTest(unittest.TestCase):
    def test_walk_reports_each_instance_human_path(self):
        files = {"t.sch": sheet("5A000001", "Power", "p.sch") + sheet("5A000002", "a/b", "ab.sch"),
                 "p.sch": sheet("5A000003", "Inner", "ab.sch"), "ab.sch": ""}
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in files.items():
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(HEAD + body + "$EndSCHEMATC\n")
            walked = [(os.path.basename(path), human) for path, _inst, _parsed, human
                      in walk_legacy_sheets(os.path.join(tmp, "t.sch"), [], "test")]
        self.assertEqual(walked, [("t.sch", "/"), ("p.sch", "/Power/"),
                                  ("ab.sch", "/a{slash}b/"), ("ab.sch", "/Power/Inner/")])


class KeywordTest(unittest.TestCase):
    """The KiCad 5 order is used only where the caller asks for it."""
    WIRES = [{"x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 0.0}]
    LABELS = [{"name": "AAA", "type": "label", "x": 2.0, "y": 0.0},
              {"name": "PORT", "type": "hierarchical_label", "x": 5.0, "y": 0.0}]

    def test_kicad5_order_is_off_by_default(self):
        self.assertEqual(list(build_net_map([], self.WIRES, self.LABELS, [], [])), ["AAA"])

    def test_kicad5_order_on_request(self):
        nets = build_net_map([], self.WIRES, self.LABELS, [], [], kicad5_names=True)
        self.assertEqual(list(nets), ["PORT"])

    def test_kicad6_file_keeps_its_order(self):
        # in a .kicad_sch a local label names a net before a hierarchical one
        s = Sheet(20250114)
        s.r("R1", 50, 50); s.wire(50, 50, 50, 30)
        s.label("label", "AAA", 50, 45); s.label("hierarchical_label", "PORT", 50, 40)
        r = run({"t.kicad_sch": s.text([R_LIB])})
        nets = [name for name, net in r["nets"].items()
                if any(p["component"] == "R1" and p["pin_number"] == "1" for p in net["pins"])]
        self.assertEqual(nets, ["AAA"])


if __name__ == "__main__":
    unittest.main()
