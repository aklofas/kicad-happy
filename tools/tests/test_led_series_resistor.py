"""LED series resistor: LR-001 and the LED audit take the resistor in the LED's own
current path; rescue-library diodes are not LEDs."""
import os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.classify import classify_component  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


def _ctx(components, nets, rails=()):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name="", pin_type=t) for r, p, t in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(components, full, {}, known_power_rails=set(rails))


def _led(ref, value="LED_RED"):
    return {"reference": ref, "type": "led", "value": value, "lib_id": "Device:LED"}


def _r(ref, value):
    return {"reference": ref, "type": "resistor", "value": value}


def _p(ref, pin, t="passive"):
    return (ref, pin, t)


# Device:LED pin 1 = K, pin 2 = A.

def _lr(ctx):
    from validation_detectors import validate_led_resistors
    return [f for f in validate_led_resistors(ctx) if f.get("rule_id") == "LR-001"]


def _audit(ctx, ref):
    from domain_detectors import audit_led_circuits
    return [f for f in audit_led_circuits(ctx, []) if f.get("rule_id") == "LA-AUD" and f["ref"] == ref][0]


class LR001(unittest.TestCase):
    def test_low_side_resistor_current(self):
        ctx = _ctx([_led("D1"), _r("R10", "47")],
                   {"+5V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("R10", "1")],
                    "GND": [_p("R10", "2")]}, {"+5V", "GND"})
        lr = _lr(ctx)
        # (5 V - 2.0 V red) / 47 Ohm = 63.8 mA, over 2 x 20 mA
        self.assertEqual([f["summary"] for f in lr if f["severity"] == "warning"],
                         ["LED D1: current too high (64mA via R10)"])
        self.assertNotIn("error", [f["severity"] for f in lr])

    def test_high_side_330r_is_quiet(self):
        ctx = _ctx([_led("D1"), _r("R1", "330")],
                   {"+5V": [_p("R1", "1")], "LED_A": [_p("R1", "2"), _p("D1", "2")],
                    "GND": [_p("D1", "1")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_resistor_from_the_rail_to_ground_is_not_the_series_resistor(self):
        # D1 sits straight across +3V3/GND; R2 10k elsewhere on +3V3 limits nothing.
        ctx = _named_ctx([_led("D1"), _r("R2", "10k")],
                         {"+3V3": [("D1", "2", "A"), ("R2", "1", "")],
                          "GND": [("D1", "1", "K"), ("R2", "2", "")]}, {"+3V3", "GND"})
        self.assertEqual([f["summary"] for f in _lr(ctx)], ["LED D1: no current-limiting resistor found"])

    def test_resistor_to_a_transistor_is_present_and_current_unknown(self):
        ctx = _ctx([_led("D1"), _r("R1", "100"),
                    {"reference": "Q1", "type": "transistor", "value": "2N7002"}],
                   {"+5V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("R1", "1")],
                    "DRAIN": [_p("R1", "2"), _p("Q1", "3")], "GND": [_p("Q1", "2")]},
                   {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_bleeder_across_the_led_is_ignored(self):
        # R2 47R sits across D1 (+5V to N1); taken as a series resistor it would read 68 mA.
        ctx = _ctx([_led("D1"), _r("R1", "1k"), _r("R2", "47"),
                    {"reference": "Q1", "type": "transistor", "value": "2N7002"}],
                   {"+5V": [_p("D1", "2"), _p("R2", "1")],
                    "N1": [_p("D1", "1"), _p("R2", "2"), _p("R1", "1")],
                    "DRAIN": [_p("R1", "2"), _p("Q1", "3")], "GND": [_p("Q1", "2")]},
                   {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_led_node_named_like_a_rail(self):
        ctx = _ctx([_led("D1"), _r("R1", "47")],
                   {"+5V": [_p("R1", "1")], "VBUS_LED_A": [_p("R1", "2"), _p("D1", "2")],
                    "GND": [_p("D1", "1")]}, {"+5V", "GND"})
        # (5 - 2.0) / 47 = 63.8 mA through the resistor on the LED's own node
        self.assertEqual([f["summary"] for f in _lr(ctx) if f["severity"] == "warning"],
                         ["LED D1: current too high (64mA via R1)"])

    def test_dangling_led_is_not_judged(self):
        # Anode net holds nothing but D1; a 10k from GND to a rail is not its resistor. The
        # sheet shows no current path, so LR-001 has nothing to judge (the open pin is a
        # single-pin net, reported elsewhere).
        ctx = _ctx([_led("D1"), _r("R5", "10k")],
                   {"LED_A": [_p("D1", "2")], "GND": [_p("D1", "1"), _p("R5", "1")],
                    "+5V": [_p("R5", "2")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_resistor_network_on_the_led_node(self):
        ctx = _ctx([_led("D1"), {"reference": "RN1", "type": "resistor_network", "value": "1k"}],
                   {"+5V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("RN1", "1")],
                    "GND": [_p("RN1", "8")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])


class LedAudit(unittest.TestCase):
    def test_pull_up_on_the_supply_rail_is_not_the_series_resistor(self):
        # Anode on pin 1 (as some LED symbols number it), so the rail is scanned first.
        ctx = _ctx([_led("D1"), _r("R2", "10k"), _r("R1", "330"),
                    {"reference": "U1", "type": "ic", "value": "MCU"}],
                   {"+3V3": [_p("R2", "1"), _p("D1", "1"), _p("U1", "1", "power_in")],
                    "SDA": [_p("R2", "2"), _p("U1", "2", "bidirectional")],
                    "N1": [_p("D1", "2"), _p("R1", "1")],
                    "GPIO": [_p("R1", "2"), _p("U1", "3", "bidirectional")],
                    "GND": [_p("U1", "4", "power_in")]}, {"+3V3", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual(e["series_resistor"], {"ref": "R1", "ohms": 330.0})
        self.assertEqual(e["drive_method"], "resistor_limited")

    def test_led_string_sums_forward_voltage(self):
        ctx = _ctx([_led("D1"), _led("D2"), _led("D3"), _r("R1", "1k")],
                   {"+12V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("D2", "2")],
                    "N2": [_p("D2", "1"), _p("D3", "2")], "N3": [_p("D3", "1"), _p("R1", "1")],
                    "GND": [_p("R1", "2")]}, {"+12V", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual(e["series_resistor"]["ref"], "R1")
        # (12 V - 3 x 2.0 V red) / 1 kOhm = 6.0 mA
        self.assertEqual(e["estimated_current_mA"], 6.0)

    def test_bleeder_across_the_led_is_ignored(self):
        ctx = _ctx([_led("D1"), _r("R1", "330"), _r("R2", "47k")],
                   {"+5V": [_p("D1", "2"), _p("R2", "1")],
                    "N1": [_p("D1", "1"), _p("R2", "2"), _p("R1", "1")],
                    "GND": [_p("R1", "2")]}, {"+5V", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual(e["series_resistor"], {"ref": "R1", "ohms": 330.0})

    def test_gpio_on_the_other_node_stays_the_driver(self):
        ctx = _ctx([_led("D1"), _r("R1", "1k"), {"reference": "U1", "type": "ic", "value": "MCU"}],
                   {"STAT": [_p("D1", "2"), _p("U1", "5", "output")],
                    "N1": [_p("D1", "1"), _p("R1", "1")], "GND": [_p("R1", "2")]}, {"GND"})
        e = _audit(ctx, "D1")
        self.assertEqual((e["series_resistor"]["ref"], e.get("driver_source")), ("R1", "U1"))
        self.assertIsNone(e.get("supply_net"))  # ground is not the LED's supply

    def test_regulator_on_the_resistor_rail_is_not_the_driver(self):
        # +3V3 -> 62R -> LED -> open-drain ALERT pin of U1; U2 is the 3V3 regulator.
        ctx = _ctx([_led("D1"), _r("R6", "62"), {"reference": "U1", "type": "ic", "value": "STUSB4500"},
                    {"reference": "U2", "type": "ic", "value": "LDO"}],
                   {"+3V3": [_p("R6", "1"), _p("U2", "3", "power_out")],
                    "N1": [_p("R6", "2"), _p("D1", "2")],
                    "ALERT": [_p("D1", "1"), _p("U1", "19", "open_collector")]}, {"+3V3"})
        e = _audit(ctx, "D1")
        self.assertEqual((e["series_resistor"]["ref"], e.get("driver_source")), ("R6", "U1"))
        # (3.3 V - 2.0 V red) / 62 Ohm = 20.97 mA
        self.assertEqual(e["estimated_current_mA"], 21.0)

    def test_transistor_sunk_led_is_driven(self):
        ctx = _ctx([_led("D1"), {"reference": "Q1", "type": "transistor", "value": "2N7002"}],
                   {"+5V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("Q1", "3")],
                    "GND": [_p("Q1", "2")]}, {"+5V", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual((e["drive_method"], e.get("driver_source"), e.get("issue")),
                         ("ic_direct", "Q1", None))


def _string(top_r, r="1k"):
    """+12V -> D1 -> D2 -> D3 -> GND with R1 at the top or the bottom of the string."""
    comps = [_led("D1"), _led("D2"), _led("D3"), _r("R1", r)]
    if top_r:
        nets = {"+12V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2")],
                "N1": [_p("D1", "1"), _p("D2", "2")], "N2": [_p("D2", "1"), _p("D3", "2")],
                "GND": [_p("D3", "1")]}
    else:
        nets = {"+12V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("D2", "2")],
                "N2": [_p("D2", "1"), _p("D3", "2")], "N3": [_p("D3", "1"), _p("R1", "1")],
                "GND": [_p("R1", "2")]}
    return _ctx(comps, nets, {"+12V", "GND"})


def _shared_led_node(rail_symbol):
    """+5V -> R1 330R -> +5V_LED -> D1..D4 -> GND (parallel LEDs on one resistor)."""
    leds = [_led(f"D{i}") for i in range(1, 5)]
    nets = {"+5V": [_p("R1", "1")], "+5V_LED": [_p("R1", "2")] + [_p(f"D{i}", "2") for i in range(1, 5)],
            "GND": [_p(f"D{i}", "1") for i in range(1, 5)]}
    rails = {"+5V", "GND"} | ({"+5V_LED"} if rail_symbol else set())
    return _ctx(leds + [_r("R1", "330")], nets, rails)


class LedStrings(unittest.TestCase):
    def test_every_led_in_a_string_gets_the_string_current(self):
        for top_r in (True, False):
            ctx = _string(top_r)
            # (12 V - 3 x 2.0 V red) / 1 kOhm = 6.0 mA for each LED
            self.assertEqual([_audit(ctx, d).get("estimated_current_mA") for d in ("D1", "D2", "D3")],
                             [6.0, 6.0, 6.0], top_r)
            self.assertEqual([_audit(ctx, d)["series_resistor"]["ref"] for d in ("D1", "D2", "D3")],
                             ["R1"] * 3, top_r)

    def test_upper_leds_of_a_string_have_their_resistor(self):
        for top_r in (True, False):
            self.assertEqual(_lr(_string(top_r)), [], top_r)

    def test_string_current_in_lr001(self):
        for top_r in (True, False):
            lr = _lr(_string(top_r, r="100"))
            # (12 V - 3 x 2.0 V red) / 100 Ohm = 60 mA, over 2 x 20 mA, for each LED
            self.assertEqual(sorted(f["summary"] for f in lr if f["severity"] == "warning"),
                             [f"LED D{i}: current too high (60mA via R1)" for i in (1, 2, 3)], top_r)
            # P = 0.060^2 x 100 = 360 mW, reported once for the string
            self.assertEqual([f["summary"] for f in lr if f["severity"] == "info"],
                             ["LED resistor R1: power dissipation 360mW"], top_r)


    def test_dissipation_once_when_string_leds_number_pins_differently(self):
        # +12V -> R1 100R -> D1 -> D2 -> GND, D2 with its anode on pin 1.
        ctx = _ctx([_led("D1"), _led("D2"), _r("R1", "100")],
                   {"+12V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2")],
                    "N1": [_p("D1", "1"), _p("D2", "1")], "GND": [_p("D2", "2")]}, {"+12V", "GND"})
        # (12 V - 2 x 2.0 V) / 100 Ohm = 80 mA; P = 0.080^2 x 100 = 640 mW
        self.assertEqual([f["summary"] for f in _lr(ctx) if f["severity"] == "info"],
                         ["LED resistor R1: power dissipation 640mW"])


def _named_ctx(components, nets, rails):
    """Like _ctx, with a pin written (ref, number, name)."""
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=nm, pin_type="passive")
                                    for r, p, nm in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(components, full, {}, known_power_rails=set(rails))


_IC = {"reference": "U1", "type": "ic", "value": "MCU", "lib_id": "MCU:Chip"}


class LedAcrossSupply(unittest.TestCase):
    def test_led_straight_across_a_supply_is_reported_beside_an_ic(self):
        ctx = _named_ctx([_led("D1"), _IC],
                         {"+5V": [("D1", "2", "A"), ("U1", "1", "VDD")],
                          "GND": [("D1", "1", "K"), ("U1", "2", "VSS")]}, {"+5V", "GND"})
        self.assertEqual([(f["severity"], f["summary"]) for f in _lr(ctx)],
                         [("error", "LED D1: no current-limiting resistor found")])

    def test_led_driven_by_an_ic_sink_has_no_error(self):
        ctx = _named_ctx([_led("D1"), _IC],
                         {"+5V": [("D1", "2", "A")], "SINK": [("D1", "1", "K"), ("U1", "3", "OUT")],
                          "GND": [("U1", "2", "VSS")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_cathode_on_the_rail_is_silent(self):
        ctx = _named_ctx([_led("D1"), _IC],
                         {"+5V": [("D1", "1", "K"), ("U1", "1", "VDD")],
                          "GND": [("D1", "2", "A"), ("U1", "2", "VSS")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_rail_without_a_power_symbol_is_silent(self):
        ctx = _named_ctx([_led("D1"), _IC],
                         {"+5V": [("D1", "2", "A"), ("U1", "1", "VDD")],
                          "GND": [("D1", "1", "K"), ("U1", "2", "VSS")]}, {"GND"})
        self.assertEqual(_lr(ctx), [])

    def test_three_pin_led_is_silent(self):
        led = _led("D1", "LED_RGB")
        ctx = _named_ctx([led, _IC],
                         {"+5V": [("D1", "2", "A"), ("U1", "1", "VDD")],
                          "GND": [("D1", "1", "K"), ("U1", "2", "VSS")], "N3": [("D1", "3", "K2")]},
                         {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])

    def test_led_with_an_unconnected_pin_stays_silenced_by_an_ic_on_ground(self):
        ctx = _named_ctx([_led("D1"), _IC],
                         {"+5V": [("D1", "2", "A")], "GND": [("U1", "2", "VSS")]}, {"+5V", "GND"})
        self.assertEqual(_lr(ctx), [])


_NO_R = "no current-limiting resistor found"


def _rail_ctx(components, nets, rails, volts=None):
    """_named_ctx with the rail voltages the schematic pipeline would map."""
    ctx = _named_ctx(components, nets, rails)
    ctx.rail_by_net = dict(volts or {})
    return ctx


def _across(rail, leds, volts, extra=(), extra_rail_pins=()):
    """rail -> leds[0] -> ... -> leds[-1] -> GND, anode towards the rail, no resistor."""
    refs = [led["reference"] for led in leds]
    nets = {rail: [(refs[0], "2", "A")] + list(extra_rail_pins), "GND": [(refs[-1], "1", "K")]}
    for i, (a, b) in enumerate(zip(refs, refs[1:])):
        nets[f"N{i}"] = [(a, "1", "K"), (b, "2", "A")]
    return _rail_ctx(list(leds) + list(extra), nets, {rail, "GND"}, volts)


def _no_r_refs(ctx):
    return sorted(f["components"][0] for f in _lr(ctx) if _NO_R in f["summary"])


class OnlyAShownPathIsJudged(unittest.TestCase):
    """LR-001's missing-resistor error: an LED string straight from a power-symbol rail to
    ground with no resistor keeps its error; an LED on an IC or module pin is not judged
    (there is no drive model, and silence does not mean the current is safe); a series
    resistor anywhere on the shown path gives no error."""

    def test_led_across_a_power_symbol_rail_keeps_its_error(self):
        one = _across("+5V", [_led("D1")], {"+5V": 5.0, "GND": 0})
        self.assertEqual([(f["severity"], f["components"]) for f in _lr(one)], [("error", ["D1"])])
        two = _across("+5V", [_led("D1"), _led("D2")], {"+5V": 5.0, "GND": 0})
        self.assertEqual(_no_r_refs(two), ["D1", "D2"])

    def test_reversed_led_across_a_rail_is_not_judged(self):
        ctx = _rail_ctx([_led("D1")], {"+5V": [("D1", "1", "K")], "GND": [("D1", "2", "A")]},
                        {"+5V", "GND"}, {"+5V": 5.0, "GND": 0})
        self.assertEqual(_lr(ctx), [])

    def test_reversed_led_string_across_a_rail_is_not_judged(self):
        """Analytic: a string wired against the rail conducts nothing, whichever of its LEDs
        has a pin on the rail."""
        k, a = ("1", "K"), ("2", "A")
        for rail, volts, top, bottom in (("+5V", 5.0, k, a), ("-5V", -5.0, a, k)):
            with self.subTest(rail=rail):
                ctx = _rail_ctx([_led("D1"), _led("D2")],
                                {rail: [("D1",) + top], "NB": [("D1",) + bottom, ("D2",) + top],
                                 "GND": [("D2",) + bottom]},
                                {rail, "GND"}, {rail: volts, "GND": 0})
                self.assertEqual(_lr(ctx), [])

    def test_reversed_led_string_on_a_rail_of_unknown_voltage_is_not_judged(self):
        """Analytic: a rail with no voltage in its name (VCC) is positive."""
        ctx = _rail_ctx([_led("D1"), _led("D2")],
                        {"VCC": [("D1", "1", "K")], "NB": [("D1", "2", "A"), ("D2", "1", "K")],
                         "GND": [("D2", "2", "A")]},
                        {"VCC", "GND"}, {"GND": 0})
        self.assertEqual(_lr(ctx), [])

    def test_led_string_on_a_negative_rail_of_unknown_voltage_keeps_its_error(self):
        """Analytic: cathode towards a rail named negative, the string conducts and nothing
        limits its current."""
        for rail in ("VEE", "V-", "-VDC"):
            with self.subTest(rail=rail):
                ctx = _rail_ctx([_led("D1"), _led("D2")],
                                {rail: [("D1", "1", "K")], "NB": [("D1", "2", "A"), ("D2", "1", "K")],
                                 "GND": [("D2", "2", "A")]},
                                {rail, "GND"}, {"GND": 0})
                self.assertEqual(_no_r_refs(ctx), ["D2"])

    def test_led_string_on_a_negative_rail_named_without_its_sign_keeps_its_error(self):
        """Analytic: as above, on a rail named negative whose name spells an unsigned
        voltage, which is read as positive."""
        for rail, volts in (("VEE_12V", 12.0), ("V-_5V", 5.0), ("12V_NEG", 12.0)):
            with self.subTest(rail=rail):
                ctx = _rail_ctx([_led("D1"), _led("D2")],
                                {rail: [("D1", "1", "K")], "NB": [("D1", "2", "A"), ("D2", "1", "K")],
                                 "GND": [("D2", "2", "A")]},
                                {rail, "GND"}, {rail: volts, "GND": 0})
                self.assertEqual(_no_r_refs(ctx), ["D2"])

    def test_led_on_an_ic_pin_is_not_judged(self):
        """An IC output pin limits the current only through its output resistance, often past
        its absolute maximum: there is no drive model to judge it by, so no error either way."""
        ctx = _rail_ctx([_led("D1"), _IC],
                        {"GPIO": [("U1", "3", "PA0"), ("D1", "2", "A")], "GND": [("D1", "1", "K"),
                                                                             ("U1", "2", "VSS")],
                         "+3V3": [("U1", "1", "VDD")]},
                        {"+3V3", "GND"}, {"+3V3": 3.3, "GND": 0})
        self.assertEqual(_lr(ctx), [])
        # the same pin feeding a string: the LED away from the pin is not judged either
        ctx = _rail_ctx([_led("D1"), _led("D2"), _IC],
                        {"GPIO": [("U1", "3", "PA0"), ("D1", "2", "A")],
                         "NB": [("D1", "1", "K"), ("D2", "2", "A")],
                         "GND": [("D2", "1", "K")], "+3V3": [("U1", "1", "VDD")]},
                        {"+3V3", "GND"}, {"+3V3": 3.3, "GND": 0})
        self.assertEqual(_lr(ctx), [])

    def test_series_resistor_at_either_string_end_gives_no_missing_resistor_error(self):
        for value, ohms in (("470", 470.0), ("4k7", 4700.0)):
            for top in (True, False):
                comps = [_led("D1"), _led("D2"), _r("R1", value)]
                if top:
                    nets = {"+12V": [("R1", "1", "~")], "NA": [("R1", "2", "~"), ("D1", "2", "A")],
                            "NB": [("D1", "1", "K"), ("D2", "2", "A")], "GND": [("D2", "1", "K")]}
                else:
                    nets = {"+12V": [("D1", "2", "A")], "NB": [("D1", "1", "K"), ("D2", "2", "A")],
                            "NC": [("D2", "1", "K"), ("R1", "1", "~")], "GND": [("R1", "2", "~")]}
                ctx = _rail_ctx(comps, nets, {"+12V", "GND"}, {"+12V": 12.0, "GND": 0})
                self.assertEqual(_no_r_refs(ctx), [], (value, top))
                self.assertEqual(ctx.parsed_values["R1"], ohms)
                # (12 V - 2 x 2.0 V red) / R for each LED of the string
                self.assertEqual(_audit(ctx, "D1").get("estimated_current_mA"),
                                 round(8.0 / ohms * 1000, 1), (value, top))

    def test_connector_or_driver_end_is_not_judged(self):
        conn = {"reference": "J1", "type": "connector", "value": "Conn_01x02"}
        ctx = _rail_ctx([_led("D1"), conn],
                        {"LED_IN": [("J1", "1", "Pin_1"), ("D1", "2", "A")],
                         "GND": [("D1", "1", "K"), ("J1", "2", "Pin_2")]},
                        {"GND"}, {"GND": 0})
        self.assertEqual(_lr(ctx), [])
        # +5V -> D1 -> D2 -> a driver's sink pin: the driver sets the string's current
        ctx = _rail_ctx([_led("D1"), _led("D2"), _IC],
                        {"+5V": [("D1", "2", "A"), ("U1", "1", "VDD")],
                         "NB": [("D1", "1", "K"), ("D2", "2", "A")],
                         "SINK": [("D2", "1", "K"), ("U1", "3", "OUT0")],
                         "GND": [("U1", "2", "VSS")]},
                        {"+5V", "GND"}, {"+5V": 5.0, "GND": 0})
        self.assertEqual(_lr(ctx), [])

    def test_rail_at_or_below_the_string_forward_voltage_is_not_judged(self):
        self.assertEqual(_lr(_across("+1V8", [_led("D1", "LED")], {"+1V8": 1.8, "GND": 0})), [])
        # 2 x 1.6 V red = 3.2 V, under 3.3 V: the rail can push current through the string
        red = _across("+3V3", [_led("D1", "Red"), _led("D2", "Red")], {"+3V3": 3.3, "GND": 0})
        self.assertEqual(_no_r_refs(red), ["D1", "D2"])
        # 2 x 1.8 V = 3.6 V, over 3.3 V
        plain = _across("+3V3", [_led("D1", "LED"), _led("D2", "LED")], {"+3V3": 3.3, "GND": 0})
        self.assertEqual(_lr(plain), [])

    def test_mixed_colour_string_sums_each_led_floor(self):
        # 1.6 V red + 1.8 V green = 3.4 V, at or over 3.3 V
        ctx = _across("+3V3", [_led("D1", "Red"), _led("D2", "Green")], {"+3V3": 3.3, "GND": 0})
        self.assertEqual(_lr(ctx), [])

    def test_connector_fed_rail_of_unknown_voltage_is_not_judged_for_three_leds(self):
        conn = {"reference": "J1", "type": "connector", "value": "Conn_01x02"}
        leds = [_led(f"D{i}", "LED") for i in (1, 2, 3)]
        self.assertEqual(_lr(_across("VDC", leds, {"GND": 0}, [conn], [("J1", "1", "Pin_1")])), [])
        self.assertEqual(_no_r_refs(_across("VDC", leds[:2], {"GND": 0}, [conn],
                                            [("J1", "1", "Pin_1")])), ["D1", "D2"])
        # an IC on the rail is a source the sheet shows
        self.assertEqual(_no_r_refs(_across("VDC", leds, {"GND": 0}, [conn, _IC],
                                            [("J1", "1", "Pin_1"), ("U1", "1", "VDD")])),
                         ["D1", "D2", "D3"])

    def test_connector_fed_rail_with_a_fuse_keeps_its_errors(self):
        conn = {"reference": "J1", "type": "connector", "value": "Conn_01x02"}
        fuse = {"reference": "F1", "type": "fuse", "value": "500mA"}
        leds = [_led(f"D{i}", "LED") for i in (1, 2, 3)]
        # J1 -> VIN -> F1 -> VDC (power symbol, no voltage) -> D1 -> D2 -> D3 -> GND
        nets = {"VIN": [("J1", "1", "Pin_1"), ("F1", "1", "~")],
                "VDC": [("F1", "2", "~"), ("D1", "2", "A")],
                "N0": [("D1", "1", "K"), ("D2", "2", "A")], "N1": [("D2", "1", "K"), ("D3", "2", "A")],
                "GND": [("D3", "1", "K"), ("J1", "2", "Pin_2")]}
        ctx = _rail_ctx(leds + [conn, fuse], nets, {"VDC", "GND"}, {"GND": 0})
        self.assertEqual(_no_r_refs(ctx), ["D1", "D2", "D3"])

    def test_cathode_on_a_negative_rail_is_forward_biased(self):
        fwd = _rail_ctx([_led("D1")], {"-5V": [("D1", "1", "K")], "GND": [("D1", "2", "A")]},
                        {"-5V", "GND"}, {"-5V": -5.0, "GND": 0})
        self.assertEqual(_no_r_refs(fwd), ["D1"])
        rev = _rail_ctx([_led("D1")], {"-5V": [("D1", "2", "A")], "GND": [("D1", "1", "K")]},
                        {"-5V", "GND"}, {"-5V": -5.0, "GND": 0})
        self.assertEqual(_lr(rev), [])


def _levels(ctx):
    return [(f["components"], f["severity"], f["confidence"], "polarity unverified" in f["summary"])
            for f in _lr(ctx)]


class PolarityUnverified(unittest.TestCase):
    """An LED straight across a supply whose symbol gives its pins only numbers is a warning that
    says so; any other pin name or pin number keeps the result it always had."""

    def _one(self, rail, volts, rail_name, ground_name, rail_pin="2"):
        ground_pin = "1" if rail_pin == "2" else "2"
        return _rail_ctx([_led("D1")], {rail: [("D1", rail_pin, rail_name)],
                                        "GND": [("D1", ground_pin, ground_name)]},
                         {rail, "GND"}, {rail: volts, "GND": 0})

    def test_unnamed_pins_are_a_warning_either_way_round(self):
        for rail, volts in (("+5V", 5.0), ("-5V", -5.0)):
            for rail_pin in ("1", "2"):
                for name in ("", "~", "1"):
                    with self.subTest(rail=rail, rail_pin=rail_pin, name=name):
                        self.assertEqual(_levels(self._one(rail, volts, name, name, rail_pin)),
                                         [(["D1"], "warning", "heuristic", True)])

    def test_named_pins_keep_error_and_silence(self):
        error = [(["D1"], "error", "heuristic", False)]
        for anode, cathode in (("A", "K"), ("ANODE", "CATHODE"), ("a", "C")):
            for rail, volts, forward, reverse in (("+5V", 5.0, (anode, cathode), (cathode, anode)),
                                                  ("-5V", -5.0, (cathode, anode), (anode, cathode))):
                with self.subTest(rail=rail, names=forward):
                    self.assertEqual(_levels(self._one(rail, volts, *forward)), error)
                    self.assertEqual(_lr(self._one(rail, volts, *reverse)), [])

    def test_one_readable_name_is_enough(self):
        error = [(["D1"], "error", "heuristic", False)]
        self.assertEqual(_levels(self._one("+5V", 5.0, "A", "~")), error)
        self.assertEqual(_levels(self._one("+5V", 5.0, "", "K")), error)
        self.assertEqual(_lr(self._one("+5V", 5.0, "K", "")), [])

    def test_bidirectional_led_keeps_its_error(self):
        """KiCad's LED_Dual_Bidirectional names its pins KA and AK: one of its two LEDs conducts
        whichever way round it is drawn."""
        for names in (("KA", "AK"), ("AK", "KA")):
            with self.subTest(names=names):
                f = _lr(self._one("+5V", 5.0, *names))
                self.assertEqual([(x["severity"], x["summary"], x["description"]) for x in f],
                                 [("error", "LED D1: no current-limiting resistor found",
                                   "LED D1 (LED_RED) has no series current-limiting resistor.")])

    def test_other_polarity_names_keep_the_error(self):
        for names in (("+", "-"), ("AN", "CA"), ("A(P)", "K(N)"), ("+", "~")):
            with self.subTest(names=names):
                self.assertEqual(_levels(self._one("+5V", 5.0, *names)),
                                 [(["D1"], "error", "heuristic", False)])

    def test_pins_numbered_by_polarity_keep_the_error(self):
        for anode, cathode in (("A", "C"), ("A", "K"), ("+", "-")):
            for name in ("", "~"):
                with self.subTest(numbers=(anode, cathode), name=name):
                    ctx = _rail_ctx([_led("D1")], {"+5V": [("D1", anode, name)], "GND": [("D1", cathode, name)]},
                                    {"+5V", "GND"}, {"+5V": 5.0, "GND": 0})
                    self.assertEqual(_levels(ctx), [(["D1"], "error", "heuristic", False)])

    def test_text_gives_both_ways_round_as_conditions(self):
        f = _lr(self._one("+5V", 5.0, "", ""))[0]
        self.assertIn("If its anode is on the positive side", f["description"])
        self.assertIn("If its cathode is", f["description"])
        self.assertIn("pin numbers against the footprint and the datasheet", f["recommendation"])
        self.assertIn("series current-limiting resistor", f["recommendation"])
        self.assertEqual(f["provenance"]["confidence"], "heuristic")

    def _string(self, d1, d2):
        """+5V -> D1 -> D2 -> GND; each LED is (name of its upper pin, name of its lower pin)."""
        return _rail_ctx([_led("D1"), _led("D2")],
                         {"+5V": [("D1", "2", d1[0])], "NB": [("D1", "1", d1[1]), ("D2", "2", d2[0])],
                          "GND": [("D2", "1", d2[1])]}, {"+5V", "GND"}, {"+5V": 5.0, "GND": 0})

    def test_each_led_of_a_string_is_judged_by_its_own_names(self):
        named, unnamed = ("A", "K"), ("", "")

        def result(d1, d2):
            return sorted((c[0], sev) for c, sev, _, _ in _levels(self._string(d1, d2)))
        self.assertEqual(result(unnamed, unnamed), [("D1", "warning"), ("D2", "warning")])
        self.assertEqual(result(named, unnamed), [("D1", "error"), ("D2", "warning")])
        self.assertEqual(result(unnamed, named), [("D1", "warning"), ("D2", "error")])
        # the LED on the rail is named and reversed: the string conducts nothing
        self.assertEqual(result(("K", "A"), unnamed), [])

    def test_kicad_6_file(self):
        """End to end: a symbol with unnamed (`~`) pins across +5V and GND power symbols, both
        ways round; the same drawing with A / K names."""
        for names, up, want in ((("~", "~"), 0, [("warning", True)]), (("~", "~"), 180, [("warning", True)]),
                                (("K", "A"), 0, []), (("K", "A"), 180, [("error", False)])):
            with self.subTest(names=names, angle=up):
                found = [f for f in _analyze_kicad6(names, up)["findings"] if f.get("rule_id") == "LR-001"]
                self.assertEqual([(f["severity"], "polarity unverified" in f["summary"]) for f in found], want)


def _analyze_kicad6(names, angle):
    """D1 between +5V (left) and GND (right); pin 1 is on the left at angle 0, on the right at 180."""
    def pin(kind, num, name, x, turn):
        return (f'(pin {kind} line (at {x} 0 {turn}) (length 2.54) (name "{name}" (effects (font (size 1 1))))'
                f' (number "{num}" (effects (font (size 1 1)))))')

    def power(name):
        return (f'(symbol "power:{name}" (power) (property "Reference" "#PWR" (at 0 0 0))'
                f' (property "Value" "{name}" (at 0 0 0)) (symbol "{name}_1_1" {pin("power_in", 1, name, 0, 0)}))')

    def placed(lib_id, ref, value, x, turn, n):
        return (f'(symbol (lib_id "{lib_id}") (at {x} 50.8 {turn}) (unit 1) (in_bom yes) (on_board yes) (dnp no)'
                f' (uuid "00000000-0000-0000-0000-00000000000{n}")'
                f' (property "Reference" "{ref}" (at 0 0 0)) (property "Value" "{value}" (at 0 0 0)))')
    text = ('(kicad_sch (version 20231120) (generator "eeschema")'
            ' (uuid "00000000-0000-0000-0000-000000000000") (paper "A4") (lib_symbols'
            ' (symbol "Mine:LED" (property "Reference" "D" (at 0 0 0)) (property "Value" "LED" (at 0 0 0))'
            f' (symbol "LED_1_1" {pin("passive", 1, names[0], -5.08, 0)} {pin("passive", 2, names[1], 5.08, 180)}))'
            f' {power("+5V")} {power("GND")})'
            + placed("Mine:LED", "D1", "LED", 50.8, angle, 1)
            + placed("power:+5V", "#PWR01", "+5V", 45.72, 0, 2)
            + placed("power:GND", "#PWR02", "GND", 55.88, 0, 3) + ")")
    from schematic.pipeline import analyze_schematic
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "t.kicad_sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        with redirect_stderr(StringIO()):
            return analyze_schematic(path)


def _parallel(n, ohms="100", anti=False):
    """+12V -> R1 -> node -> n LEDs -> GND; with anti, one more LED the other way round."""
    leds = [_led(f"D{i}") for i in range(1, n + 1)]
    pins_node = [_p("R1", "2")] + [_p(f"D{i}", "2") for i in range(1, n + 1)]
    pins_gnd = [_p(f"D{i}", "1") for i in range(1, n + 1)]
    if anti:
        leds.append(_led("D9"))
        pins_node.append(_p("D9", "1"))
        pins_gnd.append(_p("D9", "2"))
    return _ctx(leds + [_r("R1", ohms)],
                {"+12V": [_p("R1", "1")], "N0": pins_node, "GND": pins_gnd}, {"+12V", "GND"})


def _separate_sinks(ohms="100"):
    """+12V -> R1 -> node -> D1, D2 -> two different IC sink pins."""
    return _ctx([_led("D1"), _led("D2"), _r("R1", ohms), _IC],
                {"+12V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2"), _p("D2", "2")],
                 "S1": [_p("D1", "1"), _p("U1", "6")], "S2": [_p("D2", "1"), _p("U1", "7")],
                 "GND": [_p("U1", "2")]}, {"+12V", "GND"})


class ParallelStrings(unittest.TestCase):
    def test_two_leds_share_the_resistor_current(self):
        lr = _lr(_parallel(2))
        # (12 V - 2.0 V) / 100 Ohm = 100 mA in R1, 50 mA each
        self.assertEqual(sorted(f["summary"] for f in lr if f["severity"] == "warning"),
                         ["LED D1: current too high (50mA via R1)", "LED D2: current too high (50mA via R1)"])
        # the resistor dissipates 0.1^2 x 100 = 1000 mW, once
        self.assertEqual([f["summary"] for f in lr if f["severity"] == "info"],
                         ["LED resistor R1: power dissipation 1000mW"])

    def test_three_leds_in_parallel_are_under_the_limit(self):
        lr = _lr(_parallel(3))
        self.assertEqual([f["summary"] for f in lr if f["severity"] == "warning"], [])

    def test_anti_parallel_led_keeps_the_full_resistor_current(self):
        lr = _lr(_parallel(1, anti=True))
        self.assertEqual(sorted(f["summary"] for f in lr if f["severity"] == "warning"),
                         ["LED D1: current too high (100mA via R1)",
                          "LED D9: current too high (100mA via R1)"])


class SharedLedNode(unittest.TestCase):
    def test_power_named_led_node_is_not_a_rail(self):
        from detector_helpers import is_led_rail
        self.assertFalse(is_led_rail(_shared_led_node(False), "+5V_LED"))
        ctx = _shared_led_node(False)
        self.assertEqual(_lr(ctx), [])
        e = _audit(ctx, "D1")
        self.assertEqual((e["drive_method"], e["series_resistor"]["ref"]), ("resistor_limited", "R1"))

    def test_power_symbol_rail_feeding_leds_stays_a_rail(self):
        from detector_helpers import is_led_rail
        self.assertTrue(is_led_rail(_shared_led_node(True), "+5V_LED"))


class LedNodeNeedsItsResistor(unittest.TestCase):
    def test_leds_with_a_pull_up_to_a_signal_are_a_rail(self):
        from detector_helpers import is_led_rail
        leds = [_led(f"D{i}") for i in range(1, 4)]
        ctx = _ctx(leds + [_r("R9", "10k")],
                   {"+3V3": [_p(f"D{i}", "2") for i in range(1, 4)] + [_p("R9", "1")],
                    "SIG": [_p("R9", "2")], "GND": [_p(f"D{i}", "1") for i in range(1, 4)]}, {"GND"})
        self.assertTrue(is_led_rail(ctx, "+3V3"))

    def test_leds_alone_on_a_power_named_net_are_a_rail(self):
        from detector_helpers import is_led_rail
        leds = [_led(f"D{i}") for i in range(1, 5)]
        ctx = _ctx(leds, {"+3V3": [_p(f"D{i}", "2") for i in range(1, 5)],
                          "GND": [_p(f"D{i}", "1") for i in range(1, 5)]}, {"GND"})
        self.assertTrue(is_led_rail(ctx, "+3V3"))

    def test_resistor_to_ground_keeps_the_node_an_led_node(self):
        from detector_helpers import is_led_rail
        leds = [_led(f"D{i}") for i in range(1, 4)]
        ctx = _ctx(leds + [_r("R1", "330")],
                   {"VLED": [_p(f"D{i}", "2") for i in range(1, 4)] + [_p("R1", "1")],
                    "GND": [_p(f"D{i}", "1") for i in range(1, 4)] + [_p("R1", "2")]}, {"GND"})
        self.assertFalse(is_led_rail(ctx, "VLED"))


class ChainWalk(unittest.TestCase):
    def test_led_gets_its_own_resistor_not_a_parallel_branchs(self):
        # D1 and D2 share the anode node NODE (driven by U1); D2 has R2 on its cathode.
        ctx = _ctx([_led("D1"), _led("D2"), _r("R2", "330"),
                    {"reference": "U1", "type": "ic", "value": "MCU"}],
                   {"NODE": [_p("D1", "2"), _p("D2", "2"), _p("U1", "1", "output")],
                    "N2": [_p("D2", "1"), _p("R2", "1")],
                    "GND": [_p("D1", "1"), _p("R2", "2")]}, {"GND"})
        e = _audit(ctx, "D1")
        self.assertNotEqual(e["drive_method"], "resistor_limited")
        self.assertEqual(_audit(ctx, "D2")["series_resistor"]["ref"], "R2")

    def test_series_parallel_array_keeps_its_resistor(self):
        # +5V - R1 - N0; D1, D2 on N0; D3 in series after D1, D4 after D2.
        ctx = _ctx([_led(f"D{i}") for i in range(1, 5)] + [_r("R1", "220")],
                   {"+5V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2"), _p("D2", "2")],
                    "N1": [_p("D1", "1"), _p("D3", "2")], "N2": [_p("D2", "1"), _p("D4", "2")],
                    "GND": [_p("D3", "1"), _p("D4", "1")]}, {"+5V", "GND"})
        for d in ("D3", "D4"):
            self.assertEqual(_audit(ctx, d)["series_resistor"]["ref"], "R1", d)

    def test_series_leds_with_a_test_point_keep_the_far_resistor(self):
        tp = {"reference": "TP1", "type": "other", "value": "TestPoint"}
        ctx = _ctx([_led("D1"), _led("D2"), _r("R1", "470"), tp],
                   {"+12V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2")],
                    "N1": [_p("D1", "1"), _p("D2", "2"), _p("TP1", "1")],
                    "GND": [_p("D2", "1")]}, {"+12V", "GND"})
        self.assertEqual(_audit(ctx, "D2")["series_resistor"]["ref"], "R1")


class DriveMethod(unittest.TestCase):
    def test_unparsed_resistor_before_transistor(self):
        ctx = _ctx([_led("D1"), _r("R1", "R"), {"reference": "Q1", "type": "transistor", "value": "2N7002"}],
                   {"+5V": [_p("R1", "1")], "N1": [_p("R1", "2"), _p("D1", "2")],
                    "N2": [_p("D1", "1"), _p("Q1", "3")], "GND": [_p("Q1", "2")]}, {"+5V", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual((e["drive_method"], e.get("issue")), ("resistor_unparsed", "has_resistor_unparsed_value"))

    def test_ic_on_ground_without_a_power_symbol_is_not_the_driver(self):
        # U1 STAT -> LED -> 1k -> GND, U2 on GND; no power symbols anywhere.
        ctx = _ctx([_led("D1"), _r("R1", "1k"), {"reference": "U1", "type": "ic", "value": "CHG"},
                    {"reference": "U2", "type": "ic", "value": "MCU"}],
                   {"STAT": [_p("D1", "2"), _p("U1", "5", "open_collector")],
                    "N1": [_p("D1", "1"), _p("R1", "1")],
                    "GND": [_p("R1", "2"), _p("U2", "8", "power_in")]})
        self.assertEqual(_audit(ctx, "D1").get("driver_source"), "U1")


def _audit_low_side(ohms, ref_type="resistor"):
    r = _r("R1", ohms)
    r["type"] = ref_type
    return _audit(_ctx([_led("D1"), r],
                       {"+5V": [_p("D1", "2")], "N1": [_p("D1", "1"), _p("R1", "1")],
                        "GND": [_p("R1", "2")]}, {"+5V", "GND"}), "D1")


class TypedResistorRead(unittest.TestCase):
    def test_value_with_a_package_suffix_is_read(self):
        for value, ohms in (("1k_0402", 1000), ("330R_0603", 330), ("4k7", 4700)):
            with self.subTest(value=value):
                e = _audit_low_side(value)
                self.assertEqual(e["drive_method"], "resistor_limited")
                self.assertEqual(e["series_resistor"]["ohms"], ohms)

    def test_resistor_network_keeps_the_untyped_read(self):
        e = _audit_low_side("1k_0402", ref_type="resistor_network")
        self.assertEqual(e["drive_method"], "resistor_unparsed")


class LowOhmSeriesResistor(unittest.TestCase):
    def test_three_ohm_series_resistor_limits_an_ir_led(self):
        ctx = _ctx([_led("D3", "IR"), _r("R3", "3")],
                   {"+5V": [_p("D3", "2")], "N1": [_p("D3", "1"), _p("R3", "1")],
                    "GND": [_p("R3", "2")]}, {"+5V", "GND"})
        e = _audit(ctx, "D3")
        self.assertEqual((e["drive_method"], e.get("series_resistor")),
                         ("resistor_limited", {"ref": "R3", "ohms": 3.0}))
        self.assertIsNone(e.get("issue"))

    def test_low_ohm_resistor_beside_an_ic_pin_senses_that_ics_current(self):
        # +12V -> LED -> FB node of an LED driver U1, R3 3R from FB to ground.
        ctx = _ctx([_led("D1"), _r("R3", "3"), {"reference": "U1", "type": "ic", "value": "LED_DRIVER"}],
                   {"+12V": [_p("D1", "2")],
                    "FB": [_p("D1", "1"), _p("R3", "1"), _p("U1", "3", "input")],
                    "GND": [_p("R3", "2"), _p("U1", "2", "power_in")]}, {"+12V", "GND"})
        e = _audit(ctx, "D1")
        self.assertEqual((e["drive_method"], e.get("driver_source"), e.get("series_resistor")),
                         ("ic_direct", "U1", None))

    def test_sub_ohm_resistor_is_not_a_series_resistor(self):
        e = _audit_low_side("0.5")
        self.assertEqual((e["drive_method"], e.get("series_resistor"), e.get("issue")),
                         ("direct_drive", None, "no_current_limiting_resistor"))


def _low_side(value, rail="+5V", ohms="47"):
    return _ctx([_led("D1", value), _r("R1", ohms)],
                {rail: [_p("D1", "2")], "N1": [_p("D1", "1"), _p("R1", "1")],
                 "GND": [_p("R1", "2")]}, {rail, "GND"})


class LedForwardVoltage(unittest.TestCase):
    def test_resistor_check_and_led_audit_read_the_same_vf(self):
        ctx = _low_side("LED_RED")
        # (5 V - 2.0 V red) / 47 Ohm = 63.8 mA in both checks
        self.assertEqual(_audit(ctx, "D1")["estimated_current_mA"], 63.8)
        self.assertEqual([f["summary"] for f in _lr(ctx) if f["severity"] == "warning"],
                         ["LED D1: current too high (64mA via R1)"])

    def test_bare_green_is_the_ingan_nominal(self):
        ctx = _low_side("LED_GREEN")
        # (5 V - 3.2 V) / 47 Ohm = 38.3 mA: under 2 x 20 mA, no over-current warning
        self.assertEqual(_audit(ctx, "D1")["estimated_current_mA"], 38.3)
        self.assertEqual([f for f in _lr(ctx) if f["severity"] == "warning"], [])

    def test_bare_green_keeps_the_gap_floor(self):
        from domain_detectors import audit_led_circuits
        la004 = [f for f in audit_led_circuits(_low_side("LED_GREEN", rail="+1V8"), [])
                 if f.get("rule_id") == "LA-004"]
        self.assertEqual([(f["color"], f["color_vf_floor"]) for f in la004], [("green", 2.1)])

    def test_ir_starts_a_word(self):
        from detector_helpers import led_forward_voltage
        from kicad_core.parts import led_color
        cases = [({"value": "LED_IR", "lib_id": "Device:LED"}, "ir"),
                 ({"value": "IR204A", "lib_id": "LED:IR204A"}, "ir"),
                 ({"value": "IR LED", "lib_id": "Device:LED"}, "ir"),
                 ({"value": "LED", "lib_id": "easyEDA:XYC-IRA3212A25-X4_smaller"}, "ir"),
                 ({"value": "SFH 4556", "lib_id": "LED:IRL81A"}, "ir"),
                 ({"value": "rgbled kira", "lib_id": "Device:LED"}, None),
                 ({"value": "wiring", "lib_id": "Device:LED"}, None),
                 ({"value": "IRQ", "lib_id": "Device:LED"}, None),
                 ({"value": "LED Diode",
                   "lib_id": "test-altium-import:ROOT_0_LED Diode_IRNAS_MPPT LT3652.SchLib"}, None),
                 ({"value": "LED_bidirectional", "lib_id": "Device:LED"}, None),
                 # a library nickname is not part of the part's name
                 ({"value": "SK6812MINI-E", "lib_id": "irex_led:SK6805MINI-E"}, None)]
        for comp, want in cases:
            self.assertEqual(led_color(comp), want, comp["value"])
        self.assertEqual(led_forward_voltage({"value": "LED_IR", "lib_id": "Device:LED"}), 1.2)
        self.assertEqual(led_forward_voltage({"value": "SFH 4556", "lib_id": "LED:IRL81A"}), 1.2)
        self.assertEqual(led_forward_voltage({"value": "rgbled kira", "lib_id": "Device:LED"}), 2.0)


class LedColourWords(unittest.TestCase):
    """The colour is a whole word of the value (then of the symbol name), not a substring."""

    def test_colour_words(self):
        from kicad_core.parts import led_color
        cases = [({"value": "Infrared", "lib_id": "Device:LED"}, "ir"),
                 ({"value": "LED", "lib_id": "LED:LED_Infrared"}, "ir"),
                 ({"value": "Ultraviolet", "lib_id": "Device:LED"}, "uv"),
                 ({"value": "Green", "lib_id": "MyLib:LED_Red_0805"}, "green"),
                 ({"value": "LED", "lib_id": "1-altium-import:root_3_mirrored_LED"}, None),
                 ({"value": "LED", "lib_id": "shared:LED"}, None),
                 ({"value": "Bluetooth", "lib_id": "Device:LED"}, None),
                 ({"value": "Redundant", "lib_id": "Device:LED"}, None),
                 ({"value": "Pump UVLO", "lib_id": "Device:LED"}, None),
                 ({"value": "wiring", "lib_id": "Device:LED"}, None),
                 ({"value": "LTST-C190KRKT", "lib_id": "Device:LED"}, None),
                 ({"value": "0603_WHITE", "lib_id": "Lib:0603_GREEN"}, "white"),
                 ({"value": "LEDRED", "lib_id": "Device:LED"}, "red"),
                 ({"value": "BlueLED", "lib_id": "Device:LED"}, "blue"),
                 ({"value": "PCAmber", "lib_id": "Device:LED"}, "amber"),
                 ({"value": "warmWhite", "lib_id": "Device:LED"}, "white"),
                 ({"value": "greenled", "lib_id": "Device:LED"}, "green"),
                 ({"value": "YellowLED", "lib_id": "Device:LED"}, "yellow"),
                 ({"value": "LED", "lib_id": "Device:LED_0805_Blue"}, "blue"),
                 ({"value": "IR204A", "lib_id": "LED:IR204A"}, "ir"),
                 ({"value": "Yellow-Green", "lib_id": "Device:LED"}, "yellow")]
        for comp, want in cases:
            self.assertEqual(led_color(comp), want, comp)


class AddressableLeds(unittest.TestCase):
    """A WS2812/SK6812/APA102-style LED regulates its own current from its supply pins:
    neither LR-001 nor the LED audit asks it for a series resistor."""

    def _strip(self, ref, value, lib_id):
        # VDD, DOUT, VSS, DIN on a 5 V rail, no resistor anywhere.
        led = {"reference": ref, "type": "led", "value": value, "lib_id": lib_id}
        return _ctx([led], {"+5V": [_p(ref, "1", "power_in")], "DOUT": [_p(ref, "2", "output")],
                            "GND": [_p(ref, "3", "power_in")], "DIN": [_p(ref, "4", "input")]},
                    {"+5V", "GND"})

    def test_addressable_leds_get_no_lr001(self):
        cases = [("SLED1", "SK6803 MINI-E", "BFS9000:LED_SK6803MINI_E"),
                 ("D1", "WS2812B", "LED:WS2812B"),
                 ("LED1", "APA102-2020", "MyLib:APA102"),
                 ("D2", "LED", "LED:SK6812MINI")]
        for ref, value, lib_id in cases:
            self.assertEqual(_lr(self._strip(ref, value, lib_id)), [], value)

    def test_addressable_leds_get_no_led_audit(self):
        from domain_detectors import audit_led_circuits
        ctx = self._strip("SLED1", "SK6803 MINI-E", "BFS9000:LED_SK6803MINI_E")
        self.assertEqual([f for f in audit_led_circuits(ctx, []) if f.get("ref") == "SLED1"], [])

    def test_plain_led_without_a_resistor_keeps_its_error(self):
        ctx = _named_ctx([_led("D1", "RED")], {"+5V": [("D1", "2", "A")], "GND": [("D1", "1", "K")]},
                         {"+5V", "GND"})
        self.assertEqual([f["summary"] for f in _lr(ctx)], ["LED D1: no current-limiting resistor found"])


class RescueDiodes(unittest.TestCase):
    def test_types(self):
        cases = [("LED_driver-rescue:D_Zener", "D_Zener", "diode"),
                 ("kiml-led-smd:0603_RED_KT-0603R", "0603_RED", "led"),
                 ("Device:LED", "LED", "led"),
                 ("LED:IR204A", "IR204A", "led")]
        for lib_id, value, want in cases:
            self.assertEqual(classify_component("D1", lib_id, value), want, lib_id)


class ParallelStringsNeedBothEnds(unittest.TestCase):
    def test_leds_on_separate_driver_pins_each_keep_the_resistor_current(self):
        lr = _lr(_separate_sinks())
        self.assertEqual(sorted(f["summary"] for f in lr if f["severity"] == "warning"),
                         ["LED D1: current too high (100mA via R1)", "LED D2: current too high (100mA via R1)"])

    def test_leds_to_ground_still_share(self):
        lr = _lr(_parallel(2))
        self.assertEqual(sorted(f["summary"] for f in lr if f["severity"] == "warning"),
                         ["LED D1: current too high (50mA via R1)", "LED D2: current too high (50mA via R1)"])

    def test_leds_returning_to_different_grounds_or_rails_share(self):
        for far_a, far_b, rails in (("GND", "AGND", {"+12V", "GND", "AGND"}),
                                    ("+3V3", "+3V3_B", {"+12V", "+3V3", "+3V3_B"})):
            ctx = _ctx([_led("D1"), _led("D2"), _r("R1", "100")],
                       {"+12V": [_p("R1", "1")], "N0": [_p("R1", "2"), _p("D1", "2"), _p("D2", "2")],
                        far_a: [_p("D1", "1")], far_b: [_p("D2", "1")]}, rails)
            self.assertEqual(sorted(f["summary"] for f in _lr(ctx) if f["severity"] == "warning"),
                             ["LED D1: current too high (50mA via R1)", "LED D2: current too high (50mA via R1)"],
                             far_a)


if __name__ == "__main__":
    unittest.main()
