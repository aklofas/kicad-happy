"""Legacy (KiCad 5) pins land where KiCad puts them: absolute pin = P + (a*px + b*py, c*px + d*py)
with the raw `.lib` pin offset and the raw `$Comp` matrix, and only built-in fallback pins snap
to a nearby wire end that nothing else holds."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_legacy_schematic  # noqa: E402

MIL = 0.0254

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB_HEAD = "EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"


def comp(lib_id, ref, x, y, matrix, unit=1, ts="5F000001", value="V"):
    return (f"$Comp\nL {lib_id} {ref}\nU {unit} 1 {ts}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "{value}" H {x} {y} 50  0000 C CNN\n'
            f"\t{unit}    {x} {y}\n\t{matrix}\n$EndComp\n")


def wire(x1, y1, x2, y2):
    return f"Wire Wire Line\n\t{x1} {y1} {x2} {y2}\n"


def label(x, y, name):
    return f"Text Label {x} {y} 0    50   ~ 0\n{name}\n"


def analyze(body, cache_lib=None):
    with tempfile.TemporaryDirectory() as tmp:
        sch = os.path.join(tmp, "t.sch")
        with open(sch, "w", encoding="utf-8") as f:
            f.write(HEAD + body + "$EndSCHEMATC\n")
        if cache_lib is not None:
            with open(os.path.join(tmp, "t-cache.lib"), "w", encoding="utf-8") as f:
                f.write(LIB_HEAD + cache_lib + "#\n#End Library\n")
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(sch)


def pin_xy(result, ref, number):
    for c in result["components"]:
        if c["reference"] == ref:
            for p in c["pins"]:
                if p["number"] == number:
                    return (round(p["x"], 4), round(p["y"], 4))
    raise AssertionError(f"{ref}.{number} not found")


def net_of(result, ref, number):
    for name, net in result["nets"].items():
        for p in net.get("pins") or []:
            if p["component"] == ref and p["pin_number"] == number:
                return name
    return None


def mm(x_mil, y_mil):
    return (round(x_mil * MIL, 4), round(y_mil * MIL, 4))


TWO_PIN_LIB = ("DEF T U 0 40 Y Y 1 F N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
               "X TOP 1 0 200 100 D 50 50 1 1 P\nX BOT 2 0 -200 100 U 50 50 1 1 P\n"
               "X VCC 3 100 0 100 L 50 50 1 1 W N\nENDDRAW\nENDDEF\n")


class MatrixTest(unittest.TestCase):
    def test_two_pin_symbol_nets(self):
        body = (comp("t:T", "U1", 1000, 1000, "1    0    0    -1", ts="5F000001")
                + comp("t:T", "U2", 3000, 1000, "-1   0    0    1", ts="5F000002")
                + wire(1000, 800, 1000, 500) + wire(1000, 1200, 1000, 1500)
                + label(1000, 500, "NTOP1") + label(1000, 1500, "NBOT1")
                + wire(3000, 800, 3000, 500) + wire(3000, 1200, 3000, 1500)
                + label(3000, 500, "N2UP") + label(3000, 1500, "N2DOWN"))
        r = analyze(body, TWO_PIN_LIB)
        self.assertEqual(net_of(r, "U1", "1"), "NTOP1")
        self.assertEqual(net_of(r, "U1", "2"), "NBOT1")
        self.assertEqual(net_of(r, "U2", "1"), "N2DOWN")
        self.assertEqual(net_of(r, "U2", "2"), "N2UP")

    def test_off_axis_pin_for_each_matrix(self):
        lib = ("DEF P U 0 40 Y Y 1 F N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
               "X A 1 100 200 100 D 50 50 1 1 P\nENDDRAW\nENDDEF\n")
        expected = {
            "1 0 0 -1": (1100, 800),
            "-1 0 0 -1": (900, 800),
            "-1 0 0 1": (900, 1200),
            "0 1 1 0": (1200, 1100),
        }
        for matrix, (ex, ey) in expected.items():
            with self.subTest(matrix=matrix):
                r = analyze(comp("p:P", "U1", 1000, 1000, matrix), lib)
                self.assertEqual(pin_xy(r, "U1", "1"), mm(ex, ey))

    def test_angle_and_mirror_fields(self):
        expected = {
            "1 0 0 -1": (0, False, False),
            "-1 0 0 1": (180, False, False),
            "-1 0 0 -1": (0, False, True),
            "1 0 0 1": (0, True, False),
        }
        for matrix, want in expected.items():
            with self.subTest(matrix=matrix):
                r = analyze(comp("t:T", "U1", 1000, 1000, matrix), TWO_PIN_LIB)
                c = r["components"][0]
                self.assertEqual((c["angle"], c["mirror_x"], c["mirror_y"]), want)

    def test_unit_two_with_negative_matrix(self):
        lib = ("DEF M U 0 40 Y Y 2 L N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
               "X A 1 -200 100 100 R 50 50 1 1 I\nX B 2 -200 -100 100 R 50 50 1 1 O\n"
               "X C 3 300 150 100 L 50 50 2 1 I\nX D 4 300 -50 100 L 50 50 2 1 O\n"
               "ENDDRAW\nENDDEF\n")
        r = analyze(comp("m:M", "U3", 4000, 2000, "-1   0    0    1", unit=2), lib)
        c = r["components"][0]
        self.assertEqual(sorted(p["number"] for p in c["pins"]), ["3", "4"])
        self.assertEqual(pin_xy(r, "U3", "3"), mm(3700, 2150))
        self.assertEqual(pin_xy(r, "U3", "4"), mm(3700, 1950))


R_LIB = ("DEF Device_R R 0 0 N Y 1 F N\nF0 \"R\" 80 0 50 V V C CNN\nDRAW\n"
         "X ~ 1 0 150 50 D 50 50 1 1 P\nX ~ 2 0 -150 50 U 50 50 1 1 P\nENDDRAW\nENDDEF\n")
J_LIB = ("DEF J J 0 40 Y Y 1 F N\nF0 \"J\" 0 0 50 H V C CNN\nDRAW\n"
         "X P 1 0 0 0 R 50 50 1 1 P\nENDDRAW\nENDDEF\n")


class SnapTest(unittest.TestCase):
    def test_parsed_lib_pin_stays_on_its_no_connect(self):
        # R1 pin 1 at (2000,1850), pin 2 at (2000,2150) on a NoConn; a wire end 200 mil further out
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1")
                + wire(2000, 1850, 2000, 1500) + label(2000, 1500, "TOP")
                + "NoConn ~ 2000 2150\n"
                + wire(2000, 2350, 2000, 2600) + label(2000, 2600, "FAR"))
        r = analyze(body, R_LIB)
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertNotEqual(net_of(r, "R1", "2"), "FAR")
        self.assertEqual(net_of(r, "R1", "1"), "TOP")

    def test_builtin_pin_snaps_to_a_free_wire_end(self):
        # built-in R: pin 1 at (2000,1850), 20 mil (0.508 mm) short of the wire end at (2000,1830)
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1")
                + wire(2000, 1830, 2000, 1500) + label(2000, 1500, "TOP")
                + wire(2000, 2150, 2000, 2400) + label(2000, 2400, "BOT"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1830))
        self.assertEqual(net_of(r, "R1", "1"), "TOP")
        self.assertEqual(net_of(r, "R1", "2"), "BOT")

    def test_builtin_pin_does_not_take_a_parsed_lib_pins_wire_end(self):
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + comp("j:J", "J1", 2000, 1830, "1    0    0    -1", ts="5F000002")
                + wire(2000, 1830, 2000, 1500) + label(2000, 1500, "TOP")
                + wire(2000, 2150, 2000, 2400) + label(2000, 2400, "BOT"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertNotEqual(net_of(r, "R1", "1"), "TOP")
        self.assertEqual(net_of(r, "J1", "1"), "TOP")
        self.assertEqual(net_of(r, "R1", "2"), "BOT")

    def test_builtin_pin_does_not_take_another_builtin_pins_wire_end(self):
        # R1 pin 1 sits on the wire end (2000,1850); R2 (matrix 0 1 1 0) has pin 2 at
        # (2020,1850), 20 mil away, and must not snap onto R1's end
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + comp("Device:R", "R2", 2170, 1850, "0    1    1    0", ts="5F000002")
                + wire(2000, 1850, 2000, 1500) + label(2000, 1500, "TOP")
                + wire(2000, 2150, 2000, 2400) + label(2000, 2400, "BOT"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertEqual(net_of(r, "R1", "1"), "TOP")
        self.assertEqual(pin_xy(r, "R2", "2"), mm(2020, 1850))
        self.assertNotEqual(net_of(r, "R2", "2"), "TOP")

    def test_two_builtin_pins_want_one_free_end_the_nearer_takes_it(self):
        # end E (2000,1830): R1 pin 1 is 20 mil from it, R2 pin 2 (R2 listed first) 40 mil;
        # R2 pin 2 does not fall back to the held end at (1700,1830)
        body = (comp("Device:R", "R2", 2000, 1640, "1    0    0    -1", ts="5F000002")
                + comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + wire(2000, 1830, 1700, 1830) + label(1700, 1830, "TOP"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1830))
        self.assertEqual(net_of(r, "R1", "1"), "TOP")
        self.assertEqual(pin_xy(r, "R2", "2"), mm(2000, 1790))
        self.assertNotEqual(net_of(r, "R2", "2"), "TOP")

    def test_the_losing_pin_does_not_fall_back_to_a_farther_free_end(self):
        # as above, but the wire's far end (1700,1830) is free: R2 pin 2 still stays put
        body = (comp("Device:R", "R2", 2000, 1640, "1    0    0    -1", ts="5F000002")
                + comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + wire(2000, 1830, 1700, 1830))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1830))
        self.assertEqual(pin_xy(r, "R2", "2"), mm(2000, 1790))
        self.assertNotEqual(net_of(r, "R2", "2"), net_of(r, "R1", "1"))

    def _held_end(self, holder):
        # built-in R1 pin 1 at (2000,1850), 20 mil short of the end (2000,1830) held by `holder`;
        # the wire's far end (2000,1500) is beyond the 12 mm snap radius
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + wire(2000, 1830, 2000, 1500) + holder)
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))

    def test_a_label_holds_an_end(self):
        self._held_end(label(2000, 1830, "TOP"))

    def test_a_power_symbol_holds_an_end(self):
        self._held_end(comp("power:+5V", "#PWR01", 2000, 1830, "1    0    0    -1", ts="5F000003"))

    def test_a_no_connect_holds_an_end(self):
        self._held_end("NoConn ~ 2000 1830\n")

    def test_builtin_components_are_counted(self):
        body = (comp("Device:R", "R1", 2000, 2000, "1    0    0    -1", ts="5F000001")
                + comp("j:J", "J1", 4000, 1830, "1    0    0    -1", ts="5F000002"))
        r = analyze(body, J_LIB)
        cov = r["legacy_analysis_quality"]["pin_source_coverage"]
        self.assertEqual(cov["builtin_fallback"], 1)
        self.assertEqual(cov["parsed_lib"], 1)


UPRIGHT = "1    0    0    -1"   # built-in R: pin 1 150 mil above the centre, pin 2 150 mil below


def snapped_parts(result):
    return result["legacy_analysis_quality"]["pin_source_coverage"]["snapped_to_wire"]


class BuiltinPinStays(unittest.TestCase):
    """Format-derived: KiCad joins a pin to a power symbol pin, another pin, a label or a
    junction on a wire at the pin's own point, with no wire end there."""

    def _r1(self, at_pin_2):
        # built-in R1: pin 1 on a wire end, pin 2 at (2000,2150) on `at_pin_2` with no wire
        # end under it; a free wire end 250 mil further down
        body = (comp("Device:R", "R1", 2000, 2000, UPRIGHT, ts="5F000001")
                + wire(2000, 1850, 2000, 1500) + label(2000, 1500, "TOP")
                + wire(2000, 2400, 2000, 2700) + label(2000, 2700, "FAR")
                + at_pin_2)
        return analyze(body, J_LIB)

    def test_pin_on_power_symbol_stays(self):
        r = self._r1(comp("power:GND", "#PWR01", 2000, 2150, UPRIGHT, ts="5F000002",
                          value="GND"))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(net_of(r, "R1", "2"), "GND")
        self.assertEqual(net_of(r, "R1", "1"), "TOP")

    def test_pin_on_label_stays(self):
        r = self._r1(label(2000, 2150, "SIG"))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(net_of(r, "R1", "2"), "SIG")

    def test_pin_on_junction_stays(self):
        # the junction lies on a wire that passes the pin
        r = self._r1(wire(1700, 2150, 2300, 2150) + label(1700, 2150, "RAIL")
                     + "Connection ~ 2000 2150\n")
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(net_of(r, "R1", "2"), "RAIL")

    def test_pin_on_library_pin_stays(self):
        r = self._r1(comp("j:J", "J1", 2000, 2150, UPRIGHT, ts="5F000002"))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(net_of(r, "R1", "2"), net_of(r, "J1", "1"))
        self.assertNotEqual(net_of(r, "R1", "2"), "FAR")

    def test_pin_on_no_connect_stays(self):
        r = self._r1("NoConn ~ 2000 2150\n")
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertNotEqual(net_of(r, "R1", "2"), "FAR")

    def test_pin_on_junction_off_every_wire_stays(self):
        """Board pad nets: such a junction marks the pin of a part whose library is
        missing, and the wire end nearby belongs to another net."""
        r = self._r1("Connection ~ 2000 2150\n")
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertNotEqual(net_of(r, "R1", "2"), "FAR")

    def test_pin_on_a_wire_that_passes_without_a_junction_moves(self):
        r = self._r1(wire(1700, 2150, 2300, 2150) + label(1700, 2150, "RAIL")
                     + label(2300, 2150, "RAIL"))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2400))
        self.assertEqual(net_of(r, "R1", "2"), "FAR")

    def test_pin_on_another_builtin_pin_moves(self):
        # R2 lies on its side with pin 2 on R1's pin 2 and no wire end there: the two pins
        # are not taken as joined, and R1's pin (first in the file) takes the free end
        # 50 mil below
        body = (comp("Device:R", "R1", 2000, 2000, UPRIGHT, ts="5F000001")
                + comp("Device:R", "R2", 2150, 2150, "0    1    1    0", ts="5F000002")
                + wire(2000, 1850, 2000, 1500) + label(2000, 1500, "TOP")
                + wire(2300, 2150, 2600, 2150) + label(2600, 2150, "RIGHT")
                + wire(2000, 2200, 2000, 2600) + label(2000, 2600, "DOWN"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R2", "2"), mm(2000, 2150))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2200))
        self.assertEqual(net_of(r, "R1", "2"), "DOWN")
        self.assertNotEqual(net_of(r, "R2", "2"), "DOWN")


def across(x=2000, y=2000, half=150, left="LEFT", right="RIGHT"):
    """Two wires that end `half` mil left and right of (x, y), each labelled at its far end."""
    return (wire(x - half - 300, y, x - half, y) + label(x - half - 300, y, left)
            + wire(x + half, y, x + half + 300, y) + label(x + half + 300, y, right))


def upright(x=2000, y=2000, half=150, top="TOP", bottom="BOTTOM"):
    """Two wires that end `half` mil above and below (x, y), each labelled at its far end."""
    return (wire(x, y - half - 300, x, y - half) + label(x, y - half - 300, top)
            + wire(x, y + half, x, y + half + 300) + label(x, y + half + 300, bottom))


class TwoPinFit(unittest.TestCase):
    def test_horizontal_resistor_fits_across(self):
        """Which end pin 1 takes: board pad nets of the corpus."""
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across(), J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(1850, 2000))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2150, 2000))
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("LEFT", "RIGHT"))
        self.assertEqual(snapped_parts(r), 1)

    def test_pin_one_end_for_each_turn_of_the_symbol(self):
        """Board pad nets of the corpus: pin 1 drawn on top is on the left, on the left it
        is at the bottom, at the bottom it is on the right, on the right it is on top."""
        cases = {
            UPRIGHT: (across(), "LEFT", "RIGHT"),               # pin 1 on top
            "0    -1   -1   0": (upright(), "BOTTOM", "TOP"),   # pin 1 on the left
            "-1   0    0    1": (across(), "RIGHT", "LEFT"),    # pin 1 at the bottom
            "0    1    1    0": (upright(), "TOP", "BOTTOM"),   # pin 1 on the right
        }
        for matrix, (wires, one, two) in cases.items():
            with self.subTest(matrix=matrix):
                r = analyze(comp("Device:R", "R1", 2000, 2000, matrix) + wires, J_LIB)
                self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), (one, two))

    def test_every_unpolarized_name_and_half_span_fits(self):
        for name in ("R", "C", "L", "INDUCTOR", "R_Small", "C_Small", "L_Small", "CRYSTAL",
                     "Crystal", "SW_PUSH", "SW_Push"):
            for half in (100, 150, 200, 250, 300):
                with self.subTest(name=name, half=half):
                    # the symbols drawn upright get wires across, the others wires upright
                    lying = name in ("CRYSTAL", "Crystal", "SW_PUSH", "SW_Push")
                    wires = upright(half=half) if lying else across(half=half)
                    r = analyze(comp(f"Device:{name}", "X1", 2000, 2000, UPRIGHT) + wires, J_LIB)
                    self.assertEqual({net_of(r, "X1", "1"), net_of(r, "X1", "2")},
                                     {"TOP", "BOTTOM"} if lying else {"LEFT", "RIGHT"})

    def test_built_in_symbol_drawn_on_its_side_fits_across(self):
        # INDUCTOR_SMALL is the one unpolarized built-in drawn on its side
        r = analyze(comp("Device:INDUCTOR_SMALL", "L1", 2000, 2000, UPRIGHT) + upright(), J_LIB)
        self.assertEqual({net_of(r, "L1", "1"), net_of(r, "L1", "2")}, {"TOP", "BOTTOM"})

    def test_fit_along_its_own_axis_keeps_pin_one_on_its_side(self):
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + upright(half=250), J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1750))
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("TOP", "BOTTOM"))

    def test_two_fits_no_fit(self):
        # ends across at 150 mil and upright at 200 mil: no fit, each pin goes to the
        # nearest free end on its side as before
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across()
                    + upright(half=200), J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1800))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2200))
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("TOP", "BOTTOM"))

    def test_two_half_spans_on_one_axis_no_fit(self):
        # each wire is drawn in two pieces, so it has ends 150 and 200 mil from the centre
        body = (comp("Device:R", "R1", 2000, 2000, UPRIGHT)
                + wire(1850, 2000, 1800, 2000) + wire(1800, 2000, 1500, 2000)
                + wire(2150, 2000, 2200, 2000) + wire(2200, 2000, 2500, 2000))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(snapped_parts(r), 0)

    def test_shared_end_no_fit(self):
        # R1 fits (1850, 2150) and R2 fits (2150, 2450): both want (2150, 2000), neither fits,
        # in either file order
        parts = [comp("Device:R", "R1", 2000, 2000, UPRIGHT, ts="5F000001"),
                 comp("Device:R", "R2", 2300, 2000, UPRIGHT, ts="5F000002")]
        wires = (wire(1550, 2000, 1850, 2000) + label(1550, 2000, "LEFT")
                 + wire(2150, 2000, 2150, 2300) + label(2150, 2300, "MID")
                 + wire(2450, 2000, 2750, 2000) + label(2750, 2000, "RIGHT"))
        for order in (parts, parts[::-1]):
            with self.subTest(first=order[0][:30]):
                r = analyze("".join(order) + wires, J_LIB)
                self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
                self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
                self.assertEqual(pin_xy(r, "R2", "1"), mm(2300, 1850))
                self.assertEqual(pin_xy(r, "R2", "2"), mm(2300, 2150))
                self.assertEqual(snapped_parts(r), 0)

    def test_end_held_by_something_else_no_fit(self):
        holders = {
            "label": label(2150, 2000, "HELD"),
            "power symbol": comp("power:GND", "#PWR01", 2150, 2000, UPRIGHT, ts="5F000002"),
            "no-connect": "NoConn ~ 2150 2000\n",
            "library pin": comp("j:J", "J1", 2150, 2000, UPRIGHT, ts="5F000002"),
            # R2's pin 1 sits on the end
            "built-in pin": comp("Device:R", "R2", 2150, 2150, UPRIGHT, ts="5F000002"),
        }
        for what, holder in holders.items():
            with self.subTest(holder=what):
                r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across() + holder,
                            J_LIB)
                self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
                self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))

    def test_one_pin_connected_no_fit(self):
        # pin 2 sits on a label, so only pin 1 is looked at, and no free end is on its side
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across()
                    + label(2000, 2150, "SIG"), J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertEqual(net_of(r, "R1", "2"), "SIG")
        self.assertEqual(snapped_parts(r), 0)

    def test_polarized_part_not_fitted(self):
        # the built-in D and LED lie on their side (wires upright), CP stands (wires across)
        for name, wires in (("D", upright()), ("LED", upright(half=200)), ("CP", across()),
                            ("D_Schottky", upright()), ("C_Polarized", across())):
            with self.subTest(name=name):
                bare = analyze(comp(f"Device:{name}", "X1", 2000, 2000, UPRIGHT), J_LIB)
                r = analyze(comp(f"Device:{name}", "X1", 2000, 2000, UPRIGHT) + wires, J_LIB)
                for number in ("1", "2"):
                    self.assertEqual(pin_xy(r, "X1", number), pin_xy(bare, "X1", number))
                self.assertEqual(snapped_parts(r), 0)

    def test_pin_on_wire_end_unchanged(self):
        # both pins on their wire ends: the free ends across the part are not its
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + upright() + across(), J_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("TOP", "BOTTOM"))
        self.assertEqual(snapped_parts(r), 0)

    def test_parsed_library_part_is_not_fitted(self):
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across(), R_LIB)
        self.assertEqual(pin_xy(r, "R1", "1"), mm(2000, 1850))
        self.assertEqual(pin_xy(r, "R1", "2"), mm(2000, 2150))
        self.assertEqual(snapped_parts(r), 0)

    def test_fitted_end_is_not_left_for_a_single_pin(self):
        # the built-in diode's pin 1 is 50 mil from R1's right end and would take it alone
        body = (comp("Device:R", "R1", 2000, 2000, UPRIGHT, ts="5F000001") + across()
                + comp("Device:D", "D1", 2350, 2000, UPRIGHT, ts="5F000002"))
        r = analyze(body, J_LIB)
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("LEFT", "RIGHT"))
        self.assertEqual(pin_xy(r, "D1", "1"), mm(2200, 2000))
        self.assertNotEqual(net_of(r, "D1", "1"), "RIGHT")

    def _bare(self):
        return analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT), J_LIB)

    def test_both_ends_on_one_wire_no_fit(self):
        """One wire lies under the part, from 150 mil left of its centre to 150 mil right:

                    |1
            o======[R1]======o      a fit across would put both pins on this one wire
                    |2
        """
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + wire(1850, 2000, 2150, 2000), J_LIB)
        for number in ("1", "2"):
            self.assertEqual(pin_xy(r, "R1", number), pin_xy(self._bare(), "R1", number))
        self.assertEqual(snapped_parts(r), 0)

    def test_both_ends_on_one_wire_run_no_fit(self):
        """The two ends beside the part are joined by three wires round it:

            o--[R1]--o
            |        |      600 mil down, out of a single pin's reach
            +--------+
        """
        body = (comp("Device:R", "R1", 2000, 2000, UPRIGHT) + wire(1850, 2000, 1850, 2600)
                + wire(1850, 2600, 2150, 2600) + wire(2150, 2600, 2150, 2000))
        r = analyze(body, J_LIB)
        for number in ("1", "2"):
            self.assertEqual(pin_xy(r, "R1", number), pin_xy(self._bare(), "R1", number))
        self.assertEqual(snapped_parts(r), 0)

    def test_ends_joined_by_junctions_on_a_wire_no_fit(self):
        """Each end runs down to the middle of one long wire:

              o--[R1]--o
              |        |
          ----*--------*----     with the two junctions it is one run; without them the
                                 stubs only touch the long wire and the part is fitted
        """
        stubs = (comp("Device:R", "R1", 2000, 2000, UPRIGHT) + wire(1850, 2000, 1850, 2500)
                 + wire(2150, 2000, 2150, 2500) + wire(1400, 2500, 2600, 2500))
        r = analyze(stubs + "Connection ~ 1850 2500\nConnection ~ 2150 2500\n", J_LIB)
        self.assertEqual(snapped_parts(r), 0)
        self.assertEqual(pin_xy(r, "R1", "1"), pin_xy(self._bare(), "R1", "1"))
        r = analyze(stubs, J_LIB)
        self.assertEqual(snapped_parts(r), 1)
        self.assertEqual((pin_xy(r, "R1", "1"), pin_xy(r, "R1", "2")), (mm(1850, 2000), mm(2150, 2000)))
        self.assertNotEqual(net_of(r, "R1", "1"), net_of(r, "R1", "2"))

    def test_a_placement_on_one_wire_run_still_makes_a_second_one_ambiguous(self):
        """Separate wires left and right of the part, and one long run that comes back to it
        from above and from below, 300 mil from its centre:

                +-----------+
                |           |
                o           |
            ---o[R1]o---    |      two placements, so no fit: the part is not fitted across,
                o           |      and each pin goes to its nearest end as before
                |           |
                +-----------+
        """
        loop = (wire(2000, 1700, 2000, 1200) + wire(2000, 1200, 2900, 1200) + wire(2900, 1200, 2900, 2800)
                + wire(2900, 2800, 2000, 2800) + wire(2000, 2800, 2000, 2300))
        r = analyze(comp("Device:R", "R1", 2000, 2000, UPRIGHT) + across() + loop, J_LIB)
        self.assertEqual((pin_xy(r, "R1", "1"), pin_xy(r, "R1", "2")), (mm(2000, 1700), mm(2000, 2300)))


LYING = UPRIGHT   # built-in D: pin 1 150 mil left of the centre, pin 2 150 mil right


class PinBesideAFit(unittest.TestCase):
    """A single pin whose nearest wire end went to a fitted part.  R1 is fitted across between
    (1850,2000) and (2150,2000); D1 is a built-in diode, which is never fitted."""

    R1 = (comp("Device:R", "R1", 2000, 2000, UPRIGHT, ts="5F000001")
          + wire(1550, 2000, 1850, 2000) + label(1550, 2000, "LEFT"))

    def test_farther_end_on_the_same_wire_run_is_taken(self):
        """D1 pin 1 is 50 mil from R1's right end; that end's wire goes on down:

            LEFT ----[R1]----o  1[D1]2
                             |
                             o   <- 200 mil down, the same run: D1 pin 1 goes here
                             |
                           RIGHT
        """
        body = (self.R1 + wire(2150, 2000, 2150, 2200) + wire(2150, 2200, 2150, 2600)
                + label(2150, 2600, "RIGHT") + comp("Device:D", "D1", 2350, 2000, LYING, ts="5F000002"))
        r = analyze(body, J_LIB)
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("LEFT", "RIGHT"))
        self.assertEqual(pin_xy(r, "D1", "1"), mm(2150, 2200))
        self.assertEqual(net_of(r, "D1", "1"), "RIGHT")

    def test_farther_end_on_another_wire_run_is_not_taken(self):
        """D1 pin 1 is nearest to R1's right end; the next free end belongs to another net:

                        o--- OTHER      <- 224 mil from D1 pin 1, its own wire
                          1[D1]2
            LEFT ----[R1]----o---- RIGHT      <- 112 mil from D1 pin 1, taken by R1's fit
        """
        other = wire(2100, 1700, 2100, 1400) + label(2100, 1400, "OTHER")
        d1 = comp("Device:D", "D1", 2350, 1900, LYING, ts="5F000002")
        right = wire(2150, 2000, 2450, 2000) + label(2450, 2000, "RIGHT")
        r = analyze(self.R1 + right + other + d1, J_LIB)
        self.assertEqual((net_of(r, "R1", "1"), net_of(r, "R1", "2")), ("LEFT", "RIGHT"))
        self.assertEqual(pin_xy(r, "D1", "1"), mm(2200, 1900))
        self.assertNotEqual(net_of(r, "D1", "1"), "OTHER")

    def test_without_the_fit_the_pin_takes_its_nearest_end(self):
        """The drawing above without R1: the end 112 mil away is free and D1 pin 1 takes it."""
        other = wire(2100, 1700, 2100, 1400) + label(2100, 1400, "OTHER")
        d1 = comp("Device:D", "D1", 2350, 1900, LYING, ts="5F000002")
        right = wire(2150, 2000, 2450, 2000) + label(2450, 2000, "RIGHT")
        r = analyze(right + other + d1, J_LIB)
        self.assertEqual(pin_xy(r, "D1", "1"), mm(2150, 2000))
        self.assertEqual(net_of(r, "D1", "1"), "RIGHT")

    def test_two_fitted_ends_equally_near_either_wire_run_counts(self):
        """D1 pin 1 is 206 mil from the right end of R1 above it and of R2 below it:

            L1 ----[R1]----o---- A
                             1[D1]2
            L2 ----[R2]----o--o---- B     <- the free end 150 mil along R2's wire is taken
        """
        r1 = self.R1 + wire(2150, 2000, 2450, 2000) + label(2450, 2000, "A")
        r2 = (comp("Device:R", "R2", 2000, 2400, UPRIGHT, ts="5F000003")
              + wire(1550, 2400, 1850, 2400) + label(1550, 2400, "L2")
              + wire(2150, 2400, 2300, 2400) + wire(2300, 2400, 2600, 2400) + label(2600, 2400, "B"))
        d1 = comp("Device:D", "D1", 2350, 2200, LYING, ts="5F000002")
        for order, body in (("R1 first", r1 + r2 + d1), ("R2 first", r2 + r1 + d1)):
            with self.subTest(order=order):
                r = analyze(body, J_LIB)
                self.assertEqual((net_of(r, "R1", "2"), net_of(r, "R2", "2")), ("A", "B"))
                self.assertEqual(pin_xy(r, "D1", "1"), mm(2300, 2400))
                self.assertEqual(net_of(r, "D1", "1"), "B")

    def test_a_free_end_as_near_as_the_fitted_one_is_taken(self):
        """D1 pin 1 is 206 mil from R1's right end and 206 mil from a free end of another wire:

            LEFT ----[R1]----o---- A
                               1[D1]2
                     G ------o          <- free and no farther than the fitted end: taken
        """
        body = (self.R1 + wire(2150, 2000, 2450, 2000) + label(2450, 2000, "A")
                + wire(2150, 2400, 1850, 2400) + label(1850, 2400, "G")
                + comp("Device:D", "D1", 2350, 2200, LYING, ts="5F000002"))
        r = analyze(body, J_LIB)
        self.assertEqual(net_of(r, "R1", "2"), "A")
        self.assertEqual(pin_xy(r, "D1", "1"), mm(2150, 2400))
        self.assertEqual(net_of(r, "D1", "1"), "G")


class StayingPinKeepsItsEnd(unittest.TestCase):
    """R2 pin 2 sits on a label with no wire end under it, and stays.  The free wire end E
    250 mil below it is the one it would be moved to if it were not connected."""

    R2 = (comp("Device:R", "R2", 2000, 2000, UPRIGHT, ts="5F000001")
          + wire(2000, 1850, 2000, 1500) + label(2000, 1500, "TOP") + label(2000, 2150, "MID")
          + wire(2000, 2400, 2000, 2700) + label(2000, 2700, "FAR"))

    def _with_r8(self, x, y):
        # R8: pin 1 150 mil above (x, y), off every connection; pin 2 on a wire end
        body = (self.R2 + comp("Device:R", "R8", x, y, UPRIGHT, ts="5F000002")
                + wire(x, y + 150, x, y + 450) + label(x, y + 450, "BOT"))
        r = analyze(body, J_LIB)
        self.assertEqual(pin_xy(r, "R2", "2"), mm(2000, 2150))
        self.assertEqual(net_of(r, "R2", "2"), "MID")
        return r

    def test_a_farther_pin_does_not_take_the_end(self):
        """R8 pin 1 is 316 mil from E, R2 pin 2 is 250 mil from it:

              TOP
               |
             [R2]
              2* MID
                                 R2 pin 2 stays on MID and E stays empty;
               o E     1         R8 pin 1 is not moved onto FAR
               |      [R8]
              FAR      2|
                       BOT
        """
        r = self._with_r8(2300, 2650)
        self.assertEqual(pin_xy(r, "R8", "1"), mm(2300, 2500))
        self.assertNotEqual(net_of(r, "R8", "1"), "FAR")

    def test_a_nearer_pin_takes_the_end(self):
        """R8 pin 1 is 100 mil from E, nearer than R2 pin 2: the nearer pin wins as it always did."""
        r = self._with_r8(2100, 2550)
        self.assertEqual(pin_xy(r, "R8", "1"), mm(2000, 2400))
        self.assertEqual(net_of(r, "R8", "1"), "FAR")


if __name__ == "__main__":
    unittest.main()
