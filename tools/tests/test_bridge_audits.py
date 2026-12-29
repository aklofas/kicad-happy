import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
from kicad_types import build_analysis_context
from signal_detectors import audit_rail_sources, audit_power_pin_dc_paths


def _ctx(components, nets):
    # a pin is (ref, number, type) or (ref, number, type, name)
    full = {n: {"name": n, "pins": [dict(component=r, pin_number=p, pin_name=name[0] if name else "", pin_type=t)
                                    for r, p, t, *name in pins],
                "point_count": 0, "no_connect": False, "has_pwr_flag": False, "labels": []}
            for n, pins in nets.items()}
    return build_analysis_context(components, full, {}, known_power_rails={"+3V3", "VBUS"})


U = {"reference": "U1", "type": "ic", "value": "MCU"}
C = {"reference": "C1", "type": "capacitor", "value": "100n"}


class RailSources(unittest.TestCase):
    def test_open_jumper_is_rs002_and_bridged_is_rs003(self):
        comps = [U, {"reference": "JP1", "type": "jumper", "value": "SJ"}]
        nets = {"VBUS": [("JP1", "2", "passive")], "N_SYS": [("U1", "1", "power_in"), ("JP1", "1", "passive")]}
        ctx = _ctx(comps, nets)
        ctx.nets["VBUS"]["has_pwr_flag"] = True
        for state, rule in (("open", "RS-002"), ("bridged", "RS-003")):
            f = audit_rail_sources(ctx, solder_jumpers=[{"reference": "JP1", "default_state": state, "nets": ["N_SYS", "VBUS"]}])
            self.assertEqual([x["rule_id"] for x in f if x["nets"][0] == "N_SYS"], [rule], state)

    def test_three_net_jumper_is_ignored(self):
        comps = [U, {"reference": "JP1", "type": "jumper", "value": "SJ3"}]
        nets = {"VBUS": [("JP1", "2", "passive")], "N_SYS": [("U1", "1", "power_in"), ("JP1", "1", "passive")]}
        ctx = _ctx(comps, nets); ctx.nets["VBUS"]["has_pwr_flag"] = True
        f = audit_rail_sources(ctx, solder_jumpers=[{"reference": "JP1", "default_state": "bridged", "nets": ["N_SYS", "VBUS", "X"]}])
        self.assertEqual([x["rule_id"] for x in f if x["nets"][0] == "N_SYS"], ["RS-001"])

    def test_net_tie_makes_a_sourced_net_the_rail_source(self):
        comps = [U, {"reference": "NT1", "type": "net_tie", "value": "Net-Tie_2"}]
        nets = {"VDD": [("U1", "1", "power_in"), ("NT1", "2", "passive")],
                "Net-(C2-Pad2)": [("U1", "2", "power_out"), ("NT1", "1", "passive")]}
        ctx = _ctx(comps, nets)
        self.assertEqual([x["rule_id"] for x in audit_rail_sources(ctx) if x["nets"][0] == "VDD"], [])

    def test_net_tie_to_a_jumper_sourced_net_is_rs003(self):
        comps = [U, {"reference": "NT1", "type": "net_tie"}, {"reference": "JP1", "type": "jumper", "value": "SJ"}]
        nets = {"VDD": [("U1", "1", "power_in"), ("NT1", "2", "passive")],
                "N_T": [("NT1", "1", "passive"), ("JP1", "1", "passive")],
                "VBUS": [("JP1", "2", "passive")]}
        ctx = _ctx(comps, nets)
        ctx.nets["VBUS"]["has_pwr_flag"] = True
        f = audit_rail_sources(ctx, solder_jumpers=[{"reference": "JP1", "default_state": "bridged", "nets": ["N_T", "VBUS"]}])
        self.assertEqual([x["rule_id"] for x in f if x["nets"][0] == "VDD"], ["RS-003"])

    def test_duplicate_net_tie_reference_does_not_source(self):
        nt = {"reference": "NT?", "type": "net_tie"}
        nets = {"VDD": [("U1", "1", "power_in"), ("NT?", "2", "passive")],
                "Net-(C2-Pad2)": [("U1", "2", "power_out"), ("NT?", "1", "passive")]}
        ctx = _ctx([U, nt, dict(nt)], nets)
        self.assertEqual([x["rule_id"] for x in audit_rail_sources(ctx) if x["nets"][0] == "VDD"], ["RS-001"])


def _conn(ref, lib_id, value=None, kind="connector"):
    return {"reference": ref, "type": kind, "lib_id": lib_id, "value": value or lib_id.split(":")[-1]}


class OpenJumperBesideASupplyEntry(unittest.TestCase):
    """JP1 is open between the rail and +3V3, which a regulator drives."""

    def _audit(self, entry, entry_pin, rail="VCC", loaded=True):
        comps = [U, {"reference": "U2", "type": "ic", "value": "AMS1117-3.3"},
                 {"reference": "JP1", "type": "jumper", "value": "SolderJumper_2_Open"}, entry]
        rail_pins = [(entry["reference"], "1") + entry_pin, ("JP1", "1", "passive")]
        if loaded:
            rail_pins.append(("U1", "1", "power_in"))
        nets = {rail: rail_pins, "+3V3": [("U2", "2", "power_out"), ("JP1", "2", "passive")]}
        f = audit_rail_sources(_ctx(comps, nets), solder_jumpers=[
            {"reference": "JP1", "default_state": "open", "nets": [rail, "+3V3"]}])
        return [x for x in f if x["nets"][0] == rail]

    def assertSupplyEntry(self, found):
        self.assertEqual([(x["rule_id"], x["severity"]) for x in found], [("RS-001", "warning")])
        self.assertIn("(+3V3 via JP1)", found[0]["description"])
        self.assertEqual(found[0]["components"], [])

    def assertOpenJumperError(self, found):
        self.assertEqual([x["rule_id"] for x in found], ["RS-002"])
        self.assertEqual(found[0]["components"], ["JP1"])

    def test_open_jumper_beside_a_connector_is_rs001_naming_the_jumper(self):
        found = self._audit(_conn("J1", "Connector_Generic:Conn_01x02"), ("passive", "Pin_1"))
        self.assertSupplyEntry(found)
        self.assertTrue(found[0]["description"].endswith(
            " An open solder jumper also reaches a source (+3V3 via JP1); if nothing else supplies this net, "
            "the jumper must be closed."))

    def test_two_open_jumpers_ask_for_one_of_them(self):
        # a voltage-select pair: closing both would short +1V8 to +3V3
        comps = [U, {"reference": "U2", "type": "ic", "value": "AMS1117-3.3"},
                 {"reference": "U3", "type": "ic", "value": "AMS1117-1.8"},
                 {"reference": "JP4", "type": "jumper", "value": "SolderJumper_2_Open"},
                 {"reference": "JP5", "type": "jumper", "value": "SolderJumper_2_Open"},
                 _conn("J1", "Connector_Generic:Conn_01x02")]
        nets = {"VCC": [("J1", "1", "passive", "Pin_1"), ("JP4", "1", "passive"), ("JP5", "1", "passive"),
                        ("U1", "1", "power_in")],
                "+1V8": [("U3", "2", "power_out"), ("JP4", "2", "passive")],
                "+3V3": [("U2", "2", "power_out"), ("JP5", "2", "passive")]}
        f = audit_rail_sources(_ctx(comps, nets), solder_jumpers=[
            {"reference": "JP4", "default_state": "open", "nets": ["VCC", "+1V8"]},
            {"reference": "JP5", "default_state": "open", "nets": ["VCC", "+3V3"]}])
        (found,) = [x for x in f if x["nets"][0] == "VCC"]
        self.assertEqual(found["rule_id"], "RS-001")
        self.assertTrue(found["description"].endswith(
            " Open solder jumpers also reach a source (+1V8 via JP4, +3V3 via JP5); if nothing else supplies "
            "this net, one of these jumpers must be closed."), found["description"])

    def test_open_jumper_beside_a_battery_is_rs001(self):
        self.assertSupplyEntry(self._audit(_conn("BT1", "Device:Battery_Cell", kind="battery"), ("passive", "+")))

    def test_debug_vtref_on_a_loaded_rail_keeps_rs002(self):
        self.assertOpenJumperError(self._audit(_conn("J1", "Connector:Conn_ARM_JTAG_SWD_10"), ("power_in", "VTref")))

    def test_cortex_debug_vcc_on_a_loaded_rail_keeps_rs002(self):
        self.assertOpenJumperError(self._audit(_conn("J2", "SparkFun-Connectors:CORTEX_DEBUG_PTH"),
                                               ("bidirectional", "VCC")))
        # the symbol may be generic when the Value names the debug port
        self.assertOpenJumperError(self._audit(_conn("J2", "Connector_Generic:Conn_02x05_Odd_Even", "SWD"),
                                               ("passive", "VCC")))

    def test_debug_vtref_on_an_unloaded_rail_is_a_supply_entry(self):
        # a probe's target-voltage pin: the target powers the rail, JP1 lets the probe power the target
        self.assertSupplyEntry(self._audit(_conn("J7", "Connector:Conn_ARM_JTAG_SWD_10"), ("power_in", "VTref"),
                                           rail="TARGET_3V3", loaded=False))

    def test_generic_header_vcc_is_a_supply_entry(self):
        self.assertSupplyEntry(self._audit(_conn("J1", "Connector_Generic:Conn_01x04"), ("passive", "VCC")))

    def test_generic_header_used_as_swd_is_a_supply_entry(self):
        # Known limit: a debug header drawn with a generic symbol and unnamed pins cannot be told
        # from a power header, so its pin counts as a supply entry.
        self.assertSupplyEntry(self._audit(_conn("J1", "Connector_Generic:Conn_02x05_Odd_Even", "SWD"),
                                           ("passive", "Pin_1")))

    def test_open_jumper_with_no_supply_entry_keeps_rs002(self):
        self.assertOpenJumperError(self._audit({"reference": "C1", "type": "capacitor", "value": "100n"},
                                               ("passive", "1")))

    def test_an_unfitted_connector_or_battery_is_no_supply_entry(self):
        for entry in (_conn("J1", "Connector_Generic:Conn_01x02"), _conn("BT1", "Device:Battery_Cell", kind="battery")):
            self.assertOpenJumperError(self._audit({**entry, "dnp": True}, ("passive", "Pin_1")))


def _part(ref, kind, value="", **more):
    return {"reference": ref, "type": kind, "value": value, **more}


class OpenJumperBesideAFeed(unittest.TestCase):
    """JP1 is open between VCC, which powers U1, and +3V3, which U2 drives; another part or a sheet
    entry on VCC may feed it."""

    def _audit(self, comps=(), nets=None, vcc=(), flagged=(), labels=(), alone=False, regulators=None,
               transistors=None, jumpers=()):
        comps = [U, _part("U2", "ic", "AMS1117-3.3"), _part("JP1", "jumper", "SolderJumper_2_Open"), *comps]
        ctx = _ctx(comps, {"VCC": [("U1", "1", "power_in"), ("JP1", "1", "passive"), *vcc],
                           "+3V3": [("U2", "2", "power_out"), ("JP1", "2", "passive")], **(nets or {})})
        ctx.standalone_sheet = alone
        for net in flagged:
            ctx.nets[net]["has_pwr_flag"] = True
        ctx.nets["VCC"]["labels"] = list(labels)
        f = audit_rail_sources(ctx, power_regulators=regulators, transistor_circuits=transistors, solder_jumpers=[
            {"reference": "JP1", "default_state": "open", "nets": ["VCC", "+3V3"]}, *jumpers])
        (found,) = [x for x in f if x["nets"][0] == "VCC"]
        if found["rule_id"] == "RS-001":
            self.assertEqual(found["severity"], "warning")
            self.assertIn("(+3V3 via JP1)", found["description"])
        return found["rule_id"]

    def _series(self, part, far=(("J1", "1", "passive", "Pin_1"),), more=(), nets=None, **kw):
        """*part* joins VCC to the net VIN_RAW, which holds *far*."""
        ref = part["reference"]
        return self._audit([part, _conn("J1", "Connector_Generic:Conn_01x02"), *more],
                           {"VIN_RAW": [(ref, "2", "passive"), *far], **(nets or {})}, [(ref, "1", "passive")], **kw)

    def test_a_series_part_from_a_connector(self):
        for part, rule in ((_part("F1", "fuse", "1A"), "RS-001"), (_part("FB1", "ferrite_bead", "600R"), "RS-001"),
                           (_part("L1", "inductor", "10u"), "RS-001"), (_part("R1", "resistor", "0R"), "RS-001"),
                           (_part("R1", "resistor", "1"), "RS-001"), (_part("R1", "resistor", "10"), "RS-002"),
                           (_part("R1", "resistor", "DNP"), "RS-002"), (_part("C1", "capacitor", "100n"), "RS-002"),
                           (_part("F1", "fuse", "1A", dnp=True), "RS-002")):
            self.assertEqual(self._series(part), rule, part)

    def test_a_series_part_from_a_sourced_net(self):
        source = [("U3", "2", "power_out")]
        self.assertEqual(self._series(_part("F1", "fuse"), source, [_part("U3", "ic")]), "RS-001")
        self.assertEqual(self._series(_part("F1", "fuse"), (), flagged=["VIN_RAW"]), "RS-001")
        self.assertEqual(self._audit([_part("F1", "fuse"), _part("NT1", "net_tie"), _part("U3", "ic")], {
            "VIN_RAW": [("F1", "2", "passive"), ("NT1", "1", "passive")],
            "VIN_TIED": [("NT1", "2", "passive"), ("U3", "2", "power_out")]}, [("F1", "1", "passive")]), "RS-001")

    def test_a_series_part_from_a_net_with_no_supply(self):
        self.assertEqual(self._series(_part("F1", "fuse"), [("U3", "2", "power_in")], [_part("U3", "ic")]), "RS-002")
        # a logic output is no supply, and neither is a power symbol in a whole design
        self.assertEqual(self._series(_part("R1", "resistor", "0R"), [("U3", "2", "output")], [_part("U3", "ic")]), "RS-002")
        self.assertEqual(self._series(_part("F1", "fuse"), [("#PWR01", "1", "power_in")]), "RS-002")

    def test_a_series_part_from_an_unfitted_connector_or_a_debug_reference(self):
        far = [("J2", "1", "passive", "VTref")]
        self.assertEqual(self._series(_part("F1", "fuse"), far, [_conn("J2", "Connector:Conn_ARM_JTAG_SWD_10")]), "RS-002")
        self.assertEqual(self._series(_part("F1", "fuse"), far, [
            {**_conn("J2", "Connector_Generic:Conn_01x02"), "dnp": True}]), "RS-002")

    def test_a_part_on_more_than_two_nets_joins_none_of_them(self):
        # element 1 of the array leads from VCC to a dead net, element 2 to a signal on the connector
        array = {"N_DEAD": [("RN1", "8", "passive")], "SIG": [("RN1", "2", "passive"), ("U1", "5", "input")]}
        self.assertEqual(self._series(_part("RN1", "resistor", "0R"), [("J1", "1", "passive", "Pin_1")], nets=array), "RS-002")
        # a memory chip typed as a fuse by its reference
        ram = {"D0": [("F16", "9", "bidirectional", "D0")]}
        self.assertEqual(self._series(_part("F16", "fuse", "MB8464A"), nets=ram), "RS-002")

    def test_a_part_to_ground_is_no_feed_though_a_connector_is_on_ground(self):
        ground = {"GND": [("J1", "2", "passive", "Pin_2"), ("Q1", "2", "passive", "S"), ("L1", "2", "passive")]}
        for part, pin in ((_part("Q1", "transistor"), ("Q1", "3", "passive", "D")),
                          (_part("L1", "inductor", "10u"), ("L1", "1", "passive"))):
            self.assertEqual(self._audit([part, _conn("J1", "Connector_Generic:Conn_01x02")], ground, [pin]), "RS-002", part)

    def test_the_inductor_of_a_converter_that_the_rail_feeds(self):
        far = [("U3", "2", "power_out", "SW")]
        boost = {"ref": "U3", "sw_net": "VIN_RAW", "output_rail": "VBOOST"}
        self.assertEqual(self._series(_part("L1", "inductor", "10u"), far, [_part("U3", "ic")], regulators=[boost]), "RS-002")

    def test_a_closed_jumper_from_a_connector(self):
        for state, nets, rule in (("bridged", ["VCC", "VIN_RAW"], "RS-001"), ("unknown", ["VCC", "VIN_RAW"], "RS-002"),
                                  ("bridged", ["VCC", "VIN_RAW", "VAUX"], "RS-002")):
            self.assertEqual(self._series(_part("JP2", "jumper"), jumpers=[
                {"reference": "JP2", "default_state": state, "nets": nets}]), rule, (state, nets))

    def _transistor(self, vcc_pin, far_pin, far=(("J1", "1", "passive", "Pin_1"),), more=(), nets=None, **kw):
        q1 = _part("Q1", "transistor", "Q", **kw.pop("part", {}))
        return self._audit([q1, _conn("J1", "Connector_Generic:Conn_01x02"), *more],
                           {"VIN_RAW": [("Q1", "2", "passive", far_pin), *far],
                            "Q1_CTRL": [("Q1", "1", "input", "G")], **(nets or {})},
                           [("Q1", "3", "passive", vcc_pin)], **kw)

    def test_a_transistor_channel_from_a_connector(self):
        for vcc_pin, far_pin, rule in (("D", "S", "RS-001"), ("S", "D", "RS-001"), ("C", "E", "RS-001"),
                                       ("D", "G", "RS-002"), ("B", "E", "RS-002")):
            self.assertEqual(self._transistor(vcc_pin, far_pin), rule, (vcc_pin, far_pin))
        self.assertEqual(self._transistor("D", "S", part={"dnp": True}), "RS-002")

    def test_a_half_bridge_output_is_no_feed(self):
        self.assertEqual(self._transistor(
            "D", "S", [("J1", "1", "passive", "Pin_1"), ("Q2", "3", "passive", "D")], [_part("Q2", "transistor")],
            {"GND": [("Q2", "2", "passive", "S")]}), "RS-002")

    def test_the_output_of_a_high_side_switch_is_no_feed(self):
        # Q1's gate is driven by U1: VCC on the source is the switch's input, VCC on the drain its output
        for vcc_pin, far_pin, source, drain, rule in (("S", "D", "VCC", "VIN_RAW", "RS-002"),
                                                      ("D", "S", "VIN_RAW", "VCC", "RS-001")):
            circuit = {"reference": "Q1", "type": "mosfet", "is_pchannel": True, "source_net": source,
                       "drain_net": drain, "gate_net": "Q1_CTRL"}
            self.assertEqual(self._transistor(vcc_pin, far_pin, transistors=[circuit]), rule, vcc_pin)

    def test_a_power_symbol_is_an_entry_only_in_a_sheet_read_alone(self):
        for ref in ("#PWR01", "PWR1"):
            for more, alone, rule in (({}, True, "RS-001"), ({}, False, "RS-002"),
                                      ({"_power_scope": "local"}, True, "RS-002")):
                self.assertEqual(self._audit([_part(ref, "power_symbol", "VCC", **more)], alone=alone,
                                             vcc=[(ref, "1", "power_in")]), rule, (ref, more, alone))

    def test_a_label_that_leaves_a_sheet_read_alone_is_an_entry(self):
        for kind, name, alone, rule in (("global_label", "VCC", True, "RS-001"),
                                        ("hierarchical_label", "VCC", True, "RS-001"),
                                        ("hierarchical_label", "/child/VCC", True, "RS-002"),
                                        ("label", "VCC", True, "RS-002"), ("global_label", "VCC", False, "RS-002"),
                                        ("hierarchical_label", "VCC", False, "RS-002")):
            self.assertEqual(self._audit(labels=[{"name": name, "type": kind}], alone=alone), rule, (kind, name, alone))


class PowerSymbolIsNoLoad(unittest.TestCase):
    def test_a_power_symbol_without_a_hash_reference(self):
        for ref in ("#PWR01", "PWR1"):
            (found,) = audit_rail_sources(_ctx([_part(ref, "power_symbol", "VCC")], {"VCC": [(ref, "1", "power_in")]}))
            self.assertEqual((found["rule_id"], found["confidence"]), ("RS-001", "heuristic"), ref)
            self.assertIn("carries only power-symbol pins (no part's power input)", found["description"])


class PowerPinPaths(unittest.TestCase):
    def _board(self, bridge):
        comps = [U, C, bridge]
        nets = {"+3V3": [(bridge["reference"], "1", "passive")],
                "N_U1": [("U1", "1", "power_in"), (bridge["reference"], "2", "passive"), ("C1", "1", "passive")],
                "GND": [("C1", "2", "passive")]}
        return _ctx(comps, nets)

    def test_bridge_kinds(self):
        for comp, expect in (
            ({"reference": "R1", "type": "resistor", "value": "0R"}, 0),
            ({"reference": "R1", "type": "resistor", "value": "1"}, 0),
            ({"reference": "R1", "type": "resistor", "value": "1.1"}, 0),
            ({"reference": "R1", "type": "resistor", "value": "1k5"}, 1),
            ({"reference": "R1", "type": "resistor", "value": "DNP"}, 1),
            ({"reference": "R1", "type": "resistor", "value": "100", "dnp": True}, 1),
            ({"reference": "L1", "type": "inductor", "value": "10u"}, 0),
            ({"reference": "FB1", "type": "ferrite_bead", "value": "600R"}, 0),
            ({"reference": "F1", "type": "fuse", "value": "1A"}, 0),
        ):
            f = audit_power_pin_dc_paths(self._board(comp))
            self.assertEqual(len([x for x in f if x["rule_id"] == "PP-001"]), expect, comp)

    def test_net_tie_bridges_and_a_ground_tied_pin_is_a_ground_pin(self):
        f = audit_power_pin_dc_paths(self._board({"reference": "NT1", "type": "net_tie"}))
        self.assertEqual(len([x for x in f if x["rule_id"] == "PP-001"]), 0)
        comps = [U, C, {"reference": "NT1", "type": "net_tie"}]
        ctx = _ctx(comps, {"GND": [("C1", "2", "passive"), ("NT1", "1", "passive")],
                           "AGND": [("U1", "1", "power_in"), ("NT1", "2", "passive"), ("C1", "1", "passive")]})
        self.assertEqual([x for x in audit_power_pin_dc_paths(ctx) if x["rule_id"] == "PP-001"], [])

    def test_jumper_bridges_only_when_detected_bridged(self):
        jp = {"reference": "JP1", "type": "jumper", "value": "SJ"}
        for sj, expect in (([{"reference": "JP1", "default_state": "bridged", "nets": ["+3V3", "N_U1"]}], 0),
                           ([{"reference": "JP1", "default_state": "open", "nets": ["+3V3", "N_U1"]}], 1),
                           ([], 1)):
            f = audit_power_pin_dc_paths(self._board(jp), solder_jumpers=sj)
            self.assertEqual(len([x for x in f if x["rule_id"] == "PP-001"]), expect, sj)

    def test_duplicate_ref_is_last_wins(self):
        res = {"reference": "R1", "type": "resistor", "value": "0R"}
        dio = {"reference": "R1", "type": "diode", "value": "1N4148"}
        for comps, expect in (([U, C, res, dio], 1), ([U, C, dio, res], 0)):
            ctx2 = _ctx(comps, {"+3V3": [("R1", "1", "passive")],
                                "N_U1": [("U1", "1", "power_in"), ("R1", "2", "passive"), ("C1", "1", "passive")],
                                "GND": [("C1", "2", "passive")]})
            f = audit_power_pin_dc_paths(ctx2)
            self.assertEqual(len([x for x in f if x["rule_id"] == "PP-001"]), expect, [c["type"] for c in comps])


if __name__ == "__main__":
    unittest.main()
