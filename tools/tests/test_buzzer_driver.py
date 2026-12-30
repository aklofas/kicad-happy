"""detect_buzzer_speakers: which buzzer pin net is the driven side, and what drives it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "skills", "kicad", "scripts"))

from domain_detectors import detect_buzzer_speakers

GROUNDS = {"GND"}
RAILS = {"VUSB", "+5V", "+3V3"}


class _Nq:
    def __init__(self, ctx):
        self.ctx = ctx

    def components_on_net(self, net, exclude_refs=None, comp_type=None):
        out = []
        for ref, pins in self.ctx.pins.items():
            if ref in (exclude_refs or set()):
                continue
            for pin, n in pins.items():
                if n == net:
                    out.append({"reference": ref, "type": self.ctx.types[ref], "pin_number": pin})
        return out


class _Ctx:
    """The slice of AnalysisContext the detector reads."""

    def __init__(self, parts, pin_types=None, classes=None):
        # parts: ref -> (type, {pin: net}), a pin's name its number, "" for "#4"; pin_types: (ref, pin) ->
        # electrical type; classes: ref -> functional class
        self.types = {r: t for r, (t, _) in parts.items()}
        self.pins = {r: p for r, (_, p) in parts.items()}
        self.components = [{"reference": r, "type": t, "value": "",
                            "functional_class": (classes or {}).get(r)} for r, t in self.types.items()]
        self.nq = _Nq(self)
        self.comp_lookup = {c["reference"]: c for c in self.components}
        self.nets = {}
        for ref, pins in self.pins.items():
            for pin, net in pins.items():
                self.nets.setdefault(net, {"pins": []})["pins"].append(
                    {"component": ref, "pin_number": pin,
                     "pin_name": "" if pin.startswith("#") else pin,
                     "pin_type": (pin_types or {}).get((ref, pin), "passive")})

    def is_ground(self, net):
        return net in GROUNDS

    def is_power_net(self, net):
        return net in RAILS

    def get_two_pin_nets(self, ref):
        p = self.pins[ref]
        return p.get("1"), p.get("2")


def _npn(collector, emitter):
    return {"collector_net": collector, "emitter_net": emitter}


def _run(parts, circuits, pin_types=None, classes=None):
    return detect_buzzer_speakers(_Ctx(parts, pin_types, classes), circuits)


class BuzzerDrivenSideTest(unittest.TestCase):
    def test_second_pin_net_with_the_switching_transistor_is_the_signal_net(self):
        # + pin behind a jumper to the supply, - pin on the collector of an NPN to ground
        parts = {
            "BZ1": ("buzzer", {"1": "BZ_PLUS", "2": "BZ_MINUS"}),
            "JP1": ("jumper", {"1": "BZ_PLUS", "2": "VUSB"}),
            "Q1": ("transistor", {"B": "DRV", "C": "BZ_MINUS", "E": "GND"}),
        }
        (b,) = _run(parts, [_npn("BZ_MINUS", "GND")])
        self.assertEqual(b["signal_net"], "BZ_MINUS")
        self.assertEqual(b["nets"], ["BZ_MINUS"])
        self.assertTrue(b["has_transistor_driver"])

    def test_signal_net_keeps_the_first_net_when_no_transistor_switches_a_rail(self):
        parts = {
            "BZ1": ("buzzer", {"1": "GPIO", "2": "GND"}),
        }
        (b,) = _run(parts, [])
        self.assertEqual(b["signal_net"], "GPIO")

    def test_net_shared_by_transistor_emitters_is_not_the_switched_side(self):
        # The second pin is on an analogue bus that several emitters and a collector whose
        # emitter is on another signal net share: no transistor there switches a rail.
        parts = {
            "BZ1": ("buzzer", {"1": "OUT", "2": "BN"}),
            "Q1": ("transistor", {"B": "A", "C": "X", "E": "BN"}),
            "Q2": ("transistor", {"B": "B", "C": "Y", "E": "BN"}),
            "Q3": ("transistor", {"B": "C", "C": "BN", "E": "Z"}),
        }
        circuits = [_npn("X", "BN"), _npn("Y", "BN"), _npn("BN", "Z")]
        (b,) = _run(parts, circuits)
        self.assertEqual(b["signal_net"], "OUT")

    def test_high_side_buzzer_is_unchanged(self):
        parts = {
            "BZ1": ("buzzer", {"1": "+5V", "2": "COL"}),
            "Q1": ("transistor", {"B": "D", "C": "COL", "E": "GND"}),
        }
        (b,) = _run(parts, [_npn("COL", "GND")])
        self.assertEqual(b["signal_net"], "COL")
        self.assertTrue(b["has_transistor_driver"])


class BuzzerIcDrivenSideTest(unittest.TestCase):
    def test_gpio_output_on_the_second_pin_is_the_driver(self):
        parts = {
            "BZ1": ("buzzer", {"1": "SIG1", "2": "BUZ"}),
            "R6": ("resistor", {"1": "SIG1", "2": "GND"}),
            "U1": ("ic", {"PA1": "BUZ"}),
        }
        (b,) = _run(parts, [], {("U1", "PA1"): "bidirectional"})
        self.assertEqual(b["signal_net"], "BUZ")
        self.assertEqual(b["driver_ic"], "U1")
        self.assertTrue(b["direct_gpio_drive"])
        self.assertEqual(b["series_resistor"]["reference"], "R6")

    def test_gpio_on_the_first_pin_is_unchanged(self):
        parts = {
            "BZ1": ("buzzer", {"1": "BUZ", "2": "OTHER"}),
            "U1": ("ic", {"PA1": "BUZ"}),
        }
        (b,) = _run(parts, [], {("U1", "PA1"): "output"})
        self.assertEqual(b["signal_net"], "BUZ")
        self.assertEqual(b["driver_ic"], "U1")

    def test_transistor_switched_side_wins_over_an_ic_net(self):
        parts = {
            "BZ1": ("buzzer", {"1": "IC_SIDE", "2": "SW"}),
            "U1": ("ic", {"PA1": "IC_SIDE"}),
            "Q1": ("transistor", {"B": "D", "C": "SW", "E": "GND"}),
        }
        (b,) = _run(parts, [_npn("SW", "GND")], {("U1", "PA1"): "output"})
        self.assertEqual(b["signal_net"], "SW")

    def test_amplifier_output_on_the_first_pin_takes_no_far_pin_resistor(self):
        parts = {
            "BZ1": ("buzzer", {"1": "OUT", "2": "FB"}),
            "R1": ("resistor", {"1": "FB", "2": "IN"}),
            "U1": ("ic", {"OUT": "OUT"}),
        }
        (b,) = _run(parts, [], {("U1", "OUT"): "output"})
        self.assertEqual(b["signal_net"], "OUT")
        self.assertNotIn("series_resistor", b)

    def test_bridge_tied_speaker_keeps_the_first_driven_pin(self):
        parts = {
            "LS1": ("speaker", {"1": "OUTP", "2": "OUTN"}),
            "U1": ("ic", {"OUTP": "OUTP", "OUTN": "OUTN"}),
        }
        (b,) = _run(parts, [], {("U1", "OUTP"): "output", ("U1", "OUTN"): "output"})
        self.assertEqual(b["signal_net"], "OUTP")


class BuzzerDriverTest(unittest.TestCase):
    def test_ic_on_the_supply_rail_behind_the_resistor_is_not_the_driver(self):
        parts = {
            "BZ1": ("buzzer", {"1": "+5V", "2": "SIG"}),
            "R1": ("resistor", {"1": "SIG", "2": "+5V"}),
            "U1": ("ic", {"VIN": "+5V"}),
            "Q1": ("transistor", {"B": "D", "C": "SIG", "E": "GND"}),
        }
        (b,) = _run(parts, [_npn("SIG", "GND")])
        self.assertNotIn("driver_ic", b)
        self.assertNotIn("direct_gpio_drive", b)
        self.assertEqual(b["series_resistor"]["reference"], "R1")

    def test_ic_on_a_signal_net_behind_the_resistor_is_the_driver(self):
        parts = {
            "BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
            "R1": ("resistor", {"1": "SIG", "2": "PIN"}),
            "U1": ("ic", {"IO1": "PIN"}),
        }
        (b,) = _run(parts, [])
        self.assertEqual(b["driver_ic"], "U1")
        self.assertTrue(b["direct_gpio_drive"])

    def test_ic_behind_a_resistor_to_ground_is_not_the_driver(self):
        parts = {
            "BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
            "R1": ("resistor", {"1": "SIG", "2": "GND"}),
            "U1": ("ic", {"GND": "GND"}),
        }
        (b,) = _run(parts, [])
        self.assertNotIn("driver_ic", b)


class BuzzerDriverOutputTest(unittest.TestCase):
    """A pin named as a driver's output, or an audio part's pin without a name, is no GPIO."""

    def _direct(self, pin, classes=None):
        (b,) = _run({"LS1": ("speaker", {"1": "SPK", "2": "GND"}), "U1": ("ic", {pin: "SPK"})}, [],
                    {("U1", pin): "output"}, classes)
        self.assertEqual(b["driver_ic"], "U1")
        return b.get("direct_gpio_drive", False)

    def test_driver_output_names(self):
        for pin in ("OUT", "VO1", "VO+", "VoutB", "-OUT_L", "LOUT+", "OUTR+", "OUTN", "CH1_OUT(+)", "RSPKOUT",
                    "SPK_L+", "SPK2", "SP", "Q", "~{Q}", "1Y3", "O5"):
            with self.subTest(pin=pin):
                self.assertFalse(self._direct(pin))

    def test_controller_pins(self):
        for pin in ("PA1", "GPIO17", "IO4", "D8", "GP4", "RB5", "P0.22", "C2OUT/AN4/RA5", "2_OUT2",
                    "(PCINT21/OC0B/T1)PD5", "AREF/PB0", "Q0", "OC1A", "TXD", "OUTPUT_EN"):
            with self.subTest(pin=pin):
                self.assertTrue(self._direct(pin))

    def test_audio_part_without_pin_names(self):
        for pin in ("#4", "~"):
            with self.subTest(pin=pin):
                self.assertFalse(self._direct(pin, {"U1": "audio"}))
                self.assertTrue(self._direct(pin, {"U1": "mcu"}))

    def test_controller_module_classed_as_audio(self):
        # the I2S in its symbol's description gives an ESP-WROOM-32 the audio class
        for pin in ("IO5", "GPIO17"):
            with self.subTest(pin=pin):
                self.assertTrue(self._direct(pin, {"U1": "audio"}))
        (b,) = _run({"BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
                     "U1": ("ic", {"IO5": "SIG", "#39": "GND"})}, [], classes={"U1": "audio"})
        self.assertTrue(b["direct_gpio_drive"])

    def test_driver_output_behind_a_series_resistor(self):
        for pin, direct in (("Q", False), ("IO1", True)):
            with self.subTest(pin=pin):
                (b,) = _run({"BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
                             "R1": ("resistor", {"1": "SIG", "2": "PIN"}),
                             "U1": ("ic", {pin: "PIN"})}, [])
                self.assertEqual(b.get("direct_gpio_drive", False), direct)

    def test_the_output_that_counts_is_on_the_buzzer_net(self):
        # a controller with an OUT pin elsewhere still drives the buzzer from its I/O pin
        (b,) = _run({"BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
                     "U1": ("ic", {"IO1": "SIG", "OUT": "LED"})}, [])
        self.assertTrue(b["direct_gpio_drive"])

    def test_output_of_another_part_on_the_net(self):
        (b,) = _run({"BZ1": ("buzzer", {"1": "SIG", "2": "GND"}),
                     "J1": ("connector", {"OUT": "SIG"}), "U1": ("ic", {"IO1": "SIG"})}, [])
        self.assertTrue(b["direct_gpio_drive"])


if __name__ == "__main__":
    unittest.main()
