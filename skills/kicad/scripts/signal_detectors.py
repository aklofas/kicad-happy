"""
Signal path detector functions extracted from analyze_signal_paths().

Each detector takes an AnalysisContext (ctx) and returns its detection results.
Some detectors also take prior results for cross-references.
"""

import math
import re
from dataclasses import dataclass

from kicad_core.parts import (
    _LOAD_TYPE_KEYWORDS,
    is_load_switch_part,
    is_power_mux_part,
    names_load_switch,
    names_npn_bjt,
    names_pchannel_fet,
    names_sense_amp,
    is_instrumentation_amp,
    names_transconductance_amp,
    lookup_regulator_vref as _lookup_regulator_vref,
    is_negative_output_part,
    fixed_vout_is_explicit,
    fixed_vout_is_table_code,
    is_78_switching_module,
    lookup_switching_freq,
    default_switching_freq,
    match_known_switching as _match_known_switching,
)
from kicad_core.classify import classify_ic_function, classify_jumper_default_state, gpio_port_pins, in_stock_oscillator_library, names_other_part
from kicad_core.values import component_value, format_frequency as _format_frequency, parse_value
from kicad_core.netnames import (
    is_earth_name,
    is_ground_name,
    is_negative_rail_name,
    is_power_net_name,
    is_usb_data_net_name,
    is_vss_name,
    negative_split_rails,
    net_leaf,
    shown_leaf,
    parse_voltage_from_net_name as _parse_voltage_from_net_name,
)
from kicad_core.netquery import build_bridge_facts, build_ref_pins, conductor_of, tie_conductors
from schematic.erc_pins import pin_kind
from schematic.reader import _expand_stacked
from schematic.system_analyses import _LED_DATA_PINS
from kicad_core.passives import crystal_load_legs
from kicad_types import AnalysisContext
from finding_schema import make_provenance, make_finding, Det
from detector_helpers import index_two_pin_components, get_components_by_type, get_unique_ics, is_tvs_diode, resistor_far_net, symbol_name
from detector_helpers import group_members, group_part, group_reps, group_value, is_fitted, parallel_groups
from detector_helpers import is_addressable_led, is_esd_array_ic, is_safety_rated_cap, led_string
from detector_helpers import I2C_SCL_WORD, I2C_SDA_WORD, not_i2c_despite_name, rail_behind_bridged_jumper

from lookup_helpers import get_facts, has_data, best, facts_trusted


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

# Gate-drive bootstrap pins: their supply is a capacitor to the switch node,
# so having no DC path to a rail is the datasheet circuit, not a fault. Many
# vendor symbols type them power_in. Same names detect_power_regulators uses.
_BOOTSTRAP_PIN_TOKENS = frozenset({"BST", "BOOT", "BOOTSTRAP", "CBST"})
# The same pins under the names that mean nothing else (BTST on TI chargers, VBST on TI
# D-CAP converters, CBOOT on LM5xxx / LM6xxxx). Regulator detection keeps the shorter set:
# with these names BQ chargers would be read as regulators.
_BOOTSTRAP_CAP_PIN_TOKENS = _BOOTSTRAP_PIN_TOKENS | {"BTST", "VBST", "CBOOT"}
# Bootstrap pin names that also name other pins (a 6522's CB1, a 6809's BS, a display's BS0, a
# bridge driver's HB1 gate output): such a pin is a bootstrap only when a capacitor joins it to
# another pin of its own part, the switch node (HB-HS, CB-SW, VB-VS, BOOST-SW). Each name as a
# datasheet's pin-function table gives it:
#   HB     UCC27211 (TI SLUSAT7H, Table 4-1 Pin Functions, p4): bootstrap capacitor HB to HS
#   CB     LMR51430 (TI SLUSEF4A, Table 6-1 Pin Functions, p3): 100 nF from CB to SW
#   BS     AP3503 (Diodes DS41526 Rev. 2-2, Pin Descriptions, p2): capacitor from BS to SW
#   BOOST  MCP16331 (Microchip DS20005308D, Table 3-1, p11): capacitor from BOOST to SW
#   VB     IR2110 (Infineon PD60147 rev.V, Lead Definitions, p4): floating supply, VS its return
_BOOTSTRAP_CAP_ONLY_TOKENS = frozenset({"HB", "CB", "BS", "BOOST", "VB"})
# Net names of a return that is not the board ground (POE_RTN, AD_RETURN)
_RETURN_NET_TOKENS = frozenset({"RTN", "RET", "RETURN"})


# Regulator output pin names (exact parts of a composite pin name).
_VOUT_PIN_NAMES = frozenset({"VOUT", "VO", "OUT", "OUTPUT"})


def _classify_load(ctx: AnalysisContext, net_name, exclude_ref):
    """Classify what's on a net as a load type.

    Checks net name keywords first (motor, heater, fan, solenoid, valve,
    pump, relay, speaker, buzzer, lamp) for cases where the net name
    reveals the load type better than the connected components.
    Falls back to component-type classification.
    """
    # Net name keyword classification — catches loads driven through
    # connectors or across sheet boundaries where component type alone
    # would just show "connector" or "other"
    if net_name:
        nu = net_name.upper()
        for load_type, keywords in _LOAD_TYPE_KEYWORDS.items():
            if any(kw in nu for kw in keywords):
                return load_type

    comps = ctx.nq.components_on_net(net_name, exclude_refs={exclude_ref})
    types = {c["type"] for c in comps}
    if "inductor" in types:
        return "inductive"
    if "led" in types:
        return "led"
    if types == {"resistor"} or types == {"resistor", "capacitor"}:
        return "resistive"
    if "connector" in types:
        return "connector"
    if "ic" in types:
        return "ic"
    if "transistor" in types:
        return "transistor"  # cascaded
    return "other"


# Quartz tuning forks start near 10 kHz; SAW resonators and clock oscillators reach hundreds of MHz.
_CRYSTAL_MIN_HZ = 1e3
_CRYSTAL_MAX_HZ = 1e9
# A decimal that stands alone or leads the value, with no unit: "7.3728", "27.145 3OT", "32,768 Hz".
_BARE_DECIMAL = re.compile(r'(\d{1,3})[.,](\d+)\s*(hz)?(?:\s|$)', re.IGNORECASE)


def _crystal_range(freq_hz: float | None) -> float | None:
    """*freq_hz* when it is a frequency a crystal, resonator or clock oscillator can have."""
    if freq_hz is not None and _CRYSTAL_MIN_HZ <= freq_hz <= _CRYSTAL_MAX_HZ:
        return freq_hz
    return None


def _parse_crystal_frequency(value_str: str) -> float | None:
    """Parse crystal frequency from value string or part number.

    Tries parse_value() first, then regex for embedded MHz/kHz/Hz patterns
    like "YIC-12M20P2" → 12e6, "ABM8-25.000MHZ" → 25e6.  A reading outside
    1 kHz-1 GHz is not a crystal frequency (a part number, a capacitance, a
    count) and is dropped.  A decimal with no unit is in MHz ("7.3728"),
    except 32.768, which is the 32.768 kHz watch crystal.
    """
    if not value_str:
        return None
    result = _crystal_range(parse_value(value_str))
    if result is not None:
        return result
    # Explicit MHz/kHz/Hz in value. A comma between digits is a decimal mark ("9,84375 MHz")
    # only in a number that stands alone with at most three integer digits; in
    # "HC49,16MHz" and "3225,16MHz" the digits before the comma are a package code.
    for unit, scale in (('[Mm][Hh][Zz]', 1e6), ('[Kk][Hh][Zz]', 1e3), ('[Hh][Zz]', 1.0)):
        m = re.search(r'(?<![A-Za-z0-9.,])(\d{1,3},\d+)\.?[\s_]*' + unit, value_str)
        if not m:
            m = re.search(r'(\d+\.?\d*)[\s_]*' + unit, value_str)
        if m:
            result = _crystal_range(float(m.group(1).replace(",", ".")) * scale)
            if result is not None:
                return result
    # MPN patterns: "YIC-12M20P2" → 12MHz, "-25M000" → 25MHz
    m = re.search(r'[-_](\d+)[Mm]\d', value_str)
    if m:
        return _crystal_range(float(m.group(1)) * 1e6)
    # a `_` field that carries a unit wins over a bare number (a package code):
    # "3225_16M", "2520_26M_10pF"; else the first field: "32768_1206_12.5pF"
    fields = value_str.split("_")
    for field in fields:
        if re.search(r'[A-Za-z]', field):
            result = _crystal_range(parse_value(field))
            if result is not None:
                return result
    # package sizes are four digits (3225, 2016), so a bare first field must have five
    if re.match(r'\d{5}', fields[0]):
        result = _crystal_range(parse_value(fields[0]))
        if result is not None:
            return result
    s = value_str.strip()
    m = _BARE_DECIMAL.match(s)
    if m:
        if (m.group(1), m.group(2)) == ("32", "768"):
            return 32768.0
        if not m.group(3):
            return _crystal_range(float(f"{m.group(1)}.{m.group(2)}") * 1e6)
    # "8m": a lone lower-case m is mega here, a crystal has no millihertz
    m = re.fullmatch(r'(\d+\.?\d*)\s*m', s)
    if m:
        return _crystal_range(float(m.group(1)) * 1e6)
    return None


# Typical crystal load capacitance by frequency — used as fallback when the
# crystal value string doesn't include a pF specification.
# Sources: ECS crystal catalog (2024), Abracon AB series, Murata SA series.
_CRYSTAL_DEFAULT_CL = {
    32768: 12.5,         # Watch crystals: almost universally 12.5 pF
    100e3: 12.5,
    1e6: 12.5,
    2e6: 12.5,
    3.579545e6: 20.0,    # NTSC colorburst — historically 20 pF
    4e6: 12.5,
    8e6: 18.0,
    10e6: 20.0,
    12e6: 20.0,
    16e6: 20.0,
    20e6: 18.0,
    24e6: 10.0,           # 24 MHz: 10 pF (STM32 standard)
    25e6: 10.0,           # 25 MHz: 10 pF (Ethernet PHY standard)
    26e6: 10.0,           # 26 MHz: 10 pF (Bluetooth/WiFi common)
    27e6: 10.0,
    32e6: 10.0,
    48e6: 10.0,
}


def _crystal_default_cl(freq_hz: float) -> float | None:
    """Look up typical crystal load capacitance for a given frequency.

    Returns CL in pF or None if frequency is unknown. Uses exact match
    first (within 1% tolerance), then falls back to frequency-band default.
    """
    if not freq_hz or freq_hz <= 0:
        return None
    # Exact match (within 1% tolerance for frequency rounding)
    for table_freq, cl in _CRYSTAL_DEFAULT_CL.items():
        if abs(freq_hz - table_freq) / table_freq < 0.01:
            return cl
    # Broad frequency-band fallback
    if freq_hz <= 100e3:
        return 12.5
    elif freq_hz <= 4e6:
        return 12.5
    elif freq_hz <= 16e6:
        return 18.0
    elif freq_hz <= 30e6:
        return 10.0
    else:
        return 10.0


# ---------------------------------------------------------------------------
# Divider purpose classification
# ---------------------------------------------------------------------------

def _classify_divider_purpose(divider: dict) -> str:
    """Classify a voltage divider's purpose from connected pin names.

    Examines mid_point_connections pin names and the is_feedback flag to
    determine: adc_input, feedback, bias, reference, enable_threshold, or unknown.
    """
    if divider.get("is_feedback"):
        return "feedback"

    mid_pins = divider.get("mid_point_connections", [])
    for mp in mid_pins:
        pn = mp.get("pin_name", "").upper()
        if not pn:
            continue
        # ADC / analog input
        if any(k in pn for k in ("ADC", "AIN", "ANALOG")):
            return "adc_input"
        # Feedback
        if any(k in pn for k in ("FB", "FEEDBACK")):
            return "feedback"
        # Enable / shutdown threshold
        if any(k in pn for k in ("EN", "ENABLE", "SHDN")):
            return "enable_threshold"
        # Comparator / reference / threshold
        if any(k in pn for k in ("COMP", "REF", "THRESH")):
            return "reference"
        # Bias input (opamp, comparator non-inverting/inverting)
        if any(k in pn for k in ("IN+", "IN-", "INP", "INM")):
            return "bias"

    return "unknown"


# ---------------------------------------------------------------------------
# Detectors
# ---------------------------------------------------------------------------

def detect_voltage_dividers(ctx: AnalysisContext) -> dict:
    """Detect voltage dividers and feedback networks.

    Returns dict with keys ``voltage_dividers`` and ``feedback_networks``.
    """
    voltage_dividers: list[dict] = []
    feedback_networks: list[dict] = []

    # ---- Voltage Dividers ----
    # Two resistors in series between different nets, with a mid-point net; parallel
    # resistors on one arm count as one equivalent resistor. Unfitted parts form no divider.
    resistors = group_reps(ctx, [c for c in get_components_by_type(ctx, "resistor", with_parsed_values=True)
                                 if is_fitted(c)])
    resistor_nets, net_to_resistors = index_two_pin_components(ctx, resistors)

    # Check pairs of resistors that share a net (potential dividers)
    vd_seen = set()  # track (r1, r2) pairs to avoid duplicates
    for net_name, refs in net_to_resistors.items():
        if len(refs) < 2:
            continue
        for i, r1_ref in enumerate(refs):
            r1_n1, r1_n2 = resistor_nets[r1_ref]
            for r2_ref in refs[i + 1:]:
                pair_key = (min(r1_ref, r2_ref), max(r1_ref, r2_ref))
                if pair_key in vd_seen:
                    continue
                vd_seen.add(pair_key)

                r2_n1, r2_n2 = resistor_nets[r2_ref]
                # Looked up per pair: the orientation swap below must not carry into the next pair
                r1 = ctx.comp_lookup[r1_ref]
                r2 = ctx.comp_lookup[r2_ref]

                # Find shared net (mid-point)
                r1_nets = {r1_n1, r1_n2}
                r2_nets = {r2_n1, r2_n2}
                shared = r1_nets & r2_nets
                if len(shared) != 1:
                    continue

                mid_net = shared.pop()
                top_net = (r1_nets - {mid_net}).pop()
                bot_net = (r2_nets - {mid_net}).pop()

                # Reject if mid-point is a power rail with many connections —
                # that's a power bus, not a divider output. Real divider mid-points
                # connect to 2 resistors + maybe an IC input (≤4 connections).
                if ctx.is_power_net(mid_net) or ctx.is_ground(mid_net) or is_earth_name(mid_net):
                    mid_pin_count = len(ctx.nets.get(mid_net, {}).get("pins", []))
                    if mid_pin_count > 4:
                        continue

                # Normalize orientation FIRST so the ordering of
                # r1/r2 in the outer loop can't drop valid pairs. If
                # exactly one end is ground, ensure it's bot_net. This
                # subsumes the previous "is_ground(top) and is_power(bot)"
                # swap (a strict subset of this condition) and also
                # catches the unnamed-top-net case that was getting
                # dropped by the ordering-sensitive fall-through.
                if ctx.is_ground(top_net) and not ctx.is_ground(bot_net):
                    top_net, bot_net = bot_net, top_net
                    r1, r2 = r2, r1
                if _divider_is_degenerate(ctx, top_net, bot_net):
                    continue

                # One end should be power, other should be ground (or another power)
                if not (ctx.is_power_net(top_net) and (ctx.is_ground(bot_net) or ctx.is_power_net(bot_net))):
                    # Also catch feedback dividers: output -> mid -> ground.
                    # After the normalization above, an unnamed
                    # top_net with ground bot_net reaches this branch
                    # and passes.
                    if not ctx.is_ground(bot_net):
                        continue

                r1_val = group_value(ctx, r1["reference"])
                r2_val = group_value(ctx, r2["reference"])
                if r1_val <= 0 or r2_val <= 0:
                    continue
                # Extreme ratio → pull-up/pull-down pair, not a real divider.
                # 1000:1 threshold accommodates HV sensing (mains voltage,
                # battery monitoring) where 10M/10K dividers are common.
                if max(r1_val, r2_val) / min(r1_val, r2_val) > 1000:
                    continue

                # Determine which is top/bottom based on net position
                if ctx.is_ground(bot_net):
                    # r_top connects top_net to mid, r_bot connects mid to gnd
                    # Re-derive nets from current r1/r2 (may have been swapped above)
                    r1_nets_cur = set(ctx.get_two_pin_nets(r1["reference"]))
                    if top_net in r1_nets_cur:
                        r_top, r_bot = r1_val, r2_val
                        r_top_ref, r_bot_ref = r1["reference"], r2["reference"]
                    else:
                        r_top, r_bot = r2_val, r1_val
                        r_top_ref, r_bot_ref = r2["reference"], r1["reference"]

                    ratio = r_bot / (r_top + r_bot)

                    divider = {
                        "r_top": group_part(ctx, r_top_ref, "ohms"),
                        "r_bottom": group_part(ctx, r_bot_ref, "ohms"),
                        "top_net": top_net,
                        "mid_net": mid_net,
                        "bottom_net": bot_net,
                        "ratio": round(ratio, 6),
                    }

                    # Check if mid-point connects to a known feedback pin.
                    # NOTE: feedback dividers are intentionally appended to BOTH
                    # `feedback_networks` (for regulator FB matching and feedback-
                    # stability checks) AND `voltage_dividers` (so downstream
                    # consumers — notably `detect_rc_filters` — keep
                    # their exclusion-set correct and don't emit false-positive
                    # RC filters pairing feedback resistors with decoupling caps;
                    # `detect_power_regulators` and `postfilter_vd_and_dedup`
                    # also consume `voltage_dividers` as a shared input).
                    #
                    # Do not dedup the double emission: the exclusion set
                    # `detect_rc_filters` builds from `voltage_dividers` is what
                    # keeps feedback resistors out of RC pairings, and dropping
                    # these entries changes emitted findings that the harness
                    # corpus gate tracks. Coordinate with the harness before
                    # changing it.
                    arm_refs = group_members(ctx, r_top_ref) + group_members(ctx, r_bot_ref)
                    # Not a divider, but its resistors stay claimed (see drop_series_input_pairs)
                    series_input = (not ctx.is_power_net(top_net)
                                    and _divider_fed_at_mid(ctx, top_net, mid_net, arm_refs))
                    # The arms and any unfitted part beside them are not mid-point connections
                    groups = parallel_groups(ctx, "resistor")
                    arm_nets = {groups[r]["nets"] for r in (r_top_ref, r_bot_ref) if r in groups}
                    if mid_net in ctx.nets:
                        mid_pins = [p for p in ctx.nets[mid_net]["pins"]
                                    if p["component"] not in arm_refs
                                    and groups.get(p["component"], {}).get("nets") not in arm_nets
                                    and not p["component"].startswith("#")]
                        if mid_pins:
                            divider["mid_point_connections"] = mid_pins
                            # If connected to an IC FB pin, this is likely a feedback network
                            for mp in mid_pins:
                                if "FB" in mp.get("pin_name", "").upper():
                                    if series_input:
                                        # Not a feedback network, but the RC pairing claims it as one
                                        divider["_series_input_fb"] = True
                                        break
                                    divider["is_feedback"] = True
                                    divider["detector"] = "detect_voltage_dividers"
                                    divider["rule_id"] = "VD-DET"
                                    divider["category"] = "voltage_dividers"
                                    divider["severity"] = "info"
                                    divider["confidence"] = "deterministic"
                                    divider["evidence_source"] = "topology"
                                    divider["summary"] = f"Voltage divider {r_top_ref}/{r_bot_ref}"
                                    divider["description"] = "Feedback network voltage divider detected"
                                    divider["components"] = arm_refs
                                    divider["nets"] = []
                                    divider["pins"] = []
                                    divider["recommendation"] = ""
                                    divider["report_context"] = {"section": "Voltage Dividers", "impact": "", "standard_ref": ""}
                                    divider["provenance"] = make_provenance("vd_two_resistor", "deterministic", [r_top_ref, r_bot_ref])
                                    feedback_networks.append(divider)
                                    break

                    # Classify divider purpose from connected pin names
                    divider["purpose"] = _classify_divider_purpose(divider)
                    divider["detector"] = "detect_voltage_dividers"
                    divider["rule_id"] = "VD-DET"
                    divider["category"] = "voltage_dividers"
                    divider["severity"] = "info"
                    divider["confidence"] = "deterministic"
                    divider["evidence_source"] = "topology"
                    divider["summary"] = f"Voltage divider {r_top_ref}/{r_bot_ref}"
                    divider["description"] = "Resistive voltage divider detected"
                    divider["components"] = arm_refs
                    divider["nets"] = []
                    divider["pins"] = []
                    divider["recommendation"] = ""
                    divider["report_context"] = {"section": "Voltage Dividers", "impact": "", "standard_ref": ""}
                    divider["provenance"] = make_provenance("vd_two_resistor", "deterministic", [r_top_ref, r_bot_ref])
                    if series_input:
                        divider["_series_input"] = True

                    voltage_dividers.append(divider)

    return {"voltage_dividers": voltage_dividers, "feedback_networks": feedback_networks}


# An input-typed pin with one of these names may still source its net (a library that types
# an output, a supply or a contact as an input): OUT, MICBIAS, VREF, a jack's TIP, VCC, V+, VO.
# VINP and VINN are a differential input.
_SOURCE_LIKE_PIN = re.compile(r"OUT|BIAS|REF|TIP|RING|SLEEVE|^SW|^VO\d*$|^[AD]?V(?:CC|DD|IN(?![PN]$)|BAT|BUS|S|\+)")


def _net_has_source(ctx: AnalysisContext, net: str, own_refs) -> bool:
    """True when something on *net* besides *own_refs* could set its voltage. IC input pins
    only read the net, and a capacitor or diode whose other end is ground only filters or
    clamps it. A hierarchical label may bring a source from the parent sheet."""
    info = ctx.nets.get(net, {})
    if any(lbl.get("type") == "hierarchical_label" for lbl in info.get("labels") or []):
        return True
    for p in info.get("pins", []):
        ref = p["component"]
        if ref in own_refs or ref.startswith("#"):
            continue
        ctype = (ctx.comp_lookup.get(ref) or {}).get("type")
        if ctype == "ic":
            if (str(p.get("pin_type") or "").split("+")[0] != "input"
                    or _SOURCE_LIKE_PIN.search((p.get("pin_name") or "").upper())):
                return True
        elif ctype in ("capacitor", "diode"):
            n1, n2 = ctx.get_two_pin_nets(ref)
            other = n2 if n1 == net else n1
            if not other or not ctx.is_ground(other):
                return True
        else:
            return True
    return False


def _divider_fed_at_mid(ctx: AnalysisContext, top_net: str, mid_net: str, arm_refs) -> bool:
    """The "top" net only reads (an IC input, with nothing that could source it) while the
    mid-point has a source of its own: no current flows in the top resistor, so it is a series
    resistor into the input and the bottom one a load on the source, not a divider."""
    reads = any((ctx.comp_lookup.get(p["component"]) or {}).get("type") == "ic"
                for p in ctx.nets.get(top_net, {}).get("pins", []))
    return (reads and not _net_has_source(ctx, top_net, arm_refs)
            and _net_has_source(ctx, mid_net, arm_refs))


def _divider_is_degenerate(ctx: AnalysisContext, top_net: str, bot_net: str) -> bool:
    """Both ends on one net, or both on ground: no voltage across the divider."""
    return top_net == bot_net or (ctx.is_ground(top_net) and ctx.is_ground(bot_net))


def drop_series_input_pairs(voltage_dividers: list[dict]) -> list[dict]:
    """Remove the pairs detect_voltage_dividers marked as a series resistor into an input.
    Call it after detect_rc_filters: until then the pairs keep their resistors out of the
    RC pairing, as a reported divider's would be."""
    return [vd for vd in voltage_dividers if not vd.get("_series_input")]


def _chain_link(ctx: AnalysisContext, ref: str, ohms: float) -> dict:
    link = {"ref": ref, "ohms": ohms}
    members = group_members(ctx, ref)
    if len(members) > 1:
        link["parallel_refs"] = members
    return link


def _arm_refs(arm: dict) -> list[str]:
    """Every resistor of a divider arm: its series links and their parallel members."""
    return [ref for link in arm.get("chain_resistors") or [arm]
            for ref in link.get("parallel_refs") or [link["ref"]]]


def _merge_series_dividers(voltage_dividers: list[dict], ctx: AnalysisContext) -> list[dict]:
    """Merge series resistors in voltage divider chains.

    When a divider's top_net or bottom_net is a pass-through node (connects
    to exactly 2 resistors and no IC/active pins), extend the chain through
    it, combining series resistances. A feedback divider is also in the caller's feedback
    list, so the record is extended in place; the result holds a copy, because finding ids
    follow the list a record is first met in.
    """
    # Build resistor-net index (one entry per parallel group, fitted parts only)
    all_resistors = group_reps(ctx, [c for c in get_components_by_type(ctx, "resistor", with_parsed_values=True)
                                     if is_fitted(c)])
    resistor_nets, net_to_resistors = index_two_pin_components(ctx, all_resistors)

    # An IC placed without its pins (an unresolved legacy symbol) may sit on any net.
    all_ic_pins_known = all(ctx.ref_pins.get(c["reference"]) for c in ctx.components
                            if c.get("type") == "ic")

    def _local_label_only(net_name):
        """Named only by local labels (no power symbol, no global or hierarchical label),
        so every pin of the net is on this sheet."""
        info = ctx.nets.get(net_name)
        if (not info or not all_ic_pins_known or net_name in ctx.known_power_rails
                or net_name in ctx.topology_rails):
            return False
        return {lbl.get("type") for lbl in info.get("labels") or []} == {"label"}

    def _is_passthrough(net_name):
        """A pass-through node connects exactly 2 resistors (a parallel group counts once)
        and no active components. A node named like a rail (12V_PRE) passes only when local
        labels alone name it."""
        if ctx.is_ground(net_name):
            return False
        if ctx.is_power_net(net_name) and not _local_label_only(net_name):
            return False
        r_at_net = net_to_resistors.get(net_name, [])
        if len(r_at_net) != 2:
            return False
        if net_name not in ctx.nets:
            return True
        for p in ctx.nets[net_name]["pins"]:
            comp = ctx.comp_lookup.get(p["component"])
            if comp and comp["type"] not in ("resistor",):
                return False
        return True

    def _extend_chain(start_ref, into_net):
        """Follow series resistors through pass-through nodes.
        Returns [(ref, ohms), ...] of additional resistors and the final net."""
        extra = []
        cur_ref = start_ref
        cur_net = into_net
        while _is_passthrough(cur_net):
            others = [r for r in net_to_resistors.get(cur_net, []) if r != cur_ref]
            if len(others) != 1:
                break
            nxt = others[0]
            if group_value(ctx, nxt) is None:
                break
            extra.append((nxt, group_value(ctx, nxt)))
            n1, n2 = resistor_nets[nxt]
            cur_net = n2 if n1 == cur_net else n1
            cur_ref = nxt
        return extra, cur_net

    result = []
    chain_member_refs = set()

    for vd in voltage_dividers:
        r_top_ref = vd["r_top"]["ref"]
        r_bot_ref = vd["r_bottom"]["ref"]

        # Extend top chain through top_net
        top_extra, new_top_net = _extend_chain(r_top_ref, vd["top_net"])
        # Extend bottom chain through bottom_net
        bot_extra, new_bot_net = _extend_chain(r_bot_ref, vd["bottom_net"])

        if not top_extra and not bot_extra:
            result.append(vd)
            continue
        if _divider_is_degenerate(ctx, new_top_net, new_bot_net):
            # The chain closes on the other arm's end: a parallel leg, not a divider.
            # The pipeline drops the same record from feedback_networks.
            vd["_closed_chain"] = True
            continue

        for arm, end, start_ref, extra, end_net in (
                ("r_top", "top_net", r_top_ref, top_extra, new_top_net),
                ("r_bottom", "bottom_net", r_bot_ref, bot_extra, new_bot_net)):
            if not extra:
                continue
            links = [(start_ref, vd[arm]["ohms"])] + extra
            vd[arm] = dict(vd[arm], ohms=sum(o for _, o in links), value=f"{len(links)} resistors series",
                           chain_resistors=[_chain_link(ctx, r, o) for r, o in links])
            vd[end] = end_net
            chain_member_refs.update(r for r, _ in links)
        vd["components"] = _arm_refs(vd["r_top"]) + _arm_refs(vd["r_bottom"])
        vd["provenance"] = make_provenance("vd_two_resistor", "deterministic", vd["components"])

        # Recalculate ratio
        r_t = vd["r_top"]["ohms"]
        r_b = vd["r_bottom"]["ohms"]
        if r_t + r_b > 0:
            vd["ratio"] = round(r_b / (r_t + r_b), 6)

        result.append(dict(vd))

    # Mark sub-pair dividers whose resistors are all part of a chain
    for vd in result:
        if "chain_resistors" in vd.get("r_top", {}) or "chain_resistors" in vd.get("r_bottom", {}):
            continue  # This IS the chain divider
        if vd["r_top"]["ref"] in chain_member_refs and vd["r_bottom"]["ref"] in chain_member_refs:
            vd["suppressed_by_chain"] = True

    return result


def _merged_caps(ctx: AnalysisContext, cap_refs: list[str], farads: float) -> dict:
    """Capacitor dict for caps merged on one filter node; ``parallel_refs`` only when
    every cap shares both nets with the first."""
    part = {"ref": cap_refs[0], "value": f"{len(cap_refs)} caps parallel", "farads": farads}
    nets = {frozenset(ctx.get_two_pin_nets(r)) for r in cap_refs}
    if len(nets) == 1:
        part["parallel_refs"] = cap_refs
    part["parallel_caps"] = cap_refs
    return part


def _feeds_inputs_only(ctx: AnalysisContext, net_name: str, ref: str) -> bool:
    """Besides *ref* and capacitors, the net holds only IC input pins, at least one, and none
    of them is named like a source (VREF, RFOUT) whatever its library type says.

    A second resistor (an op-amp feedback leg, a bias resistor) means the node is not
    a plain filtered input."""
    found = False
    for p in ctx.nets.get(net_name, {}).get("pins", []):
        if p["component"].startswith("#") or p["component"] == ref:
            continue
        comp_type = (ctx.comp_lookup.get(p["component"]) or {}).get("type")
        if comp_type == "capacitor":
            continue
        if (comp_type != "ic" or str(p.get("pin_type") or "").split("+")[0] != "input"
                or _SOURCE_LIKE_PIN.search((p.get("pin_name") or "").upper())):
            return False
        found = True
    return found


def _ic_outputs(ctx: AnalysisContext, net: str) -> list[tuple[str, str]]:
    """(reference, 'output' or 'power_out') of each IC output pin on *net*."""
    pins = [(p["component"], str(p.get("pin_type") or "").split("+")[0]) for p in ctx.nets.get(net, {}).get("pins", [])]
    return [(ref, kind) for ref, kind in pins if kind in ("output", "power_out")
            and (ctx.comp_lookup.get(ref) or {}).get("type") == "ic"]


def _output_on_net(ctx: AnalysisContext, net: str, amp_outputs: set[str]) -> bool:
    """An IC output pin, or the output of a recognized op-amp stage, sits on *net*."""
    return net in amp_outputs or bool(_ic_outputs(ctx, net))


def _amp_input_signs(ctx: AnalysisContext, out_net: str, net: str, whole_package: bool = False) -> set[str]:
    """Polarities ('+', '-') of the inputs on *net* of the amplifiers whose output is on *out_net*.

    An amplifier is the pins of one placed unit, as the library lists them. A unit with a second
    output (a package drawn whole, a differential output) does not tell whose input it is;
    *whole_package* takes its inputs all the same."""
    signs = set()
    for out in ctx.nets.get(out_net, {}).get("pins", []):
        if (out.get("pin_type") != "output"
                or (ctx.comp_lookup.get(out["component"]) or {}).get("type") != "ic"):
            continue
        for unit in ctx.components:
            pins = unit.get("pins") or []
            outputs = [p["number"] for p in pins if p.get("type") == "output"]
            if (unit["reference"] == out["component"] and out["pin_number"] in outputs
                    and (len(outputs) == 1 or whole_package)):
                numbers = {p["number"] for p in pins}
                signs |= {_pin_sign(p.get("pin_name") or "") for p in ctx.nets.get(net, {}).get("pins", [])
                          if p["component"] == out["component"] and p["pin_number"] in numbers
                          and p.get("pin_type") not in ("output", "power_in", "power_out")}
    return signs - {""}


def _rc_network_direction(ctx: AnalysisContext, node: str, r_far: str, c_far: str,
                          amp_outputs: set[str]) -> tuple[str, str]:
    """(input, output) of an R and C that meet at *node* with neither far end on ground.

    A cap to a rail or to earth is a shunt, so the resistor's far end is the input, unless only a
    gate, a base or IC inputs are there and another part feeds the node. Beside a resistor to
    earth a cap to a rail brings the signal in, as in a high-pass. Otherwise the one far end that
    holds an IC output is the input. In an amplifier's own loop that part only feeds back: the
    signal goes from the node to the + input, or comes in through the other part when an input
    of the amplifier is one part further on. Without such evidence the node is the input."""
    # Parts on the node besides the R and C and what lies parallel to them
    further = [ref for ref in sorted({p["component"] for p in ctx.nets.get(node, {}).get("pins", [])})
               if not ref.startswith("#") and not {node} < set(_part_nets(ctx, ref)) <= {node, r_far, c_far}]

    def part_type(ref):
        return (ctx.comp_lookup.get(ref) or {}).get("type")

    if ctx.is_power_net(c_far) or is_earth_name(c_far):
        if is_earth_name(r_far):
            return (node, r_far) if is_earth_name(c_far) else (c_far, node)
        loads = [p for p in ctx.nets.get(r_far, {}).get("pins", [])
                 if not p["component"].startswith("#") and part_type(p["component"]) != "capacitor"
                 and set(_part_nets(ctx, p["component"])) != {node, r_far}]
        drives_load = (any(part_type(p["component"]) == "transistor"
                           and re.fullmatch(r"[GB]\d?", (p.get("pin_name") or "").upper()) for p in loads)
                       or bool(loads) and all(part_type(p["component"]) == "ic" and p.get("pin_type") == "input"
                                              and not _SOURCE_LIKE_PIN.search((p.get("pin_name") or "").upper())
                                              for p in loads))
        if (drives_load and not _output_on_net(ctx, r_far, amp_outputs)
                and any(part_type(ref) != "capacitor" for ref in further)):
            return node, r_far
        return r_far, node

    if further:
        for out, other in ((c_far, r_far), (r_far, c_far)):
            if "+" in _amp_input_signs(ctx, out, other, whole_package=True):
                return node, other
    r_driven, c_driven = (not ctx.is_power_net(n) and not is_earth_name(n)
                          and _output_on_net(ctx, n, amp_outputs) for n in (r_far, c_far))
    if r_driven == c_driven:
        return node, r_far
    driven, other = (r_far, c_far) if r_driven else (c_far, r_far)
    if not _amp_input_signs(ctx, driven, node):
        for ref in further:
            if part_type(ref) in ("resistor", "capacitor"):
                for net in _part_nets(ctx, ref):
                    # Several IC pins share a bias line
                    if (net not in (node, driven) and sum(part_type(p["component"]) == "ic" for p in ctx.nets[net]["pins"]) == 1
                            and _amp_input_signs(ctx, driven, net)):
                        return other, node
    return driven, node


def _is_feedback_cap(ctx: AnalysisContext, node: str, c_far: str) -> bool:
    """*c_far* holds an output of the IC whose inverting input is on *node*, or whose + input
    is when it has no second output that could be another amplifier's. An op-amp record covers
    one amplifier of a package, so this reads the pins."""
    if ctx.is_ground(c_far):
        return False

    # Reads the nets: the per-part pin index keeps one net per pin number, and the units of a
    # package can repeat a number.
    def is_output_of(p, ref):
        return p["component"] == ref and str(p.get("pin_type") or "").split("+")[0] == "output"

    for p in ctx.nets.get(node, {}).get("pins", []):
        ref, sign = p["component"], _pin_sign(p.get("pin_name") or "")
        if (not sign or (ctx.comp_lookup.get(ref) or {}).get("type") != "ic"
                or not any(is_output_of(q, ref) for q in ctx.nets.get(c_far, {}).get("pins", []))):
            continue
        if sign == "-" or sum(is_output_of(q, ref) for net in ctx.nets.values() for q in net["pins"]) == 1:
            return True
    return False


def _is_miller_cap(ctx: AnalysisContext, node: str, c_far: str) -> bool:
    """A transistor has its gate or base on *node* and its drain or collector on *c_far*. Both pins
    belong to one placed unit and share the digit of a dual part (G1, D1). A drain on a rail or
    ground does not move, so a cap there is a shunt."""
    if ctx.is_ground(c_far) or is_earth_name(c_far) or ctx.is_power_net(c_far):
        return False
    for p in ctx.nets.get(node, {}).get("pins", []):
        control = re.fullmatch(r"([GB])(\d?)", (p.get("pin_name") or "").upper())
        if not control or (ctx.comp_lookup.get(p["component"]) or {}).get("type") != "transistor":
            continue
        switched = {"G": "D", "B": "C"}[control[1]] + control[2]
        far = {q["pin_number"] for q in ctx.nets.get(c_far, {}).get("pins", [])
               if q["component"] == p["component"] and (q.get("pin_name") or "").upper() == switched}
        for unit in ctx.components:
            numbers = {q["number"] for q in unit.get("pins") or []}
            if unit["reference"] == p["component"] and p["pin_number"] in numbers and far & numbers:
                return True
    return False


def _joins_outputs_of_two_ics(ctx: AnalysisContext, node: str, r_far: str) -> bool:
    """An IC output at the resistor's far end feeds a small *node* whose own output pins are all
    signal outputs of other ICs (sense pins a library types as outputs, a shared line)."""
    near, far = _ic_outputs(ctx, node), _ic_outputs(ctx, r_far)
    return (bool(near and far) and len(ctx.nets[node]["pins"]) <= 6
            and all(kind == "output" for _, kind in near)
            and {ref for ref, _ in near}.isdisjoint(ref for ref, _ in far))


def _only_inputs_behind_fed_node(ctx: AnalysisContext, net: str, node: str, idle_refs: list[str]) -> bool:
    """IC inputs only read *net*, while *node*, across the part between them, has a source other
    than *idle_refs*."""
    return (not _is_ac_ground(ctx, net)
            and not any(p["component"].startswith("#") for p in ctx.nets.get(net, {}).get("pins", []))
            and _divider_fed_at_mid(ctx, net, node, idle_refs))


def _lights_only(ctx: AnalysisContext, net: str, own_refs: list[str]) -> bool:
    """Besides *own_refs*, *net* holds only LEDs, each returning to ground or a rail."""
    leds = {p["component"] for p in ctx.nets.get(net, {}).get("pins", [])} - set(own_refs)
    for ref in leds:
        n1, n2 = ctx.get_two_pin_nets(ref)
        other = n2 if n1 == net else n1
        if (ctx.comp_lookup.get(ref) or {}).get("type") != "led" or not other or not _is_ac_ground(ctx, other):
            return False
    return bool(leds)


# A regulator's feedback or compensation pin, whatever type the library gives it
_LOOP_PIN = re.compile(r"(?:V?FB|COMP|ITH|EROUT)\d*")


def _is_output_coupling(ctx: AnalysisContext, node: str, r_far: str, c_far: str,
                        own_refs: list[str], amp_outputs: set[str]) -> bool:
    """R and C in series between an output and a load, nothing else on *node*: the load sets
    the corner with them. An IC input (a virtual ground) or a loop pin (FB, COMP) is no such load."""
    info = ctx.nets.get(node, {})
    if (any(p["component"] not in own_refs for p in info.get("pins", []) if not p["component"].startswith("#"))
            or any(lbl.get("type") != "label" for lbl in info.get("labels") or [])
            or _is_ac_ground(ctx, r_far) or _is_ac_ground(ctx, c_far)):
        return False
    r_driven, c_driven = (_output_on_net(ctx, n, amp_outputs) for n in (r_far, c_far))
    if r_driven == c_driven:
        return False
    load = c_far if r_driven else r_far
    return not any((ctx.comp_lookup.get(p["component"]) or {}).get("type") == "ic"
                   and (str(p.get("pin_type") or "").split("+")[0] == "input"
                        or _LOOP_PIN.fullmatch((p.get("pin_name") or "").upper()))
                   for p in ctx.nets.get(load, {}).get("pins", []))


def _is_common_node(ctx: AnalysisContext, node: str, r_far: str, r_ohms: float, equal_far_nets: set[str]) -> bool:
    """*node* is the common point of a resistor to *r_far* and resistors of the same value to
    *equal_far_nets* (a pull-up or termination bank): its cap bypasses the bank."""
    equal_far_nets = equal_far_nets - {node, r_far}
    if len(equal_far_nets) >= 2:
        return True
    if not equal_far_nets or r_ohms > 150:
        return False
    # A split termination: only passives on the node, and one part across the pair
    if any((ctx.comp_lookup.get(p["component"]) or {}).get("type") not in ("resistor", "capacitor", "test_point")
           for p in ctx.nets[node]["pins"] if not p["component"].startswith("#")):
        return False
    near, far = ({p["component"] for p in ctx.nets.get(n, {}).get("pins", [])} for n in (r_far, *equal_far_nets))
    return any((ctx.comp_lookup.get(ref) or {}).get("type") != "test_point" and not ref.startswith("#")
               for ref in near & far)


def _rc_pair_is_no_filter(ctx: AnalysisContext, node: str, r_far: str, c_far: str, own_refs: list[str],
                          amp_outputs: set[str], r_ohms: float, equal_far_nets: set[str]) -> bool:
    """The R and C that meet at *node* load it or belong to another circuit."""
    c_grounded = ctx.is_ground(c_far) or is_earth_name(c_far)
    # An output drives the node, so R and C are two loads on it. A pull-up with a cap to
    # ground on a reset or open-drain output still sets a time constant.
    if (_output_on_net(ctx, node, amp_outputs)
            and not (c_grounded and (ctx.is_power_net(r_far) or _joins_outputs_of_two_ics(ctx, node, r_far)))):
        return True
    if _is_feedback_cap(ctx, node, c_far) or _is_miller_cap(ctx, node, c_far):
        return True
    # A test point on the node feeds nothing
    idle_refs = own_refs + [p["component"] for p in ctx.nets.get(node, {}).get("pins", [])
                            if (ctx.comp_lookup.get(p["component"]) or {}).get("type") == "test_point"]
    # The cap sits on the source side of a series input resistor, or the resistor beside a cap
    # that couples the node into an input.
    if (_only_inputs_behind_fed_node(ctx, r_far, node, idle_refs)
            or _only_inputs_behind_fed_node(ctx, c_far, node, idle_refs)):
        return True
    if _is_output_coupling(ctx, node, r_far, c_far, own_refs, amp_outputs):
        return True
    if c_grounded and _lights_only(ctx, r_far, own_refs) and _net_has_source(ctx, node, idle_refs):
        return True
    return _is_ac_ground(ctx, c_far) and _is_common_node(ctx, node, r_far, r_ohms, equal_far_nets)


def detect_rc_filters(ctx: AnalysisContext, voltage_dividers: list[dict],
                      crystal_circuits: list[dict] | None = None,
                      opamp_circuits: list[dict] | None = None) -> list[dict]:
    """Detect RC filters. Takes voltage_dividers/crystal_circuits/opamp_circuits to exclude."""
    results_rc: list[dict] = []

    # A potentiometer on three distinct nets is not a two-terminal filter resistor; one
    # wired as a rheostat (two of its pins on one net) is. Unfitted parts form no filter.
    fitted_resistors = [c for c in get_components_by_type(ctx, "resistor", with_parsed_values=True) if is_fitted(c)]
    resistors = [r for r in group_reps(ctx, fitted_resistors) if not _is_three_net_pot(ctx, r["reference"])]
    resistor_nets, _ = index_two_pin_components(ctx, resistors)
    for r in resistors:
        rheostat_nets = _part_nets(ctx, r["reference"])
        if _is_potentiometer(ctx, r["reference"]) and len(rheostat_nets) == 2:
            resistor_nets[r["reference"]] = tuple(rheostat_nets)
    resistors_at: dict[str, list[str]] = {}
    for ref, ref_nets in resistor_nets.items():
        for net in ref_nets:
            resistors_at.setdefault(net, []).append(ref)

    # ---- RC Filters ----
    # R and C must share a SIGNAL net (not power/ground) to form a real filter.
    # If they only share GND, every R and C in the circuit would match.
    # Exclude resistors that are part of voltage dividers — pairing a feedback
    # divider resistor with an output decoupling cap is a common false positive.
    # Several top resistors that share one bottom resistor meet at a junction, and only one
    # of them feeds the divider. A top resistor whose far end holds nothing but caps and IC
    # inputs is a load on the junction, not the feed, so a cap on that far end still forms a filter
    # with it. A cap on the junction itself sees every resistor there and stays excluded.
    bottom_uses: dict[tuple[str, str], int] = {}
    for vd in voltage_dividers:
        key = (vd["mid_net"], vd["r_bottom"]["ref"])
        bottom_uses[key] = bottom_uses.get(key, 0) + 1
    vd_resistor_refs = set()
    junction_nets: dict[str, set[str]] = {}  # junction load resistor -> its junction nets
    for vd in voltage_dividers:
        load = (bottom_uses[(vd["mid_net"], vd["r_bottom"]["ref"])] > 1
                and not vd.get("is_feedback") and not vd.get("_series_input_fb")
                and "chain_resistors" not in vd["r_top"]
                and _feeds_inputs_only(ctx, vd["top_net"], vd["r_top"]["ref"]))
        for arm in ("r_top", "r_bottom"):
            refs = _arm_refs(vd[arm])
            if arm == "r_top" and load:
                for ref in refs:
                    junction_nets.setdefault(ref, set()).add(vd["mid_net"])
            else:
                vd_resistor_refs.update(refs)

    # Exclude opamp feedback resistors, capacitors, and input resistors
    opamp_exclude_refs = set()
    for oa in (opamp_circuits or []):
        fb_r = oa.get("feedback_resistor")
        if isinstance(fb_r, dict):
            opamp_exclude_refs.add(fb_r.get("ref", ""))
        fb_c = oa.get("feedback_capacitor")
        if isinstance(fb_c, dict):
            opamp_exclude_refs.add(fb_c.get("ref", ""))
        inp_r = oa.get("input_resistor")
        if isinstance(inp_r, dict):
            opamp_exclude_refs.add(inp_r.get("ref", ""))
        opamp_exclude_refs.update(oa.get("_loop_refs", ()))
    # A fully differential amplifier has no op-amp record
    opamp_exclude_refs |= _differential_amp_loop_resistors(ctx)
    opamp_exclude_refs.discard("")

    amp_outputs = {oa.get("output_net") for oa in (opamp_circuits or [])} - {None}

    # Exclude crystal circuit components (load caps + feedback resistors)
    crystal_refs = set()
    for xtal in (crystal_circuits or []):
        crystal_refs.add(xtal.get("reference", ""))
        for lc in xtal.get("load_caps", []):
            crystal_refs.add(lc["ref"])
        fb = xtal.get("feedback_resistor")
        if isinstance(fb, dict):
            crystal_refs.add(fb.get("ref", ""))
        elif isinstance(fb, str) and fb:
            crystal_refs.add(fb)

    capacitors = group_reps(ctx, [c for c in get_components_by_type(ctx, "capacitor", with_parsed_values=True)
                                  if is_fitted(c)])
    cap_nets, net_to_caps = index_two_pin_components(ctx, capacitors)

    def _in(refs: set[str], ref: str) -> bool:
        return any(m in refs for m in group_members(ctx, ref))

    # Track seen R-C pairs to prevent bidirectional duplicates
    seen_rc_pairs: set[frozenset[str]] = set()
    rc_shared_nets: list[str] = []  # the R-C node of each results_rc entry

    for res in resistors:
        if _in(vd_resistor_refs, res["reference"]):
            continue  # Skip voltage divider resistors
        if _in(crystal_refs, res["reference"]):
            continue  # Skip crystal circuit components
        if _in(opamp_exclude_refs, res["reference"]):
            continue  # Skip opamp feedback/input resistors
        if res["reference"] not in resistor_nets:
            continue
        r_n1, r_n2 = resistor_nets[res["reference"]]
        r_nets = {r_n1, r_n2}

        # Only check capacitors that share a net with this resistor
        candidate_caps = set()
        for rn in (r_n1, r_n2):
            if not ctx.is_power_net(rn) and not ctx.is_ground(rn):
                for cref in net_to_caps.get(rn, ()):
                    candidate_caps.add(cref)

        for cap_ref in sorted(candidate_caps):
            if _in(crystal_refs, cap_ref):
                continue  # Skip crystal circuit components
            if _in(opamp_exclude_refs, cap_ref):
                continue  # Skip opamp feedback capacitors

            # Skip if this R-C pair was already found from the other direction
            rc_pair = frozenset((res["reference"], cap_ref))
            if rc_pair in seen_rc_pairs:
                continue

            c_n1, c_n2 = cap_nets[cap_ref]
            c_nets = {c_n1, c_n2}

            shared = r_nets & c_nets
            if len(shared) != 1:
                continue

            shared_net = shared.pop()
            if shared_net in junction_nets.get(res["reference"], ()):
                continue

            # The shared net must NOT be a power/ground/earth rail — those create
            # false matches between every R and C on the board.
            if ctx.is_power_net(shared_net) or ctx.is_ground(shared_net) or is_earth_name(shared_net):
                continue

            # Reject if shared net has too many non-passive connections.
            # A real RC filter node typically has 2-3 connections (R + C +
            # maybe one IC pin).  On high-fanout nets, accept if most
            # connections are passives (filter node with parallel caps),
            # reject if many ICs are connected (bus/data line).
            shared_pin_count = len(ctx.nets.get(shared_net, {}).get("pins", []))
            if shared_pin_count > 6:
                if ctx.nq:
                    non_passive = sum(
                        1 for c in ctx.nq.components_on_net(shared_net)
                        if c["type"] not in ("resistor", "capacitor", "inductor"))
                    if non_passive > 3:
                        continue
                else:
                    continue

            r_other = (r_nets - {shared_net}).pop()
            c_other = (c_nets - {shared_net}).pop()

            # Skip if R and C non-shared ends are the same net —
            # output==ground is logically impossible for a filter
            if r_other == c_other:
                continue

            r_val = group_value(ctx, res["reference"])
            c_val = group_value(ctx, cap_ref)

            # Skip pairs where R or C has no valid value (None or zero) — a
            # 0-ohm resistor or unparsed capacitor is not a filter.
            if not r_val or not c_val:
                continue

            own_refs = group_members(ctx, res["reference"]) + group_members(ctx, cap_ref)
            equal_far_nets = {n for ref in resistors_at.get(shared_net, ())
                              if ref != res["reference"] and group_value(ctx, ref) == r_val
                              for n in resistor_nets[ref]}
            if _rc_pair_is_no_filter(ctx, shared_net, r_other, c_other, own_refs, amp_outputs,
                                     r_val, equal_far_nets):
                continue

            # EQ-020: f_c = 1/(2πRC) (RC filter cutoff frequency)
            if r_val > 0 and c_val > 0:
                fc = 1.0 / (2.0 * math.pi * r_val * c_val)
                tau = r_val * c_val

                # Classify filter type
                if ctx.is_ground(c_other):
                    filter_type = "low-pass"
                elif ctx.is_ground(r_other):
                    filter_type = "high-pass"
                else:
                    filter_type = "RC-network"

                # Skip if R is very small — likely series termination or current
                # sense shunt, not an intentional filter
                if r_val < 10:
                    continue

                # High-pass: C in series from the source, R from the R-C node to ground.
                if filter_type == "low-pass":
                    in_net, out_net = r_other, shared_net
                elif filter_type == "high-pass":
                    in_net, out_net = c_other, shared_net
                else:
                    in_net, out_net = _rc_network_direction(ctx, shared_net, r_other, c_other,
                                                            amp_outputs)
                rc_entry = {
                    "type": filter_type,
                    "resistor": group_part(ctx, res["reference"], "ohms"),
                    "capacitor": group_part(ctx, cap_ref, "farads"),
                    "cutoff_hz": round(fc, 2),
                    "time_constant_s": tau,
                    "input_net": in_net,
                    "output_net": out_net,
                    # Use c_other as ground if it IS ground, else use
                    # r_other only if it IS ground; otherwise report c_other
                    # (the capacitor's far end) to avoid output==ground
                    "ground_net": c_other if ctx.is_ground(c_other) else (
                        r_other if ctx.is_ground(r_other) else c_other),
                }

                rc_entry["cutoff_formatted"] = _format_frequency(fc)
                rc_entry["detector"] = "detect_rc_filters"
                rc_entry["rule_id"] = "RC-DET"
                rc_entry["category"] = "passive_filters"
                rc_entry["severity"] = "info"
                rc_entry["confidence"] = "deterministic"
                rc_entry["evidence_source"] = "topology"
                rc_entry["summary"] = f"RC filter {res['reference']}/{cap_ref} at {round(fc, 2)}Hz"
                rc_entry["description"] = f"{filter_type} RC filter"
                rc_entry["components"] = group_members(ctx, res["reference"]) + group_members(ctx, cap_ref)
                rc_entry["nets"] = []
                rc_entry["pins"] = []
                rc_entry["recommendation"] = ""
                rc_entry["report_context"] = {"section": "Passive Filters", "impact": "", "standard_ref": ""}
                rc_entry["provenance"] = make_provenance("rc_topology", "deterministic", rc_entry["components"])

                seen_rc_pairs.add(rc_pair)
                results_rc.append(rc_entry)
                rc_shared_nets.append(shared_net)

    # Merge RC filters where the same resistor pairs with multiple caps on
    # the same shared net (parallel caps = one effective filter, not N filters).
    # Capacitance adds up only between the same two nets, all grounds counted as one. An
    # RC-network keeps its caps to supplies and earth, which count as one net too: they shunt
    # the node like a cap to ground. Without one it keeps the caps that share the first one's
    # far net. A return name alone (RTD_RET) can be a signal.
    _rc_groups: dict[tuple[str, str, str, str], list[dict]] = {}
    for rc, shared_net in zip(results_rc, rc_shared_nets):
        key = (rc["resistor"]["ref"], shared_net, rc["type"],
               rc["input_net"] if rc["type"] == "high-pass" else "")
        _rc_groups.setdefault(key, []).append(rc)
    merged_rc: list[dict] = []
    for key, entries in _rc_groups.items():
        if entries[0]["type"] == "RC-network":
            entries = ([e for e in entries if ctx.is_power_net(e["ground_net"]) or is_earth_name(e["ground_net"])]
                       or [e for e in entries if e["ground_net"] == entries[0]["ground_net"]])
        if len(entries) == 1:
            merged_rc.append(entries[0])
        else:
            total_c = sum(e["capacitor"]["farads"] for e in entries)
            r_val = entries[0]["resistor"]["ohms"]
            fc = 1.0 / (2.0 * math.pi * r_val * total_c)
            tau = r_val * total_c
            cap_refs = [m for e in entries for m in e["capacitor"].get("parallel_refs", [e["capacitor"]["ref"]])]
            base = entries[0].copy()
            base["capacitor"] = _merged_caps(ctx, cap_refs, total_c)
            base["cutoff_hz"] = round(fc, 2)
            base["time_constant_s"] = tau
            base["cutoff_formatted"] = _format_frequency(fc)
            base["summary"] = f"RC filter {base['resistor']['ref']}/{cap_refs[0]} at {round(fc, 2)}Hz"
            base["components"] = group_members(ctx, base["resistor"]["ref"]) + cap_refs
            base["provenance"] = make_provenance("rc_topology", "deterministic", base["components"])
            merged_rc.append(base)
    return merged_rc


def _is_ac_ground(ctx: AnalysisContext, net: str) -> bool:
    """Ground, a supply rail, earth / chassis, or a net named as a return (POE_RTN)."""
    if ctx.is_ground(net) or ctx.is_power_net(net) or is_earth_name(net):
        return True
    return bool(_RETURN_NET_TOKENS & set(re.split(r"[^A-Z0-9]+", shown_leaf(net).upper())))


def detect_lc_filters(ctx: AnalysisContext) -> list[dict]:
    """Detect LC filters. Unfitted parts form no filter."""
    capacitors = group_reps(ctx, [c for c in get_components_by_type(ctx, "capacitor", with_parsed_values=True)
                                  if is_fitted(c)])
    inductors = group_reps(ctx, [c for c in get_components_by_type(ctx, ("inductor", "ferrite_bead"),
                                                                   with_parsed_values=True) if is_fitted(c)])

    # Collect LC pairs grouped by (inductor, shared_net). Multiple caps on
    # the same inductor output node are parallel decoupling, not separate
    # filters — merge them into one entry with summed capacitance.
    _lc_groups: dict[tuple[str, str], list[dict]] = {}

    for ind in inductors:
        # Skip ferrite beads — they're impedance devices, not filter inductors
        lib_id = ind.get("lib_id", "").lower()
        val_lower = ind.get("value", "").lower()
        if (ind.get("type") == "ferrite_bead"
                or "ferrite" in lib_id or "bead" in lib_id
                or "ferrite" in val_lower or "bead" in val_lower):
            continue
        l_n1, l_n2 = ctx.get_two_pin_nets(ind["reference"])
        if not l_n1 or not l_n2:
            continue

        for cap in capacitors:
            c_n1, c_n2 = ctx.get_two_pin_nets(cap["reference"])
            if not c_n1 or not c_n2:
                continue

            l_nets = {l_n1, l_n2}
            c_nets = {c_n1, c_n2}
            # Skip components with both pins on the same net (shorted)
            if len(l_nets) < 2 or len(c_nets) < 2:
                continue
            shared = l_nets & c_nets
            if len(shared) != 1:
                continue

            shared_net_lc = shared.pop()
            # Skip if shared net is power/ground (would match all L-C pairs)
            if ctx.is_power_net(shared_net_lc) or ctx.is_ground(shared_net_lc) or is_earth_name(shared_net_lc):
                continue

            # Skip high-fanout shared nets — in RF designs, impedance
            # matching networks share nets with many L/C components. Real LC
            # filters have 2-4 connections at the junction node.
            shared_pin_count = len(ctx.nets.get(shared_net_lc, {}).get("pins", []))
            if shared_pin_count > 6:
                if ctx.nq:
                    non_passive = sum(
                        1 for c in ctx.nq.components_on_net(shared_net_lc)
                        if c["type"] not in ("resistor", "capacitor", "inductor"))
                    if non_passive > 3:
                        continue
                else:
                    continue

            # The filter's capacitor is its shunt element: the far end returns to ground, to a
            # supply rail or to another return (all AC grounds). A capacitor that leaves the
            # node for another signal (a DC block, a coupling or feed-forward capacitor, a
            # bootstrap or flying capacitor) is a series element, and its resonance with the
            # inductor is not a filter corner.
            cap_other_net = (c_nets - {shared_net_lc}).pop()
            if not _is_ac_ground(ctx, cap_other_net):
                continue
            # Skip a bootstrap capacitor whose bootstrap net is named like a rail (VBST): it joins
            # a part's bootstrap pin to that part's own switch node, the inductor's node. A
            # boot-mode pin strapped to ground or to a rail (an MCU's BOOT0) is not one.
            if _is_bootstrap_node(ctx, cap_other_net, shared_net_lc):
                continue

            l_val = group_value(ctx, ind["reference"])
            c_val = group_value(ctx, cap["reference"])

            if l_val > 0 and c_val > 0:
                # EQ-021: f₀ = 1/(2π√(LC)) (LC resonant frequency)
                f0 = 1.0 / (2.0 * math.pi * math.sqrt(l_val * c_val))
                # EQ-022: Z₀ = √(L/C) (LC characteristic impedance)
                z0 = math.sqrt(l_val / c_val)  # characteristic impedance

                lc_entry = {
                    "inductor": group_part(ctx, ind["reference"], "henries"),
                    "capacitor": group_part(ctx, cap["reference"], "farads"),
                    "resonant_hz": round(f0, 2),
                    "impedance_ohms": round(z0, 2),
                    "shared_net": shared_net_lc,
                }

                lc_entry["resonant_formatted"] = _format_frequency(f0)
                lc_entry["detector"] = "detect_lc_filters"
                lc_entry["rule_id"] = "LC-DET"
                lc_entry["category"] = "passive_filters"
                lc_entry["severity"] = "info"
                lc_entry["confidence"] = "deterministic"
                lc_entry["evidence_source"] = "topology"
                lc_entry["summary"] = f"LC filter at {round(f0, 2)}Hz"
                lc_entry["description"] = ("LC filter with parallel capacitors" if "parallel_refs" in lc_entry["capacitor"]
                                           else "LC filter or resonant network detected")
                lc_entry["components"] = group_members(ctx, ind["reference"]) + group_members(ctx, cap["reference"])
                lc_entry["nets"] = []
                lc_entry["pins"] = []
                lc_entry["recommendation"] = ""
                lc_entry["report_context"] = {"section": "Passive Filters", "impact": "", "standard_ref": ""}
                lc_entry["provenance"] = make_provenance("lc_topology", "deterministic", lc_entry["components"])

                cap_other_net_for_group = (c_nets - {shared_net_lc}).pop()
                _lc_groups.setdefault((ind["reference"], shared_net_lc, cap_other_net_for_group), []).append(lc_entry)

    # Merge parallel caps per inductor-net pair
    lc_filters: list[dict] = []
    for (_ind_ref, _shared_net, _other_net), entries in _lc_groups.items():
        # Deduplicate caps by reference (multi-project schematics
        # can have multiple components sharing the same reference designator)
        seen_refs = set()
        deduped = []
        for e in entries:
            cref = e["capacitor"]["ref"]
            if cref not in seen_refs:
                seen_refs.add(cref)
                deduped.append(e)
        entries = deduped

        if len(entries) == 1:
            lc_filters.append(entries[0])
        else:
            total_c = sum(e["capacitor"]["farads"] for e in entries)
            l_val = entries[0]["inductor"]["henries"]
            f0 = 1.0 / (2.0 * math.pi * math.sqrt(l_val * total_c))
            z0 = math.sqrt(l_val / total_c)
            cap_refs = [m for e in entries for m in e["capacitor"].get("parallel_refs", [e["capacitor"]["ref"]])]
            merged = {
                "inductor": entries[0]["inductor"],
                "capacitor": _merged_caps(ctx, cap_refs, total_c),
                "resonant_hz": round(f0, 2),
                "impedance_ohms": round(z0, 2),
                "shared_net": _shared_net,
            }
            merged["resonant_formatted"] = _format_frequency(f0)
            merged["detector"] = "detect_lc_filters"
            merged["rule_id"] = "LC-DET"
            merged["category"] = "passive_filters"
            merged["severity"] = "info"
            merged["confidence"] = "deterministic"
            merged["evidence_source"] = "topology"
            merged["summary"] = f"LC filter at {round(f0, 2)}Hz"
            merged["description"] = "LC filter with parallel capacitors"
            merged["components"] = group_members(ctx, entries[0]["inductor"]["ref"]) + cap_refs
            merged["nets"] = []
            merged["pins"] = []
            merged["recommendation"] = ""
            merged["report_context"] = {"section": "Passive Filters", "impact": "", "standard_ref": ""}
            merged["provenance"] = make_provenance("lc_topology", "deterministic", [entries[0]["inductor"]["ref"]] + cap_refs)
            lc_filters.append(merged)

    # Suppress overcounting — if one inductor pairs with caps on BOTH
    # its nets, it's likely an RF impedance matching network, not separate LC
    # filters. Keep at most 1 entry per inductor net (the largest capacitance).
    from collections import defaultdict
    _ind_nets: dict[str, set[str]] = defaultdict(set)
    for f in lc_filters:
        _ind_nets[f["inductor"]["ref"]].add(f["shared_net"])
    # Inductors with caps on both nets → matching network
    _match_inductors = {ref for ref, nets in _ind_nets.items() if len(nets) >= 2}
    if _match_inductors:
        keep: list[dict] = []
        # Group by (inductor, shared_net), keep only the largest cap entry
        _best: dict[tuple[str, str], dict] = {}
        for f in lc_filters:
            iref = f["inductor"]["ref"]
            if iref not in _match_inductors:
                keep.append(f)
                continue
            key = (iref, f["shared_net"])
            if key not in _best or f["capacitor"]["farads"] > _best[key]["capacitor"]["farads"]:
                _best[key] = f
        keep.extend(_best.values())
        lc_filters = keep

    return lc_filters


def _load_legs(load_caps: list[dict]) -> list[float]:
    """Load capacitance per oscillator leg (net), legs in first-seen order."""
    return [leg["farads"] for leg in crystal_load_legs(load_caps)]


def _not_a_load_cap(ctx: AnalysisContext, ref: str) -> bool:
    """An unfitted capacitor loads no crystal leg."""
    return not is_fitted(ctx.comp_lookup.get(ref) or {})


# Active-oscillator words, read in the value and the whole lib_id (the stock "Oscillator" library).
_OSC_WORDS = ("oscillator", "tcxo", "vcxo", "mems_osc", "abracon")
# Oscillator part-number stems, read at a word start in the value and the symbol name only: a
# library nickname (gsg-symbols, Luckfox) or an order suffix (AP1509-50SG-13) names no oscillator.
# SiTime SiT2xxx / SiT8xxx, Microchip DSC1xxx / DSC6xxx, Epson SG-2xx..SG-9xxx (SG-8018, SG-210STF),
# Abracon ASFL / ASCO / ASDM, Fox FOXnnn, ECS-.
_OSC_PART = re.compile(r"(?<![a-z0-9])(?:sit[28]|dsc[16]|sg-[2-9]|asfl|asco|asdm|fox\d|ecs-)")


def detect_crystal_circuits(ctx: AnalysisContext) -> list[dict]:
    """Detect crystal oscillator circuits."""
    crystal_circuits: list[dict] = []
    crystals = [c for c in ctx.components if c["type"] == "crystal"]
    for xtal in crystals:
        xtal_pins = xtal.get("pins", [])
        if len(xtal_pins) < 2:
            continue

        # Skip active oscillators (>=4 pins with a VCC/VDD power pin)
        # They should be handled by the active oscillator section below
        if len(xtal_pins) >= 4:
            has_power_pin = False
            for pin in xtal_pins:
                pn_upper = pin.get("name", "").upper()
                if any(kw in pn_upper for kw in ("VCC", "VDD", "V+")):
                    has_power_pin = True
                    break
                net_name, _ = ctx.pin_net.get((xtal["reference"], pin["number"]), (None, None))
                if net_name and ctx.is_power_net(net_name) and not ctx.is_ground(net_name):
                    has_power_pin = True
                    break
            if has_power_pin:
                continue

        # Find capacitors connected to crystal signal pins (not power/ground)
        xtal_nets = set()
        for pin in xtal_pins:
            net_name, _ = ctx.pin_net.get((xtal["reference"], pin["number"]), (None, None))
            if (net_name and not ctx.is_power_net(net_name) and not ctx.is_ground(net_name)
                    and not is_earth_name(net_name)):
                xtal_nets.add(net_name)

        load_caps = []
        for net_name in sorted(xtal_nets):
            if net_name not in ctx.nets:
                continue
            for p in ctx.nets[net_name]["pins"]:
                if (p["component"] != xtal["reference"]
                        and ctx.comp_lookup.get(p["component"], {}).get("type") == "capacitor"
                        and not _not_a_load_cap(ctx, p["component"])):
                    cap_ref = p["component"]
                    cap_val = ctx.parsed_values.get(cap_ref)
                    if cap_val:
                        # Check if other end of cap goes to ground
                        cap_n1, cap_n2 = ctx.get_two_pin_nets(cap_ref)
                        other_net = cap_n2 if cap_n1 == net_name else cap_n1
                        if ctx.is_ground(other_net):
                            load_caps.append({
                                "ref": cap_ref,
                                "value": ctx.comp_lookup[cap_ref]["value"],
                                "farads": cap_val,
                                "net": net_name,
                            })

        xtal_entry = {
            "reference": xtal["reference"],
            "value": xtal.get("value", ""),
            "frequency": _parse_crystal_frequency(xtal.get("value", "")),
            "load_caps": load_caps,
        }

        # Compute effective load capacitance: CL = (C1 * C2) / (C1 + C2) + C_stray,
        # C1 and C2 the total capacitance on each leg (Pierce load, ST AN2867)
        legs = _load_legs(load_caps)
        if len(legs) >= 2:
            c1, c2 = legs[0], legs[1]
            c_stray = 3e-12  # typical stray capacitance estimate
            cl_eff = (c1 * c2) / (c1 + c2) + c_stray
            xtal_entry["effective_load_pF"] = round(cl_eff * 1e12, 2)
            if len(legs) == len(load_caps):
                xtal_entry["note"] = f"CL_eff = ({load_caps[0]['value']} * {load_caps[1]['value']}) / ({load_caps[0]['value']} + {load_caps[1]['value']}) + ~3pF stray"
            else:
                xtal_entry["note"] = (f"CL_eff = ({c1 * 1e12:g}pF * {c2 * 1e12:g}pF) / ({c1 * 1e12:g}pF + {c2 * 1e12:g}pF)"
                                      f" + ~3pF stray (load capacitance summed per leg)")

        # Crystal load capacitance validation
        target_load_pF = None
        target_load_source = None
        xtal_value = xtal.get("value", "")
        # Probe datasheet first (highest authority): facts.crystal.load_capacitance.
        # DatasheetFacts has no `crystal` category, so _cl_specs is always None
        # and the value-string parse and default below decide the target.
        _cache_dir = getattr(ctx, 'cache_dir', None)
        _xtal_mpn = xtal.get('mpn') or xtal.get('value') or ''
        _xtal_facts = get_facts(_xtal_mpn, cache_dir=_cache_dir, diagnostics=getattr(ctx, "diagnostics", None)) if _xtal_mpn else None
        _cl_specs = getattr(getattr(_xtal_facts, 'crystal', None), 'load_capacitance', None)
        if has_data(_cl_specs):
            _cl_sv = best(_cl_specs, min_confidence='medium')
            if _cl_sv is not None and _cl_sv.typ is not None:
                target_load_pF = _cl_sv.typ * 1e12  # Farads → pF
                target_load_source = "datasheet"
        # Try parsing from value string: "16MHz/18pF", "8MHz 20pF"
        if target_load_pF is None:
            load_match = re.search(r'(\d+\.?\d*)\s*pF', xtal_value, re.IGNORECASE)
            if load_match:
                target_load_pF = float(load_match.group(1))
                target_load_source = "parsed_from_value"
        # Frequency-based defaults — use granular lookup table
        if target_load_pF is None:
            freq = xtal_entry.get("frequency")
            if freq:
                target_load_pF = _crystal_default_cl(freq)
                if target_load_pF is not None:
                    target_load_source = "frequency_default"
        xtal_entry["target_load_pF"] = target_load_pF
        xtal_entry["target_load_source"] = target_load_source
        if target_load_pF and "effective_load_pF" in xtal_entry:
            error_pct = (xtal_entry["effective_load_pF"] - target_load_pF) / target_load_pF * 100
            xtal_entry["load_cap_error_pct"] = round(error_pct, 1)
            if target_load_source == "frequency_default":
                # Target is a statistical default, not from the actual crystal
                # datasheet. Don't report as out_of_spec — the default itself
                # may be wrong for this specific crystal part.
                if abs(error_pct) <= 10:
                    xtal_entry["load_cap_status"] = "ok"
                else:
                    xtal_entry["load_cap_status"] = "unverified"
            else:
                # Target is parsed from the crystal value string or datasheet —
                # high confidence, use normal thresholds.
                if abs(error_pct) <= 10:
                    xtal_entry["load_cap_status"] = "ok"
                elif abs(error_pct) <= 25:
                    xtal_entry["load_cap_status"] = "marginal"
                else:
                    xtal_entry["load_cap_status"] = "out_of_spec"

        _xtal_freq = xtal_entry.get("frequency")
        _xtal_freq_str = f" at {_xtal_freq}Hz" if _xtal_freq else ""
        xtal_entry["detector"] = "detect_crystal_circuits"
        xtal_entry["rule_id"] = "XL-DET"
        xtal_entry["category"] = "timing"
        xtal_entry["severity"] = "info"
        xtal_entry["confidence"] = "deterministic"
        xtal_entry["evidence_source"] = "topology"
        xtal_entry["summary"] = f"Crystal {xtal['reference']}{_xtal_freq_str}"
        xtal_entry["description"] = "Crystal oscillator circuit detected"
        xtal_entry["components"] = [xtal["reference"]]
        xtal_entry["nets"] = []
        xtal_entry["pins"] = []
        xtal_entry["recommendation"] = ""
        xtal_entry["report_context"] = {"section": "Timing", "impact": "", "standard_ref": ""}
        xtal_entry["provenance"] = make_provenance(
            "xtal_passive_caps", "deterministic",
            [xtal["reference"]] + [lc["ref"] for lc in load_caps])

        crystal_circuits.append(xtal_entry)

    # Detect active oscillators (TCXO, VCXO, MEMS, etc.)
    for comp in ctx.components:
        if comp["type"] == "oscillator":
            pass  # always include
        elif comp["type"] in ("crystal", "ic"):
            val_lower = comp.get("value", "").lower()
            lib_lower = comp.get("lib_id", "").lower()
            if not (any(kw in val_lower or kw in lib_lower for kw in _OSC_WORDS)
                    or _OSC_PART.search(val_lower)
                    or _OSC_PART.search(symbol_name(comp.get("lib_id", "")).lower())):
                continue
            # an oscillator word in a library named after an oscillator sheet (Altium "Local
            # Oscillator_0_MCP9801_0") is not the part when its description names another part
            # and its own Value names no oscillator
            if (comp["type"] == "ic" and not in_stock_oscillator_library(comp.get("lib_id", ""))
                    and names_other_part(comp.get("description"))
                    and not (any(kw in val_lower for kw in _OSC_WORDS) or _OSC_PART.search(val_lower))):
                continue
            # Exclude RF/analog ICs that happen to match oscillator keywords
            _osc_exclude = ("switch", "mux", "balun", "filter", "amplifier", "lna",
                            "driver", "mixer", "attenuator", "diplexer", "splitter",
                            "spdt", "sp3t", "sp4t", "74lvc", "74hc")
            if any(kw in val_lower or kw in lib_lower for kw in _osc_exclude):
                continue
            # Skip if already detected as a passive crystal
            if any(xc["reference"] == comp["reference"] for xc in crystal_circuits):
                continue
        else:
            continue

        ref = comp["reference"]
        # Find output net (clock output pin)
        out_net = None
        vcc_net = None
        for pin in comp.get("pins", []):
            net_name, _ = ctx.pin_net.get((ref, pin["number"]), (None, None))
            if not net_name:
                continue
            pname = pin.get("name", "").upper()
            if pname in ("OUT", "OUTPUT", "CLK", "CLKOUT"):
                out_net = net_name
            elif ctx.is_power_net(net_name) and not ctx.is_ground(net_name):
                vcc_net = net_name
        # do NOT fall back to the first non-power/non-ground pin as
        # output_net — on a misclassified bus peripheral that net is a data
        # line (e.g. I2C SCL), not a clock output. Leave out_net unset when
        # no clock-out-named pin is present; CD-DET phase 2 already skips
        # entries with no output_net.

        _osc_freq = _parse_crystal_frequency(comp.get("value", ""))
        _osc_freq_str = f" at {_osc_freq}Hz" if _osc_freq else ""
        crystal_circuits.append({
            "reference": ref,
            "value": comp.get("value", ""),
            "frequency": _osc_freq,
            "type": "active_oscillator",
            "output_net": out_net,
            "load_caps": [],
            "detector": "detect_crystal_circuits",
            "rule_id": "XL-DET",
            "category": "timing",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "summary": f"Crystal {ref}{_osc_freq_str}",
            "description": "Active oscillator detected",
            "components": [ref],
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Timing", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("xtal_active_oscillator", "deterministic", [ref]),
        })

    # IC pin-based crystal detection: find ICs with crystal-related pin names
    # (XTAL_IN/XTAL_OUT, XI/XO, OSC_IN/OSC_OUT) whose connected nets have small
    # caps (5-50pF) to ground.  Reports crystal circuits even without a classified
    # crystal component (common when crystal is in a generic footprint).
    _xtal_pin_re = re.compile(
        r'^(XTAL|OSC|XI|XO|XTAL_IN|XTAL_OUT|XTAL1|XTAL2|'
        r'OSC_IN|OSC_OUT|OSC1|OSC2|OSC32_IN|OSC32_OUT|'
        r'OSCI|OSCO|X_IN|X_OUT|XIN|XOUT|XT1|XT2|'
        r'XTALIN|XTALOUT|XTAL_P|XTAL_N|'
        r'RTC_XTAL|RTC_XI|RTC_XO|RTC32K_XP|RTC32K_XN)$', re.IGNORECASE)
    detected_refs = {xc["reference"] for xc in crystal_circuits}
    for ic in ctx.components:
        if ic["type"] != "ic":
            continue
        # Collect crystal-related pin nets for this IC
        xtal_pin_nets = []
        for pin in ic.get("pins", []):
            pname = pin.get("name", "")
            if _xtal_pin_re.match(pname):
                net_name, _ = ctx.pin_net.get((ic["reference"], pin["number"]), (None, None))
                if (net_name and not ctx.is_power_net(net_name) and not ctx.is_ground(net_name)
                        and not is_earth_name(net_name)):
                    xtal_pin_nets.append((pname, net_name))
        if len(xtal_pin_nets) < 2:
            continue
        # Check if these nets have small caps to ground (load caps)
        load_caps = []
        for _pname, net_name in xtal_pin_nets:
            if net_name not in ctx.nets:
                continue
            for p in ctx.nets[net_name]["pins"]:
                comp = ctx.comp_lookup.get(p["component"])
                if not comp or comp["type"] != "capacitor":
                    continue
                cap_ref = p["component"]
                if cap_ref in detected_refs or _not_a_load_cap(ctx, cap_ref):
                    continue
                cap_val = ctx.parsed_values.get(cap_ref)
                if cap_val and 5e-12 <= cap_val <= 50e-12:
                    cn1, cn2 = ctx.get_two_pin_nets(cap_ref)
                    other = cn2 if cn1 == net_name else cn1
                    if ctx.is_ground(other):
                        load_caps.append({
                            "ref": cap_ref,
                            "value": comp["value"],
                            "farads": cap_val,
                            "net": net_name,
                        })
        if len(load_caps) >= 2:
            # Check if any crystal component already covers these nets
            cap_nets = {lc["net"] for lc in load_caps}
            already_covered = False
            for xc in crystal_circuits:
                if any(lc["net"] in cap_nets for lc in xc.get("load_caps", [])):
                    already_covered = True
                    break
            if not already_covered:
                # Look for a feedback resistor bridging the two crystal nets
                fb_resistor = None
                net_list = list(cap_nets)
                if len(net_list) >= 2:
                    for r in ctx.components:
                        if r["type"] != "resistor":
                            continue
                        rn1, rn2 = ctx.get_two_pin_nets(r["reference"])
                        if rn1 in cap_nets and rn2 in cap_nets and rn1 != rn2:
                            rv = ctx.parsed_values.get(r["reference"])
                            if rv and rv >= 100e3:  # 100k+ = feedback resistor
                                fb_resistor = r["reference"]
                                break

                entry = {
                    "reference": ic["reference"],
                    "value": ic.get("value", ""),
                    "type": "ic_crystal_pins",
                    "ic_reference": ic["reference"],
                    "load_caps": load_caps,
                }
                if fb_resistor:
                    entry["feedback_resistor"] = fb_resistor
                legs = _load_legs(load_caps)
                if len(legs) >= 2:
                    c1, c2 = legs[0], legs[1]
                    cl_eff = (c1 * c2) / (c1 + c2) + 3e-12
                    entry["effective_load_pF"] = round(cl_eff * 1e12, 2)
                entry["detector"] = "detect_crystal_circuits"
                entry["rule_id"] = "XL-DET"
                entry["category"] = "timing"
                entry["severity"] = "info"
                entry["confidence"] = "deterministic"
                entry["evidence_source"] = "topology"
                entry["summary"] = f"Crystal {ic['reference']}"
                entry["description"] = "Crystal circuit inferred from IC XTAL pins"
                entry["components"] = [ic["reference"]]
                entry["nets"] = []
                entry["pins"] = []
                entry["recommendation"] = ""
                entry["report_context"] = {"section": "Timing", "impact": "", "standard_ref": ""}
                entry["provenance"] = make_provenance(
                    "xtal_ic_pin_inferred", "heuristic",
                    [ic["reference"]] + [lc["ref"] for lc in load_caps])
                crystal_circuits.append(entry)

    return crystal_circuits


def _is_decoupling_cap(comp: dict) -> bool:
    """A capacitor that is fitted on the board and is not a safety (Y-class) part."""
    return comp["type"] == "capacitor" and is_fitted(comp) and not is_safety_rated_cap(comp)


def detect_decoupling(ctx: AnalysisContext) -> list[dict]:
    """Detect decoupling capacitors per power rail."""
    # EQ-069: f_SRF = 1/(2π√(ESL×C)) (decoupling SRF)
    decoupling_analysis: list[dict] = []

    # For each power rail, compute total decoupling capacitance and frequency coverage
    power_nets = {}
    for net_name, net_info in ctx.nets.items():
        if net_name.startswith("__unnamed_"):
            continue
        if ctx.is_ground(net_name):
            continue
        if ctx.is_power_net(net_name):
            power_nets[net_name] = net_info

    for rail_name, rail_info in power_nets.items():
        rail_caps = []
        for p in rail_info["pins"]:
            comp = ctx.comp_lookup.get(p["component"])
            if comp and _is_decoupling_cap(comp):
                cap_val = ctx.parsed_values.get(p["component"])
                if cap_val:
                    # Check if other pin goes to ground
                    c_n1, c_n2 = ctx.get_two_pin_nets(p["component"])
                    other = c_n2 if c_n1 == rail_name else c_n1
                    if ctx.is_ground(other):
                        self_resonant = 1.0 / (2.0 * math.pi * math.sqrt(1e-9 * cap_val))  # ~1nH ESL estimate
                        rail_caps.append({
                            "ref": p["component"],
                            "value": comp["value"],
                            "farads": cap_val,
                            "self_resonant_hz": round(self_resonant, 0),
                        })

        if rail_caps:
            total_cap = sum(c["farads"] for c in rail_caps)
            decoupling_analysis.append({
                "rail": rail_name,
                "capacitors": rail_caps,
                "total_capacitance_uF": round(total_cap * 1e6, 3),
                "cap_count": len(rail_caps),
                "detector": "detect_decoupling",
                "rule_id": "DC-DET",
                "category": "decoupling",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Decoupling on {rail_name}",
                "description": f"Decoupling capacitors on power rail {rail_name}",
                "components": [c["ref"] for c in rail_caps],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Decoupling", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("decoup_cap_near_ic", "deterministic", [c["ref"] for c in rail_caps]),
            })
    return decoupling_analysis


# Input pins of current-sense amplifiers (INA219 IN+/IN-, INA180 VIN+/VIN-, MAX4080 RS+/RS-).
# Op-amps share these names, so they count only on a known sense IC.
_SENSE_AMP_INPUT_PINS = frozenset({"IN+", "IN-", "VIN+", "VIN-", "RS+", "RS-"})


def _is_sense_amp(comp: dict) -> bool:
    return names_sense_amp(comp.get("mpn", ""), comp.get("value", ""), symbol_name(comp.get("lib_id", "")))


def _is_trinamic(comp: dict) -> bool:
    """A Trinamic part, by its MPN, value or symbol name (TMC2209-LA)."""
    return any("tmc" in (name or "").lower() for name in (
        comp.get("mpn"), comp.get("value"), symbol_name(comp.get("lib_id", ""))))


def _is_instrumentation_amp(comp: dict) -> bool:
    lib_id = comp.get("lib_id") or ""
    return is_instrumentation_amp(
        comp.get("mpn", ""), comp.get("value", ""), symbol_name(lib_id),
        library=lib_id.split(":", 1)[0] if ":" in lib_id else "",
        description=comp.get("description", ""),
        pin_names=[p.get("name", "") for p in comp.get("pins", [])])


def _sense_ics_across(ctx: AnalysisContext, net_a: str, net_b: str,
                      exclude: frozenset) -> set[str]:
    """Known sense-amplifier ICs with a pin on both nets."""
    def ics_on(net):
        return {p["component"] for p in ctx.nets.get(net, {}).get("pins", [])}
    found = set()
    for ref in ics_on(net_a) & ics_on(net_b):
        comp = ctx.comp_lookup.get(ref)
        if not comp or comp["type"] != "ic":
            continue
        val = (comp.get("value", "") + " " + comp.get("lib_id", "")).lower()
        if _is_sense_amp(comp) and not any(kw in val for kw in exclude):
            found.add(ref)
    return found


def _sense_pin_key(pin_name: str) -> str:
    return pin_name.upper().rstrip("0123456789").rstrip("_")


def _opposite_input_reaches(ctx: AnalysisContext, ref: str, pin_key: str,
                            net: str, shunt_refs: list) -> bool:
    """True when ``ref``'s opposite input (IN+ for IN-) is on ``net``, directly or
    through one resistor (an input filter), so the shunt sits between its inputs."""
    want = pin_key[:-1] + ("-" if pin_key.endswith("+") else "+")
    reach = {net}
    for p in ctx.nets.get(net, {}).get("pins", []):
        r_comp = ctx.comp_lookup.get(p["component"])
        if r_comp and r_comp["type"] == "resistor" and p["component"] not in shunt_refs:
            a, b = ctx.get_two_pin_nets(p["component"])
            if a and b:
                reach.add(b if a == net else a)
    return any(p["component"] == ref and _sense_pin_key(p.get("pin_name", "")) == want
               for n in reach for p in ctx.nets.get(n, {}).get("pins", []))


def detect_current_sense(ctx: AnalysisContext) -> list[dict]:
    """Detect current sense circuits."""
    current_sense: list[dict] = []
    # Parallel shunts are one equivalent shunt; an unfitted shunt senses nothing
    shunt_candidates = [
        c for c in group_reps(ctx, [r for r in get_components_by_type(ctx, "resistor", with_parsed_values=True)
                                    if is_fitted(r)])
        if 0 < group_value(ctx, c["reference"]) <= 0.5
    ]

    _SENSE_PIN_PREFIXES = frozenset({
        "CS", "CSP", "CSN", "ISNS", "ISENSE", "IMON", "IOUT",
        "SEN", "SENSE", "VSENSE", "VSEN", "VS", "INP", "INN",
        "IS", "IAVG", "ISET",
    })
    # Trinamic motor drivers' pins for the sense resistor to ground of coil A and coil B
    _BRIDGE_SENSE_PINS = frozenset({"BRA", "BRB"})
    # IC families that are never current sense amplifiers
    _SENSE_IC_EXCLUDE = frozenset({
        # Ethernet PHY / RJ45 / MagJack
        "w5500", "w5100", "w5200", "ksz", "dp83", "lan87", "lan91",
        "hr911", "rj45", "magjack", "enc28j", "8p8c", "hr601", "arjm",
        # RS-485/RS-232/UART transceivers
        "lt178", "max48", "sn65hvd", "st348", "rs485", "rs232",
        "adm281", "adm485", "adm491", "sp338", "sp339", "isl3", "iso15",
        "max23", "max31", "max32",
    })

    for shunt in shunt_candidates:
        shunt_refs = group_members(ctx, shunt["reference"])
        # Support both 2-pin and 4-pin Kelvin shunts (R_Shunt: pins 1,4=current; 2,3=sense)
        sense_n1, sense_n2 = None, None
        motor_drivers = set()  # sense ICs known only by a motor driver's sense pin
        # Check for 4-pin Kelvin first (pins 1,4=current path; 2,3=sense)
        n1, _ = ctx.pin_net.get((shunt["reference"], "1"), (None, None))
        n4, _ = ctx.pin_net.get((shunt["reference"], "4"), (None, None))
        n3, _ = ctx.pin_net.get((shunt["reference"], "3"), (None, None))
        if n1 and n4 and n3:
            # 4-pin Kelvin shunt
            n2, _ = ctx.pin_net.get((shunt["reference"], "2"), (None, None))
            s_n1, s_n2 = n1, n4
            sense_n1, sense_n2 = n2, n3
        else:
            s_n1, s_n2 = ctx.get_two_pin_nets(shunt["reference"])
            if not s_n1 or not s_n2:
                continue
        if s_n1 == s_n2:
            continue
        # Skip if both nets are power/ground (bulk decoupling, not sensing). A rail known
        # only by its pins is a sense side here: a shunt feeding one is still a shunt.
        s1_pwr_or_gnd = ctx.is_ground(s_n1) or ctx.is_power_net(s_n1, by_pins=False) or is_earth_name(s_n1)
        s2_pwr_or_gnd = ctx.is_ground(s_n2) or ctx.is_power_net(s_n2, by_pins=False) or is_earth_name(s_n2)
        if s1_pwr_or_gnd and s2_pwr_or_gnd:
            # Between two rails (VBAT -> VBAT_LOAD) it is a shunt only when a known
            # sense amplifier has pins on both of them.
            if ctx.is_ground(s_n1) or ctx.is_ground(s_n2):
                continue
            rail_sense_ics = _sense_ics_across(ctx, s_n1, s_n2, _SENSE_IC_EXCLUDE)
            if not rail_sense_ics:
                continue

        shunt_ohms = group_value(ctx, shunt["reference"])

        # Find ICs connected to BOTH sides of the shunt.
        # Ground-net exclusion: GND connects to every IC on the board, so it
        # can't be used for "IC on both sides" matching.  When one side of the
        # shunt is GND, skip GND-side component collection entirely and instead
        # match only ICs on the non-GND side that are known sense parts or have
        # sense-related pin names on the shunt nets.

        # Treat power nets the same as GND — they connect to many ICs
        # through power pins and would cause the same false positive flood.
        side1_is_pwr = s1_pwr_or_gnd
        side2_is_pwr = s2_pwr_or_gnd
        has_pwr_side = side1_is_pwr or side2_is_pwr

        comps_on_n1 = set()
        comps_on_n2 = set()
        check_nets_1 = [s_n1] + ([sense_n1] if sense_n1 else [])
        check_nets_2 = [s_n2] + ([sense_n2] if sense_n2 else [])

        # Collect components on each side (skip power/GND side entirely)
        if not side1_is_pwr:
            for nn in check_nets_1:
                if nn in ctx.nets:
                    for p in ctx.nets[nn]["pins"]:
                        if p["component"] not in shunt_refs:
                            comps_on_n1.add(p["component"])
        if not side2_is_pwr:
            for nn in check_nets_2:
                if nn in ctx.nets:
                    for p in ctx.nets[nn]["pins"]:
                        if p["component"] not in shunt_refs:
                            comps_on_n2.add(p["component"])

        if s1_pwr_or_gnd and s2_pwr_or_gnd:
            sense_ics = rail_sense_ics
        elif has_pwr_side:
            # One side is a power/GND rail: use only the non-power side's
            # components.  Filter to ICs that are plausible current sense
            # monitors: either by part name or by having sense-related pin
            # names on the shunt nets.
            non_pwr_comps = comps_on_n1 if not side1_is_pwr else comps_on_n2
            non_pwr_nets = check_nets_1 if not side1_is_pwr else check_nets_2
            sense_ics_set = set()
            for cref in non_pwr_comps:
                ic_comp = ctx.comp_lookup.get(cref)
                if not ic_comp or ic_comp["type"] != "ic":
                    continue
                # Check if part is a known sense IC
                val_lower = (ic_comp.get("value", "") + " " + ic_comp.get("lib_id", "")).lower()
                # Skip excluded IC families
                if any(kw in val_lower for kw in _SENSE_IC_EXCLUDE):
                    continue
                if _is_sense_amp(ic_comp):
                    sense_ics_set.add(cref)
                    continue
                # Check if the IC's pin on this net has a sense-related name
                for nn in non_pwr_nets:
                    if nn not in ctx.nets:
                        continue
                    for p in ctx.nets[nn]["pins"]:
                        if p["component"] == cref:
                            pn = p.get("pin_name", "").upper().rstrip("0123456789+-")
                            if pn in _SENSE_PIN_PREFIXES:
                                sense_ics_set.add(cref)
                            elif (pn in _BRIDGE_SENSE_PINS and _is_trinamic(ic_comp)
                                  and (ctx.is_ground(s_n1) or ctx.is_ground(s_n2))):
                                motor_drivers.add(cref)
            motor_drivers -= sense_ics_set
            sense_ics_set |= motor_drivers
            sense_ics = sense_ics_set
        else:
            # Neither side is GND: use original "IC on both sides" algorithm
            sense_ics = comps_on_n1 & comps_on_n2
            # 1-hop: if no IC on both sides directly, look through filter resistors
            # (e.g., shunt -> R_filter -> sense IC is a common BMS pattern)
            if not any(ctx.comp_lookup.get(c, {}).get("type") == "ic" for c in sense_ics):
                for nn in check_nets_1:
                    if nn not in ctx.nets:
                        continue
                    for p in ctx.nets[nn]["pins"]:
                        r_comp = ctx.comp_lookup.get(p["component"])
                        if r_comp and r_comp["type"] == "resistor" and p["component"] not in shunt_refs:
                            r_other = ctx.get_two_pin_nets(p["component"])
                            if r_other[0] and r_other[1]:
                                hop_net = r_other[1] if r_other[0] == nn else r_other[0]
                                if hop_net in ctx.nets:
                                    for hp in ctx.nets[hop_net]["pins"]:
                                        comps_on_n1.add(hp["component"])
                for nn in check_nets_2:
                    if nn not in ctx.nets:
                        continue
                    for p in ctx.nets[nn]["pins"]:
                        r_comp = ctx.comp_lookup.get(p["component"])
                        if r_comp and r_comp["type"] == "resistor" and p["component"] not in shunt_refs:
                            r_other = ctx.get_two_pin_nets(p["component"])
                            if r_other[0] and r_other[1]:
                                hop_net = r_other[1] if r_other[0] == nn else r_other[0]
                                if hop_net in ctx.nets:
                                    for hp in ctx.nets[hop_net]["pins"]:
                                        comps_on_n2.add(hp["component"])
                sense_ics = comps_on_n1 & comps_on_n2
        for ic_ref in sorted(sense_ics):
            ic_comp = ctx.comp_lookup.get(ic_ref)
            if not ic_comp or not is_fitted(ic_comp):
                continue
            # Only consider ICs (sense amplifiers, MCUs with ADC)
            if ic_comp["type"] not in ("ic",):
                continue
            # A motor driver's trip voltage is set in the chip and by its reference: not known here
            is_driver = ic_ref in motor_drivers
            limits_known = shunt_ohms > 0 and not is_driver
            high_net, low_net = (s_n2, s_n1) if is_driver and ctx.is_ground(s_n1) else (s_n1, s_n2)

            current_sense.append({
                "shunt": group_part(ctx, shunt["reference"], "ohms"),
                "sense_ic": {
                    "ref": ic_ref,
                    "value": ic_comp.get("value", ""),
                    "type": ic_comp.get("type", ""),
                },
                "high_net": high_net,
                "low_net": low_net,
                "max_current_50mV_A": round(0.05 / shunt_ohms, 3) if limits_known else None,
                "max_current_100mV_A": round(0.1 / shunt_ohms, 3) if limits_known else None,
                "detector": "detect_current_sense",
                "rule_id": "CS-DET",
                "category": "current_measurement",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Current sense {shunt['reference']}",
                "description": ("Current sense resistor on a motor driver's sense pin" if is_driver
                                else "Current sense shunt with amplifier IC detected"),
                "provenance": make_provenance("cs_motor_driver_sense" if is_driver else "cs_ic_differential",
                                              "deterministic", [shunt["reference"], ic_ref]),
                "components": shunt_refs + [ic_ref],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Current Measurement", "impact": "", "standard_ref": ""},
            })
    # Second pass: detect shunts with IC-integrated current sense amplifiers.
    # These ICs have sense pins (CSA, SEN, SNS, ISENSE, IMON, CSP, CSN, SH)
    # but weren't caught by the first pass because they may not be on both sides.
    # A motor driver on the shunt does not rule out another IC that senses it.
    driver_shunts = {(entry["shunt"]["ref"], entry["sense_ic"]["ref"]) for entry in current_sense
                     if entry["provenance"]["evidence"] == "cs_motor_driver_sense"}
    matched_shunts = {entry["shunt"]["ref"] for entry in current_sense
                      if (entry["shunt"]["ref"], entry["sense_ic"]["ref"]) not in driver_shunts}
    _integrated_csa_pins = frozenset({
        "CSA", "CSB", "SEN", "SENP", "SENN", "SNS", "SNSP", "SNSN",
        "ISENSE", "IMON", "IOUT", "CSP", "CSN", "CS+", "CS-",
        "SH", "SHP", "SHN", "ISENP", "ISENN",
    })

    for shunt in shunt_candidates:
        if shunt["reference"] in matched_shunts:
            continue
        shunt_ohms = group_value(ctx, shunt["reference"])
        if not shunt_ohms or shunt_ohms > 1.0:
            continue

        s_n1, s_n2 = ctx.get_two_pin_nets(shunt["reference"])
        if not s_n1 or not s_n2 or s_n1 == s_n2:
            continue

        # Check each side's net for IC pins with CSA-related names
        for net_name in (s_n1, s_n2):
            if net_name not in ctx.nets:
                continue
            for p in ctx.nets[net_name]["pins"]:
                ic_comp = ctx.comp_lookup.get(p["component"])
                if not ic_comp or ic_comp["type"] != "ic" or not is_fitted(ic_comp):
                    continue
                if (shunt["reference"], p["component"]) in driver_shunts:
                    continue
                # Skip excluded IC families
                _val_lower2 = (ic_comp.get("value", "") + " " + ic_comp.get("lib_id", "")).lower()
                if any(kw in _val_lower2 for kw in _SENSE_IC_EXCLUDE):
                    continue
                pn = _sense_pin_key(p.get("pin_name", ""))
                if pn in _integrated_csa_pins or (
                        pn in _SENSE_AMP_INPUT_PINS
                        and _is_sense_amp(ic_comp)
                        and _opposite_input_reaches(
                            ctx, p["component"], pn, s_n2 if net_name == s_n1 else s_n1,
                            group_members(ctx, shunt["reference"]))):
                    current_sense.append({
                        "shunt": group_part(ctx, shunt["reference"], "ohms"),
                        "sense_ic": {
                            "ref": p["component"],
                            "value": ic_comp.get("value", ""),
                            "type": "integrated_csa",
                        },
                        "high_net": s_n1,
                        "low_net": s_n2,
                        "max_current_50mV_A": round(0.05 / shunt_ohms, 3) if shunt_ohms > 0 else None,
                        "max_current_100mV_A": round(0.1 / shunt_ohms, 3) if shunt_ohms > 0 else None,
                        "detector": "detect_current_sense",
                        "rule_id": "CS-DET",
                        "category": "current_measurement",
                        "severity": "info",
                        "confidence": "deterministic",
                        "evidence_source": "topology",
                        "summary": f"Current sense {shunt['reference']}",
                        "description": "Current sense shunt with integrated CSA detected",
                        "components": group_members(ctx, shunt["reference"]) + [p["component"]],
                        "nets": [],
                        "pins": [],
                        "recommendation": "",
                        "report_context": {"section": "Current Measurement", "impact": "", "standard_ref": ""},
                        "provenance": make_provenance("cs_integrated_pin", "heuristic", [shunt["reference"], p["component"]]),
                    })
                    matched_shunts.add(shunt["reference"])
                    break
            if shunt["reference"] in matched_shunts:
                break

    return current_sense


def _infer_rail_voltage(net_name):
    """Infer voltage from a power rail net name. Returns float or None."""
    if not net_name:
        return None
    name = net_leaf(net_name).upper().strip()
    # A leading minus is a negative rail (-5V, -VBAT)
    if name.startswith("-"):
        v = _infer_rail_voltage(name[1:])
        return -v if v else v
    # VxPy notation: V3P3 → 3.3, V1P8 → 1.8
    m = re.match(r'V(\d+)P(\d+)', name)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.match(r'[+]?(\d+)V(\d+)', name)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.match(r'[+]?(\d+\.?\d*)V', name)
    if m:
        return float(m.group(1))
    if "VBUS" in name:
        return 5.0
    # only non-data USB nets (VBUS-ish) default to 5V
    if "USB" in name and not is_usb_data_net_name(name):
        return 5.0
    if "VBAT" in name:
        return 3.7
    return None


@dataclass
class _RegulatorCandidate:
    """An IC that passed the regulator screen, with the pin roles and name keys the build phase reads."""
    ic: dict
    ref: str
    ic_pins: dict
    fb_pin: tuple | None
    sw_pin: tuple | None
    vin_pin: tuple | None
    vout_pin: tuple | None
    boot_pin: tuple | None
    lib_part_name: str
    desc_lower: str
    lib_val_lower: str
    has_reg_keyword: bool
    fb_candidates: tuple = ()  # every FB/ADJ pin as (name, net), in natural name order
    pass_controller: bool = False  # drives an external pass transistor from its BASE pin
    bootstrap_pin: bool = False  # boot_pin, or any pin _is_bootstrap_pin reads as a bootstrap


# A dash between a negative-supply word and a voltage is a sign there (V-5V, VEE-12V, V-3V3, VEE-12),
# not a word separator; a channel number (V-1, VSS-1, AVSS-0) is no voltage.
_NEG_SUPPLY_DASH = re.compile(r'(?:^|[_\s])(?:V|VEE|AVEE|VSS|AVSS|VNEG)-(?:\d+(?:[.,]\d+)?V|\d{2,}(?![\d.]))')


def detect_power_regulators(ctx: AnalysisContext, voltage_dividers: list[dict]) -> list[dict]:
    """Detect power regulator topology. Takes voltage_dividers for feedback matching."""
    power_regulators: list[dict] = []

    # Deduplicate multi-unit ICs
    for ic in get_unique_ics(ctx):
        cand = _screen_regulator_candidate(ctx, ic)
        if cand is None:
            continue
        if isinstance(cand, dict):
            power_regulators.append(cand)
            continue
        power_regulators.append(_build_regulator_record(ctx, cand, voltage_dividers))

    _cross_reference_feedback_dividers(ctx, power_regulators, voltage_dividers)
    _attach_regulator_capacitors(ctx, power_regulators)
    _estimate_regulator_dissipation(ctx, power_regulators)

    return power_regulators


# Part-number prefixes of non-regulators with regulator-like pins: TI DACs (DAC53401, DAC8551;
# OUT + FB), EPC ePower stages (EPC23101-EPC23104) and MOSFET gate drivers (NCP81155, ADP3110A,
# LTC7061; SW + BST + an inductor)
_NON_REGULATOR_PREFIX = re.compile(r"(dac\d|epc23\d|ncp8115\d|adp311\d|ltc706\d)")

# The ADP150 and ADP151 LDOs, not a longer number (ADP1500)
_ADP150_NAME = re.compile(r"(?<![a-z0-9])adp15[01](?!\d)")

# A GPIO on a port other than H (PA0, PB12). On a part with such pins, PH0/PH1 are port H GPIOs,
# not switch pins. H is left out because a multi-phase regulator's PH1/PH2 would match it.
_GPIO_PORT_PIN = re.compile(r"^P[A-GI-K]\d{1,2}$")


_SWITCH_OUT_GND_PINS = frozenset({"GND", "PGND", "AGND", "VSS"})
_SWITCH_OUT_VIN_PINS = frozenset({"VIN", "VI", "IN", "PVIN", "AVIN", "INPUT"})


def _drives_smps_inductor(ctx: AnalysisContext, ref: str, net: str | None) -> bool:
    """An MCU's internal-SMPS switch pin in use: its net carries an inductor, is not a supply
    rail and holds no other pin of the part (with the SMPS bypassed, VLXSMPS is tied to VDD)."""
    if (not net or ctx.is_ground(net) or _parse_voltage_from_net_name(net) is not None
            or ctx.is_power_net(net, by_pins=False)):
        return False
    if any(p["component"] == ref and not (p.get("pin_name") or "").upper().startswith("VLX")
           for p in ctx.nets.get(net, {}).get("pins", [])):
        return False
    return bool(ctx.nq and ctx.nq.inductors_on_net(net, exclude_ref=ref))


_NC_PIN_NAME = re.compile(r"(?:D?NC|NIC|N/C|N\.C\.?)(?:[_@]?\d+)?")


def _is_nc_pin(pin: dict) -> bool:
    """A symbol pin that is not connected inside the part, by its type or its name (NC, N.C., DNC, NC_2)."""
    return pin_kind(pin.get("type")) == "no_connect" or bool(_NC_PIN_NAME.fullmatch((pin.get("name") or "").upper()))


def _pin_leaf(pin: dict) -> str:
    return (pin.get("pin_name") or "").upper().rstrip("0123456789").rstrip("_")


def _own_ground_nets(ctx: AnalysisContext, ref: str) -> set[str]:
    """Nets on *ref*'s GND pins, except a net that is not ground and is named for a voltage
    (+5V, or an inverting converter's -5V output)."""
    return {pin_net for pin_net, _ in ctx.ref_pins.get(ref, {}).values()
            if (ctx.is_ground(pin_net) or _parse_voltage_from_net_name(pin_net) is None)
            and any(p["component"] == ref and _pin_leaf(p) in _SWITCH_OUT_GND_PINS
                    for p in ctx.nets.get(pin_net, {}).get("pins", []))}


def _is_switch_output(ctx: AnalysisContext, ref: str, net: str | None) -> bool:
    """*net* carries an inductor and a diode besides *ref*, no capacitor to ground, and is not a
    named power rail or one of *ref*'s own input or ground nets. A capacitor to the net of
    *ref*'s GND pin counts as one to ground, unless that net is a voltage-named non-ground one."""
    if (not net or net not in ctx.nets or ctx.is_ground(net)
            or (ctx.is_power_net(net) and not net.startswith("__unnamed_"))):
        return False
    if any(p["component"] == ref and _pin_leaf(p) in (_SWITCH_OUT_GND_PINS | _SWITCH_OUT_VIN_PINS)
           for p in ctx.nets[net]["pins"]):
        return False
    own_ground = _own_ground_nets(ctx, ref)
    kinds = set()
    for p in ctx.nets[net]["pins"]:
        other = p["component"]
        if other == ref:
            continue
        kind = (ctx.comp_lookup.get(other) or {}).get("type")
        if kind == "capacitor" and any(
                n != net and (ctx.is_ground(n) or n in own_ground)
                for n, _ in ctx.ref_pins.get(other, {}).values()):
            return False
        kinds.add(kind)
    return "inductor" in kinds and "diode" in kinds


def _drives_external_pass(ctx: AnalysisContext, ref: str) -> bool:
    """*ref*'s BASE pin drives another part: an LDO controller's external pass transistor (HX711),
    which carries the regulator's drop instead of the IC."""
    for pin_num, (net, _) in ctx.ref_pins.get(ref, {}).items():
        pins = ctx.nets[net]["pins"] if net in ctx.nets else []
        if any(p["component"] == ref and p["pin_number"] == pin_num
               and p.get("pin_name", "").upper() == "BASE" for p in pins):
            return any(p["component"] != ref for p in pins)
    return False


def _screen_regulator_candidate(ctx: AnalysisContext, ic: dict) -> _RegulatorCandidate | dict | None:
    """Reject non-regulators; return the keyword-only PMIC record finished, else the candidate."""
    ref = ic["reference"]

    # Skip components with no mapped pins (title blocks, graphics)
    # Allow keyword-matched PMICs through even without pins (legacy format)
    _no_pins = not ic.get("pins")

    # Skip known non-regulator IC families. A part stem or board name is read from the value and
    # symbol name (a project library is often named after its board or main part); a category
    # word from the whole lib_id (KiCad's Memory_EEPROM, Interface_UART libraries).
    _lib_val_check = (ic.get("lib_id", "") + " " + ic.get("value", "")).lower()
    _part_text = (ic.get("value", "") + " " + symbol_name(ic.get("lib_id", ""))).lower()
    _non_reg_categories = ("eeprom", "flash", "spi_flash", "rtc", "uart",
                           "usb_uart", "buffer", "logic_", "encoder")
    if any(k in _lib_val_check for k in _non_reg_categories):
        return None
    _non_reg_exclude = ("w25q", "at24c", "24c0", "pcf85", "ht42b", "ch340",
                        "cp210", "ft232", "74lvc", "74hc",
                        # WiFi/BT modules with filter inductors
                        "ap6212", "ap6236", "ap6256", "esp32", "esp8266",
                        "cyw43", "wl18",
                        # Dev board modules (not regulators)
                        "nucleo", "arduino", "raspberry", "teensy",
                        "feather", "pico")
    if any(k in _part_text for k in _non_reg_exclude):
        return None
    if any(_NON_REGULATOR_PREFIX.match(t.strip().lower())
           for t in (ic.get("value", ""), symbol_name(ic.get("lib_id", "")))):
        return None

    ic_pins = {}  # pin_name -> (net_name, pin_number)
    for pin_num, (net_name, _) in ctx.ref_pins.get(ref, {}).items():
        pin_name = ""
        if net_name and net_name in ctx.nets:
            for p in ctx.nets[net_name]["pins"]:
                if p["component"] == ref and p["pin_number"] == pin_num:
                    pin_name = p.get("pin_name", "").upper()
                    break
        ic_pins[pin_name] = (net_name, pin_num)

    # Look for regulator pin patterns
    fb_pin = None
    sw_pin = None
    vin_pin = None
    vout_pin = None
    boot_pin = None
    fb_candidates = []

    has_gpio_ports = any(_GPIO_PORT_PIN.match(n) for n in ic_pins)
    is_mcu = bool(gpio_port_pins(ic_pins))
    for pname, (net, pnum) in ic_pins.items():
        # Use startswith for pins that may have numeric suffixes (FB1, SW2, etc.)
        pn_base = pname.rstrip("0123456789").rstrip("_")  # Strip trailing digits and underscores (FB_1→FB)
        if pn_base == "PH" and pname != "PH" and has_gpio_ports:
            pn_base = pname
        # Split composite pin names like "FB/VOUT" into parts
        pn_parts = {p.strip() for p in pname.split("/")} | {pn_base}
        if pn_parts & {"FB", "VFB", "ADJ", "VADJ"}:
            fb_candidates.append((pname, net))
            # Composite names like "FB/VOUT" also set vout_pin
            if not vout_pin and pn_parts & _VOUT_PIN_NAMES:
                vout_pin = (pname, net)
        elif pn_parts & {"SW", "PH", "LX"} or (pn_base in ("VLX", "VLXSMPS")
                                               and _drives_smps_inductor(ctx, ref, net)):
            if not sw_pin:
                sw_pin = (pname, net)
        elif pn_parts & {"VIN", "VI", "IN", "PVIN", "AVIN", "INPUT"} or pname == "VDDSMPS":
            vin_pin = (pname, net)
        elif pn_parts & _VOUT_PIN_NAMES:
            vout_pin = (pname, net)
        elif pn_parts & _BOOTSTRAP_PIN_TOKENS and not is_mcu:
            # On a microcontroller a BOOTn pin selects the boot mode or bootstraps a gate
            # driver (STSPIN32); it is not the regulator's bootstrap
            boot_pin = (pname, net)

    # OUT1 / OUT2 driven from IN1 / IN2 are a motor driver's half bridges, not a regulator's rails,
    # unless a supply sits on them (a dual LDO's IN1 / OUT1): a power net, or a pin typed as power
    if (vin_pin and vout_pin and not fb_candidates and not sw_pin and not boot_pin
            and vin_pin[0][-1:].isdigit()
            and sum(re.fullmatch(r"V?OUT_?\d+", n) is not None and not ctx.is_ground(net)
                    for n, (net, _) in ic_pins.items()) > 1
            and not any(ctx.is_power_net(net) or any(
                p["component"] == ref and p.get("pin_name", "").upper() == name
                and p.get("pin_type") in ("power_in", "power_out") for p in ctx.nets.get(net, {}).get("pins", []))
                for name, net in (vin_pin, vout_pin))):
        return None

    # Order several FB pins by name (ADJ1 before ADJ2), not by net enumeration order
    fb_candidates.sort(key=lambda c: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", c[0])])
    if fb_candidates:
        fb_pin = fb_candidates[0]

    # A pin named as an output that drives an inductor and a catch diode with no capacitor to
    # ground is a non-synchronous converter's switch pin (LM2596's OUT, LM2675's VOUT)
    if (vout_pin and not sw_pin and vout_pin not in fb_candidates
            and _is_switch_output(ctx, ref, vout_pin[1])):
        sw_pin, vout_pin = vout_pin, None

    # An MCU SMPS senses its output on VFBSMPS, past every inductor of its filter (STM32WB:
    # VLXSMPS -> 10 nH -> 10 uH -> VFBSMPS)
    if (sw_pin and sw_pin[0].rstrip("0123456789").rstrip("_") in ("VLX", "VLXSMPS")
            and not vout_pin and (ic_pins.get("VFBSMPS") or (None,))[0]):
        vout_pin = ("VFBSMPS", ic_pins["VFBSMPS"][0])

    # An LDO controller drives an external pass transistor from its BASE pin and senses its output
    # through VFB (HX711: VSUP in, BASE, AVDD out, VFB). Its regulator is unused when VFB is
    # grounded or BASE drives nothing; the part is then not a regulator.
    pass_controller = False
    if fb_pin and not sw_pin and "BASE" in ic_pins and "AVDD" in ic_pins:
        if not fb_pin[1] or ctx.is_ground(fb_pin[1]) or not _drives_external_pass(ctx, ref):
            return None
        pass_controller = True
        vout_pin = ("AVDD", ic_pins["AVDD"][0])
        if not vin_pin and "VSUP" in ic_pins:
            vin_pin = ("VSUP", ic_pins["VSUP"][0])

    if not fb_pin and not sw_pin and not vout_pin:
        # For pin-less ICs (legacy format), check keywords before
        # giving up — PMICs like AXP803 won't have pin data
        if not _no_pins:
            return None  # Not a regulator
        _kw_check = (ic.get("lib_id", "") + " " + ic.get("value", "")).lower()
        _kw_pmic = ("regulator", "ldo", "buck", "boost", "converter", "pmic",
                    "axp", "mt36", "dd40", "tplp", "hx630", "ip51",
                    "ams1117", "lm317", "lm78", "lm79", "tps5", "tps6")
        if not any(k in _kw_check for k in _kw_pmic):
            return None
        # Add as minimal keyword-only entry
        return {
            "ref": ref,
            "value": ic.get("value", ""),
            "lib_id": ic.get("lib_id", ""),
            "topology": "unknown",
            "input_rail": None,
            "output_rail": None,
            "estimated_vout": None,
            "feedback_divider": None,
            "inductor": None,
            "detector": "detect_power_regulators",
            "rule_id": "PR-DET",
            "category": "power_management",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "summary": f"Regulator {ref} unknown",
            "description": "Power regulator detected by keyword match (no pin data)",
            "components": [ref],
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Power Management", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("reg_keyword", "heuristic", [ref]),
        }

    # Early lib_id check
    lib_id_raw = ic.get("lib_id", "")
    lib_part_name = lib_id_raw.split(":")[-1] if ":" in lib_id_raw else ""
    desc_lower = ic.get("description", "").lower()
    lib_val_lower = (lib_id_raw + " " + ic.get("value", "") + " " + lib_part_name).lower()
    reg_lib_keywords = ("regulator", "regul", "ldo", "vreg", "buck", "boost",
                       "converter", "dc-dc", "dc_dc", "linear_regulator",
                       "switching_regulator",
                       "ams1117", "lm317", "lm78", "lm79", "ld1117", "ld33",
                       "ap6", "tps5", "tps6", "tlv7", "rt5", "mp1", "mp2",
                       "sy8", "max150", "max170", "ncp1", "xc6", "mcp170",
                       "mic29", "mic55", "ap2112", "ap2210", "ap73",
                       "ncv4", "lm26", "lm11", "78xx",
                       "79xx", "lt308", "lt36", "ltc36", "lt86", "ltc34",
                       # Asian manufacturer LDOs
                       "tplp", "hx630",
                       # PMICs and boost converters
                       "axp", "mt36", "pmic", "dd40", "ip51",
                       )
    has_reg_keyword = (any(k in lib_val_lower for k in reg_lib_keywords) or
                      bool(_ADP150_NAME.search(_part_text)) or
                      any(k in desc_lower for k in ("regulator", "ldo", "vreg",
                                                    "voltage regulator")))

    # Exclude RF amplifiers/LNAs that have VIN/VOUT but aren't regulators
    _rf_exclude = ("lna", "mmic", "mga-", "bga-", "bgb7", "trf37",
                   "sga-", "tqp3", "sky67", "gali-", "bfp7", "bfr5")
    if any(k in _part_text for k in _rf_exclude):
        return None

    # Exclude power multiplexers/load switches/ideal diode controllers
    if any(k in lib_val_lower for k in ("power_mux", "load_switch", "ideal_diode")):
        return None
    _power_mux_exclude = ("tps211", "tps212", "ltc441",
                          # Ideal diode OR controllers
                          "lm6620", "lm6610", "ltc435", "ltc430")
    if any(k in _part_text for k in _power_mux_exclude):
        return None
    if is_load_switch_part(ic.get("value", ""), symbol_name(lib_id_raw), ic.get("mpn") or ""):
        return None
    # Exclude components with load/power switch descriptions
    if names_load_switch(desc_lower):
        return None

    # Exclude op-amps, instrumentation amps, and ADCs with FB-like pins
    if any(k in lib_val_lower for k in ("comparator", "op_amp", "opamp")):
        return None
    _opamp_adc_exclude = ("ada48", "ad8", "opa", "lm358", "lm324",
                          "lmv3", "tlv9", "mcp60", "mcp61",
                          "ads1", "mcp3", "max11",
                          "ina21", "ina22", "ina23")
    if any(k in _part_text for k in _opamp_adc_exclude):
        return None

    if not fb_pin and not boot_pin:
        if not sw_pin and not has_reg_keyword:
            # Only VOUT pin, no regulator keywords → check if VIN+VOUT
            # both connect to distinct power nets (custom-lib LDOs like TC1185)
            if vin_pin and vout_pin:
                in_net = vin_pin[1]
                out_net = vout_pin[1]
                if not (ctx.is_power_net(in_net) and ctx.is_power_net(out_net)
                        and in_net != out_net):
                    return None
            else:
                return None
        if sw_pin and not has_reg_keyword:
            # SW pin but check if inductor is connected
            if not _switch_node_inductor(ctx, ref, sw_pin[1])[1]:
                return None

    return _RegulatorCandidate(
        ic=ic, ref=ref, ic_pins=ic_pins, fb_pin=fb_pin, sw_pin=sw_pin, vin_pin=vin_pin,
        vout_pin=vout_pin, boot_pin=boot_pin, lib_part_name=lib_part_name,
        desc_lower=desc_lower, lib_val_lower=lib_val_lower, has_reg_keyword=has_reg_keyword,
        fb_candidates=tuple(fb_candidates), pass_controller=pass_controller,
        bootstrap_pin=bool(boot_pin) or (not is_mcu and any(
            _is_bootstrap_pin(ctx, ref, net, pname) for pname, (net, _) in ic_pins.items() if net)),
    )


# A part's switch pins: SW, LX, PH, VLX and their lettered or numbered forms (SW2, SW1A, SWN, SWAB2,
# LX2-1, SW@1, LX_(PAD)). Not a debug pin (SWDIO, SWCLK, SWO) nor a supply, enable or sense pin that
# starts the same way (SWIN, SWOUT, SWEN, LXSNS).
_SWITCH_PIN = re.compile(r"(?:SW|LX|PH|VLX)(?:[A-CNP]|AB|CD)?(?:[-_@]*\d[A-D]?|_[A-D])*(?:_?\(PAD\))?")
_SHUNT_OHMS = 0.1  # a resistor of up to this value in series with the inductor is a current-sense shunt


def _is_switch_pin_name(name: str) -> bool:
    return any(_SWITCH_PIN.fullmatch(x.strip()) for x in name.upper().split("/"))


def _switch_pin_nets(ctx: AnalysisContext, ref: str) -> list[str]:
    """The nets on *ref*'s switch pins, sorted, ground left out."""
    pins = [(net, (p.get("pin_name") or "").upper()) for net in _part_nets(ctx, ref)
            for p in ctx.nets.get(net, {}).get("pins", []) if p.get("component") == ref]
    has_gpio_ports = any(_GPIO_PORT_PIN.match(name) for _, name in pins)
    return sorted({net for net, name in pins
                   if _is_switch_pin_name(name)
                   and not (has_gpio_ports and name != "PH" and name.startswith("PH"))
                   and not ctx.is_ground(net)})


def _series_shunt_nets(ctx: AnalysisContext, net: str) -> set[str]:
    """The far nets of the fitted current-sense shunts and 0 ohm links on *net*, ground left out."""
    out = set()
    for p in ctx.nets.get(net, {}).get("pins", []):
        comp = ctx.comp_lookup.get(p["component"]) or {}
        ohms = ctx.parsed_values.get(p["component"])
        if comp.get("type") == "resistor" and ohms is not None and ohms <= _SHUNT_OHMS and is_fitted(comp):
            out.update(n for n in ctx.get_two_pin_nets(p["component"]) if n and n != net and not ctx.is_ground(n))
    return out


def _switch_node_inductor(ctx: AnalysisContext, ref: str, sw_net: str) -> tuple[str, str | None]:
    """(net, inductor): the switch node of *ref* that carries an inductor and that inductor, else
    (*sw_net*, None). *sw_net* first, then the part's other switch pins (SW1 / SW2 on separate nets),
    then the far side of a sense shunt in series with one, then a boost's input inductor. A fitted
    inductor comes before an unfitted one."""
    if not ctx.nq or not sw_net:
        return sw_net, None
    nets = [n for n in _switch_pin_nets(ctx, ref) if n != sw_net]
    # a grounded switch pin is an unused channel's: it comes last
    nets = nets + [sw_net] if ctx.is_ground(sw_net) else [sw_net] + nets
    past_shunt = sorted(n for n in {far for net in nets for far in _series_shunt_nets(ctx, net)}
                        if n not in nets and not ctx.is_power_net(n))
    found = [(net, ind["reference"]) for net in nets + past_shunt
             for ind in ctx.nq.inductors_on_net(net, exclude_ref=ref)]
    fitted = [f for f in found if is_fitted(ctx.comp_lookup.get(f[1]) or {})]
    return (fitted or found or [_boost_input_inductor(ctx, ref, sw_net)])[0]


def _rectifier_joins(ctx: AnalysisContext, anode_net: str, net: str) -> bool:
    """A diode with its anode on *anode_net*, or a transistor's channel, has another pin on *net*."""
    far = {p["component"] for p in ctx.nets.get(net, {}).get("pins", [])}
    return any(p["component"] in far
               and (p.get("pin_name") or "").upper() not in ("K", "C", "CATHODE", "G", "GATE", "B", "BASE")
               and (ctx.comp_lookup.get(p["component"]) or {}).get("type") in ("diode", "transistor", "other")
               for p in ctx.nets.get(anode_net, {}).get("pins", []))


def _capacitor_to_ground(ctx: AnalysisContext, net: str) -> bool:
    """A capacitor joins *net* to ground: a supply or filter node, not a switch node."""
    return any((ctx.comp_lookup.get(p["component"]) or {}).get("type") == "capacitor"
               and any(ctx.is_ground(n) for n in _part_nets(ctx, p["component"]))
               for p in ctx.nets.get(net, {}).get("pins", []))


def _boost_input_inductor(ctx: AnalysisContext, ref: str, sw_net: str) -> tuple[str, str | None]:
    """(node, inductor) of a boost whose switch pin is not on the inductor: the inductor runs from the
    part's input pin to a node that a diode or a transistor joins to *sw_net* (a controller's external
    switch, or a switch pin drawn on the cathode side of the diode), else (*sw_net*, None). A node with
    a capacitor to ground is the far side of an input filter, not such a node."""
    for vin in _part_nets(ctx, ref):
        if ctx.is_ground(vin) or not any(
                p.get("component") == ref and _pin_leaf(p) in _SWITCH_OUT_VIN_PINS
                for p in ctx.nets.get(vin, {}).get("pins", [])):
            continue
        for ind in ctx.nq.inductors_on_net(vin, exclude_ref=ref):
            a, b = ctx.get_two_pin_nets(ind["reference"])
            node = b if a == vin else a
            if (node and node != vin and not ctx.is_ground(node) and _rectifier_joins(ctx, node, sw_net)
                    and not _capacitor_to_ground(ctx, node)):
                return node, ind["reference"]
    return sw_net, None


def _filtered_from(ctx: AnalysisContext, vin_net: str | None, nets: set[str]) -> bool:
    """The input pin's net is fed from one of *nets* through a filter resistor (up to 100 ohm)."""
    for p in ctx.nets.get(vin_net or "", {}).get("pins", []):
        comp = ctx.comp_lookup.get(p["component"]) or {}
        ohms = ctx.parsed_values.get(p["component"])
        if (comp.get("type") == "resistor" and ohms is not None and ohms <= 100 and is_fitted(comp)
                and not nets.isdisjoint(set(_part_nets(ctx, p["component"])) - {vin_net})):
            return True
    return False


def _shunt_on_input(ctx: AnalysisContext, sw_net: str, vin_net: str | None, rail: str,
                    fb_tops: list[str]) -> bool:
    """The shunt between the inductor and *rail* is on a boost's input: a rectifier feeds the top net of
    a feedback divider (*fb_tops*) from the switch node, a diode's anode sits on the switch node and its
    cathode on a net that is neither ground nor the input, or the part's input pin is fed from *rail*
    through a filter resistor (up to 100 ohm)."""
    if any(_rectifier_joins(ctx, sw_net, top) for top in fb_tops):
        return True
    for p in ctx.nets.get(sw_net, {}).get("pins", []):
        if ((ctx.comp_lookup.get(p["component"]) or {}).get("type") == "diode"
                and (p.get("pin_name") or "").upper() in ("A", "ANODE")
                and any(n not in (sw_net, vin_net) and not ctx.is_ground(n)
                        for n in _part_nets(ctx, p["component"]))):
            return True
    return _filtered_from(ctx, vin_net, {rail})


# A pin that senses or takes the converter's output: a charger's battery sense, a buck controller's VOUT
# sense, or its bias supply taken from the output.
_OUTPUT_SENSE_PIN = re.compile(r"SRN|BAT_?SENSE?\+?|VOUT\d?|VOS|EXTVCC|VCCX")


def _shunt_side_unknown(ctx: AnalysisContext, ref: str, sw_net: str, vin_net: str | None, rail: str,
                        far: str, fb_tops: list[str]) -> bool:
    """A transistor from the switch node to another supply, or a SEPIC's coupling capacitor, fits a boost
    with the shunt (*rail* to *far*) on its input as well as a buck. True when nothing tells them apart:
    no feedback divider or output sense pin on the shunt, and the transistor's supply does not feed the
    part's input pin."""
    if rail in fb_tops or far in fb_tops or any(
            p.get("component") == ref and _OUTPUT_SENSE_PIN.fullmatch((p.get("pin_name") or "").upper())
            for p in ctx.nets.get(rail, {}).get("pins", [])):
        return False
    supplies, sepic = set(), False
    for p in ctx.nets.get(sw_net, {}).get("pins", []):
        kind = (ctx.comp_lookup.get(p["component"]) or {}).get("type")
        nets = set(_part_nets(ctx, p["component"]))
        others = {n for n in nets if n != sw_net and not ctx.is_ground(n)}
        # a single transistor to ground is the low-side switch, its third net the gate
        if kind in ("transistor", "other") and (len(nets) > 3 or not any(ctx.is_ground(n) for n in nets)):
            supplies |= others
        elif kind == "capacitor":
            sepic = sepic or any((q.get("pin_name") or "").upper() in ("A", "ANODE")
                                 for n in others for q in ctx.nets.get(n, {}).get("pins", []))
    return sepic or bool(supplies and vin_net not in supplies and not _filtered_from(ctx, vin_net, supplies))


# Not PSYS, a charger's power monitor output.
_SUPPLY_OUT_PIN = re.compile(r"(?:P?VOUT|VO|OUT|(?:P?V)?SYS)[AS]?_?\d*")


def _inductor_output_net(ctx: AnalysisContext, ref: str, inductor: str, sw_net: str,
                         vin_net: str | None, fb_tops: list[str]) -> tuple[str | None, str | None]:
    """(output net, inductor end). The output net is the inductor's end away from the switch node, or the
    named rail one sense shunt or 0 ohm link past that, unless the shunt is on a boost's input (_shunt_on_input);
    unknown when it may be (_shunt_side_unknown). A
    buck-boost's inductor ends on the part's second switch pin; its output is then the net on a VOUT or
    SYS pin, or unknown. The inductor end is the net ahead of a shunt or link that was crossed, else
    the output net."""
    n1, n2 = ctx.get_two_pin_nets(inductor)
    far = n2 if n1 == sw_net else n1
    if not far or far == sw_net:
        return far, far
    if far in _switch_pin_nets(ctx, ref):
        outs = {net for net in _part_nets(ctx, ref) if not ctx.is_ground(net)
                for p in ctx.nets.get(net, {}).get("pins", [])
                if p.get("component") == ref and _SUPPLY_OUT_PIN.fullmatch((p.get("pin_name") or "").upper())}
        out = outs.pop() if len(outs) == 1 else None
        return out, out
    if far == vin_net or ctx.is_power_net(far) or ctx.is_ground(far):
        return far, far
    rails = [n for n in _series_shunt_nets(ctx, far) if ctx.is_power_net(n)]
    if len(rails) == 1 and not _shunt_on_input(ctx, sw_net, vin_net, rails[0], fb_tops):
        if _shunt_side_unknown(ctx, ref, sw_net, vin_net, rails[0], far, fb_tops):
            return None, None
        return rails[0], far
    return far, far


def _rectified_divider_top(ctx: AnalysisContext, sw_net: str, far: str | None, fb_tops: list[str]) -> str | None:
    """A boost's output: the top net of a feedback divider (*fb_tops*) that a rectifier joins to the switch
    node. The inductor's *far* end is then on the input side (the supply, or the node behind its filter or
    shunt). None when there is no such net, or when *far*, or a net one shunt past it, tops a feedback
    divider (a buck)."""
    if not far or not (_series_shunt_nets(ctx, far) | {far}).isdisjoint(fb_tops):
        return None
    return next((top for top in fb_tops if top != sw_net and not ctx.is_ground(top)
                 and _rectifier_joins(ctx, sw_net, top)), None)


# Common feedback reference voltages, tried in order when the part is not known.
_HEURISTIC_VREFS = (0.6, 0.8, 1.0, 1.22, 1.25)


def _heuristic_vref(ratio: float, rail: str | None) -> tuple[float | None, str]:
    """Vref and provenance source for an unknown part's divider *ratio*.

    The reference whose output lands closest to the voltage in the output rail's
    own name, within 10 %, else the first that gives a 0.5-60 V output.
    """
    rail_v = _parse_voltage_from_net_name(rail) if rail else None
    if rail_v:
        fits = [v for v in _HEURISTIC_VREFS
                if 0.5 < v / ratio < 60 and abs(v / ratio - abs(rail_v)) <= 0.1 * abs(rail_v)]
        if fits:
            return min(fits, key=lambda v: abs(v / ratio - abs(rail_v))), "divider_plus_rail_name"
    for v in _HEURISTIC_VREFS:
        if 0.5 < v / ratio < 60:
            return v, "divider_plus_heuristic"
    return None, ""


def _top_has_dc_path(ctx: AnalysisContext, vd: dict) -> bool:
    """False when the divider's top net reaches its own top resistor and capacitors only
    (a resistor-capacitor compensation leg); a power net or a net that leaves the sheet
    counts as a path."""
    own = set(vd["r_top"].get("parallel_refs") or [vd["r_top"]["ref"]])
    others = [p["component"] for p in ctx.nets.get(vd["top_net"], {}).get("pins", [])
              if p["component"] not in own]
    if not others or ctx.is_power_net(vd["top_net"]):
        return True
    return any((ctx.comp_lookup.get(r) or {}).get("type") != "capacitor" for r in others)


def _switch_nodes(ctx: AnalysisContext, ref: str, sw_net: str | None) -> set[str]:
    """The nets on which *ref*'s converter switches: those of its switch pins, or only *sw_net*, the net
    that holds the inductor, when the switch pin is drawn on the output side of the rectifier. With no
    inductor found, the switch pins that are not on a named rail."""
    pins = set(_switch_pin_nets(ctx, ref))
    if sw_net:
        return pins if sw_net in pins else {sw_net}
    return {n for n in pins if not ctx.is_power_net(n, by_pins=False)}


def _feedback_arm(arm: dict) -> dict:
    """A divider arm as a regulator's ``feedback_divider`` records it."""
    out = {"ref": arm["ref"], "ohms": arm["ohms"], "value": arm["value"]}
    if "parallel_refs" in arm:
        out["parallel_refs"] = arm["parallel_refs"]
    return out


def _is_potentiometer(ctx: AnalysisContext, ref: str) -> bool:
    """A potentiometer or trimmer: RV designator or a pot/trim symbol."""
    lib_id = (ctx.comp_lookup.get(ref) or {}).get("lib_id", "").lower()
    return ref.upper().startswith("RV") or "pot" in lib_id or "trim" in lib_id


def _part_nets(ctx: AnalysisContext, ref: str) -> list[str]:
    """The distinct nets on ``ref``'s pins, sorted."""
    return sorted({n for n, _ in ctx.ref_pins.get(ref, {}).values() if n})


def _is_three_net_pot(ctx: AnalysisContext, ref: str) -> bool:
    """A potentiometer on three distinct nets: not a two-terminal resistor.  One wired as a
    rheostat (two of its pins on one net) is a resistor between its two nets."""
    return _is_potentiometer(ctx, ref) and len(_part_nets(ctx, ref)) > 2


def _datasheet_vref(ctx: AnalysisContext, ic: dict) -> float | None:
    """Feedback reference voltage (V, typ) from a trusted datasheet extraction, or None.

    Trusted as in ``datasheet_features``: score at least 60 and the PDF unchanged;
    the value itself needs medium extractor confidence.
    """
    mpn = ic.get("mpn") or ic.get("value") or ""
    facts = get_facts(mpn, cache_dir=getattr(ctx, "cache_dir", None),
                      diagnostics=getattr(ctx, "diagnostics", None)) if mpn else None
    reg = getattr(facts, "regulator", None)
    if reg is None or not facts_trusted(facts):
        return None
    sv = best(reg.reference_voltage, min_confidence="medium") if has_data(reg.reference_voltage) else None
    if sv is None or sv.typ is None or sv.unit != "V":
        return None
    return sv.typ


def _build_regulator_record(ctx: AnalysisContext, cand: _RegulatorCandidate,
                            voltage_dividers: list[dict]) -> dict:
    """Topology, rails, Vout estimate, switching frequency and the PR-DET envelope for one candidate."""
    ref = cand.ref
    ic = cand.ic
    ic_pins = cand.ic_pins
    fb_pin = cand.fb_pin
    sw_pin = cand.sw_pin
    vin_pin = cand.vin_pin
    vout_pin = cand.vout_pin
    boot_pin = cand.boot_pin
    desc_lower = cand.desc_lower
    lib_val_lower = cand.lib_val_lower
    has_reg_keyword = cand.has_reg_keyword

    reg_info = {
        "ref": ref,
        "value": ic["value"],
        "lib_id": ic.get("lib_id", ""),
    }
    # Boost/inverting stages run the inductor from the input to SW; its far side is not the output.
    far_side_is_input = False
    boost_top = None
    inductor_ref = None
    fb_tops = [vd["top_net"] for vd in voltage_dividers if any(vd["mid_net"] == c[1] for c in cand.fb_candidates)]

    # Determine topology
    if sw_pin:
        # Check if SW pin connects to an inductor
        sw_net, inductor_ref = _switch_node_inductor(ctx, ref, sw_pin[1])
        if inductor_ref:
            reg_info["topology"] = "switching"
            # an unfitted inductor still shows where the output is drawn; it is no part of a fitted converter
            if is_fitted(ctx.comp_lookup.get(inductor_ref) or {}) or not is_fitted(ic):
                reg_info["inductor"] = inductor_ref
            reg_info["sw_net"] = sw_net
            if cand.bootstrap_pin:
                reg_info["has_bootstrap"] = True
            # Trace through inductor to find output rail
            out_rail, inductor_end = _inductor_output_net(ctx, ref, inductor_ref, sw_net,
                                                          vin_pin[1] if vin_pin else None, fb_tops)
            if not vout_pin:
                if inductor_end != out_rail:
                    reg_info["_inductor_end"] = inductor_end  # read by _attach_regulator_capacitors, which removes it
                boost_top = _rectified_divider_top(ctx, sw_net, out_rail, fb_tops)
                if boost_top or (out_rail and vin_pin and out_rail == vin_pin[1]):
                    far_side_is_input = True
                elif out_rail and out_rail != sw_net:
                    reg_info["output_rail"] = out_rail
        else:
            reg_info["topology"] = "switching"  # SW pin but no inductor found
    elif vout_pin and not sw_pin:
        # Check if description/lib_id suggests a switching regulator whose
        # SW pin wasn't found (e.g., pin in different unit or unusual name)
        _switching_kw = ("buck", "boost", "switching", "step-down", "step-up",
                         "step down", "step up", "dc-dc", "dc_dc", "smps",
                         "converter", "synchronous")
        if any(k in desc_lower for k in _switching_kw) or \
           any(k in lib_val_lower for k in _switching_kw):
            reg_info["topology"] = "switching"
        elif _match_known_switching(ic.get("value", ""), ic.get("lib_id", "")):
            reg_info["topology"] = "switching"
        elif is_78_switching_module(ic.get("value", ""), ic.get("lib_id", "")):
            reg_info["topology"] = "switching"
        else:
            reg_info["topology"] = "LDO"
        # Charge pumps — voltage converters, not LDOs
        _charge_pump_kw = ("charge_pump", "charge pump", "voltage inverter",
                           "voltage converter", "switched capacitor")
        if any(k in desc_lower for k in _charge_pump_kw) or \
           any(k in lib_val_lower for k in ("lm2664", "max660", "icl7660",
                                              "tc7660", "ltc1044", "ltc3261",
                                              "ltc1144")):
            reg_info["topology"] = "charge_pump"
    elif fb_pin and not sw_pin:
        reg_info["topology"] = "switching" if (
            _match_known_switching(ic.get("value", ""), ic.get("lib_id", ""))
            or is_78_switching_module(ic.get("value", ""), ic.get("lib_id", ""))) else "unknown"

    # Check if this is a complex IC with an internal regulator rather than
    # a dedicated regulator.  If < 20% of pins are regulator-related, flag it.
    # Pins not connected inside the part do not count, except on a part that its library, name or
    # description marks as protection: an e-fuse regulates nothing.
    is_protector = classify_ic_function(ic.get("lib_id", ""), ic.get("value", ""),
                                        ic.get("description", "")) == "protection"
    total_pins = sum(1 for p in ic.get("pins", []) if is_protector or not _is_nc_pin(p))
    reg_pin_count = sum(1 for pn in ic_pins if pn in (
        "VIN", "VOUT", "VO", "OUT", "FB", "VFB", "ADJ", "SW", "PH", "LX",
        "EN", "ENABLE", "BST", "BOOT", "PGOOD", "PG", "SS", "COMP",
        "INPUT", "OUTPUT",
    ))
    if cand.pass_controller:
        reg_info["topology"] = "LDO"
    elif total_pins > 10 and reg_pin_count < total_pins * 0.2:
        reg_info["topology"] = "ic_with_internal_regulator"

    # Detect inverting topology from part name/description or output net name. A library name
    # counts only when it says "inverting" (Inverting_switching_regulator); a logic-inverter
    # library or a motor-inverter project's library does not.
    inverting_kw = ("invert", "inv_", "_inv", "negative output", "neg_out")
    part_lower = (ic.get("value", "") + " " + symbol_name(ic.get("lib_id", ""))).lower()
    is_inverting = any(k in part_lower for k in inverting_kw) or \
                   any(k in desc_lower for k in inverting_kw) or \
                   "inverting" in ic.get("lib_id", "").rpartition(":")[0].lower()

    # Extract input/output rails
    if vin_pin:
        reg_info["input_rail"] = vin_pin[1]
    if vout_pin:
        reg_info["output_rail"] = vout_pin[1]
        # Also check if the output rail's own name suggests a negative voltage (-5V, NEG12, V-,
        # the 4V5_N half of a 4V5_P / 4V5_N split supply); a sheet path is not part of it
        # (a UUID path holds "-<digit>")
        out_net_u = net_leaf(vout_pin[1]).upper()
        out_v = _parse_voltage_from_net_name(out_net_u)
        if (out_v is not None and out_v < 0) or _NEG_SUPPLY_DASH.search(out_net_u) \
                or "NEG" in out_net_u or out_net_u.startswith("-") \
                or out_net_u.endswith("-") or vout_pin[1] in negative_split_rails(ctx.nets):
            is_inverting = True
    if is_inverting:
        reg_info["inverting"] = True

    # Sanity check — power rails should never be GND
    if reg_info.get("input_rail") and ctx.is_ground(reg_info["input_rail"]):
        reg_info["input_rail"] = None
    if reg_info.get("output_rail") and ctx.is_ground(reg_info["output_rail"]):
        reg_info["output_rail"] = None

    # Trace output rail through inductor (retry after sanitization)
    if reg_info.get("topology") == "switching" and not reg_info.get("output_rail") and inductor_ref:
        out_rail, _ = _inductor_output_net(ctx, ref, inductor_ref, reg_info["sw_net"],
                                           vin_pin[1] if vin_pin else None, fb_tops)
        boost_top = _rectified_divider_top(ctx, reg_info["sw_net"], out_rail, fb_tops)
        if boost_top or (out_rail and vin_pin and out_rail == vin_pin[1]):
            far_side_is_input = True
        elif out_rail and not ctx.is_ground(out_rail):
            reg_info["output_rail"] = out_rail

    # Trace input rail through ferrite bead
    if not reg_info.get("input_rail") and vin_pin:
        vin_net = vin_pin[1]
        if vin_net and vin_net in ctx.nets:
            for p in ctx.nets[vin_net]["pins"]:
                fb_comp = ctx.comp_lookup.get(p["component"])
                if (fb_comp and fb_comp["type"] in ("ferrite_bead", "inductor")
                        and p["component"] != reg_info.get("inductor")):
                    fb_n1, fb_n2 = ctx.get_two_pin_nets(p["component"])
                    other = fb_n2 if fb_n1 == vin_net else fb_n1
                    if other and ctx.is_power_net(other) and not ctx.is_ground(other):
                        reg_info["input_rail"] = other
                        break

    # Check for fixed-output regulator (voltage encoded in part number)
    fixed_vout, fixed_source = _lookup_regulator_vref(
        ic.get("value", ""), ic.get("lib_id", ""), ic.get("mpn") or "")
    # A negative regulator's part number writes its voltage without the sign (LM2990SX-5.0,
    # LT3015EQ-2.5): fed from a negative rail, such a part makes a negative one. A data-sheet code
    # names a positive part (L78L33, LM7805), wired there outside its data sheet: no estimate.
    in_rail = reg_info.get("input_rail")
    # Negative regulators name their pins like positive ones: the part gives the sign, unless the
    # output's own name says "+".
    out_name = net_leaf(vout_pin[1] if vout_pin else reg_info.get("output_rail") or "")
    negative_part = (not out_name.startswith("+")
                     and is_negative_output_part(ic.get("value", ""), ic.get("lib_id", ""), ic.get("mpn") or ""))
    if negative_part and fixed_source == "fixed_suffix" and fixed_vout is not None:
        fixed_vout = -abs(fixed_vout)
    elif (fixed_source == "fixed_suffix" and fixed_vout is not None and fixed_vout > 0 and in_rail
            and ((_parse_voltage_from_net_name(in_rail) or 0) < 0
                 or in_rail in negative_split_rails(ctx.nets))):
        fixed_vout = None if fixed_vout_is_table_code(
            ic.get("value", ""), ic.get("lib_id", ""), ic.get("mpn") or "") else -fixed_vout
    if fixed_source == "fixed_suffix" and fixed_vout is not None:
        reg_info["estimated_vout"] = round(fixed_vout, 3)
        reg_info["vref_source"] = "fixed_suffix"
        reg_info["_estimated_vout_provenance"] = {
            "source": "fixed_suffix",
            "confidence": "deterministic",
        }
        if vout_pin and not ctx.is_ground(vout_pin[1]):
            reg_info["output_rail"] = vout_pin[1]

    # A multi-channel part has several FB pins: estimate the channel whose divider tops out on
    # the output rail; an FB pin tied straight to the output rail senses that channel (its divider,
    # if any, sits on another pin), so no other channel's divider applies; else the first with a
    # divider, else the first by name
    out_rail = reg_info.get("output_rail") or boost_top
    # The dividers on the FB pins. One hung on the switch node does not measure the output, and one whose
    # top net reaches only capacitors is a compensation leg: real dividers first, then these in this order
    not_output = _switch_nodes(ctx, ref, reg_info.get("sw_net")) - {out_rail}
    fb_nets = {net for _, net in cand.fb_candidates}

    def rank(vd):
        return not _top_has_dc_path(ctx, vd), vd["top_net"] in not_output

    fb_dividers = sorted((vd for vd in voltage_dividers if vd["ratio"] > 0 and vd["mid_net"] in fb_nets), key=rank)
    fb_divided = sorted((c for c in cand.fb_candidates if any(vd["mid_net"] == c[1] for vd in fb_dividers)),
                        key=lambda c: min(rank(vd) for vd in fb_dividers if vd["mid_net"] == c[1]))
    fb_pin = next((c for c in fb_divided
                   if any(vd["mid_net"] == c[1] and vd["top_net"] == out_rail
                          for vd in voltage_dividers)),
                  None) or next((c for c in cand.fb_candidates if out_rail and c[1] == out_rail),
                                fb_divided[0] if fb_divided else fb_pin)

    # Check feedback divider for output voltage estimation
    if fb_pin:
        fb_net = fb_pin[1]
        reg_info["fb_net"] = fb_net
        # Vref from a trusted datasheet extraction, then the part-number table, then a heuristic sweep
        known_vref, vref_source = _lookup_regulator_vref(
            ic.get("value", ""), ic.get("lib_id", ""), ic.get("mpn") or "")
        # A part number that writes out its output voltage sets Vout: a divider on its FB pin is
        # listed, not used. A bare two-digit suffix does not outrank the divider (AP64501SP-13:
        # -13 is the reel).
        fixed_part = vref_source == "fixed_suffix" and fixed_vout_is_explicit(
            ic.get("value", ""), ic.get("lib_id", ""), ic.get("mpn") or "")
        if vref_source == "fixed_suffix":
            known_vref = None
        else:
            ds_vref = _datasheet_vref(ctx, ic)
            if ds_vref is not None:
                known_vref, vref_source = ds_vref, "datasheet"
        # A three-terminal adjustable (LM317 family) has no ground pin: its ADJ pin floats on the divider
        three_terminal = "ADJ" in {p.strip() for p in fb_pin[0].split("/")} and not any(
            net and ctx.is_ground(net) for pname, (net, _) in ic_pins.items() if pname != fb_pin[0])
        # Find the feedback divider: the one topped by the output rail first, no compensation leg
        fb_vds = sorted((vd for vd in fb_dividers
                         if vd["mid_net"] == fb_net and _top_has_dc_path(ctx, vd)),
                        key=lambda vd: vd["top_net"] != reg_info.get("output_rail"))
        for vd in fb_vds:
            ratio = vd["ratio"]
            if fixed_part or vd["top_net"] in not_output:
                if not fixed_part:
                    # no estimate from a divider on the switch node, nor from a bare suffix it would outrank
                    for key in ("estimated_vout", "vref_source", "_estimated_vout_provenance"):
                        reg_info.pop(key, None)
                reg_info["feedback_divider"] = {
                    "r_top": _feedback_arm(vd["r_top"]),
                    "r_bottom": _feedback_arm(vd["r_bottom"]),
                    "ratio": ratio,
                }
                break
            vref_ratio = ratio
            if three_terminal:
                # A trimmer's end stop is not the operating point
                if any(_is_potentiometer(ctx, ref) for arm in ("r_top", "r_bottom")
                       for ref in vd[arm].get("parallel_refs") or [vd[arm]["ref"]]):
                    break
                # LM317 datasheet: Vref sits across the OUT-ADJ (top) resistor, Vout = Vref x (1 + Rbot/Rtop)
                vref_ratio = 1 - ratio
                if vref_ratio <= 0:
                    break
            if known_vref is not None:
                vref, prov_source = known_vref, "divider_plus_" + vref_source
            elif three_terminal:
                # LM317/LM338/LM350/LT1085/LM1086/AZ1117-ADJ datasheets: 1.25 V across OUT-ADJ
                vref, prov_source = 1.25, "divider_plus_heuristic"
                vref_source = "heuristic"
            else:
                vref, prov_source = _heuristic_vref(
                    vref_ratio, reg_info.get("output_rail") or vd.get("top_net"))
                vref_source = "heuristic"
            if vref is not None and 0.5 < vref / vref_ratio < 60:
                reg_info["estimated_vout"] = round(vref / vref_ratio, 3)
                reg_info["_estimated_vout_provenance"] = {
                    "source": prov_source,
                    "confidence": "deterministic" if vref_source == "datasheet" else "heuristic",
                }
                reg_info["assumed_vref"] = vref
                reg_info["vref_source"] = vref_source
                reg_info["feedback_divider"] = {
                    "r_top": _feedback_arm(vd["r_top"]),
                    "r_bottom": _feedback_arm(vd["r_bottom"]),
                    "ratio": ratio,
                }
                if three_terminal:
                    reg_info["feedback_divider"]["reference"] = "out_adj"
            break

    # The boost output is the regulated rail at the top of the feedback divider
    if far_side_is_input and not reg_info.get("output_rail"):
        for vd in fb_dividers:
            if (fb_pin and vd["mid_net"] == fb_pin[1] and not ctx.is_ground(vd["top_net"])
                    and vd["top_net"] not in not_output
                    # a compensation leg ends on the COMP pin; an output has a capacitor to ground
                    and (_top_has_dc_path(ctx, vd) or _capacitor_to_ground(ctx, vd["top_net"]))):
                reg_info["output_rail"] = vd["top_net"]
                if is_negative_rail_name(vd["top_net"], ctx.nets):
                    reg_info["inverting"] = True
                break
        else:
            # read by _cross_reference_feedback_dividers, which removes it
            reg_info["_far_side_is_input"] = True

    # the output rail is final here: a converter's can come from its inductor or divider
    if negative_part and not net_leaf(reg_info.get("output_rail") or "").startswith("+"):
        reg_info["inverting"] = True

    # Fixed-output LDOs are never inverting
    if reg_info.get("inverting") and reg_info.get("topology") == "LDO" and not fb_pin:
        del reg_info["inverting"]

    # Negate Vout for inverting regulators
    if reg_info.get("inverting") and "estimated_vout" in reg_info:
        reg_info["estimated_vout"] = -abs(reg_info["estimated_vout"])

    # Estimate switching frequency for switching regulators
    if reg_info.get("topology") == "switching":
        sw_f = lookup_switching_freq(ic.get("value", ""))
        freq_source = "lookup_table" if sw_f else None
        if sw_f is None:
            # Try lib_id part name (after colon)
            lib_part = ic.get("lib_id", "").split(":")[-1] if ":" in ic.get("lib_id", "") else ""
            if lib_part:
                sw_f = lookup_switching_freq(lib_part)
                if sw_f:
                    freq_source = "lookup_table"
        if sw_f is None:
            sw_f = default_switching_freq("buck")  # conservative default for switching
            freq_source = "topology_default"
        if sw_f is not None:
            reg_info["switching_frequency_hz"] = sw_f
            reg_info["freq_source"] = freq_source

    # Only add if we found meaningful regulator features
    is_regulator = False
    if fb_pin or sw_pin or boot_pin:
        is_regulator = True
    elif vin_pin or vout_pin:
        in_net = vin_pin[1] if vin_pin else ""
        out_net = vout_pin[1] if vout_pin else ""
        if ctx.is_power_net(in_net) or ctx.is_power_net(out_net):
            is_regulator = True
        if has_reg_keyword:
            is_regulator = True

    if is_regulator and any(k in reg_info for k in ("topology", "input_rail", "output_rail", "estimated_vout")):
        _reg_topo = reg_info.get("topology", "unknown")
        reg_info["detector"] = "detect_power_regulators"
        reg_info["rule_id"] = "PR-DET"
        reg_info["category"] = "power_management"
        reg_info["severity"] = "info"
        reg_info["confidence"] = "deterministic"
        reg_info["evidence_source"] = "topology"
        reg_info["summary"] = f"Regulator {ref} {_reg_topo}"
        reg_info["description"] = f"Power regulator ({_reg_topo}) detected"
        reg_info["components"] = [ref]
        reg_info["nets"] = []
        reg_info["pins"] = []
        reg_info["recommendation"] = ""
        reg_info["report_context"] = {"section": "Power Management", "impact": "", "standard_ref": ""}
        # Determine provenance evidence based on classification path
        if sw_pin and reg_info.get("inductor"):
            _prov_evidence = "reg_sw_pin_inductor"
            _prov_confidence = "deterministic"
        elif reg_info.get("vref_source") == "fixed_suffix":
            _prov_evidence = "reg_fixed_suffix"
            _prov_confidence = "deterministic"
        elif sw_pin:
            _prov_evidence = "reg_sw_pin_only"
            _prov_confidence = "heuristic"
        elif reg_info.get("feedback_divider"):
            _prov_evidence = "reg_divider_vref"
            _prov_confidence = "heuristic"
        elif has_reg_keyword:
            _prov_evidence = "reg_keyword"
            _prov_confidence = "heuristic"
        else:
            _prov_evidence = "reg_keyword"
            _prov_confidence = "heuristic"
        reg_info["provenance"] = make_provenance(_prov_evidence, _prov_confidence, [ref])
        # every candidate passed the screen, so this guard holds and the None fall-through is never reached
        return reg_info


def _cross_reference_feedback_dividers(ctx: AnalysisContext, power_regulators: list[dict],
                                       voltage_dividers: list[dict]) -> None:
    """Give each regulator without a feedback divider the divider whose top net is its FB net and whose
    mid net comes back to the regulator (FB-at-top), and an output rail when it has none, in place."""
    # Cross-reference feedback dividers with regulators.
    # For dividers whose top_net matches a regulator's output_rail, mark as feedback.
    for reg in power_regulators:
        # an LED boost's FB-at-top node is its current sense, not an output rail
        far_side_is_input = reg.pop("_far_side_is_input", False)
        fb_net = reg.get("fb_net")
        if not fb_net or reg.get("feedback_divider"):
            continue
        # Check if FB net connects to divider top_net (FB-at-top topology)
        for vd in voltage_dividers:
            if vd["top_net"] == fb_net:
                # FB on a divider's top net senses that rail directly: it is the output rail
                if not reg.get("output_rail") and not far_side_is_input:
                    reg["output_rail"] = fb_net
                # a divider hanging from the sensed rail (a DDR reference, an ADC tap) is not the
                # feedback: its mid net must come back to another pin of the same regulator
                if not any(p["component"] == reg.get("ref")
                           for p in ctx.nets.get(vd["mid_net"], {}).get("pins", [])):
                    continue
                ratio = vd["ratio"]
                # In FB-at-top, Vout = Vfb (the top of the divider IS the output)
                reg["feedback_divider"] = {
                    "r_top": _feedback_arm(vd["r_top"]),
                    "r_bottom": _feedback_arm(vd["r_bottom"]),
                    "ratio": ratio,
                    "topology": "fb_at_top",
                }
                break


def _attach_regulator_capacitors(ctx: AnalysisContext, power_regulators: list[dict]) -> None:
    """Attach each regulator's output, input and FB-net compensation capacitors to its record, in place."""
    # Detect output capacitors on each regulator's output rail
    for reg in power_regulators:
        output_rail = reg.get("output_rail")
        # the capacitors ahead of a sense shunt or 0 ohm link behind the inductor stand in when the rail has none
        inductor_end = reg.pop("_inductor_end", None)
        cap_net = inductor_end if inductor_end and not _has_cap_to_ground(ctx, output_rail, reg.get("ref", "")) \
            else output_rail
        reg_ref = reg.get("ref", "")
        if output_rail and output_rail in ctx.nets:
            output_caps = []
            seen_refs = set()
            for p in ctx.nets[cap_net]["pins"]:
                cref = p["component"]
                if cref == reg_ref or cref in seen_refs:
                    continue
                comp = ctx.comp_lookup.get(cref)
                if not comp or comp["type"] != "capacitor" or not is_fitted(comp):
                    continue
                # the cap's other pin must be ground -- a
                # feedforward cap wired rail->FB (or similar) isn't a
                # decoupler and shouldn't be modeled as one.
                other = [n for n in ctx.get_two_pin_nets(cref) if n != cap_net]
                if not other or not ctx.is_ground(other[0]):
                    continue
                c_val = ctx.parsed_values.get(cref)
                if not c_val or c_val <= 0:
                    continue
                seen_refs.add(cref)
                cap_entry = {
                    "ref": cref,
                    "value": comp["value"],
                    "farads": c_val,
                }
                # Carry package from footprint for downstream rules (TH-001, PDN)
                fp = comp.get("footprint", "")
                if fp:
                    import re as _re
                    _pkg_m = _re.search(r'(\d{4})', fp)
                    if _pkg_m and _pkg_m.group(1) in (
                            '0201', '0402', '0603', '0805',
                            '1206', '1210', '1812', '2220'):
                        cap_entry["package"] = _pkg_m.group(1)
                output_caps.append(cap_entry)
            if output_caps:
                # Sort by value descending (bulk caps first)
                output_caps.sort(key=lambda c: -c["farads"])
                reg["output_capacitors"] = output_caps

        # Detect input capacitors on the input rail
        input_rail = reg.get("input_rail")
        if input_rail and input_rail in ctx.nets:
            input_caps = []
            seen_refs_in = set()
            for p in ctx.nets[input_rail]["pins"]:
                cref = p["component"]
                if cref == reg_ref or cref in seen_refs_in:
                    continue
                comp = ctx.comp_lookup.get(cref)
                if not comp or comp["type"] != "capacitor" or not is_fitted(comp):
                    continue
                # same shunt-only guard as the output-cap collector.
                other = [n for n in ctx.get_two_pin_nets(cref) if n != input_rail]
                if not other or not ctx.is_ground(other[0]):
                    continue
                c_val = ctx.parsed_values.get(cref)
                if not c_val or c_val <= 0:
                    continue
                seen_refs_in.add(cref)
                cap_entry = {
                    "ref": cref,
                    "value": comp["value"],
                    "farads": c_val,
                }
                # Carry package from footprint for downstream rules (TH-001, PDN)
                fp = comp.get("footprint", "")
                if fp:
                    import re as _re
                    _pkg_m = _re.search(r'(\d{4})', fp)
                    if _pkg_m and _pkg_m.group(1) in (
                            '0201', '0402', '0603', '0805',
                            '1206', '1210', '1812', '2220'):
                        cap_entry["package"] = _pkg_m.group(1)
                input_caps.append(cap_entry)
            if input_caps:
                input_caps.sort(key=lambda c: -c["farads"])
                reg["input_capacitors"] = input_caps

        # Detect compensation caps on the FB net
        fb_net = reg.get("fb_net")
        if fb_net and fb_net in ctx.nets:
            comp_caps = []
            for p in ctx.nets[fb_net]["pins"]:
                cref = p["component"]
                if cref == reg_ref:
                    continue
                comp = ctx.comp_lookup.get(cref)
                if not comp or comp["type"] != "capacitor":
                    continue
                c_val = ctx.parsed_values.get(cref)
                if not c_val or c_val <= 0:
                    continue
                # Check what else this cap connects to (output rail = feed-forward, GND = compensation)
                n1, n2 = ctx.get_two_pin_nets(cref)
                other_net = n2 if n1 == fb_net else n1
                comp_caps.append({
                    "ref": cref,
                    "value": comp["value"],
                    "farads": c_val,
                    "other_net": other_net,
                    "role": "feed_forward" if other_net in (output_rail, inductor_end or output_rail) else
                            "compensation" if ctx.is_ground(other_net) else "unknown",
                })
            if comp_caps:
                reg["compensation_capacitors"] = comp_caps


def _estimate_regulator_dissipation(ctx: AnalysisContext, power_regulators: list[dict]) -> None:
    """Add a power_dissipation estimate to each regulator, in place: an LDO whose input rail
    exceeds its Vout in magnitude (both of one sign), and a switching regulator."""
    # Estimate power dissipation for LDO regulators
    for reg in power_regulators:
        topology = reg.get("topology", "")
        vin_rail = reg.get("input_rail")
        vout = reg.get("estimated_vout")
        v_cfg = ctx.config_rail_voltage(reg.get("output_rail"))
        if v_cfg is not None:
            vout = v_cfg
        if topology == "LDO" and vin_rail and vout and not _drives_external_pass(ctx, reg["ref"]):
            vin = ctx.rail_voltage_or(vin_rail, _infer_rail_voltage)
            # A negative LDO (-12 V in, -5 V out) drops |Vin| - |Vout|; both rails share a sign.
            if vin and vin * vout > 0 and abs(vin) > abs(vout):
                dropout = abs(vin) - abs(vout)
                # Estimate load current from output cap total (heuristic:
                # ~100mA per 10µF of output capacitance is a rough proxy)
                output_caps = reg.get("output_capacitors", [])
                total_cout = sum(c.get("farads", 0) for c in output_caps)
                # Conservative estimate: assume typical load from cap sizing
                estimated_iout_a = min(total_cout * 1e4, 1.0) if total_cout > 0 else 0.1
                reg["power_dissipation"] = {
                    "vin_estimated_V": vin,
                    "vout_V": vout,
                    "dropout_V": round(dropout, 3),
                    "estimated_iout_A": round(estimated_iout_a, 3),
                    "estimated_pdiss_W": round(dropout * estimated_iout_a, 3),
                    "_iout_provenance": {
                        "source": "output_cap_proxy",
                        "confidence": "heuristic",
                        "basis": f"total_cout_{total_cout*1e6:.0f}uF",
                    },
                }
        elif topology == "switching" and vout:
            vin = ctx.rail_voltage_or(vin_rail, _infer_rail_voltage)
            if vin and vin > 0:
                # Estimate load current from output cap total (same heuristic as LDO,
                # but cap at 2.0A for switching regulators)
                output_caps = reg.get("output_capacitors", [])
                total_cout = sum(c.get("farads", 0) for c in output_caps)
                # A boost's reservoir capacitors are sized for the load's pulses, not its average: where
                # they take the proxy to its cap, it carries no information.
                if (round(total_cout * 1e4, 3) >= 2.0 and reg.get("sw_net") and reg.get("output_rail")
                        and _rectifier_joins(ctx, reg["sw_net"], reg["output_rail"])):
                    total_cout = 0
                estimated_iout_a = min(total_cout * 1e4, 2.0) if total_cout > 0 else 0.2

                # Determine sub-topology from part name/lib_id keywords
                lib_val_lower = (reg.get("lib_id", "") + " " + reg.get("value", "")).lower()
                if "buck-boost" in lib_val_lower or "buck_boost" in lib_val_lower \
                        or "sepic" in lib_val_lower or "inverting" in lib_val_lower:
                    sw_type = "buck-boost"
                    efficiency = 0.78
                elif "boost" in lib_val_lower or "step-up" in lib_val_lower \
                        or "step_up" in lib_val_lower or "step up" in lib_val_lower:
                    sw_type = "boost"
                    efficiency = 0.80
                elif "buck" in lib_val_lower or "step-down" in lib_val_lower \
                        or "step_down" in lib_val_lower or "step down" in lib_val_lower:
                    sw_type = "buck"
                    efficiency = 0.85
                else:
                    # Fall back to vin/vout relationship
                    if vout < 0:
                        sw_type = "buck-boost"  # inverting
                        efficiency = 0.78
                    elif vin > vout:
                        sw_type = "buck"
                        efficiency = 0.85
                    elif vin < vout:
                        sw_type = "boost"
                        efficiency = 0.80
                    else:
                        sw_type = "buck-boost"
                        efficiency = 0.78

                pout = abs(vout) * estimated_iout_a
                pin = pout / efficiency
                pdiss = pin - pout

                reg["power_dissipation"] = {
                    "vin_estimated_V": round(vin, 3),
                    "vout_V": round(vout, 3),
                    "efficiency_assumed": efficiency,
                    "estimated_iout_A": round(estimated_iout_a, 3),
                    "estimated_pdiss_W": round(pdiss, 3),
                    "topology": "switching",
                    "sub_topology": sw_type,
                    "_iout_provenance": {
                        "source": "output_cap_proxy",
                        "confidence": "heuristic",
                        "basis": f"total_cout_{total_cout*1e6:.0f}uF",
                    },
                    "_pdiss_provenance": {
                        "source": "topology_default_efficiency",
                        "confidence": "heuristic",
                        "basis": f"efficiency_{efficiency:.0%}_assumed",
                    },
                }


def detect_integrated_ldos(ctx: AnalysisContext, power_regulators: list[dict]) -> list[dict]:
    """Detect ICs with integrated LDOs that output to power nets."""
    _ldo_pin_names = frozenset({
        "VREGOUT", "VREG", "LDO_OUT", "REGOUT", "REG_OUT",
        "VOUT_LDO", "VLDO", "V1P8OUT", "V3P3OUT", "VCOREOUT",
        "VDDOUT", "VREG18", "VREG33", "VREG_OUT",
    })
    existing_refs = {r["ref"] for r in power_regulators}
    integrated = []

    # Non-regulator ICs with VREG decoupling pins
    _non_reg_ic_keywords = ("usb_hub", "hub", "cy7c65", "usb2512", "usb2514",
                            "tusb8", "usb3503", "fe1.1", "gl850",
                            "fpga", "cpld", "mcu", "microcontroller",
                            "stm32", "esp32", "nrf5", "atmega", "pic",
                            "ethernet", "phy", "codec", "audio")
    for ic in [c for c in ctx.components if c["type"] == "ic"]:
        ref = ic["reference"]
        if ref in existing_refs:
            continue
        lib_val_lower = (ic.get("lib_id", "") + " " + ic.get("value", "")).lower()
        if any(k in lib_val_lower for k in _non_reg_ic_keywords):
            continue
        for pnum, (net_name, _) in ctx.ref_pins.get(ref, {}).items():
            if not net_name:
                continue
            # Get pin name
            pin_name = ""
            if net_name in ctx.nets:
                for p in ctx.nets[net_name]["pins"]:
                    if p["component"] == ref and p["pin_number"] == pnum:
                        pin_name = p.get("pin_name", "").upper()
                        break
            # Check pin name against LDO output patterns
            pn_clean = pin_name.replace(" ", "").replace("/", "_")
            if pn_clean in _ldo_pin_names or pin_name in _ldo_pin_names:
                if ctx.is_power_net(net_name) and not ctx.is_ground(net_name):
                    integrated.append({
                        "ref": ref,
                        "value": ic.get("value", ""),
                        "lib_id": ic.get("lib_id", ""),
                        "topology": "integrated_ldo",
                        "output_rail": net_name,
                        "output_pin": pin_name,
                        "detector": "detect_integrated_ldos",
                        "rule_id": "IL-DET",
                        "category": "power_management",
                        "severity": "info",
                        "confidence": "deterministic",
                        "evidence_source": "topology",
                        "summary": f"Integrated LDO {ref}",
                        "description": f"IC with integrated LDO output ({pin_name} → {net_name})",
                        "components": [ref],
                        "nets": [],
                        "pins": [],
                        "recommendation": "",
                        "report_context": {"section": "Power Management", "impact": "", "standard_ref": ""},
                        "provenance": make_provenance("ildo_vreg_pin", "heuristic", [ref]),
                    })
                    existing_refs.add(ref)
                    break

    return integrated


def _clamp_array_nets(ctx: AnalysisContext, comp: dict, *, keep_rails: bool):
    """(protected nets, protected_net, clamp_net) of a multi-pin TVS/ESD array.

    The clamp net is the ground the array returns to, else protective earth or chassis (an
    array drawn returning only to Earth); an earth pin is a return, never a protected line. A
    pin whose net reaches nothing else (no other part, no label) protects nothing, unless
    nothing else is left to list. A TVS diode array's cathode on a supply rail clamps that rail
    (*keep_rails*), but only once a return is found: without one, a rail pin may be the array's
    own return. An ESD IC's supply pin is its reference, not a protected line, unless the rail
    is all it reaches besides its return (a single-line TVS on a supply).
    """
    ref = comp["reference"]
    lines, rails, grounds, earths, open_lines = set(), set(), set(), set(), set()
    for pin in comp.get("pins", []):
        net_name, _ = ctx.pin_net.get((ref, pin["number"]), (None, None))
        if not net_name:
            continue
        if ctx.is_ground(net_name):
            grounds.add(net_name)
            continue
        if is_earth_name(net_name):
            earths.add(net_name)
            continue
        info = ctx.nets.get(net_name, {})
        if not info.get("labels") and all(p["component"] == ref for p in info.get("pins", [])):
            if not ctx.is_power_net(net_name):
                open_lines.add(net_name)
            continue
        if ctx.is_power_net(net_name):
            rails.add(net_name)
        else:
            lines.add(net_name)
    returns = grounds or earths
    nets = sorted(lines | rails) if keep_rails and returns else sorted(lines)
    if not nets and not open_lines and rails and returns:
        # Every line pin sits on a supply rail: a single-line clamp on that rail.
        nets = sorted(rails)
    if not nets:
        # A part not wired up yet is still the clamp it was placed as.
        lines = open_lines
        nets = sorted(lines)
    protected_net = min(lines) if lines else (nets[0] if nets else None)
    return nets, protected_net, (min(returns) if returns else None)


def detect_protection_devices(ctx: AnalysisContext) -> list[dict]:
    """Detect protection devices (TVS, ESD, Schottky, fuses, etc.)."""
    protection_devices: list[dict] = []
    protection_types = ("diode", "varistor", "surge_arrester")
    schottky_keywords = ("schottky", "d_schottky")

    def returns(net: str) -> bool:
        return ctx.is_ground(net) or is_earth_name(net)

    for comp in ctx.components:
        if comp["type"] not in protection_types:
            continue
        lib = comp.get("lib_id", "").lower()
        desc = comp.get("description", "").lower()

        is_tvs = comp["type"] == "diode" and is_tvs_diode(comp)
        is_schottky = comp["type"] == "diode" and any(k in lib or k in desc for k in schottky_keywords)
        is_non_diode_protection = comp["type"] in ("varistor", "surge_arrester")

        if comp["type"] == "diode" and not is_tvs and not is_schottky:
            continue

        # Multi-pin protection diodes (PRTR5V0U2X, etc.) — handle like ESD ICs
        comp_pins = comp.get("pins", [])
        if len(comp_pins) > 2 and is_tvs:
            if any(p["ref"] == comp["reference"] for p in protection_devices):
                continue
            sorted_nets, protected_net, clamp_net = _clamp_array_nets(ctx, comp, keep_rails=True)
            # One entry per component, collect all protected nets
            if sorted_nets:
                protection_devices.append({
                    "ref": comp["reference"],
                    "value": comp.get("value", ""),
                    "type": "esd_ic",
                    "protected_net": protected_net,
                    "protected_nets": sorted_nets,
                    "clamp_net": clamp_net,
                    "detector": "detect_protection_devices",
                    "rule_id": "PD-DET",
                    "category": "protection",
                    "severity": "info",
                    "confidence": "deterministic",
                    "evidence_source": "topology",
                    "summary": f"Protection {comp['reference']} esd_ic",
                    "description": "Multi-pin ESD protection array detected",
                    "components": [comp["reference"]],
                    "nets": [],
                    "pins": [],
                    "recommendation": "",
                    "report_context": {"section": "Protection", "impact": "", "standard_ref": ""},
                    "provenance": make_provenance("prot_esd_array", "deterministic", [comp["reference"]]),
                })
            continue

        d_n1, d_n2 = ctx.get_two_pin_nets(comp["reference"])
        if not d_n1 or not d_n2:
            continue

        protected_net = None
        prot_type = comp["type"]

        if is_schottky and not is_tvs:
            if ctx.is_power_net(d_n1) and (returns(d_n2) or ctx.is_power_net(d_n2)):
                protected_net = d_n1
                prot_type = "reverse_polarity"
            elif ctx.is_power_net(d_n2) and (returns(d_n1) or ctx.is_power_net(d_n1)):
                protected_net = d_n2
                prot_type = "reverse_polarity"
        else:
            if ctx.is_ground(d_n1) and not ctx.is_ground(d_n2):
                protected_net = d_n2
            elif ctx.is_ground(d_n2) and not ctx.is_ground(d_n1):
                protected_net = d_n1
            elif is_earth_name(d_n1) != is_earth_name(d_n2):  # a clamp to earth or chassis
                protected_net = d_n2 if is_earth_name(d_n1) else d_n1
            elif ctx.is_power_net(d_n1) and not ctx.is_power_net(d_n2):
                protected_net = d_n2
            elif ctx.is_power_net(d_n2) and not ctx.is_power_net(d_n1):
                protected_net = d_n1

        if protected_net:
            # Deduplicate multi-unit TVS arrays (same ref, different units)
            if any(p["ref"] == comp["reference"] for p in protection_devices):
                continue
            protection_devices.append({
                "ref": comp["reference"],
                "value": comp.get("value", ""),
                "type": prot_type,
                "protected_net": protected_net,
                "clamp_net": d_n1 if protected_net == d_n2 else d_n2,
                "detector": "detect_protection_devices",
                "rule_id": "PD-DET",
                "category": "protection",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Protection {comp['reference']} {prot_type}",
                "description": f"Protection device ({prot_type}) on {protected_net}",
                "components": [comp["reference"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Protection", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("prot_tvs", "deterministic", [comp["reference"]]),
            })

    # Also detect varistors and surge arresters (already typed correctly)
    for comp in ctx.components:
        if comp["type"] in ("varistor", "surge_arrester"):
            # Avoid duplicates
            if any(p["ref"] == comp["reference"] for p in protection_devices):
                continue
            # Try standard 2-pin first, then fall back to scanning
            # all pin_net entries (Eagle imports use P$1/P$2/P$3 pin names)
            d_n1, d_n2 = ctx.get_two_pin_nets(comp["reference"])
            if not d_n1 or not d_n2:
                comp_nets = {net for net, _ in ctx.ref_pins.get(comp["reference"], {}).values() if net}
                comp_nets = [n for n in comp_nets
                             if not ctx.is_ground(n) or len(comp_nets) <= 2]
                if len(comp_nets) >= 2:
                    nets_list = sorted(comp_nets)
                    d_n1, d_n2 = nets_list[0], nets_list[1]
                else:
                    continue
            protected_net = d_n1 if not ctx.is_ground(d_n1) else d_n2
            protection_devices.append({
                "ref": comp["reference"],
                "value": comp.get("value", ""),
                "type": comp["type"],
                "protected_net": protected_net,
                "clamp_net": d_n1 if protected_net == d_n2 else d_n2,
                "detector": "detect_protection_devices",
                "rule_id": "PD-DET",
                "category": "protection",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Protection {comp['reference']} {comp['type']}",
                "description": f"Protection device ({comp['type']}) on {protected_net}",
                "components": [comp["reference"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Protection", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("prot_varistor", "deterministic", [comp["reference"]]),
            })

    # PTC fuses / polyfuses used as overcurrent protection
    for comp in ctx.components:
        if comp["type"] != "fuse":
            continue
        if any(p["ref"] == comp["reference"] for p in protection_devices):
            continue
        d_n1, d_n2 = ctx.get_two_pin_nets(comp["reference"])
        if not d_n1 or not d_n2:
            continue
        protected_net = None
        if ctx.is_power_net(d_n1) and not ctx.is_power_net(d_n2) and not ctx.is_ground(d_n2):
            protected_net = d_n2
        elif ctx.is_power_net(d_n2) and not ctx.is_power_net(d_n1) and not ctx.is_ground(d_n1):
            protected_net = d_n1
        elif ctx.is_power_net(d_n1) and ctx.is_power_net(d_n2):
            protected_net = d_n2
        if protected_net:
            protection_devices.append({
                "ref": comp["reference"],
                "value": comp.get("value", ""),
                "type": "fuse",
                "protected_net": protected_net,
                "clamp_net": d_n1 if protected_net == d_n2 else d_n2,
                "detector": "detect_protection_devices",
                "rule_id": "PD-DET",
                "category": "protection",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Protection {comp['reference']} fuse",
                "description": f"Fuse/polyfuse protection on {protected_net}",
                "components": [comp["reference"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Protection", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("prot_fuse", "deterministic", [comp["reference"]]),
            })

    # ---- IC-based ESD Protection ----
    # Expanded keywords + Power_Protection library check
    for comp in ctx.components:
        if not is_esd_array_ic(comp):
            continue
        if any(p["ref"] == comp["reference"] for p in protection_devices):
            continue
        sorted_nets, protected_net, clamp_net = _clamp_array_nets(ctx, comp, keep_rails=False)
        # One entry per component, collect all protected nets
        if sorted_nets:
            protection_devices.append({
                "ref": comp["reference"],
                "value": comp.get("value", ""),
                "type": "esd_ic",
                "protected_net": protected_net,
                "protected_nets": sorted_nets,
                "clamp_net": clamp_net,
                "detector": "detect_protection_devices",
                "rule_id": "PD-DET",
                "category": "protection",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Protection {comp['reference']} esd_ic",
                "description": "IC-based ESD protection device detected",
                "components": [comp["reference"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Protection", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("prot_ic_based", "deterministic", [comp["reference"]]),
            })

    return protection_devices


# Output pin -> (+IN, -IN) pins of the single, dual and quad op-amp pinouts that TL071 / TL072 /
# TL074, LM358 / LM324 and MCP6002 / MCP6004 share, then of the two 5-pin ones: output on pin 1
# (MCP6001, OPA192) and on pin 4 (MCP6001U, LMV321).
_STANDARD_INPUT_PINS = {"6": (("3", "2"),), "1": (("3", "2"), ("3", "4")), "4": (("1", "3"),),
                        "7": (("5", "6"),), "8": (("10", "9"),), "14": (("12", "13"),)}


# Words of an input-typed pin that takes no signal: offset null, balance, compensation, strobe,
# enable and shutdown.
_CONTROL_PIN_WORDS = frozenset({"OFFSET", "OFS", "VOS", "NULL", "BAL", "BALANCE", "TRIM", "COMP", "COMPENSATION",
                                "STROBE", "STB", "SHDN", "SHUTDOWN", "SD", "NSD", "DIS", "DISABLE", "PD",
                                "EN", "ENB", "ENBL", "ENABLE"})


def _pin_sign(name: str) -> str:
    """The polarity a pin name starts or ends with (VIN+, 1IN-, IN1(-)), else ''."""
    ends = name[:1] + name.rstrip(")")[-1:]
    return next((sign for sign in "+-" if sign in ends), "")


def _is_control_pin(name: str) -> bool:
    """Named with a control word. COMP with a sign is a comparator's input (COMP+); on the others
    a sign marks an active-low pin (SHDN-) or one of an offset pair (NULL-)."""
    words = {"OFFSET" if w.startswith("OFFSET") else w for w in re.findall(r"[A-Z]+", name.upper())}
    return not words.isdisjoint(_CONTROL_PIN_WORDS - {"COMP"} if _pin_sign(name) else _CONTROL_PIN_WORDS)


def _tell_inputs_apart(inputs: list[tuple], pos_in: tuple | None, neg_in: tuple | None,
                       out_pin: tuple | None) -> tuple[tuple | None, tuple | None, bool]:
    """(+IN, -IN, unknown) from input-typed pins whose names are not the usual ones, each a
    (name, net, pin number). A sign in the name (VIN+, 1IN-) decides, then being the only pin
    left beside a known input, then the standard pinout; a pin wired to the output is the -IN of
    a follower. An input none of these tells is None; *unknown* is True where that is the -IN
    and the symbol has two input-typed pins to choose from."""
    signals = [p for p in inputs if not _is_control_pin(p[0])]
    for sign in "+-":
        signed = [p for p in signals if _pin_sign(p[0]) == sign]
        if len(signed) == 1 and sign == "+":
            pos_in = pos_in or signed[0]
        elif len(signed) == 1:
            neg_in = neg_in or signed[0]
    rest = [p for p in signals if p not in (pos_in, neg_in)]
    if pos_in and neg_in:
        return pos_in, neg_in, False
    if len(rest) == 1 and (pos_in or neg_in):
        return pos_in or rest[0], neg_in or rest[0], False
    if neg_in and not rest:
        return None, neg_in, False
    by_num = {p[2]: p for p in (*rest, pos_in, neg_in) if p}
    for plus_num, minus_num in _STANDARD_INPUT_PINS.get(out_pin[2] if out_pin else None, ()):
        plus, minus = by_num.get(plus_num), by_num.get(minus_num)
        if plus and minus and pos_in in (None, plus) and neg_in in (None, minus):
            return plus, minus, False
    on_output = [p for p in rest if out_pin and p[1] == out_pin[1]]
    if not neg_in and len(on_output) == 1:
        others = [p for p in rest if p not in on_output]
        return pos_in or (others[0] if len(others) == 1 else None), on_output[0], False
    return pos_in, neg_in, neg_in is None and len({p[2] for p in (*inputs, pos_in) if p}) > 1


def _may_take_a_signal(ctx: AnalysisContext, net: str) -> bool:
    """A resistor joins *net* to a net that is neither ground nor a supply."""
    for c in ctx.nq.components_on_net(net, comp_type="resistor"):
        if any(n != net and not ctx.is_ground(n) and not ctx.is_power_net(n) and not is_earth_name(n)
               for n in _part_nets(ctx, c["reference"])):
            return True
    return False


_OUTPUT_PAIRS = ({"VOUT+", "VOUT-"}, {"OUT+", "OUT-"}, {"+OUT", "-OUT"})


def _bare_pin_name(name: str | None) -> str:
    return re.sub(r"[^A-Z0-9+\-]", "", (name or "").upper())


def _fully_differential_amps(ctx: AnalysisContext) -> dict[tuple[str, str], set[str]]:
    """(ref, lib_id) -> pin names of the amplifiers with an output common-mode pin (VOCM) or an
    output pin of each polarity, on any unit."""
    pins: dict[tuple[str, str], set[str]] = {}
    for c in ctx.components:
        if c["type"] == "ic":
            pins.setdefault((c["reference"], c.get("lib_id", "")), set()).update(
                _bare_pin_name(p.get("name")) for p in c.get("pins", []))
    return {part: names for part, names in pins.items()
            if any(re.fullmatch(r"VOCM\d?", n) for n in names) or any(pair <= names for pair in _OUTPUT_PAIRS)}


def _differential_amp_loop_resistors(ctx: AnalysisContext) -> set[str]:
    """The input and feedback resistors of the fully differential amplifiers: they meet at its
    two inputs. A part with gain-resistor pins (RG) closes its loop inside. One without a
    common-mode pin (a class-D amplifier too) has an outer loop only where a resistor runs from
    the input to an output."""
    refs: set[str] = set()
    for (ref, _), names in _fully_differential_amps(ctx).items():
        if any(n.lstrip("+-").startswith("RG") for n in names):
            continue
        common_mode = any(re.fullmatch(r"VO?CM\d?", n) for n in names)
        outputs = {net for net in _part_nets(ctx, ref)
                   if any(p["component"] == ref and any(_bare_pin_name(p.get("pin_name")) in pair for pair in _OUTPUT_PAIRS)
                          for p in ctx.nets.get(net, {}).get("pins", []))}
        for net in _signed_input_nets(ctx, ref):
            resistors = [c["reference"] for c in ctx.nq.components_on_net(net) if c["type"] == "resistor"]
            if common_mode or any(outputs & set(_part_nets(ctx, r)) for r in resistors):
                refs.update(resistors)
    return refs


def _signed_input_nets(ctx: AnalysisContext, ref: str) -> set[str]:
    """The signal nets on *ref*'s input-typed pins named for a polarity (+, IN-, INP, VINN, -IN1)."""
    nets = set()
    for net in _part_nets(ctx, ref):
        if ctx.is_power_net(net) or ctx.is_ground(net) or is_earth_name(net):
            continue
        if any(p["component"] == ref and p.get("pin_type") == "input"
               and re.fullmatch(r"[+-]|V?IN[+PN-]|[+-]IN\d?", (p.get("pin_name") or "").upper().replace(" ", ""))
               for p in ctx.nets.get(net, {}).get("pins", [])):
            nets.add(net)
    return nets


def _driven_by_ic(ctx: AnalysisContext, net: str) -> bool:
    """An IC output pin sits on *net*."""
    return any((ctx.comp_lookup.get(p["component"]) or {}).get("type") == "ic"
               and (p.get("pin_type") in ("output", "tri_state") or _bare_pin_name(p.get("pin_name")) in _VOUT_PIN_NAMES)
               for p in ctx.nets.get(net, {}).get("pins", []))


def _every_net(ctx: AnalysisContext, ref: str, but: str = "") -> list[str]:
    """The nets, *but* aside, on the pins of every part with the reference *ref*."""
    return ctx.nq.trace_through(but, ref)


def _joins_two_nets(ctx: AnalysisContext, ref: str) -> bool:
    """A part between two nets, a net with nothing else on it (the open end of a potentiometer
    wired as a rheostat) aside. One on more is a potentiometer, a network, or several parts that
    share a reference (R?), and has no one value."""
    return sum(any(p["component"] != ref for p in ctx.nets[n]["pins"]) for n in _every_net(ctx, ref)) == 2


def _placed_with(comp: dict, owner: dict) -> bool:
    """*comp* is placed, or left out as *owner* itself is. One kept off this board (a panel's
    input resistors) is part of the circuit."""
    return is_fitted({**comp, "on_board": True}) or not is_fitted(owner)


def _loop_part(ctx: AnalysisContext, amp: dict, ref: str, *types: str) -> bool:
    """*ref* is a part of one of *types* that is placed with *amp*."""
    comp = ctx.comp_lookup.get(ref)
    return bool(comp) and comp["type"] in types and _placed_with(comp, amp)


def _two_part_feedback(ctx: AnalysisContext, amp: dict, out_net: str, neg_net: str, pos_net: str | None
                       ) -> list[tuple[str, str, str]]:
    """Every path output -> R or C -> a signal net -> R or C -> inverting input, as (part at the
    output, part at the input, net between them), a parallel group named by its first part.
    The non-inverting input's net is no such net: a path to it is positive feedback."""
    def far_nets(net: str) -> list[tuple[str, str]]:
        found = set()
        for ref in {p["component"] for p in ctx.nets[net]["pins"]}:
            if _loop_part(ctx, amp, ref, "resistor", "capacitor"):
                found.update((group_members(ctx, ref)[0], far) for far in _every_net(ctx, ref, net)
                             if far not in (out_net, neg_net, pos_net))
        return sorted(found)

    at_input: dict[str, list[str]] = {}
    for ref, mid in far_nets(neg_net):
        at_input.setdefault(mid, []).append(ref)
    return [(out_ref, in_ref, mid) for out_ref, mid in far_nets(out_net) for in_ref in at_input.get(mid, ())
            if in_ref != out_ref and not ctx.is_ground(mid) and not ctx.is_power_net(mid) and not is_earth_name(mid)]


def _series_feedback(ctx: AnalysisContext, amp: dict, path: tuple[str, str, str], out_net: str, neg_net: str
                     ) -> tuple[float | None, list[str]]:
    """(feedback resistance, the parts that make it up, from the output on) of a two-resistor
    feedback path.

    With nothing else on that net the two are in series, and a resistor from it to ground makes
    a T network of them. With a load or a connector there, the first one, the smaller, isolates
    the output from it, and the loop holds that net at the gain the second alone sets. The resistance
    is None where another path meets the net, or a part on it also reaches the loop's other nets."""
    out_ref, in_ref, mid = path
    r_out, r_in = group_value(ctx, out_ref), group_value(ctx, in_ref)
    if r_out is None or r_in is None or not _joins_two_nets(ctx, out_ref) or not _joins_two_nets(ctx, in_ref):
        return None, []
    chain = {*group_members(ctx, out_ref), *group_members(ctx, in_ref)}
    shunts: list[str] = []
    loaded = False
    for p in ctx.nets[mid]["pins"]:
        ref = p["component"]
        comp = ctx.comp_lookup.get(ref)
        if ref in chain or not comp or not _loop_part(ctx, amp, ref, comp["type"]):
            continue
        if comp["type"] == "resistor":
            value = ctx.parsed_values.get(ref)
            far = _every_net(ctx, ref, mid)
            if len(far) != 1 or not ctx.is_ground(far[0]) or not value:
                return None, []
            shunts.append(ref)
        elif comp["type"] in ("resistor_network", "inductor", "transistor", "switch", "relay"):
            return None, []
        elif comp["type"] not in ("capacitor", "test_point"):
            if ref != amp["reference"] and {out_net, neg_net} & set(_every_net(ctx, ref)):
                return None, []
            loaded = True
    if loaded:
        return (r_in, group_members(ctx, in_ref)) if r_out < r_in else (None, [])
    to_ground = sum(1.0 / ctx.parsed_values[ref] for ref in shunts)
    return (r_out + r_in + r_out * r_in * to_ground,
            [*group_members(ctx, out_ref), *shunts, *group_members(ctx, in_ref)])


def _opamp_gain_adjustable(ctx: AnalysisContext, opamp_ref: str, out_net: str, neg_net: str,
                           gain_parts: set[str], leg_ref: str | None) -> bool:
    """True when a potentiometer sets the gain, another resistor bridges the inverting input to
    the output or to the gain leg's far net, or a switch, relay, jumper or transistor bridges it
    to the output, the first three also through a resistor: the stage has no single gain. A
    jumper known to be open bridges nothing."""
    if any(_is_potentiometer(ctx, r) for r in gain_parts):
        return True
    # A lone resistor on three nets is a trimmer whatever it is called
    if any(len(_every_net(ctx, r)) == 3 and sum(c["reference"] == r for c in ctx.components) == 1 for r in gain_parts):
        return True
    leg_far = None
    if leg_ref:
        leg_far = next((n for n in _part_nets(ctx, leg_ref) if n != neg_net), None)
    def closes(comp: dict) -> bool:
        return comp["type"] in ("switch", "relay") or comp["type"] == "jumper" and classify_jumper_default_state(
            comp.get("value"), comp.get("lib_id"), comp.get("footprint")) != "open"

    def far_nets(net: str) -> tuple[set[str], set[str]]:
        """The nets a resistor, and a switch, relay or jumper, joins to *net*."""
        found: tuple[set[str], set[str]] = set(), set()
        for r in {p["component"] for p in ctx.nets.get(net, {}).get("pins", [])} - gain_parts:
            comp = ctx.comp_lookup.get(r)
            if comp and is_fitted(comp) and (comp["type"] == "resistor" or closes(comp)):
                found[comp["type"] != "resistor"].update(_every_net(ctx, r, net))
        return found

    (out_r, out_sw), (neg_r, neg_sw) = far_nets(out_net), far_nets(neg_net)
    if any(not (ctx.is_ground(n) or ctx.is_power_net(n) or is_earth_name(n) or _driven_by_ic(ctx, n))
           for n in (out_r & neg_sw | out_sw & neg_r) - {out_net, neg_net}):
        return True
    for p in ctx.nets.get(neg_net, {}).get("pins", []):
        r = p["component"]
        comp = ctx.comp_lookup.get(r)
        if r == opamp_ref or r in gain_parts or not comp or not is_fitted(comp):
            continue
        nets = _part_nets(ctx, r)
        if (comp["type"] == "transistor" or closes(comp)) and out_net in nets:
            return True
        if comp["type"] != "resistor" and not (comp["type"] == "varistor" and _is_potentiometer(ctx, r)):
            continue
        if out_net in nets or (leg_far is not None and leg_far in nets):
            return True
    return False


def detect_opamp_circuits(ctx: AnalysisContext) -> list[dict]:
    """Detect op-amp gain stage configurations."""
    # EQ-071: G = 1+Rf/Ri or -Rf/Ri; G_dB = 20log₁₀|G| (opamp gain)
    opamp_circuits: list[dict] = []
    opamp_lib_keywords = ("amplifier_operational", "op_amp", "opamp")
    opamp_value_keywords = ("opa", "lm358", "lm324", "mcp6", "ad8", "tl07", "tl08",
                            "ne5532", "lf35", "lt623", "ths", "ada4",
                            "ina10", "ina11", "ina12", "ina13",
                            "ncs3", "lmc7", "lmv3", "max40", "max44",
                            "tsc10", "mcp60", "mcp61", "mcp65", "az4558")

    differential_amps = _fully_differential_amps(ctx)
    seen_opamp_units = set()  # (ref, unit) to avoid multi-unit duplicates
    placed_units: dict[str, set] = {}
    values: dict[str, str] = {}
    mixed_refs: set[str] = set()  # references that parts of different values share (R?)
    for c in ctx.components:
        placed_units.setdefault(c["reference"], set()).add(c.get("unit", 1))
        if values.setdefault(c["reference"], c["value"]) != c["value"]:
            mixed_refs.add(c["reference"])
    for ic in [c for c in ctx.components if c["type"] == "ic"]:
        lib = ic.get("lib_id", "").lower()
        val = ic.get("value", "").lower()
        desc = ic.get("description", "").lower()
        lib_part = lib.split(":")[-1] if ":" in lib else ""
        match_sources = [val, lib_part]
        if not (any(k in lib for k in opamp_lib_keywords) or
                any(s.startswith(k) for k in opamp_value_keywords for s in match_sources) or
                any(k in desc for k in ("opamp", "op-amp", "op amp", "operational amplifier", "instrumentation"))):
            continue

        # Exclude power/current monitors (INA2xx, INA8xx) that match
        # via description keywords like "instrumentation"
        _pm_val = (val + " " + lib_part).lower()
        if any(_pm_val.startswith(k) for k in ("ina2", "ina8", "ina90")):
            continue
        # An instrumentation amp sets its gain with RG, not with op-amp feedback.
        if _is_instrumentation_amp(ic):
            continue
        if names_transconductance_amp(ic.get("value", ""), ic.get("mpn", ""), symbol_name(ic.get("lib_id", ""))):
            continue
        if (ic["reference"], ic.get("lib_id", "")) in differential_amps:
            continue

        ref = ic["reference"]
        unit = ic.get("unit", 1)
        if (ref, unit) in seen_opamp_units:
            continue
        seen_opamp_units.add((ref, unit))

        # For multi-unit op-amps, restrict to this unit's pins.
        unit_pin_nums = None
        lib_id = ic.get("lib_id", "")
        sym_def = ctx.lib_symbols.get(lib_id)
        if sym_def and sym_def.get("unit_pins") and unit in sym_def["unit_pins"]:
            unit_pin_nums = {p["number"] for p in sym_def["unit_pins"][unit]}
            if 0 in sym_def["unit_pins"]:
                unit_pin_nums |= {p["number"] for p in sym_def["unit_pins"][0]}
            # Placed pins are numbered by pad where a KiCad 11 pin map moves them.
            pads = ic.get("_pin_pads") or {}
            if pads:
                unit_pin_nums = {n for num in unit_pin_nums
                                 for n in (_expand_stacked(pads[num], True) if num in pads else [num])}

        # Without the library's per-unit pin lists a multi-unit part's pins cannot be told
        # apart by unit, so an unnamed pin (read by type and order) is left alone there.
        units_unknown = unit_pin_nums is None and len(placed_units.get(ref, ())) > 1

        # Find op-amp pins: +IN, -IN, OUT
        pos_in = None
        neg_in = None
        out_pin = None
        unnamed_inputs = []  # input-typed pins with none of the names below
        for pnum, (net, _) in ctx.ref_pins.get(ref, {}).items():
            if not net:
                continue
            if unit_pin_nums is not None and pnum not in unit_pin_nums:
                continue
            pin_name = ""
            if net in ctx.nets:
                for p in ctx.nets[net]["pins"]:
                    if p["component"] == ref and p["pin_number"] == pnum:
                        pin_name = p.get("pin_name", "").upper()
                        break
            if not pin_name and units_unknown:
                continue
            pn = pin_name.replace(" ", "")
            if pn in ("+", "+IN", "IN+", "INP", "V+IN", "NONINVERTING",
                      "NON-INV", "NON-INVERTING", "NI", "VINP", "INPP") or \
               (pn.startswith("+") and "IN" in pn):
                pos_in = (pin_name, net, pnum)
            elif pn in ("-", "-IN", "IN-", "INM", "V-IN", "INVERTING",
                         "INV", "INV-IN", "INN", "VINN", "INPN") or \
                 (pn.startswith("-") and "IN" in pn):
                neg_in = (pin_name, net, pnum)
            elif pn in _VOUT_PIN_NAMES:
                out_pin = (pin_name, net, pnum)
            elif pn in ("V+", "V-", "VCC", "VDD", "VEE", "VSS", "VS+", "VS-"):
                continue
            else:
                pin_type = ""
                if net in ctx.nets:
                    for p in ctx.nets[net]["pins"]:
                        if p["component"] == ref and p["pin_number"] == pnum:
                            pin_type = p.get("pin_type", "")
                            break
                if pin_type == "output" and not out_pin:
                    out_pin = (pin_name, net, pnum)
                elif pin_type == "input":
                    unnamed_inputs.append((pin_name, net, pnum))

        inputs_unknown = False
        plus_choices: list[str] = []  # nets of the pins one of which is the +IN
        if unnamed_inputs and not (pos_in and neg_in):
            pos_in, neg_in, inputs_unknown = _tell_inputs_apart(
                unnamed_inputs, pos_in, neg_in, out_pin)
            if neg_in and not pos_in:
                plus_choices = [p[1] for p in unnamed_inputs if p != neg_in and not _is_control_pin(p[0])]

        # Legacy format fallback — no pin data but keyword match confirmed
        if pos_in is None and neg_in is None and out_pin is None and not unnamed_inputs:
            opamp_circuits.append({
                "reference": ref,
                "value": ic.get("value", ""),
                "lib_id": ic.get("lib_id", ""),
                "configuration": "unknown",
                "unit": unit,
                "detector": "detect_opamp_circuits",
                "rule_id": "OA-DET",
                "category": "analog",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "summary": f"Op-amp {ref} unknown",
                "description": "Op-amp detected (no pin data available)",
                "components": [ref],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Analog", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("opamp_topology", "deterministic", [ref]),
            })
            continue

        if not out_pin or not (neg_in or inputs_unknown):
            continue

        out_net = out_pin[1]
        neg_net = neg_in[1] if neg_in else None
        pos_net = pos_in[1] if pos_in else None

        # Find feedback resistor; *_members = the parallel group a part stands for
        rf_ref = None
        rf_val = None
        cf_ref = None
        cf_val = None
        rf_members: list[str] = []
        cf_members: list[str] = []
        rf_chain: list[str] = []  # the parts of a feedback path through a net of its own
        rf_path: list[str] = []  # the parts whose resistances make up rf_val, when not rf_members alone
        loop_refs: list[str] = []  # those of rf_chain that form no filter of their own
        fb_unread = False  # the loop is closed, by a part or path whose resistance cannot be stated
        cf_unread = False  # a capacitor without a readable value closes it
        series_rc = False  # it is closed by a resistor and a capacitor in series
        resistive: list[tuple[str, str, str]] = []  # paths of two resistors
        neg_grounded = ctx.is_ground(neg_net)  # such an input closes no loop
        if out_net in ctx.nets and neg_net in ctx.nets and neg_net != out_net and not neg_grounded:
            out_comps = {p["component"] for p in ctx.nets[out_net]["pins"] if p["component"] != ref}
            neg_comps = {p["component"] for p in ctx.nets[neg_net]["pins"] if p["component"] != ref}
            across = out_comps & neg_comps
            for fb_ref in sorted(across):
                comp = ctx.comp_lookup.get(fb_ref)
                if (fb_ref in mixed_refs or fb_ref not in ctx.parsed_values
                        or not _loop_part(ctx, ic, fb_ref, "resistor", "capacitor")):
                    continue
                # Verify direct connection — one pin on out_net, other on neg_net
                if set(ctx.get_two_pin_nets(fb_ref)) != {out_net, neg_net} or group_value(ctx, fb_ref) is None:
                    continue
                if comp["type"] == "resistor" and not rf_ref:
                    rf_members = group_members(ctx, fb_ref)
                    rf_ref, rf_val = rf_members[0], group_value(ctx, fb_ref)
                elif comp["type"] == "capacitor" and not cf_ref:
                    cf_members = group_members(ctx, fb_ref)
                    cf_ref, cf_val = cf_members[0], group_value(ctx, fb_ref)
            bridges = [r for r in across if neg_net in _every_net(ctx, r, out_net)]
            fb_unread = not rf_ref and any(
                _loop_part(ctx, ic, r, "resistor", "resistor_network")
                or _is_potentiometer(ctx, r) and is_fitted(ctx.comp_lookup.get(r, {})) for r in bridges)
            cf_unread = not cf_ref and any(_loop_part(ctx, ic, r, "capacitor") for r in bridges)

            all_paths = _two_part_feedback(ctx, ic, out_net, neg_net, pos_net)
            # A net another output drives feeds the stage; it does not carry its feedback
            paths = [p for p in all_paths if not _driven_by_ic(ctx, p[2])]
            resistive = [p for p in paths if ctx.comp_lookup[p[0]]["type"] == ctx.comp_lookup[p[1]]["type"] == "resistor"]
            if rf_ref or fb_unread:
                pass
            elif all_paths and not paths:
                fb_unread = True
            elif paths:
                path = (resistive or paths)[0]
                rf_chain = sorted({m for p in resistive or [path] for part in p[:2] for m in group_members(ctx, part)})
                loop_refs = rf_chain
                resistors = [part for part in path[:2] if ctx.comp_lookup[part]["type"] == "resistor"]
                if len(resistive) == 1:
                    rf_val, parts = _series_feedback(ctx, ic, path, out_net, neg_net)
                    rf_members = group_members(ctx, path[1])
                    if parts == rf_members:
                        loop_refs = rf_members  # the feedback resistor alone
                    else:
                        rf_path = parts
                elif not resistive and resistors and all(_joins_two_nets(ctx, part) for part in path[:2]):
                    series_rc = True
                    rf_members = group_members(ctx, resistors[0])
                    rf_val = group_value(ctx, resistors[0])
                if rf_val is None:
                    fb_unread = True
                else:
                    rf_ref = rf_members[0]

        # Input resistor (- to a signal net) and ground leg Rg (- to ground). A resistor
        # from - to a power rail or earth biases the input; it is neither.
        ri_ref = ri_val = rg_ref = rg_val = None
        ri_members: list[str] = []
        rg_members: list[str] = []
        neg_biased = False  # a resistor joins it to a supply or earth
        leg_unread = False  # one of several that share a reference, on ground or on a signal
        neg_pins = ctx.nets.get(neg_net, {}).get("pins", [])
        # A rail that other parts share has no input resistor; a net only named like one may
        neg_is_rail = neg_grounded or ctx.is_power_net(neg_net) and (neg_net in ctx.known_power_rails or len(neg_pins) > 3)
        if not neg_is_rail:
            for p in neg_pins:
                if p["component"] == ref or p["component"] in rf_members or p["component"] in rf_chain:
                    continue
                if p["component"] in ctx.parsed_values and _loop_part(ctx, ic, p["component"], "resistor"):
                    r_val = group_value(ctx, p["component"])
                    if r_val is None:
                        continue
                    r_members = group_members(ctx, p["component"])
                    r_n1, r_n2 = ctx.get_two_pin_nets(p["component"])
                    if _is_potentiometer(ctx, p["component"]) and len(_part_nets(ctx, p["component"])) == 2:
                        r_n1, r_n2 = _part_nets(ctx, p["component"])
                    other = r_n2 if r_n1 == neg_net else r_n1
                    if other == out_net:
                        continue
                    if not _is_potentiometer(ctx, p["component"]):
                        far = _every_net(ctx, p["component"], neg_net)
                        if len(far) > 1 and (p["component"] in mixed_refs
                                             or any(ctx.is_ground(n) or ctx.is_power_net(n) or is_earth_name(n) for n in far)):
                            leg_unread = True
                            continue
                    if (ctx.is_power_net(other) or is_earth_name(other)) and not ctx.is_ground(other):
                        neg_biased = True
                    elif not ctx.is_ground(other):
                        if ri_ref is None:
                            ri_ref, ri_val, ri_members = r_members[0], r_val, r_members
                    elif rg_ref is None and not _is_three_net_pot(ctx, p["component"]):
                        rg_ref, rg_val, rg_members = r_members[0], r_val, r_members

        # Determine configuration
        config = "unknown"
        gain = None
        if out_net == neg_net:
            config = "buffer"
            gain = 1.0
        elif inputs_unknown or fb_unread or (leg_unread and rf_ref):
            config = "unknown"
        elif series_rc:
            config = "compensator" if ri_ref else "unknown"
        elif (rf_ref and rf_val and rg_val and not ri_ref and pos_net and pos_net != neg_net
              and not ctx.is_power_net(pos_net) and not ctx.is_ground(pos_net) and not is_earth_name(pos_net)):
            config = "non_inverting"
            gain = 1.0 + rf_val / rg_val
            # The ground leg is recorded as input_resistor, where SPICE and what_if read it
            ri_ref, ri_val, ri_members = rg_ref, rg_val, rg_members
        elif rf_ref and ri_ref and ri_val and rf_val:
            config = "inverting"
            gain = -rf_val / ri_val
        elif cf_ref and not rf_ref and ri_ref:
            config = "integrator"
        elif cf_ref and rf_ref:
            # Distinguish TIA from compensator.
            # TIA: feedback R >> input R (transimpedance gain = Rf)
            # Compensator: similar-value R+C for loop compensation
            if ri_ref and ri_val and rf_val and ri_val > 0 and rf_val / ri_val > 10:
                config = "transimpedance"
            elif not ri_ref:
                # No input resistor at all — classic TIA topology
                # (photodiode or sensor connected directly to inverting input)
                config = "transimpedance"
            else:
                config = "compensator"
        elif rf_ref and not ri_ref:
            config = "transimpedance_or_buffer"
        elif cf_ref or cf_unread:
            config = "unknown"  # closed by a capacitor alone, with no resistor to set a rate
        elif not rf_ref:
            config = "comparator_or_open_loop"
        # With the +IN untold, a stage is named only where that input cannot change its name: a
        # ground leg may belong to a non-inverting stage, a resistor from a signal to a
        # difference amplifier, and a loop that is not seen may close through another pin.
        if plus_choices and (config == "comparator_or_open_loop" or (rg_ref and not ri_ref)
                             or any(_may_take_a_signal(ctx, n) for n in plus_choices)) and config != "buffer":
            config, gain = "unknown", None

        # A second resistive path to the output, or beside a ground leg a resistor to a supply,
        # sets the gain with the two resistors
        if gain is not None and config != "buffer" and (
                (not rf_chain and any(p[1] not in ri_members for p in resistive))
                or (config == "non_inverting" and neg_biased)
                or _opamp_gain_adjustable(
                    ctx, ref, out_net, neg_net, set(rf_chain or rf_members) | set(ri_members), ri_ref)):
            gain = None

        entry = {
            "reference": ref,
            "unit": unit,
            "value": ic["value"],
            "lib_id": ic.get("lib_id", ""),
            "configuration": config,
            "output_net": out_net,
            "inverting_input_net": neg_net,
            "non_inverting_input_net": pos_net,
        }
        if gain is not None:
            entry["gain"] = round(gain, 3)
            entry["gain_dB"] = round(20 * math.log10(abs(gain)), 1) if gain != 0 else None
        for key, part_ref, unit_key, part_val, members in (
                ("feedback_resistor", rf_ref, "ohms", rf_val, rf_members),
                ("feedback_capacitor", cf_ref, "farads", cf_val, cf_members),
                ("input_resistor", ri_ref, "ohms", ri_val, ri_members)):
            if part_ref:
                entry[key] = {"ref": part_ref, unit_key: part_val}
                if key == "feedback_resistor" and rf_path:
                    # The value is the path's, not that of the part the record is named for
                    entry[key]["path_components"] = rf_path
                elif len(members) > 1:
                    entry[key]["parallel_refs"] = list(members)

        if loop_refs:
            entry["_loop_refs"] = loop_refs  # read by detect_rc_filters, then dropped

        # ---- Advanced opamp checks ----
        warnings = []

        # Bias current path check
        if pos_net and config not in ("comparator_or_open_loop", "unknown"):
            pos_net_info = ctx.nets.get(pos_net, {})
            has_dc_path = False
            has_cap_only = False
            for p in pos_net_info.get("pins", []):
                if p["component"] == ref:
                    # The output of another unit of the same part drives this input
                    if p["pin_number"] != out_pin[2] and (
                            p.get("pin_type") == "output" or _bare_pin_name(p.get("pin_name")) in _VOUT_PIN_NAMES):
                        has_dc_path = True
                        break
                    continue
                neighbor = ctx.comp_lookup.get(p["component"])
                if not neighbor:
                    continue
                if neighbor["type"] == "resistor":
                    has_dc_path = True
                    break
                elif neighbor["type"] in ("ic", "connector"):
                    has_dc_path = True
                    break
                elif neighbor["type"] == "capacitor":
                    has_cap_only = True
            if pos_net and (ctx.is_power_net(pos_net) or ctx.is_ground(pos_net) or is_earth_name(pos_net)):
                has_dc_path = True
            if has_cap_only and not has_dc_path:
                warnings.append("Non-inverting input AC-coupled with no DC bias path — "
                                "input bias current has no return path")

        # Output capacitive loading check
        if out_net and config not in ("comparator_or_open_loop", "unknown"):
            out_net_info = ctx.nets.get(out_net, {})
            for p in out_net_info.get("pins", []):
                if p["component"] == ref:
                    continue
                neighbor = ctx.comp_lookup.get(p["component"])
                if not neighbor or neighbor["type"] != "capacitor":
                    continue
                cap_val = neighbor.get("parsed_value") or component_value(neighbor)
                if cap_val and cap_val > 100e-12:
                    formatted = f"{cap_val*1e9:.0f}nF" if cap_val >= 1e-9 else f"{cap_val*1e12:.0f}pF"
                    warnings.append(f"Capacitive load {neighbor['reference']} ({formatted}) on "
                                    f"output — verify opamp stability with this load")

        # High-impedance feedback warning
        if rf_ref and rf_val and rf_val > 1e6:
            formatted_r = f"{rf_val/1e6:.1f}MΩ" if rf_val >= 1e6 else f"{rf_val/1e3:.0f}kΩ"
            through = f"through {' + '.join(rf_path)}, equivalent to " if rf_path else f"{rf_ref}="
            warnings.append(f"High-impedance feedback ({through}{formatted_r}) — "
                            f"sensitive to PCB leakage and parasitic capacitance")

        if warnings:
            entry["warnings"] = warnings

        # Dedup
        dedup_key = (ref, out_net, neg_net)
        if dedup_key not in seen_opamp_units:
            seen_opamp_units.add(dedup_key)
            entry["detector"] = "detect_opamp_circuits"
            entry["rule_id"] = "OA-DET"
            entry["category"] = "analog"
            entry["severity"] = "info"
            entry["confidence"] = "deterministic"
            entry["evidence_source"] = "topology"
            entry["summary"] = f"Op-amp {ref} {config}"
            entry["description"] = f"Op-amp circuit in {config} configuration"
            entry["components"] = [ref]
            entry["nets"] = []
            entry["pins"] = []
            entry["recommendation"] = ""
            entry["report_context"] = {"section": "Analog", "impact": "", "standard_ref": ""}
            entry["provenance"] = make_provenance("opamp_topology", "deterministic", [ref])
            opamp_circuits.append(entry)

    # ---- Unused channel detection for multi-channel opamps ----
    units_by_ref = {}
    for oa in opamp_circuits:
        units_by_ref.setdefault(oa["reference"], set()).add(oa.get("unit", 1))

    for ic in [c for c in ctx.components if c["type"] == "ic"]:
        ref = ic["reference"]
        if ref not in units_by_ref:
            continue
        lib = ic.get("lib_id", "").lower()
        val = ic.get("value", "").lower()
        expected_units = None
        if "quad" in lib or "quad" in val or any(q in val for q in ("lm324", "tl074", "tl084", "mcp6004", "opa4")):
            expected_units = 4
        elif "dual" in lib or "dual" in val or any(d in val for d in ("lm358", "tl072", "tl082", "ne5532", "mcp6002", "opa2")):
            expected_units = 2
        if expected_units is None:
            continue
        used_units = units_by_ref[ref]
        if len(used_units) < expected_units:
            unused = sorted(set(range(1, expected_units + 1)) - used_units)
            if unused:
                inputs_floating = False
                for u in unused:
                    for pin in ic.get("pins", []):
                        if pin.get("unit") == u:
                            pname = pin.get("name", "").upper()
                            if any(k in pname for k in ("+IN", "INP", "IN+", "NON_INV")):
                                net_name, _ = ctx.pin_net.get((ref, pin["number"]), (None, None))
                                if not net_name:
                                    inputs_floating = True
                for oa in opamp_circuits:
                    if oa["reference"] == ref:
                        oa["unused_channels"] = unused
                        oa["unused_channel_status"] = "inputs_floating" if inputs_floating else "inputs_terminated"
                        if inputs_floating:
                            oa.setdefault("warnings", []).append(
                                f"Unused opamp channel(s) {unused} have floating inputs — "
                                f"tie inputs to a defined potential")
                        break

    return opamp_circuits


def detect_bridge_circuits(ctx: AnalysisContext) -> tuple[list[dict], set, dict]:
    """Detect gate driver / bridge topology.

    Returns (bridge_circuits, matched_fets, fet_pins).
    """
    bridge_circuits: list[dict] = []
    transistors = [c for c in ctx.components if c["type"] == "transistor"]

    # Build transistor pin map: ref -> {GATE: net, DRAIN: net, SOURCE: net}
    fet_pins = {}
    for t in transistors:
        ref = t["reference"]
        pins = {}
        for pnum, (net, _) in ctx.ref_pins.get(ref, {}).items():
            # Find pin name
            if net and net in ctx.nets:
                for p in ctx.nets[net]["pins"]:
                    if p["component"] == ref and p["pin_number"] == pnum:
                        pn = p.get("pin_name", "").upper()
                        pn_base = pn.rstrip("0123456789").rstrip("_")  # G1→G, D2→D, G_1→G
                        if "GATE" in pn or pn_base == "G":
                            pins["gate"] = net
                        elif "DRAIN" in pn or pn_base == "D":
                            pins.setdefault("drain", net)
                        elif "SOURCE" in pn or pn_base == "S":
                            pins.setdefault("source", net)
                        break
        if "gate" in pins and "drain" in pins and "source" in pins:
            fet_pins[ref] = {**pins, "value": t["value"], "lib_id": t.get("lib_id", "")}

    # Find half-bridge pairs
    matched = set()
    half_bridges = []
    for hi_ref, hi in fet_pins.items():
        if hi_ref in matched:
            continue
        for lo_ref, lo in fet_pins.items():
            if lo_ref == hi_ref or lo_ref in matched:
                continue
            if hi["source"] == lo["drain"]:
                mid_net = hi["source"]
                # A half bridge drives a load from its middle node. Two FETs stacked in a
                # logic gate (an NMOS NAND pull-down) share a node that reaches only other
                # transistors of the gate, labelled or not; a label alone (the load on
                # another sheet) counts when nothing else is on the node or the high side
                # sits on a rail.
                mid = ctx.nets.get(mid_net, {})
                others = [p["component"] for p in mid.get("pins", [])
                          if p["component"] not in (hi_ref, lo_ref)]
                part_load = any((ctx.comp_lookup.get(c) or {}).get("type") != "transistor"
                                for c in others)
                label_load = bool(mid.get("labels")) and (
                    not others or ctx.is_power_net(hi["drain"]))
                if ((ctx.is_power_net(hi["drain"]) or ctx.is_ground(lo["source"]))
                        and (part_load or label_load)):
                    half_bridges.append({
                        "high_side": hi_ref,
                        "low_side": lo_ref,
                        "output_net": mid_net,
                        "power_net": hi["drain"],
                        "ground_net": lo["source"],
                        "high_gate": hi["gate"],
                        "low_gate": lo["gate"],
                    })
                    matched.add(hi_ref)
                    matched.add(lo_ref)
                    break

    if half_bridges:
        n = len(half_bridges)
        if n == 1:
            topology = "half_bridge"
        elif n == 2:
            topology = "h_bridge"
        elif n == 3:
            topology = "three_phase"
        else:
            topology = f"{n}_phase"

        gate_nets = set()
        for hb in half_bridges:
            gate_nets.add(hb["high_gate"])
            gate_nets.add(hb["low_gate"])
        driver_ics = set()
        for gn in gate_nets:
            if gn in ctx.nets:
                for p in ctx.nets[gn]["pins"]:
                    comp = ctx.comp_lookup.get(p["component"])
                    if comp and comp["type"] == "ic":
                        driver_ics.add(p["component"])

        # Enrich half-bridge dicts with FET type info
        for hb in half_bridges:
            hi_info = fet_pins.get(hb["high_side"], {})
            lo_info = fet_pins.get(hb["low_side"], {})
            hi_lib = hi_info.get("lib_id", "").lower()
            lo_lib = lo_info.get("lib_id", "").lower()
            hb["high_side_type"] = "PMOS" if ("pmos" in hi_lib or "pch" in hi_lib) else "NMOS"
            hb["low_side_type"] = "PMOS" if ("pmos" in lo_lib or "pch" in lo_lib) else "NMOS"
            # Add gate resistor values if available
            for gate_key, gate_net in [("high_gate", hb["high_gate"]), ("low_gate", hb["low_gate"])]:
                if gate_net in ctx.nets:
                    for p in ctx.nets[gate_net]["pins"]:
                        comp = ctx.comp_lookup.get(p["component"])
                        if comp and comp["type"] == "resistor":
                            r_val = ctx.parsed_values.get(p["component"])
                            if r_val:
                                hb[gate_key + "_resistor"] = {"ref": p["component"], "ohms": r_val}
                                break

        _bridge_refs = [hb["high_side"] for hb in half_bridges] + [hb["low_side"] for hb in half_bridges]
        _driver_ics = sorted(driver_ics)
        _bridge_driver_ref = _driver_ics[0] if _driver_ics else None
        _bridge_summary_ref = _bridge_driver_ref or (_bridge_refs[0] if _bridge_refs else "")
        bridge_circuits.append({
            "topology": topology,
            "half_bridges": half_bridges,
            "driver_ics": _driver_ics,
            "driver_values": {ref: ctx.comp_lookup[ref]["value"] for ref in _driver_ics if ref in ctx.comp_lookup},
            "fet_values": {hb["high_side"]: fet_pins[hb["high_side"]]["value"] for hb in half_bridges},
            "detector": "detect_bridge_circuits",
            "rule_id": "BR-DET",
            "category": "power_switching",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "summary": f"Bridge/gate driver {_bridge_summary_ref}",
            "description": f"{topology} bridge circuit detected",
            "components": _bridge_refs + _driver_ics,
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Power Switching", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("bridge_matched_fets", "deterministic", _bridge_refs),
        })

    return bridge_circuits, matched, fet_pins


def _is_bridge_leg(ctx: AnalysisContext, ref: str, drain_net: str | None, source_net: str | None) -> bool:
    """Another transistor's drain or source shares this FET's switch node (its drain or source
    net that is neither a rail nor ground), so a diode across this FET carries the load current
    the other leg switches off. Two FETs of one channel type joined drain to drain or source to
    source are in parallel or back to back, not two legs."""
    is_pchannel = _is_pchannel_fet(ctx.comp_lookup.get(ref) or {})
    for net, own_pin in ((drain_net, "D"), (source_net, "S")):
        if not net or ctx.is_power_net(net) or ctx.is_ground(net) or is_earth_name(net):
            continue
        for p in ctx.nets.get(net, {}).get("pins", []):
            if p["component"] == ref:
                continue
            other = ctx.comp_lookup.get(p["component"]) or {}
            if other.get("type") != "transistor":
                continue
            name = (p.get("pin_name") or "").upper()
            base = name.rstrip("0123456789").rstrip("_")
            pin = "D" if "DRAIN" in name or base == "D" else "S" if "SOURCE" in name or base == "S" else None
            if pin and (pin != own_pin or _is_pchannel_fet(other) != is_pchannel):
                return True
    return False


# Snubber resistors are near the switch node's characteristic impedance, a few ohms to some
# hundred; kilohms with a capacitor are a filter or a delay.
_MAX_SNUBBER_OHMS = 1000.0


def _far_net(ctx: AnalysisContext, ref: str, net: str) -> str | None:
    """The other net of a part between *net* and one more, else None."""
    n1, n2 = ctx.get_two_pin_nets(ref)
    if n1 == n2 or net not in (n1, n2):
        return None
    return n2 if n1 == net else n1


def _is_compensation_net(ctx: AnalysisContext, net: str) -> bool:
    """An IC's compensation pin is on *net*: an R and C there set its loop, and a FET there shuts
    it down. COM and VC are also an output's common or a supply, so they count only on a net
    that is no supply and holds nothing but ICs, transistors, resistors, capacitors and test points."""
    parts = [(p, (ctx.comp_lookup.get(p["component"]) or {}).get("type")) for p in ctx.nets[net]["pins"]]
    names = {(p.get("pin_name") or "").upper().rstrip("0123456789").rstrip("_")
             for p, kind in parts if kind == "ic" and p.get("pin_type") not in ("power_in", "power_out")}
    if names & {"COMP", "ITH"}:
        return True
    return bool(names & {"COM", "VC"}) and not ctx.is_power_net(net) and all(
        kind in ("ic", "transistor", "resistor", "capacitor", "test_point") for _, kind in parts)


def _drain_snubber(ctx: AnalysisContext, fet: dict, drain_net: str | None,
                   source_net: str | None) -> tuple[str, str] | None:
    """(resistor, capacitor) in series from drain to source, else None. Their common node holds
    nothing else but test points and parallel members: with another reader (a gate, a supply, an
    input, a label to another sheet) the pair is that reader's filter or delay."""
    if not drain_net or not source_net or _is_compensation_net(ctx, drain_net):
        return None
    for r in ctx.nq.components_on_net(drain_net, exclude_refs={fet["reference"]}, comp_type="resistor"):
        r_ref = r["reference"]
        node = _far_net(ctx, r_ref, drain_net)
        ohms = group_value(ctx, r_ref)
        if (not node or node == source_net or ctx.is_power_net(node)
                or not _placed_with(ctx.comp_lookup[r_ref], fet)
                or ohms is None or not 0 < ohms <= _MAX_SNUBBER_OHMS
                or any(lb.get("type") in ("global_label", "hierarchical_label")
                       for lb in ctx.nets[node].get("labels", []))):
            continue
        members = group_members(ctx, r_ref)
        caps = []
        for p in ctx.nets[node]["pins"]:
            comp = ctx.comp_lookup.get(p["component"]) or {}
            kind = comp.get("type")
            if p["component"] in members or kind == "test_point":
                continue
            if kind in ("resistor", "capacitor") and not _placed_with(comp, fet):
                continue
            if kind != "capacitor" or _far_net(ctx, p["component"], node) != source_net:
                break
            caps.append(p["component"])
        else:
            if caps:
                return r_ref, caps[0]
    return None


# "bzy": BZY-series zeners (BZY55C2V4-BZY55C36 500 mW zener diode, Taiwan Semiconductor
# Version E2301 p1).
_CLAMP_DIODE_WORDS = ("zener", "smcj", "p4ke", "bzx", "bzt", "bzy", "mmsz", "1n47", "1n52")
# 1N5333-1N5388 are zeners; 1N5391-1N5399 next to them are rectifiers.
_ZENER_1N53 = re.compile(r"1n53[3-8]\d")


def _is_clamp_diode(comp: dict) -> bool:
    """A zener by its value or lib_id, or a TVS (``is_tvs_diode``)."""
    text = (comp.get("value", "") + " " + comp.get("lib_id", "")).lower()
    return (any(w in text for w in _CLAMP_DIODE_WORDS) or bool(_ZENER_1N53.search(text))
            or is_tvs_diode(comp))


def _diode_terminal_nets(ctx: AnalysisContext, ref: str) -> tuple[str | None, str | None]:
    """(anode net, cathode net) of a two-pin diode whose pins are named A and K (or C, the
    cathode name of Eagle-style symbols, or KATHODE), else (None, None).

    Pins from the built-in fallback symbol (snapped to a wire or not) are not the drawn
    part's, so their names do not count.
    """
    pins = ctx.ref_pins.get(ref, {})
    pin_source = (ctx.comp_lookup.get(ref) or {}).get("_pin_source")
    if len(pins) != 2 or pin_source in ("builtin", "snapped_to_wire"):
        return None, None
    anode = cathode = None
    for pin_num, (net, _) in pins.items():
        name = ""
        for p in ctx.nets.get(net, {}).get("pins", []):
            if p["component"] == ref and p["pin_number"] == pin_num:
                name = (p.get("pin_name") or "").upper()
                break
        if name in ("A", "ANODE"):
            anode = net
        elif name in ("K", "C", "CATHODE", "KATHODE"):
            cathode = net
    if anode is None or cathode is None:
        return None, None
    return anode, cathode


# Generic P-channel symbol and value names ("MOSFET_P", "MOSFET-P_DFN2015", "MOSFET-PTO252",
# "MOSFET_PCH-...", "MOS_P", "PFET", "P-MOSFET") and the "P-CH" / "Pch" description shorthand;
# a description naming both channels is a complementary pair. "MOSFET-PWR" is not a channel.
_PCH_NAME = re.compile(r"mosfet[-_ ]p(?:ch)?(?:to\d|(?![a-z0-9]))|\bmos[_-]p\b|\bp[-_]?fet\b|p-mos|^p-?ch$")
_PCH_DESC = re.compile(r"\bp-?ch\b")
_NCH_DESC = re.compile(r"\bn-?ch\b|n-channel")


def _names_pchannel(comp: dict) -> bool:
    """A P-channel MOSFET by part number, generic symbol or value name, or "P-CH" description."""
    value = comp.get("value", "")
    sym = symbol_name(comp.get("lib_id", ""))
    if names_pchannel_fet(value, comp.get("mpn", ""), sym):
        return True
    if any(_PCH_NAME.search(t.lower()) for t in (value, sym)):
        return True
    desc = comp.get("description", "").lower()
    return bool(_PCH_DESC.search(desc)) and not _NCH_DESC.search(desc)


def _is_pchannel_fet(comp: dict) -> bool:
    """P-channel by symbol, keywords, value or description; any other FET reads N-channel."""
    lib = comp.get("lib_id", "").lower()
    keywords = comp.get("keywords", "").lower()
    value = comp.get("value", "").lower()
    description = comp.get("description", "").lower()
    return (any(k in lib for k in ("pmos", "p-channel", "p_channel", "pchannel", "q_pmos", "p_jfet"))
            or any(k in keywords for k in ("p-channel", "pchannel", "pmos", "p-mos", "p-mosfet"))
            or any(k in value for k in ("pmos", "p-channel", "p_channel", "pchannel", "dmp"))
            or any(k in description for k in ("p-channel", "p-mosfet", "pmos", "p-mos"))
            or _names_pchannel(comp))


_NPN_WORD = re.compile(r"(?<![a-z])npn(?![a-z])")
_PNP_WORD = re.compile(r"(?<![a-z])pnp(?![a-z])")


def _names_npn(comp: dict) -> bool:
    """An NPN transistor by its symbol name, keywords, description or value text, or by a known
    NPN part number; the library nickname is not read. A part whose text also names PNP (a
    complementary pair) reads neither."""
    sym = symbol_name(comp.get("lib_id", ""))
    text = " ".join([sym] + [comp.get(k) or "" for k in ("keywords", "description", "value")]).lower()
    if _PNP_WORD.search(text):
        return False
    return bool(_NPN_WORD.search(text)) or names_npn_bjt(comp.get("value", ""), comp.get("mpn", ""), sym)


def _names_pnp(comp: dict) -> bool:
    """A PNP transistor by its symbol name, keywords, description or value text (not a
    complementary pair that also names NPN)."""
    sym = symbol_name(comp.get("lib_id", ""))
    text = " ".join([sym] + [comp.get(k) or "" for k in ("keywords", "description", "value")]).lower()
    return bool(_PNP_WORD.search(text)) and not _NPN_WORD.search(text)


def detect_transistor_circuits(ctx: AnalysisContext, matched_fets: set, fet_pins: dict) -> list[dict]:
    """Detect transistor circuit configurations (MOSFETs and BJTs)."""
    transistor_circuits: list[dict] = []
    transistors = [c for c in ctx.components if c["type"] == "transistor"]

    # Build BJT pin map too (base/collector/emitter)
    bjt_pins = {}
    for t in transistors:
        ref = t["reference"]
        if ref in fet_pins:
            continue  # Already mapped as FET
        pins = {}
        for pnum, (net, _) in ctx.ref_pins.get(ref, {}).items():
            if net and net in ctx.nets:
                for p in ctx.nets[net]["pins"]:
                    if p["component"] == ref and p["pin_number"] == pnum:
                        pn = p.get("pin_name", "").upper()
                        if pn in ("B", "BASE"):
                            pins["base"] = net
                        elif pn in ("C", "COLLECTOR"):
                            pins["collector"] = net
                        elif pn in ("E", "EMITTER"):
                            pins["emitter"] = net
                        break
        if len(pins) >= 2:
            bjt_pins[ref] = {**pins, "value": t["value"], "lib_id": t.get("lib_id", "")}

    # Analyze each FET
    for ref, pins in fet_pins.items():
        if ref in matched_fets:
            continue  # Skip bridge FETs, handled above
        comp = ctx.comp_lookup.get(ref, {})
        gate_net = pins.get("gate")
        drain_net = pins.get("drain")
        source_net = pins.get("source")

        lib_lower = comp.get("lib_id", "").lower()
        val_lower = comp.get("value", "").lower()
        is_pchannel = _is_pchannel_fet(comp)

        # Gate drive analysis
        gate_comps = ctx.nq.components_on_net(gate_net, exclude_refs={ref}) if gate_net else []
        gate_ics = [c for c in gate_comps if c["type"] == "ic"]

        # When gate is on a power rail, don't enumerate all resistors
        # on that rail — only include resistors connecting to drain/source/ground.
        if gate_net and ctx.is_power_net(gate_net):
            gate_resistors = []
            for gc in gate_comps:
                if gc["type"] != "resistor":
                    continue
                r_n1, r_n2 = ctx.get_two_pin_nets(gc["reference"])
                other = r_n2 if r_n1 == gate_net else r_n1
                if other in (drain_net, source_net) or ctx.is_ground(other):
                    gate_resistors.append(gc)
        else:
            gate_resistors = [c for c in gate_comps if c["type"] == "resistor"]

        if not gate_resistors and gate_net and gate_net in ctx.nets:
            gate_pin_count = len(ctx.nets[gate_net].get("pins", []))
            if gate_pin_count <= 3:
                for gc in gate_comps:
                    if gc["type"] == "resistor":
                        gate_resistors.append(gc)

        # A P-channel gate's pull is the resistor to its own source, whatever that net is called;
        # one to another net that reads as a supply can be the drive. A gate tied to ground (not
        # only named like one) has no pull: a resistor from there to the source is a load.
        gate_pulldown = None
        gate_grounded = ctx.is_ground(gate_net) and _rail_by_symbol_or_pins(ctx, gate_net)
        pulls = [] if gate_grounded else [
            gr for gr in gate_resistors if _placed_with(ctx.comp_lookup[gr["reference"]], comp)]
        to_source = [gr for gr in pulls if is_pchannel
                     and _far_net(ctx, gr["reference"], gate_net) == source_net]
        for gr in to_source or pulls:
            r_n1, r_n2 = ctx.get_two_pin_nets(gr["reference"])
            other_net = r_n2 if r_n1 == gate_net else r_n1
            if to_source or ctx.is_ground(other_net) or (is_pchannel and ctx.is_power_net(other_net)):
                gate_pulldown = {
                    "reference": gr["reference"],
                    "value": gr["value"],
                }
                break

        # Drain load analysis
        drain_comps = ctx.nq.components_on_net(drain_net, exclude_refs={ref}) if drain_net else []

        if is_pchannel and ctx.is_power_net(source_net):
            load_type = _classify_load(ctx, drain_net, ref) if drain_net else "unknown"
            if load_type == "other" and drain_net:
                load_type = "high_side_switch"
        else:
            load_type = _classify_load(ctx, drain_net, ref) if drain_net else "unknown"

        # Flyback diode check. A zener/TVS clamp is not a flyback diode. A diode across
        # drain and source never clamps the switch's own load at turn-off, so it counts only
        # on a bridge leg, where it carries the current the other leg switches off; it is
        # then reverse-biased in the off state: cathode on the drain of an N-channel part,
        # on the source of a P-channel one. A low-side N-channel switch's
        # flyback diode has its cathode on the supply and its anode on the drain; a
        # P-channel high-side switch's has its cathode on the drain and its anode on ground.
        has_flyback = False
        flyback_ref = None
        for dc in drain_comps:
            if dc["type"] != "diode" or not _placed_with(ctx.comp_lookup[dc["reference"]], comp):
                continue
            d_n1, d_n2 = ctx.get_two_pin_nets(dc["reference"])
            d_other = d_n2 if d_n1 == drain_net else (d_n1 if d_n2 == drain_net else None)
            if not d_other:
                continue
            if d_other == source_net:
                if not _is_bridge_leg(ctx, ref, drain_net, source_net):
                    continue
                want = (drain_net, source_net) if is_pchannel else (source_net, drain_net)
            elif not is_pchannel and ctx.is_power_net(d_other) and not ctx.is_ground(d_other):
                want = (drain_net, d_other)
            elif is_pchannel and ctx.is_ground(d_other):
                want = (d_other, drain_net)
            else:
                continue
            if _is_clamp_diode(ctx.comp_lookup.get(dc["reference"]) or dc):
                continue
            anode, cathode = _diode_terminal_nets(ctx, dc["reference"])
            if anode is not None and (anode, cathode) != want:
                continue
            has_flyback = True
            flyback_ref = dc["reference"]
            break

        # Snubber check — R and C in series from drain to source
        snubber = _drain_snubber(ctx, comp, drain_net, source_net)
        has_snubber = snubber is not None
        snubber_data = None
        if snubber:
            r_ohms, c_farads = (group_value(ctx, s_ref) for s_ref in snubber)
            if r_ohms and c_farads and r_ohms > 0 and c_farads > 0:
                snubber_data = {
                    "resistor_ref": snubber[0],
                    "resistor_ohms": r_ohms,
                    "capacitor_ref": snubber[1],
                    "capacitor_farads": c_farads,
                }

        # Source sense resistor
        source_sense = None
        if source_net and not ctx.is_ground(source_net):
            source_comps = ctx.nq.components_on_net(source_net, exclude_refs={ref})
            for sc in source_comps:
                if sc["type"] == "resistor":
                    r_n1, r_n2 = ctx.get_two_pin_nets(sc["reference"])
                    other = r_n2 if r_n1 == source_net else r_n1
                    if ctx.is_ground(other):
                        pv = component_value(sc, "resistor")
                        if pv is not None and pv <= 1.0:
                            source_sense = {
                                "reference": sc["reference"],
                                "value": sc["value"],
                                "ohms": pv,
                            }
                            break

        # Level shifter detection: N-channel with gate→power, pull-ups on
        # both source and drain to different power rails
        topology = None
        if not is_pchannel and gate_net and ctx.is_power_net(gate_net):
            source_comps_ls = ctx.nq.components_on_net(source_net, exclude_refs={ref}) if source_net else []
            drain_comps_ls = drain_comps
            src_pullup_rail = None
            drn_pullup_rail = None
            for sc in source_comps_ls:
                if sc["type"] == "resistor":
                    r_n1, r_n2 = ctx.get_two_pin_nets(sc["reference"])
                    other = r_n2 if r_n1 == source_net else r_n1
                    if ctx.is_power_net(other):
                        src_pullup_rail = other
                        break
            for dc in drain_comps_ls:
                if dc["type"] == "resistor":
                    r_n1, r_n2 = ctx.get_two_pin_nets(dc["reference"])
                    other = r_n2 if r_n1 == drain_net else r_n1
                    if ctx.is_power_net(other):
                        drn_pullup_rail = other
                        break
            if src_pullup_rail and drn_pullup_rail and src_pullup_rail != drn_pullup_rail:
                topology = "level_shifter"
                load_type = "level_shifter"

        # Detect JFET from lib_id/value
        _jfet_kw = ("jfet", "n_jfet", "p_jfet", "q_jfet",
                     "j310", "j271", "j270", "j174", "j175", "j176",
                     "mmbfj", "bf545", "bf546", "bf244", "bf256",
                     "2n5457", "2n5458", "2n5459", "2n3819", "2n4416")
        is_jfet = any(k in lib_lower or k in val_lower for k in _jfet_kw)

        _tr_type = "jfet" if is_jfet else "mosfet"
        circuit = {
            "reference": ref,
            "value": comp.get("value", ""),
            "lib_id": comp.get("lib_id", ""),
            "type": _tr_type,
            "is_pchannel": is_pchannel,
            "gate_net": gate_net,
            "drain_net": drain_net,
            "source_net": source_net,
            "drain_is_power": (ctx.is_power_net(drain_net) and not ctx.is_ground(drain_net)) or (
                is_pchannel and ctx.is_power_net(source_net) and not ctx.is_ground(source_net)
                # its drain on ground is no rail; a VSS net can be a regulated negative one
                and (not ctx.is_ground(drain_net) or is_vss_name(drain_net))),
            "source_is_ground": ctx.is_ground(source_net),
            "source_is_power": ctx.is_power_net(source_net),
            "load_type": load_type,
            "gate_resistors": [{"reference": r["reference"], "value": r["value"]} for r in gate_resistors],
            "gate_driver_ics": [{"reference": ic["reference"], "value": ic["value"]} for ic in gate_ics],
            "gate_pulldown": gate_pulldown,
            "has_flyback_diode": has_flyback,
            "flyback_diode": flyback_ref,
            "has_snubber": has_snubber,
            "snubber_data": snubber_data,
            "source_sense_resistor": source_sense,
            "detector": "detect_transistor_circuits",
            "rule_id": "TR-DET",
            "category": "discrete_semiconductors",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "summary": f"Transistor {ref} {_tr_type}",
            "description": f"Transistor circuit ({_tr_type}) detected",
            "components": [ref],
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Discrete Semiconductors", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("transistor_mosfet", "deterministic", [ref]),
        }
        if topology:
            circuit["topology"] = topology
        transistor_circuits.append(circuit)

    # Analyze each BJT
    for ref, pins in bjt_pins.items():
        comp = ctx.comp_lookup.get(ref, {})
        base_net = pins.get("base")
        collector_net = pins.get("collector")
        emitter_net = pins.get("emitter")

        # Base drive analysis
        base_comps = ctx.nq.components_on_net(base_net, exclude_refs={ref}) if base_net else []
        base_resistors = [c for c in base_comps if c["type"] == "resistor"]
        base_ics = [c for c in base_comps if c["type"] == "ic"]
        base_pulldown = None
        for br in base_resistors:
            r_n1, r_n2 = ctx.get_two_pin_nets(br["reference"])
            other_net = r_n2 if r_n1 == base_net else r_n1
            if ctx.is_ground(other_net) or other_net == emitter_net:
                base_pulldown = {
                    "reference": br["reference"],
                    "value": br["value"],
                }
                break

        # Collector load
        load_type = _classify_load(ctx, collector_net, ref) if collector_net else "unknown"

        # Emitter resistor (degeneration)
        emitter_resistor = None
        if emitter_net and not ctx.is_ground(emitter_net):
            emitter_comps = ctx.nq.components_on_net(emitter_net, exclude_refs={ref})
            for ec in emitter_comps:
                if ec["type"] == "resistor":
                    r_n1, r_n2 = ctx.get_two_pin_nets(ec["reference"])
                    other = r_n2 if r_n1 == emitter_net else r_n1
                    if ctx.is_ground(other):
                        emitter_resistor = {
                            "reference": ec["reference"],
                            "value": ec["value"],
                        }
                        break

        circuit = {
            "reference": ref,
            "value": comp.get("value", ""),
            "lib_id": comp.get("lib_id", ""),
            "type": "bjt",
            "base_net": base_net,
            "collector_net": collector_net,
            "emitter_net": emitter_net,
            "collector_is_power": ctx.is_power_net(collector_net),
            "emitter_is_ground": ctx.is_ground(emitter_net),
            "load_type": load_type,
            "base_resistors": [{"reference": r["reference"], "value": r["value"]} for r in base_resistors],
            "base_driver_ics": [{"reference": ic["reference"], "value": ic["value"]} for ic in base_ics],
            "base_pulldown": base_pulldown,
            "emitter_resistor": emitter_resistor,
            "detector": "detect_transistor_circuits",
            "rule_id": "TR-DET",
            "category": "discrete_semiconductors",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "summary": f"Transistor {ref} bjt",
            "description": "BJT transistor circuit detected",
            "components": [ref],
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Discrete Semiconductors", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("transistor_bjt", "deterministic", [ref]),
        }
        transistor_circuits.append(circuit)

    return transistor_circuits


def postfilter_vd_and_dedup(voltage_dividers: list[dict], feedback_networks: list[dict],
                            transistor_circuits: list[dict],
                            nets: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Post-filter: remove VDs on transistor gate/base nets and deduplicate."""
    # ---- Post-filter: remove voltage dividers on transistor gate/base nets ----
    _gate_base_nets = set()
    for tc in transistor_circuits:
        if tc["type"] == "mosfet" and tc.get("gate_net"):
            _gate_base_nets.add(tc["gate_net"])
        elif tc["type"] == "bjt" and tc.get("base_net"):
            _gate_base_nets.add(tc["base_net"])

    # Also exclude VDs whose mid_net connects to an opamp inverting input
    if nets:
        for vd in voltage_dividers:
            mid = vd["mid_net"]
            if mid in nets:
                for p in nets[mid]["pins"]:
                    pname = p.get("pin_name", "").upper()
                    if any(x in pname for x in ("IN-", "INV", "INN")):
                        _gate_base_nets.add(mid)
                        break

    if _gate_base_nets:
        voltage_dividers = [
            vd for vd in voltage_dividers
            if vd["mid_net"] not in _gate_base_nets
        ]
        feedback_networks = [
            fn for fn in feedback_networks
            if fn["mid_net"] not in _gate_base_nets
        ]

    # ---- Post-filter: deduplicate voltage dividers by network topology ----
    _vd_groups: dict[tuple[str, str, str], list[dict]] = {}
    for vd in voltage_dividers:
        key = (vd["top_net"], vd["mid_net"], vd["bottom_net"])
        _vd_groups.setdefault(key, []).append(vd)
    deduped_vds = [entries[0] for entries in _vd_groups.values()]

    # Also deduplicate feedback_networks the same way
    _fn_groups: dict[tuple[str, str, str], list[dict]] = {}
    for fn in feedback_networks:
        key = (fn["top_net"], fn["mid_net"], fn["bottom_net"])
        _fn_groups.setdefault(key, []).append(fn)
    deduped_fns = [entries[0] for entries in _fn_groups.values()]

    return deduped_vds, deduped_fns


def _mixed_refs(ctx: AnalysisContext) -> set[str]:
    """The references different parts share (D? on an LED and a zener): a net on one says nothing
    about which. Copies of one part, as in a sheet used several times, count as that part."""
    first: dict[str, tuple] = {}
    return {c["reference"] for c in ctx.components
            if first.setdefault(c["reference"], part := (c.get("lib_id"), c.get("value"))) != part}


def _led_die_pin(name: str) -> tuple[str, str]:
    """(die, polarity) of a multi-pin LED's pin name: RK, K_RED -> R / RED, cathode; A2 -> 2, anode;
    a common pin (A, K, COM) has no die, and a die's only named pin (R, GRN) no polarity."""
    name = re.sub(r"[^A-Z0-9]", "", name.upper()).replace("CATHODE", "K").replace("ANODE", "A")
    if name.startswith("COM"):
        return "", ""
    for letter, die in ((name[:1], name[1:]), (name[-1:], name[:-1])):
        if letter and letter in "AKC":
            return die, "A" if letter == "A" else "K"
    return name, ""


def _led_channel_nets(ctx: AnalysisContext, ref: str, net: str) -> tuple[str | None, str | None]:
    """The two nets of an LED; for one with more pins (RGB, dual), *net* and the net at the other end
    of the die on it: that die's own second pin, else the common pin, else the only rail or ground
    on the other pins, else None. An LED with its own driver has no die to switch."""
    if len(ctx.ref_pins.get(ref, {})) <= 2:
        return ctx.get_two_pin_nets(ref)
    pins = [(n, p.get("pin_name") or "") for n in _every_net(ctx, ref)
            for p in ctx.nets[n]["pins"] if p["component"] == ref]
    if (is_addressable_led(ctx.comp_lookup.get(ref) or {})
            or any(name.upper() in _LED_DATA_PINS for _, name in pins)):
        return None, None
    own = next((_led_die_pin(name) for n, name in pins if n == net), None)
    if own is None:
        return None, None
    others = [(n, _led_die_pin(name)) for n, name in pins if n != net]
    ends = ({n for n, (die, polarity) in others if die == own[0] and polarity != own[1]}
            or {n for n, (die, _) in others if own[0] and not die}
            or {n for n, _ in others if ctx.is_power_net(n) or ctx.is_ground(n)})
    return net, ends.pop() if len(ends) == 1 else None


def _credit_led_driver(ctx: AnalysisContext, tc: dict, led_ref: str, r_ref: str | None,
                       led_power: str | None) -> None:
    """Turn the transistor record *tc* into an LED driver record; *r_ref* is None when no
    resistor limits the current."""
    tc["led_driver"] = {
        "led_ref": led_ref,
        "led_value": ctx.comp_lookup.get(led_ref, {}).get("value", ""),
        "current_resistor": r_ref,
        "current_resistor_value": ctx.comp_lookup.get(r_ref, {}).get("value", ""),
        "power_rail": led_power,
    }
    ohms = ctx.parsed_values.get(r_ref)
    if ohms and led_power:
        tc["led_driver"]["resistor_ohms"] = ohms
    parts = [r for r in (tc["reference"], led_ref, r_ref) if r]
    # Update envelope fields on the transistor circuit dict
    tc["detector"] = "detect_led_drivers"
    tc["rule_id"] = "LD-DET"
    tc["category"] = "led_control"
    tc["severity"] = "info"
    tc["confidence"] = "deterministic"
    tc["evidence_source"] = "topology"
    tc["summary"] = f"LED driver {tc['reference']}"
    tc["description"] = f"Transistor {tc['reference']} driving LED {led_ref}"
    tc["components"] = parts
    tc["nets"] = []
    tc["pins"] = []
    tc["recommendation"] = ""
    tc["report_context"] = {"section": "LED Control", "impact": "", "standard_ref": ""}
    tc["provenance"] = make_provenance("led_driver_transistor", "deterministic", list(parts))


def _is_led_supply_end(ctx: AnalysisContext, net: str, to_ground: bool) -> bool:
    """*net* is a supply (ground when *to_ground*), not an LED's own node that only has such a name
    (VBUS_LED_A): that one is fed through a resistor, from another supply or as the only part there."""
    if ctx.is_ground(net) != to_ground or not (to_ground or ctx.is_power_net(net)):
        return False
    if _rail_by_symbol_or_pins(ctx, net):
        return True
    parts = [c["type"] for c in ctx.nq.components_on_net(net)]
    alone = parts.count("resistor") == 1 and set(parts) <= {"resistor", "led", "test_point"}
    for r in ctx.nq.components_on_net(net, comp_type="resistor"):
        far = _far_net(ctx, r["reference"], net)
        ohms = ctx.parsed_values.get(r["reference"])
        if ((alone or far and ctx.is_ground(far) == to_ground and (to_ground or ctx.is_power_net(far)))
                and (ohms is None or ohms >= 1)):  # below that a shunt or a link
            return False
    return True


def _led_return_resistor(ctx: AnalysisContext, tc: dict, to_ground: bool, mixed: set[str]) -> tuple[bool, str | None]:
    """(read, resistor or None): the resistor in the source or emitter of a transistor with an LED
    straight on its drain or collector. Not read when parts there leave the current's path open."""
    low, control = ((tc.get("source_net"), tc.get("gate_net")) if tc.get("type") == "mosfet"
                    else (tc.get("emitter_net"), tc.get("base_net")))
    if _rail_by_symbol_or_pins(ctx, control):  # a gate on ground: a resistor there is no gate pull
        control = None
    named = ctx.is_ground(low) or ctx.is_power_net(low)
    if named and _rail_by_symbol_or_pins(ctx, low) or is_earth_name(low):
        return True, None
    owner = ctx.comp_lookup.get(tc["reference"], {})
    parts = {c["reference"]: c["type"] for c in ctx.nq.components_on_net(low, exclude_refs={tc["reference"]})
             if c["type"] not in ("capacitor", "test_point")
             and _placed_with(ctx.comp_lookup[c["reference"]], owner)}
    resistors = [r for r, kind in parts.items()
                 if kind == "resistor" and len(_every_net(ctx, r)) == 2 and r not in mixed
                 and _far_net(ctx, r, low) != control]
    for r in resistors:
        far = _far_net(ctx, r, low)
        ohms = ctx.parsed_values.get(r)
        # LED_GND, a rail by its name only, is the transistor's own node when nothing else is on it or
        # the resistor ends on a ground with a symbol; else it is the rail, with links and filters on it
        if named and (ohms is not None and ohms < 1 or not set(parts.values()) <= {"resistor", "transistor"}
                      and not (ctx.is_ground(low) and _rail_by_symbol_or_pins(ctx, far))):
            continue
        # A resistor to the other supply is a pull-up (a level shifter's), not the return
        if far and (ctx.is_power_net(far) and not ctx.is_ground(far) if to_ground
                    else ctx.is_ground(far) or ctx.is_power_net(far) and is_negative_rail_name(far, ctx.nets)):
            return True, r if ohms != 0 else None
    if named:
        return True, None
    if len(parts) == 1 and resistors:  # all the current runs through it, wherever it goes
        far = _far_net(ctx, resistors[0], low)
        if far and not ctx.is_power_net(far) and not ctx.is_ground(far):
            return True, resistors[0]
    return False, None


def _led_on_terminal(ctx: AnalysisContext, tc: dict, net: str,
                     to_ground: bool, mixed: set[str]) -> tuple[str, str | None, str | None] | None:
    """(LED, current resistor or None, supply net or None) of a two-pin LED straight on the
    transistor's switched net, its string's far end on a supply: the current is limited by the
    source or emitter resistor, or by nothing. *to_ground*: the transistor feeds the LED from a
    supply (P-channel, PNP, emitter follower)."""
    owner = ctx.comp_lookup.get(tc["reference"], {})
    on_net = ctx.nq.components_on_net(net, exclude_refs={tc["reference"]})
    # With a load, another driver or a reader on the net the LED may be only its indicator
    if any(c["type"] not in ("led", "capacitor", "test_point") for c in on_net):
        return None
    read, r_ref = (True, None) if net == tc.get("emitter_net") else _led_return_resistor(ctx, tc, to_ground, mixed)
    if not read:
        return None
    for led in on_net:
        ref = led["reference"]
        if led["type"] != "led" or len(ctx.ref_pins.get(ref, {})) != 2 or ref in mixed:
            continue
        string, *ends = led_string(ctx, ref)
        far = [e for e in ends if e and e != net]
        if (len(far) == 1 and _is_led_supply_end(ctx, far[0], to_ground)
                and all(_placed_with(ctx.comp_lookup[r], owner) for r in string)):
            return ref, r_ref, None if to_ground else far[0]
    return None


def enrich_transistor_led_drivers(ctx: AnalysisContext, transistor_circuits: list[dict]) -> None:
    """Enrich transistor circuits with LED driver info. Modifies transistor_circuits in-place.

    Mutates *transistor_circuits* in place (detector, rule_id, category, summary of
    matching records); returns None by design.
    """
    pchannel_switches = set(_pchannel_switch_pins(ctx, transistor_circuits))
    mixed = _mixed_refs(ctx)
    for tc in transistor_circuits:
        is_mosfet = tc.get("type") == "mosfet"
        is_bjt = tc.get("type") == "bjt"
        if not is_mosfet and not is_bjt:
            continue
        load_net = tc.get("drain_net") if is_mosfet else tc.get("collector_net")
        if not load_net:
            continue
        # A P-channel drain on a rail is a switched rail only when the FET is a high-side
        # switch. A reverse-polarity, ideal-diode or power-path FET drives no LED.
        if (is_mosfet and tc.get("is_pchannel") and ctx.is_power_net(load_net)
                and not ctx.is_ground(load_net)
                and (tc.get("source_net"), load_net) not in pchannel_switches):
            continue
        # A drain or collector on ground, or an N-channel drain on a supply (a high-side
        # NMOS, a drain tied to the rail), is not an LED's switch: the resistors there
        # belong to that rail's own power LED. A P-channel drain may be a switched rail
        # (a high-side load switch and its indicator). An NPN collector on a supply is an
        # emitter follower: only an LED on its emitter is its own. A BJT whose polarity is
        # not read keeps the collector reading.
        # A load net that reads as a rail or ground by its name alone (no power symbol, no
        # supply pin: IR-_GND, 0VCC, a sub-sheet port named 3V3) can be the switch's own
        # node: an LED there counts when it sits in the switched path (its far side off
        # ground for an N-channel or NPN switch, on ground for a P-channel or PNP one).
        on_rail = ctx.is_ground(load_net) or (
            is_mosfet and not tc.get("is_pchannel") and ctx.is_power_net(load_net))
        path_only = on_rail and not _rail_by_symbol_or_pins(ctx, load_net)
        if on_rail and not path_only:
            continue
        high_side = bool(tc.get("is_pchannel")) if is_mosfet else _names_pnp(
            ctx.comp_lookup.get(tc["reference"], {}))
        emitter_led_only = None
        if (is_bjt and ctx.is_power_net(load_net)
                and _names_npn(ctx.comp_lookup.get(tc["reference"], {}))):
            emitter_led_only = tc.get("emitter_net")
            if not emitter_led_only or ctx.is_ground(emitter_led_only):
                continue
        owner = ctx.comp_lookup.get(tc["reference"], {})
        # Look at components on the load net for a resistor
        load_comps = ctx.nq.components_on_net(load_net, exclude_refs={tc["reference"]})
        for dc in load_comps:
            if dc["type"] != "resistor":
                continue
            # Reject resistors that are too large for current limiting,
            # or whose value field can't be parsed (e.g. "215k_0402_C0123XYZ"
            # from importers that append package/MPN suffixes). Without a
            # parseable value we can't confirm current-limiting role, so skip
            # to avoid false-positive LED driver findings.
            r_ohms = ctx.parsed_values.get(dc["reference"])
            if (r_ohms is None or r_ohms > 100e3 or not _placed_with(ctx.comp_lookup[dc["reference"]], owner)
                    or dc["reference"] in mixed):
                continue
            # Follow the resistor to its other net
            r_n1, r_n2 = ctx.get_two_pin_nets(dc["reference"])
            other_net = r_n2 if r_n1 == load_net else r_n1
            if not other_net or other_net == load_net:
                continue
            other_comps = ctx.nq.components_on_net(other_net, exclude_refs={dc["reference"]})
            # A net that supplies an IC is a supply, whatever its name: the resistor is a pull-up
            if any(_ic_supply_pin(p, (ctx.comp_lookup.get(p["component"]) or {}).get("type"))
                   for p in ctx.nets[other_net]["pins"]):
                continue
            # A series LED resistor's far end is the LED's own node. One that ends on a
            # supply or ground rail is a pull-up/pull-down, and an LED elsewhere on that
            # rail is unrelated. A node with no power symbol that holds only LEDs,
            # connectors and test points is the LED's, even when its name reads as a
            # rail (3V3_LED).
            if is_earth_name(other_net) or (
                    (ctx.is_power_net(other_net) or ctx.is_ground(other_net))
                    and (other_net in ctx.known_power_rails
                         or any(oc["type"] not in ("led", "connector", "test_point")
                                for oc in other_comps))):
                continue
            # Check if an LED is on that net
            for oc in other_comps:
                if (oc["type"] == "led" and _placed_with(ctx.comp_lookup[oc["reference"]], owner)
                        and oc["reference"] not in mixed):
                    # Verify LED actually has a pin on other_net
                    led_n1, led_n2 = _led_channel_nets(ctx, oc["reference"], other_net)
                    if led_n1 != other_net and led_n2 != other_net:
                        continue
                    if emitter_led_only and emitter_led_only not in (led_n1, led_n2):
                        continue
                    # Find what power rail the LED's other pin connects to
                    led_other = led_n2 if led_n1 == other_net else led_n1
                    if path_only and not (
                            ctx.is_ground(led_other) if high_side
                            else bool(led_other) and not ctx.is_ground(led_other)):
                        continue
                    led_power = led_other if led_other and ctx.is_power_net(led_other) else None
                    _credit_led_driver(ctx, tc, oc["reference"], dc["reference"], led_power)
                    break
            if "led_driver" in tc:
                break
        if "led_driver" not in tc:
            direct = _led_on_terminal(ctx, tc, emitter_led_only or load_net, high_side or bool(emitter_led_only), mixed)
            if direct:
                _credit_led_driver(ctx, tc, *direct)


def _rail_by_symbol_or_pins(ctx: AnalysisContext, net: str) -> bool:
    """*net* is a rail or ground by a power symbol, by its pins (topology or a pin-gated
    name), or carries a supply pin; not by its name alone."""
    if (net in ctx.known_power_rails or net in ctx.ground_name_rails
            or net in ctx.topology_rails or net in ctx.pin_gated_rails):
        return True
    return any(str(p.get("pin_type") or "").split("+")[0] in ("power_in", "power_out")
               for p in (ctx.nets.get(net) or {}).get("pins", []))


def _is_reference_net_name(net_name: str) -> bool:
    """A reference or bias node by its own name: a token ending in REF or starting with
    VREF (VREF, 2V5_REF, AREF, DDR_VREFCA), not REFCLK or REFRIG."""
    return any(t.endswith("REF") or t.startswith("VREF")
               for t in re.findall(r"[A-Z]+|[0-9]+", shown_leaf(net_name).upper()))


# Pin names of a supply input. An output-typed pin named like this is a symbol typing
# error, not a source.
_SUPPLY_INPUT_PIN = re.compile(r"[ADP]?V(?:CC|DD)(?:IO|Q)?\d*|VIO|VIN|IN|VS")
# Control, status and clock pin names, and any name ending in CLK (EECLK, SCLK). An output-typed
# pin named like this on a net named like a power rail is strapped to the rail, not driving it.
_STRAP_OUTPUT_PIN = frozenset({"EN", "OE", "CLR", "RESET", "NRST", "LATCH", "SEL", "CLKSEL",
                               "CLKOUT", "PGFB", "OD", "VSENSE", "FLG", "OVRCUR", "DIS"})
# Serial data outputs: on a rail that also feeds a supply pin they are tied there, not driving it.
_DATA_OUTPUT_PIN = frozenset({"SDO", "SDI", "SO", "ASCX"})


def _pin_name_tokens(pin_name: str | None) -> list[str]:
    return [t.rstrip("0123456789") for t in re.split(r"[^0-9A-Z]+", str(pin_name or "").upper()) if t]


def _strap_output_pin(pin_name: str | None) -> bool:
    """A pin name with a control, status or clock token (EN, ~{OVRCUR1}, XOUT32/CLKSEL1)."""
    tokens = _pin_name_tokens(pin_name)
    # COM is the clamp-diode common only as the whole name; VOUT_COM and OUT_COM are outputs.
    return tokens == ["COM"] or any(t in _STRAP_OUTPUT_PIN or t.endswith("CLK") for t in tokens)


_REF_NET_SUPPLY_PINS = frozenset({"VS", "V+", "VIN", "V-", "VEE", "VBAT", "VIO", "VL", "PVIN"})


def _ic_supply_pin(pin: dict, comp_type: str | None = None) -> bool:
    """A supply pin (VCC, VDDA, VS, V+, V-, VEE, VBAT, VIO, PVIN), not a reference input
    (VREF): typed power_in, or typed passive on an IC (connector pins named VCC stay out)."""
    raw = re.sub(r"[^0-9A-Z+\-]", "", str(pin.get("pin_name") or "").upper())
    name = raw.replace("-", "")
    if "REF" in name or not ("VCC" in name or "VDD" in name or name in ("VS", "V+", "VIN")
                             or raw.rstrip("0123456789") in _REF_NET_SUPPLY_PINS):
        return False
    return pin.get("pin_type") == "power_in" or (pin.get("pin_type") == "passive"
                                                 and comp_type == "ic")


# Pins that a resistor to ground programs: a current limit, a charge current, a frequency, a mode.
_PROGRAM_PIN = re.compile(r"I_?LIM(IT)?\d?|ILM|[IR]?_?SET\d?|IPROG|F_?OSC|RT(/CLK)?|FREQ(_SYNC)?"
                          r"|MODE\d?(/SYNC)?|TMR")


_NEGATIVE_INPUT_PIN = re.compile(r"-V_?IN|V_?IN-")
_PAD_PIN = re.compile(r"EP|E?_?PAD|THERMAL_?PAD")
# A pin whose name holds one of these takes a supply, also when it says GND too (V-/GND)
_SUPPLY_WORD = re.compile(r"VSS|VEE|VCC|VDD|V[-+]|\bVS\b|(?<!-)\bVIN\b(?!-)")


def _is_return_pin(name: str) -> bool:
    """A ground, earth or negative input pin (GND, AGND, -VIN). VSS, VEE and V- can take a
    negative supply."""
    return bool(_NEGATIVE_INPUT_PIN.fullmatch(name)) or (
        (is_ground_name(name) or is_earth_name(name)) and not _SUPPLY_WORD.search(name))


def _positive_supply_nets(ctx: AnalysisContext, ref: str) -> set[str]:
    """Nets on the power pins of *ref*, its return and negative pins and its exposed pad left
    out. A pin named like a supply (VCC) counts whatever its type, and VBUS where the part has
    no other supply pin (a USBLC6); beside one it can be a sense input (an INA226)."""
    found, vbus = set(), set()
    for net in {n for n, _ in ctx.ref_pins.get(ref, {}).values() if n}:
        for p in ctx.nets.get(net, {}).get("pins", []):
            name = str(p.get("pin_name") or "").upper()
            if p["component"] == ref and name == "VBUS":
                vbus.add(net)
            if (p["component"] == ref and name not in ("", "~") and not _is_return_pin(name)
                    and not _PAD_PIN.fullmatch(name) and not re.search(r"VSS|VEE|COM", name)
                    and not _NEGATIVE_SUPPLY_PIN.fullmatch(name)
                    and (p.get("pin_type") in ("power_in", "power_out")
                         or _ic_supply_pin({"pin_name": name.lstrip("+"), "pin_type": "power_in"}))):
                found.add(net)
    return found or vbus


def _returns_to(ctx: AnalysisContext, ref: str, net: str) -> bool:
    """IC *ref* has only return pins on *net* (exposed pads aside): the net is the part's own
    0 V, whatever its name (HV- of a battery pack, VBATT_RET), not a supply it needs a
    capacitor on.

    Two cases are a supply after all. A supply pin of the part, no ground or negative one, is on
    ground: its GND pin then takes the supply (a MAX660 doubler with OUT on GND and 5 V on its
    GND pin). Or a ground pin is on a negative rail (an op amp on +/-12V), unless a capacitor
    joins that rail to the part's positive supply, as at a regulator floating on it."""
    names = [n for p in ctx.nets.get(net, {}).get("pins", []) if p["component"] == ref
             if not _PAD_PIN.fullmatch(n := str(p.get("pin_name") or "").upper())]
    if not names or not all(_is_return_pin(n) for n in names):
        return False
    supplies = _positive_supply_nets(ctx, ref)
    if any(ctx.is_ground(n) or is_earth_name(n) for n in supplies):
        return False
    if all(_NEGATIVE_INPUT_PIN.fullmatch(n) for n in names) or not is_negative_rail_name(net, ctx.nets):
        return True
    return any(comp and _is_decoupling_cap(comp) and supplies.intersection(ctx.get_two_pin_nets(p["component"]))
               for p in ctx.nets[net]["pins"] for comp in [ctx.comp_lookup.get(p["component"])])


def _divider_tap_net(ctx: AnalysisContext, net_name: str, net_info: dict) -> bool:
    # Only resistors, capacitors, test points and IC inputs on the net, a resistor of at least
    # 1 kohm to a rail and one to ground: a bias or reference tap (a 2V5 midpoint), not a supply
    # rail. Nor is a net with a resistor to ground whose only IC pins are program pins, unless a
    # power symbol names it (there the pin is strapped to a rail) or a resistor feeds a signal from it.
    to_rail = to_ground = program = strapped = False
    for p in net_info.get("pins", []):
        ref = p.get("component") or ""
        if ref.startswith("#"):
            strapped = True
            continue
        kind = (ctx.comp_lookup.get(ref) or {}).get("type")
        if kind == "test_point":
            continue
        if kind == "ic" and _PROGRAM_PIN.fullmatch(str(p.get("pin_name") or "").upper()):
            program = True
            continue
        if kind == "ic" and str(p.get("pin_type") or "").split("+")[0] == "input":
            strapped = True
            continue
        if kind not in ("resistor", "capacitor"):
            return False
        if kind == "resistor":
            n1, n2 = ctx.get_two_pin_nets(ref)
            # A potentiometer's pins 1 and 2, or a duplicated reference whose pins sit on
            # another sheet's nets, say nothing about where this net's resistor leads.
            # Nor does a resistor with both pins on this net.
            if len(ctx.ref_pins.get(ref, {})) != 2 or net_name not in (n1, n2) or n1 == n2:
                continue
            far = n2 if n1 == net_name else n1
            if far and ctx.is_ground(far):
                to_ground = True
            elif far and ctx.is_power_net(far) and not (
                    _lower_named_voltage(far, net_name) and _sense_node(ctx, far, ref)):
                ohms = ctx.parsed_values.get(ref)
                if ohms is None or ohms < 1000:
                    return False  # a series feed from a rail (4.7 ohm): the net is a supply
                to_rail = True
            elif far:
                strapped = True
    return to_ground and (to_rail or (program and not strapped))


def _sense_node(ctx: AnalysisContext, net: str, ref: str) -> bool:
    """Only *ref* and at least one IC input on *net*: a divider output feeding a sense pin."""
    pins = [p for p in ctx.nets.get(net, {}).get("pins", [])
            if not (p.get("component") or "").startswith("#")]
    others = [p for p in pins if p.get("component") != ref]
    return bool(others) and all(
        (ctx.comp_lookup.get(p.get("component")) or {}).get("type") == "ic"
        and str(p.get("pin_type") or "").split("+")[0] == "input" for p in others)


def _lower_named_voltage(far: str, net: str) -> bool:
    vf, vn = _parse_voltage_from_net_name(far), _parse_voltage_from_net_name(net)
    return vf is not None and vn is not None and vf < vn


def _reference_net(ctx: AnalysisContext, net_name: str, regulator_outputs: set) -> bool:
    """A reference-named node that nothing makes a rail: no regulator, reference or other
    active output drives it and no IC takes its supply from it (a divider tap, a REF input)."""
    if not _is_reference_net_name(net_name) or net_name in regulator_outputs:
        return False
    return not any((p.get("pin_type") in ("power_out", "output")
                    and (ctx.comp_lookup.get(p.get("component")) or {}).get("type") in ("ic", "diode"))
                   or _ic_supply_pin(p, (ctx.comp_lookup.get(p.get("component")) or {}).get("type"))
                   for p in (ctx.nets.get(net_name) or {}).get("pins", []))


def _is_unvalued_capacitor(ctx: AnalysisContext, pin: dict, comp: dict) -> bool:
    """A capacitor whose value cannot be read is still one when it has two pins, *pin* (its pin
    on the rail) is not a power pin, and its value does not open with a not-fitted mark ("NC",
    "DNP - 220p", "NI", "NOPOP", "NA(100nF)", "N/F", "N~{C}1pF", "Not used"). A logic IC or
    connector typed as a capacitor from its reference alone (a board grid square, "C12" or
    "VC22") has more pins or power pins."""
    # an overbar (N~{C}) ends the mark it is part of
    value = re.sub(r"~\{([^}]*)\}", r"\1 ", comp.get("value") or "")
    words = re.split(r"[\s/,;()_-]+", value.replace(".", "").strip().upper()) + [""]
    return (len(ctx.ref_pins.get(pin["component"], {})) == 2
            and pin.get("pin_type") not in ("power_in", "power_out")
            and words[0] not in ("NC", "DNP", "DNF", "DNI", "DNL", "DNM", "DNS", "NP", "NI", "NM",
                                 "NA", "N", "NOPOP", "NOSTUFF", "NOLOAD")
            and " ".join(words[:2]) not in ("DO NOT", "NO POP", "NO STUFF", "NO LOAD", "NOT USED",
                                            "NOT FITTED", "NOT MOUNTED", "NOT POPULATED"))


def _has_cap_to_ground(ctx: AnalysisContext, net: str, ref: str | None = None, *,
                       over_ties: bool = False) -> bool:
    """*net* carries a fitted capacitor, valued or not, whose other pin is on ground or on *ref*'s
    own GND-pin net (a regulator's input or output cap on a net the decoupling detector does not
    read as a rail). A GND pin on a voltage-named net (+5V, or an inverting converter's -5V
    output) is not the part's ground. With *over_ties* the other pin may also reach ground through
    a net tie, unless the same ties join it to *net*."""
    own_ground = _own_ground_nets(ctx, ref) if ref else set()
    for p in ctx.nets.get(net, {}).get("pins", []):
        cap = p["component"]
        comp = ctx.comp_lookup.get(cap)
        if not comp or not _is_decoupling_cap(comp):
            continue
        if not ctx.parsed_values.get(cap) and not _is_unvalued_capacitor(ctx, p, comp):
            continue
        n1, n2 = ctx.get_two_pin_nets(cap)
        other = n2 if n1 == net else n1
        if not other or other == net:
            continue
        far = ctx.conductor(other) if over_ties else (other,)
        if any(ctx.is_ground(n) or n in own_ground for n in ((other,) if net in far else far)):
            return True
    return False


def detect_design_observations(ctx: AnalysisContext, results: dict) -> list[dict]:
    """Generate structured design observations for higher-level analysis."""
    # EQ-070: Threshold comparisons for design quality metrics
    design_observations: list[dict] = []

    # Build helper sets
    decoupled_rails = {d["rail"] for d in results.get("decoupling_analysis", [])}
    connector_nets = set()
    for net_name, net_info in ctx.nets.items():
        for p in net_info["pins"]:
            comp = ctx.comp_lookup.get(p["component"])
            if comp and comp["type"] in ("connector", "test_point"):
                connector_nets.add(net_name)
    protected_nets = {n for p in results.get("protection_devices", [])
                      for n in (p.get("protected_nets") or [p["protected_net"]])}

    # Deduplicate multi-unit ICs (same ref, different units)
    unique_ics = get_unique_ics(ctx)

    def has_cap(net: str, ref: str | None = None) -> bool:
        # net ties are copper: a capacitor may sit, and return to ground, across one
        return any(n in decoupled_rails or _has_cap_to_ground(ctx, n, ref, over_ties=True)
                   for n in ctx.conductor(net) if n == net or not is_earth_name(n))

    # 1. IC power pin decoupling status (a reference node nothing drives is not a rail)
    regulator_outputs = {r.get("output_rail") for r in results.get("power_regulators", [])}
    for ic in unique_ics:
        ref = ic["reference"]
        if not is_fitted(ic):
            continue
        ic_power_nets = {net for net, _ in ctx.ref_pins.get(ref, {}).values()
                         if net and ctx.is_power_net(net)
                         and not any(ctx.is_ground(n) for n in ctx.conductor(net))
                         and not _returns_to(ctx, ref, net)
                         and not _reference_net(ctx, net, regulator_outputs)
                         and not _divider_tap_net(ctx, net, ctx.nets.get(net, {}))}
        undecoupled = sorted(r for r in ic_power_nets if not has_cap(r))
        if undecoupled:
            design_observations.append({
                "category": "decoupling",
                "component": ref,
                "value": ic["value"],
                "rails_without_caps": undecoupled,
                "rails_with_caps": sorted([r for r in ic_power_nets if r not in undecoupled]),
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"IC {ref} missing decoupling on {', '.join(undecoupled)}",
                "description": "IC power pin(s) without decoupling capacitors",
                "components": [ref],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", [ref]),
            })

    # 2. Regulator capacitor status
    for reg in results.get("power_regulators", []):
        if not is_fitted(ctx.comp_lookup.get(reg["ref"]) or {}):
            continue
        in_rail = reg.get("input_rail")
        out_rail = reg.get("output_rail")
        missing = {}
        if in_rail and not has_cap(in_rail, reg["ref"]):
            missing["input"] = in_rail
        if out_rail and not reg.get("output_capacitors") and not has_cap(out_rail, reg["ref"]):
            missing["output"] = out_rail
        if missing:
            design_observations.append({
                "category": "regulator_caps",
                "component": reg["ref"],
                "value": reg["value"],
                "topology": reg.get("topology"),
                "missing_caps": missing,
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"Regulator {reg['ref']} missing capacitors",
                "description": "Regulator missing input or output capacitors",
                "components": [reg["ref"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", [reg["ref"]]),
            })

    # 3. Single-pin signal nets
    # A port pin placed under an alternate (I2C3_SCL on PA8) is still a port pin.
    base_pin_names = {(c["reference"], cp["number"]): cp["base_name"]
                      for c in ctx.components for cp in c.get("pins", []) if "base_name" in cp}
    single_pin_nets = []
    for net_name, net_info in ctx.nets.items():
        if net_name.startswith("__unnamed_"):
            continue
        if net_info.get("no_connect"):
            continue
        if ctx.is_power_net(net_name) or ctx.is_ground(net_name):
            continue
        if net_name in connector_nets:
            continue
        real_pins = [p for p in net_info["pins"] if not p["component"].startswith("#")]
        if is_earth_name(net_name) and len(real_pins) < len(net_info["pins"]):
            continue  # an earth symbol sits on it; a lone label (PE) may be a signal
        if len(real_pins) == 1:
            p = real_pins[0]
            comp = ctx.comp_lookup.get(p["component"])
            if comp and comp["type"] == "ic":
                pin_name = p.get("pin_name", p["pin_number"])
                base_name = base_pin_names.get((p["component"], p["pin_number"]))
                if any(re.match(r'^P[A-K]\d', n.upper()) or re.match(r'^GPIO', n.upper())
                       for n in (pin_name, base_name) if n):
                    continue
                single_pin_nets.append({
                    "component": p["component"],
                    "pin": pin_name,
                    "net": net_name,
                })
    if single_pin_nets:
        design_observations.append({
            "category": "single_pin_nets",
            "count": len(single_pin_nets),
            "nets": [n["net"] for n in single_pin_nets],
            "detector": "detect_design_observations",
            "rule_id": "DO-DET",
            "severity": "info",
            "confidence": "heuristic",
            "evidence_source": "topology",
            "summary": f"Single-pin nets ({len(single_pin_nets)} nets)",
            "description": "Signal nets connected to only one pin",
            "components": [n["component"] for n in single_pin_nets],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("obs_topology", "heuristic", [n["component"] for n in single_pin_nets]),
        })

    # 4. I2C bus pull-up status
    for net_name, net_info in ctx.nets.items():
        nn = net_name.upper()
        if "I2S" in nn:
            continue
        # Exclude I2S audio pins (SDAT, LRCK, BCLK, WSEL)
        if any(kw in nn for kw in ("SDAT", "LRCK", "BCLK", "WSEL")):
            continue
        # Exclude SPI nets — sensors with dual-function SDA/SCL pin names
        if "SPI" in nn or "MOSI" in nn or "MISO" in nn:
            continue
        is_sda = bool(I2C_SDA_WORD.search(nn) or re.search(r'I2C.*SDA|SDA.*I2C', nn))
        is_scl = bool(I2C_SCL_WORD.search(nn) or re.search(r'I2C.*SCL|SCL.*I2C', nn))
        if "SCLK" in nn or "SCK" in nn:
            is_scl = False
        if not (is_sda or is_scl):
            continue
        line = "SDA" if is_sda else "SCL"
        has_pullup = False
        pullup_ref = None
        pullup_to = None
        for p in net_info["pins"]:
            other = resistor_far_net(ctx, p, net_name)
            if other and not ctx.is_power_net(other) and not ctx.is_ground(other):
                other = rail_behind_bridged_jumper(ctx, other)
            # a resistor to ground is a pull-down; keep looking for the pull-up
            if other and ctx.is_power_net(other) and not ctx.is_ground(other):
                has_pullup = True
                pullup_ref = p["component"]
                pullup_to = other
                break
        ic_refs = [p["component"] for p in net_info["pins"]
                   if ctx.comp_lookup.get(p["component"], {}).get("type") == "ic"]
        if ic_refs and not_i2c_despite_name(ctx, net_name):
            continue
        if ic_refs:
            design_observations.append({
                "category": "i2c_bus",
                "net": net_name,
                "line": line,
                "devices": ic_refs,
                "has_pullup": has_pullup,
                "pullup_resistor": pullup_ref,
                "pullup_rail": pullup_to,
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"I2C {line} bus on {net_name}",
                "description": f"I2C {line} bus detected with {len(ic_refs)} device(s)",
                "components": ic_refs,
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", ic_refs),
            })

    # 5. Reset pin configuration
    for ic in unique_ics:
        ref = ic["reference"]
        for pnum, (net, _) in ctx.ref_pins.get(ref, {}).items():
            if not net or net.startswith("__unnamed_") or (net in ctx.nets and ctx.nets[net].get("no_connect")):
                continue
            pin_name = ""
            if net in ctx.nets:
                for p in ctx.nets[net]["pins"]:
                    if p["component"] == ref and p["pin_number"] == pnum:
                        pin_name = p.get("pin_name", "").upper()
                        break
            if pin_name not in ("NRST", "~{RESET}", "RESET", "~{RST}", "RST", "~{NRST}", "MCLR", "~{MCLR}"):
                continue
            has_resistor = False
            has_capacitor = False
            connected_to = []
            if net in ctx.nets:
                for p in ctx.nets[net]["pins"]:
                    comp = ctx.comp_lookup.get(p["component"])
                    if not comp or p["component"] == ref:
                        continue
                    if comp["type"] == "resistor":
                        has_resistor = True
                    elif comp["type"] == "capacitor":
                        has_capacitor = True
                    connected_to.append({"ref": p["component"], "type": comp["type"]})
            design_observations.append({
                "category": "reset_pin",
                "component": ref,
                "value": ic["value"],
                "pin": pin_name,
                "net": net,
                "has_pullup": has_resistor,
                "has_filter_cap": has_capacitor,
                "connected_components": connected_to,
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"Reset pin on {ref} ({pin_name})",
                "description": f"Reset pin configuration for {ref}",
                "components": [ref],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", [ref]),
            })

    # 6. Regulator feedback voltage estimation
    for reg in results.get("power_regulators", []):
        if "estimated_vout" in reg and is_fitted(ctx.comp_lookup.get(reg["ref"]) or {}):
            obs = {
                "category": "regulator_voltage",
                "component": reg["ref"],
                "value": reg["value"],
                "topology": reg.get("topology"),
                "estimated_vout": reg["estimated_vout"],
                "assumed_vref": reg.get("assumed_vref"),
                "vref_source": reg.get("vref_source", "heuristic"),
                "feedback_divider": reg.get("feedback_divider"),
                "input_rail": reg.get("input_rail"),
                "output_rail": reg.get("output_rail"),
            }
            out_rail = reg.get("output_rail", "")
            rail_v = _parse_voltage_from_net_name(out_rail)
            # A negative rail can be estimated as a magnitude (inverting regulators are not
            # always recognised), and its name can leave out the sign (VEE_12V).
            if rail_v and (reg["estimated_vout"] > 0
                           or (rail_v > 0 and not net_leaf(out_rail).startswith("+"))):
                pct_diff = abs(abs(reg["estimated_vout"]) - abs(rail_v)) / abs(rail_v)
                if pct_diff > 0.15:
                    obs["vout_net_mismatch"] = {
                        "net_name": out_rail,
                        "net_voltage": rail_v,
                        "estimated_vout": reg["estimated_vout"],
                        "percent_diff": round(pct_diff * 100, 1),
                    }
            obs["detector"] = "detect_design_observations"
            obs["rule_id"] = "DO-DET"
            obs["severity"] = "info"
            obs["confidence"] = "heuristic"
            obs["evidence_source"] = "topology"
            obs["summary"] = f"Regulator {reg['ref']} estimated Vout={reg['estimated_vout']}V"
            obs["description"] = "Regulator output voltage estimated from feedback divider"
            obs["components"] = [reg["ref"]]
            obs["nets"] = []
            obs["pins"] = []
            obs["recommendation"] = ""
            obs["report_context"] = {"section": "Design Observations", "impact": "", "standard_ref": ""}
            obs["provenance"] = make_provenance("obs_topology", "heuristic", [reg["ref"]])
            design_observations.append(obs)

    # 7. Switching regulator bootstrap status
    for reg in results.get("power_regulators", []):
        if reg.get("topology") == "switching" and reg.get("inductor"):
            design_observations.append({
                "category": "switching_regulator",
                "component": reg["ref"],
                "value": reg["value"],
                "inductor": reg.get("inductor"),
                "has_bootstrap": reg.get("has_bootstrap", False),
                "input_rail": reg.get("input_rail"),
                "output_rail": reg.get("output_rail"),
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"Switching regulator {reg['ref']}",
                "description": f"Switching regulator with inductor {reg.get('inductor')}",
                "components": [reg["ref"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", [reg["ref"]]),
            })

    # 8. USB data line protection status
    for net_name in ctx.nets:
        nn = net_name.upper()
        is_usb = any(x in nn for x in ("USB_D", "USBDP", "USBDM", "USB_DP", "USB_DM"))
        if not is_usb and nn in ("D+", "D-", "DP", "DM"):
            if net_name in ctx.nets:
                for p in ctx.nets[net_name]["pins"]:
                    comp = ctx.comp_lookup.get(p["component"])
                    if comp:
                        cv = (comp.get("value", "") + " " + comp.get("lib_id", "")).upper()
                        if "USB" in cv:
                            is_usb = True
                            break
        if is_usb:
            _usb_devices = [p["component"] for p in ctx.nets[net_name]["pins"]
                            if not ctx.comp_lookup.get(p["component"], {}).get("type") in (None,)]
            design_observations.append({
                "category": "usb_data",
                "net": net_name,
                "has_esd_protection": net_name in protected_nets,
                "devices": _usb_devices,
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"USB data line {net_name}",
                "description": f"USB data net {net_name} detected",
                "components": _usb_devices,
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", _usb_devices),
            })

    # 9. Crystal load capacitance
    for xtal in results.get("crystal_circuits", []):
        if "effective_load_pF" in xtal:
            design_observations.append({
                "category": "crystal",
                "component": xtal["reference"],
                "value": xtal.get("value"),
                "effective_load_pF": xtal["effective_load_pF"],
                "load_caps": xtal.get("load_caps", []),
                "in_typical_range": 4 <= xtal["effective_load_pF"] <= 30,
                "detector": "detect_design_observations",
                "rule_id": "DO-DET",
                "severity": "info",
                "confidence": "heuristic",
                "evidence_source": "topology",
                "summary": f"Crystal load cap {xtal['reference']} = {xtal['effective_load_pF']}pF",
                "description": "Crystal load capacitance observation",
                "components": [xtal["reference"]],
                "nets": [],
                "pins": [],
                "recommendation": "",
                "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
                "provenance": make_provenance("obs_topology", "heuristic", [xtal["reference"]]),
            })

    # 10. Decoupling frequency coverage per rail
    for decoup in results.get("decoupling_analysis", []):
        caps = decoup.get("capacitors", [])
        farads_list = [c.get("farads", 0) for c in caps]
        has_bulk = any(f >= 1e-6 for f in farads_list)
        has_bypass = any(10e-9 <= f <= 1e-6 for f in farads_list)
        has_hf = any(f < 10e-9 for f in farads_list)
        design_observations.append({
            "category": "decoupling_coverage",
            "rail": decoup["rail"],
            "cap_count": len(caps),
            "total_uF": decoup.get("total_capacitance_uF"),
            "has_bulk": has_bulk,
            "has_bypass": has_bypass,
            "has_high_freq": has_hf,
            "detector": "detect_design_observations",
            "rule_id": "DO-DET",
            "severity": "info",
            "confidence": "heuristic",
            "evidence_source": "topology",
            "summary": f"Decoupling coverage on {decoup['rail']}",
            "description": f"Decoupling frequency coverage for rail {decoup['rail']}",
            "components": [c["ref"] for c in caps],
            "nets": [],
            "pins": [],
            "recommendation": "",
            "report_context": {"section": "Design Observations", "impact": "", "standard_ref": ""},
            "provenance": make_provenance("obs_topology", "heuristic", [c["ref"] for c in caps]),
        })

    return design_observations


# ---------------------------------------------------------------------------
# Solder Jumper Inventory (SJ-DET)
# ---------------------------------------------------------------------------

def detect_shorted_two_pin_components(ctx: AnalysisContext) -> list[dict]:
    """SP-001: Report two-pin components with both pins on the same net.

    A resistor, capacitor, inductor or diode whose two pins land on one net
    does nothing. It is almost always a wiring mistake, and the mistake is
    invisible to ERC and DRC: the board is internally consistent, every pin is
    connected, and the netlist is legal. Only the intent is wrong.

    This condition was already being computed and thrown away.
    ``index_two_pin_components()`` (detector_helpers.py) skips these parts so
    downstream detectors do not divide by a degenerate topology, which is
    correct for those detectors but meant a shorted part vanished from the
    analysis instead of being reported. It is dropped from divider, RC,
    pull-up and termination analysis at every call site, and nothing tells the
    user why.

    Deliberate shorts are excluded rather than reported: jumpers and net ties
    exist to bridge a net, DNP parts are not fitted, and a zero-ohm link with
    both ends on one net is a net tie by another name.

    Parts with more than two pins are excluded too. ``get_two_pin_nets()``
    reads pins "1" and "2" without checking the pin count, so without a guard
    this fires on rheostat-wired potentiometers, dual-anode diode symbols, ESD
    arrays, passive packs and misclassified connectors. Unannotated references
    ("R?") are skipped because they collide with each other in the pin-net map,
    and findings are deduplicated by reference so a hierarchical sheet
    instanced n times reports once rather than n times.

    Five or more hits on one net collapse into one net-level finding (same
    rule_id, confidence ``heuristic``): on the corpus that pattern is almost
    always the net map having merged two rails, not N real shorts.

    Severity is ``warning`` rather than ``error`` deliberately. A netlist-
    building bug that over-unions two nets would surface here as a false
    positive, so the finding should prompt a look rather than block a build
    until its false-positive rate is measured across the corpus.
    """
    findings: list[dict] = []

    # Types where one net across both pins is never useful. Jumpers and net
    # ties are absent by design -- bridging is what they are for. The type
    # strings must match what classify_component() emits: it produces
    # "ferrite_bead", never bare "ferrite", so the latter silently matched
    # nothing.
    SHORTABLE = ("resistor", "capacitor", "inductor", "ferrite_bead", "diode")
    # Five or more hits on one net collapse into a single net-level finding
    # (see the end of this function).
    MASS_SHORT_THRESHOLD = 5

    # One finding per reference. A hierarchical sheet instanced more than once
    # puts the same reference in ctx.components once per instance, which would
    # otherwise emit a duplicate finding per instance.
    seen: set[str] = set()

    for comp in ctx.components:
        if comp.get("type") not in SHORTABLE:
            continue
        if not is_fitted(comp):
            continue

        ref = comp.get("reference")
        if not ref:
            continue

        # Unannotated parts share a reference ("R?", "D?"), so they collide in
        # the pin-net map and report each other's nets. Nothing useful can be
        # said about them until the schematic is annotated.
        if "?" in ref:
            continue

        # get_two_pin_nets() reads pins "1" and "2" without checking that the
        # part only HAS two pins, so any multi-pin component whose first two
        # pins share a net would fire: pots wired as rheostats (wiper tied to
        # one end), dual-anode Schottky symbols, ESD arrays, resistor and
        # capacitor packs, and connectors that the reference prefix
        # misclassifies as a passive.
        if len(ctx.ref_pins.get(ref, {})) != 2:
            continue

        n1, n2 = ctx.get_two_pin_nets(ref)
        if not n1 or not n2 or n1 != n2:
            continue

        lib_id = (comp.get("lib_id") or "").lower()
        if "nettie" in lib_id or "net_tie" in lib_id or "jumper" in lib_id:
            continue

        # A 0R link shorted to one net is a net tie spelled differently.
        parsed = ctx.parsed_values.get(ref)
        if comp.get("type") == "resistor" and parsed == 0:
            continue

        if ref in seen:
            continue
        seen.add(ref)

        value = comp.get("value") or "?"
        findings.append(make_finding(
            detector=Det.SHORTED_TWO_PIN,
            rule_id="SP-001",
            category="signal",
            severity="warning",
            confidence="deterministic",
            evidence_source="topology",
            summary=(f"{ref} ({value}) has both pins on net '{n1}' -- the "
                     f"component is shorted out and has no effect"),
            description=(
                f"{ref} is a {comp.get('type')} with pin 1 and pin 2 both "
                f"connected to '{n1}'. Current bypasses the part entirely, so "
                f"it contributes nothing to the circuit. ERC and DRC pass on "
                f"this: every pin is connected and the netlist is internally "
                f"consistent, so only intent distinguishes it from a "
                f"deliberate link. Jumpers, net ties, zero-ohm links and DNP "
                f"parts are excluded from this check."),
            components=[ref],
            nets=[n1],
            recommendation=(
                f"Confirm {ref} is meant to bridge '{n1}'. If not, one pin is "
                f"on the wrong net -- check which node it should reach."),
            net=n1,
            component_type=comp.get("type"),
            value=value,
            schema_era="v3.0",
        ))

    # Collapse mass hits per net. When the net map has merged two rails
    # (an analyzer connectivity defect) every decoupling cap
    # on the merged net reads as "shorted": the kicad-cli oracle refuted 205
    # of 243 corpus findings for exactly that reason, essentially all on nets
    # with five or more hits, while genuine shorts come one to four per net.
    # One net-level finding keeps the signal (a tripwire for the net map, or a
    # genuinely unfinished schematic) without N misleading per-part warnings.
    by_net: dict[str, list[dict]] = {}
    for f in findings:
        by_net.setdefault(f["net"], []).append(f)
    collapsed: list[dict] = []
    for net, group in by_net.items():
        if len(group) < MASS_SHORT_THRESHOLD:
            collapsed.extend(group)
            continue
        refs = [f["components"][0] for f in group]
        collapsed.append(make_finding(
            detector=Det.SHORTED_TWO_PIN,
            rule_id="SP-001",
            category="signal",
            severity="warning",
            confidence="heuristic",
            evidence_source="topology",
            summary=(f"{len(group)} two-pin components have both pins on net "
                     f"'{net}' ({refs[0]} .. {refs[-1]}) -- mass short or "
                     f"net-map problem"),
            description=(
                f"{len(group)} two-pin parts ({', '.join(refs)}) each have pin "
                f"1 and pin 2 on '{net}'. Either the schematic is unfinished "
                f"(parts placed but not yet wired to their second node) or "
                f"the extracted net map has merged two rails -- typically a "
                f"power rail and ground -- so every decoupling capacitor "
                f"between them reads as shorted. In the second case the "
                f"other net-based findings on this net are suspect too."),
            components=refs,
            nets=[net],
            recommendation=(
                f"Check '{net}' in KiCad first: if it carries both a supply "
                f"and ground, or far more pins than expected, the net map is "
                f"wrong and the parts are fine (report the board). Otherwise "
                f"wire each listed part to its second node."),
            net=net,
            component_count=len(group),
            schema_era="v3.0",
        ))

    return collapsed


def _either_or_zero_ohm_links(ctx: AnalysisContext, ref_pins: dict[str, list[tuple[str, str]]]) -> set[str]:
    """The fitted 0 ohm parts of a choice: on a net that is not ground itself, one leads to ground and
    another to a net that is not ground. Both fitted would ground that other net (short it, when it is a
    supply under whatever name), so the drawing does not say which of them conducts. The links on a
    ground net (a strap to ground beside a GND-AGND link) are no such choice, nor are two that lead to
    nets that are not ground."""
    to_ground: dict[str, set[str]] = {}
    to_other: dict[str, set[str]] = {}
    for comp in ctx.components:
        ref = comp.get("reference")
        pins = set(ref_pins.get(ref, []))
        nets = {net for _, net in pins}
        if len(nets) != 2 or not is_fitted(comp):
            continue
        if comp.get("type") == "jumper":
            names = (comp.get("value") or "", comp.get("lib_id") or "", comp.get("footprint") or "", len(pins))
            zero_ohm = (classify_jumper_default_state(*names) == "bridged"
                        and classify_jumper_default_state(*names, fitted=False) != "bridged")
        else:
            zero_ohm = comp.get("type") == "resistor" and ctx.parsed_values.get(ref) == 0
        if not zero_ohm:
            continue
        for net in nets:
            if ctx.is_ground(net):
                continue
            far = next(n for n in nets if n != net)
            (to_ground if ctx.is_ground(far) else to_other).setdefault(net, set()).add(ref)
    return {ref for net in to_ground.keys() & to_other.keys() for ref in to_ground[net] | to_other[net]}


def detect_solder_jumpers(ctx: AnalysisContext) -> list[dict]:
    """Enumerate every solder jumper in the design and report its default state.

    Emits one INFO finding per jumper so downstream rules and LLM reviewers
    can tell at a glance whether a net is bridged-by-default (works without
    any user action) or open-by-default (requires soldering to function).
    KiCad encodes this in the library symbol and footprint name — e.g.
    ``Jumper:SolderJumper_2_Bridged`` with footprint
    ``SolderJumper-2_P1.3mm_Bridged_*`` is closed until the bridge is
    scored, while ``Jumper:Jumper_2_Open`` with ``*_Open_*`` is a pair of
    pads that must be soldered.

    The finding records the two nets the jumper straddles and which of
    them (if any) look like power rails by name. Rule ID ``SJ-DET``.
    """
    findings: list[dict] = []
    nets = ctx.nets or {}

    # Build ref → [(pin_number, net_name)] map from the nets side so we
    # handle implicit power-symbol nets (+3.3V, GND) the same as ordinary
    # wired nets.
    ref_pins: dict[str, list[tuple[str, str]]] = {}
    for net_name, net_info in nets.items():
        if not isinstance(net_info, dict):
            continue
        for pin in net_info.get("pins", []) or []:
            ref = pin.get("component") or pin.get("ref")
            pnum = pin.get("pin_number") or pin.get("pin") or ""
            if ref:
                ref_pins.setdefault(ref, []).append((str(pnum), net_name))

    either_or = _either_or_zero_ohm_links(ctx, ref_pins)
    for comp in ctx.components:
        if comp.get("type") != "jumper" and comp.get("category") != "jumper":
            continue
        ref = comp.get("reference")
        if not ref:
            continue
        value = comp.get("value", "") or ""
        lib_id = comp.get("lib_id", "") or ""
        footprint = comp.get("footprint", "") or ""
        # A 2-pin jumper is the common case; 3-pin selector jumpers exist
        # but carry multiple bridge variants (Bridged12, Bridged23). We
        # report them but don't attempt per-pin state inference here.
        pins = sorted(set(ref_pins.get(ref, [])))
        state = classify_jumper_default_state(value, lib_id, footprint, len(pins),
                                              fitted=is_fitted(comp) and ref not in either_or)
        net_list = []
        for pnum, net in pins:
            if net and net not in net_list:
                net_list.append(net)

        power_nets = [n for n in net_list if is_power_net_name(n, None) and n not in ctx.pin_guarded_signals]
        ground_nets = [n for n in net_list if ctx.is_ground(n)]

        if state == "bridged":
            severity = "info"
            if len(net_list) >= 2:
                summary = (f"{ref} ({value or lib_id}) — closed by default, "
                           f"connecting {' ↔ '.join(net_list[:2])}")
            else:
                summary = f"{ref} ({value or lib_id}) — closed by default"
            recommendation = ("Bridged solder jumper conducts without user "
                              "action. Scoring/cutting the bridge isolates "
                              "the two nets. Treat as a normal connection "
                              "unless the design-intent note says otherwise.")
            impact = "Connection is live out of the box; no user action required."
        elif state == "open":
            severity = "warning" if power_nets or ground_nets else "info"
            summary = (f"{ref} ({value or lib_id}) — open by default"
                       + (f", between {' ↔ '.join(net_list[:2])}" if len(net_list) >= 2 else ""))
            recommendation = ("Open solder jumper is non-conducting until "
                              "the pads are soldered. If either side is a "
                              "power rail or required signal, the board "
                              "won't function without the solder step.")
            impact = ("Connection requires soldering; board won't pass "
                      "bring-up if left unpopulated."
                      if power_nets or ground_nets else
                      "Optional / configuration jumper.")
        elif state == "switchable":
            severity = "info"
            summary = (f"{ref} ({value or lib_id}) — physical shunt (state "
                       "set at assembly/board-bring-up)")
            recommendation = ("Shunt-block configuration — actual conduction "
                              "depends on whether the shunt is installed.")
            impact = "Runtime-configurable; state not visible in schematic."
        else:
            severity = "info"
            summary = (f"{ref} ({value or lib_id}) — jumper with unknown "
                       "default state")
            recommendation = ("Unable to determine default conduction from "
                              "symbol/footprint. Inspect manually.")
            impact = ""

        findings.append({
            "detector": "detect_solder_jumpers",
            "rule_id": "SJ-DET",
            "severity": severity,
            "confidence": "deterministic",
            "evidence_source": "symbol_footprint",
            "category": "topology",
            "summary": summary,
            "reference": ref,
            "value": value,
            "lib_id": lib_id,
            "footprint": footprint,
            "default_state": state,
            "nets": net_list,
            "power_nets": power_nets,
            "ground_nets": ground_nets,
            "pin_count": len(pins),
            "components": [ref],
            "pins": [f"{ref}.{pn}" for pn, _ in pins],
            "recommendation": recommendation,
            "report_context": {
                "section": "Solder Jumpers",
                "impact": impact,
                "standard_ref": "",
            },
            "provenance": make_provenance("sj_symbol_footprint", "deterministic", [ref]),
        })

    return findings


# ---------------------------------------------------------------------------
# Rail source audit (RS-001 / RS-002)
# ---------------------------------------------------------------------------

_SWITCH_INPUT_PINS = frozenset({"VIN", "IN", "INPUT", "VI"})
_SWITCH_OUTPUT_PINS = frozenset({"VOUT", "OUT", "OUTPUT", "VO"})
# A power mux's pins on its power path: the output side, and the LTC4417's VS1-VS3 (the external
# FETs' common-source pins, which some symbols type as outputs). Its status pins (ST, ILIM, PG)
# are ordinary outputs.
_MUX_POWER_PATH_PINS = _SWITCH_OUTPUT_PINS | {"VS"}
# Debug connector symbols (by library name or Value) whose VCC / VDD pin is the target-voltage sense.
_DEBUG_SYMBOL = re.compile(r"JTAG|SWD|CORTEX[_-]?DEBUG|FTSH|TAG[_-]?CONNECT|STDC14", re.I)


def _debug_target_reference(comp: dict, pin_name: str) -> bool:
    """True for a debug connector's target-reference pin: the probe senses the rail there, it
    does not feed it."""
    name = pin_name.strip().upper()
    if name == "VTREF":
        return True
    return name in ("VCC", "VDD") and bool(
        _DEBUG_SYMBOL.search(f"{comp.get('lib_id') or ''} {comp.get('value') or ''}"))


def _leaves_sheet(ctx: AnalysisContext, net: str) -> bool:
    """*net* leaves a sub-sheet that was read alone, by a global label or the sheet's own
    hierarchical label.

    A hierarchical label named /<sheet path>/NAME is the port of a sheet below this one, not
    an entry from above; it does not count, also when that sheet's file is missing."""
    return ctx.standalone_sheet and any(
        lbl.get("type") == "global_label"
        or (lbl.get("type") == "hierarchical_label" and not lbl["name"].startswith("/"))
        for lbl in ctx.nets.get(net, {}).get("labels") or [])


def _pchannel_switch_pins(ctx: AnalysisContext, transistor_circuits: list[dict]) -> list[tuple[str, str]]:
    """(source net, drain net) of each P-channel MOSFET high-side switch: its drain rail is
    fed from its source rail.

    Only a gate driven by a logic output or pulled up to the source counts. A gate tied to
    ground or a rail, pulled toward ground by a resistor, or driven by a controller's GATE
    pin belongs to a reverse-polarity, ideal-diode or power-path FET, whose drain is
    usually the input; so is a drain that is USB bus power (named VBUS, or on an IC's VBUS
    pin), as in the Arduino USB / VIN selector. A gate driven by a power mux is the mux's
    backup path, which also feeds the source rail from the drain.
    """
    def letters(pin: dict) -> str:
        return re.sub(r"[^A-Z]", "", (pin.get("pin_name") or "").upper())

    def part_type(pin: dict) -> str | None:
        return ctx.comp_lookup.get(pin.get("component"), {}).get("type")

    def pulled_to_ground(pin: dict, gate: str) -> bool:
        if part_type(pin) != "resistor":
            return False
        n1, n2 = ctx.get_two_pin_nets(pin.get("component"))
        return ctx.is_ground(n2 if n1 == gate else n1)

    pairs = []
    for tc in transistor_circuits:
        if tc.get("type") != "mosfet" or not tc.get("is_pchannel"):
            continue
        src, drn, gate = tc.get("source_net"), tc.get("drain_net"), tc.get("gate_net")
        if (not (src and drn and gate) or len({src, drn, gate}) < 3 or ctx.is_ground(src)
                or ctx.is_ground(gate) or ctx.is_power_net(gate)):
            continue
        if net_leaf(drn).upper() == "VBUS" or any(
                part_type(p) == "ic" and letters(p) == "VBUS"
                for p in ctx.nets.get(drn, {}).get("pins", [])):
            continue
        gate_pins = [p for p in ctx.nets.get(gate, {}).get("pins", [])
                     if p.get("component") != tc["reference"]]
        if any((part_type(p) == "ic" and letters(p).startswith("GATE")) or pulled_to_ground(p, gate)
               for p in gate_pins):
            continue
        pairs.append((src, drn))
        # A power mux's status pin on the gate makes this the backup path of an ORing circuit
        # (LM66100 SLVSEZ8A, 9.2.3 "ORing with Discrete MOSFET"): the FET conducts from its
        # drain supply to the source, the mux output.
        if any(part_type(p) == "ic" and is_power_mux_part(
                   ctx.comp_lookup[p["component"]].get("value", ""),
                   symbol_name(ctx.comp_lookup[p["component"]].get("lib_id", "")),
                   ctx.comp_lookup[p["component"]].get("mpn") or "")
               for p in gate_pins):
            pairs.append((drn, src))
    return pairs


def audit_rail_sources(ctx: AnalysisContext,
                       power_regulators: list[dict] | None = None,
                       solder_jumpers: list[dict] | None = None,
                       bridge_facts=None,
                       transistor_circuits: list[dict] | None = None) -> list[dict]:
    """Audit every power-classified net for a declared source.

    A rail with no `power_out` pin, no `PWR_FLAG` / `#FLG`, no IC or
    reference-diode output pin, and no regulator output mapping is
    source-less on paper. The solder-jumper
    aware trace: a bridged-by-default jumper joins two nets electrically;
    if the other side has a source, the audited rail is sourced via the
    jumper (INFO). A rail reached only through an *open* jumper is an
    error — the board won't power up until the user closes the jumper —
    unless a supply may enter the rail another way (``_supply_enters``,
    ``_fed_through``): then it is RS-001, which names the jumper.

    Rule tiers:
      RS-001  rail has no source path at all                    severity=warning
      RS-002  only source path is through an open jumper        severity=error
              (board needs a solder action to function)
      info    sourced directly OR via a bridged jumper         (recorded for audit)
    """
    findings: list[dict] = []
    nets = ctx.nets or {}

    # Regulator output nets (from the regulator detector) are sources
    # even when the regulator symbol uses power_in on its OUT pin.
    reg_output_nets: set[str] = set()
    switch_nodes = {reg["sw_net"] for reg in (power_regulators or []) if reg.get("sw_net")}
    for reg in (power_regulators or []):
        out = reg.get("output_rail") or reg.get("vout_net")
        if out:
            reg_output_nets.add(out)
        # a regulator drives its own switch node
        if reg.get("sw_net"):
            reg_output_nets.add(reg["sw_net"])

    # Build a quick map of net → list of (neighbour, state, jumper_ref) tuples
    # for solder jumpers that straddle the net.
    ref_pins = build_ref_pins(nets)
    if bridge_facts is None:
        bridge_facts = build_bridge_facts(
            ctx.components or [], ref_pins, solder_jumpers)
    jumper_bridges: dict[str, list[tuple[str, str, str]]] = {}
    for fact in bridge_facts.jumpers:
        state = fact.default_state
        nets_straddled = fact.nets
        # Only 2-net jumpers (standard SolderJumper_2_Bridged / _Open) are
        # amenable to one-hop traversal. 3-pin selector jumpers (e.g.
        # SolderJumper_3_Bridged12 / _Bridged23) encode the actual shorted
        # pair in the footprint suffix — picking any two of the three nets
        # would misidentify which are bridged. Skip until per-pin state
        # resolution is available.
        if len(nets_straddled) != 2 or state not in ("bridged", "open"):
            continue
        a, b = nets_straddled[0], nets_straddled[1]
        jumper_bridges.setdefault(a, []).append((b, state, fact.ref))
        jumper_bridges.setdefault(b, []).append((a, state, fact.ref))

    # A net tie joins its nets into one conductor: a rail tied to a sourced net is sourced.
    ties = tie_conductors(bridge_facts)

    def _has_direct_source(net_info: dict, net_name: str, output_pins: bool = True) -> bool:
        # Direct power_out pin anywhere on the net, OR an explicit PWR_FLAG
        # tied to it, OR an IC or reference-diode output pin on it, OR the
        # rail is a regulator output.
        # NOTE: #PWR symbols are KiCad power port instances; they appear as
        # power_in in the analyzer and are NOT treated as sources here.
        # output_pins=False: only power sources count (the far side of an open jumper).
        rail_named = is_power_net_name(net_name, None) and net_name not in ctx.pin_guarded_signals
        if net_info.get("has_pwr_flag"):
            return True
        for p in net_info.get("pins", []):
            comp = p.get("component") or ""
            if p.get("pin_type") == "power_out" and comp not in mux_refs:
                return True
            if comp.startswith("#FLG"):
                return True
            # An IC or reference-diode output drives the net (a reference, a charge pump,
            # a regulator whose symbol types its output as output). A load switch's
            # output, or a power mux's power-path pin, is sourced only when its input is (below).
            if (output_pins and p.get("pin_type") == "output"
                    and (comp not in switch_refs
                         or (comp in mux_refs and (p.get("pin_name") or "").upper().rstrip("0123456789_")
                             not in _MUX_POWER_PATH_PINS))
                    and (ctx.comp_lookup.get(comp) or {}).get("type") in ("ic", "diode")
                    and not _SUPPLY_INPUT_PIN.fullmatch(
                        re.sub(r"[^0-9A-Z]", "", str(p.get("pin_name") or "").upper()))
                    and not (rail_named and _strap_output_pin(p.get("pin_name")))
                    and not (rail_named
                             and any(t in _DATA_OUTPUT_PIN for t in _pin_name_tokens(p.get("pin_name")))
                             and any(q.get("pin_type") == "power_in"
                                     and not (q.get("component") or "").startswith("#")
                                     for q in net_info.get("pins", [])))):
                return True
        return net_name in reg_output_nets or net_name in switch_output_nets

    # A load or USB power switch, or a P-channel high-side switch, passes its input
    # rail on: its output net is sourced when its input conductor is. Chains of
    # switches settle in a few passes.
    switch_pins: list[tuple[str, str]] = []  # (input net, output net)
    switch_refs = {c["reference"] for c in ctx.components
                   if c.get("type") == "ic"
                   and is_load_switch_part(c.get("value", ""), symbol_name(c.get("lib_id", "")),
                                           c.get("mpn") or "")}
    # A power multiplexer or ideal diode passes a powered input on: its output pin, often typed
    # power_out, sources the rail only when one of its inputs is sourced. A mux whose symbol names
    # no input the audit reads (1N1 for IN1) keeps the plain reading (below).
    mux_refs = {c["reference"] for c in ctx.components
                if c.get("type") == "ic"
                and is_power_mux_part(c.get("value", ""), symbol_name(c.get("lib_id", "")),
                                      c.get("mpn") or "")}
    switch_refs |= mux_refs
    if switch_refs:
        # (net, channel): a dual switch numbers its channels (VIN1 -> VOUT1, VIN2 -> VOUT2);
        # an unnumbered side pairs with every channel.
        by_ref: dict[str, dict[str, set[tuple[str, str]]]] = {}
        for net_name, net_info in nets.items():
            for p in net_info.get("pins", []):
                if p.get("component") in switch_refs:
                    name = (p.get("pin_name") or "").upper()
                    base = name.rstrip("0123456789_")
                    channel = name[len(base):].lstrip("_")
                    side = ("in" if base in _SWITCH_INPUT_PINS
                            or (base == "V" and p["component"] in mux_refs)  # LTC4417 V1-V3
                            else "out" if base in _SWITCH_OUTPUT_PINS else None)
                    if side:
                        by_ref.setdefault(p["component"], {"in": set(), "out": set()})[side].add(
                            (net_name, channel))
        unread = {r for r in mux_refs if not by_ref.get(r, {}).get("in")}
        mux_refs -= unread
        switch_refs -= unread
        for sides in by_ref.values():
            switch_pins += sorted({(i, o) for i, ci in sides["in"] for o, co in sides["out"]
                                   if not (ci and co and ci != co)})
    switch_pins += _pchannel_switch_pins(ctx, transistor_circuits or [])
    switch_output_nets: set[str] = set()

    def _input_sourced(in_net: str) -> bool:
        # The switch input is sourced directly, through a net tie, or across a
        # bridged-by-default jumper (RS-003 territory: functional out of the box).
        conductor = conductor_of(ties, in_net)
        if any(_has_direct_source(nets.get(n, {}), n) for n in conductor):
            return True
        return any(state == "bridged"
                   and any(_has_direct_source(nets.get(m, {}), m) for m in conductor_of(ties, nb))
                   for n in conductor for nb, state, _ in jumper_bridges.get(n, []))

    for _ in range(len(switch_pins)):
        grew = False
        for in_net, out_net in switch_pins:
            if out_net not in switch_output_nets and _input_sourced(in_net):
                switch_output_nets.add(out_net)
                grew = True
        if not grew:
            break

    def _power_rail(net_name: str, net_info: dict) -> bool:
        # "Power rail" = named like a rail and not a divider tap, OR has a power_in pin on it
        # that is not a bootstrap supply pin (a BST net is fed by its capacitor, the switch
        # node it returns to by the part's own switch, never a source).
        # A reference node (VREF, 2V5_REF) is a rail only when an output drives it, and
        # then it is sourced: either way it has nothing to report, unless an IC takes
        # its supply from it.
        if net_name.startswith("__unnamed_") or (
                _is_reference_net_name(net_name)
                and not any(_ic_supply_pin(p, (ctx.comp_lookup.get(p.get("component")) or {}).get("type"))
                            for p in net_info.get("pins", []))):
            return False
        if is_power_net_name(net_name, None) and net_name not in ctx.pin_guarded_signals:
            return not _divider_tap_net(ctx, net_name, net_info)
        return any(p.get("pin_type") == "power_in"
                   and not _is_bootstrap_supply_pin(ctx, p.get("component") or "", net_name,
                                                    p.get("pin_name") or "")
                   for p in net_info.get("pins", []))

    def _part(pin: dict) -> dict:
        return ctx.comp_lookup.get(pin.get("component")) or {}

    def _power_symbol_pin(pin: dict) -> bool:
        return (pin.get("component") or "").startswith("#") or _part(pin).get("type") == "power_symbol"

    def _supply_enters(members: tuple[str, ...], rail: tuple[str, ...]) -> bool:
        # A fitted connector or battery on *members*, the rail's own nets or those behind a part on
        # it. In a sub-sheet read alone also a power symbol (not one of KiCad's local ones) or a label
        # that leaves the sheet: the source may be on a sheet that was not read. A debug probe's
        # target-reference pin is not an entry on a rail that powers on-board parts: there it only
        # senses the rail.
        pins = [p for n in members for p in nets.get(n, {}).get("pins", [])]
        loaded = any(p.get("pin_type") == "power_in" and not _power_symbol_pin(p)
                     and _part(p).get("type") not in ("connector", "battery")
                     for n in rail for p in nets.get(n, {}).get("pins", []))
        if any(_part(p).get("type") in ("connector", "battery") and is_fitted(_part(p))
               and not (loaded and _debug_target_reference(_part(p), p.get("pin_name") or "")) for p in pins):
            return True
        return ctx.standalone_sheet and (
            any(_power_symbol_pin(p) and _part(p).get("_power_scope") != "local" for p in pins)
            or any(_leaves_sheet(ctx, n) for n in members))

    def _fed_through(ref: str, conductor: tuple[str, ...]) -> bool:
        # A fitted fuse, ferrite, inductor, resistor of up to 1 ohm, closed jumper or transistor
        # channel from a sourced net or one where a supply enters. A fuse, resistor or jumper on more
        # than two nets (an array, a mistyped part) does not say which of them it joins. A converter's
        # switch node feeds nothing here: the rail feeds its inductor.
        comp = ctx.comp_lookup.get(ref) or {}
        if not is_fitted(comp):
            return False
        fact = bridge_facts.by_ref.get(ref)
        if comp.get("type") == "transistor":
            far = {n for m in conductor for n in _transistor_channel_nets(ctx, ref, m, ref_pins)
                   if not _switched_load(m, n)}
        elif fact is not None and (fact.kind in ("inductor", "ferrite_bead")
                                   or (len(fact.nets) == 2 and (
                                       fact.kind == "fuse"
                                       or (fact.kind == "jumper" and fact.default_state == "bridged")
                                       or (fact.kind == "resistor" and fact.resistance is not None
                                           and fact.resistance <= 1.0)))):
            far = set(fact.nets)
        else:
            return False
        behind = [conductor_of(ties, n) for n in far - set(conductor) - switch_nodes if not ctx.is_ground(n)]
        return any(_supply_enters(members, conductor)
                   or any(_has_direct_source(nets.get(n, {}), n, output_pins=False) for n in members)
                   for members in behind)

    def _switched_load(rail: str, net: str) -> bool:
        # *net*, behind a transistor on *rail*, takes its current from the rail: the output of a
        # P-channel high-side switch, or a node that a transistor also joins to ground (a half bridge).
        if (rail, net) in switch_pins and (net, rail) not in switch_pins:
            return True
        return any(ctx.is_ground(n) for ref in {p.get("component") or "" for p in nets.get(net, {}).get("pins", [])}
                   for n in _transistor_channel_nets(ctx, ref, net, ref_pins))

    for net_name, net_info in nets.items():
        if not _power_rail(net_name, net_info):
            continue
        if ctx.is_ground(net_name) or is_earth_name(net_name):
            continue  # ground handled elsewhere; earth has no source to declare
        conductor = conductor_of(ties, net_name)
        if any(_has_direct_source(nets.get(n, {}), n) for n in conductor):
            continue  # sourced directly or through a net tie, nothing to report

        # No direct source. Trace one hop through jumpers.
        jumper_paths = [j for n in conductor for j in jumper_bridges.get(n, [])]
        bridged_sources: list[tuple[str, str]] = []   # (neighbour, jumper_ref)
        open_sources: list[tuple[str, str]] = []
        for neighbour, state, jref in jumper_paths:
            neighbour_info = nets.get(neighbour, {})
            if not neighbour_info:
                continue
            # An open jumper is reported as the rail's missing supply path only when a
            # power source lies behind it: a logic or signal output there is no supply.
            if any(_has_direct_source(nets.get(n, {}), n, output_pins=state == "bridged")
                   for n in conductor_of(ties, neighbour)):
                if state == "bridged":
                    bridged_sources.append((neighbour, jref))
                else:  # open
                    open_sources.append((neighbour, jref))

        if bridged_sources:
            # Rail has an upstream source via a closed-by-default jumper.
            # That's functional out of the box; record it as info.
            # RS-001 is reserved for "no source at all" (warning). Sourcing
            # via a bridged jumper gets its own rule_id RS-003 (info) so
            # reviewers and CI gates can filter the two cases independently.
            # Only solder jumpers reach this branch; ferrite beads are not
            # traced here.
            neighbours = ", ".join(f"{n} via {j}" for n, j in bridged_sources)
            findings.append({
                "detector": "audit_rail_sources",
                "rule_id": "RS-003",
                "severity": "info",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "category": "power",
                "summary": (f"{net_name} sourced via bridged solder jumper "
                            f"({neighbours})"),
                "description": (f"Net {net_name} has no direct power_out "
                                f"pin or PWR_FLAG, but reaches a sourced "
                                f"net through a bridged-by-default solder "
                                f"jumper. Functional out of the box; "
                                f"consider adding a PWR_FLAG so the rail "
                                f"is explicit in the schematic."),
                "components": [j for _, j in bridged_sources],
                "nets": [net_name] + [n for n, _ in bridged_sources],
                "pins": [],
                "source_path": "bridged_jumper",
                "bridged_neighbours": [n for n, _ in bridged_sources],
                "recommendation": (
                    "Optional: add a PWR_FLAG on this rail to declare it "
                    "explicitly. No functional change required — the "
                    "bridged jumper already provides the source."),
                "report_context": {
                    "section": "Power — Rail Sources",
                    "impact": ("Rail functions without user action; "
                               "dependent on bridged jumper."),
                    "standard_ref": "",
                },
                "provenance": make_provenance("rs_rail_audit", "deterministic", [j for _, j in bridged_sources]),
            })
            continue

        # A supply that enters on the rail, or behind a series part or transistor on it, makes an
        # open jumper only an alternative source (RS-001 names it).
        cleared_open: list[tuple[str, str]] = []
        if open_sources and (_supply_enters(conductor, conductor) or any(
                _fed_through(p.get("component") or "", conductor)
                for n in conductor for p in nets.get(n, {}).get("pins", []))):
            cleared_open, open_sources = open_sources, []

        if open_sources:
            neighbours = ", ".join(f"{n} via {j}" for n, j in open_sources)
            findings.append({
                "detector": "audit_rail_sources",
                "rule_id": "RS-002",
                "severity": "error",
                "confidence": "deterministic",
                "evidence_source": "topology",
                "category": "power",
                "summary": (f"{net_name} has no source unless user solders "
                            f"a jumper ({neighbours})"),
                "description": (f"Net {net_name} has no power_out pin and "
                                f"no PWR_FLAG; the only potential source "
                                f"lies across an OPEN-by-default solder "
                                f"jumper. Board will not power up on this "
                                f"rail until the user solders the jumper "
                                f"pads."),
                "components": [j for _, j in open_sources],
                "nets": [net_name] + [n for n, _ in open_sources],
                "pins": [],
                "source_path": "open_jumper",
                "open_neighbours": [n for n, _ in open_sources],
                "recommendation": (
                    "Confirm that leaving this jumper open is the intended "
                    "factory-default. If the rail should be live out of "
                    "the box, swap the jumper symbol/footprint to a "
                    "bridged variant or add a direct connection."),
                "report_context": {
                    "section": "Power — Rail Sources",
                    "impact": ("Board will not function on this rail until "
                               "user closes the solder jumper."),
                    "standard_ref": "",
                },
                "provenance": make_provenance("rs_rail_audit", "deterministic", [j for _, j in open_sources]),
            })
            continue

        # No source at all — direct or through any jumper.
        power_in_pins = [p.get("component", "") + "." + p.get("pin_number", "")
                         for p in net_info.get("pins", [])
                         if p.get("pin_type") == "power_in"]
        # A power symbol's hidden pin is not a load, and a bootstrap pin is
        # fed by its own capacitor, not the rail.
        part_power_in = [p for p in net_info.get("pins", [])
                         if p.get("pin_type") == "power_in" and not _power_symbol_pin(p)]
        if any(not _is_bootstrap_supply_pin(ctx, p.get("component") or "", net_name,
                                            p.get("pin_name") or "")
               for p in part_power_in):
            rs_confidence = "deterministic"
            rs_load = "carries power_in pins"
        elif part_power_in:
            rs_confidence = "heuristic"
            rs_load = ("is named like a power rail (its only power_in pins "
                       "are bootstrap pins)")
        elif power_in_pins:
            rs_confidence = "heuristic"
            rs_load = "carries only power-symbol pins (no part's power input)"
        else:
            # Admitted by its name alone (is_power_net_name): no pin on it
            # is power_in, so whether it needs a source is a guess.
            rs_confidence = "heuristic"
            rs_load = "is named like a power rail (no power_in pin on it)"
        findings.append({
            "detector": "audit_rail_sources",
            "rule_id": "RS-001",
            "severity": "warning",
            "confidence": rs_confidence,
            "evidence_source": "topology",
            "category": "power",
            "summary": f"{net_name} has no declared source",
            "description": (f"Net {net_name} {rs_load} but has "
                            "no power_out pin, no PWR_FLAG, no regulator "
                            "output mapping, and no bridged solder jumper "
                            "path to a sourced net."
                            + (" None of the nets joined to it by a net tie ("
                               + ", ".join(n for n in conductor if n != net_name)
                               + ") has one either." if len(conductor) > 1 else "")
                            + ((" Open solder jumpers also reach a source ("
                                if len({j for _, j in cleared_open}) > 1
                                else " An open solder jumper also reaches a source (")
                               + ", ".join(f"{n} via {j}" for n, j in cleared_open)
                               + "); if nothing else supplies this net, "
                               + ("one of these jumpers" if len({j for _, j in cleared_open}) > 1
                                  else "the jumper")
                               + " must be closed." if cleared_open else "")),
            "components": [],
            "nets": [net_name],
            "pins": power_in_pins[:10],
            "source_path": "none",
            "recommendation": (
                "Add a PWR_FLAG to declare the rail as externally powered "
                "(e.g. from a connector) or trace the rail back to a "
                "regulator output. If the source lives on another sheet, "
                "promote the net name to a global label."),
            "report_context": {
                "section": "Power — Rail Sources",
                "impact": ("Rail has no source visible to the analyser; "
                           "likely a wiring gap or missing PWR_FLAG."),
                "standard_ref": "",
            },
            "provenance": make_provenance("rs_rail_audit", rs_confidence, []),
            "schema_era": "v3.0",
        })

    return findings


# ---------------------------------------------------------------------------
# Global label aliases (LB-001)
# ---------------------------------------------------------------------------

def detect_label_aliases(ctx: AnalysisContext) -> list[dict]:
    """Flag nets carrying two or more distinct global / hierarchical labels.

    KiCad happily lets you place both ``SLS1`` and ``RS1P`` on the same
    physical wire. The net-name resolution picks one, but the other is
    still 'real' in the sense that a human reading the schematic sees
    both — and a future refactor that renames one silently decouples
    them. Severity stays INFO because it's a maintainability risk, not
    a functional defect.

    Reads ``nets[name].labels`` populated by ``build_net_map`` — each entry
    is ``{name, type}`` where ``type`` is one of
    ``global_label / hierarchical_label / label / directive_label``.

    Nets whose labels have the same names and types and are drawn in the same sheet
    files are one finding that lists them all: the nets of a sheet used several times,
    and nets that join the same ports of several sheet symbols.
    """
    findings: list[dict] = []
    drawn: dict[frozenset, list[str]] = {}  # the labels of a net, as drawn -> its nets
    nets = ctx.nets or {}
    for net_name, net_info in nets.items():
        applied = net_info.get("labels") or []
        # Only global and hierarchical labels cross sheets — local labels
        # are by design wire-scoped and not aliased outside their sheet.
        cross_sheet = [lbl for lbl in applied
                       if lbl.get("type") in
                           ("global_label", "hierarchical_label")]
        # A label reached through several sheet instances carries one
        # instance-qualified name per instance; the alias is the drawn name.
        names = sorted({str(lbl.get("_bare_name") or lbl.get("name", ""))
                        for lbl in cross_sheet if lbl.get("name")})
        if len(names) < 2:
            continue
        # Skip power-rail aliases: labels on GND / VCC / +3.3V / etc. are
        # almost always documentation tags for subnodes of the power net
        # (e.g. Kelvin-shunt returns labelled at the star point), not
        # namespace collisions. The LB-001 rule targets *maintainability*
        # risk — renaming a power rail label is a deliberate act, not a
        # silent decoupling. If the user genuinely needs to audit
        # power-net label entropy, a separate rule (LB-002) could be
        # added later; for now we treat this as noise.
        if ((is_power_net_name(net_name, None) and net_name not in ctx.pin_guarded_signals)
                or ctx.is_ground(net_name)):
            continue
        placed = frozenset((str(lbl.get("_bare_name") or lbl["name"]), lbl["type"],
                            frozenset(lbl.get("_sheet_name") or ()))
                           for lbl in cross_sheet if lbl.get("name"))
        drawn.setdefault(placed, []).append(net_name)
    for placed, on_nets in drawn.items():
        names = sorted({name for name, _type, _files in placed})
        # The net sort_findings lists first, so the text and the finding_id name one net
        # whatever the order of the sheet instances.
        net_name = min(on_nets)
        more = len(on_nets) - 1
        others = f" and {more} more net{'s' if more > 1 else ''}" if more else ""
        findings.append({
            "detector": "detect_label_aliases",
            "rule_id": "LB-001",
            "severity": "info",
            "confidence": "deterministic",
            "evidence_source": "topology",
            "category": "labels",
            "summary": (f"Net {net_name}{others} {'have' if more else 'has'} multiple global/hierarchical "
                        f"labels: {', '.join(names)}"),
            "description": (f"Net {net_name!r}{others} {'are each' if more else 'is'} labelled with multiple "
                            f"names: {', '.join(names)}. KiCad treats {'each' if more else 'this'} "
                            f"as one electrical net, but a future refactor "
                            f"that renames one label without the other "
                            f"silently decouples the two halves."),
            "components": [],
            "nets": on_nets,
            "pins": [],
            "aliases": names,
            "label_count": len({(name, kind) for name, kind, _files in placed}),
            "recommendation": (
                "Pick the canonical name and remove the other labels, OR "
                "document the alias intentionally (e.g. an expressly named "
                "test point). If this is a cross-sheet connection via both "
                "global and hierarchical labels, prefer one or the other "
                "style consistently."),
            "report_context": {
                "section": "Labels",
                "impact": "Maintainability — silent alias across future edits.",
                "standard_ref": "",
            },
            "provenance": make_provenance("lb_multi_label", "deterministic", []),
        })
    return findings


# ---------------------------------------------------------------------------
# IC power pin DC path audit (PP-001)
# ---------------------------------------------------------------------------

# Module-internal LDO rail names — these nets are fed from an internal LDO
# inside the IC and only need external decoupling, not an external DC source.
# Demote PP-001 from error to info for these (KSZ8041, STM32 internal regs,
# Atmel internal cores, etc.).
_MODULE_INTERNAL_RAIL_PATTERNS = (
    'VDDPLL',                # PLL-domain internal rail (KSZ8041, STM32, ATmega)
    'VDDA_INT', 'VDDAINT',   # analog-domain internal core (Atmel, NXP)
    'VDDCORE', 'VDD_CORE',   # core-voltage internal rail (NXP LPC, Renesas)
    'VDDIO_INT', 'VDDPHY',   # PHY/IO-domain internal (Ethernet PHYs)
    'VCAP',                  # STM32 internal-regulator cap pin
    'VDDREG',                # internal regulator output (decoupling only)
)


def _is_module_internal_rail(net_name: str) -> bool:
    """True if the net name matches a known module-internal LDO rail pattern.
    These nets are driven by an internal regulator and only require external
    decoupling — they should NOT be flagged as missing-DC-source by PP-001.
    """
    if not net_name:
        return False
    base = net_name.upper().lstrip('/').lstrip('+')
    return any(base.startswith(pat) for pat in _MODULE_INTERNAL_RAIL_PATTERNS)


# Pin names of an IC's own internal-regulator output (STM32 VCAP_1, ST25R3916 VDD_DR,
# MPR121 VREG, SAM VDDCORE): the IC drives the pin and it needs only its decoupling
# capacitor. VREG_IN / VREGIN / VREG_VIN / VREG_AVDD are the regulator's supply inputs.
# The other names, each a regulator output or bypass-only pin in its datasheet's pin table:
#   VDDCR     LAN8720A DS00002165C, Table 2-7 p.11 ("supplied by the on-chip regulator")
#   DCOUPL    CC1101 SWRS061I, Table 19 p.21 ("digital power supply output for decoupling")
#   DCPL      CC1120 SWRS112H, pin table §3.2 p.6 (DCPL, DCPL_VCO, DCPL_PFD_CHP, DCPL_XOSC)
#   VR_ANA, VR_DIG  SX1276 Rev. 5 (Aug 2016), Table 2 p.11 ("regulated supply voltage")
#   VR_PA     SX1280 Rev 3.2, Table 2-1 p.17 ("regulated supply for the PA")
#   REGN      BQ25895 SLUSC88C, Table 6-1 p.5 ("PWM low side driver positive supply output")
#   REG       DRV2605L SLOS854D, Pin Functions p.4 ("1.8-V regulator output")
#   CAP       AD9833 Rev. G, Table 4 p.6 (CAP/2.5V, "generated from VDD using an on-board regulator")
_INTERNAL_REG_PIN = re.compile(r"(?:VCAP|VDD_?CORE)\w*?(?<!IN)|VDD_DR|VREG(?:_?OUT|A_OUT|\d*)"
                               r"|VDDCR\d*|DCOUPL\d*|DCPL\w*|VR_(?:ANA|DIG|PA)|REGN|REG|CAP")

# Pin names that are a supply input on most parts but the regulator output (or a bypass-only
# pin) on these, read from the part's value, lib_id and MPN.
_INTERNAL_REG_PART_PINS = (
    # CP2102N Rev. 1.5, Table 5.1 p.28: VDD "Supply Power Input / 5V Regulator Output"
    (re.compile(r"CP2102N"), frozenset({"VDD"})),
    # WCH CH340 manual v3D, §4 pin table p.2: V3 takes a 0.1 uF decoupling cap at 5 V
    (re.compile(r"CH340"), frozenset({"V3"})),
    # ADuM4160 Rev. E / ADuM3160 Rev. D, Table 9 p.9: bus-powered, VDD1 / VDD2 take a bypass cap
    (re.compile(r"ADUM[34]160"), frozenset({"VDD1", "VDD2"})),
    # USB3320 DS00001792E, Table 2-1 p.7: VDD33 "3.3V Regulator Output" (VDD18 is an input)
    (re.compile(r"USB3320"), frozenset({"VDD33"})),
    # USB2244 DS00001979A Table 6-1 p.16, USB2517 DS00001598C Table 5-1 p.15: internal
    # 1.8 V regulator, capacitor-only VDD18 / VDD18PLL
    (re.compile(r"USB2244|USB2517"), frozenset({"VDD18", "VDD18PLL"})),
    # TPSI3050-Q1 SLVSFJ7D, Table 5-1 p.4: VDDM "Generated mid supply"
    (re.compile(r"TPSI3050"), frozenset({"VDDM"})),
    # PSoC 4000 001-89638 Rev. *L, p.8: VCCD "Regulated digital supply", bypassed (p.12)
    (re.compile(r"CY8C40"), frozenset({"VCCD"})),
    # ATM90E32AS Atmel-46003B, §3.1 p.10: "The regulated 1.8V power is connected to the VDD18 pin"
    (re.compile(r"ATM90E32"), frozenset({"VDD18"})),
    # MFRC522 Rev. 3.9, pin table p.7: VMID "internal reference voltage"
    (re.compile(r"RC522"), frozenset({"VMID"})),
    # DRV8320 / 8323 SLVSDJ3D, pin tables p.5-9: DVDD "3.3V internal regulator output"
    (re.compile(r"DRV832[03]"), frozenset({"DVDD"})),
    # DRV8350 / 8353 SLVSDY6A, pin tables p.3-6: DVDD "5-V internal regulator output", VGLS "11-V ..."
    (re.compile(r"DRV835[03]"), frozenset({"DVDD", "VGLS"})),
    # DRV8301 SLOS719F, DRV8302 SLES267C, pin tables p.4: AVDD, DVDD "This is an output", GVDD
    # "Internal gate driver voltage regulator"
    (re.compile(r"DRV830[12]"), frozenset({"AVDD", "DVDD", "GVDD"})),
    # DRV8305 SLVSCX2B p.25: "two internal regulators, DVDD and AVDD ... may not be supplied externally"
    (re.compile(r"DRV8305"), frozenset({"AVDD", "DVDD"})),
    # DRV8316C SLVSH07 p.4, MCT8316Z SLVSF18B p.5: AVDD "3.3-V internal regulator output"
    (re.compile(r"(?:DRV|MCT)8316"), frozenset({"AVDD"})),
    # MCF8329A SLLSFQ7, pin table p.3-4: AVDD, DVDD regulator outputs, GVDD "Gate driver power supply output"
    (re.compile(r"MCF8329"), frozenset({"AVDD", "DVDD", "GVDD"})),
    # DRV8833 SLVSAR1E p.3, HR8833 (Heroic) p.3: VINT "Internal supply", "Bypass to GND"
    (re.compile(r"(?:DRV|HR)8833"), frozenset({"VINT"})),
    # DRV8873 SLVSET1 p.3: DVDD "5-V internal digital-supply regulator"
    # DRV8424 / 8425 SLOSE59C p.31, DRV8426 SLOSE55C p.28: DVDD is the output of the integrated regulator
    (re.compile(r"DRV8873|DRV842[4-6]"), frozenset({"DVDD"})),
    # TAS2780 SLOSE75B p.3, TLV320ADC3140 SBAS993B p.5: DREG digital core regulator output
    (re.compile(r"TAS2780|TLV320ADC3140"), frozenset({"DREG"})),
    # PCM5100A / 5101A / 5102A SLAS859C p.5: LDOO "Internal logic supply rail terminal for decoupling",
    # VNEG "Negative charge pump rail terminal for decoupling" (LDOO can also take an external 1.8 V)
    (re.compile(r"PCM510[0-2]"), frozenset({"LDOO", "VNEG"})),
    # PCM1803A SLES142B p.3: VREF1, VREF2 "decoupling capacitor"
    (re.compile(r"PCM1803"), frozenset({"VREF1", "VREF2"})),
    # PCM1804 SLES022C p.4: voltage reference outputs and common-mode voltages
    (re.compile(r"PCM1804"), frozenset({"VREFL", "VREFR", "VCOML", "VCOMR"})),
    # PCM2906C SBFS037 p.6: internal supplies, note 5 "Connect a decoupling capacitor to GND"
    (re.compile(r"PCM2906C"), frozenset({"VCCCI", "VCCP1I", "VCCP2I", "VCCXI", "VDDI", "VCOM"})),
    # BQ79616 SLUSF21A p.3: AVDD, DVDD "regulated output", CVDD "5-V daisy chain communication and I/Os
    # power supply", which "supports an additional 10-mA external load", NEG5V "Negative 5-V charge pump",
    # REFHP "Precision reference output", TSREF "5-V bias voltage for NTC thermistor"
    (re.compile(r"BQ79616"), frozenset({"AVDD", "DVDD", "CVDD", "NEG5V", "REFHP", "TSREF"})),
    # VCC is the output of the internal bias regulator: LM5158 SNVSBZ7 p.4, LM76005 SNVSBK5A p.4,
    # LM5118 SNVS566J p.4, TPS55289 SLVSGA9A p.4, TPS552892 SLVSH28A p.4 (on the last two EXTVCC at
    # logic low selects an external 5 V instead; EXTVCC is not read here)
    (re.compile(r"LM5158|LM76005|LM5118|TPS55289"), frozenset({"VCC"})),
    # TPS65400 SLVSCQ9E p.4: VDDA, VDDD "output of internal regulator"
    (re.compile(r"TPS65400"), frozenset({"VDDA", "VDDD"})),
    # TPS63700 SLVS530D p.3: VREF "Reference voltage output"
    (re.compile(r"TPS63700"), frozenset({"VREF"})),
    # TUSB1210 SLLSE09J p.5: VDD15 "1.5 V internal LDO output" (VDD18 is an input)
    (re.compile(r"TUSB1210"), frozenset({"VDD15"})),
    # MSPM0G350x SLASEX6C p.18: VCORE "Regulated core power supply output"; MSPM0Gx51x SLASFA2C
    # p.43: "VCORE capacitor connection"
    (re.compile(r"M0G(?:350[5-7]|[13]51[89])"), frozenset({"VCORE"})),
    # ES9023 v0.72 p.3: NEG "Negative Power Supply (Internally Generated)"
    (re.compile(r"ES9023"), frozenset({"NEG"})),
    # PAM8403 DS36439 Rev. 2 p.2: VREF "Internal analog reference, connect a bypass capacitor"
    (re.compile(r"PAM8403"), frozenset({"VREF"})),
    # NAU7802 Rev. 2.6 p.6: VBG "Reference Voltage Output and Bypass"
    (re.compile(r"NAU7802"), frozenset({"VBG"})),
)

# Pins that are no regulator output and still take no external supply on these parts, with what the
# data sheet says the pin is.
_PART_FED_PINS = (
    # TPS63700 SLVS530D p.3: "Compensation pin for control, connect a 4.7 nF capacitor between this pin and GND"
    (re.compile(r"TPS63700"), "COMP", "the compensation pin of its control loop, which takes a capacitor to ground"),
    # BQ25620 / 25622 SLUSEG2D p.6: the internal reverse block MOSFET is "connected between VBUS and PMID";
    # BQ25798 SLUSDV2C p.4: "An input current sensing circuit is connected between VBUS and PMID"
    (re.compile(r"BQ2562[02]|BQ25798"), "PMID",
     "the charger input VBUS after an internal FET or current sense, which takes capacitors to ground"),
)


def _is_internal_regulator_pin(pin_name: str, part: str = "") -> bool:
    """True for an IC pin named as its internal regulator's output; *part* is the part's
    value, lib_id and MPN text, for the names that count only on a named part."""
    names = {p.strip() for p in (pin_name or "").upper().split("/")}
    if any(_INTERNAL_REG_PIN.fullmatch(n) for n in names):
        return True
    part = (part or "").upper()
    return any(rx.search(part) and names & pins for rx, pins in _INTERNAL_REG_PART_PINS)


def _part_fed_pin(pin_name: str, part: str) -> str:
    """What the data sheet says a pin of ``_PART_FED_PINS`` is, "" for any other pin; *part* as in
    ``_is_internal_regulator_pin``."""
    names = {p.strip() for p in (pin_name or "").upper().split("/")}
    return next((what for rx, pin, what in _PART_FED_PINS if pin in names and rx.search(part.upper())), "")


def _is_bootstrap_pin_name(pin_name: str) -> bool:
    """True for BST, BOOT, CBST, BTST, VBST, CBOOT, BOOT1, BST_A, ... (any _ or / token)."""
    tokens = re.split(r"[_/]", (pin_name or "").upper())
    return any(t.rstrip("0123456789") in _BOOTSTRAP_CAP_PIN_TOKENS for t in tokens)


def _bootstrap_capacitor(ctx: AnalysisContext, ref: str, net: str) -> bool:
    """A capacitor from *net*, directly or behind one resistor of at most 100 ohm, to a net that
    is not ground and carries another pin of *ref*: a bootstrap capacitor to the switch node."""
    def _own_pin_on(n):
        return any(p.get("component") == ref for p in ctx.nets.get(n, {}).get("pins", []))

    def _cap_to_own_pin(n, depth):
        for p in ctx.nets.get(n, {}).get("pins", []):
            other_ref = p.get("component") or ""
            other = ctx.comp_lookup.get(other_ref) or {}
            kind = other.get("type")
            if kind not in ("capacitor", "resistor") or other_ref == ref or not is_fitted(other):
                continue
            n1, n2 = ctx.get_two_pin_nets(other_ref)
            far = n2 if n1 == n else n1
            if not far or far in (n, net) or ctx.is_ground(far):
                continue
            if kind == "capacitor" and _own_pin_on(far):
                return True
            if kind == "resistor" and depth == 0:
                ohms = ctx.parsed_values.get(other_ref)
                if ohms is not None and ohms <= 100 and _cap_to_own_pin(far, 1):
                    return True
        return False

    return _cap_to_own_pin(net, 0)


def _is_bootstrap_pin(ctx: AnalysisContext, ref: str, net: str, pin_name: str) -> bool:
    """A gate-drive bootstrap pin: named only as one (BST, BTST, VBST, CBOOT, BOOT1), or named
    HB / CB / BS / BOOST / VB with a capacitor to the part's own switch-node pin."""
    if _is_bootstrap_pin_name(pin_name):
        return True
    tokens = {t.rstrip("0123456789") for t in re.split(r"[^0-9A-Z]+", (pin_name or "").upper()) if t}
    return bool(tokens & _BOOTSTRAP_CAP_ONLY_TOKENS) and _bootstrap_capacitor(ctx, ref, net)


# Bootstrap pins whose whole name is no bootstrap word: one only with a capacitor to another pin
# of its own part (a Type-C controller's CC1 decoupled to ground is not one).
#   CA, CC    A4910 (Allegro A4910-DS Rev. 4, Terminal List Table, p4): bootstrap capacitor, phase A / C
#   CA1, CA2  TMC5160 (TMC5160/TMC5160A datasheet Rev. 1.18, pin table, p14): bootstrap capacitor
#             positive connection
_CA_CC_PIN = re.compile(r"C[AC]\d?")
# A part's own ground pin (GND, AGND, PGND, VSS, VSSA)
_OWN_GROUND_PIN = re.compile(r"[ADP]?(?:GND|VSS)")
# Supply pin names (VCC, VDDIO, VIN, VBAT, PVIN): never a bootstrap capacitor's switch node
_SUPPLY_NAMED_PIN = re.compile(r"[ADP]?V(?:CC|DD|IN|BAT|SYS|BUS|M)\w*|V?BAT\w*|IN\d*|PVIN\w*")


def _is_ca_cc_bootstrap_pin(ctx: AnalysisContext, ref: str, net: str, pin_name: str) -> bool:
    return bool(_CA_CC_PIN.fullmatch((pin_name or "").upper())) and _bootstrap_capacitor(ctx, ref, net)


def _is_bootstrap_supply_pin(ctx: AnalysisContext, ref: str, net: str, pin_name: str) -> bool:
    """A pin of a gate-drive bootstrap supply, fed by the bootstrap capacitor and not a rail: a
    bootstrap pin (_is_bootstrap_pin, or CA / CC with a capacitor to its own part), or the
    switch-node pin that capacitor returns to (UCC27211 HS "Connect the negative side of
    bootstrap capacitor", TI SLUSAT7H, Table 4-1 Pin Functions, p4; TMC5160 BMA1; a
    converter's SW or PH; IR2110 VS)."""
    if _is_bootstrap_pin(ctx, ref, net, pin_name):
        return True
    if "?" in ref:  # an unannotated reference names several parts
        return False
    if _is_ca_cc_bootstrap_pin(ctx, ref, net, pin_name):
        return True
    if _SUPPLY_NAMED_PIN.fullmatch(re.sub(r"[^0-9A-Z]", "", (pin_name or "").upper())):
        return False

    def _far_nets(n, kind):
        for p in ctx.nets.get(n, {}).get("pins", []):
            cref = p.get("component") or ""
            # an unannotated reference names several parts, and a part with other than two pins
            # on nets has no single far end (a duplicated two-pin reference still passes: its pin
            # numbers merge)
            if ((ctx.comp_lookup.get(cref) or {}).get("type") != kind or "?" in cref
                    or len(ctx.ref_pins.get(cref, {})) != 2):
                continue
            n1, n2 = ctx.get_two_pin_nets(cref)
            far = n2 if n1 == n else n1
            if far and far != n and not ctx.is_ground(far):
                yield cref, far

    # The capacitor, directly or behind one resistor of at most 100 ohm, to a bootstrap pin of
    # the same part.
    boot_nets = {far for _, far in _far_nets(net, "capacitor")}
    for rref, mid in _far_nets(net, "resistor"):
        ohms = ctx.parsed_values.get(rref)
        if ohms is not None and ohms <= 100:
            boot_nets.update(far for _, far in _far_nets(mid, "capacitor") if far != net)
    for boot in boot_nets:
        own = [p.get("pin_name") or "" for p in ctx.nets.get(boot, {}).get("pins", [])
               if p.get("component") == ref]
        # The part's own ground pin there: an unnamed ground net (an OLED's BS0 strap), not
        # its switch node.
        if any(_OWN_GROUND_PIN.match(n.upper()) for n in own):
            continue
        if any(_is_bootstrap_pin(ctx, ref, boot, n) or _is_ca_cc_bootstrap_pin(ctx, ref, boot, n)
               for n in own):
            # A microcontroller's BOOT strap is no bootstrap supply (VCAP's capacitor beside it)
            return not gpio_port_pins(q.get("pin_name") or ""
                                      for n in {n for n, _ in ctx.ref_pins.get(ref, {}).values() if n}
                                      for q in ctx.nets.get(n, {}).get("pins", [])
                                      if q.get("component") == ref)
    return False


# A charge pump's pins, by name; each name counts only with the capacitors that _is_charge_pump_pin asks for.
#   flying capacitor: CP1 / CP2 DRV8818 SLVSAX9G p.3, CPH / CPL DRV8323 SLVSDJ3D p.5, CP / CN ES9023
#     v0.72 p.3, C1+ / C1- MAX232 SLLS047N p.3, C1P / C1N EastRising ER-OLED0.96-1 p.9
#   reservoir: VCP DRV8818 p.3, DRV8323 p.6 ("Charge pump output", capacitor to VM), CP DRV8316C SLVSH07 p.4
#   RS-232 driver reservoir: VS+ / VS- MAX232 p.3, V+ / V- MAX3232 SLLS410O p.3 ("charge pump output for
#     storage capacitor only")
_FLYING_CAP_PIN = re.compile(r"CP[12HL]|C[PN]|C[12][+\-PN]")
_PUMP_RESERVOIR_PIN = re.compile(r"V?CP")
_RS232_RESERVOIR_PIN = re.compile(r"VS?[+-]")
_OLED_PANEL = re.compile(r"SSD1306|OLED")


def _is_charge_pump_pin(ctx: AnalysisContext, ref: str, net: str, pin_name: str) -> bool:
    """A power pin that the part's own charge pump makes or switches, not a rail. Only capacitors, test
    points and this part sit on its net, and it is one of:

    - a flying-capacitor pin whose capacitor goes to another such pin of the part;
    - VCP or CP with its capacitor to a net other than ground, or beside a flying capacitor;
    - V+ or V- of a part with two flying capacitors, an RS-232 driver (an inverter such as the
      ICL7660 has one, and V+ is its supply);
    - VCC of an OLED panel with both flying capacitors: "a stabilization capacitor ... when the
      converter is used" and no flying capacitors when it is not (ER-OLED0.96-1 p.9);
    - VGD of a DRV8818, "Low-side gate drive voltage", bypassed to ground (SLVSAX9G p.3)."""
    if "?" in ref:  # an unannotated reference names several parts
        return False

    def _capacitor_far_nets(n):
        """The far nets, ground left out, of the fitted capacitors on *n*; None when another part
        sits on it."""
        far = set()
        for p in ctx.nets.get(n, {}).get("pins", []):
            cref = p.get("component") or ""
            other = ctx.comp_lookup.get(cref) or {}
            if cref == ref or other.get("type") == "test_point" or cref.startswith("#FLG"):
                continue
            if other.get("type") != "capacitor":
                return None
            if is_fitted(other):
                far.update(x for x in ctx.get_two_pin_nets(cref) if x and x != n and not ctx.is_ground(x))
        return far

    far_nets = _capacitor_far_nets(net)
    if far_nets is None:
        return False
    name = (pin_name or "").upper()
    flying_pins = {n for n in _part_nets(ctx, ref) for p in ctx.nets.get(n, {}).get("pins", [])
                   if p.get("component") == ref and _FLYING_CAP_PIN.fullmatch((p.get("pin_name") or "").upper())}
    flying = {n for n in flying_pins if (_capacitor_far_nets(n) or set()) & flying_pins}
    if net in flying:
        return True
    if _PUMP_RESERVOIR_PIN.fullmatch(name):
        return bool(far_nets or flying)
    comp = ctx.comp_lookup.get(ref) or {}
    text = " ".join(str(comp.get(k) or "") for k in ("value", "lib_id", "mpn")).upper()
    if name == "VGD":
        return "DRV8818" in text
    return len(flying) >= 4 and bool(_RS232_RESERVOIR_PIN.fullmatch(name)
                                     or (name == "VCC" and _OLED_PANEL.search(text)))


def _is_bootstrap_node(ctx: AnalysisContext, net: str, switch_net: str) -> bool:
    """*net* carries a bootstrap pin of an IC that also has a pin on *switch_net* (the inductor's
    node) and is not a microcontroller."""
    if ctx.is_ground(net) or net not in ctx.nets:
        return False
    switch_refs = {p.get("component") for p in ctx.nets.get(switch_net, {}).get("pins", [])}
    for p in ctx.nets[net]["pins"]:
        ref = p.get("component")
        if (ref in switch_refs and (ctx.comp_lookup.get(ref) or {}).get("type") == "ic"
                and _is_bootstrap_pin(ctx, ref, net, p.get("pin_name") or "")
                and not gpio_port_pins(q.get("pin_name") or ""
                                       for n in {n for n, _ in ctx.ref_pins.get(ref, {}).values() if n}
                                       for q in ctx.nets.get(n, {}).get("pins", [])
                                       if q.get("component") == ref)):
            return True
    return False


def _output_drives_net(ctx: AnalysisContext, pin: dict) -> bool:
    """An IC or diode output pin that drives its net: not named as a supply input (VCC typed
    output) and not a control or status strap (EN, ~{RESET}, CLKOUT)."""
    return (pin.get("pin_type") == "output"
            and (ctx.comp_lookup.get(pin.get("component")) or {}).get("type") in ("ic", "diode")
            and not _SUPPLY_INPUT_PIN.fullmatch(
                re.sub(r"[^0-9A-Z]", "", str(pin.get("pin_name") or "").upper()))
            and not _strap_output_pin(pin.get("pin_name")))


# Parts that can bring DC onto a net. A PWR_FLAG marks a supply only beside one of them, a power
# or output pin of another part, or a global or hierarchical label: on a net of capacitors and IC
# pins alone it only quiets ERC.
_DC_FEED_PART_TYPES = frozenset({"diode", "transistor", "inductor", "ferrite_bead", "resistor", "fuse",
                                 "switch", "jumper", "connector", "battery"})


# A part's ground pin or exposed pad
_GROUND_PIN_NAME = re.compile(r"[ADPS]?(?:GND|VSS)[AD]?_?\d*|EP|E?PAD")
# A negative supply pin (V-, -VS, VCC-, VEE), and a negative regulator, whose input is called IN or VI
_NEGATIVE_SUPPLY_PIN = re.compile(r"-.*|.*-|V-.*|[AD]?VEE\w*|V?NEG|VSN")
_NEGATIVE_REGULATOR = re.compile(r"79[LM]?(?:05|06|08|09|12|15|18|24)(?!\d)|LM[123]37(?!\d)|LT3015|LT1964|TPS7A3[03]")
# A gate driver's high-side return: a transistor brings it the switch node, not a supply
_HIGH_SIDE_RETURN_PIN = re.compile(r"HS[A-C]?\d?")
# A diode's end by its pin name, and the diode's number: A, ANODE, A1; K, C, CATHODE, K2
_DIODE_END = re.compile(r"(?:(?P<A>AA?|ANODE)|(?P<K>KK?|C|[CK]ATHODE))_?(?P<number>\d?)[+-]?")
# A rectifier bridge's + is a cathode, its - an anode and its AC pins are both. An unnamed pin
# can be either: it counts opposite a named one.
_BRIDGE_END = {"+": "K", "-": "A", "~": "AK", "~~": "AK", "AC": "AK", "AC1": "AK", "AC2": "AK", "": "AK"}
# Common-cathode pairs whose symbol may have no pin names: pin 3 is the cathode of both (BAT54C,
# BAV70, BAS40-05 and BAS70-05 data sheets)
_COMMON_CATHODE_PAIR = re.compile(r"BAT54C|BAV70|BAS[47]0-05")
_CHANNEL_END = re.compile(r"(D|DRAIN|S|SOURCE|C|COLLECTOR|E|EMITTER)_?(\d?)")


def _named_pins(ctx: AnalysisContext, ref: str, ref_pins: dict[str, list[tuple[str, str, str]]],
                ) -> list[tuple[str, str, str]]:
    """(net, pin name in upper case, pin number) of each pin of *ref*, from ``build_ref_pins``:
    parts that share a reference pool their pins."""
    return [(net, (p.get("pin_name") or "").upper().strip(), str(p.get("pin_number") or ""))
            for net in dict.fromkeys(n for _pn, n, _pt in ref_pins.get(ref, []))
            for p in ctx.nets[net].get("pins", []) if p.get("component") == ref]


def _diode_far_nets(ctx: AnalysisContext, ref: str, net: str, ref_pins: dict, *, into: bool) -> set[str]:
    """The nets that a fitted diode or rectifier bridge *ref* joins to *net* with the current
    flowing into *net* (*into*) or out of it. A zener counts against its arrow (a dropper).
    Empty for a part of another type, a TVS (a clamp, never a feed), a diode whose end on
    *net* has no anode or cathode name, and one with the built-in fallback symbol's pins."""
    comp = ctx.comp_lookup.get(ref) or {}
    if (comp.get("type") != "diode" or not is_fitted(comp) or is_tvs_diode(comp)
            or comp.get("_pin_source") in ("builtin", "snapped_to_wire")):
        return set()
    pair = _COMMON_CATHODE_PAIR.search(str(comp.get("value") or "").upper())
    ends = []
    for pin_net, name, number in _named_pins(ctx, ref, ref_pins):
        if not name and pair:
            name = {"1": "A", "2": "A", "3": "K"}.get(number, "")
        m = _DIODE_END.fullmatch(name)
        ends.append((pin_net, "A" if m["A"] else "K", m["number"]) if m
                    else (pin_net, _BRIDGE_END.get(name, ""), ""))
    near, far = ("K", "A") if into != _is_clamp_diode(comp) else ("A", "K")
    here = {number for pin_net, end, number in ends if pin_net == net and end == near}
    return {pin_net for pin_net, end, number in ends if pin_net != net and far in end
            and any(not number or not other or number == other for other in here)}


def _transistor_channel_nets(ctx: AnalysisContext, ref: str, net: str, ref_pins: dict) -> set[str]:
    """The nets that the channel of a fitted transistor *ref* joins to *net*: its source for a
    drain on *net* and the reverse, its emitter for a collector and the reverse.

    A transistor of several channels is read channel by channel (D1 with S1, C2 with E2; a pin
    name without a number goes with every channel). The gate or base joins nothing. The
    direction of the current is not judged: a reverse-polarity FET conducts from drain to
    source, a load switch of the same type from source to drain. Whether the far net can feed
    anything is the caller's question. Empty for a part of another type, an unfitted one, or
    one whose pins on *net* have no channel name."""
    comp = ctx.comp_lookup.get(ref) or {}
    if comp.get("type") != "transistor" or not is_fitted(comp):
        return set()
    ends = [(pin_net, m[1][0], m[2]) for pin_net, name, _number in _named_pins(ctx, ref, ref_pins)
            if (m := _CHANNEL_END.fullmatch(name))]
    here = {(end, number) for pin_net, end, number in ends if pin_net == net}
    return {pin_net for pin_net, end, number in ends if pin_net != net
            and any(end != e and (not number or not other or number == other) for e, other in here)}


def audit_power_pin_dc_paths(ctx: AnalysisContext,
                             solder_jumpers: list[dict] | None = None,
                             bridge_facts=None,
                             power_regulators: list[dict] | None = None) -> list[dict]:
    """For every IC power_in pin, prove a DC path to a power rail exists.

    A power_in pin that only reaches ground through a capacitor is
    AC-coupled — the IC's supply floats DC, ERC is silent, and the
    board behaves unpredictably. Walk the net graph starting at each
    power_in pin, crossing:
      - wires on the same net                           (free)
      - resistors with parsed value <= 1 Ω              (bridge)
      - inductors / ferrite beads                       (bridge)
      - fuses / polyfuses                               (bridge)
      - solder jumpers with default_state='bridged'    (bridge)
    and REJECT crossing capacitors. If no named power rail is reachable
    within 2 hops, emit PP-001 at severity=error (info on module-internal LDO rails).
    A regulator's output net is a rail even when it has no power name. A resistor above
    1 Ω and up to 1 kΩ whose other end is a rail feeds the pin; the walk does not cross it.
    A net with a source of its own is a rail whatever its name: a power symbol other than
    ground, a power_out pin, an IC or diode output that is not a supply-named or strap pin, a
    regulator output, or a PWR_FLAG beside a part, pin or label that can bring DC in
    (``_DC_FEED_PART_TYPES``; not the part the walk reached that net through). A switch with
    another pin on a rail or a supply connector feeds the pin; the walk does not cross it.
    So does a jumper of three or more pads not known to be open, and the channel of a
    transistor (``_transistor_channel_nets``). A diode or rectifier bridge
    (``_diode_far_nets``) feeds the pin from a rail, a supply connector or a transformer
    winding, directly or one bridge further, when it conducts the right way: into the net for
    a positive supply pin, out of it for a negative one or a ground pin. Neither a rail named
    with the other sign nor the part's own output feeds a pin through a diode or transistor.
    In a sub-sheet read alone, a global or hierarchical label counts as a rail: the supply may
    be on a sheet that was not read. A ground pin (``_GROUND_PIN_NAME``) is satisfied by a path
    to ground.
    A pin that the part's own charge pump makes or switches (``_is_charge_pump_pin``) is not
    reported.
    A net known as a rail only from its pins (a supply pin and a capacitor to ground)
    counts as reached unless it is AC-coupled: only IC pins and capacitors sit on it,
    a two-pin capacitor joins it to another rail, and it shows no source of its own
    (a power_out pin, a PWR_FLAG or a regulator output). Then the walk goes on, as for
    an unnamed net.
    """
    findings: list[dict] = []
    nets = ctx.nets or {}
    components = {c.get("reference"): c for c in (ctx.components or [])}
    reg_output_nets = {reg.get("output_rail") or reg.get("vout_net")
                       for reg in (power_regulators or [])} - {None, ""}
    switch_nodes = {(reg["ref"], net) for reg in (power_regulators or []) if reg.get("sw_net")
                    for net in _switch_pin_nets(ctx, reg["ref"])}

    # Map component ref -> list of (pin_number, net_name, pin_type) for net hops.
    ref_pins = build_ref_pins(nets)
    if bridge_facts is None:
        bridge_facts = build_bridge_facts(
            ctx.components or [], ref_pins, solder_jumpers)
    ties = tie_conductors(bridge_facts)

    def _has_flag(net: str) -> bool:
        info = nets.get(net, {})
        return bool(info.get("has_pwr_flag")) or any(
            (p.get("component") or "").startswith("#FLG") for p in info.get("pins", []))

    def _flag_beside_feed(net: str, via: str = "") -> bool:
        # *via*: the part the walk reached the net through. It leads back to a net already
        # found unfed, so it does not feed the flag.
        info = nets.get(net, {})
        if any(lbl.get("type") in ("global_label", "hierarchical_label") for lbl in info.get("labels") or []):
            return True
        return any(not (p.get("component") or "#").startswith("#") and p.get("component") != via
                   and ((components.get(p["component"]) or {}).get("type") in _DC_FEED_PART_TYPES
                        or str(p.get("pin_type") or "").split("+")[0] in ("power_out", "output"))
                   for p in info.get("pins", []))

    def _has_source(net: str, via: str = "") -> bool:
        info = nets.get(net, {})
        return (net in reg_output_nets or (_has_flag(net) and _flag_beside_feed(net, via))
                or any((str(p.get("pin_type") or "").split("+")[0] == "power_out"
                        and not (p.get("component") or "").startswith("#FLG"))
                       or _output_drives_net(ctx, p)
                       for p in info.get("pins", [])))

    def _has_power_symbol(net: str) -> bool:
        return any((p.get("component") or "").startswith("#") and not p["component"].startswith("#FLG")
                   for p in nets.get(net, {}).get("pins", []))

    def _ac_coupled(net: str) -> bool:
        # Only IC pins and capacitors on the net, and a two-pin capacitor from it
        # to another (non-ground) rail: the supply reaches the pin through a cap.
        to_rail = False
        for p in nets.get(net, {}).get("pins", []):
            cref = p.get("component") or ""
            kind = (components.get(cref) or {}).get("type")
            if kind == "ic" or cref.startswith("#"):
                continue
            if kind != "capacitor":
                return False
            far = {n for _pn, n, _pt in ref_pins.get(cref, []) if n != net}
            if len(ref_pins.get(cref, [])) == 2 and len(far) == 1:
                (far_net,) = far
                to_rail = to_rail or (ctx.is_power_net(far_net) and not ctx.is_ground(far_net))
        return to_rail

    def _is_dc_rail(net: str, via: str = "") -> bool:
        if ctx.is_ground(net):
            return False
        if _has_source(net, via) or _has_power_symbol(net) or _leaves_sheet(ctx, net):
            return True
        if not ctx.is_power_net(net):
            return False
        if ctx.is_power_net(net, by_pins=False):
            return True
        return _has_flag(net) or not _ac_coupled(net)

    # Component-type-based bridge predicate.
    def _bridges_dc(ref: str) -> bool:
        fact = bridge_facts.by_ref.get(ref)
        if fact is None:
            return False
        if fact.kind in ("inductor", "ferrite_bead", "fuse"):
            return True
        if fact.kind == "resistor":
            # Small value resistors count as DC-conductive.
            return fact.resistance is not None and fact.resistance <= 1.0
        if fact.kind == "jumper":
            return fact.default_state == "bridged"
        return fact.kind == "net_tie"

    def _feeds_from_rail(ref: str, cur_net: str) -> bool:
        # A series supply-filter resistor (10-1000 ohm RC filters on supply pins) straight to
        # a rail is a DC path. The walk does not go on past it: beyond a resistor, a capacitor
        # is a filter or a reference, not the pin's supply.
        fact = bridge_facts.by_ref.get(ref)
        if fact is None or fact.kind != "resistor" or fact.resistance is None:
            return False
        if not 1.0 < fact.resistance <= 1000.0:
            return False
        c = components.get(ref) or {}
        if not is_fitted(c):
            return False
        return any(n != cur_net and not ctx.is_ground(n)
                   and (_is_dc_rail(n, ref) or n in nets_with_connector)
                   for _pn, n, _pt in ref_pins.get(ref, []))

    def _switch_to_rail(ref: str, cur_net: str) -> bool:
        # An on/off or selector switch, or a jumper of three or more pads not known to be open
        # (a source selector), with another pin on a rail or a supply connector.
        c = components.get(ref) or {}
        fact = bridge_facts.by_ref.get(ref)
        selector = (fact is not None and fact.kind == "jumper" and fact.default_state != "open"
                    and len(ref_pins.get(ref, [])) > 2)
        if not (c.get("type") == "switch" or selector) or not is_fitted(c):
            return False
        return any(n != cur_net and not ctx.is_ground(n)
                   and (_is_dc_rail(n, ref) or n in nets_with_connector)
                   for _pn, n, _pt in ref_pins.get(ref, []))

    def _own_outputs(ref: str) -> set[str]:
        return {reg.get("output_rail") for reg in (power_regulators or []) if reg.get("ref") == ref} | {
            n for _pn, n, pt in ref_pins.get(ref, []) if pt.split("+")[0] in ("power_out", "output")}

    def _supplies(net: str, via: str, pin_ref: str, sign: str) -> bool:
        # *net*, behind the diode or transistor *via*, can feed a pin of *pin_ref*: a rail or a
        # supply connector's net, not of the other polarity and not the part's own output.
        if ctx.is_ground(net):
            return sign == "ground"
        if net in _own_outputs(pin_ref):
            return False
        if is_negative_rail_name(net, nets) if sign == "positive" else net_leaf(net).startswith("+"):
            return False
        return _is_dc_rail(net, via) or net in nets_with_connector

    def _diode_from_rail(ref: str, cur_net: str, pin_ref: str, sign: str) -> bool:
        # A diode or rectifier bridge from a supply, a transformer winding, or a net one bridge
        # away from a supply. Current flows into the net for a positive supply pin, out of it for
        # a negative one or a ground pin.
        for far in _diode_far_nets(ctx, ref, cur_net, ref_pins, into=sign == "positive"):
            if _supplies(far, ref, pin_ref, sign):
                return True
            if ctx.is_ground(far) or far in _own_outputs(pin_ref):
                continue
            for part in {p.get("component") or "" for p in nets[far]["pins"]} - {ref, pin_ref}:
                c = components.get(part) or {}
                if c.get("type") == "transformer" and is_fitted(c):
                    return True
                if _bridges_dc(part) and any(n not in (far, cur_net) and _supplies(n, part, pin_ref, sign)
                                             for _pn, n, _pt in ref_pins.get(part, [])):
                    return True
        return False

    def _transistor_to_rail(ref: str, cur_net: str, pin_ref: str, sign: str) -> bool:
        # A reverse-polarity FET, a load switch or a pass transistor.
        return any(_supplies(n, ref, pin_ref, sign) for n in _transistor_channel_nets(ctx, ref, cur_net, ref_pins))

    def _is_capacitor(ref: str) -> bool:
        c = components.get(ref) or {}
        return (c.get("type") or "").lower() == "capacitor"

    def _is_connector(ref: str) -> bool:
        """Return True if ref looks like a connector or a battery (a supply entry point)."""
        c = components.get(ref) or {}
        t = (c.get("type") or "").lower()
        if t in ("connector", "battery"):
            return True
        # J<digit> / P<digit> reference prefixes are conservative connector
        # heuristics; other connector refs must carry type="connector" in the
        # component dict (caught by the preceding check).
        return bool(ref and ref[0] in ("J", "P") and ref[1:2].isdigit())

    # Build per-net connector presence set — nets with connectors may have
    # external DC supply; suppress PP-001 for those nets to avoid false
    # positives on boards where the power comes in from a header.
    nets_with_connector: set[str] = set()
    for net_name_c, net_info_c in nets.items():
        for p in net_info_c.get("pins", []):
            cref = p.get("component") or ""
            if _is_connector(cref):
                nets_with_connector.add(net_name_c)
                break

    MAX_HOPS = 2
    # Track (ref, pin, net) triples already checked to avoid duplicate findings.
    seen: set[tuple[str, str, str]] = set()

    for net_name, net_info in nets.items():
        for p in net_info.get("pins", []):
            if p.get("pin_type") != "power_in":
                continue
            ref = p.get("component") or ""
            pin_num = str(p.get("pin_number", ""))
            pin_name = p.get("pin_name") or ""
            if not ref or ref.startswith("#"):
                continue  # PWR_FLAG / power symbol virtuals
            if not is_fitted(components.get(ref) or {}):
                continue

            # Ground pins (VSS, GND, AGND, SGND, VSSA, etc.) are already
            # at the ground reference — they don't need a path to a positive
            # power rail. Flagging them would be a false positive.
            # A net tied to ground is ground too (one conductor).
            if any(ctx.is_ground(n) for n in conductor_of(ties, net_name)):
                continue

            if _is_bootstrap_supply_pin(ctx, ref, net_name, pin_name) or (
                    (ref, net_name) in switch_nodes and _is_switch_pin_name(pin_name)):
                continue

            # An internal regulator's pin is told first: one that is a charge pump's too keeps its
            # info record.
            part = components.get(ref) or {}
            part_text = " ".join(str(part.get(k) or "") for k in ("value", "lib_id", "mpn"))
            _is_internal_rail = (_is_module_internal_rail(net_name)
                                 or _is_internal_regulator_pin(pin_name, part_text))
            part_fed = "" if _is_internal_rail else _part_fed_pin(pin_name, part_text)
            if not _is_internal_rail and _is_charge_pump_pin(ctx, ref, net_name, pin_name):
                continue

            # If a connector is on this net, external DC supply is plausible.
            # Suppress — the RS-001 rule handles "no declared source" separately.
            if net_name in nets_with_connector:
                continue

            # The net is part of the key: duplicate / unannotated refs (U? x N) share (ref, pin).
            key = (ref, pin_num, net_name)
            if key in seen:
                continue
            seen.add(key)

            frontier: set[str] = {net_name}
            visited: set[str] = {net_name}
            # A power_in pin directly on a DC rail is already fed.
            reached_rail = _is_dc_rail(net_name)
            sign = ("ground" if _GROUND_PIN_NAME.fullmatch(pin_name.upper())
                    else "negative" if _NEGATIVE_SUPPLY_PIN.fullmatch(pin_name.upper())
                    or _NEGATIVE_REGULATOR.search(f"{part.get('value') or ''} {part.get('lib_id') or ''}".upper())
                    else "positive")
            through_transistor = not (_is_switch_pin_name(pin_name)
                                      or _HIGH_SIDE_RETURN_PIN.fullmatch(pin_name.upper()))
            # Track whether any capacitor blocked the walk — only emit PP-001
            # when a cap-only path exists (not just "no source declared").
            # That distinguishes the AC-coupling bug from missing-PWR_FLAG
            # which RS-001 already covers.
            saw_capacitor_on_path: bool = False
            for _hop in range(MAX_HOPS):
                if reached_rail:
                    break
                next_frontier: set[str] = set()
                for cur_net in frontier:
                    cur_info = nets.get(cur_net, {})
                    for cp in cur_info.get("pins", []):
                        cref = cp.get("component") or ""
                        if not cref or cref == ref:
                            continue
                        if _is_capacitor(cref):
                            saw_capacitor_on_path = True
                            continue
                        if (_feeds_from_rail(cref, cur_net) or _switch_to_rail(cref, cur_net)
                                or _diode_from_rail(cref, cur_net, ref, sign)
                                or (through_transistor and _transistor_to_rail(cref, cur_net, ref, sign))):
                            reached_rail = True
                            continue
                        if not _bridges_dc(cref):
                            continue
                        for _other_pn, other_net, _pt in ref_pins.get(cref, []):
                            if other_net == cur_net:
                                continue
                            if other_net in visited:
                                continue
                            visited.add(other_net)
                            next_frontier.add(other_net)
                            if (_is_dc_rail(other_net, cref) or other_net in nets_with_connector
                                    or (sign == "ground" and ctx.is_ground(other_net))):
                                reached_rail = True
                frontier = next_frontier
                if not frontier:
                    break

            if reached_rail:
                continue
            # Only emit if a capacitor was present on the path — this is the
            # specific "AC-coupled supply" wiring bug PP-001 targets. Pins on
            # nets with no source at all (no PWR_FLAG, no regulator output)
            # are already flagged by RS-001 and don't need a second finding.
            if not saw_capacitor_on_path:
                continue

            pin_label = f"{ref}.{pin_num}"
            if pin_name:
                pin_label += f" ({pin_name})"
            # Module-internal LDO rails (VDDPLL_*, VDDA_INT_*, VDDCORE_*, etc.)
            # are driven by an INTERNAL regulator inside the IC — they don't
            # need an external DC source, only decoupling. Demote to info.
            _severity = 'info' if _is_internal_rail or part_fed else 'error'
            _summary_prefix = (
                f"IC power pin {pin_label} on internal-LDO rail "
                f"(net {net_name!r}) — decoupling-only is correct"
                if _is_internal_rail else
                f"IC power pin {pin_label} needs no external supply "
                f"(net {net_name!r}): fed or set inside the part"
                if part_fed else
                f"IC power pin {pin_label} has no DC path to a "
                f"power rail (net {net_name!r})"
            )
            findings.append({
                "detector": "audit_power_pin_dc_paths",
                "rule_id": "PP-001",
                "severity": _severity,
                "confidence": "heuristic",
                "evidence_source": "topology",
                "category": "power",
                "summary": _summary_prefix,
                "description": (
                    f"Pin {pin_label} is type=power_in on net {net_name!r} "
                    f"which is an internal-LDO rail by its net or pin name. "
                    f"The IC supplies this rail from an "
                    f"internal regulator; only external decoupling is "
                    f"required. No external DC source needed."
                    if _is_internal_rail else
                    f"Pin {pin_label} is type=power_in on net {net_name!r}, "
                    f"which no DC path joins to a power rail. By the part's "
                    f"datasheet the pin is {part_fed}. No external DC source is expected."
                    if part_fed else
                    f"Pin {pin_label} is type=power_in on net "
                    f"{net_name!r}. Graph walk (≤{MAX_HOPS} "
                    f"hops, rejecting capacitor edges, "
                    f"accepting resistors≤1Ω, inductors, "
                    f"ferrite beads, bridged solder jumpers) "
                    f"did not reach a named power rail. The pin "
                    f"is likely AC-coupled to ground only — "
                    f"the IC will not power up reliably."),
                "components": [ref],
                "nets": sorted(visited)[:10],
                "pins": [pin_label],
                "start_net": net_name,
                "visited_nets": sorted(visited),
                "source_path": "none",
                "recommendation": (
                    "Verify against the datasheet that this pin is an "
                    "internal-LDO output. If so, confirm a 0.1µF (or "
                    "datasheet-recommended) decoupling cap to GND is "
                    "present. Otherwise, route an external DC source."
                    if _is_internal_rail else
                    "Check the capacitor on this pin against the datasheet."
                    if part_fed else
                    "Verify the schematic for this pin: the DC route must "
                    "go through a conducting element (direct wire, 0Ω "
                    "resistor, inductor, ferrite bead, or bridged solder "
                    "jumper) — not a capacitor. If the intent was to tie "
                    "VCC through an LC filter, add the missing inductor "
                    "or 0Ω in series."),
                "report_context": {
                    "section": "Power — DC Continuity",
                    "impact": ("Module-internal rail — decoupling-only is correct."
                               if _is_internal_rail else
                               "Fed or set inside the part; no external supply expected."
                               if part_fed else
                               "IC supply floats DC; board will not run."),
                    "standard_ref": "",
                },
                "provenance": make_provenance("pp_dc_path_audit", "deterministic", [ref]),
                "schema_era": "v3.0",
            })

    return findings

