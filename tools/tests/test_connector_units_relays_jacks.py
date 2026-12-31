"""Connectors drawn in several units, relay contacts on a connector, Ethernet jacks and transformers
that only their description, footprint or wiring names."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

import domain_detectors as dd  # noqa: E402
from kicad_types import build_analysis_context  # noqa: E402


def part(ref, ctype, value="", **kw):
    return {"reference": ref, "type": ctype, "value": value, "lib_id": "", "footprint": "", "description": "",
            "unit": 1, "pins": [], **kw}


def context(comps, nets, marked=()):
    """*nets*: ``{net: [(ref, pin number, pin name, pin type), ...]}``; *marked*: nets with a no-connect flag."""
    full = {n: {"name": n, "point_count": 0, "no_connect": n in marked, "has_pwr_flag": False, "labels": [],
                "pins": [dict(component=r, pin_number=num, pin_name=name, pin_type=kind)
                         for r, num, name, kind in pins]} for n, pins in nets.items()}
    return build_analysis_context(comps, full, {}, known_power_rails=set())


def signals(ref, count, first=1):
    return {f"SIG{i}": [(ref, str(i), "", "passive")] for i in range(first, first + count)}


class ConnectorUnits(unittest.TestCase):
    def units(self, ref="J1", numbers=(1, 2, 3), **kw):
        return [part(ref, "connector", "Backplane", lib_id="conn:Backplane", unit=u, **kw) for u in numbers]

    def test_each_audit_reports_the_connector_once_with_the_pins_of_all_units(self):
        ctx = context(self.units(), signals("J1", 6))
        (cg,) = dd.audit_connector_ground_distribution(ctx)
        self.assertEqual((cg["total_pins"], cg["signal_pins"]), (6, 6))
        (ep,) = dd.audit_esd_protection(ctx, [])
        self.assertEqual(ep["signal_nets"], [f"SIG{i}" for i in range(1, 7)])

    def test_debug_connector_in_units_is_one_interface(self):
        ctx = context(self.units(), {n: [("J1", str(i), n, "passive"), ("U1", str(i), "", "input")]
                                     for i, n in enumerate(("TCK", "TMS", "TDI", "TDO"))})
        self.assertEqual([(f["connector_ref"], f["status"]) for f in dd.detect_debug_interfaces(ctx)],
                         [("J1", "pass")])

    def test_headphone_jack_in_units_is_one_jack(self):
        comps = [part("J1", "connector", "Headphone_Jack", unit=u) for u in (1, 2)]
        self.assertEqual(len(dd.detect_headphone_jack(context(comps, signals("J1", 3)))), 1)

    def test_units_with_different_symbol_names_are_one_connector(self):
        comps = self.units()
        comps[2]["lib_id"] = "rescue:Backplane_old"
        self.assertEqual(len(dd.audit_connector_ground_distribution(context(comps, signals("J1", 6)))), 1)

    def test_two_references_stay_two_connectors(self):
        nets = {**signals("J1", 6), **signals("J2", 6, first=7)}
        comps = self.units("J1") + self.units("J2")
        self.assertEqual([f["ref"] for f in dd.audit_connector_ground_distribution(context(comps, nets))],
                         ["J1", "J2"])

    def test_different_parts_that_share_a_reference_stay_apart(self):
        a = part("J1", "connector", "USB_C", footprint="conn:USB")
        for b in (part("J1", "connector", "Header"), part("J1", "connector", "USB_C", footprint="conn:Pads"),
                  part("J1", "connector", "USB_C", footprint="conn:USB", lib_id="other:USB_C")):
            with self.subTest(b=b):
                self.assertEqual(len(dd.audit_esd_protection(context([a, b], signals("J1", 2)), [])), 2)

    def test_unannotated_parts_of_different_symbols_stay_apart(self):
        comps = [part("J?", "connector", "A", unit=1), part("J?", "connector", "B", unit=2)]
        self.assertEqual(len(dd.audit_esd_protection(context(comps, signals("J?", 2)), [])), 2)


class NoConnectOnDebugPins(unittest.TestCase):
    NETS = {"NC1": [("J1", "1", "TCK", "passive")], "NC2": [("J1", "2", "TMS", "passive")],
            "LOOP": [("J1", "3", "TDI", "passive"), ("J1", "4", "TDO", "passive")]}

    def test_marked_clock_and_mode_pins_are_no_debug_interface(self):
        comps = [part("J1", "connector", "FMC_LPC")]
        self.assertEqual(dd.detect_debug_interfaces(context(comps, self.NETS, marked=("NC1", "NC2"))), [])
        self.assertEqual(len(dd.detect_debug_interfaces(context(comps, self.NETS))), 1)

    def test_debug_connector_names_the_marked_pin_as_missing(self):
        nets = {"SWDIO": [("J1", "1", "SWDIO", "passive"), ("U1", "1", "", "bidirectional")],
                "NC1": [("J1", "2", "SWCLK", "passive")]}
        comps = [part("J1", "connector", "SWD"), part("U1", "ic", "MCU")]
        (f,) = dd.detect_debug_interfaces(context(comps, nets, marked=("NC1",)))
        self.assertEqual((f["status"], f["missing_pins"]), ("incomplete", ["SWCLK"]))

    def test_marker_on_a_net_that_reaches_another_part_does_not_hide_the_pin(self):
        nets = {n: [("J1", str(i), n, "passive"), ("U1", str(i), "", "bidirectional")]
                for i, n in enumerate(("SWDIO", "SWCLK"))}
        comps = [part("J1", "connector", "SWD"), part("U1", "ic", "MCU")]
        (f,) = dd.detect_debug_interfaces(context(comps, nets, marked=("SWCLK",)))
        self.assertEqual(f["status"], "pass")


class SingleWireDebug(unittest.TestCase):
    """A header with SWDIO wired and SWCLK marked no-connect, in front of an MCU with these pins."""
    def status(self, mcu_pins, through=None, header_net="DATA"):
        """*through*: the type of a two-pin part between the header and the first MCU pin."""
        nets = {header_net: [("J1", "2", "SWDIO", "passive")], "NC1": [("J1", "4", "SWCLK", "passive")]}
        far = "FAR" if through else header_net
        if through:
            nets[header_net].append(("X1", "1", "", "passive"))
            nets["FAR"] = [("X1", "2", "", "passive")]
        nets[far].append(("U1", "1", mcu_pins[0], "bidirectional"))
        comps = [part("J1", "connector", "WCH-Link SWD"),
                 part("U1", "ic", "MCU", pins=[{"number": str(i), "name": n} for i, n in enumerate(mcu_pins, 1)])]
        if through:
            comps.append(part("X1", through, ""))
        (f,) = dd.detect_debug_interfaces(context(comps, nets, marked=("NC1",)))
        return f["status"], f["missing_pins"]

    def test_one_wire_header_is_complete(self):
        self.assertEqual(self.status(["SWIO/PD1", "PD7/NRST"]), ("pass", []))

    def test_one_wire_header_behind_a_jumper_is_complete(self):
        self.assertEqual(self.status(["SWIO/PD1"], through="jumper"), ("pass", []))

    def test_two_wire_header_without_its_clock_is_incomplete(self):
        for pins in (["PA13/SWDIO", "PA14/SWCLK"], ["PA13/SWDIO"], ["SWIO/PA13", "SWCLK/PA14"],
                     ["PA13/SWIO", "PA14/SWDCLK"], ["PA13/SWIO", "PA14/SWC"]):
            with self.subTest(pins=pins):
                self.assertEqual(self.status(pins), ("incomplete", ["SWCLK"]))

    def test_another_part_between_header_and_mcu_says_nothing(self):
        self.assertEqual(self.status(["SWIO/PD1"], through="capacitor"), ("incomplete", ["SWCLK"]))


class RelayContacts(unittest.TestCase):
    def audit(self, relay_pins, relay=None, extra=None, others=()):
        """J1 with one pin on each of *relay_pins* ``(number, name, type)`` of K1."""
        nets = {f"N{i}": [("J1", str(i), "", "passive"), ("K1", *pin)] for i, pin in enumerate(relay_pins)}
        nets.update(extra or {})
        comps = [part("J1", "connector", "Screw"), relay or part("K1", "relay", "G5V-2", lib_id="Relay:G5V-2"),
                 *others]
        return dd.audit_connector_ground_distribution(context(comps, nets))

    CONTACTS = [(n, "", "passive") for n in ("11", "12", "14", "21", "22", "24")]

    def test_contacts_alone_need_no_ground(self):
        self.assertEqual(self.audit(self.CONTACTS), [])

    def test_only_the_other_nets_count_as_signals(self):
        extra = {f"IO{i}": [("J1", f"9{i}", "", "passive"), ("U1", str(i), "", "input")] for i in range(2)}
        (f,) = self.audit(self.CONTACTS, extra=extra, others=[part("U1", "ic", "MCU")])
        self.assertEqual((f["severity"], f["signal_pins"], f["total_pins"]), ("warning", 2, 8))

    def test_coil_pins_still_count(self):
        for coil in (("A1", "", "passive"), ("1", "COIL+", "passive"), ("2", "Coil_B", "passive"), ("3", "-", "input")):
            with self.subTest(coil=coil):
                (f,) = self.audit(self.CONTACTS + [coil])
                self.assertEqual(f["signal_pins"], 1)

    def test_contact_net_with_another_part_still_counts(self):
        extra = {"N0": [("J1", "0", "", "passive"), ("K1", "11", "", "passive"), ("U1", "1", "", "input")]}
        (f,) = self.audit(self.CONTACTS, extra=extra, others=[part("U1", "ic", "ADC")])
        self.assertEqual(f["signal_pins"], 1)

    def test_relay_typed_by_reference_letter_alone_is_no_relay(self):
        logic = [(str(i), "", "input" if i else "output") for i in range(6)]
        for relay, pins in ((part("K1", "relay", "74LS08", lib_id="jt74:74LS08"), logic),
                            (part("K1", "relay", "SW5", lib_id="lib:Switch/5P"), self.CONTACTS)):
            with self.subTest(value=relay["value"]):
                (f,) = self.audit(pins, relay=relay)
                self.assertEqual(f["signal_pins"], 6)

    def test_key_switches_are_no_relay(self):
        nets = {f"ROW{i}": [("J1", str(i), "", "passive"), (f"K{i}", "1", "", "passive")] for i in range(6)}
        comps = [part("J1", "connector", "Conn")] + [part(f"K{i}", "relay", "KEYSW") for i in range(6)]
        (f,) = dd.audit_connector_ground_distribution(context(comps, nets))
        self.assertEqual(f["signal_pins"], 6)

    def test_relay_without_the_word_is_known_by_its_untyped_pins(self):
        self.assertEqual(self.audit(self.CONTACTS, relay=part("K1", "relay", "G6K-2F", lib_id="eagle:G6K-2F")), [])

    def test_three_pin_part_on_a_relay_reference_is_no_relay(self):
        nets = {f"N{i}": [("J1", str(i), "", "passive"), (f"K{i // 3}", str(i % 3 + 1), "", "passive")]
                for i in range(6)}
        comps = [part("J1", "connector", "Screw")] + [part(f"K{i}", "relay", "CONN_3") for i in range(2)]
        (f,) = dd.audit_connector_ground_distribution(context(comps, nets))
        self.assertEqual(f["signal_pins"], 6)

    def test_relay_reference_with_an_underscore_is_a_relay(self):
        nets = {f"N{i}": [("J1", str(i), "", "passive"), ("K_S1", str(i), "", "passive")] for i in range(6)}
        comps = [part("J1", "connector", "Screw"), part("K_S1", "relay", "G6K-2F-5DC")]
        self.assertEqual(dd.audit_connector_ground_distribution(context(comps, nets)), [])

    def test_terminal_block_on_a_reference_that_starts_with_k_is_no_relay(self):
        nets = {f"N{i}": [("J1", str(i), "", "passive"), ("KF2", str(i), "", "passive")] for i in range(6)}
        comps = [part("J1", "connector", "Screw"), part("KF2", "relay", "KF142V-5.0-4P")]
        (f,) = dd.audit_connector_ground_distribution(context(comps, nets))
        self.assertEqual(f["signal_pins"], 6)

    def one_line(self, value="Screw", net="N1"):
        """The signals of a 5-pin connector with every pin on one relay contact net."""
        nets = {net: [("J1", str(i), "", "passive") for i in range(5)] + [("K1", "11", "", "passive")]}
        comps = [part("J1", "connector", value), part("K1", "relay", "G5V-2", lib_id="Relay:G5V-2")]
        return sum(f["signal_pins"] for f in dd.audit_connector_ground_distribution(context(comps, nets)))

    def test_rf_and_can_lines_through_a_contact_still_count(self):
        for value in ("ANTENNA", "TRANSMIT", "RECEIVE", "Transmitter", "RECEIVER", "Power and CAN", "Starter_CAN"):
            with self.subTest(value=value):
                self.assertEqual(self.one_line(value=value), 5)
        for net in ("RF23", "ANT", "/radio/TX_1", "RECEIVER_IN", "CANH", "CAN1_L", "G_CAN+", "BMS_CanH", "HSCANL",
                    "CANH_BMS", "CAN_HIGH", "can_lo", "CAN_{H}", "CANL1"):
            with self.subTest(net=net):
                self.assertEqual(self.one_line(net=net), 5)

    def test_words_that_only_contain_those_letters_do_not_count(self):
        for value, net in (("Conn_Lantern", "N1"), ("Screw", "PLANT"), ("Screw", "/RF/PUMP"), ("Screw", "SCANNER"),
                           ("AudioJack3", "L_Return"), ("Screw", "SCAN_LAMP"), ("Screw", "SCAN_L"),
                           ("Screw", "VULCAN_HEATER"), ("Screw", "CANLIGHT"), ("Screw", "TRASH_CAN"),
                           ("??? can't find PN", "N1")):
            with self.subTest(value=value, net=net):
                self.assertEqual(self.one_line(value, net), 0)

    def test_wires_between_connectors_still_count(self):
        nets = {f"N{i}": [("J1", str(i), "", "passive"), ("J2", str(i), "", "passive")] for i in range(5)}
        comps = [part("J1", "connector"), part("J2", "connector")]
        self.assertEqual([f["signal_pins"] for f in dd.audit_connector_ground_distribution(context(comps, nets))],
                         [5, 5])


LINES = ("TXP", "TXN", "RXP", "RXN")


class EthernetParts(unittest.TestCase):
    def board(self, comps, line_parts, extra=None):
        """A PHY with its four lines on *line_parts*, ``(ref, first pin)`` in order from the PHY: a part
        between two others has its far side on the next four pins."""
        nets = {n: [("U1", str(i), n, "bidirectional")] for i, n in enumerate(LINES)}
        names = list(LINES)
        for k, ref in enumerate(line_parts):
            for i, n in enumerate(names):
                nets[n].append((ref, str(i), "", "passive"))
            if k < len(line_parts) - 1:
                names = [f"{n}_{k}" for n in LINES]
                for i, n in enumerate(names):
                    nets[n] = [(ref, str(i + 8), "", "passive")]
        nets.update(extra or {})
        phy = part("U1", "ic", "LAN8720A", pins=[{"number": str(i), "name": n} for i, n in enumerate(LINES)])
        for c in comps:
            c["pins"] = [{"number": num, "name": name} for ps in nets.values() for r, num, name, _ in ps
                         if r == c["reference"]]
        (eth,) = dd.detect_ethernet_interfaces(context([phy, *comps], nets))
        return ([m["reference"] for m in eth["magnetics"]], [c["reference"] for c in eth["connectors"]],
                (eth.get("impedance_advisory") or {}).get("status"))

    def test_jack_and_transformer_named_in_their_descriptions(self):
        comps = [part("J8", "connector", "RJCSE538101", description="Ethernet Connectors RJ45;8 contacts"),
                 part("T1", "transformer", "H1102NL", description="TRANSFORMER, 1:1, 1PORT, 100BASE-TX, SMT")]
        self.assertEqual(self.board(comps, ("T1", "J8")), (["T1"], ["J8"], "pass"))

    def test_jack_named_by_its_footprint_without_a_transformer_is_reported(self):
        comps = [part("J8", "connector", "HC-WK88", footprint="lib:RJ45-TH_HC-WK88")]
        self.assertEqual(self.board(comps, ("J8",)), ([], ["J8"], "warning"))

    def test_described_jack_for_something_else_is_not_the_ethernet_jack(self):
        comps = [part("J8", "connector", "RS485", footprint="lib:RJ45_Amphenol")]
        extra = {"A": [("J8", "1", "", "passive"), ("U2", "1", "A", "bidirectional")]}
        self.assertEqual(self.board(comps + [part("U2", "ic", "MAX485")], (), extra), ([], [], None))

    def far_side(self, ref, pins):
        return {f"CT{i}": [(ref, f"9{i}", "", "passive")] for i in range(pins)}

    def test_unnamed_transformer_is_known_by_its_wiring_and_pin_count(self):
        comps = [part("J8", "connector", "RJ45"), part("T1", "transformer", "PT61018")]
        self.assertEqual(self.board(comps, ("T1", "J8"), self.far_side("T1", 4)), (["T1"], ["J8"], "pass"))

    def test_common_mode_choke_is_no_transformer(self):
        comps = [part("J8", "connector", "RJ45"), part("T1", "transformer", "ACM2012")]
        self.assertEqual(self.board(comps, ("T1", "J8")), ([], ["J8"], "warning"))

    def test_transformer_that_reaches_no_jack_is_not_counted(self):
        comps = [part("J8", "connector", "RJ45"), part("T1", "transformer", "EP13")]
        self.assertEqual(self.board(comps, ("T1",), self.far_side("T1", 12)), ([], ["J8"], "warning"))

    def test_transformer_on_the_jack_but_not_on_the_phy_is_not_counted(self):
        comps = [part("J8", "connector", "RJ45"), part("T1", "transformer", "EP13")]
        extra = {**self.far_side("T1", 12), "POE": [("J8", "7", "", "passive"), ("T1", "1", "", "passive")]}
        self.assertEqual(self.board(comps, ("J8",), extra), ([], ["J8"], "warning"))

    def test_single_pair_choke_is_no_transformer(self):
        comps = [part("J8", "connector", "RJ45"), part("T1", "transformer", "DLW32", description="1000BASE-T1 choke")]
        self.assertEqual(self.board(comps, ("T1", "J8")), ([], ["J8"], "warning"))


if __name__ == "__main__":
    unittest.main()
