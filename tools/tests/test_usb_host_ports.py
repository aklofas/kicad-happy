"""A USB host port loads the rail that supplies it: which connectors are host ports, the rail the
load lands on, and the checks that must not take it for a steady load of the board."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "emc" / "scripts"))

from analyze_thermal import _estimate_all_power_dissipation  # noqa: E402
from cross_analysis import check_connector_current, check_trace_width_power  # noqa: E402
from emc_formulas import build_power_tree  # noqa: E402
from kicad_core.pdn import on_board_load_mA  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic.system_analyses import analyze_power_budget, analyze_usb_compliance  # noqa: E402

BUCK = {"ref": "U9", "value": "TPS5430", "topology": "switching", "input_rail": "+12V", "output_rail": "+5V"}
TYPE_A = ("connector", "USB_A", "Connector:USB_A")
FUSE = ("fuse", "500mA", "Device:Polyfuse")
BEAD = ("ferrite_bead", "600R", "Device:FerriteBead")
MICRO_B = ("connector", "USB_B_Micro", "Connector:USB_B_Micro")


def _a_port(vbus, **more):
    pins = {"1:VBUS": vbus, "2:D-": "DM", "3:D+": "DP", "4:GND": "GND"}
    pins.update(more)
    return (*TYPE_A, pins)


def _c_port(vbus, cc="Rp", value="USB_C_Receptacle"):
    """(connector, its CC resistors)"""
    ohms, far = ("56k", vbus) if cc == "Rp" else ("5.1k", "GND")
    parts = {"J1": ("connector", value, "Connector:USB_C_Receptacle",
                    {"A4:VBUS": vbus, "A5:CC1": "CC1", "B5:CC2": "CC2", "A6:D+": "DP", "A7:D-": "DM", "A1:GND": "GND"})}
    if cc:
        parts.update({"R1": ("resistor", ohms, "Device:R", {"1:~": "CC1", "2:~": far}),
                      "R2": ("resistor", ohms, "Device:R", {"1:~": "CC2", "2:~": far})})
    return parts


def _switch(value, out, mpn="", vin="+5V", **pins):
    return ("ic", value, "Power_Management:" + value, dict({"1:IN": vin, "2:OUT": out, "3:GND": "GND"}, **pins))


def _run(*args, **kwargs):
    """(power budget rails, USB findings)"""
    budget, usb = _analyze(*args, **kwargs)
    return budget.get("rails", {}), usb.get("findings", [])


def _analyze(parts, regs=(BUCK,), rails=("+5V", "+12V", "VBUS", "GND"), dnp=(), pin_types=None):
    """(power budget, USB checks) of *parts*: ref -> (type, value, lib_id, {"number:name": net})."""
    parts = dict(parts, U9=("ic", "TPS5430", "Regulator_Switching:TPS5430", {"1:VIN": "+12V", "2:PH": "SW"}))
    comps, nets = [], {}
    for ref, (kind, value, lib, pins) in parts.items():
        comps.append({"reference": ref, "type": kind, "value": value, "lib_id": lib, "footprint": "", "mpn": "",
                      "description": "", "keywords": "", "properties": {}, "dnp": ref in dnp, "on_board": True,
                      "pins": [dict(zip(("number", "name"), p.split(":")), type="passive") for p in pins]})
        for pin, net in pins.items():
            num, name = pin.split(":")
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False, "labels": []})[
                "pins"].append({"component": ref, "pin_number": num, "pin_name": name,
                         "pin_type": (pin_types or {}).get((ref, num), "passive")})
    ctx = build_analysis_context(comps, nets, {}, known_power_rails=set(rails))
    signal = {"power_regulators": list(regs)}
    usb = analyze_usb_compliance(ctx, signal)
    return analyze_power_budget(ctx, signal, usb), usb


def _ports(*args, **kwargs):
    """{(rail, connector): mA} of every host-port load in the budget."""
    return {(rail, load["ref"]): load["estimated_mA"] for rail, info in _run(*args, **kwargs)[0].items()
            for load in info.get("other_loads", []) if load["type"] == "connector"}


class HostPortLoad(unittest.TestCase):
    def test_type_a_behind_a_fuse_loads_the_regulated_rail_once(self):
        rails, _ = _run({"J1": _a_port("VBUS"), "F1": (*FUSE, {"1:~": "+5V", "2:~": "VBUS"})})
        self.assertEqual(rails["+5V"]["other_loads"],
                         [{"ref": "J1", "value": "USB_A", "type": "connector", "estimated_mA": 500}])
        self.assertEqual(rails["+5V"]["estimated_load_mA"], 500)
        self.assertNotIn("VBUS", rails)

    def test_connected_superspeed_pins_make_it_900(self):
        ss = {"5:SSRX-": "RXN", "6:SSRX+": "RXP"}
        hub = ("ic", "USB_HUB", "Lib:HUB", {"1:RXN": "RXN", "2:RXP": "RXP"})
        self.assertEqual(_ports({"J1": _a_port("+5V", **ss), "U1": hub}), {("+5V", "J1"): 900})
        self.assertEqual(_ports({"J1": _a_port("+5V", **ss)}), {("+5V", "J1"): 500})
        self.assertEqual(_ports({"J1": _a_port("+5V", **{"5:SSRX-": "GND", "6:SSRX+": "GND"})}), {("+5V", "J1"): 500})

    def test_type_c_source_is_a_host_port(self):
        self.assertEqual(_ports(_c_port("+5V")), {("+5V", "J1"): 500})

    def test_stacked_type_a_counts_a_port_per_vbus_pin(self):
        pins = {"1:VBUS1": "+5V", "5:VBUS2": "+5V", "4:GND": "GND"}
        self.assertEqual(_ports({"J1": ("connector", "USB_A_Stacked", "Connector:USB_A_Stacked", pins)}),
                         {("+5V", "J1"): 1000})

    def test_hub_ports_each_load_the_shared_rail(self):
        parts = {f"J{i}": _a_port(f"VBUS{i}") for i in (1, 2, 3)}
        parts.update({f"F{i}": (*FUSE, {"1:~": "+5V", "2:~": f"VBUS{i}"}) for i in (1, 2, 3)})
        self.assertEqual(_ports(parts), {("+5V", f"J{i}"): 500 for i in (1, 2, 3)})


def _part(kind, a, b):
    return (*kind, {"1:~": a, "2:~": b})


def _diode(cathode, anode):
    return ("diode", "SS54", "Device:D_Schottky", {"1:K": cathode, "2:A": anode})


def _micro_b(vbus):
    return (*MICRO_B, {"1:VBUS": vbus, "5:GND": "GND"})


def _c_in(vbus):
    return ("connector", "USB_C_Receptacle", "Connector:USB_C_Receptacle", {"A4:VBUS": vbus})


def _two_c_ports(vbus):
    """Two Type-C sources on one VBUS net."""
    parts = {}
    for n in "12":
        own = {"R1": f"R{n}1", "R2": f"R{n}2", "J1": f"J{n}"}
        for ref, (*what, pins) in _c_port(vbus).items():
            parts[own[ref]] = (*what, {k: v + n if v.startswith("CC") else v for k, v in pins.items()})
    return parts


def _ldo(vin, vout="+3V3"):
    return {"ref": "U8", "value": "AMS1117", "topology": "LDO", "input_rail": vin, "output_rail": vout}


class RailOfThePort(unittest.TestCase):
    """Every shape a port's supply can take, and the net its load lands on (None: not counted)."""
    RAILS = ("+5V", "+5VA", "+5V_SYS", "+5V_EXT", "+3V3", "+12V", "VBUS", "VBUS_OUT", "GND")
    A_5V = {"J1": _a_port("+5V"), "J9": _micro_b("+5V")}
    A_VBUS = {"J1": _a_port("VBUS"), "J9": _micro_b("+5V")}
    ON_5V, ON_VBUS = (A_5V, _c_port("+5V")), (A_VBUS, _c_port("VBUS"))
    LDO = ("ic", "AMS1117", "Regulator_Linear:AMS1117", {"3:VI": "+5V", "2:VO": "+3V3"})

    # (shape, the port as Type-A and as Type-C source, or one of them; other parts; regulators; rail)
    SHAPES = [
        ("on the rail, a bead to a filtered rail", ON_5V, {"FB1": _part(BEAD, "+5V", "+5VA")}, (), "+5V"),
        ("on the rail, a bead to an unnamed net", ON_5V, {"FB1": _part(BEAD, "+5V", "Net-X")}, (), "+5V"),
        ("on the rail, a bead to VBUS", ON_5V, {"FB1": _part(BEAD, "+5V", "VBUS")}, (), "+5V"),
        ("on the rail, two beads", ON_5V,
         {"FB1": _part(BEAD, "+5V", "+5VA"), "FB2": _part(BEAD, "+5V", "Net-X")}, (), "+5V"),
        ("on the rail, a fuse to a filtered rail", ON_5V, {"F1": _part(FUSE, "+5V", "+5VA")}, (), "+5V"),
        ("on the rail, a fuse to an unnamed net", ON_5V, {"F1": _part(FUSE, "+5V", "Net-X")}, (), "+5V"),
        ("on the rail, a fuse to VBUS", ON_5V, {"F1": _part(FUSE, "+5V", "VBUS")}, (), "+5V"),
        ("on the rail, an IC on it, any name", (_c_port("+5V_SYS"),),
         {"U1": ("ic", "HUB", "Lib:HUB", {"1:VCC": "+5V_SYS"}), "F1": _part(FUSE, "+5V_SYS", "VBUS")}, (), "+5V_SYS"),
        ("a bead from a regulator output", ({"J1": _a_port("+5V")}, _c_port("+5V")),
         {"FB1": _part(BEAD, "+5V", "VOUT")}, (dict(BUCK, output_rail="VOUT"),), "VOUT"),
        ("a bead from a switch", ON_VBUS,
         {"FB1": _part(BEAD, "VBUS", "Net-SW"), "U1": _switch("TPS2561", "Net-SW")}, (), "+5V"),
        ("a bead from a switch beside a bead to an unnamed net", ON_VBUS,
         {"FB1": _part(BEAD, "VBUS", "Net-SW"), "FB2": _part(BEAD, "VBUS", "Net-X"),
          "U1": _switch("TPS2561", "Net-SW")}, (), "+5V"),
        ("behind a fuse, a bead from a regulator output to that rail", ON_VBUS,
         {"F1": _part(FUSE, "+5V", "VBUS"), "FB1": _part(BEAD, "+5V", "VOUT")},
         (dict(BUCK, output_rail="VOUT"),), "VOUT"),
        ("behind a fuse, a switch that feeds that rail", ON_VBUS,
         {"F1": _part(FUSE, "+5V", "VBUS"), "U1": _switch("TPS2561", "+5V", vin="+5V_EXT")}, (), "+5V_EXT"),
        ("behind a diode whose anode net has no name", (_c_port("VBUS"),),
         {"D1": _diode("VBUS", "Net-X"), "F1": _part(FUSE, "+5V", "Net-X")}, (BUCK,), "VBUS"),
        ("behind a diode whose anode net has no name", ({"J1": _a_port("VBUS")},),
         {"D1": _diode("VBUS", "Net-X"), "F1": _part(FUSE, "+5V", "Net-X")}, (BUCK,), None),
        ("behind a switch", ON_VBUS, {"U1": _switch("TPS2561", "VBUS")}, (), "+5V"),
        ("behind a fuse", ON_VBUS, {"F1": _part(FUSE, "+5V", "VBUS")}, (), "+5V"),
        ("behind a series diode", ON_VBUS, {"D1": _diode("VBUS", "+5V")}, (), "+5V"),
        ("behind two diodes that share the load", (_c_port("VBUS"),),
         {"D1": _diode("VBUS", "+5V"), "D2": _diode("VBUS", "+5V_EXT")}, (), "VBUS"),
        ("on a rail fed by the USB input through a diode", ({"J1": _a_port("VBUS")},),
         {"J3": _c_in("Net-IN"), "D1": _diode("VBUS", "Net-IN")}, (), "VBUS"),
        ("a clamp diode from a data line", (_c_port("VBUS"),), {"D1": _diode("VBUS", "DP")}, (), "VBUS"),
        ("a clamp diode from a data line, a regulator elsewhere", (_c_port("VBUS"),),
         {"D1": _diode("VBUS", "DP")}, (BUCK,), "VBUS"),
        ("behind a fuse, an IC senses VBUS", ON_VBUS,
         {"F1": _part(FUSE, "+5V", "VBUS"), "U1": ("ic", "STM32", "Lib:STM32", {"1:VBUS": "VBUS"})}, (), "+5V"),
        ("two source ports behind one fuse", (_two_c_ports("VBUS_OUT"),),
         {"F1": _part(FUSE, "+5V", "VBUS_OUT")}, (), "+5V"),
        ("two source ports behind one switch", (_two_c_ports("VBUS_OUT"),),
         {"U1": _switch("TPS2561", "VBUS_OUT")}, (), "+5V"),
        ("a source port, a regulator's bypass diode", (_c_port("+5V"),),
         {"U8": LDO, "D1": _diode("+5V", "+3V3")}, (_ldo("+5V"),), "+5V"),
        ("a fuse to an unnamed net", (_c_port("VBUS"),), {"F1": _part(FUSE, "VBUS", "Net-X")}, (), "VBUS"),
        ("no named net on the way", (_c_port("Net-Y"),), {"F1": _part(FUSE, "Net-Y", "Net-X")}, (), None),
        ("a power input, a diode to the rail", ({"J1": _a_port("VBUS")},),
         {"D1": _diode("+5V", "VBUS")}, (_ldo("+5V"),), None),
        ("a power input, a diode to a regulator's output rail", ({"J1": _a_port("VBUS")},),
         {"D1": _diode("+5V", "VBUS")}, (BUCK,), None),
        ("a power input on +5V, a regulator's bypass diode", ({"J1": _a_port("+5V")},),
         {"U8": LDO, "D1": _diode("+5V", "+3V3")}, (_ldo("+5V"),), None),
        ("a power input on VBUS, a regulator's bypass diode", ({"J1": _a_port("VBUS")},),
         {"U8": (*LDO[:3], {"3:VI": "VBUS", "2:VO": "+3V3"}), "D1": _diode("VBUS", "+3V3")}, (_ldo("VBUS"),), None),
        ("a power input, a bypass diode of a regulator that is not recognised", ({"J1": _a_port("VBUS")},),
         {"U8": (*LDO[:3], {"3:VCC": "VBUS", "2:VO": "+3V3"}), "D1": _diode("VBUS", "+3V3"),
          "J9": _micro_b("+3V3")}, (), None),
        ("a power input, a bypass diode around two regulators", ({"J1": _a_port("VBUS")},),
         {"D1": _diode("VBUS", "+3V3")}, (_ldo("VBUS", "+5VA"), _ldo("+5VA")), None),
        ("VBUS drawn onto the connector's own ground pin", ({"J1": _a_port("+5V", **{"4:GND": "+5V"})},),
         {}, (BUCK,), None),
        ("VBUS drawn onto the connector's own data pins", ({"J1": _a_port("+5V", **{"3:D+": "+5V"})},),
         {}, (BUCK,), None),
    ]
    PIN_TYPES = {("U1", "1"): "power_in", ("U8", "3"): "power_in", ("U8", "2"): "power_out"}

    def test_every_shape(self):
        for shape, ports, parts, regs, rail in self.SHAPES:
            for port in ports:
                with self.subTest(shape + ", " + port["J1"][1]):
                    rails, found = _run(dict(port, **parts), regs=regs, rails=self.RAILS, pin_types=self.PIN_TYPES)
                    sources = [ref for ref in ("J1", "J2") if ref in port]
                    self.assertEqual({(name, load["ref"]): load["estimated_mA"] for name, info in rails.items()
                                      for load in info.get("other_loads", []) if load["type"] == "connector"},
                                     {(rail, ref): 500 for ref in sources} if rail else {})
                    if rail is None and "USB_A" in port["J1"][1]:
                        self.assertFalse([f for f in found if "host port J1" in f["description"]])

    def test_regulator_heat_with_a_port_is_worded_as_a_maximum(self):
        ldo = dict(BUCK, topology="LDO", estimated_vout=5.0)
        ic = ("ic", "ESP32", "Lib:ESP32", {"1:VCC": "+5V"})
        for parts, text in (({"J1": _a_port("+5V")}, "dissipates up to 3500 mW (7.0V drop x 500 mA, with every USB port"),
                            ({"U1": ic}, "dissipates ~")):
            with self.subTest(text):
                [seen] = _analyze(parts, regs=(ldo,))[0]["observations"]
                self.assertIn(text, seen)


class PowerSwitch(unittest.TestCase):
    def test_ports_behind_one_switch_share_its_limit(self):
        parts = {"U1": _switch("TPS2065C", "VBUS"), "J1": _a_port("VBUS"), "J2": _a_port("VBUS")}
        self.assertEqual(_ports(parts), {("+5V", "J1"): 500, ("+5V", "J2"): 500})
        del parts["J2"]
        self.assertEqual(_ports(parts), {("+5V", "J1"): 1000})

    def test_limit_set_by_a_resistor(self):
        for value, ohms, limit in (("AP22615", "6.8k", 1000), ("AP22652", "20k", 1286), ("AP22652", "10k", 2100)):
            with self.subTest(value + " " + ohms):
                parts = {"U1": _switch(value, "VBUS", **{"4:ILIM": "SET"}), "J1": _a_port("VBUS"),
                         "R9": ("resistor", ohms, "Device:R", {"1:~": "SET", "2:~": "GND"})}
                self.assertEqual(_ports(parts), {("+5V", "J1"): limit})

    def test_switch_of_unknown_limit_takes_the_port_value(self):
        self.assertEqual(_ports({"U1": _switch("TPS2561", "VBUS"), "J1": _a_port("VBUS")}), {("+5V", "J1"): 500})

    def test_switch_read_as_a_regulator_still_loads_its_input_rail(self):
        as_ldo = {"ref": "U1", "value": "TPS2552", "topology": "LDO", "input_rail": "+5V", "output_rail": "VBUS"}
        self.assertEqual(_ports({"U1": _switch("TPS2552", "VBUS"), "J1": _a_port("VBUS")}, regs=(BUCK, as_ldo)),
                         {("+5V", "J1"): 500})

    def test_filter_beyond_the_input_rail_does_not_take_the_load(self):
        parts = {"U1": _switch("TPS2051B", "VBUS", vin="+5V_IN"), "J1": _a_port("VBUS"),
                 "FB1": ("ferrite_bead", "330R", "Device:FerriteBead", {"1:~": "+5V_IN", "2:~": "+5V_AUDIO"})}
        self.assertEqual(_ports(parts, rails=("+5V_IN", "+5V_AUDIO", "+5V", "VBUS", "GND")), {("+5V_IN", "J1"): 500})


class NotAHostPort(unittest.TestCase):
    def test_device_and_dual_role_ports(self):
        for value in ("USB_B", "USB_B_Micro", "USB_B_Mini", "USB_AB_Micro", "USB_OTG", "USB_A_Plug", "USB_A_Male"):
            with self.subTest(value):
                pins = _a_port("+5V")[3]
                self.assertEqual(_ports({"J1": ("connector", value, "Connector:" + value, pins)}), {})

    def test_type_c_sink_dual_role_and_unterminated(self):
        self.assertEqual(_ports(_c_port("+5V", cc="Rd")), {})
        self.assertEqual(_ports(_c_port("+5V", cc=None)), {})
        dual = dict(_c_port("+5V", cc=None),
                    U1=("ic", "FUSB302BMPX", "Interface_USB:FUSB302BMPX", {"1:CC1": "CC1", "2:CC2": "CC2"}))
        self.assertEqual(_ports(dual), {})

    def test_type_a_as_the_power_input(self):
        ldo = {"ref": "U9", "value": "AMS1117", "topology": "LDO", "input_rail": "VBUS", "output_rail": "+3V3"}
        self.assertEqual(_ports({"J1": _a_port("VBUS")}, regs=(ldo,)), {})
        fused = {"J1": _a_port("VBUS"), "F1": (*FUSE, {"1:~": "VBUS", "2:~": "+5V"})}
        self.assertEqual(_ports(fused, regs=()), {})

    def test_type_a_fed_from_the_upstream_usb_connector(self):
        up = ("connector", "USB_B_Micro", "Connector:USB_B_Micro", {"1:VBUS": "VBUS", "5:GND": "GND"})
        self.assertEqual(_ports({"J1": _a_port("VBUS"), "J2": up}, regs=()), {("VBUS", "J1"): 500})

    def test_debug_and_uart_headers_named_usb(self):
        for value, pins in (("USB", {"1:Pin_1": "+5V", "2:Pin_2": "RX"}), ("USB_UART", {"1:VCC": "+5V", "2:TX": "TX"}),
                            ("USB_A", {"1:Pin_1": "+5V", "2:Pin_2": "DM"})):
            with self.subTest(value):
                self.assertEqual(_ports({"J1": ("connector", value, "Connector:Conn_01x02", pins)}), {})

    def test_connector_that_is_not_fitted(self):
        self.assertEqual(_ports({"J1": _a_port("+5V")}, dnp=("J1",)), {})

    def test_type_c_source_on_a_rail_from_off_the_board(self):
        header = ("connector", "PWR", "Connector:Conn_01x02", {"1:Pin_1": "+5V", "2:Pin_2": "GND"})
        self.assertEqual(_ports(dict(_c_port("+5V"), J9=header), regs=()), {("+5V", "J1"): 500})
        self.assertEqual(_ports({"J1": _a_port("+5V"), "J9": header}, regs=()), {})


class VbusCapacitorAdvice(unittest.TestCase):
    def _text(self, parts, rule, **kwargs):
        return [f["description"] + f["recommendation"] for f in _run(parts, **kwargs)[1] if f["rule_id"] == rule]

    def test_worded_for_a_host_port(self):
        fuse = {"F1": (*FUSE, {"1:~": "+5V", "2:~": "VBUS"})}
        [text] = self._text(dict(fuse, J1=_a_port("VBUS")), "UC-001")
        self.assertIn("120uF", text)
        small = {"C1": ("capacitor", "100nF", "Device:C", {"1:~": "VBUS", "2:~": "GND"})}
        [text] = self._text(dict(fuse, J1=_a_port("VBUS"), **small), "UC-004")
        self.assertIn("120uF", text)

    def test_unchanged_on_a_device_port(self):
        device = ("connector", "USB_B_Micro", "Connector:USB_B_Micro", _a_port("VBUS")[3])
        [text] = self._text({"J1": device}, "UC-001")
        self.assertIn("Add bulk (>=1uF) + 100nF", text)

    def test_type_c_source_is_not_called_a_host(self):
        [text] = self._text(_c_port("+5V"), "UC-001")
        self.assertIn("USB-C source port J1", text)
        self.assertNotIn("host port", text)


class OnBoardLoad(unittest.TestCase):
    """A port's figure is the most it may supply, so the checks of the board's own current leave it out."""
    LED = {"ref": "D1", "type": "led", "estimated_mA": 5.3}
    PORT = {"ref": "J1", "value": "USB_A", "type": "connector", "estimated_mA": 937}

    def _sch(self, port):
        ics = [{"ref": "U1", "value": "X", "estimated_mA": 200}]
        other = [self.LED] + ([self.PORT] if port else [])
        rail = {"ic_count": 1, "ics": ics, "other_loads": other,
                "estimated_load_mA": 200 + sum(o["estimated_mA"] for o in other)}
        reg = {"detector": "detect_power_regulators", "ref": "U9", "value": "AMS1117", "topology": "LDO",
               "input_rail": "+12V", "output_rail": "+5V", "estimated_vout": 5.0,
               "power_dissipation": {"vin_estimated_V": 12.0, "vout_V": 5.0, "dropout_V": 7.0, "estimated_pdiss_W": 1.0}}
        return {"findings": [reg], "power_budget": {"rails": {"+5V": rail}},
                "components": [{"reference": "J2", "type": "connector", "value": "PWR"}]}

    def test_load_without_the_port_is_the_same_number(self):
        with_port, without = [self._sch(p)["power_budget"]["rails"]["+5V"] for p in (True, False)]
        self.assertGreater(with_port["estimated_load_mA"], without["estimated_load_mA"])
        self.assertEqual(on_board_load_mA(with_port), on_board_load_mA(without))
        self.assertEqual(on_board_load_mA({"estimated_load_mA": 40}), 40)
        self.assertEqual(on_board_load_mA({}), 0)

    def test_thermal_and_emc_do_not_read_the_port(self):
        with_port, without = self._sch(True), self._sch(False)
        self.assertEqual(_estimate_all_power_dissipation(with_port), _estimate_all_power_dissipation(without))
        trees = [build_power_tree(s["findings"], s["power_budget"], []) for s in (with_port, without)]
        self.assertEqual(trees[0]["+5V"]["total_load_mA"], 205.3)
        self.assertEqual(*trees)

    def test_trace_width_and_connector_current_do_not_read_the_port(self):
        pcb = {"tracks": {"segments": [{"net": 1, "width": 0.15}, {"net": 2, "width": 0.15}]},
               "nets": {"1": "+5V", "2": "+12V"},
               "footprints": [{"reference": "J2", "pad_nets": {"1": {"net": "+12V"}}}],
               "pad_to_pad_distances": {"J2.1-U9.1": {"net": "+12V", "min_width_mm": 0.15}}}
        heavy = self._sch(False)
        heavy["power_budget"]["rails"]["+5V"]["estimated_load_mA"] = 1142.3
        heavy["findings"][0]["power_dissipation"].pop("vin_estimated_V")
        for check, rule in ((check_trace_width_power, "TW-001"), (check_connector_current, "CC-001")):
            with self.subTest(rule):
                self.assertEqual([f["rule_id"] for f in check(heavy, pcb)], [rule])
                for port in (True, False):
                    sch = self._sch(port)
                    sch["findings"][0]["power_dissipation"].pop("vin_estimated_V")
                    self.assertEqual(check(sch, pcb), [])


if __name__ == "__main__":
    unittest.main()
