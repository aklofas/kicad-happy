"""A pull-up can be one element of a resistor network. The pin names tell which element a pin belongs
to: R1.1 and R1.2 on a pack, R1 and common on a bussed network. The far net decides what the element
is: a pull-up only when it is a supply, never when it is a signal or open."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

import validation_detectors as vd  # noqa: E402
from detector_helpers import network_far_net  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from signal_detectors import detect_design_observations  # noqa: E402

# (pin number, pin name) in the order of KiCad's Device symbols.
PACK = [("1", "R1.1"), ("2", "R2.1"), ("3", "R3.1"), ("4", "R4.1"),
        ("5", "R4.2"), ("6", "R3.2"), ("7", "R2.2"), ("8", "R1.2")]
BUSSED = [("1", "common"), ("2", "R1"), ("3", "R2"), ("4", "R3"), ("5", "R4")]
BUSSED_SPLIT = [("2", "R1.2"), ("3", "R2.2"), ("4", "R3.2")]
DIVIDERS = [("1", "COM1"), ("2", "R1"), ("3", "R2"), ("4", "COM2")]
RAILS = {"+5V", "+3V3", "GND"}


def ctx_of(sig, parts, pins, driver="bidirectional"):
    """U1 (5 V, an input) and U2 (3.3 V, *driver*) on the net *sig*; *parts* are the resistors and
    networks, *pins* their (reference, number, name, net) rows."""
    comps = [{"reference": "U1", "type": "ic", "value": "CPU5V"},
             {"reference": "U2", "type": "ic", "value": "MCU3V3"}, *parts]
    rows = [("U1", "1", "VCC", "power_in", "+5V"), ("U1", "2", "GND", "power_in", "GND"),
            ("U1", "3", "~{IRQ}", "input", sig), ("U1", "4", "Q", "output", "Q"),
            ("U2", "1", "VDD", "power_in", "+3V3"), ("U2", "2", "GND", "power_in", "GND"),
            ("U2", "3", "PA0", driver, sig)]
    rows += [(r, n, name, "passive", net) for r, n, name, net in pins]
    nets = {}
    for ref, number, name, kind, net in rows:
        nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                              "has_pwr_flag": False, "labels": []})["pins"].append(
            {"component": ref, "pin_number": number, "pin_name": name, "pin_type": kind})
    for c in comps:
        c.update({"lib_id": c.get("lib_id", ""), "footprint": "", "pins": [
            {"number": n, "name": name, "type": k} for r, n, name, k, _ in rows if r == c["reference"]]})
    return build_analysis_context(comps, nets, {}, known_power_rails=RAILS)


def rn(ref="RN1", value="10k", **extra):
    return {"reference": ref, "type": "resistor_network", "value": value, **extra}


def wired(names, nets, ref="RN1"):
    """Rows of network *ref*: each pin on its net in *nets*, or alone on an unnamed one."""
    return [(ref, n, name, nets.get(n, f"__unnamed_{ref}_{n}")) for n, name in names]


def vm001(ctx):
    with patch.object(vd, "get_regulator_features", return_value=None):
        return [(f["severity"], f["summary"]) for f in vd.validate_voltage_levels(ctx) if f["rule_id"] == "VM-001"]


def pull_up(ctx, net="SDA"):
    """(has_pullup, resistor, rail) of the I2C observation on *net*."""
    (o,) = [o for o in detect_design_observations(ctx, {"decoupling_analysis": [], "power_regulators": []})
            if o["category"] == "i2c_bus" and o["net"] == net]
    return o["has_pullup"], o["pullup_resistor"], o["pullup_rail"]


NONE = (False, None, None)


class ElementToASupply(unittest.TestCase):
    def check(self, names, nets, rail="+5V"):
        ctx = ctx_of("SDA", [rn()], wired(names, nets), driver="input")
        self.assertEqual(pull_up(ctx), (True, "RN1", rail))
        self.assertEqual(vd._pull_up_rails(ctx, "SDA"), {rail: float(rail[1])})
        return ctx

    def test_pack_element_either_way_round(self):
        for sig, far in (("3", "6"), ("6", "3")):
            with self.subTest(sig=sig):
                self.check(PACK, {sig: "SDA", far: "+5V"})

    def test_pack_drawn_in_units(self):
        self.check([("2", "R2.1"), ("7", "R2.2")], {"2": "SDA", "7": "+5V"})
        ctx = ctx_of("SDA", [rn(unit=u) for u in (1, 2, 3, 4)], wired(PACK, {"2": "SDA", "7": "+5V", "1": "+5V", "8": "EN"}))
        self.assertEqual(pull_up(ctx), (True, "RN1", "+5V"))

    def test_bussed_network(self):
        for sig in "2345":
            with self.subTest(pin=sig):
                self.check(BUSSED, {"1": "+5V", sig: "SDA"})

    def test_overdriven_input_is_reported(self):
        for names, nets in ((PACK, {"3": "IRQ", "6": "+5V"}), (BUSSED, {"1": "+5V", "4": "IRQ"})):
            ctx = ctx_of("IRQ", [rn()], wired(names, nets))
            self.assertEqual(vm001(ctx), [("error", "Net IRQ: 5.0V / 3.3V domain crossing without level shifter")])

    def test_i2c_bus_held_at_the_lower_rail_is_no_crossing(self):
        # U1 at 5 V on a bus a network pulls up to 3.3 V; left open, U1 drives the bus at 5 V.
        for far, seen in (("+3V3", []), ("OTHER", ["error"])):
            with self.subTest(far=far):
                ctx = ctx_of("SDA", [rn()], wired(PACK, {"3": "SDA", "6": far}))
                next(p for p in ctx.nets["SDA"]["pins"] if p["component"] == "U1").update(
                    pin_name="SDA", pin_type="bidirectional")
                self.assertEqual([severity for severity, _ in vm001(ctx)], seen)

    def test_unfitted_pull_down_does_not_lower_the_level(self):
        pins = wired(PACK, {"1": "SDA", "8": "+5V"}) + wired(PACK, {"1": "SDA", "8": "GND"}, "RN2")
        for extra, level in (({}, 2.5), ({"dnp": True}, 5.0)):
            with self.subTest(extra=extra):
                self.assertEqual(vd._pull_level(ctx_of("SDA", [rn(), rn("RN2", **extra)], pins), "SDA"), level)

    def test_two_elements_of_one_pack_divide_the_level(self):
        ctx = ctx_of("SDA", [rn()], wired(PACK, {"1": "SDA", "8": "+5V", "2": "SDA", "7": "GND"}))
        self.assertEqual(vd._pull_level(ctx, "SDA"), 2.5)
        self.assertEqual(pull_up(ctx), (True, "RN1", "+5V"))


class ElementThatIsNoPullUp(unittest.TestCase):
    def check(self, names, nets):
        # The other elements of the pack go to +5V in most of these: they must not be taken for this one.
        ctx = ctx_of("SDA", [rn()], wired(names, nets))
        self.assertEqual(pull_up(ctx), NONE)
        self.assertEqual(vd._pull_up_rails(ctx, "SDA"), {})
        self.assertEqual(vm001(ctx), [])

    def test_series_element_beside_a_pull_up(self):
        self.check(PACK, {"3": "SDA", "6": "SDA_MCU", "1": "+5V", "2": "+5V", "4": "+5V", "5": "BUSY"})

    def test_element_left_open(self):
        self.check(PACK, {"3": "SDA", "1": "+5V", "8": "EN", "2": "+5V", "7": "RST"})

    def test_far_pin_missing_from_the_symbol(self):
        self.check([("3", "R3.1"), ("1", "R1.1")], {"3": "SDA", "1": "+5V"})

    def test_pull_down(self):
        self.check(PACK, {"3": "SDA", "6": "GND", "1": "+5V"})
        self.check(BUSSED, {"1": "GND", "2": "SDA", "3": "+5V"})

    def test_bussed_network_with_a_signal_or_nothing_on_its_common_pin(self):
        self.check(BUSSED, {"1": "SEG_COM", "2": "SDA", "3": "+5V"})
        self.check(BUSSED, {"2": "SDA", "3": "+5V"})

    def test_net_on_the_common_pin(self):
        self.check(BUSSED, {"1": "SDA", "2": "+5V", "3": "LED"})

    def test_network_of_dividers(self):
        self.check(DIVIDERS, {"1": "+5V", "2": "SDA", "4": "GND"})

    def test_symbol_without_element_names(self):
        for name in ("", "~", None):
            self.check([(n, name) for n, _ in PACK], {"1": "SDA", "8": "+5V", "2": "+5V"})
        self.check([("1", "R1"), ("2", "R2"), ("3", "R2"), ("4", "R1")], {"1": "SDA", "4": "+5V"})

    def test_reference_that_several_networks_share(self):
        # RN? twice, one a series element on SDA and one a pull-up on CS, in either order.
        series, pull = {"3": "SDA", "6": "SDA_MCU"}, {"3": "CS", "6": "VBUS"}
        for a, b in ((series, pull), (pull, series)):
            for unit in (1, None):
                parts = [rn("RN?", unit=unit), rn("RN?", unit=unit)]
                ctx = ctx_of("SDA", parts, wired(PACK, a, "RN?") + wired(PACK, b, "RN?"))
                self.assertEqual(pull_up(ctx), NONE)
                self.assertEqual(vd._pull_up_rails(ctx, "CS"), {})
                self.assertEqual(vm001(ctx), [])


class FarNet(unittest.TestCase):
    def far(self, names, nets, number):
        ctx = ctx_of("SDA", [rn()], wired(names, nets))
        net = ctx.pin_net[("RN1", number)][0]
        pin = next(p for p in ctx.nets[net]["pins"] if (p["component"], p["pin_number"]) == ("RN1", number))
        return network_far_net(ctx, pin)

    def test_every_element_of_a_pack(self):
        nets = {n: f"N{n}" for n, _ in PACK}
        self.assertEqual([self.far(PACK, nets, n) for n, _ in PACK],
                         ["N8", "N7", "N6", "N5", "N4", "N3", "N2", "N1"])

    def test_every_element_of_a_bussed_network(self):
        nets = {n: f"N{n}" for n, _ in BUSSED}
        self.assertEqual([self.far(BUSSED, nets, n) for n, _ in BUSSED], [None, "N1", "N1", "N1", "N1"])

    def test_limit_bussed_network_drawn_in_units(self):
        # Its shared pin is named R1.1 or R1. R1.1 gives the first element only, R1 none.
        for shared, seen in (("R1.1", ["N2", "N1", None, None]), ("R1", [None] * 4)):
            with self.subTest(shared=shared):
                names = [("1", shared), *BUSSED_SPLIT]
                nets = {n: f"N{n}" for n, _ in names}
                self.assertEqual([self.far(names, nets, n) for n, _ in names], seen)


class PlainResistor(unittest.TestCase):
    def test_reads_as_before(self):
        r = {"reference": "R1", "type": "resistor", "value": "10k"}
        for far, seen in (("+5V", (True, "R1", "+5V")), ("SDA_MCU", NONE), ("GND", NONE)):
            with self.subTest(far=far):
                ctx = ctx_of("SDA", [r], [("R1", "1", "~", "SDA"), ("R1", "2", "~", far)])
                self.assertEqual(pull_up(ctx), seen)


if __name__ == "__main__":
    unittest.main()
