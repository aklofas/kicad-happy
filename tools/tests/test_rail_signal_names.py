"""A control, status, bus, button or programming-pin word after a rail's name names a signal
about the rail; a supply that is named like one stays a rail by the pins on it."""
import sys, unittest
from pathlib import Path

_SKILLS = Path(__file__).resolve().parents[2] / "skills"
for _d in ("kicad", "emc"):
    sys.path.insert(0, str(_SKILLS / _d / "scripts"))

from cross_analysis import _is_power_net  # noqa: E402
from emc_rules import _is_power_or_ground  # noqa: E402
from kicad_core.netnames import is_pin_gated_rail_name, is_power_net_name  # noqa: E402
from tools.tests.test_ground_evidence import _cap, _ctx, _part, _pin  # noqa: E402

SIGNALS = ("3V3EN", "1V35PG", "+12VSENSE", "VIN_COMP", "24V_{SS}", "19V_{CNFGM}", "PWR_BUT",
           "PWR_BTN_IN", "1V8_RESET_IN_N", "5V_EN_JMP", "PWR_ON_3V3", "PWR_KEY", "12V_ADC",
           "3V3D_EFUSE_ILM", "VBUS_DET_3V", "PWR_SDA", "1V8_WAKE")
RAILS = ("5VADC", "5VLED", "5VSW", "3V3_ADC", "+3V3_ADC", "VDD_ADC", "12V_KEY", "AVDD_COMP",
         "5V_SENSE_IN", "5V_SENSE_OUT", "PG_LED_VCC", "+3.3V_CTRL_A", "3V3-Sns", "3V3-Ctrl",
         "VIN_OVP", "VBUS_INHIBIT", "+13V5_GATE", "3V3_ON_BOARD")
V_NUMBER_RAILS = ("V12PWR", "V5SYS", "V3LDO", "V5MAIN", "V5BUS", "V12CORE")


class RailSignalNames(unittest.TestCase):
    def test_signals_about_a_rail(self):
        for name in SIGNALS + ("10V_ADC", "/Power/3V3EN", "5V SCL"):
            with self.subTest(name=name):
                self.assertFalse(is_power_net_name(name))
                self.assertFalse(_is_power_net(name))
                self.assertFalse(_is_power_or_ground(name))

    def test_rails(self):
        for name in RAILS + ("5V_ADC", "5V_SW", "5V_INT", "VCC_DIV"):
            with self.subTest(name=name):
                self.assertTrue(is_power_net_name(name))
                self.assertTrue(_is_power_or_ground(name))

    def test_cross_analysis_keeps_the_rails_it_knows(self):
        for name in RAILS:
            if name not in ("PG_LED_VCC", "AVDD_COMP"):   # its own rule knows neither start
                with self.subTest(name=name):
                    self.assertTrue(_is_power_net(name))

    def test_control_word_glued_to_a_voltage_can_be_a_supply(self):
        for name in ("3.3VCTL", "3.3Vctl", "5VCTL", "3V3CTRL", "+5VCTL"):
            with self.subTest(name=name):
                self.assertTrue(_is_power_or_ground(name))
        for name in ("5VCTL", "3V3CTRL", "+5VCTL"):
            with self.subTest(name=name):
                self.assertTrue(is_power_net_name(name))
                self.assertTrue(_is_power_net(name))

    def test_supply_word_after_v_number(self):
        for name in V_NUMBER_RAILS:
            with self.subTest(name=name):
                self.assertTrue(is_power_net_name(name))
        for name in ("V1AMP1", "V2FREQ", "V1OUT", "V5SYSCLK", "V5BUSY"):
            with self.subTest(name=name):
                self.assertFalse(is_power_net_name(name))

    def test_switched_rail_with_a_plus_is_gated_by_its_pins(self):
        self.assertFalse(is_power_net_name("+5VON"))
        for name in ("5VON", "+5VON", "+5V_ON"):
            with self.subTest(name=name):
                self.assertTrue(is_pin_gated_rail_name(name))


def _supply_ctx(net, pin_name, pin_type, cap=True):
    """U1's *pin_name* pin on *net*, with a capacitor from there to GND."""
    nets = {net: [_pin("U1", "1", pin_name, pin_type)], "GND": [_pin("U1", "2", "GND", "power_in")]}
    if cap:
        nets[net].append(_pin("C1", "1", "~"))
        nets["GND"].append(_pin("C1", "2", "~"))
    return _ctx([_part("U1", "ic", "X", "L:X", [("1", pin_name), ("2", "GND")]), _cap("C1")], nets)


class RailByItsPins(unittest.TestCase):
    NAMES = ("3V3EN", "5V_EN", "VBUS_PG", "+5VON")

    def test_supply_named_like_a_signal_stays_a_rail(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertTrue(_supply_ctx(name, "VCC", "power_in").is_power_net(name))

    def test_enable_input_does_not_make_it_a_rail(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertFalse(_supply_ctx(name, "EN", "input").is_power_net(name))


if __name__ == "__main__":
    unittest.main()
