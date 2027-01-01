"""A net tie is copper: a pin tied to a rail or ground needs no pull resistor, and a resistor across
the tie pulls it. A rail without a source names the nets tied to it, which have none either."""
import unittest

from tools.tests.test_net_tie_decoupling import _cap, _ctx, _ic, _notes, _tie, _two, _undecoupled

import validation_detectors as vd
from detector_helpers import rail_behind_bridged_jumper
from signal_detectors import audit_power_pin_dc_paths, audit_rail_sources


def _r(ref, a, b, value="10k"):
    return _two(ref, "resistor", a, b, value)


def _mcu(name, net, typ="input"):
    return _ic("U1", (name, typ, net), ("VDD", "power_in", "+3V3"), value="MCU")


_J1 = ("J1", "connector", "Conn", [("1", "passive", "RST_A"), ("2", "passive", "RST_B")])


def _pulls(*parts, dividers=None, regulators=None, **kw):
    return [f["summary"] for f in vd.validate_pullups(_ctx(*parts, **kw), dividers, regulators)]


NO_PULL_UP = ["U1 pin NRST (RST_A) missing pull-up resistor"]
NO_PULL_DOWN = ["U1 pin BOOT0 (BOOT_A) missing pull-down resistor"]


class PinTiedToASupply(unittest.TestCase):
    def test_strap_to_a_rail(self):
        self.assertEqual(_pulls(_mcu("NRST", "RST_A"), _tie("NT1", "RST_A", "+3V3")), [])

    def test_strap_to_ground(self):
        self.assertEqual(_pulls(_mcu("BOOT0", "BOOT_A"), _tie("NT1", "BOOT_A", "GND")), [])

    def test_strap_through_two_ties(self):
        self.assertEqual(_pulls(_mcu("NRST", "RST_A"), _tie("NT1", "RST_A", "MID_A"),
                                _tie("NT2", "MID_A", "+3V3")), [])

    def test_strap_to_earth(self):
        self.assertEqual(_pulls(_mcu("BOOT0", "BOOT_A"), _tie("NT1", "BOOT_A", "Earth")), [])

    def test_enable_tied_to_an_unnamed_regulator_input(self):
        parts = _mcu("EN", "EN_A"), _tie("NT1", "EN_A", "FEED")
        self.assertEqual(_pulls(*parts, regulators=[{"ref": "U1", "input_rail": "FEED"}]), [])
        self.assertEqual(_pulls(*parts), ["U1 pin EN (EN_A) missing pull-up resistor"])

    def test_pin_tied_to_its_own_power_output(self):
        part = _ic("U1", ("EN", "input", "EN_A"), ("REG", "power_out", "SUP_A"))
        ctx = _ctx(part, _tie("NT1", "EN_A", "SUP_A"))
        ctx.topology_rails = frozenset()
        self.assertEqual(vd.validate_pullups(ctx), [])

    def test_tie_to_a_signal_is_no_strap(self):
        self.assertEqual(_pulls(_mcu("NRST", "RST_A"), _tie("NT1", "RST_A", "RST_B"), _J1), NO_PULL_UP)
        self.assertEqual(_pulls(_mcu("BOOT0", "BOOT_A"), _tie("NT1", "BOOT_A", "RST_B")), NO_PULL_DOWN)

    def test_ties_that_share_a_reference_are_not_followed(self):
        self.assertEqual(_pulls(_mcu("NRST", "RST_A"), _tie("NT?", "RST_A", "+3V3"),
                                _tie("NT?", "SIG_C", "SIG_D")), NO_PULL_UP)

    def test_chip_select(self):
        flash = _ic("U1", ("CS", "input", "CS_A"), value="W25Q128")
        def cs(*parts):
            return [f["rule_id"] for f in vd.validate_spi_bus(_ctx(flash, *parts))]
        self.assertEqual(cs(_tie("NT1", "CS_A", "GND")), [])
        self.assertEqual(cs(_tie("NT1", "CS_A", "CS_B"), _r("R1", "CS_B", "+3V3")), [])
        self.assertEqual(cs(_tie("NT1", "CS_A", "CS_B")), ["PR-002"])


class ResistorAcrossTheTie(unittest.TestCase):
    RST, BOOT = _mcu("NRST", "RST_A"), _mcu("BOOT0", "BOOT_A")
    TIE, BOOT_TIE = _tie("NT1", "RST_A", "RST_B"), _tie("NT1", "BOOT_A", "BOOT_B")

    def test_pull_up(self):
        self.assertEqual(_pulls(self.RST, self.TIE, _r("R1", "RST_B", "+3V3")), [])

    def test_pull_down(self):
        self.assertEqual(_pulls(self.BOOT, self.BOOT_TIE, _r("R1", "BOOT_B", "GND")), [])

    def test_resistor_the_wrong_way_still_warns(self):
        self.assertEqual(_pulls(self.RST, self.TIE, _r("R1", "RST_B", "GND")), NO_PULL_UP)
        self.assertEqual(_pulls(self.BOOT, self.BOOT_TIE, _r("R1", "BOOT_B", "+3V3")), NO_PULL_DOWN)

    def test_resistor_without_the_tie_still_warns(self):
        self.assertEqual(_pulls(self.RST, _J1, _r("R1", "RST_B", "+3V3")), NO_PULL_UP)

    def test_resistor_to_a_net_tied_to_a_rail_or_ground(self):
        self.assertEqual(_pulls(self.RST, _r("R1", "RST_A", "PULL"), _tie("NT1", "PULL", "+3V3")), [])
        self.assertEqual(_pulls(self.BOOT, _r("R1", "BOOT_A", "PULL"), _tie("NT1", "PULL", "GND")), [])

    def test_resistor_to_a_signal_that_only_later_meets_a_rail_still_warns(self):
        for later in (_tie("NT1", "PULL", "SIG_B"), _r("R2", "PULL", "SIG_B")):
            self.assertEqual(_pulls(self.RST, _r("R1", "RST_A", "PULL"), later, _r("R3", "SIG_B", "TOP"),
                                    _tie("NT9", "TOP", "+3V3")), NO_PULL_UP)

    def test_other_resistors_of_a_tied_rail_are_no_pulls(self):
        ctx = _ctx(self.RST, _tie("NT1", "RST_A", "+3V3"), _r("R1", "+3V3", "VDDA"))
        nets, by_net = vd.index_two_pin_components(ctx, vd.get_components_by_type(ctx, "resistor"))
        self.assertEqual(vd._find_pullups_on_net(ctx, "RST_A", nets, by_net), [])

    def test_another_ic_across_the_tie_may_drive_the_pin(self):
        self.assertEqual(_pulls(self.RST, self.TIE, _ic("U2", ("PA1", "bidirectional", "RST_B"))), [])

    def test_divider_arm_across_the_tie_is_not_sized(self):
        parts = self.RST, self.TIE, _r("R1", "RST_B", "+3V3", "1M"), _r("R2", "RST_B", "GND", "1M")
        self.assertEqual(_pulls(*parts, dividers=[{"mid_net": "RST_B", "r_top": {"ref": "R1"}}]), [])
        self.assertEqual(_pulls(*parts), ["U1 pin NRST: pull-up R1 value too high (1000k)"])

    def test_i2c_bus(self):
        rom = _ic("U1", ("SDA", "bidirectional", "ROM_SDA"), ("SCL", "input", "ROM_SCL"), value="AT24C32")
        ties = _tie("NT1", "ROM_SDA", "LCD_SDA"), _tie("NT2", "ROM_SCL", "LCD_SCL")
        def bus(*parts):
            return [f["summary"] for f in vd.validate_i2c_bus(_ctx(rom, *parts)) if f["severity"] == "error"]
        up = _r("R1", "LCD_SDA", "+3V3", "4k7"), _r("R2", "LCD_SCL", "+3V3", "4k7")
        missing = [f"I2C bus ROM_SDA/ROM_SCL: {line} missing pull-up" for line in ("SDA", "SCL")]
        self.assertEqual(bus(*ties, *up), [])
        self.assertEqual(bus(*ties, up[0]), missing[1:])
        self.assertEqual(bus(*ties), missing)
        self.assertEqual(bus(*up), missing)


class RailBehindATie(unittest.TestCase):
    def test_rail(self):
        self.assertEqual(rail_behind_bridged_jumper(_ctx(_tie("NT1", "PULL", "+3V3")), "PULL"), "+3V3")

    def test_signal_ground_or_earth(self):
        for far in ("SIG_B", "GND", "Earth"):
            with self.subTest(far=far):
                self.assertIsNone(rail_behind_bridged_jumper(_ctx(_tie("NT1", "PULL", far)), "PULL"))

    def test_return_named_like_a_supply_is_ground_when_tied_to_it(self):
        ctx = _ctx(_tie("NT1", "PULL", "VBUS_RTN", "GND"))
        self.assertTrue(ctx.is_power_net("VBUS_RTN"))
        self.assertIsNone(rail_behind_bridged_jumper(ctx, "PULL"))

    def test_ground_tied_to_a_net_named_like_a_supply(self):
        for name in ("V-", "-12V", "VBUS_RTN"):
            with self.subTest(name=name):
                ctx = _ctx(_tie("NT1", "GND", name))
                self.assertTrue(ctx.is_power_net(name))
                self.assertIsNone(rail_behind_bridged_jumper(ctx, "GND"))

    def test_pull_down_to_a_tied_ground_makes_no_i2c_line(self):
        lcd = _ic("U1", ("SDI", "input", "LCD_SDA"), ("CS", "input", "LCD_CS"), value="LCD")
        def note(far, *parts):
            return [f["net"] for f in _notes(lcd, _r("R1", "LCD_SDA", far), *parts) if f["category"] == "i2c_bus"]
        self.assertEqual(note("GND", _tie("NT1", "GND", "V-")), [])
        self.assertEqual(note("PULL", _tie("NT1", "PULL", "+3V3")), ["LCD_SDA"])

    def test_ground_on_a_bridged_jumper_without_a_tie(self):
        pads = [(str(i), "passive", n) for i, n in enumerate(("GND", "+3V3"), 1)]
        ctx = _ctx(("JP1", "jumper", "SolderJumper_2_Bridged", pads))
        self.assertEqual(rail_behind_bridged_jumper(ctx, "GND"), "+3V3")


class RailWithoutASource(unittest.TestCase):
    U1 = _ic("U1", ("VDD", "power_in", "VDDA"))

    def _rs001(self, *parts):
        return {f["nets"][0]: f["description"] for f in audit_rail_sources(_ctx(*parts)) if f["rule_id"] == "RS-001"}

    def test_names_the_tied_nets(self):
        text = self._rs001(self.U1, _tie("NT1", "VDDA", "+3V3", "STAR"))
        self.assertEqual(sorted(text), ["+3V3", "VDDA"])
        self.assertIn("None of the nets joined to it by a net tie (+3V3, STAR) has one either.", text["VDDA"])

    def test_says_nothing_of_ties_when_there_are_none(self):
        text = self._rs001(self.U1)
        self.assertEqual(list(text), ["VDDA"])
        self.assertNotIn("net tie", text["VDDA"])


class ChargerFeedsTheRailThroughATie(unittest.TestCase):
    """A charger's output reaches the board's rail only through a net tie, of two pads or of more."""
    def test_no_check_reports_the_rail(self):
        for nets in (("SYS_OUT", "VDD"), ("SYS_OUT", "VDD", "VDD_RF", "SENSE")):
            with self.subTest(pads=len(nets)):
                parts = (_ic("U2", ("OUT", "power_out", "SYS_OUT"), value="CHARGER"), _cap("C1", "SYS_OUT"),
                         _tie("NT1", *nets), _ic("U1", ("VDD", "power_in", "VDD"), ("NRST", "input", "RST_A"),
                                                 value="MCU"),
                         _r("R1", "RST_A", "PULL"), _tie("NT2", "PULL", "VDD"))
                ctx = _ctx(*parts)
                self.assertIn("VDD", ctx.nets)
                self.assertEqual(audit_rail_sources(ctx), [])
                self.assertEqual(audit_power_pin_dc_paths(ctx), [])
                self.assertEqual(vd.validate_pullups(ctx), [])
                self.assertEqual(_undecoupled(*parts), [])


if __name__ == "__main__":
    unittest.main()
