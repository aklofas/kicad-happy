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


class ProtectionAsAFeature(unittest.TestCase):
    """A part that only comes with protection is no protector, whatever protector words follow."""

    def _check(self, rows):
        for lib, value, desc, want in rows:
            with self.subTest(value=value, desc=desc):
                self.assertEqual(classify_ic_function(lib, value, desc), want)

    def test_listed_feature(self):
        self._check((
            ("praline:GT4227QA", "GT4227", "USB 2.0 Switch with ESD Protection, UQFN-10 Pitch 0.4 mm",
             "other_ic"),
            ("Interface_USB:USB3740B-AI2", "USB3740B-AI2",
             "USB 2.0 Switch with ESD Protection, UQFN-10 Pitch 0.4 mm", "interface"),
            ("#inventree:LMG2100R044", "LMG2100R044RARR",
             "Gate Drivers 100-V 4.4-m? half-bridge GaN FET with integrated driver and protection "
             "16-VQFN-FCRLF -40 to 125", "other_ic"),
            ("New_Library:UA78M33CDCYR", "", "Output Type:Fixed Voltage - Supply:25V Voltage Dropout:2V "
             "Noise:40uV Features:Over Temperature Protection\uff1bOver Current Protection", "other_ic"),
            ("project:TS3A44159", "TS3A44159", "Quad 2:1 multiplexer, powered-off protection", "interface"),
            ("project:X8", "X8", "LED driver including open load protection", "other_ic"),
            ("project:X12", "X12", "Gate driver, includes thermal protection", "other_ic"),
            ("project:X13", "X13", "Linear regulator with reverse polarity protection", "power_management"),
            ("Driver_LED:MCP1662-xOT", "MCP1662-xOT",
             "Step-Up LED Driver w/ UVLO and Open Load Protection, 500kHz, SOT-23-5", "other_ic"),
            ("project:TP4056", "TP4056",
             "Standalone Linear Li-lon Battery Charger with Thermal Protection", "power_management"),
        ))

    def test_protector_words_behind_with(self):
        self._check((
            ("project:X1", "X1", "USB 2.0 hub with ESD diode array and surge protection", "other_ic"),
            ("project:X2", "X2", "High-side switch with reverse polarity protection", "other_ic"),
            ("project:X3", "X3", "USB host controller with eFuse and overvoltage protection", "other_ic"),
        ))

    def test_words_that_only_look_like_a_protector(self):
        self._check((
            ("project:X4", "X4", "Hot-swappable I2C bus extender with ESD protection", "other_ic"),
            ("project:X5", "X5", "Fast transient response op amp with input protection", "other_ic"),
            ("project:X6", "X6", "Reefuse counter with input protection", "other_ic"),
            ("project:XTCPP03", "XTCPP03", "USB switch with ESD protection", "other_ic"),
            ("project:LM7450", "LM7450", "Gate driver with thermal protection", "other_ic"),
        ))

    def test_library_nickname_does_not_outvote_the_description(self):
        self._check((
            ("ADI_Protection:X7", "X7", "USB 2.0 switch with ESD protection", "other_ic"),
        ))

    def test_protectors_described_with_what_they_protect_from(self):
        self._check(tuple((lib, value, desc, "protection") for lib, value, desc in (
            ("project:LM74502", "LM74502",
             "Low IQ High Side Switch Controller with Reverse Polarity and Overvoltage Protection"),
            ("Interface_USB:TCPP03-M20", "TCPP03-M20",
             "USB-PD 3.1 controller with protection, Dual Role Power (DRP), OCP, OVP, WQFN-20"),
            ("Power_Management:LTC4359-DCB", "LTC4359-DCB",
             "Ideal diode controller with reverse input protection, DFN-6"),
            ("Power_Management:LTC4364CDE", "LTC4364CDE",
             "Surge stopper with ideal diode, UV and OV protection, -40V to +80V, DFN-14"),
            ("MRDT_TCKE602RM:TCKE602RM", "TCKE603RM",
             "40 V, 2.5 A eFuse IC with Adjustable Overcurrent Protection"),
            ("TPD4S480RUKR:TPD4S480RUKR", "TPD4S480RUKR",
             "USB Interface IC USB Type-C 48V EPR port protector with short-to-VBUS overvoltage and "
             "IEC ESD protection"),
            ("project:PCMF1USB3SZ", "PCMF1USB3SZ",
             "Common-mode EMI filter for differential channels with integrated ESD protection"),
            ("project:ECMF2-40A100N6", "ECMF2-40A100N6",
             "Two-line USB common-mode filter with data-line ESD protection"),
            ("project:VEMI65AB-HCI", "VEMI65AB-HCI", "6-Channel EMI-Filter with ESD-Protection"),
            ("project:SRV05-4", "SRV05-4", "ESD Protection Diodes with Low Clamping Voltage, SOT-23-6"),
            ("project:X9", "X9", "Hot swap and power monitor controller with overcurrent protection"),
            ("project:X10", "X10", "ESD protection array for USB multiplexer ports"),
            ("project:X11", "X11", "EMI suppression filter with ESD protection"),
            ("project:X14", "X14", "Reverse polarity controller with overvoltage protection"),
            ("project:X15", "X15", "Reverse-polarity FET driver with overvoltage protection"),
            ("ADI_Protection:LTC4371.DD", "LTC4371.DD", ""),
            ("ADI_Protection:LT4363.DE-2", "LT4363.DE-2",
             "High Voltage Surge Stopper with Current Limit, Retry"),
        )))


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
