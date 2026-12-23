"""is_rf_line_name: a radio's RF port or antenna feed, not its control, data or supply nets."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_core.netnames import is_rf_line_name  # noqa: E402


class RfLineName(unittest.TestCase):
    def _all(self, expected, names):
        for name in names:
            with self.subTest(name=name):
                self.assertIs(is_rf_line_name(name), expected)

    def test_port_and_antenna_names(self):
        self._all(True, ["RF", "RF1", "RF_IO", "RFOUT", "RF_P", "RFI_HF", "RFO_LP", "TXRF0", "ANT",
                         "ANT2", "ANTENNA", "RF_ANT", "LNA_IN"])

    def test_band_and_radio_words_qualify_a_port(self):
        self._all(True, ["RF_BLE", "RF_WIFI", "LORA_ANT", "GNSS_RF_IN", "ANT_2G4", "RF_2.4G",
                         "RF-868", "ANT_MAIN"])

    def test_sheet_path_and_escapes(self):
        self._all(True, ["/Radio/RF_OUT", "/RF_Board/ANT{slash}RF"])
        self._all(False, ["/RF/LED", "/ANT/SDA"])

    def test_net_named_after_a_pin(self):
        self._all(True, ["Net-(U1-ANT)", "Net-(U2-LNA_IN{slash}RF)", "Net-(AE1-A)", "Net-(ANT1-Pad1)"])
        self._all(False, ["Net-(U1-RF_EN)", "Net-(C5-Pad2)", "Net-(U1-PadRF)"])

    def test_control_data_and_supply_nets_of_a_radio(self):
        self._all(False, ["RF_EN", "RF_SW_CTRL", "ANT_SEL", "ANT_DET", "RF_MOSI", "RF_CS", "RF_IRQ",
                          "RF_RST", "RFID_INT", "VDD_RF", "RF_3V3", "ANT_GND", "LNA_EN"])

    def test_uart_to_a_radio_module(self):
        self._all(False, ["RF_TX", "RF_RX"])

    def test_names_that_only_contain_the_letters(self):
        self._all(False, ["", None, "PERF", "SURF", "TRF7970", "PLANT", "1", "IN", "BLE", "5G"])


if __name__ == "__main__":
    unittest.main()
