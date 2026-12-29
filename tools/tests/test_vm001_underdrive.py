"""VM-001 warns when an output is below a CMOS input's guaranteed input-high level (VIH).

- A 3.3 V output into a 74HC / AHC / AC / VHC / LV / LVC input at 5 V (VIH 0.7 x VCC = 3.5 V)
  or a CD4000-series input at 5 V (VIH 3.5 V) is one warning.
- A TTL-input part (74HCT / AHCT / ACT / VHCT, VIH 2 V) takes a 3.3 V output: no warning.
- An LVC Schmitt single gate (74LVC1G17, 1G97, ...) is judged at its VT+ max, 3.04 V at 5 V: a 3.3 V
  output clears it.
- On an analog switch only the control inputs of its family are judged; a channel passes whatever
  level it is given. A control-set name with numbered siblings (``A`` beside ``A0`` / ``A1`` on KiCad's
  CD4053B) is a channel common. A switch of no known family has no pin judged.
- A gate driver named TC4xxx is not a 4000-series part.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import validation_detectors as vd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402

RAILS = {"+3V3", "+5V", "+12V", "GND"}


def ctx_of(parts):
    """*parts*: ``{ref: (value, lib_id, [(number, pin_name, pin_type, net), ...])}``."""
    nets: dict[str, dict] = {}
    comps = []
    for ref, (value, lib_id, pins) in parts.items():
        for number, name, pin_type, net in pins:
            nets.setdefault(net, {"name": net, "pins": [], "point_count": 0, "no_connect": False,
                                  "has_pwr_flag": False, "labels": []})["pins"].append(
                dict(component=ref, pin_number=number, pin_name=name, pin_type=pin_type))
        comps.append({"reference": ref, "type": "ic", "value": value, "lib_id": lib_id, "footprint": "",
                      "unit": 1, "pins": [{"number": n, "name": pn, "type": t} for n, pn, t, _ in pins]})
    return build_analysis_context(comps, nets, {}, known_power_rails=RAILS)


def vm001(ctx):
    with patch.object(vd, "get_regulator_features", return_value=None):
        return [f for f in vd.validate_voltage_levels(ctx) if f["rule_id"] == "VM-001"]


def mcu(net="SIG"):
    """An STM32 at 3.3 V whose GPIO drives *net*."""
    return ("STM32F103C8T6", "MCU_ST_STM32F1:STM32F103C8Tx",
            [("1", "VDD", "power_in", "+3V3"), ("2", "VSS", "power_in", "GND"),
             ("10", "PA0", "bidirectional", net)])


def gate(value, lib_id, rail="+5V"):
    """A one-gate logic part at *rail*: input ``1A`` on SIG, output ``1Y`` on OUT."""
    return (value, lib_id, [("14", "VCC", "power_in", rail), ("7", "GND", "power_in", "GND"),
                            ("1", "1A", "input", "SIG"), ("2", "1Y", "output", "OUT")])


def cd4051(channel_type="passive"):
    return ("CD4051B", "4xxx:4051",
            [("16", "VDD", "power_in", "+5V"), ("8", "VSS", "power_in", "GND"),
             ("7", "VEE", "power_in", "GND"), ("6", "INH", "input", "GND"),
             ("11", "A", "input", "SIG"), ("13", "X0", channel_type, "CH"), ("3", "X", "passive", "COM")])


def cd4053b(select_net, common_net):
    """KiCad's Analog_Switch:CD4053B: selects S1-S3, commons A / B / C, channels A0 / A1 ..."""
    return ("CD4053B", "Analog_Switch:CD4053B",
            [("16", "VDD", "power_in", "+5V"), ("8", "VSS", "power_in", "GND"),
             ("7", "VEE", "power_in", "GND"), ("6", "INH", "input", "GND"),
             ("11", "S1", "input", select_net), ("14", "A", "bidirectional", common_net),
             ("12", "A0", "bidirectional", "CH0"), ("13", "A1", "bidirectional", "CH1")])


def adg1408(select_net, source_net, drain_net):
    """KiCad's Analog_Switch:ADG1408YRUZ: address A0-A2, enable EN, sources S1-S8, drain D."""
    return ("ADG1408YRUZ", "Analog_Switch:ADG1408YRUZ",
            [("13", "VDD", "power_in", "+5V"), ("14", "GND", "power_in", "GND"),
             ("3", "VSS", "power_in", "GND"), ("2", "EN", "input", "+5V"),
             ("1", "A0", "input", select_net), ("4", "S1", "bidirectional", source_net),
             ("8", "D", "bidirectional", drain_net)])


class UnderDrive(unittest.TestCase):

    def test_3v3_output_into_74hc_warns(self):
        (f,) = vm001(ctx_of({"U9": mcu(), "U2": gate("74HC04", "74xx:74HC04")}))
        self.assertEqual(f["severity"], "warning")
        self.assertEqual(f["summary"], "Net SIG: 5.0V / 3.3V domain crossing without level shifter")
        self.assertIn("(3.5V)", f["description"])
        self.assertIn("of U2.", f["description"])
        self.assertEqual(f["components"], ["U2", "U9"])

    def test_74hct_input_does_not_warn(self):
        self.assertEqual(vm001(ctx_of({"U9": mcu(), "U2": gate("74HCT04", "74xx:74HCT04")})), [])

    def test_cd4051_select_warns_channel_does_not(self):
        (f,) = vm001(ctx_of({"U9": mcu("SIG"), "U2": cd4051()}))
        self.assertEqual(f["severity"], "warning")
        self.assertEqual(f["nets"], ["SIG"])
        self.assertIn("(3.5V)", f["description"])
        # A channel typed passive (KiCad's 4051) or bidirectional (some library symbols) is not judged.
        for channel_type in ("passive", "bidirectional"):
            with self.subTest(channel_type=channel_type):
                self.assertEqual(vm001(ctx_of({"U9": mcu("CH"), "U2": cd4051(channel_type)})), [])

    def test_bare_4051_select_warns(self):
        def bare(value, net, rail="+5V", lib_id="4xxx:4051"):
            return (value, lib_id, [(n, p, t, rail if p == "VDD" else net if p == "A" else x)
                                    for n, p, t, x in cd4051()[2]])
        for value in ("4051", "HEF4051BT", "74HC4051"):
            with self.subTest(value=value):
                (f,) = vm001(ctx_of({"U9": mcu("SIG"), "U2": bare(value, "SIG")}))
                self.assertEqual(f["severity"], "warning")
                self.assertIn("(3.5V)", f["description"])
        # An HCT part has TTL inputs; at the output's own voltage nothing is crossed; a channel is no input;
        # outside KiCad's 4xxx library a bare number names no logic family.
        self.assertEqual(vm001(ctx_of({"U9": mcu("SIG"), "U2": bare("74HCT4051", "SIG")})), [])
        self.assertEqual(vm001(ctx_of({"U9": mcu("SIG"), "U2": bare("4051", "SIG", "+3V3")})), [])
        self.assertEqual(vm001(ctx_of({"U9": mcu("CH"), "U2": bare("4051", "SIG")})), [])
        self.assertEqual(vm001(ctx_of({"U9": mcu("SIG"), "U2": bare("4051", "SIG", lib_id="my:MUX")})), [])

    def test_hct_part_on_a_cd4053b_symbol_keeps_its_controls(self):
        # VIH 2 V: a 1.8 V output is below it, a 3.3 V output is not.
        for rail, expected in (("+1V8", ["5.0V / 1.8V"]), ("+3V3", [])):
            for name in ("A", "INH"):
                with self.subTest(rail=rail, pin=name):
                    driver = ("DRV", "", [("1", "VDD", "power_in", rail), ("2", "OUT", "output", "SEL"),
                                          ("3", "VSS", "power_in", "GND")])
                    switch = ("74HCT4053D", "my:CD4053B",
                              [("16", "VDD", "power_in", "+5V"), ("8", "VSS", "power_in", "GND"),
                               ("11", name, "input", "SEL"), ("14", "X", "bidirectional", "COM")])
                    found = vm001(ctx_of({"U9": driver, "U2": switch}))
                    self.assertEqual([f["summary"].split(": ")[1][:11] for f in found], expected)
                    self.assertTrue(all("(2.0V)" in f["description"] for f in found))

    def test_cd4053b_select_warns_common_does_not(self):
        (f,) = vm001(ctx_of({"U9": mcu("SEL"), "U2": cd4053b("SEL", "COM")}))
        self.assertEqual(f["nets"], ["SEL"])
        self.assertIn("(3.5V)", f["description"])
        self.assertEqual(vm001(ctx_of({"U9": mcu("COM"), "U2": cd4053b("SEL", "COM")})), [])

    def test_cd4053b_with_the_data_sheet_names_reads_a_b_c_as_selects(self):
        # TI names the selects A / B / C and the commons X / Y / Z
        for select in ("A", "B", "C"):
            with self.subTest(select=select):
                switch = ("CD4053B", "my:CD4053B",
                          [("16", "VDD", "power_in", "+5V"), ("8", "VSS", "power_in", "GND"),
                           ("7", "VEE", "power_in", "GND"), ("6", "INH", "input", "GND"),
                           ("11", select, "input", "SEL"), ("14", "X", "bidirectional", "COM"),
                           ("12", "X0", "bidirectional", "CH0"), ("13", "X1", "bidirectional", "CH1")])
                (f,) = vm001(ctx_of({"U9": mcu("SEL"), "U2": switch}))
                self.assertEqual(f["nets"], ["SEL"])
                self.assertIn("(3.5V)", f["description"])

    def test_74hc4051_s0_is_a_control(self):
        def switch(net):
            return ("74HC4051PW", "74xx:74HC4051",
                    [("16", "VCC", "power_in", "+5V"), ("8", "GND", "power_in", "GND"),
                     ("7", "VEE", "power_in", "GND"), ("6", "~{E}", "input", "GND"),
                     ("11", "S0", "input", "SEL"), ("3", "A", "bidirectional", "COM"),
                     ("13", "A0", "bidirectional", "CH0")])
        (f,) = vm001(ctx_of({"U9": mcu("SEL"), "U2": switch("SEL")}))
        self.assertEqual(f["nets"], ["SEL"])
        self.assertIn("(3.5V)", f["description"])
        self.assertEqual(vm001(ctx_of({"U9": mcu("COM"), "U2": switch("SEL")})), [])

    def test_adg1408_source_and_drain_are_not_controls(self):
        # the ADG family has no VIH row; one is supplied so that only the pin choice decides
        with patch.object(vd, "_family_vih", lambda comp, v: round(0.7 * v, 2)):
            for net in ("SRC", "DRN"):
                with self.subTest(net=net):
                    self.assertEqual(vm001(ctx_of({"U9": mcu(net), "U2": adg1408("SEL", "SRC", "DRN")})), [])
            (f,) = vm001(ctx_of({"U9": mcu("SEL"), "U2": adg1408("SEL", "SRC", "DRN")}))
            self.assertEqual(f["nets"], ["SEL"])

    def test_a_switch_of_no_known_family_has_no_pin_judged(self):
        # a 74LVC1G3157's A is its common, S its select; no data sheet of the part is read here
        switch = ("74LVC1G3157", "74xGxx:74LVC1G3157",
                  [("5", "VCC", "power_in", "+5V"), ("2", "GND", "power_in", "GND"),
                   ("6", "S", "input", "SEL"), ("4", "A", "bidirectional", "COM"),
                   ("3", "B0", "bidirectional", "CH0"), ("1", "B1", "bidirectional", "CH1")])
        for net in ("SEL", "COM"):
            with self.subTest(net=net):
                self.assertEqual(vm001(ctx_of({"U9": mcu(net), "U2": switch})), [])

    def test_tc4427_is_not_4000_series(self):
        driver = ("TC4427", "Driver_FET:TC4427",
                  [("6", "VDD", "power_in", "+12V"), ("3", "GND", "power_in", "GND"),
                   ("2", "INA", "input", "SIG"), ("7", "OUTA", "output", "GA")])
        self.assertEqual(vm001(ctx_of({"U9": mcu(), "U2": driver})), [])

    def test_schmitt_hc_input_warns_at_5v(self):
        # The 74HC14 has a VT+ (about 3.5 V max at 5 V), not a VIH; 0.7 x VCC stands in for it.
        (f,) = vm001(ctx_of({"U9": mcu(), "U2": gate("74HC14", "74xx:74HC14")}))
        self.assertEqual(f["severity"], "warning")
        self.assertIn("(3.5V)", f["description"])

    def test_lvc_schmitt_single_gate_takes_3v3_at_5v(self):
        for value in ("74LVC1G17", "74LVC1G97"):
            with self.subTest(value=value):
                self.assertEqual(vm001(ctx_of({"U9": mcu(), "U2": gate(value, "74xGxx:" + value)})), [])

    def test_bare_74lvc_buffer_at_5v_warns(self):
        buf = ("74LVC1G125", "74xGxx:74LVC1G125",
               [("5", "VCC", "power_in", "+5V"), ("3", "GND", "power_in", "GND"),
                ("1", "~{OE}", "input", "GND"), ("2", "A", "input", "SIG"), ("4", "Y", "tri_state", "OUT")])
        (f,) = vm001(ctx_of({"U9": mcu(), "U2": buf}))
        self.assertEqual(f["severity"], "warning")
        self.assertIn("(3.5V)", f["description"])

    def test_family_rows(self):
        def vih(value, v, lib_id=""):
            return vd._family_vih({"value": value, "lib_id": lib_id}, v)

        for value in ("74HC04", "SN74AHC1G04", "74AC04", "MC74VHC04", "74LV04A", "74LVC1G125",
                      "SN74LVC2G17", "74LVC3G14", "74LVC245"):
            with self.subTest(value=value):
                self.assertEqual(vih(value, 5.0), 3.5)
        for value in ("74HCT04", "SN74AHCT125", "74ACT04", "74VHCT08"):
            with self.subTest(value=value):
                self.assertEqual(vih(value, 5.0), 2.0)
        for value, v, threshold in (("CD4013B", 5.0, 3.5), ("HEF4050B", 10.0, 7.0), ("MC14069UB", 15.0, 11.0),
                                    ("CD4017B", 12.0, 8.6), ("TC4013BP", 5.0, 3.5), ("TC4069UBP", 5.0, 3.5)):
            with self.subTest(value=value):
                self.assertEqual(vih(value, v), threshold)
        self.assertEqual(vih("4017", 5.0, "4xxx:4017"), 3.5)
        # LVC Schmitt single gates: VT+ max 2.74 V at 4.5 V, 3.33 V at 5.5 V, 1.92 V at 3 V.
        for value in ("74LVC1G17", "SN74LVC1G14DBVR", "74LVC1G57", "74LVC1G58", "SN74LVC1G97", "74LVC1G98"):
            with self.subTest(value=value):
                self.assertEqual(vih(value, 5.0), 3.04)
        for v, threshold in ((4.5, 2.74), (5.5, 3.33), (3.0, 1.92), (3.3, 2.08)):
            with self.subTest(v=v):
                self.assertEqual(vih("74LVC1G17", v), threshold)
        # The 74LVC1G175 is a D flip-flop with plain CMOS inputs.
        self.assertEqual(vih("74LVC1G175", 5.0), 3.5)
        # Not in the table: level shifters, a gate driver, an LV1T translator, a bare number
        # under another library.
        for value, lib_id in (("MC14504B", ""), ("CD40109B", ""), ("4504", "4xxx:4504"), ("TC4427", ""),
                              ("SN74LV1T34", ""), ("4017", "Connector:Conn_01x04")):
            with self.subTest(value=value):
                self.assertIsNone(vih(value, 5.0, lib_id))


if __name__ == "__main__":
    unittest.main()
