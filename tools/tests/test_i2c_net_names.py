# tools/tests/test_i2c_net_names.py
"""I2C bus observations read SDA / SCL as a word of the net name, with a bus number or a
prefix (SDA2, SCL_2, OLED_SDA). A display's 3-wire SPI lines named like I2C (LCD_SDA beside
LCD_CS) and a numbered address bus (SDA12) are not I2C."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
import detector_helpers  # noqa: E402
from finding_schema import make_provenance  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402
from schematic import net_analysis  # noqa: E402
from schematic.net_analysis import _detect_i2c_buses  # noqa: E402
from signal_detectors import detect_design_observations  # noqa: E402


def _comp(ref, ctype, value, lib_id, pins=()):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id,
            "pins": [{"number": n, "name": nm, "type": t} for n, nm, t in pins]}


def _res(ref, value="4.7k"):
    return _comp(ref, "resistor", value, "Device:R", [("1", "~", "passive"), ("2", "~", "passive")])


MCU = _comp("U1", "ic", "STM32F103C8Tx", "MCU_ST_STM32F1:STM32F103C8Tx",
            [(str(i), f"PB{i}", "bidirectional") for i in range(1, 9)])
SENSOR = _comp("U2", "ic", "BME280", "Sensor:BME280",
               [("1", "SDI", "bidirectional"), ("2", "SCK", "input"), ("3", "CSB", "input"),
                ("4", "SDO", "output")])
DISPLAY = _comp("U3", "ic", "GC9A01", "Display:GC9A01",
                [("1", "SDA", "bidirectional"), ("2", "SCL", "input"), ("3", "CS", "input"),
                 ("4", "DC", "input")])


def _ctx(nets, components=(MCU, SENSOR), pullups=(), value="4.7k", rail="+3V3"):
    """``nets`` maps a net name to (ref, pin, pin name) rows; each net in ``pullups``
    gets a resistor of ``value`` to ``rail``."""
    comps = list(components)
    rows = {n: [(r, p, pn) for r, p, pn in pins] for n, pins in nets.items()}
    rows.setdefault("+3V3", [])
    rows.setdefault(rail, [])
    for i, net in enumerate(pullups, start=1):
        ref = f"R{i}"
        comps.append(_res(ref, value))
        rows[net].append((ref, "1", "~"))
        rows[rail].append((ref, "2", "~"))
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type="bidirectional")
                                    for r, p, pn in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in rows.items()}
    return build_analysis_context(comps, full, {}, known_power_rails={"+3V3", "GND"})


def _i2c_obs(ctx):
    obs = detect_design_observations(ctx, {"decoupling_analysis": [], "power_regulators": []})
    return {o["net"]: o for o in obs if o["category"] == "i2c_bus"}


def _i2c_bus_entries(ctx):
    return {e["net"]: e for e in _detect_i2c_buses(ctx)}


def _bus(sda, scl, sda_pin="SDI", scl_pin="SCK"):
    return {sda: [("U1", "7", "PB7"), ("U2", "1", sda_pin)],
            scl: [("U1", "6", "PB6"), ("U2", "2", scl_pin)]}


class I2cWordInNetName(unittest.TestCase):
    def test_numbered_and_prefixed_names_are_i2c_lines(self):
        for sda, scl in (("SDA0", "SCL2"), ("SDA_2", "SCL_2"), ("/X/SDA2", "/X/SCL2"),
                         ("OLED_SDA", "OLED_SCL"), ("SDA_3V3", "SCL_3V3")):
            with self.subTest(sda=sda):
                obs = _i2c_obs(_ctx(_bus(sda, scl), pullups=(sda, scl)))
                self.assertEqual(sorted(obs), sorted((sda, scl)))
                self.assertEqual(obs[sda]["line"], "SDA")
                self.assertEqual(obs[scl]["line"], "SCL")
                self.assertTrue(obs[sda]["has_pullup"])

    def test_prefixed_line_without_a_pull_up_is_still_listed(self):
        obs = _i2c_obs(_ctx(_bus("OLED_SDA", "OLED_SCL")))
        self.assertEqual(sorted(obs), ["OLED_SCL", "OLED_SDA"])
        self.assertFalse(obs["OLED_SDA"]["has_pullup"])

    def test_other_signals_that_contain_the_letters_are_not_i2c(self):
        for name in ("SDATA", "ESDA", "SCLK", "I2S_SDA", "SAI2_SDA"):
            with self.subTest(name=name):
                obs = _i2c_obs(_ctx({name: [("U1", "7", "PB7"), ("U2", "1", "SDI")]}))
                self.assertEqual(obs, {})


def _display_nets(prefix, sep="_"):
    return {f"{prefix}{sep}SDA": [("U1", "1", "PB1"), ("U3", "1", "SDA")],
            f"{prefix}{sep}SCL": [("U1", "2", "PB2"), ("U3", "2", "SCL")],
            f"{prefix}{sep}CS": [("U1", "3", "PB3"), ("U3", "3", "CS")],
            f"{prefix}{sep}DC": [("U1", "4", "PB4"), ("U3", "4", "DC")]}


class DisplaySpiLinesNamedLikeI2c(unittest.TestCase):
    def test_display_lines_beside_a_chip_select_are_not_i2c(self):
        obs = _i2c_obs(_ctx(_display_nets("LCD"), components=(MCU, DISPLAY)))
        self.assertEqual(obs, {})

    def test_kicad5_root_labels_with_a_slash_are_guarded_like_an_underscore(self):
        for prefix in ("LCD", "/54E8D6A6/LCD"):
            with self.subTest(prefix=prefix):
                obs = _i2c_obs(_ctx(_display_nets(prefix, sep="{slash}"), components=(MCU, DISPLAY)))
                self.assertEqual(obs, {})

    def test_display_family_across_sheet_paths_is_guarded(self):
        nets = {"/LCD_SDA": [("U1", "1", "PB1"), ("U3", "1", "SDA")],
                "/LCD_SCL": [("U1", "2", "PB2"), ("U3", "2", "SCL")],
                "/display/LCD_CS": [("U1", "3", "PB3"), ("U3", "3", "CS")]}
        self.assertEqual(_i2c_obs(_ctx(nets, components=(MCU, DISPLAY))), {})
        nets = {"/55E94587/LCD_SDA": [("U1", "1", "PB1"), ("U3", "1", "SDA")],
                "/55E94587/LCD_SCL": [("U1", "2", "PB2"), ("U3", "2", "SCL")],
                "/55E94588/LCD_DC": [("U1", "4", "PB4"), ("U3", "4", "DC")]}
        self.assertEqual(_i2c_obs(_ctx(nets, components=(MCU, DISPLAY))), {})

    def test_display_lines_with_a_pull_up_are_i2c(self):
        obs = _i2c_obs(_ctx(_display_nets("LCD"), components=(MCU, DISPLAY),
                            pullups=("LCD_SDA", "LCD_SCL")))
        self.assertEqual(sorted(obs), ["LCD_SCL", "LCD_SDA"])

    def test_sensor_with_a_strapped_chip_select_keeps_its_i2c_lines(self):
        nets = {"IMU_SDA": [("U1", "7", "PB7"), ("U2", "1", "SDA/SDI")],
                "IMU_CS": [("U1", "5", "PB5"), ("U2", "3", "CSB")]}
        self.assertEqual(sorted(_i2c_obs(_ctx(nets))), ["IMU_SDA"])

    def test_sheet_name_does_not_make_a_sensor_family_a_display(self):
        for sheet in ("/Display/", "/Sensors/"):
            with self.subTest(sheet=sheet):
                nets = {f"{sheet}IMU_SDA": [("U1", "7", "PB7"), ("U2", "1", "SDA/SDI")],
                        f"{sheet}IMU_CS": [("U1", "5", "PB5"), ("U2", "3", "CSB")]}
                ctx = _ctx(nets)
                self.assertEqual(sorted(_i2c_obs(ctx)), [f"{sheet}IMU_SDA"])
                self.assertEqual(sorted(_i2c_bus_entries(ctx)), [f"{sheet}IMU_SDA"])

    def test_numbered_bus_beside_a_chip_select_is_i2c(self):
        nets = {"MCU_SCL2": [("U1", "6", "PB6"), ("U2", "2", "SCK")],
                "MCU_SDA2": [("U1", "7", "PB7"), ("U2", "1", "SDI")],
                "MCU_CS": [("U1", "5", "PB5"), ("U2", "3", "CSB")]}
        self.assertEqual(sorted(_i2c_obs(_ctx(nets))), ["MCU_SCL2", "MCU_SDA2"])

    def test_numbered_line_with_no_partner_and_no_i2c_pin_is_an_address_bus(self):
        z80 = _comp("U4", "ic", "Z80", "CPU:Z80CPU", [("1", "A12", "output")])
        nets = {"SDA12": [("U1", "1", "PB1"), ("U4", "1", "A12")]}
        self.assertEqual(_i2c_obs(_ctx(nets, components=(MCU, z80))), {})


def _expected_obs(net, line, devices, pullup=None):
    return {"category": "i2c_bus", "net": net, "line": line, "devices": devices,
            "has_pullup": pullup is not None, "pullup_resistor": pullup,
            "pullup_rail": "+3V3" if pullup else None,
            "detector": "detect_design_observations", "rule_id": "DO-DET", "severity": "info",
            "confidence": "heuristic", "evidence_source": "topology",
            "summary": f"I2C {line} bus on {net}",
            "description": f"I2C {line} bus detected with {len(devices)} device(s)",
            "components": devices, "nets": [], "pins": [], "recommendation": "",
            "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("obs_topology", "heuristic", devices)}


class BareNamesUnchanged(unittest.TestCase):
    def test_bare_and_i2c_prefixed_names_keep_their_records(self):
        nets = {"SDA": [("U1", "7", "PB7"), ("U2", "1", "SDI")],
                "SCL": [("U1", "6", "PB6"), ("U2", "2", "SCK")],
                "I2C1_SDA": [("U1", "5", "PB5")]}
        obs = _i2c_obs(_ctx(nets, pullups=("SDA",)))
        self.assertEqual(obs, {"SDA": _expected_obs("SDA", "SDA", ["U1", "U2"], "R1"),
                               "SCL": _expected_obs("SCL", "SCL", ["U1", "U2"]),
                               "I2C1_SDA": _expected_obs("I2C1_SDA", "SDA", ["U1"])})


EXPANDER = _comp("U4", "ic", "PCA9555", "Interface_Expansion:PCA9555",
                 [("1", "A0", "input"), ("2", "~{INT}", "open_collector")])
ESP32 = _comp("U5", "ic", "ESP32-C3", "RF_Module:ESP32-C3",
              [("1", "I2C0_SCL", "bidirectional"), ("2", "I2C0_SDA", "bidirectional")])
MPU6050 = _comp("U6", "ic", "MPU-6050", "Sensor_Motion:MPU-6050",
                [("23", "SCL", "input"), ("24", "SDA", "bidirectional")])
QWIIC = _comp("J1", "connector", "Qwiic", "Connector:Conn_01x04",
              [("3", "SDA", "passive"), ("4", "SCL", "passive")])


class I2cNameWithoutALine(unittest.TestCase):
    """A net named I2C with no SDA / SCL word is a bus line only when its IC pins or a
    clock / data word in its name say which line."""

    def _read(self, net, pins, components=(MCU, SENSOR)):
        """The net's bus entry (None when it has none), then its line by name."""
        ctx = _ctx({net: pins}, components=components)
        entry = _i2c_bus_entries(ctx).get(net)
        return entry, lambda: net_analysis._i2c_line_of_i2c_named_net(ctx, net)

    def test_address_interrupt_and_pull_up_control_nets_are_no_line(self):
        for net, pins in (("I2C_ADDR0", [("U1", "1", "PB1"), ("U4", "1", "A0")]),
                          ("I2C_INT", [("U1", "2", "PB2"), ("U4", "2", "~{INT}")]),
                          ("AUX1_I2C_PULLUP", [("U1", "3", "PB3")])):
            with self.subTest(net=net):
                entry, line = self._read(net, pins, components=(MCU, EXPANDER))
                self.assertIsNone(entry)
                self.assertIsNone(line())

    def test_clock_and_data_words_name_the_line(self):
        for net, want in (("I2C_DAT", "SDA"), ("I2C_CLK", "SCL"), ("I2C_SLCK", "SCL"),
                          ("I2C_SDL", "SCL")):
            with self.subTest(net=net):
                entry, line = self._read(net, [("U1", "6", "PB6")])
                self.assertEqual(entry["line"], want)
                self.assertEqual(line(), want)

    def test_ic_pins_name_the_line(self):
        for net, pins, comps, want in (
                ("I2C0", [("U1", "6", "PB6"), ("U5", "1", "I2C0_SCL")], (MCU, ESP32), "SCL"),
                ("I2C_P", [("U6", "24", "SDA")], (MPU6050,), "SDA"),
                ("I2C_SCK_VCCA", [("U6", "24", "SDA")], (MPU6050,), "SDA")):
            with self.subTest(net=net):
                entry, line = self._read(net, pins, components=comps)
                self.assertEqual(entry["line"], want)
                self.assertEqual(line(), want)

    def test_a_tie_between_sda_and_scl_pins_names_no_line(self):
        _, line = self._read("I2C1", [("U5", "2", "I2C0_SDA"), ("U6", "23", "SCL")],
                             components=(ESP32, MPU6050))
        self.assertIsNone(line())

    def test_net_without_a_line_still_reaches_the_pin_pass(self):
        entry, line = self._read("QWIIC_I2C", [("U1", "7", "PB7"), ("J1", "3", "SDA")],
                                 components=(MCU, QWIIC))
        self.assertEqual(entry["line"], "SDA")
        self.assertEqual([d["ref"] for d in entry["devices"]], ["U1"])
        self.assertIsNone(line())


PCA9615 = _comp("U7", "ic", "PCA9615DP", "Interface_Expansion:PCA9615DP",
                [("1", "VDD(A)", "power_in"), ("2", "SDA", "bidirectional"), ("3", "EN", "input"),
                 ("4", "SCL", "bidirectional"), ("5", "VSS", "power_in"),
                 ("6", "DSCLM", "bidirectional"), ("7", "DSCLP", "bidirectional"),
                 ("8", "DSDAP", "bidirectional"), ("9", "DSDAM", "bidirectional"),
                 ("10", "VDD(B)", "power_in")])


def _buffer_ctx(sda_p, sda_m, scl_p, scl_m):
    """An MCU on a PCA9615's card side (I2C_SDA / I2C_SCL, 4.7k pull-ups to +3V3) and its line
    side on the four named nets, each pair biased with 600 ohm to +5V and to GND and
    terminated with 120 ohm, as in the data sheet's application diagram."""
    comps = [MCU, PCA9615]
    rows = {"I2C_SDA": [("U1", "7", "PB7"), ("U7", "2", "SDA")],
            "I2C_SCL": [("U1", "6", "PB6"), ("U7", "4", "SCL")],
            sda_p: [("U7", "8", "DSDAP")], sda_m: [("U7", "9", "DSDAM")],
            scl_p: [("U7", "7", "DSCLP")], scl_m: [("U7", "6", "DSCLM")],
            "+3V3": [("U7", "1", "VDD(A)")], "+5V": [("U7", "10", "VDD(B)")],
            "GND": [("U7", "5", "VSS")]}
    for ref, value, a, b in (("R1", "4.7k", "I2C_SDA", "+3V3"), ("R2", "4.7k", "I2C_SCL", "+3V3"),
                             ("R3", "600", sda_p, "+5V"), ("R4", "120", sda_p, sda_m),
                             ("R5", "600", sda_m, "GND"), ("R6", "600", scl_p, "+5V"),
                             ("R7", "120", scl_p, scl_m), ("R8", "600", scl_m, "GND")):
        comps.append(_res(ref, value))
        rows[a].append((ref, "1", "~"))
        rows[b].append((ref, "2", "~"))
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=pn, pin_type="bidirectional")
                                    for r, p, pn in pins],
                "point_count": 0, "no_connect": False, "labels": []}
            for n, pins in rows.items()}
    return build_analysis_context(comps, full, {}, known_power_rails={"+3V3", "+5V", "GND"})


class DifferentialI2cBuffer(unittest.TestCase):
    """The line side of a differential I2C buffer is a biased, terminated twisted pair, not an
    open-drain I2C line."""

    def test_line_side_pins_mark_a_differential_net(self):
        for pin, want in (("DSDAP", True), ("DSCLM", True), ("SDA", False), ("DSDA", False)):
            with self.subTest(pin=pin):
                ctx = _ctx({"N": [("U7", "8", pin)]}, components=(PCA9615,))
                self.assertIs(detector_helpers.differential_i2c_net(ctx, "N"), want)

    def test_diff_pair_with_bias_resistors_is_no_bus(self):
        ctx = _buffer_ctx("DIFF_I2C_SDA_P", "DIFF_I2C_SDA_N", "DIFF_I2C_SCL_P", "DIFF_I2C_SCL_N")
        entries = _i2c_bus_entries(ctx)
        self.assertEqual(sorted(entries), ["I2C_SCL", "I2C_SDA"])
        self.assertEqual((entries["I2C_SDA"]["line"], entries["I2C_SCL"]["line"]), ("SDA", "SCL"))
        obs = _i2c_obs(ctx)
        self.assertEqual(sorted(obs), ["I2C_SCL", "I2C_SDA"])
        self.assertTrue(obs["I2C_SDA"]["has_pullup"])

    def test_unnamed_line_side_nets_reach_no_bus_entry(self):
        ctx = _buffer_ctx("__unnamed_3", "__unnamed_4", "__unnamed_5", "__unnamed_6")
        self.assertEqual(sorted(_i2c_bus_entries(ctx)), ["I2C_SCL", "I2C_SDA"])


class BusAnalysisLeavesOutTheSameNets(unittest.TestCase):
    def test_display_family_has_no_observation_and_no_bus_entry(self):
        ctx = _ctx(_display_nets("LCD"), components=(MCU, DISPLAY))
        self.assertEqual(_i2c_obs(ctx), {})
        self.assertEqual(_i2c_bus_entries(ctx), {})

    def test_display_family_across_sheet_paths_has_no_bus_entry(self):
        nets = {"/LCD_SDA": [("U1", "1", "PB1"), ("U3", "1", "SDA")],
                "/LCD_SCL": [("U1", "2", "PB2"), ("U3", "2", "SCL")],
                "/display/LCD_CS": [("U1", "3", "PB3"), ("U3", "3", "CS")]}
        self.assertEqual(_i2c_bus_entries(_ctx(nets, components=(MCU, DISPLAY))), {})
        nets = {"/55E94587/LCD_SDA": [("U1", "1", "PB1"), ("U3", "1", "SDA")],
                "/55E94587/LCD_SCL": [("U1", "2", "PB2"), ("U3", "2", "SCL")],
                "/55E94588/LCD_DC": [("U1", "4", "PB4"), ("U3", "4", "DC")]}
        self.assertEqual(_i2c_bus_entries(_ctx(nets, components=(MCU, DISPLAY))), {})

    def test_address_line_has_no_bus_entry(self):
        z80 = _comp("U4", "ic", "Z80", "CPU:Z80CPU", [("1", "A12", "output")])
        nets = {"SDA12": [("U1", "1", "PB1"), ("U4", "1", "A12")]}
        self.assertEqual(_i2c_bus_entries(_ctx(nets, components=(MCU, z80))), {})

    def test_display_lines_with_a_pull_up_keep_their_bus_entries(self):
        ctx = _ctx(_display_nets("LCD"), components=(MCU, DISPLAY), pullups=("LCD_SDA", "LCD_SCL"))
        self.assertEqual(sorted(_i2c_bus_entries(ctx)), ["LCD_SCL", "LCD_SDA"])

    def test_observation_and_bus_entry_agree_on_a_pull_up_with_no_value(self):
        ctx = _ctx(_display_nets("LCD"), components=(MCU, DISPLAY),
                   pullups=("LCD_SDA", "LCD_SCL"), value="R")
        self.assertEqual(sorted(_i2c_obs(ctx)), ["LCD_SCL", "LCD_SDA"])
        self.assertEqual(sorted(_i2c_bus_entries(ctx)), ["LCD_SCL", "LCD_SDA"])

    def test_a_resistor_to_ground_is_not_a_pull_up_for_either(self):
        ctx = _ctx(_display_nets("LCD"), components=(MCU, DISPLAY),
                   pullups=("LCD_SDA", "LCD_SCL"), rail="GND")
        self.assertEqual(_i2c_obs(ctx), {})
        self.assertEqual(_i2c_bus_entries(ctx), {})

    def test_bare_and_i2c_prefixed_names_keep_their_bus_entries(self):
        nets = {"SDA": [("U1", "7", "PB7"), ("U2", "1", "SDI")],
                "SCL": [("U1", "6", "PB6"), ("U2", "2", "SCK")],
                "I2C1_SDA": [("U1", "5", "PB5")]}
        entries = _i2c_bus_entries(_ctx(nets, pullups=("SDA",)))

        def entry(net, line, refs, pull_ups):
            devices = [{"ref": r, "value": v, "lib_id": lib}
                       for r, v, lib in ((c["reference"], c["value"], c["lib_id"])
                                         for c in (MCU, SENSOR)) if r in refs]
            ohms = pull_ups[0]["ohms"] if pull_ups else None
            return {"net": net, "line": line, "devices": devices, "load_count": len(devices),
                    "estimated_bus_capacitance_pF": 5 * len(devices), "pull_ups": pull_ups,
                    "has_pull_up": bool(pull_ups), "speed_mode": "fast" if pull_ups else None,
                    "voltage_level_V": 3.3 if pull_ups else None, "pull_up_ohms": ohms,
                    "controller": None}
        r1 = [{"ref": "R1", "value": "4.7k", "ohms": 4700.0, "to_rail": "+3V3"}]
        self.assertEqual(entries, {"SDA": entry("SDA", "SDA", ("U1", "U2"), r1),
                                   "SCL": entry("SCL", "SCL", ("U1", "U2"), []),
                                   "I2C1_SDA": entry("I2C1_SDA", "SDA", ("U1",), [])})


class NetsThatAreNotI2cLines(unittest.TestCase):
    def _lines(self, net, *pin_names):
        nets = {net: [(ref, "1", pin) for ref, pin in zip(("U1", "U2"), pin_names)]}
        return {n: e["line"] for n, e in _i2c_bus_entries(_ctx(nets)).items()}

    def test_an_i2c_pin_strapped_to_a_rail_is_no_line(self):
        for net in ("GND", "+3V3"):
            for pin in ("SDA", "SCL"):
                with self.subTest(net=net, pin=pin):
                    self.assertEqual(self._lines(net, "PB7", pin), {})

    def test_ground_named_after_a_line_is_no_line(self):
        ctx = _ctx({"SDA_GND": [("U1", "1", "PB7")]})
        self.assertTrue(ctx.is_ground("SDA_GND"))
        self.assertEqual(_i2c_bus_entries(ctx), {})

    def test_uart_net_on_a_multi_function_pin_is_no_line(self):
        for net, pin in (("UART1_TX", "PB6/SCL1/TX1"), ("RXD0", "PB7/SDA1/RX1"),
                         ("/mcu/TX", "TXD/DDC1_SDA/P3D1"), ("USART3_RX", "I2C2_SDA/USART3_RX")):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, pin), {})

    def test_uart_net_on_a_plain_i2c_pin_stays_a_line(self):
        for pin, line in (("SDA", "SDA"), ("SCL1", "SCL"), ("I2C1_SDA", "SDA")):
            with self.subTest(pin=pin):
                self.assertEqual(self._lines("UART1_TX", pin), {"UART1_TX": line})

    def test_multi_function_pin_on_a_net_with_no_uart_word_stays_a_line(self):
        for net in ("SENSOR_D", "Net-(U1-PB7)", "TXEN", "MATRIX"):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, "PB7/SDA1/RX1"), {net: "SDA"})

    def test_sdata_is_not_sda(self):
        for net, pin in (("DIFF_SDATA+", "D1"), ("AUD_SDATA", "SDATA"), ("Net-(U1-SDATA)", "SDATA")):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, pin), {})

    def test_sdata_on_an_i2c_named_net_is_the_sda_line(self):
        for net in ("I2C1_SDATA", "I2C_SDATA0"):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, "PB7"), {net: "SDA"})


class I2cNamedNetsWithoutSdaOrScl(unittest.TestCase):
    def _lines(self, net, pin):
        return {n: e["line"] for n, e in _i2c_bus_entries(_ctx({net: [("U1", "1", pin)]})).items()}

    def test_multiplexer_channel_pins_name_the_line(self):
        mux = _comp("U7", "ic", "TCA9548APWR", "Interface_Expansion:TCA9548APWR",
                    [("10", "SD3", "bidirectional"), ("11", "SC3", "output")])
        entries = _i2c_bus_entries(_ctx({"I2C_A": [("U7", "10", "SD3")], "I2C_B": [("U7", "11", "SC3")]},
                                        components=(mux,)))
        self.assertEqual({n: e["line"] for n, e in entries.items()}, {"I2C_A": "SDA", "I2C_B": "SCL"})

    def test_sd0_pin_of_another_part_does_not_name_the_line(self):
        for pin in ("SD0", "GPIO7/SD0"):
            part = _comp("U7", "ic", "ESP32-S3", "RF_Module:ESP32-S3",
                         [("1", pin, "bidirectional"), ("2", "SCK", "input")])
            for net, want in (("I2C_ADDR0", {}), ("I2C_INT", {}), ("I2C_CLK", {"I2C_CLK": "SCL"})):
                with self.subTest(net=net, pin=pin):
                    entries = _i2c_bus_entries(_ctx({net: [("U7", "1", pin)]}, components=(part,)))
                    self.assertEqual({n: e["line"] for n, e in entries.items()}, want)

    def test_multi_function_pin_beside_channel_pins_does_not_name_the_line(self):
        part = _comp("U7", "ic", "ESP32-S3", "RF_Module:ESP32-S3",
                     [("1", "GPIO7/SD0", "bidirectional"), ("2", "SD0", "bidirectional"), ("3", "SC0", "output")])
        entries = _i2c_bus_entries(_ctx({"I2C_CLK": [("U7", "1", "GPIO7/SD0")]}, components=(part,)))
        self.assertEqual(entries["I2C_CLK"]["line"], "SCL")

    def test_data_and_clock_words_and_endings(self):
        for net, line in (("I2C_D", "SDA"), ("I2C_C", "SCL"), ("I2C_0D", "SDA"), ("I2C_0C", "SCL"),
                          ("I2C1_SDIO", "SDA"), ("I2C3v3_SDIN", "SDA")):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, "GPIO8"), {net: line})

    def test_other_i2c_signals_are_not_lines(self):
        for net, pin in (("I2C_INT", "INT"), ("I2C_ADDR0", "A0"), ("I2C_RST_D", "GPIO8"),
                         ("I2C0_1", "GPIO8"), ("I2C_EN", "GPIO8")):
            with self.subTest(net=net):
                self.assertEqual(self._lines(net, pin), {})


if __name__ == "__main__":
    unittest.main()
