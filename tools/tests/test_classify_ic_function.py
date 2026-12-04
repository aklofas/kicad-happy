# tools/tests/test_classify_ic_function.py
"""classify_ic_function: a part that mentions its own ESD or overcurrent protection keeps its
own function; protection ICs proper (eFuses, OVP controllers, battery protectors, ESD arrays)
stay `protection`."""
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
from kicad_core.classify import classify_ic_function  # noqa: E402


class OwnFunctionBeatsBareProtection(unittest.TestCase):
    def test_parts_naming_their_own_function(self):
        for lib, value, desc, want in (
            ("Interface_UART:MAX485E", "MAX485E",
             "Half duplex RS-485/RS-422, 2.5Mbps, with electro-static discharge (ESD) protection",
             "communication"),
            ("project:TXB0104", "TXB0104",
             "4-Bit Bidirectional Voltage-Level Translator with ESD protection", "interface"),
            ("Regulator_Linear:MIC5235-3.3", "MIC5235-3.3",
             "Fixed Over Current Protection 150mA LDO", "power_management"),
            ("project:TMUX1511", "TMUX1511", "analog mux with ESD protection", "interface"),
        ):
            self.assertEqual(classify_ic_function(lib, value, desc), want, value)

    def test_protection_parts_stay_protection(self):
        for lib, value, desc in (
            ("Battery_Management:DW01A", "DW01A", "One cell lithium-ion battery protection IC"),
            ("Power_Management:TPS2592xx", "TPS2592xx", "5V/12V eFuse Protection Switch"),
            ("Power_Protection:SP0503BAHT", "SP0503BAHTG", "USB ESD protection diode array"),
            ("Power_Protection:NCP349MN", "NCP349MN", "28V Positive Overvoltage Protection Controller"),
            ("project:LM5060", "LM5060", "Undervoltage and overvoltage protection controller"),
        ):
            self.assertEqual(classify_ic_function(lib, value, desc), "protection", value)


class PartKeywords(unittest.TestCase):
    def test_keywords(self):
        for lib, value, desc, want in (
            ("project:Si53322", "Si53322-B-GM", "", "clock"),
            ("project:FSUSB42", "FSUSB42UMX", "", "interface"),
            ("CustomSymbols:ADUM4160", "ADUM4160BRWZ", "", "interface"),
            ("CustomSymbols:TP4056", "", "", "power_management"),
        ):
            self.assertEqual(classify_ic_function(lib, value, desc), want, lib)


if __name__ == "__main__":
    unittest.main()
