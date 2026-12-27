"""Debug connectors whose pins have no name are matched by their nets, up to 40 connected pins."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

SWD = ["+3V3", "SWDIO", "GND", "SWCLK", "NRST"]
JTAG = ["TCK", "GND", "TDO", "+3V3", "TMS", "TDI"]


def interfaces(connectors, ic_nets=(), marked=()):
    """*connectors*: ``[(ref, value, [(number, name, type, net), ...]), ...]``. *ic_nets*: nets with a
    pin of U1. *marked*: nets with a no-connect flag. A connector's own ``pins`` list is empty, as
    in many files; its pins are known from the nets."""
    nets, comps = {}, []

    def add(ref, number, name, pin_type, net):
        nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": net in marked,
                              "has_pwr_flag": False, "labels": []})["pins"].append(
            dict(component=ref, pin_number=number, pin_name=name, pin_type=pin_type))

    for ref, value, pins in connectors:
        comps.append({"reference": ref, "type": "connector", "value": value, "lib_id": "",
                      "footprint": "", "unit": 1, "pins": []})
        for pin in pins:
            add(ref, *pin)
    if ic_nets:
        comps.append({"reference": "U1", "type": "ic", "value": "STM32F103", "lib_id": "",
                      "footprint": "", "unit": 1, "pins": []})
        for i, net in enumerate(ic_nets, 1):
            add("U1", str(i), f"P{i}", "bidirectional", net)
    return dd.detect_debug_interfaces(build_analysis_context(comps, nets, {}, known_power_rails={"+3V3", "GND"}))


def unnamed(nets, first=1):
    return [(str(i), "", "passive", net) for i, net in enumerate(nets, first)]


def named(nets, first=1):
    return [(str(i), f"Pin_{i}", "passive", net) for i, net in enumerate(nets, first)]


def io(n):
    return [f"D{i}" for i in range(n)]


def open_pins(n, first):
    """*n* pins wired to nothing, each alone on a net without a name."""
    return unnamed([f"__unnamed_{i}" for i in range(n)], first)


def found(record):
    return {k: v["net"] for k, v in record["pins_found"].items()}


class PinsWithoutNames(unittest.TestCase):

    def one(self, pins, value="Conn", **kw):
        records = interfaces([("J1", value, pins)], **kw)
        self.assertEqual(len(records), 1, records)
        return records[0]

    def none(self, pins, value="Conn", **kw):
        self.assertEqual(interfaces([("J1", value, pins)], **kw), [])

    def test_swd_header(self):
        r = self.one(unnamed(SWD), ic_nets=["SWDIO", "SWCLK", "NRST"])
        self.assertEqual((r["interface_type"], r["status"], r["missing_pins"], r["target_ic"]),
                         ("swd", "pass", [], "U1"))
        self.assertEqual(found(r), {"SWDIO": "SWDIO", "SWCLK": "SWCLK", "nRESET": "NRST"})

    def test_jtag_header(self):
        r = self.one(unnamed(JTAG), "AVR-JTAG-10", ic_nets=["TCK", "TDO", "TMS", "TDI"])
        self.assertEqual((r["interface_type"], r["status"], r["missing_pins"], r["target_ic"]),
                         ("jtag", "pass", [], "U1"))
        self.assertEqual(found(r), {k: k for k in ("TCK", "TMS", "TDI", "TDO")})

    def test_line_that_is_not_wired_stays_missing(self):
        r = self.one(unnamed(["+3V3", "GND", "SWCLK"]), "TC2030_SWD")
        self.assertEqual((r["status"], r["missing_pins"]), ("incomplete", ["SWDIO"]))

    def test_same_result_as_with_generic_pin_names(self):
        for nets in (SWD, JTAG, [*io(30), *SWD], ["+3V3", "GND", "UART_TX", "UART_RX"]):
            with self.subTest(nets=nets):
                self.assertEqual(interfaces([("J1", "Conn", unnamed(nets))]),
                                 interfaces([("J1", "Conn", named(nets))]))

    def test_unnamed_pins_that_share_a_net(self):
        r = self.one(unnamed(["GND", "TCK", "GND", "TCK", "TMS", "TDI", "TDO"]))
        self.assertEqual((r["interface_type"], r["status"]), ("jtag", "pass"))
        self.assertEqual(found(r), {k: k for k in ("TCK", "TMS", "TDI", "TDO")})

    def test_headers_without_debug_lines(self):
        self.none(unnamed(["+3V3", "GND", "UART_TX", "UART_RX", "NRST"]))
        self.none(unnamed(["+3V3", "GND", *io(38)]))
        self.none(unnamed(["GND", "SWDIO"]))
        self.none(unnamed(["GND", "TCK", "TMS"]))

    def test_a_pin_name_comes_before_the_net_of_an_unnamed_pin(self):
        r = self.one([("1", "", "passive", "SWDIO_LED"), ("2", "SWDIO", "passive", "PA13"),
                      ("3", "SWCLK", "passive", "PA14"), ("4", "", "passive", "BURST"),
                      ("5", "Pin_5", "passive", "RST_N")])
        self.assertEqual(found(r), {"SWDIO": "PA13", "SWCLK": "PA14", "nRESET": "RST_N"})

    def test_named_and_unnamed_pins_together(self):
        r = self.one([("1", "SWDIO", "passive", "PA13"), ("2", "", "passive", "SWCLK")])
        self.assertEqual((r["status"], found(r)), ("pass", {"SWDIO": "PA13", "SWCLK": "SWCLK"}))

    def test_pins_that_share_a_name_are_read_as_before(self):
        self.none([("1", "IO", "passive", "SWDIO"), ("2", "IO", "passive", "SWCLK")])

    def test_no_connect_pins_are_no_debug_lines(self):
        for kind in ("no_connect", "unconnected"):
            with self.subTest(kind=kind):
                self.none([("1", "", "passive", "SWCLK"), ("2", "", kind, "SWDIO")])
        self.none(unnamed(["SWCLK", "SWDIO"]), marked={"SWDIO"})


class ConnectedPinLimit(unittest.TestCase):

    def records(self, pins, **kw):
        return interfaces([("J1", "Conn", pins)], **kw)

    def test_forty_connected_pins(self):
        self.assertEqual(len(self.records(unnamed([*SWD, *io(35)]))), 1)

    def test_forty_one_connected_pins(self):
        self.assertEqual(self.records(unnamed([*SWD, *io(36)])), [])
        self.assertEqual(self.records(unnamed([*JTAG, *io(35)])), [])

    def test_pins_on_one_net_count_each(self):
        self.assertEqual(self.records(unnamed([*SWD, *["GND"] * 36])), [])

    def test_sixty_pin_symbol_with_forty_connected(self):
        pins = unnamed([*SWD, *io(35)])
        self.assertEqual(len(self.records(pins + open_pins(20, 41))), 1)
        nc = [(str(i), "", "no_connect", f"__unnamed_{i}") for i in range(41, 61)]
        self.assertEqual(len(self.records(pins + nc)), 1)
        marked = unnamed([f"__unnamed_{i}" for i in range(20)], 41)
        self.assertEqual(len(self.records(pins + marked, marked={n for *_, n in marked})), 1)

    def test_sixty_pin_symbol_with_forty_one_connected(self):
        self.assertEqual(self.records(unnamed([*SWD, *io(36)]) + open_pins(19, 42)), [])

    def test_unnamed_net_with_two_pins_is_connected(self):
        pins = unnamed([*SWD, *io(35), "__unnamed_0"])
        self.assertEqual(self.records(pins, ic_nets=["__unnamed_0"]), [])

    def test_named_pins_count_too(self):
        self.assertEqual(len(self.records(unnamed(SWD) + named(io(35), 6))), 1)
        self.assertEqual(self.records(unnamed(SWD) + named(io(36), 6)), [])

    def test_large_connector_with_pin_names_is_read_as_before(self):
        r = self.records(named([*SWD, *io(55)]))
        self.assertEqual([(x["interface_type"], x["status"]) for x in r], [("swd", "pass")])

    def test_large_connector_called_a_debug_port_is_read_as_before(self):
        r = interfaces([("J1", "SWD", unnamed([*SWD, *io(36)]))])
        self.assertEqual([(x["status"], x["pins_found"]) for x in r], [("incomplete", {})])

    def test_each_connector_has_its_own_count(self):
        r = interfaces([("J1", "Conn", unnamed([*SWD, *io(60)])), ("J2", "Conn", unnamed(SWD))])
        self.assertEqual([x["connector_ref"] for x in r], ["J2"])


if __name__ == "__main__":
    unittest.main()
