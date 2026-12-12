# tools/tests/test_legacy_reader_labels.py
"""KiCad 5 schematics: a '/' inside a label or sheet pin is part of the net's name. KiCad
names the net with the '/' escaped (``TDIS{slash}GND``), as for a KiCad 6+ label, and shows
it as written (``display_name`` ``TDIS/GND``); the part before the '/' is not a sheet."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from kicad_core.netnames import shown_leaf  # noqa: E402
from schematic.pipeline import analyze_legacy_schematic  # noqa: E402

HEAD = "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
LIB = ("EESchema-LIBRARY Version 2.4\n#encoding utf-8\n"
       "DEF T U 0 40 Y Y 1 F N\nF0 \"U\" 0 0 50 H V C CNN\nDRAW\n"
       "X TOP 1 0 200 100 D 50 50 1 1 P\nX BOT 2 0 -200 100 U 50 50 1 1 P\n"
       "ENDDRAW\nENDDEF\n#\n#End Library\n")


def comp(ref, x, y, ts):
    """A two-pin part: pin 1 ends 200 mil above the anchor, pin 2 200 mil below."""
    return (f"$Comp\nL t:T {ref}\nU 1 1 {ts}\nP {x} {y}\n"
            f'F 0 "{ref}" H {x} {y} 50  0000 C CNN\nF 1 "V" H {x} {y} 50  0000 C CNN\n'
            f"\t1    {x} {y}\n\t1    0    0    -1\n$EndComp\n")


def label(x, y, name):
    return f"Text Label {x} {y} 0    50   ~ 0\n{name}\n"


def hlabel(x, y, name):
    return f"Text HLabel {x} {y} 0    50   Input ~ 0\n{name}\n"


def sheet(ts, filename, pins):
    pin_lines = "".join(f'F{n} "{pname}" I L {px} {py} 60 \n'
                        for n, (pname, px, py) in enumerate(pins, start=2))
    return (f"$Sheet\nS 3000 1500 1000 1000\nU {ts}\n"
            f'F0 "child" 50\nF1 "{filename}" 50\n{pin_lines}$EndSheet\n')


def analyze(files):
    """files: {filename: body}; the first entry is the root."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(HEAD + body + "$EndSCHEMATC\n")
        root = next(iter(files))
        with open(os.path.join(tmp, Path(root).stem + "-cache.lib"), "w", encoding="utf-8") as f:
            f.write(LIB)
        with redirect_stderr(StringIO()):
            return analyze_legacy_schematic(os.path.join(tmp, root))


def net_of(result, ref, number):
    for name, net in result["nets"].items():
        for p in net.get("pins") or []:
            if p["component"] == ref and p["pin_number"] == number:
                return name
    return None


def rail_names(result):
    return {r["name"] for r in result["statistics"]["power_rails"]}


class SlashLabel(unittest.TestCase):
    def test_slash_label_names_the_escaped_net(self):
        r = analyze({"t.sch": comp("U1", 1000, 1000, "5B000001") + label(1000, 800, "TDIS/GND")})
        self.assertEqual(net_of(r, "U1", "1"), "TDIS{slash}GND")
        self.assertEqual(r["nets"]["TDIS{slash}GND"]["display_name"], "TDIS/GND")
        self.assertEqual([lb["name"] for lb in r["labels"]], ["TDIS{slash}GND"])
        self.assertFalse(rail_names(r) & {"TDIS{slash}GND", "TDIS/GND"})

    def test_ground_word_before_the_slash_is_ground(self):
        r = analyze({"t.sch": comp("U1", 1000, 1000, "5B000001") + label(1000, 800, "GND/11.6A")})
        self.assertEqual(net_of(r, "U1", "1"), "GND{slash}11.6A")
        self.assertEqual(r["design_analysis"]["net_classification"]["GND{slash}11.6A"], "ground")
        self.assertEqual(r["rail_voltages"]["GND{slash}11.6A"], 0)

    def test_sheet_pin_with_a_slash_joins_its_hierarchical_label(self):
        root = (comp("U1", 1000, 2200, "5B000001") + f"Wire Wire Line\n\t1000 2000 3000 2000\n"
                + sheet("54E8D6A6", "child.sch", [("I2S_MCLKC/D3", 3000, 2000)]))
        child = comp("U2", 1000, 1000, "5C000001") + hlabel(1000, 800, "I2S_MCLKC/D3")
        r = analyze({"t.sch": root, "child.sch": child})
        self.assertEqual(net_of(r, "U1", "1"), "/54E8D6A6/I2S_MCLKC{slash}D3")
        self.assertEqual(net_of(r, "U2", "1"), "/54E8D6A6/I2S_MCLKC{slash}D3")
        self.assertEqual(r["nets"]["/54E8D6A6/I2S_MCLKC{slash}D3"]["display_name"],
                         "/54E8D6A6/I2S_MCLKC/D3")

    def test_label_without_a_slash_is_unchanged(self):
        r = analyze({"t.sch": comp("U1", 1000, 1000, "5B000001") + label(1000, 800, "VCC")
                     + label(1000, 1200, "RESET_N")})
        self.assertEqual(net_of(r, "U1", "1"), "VCC")
        self.assertEqual(net_of(r, "U1", "2"), "RESET_N")
        self.assertEqual([lb["name"] for lb in r["labels"]], ["VCC", "RESET_N"])
        self.assertFalse(any("display_name" in n for n in r["nets"].values()))
        self.assertEqual(rail_names(r), {"VCC"})

    def test_root_label_with_a_slash_keeps_it_shown(self):
        r = analyze({"t.sch": comp("U1", 1000, 1000, "5B000001") + label(1000, 800, "1V/Oct")})
        self.assertEqual(net_of(r, "U1", "1"), "1V{slash}Oct")
        self.assertEqual(shown_leaf("1V{slash}Oct"), "1V/Oct")


if __name__ == "__main__":
    unittest.main()
