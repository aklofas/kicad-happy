# tools/tests/test_i2c_bus_leaves_board.py
"""A missing I2C pull-up is an error on a bus that stays on the board, and a warning that names the
connector when SDA and SCL both reach a fitted one and neither has a pull-up. protocol_compliance pairs a data line with the clock
of its own bus."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
from schematic.net_analysis import _detect_i2c_buses  # noqa: E402
from schematic.system_analyses import analyze_protocol_compliance  # noqa: E402
from validation_detectors import validate_i2c_bus  # noqa: E402


def _comp(ref, ctype, value, lib_id, **more):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id, "pins": [], **more}


def _ctx(components, nets):
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type="bidirectional")
                                    for r, p, pn in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(components, full, {}, known_power_rails={"+3V3", "GND"})


EEPROM = _comp("U1", "ic", "AT24C02", "Memory_EEPROM:AT24CS02-SSHM")
MCU = _comp("U2", "ic", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx")


def _conn(ref, **more):
    return _comp(ref, "connector", "Conn_01x04", "Connector_Generic:Conn_01x04", **more)


def _pr001(sda=(), scl=(), parts=()):
    """The missing pull-up records of an EEPROM and an MCU, by line, with *parts* and their pins added."""
    nets = {"SDA": [("U1", "5", "SDA"), ("U2", "43", "PB7"), *sda],
            "SCL": [("U1", "6", "SCL"), ("U2", "42", "PB6"), *scl],
            "+3V3": [("R1", "2", "~"), ("R2", "2", "~")] if any(p["type"] == "resistor" for p in parts) else []}
    found = validate_i2c_bus(_ctx([EEPROM, MCU, *parts], nets))
    return {f["summary"].split(": ")[1][:3]: f for f in found if "missing pull-up" in f["summary"]}


class MissingPullUp(unittest.TestCase):
    def _is_error(self, found):
        self.assertEqual(set(found), {"SDA", "SCL"})
        for line, f in found.items():
            self.assertEqual((f["severity"], f["confidence"]), ("error", "deterministic"))
            self.assertEqual(f["report_context"]["impact"], "I2C bus non-functional")
            self.assertEqual(f["recommendation"], f"Add a 4.7k pull-up resistor from {line} to VDD.")
            self.assertTrue(f["description"].endswith(f"has no pull-up on {line} net {line}."))

    def test_bus_on_the_board_is_an_error(self):
        self._is_error(_pr001())

    def test_both_lines_on_a_connector_is_a_warning_that_names_it(self):
        found = _pr001([("J1", "3", "Pin_3")], [("J1", "4", "Pin_4")], [_conn("J1")])
        self.assertEqual(set(found), {"SDA", "SCL"})
        for line, f in found.items():
            self.assertEqual((f["severity"], f["confidence"]), ("warning", "heuristic"))
            self.assertTrue(f["description"].endswith(
                f"has no pull-up on {line} net {line}. The bus leaves the board at J1, so the pull-ups may be "
                "on the other side."))
            self.assertEqual(f["recommendation"], f"Add a 4.7k pull-up resistor from {line} to VDD unless the "
                                                  "board on the other side of J1 has one.")
            self.assertNotIn("non-functional", f["report_context"]["impact"])
            self.assertIn("J1", f["report_context"]["impact"])

    def test_every_shared_connector_is_named_in_order(self):
        found = _pr001([("J9", "1", "Pin_1"), ("J1", "1", "Pin_1")], [("J9", "2", "Pin_2"), ("J1", "2", "Pin_2")],
                       [_conn("J9"), _conn("J1")])
        self.assertIn("leaves the board at J1, J9,", found["SDA"]["description"])
        self.assertTrue(found["SDA"]["recommendation"].endswith(
            "unless the board on the other side of J1 or J9 has one."))
        self.assertEqual(found["SDA"]["report_context"]["impact"],
                         "No I2C communication if the other side of J1 and J9 has no pull-up either")

    def test_three_connectors(self):
        refs = ("J1", "J2", "J3")
        found = _pr001([(r, "1", "Pin_1") for r in refs], [(r, "2", "Pin_2") for r in refs], [_conn(r) for r in refs])
        self.assertIn("the other side of J1, J2 or J3 has one", found["SCL"]["recommendation"])

    def test_one_line_pulled_up_here_leaves_the_other_an_error(self):
        for pulled, missing, pin in (("SDA", "SCL", 0), ("SCL", "SDA", 1)):
            with self.subTest(pulled=pulled):
                lines = [[("J1", "3", "Pin_3")], [("J1", "4", "Pin_4")]]
                lines[pin].append(("R1", "1", "~"))
                (f,) = _pr001(*lines, [_conn("J1"), _comp("R1", "resistor", "4.7k", "Device:R")]).values()
                self.assertEqual((f["severity"], f["confidence"]), ("error", "deterministic"))
                self.assertTrue(f["description"].endswith(f"has no pull-up on {missing} net {missing}."))

    def test_both_lines_on_one_net_is_an_error(self):
        nets = {"SDA": [("U1", "5", "SDA"), ("U1", "6", "SCL"), ("J1", "1", "Pin_1")],
                "SCL": [("J1", "2", "Pin_2")]}
        found = validate_i2c_bus(_ctx([EEPROM, _conn("J1")], nets))
        self.assertEqual([(f["severity"], f["nets"]) for f in found], [("error", ["SDA", "SDA"])] * 2)

    def test_one_line_on_a_connector_or_each_on_its_own_stays_an_error(self):
        self._is_error(_pr001([("J1", "1", "Pin_1")], (), [_conn("J1")]))
        self._is_error(_pr001([("J1", "1", "Pin_1")], [("J2", "1", "Pin_1")], [_conn("J1"), _conn("J2")]))

    def test_unfitted_connector_or_test_points_stay_an_error(self):
        self._is_error(_pr001([("J1", "3", "Pin_3")], [("J1", "4", "Pin_4")], [_conn("J1", dnp=True)]))
        points = [_comp("TP1", "test_point", "SDA", "Connector:TestPoint"),
                  _comp("TP2", "test_point", "SCL", "Connector:TestPoint")]
        self._is_error(_pr001([("TP1", "1", "1")], [("TP2", "1", "1")], points))

    def test_pull_ups_on_the_board_give_no_record(self):
        parts = [_comp(r, "resistor", "4.7k", "Device:R") for r in ("R1", "R2")]
        self.assertEqual(_pr001([("J1", "3", "Pin_3"), ("R1", "1", "~")], [("J1", "4", "Pin_4"), ("R2", "1", "~")],
                                [_conn("J1"), *parts]), {})


def _clocks(refs, nets):
    """{data net: clock net} of protocol_compliance for ICs *refs*."""
    ctx = _ctx([_comp(r, "ic", v, lib) for r, v, lib in refs], nets)
    da = {"bus_analysis": {"i2c": _detect_i2c_buses(ctx)}}
    pc = analyze_protocol_compliance(ctx.components, ctx.nets, da, {}, ctx.pin_net, ctx=ctx)
    return {f["sda_net"]: f["scl_net"] for f in pc["findings"] if f["protocol"] == "i2c"}


STM = ("U2", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx")


class ClockOfDataLine(unittest.TestCase):
    def test_clock_of_the_same_name(self):
        self.assertEqual(_clocks([STM], {"I2C1_SCL": [("U2", "42", "PB6")], "I2C2_SCL": [("U2", "21", "PB10")],
                                         "I2C2_SDA": [("U2", "22", "PB11")], "I2C1_SDA": [("U2", "43", "PB7")]}),
                         {"I2C1_SDA": "I2C1_SCL", "I2C2_SDA": "I2C2_SCL"})

    def test_channels_of_a_multiplexer(self):
        mux = ("U3", "TCA9548APWR", "Interface_Expansion:TCA9548APWR")
        nets = {"BUS_SCL": [("U3", "22", "SCL")], "BUS_SDA": [("U3", "23", "SDA")],
                "SCL_X": [("U3", "5", "SC0")], "SCL_Y": [("U3", "7", "SC1")],
                "SDA_B": [("U3", "6", "SD1")], "SDA_A": [("U3", "4", "SD0")]}
        self.assertEqual(_clocks([mux], nets), {"BUS_SDA": "BUS_SCL", "SDA_A": "SCL_X", "SDA_B": "SCL_Y"})

    def test_most_shared_devices_when_no_name_matches(self):
        sensor = ("U1", "TMP102", "Sensor_Temperature:TMP102")
        nets = {"FAST_SCL": [("U2", "42", "PB6")], "CLK_SCL": [("U2", "21", "PB10"), ("U1", "1", "SCL")],
                "DAT_SDA": [("U2", "22", "PB11"), ("U1", "6", "DATA")]}
        self.assertEqual(_clocks([STM, sensor], nets), {"DAT_SDA": "CLK_SCL"})

    def test_same_name_without_a_shared_device_is_not_its_clock(self):
        other = ("U4", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx")
        nets = {"I2C1_SCL": [("U4", "42", "PB6")], "I2C1_SDA": [("U2", "43", "PB7")]}
        self.assertEqual(_clocks([STM, other], nets), {"I2C1_SDA": None})

    def test_first_of_equals(self):
        nets = {"A_SCL": [("U2", "42", "PB6")], "B_SCL": [("U2", "21", "PB10")], "C_SDA": [("U2", "22", "PB11")]}
        self.assertEqual(_clocks([STM], nets), {"C_SDA": "A_SCL"})


if __name__ == "__main__":
    unittest.main()
