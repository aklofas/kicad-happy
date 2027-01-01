"""Shared helper functions for signal and domain detectors.

Extracted from repeated patterns across signal_detectors.py and
domain_detectors.py to eliminate boilerplate and reduce copy-paste risk.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable

from kicad_core.classify import classify_ic_function
from kicad_core.netnames import is_earth_name, net_leaf, shown_leaf
from kicad_core.parts import LED_VF_BY_COLOR, LED_VF_DEFAULT, led_color
from kicad_core.values import highest_rated_voltage
from kicad_types import AnalysisContext


def index_two_pin_components(
    ctx: AnalysisContext,
    components: list[dict],
) -> tuple[dict[str, tuple[str, str]], dict[str, list[str]]]:
    """Index 2-pin components by their connected nets.

    Returns:
        comp_nets: ``{ref: (net1, net2)}`` for each valid component
        net_to_comps: ``{net_name: [ref, ...]}`` reverse index

    Skips components with missing nets, single-net connections, or
    same net on both pins (shorted).
    """
    comp_nets: dict[str, tuple[str, str]] = {}
    net_to_comps: dict[str, list[str]] = {}
    for comp in components:
        ref = comp["reference"]
        n1, n2 = ctx.get_two_pin_nets(ref)
        if not n1 or not n2 or n1 == n2:
            continue
        comp_nets[ref] = (n1, n2)
        net_to_comps.setdefault(n1, []).append(ref)
        net_to_comps.setdefault(n2, []).append(ref)
    return comp_nets, net_to_comps


def get_pin_net(ctx: AnalysisContext, ref: str, pin_names: tuple[str, ...]) -> str | None:
    """Find the net connected to a pin matching any of the given names."""
    pins = ctx.ref_pins.get(ref, {})
    for pnum, (net, _) in pins.items():
        comp = ctx.comp_lookup.get(ref)
        if not comp:
            continue
        for p in comp.get('pins', []):
            if p.get('number') == pnum and p.get('name', '').upper() in pin_names:
                return net
    # Fallback: check net pin_name via ctx.nets
    for pnum, (net, _) in pins.items():
        if not net or net not in ctx.nets:
            continue
        for np in ctx.nets[net]['pins']:
            if np['component'] == ref and np.get('pin_name', '').upper() in pin_names:
                return net
    return None


# SDA / SCL as a word of a net name, with an optional bus number: SDA, SDA2, SCL_2,
# OLED_SDA, SDA_3V3. SDAT, SCLK and ESDA are other signals.
I2C_SDA_WORD = re.compile(r'(?<![A-Z0-9])SDA\d*(?![A-Z0-9])')
I2C_SCL_WORD = re.compile(r'(?<![A-Z0-9])SCL\d*(?![A-Z0-9])')
_I2C_LINE_WORD = re.compile(r'(?<![A-Z0-9])(SDA|SCL)(\d*)(?![A-Z0-9])')
# A serial audio interface names its data line SDA too (SAI2_SDA).
_SAI_WORD = re.compile(r'(?<![A-Z])SAI\d*(?![A-Z])')
_SPI_SELECT_WORD = re.compile(r'^(?:N?CS[NB]?\d*|NSS|SS|SSEL|DC|D~?C~?)$')
_SPI_CLOCK_WORD = re.compile(r'^(?:SCK|SCLK|CLK)$')
_SPI_DATA_IN_WORD = re.compile(r'^(?:MOSI|SDI|DIN|SI|COPI)$')
_I2C_PIN_WORD = re.compile(r'^(?:SDA|SCL)\d*$|^I2C|^TWI|^SMB')
_DISPLAY_NET_WORD = re.compile(r'LCD|TFT|DISP|OLED|SCREEN|EPD|EINK|ST77|ILI9|GC9A|SSD1')
# The line side of a differential I2C buffer: DSDAP, DSDAM, DSCLP, DSCLM. Pin names from NXP
# "PCA9615 2-channel multipoint Fast-mode Plus differential I2C-bus buffer with hot-swap
# logic", Rev. 2 (16 Sep 2021), Table 3 p. 5, and NXP "PCA9614 2-channel multipoint Fast-mode
# Plus differential I2C-bus buffer", Rev. 2 (21 Sep 2021), Table 3 p. 5. Its resistors bias
# and terminate a twisted pair; they are not pull-ups.
_DIFF_I2C_PIN = re.compile(r'^D(?:SDA|SCL)[PMN]$')


def differential_i2c_net(ctx: AnalysisContext, net_name: str) -> bool:
    """True for a net on the line side of a differential I2C buffer: an IC pin on it is
    named DSDAP / DSDAM / DSCLP / DSCLM."""
    return any(
        ctx.comp_lookup.get(p["component"], {}).get("type") == "ic"
        and _DIFF_I2C_PIN.match((p.get("pin_name") or "").upper().strip("~{}"))
        for p in ctx.nets.get(net_name, {}).get("pins", []))


def not_i2c_despite_name(ctx: AnalysisContext, net_name: str) -> bool:
    """A net with SDA / SCL in its name that is another kind of signal. A net with a
    pull-up (a fitted resistor to a supply rail other than ground) is I2C. The words
    are read from the net's own name, never from its sheet path.

    - A 3-wire SPI line: a display's ``LCD_SDA`` / ``LCD_SCL`` next to ``LCD_CS`` or
      ``LCD_DC``. The net's family is every net whose own name (sheet path aside) has
      the same text around the SDA / SCL word. A chip-select or data/command sibling
      makes the family SPI, unless it has its own SPI clock and data-in nets as well
      (then SDA / SCL are a separate I2C bus). Outside display names, an IC pin named
      SDA / SCL keeps the net I2C (a sensor with a strapped CS).
    - A numbered word with no partner line in the design (``SDA12`` on a sound CPU's
      address bus, no SCL net anywhere) and no IC pin named SDA / SCL.
    - A serial audio data line (``SAI2_SDA``).
    - The line side of a differential I2C buffer (``DIFF_I2C_SDA_P`` on a PCA9615 DSDAP
      pin), whatever resistors it carries.
    """
    if differential_i2c_net(ctx, net_name):
        return True
    leaf = shown_leaf(net_name).upper()
    word = None
    for word in _I2C_LINE_WORD.finditer(leaf):
        pass
    if word is None:
        return False
    pins = ctx.nets.get(net_name, {}).get("pins", [])
    for p in pins:
        comp = ctx.comp_lookup.get(p["component"])
        if comp and comp.get("type") == "resistor" and is_fitted(comp):
            far = [n for n in ctx.get_two_pin_nets(p["component"]) if n and n != net_name]
            if far and ((ctx.is_power_net(far[0]) and not ctx.is_ground(far[0]))
                        or rail_behind_bridged_jumper(ctx, far[0])):
                return False
    if _SAI_WORD.search(leaf):
        return True

    def i2c_pin_on_net():
        return any(
            ctx.comp_lookup.get(p["component"], {}).get("type") == "ic" and any(
                _I2C_PIN_WORD.match(w)
                for w in re.split(r"[^A-Z0-9]+", (p.get("pin_name") or "").upper()) if w)
            for p in pins)

    if word.group(2):
        if "I2C" not in leaf:
            partner = I2C_SCL_WORD if word.group(1) == "SDA" else I2C_SDA_WORD
            if not any(partner.search(n.upper()) for n in ctx.nets) and not i2c_pin_on_net():
                return True
        return False  # a numbered bus (MCU_SCL2) is not a display's serial line
    prefix, suffix = leaf[:word.start()], leaf[word.end():]
    if not (prefix or suffix):
        return False  # a bare SDA / SCL has no family
    siblings = []
    for other in ctx.nets:
        o = shown_leaf(other).upper()
        if (other != net_name and len(o) > len(prefix) + len(suffix)
                and o.startswith(prefix) and o.endswith(suffix)):
            siblings.append(o[len(prefix):len(o) - len(suffix)])
    if not any(_SPI_SELECT_WORD.match(w) for w in siblings):
        return False
    if (any(_SPI_CLOCK_WORD.match(w) for w in siblings)
            and any(_SPI_DATA_IN_WORD.match(w) for w in siblings)):
        return False
    return bool(_DISPLAY_NET_WORD.search(leaf)) or not i2c_pin_on_net()


# SolderJumper_3_Bridged12, SolderJumper-3_P1.3mm_Bridged2Bar12_..., SolderJumper_2_Bridged
_BRIDGED_PADS = re.compile(r"bridged(?:2bar)?(\d*)")


def bridged_jumper_pads(comp: dict, pin_count: int) -> frozenset[str]:
    """The pad numbers a jumper joins as built: ``SolderJumper_3_Bridged12`` joins pads 1
    and 2, ``..._Bridged123`` all three, a two-pad ``..._Bridged`` both. The footprint
    name is read first (it is the copper), then the symbol name; an ``_Open`` footprint
    joins nothing whatever the symbol says. Empty for an open or unfitted jumper and for
    a three-pad name that does not say which pads."""
    if comp.get("type") != "jumper" or not is_fitted(comp):
        return frozenset()
    footprint = comp.get("footprint") or ""
    if "_open" in footprint.lower():
        return frozenset()
    for name in (footprint, comp.get("lib_id") or ""):
        m = _BRIDGED_PADS.search(name.rsplit(":", 1)[-1].lower())
        if m:
            if m.group(1):
                return frozenset(m.group(1))
            return frozenset(("1", "2")) if pin_count == 2 else frozenset()
    return frozenset()


def network_far_net(ctx: AnalysisContext, pin: dict) -> str | None:
    """The net at the other end of the resistor-network element that *pin* belongs to:
    R1.1 and R1.2 on a pack, R1 and common on a bussed network. None for a symbol that does not
    name its pins that way, and for the pin named common, which has no single far end. Of a bussed
    network drawn in units (R1.2, R2.2, ...) only R1.2 is read, and only when the shared pin is named
    R1.1 (some symbols name it R1)."""
    m = re.fullmatch(r'(R\d+)(?:\.([12]))?', pin.get('pin_name') or '', re.I)
    ref = pin['component']
    # A reference that several networks share (RN?) does not tell their pins apart; the units of one
    # network share it too.
    units = [c.get('unit') for c in ctx.components if c['reference'] == ref]
    if not m or len(set(units)) < len(units):
        return None
    far = f'{m.group(1)}.{3 - int(m.group(2))}'.lower() if m.group(2) else 'common'
    for number, (net, _) in ctx.ref_pins.get(ref, {}).items():
        for p in ctx.nets.get(net, {}).get('pins', []):
            if (p['component'] == ref and p['pin_number'] == number
                    and (p.get('pin_name') or '').lower() == far):
                return net
    return None


def resistor_far_net(ctx: AnalysisContext, pin: dict, net_name: str) -> str | None:
    """The net behind the resistor, or the resistor-network element, that *pin* on *net_name*
    belongs to; None for a pin of another part."""
    kind = ctx.comp_lookup.get(pin['component'], {}).get('type')
    if kind == 'resistor_network':
        return network_far_net(ctx, pin)
    if kind != 'resistor':
        return None
    n1, n2 = ctx.get_two_pin_nets(pin['component'])
    return n2 if n1 == net_name else n1


def rail_behind_bridged_jumper(ctx: AnalysisContext, net: str | None) -> str | None:
    """The supply rail other than ground that *net* reaches through net ties, or through pads a
    jumper joins as built (a pull-up's far side on a cuttable I2C pull-up jumper); else None. One
    jumper only, and a pad the jumper leaves open is not followed, so a VCC / GND select jumper
    bridged to VCC reaches VCC only. Nets that net ties join to ground reach no rail."""
    if not net:
        return None
    conductor = ctx.conductor(net)
    if len(conductor) > 1 and any(ctx.is_ground(n) for n in conductor):
        return None
    for other in conductor:
        if other != net and ctx.is_power_net(other):
            return other
    for p in ctx.nets.get(net, {}).get("pins", []):
        ref = p["component"]
        comp = ctx.comp_lookup.get(ref)
        if not comp or comp.get("type") != "jumper":
            continue
        pins = ctx.ref_pins.get(ref) or {}
        pads = bridged_jumper_pads(comp, len(pins))
        if p["pin_number"] not in pads:
            continue
        for pad in sorted(pads):
            other = (pins.get(pad) or (None, None))[0]
            if other and other != net and ctx.is_power_net(other) and not ctx.is_ground(other):
                return other
    return None


# CAN transceivers, and controllers that hold or drive one, by part-number stem. Families that
# share a stem with other buses are listed by block: SN65HVD10-24 and 3x / 7x are RS-485, TJA1020-1029
# LIN, TJA1080-1089 FlexRay, TJA1100-1121 Ethernet PHYs, MAX3301E a USB transceiver.
CAN_TRANSCEIVER_KEYWORDS = (
    "sn65hvd230", "sn65hvd231", "sn65hvd232", "sn65hvd233", "sn65hvd234", "sn65hvd235",
    "sn65hvd25", "sn65hvd104", "sn65hvd105", "sn65hvda1040", "sn65hvda54",
    # Microchip: MCP2510 / 2515 / 2517FD / 2518FD controllers; mcp2562 also takes the MCP25625
    "mcp251", "mcp2551", "mcp2561", "mcp2562", "mcp2542", "mcp2544", "mcp2557", "mcp2558",
    "ata6561",
    # NXP TJA104x / TJA105x, TJA1145 (partial networking), TJA115x (secure CAN), TJA14xx
    "tja104", "tja105", "tja1145", "tja115", "tja14",
    # TI TCAN33x / TCAN34xx / TCAN10xx / TCAN14xx, ISO1042 / 1044 / 1050, ISOW1044
    "tcan33", "tcan34", "tcan10", "tcan14", "iso1042", "iso1044", "iso1050", "isow1044",
    # Maxim MAX3050-3059 (MAX305 is an analog switch), MAX3301x / 3304x / 3305x
    "max3050", "max3051", "max3053", "max3054", "max3055", "max3056", "max3057", "max3058", "max3059",
    "max33011", "max33012", "max33014", "max33015", "max33040", "max33041", "max33042", "max33053", "max33054",
    # onsemi NCV734x, Infineon TLE925x, ADI ADM305x, SIT1042 / SIT1050
    "ncv734", "tle925", "adm305", "sit104", "sit105",
)

_CAN_SPLIT_PIN_NAMES = ("SPLIT", "VSPLIT", "VREF", "REF")
CAN_H_PIN_NAMES = ('CANH', 'CAN_H', 'CANHI', 'CAN_HIGH')
CAN_L_PIN_NAMES = ('CANL', 'CAN_L', 'CANLO', 'CAN_LOW')
_CAN_NUMBERED_LINE = re.compile(r"(?<![A-Z0-9])(?:M|FD)?CAN_?\d+_?(H(?:IGH)?|L(?:OW)?)(?![A-Z0-9])")


def can_pin_pair(ctx: AnalysisContext, ref: str) -> tuple[str, str] | None:
    """A transceiver's (CANH net, CANL net) when both pins reach something else, on the sheet or
    through a global or hierarchical label: a no-connect, or a pin alone on a net that does not
    leave the sheet, is no bus."""
    h_net = get_pin_net(ctx, ref, CAN_H_PIN_NAMES)
    l_net = get_pin_net(ctx, ref, CAN_L_PIN_NAMES)
    if not h_net or not l_net or h_net == l_net:
        return None
    for net in (h_net, l_net):
        info = ctx.nets.get(net, {})
        leaves = any(lb.get("type") in ("global_label", "hierarchical_label")
                     for lb in info.get("labels") or [])
        if (len(info.get("pins", [])) < 2 and not leaves) or info.get("no_connect"):
            return None
    return h_net, l_net


def can_line(net_name: str, letter: str) -> bool:
    """True for a CAN bus line net of the given side ('H' or 'L'): CANH, CAN_H and the
    numbered forms CAN1H, CAN1_H, CAN_2_H, CAN1_HIGH, MCAN0_H. ``CAN1_HS``, ``CAN0_LED`` and
    ``TCAN1_L`` are other signals."""
    upper = net_name.upper()
    if "CAN" + letter in upper or "CAN_" + letter in upper:
        return True
    m = _CAN_NUMBERED_LINE.search(upper)
    return bool(m and m.group(1)[0] == letter)


def can_split_termination(ctx: AnalysisContext, canh_net: str, canl_net: str
                          ) -> tuple[float, str, str, bool] | None:
    """Split termination: one 50-75 ohm resistor from each bus line to a shared midpoint.

    Returns ``(total ohms, CANH resistor, CANL resistor, fitted)``. The midpoint may carry
    only capacitors and a transceiver's SPLIT / VREF pin; two such resistors into a rail,
    a bias divider or any other part are not read as termination.
    """
    def legs(net):
        out = []
        for p in ctx.nets.get(net, {}).get("pins", []):
            comp = ctx.comp_lookup.get(p["component"])
            ohms = ctx.parsed_values.get(p["component"])
            if comp and comp["type"] == "resistor" and ohms and 50 <= ohms <= 75:
                n1, n2 = ctx.get_two_pin_nets(p["component"])
                far = n2 if n1 == net else n1
                if far and far not in (canh_net, canl_net):
                    out.append((p["component"], ohms, far, not is_fitted(comp)))
        return out

    on_bus = {p["component"] for net in (canh_net, canl_net)
              for p in ctx.nets.get(net, {}).get("pins", [])}
    unfitted = None
    for ref_h, ohms_h, mid, dnp_h in legs(canh_net):
        if ctx.is_power_net(mid) or ctx.is_ground(mid):
            continue
        for ref_l, ohms_l, mid_l, dnp_l in legs(canl_net):
            if mid_l != mid or ref_l == ref_h:
                continue
            others = [p for p in ctx.nets.get(mid, {}).get("pins", [])
                      if p["component"] not in (ref_h, ref_l)]
            # a SPLIT / VREF pin counts only on the part that drives these bus lines
            if all(ctx.comp_lookup.get(p["component"], {}).get("type") == "capacitor"
                   or (p["component"] in on_bus
                       and (p.get("pin_name") or "").upper().strip("~{}") in _CAN_SPLIT_PIN_NAMES)
                   for p in others):
                found = (ohms_h + ohms_l, ref_h, ref_l, not (dnp_h or dnp_l))
                if found[3]:
                    return found
                unfitted = unfitted or found
    return unfitted


def can_other_termination(ctx: AnalysisContext, canh_net: str, canl_net: str
                          ) -> tuple[list[str], list[str], list[str]] | None:
    """A fitted terminator that is not one resistor or a plain split pair across the transceiver's
    two lines: beyond a common-mode choke or 0 ohm links, a split pair with a jumper on its
    midpoint, one that a jumper, switch or small header puts in, or a resistor in a terminator's
    place whose value cannot be read, which is no evidence that the terminator is missing.

    Returns ``(resistors, switches, unreadable)``: the parts in series from one line to the other,
    without 0 ohm links, and those of the resistors whose value cannot be read; no switches means
    the terminator is always in. Whether a jumper is closed is not read.
    """
    on_bus = {p["component"] for net in (canh_net, canl_net) for p in ctx.nets.get(net, {}).get("pins", [])}

    def nets_of(ref):
        return list(dict.fromkeys(net for net, _ in ctx.ref_pins.get(ref, {}).values() if net))

    def by_hand(comp):
        """A jumper, a switch or a header of up to 2x3 pins; a larger connector is the bus's own."""
        return (comp.get("type") in ("jumper", "switch")
                or comp.get("type") == "connector" and len(comp.get("pins", [])) <= 6)

    def series_net(net, kind):
        """Only the terminator's own parts sit on the net: no rail, no other signal. Around an
        unreadable resistor that is two resistors and capacitors, nothing else."""
        if ctx.is_ground(net):
            return False
        resistors, reference = set(), False
        for p in ctx.nets.get(net, {}).get("pins", []):
            comp = ctx.comp_lookup.get(p["component"], {})
            if comp.get("type") == "resistor":
                resistors.add(p["component"])
            elif (p["component"] in on_bus
                  and (p.get("pin_name") or "").upper().strip("~{}") in _CAN_SPLIT_PIN_NAMES):
                reference = True
            elif not (comp.get("type") == "capacitor" or (by_hand(comp) and kind != "unreadable")):
                return False
        # a midpoint on the transceiver's own reference pin may have a name that reads as a rail (2Vref)
        if ctx.is_power_net(net) and not reference:
            return False
        return kind != "unreadable" or len(resistors) <= 2

    ways_on: dict[str, list[tuple]] = {}

    def steps(net):
        """``(far net, ohms, resistors, switches)`` for each way on; resistors in parallel are one,
        with None for the ohms when a value cannot be read."""
        if net not in ways_on:
            ways_on[net] = out = []
            parallel: dict[tuple[str, bool], list[str]] = {}
            for ref in dict.fromkeys(p["component"] for p in ctx.nets.get(net, {}).get("pins", [])):
                comp = ctx.comp_lookup.get(ref) or {}
                far_nets = [n for n in nets_of(ref) if n != net]
                if by_hand(comp):
                    out.extend((far, 0.0, [], [ref]) for far in far_nets)
                elif comp.get("type") == "resistor" and len(far_nets) == 1 and is_fitted(comp):
                    readable = ctx.parsed_values.get(ref) is not None
                    parallel.setdefault((far_nets[0], readable), []).append(ref)
            for (far, readable), refs in parallel.items():
                ohms = [ctx.parsed_values[r] for r in refs] if readable else []
                out.append((far, None if not readable else 1 / sum(1 / v for v in ohms) if all(ohms) else 0.0,
                            refs, []))
        return ways_on[net]

    def path(start, end, kind, low):
        """The shortest way from *start* to *end* of that kind: "fixed", "switched" (a switch is in
        it) or "unreadable" (no switch, and a resistor whose value cannot be read)."""
        # a switched one may be half of a parallel terminator (240 ohms)
        high = 250 if kind == "switched" else 150
        queue = deque([(start, 0.0, [], [], {start}, [])])
        reached = set()  # a net is entered once for each resistance on the way to it
        while queue:
            net, total, resistors, switches, seen, unreadable = queue.popleft()
            for far, ohms, more, by in steps(net):
                if (far in seen or (by and kind != "switched") or (ohms is None and kind != "unreadable")
                        or total + (ohms or 0.0) > high):
                    continue
                # both sides of a terminator can go through one switch or header
                way = (total + (ohms or 0.0), resistors + more, switches + [s for s in by if s not in switches])
                odd = unreadable + (more if ohms is None else [])
                if far == end:
                    if odd or (way[0] >= low and bool(way[2]) == (kind == "switched")
                               and kind != "unreadable"):
                        return [r for r in way[1] if ctx.parsed_values.get(r) != 0], way[2], odd
                    continue
                state = (far, round(way[0], 3), bool(way[2]), bool(odd))
                if len(seen) < 5 and state not in reached and series_net(far, kind):
                    reached.add(state)
                    queue.append((far, *way, seen | {far}, odd))
        return None

    # 60 ohms stands for both ends of a bus; straight across the transceiver's own lines it is
    # left to the caller, which asks for 120
    pairs = [(canh_net, canl_net, 100)]
    for p in ctx.nets.get(canh_net, {}).get("pins", []):
        if ctx.comp_lookup.get(p["component"], {}).get("type") in ("inductor", "filter", "ferrite_bead"):
            nets = nets_of(p["component"])
            if len(nets) == 4 and canl_net in nets:
                pairs.append((*(n for n in nets if n not in (canh_net, canl_net)), 50))
    for kind in ("fixed", "switched", "unreadable"):
        for a, b, low in pairs:
            found = path(a, b, kind, low)
            if found:
                return found
    return None


def get_components_by_type(
    ctx: AnalysisContext,
    comp_type: str | tuple[str, ...],
    with_parsed_values: bool = False,
) -> list[dict]:
    """Filter ctx.components by type, optionally requiring a parsed value.

    Args:
        comp_type: Single type string or tuple of types.
        with_parsed_values: If True, only include components whose reference
            appears in ``ctx.parsed_values``.
    """
    if isinstance(comp_type, str):
        comp_type = (comp_type,)
    result = [c for c in ctx.components if c["type"] in comp_type]
    if with_parsed_values:
        result = [c for c in result if c["reference"] in ctx.parsed_values]
    return result


def get_unique_ics(ctx) -> list:
    """Return deduplicated list of IC components.

    Components with duplicate references are collapsed: the list keeps the
    position of a reference's first occurrence and the record of its last.
    """
    return list({c["reference"]: c for c in ctx.components if c["type"] == "ic"}.values())


def match_ic_keywords(component: dict, keywords: list[str] | tuple[str, ...]) -> bool:
    """Check if an IC's value+lib_id contains any of the given keywords.

    Performs case-insensitive matching against the concatenation of the
    component's ``value`` and ``lib_id`` fields.  Only matches components
    with ``type == 'ic'``.
    """
    if component.get("type") != "ic":
        return False
    val_lib = (component.get("value", "") + " " + component.get("lib_id", "")).lower()
    return any(k in val_lib for k in keywords)


def symbol_name(lib_id: str) -> str:
    """The symbol part of a lib_id, without its library nickname or a rescue library's suffix.

    KiCad's rescue renames a symbol after where it came from: ``<name>-RESCUE-<project>`` (KiCad 4/5),
    or ``<name>-<library>`` in a ``<project>-rescue`` library. A symbol rescued twice also carries the
    earlier rescue library, named after the project (``<name>-<library>-<project>-rescue``); the
    project name can hold dashes, so only the text before the first dash is kept. The nickname
    ends at the first ``:``, as in KiCad. The original case is kept; callers lowercase.
    """
    sym = (lib_id or "").split(":", 1)[-1]
    if "-RESCUE-" in sym:
        return sym.split("-RESCUE-", 1)[0]
    if sym.lower().endswith("-rescue"):
        return sym.split("-", 1)[0]
    return sym


def part_label(comp: dict) -> str:
    """What names a part in finding text: its Value, else its symbol name, else the empty string."""
    return (comp.get("value") or "").strip() or symbol_name(comp.get("lib_id") or "").strip()


def match_family(comp: dict, families: dict[str, Iterable[str]]) -> str | None:
    """Return the family of a part's longest keyword, or None.

    Reads the first of ``mpn``, ``value``, ``lib_id`` that contains any keyword
    (case-insensitive substring); of ``lib_id`` only the symbol name counts (see
    ``symbol_name``), since the library nickname and a rescue suffix name a library or
    project, not the part. A tie in length between two
    families is None.
    ``families`` holds one detector's own tables; never pool families across
    detectors, since a part can belong to one family in each.
    """
    for field in ("mpn", "value", "lib_id"):
        text = comp.get(field) or ""
        if field == "lib_id":
            text = symbol_name(text)
        text = text.lower()
        if not text:
            continue
        best: dict[str, int] = {}
        for fam, keywords in families.items():
            n = max((len(k) for k in keywords if k in text), default=0)
            if n:
                best[fam] = n
        if best:
            top = max(best.values())
            winners = [f for f, n in best.items() if n == top]
            return winners[0] if len(winners) == 1 else None
    return None


# TVS/ESD part-name fragments: the protection-device and USB VBUS keyword sets, plus
# families without either word in their names (SRV05, SM712, CDSOT, USBUF/USBULC,
# NUF2/STF202 USB filters, AOZ89xx, H5VU, CM121x/CM123x, BSD5C, SP300x/SP301x,
# Wurth 82400xxx, CDDFN, ECMF, SN65220, SP72x, SMDA, ESDA).  Not "sp30": SP30xx also names
# RS-485 transceivers.
_PROTECTION_KEYWORDS = ("tvs", "esd", "pesd", "prtr", "usblc", "sp0", "tpd", "ip4", "rclamp",
                        "smaj", "smbj", "p6ke", "1.5ke", "lesd", "nup", "srv05", "sm712", "cdsot",
                        "usbuf", "usbulc", "nuf2", "stf202", "aoz89", "h5vu", "cm121", "cm123",
                        "bsd5c", "sp300", "sp301", "82400", "cddfn", "ecmf",
                        "sn65220", "sp72", "smda", "esda")
_DRIVER_PIN_TYPES = ("output", "tri_state", "power_out")


def _only_this_part_drives(ctx: AnalysisContext, ref: str, net: str) -> bool:
    """True when every other part on *net* has passive pins and *ref* has no input there.

    Such a net is a clamp's own supply/reference node (an ESD array's VP pin left open or
    decoupled), not a line the part protects.
    """
    pins = [p for p in ctx.nets.get(net, {}).get("pins", []) if not p["component"].startswith("#")]
    return (all(p.get("pin_type") == "passive" for p in pins if p["component"] != ref)
            and not any(p.get("pin_type") == "input" for p in pins if p["component"] == ref))


# In the name of a part that is no diode a keyword counts at the start of a word (JESD21, HIP4082,
# DIP40 and ESP03 hold one inside), and these only in a narrower form: SP0256 is a speech chip,
# IP485x are SD-card level translators, iP4 is a phone's connector, Toshiba TPD4207F drives motors,
# TVSOP is a package.
_IC_NAME_FORMS = {"tvs": r"tvs(?!op)", "sp0": r"sp0[35]", "ip4": r"ip4(?!85)\d", "nup": r"nup\d",
                  "tpd": r"tpd(?!\d{4})", "usbuf": r"usbuf\d", "smda": r"smda\d"}
# Distinctive names also count behind a maker's prefix (SESRV05, PSM712, TPUSBLC6, TPESD0504).
_PROTECTION_IC_NAME = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(_IC_NAME_FORMS.get(k, re.escape(k)) for k in _PROTECTION_KEYWORDS)
    + r")|usblc|srv05|sm712|smaj|(?:pesd|esda)\d")
# Parts a protection library also holds that switch a supply and clamp no line: the STEF e-fuses
# (STEF4S, ST DocID025259 Rev 2 p1) and the NCP349 / NCP361 overvoltage protection controllers.
_SUPPLY_PROTECTOR = re.compile(r"(?<![a-z0-9])(?:stef\d|ncp3(?:49|61)(?!\d))")


def names_protection(text: str) -> bool:
    """*text*, the name of an IC or a module, holds an ESD / TVS part name."""
    return bool(_PROTECTION_IC_NAME.search(text.lower()))


def is_protection_ic(comp: dict) -> bool:
    """An IC named as an ESD / TVS array or port protector, or one from a Power_Protection library:
    its supply pins draw microamperes (TPD6S300A 90 uA, STEF4S 50 uA), not a load current."""
    if comp.get("type") != "ic":
        return False
    lib = comp.get("lib_id") or ""
    return "power_protection:" in lib.lower() or names_protection((comp.get("value") or "") + " " + lib)


def is_esd_array_ic(comp: dict) -> bool:
    """A protection IC that clamps the lines it sits on; an e-fuse or overvoltage controller does
    not. A value that names an array outranks the symbol it is drawn on."""
    value = (comp.get("value") or "").lower()
    if not is_protection_ic(comp) or _SUPPLY_PROTECTOR.search(value):
        return False
    return names_protection(value) or not _SUPPLY_PROTECTOR.search(
        symbol_name(comp.get("lib_id") or "").lower())


# Value words that mark a part not fitted. A do-not word counts anywhere as a whole word
# ("DNP", "0R DNP", "120,DNF", "220pF (DNI)"); a two-letter mark counts as the first word, alone
# or before the alternate value ("NC", "NA(10k/R0402)", "N~{C}10pF", "NI/0.3pF").
NOFIT_VALUE_WORDS = ("DNP", "DNF", "DNI", "DNS", "DNL", "DNM", "NOPOP", "NOFIT", "UNFITTED",
                     "NOSTUFF", "NOLOAD", "DNE")
NOFIT_VALUE_MARKS = ("NC", "NF", "NI", "NM", "NP", "NA")
# Types on which a mark written with points or a stroke may stand beside a value ("10k (N.C.)").
_VALUED_TYPES = ("resistor", "capacitor", "inductor", "ferrite_bead", "diode", "led")
_NOFIT_TOKEN_SPLIT = re.compile(r"[\s,;()]+")
_NOFIT_VALUE_PHRASE = re.compile(r"^(?:DO NOT (?:POPULATE|PLACE|FIT|MOUNT|INSTALL|STUFF)"
                                 r"|NOT (?:FITTED|MOUNTED|POPULATED|INSTALLED|PLACED|USED)"
                                 r"|NO (?:POP|FIT|STUFF|LOAD))(?![A-Z0-9])")
_NOFIT_VALUE_SPLIT = re.compile(r"[\s/,;()\-]+")


def _has_punctuated_nofit_mark(value: str, ctype: str | None) -> bool:
    """*value* (upper case) holds N/F, N.F., D.N.P., N.C., N/P or N.P. as a whole token. The first
    three count anywhere, but "100 N.F." on a capacitor is nanofarads. N.C. can be a contact and
    N/P a transistor pair, so beside other text they count only on a passive, diode or LED, and only
    when every other token starts with a digit: a relay can be typed by its reference letter alone
    ("COM N.C.", "Reed N.C." on RY1). "10uF N/P" on a capacitor is non-polar."""
    tokens = [t.rstrip(".") for t in _NOFIT_TOKEN_SPLIT.split(value) if t]
    if "D.N.P" in tokens:
        return True
    for i, token in enumerate(tokens):
        if token in ("N/F", "N.F") and not (
                ctype == "capacitor" and i and re.fullmatch(r"[\d.]+", tokens[i - 1])):
            return True
    marks = [t for t in tokens if t in ("N.C", "N/P", "N.P")]
    if not marks or len(tokens) > 1 and not (
            ctype in _VALUED_TYPES and all(t[:1].isdigit() for t in tokens if t not in marks)):
        return False
    if "N.C" in marks:  # a test point's value names its signal
        return tokens[-1] == "N.C" and ctype not in ("jumper", "switch", "relay", "test_point")
    return ctype != "transistor" and (ctype != "capacitor" or tokens[0] in marks)


def has_nofit_value(comp: dict) -> bool:
    """The part's Value marks it not fitted. NC on a jumper, switch or relay, or listed with COM /
    NO (a relay's contact labels), is a normally closed contact; NP on a transistor names an NPN /
    PNP model."""
    value = re.sub(r"~\{([^}]*)\}", r"\1 ", comp.get("value") or "").upper()
    words = [w for w in _NOFIT_VALUE_SPLIT.split(value) if w]
    if not words:
        return False
    if any(w in NOFIT_VALUE_WORDS for w in words) or _NOFIT_VALUE_PHRASE.match(" ".join(words)):
        return True
    ctype = comp.get("type")
    if _has_punctuated_nofit_mark(value, ctype):
        return True
    if words[0] not in NOFIT_VALUE_MARKS:
        return False
    if words[0] == "NC":
        return ctype not in ("jumper", "switch", "relay") and "COM" not in words and "NO" not in words
    return not (words[0] == "NP" and ctype == "transistor")


def is_fitted(comp: dict) -> bool:
    """False for a part marked DNP, excluded from the board, or valued as not fitted."""
    return not (comp.get("dnp") or comp.get("on_board") is False or has_nofit_value(comp))


# IEC 60384-14 safety class: Y1 / Y2 (or X1Y2) capacitors bridge an isolation barrier.
_SAFETY_CLASS_RE = re.compile(r"(?<![A-Za-z0-9])(?:X1)?Y[12](?![A-Za-z0-9])", re.IGNORECASE)


def is_safety_rated_cap(comp: dict) -> bool:
    """A Y-class or isolation-barrier capacitor: its value names a rating of 1 kV or more or a
    Y1/Y2 safety class."""
    value = comp.get("value") or ""
    rating = highest_rated_voltage(value)
    return (rating is not None and rating >= 1000) or bool(_SAFETY_CLASS_RE.search(value))


# What a description calls a clamp IC. "... with ESD protection" or "overvoltage protection"
# describes a transceiver, switch or regulator, so the bare word does not count.
_CLAMP_IC_WORDS = re.compile(r"\btvs\b|transient[- ]?voltage[- ]?suppress|\btransil\b"
                             r"|\besd (?:protection |suppression )?(?:diode|array|device)"
                             r"|\bprotection (?:diode|array)|data[- ]?line protection")


def _names_clamp_ic(comp: dict) -> bool:
    """An IC a protection library holds (Power_Protection and the like), or one whose
    description or symbol keywords call it a TVS / ESD clamp."""
    lib = (comp.get("lib_id") or "").lower()
    if "protection" in lib.split(":", 1)[0] or any(
            k in lib + " " + (comp.get("value") or "").lower()
            for k in ("esd_protection", "tvs_array", "sn65220")):
        return True
    words = " ".join((comp.get("description") or "", comp.get("keywords") or "")).lower()
    return bool(_CLAMP_IC_WORDS.search(words))


def is_protection_part(comp: dict, ctx: AnalysisContext, pair_suffixes) -> bool:
    """True when *comp* is a clamp (TVS/ESD diode or array, varistor), not a protected device.

    SPICE source symbols and unfitted parts (DNP, off the board or valued as not fitted) never
    count.  An IC without a protection name still counts when it only reaches ground, supplies,
    at most one node of its own (open or decoupled) and differential-pair lines (upper-case net
    suffixes in *pair_suffixes*) and drives none of them: an unnamed ESD array.
    """
    if not is_fitted(comp) or (comp.get("lib_id") or "").startswith("Simulation_SPICE:"):
        return False
    ctype = comp.get("type")
    if ctype in ("varistor", "surge_arrester"):
        return True
    if ctype == "diode":
        return is_tvs_diode(comp)
    if ctype not in ("ic", "other"):
        return False
    if names_protection(" ".join((comp.get("value") or "", comp.get("lib_id") or "", comp.get("mpn") or ""))):
        return True
    if ctype != "ic":
        return False
    # A part that drives a pin is a transceiver or buffer even when its description
    # mentions its own ESD rating ("CAN transceiver with ESD protection").
    ref = comp.get("reference")
    if any(p.get("type") in _DRIVER_PIN_TYPES
           for c in ctx.components if c.get("reference") == ref for p in c.get("pins") or []):
        return False
    if _names_clamp_ic(comp):
        return True
    if classify_ic_function(comp.get("lib_id", ""), comp.get("value", ""),
                            comp.get("description", "")) not in ("protection", "other_ic"):
        # Named as something else (a transceiver, an MCU, a bridge): not an unnamed array.
        return False
    nets = {net for net, _ in ctx.ref_pins.get(ref, {}).values() if net}
    if not any(ctx.is_ground(n) for n in nets):
        return False
    suffixes = tuple(pair_suffixes)
    pair_lines = own_nodes = 0
    for n in sorted(nets):
        if ctx.is_ground(n) or ctx.is_power_net(n) or is_earth_name(n):
            continue
        if net_leaf(n).upper().endswith(suffixes):
            pair_lines += 1
        elif _only_this_part_drives(ctx, ref, n):
            own_nodes += 1
        else:
            return False
    # One own node is an array's VP/VBUS pin; an MCU or switch leaves several such nets.
    return pair_lines >= 2 and own_nodes <= 1


_PARALLEL_VALUE_NOUN = {"resistor": "resistors", "inductor": "inductors", "capacitor": "caps"}


def parallel_groups(ctx: AnalysisContext, comp_type: str) -> dict[str, dict]:
    """``{member_ref: group}`` for two-terminal parts of ``comp_type`` (resistor, inductor
    or capacitor) that share both nets; every such part has a group, alone or not.

    A group is ``{"refs": [sorted refs], "nets": (n1, n2), "value": float | None}``;
    ``refs[0]`` represents it.  Resistors and inductors combine as 1/sum(1/x), capacitors
    as sum(x); a lone member keeps its parsed value.  A member whose value did not parse
    makes the value None.  An unfitted part (DNP or off the board) beside a fitted one maps
    to a one-ref group marked ``"excluded"``.  Potentiometers and networks (not two pins)
    and parts sharing a reference with another part have no group.
    """
    cache = ctx.parallel_group_cache
    if comp_type in cache:
        return cache[comp_type]
    of_type = [c for c in ctx.components if c.get("type") == comp_type]
    ref_count: dict[str, int] = {}
    for comp in of_type:
        ref_count[comp["reference"]] = ref_count.get(comp["reference"], 0) + 1
    by_nets: dict[frozenset, dict[str, bool]] = {}
    nets_of: dict[frozenset, tuple[str, str]] = {}
    for comp in of_type:
        ref = comp["reference"]
        if ref_count[ref] != 1 or len(ctx.ref_pins.get(ref, {})) != 2:
            continue
        n1, n2 = ctx.get_two_pin_nets(ref)
        if not n1 or not n2 or n1 == n2:
            continue
        key = frozenset((n1, n2))
        by_nets.setdefault(key, {})[ref] = is_fitted(comp)
        nets_of.setdefault(key, (n1, n2))
    groups: dict[str, dict] = {}
    for key, members in by_nets.items():
        fitted = sorted(r for r, fit in members.items() if fit)
        refs = fitted or sorted(members)
        if fitted:
            for r in sorted(set(members) - set(fitted)):
                groups[r] = {"refs": [r], "nets": nets_of[key], "value": None, "excluded": True}
        vals = [ctx.parsed_values.get(r) for r in refs]
        if any(v is None for v in vals):
            value = None
        elif len(vals) == 1:
            value = vals[0]
        elif comp_type == "capacitor":
            value = sum(vals)
        elif any(v <= 0 for v in vals):
            value = 0.0
        else:
            value = 1.0 / sum(1.0 / v for v in vals)
        group = {"refs": refs, "nets": nets_of[key], "value": value}
        for r in refs:
            groups[r] = group
    cache[comp_type] = groups
    return groups


def _group_of(ctx: AnalysisContext, ref: str) -> dict | None:
    comp = ctx.comp_lookup.get(ref)
    if not comp or comp.get("type") not in _PARALLEL_VALUE_NOUN:
        return None
    return parallel_groups(ctx, comp["type"]).get(ref)


def group_reps(ctx: AnalysisContext, components: list[dict]) -> list[dict]:
    """``components`` with each parallel group reduced to its representative (first ref);
    groups whose value is unknown and unfitted parts beside fitted ones are dropped."""
    out = []
    seen: set[str] = set()
    for c in components:
        g = _group_of(ctx, c["reference"])
        if g is None:
            out.append(c)
            continue
        rep = g["refs"][0]
        if g.get("excluded") or g["value"] is None or rep in seen:
            continue
        seen.add(rep)
        out.append(ctx.comp_lookup[rep])
    return out


def group_value(ctx: AnalysisContext, ref: str) -> float | None:
    """The equivalent value of ``ref``'s parallel group, else its own parsed value."""
    g = _group_of(ctx, ref)
    return ctx.parsed_values.get(ref) if g is None else g["value"]


def group_members(ctx: AnalysisContext, ref: str) -> list[str]:
    """Every fitted member of ``ref``'s parallel group, sorted; ``[ref]`` when alone."""
    g = _group_of(ctx, ref)
    return list(g["refs"]) if g else [ref]


def group_part(ctx: AnalysisContext, ref: str, unit_key: str) -> dict:
    """The part dict a detector records for ``ref``'s parallel group:
    ``{"ref", "value", unit_key, "parallel_refs"?}`` (``parallel_refs`` only for more
    than one member; capacitor groups also keep ``parallel_caps``)."""
    g = _group_of(ctx, ref)
    if not g or len(g["refs"]) == 1:
        return {"ref": ref, "value": ctx.comp_lookup[ref]["value"], unit_key: group_value(ctx, ref)}
    comp_type = ctx.comp_lookup[ref]["type"]
    part = {"ref": g["refs"][0], "value": f"{len(g['refs'])} {_PARALLEL_VALUE_NOUN[comp_type]} parallel",
            unit_key: g["value"], "parallel_refs": list(g["refs"])}
    if comp_type == "capacitor":
        part["parallel_caps"] = list(g["refs"])
    return part


_SUPPLY_PIN_TYPES = ("power_in", "power_out")


def _is_led_node(ctx: AnalysisContext, net: str, pins: list[dict]) -> bool:
    """True when every part on a net other than resistors is an LED, no pin takes or gives
    power, and the net has a resistor that runs to a rail or to ground and none that runs
    elsewhere: the node LEDs share with their resistor, whatever its name.  A net that
    holds only LEDs, or LEDs and pull-ups to signals, is the rail itself."""
    types = [ctx.comp_lookup.get(p["component"], {}).get("type") for p in pins]
    if not ("led" in types and "resistor" in types and all(t in ("led", "resistor") for t in types)
            and not any(p.get("pin_type") in _SUPPLY_PIN_TYPES for p in pins)):
        return False
    for p in pins:
        if ctx.comp_lookup.get(p["component"], {}).get("type") != "resistor":
            continue
        a, b = ctx.get_two_pin_nets(p["component"])
        far = b if a == net else a
        if not far or not (ctx.is_ground(far) or ctx.is_power_net(far)):
            return False
    return True


def is_led_rail(ctx: AnalysisContext, net: str) -> bool:
    """True when *net* is a supply rail as an LED sees it: a net with a power symbol, or a
    power-like name with more than three pins that is not an LED node (``+5V_LED`` shared
    by parallel LEDs and their resistor, ``VBUS_LED_A``). Earth counts as one: the other
    parts on it are not the LED's."""
    if net in ctx.known_power_rails or is_earth_name(net):
        return True
    pins = ctx.nets.get(net, {}).get("pins", [])
    return ctx.is_power_net(net) and len(pins) > 3 and not _is_led_node(ctx, net, pins)


def led_string(ctx: AnalysisContext, ref: str) -> tuple[list[str], str | None, str | None]:
    """The series string *ref* belongs to: its LEDs in order, and the string's end nets on
    the side of pin 1 and of pin 2.  Two LEDs are in series when a net holds exactly their
    two pins.  A lone LED is a string of one ending on its own nets."""
    n1, n2 = ctx.get_two_pin_nets(ref)
    seen = {ref}

    def walk(net):
        chain = []
        while net and not ctx.is_ground(net) and not is_led_rail(ctx, net):
            pins = ctx.nets.get(net, {}).get("pins", [])
            others = [p["component"] for p in pins if p["component"] not in seen]
            if len(pins) != 2 or len(others) != 1:
                break
            nxt = others[0]
            if (ctx.comp_lookup.get(nxt, {}).get("type") != "led"
                    or len(ctx.ref_pins.get(nxt, {})) != 2):
                break
            seen.add(nxt)
            chain.append(nxt)
            a, b = ctx.get_two_pin_nets(nxt)
            net = b if a == net else a
        return chain, net

    up, end1 = walk(n1)
    down, end2 = walk(n2)
    return list(reversed(up)) + [ref] + down, end1, end2


def led_forward_voltage(comp: dict) -> float:
    """Nominal forward voltage for the LED's colour word, else LED_VF_DEFAULT."""
    color = led_color(comp)
    return LED_VF_BY_COLOR[color][0] if color else LED_VF_DEFAULT


_ADDRESSABLE_LED_WORDS = ("ws2812", "ws2813", "ws2815", "sk6812", "sk6805", "sk6803",
                          "apa102", "apa104", "sk9822", "ws2811", "neopixel", "dotstar",
                          "rgbc-2812", "in-pi55")


def is_addressable_led(comp: dict) -> bool:
    """An LED with its own driver (WS2812, SK6812, APA102, ...): one of the family words
    appears anywhere in its value or its whole lib_id, library nickname included. Such an
    LED sets its own current from its supply pins, so it has no series resistor."""
    val = (comp.get("value") or "").lower()
    lib = (comp.get("lib_id") or "").lower()
    return any(k in val or k in lib for k in _ADDRESSABLE_LED_WORDS)


# TVS series named without a protection word: Vishay/ST SMF, ST SM4T-SM15T, P4KE, SMCJ/SMDJ/SMLJ,
# 1.5SMC, 5KP and Vishay TPSMA-TPSMP. Not a bare SMA/SMB/SMC: those name rectifier packages too.
_TVS_FAMILIES = re.compile(r"(?<![a-z0-9])(?:smf\d|sm[468]t\d|sm15t\d|p4ke\d|smcj\d|smdj\d|smlj\d"
                           r"|1\.5smc\d|5kp\d|tpsm[abcp]\d)")
# What a description or symbol keywords call a clamp diode. Not a bare "ESD": "ESD sensitive"
# describes the part being protected.
_TVS_WORDS = re.compile(r"\btvs\b|transient[- ]?voltage[- ]?suppress|\btransil\b|transzorb"
                        r"|\besd (?:protection|suppress|diode)")


# What a value, part number or description calls a diode that is no clamp, and common Schottky,
# rectifier and switching series (SD103, SS34, RB521, 1N5819, 1N4007, 1N4148, BAT54). Not SS8050.
_RECTIFIER_WORDS = re.compile(r"schottky|\brectifier\b|\bswitching diode\b")
_RECTIFIER_SERIES = re.compile(r"(?<![a-z0-9])(?:sd10[13]|ss[1-3]\d(?!\d)|rb\d{3}|bat\d\d"
                               r"|1n(?:581[7-9]|582[0-2]|400[1-7]|4148))")


def _names_tvs(text: str) -> bool:
    return any(k in text for k in _PROTECTION_KEYWORDS) or bool(_TVS_FAMILIES.search(text))


def is_tvs_diode(comp: dict) -> bool:
    """A TVS or ESD clamp diode. In order: a protection name or TVS series in the value or MPN
    makes it one; a Schottky, rectifier or switching diode named there is none; a description that
    calls it one does; last the symbol's name or keywords, unless the description names a rectifier."""
    part = ((comp.get("value") or "") + " " + (comp.get("mpn") or "")).lower()
    if _names_tvs(part):
        return True
    if _RECTIFIER_WORDS.search(part) or _RECTIFIER_SERIES.search(part):
        return False
    description = (comp.get("description") or "").lower()
    if _TVS_WORDS.search(description):
        return True
    return not _RECTIFIER_WORDS.search(description) and (
        _names_tvs((comp.get("lib_id") or "").lower())
        or bool(_TVS_WORDS.search((comp.get("keywords") or "").lower())))


# USB Type-C source Rp by pull-up rail: (nominal ohms, tolerance, status, text) for default USB,
# 1.5 A and 3 A current. USB Type-C Cable and Connector Specification Release 2.5 (March 2026),
# Table 4-27 Source CC Termination (Rp) Requirements; a sink's Rd is 5.1 kohm (Table 4-28).
TYPE_C_RP_BY_RAIL = {
    5.0: ((56000, 0.20, "source_default", "default USB current"),
          (22000, 0.05, "source_1_5A", "1.5A advertisement"),
          (10000, 0.05, "source_3A", "3A advertisement")),
    3.3: ((36000, 0.20, "source_default", "default USB current"),
          (12000, 0.05, "source_1_5A", "1.5A advertisement"),
          (4700, 0.05, "source_3A", "3A advertisement")),
}


def type_c_rp_rows(rail_v: float | None, any_rail: bool = False) -> tuple | None:
    """The Rp rows for a pull-up rail of *rail_v* volts, or None for a rail outside the 5 V and
    3.3 V windows. An unknown rail takes both tables when *any_rail* is set."""
    if rail_v is None:
        return TYPE_C_RP_BY_RAIL[5.0] + TYPE_C_RP_BY_RAIL[3.3] if any_rail else None
    if 4.5 <= rail_v <= 5.5:
        return TYPE_C_RP_BY_RAIL[5.0]
    if 3.0 <= rail_v <= 3.6:
        return TYPE_C_RP_BY_RAIL[3.3]
    return None


def type_c_rp(ohms: float, rail_v: float | None, any_rail: bool = False) -> tuple | None:
    """The Rp row matching a pull-up of *ohms* to a *rail_v* rail, else None. An unknown rail
    matches either table when *any_rail* is set."""
    rows = type_c_rp_rows(rail_v, any_rail) or ()
    return next((r for r in rows if r[0] * (1 - r[1]) <= ohms <= r[0] * (1 + r[1])), None)


# Parts that terminate the Type-C CC lines themselves, by part-number stem: True for a USB PD
# controller, False for a CC-only port controller or a charger / PMIC with CC detection. A stem is
# listed only when the manufacturer data sheet shows the Rd (or, for a source-only part, the Rp)
# inside the part: TUSB320 (SLLSEN9F p. 6 R(CC_D), p. 11), TUSB321 (SLLSEO6C p. 5, p. 10),
# TUSB322I (SLLSEO5D p. 5, p. 10), HD3SS3220 (SLLSES1E p. 6, p. 15), TPS25730 (SLVSGP9 p. 1,
# p. 15 R(SNK)), TPS25750 (SLVSFR7A p. 17 R(SNK)), TPS25751 (SLVSH93A p. 14-15), PTN5110
# (Rev. 1.6 p. 2), HUSB237 (Rev. 1.0 p. 5 Rd, p. 8), STUSB4700 (source only, DS11977 Rev 5 p. 9),
# CH224K / CH224A / CH224Q (CH224 data sheet V2.1 sections 6.1 and 6.2, p. 8-9: CC wired straight
# to the receptacle), nPM1300 (PS v1.1 p. 20), nPM1304 (v1.0 p. 15), MAX77751 (19-100802 Rev 4
# p. 9 R(PD_UFP)). AP33772 and IP2721 are left out on purpose: their data sheets show an external
# Rd.
TYPE_C_CC_CONTROLLERS = {
    "fusb302": True, "fusb303": False, "stusb4500": True, "cypd317": True, "husb238": True,
    "tps65987": True, "tps65988": True, "ccg3": True, "ccg6": True, "max77958": True,
    "max20342": False,
    "tusb320": False, "tusb321": False, "tusb322": False, "hd3ss3220": False,
    "tps25730": True, "tps25750": True, "tps25751": True, "ptn5110": True, "husb237": True,
    "stusb4700": True, "ch224k": True, "ch224a": True, "ch224q": True,
    "npm1300": False, "npm1304": False, "max77751": False,
}
# Parts of the same families whose data sheet shows external 5.1 kohm resistors on CC (CH224
# data sheet V2.1 sections 6.3 and 6.4, p. 9-10): a symbol of a listed part reused for one of
# these is not a controller.
_CC_NEEDS_EXTERNAL_RD = ("ch221", "ch224d")


# A stem ends a part number's family digits, so another digit after it is a different part
# (TUSB3200A and TUSB3210 are not TUSB320 / TUSB321). CYPD317 is the family prefix of
# CYPD3171 / CYPD3175 and takes a digit.
_CC_STEM_RES = {stem: re.compile(re.escape(stem) + ("" if stem == "cypd317" else r"(?!\d)"))
                for stem in TYPE_C_CC_CONTROLLERS}


def type_c_cc_controller(comp: dict) -> bool | None:
    """True for a listed USB PD controller, False for a listed CC-only controller, None for any
    other part. Read from the value and the whole lib_id."""
    name = ((comp.get("value") or "") + " " + (comp.get("lib_id") or "")).lower()
    if any(k in name for k in _CC_NEEDS_EXTERNAL_RD):
        return None
    return next((pd for stem, pd in TYPE_C_CC_CONTROLLERS.items()
                 if _CC_STEM_RES[stem].search(name)), None)


# A sink's Rd: 5.1 kohm +/-10 %, the resistor row of Table 4-28 Sink CC Termination (Rd)
# Requirements of the same specification (USB Type-C Release 2.5). The value is the total
# resistance into the CC pin (Note 2 of the table).
TYPE_C_RD_OHMS = (4590.0, 5610.0)


def is_type_c_rd(ohms: float) -> bool:
    return TYPE_C_RD_OHMS[0] <= ohms <= TYPE_C_RD_OHMS[1]
