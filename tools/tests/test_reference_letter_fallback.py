"""A part whose reference starts with an unusual letter, an A or VC prefix or a block prefix takes
its type from its symbol or from its own designator: MT.C1 on Device:C is a capacitor, A_R52 on
Device:R a resistor, RS.U1 an IC. The first letter of a longer reference makes no display an inductor
or diode (LCD1, DS1), no shield or sensor a switch (SHIELD1, SENS1) and no Conn_* symbol anything but
a connector. Where nothing names the part, the reference decides as before."""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from kicad_core.classify import classify_component  # noqa: E402


class ReferenceLetterFallback(unittest.TestCase):
    def check(self, *rows):
        for ref, lib, val, want in rows:
            with self.subTest(ref=ref, lib=lib, value=val):
                self.assertEqual(classify_component(ref, lib, val), want)

    def check_drawn(self, *rows):
        for ref, lib, val, footprint, description, want in rows:
            with self.subTest(ref=ref, lib=lib, value=val, footprint=footprint, description=description):
                self.assertEqual(classify_component(ref, lib, val, footprint=footprint,
                                                    description=description), want)

    def test_symbol_types_a_part_on_an_unmapped_letter(self):
        self.check(("MT.C1", "Device:C", "100n", "capacitor"), ("bC3", "Device:C", "", "capacitor"),
                   ("E_RTS_R1", "Device:R", "10k", "resistor"), ("1K1", "R", "R", "resistor"),
                   ("N1", "Device:Q_NMOS_GSD", "", "transistor"), ("Z1", "Device:D_Zener", "5V1", "diode"),
                   ("E1", "Device:LED", "RED", "led"), ("E2", "Device:L", "10uH", "inductor"))

    def test_varistor_value_on_an_unmapped_letter(self):
        self.check(("Z1", "Device:R", "S14K275", "varistor"))

    def test_unmapped_letter_on_an_unnamed_symbol_stays_other(self):
        self.check(("E1", "MyLib:ELECTRODE", "", "other"), ("N1", "MyLib:NOZZLE", "", "other"))

    def test_cable_and_breaker_symbols_stay_other(self):
        self.check(("W1", "cables:C_3x1.5mm2", "", "other"), ("E1", "panel:Q_1A", "", "other"),
                   ("E2", "panel:D_16A", "", "other"), ("E3", "panel:Q_25A_2F2O", "", "other"),
                   ("W2", "cables:C_3G1.5mm2", "", "other"), ("E4", "panel:Q_3P_16A", "", "other"),
                   ("E5", "panel:Q_Breaker", "", "other"))

    def test_symbol_name_that_only_starts_with_a_part_word_names_no_part(self):
        names = ("LED_Driver", "LED_DRIVER_LINEAR_BCR421U", "LED1642GWTTR", "LED1642", "LED2000DR", "LED_Matrix",
                 "led_matrix_8x8_32mm", "LED_Cube_5mm_4x4x4", "LED_Strip", "LED_Bar", "MOSFET_Driver",
                 "NMOS_Driver", "MOSFET_Module", "D_AMP", "D_Flipflop", "D_Sub_9", "R_Pi", "C_Cable")
        for name in names:
            self.check(("A1", "MyLib:" + name, "", "ic"), ("RS.U1", "MyLib:" + name, "", "ic"))
            if not name.startswith("MOSFET"):  # that word types an unmapped letter by itself
                self.check(("M1", "MyLib:" + name, "", "other"))

    def test_kicad_variants_of_a_part_symbol_name_the_part(self):
        for name, want in (("C_Polarized_Small_US", "capacitor"), ("CP", "capacitor"), ("C_0603", "capacitor"),
                           ("C_Feedthrough", "capacitor"), ("R_Network08_US", "resistor"),
                           ("R_Potentiometer (Alpha_9mm)", "resistor"), ("R_Pack04_SIP_Split", "resistor"),
                           ("L_Coupled_1243", "inductor"), ("D_Bridge_+-AA", "diode"),
                           ("D_Schottky_Dual_CommonCathode_AKA_Parallel", "diode"),
                           ("D_Dual_Series_AKC", "diode"), ("LED0805_NOOUTLINE", "led"),
                           ("LED3MM", "led"), ("LED_0805_GREEN", "led"), ("LED_SK6803MINI_E", "led"),
                           ("LED_RGBA", "led"), ("Q_Dual_NMOS_S1G1D2S2G2D1", "transistor"),
                           ("NMOS_OR1", "transistor"), ("BJT_NPN_GENERAL", "transistor")):
            self.check(("A1", "MyLib:" + name, "", want), ("M1", "MyLib:" + name, "", want))

    def test_empty_and_hash_references_stay_other(self):
        self.check(("", "Device:C", "100n", "other"), ("#C1", "Device:C", "100n", "other"),
                   ("#SYM.C1", "Device:C", "100n", "other"))

    def test_passive_symbol_outranks_an_a_prefix(self):
        self.check(("A_C43", "Device:C", "100nF", "capacitor"), ("A_R52", "Device:R", "3.3k", "resistor"),
                   ("A_D1", "Device:LED", "RED", "led"), ("A27", "Device:R_Network08", "4.7k x 8", "resistor"))

    def test_a_prefix_keeps_ic_elsewhere(self):
        self.check(("A1", "Transistor_Array:ULN2003A", "ULN2003A", "ic"),
                   ("A1", "MCU_Module:Arduino_Nano_v3.x", "Arduino_Nano", "ic"))

    def test_vc_on_a_logic_symbol_is_an_ic(self):
        self.check(("VC4", "74xx:74LS00", "74LS00", "ic"), ("VC21", "jt74:74LS32", "74LS32", "ic"))

    def test_vc_on_a_resistor_symbol_is_a_resistor(self):
        self.check(("VC1", "Device:R", "10k", "resistor"))

    def test_vc_variable_capacitor_stays_a_capacitor(self):
        self.check(("VC1", "Device:C_Variable", "", "capacitor"), ("VC2", "MyLib:TZC3", "5-30pF", "capacitor"),
                   ("VC3", "MyLib:TZC3P300A110R00", "TZC3P300A110R00", "capacitor"),
                   ("VC4", "MyLib:TRIM", "10pF", "capacitor"))

    def test_dotted_reference_is_read_by_its_own_designator(self):
        self.check(("RS.U1", "74xx:74HC04", "74HC04", "ic"), ("RS.U2", "Interface_UART:MAX485E", "MAX485E", "ic"),
                   ("SF.J1", "Device:R", "0", "resistor"), ("RS.JP1", "MyLib:LINK", "", "jumper"),
                   ("RS.U1A", "74xx:74HC04", "74HC04", "ic"))

    def test_dotted_reference_on_a_spelled_out_symbol_name(self):
        self.check(("D.R2", "MyLib:RESISTOR_GENERAL", "182", "resistor"),
                   ("L.R1", "MyLib:RESISTOR_GENERAL_2U_REAL-VIRTUAL", "X", "resistor"),
                   ("F.C1", "MyLib:CAPACITOR_NON-POLARIZED", "X", "capacitor"),
                   ("L.C2", "MyLib:CAPACITOR_POLARIZED", "475", "capacitor"),
                   ("OC.J4", "MyLib:JUMPER_SB_2", "OC.J4", "jumper"))

    def test_spelled_out_word_in_a_longer_name_leaves_the_own_designator(self):
        self.check(("RS.U1", "MyLib:Capacitor_Sensor", "", "ic"), ("RS.U2", "MyLib:Inductor_Driver", "", "ic"),
                   ("RS.J1", "MyLib:Header_with_Jumper", "", "connector"))

    def test_dotted_reference_whose_last_segment_is_no_designator_keeps_its_first(self):
        self.check(("DA.A107", "MyLib:WL-SMCC", "WL-SMCC", "diode"), ("DS.A", "MyLib:WL-SMCC", "WL-SMCC", "diode"),
                   ("DS.C", "MyLib:WL-SMCC", "WL-SMCC", "diode"), ("DS.A", "Switch:SW_DIP_x01", "", "switch"),
                   ("R-78E5.0", "MyLib:MODULE", "R-78E5.0", "resistor"))

    def test_dotted_one_letter_passive_segment_needs_its_symbol(self):
        self.check(("RS.C1", "MyLib:AFH34", "AFH34", "resistor"), ("RS.C1", "Device:C", "1u", "capacitor"))

    def test_display_is_no_inductor_diode_or_transformer(self):
        self.check(("LCD1", "MyLib:LCD_16x2", "LCD-16X2", "other"), ("LCD2", "MyLib:MODULE", "Character lcd", "other"),
                   ("LCD3", "MyLib:NHD-2.4-240320AF-CSXP", "", "other"), ("LCD5", "NHD-C12832A1Z", "", "other"),
                   ("DS2", "MyLib:EA_OLEDL128-6GGA", "", "other"), ("DS3", "MyLib:20x04_SERLCD_BLKRGB", "", "other"),
                   ("LCD6", "MyLib:CA53LCD", "CA53LCD", "other"), ("LCD7", "MyLib:PART", "LCD with LED backlight", "other"), ("LCD4", "MyLib:Oled96", "", "other"),
                   ("DS1", "MyLib:ER-OLED", "ER-OLED-SSD1306", "other"), ("DISP1", "MyLib:ST7789_IPS_1.47", "", "other"),
                   ("DISPLAY1", "MyLib:SSD1351", "DISPLAY", "other"), ("TFT1", "MyLib:2.2_TFT_S6D0164", "", "other"))
        self.check_drawn(("TFT1", "MyLib:ili9341_display", "", "MyLib:http_display", "", "other"))

    def test_first_letter_stays_without_a_display_word(self):
        self.check(("LX1", "MyLib:COIL", "10uH", "inductor"), ("DZ1", "MyLib:PART", "5V1", "diode"),
                   ("TX1", "MyLib:PART", "", "transformer"), ("LX2", "MyLib:PART", "COOLED1", "inductor"),
                   ("DWN1", "MX_Alps_Hybrid:MX-NoLED", "MX-NoLED", "diode"),
                   ("DX1", "MyLib:PART", "TFTP", "diode"), ("DX2", "OLED_Lib:PART", "", "diode"))

    def test_coil_or_diode_that_serves_a_display_keeps_its_type(self):
        self.check(("LBOOST1", "MyLib:COIL", "10uH OLED", "inductor"), ("LCD1", "Device:L", "LCD 10uH", "inductor"),
                   ("LB1", "MyLib:PART", "10u OLED", "inductor"), ("LB2", "MyLib:PART", "4u7 LCD", "inductor"),
                   ("LB3", "MyLib:PART", "ferrite LCD", "inductor"), ("DL1", "MyLib:PART", "LCD backlight LED", "diode"),
                   ("DL2", "MyLib:PART", "BAT54 OLED boost", "diode"), ("DL3", "MyLib:PART", "1N4148W LCD", "diode"),
                   ("DBL1", "MyLib:PART", "Schottky, LCD boost", "diode"),
                   ("DBL2", "Device:D_Schottky", "LCD boost", "diode"))

    def test_connector_or_driver_of_a_display_is_typed_as_that(self):
        self.check(("LCD1", "Connector_Generic:Conn_01x16", "LCD", "connector"),
                   ("LCD2", "MyLib:Conn_LED_Matrix_Display", "LCD", "connector"),
                   ("DRV1", "Driver_Display:HT1621", "LCD driver", "ic"))

    def test_s_reference_is_no_switch_without_a_switch_word(self):
        self.check(("SAW2", "MyLib:B39162", "B39162B4300", "other"), ("SOL1", "MyLib:VALVE", "", "other"),
                   ("SC1", "Device:Solar_Cell", "Solar_Cell", "other"), ("SR1", "74xx:74HC165", "74HC165", "other"),
                   ("SENS1", "MyLib:MPU-9250", "MPU-9250", "other"))

    def test_switch_word_keeps_an_s_reference_a_switch(self):
        self.check(("SS1", "MyLib:10-XX6MM", "B3F-10XX", "switch"), ("SEL1", "MyLib:DIPSW", "", "switch"),
                   ("SEL2", "MyLib:PART", "DIP", "switch"), ("START1", "MyLib:PART", "Push Button", "switch"),
                   ("SEL3", "MyLib:PART", "SPDT", "switch"), ("SEL4", "MyLib:Rotary_Encoder", "", "switch"),
                   ("SA1", "MyLib:PART", "KEY", "switch"), ("SA2", "MyLib:Toggle_Switch", "", "switch"),
                   ("SA3", "MyLib:PART", "Power Switch", "switch"), ("SA4", "Switch:SW_Push", "", "switch"),
                   ("SA5", "MyLib:PART", "TS-1187A TACT", "switch"), ("SA6", "MyLib:TACTILE", "", "switch"),
                   ("SA7", "MyLib:PART", "SP4T", "switch"), ("SA8", "MyLib:PART", "DP3T", "switch"),
                   ("SA9", "MyLib:PART", "4PDT", "switch"), ("SA10", "MyLib:PART", "SP12T", "switch"))
        self.check_drawn(("SEL5", "MyLib:TS-1187A", "TS-1187A", "MyLib:SW-SMD_4P-L5.1", "", "switch"),
                         ("SEL6", "MyLib:MX1A-E1NW", "MX1A-E1NW", "MyLib:MX1AE1NW",
                          "Pushbutton Switches Full Travel, Mech. Keyswitch", "switch"))

    def test_switch_footprint_library_names_a_switch(self):
        for footprint in ("Button_Switch_SMD:Panasonic_EVQPUJ_EVQPUA", "Button_Switch_SMD:Nidec_Copal_CAS-120A",
                          "Button_Switch_SMD:Nidec_Copal_SH-7010A", "Button_Switch_THT:Nidec_Copal_SH-7010C",
                          "Button_Switch_THT:KSA_Tactile_SPST", "Rotary_Encoder:RotaryEncoder_Alps_EC11E",
                          "MyLib:RotaryEncoder_Alps_EC11E", "SparkFun-Switches:TACTILE-PTH-12MM",
                          "MyLib:TACTILE-PTH-12MM", "MX_Switches:MXOnly-6U-ReversedStabilizers"):
            self.check_drawn(("SEL1", "MyLib:PART", "PART", footprint, "", "switch"))

    def test_solder_bridge_or_shorting_link_is_a_jumper(self):
        self.check(("SB1", "MyLib:SJ", "NA", "jumper"), ("SEL1", "SJ", "Soldered", "jumper"),
                   ("SB2", "PCB_Utils:SB_Closed", "", "jumper"), ("SB3", "PCB_Utils:SB_Open", "", "jumper"),
                   ("SB4", "MyLib:SolderBridge_Open_X2", "5.1k", "jumper"), ("SL1", "MyLib:SOLDER-LINK-3", "", "jumper"),
                   ("SH1", "MyLib:SHORTNOHOLE", "Sgnd to Pgnd short", "jumper"), ("SH2", "JSHORTNORMAL", "", "jumper"),
                   ("SH3", "MyLib:PART", "SHORT-HA5", "jumper"), ("SH4", "MyLib:PART", "Short", "jumper"))
        self.check_drawn(("SB5", "MyLib:PART", "", "Jumper:SolderJumper-2_P1.3mm_Open", "", "jumper"),
                         ("SB6", "MyLib:PART", "", "", "Solder bridge (closed)", "jumper"))

    def test_link_reference_without_a_link_name_stays_other(self):
        self.check(("SB1", "MyLib:PART", "", "other"), ("SH1", "MyLib:PART", "", "other"), ("SL1", "MyLib:PART", "", "other"),
                   ("SB2", "MyLib:BELT", "Seatbelt", "other"), ("SENS1", "MyLib:PART", "Short range radar", "other"),
                   ("SU1", "MyLib:PART", "SJ1-3533", "other"), ("Short1", "uwRF:ShortCPW20", "ShortCPW20", "other"))
        self.check_drawn(("SENS2", "MyLib:BME280", "BME280", "", "Breakout, solder jumper selects the address", "other"))

    def test_sw_and_single_s_references_stay_switches(self):
        self.check(("S1", "MyLib:PART", "", "switch"), ("SW3", "MyLib:PART", "", "switch"),
                   ("SWR1", "MyLib:PART", "", "switch"), ("Switch1", "MyLib:PART", "", "switch"))

    def test_switch_word_inside_another_name_names_no_switch(self):
        self.check(("SMPS1", "MyLib:Switching_Regulator", "", "other"), ("SMPS2", "MyLib:PART", "Switching supply", "other"),
                   ("SE1", "MyLib:Ethernet_Switch", "", "other"), ("SE2", "MyLib:LoadSwitch", "", "other"),
                   ("SE3", "MyLib:PART", "Analog Switch", "other"), ("SE4", "MyLib:PART", "High-Side Switch", "other"),
                   ("SENS1", "MyLib:PART", "Hall Effect Switch", "other"), ("SE5", "MyLib:PART", "push-pull", "other"),
                   ("SC1", "MyLib:PART", "CONTACT", "other"),
                   ("SK1", "MyLib:PART", "Keystone", "other"), ("SO1", "MyLib:PART", "dip14", "other"))

    def test_tvs_array_numbered_lcda_names_no_display(self):
        self.check(("DA1", "MyLib:LCDA05", "LCDA05", "diode"), ("DT1", "MyLib:SLCDA05", "SLCDA05", "diode"),
                   ("DA2", "MyLib:PART", "LCDA15C-1", "diode"), ("DS1", "MyLib:LCD-A2X1C50TR", "LCD-A2X1C50TR", "other"))

    def test_dip_package_or_switch_footprint_library_names_no_switch(self):
        self.check_drawn(("SR1", "74xx:74HC595", "74HC595", "Package_DIP:DIP-16_W7.62mm_Socket", "", "other"),
                         ("SUM1", "MyLib:SN74HC283N", "SN74HC283N", "MyLib:DIP794W45P254L1969H508Q16", "", "other"),
                         ("ST1", "Keyboard_Library:Stabilizer_2u_MX", "Stabilizer_2u_MX",
                          "keyswitches:Stabilizer_MX_2u", "", "other"),
                         ("SID1", "SID", "8580", "Housings_DIP:DIP-28_W15.24mm", "", "other"),
                         ("SR2", "74xx:74HC595", "74HC595", "Local_DIP:DIP-16", "", "other"),
                         ("SIN1", "synth:AudioJack_Mono_3.5mm", "SINE_OUT", "MyLib:Jack",
                          "Audio Jack, 2 Poles (Mono / TS), Switched T Pole (Normalling)", "other"))

    def test_s_reference_with_a_connector_outline_is_a_connector(self):
        self.check(("SHIELD1", "ARDUINO_SHIELD_R3", "ARDUINO_SHIELD_R3", "connector"),
                   ("SHIELD2", "ARDUINO_MEGA_SHIELD", "", "connector"), ("SATA1", "SATA_CONN", "SATA_CONN", "connector"),
                   ("SYNC_1", "MyLib:PINHD-1X1", "PINHD-1X1", "connector"))
        self.check_drawn(("SENS1", "MyLib:AFH34-S08FIA-1H", "AFH34", "MyLib:FPC-SMD_8P-P0.50", "", "connector"),
                         ("SPI1", "MyLib:HIF3FC", "HIF3FC", "Connector_IDC:IDC-Header_2x10", "", "connector"),
                         ("SV1", "MyLib:MA04-1", "J8", "MyLib:PinSocket_1x04", "", "connector"))

    def test_connector_word_inside_another_name_or_on_a_solar_cell_names_no_connector(self):
        self.check(("SE1", "MyLib:Connectivity_Module", "", "other"), ("SH1", "MyLib:RF_Shield", "", "other"))
        self.check_drawn(("SC1", "Device:Solar_Cell", "Solar_Cell", "MyLib:PinHeader_1x02", "", "other"))

    def test_connector_symbol_outranks_the_first_letter(self):
        self.check(("YG_IN1", "Conn_Coaxial", "Y/G IN", "connector"), ("CN1", "local:Conn_01x04", "XH_B4B", "connector"),
                   ("TX1", "Conn_01x01", "TX0", "connector"), ("AUX-1", "Conn_02x04_Odd_Even", "Header 4X2", "connector"),
                   ("SPK1", "CONN_01X02", "SPK1", "connector"), ("XP1", "CONN_10X2", "Power", "connector"),
                   ("EXP1", "Conn_02x05_Odd_Even", "", "connector"), ("EXP2", "MyLib:Conn_BH1750", "", "connector"))

    def test_connector_symbol_keeps_holes_and_resistor_references(self):
        self.check(("XH1", "CONN_01X01", "SCREWHOLE", "other"), ("E1", "Conn_01x01", "Hole 3mm", "other"),
                   ("Hole1", "CONN_01X01", "", "mounting_hole"), ("RR1", "CONN_9", "RR10k", "resistor"))
        self.check_drawn(("E1", "CONN_01X01", "M3", "Mounting_Holes:MountingHole_3.2mm_M3", "", "other"),
                         ("E2", "CONN_01X01", "4-40", "MyLib:MECHANICAL_CLEARANCEHOLE_4_40", "", "other"))

    def test_conn_inside_another_symbol_name_names_no_connector(self):
        self.check(("EE1", "MyLib:Connection_Monitor", "", "other"), ("EE2", "MyLib:TE_Connectivity_Relay1", "", "relay"),
                   ("EE3", "MyLib:Quick_Disconnect", "", "other"),
                   ("QD1", "MyLib:Quick_Disconnect", "", "transistor"))

    def test_connector_symbol_without_a_reference_stays_other(self):
        self.check(("", "CONN_2", "", "other"), ("#J1", "CONN_2", "", "other"))


if __name__ == "__main__":
    unittest.main()
