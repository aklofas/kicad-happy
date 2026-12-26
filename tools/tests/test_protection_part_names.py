"""One list of ESD / TVS part names for ICs: protection-device detection, the power budget and the
differential-pair ESD credit read it. A name counts as a word of its own, so a part that only holds
the letters is no clamp, and an e-fuse from a protection library is a protector but no ESD array."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))

from kicad_types import build_analysis_context  # noqa: E402

ARRAYS = [("SRV05-4", "proj:SRV05-4"), ("SESRV05-4", "proj:X"), ("ESD224DQAR", "proj:ESD224"),
          ("ESD0524P", "ESD-TVS:ESD0524P"), ("C5451661", "proj:U_ESD_4ch"), ("NUF2221", "proj:NUF2221"),
          ("STF202-22T1G", "proj:STF202-22T1G"), ("USBUF02W6", "proj:USBUF"), ("USBULC6-2M6", "libs:X"),
          ("AOZ8904CIL", "proj:AOZ8904CIL"), ("PSM712-LF-T7", "proj:PSM712-LF-T7"), ("SM712", "p:SM712"),
          ("CM1213A", "p:CM1213A"), ("H5VU25U", "LCSC:H5VU25U"), ("SMDA05", "p:X"), ("SP721", "p:SP721"),
          ("SP3010-04UTG", "p:X"), ("SP0504BAHT", "p:X"), ("IP4220CZ6", "p:X"), ("GSG-IP4220CZ6", "p:X"),
          ("NUP3115UPMUTAG", "p:X"), ("ESDA14V2-2BF3", "libs:X"), ("TPESD0504C6", "p:X"),
          ("PESD5V0L2BT", "p:X"), ("TVS_4CHAN_ARRAY", "p:X"), ("2CH-TVS", "2CH-TVS"),
          ("IC_TPD2E001DZD", "p:X"), ("TPUSBLC6-4SC6", "p:X"), ("TPD12S520DBT", "p:X"),
          ("RCLAMP0524P", "p:X"), ("CDDFN10-3324P", "p:X"), ("XYZ", "Power_Protection:Foo")]
# Port protectors with a power switch clamp their data and CC lines too.
PORT_PROTECTORS = [("TPD3S014", "Power_Protection:TPD3S014"), ("TPD6S300A", "p:X"), ("TPD4S480RUKR", "p:X")]
SUPPLY_PROTECTORS = [("STEF4S", "Power_Protection:STEF4S"), ("STEF12PUR", "Power_Protection:X"),
                     ("NCP361SNT1G", "Power_Protection:NCP361SN"), ("NCP349MNAETBG", "Power_Protection:NCP349MN"),
                     ("eFuse", "Power_Protection:STEF4S")]
OTHERS = [("64K-SRAM", "mem:JESD21-C_3.7.5.4-8K_X8_SRAM"), ("BGB741L7ESD", "rf:BGB741L7ESD"),
          ("HIP4082IPZ", "drv:HIP4082xP"), ("OSC-DIP4", "osc:OSC-DIP4"), ("18F47Q10", "mcu:18F2747Q10_DIP40"),
          ("SP0256-AL2", "audio:SP0256-AL2"), ("ESP8266-ESP03", "mod:ESP8266-ESP03"),
          ("SSD1306", "sp02-stuff:SSD1306"), ("DTC114E", "digital:DTC114E"), ("DTC113Z", "digital:DTC113Z"),
          ("IP4853CX24", "nxp:IP4853CX24"), ("SN74CBTLV3257", "ti:SN74CBTLV3257_TVSOP"),
          ("TPD4207F", "toshiba:TPD4207F"), ("STPD01PUR", "st:STPD01PUR"), ("ESP300", "mod:ESP300"),
          ("SP3485", "Interface_UART:SP3485EN"), ("USBUFFER", "p:USBUFFER"), ("NuPhy", "p:NUPHY"),
          ("SPI", "p:LinesData"), ("LM1117", "SMDAssembly:LM1117"), ("microSD", "p:ModuleSD"),
          ("TPS25940", "Power_Management:TPS25940"), ("TXS0108E", "Logic_LevelTranslator:TXS0108EPW"),
          ("AP2112K-3.3", "Regulator_Linear:AP2112K-3.3"), ("RP2040", "MCU_RaspberryPi:RP2040")]


def _part(ref, ctype, value, lib_id, pins=()):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": lib_id, "description": "",
            "keywords": "", "mpn": "", "footprint": "",
            "pins": [{"number": n, "name": nm} for n, nm in pins]}


class Names(unittest.TestCase):
    def test_arrays_and_port_protectors(self):
        from detector_helpers import is_esd_array_ic, is_protection_ic
        for value, lib in ARRAYS + PORT_PROTECTORS:
            with self.subTest(value=value):
                self.assertTrue(is_esd_array_ic(_part("U1", "ic", value, lib)))
                self.assertTrue(is_protection_ic(_part("U1", "ic", value, lib)))

    def test_supply_protectors_are_no_arrays(self):
        from detector_helpers import is_esd_array_ic, is_protection_ic
        for value, lib in SUPPLY_PROTECTORS:
            with self.subTest(value=value):
                self.assertFalse(is_esd_array_ic(_part("U1", "ic", value, lib)))
                self.assertTrue(is_protection_ic(_part("U1", "ic", value, lib)))

    def test_a_named_array_on_a_supply_protector_symbol_is_an_array(self):
        from detector_helpers import is_esd_array_ic
        self.assertTrue(is_esd_array_ic(_part("U1", "ic", "USBLC6-2SC6", "Power_Protection:NCP361SN")))

    def test_names_that_only_hold_the_letters(self):
        from detector_helpers import is_protection_ic
        for value, lib in OTHERS:
            with self.subTest(value=value, lib=lib):
                self.assertFalse(is_protection_ic(_part("U1", "ic", value, lib)))

    def test_only_an_ic_is_an_array_ic(self):
        from detector_helpers import is_protection_ic
        self.assertFalse(is_protection_ic(_part("D1", "diode", "SRV05-4", "p:SRV05-4")))


def _ctx(value, lib):
    u = _part("U1", "ic", value, lib, [("1", "IO1"), ("2", "GND"), ("3", "IO2"), ("5", "VCC")])
    j = _part("J1", "connector", "USB_B", "Connector:USB_B", [("1", "VBUS"), ("2", "D-"), ("3", "D+"), ("4", "GND")])
    nets = {"USB_DM": [("U1", "1", "IO1", "passive"), ("J1", "2", "D-", "passive")],
            "USB_DP": [("U1", "3", "IO2", "passive"), ("J1", "3", "D+", "passive")],
            "GND": [("U1", "2", "GND", "power_in"), ("J1", "4", "GND", "passive")],
            "+5V": [("U1", "5", "VCC", "power_in"), ("J1", "1", "VBUS", "passive")]}
    full = {n: {"name": n, "point_count": 0, "no_connect": False, "labels": [],
                "pins": [dict(component=r, pin_number=p, pin_name=nm, pin_type=t) for r, p, nm, t in pins]}
            for n, pins in nets.items()}
    return build_analysis_context([u, j], full, {}, known_power_rails={"+5V", "GND"})


class Readers(unittest.TestCase):
    def _records(self, value, lib):
        from signal_detectors import detect_protection_devices
        return [(r["ref"], r["type"], r["protected_nets"], r["clamp_net"])
                for r in detect_protection_devices(_ctx(value, lib))]

    def _load(self, value, lib):
        from schematic.system_analyses import analyze_power_budget
        rail = analyze_power_budget(_ctx(value, lib), {})["rails"]["+5V"]
        return {i["ref"]: i["estimated_mA"] for i in rail["ics"]}

    def test_project_library_array_is_listed_and_only_leaks(self):
        self.assertEqual(self._records("SRV05-4", "proj:SRV05-4"),
                         [("U1", "esd_ic", ["USB_DM", "USB_DP"], "GND")])
        self.assertEqual(self._load("SRV05-4", "proj:SRV05-4"), {"U1": 0.005})

    def test_efuse_is_not_listed_and_draws_no_load_current(self):
        self.assertEqual(self._records("STEF4S", "Power_Protection:STEF4S"), [])
        self.assertEqual(self._load("STEF4S", "Power_Protection:STEF4S"), {"U1": 0.005})

    def test_gate_driver_is_not_listed_and_keeps_its_load(self):
        self.assertEqual(self._records("HIP4082IPZ", "drv:HIP4082xP"), [])
        self.assertEqual(self._load("HIP4082IPZ", "drv:HIP4082xP"), {"U1": 10})


if __name__ == "__main__":
    unittest.main()
