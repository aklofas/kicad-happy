"""PU-001 does not repeat the single-pin net audit, and takes a pin for a pull-up pin only when its
name says so.

A pin alone on its net drives and reads nothing. NT-001 warns about it by pin type on a KiCad 6+
schematic; on a KiCad 5 one, where NT-001 does not run, the ERC list reports only a pin typed input.
PU-001 keeps its warning for a control input (EN, RESET) that neither of them warns about.

A 0 ohm link from a pin to a rail is a strap, not a pull-up to size. MCP73831 STAT drives high to
its supply (Microchip DS20001984H, section 3.3); the TP4065, often drawn on that symbol, is
another part.
"""
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_schematic  # noqa: E402
from tools.tests.test_validation_w4 import ctx_of, ic, res, rule, vd  # noqa: E402

HEADER = {"reference": "J1", "type": "connector", "value": "Conn_01x02"}


def _summaries(ctx):
    return [f["summary"] for f in rule(vd.validate_pullups(ctx), "PU-001")]


def _lone(pin_name, pin_type, *, kicad5=False):
    ctx = ctx_of([ic("U1", "PART")], {"SIG": [("U1", "5", pin_name, pin_type)]}, set())
    if kicad5:
        ctx.reports_single_pin_nets = False
    return len(_summaries(ctx))


def _wired(pin_name):
    """PU-001 records for a pin whose net also reaches a header."""
    nets = {"SIG": [("U1", "5", pin_name, "bidirectional"), ("J1", "1", "Pin_1", "passive")]}
    return len(_summaries(ctx_of([ic("U1", "PART"), dict(HEADER)], nets, set())))


class PinAloneOnItsNet(unittest.TestCase):
    def test_control_input_the_single_pin_audit_warns_about_is_not_repeated(self):
        for name in ("EN", "nRESET", "BOOT0", "MODE"):
            for pin_type in ("input", "bidirectional", "power_in"):
                with self.subTest(pin=name, type=pin_type):
                    self.assertEqual(_lone(name, pin_type), 0)

    def test_control_input_no_other_check_warns_about_is_kept(self):
        for name in ("EN", "nRESET", "CHIP_EN", "SHDN", "BOOT0", "MODE"):
            for pin_type in ("passive", "unspecified", "free", ""):
                with self.subTest(pin=name, type=pin_type):
                    self.assertEqual(_lone(name, pin_type), 1)

    def test_kicad5_control_input_is_kept_unless_the_erc_list_names_it(self):
        for pin_type, count in (("input", 0), ("power_in", 0), ("bidirectional", 1), ("passive", 1),
                                ("unspecified", 1)):
            with self.subTest(type=pin_type):
                self.assertEqual(_lone("EN", pin_type, kicad5=True), count)

    def test_output_is_never_a_floating_input(self):
        for pin_type in ("output", "open_collector", "open_emitter", "tri_state"):
            for kicad5 in (False, True):
                with self.subTest(type=pin_type, kicad5=kicad5):
                    self.assertEqual(_lone("RESET", pin_type, kicad5=kicad5), 0)

    def test_unused_status_and_bus_pins_are_dropped(self):
        for name in ("INT", "ALERT", "PGOOD", "STAT", "SDA", "SCL", "INT/OD"):
            for pin_type in ("open_collector", "bidirectional", "passive"):
                with self.subTest(pin=name, type=pin_type):
                    self.assertEqual(_lone(name, pin_type, kicad5=True), 0)

    def test_the_same_pins_on_a_wired_net_still_warn(self):
        for name in ("EN", "nRESET", "INT", "PGOOD", "SDA", "MODE"):
            with self.subTest(pin=name):
                self.assertEqual(_wired(name), 1)


CACHE = ('EESchema-LIBRARY Version 2.4\n#encoding utf-8\nDEF CHIP U 0 40 Y Y 1 F N\n'
         'F0 "U" 0 0 50 H V C CNN\nDRAW\nX EN 1 0 0 100 R 50 50 1 1 {}\nENDDRAW\nENDDEF\n#End Library\n')
SCH = ('EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n'
       '$Comp\nL CHIP U1\nU 1 1 5F001000\nP 1000 2000\nF 0 "U1" H 1000 2000 50  0000 C CNN\n'
       'F 1 "CHIP" H 1000 2000 50  0000 C CNN\n\t1    1000 2000\n\t1    0    0    -1\n$EndComp\n'
       'Text Label 1000 2000 0    50   ~ 0\nPWR_ON\n$EndSCHEMATC\n')


class KiCad5File(unittest.TestCase):
    def _reports(self, pin_letter):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            for name, text in (("t.sch", SCH), ("t-cache.lib", CACHE.format(pin_letter))):
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)
            result = analyze_schematic(os.path.join(tmp, "t.sch"))
        found = [f["rule_id"] for f in result["findings"] if f["rule_id"] in ("PU-001", "NT-001")]
        erc = [e["type"] for e in result["design_analysis"]["erc_warnings"] if e["net"] == "PWR_ON"]
        return found, erc

    def test_a_lone_enable_is_reported_once(self):
        self.assertEqual(self._reports("I"), ([], ["no_driver"]))
        self.assertEqual(self._reports("B"), (["PU-001"], []))


class PinNamesThatOnlyEndLikeAPullUpPin(unittest.TestCase):
    def test_other_words_need_no_pull_up(self):
        for name in ("ISEN", "AISEN", "BISEN", "VSEN", "VISEN", "FORCE", "SOURCE", "TMR", "VCOMR",
                     "VCCINT", "VCCPINT", "VCC_INT_1", "VINT", "ICHG", "DCHG", "BURST", "GREEN"):
            with self.subTest(pin=name):
                self.assertEqual(_wired(name), 0)

    def test_prefixed_control_and_status_pins_still_warn(self):
        for name in ("VBUSEN", "PWREN", "CHIP_EN", "FPGA_RST", "NCE", "CHIP_CE", "SYS_NMR", "nMR", "CE",
                     "MR", "nCHG", "BAT_CHG", "GPINT", "NINT", "I2C1_SDA"):
            with self.subTest(pin=name):
                self.assertEqual(_wired(name), 1)


class ZeroOhmStrap(unittest.TestCase):
    def _pull(self, value):
        nets = {"SIG": [("U1", "5", "EN", "input"), ("R1", "1", "~", "passive")],
                "+3V3": [("R1", "2", "~", "passive")]}
        return _summaries(ctx_of([ic("U1", "PART"), res("R1", value)], nets, {"+3V3"}))

    def test_a_link_is_not_sized(self):
        self.assertEqual(self._pull("0R"), [])

    def test_a_small_resistor_still_is(self):
        self.assertEqual(self._pull("100R"), ["U1 pin EN: pull-up R1 value too low (100R)"])


class TriStateStatusBySymbol(unittest.TestCase):
    def _stat(self, value, mpn=""):
        part = dict(ic("U1", value), lib_id="Battery_Management:MCP73831-2-OT", mpn=mpn)
        nets = {"STAT_LED": [("U1", "1", "STAT", "tri_state"), ("J1", "1", "Pin_1", "passive")]}
        return len(_summaries(ctx_of([part, dict(HEADER)], nets, set())))

    def test_symbol_names_the_part_when_value_and_mpn_do_not(self):
        for value in ("", "Charger", "U"):
            with self.subTest(value=value):
                self.assertEqual(self._stat(value), 0)

    def test_another_part_drawn_on_the_symbol_keeps_its_warning(self):
        self.assertEqual(self._stat("TP4065"), 1)
        self.assertEqual(self._stat("Charger", mpn="MCP73832T-2ACI/OT"), 1)


if __name__ == "__main__":
    unittest.main()
