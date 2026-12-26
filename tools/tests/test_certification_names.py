# tools/tests/test_certification_names.py
"""Certification hints name the parts they are about: an RF chain by its transceivers, or
by its parts when it has none, and an Espressif module named only WROOM or WROVER is a
wireless module. A board with a radio module gets both radio findings, FCC Part 15 and
CE RED; a board without a radio gets neither."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context  # noqa: E402
import domain_detectors as dd  # noqa: E402

FCC = "FCC Part 15"
CE_RED = "CE RED (Radio Equipment Directive)"


def _ctx(components):
    for c in components:
        c.setdefault("pins", [])
        c.setdefault("footprint", "")
    return build_analysis_context(components, {}, {}, known_power_rails={"+3V3", "GND"})


def _cert(signal, components=()):
    return {s["standard"]: s for s in dd.suggest_certifications(_ctx(list(components)), signal)}


def _chain(transceivers, components):
    return {"transceivers": [{"reference": r, "value": "SX1276", "lib_id": ""} for r in transceivers],
            "components": list(components)}


class CertificationNames(unittest.TestCase):
    def test_rf_chain_names_its_transceiver(self):
        s = _cert({"rf_chains": [_chain(["U3"], ["U3", "U4"])]})
        self.assertEqual(s[FCC]["components"], ["U3"])
        self.assertEqual(s[CE_RED]["components"], ["U3"])

    def test_rf_chain_without_transceiver_names_its_parts(self):
        s = _cert({"rf_chains": [_chain([], ["U3", "U4"])]})
        self.assertEqual(s[FCC]["components"], ["U3", "U4"])
        self.assertEqual(s[CE_RED]["components"], ["U3", "U4"])

    def test_parts_shared_by_chains_are_named_once(self):
        s = _cert({"rf_chains": [_chain(["U3"], ["U3", "U4"]), _chain([], ["U4", "U5"])]})
        self.assertEqual(s[FCC]["components"], ["U3", "U4", "U5"])

    def test_wroom_module_is_a_radio(self):
        comps = [{"reference": "M401", "type": "other", "value": "WROOM32", "lib_id": "esp32:WROOM32"}]
        self.assertEqual(_cert({}, comps)[FCC]["reason"], "Wireless module detected: M401")

    def test_wroom_and_wrover_modules_are_wifi_ble(self):
        for value in ("ESP-C3-WROOM-02", "WROVER-B"):
            with self.subTest(value=value):
                comps = [{"reference": "U1", "type": "ic", "value": value, "lib_id": "parts:" + value}]
                wl = dd.detect_wireless_modules(_ctx(comps))
                self.assertEqual([(w["reference"], w["wireless_type"]) for w in wl], [("U1", "wifi_ble")])

    def test_wroom_in_a_library_nickname_is_not_a_radio(self):
        comps = [{"reference": "U1", "type": "ic", "value": "AMS1117-3.3",
                  "lib_id": "wroom_parts:AMS1117-3.3"}]
        self.assertEqual(dd.detect_wireless_modules(_ctx(comps)), [])
        self.assertNotIn(FCC, _cert({}, comps))


def _part(value, lib_id="", ref="U1", kind="ic", mpn=""):
    return {"reference": ref, "type": kind, "value": value, "lib_id": lib_id, "mpn": mpn}


def _detect(*parts):
    """(certifications by standard, WL-001 records, RF chains) of a sheet with these parts."""
    ctx = _ctx(list(parts))
    signal = {"rf_chains": dd.detect_rf_chains(ctx), "wireless_modules": dd.detect_wireless_modules(ctx)}
    certs = {s["standard"]: s for s in dd.suggest_certifications(ctx, signal)}
    return certs, signal["wireless_modules"], signal["rf_chains"]


class RadioFindings(unittest.TestCase):
    EMC = "EMC limits still apply, through Article 3(1)(b) of the directive (2014/53/EU)."

    def assert_radio(self, reason, *parts):
        certs = _detect(*parts)[0]
        self.assertEqual((certs[FCC]["reason"], certs[CE_RED]["reason"]), (reason, reason))
        self.assertEqual(certs[CE_RED]["description"], f"{CE_RED}: {reason}. {self.EMC}")
        self.assertEqual(certs[CE_RED]["region"], "EU")

    def test_a_module_gets_both_radio_findings(self):
        for value, lib_id in (("ESP32-WROOM-32E", "RF_Module:ESP32-WROOM-32E"),
                              ("ESP32-C6", "MCU_Espressif:ESP32-C6"),
                              ("nRF52840", "MCU_Nordic:nRF52840"),
                              ("AP6212", "Module_WiFi_BT:AP6212"),
                              ("AP6210", ""), ("AP6214A", "")):
            with self.subTest(value=value):
                self.assert_radio("Wireless module detected: U1", _part(value, lib_id))

    def test_the_general_emc_finding_does_not_join_ce_red(self):
        certs = _detect(_part("ESP32-WROOM-32E"))[0]
        self.assertNotIn("CISPR 32 / CE EMC Directive", certs)

    def test_a_chain_with_a_transceiver_gives_one_ce_red(self):
        parts = (_part("ESP32-S3"), _part("SKY13350", "RF_Switch:SKY13350", ref="U2"))
        ctx = _ctx(list(parts))
        out = dd.suggest_certifications(ctx, {"rf_chains": dd.detect_rf_chains(ctx)})
        reds = [s for s in out if s["standard"] == CE_RED]
        self.assertEqual([s["reason"] for s in reds], ["RF transceiver detected"])
        self.assertEqual(reds[0]["description"], f"{CE_RED}: RF transceiver detected. {self.EMC}")

    def test_a_chain_without_a_transceiver_is_not_called_one(self):
        certs = _detect(_part("PE42520", ref="U1"), _part("HMC544AE", ref="U2"))[0]
        self.assertEqual(certs[FCC]["reason"], "RF signal chain detected (1 chain(s))")
        self.assertEqual(certs[CE_RED]["reason"], "RF signal chain detected")

    def test_bt840_is_a_radio(self):
        for value in ("BT840", "BT840F", "BT840X"):
            with self.subTest(value=value):
                certs, wl, _ = _detect(_part(value, "fanstel:" + value))
                self.assertEqual([(w["reference"], w["wireless_type"]) for w in wl], [("U1", "wifi_ble")])
                self.assertIn(CE_RED, certs)
                self.assertIn(FCC, certs)

    def assert_no_radio(self, *parts):
        certs, wl, chains = _detect(*parts)
        self.assertNotIn(FCC, certs)
        self.assertNotIn(CE_RED, certs)
        return wl, chains

    def test_parts_without_a_radio(self):
        for value in ("STM32F405RGT6", "nPM1300", "nRF21540", "CC2592", "RP2040", "PN532", "MFRC522",
                      "ST25DV04K", "AP62150WU", "AP62200Z6", "AP62300WU", "ESP32-P4", "ESP32-P4NRW32",
                      "ESP32-P4NRW32X", "ESP32-P4NRW16", "ESP32-P4NRWxx(QFN104)", "ESP32P4", "MCU_ESP32-P4", "SKY13350", "BALF-NRF01D3", "ATSAMD51"):
            with self.subTest(value=value):
                self.assert_no_radio(_part(value))
        self.assert_no_radio(_part("Antenna", "Device:Antenna", ref="AE1", kind="other"))
        self.assert_no_radio(_part("U.FL", "Connector:Conn_Coaxial", ref="J1", kind="connector"))

    def test_a_gps_receiver_alone_gets_no_radio_certification(self):
        wl, _ = self.assert_no_radio(_part("NEO6M", "gps:NEO6M"))
        self.assertEqual([w["wireless_type"] for w in wl], ["gps"])
        # nor beside a header or a radio-less chip that only carries a radio's name
        self.assert_no_radio(_part("NEO6M", "gps:NEO6M"), _part("ESP32_PROG", ref="J1", kind="connector"))
        self.assert_no_radio(_part("NEO6M", "gps:NEO6M"), _part("ESP32-P4", ref="U2"))

    def test_another_radio_beside_a_part_that_only_marks_the_sheet_is_named(self):
        self.assert_radio("Wireless module detected: U2", _part("ESP32-P4"),
                          _part("SIM7600G", "modem:SIM7600G", ref="U2"))

    def test_the_esp32_p4_chip_is_no_radio_in_any_detector(self):
        p4 = _part("ESP32-P4NRW32", "MCU_Espressif:ESP32-P4")
        self.assertEqual(self.assert_no_radio(p4), ([], []))
        self.assertEqual(_detect(p4, _part("SKY13350", ref="U2"))[2], [])
        # with a radio beside it, the radio is the one named
        c6 = _part("ESP32-C6-MINI-1", "RF_Module:ESP32-C6-MINI-1", ref="U2")
        certs, wl, _ = _detect(p4, c6)
        self.assertEqual(certs[CE_RED]["reason"], "Wireless module detected: U2")
        self.assertEqual([w["reference"] for w in wl], ["U2"])

    def test_an_esp32_p4_module_with_its_own_radio_chip_is_a_radio(self):
        for value, lib_id in (("ESP32-P4-Module", "MCU_ESP32:ESP32-P4-Module"),
                              ("ESP32-P4", "MCU_ESP32:ESP32-P4NRW32-Module"),
                              ("ESP32-P4-WIFI6", ""), ("ESP32-P4-C6", ""), ("ESP32P4C6", ""),
                              ("ESP32-P4NRW32C6", ""), ("ESP32-P4 w/ ESP32C6", ""),
                              ("ESP32-P4-Function-EV-Board", ""), ("ESP32-P4-NANO", "")):
            with self.subTest(value=value, lib_id=lib_id):
                part = _part(value, lib_id)
                self.assert_radio("Wireless module detected: U1", part)
                self.assertEqual(len(_detect(part)[1]), 1)
                (chain,) = _detect(part, _part("SKY13350", ref="U2"))[2]
                self.assertEqual(chain["component_roles"]["U1"], "transceiver")

    def test_a_chip_name_on_a_chip_symbol_with_a_suffix_is_the_chip(self):
        for symbol in ("ESP32-P4_1", "ESP32-P4-QFN-104_10x10", "ESP32-P4NRW32_rev2"):
            for value, mpn in (("ESP32-P4NRW32", ""), ("CPU", "ESP32-P4")):
                with self.subTest(symbol=symbol, value=value, mpn=mpn):
                    self.assertEqual(self.assert_no_radio(_part(value, "parts:" + symbol, mpn=mpn)), ([], []))

    def test_a_chip_name_on_a_symbol_that_says_module_is_a_radio(self):
        for symbol in ("ESP32-P4NRW32-Module", "ESP32-P4-Function-EV-Board", "ESP32-P4-WIFI6",
                       "ESP32-P4_Wi-Fi", "ESP32-P4-C6", "ESP32P4C5",
                       "ESP32-P4-NANO", "ESP32-P4-WROOM", "ESP32-P4-MINI-1", "ESP32-P4-DevKit"):
            for value, mpn in (("ESP32-P4", ""), ("CPU", "ESP32-P4NRW32")):
                with self.subTest(symbol=symbol, value=value, mpn=mpn):
                    self.assert_radio("Wireless module detected: U1", _part(value, "parts:" + symbol, mpn=mpn))

    def test_the_mpn_and_the_value_decide_before_a_p4_symbol(self):
        for value, mpn in (("ESP32-S3", ""), ("ESP-WROOM-32", ""), ("ESP32-P4", "ESP32-S3FN8"),
                           ("ESP32 CPU", "ESP32-C6-MINI-1")):
            with self.subTest(value=value, mpn=mpn):
                part = _part(value, "MCU_Espressif:ESP32-P4", mpn=mpn)
                self.assert_radio("Wireless module detected: U1", part)
                self.assertEqual(len(_detect(part)[1]), 1)
        for value, lib_id, mpn in (("CPU", "MCU_Espressif:ESP32-P4", ""), ("CPU", "", "ESP32-P4NRW32X"),
                                   ("ESP32 CPU", "", "ESP32-P4NRW32"), ("ESP32-P4", "parts:ESP32-S3", "")):
            with self.subTest(value=value, lib_id=lib_id, mpn=mpn):
                self.assertEqual(self.assert_no_radio(_part(value, lib_id, mpn=mpn)), ([], []))

    def test_small_parts_named_after_a_radio_are_not_the_module(self):
        for ref, kind, value, lib_id in (
                ("Y1", "crystal", "12MHz", "parts:ESP32_XTAL"),
                ("X1", "oscillator", "ESP32_CLK", "Oscillator:ASE-xxxMHz"),
                ("D1", "led", "3V3_ESP32", "Device:LED"),
                ("TP1", "test_point", "SCLK_esp32", "Connector:TestPoint"),
                ("SW1", "switch", "ESP32_BOOT", "Switch:SW_Push")):
            with self.subTest(kind=kind):
                small = _part(value, lib_id, ref=ref, kind=kind)
                self.assert_no_radio(small)
                board = _part("XIAO_ESP32S3", "symbols:XIAO_ESP32S3", ref="Q1", kind="transistor")
                self.assert_radio("Wireless module detected: Q1", small, board)

    def test_a_library_nickname_does_not_make_a_radio(self):
        self.assert_no_radio(_part("LM358", "BT840_board:LM358"))
        self.assert_no_radio(_part("TPS62130", "ESP32-WROOM:TPS62130"))


class HittitePowerDetectors(unittest.TestCase):
    def chains(self, *values):
        return _detect(*(_part(v, ref=f"U{i}") for i, v in enumerate(values, 1)))[2]

    def test_honeywell_magnetic_sensors_are_no_rf_chain(self):
        for pair in (("HMC1001-RC", "HMC1002-TR"), ("HMC1021S", "HMC1022"), ("HMC1021Z", "HMC1021D"),
                     ("HMC1041Z", "HMC1043L"), ("HMC1051Z", "HMC1052L"), ("HMC1053", "HMC1055")):
            with self.subTest(pair=pair):
                self.assertEqual(self.chains(*pair), [])

    def test_hittite_rms_detectors_keep_their_role(self):
        for value in ("HMC1010LP4E", "HMC1020LP4E", "HMC1021LP4E", "HMC1021-LP4E", "HMC1021 LP4E",
                      "HMC1030LP5E"):
            with self.subTest(value=value):
                (chain,) = self.chains(value, "HMC544AE")
                self.assertEqual(chain["component_roles"], {"U1": "power_detector", "U2": "switch"})


if __name__ == "__main__":
    unittest.main()
