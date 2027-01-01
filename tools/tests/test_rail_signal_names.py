"""A control, status, bus, button or programming-pin word after a rail's name names a signal
about the rail; a supply that is named like one stays a rail by the pins on it. An IC needs no
capacitor on a rail where it has only return pins."""
import sys, unittest
from pathlib import Path

_SKILLS = Path(__file__).resolve().parents[2] / "skills"
for _d in ("kicad", "emc"):
    sys.path.insert(0, str(_SKILLS / _d / "scripts"))

from cross_analysis import _is_power_net  # noqa: E402
from emc_rules import _is_power_or_ground  # noqa: E402
from kicad_core.netnames import is_pin_gated_rail_name, is_power_net_name  # noqa: E402
from signal_detectors import detect_design_observations  # noqa: E402
from tools.tests.test_ground_evidence import _cap, _ctx, _part, _pin, _sym_pin, _symbol  # noqa: E402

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


def _undecoupled(pins, caps=(), rails=()):
    """Rails of U1 that are noted as lacking a capacitor. *pins* = (name, type, net); *caps* =
    (net, net); *rails* = nets that carry a power symbol of their own name."""
    nets = {}
    comps = [_part("U1", "ic", "X", "L:X", [(str(i), name) for i, (name, _, _) in enumerate(pins, 1)])]
    for i, (name, kind, net) in enumerate(pins, 1):
        nets.setdefault(net, []).append(_pin("U1", str(i), name, kind))
    for i, ends in enumerate(caps, 1):
        comps.append(_cap(f"C{i}"))
        for num, net in zip("12", ends):
            nets.setdefault(net, []).append(_pin(f"C{i}", num, "~"))
    for i, net in enumerate(rails, 1):
        comps.append(_symbol(f"#PWR0{i}", net, f"power:{net}"))
        nets.setdefault(net, []).append(_sym_pin(f"#PWR0{i}"))
    ctx = _ctx(comps, nets)
    for net in rails:
        assert ctx.is_power_net(net) and not ctx.is_ground(net), net
    return [r for o in detect_design_observations(ctx, {}) if o["category"] == "decoupling"
            for r in o["rails_without_caps"]]


class ReturnPins(unittest.TestCase):
    def test_return_pins_ask_for_no_capacitor(self):
        for pin in ("GND", "AGND", "GND2", "0V", "-VIN", "VIN-", "-V_IN", "Chassis", "ADJ/GND",
                    "-VIN/GND", "VIN-/GND"):
            with self.subTest(pin=pin):
                self.assertEqual(_undecoupled([(pin, "power_in", "HV-")], rails=["HV-"]), [])

    def test_supply_pins_do(self):
        for pin in ("VSS", "AVSS", "PVSS", "V-", "VEE", "VCC", "", "V-/GND", "GND/VSS", "VEE/GND",
                    "VS/GND", "VS-/GND", "VIN/GND"):
            with self.subTest(pin=pin):
                self.assertEqual(_undecoupled([(pin, "power_in", "HV-")], rails=["HV-"]), ["HV-"])

    def test_exposed_pad_is_ignored(self):
        self.assertEqual(_undecoupled([("GND", "power_in", "HV-"), ("EP", "passive", "HV-")],
                                      rails=["HV-"]), [])
        self.assertEqual(_undecoupled([("VCC", "power_in", "HV-"), ("EP", "passive", "HV-")],
                                      rails=["HV-"]), ["HV-"])
        self.assertEqual(_undecoupled([("EP", "passive", "HV-")], rails=["HV-"]), ["HV-"])

    def test_supply_pin_beside_a_ground_pin(self):
        self.assertEqual(_undecoupled([("GND", "power_in", "HV-"), ("VEE", "power_in", "HV-")],
                                      rails=["HV-"]), ["HV-"])

    def test_the_other_rail_of_the_part_keeps_its_note(self):
        self.assertEqual(_undecoupled([("GND", "power_in", "HV-"), ("VCC", "power_in", "+5V")],
                                      rails=["HV-", "+5V"]), ["+5V"])

    def test_ground_pin_takes_the_supply_when_the_supply_pin_is_on_ground(self):
        for pin, kind in (("OUT", "power_out"), ("VCC", "power_in"), ("VCC", "input"), ("+VIN", "passive")):
            with self.subTest(pin=pin):
                self.assertEqual(_undecoupled([("GND", "power_in", "+5V"), (pin, kind, "GND")],
                                              rails=["+5V"]), ["+5V"])
        for pin, kind in (("GND1", "power_in"), ("EP", "power_in"), ("-VOUT", "power_out"),
                          ("VEE", "power_in"), ("EN", "input")):
            with self.subTest(pin=pin):
                self.assertEqual(_undecoupled([("GND2", "power_in", "+5V"), (pin, kind, "GND")],
                                              rails=["+5V"]), [])

    def test_usb_clamp_drawn_reversed(self):
        for gnd, vbus, noted in (("VBUS", "GND", ["VBUS"]), ("HV-", "+5V", [])):
            with self.subTest(gnd=gnd):
                self.assertEqual(_undecoupled([("I/O1", "passive", "D+"), ("GND", "passive", gnd),
                                               ("VBUS", "passive", vbus)],
                                              [("+5V", "GND")], [gnd]), noted)

    def test_vbus_beside_a_supply_pin_is_a_sense_input(self):
        self.assertEqual(_undecoupled([("VIN-", "input", "5V_LOAD"), ("VBUS", "input", "GND"),
                                       ("VS", "power_in", "+3V3"), ("GND", "power_in", "GND")],
                                      [("+3V3", "GND")], ["5V_LOAD", "+3V3"]), [])

    def test_negative_input_below_ground_takes_the_supply(self):
        self.assertEqual(_undecoupled([("-VIN", "power_in", "-48V"), ("+VIN", "power_in", "GND")],
                                      rails=["-48V"]), ["-48V"])
        self.assertEqual(_undecoupled([("-VIN", "power_in", "-48V"), ("+VIN", "power_in", "RTN_48")],
                                      rails=["-48V"]), [])

    def test_ground_pin_on_a_negative_rail(self):
        pins = [("GND", "power_in", "-12V"), ("V+", "power_in", "+12V")]
        rails = ["-12V", "+12V"]
        self.assertEqual(_undecoupled(pins, [("+12V", "GND")], rails), ["-12V"])
        self.assertEqual(_undecoupled(pins, [("+12V", "GND"), ("-12V", "SIG")], rails), ["-12V"])
        self.assertEqual(_undecoupled(pins, [("+12V", "GND"), ("-12V", "+12V")], rails), [])


if __name__ == "__main__":
    unittest.main()
