"""Schematic connectivity: bus resolution and the net map.

Bus logic replicates KiCad's bus semantics: ordered vector expansion,
group/labeled-group buses (dot-joined members), nested groups, bus_alias
resolution inside groups, and the _{...}/^{...}/~{...} text-markup exclusion.
"""
from __future__ import annotations

from collections import Counter

from kicad_core.coords import segment_hit_iu, to_iu
from kicad_core.diagnostics import record
from kicad_core.model import Net
from kicad_core.sexp import net_name_escape, unescape_string


_MAX_DEPTH = 4
# KiCad text markup: a brace after one of these is formatting, not a bus group.
_MARKUP = ("_", "^", "~")


def _quote_step(name, i, in_quotes):
    """(consumed, in_quotes, text) for the quote handling shared by the bus parsers, or None
    when name[i] is outside quotes and not a quote: an unescaped ``"`` toggles quoting; inside
    quotes ``\\x`` is ``x`` and everything else, spaces included, is literal."""
    ch = name[i]
    if ch == '"':
        backslashes = 0
        while i - backslashes > 0 and name[i - backslashes - 1] == "\\":
            backslashes += 1
        if backslashes % 2 == 0:
            return 1, not in_quotes, ""
    if in_quotes:
        if ch == "\\" and i + 1 < len(name):
            return 2, True, name[i + 1]
        return 1, True, ch
    return None


def _parse_bus_vector(name):
    """(prefix, suffix, ascending indices) for a KiCad vector bus name, else None.

    Port of NET_SETTINGS::ParseBusVector: a descending range is read ascending,
    ``[n..n]`` is not a bus, the suffix may only be ``+ - P N``, and markup may sit
    in the prefix (``R_{C}[0..1]``), wrap the name (``~{BE[0..3]}``) or decorate
    the range (``D_{[1..2]}``).
    """
    prefix, nest, wraps, i, n, quoted = "", 0, False, 0, len(name), False
    while True:
        if i >= n:
            return None
        step = _quote_step(name, i, quoted)
        if step:
            used, quoted, text = step
            prefix += text
            i += used
            continue
        ch = name[i]
        if ch == "{":
            if i > 0 and name[i - 1] in _MARKUP:
                nest += 1
                prefix += ch
                i += 1
                continue
            return None
        if ch == "}":
            nest -= 1
            prefix += ch
            i += 1
            continue
        if ch == "\\" and i + 1 < n and name[i + 1] == " ":
            prefix += " "
            i += 2
            continue
        if ch in " ]":
            return None
        if ch == "[":
            if nest > 0:
                f = prefix.rfind("{")
                if f > 0 and prefix[f - 1] in _MARKUP:
                    if f == len(prefix) - 1:
                        prefix = prefix[:f - 1]
                    else:
                        wraps = True
            break
        prefix += ch
        i += 1
    j = name.find("..", i + 1)
    if j < 0 or not (name[i + 1:j].isdigit() or name[i + 1:j] == ""):
        return None
    k = name.find("]", j + 2)
    if k < 0 or not (name[j + 2:k].isdigit() or name[j + 2:k] == ""):
        return None
    begin, end = int(name[i + 1:j] or 0), int(name[j + 2:k] or 0)
    suffix = ""
    for ch in name[k + 1:]:
        if ch == "}":
            nest -= 1
            if wraps:
                suffix += ch
        elif ch in "+-PN":
            suffix += ch
        else:
            return None
    if nest != 0 or begin == end:
        return None
    return prefix, suffix, list(range(min(begin, end), max(begin, end) + 1))


def _parse_bus_group(name):
    """(prefix, [member tokens]) for a KiCad group bus name, else None.

    Port of NET_SETTINGS::ParseBusGroup: members are separated by spaces or
    commas, keep their markup (``~{OE}``), and text after the closing brace is
    ignored.
    """
    prefix, nest, i, n, quoted = "", 0, 0, len(name), False
    while i < n:
        step = _quote_step(name, i, quoted)
        if step:
            used, quoted, text = step
            prefix += text
            i += used
            continue
        ch = name[i]
        if ch == "{":
            if i > 0 and name[i - 1] in _MARKUP:
                nest += 1
                prefix += ch
                i += 1
                continue
            break
        if ch == "}":
            nest -= 1
            prefix += ch
            i += 1
            continue
        if ch == "\\" and i + 1 < n and name[i + 1] == " ":
            prefix += " "
            i += 2
            continue
        if ch in " []":
            return None
        prefix += ch
        i += 1
    if nest != 0 or i + 1 >= n:
        return None
    i += 1
    members, tok, quoted = [], "", False
    while i < n:
        step = _quote_step(name, i, quoted)
        if step:
            used, quoted, text = step
            tok += text
            i += used
            continue
        ch = name[i]
        if ch == "{":
            if name[i - 1] in _MARKUP:
                nest += 1
                tok += ch
                i += 1
                continue
            return None
        if ch == "}":
            if nest:
                nest -= 1
                tok += ch
                i += 1
                continue
            if tok:
                members.append(tok)
            return prefix, members
        if ch == "\\" and i + 1 < n and name[i + 1] == " ":
            tok += " "
            i += 2
            continue
        if ch in " ,":
            if tok:
                members.append(tok)
            tok = ""
            i += 1
            continue
        tok += ch
        i += 1
    return None


def bus_kind(name):
    """'vector', 'group' or None, as KiCad classifies a label name."""
    if not isinstance(name, str) or not name:
        return None
    # KiCad parses a label as a bus after UnescapeString (sch_connection.cpp).
    name = unescape_string(name)
    if _parse_bus_vector(name):
        return "vector"
    group = _parse_bus_group(name)
    return "group" if group and group[1] else None


def expand_bus_name(name, aliases=None, _depth=0):
    """Ordered member expansion for a KiCad bus name; None if not a bus.

    Vector members come in ascending index order; group members in written
    order, ``<prefix>.<member>`` when the group has a prefix. A group member
    that names a bus alias expands to the alias's members.
    """
    if _depth > _MAX_DEPTH or not isinstance(name, str) or not name:
        return None
    name = unescape_string(name)
    vector = _parse_bus_vector(name)
    if vector:
        prefix, suffix, indices = vector
        return [f"{prefix}{i}{suffix}" for i in indices]
    group = _parse_bus_group(name)
    if not group:
        return None
    prefix, tokens = group
    members = []
    for tok in tokens:
        if aliases and tok in aliases:
            sub = []
            for am in aliases[tok]:
                nested = expand_bus_name(am, aliases, _depth + 1)
                sub.extend(nested if nested else [am])
        else:
            # A plain group member is escaped as a net name; the group prefix and a nested
            # vector's members stay decoded, so kicad-cli joins neither to an escaped tap label.
            sub = (expand_bus_name(tok.replace(" ", "\\ "), aliases, _depth + 1)
                   or [net_name_escape(tok).replace(" ", "\\ ")])
        for member in sub:
            members.append(f"{prefix}.{member}" if prefix else member)
    return members or None


def expand_alias_members(aliases):
    """Bus aliases as KiCad 11 reads them: a member that names another alias stands for that
    alias's members (conn_bus.cpp SCHEMA_PARSER::expandMember). The list stays as read when an
    alias leads back to itself, where KiCad 11 makes no bus of the label, or is defined in two
    different ways, where the definition KiCad uses depends on the order it loads the sheets in."""
    table = {}
    for alias in aliases:
        if table.setdefault(alias["name"], alias["members"]) != alias["members"]:
            return aliases

    def alias_key(member):
        return unescape_string(member).replace("\\ ", " ").strip()

    def named(member):
        """The aliases *member* names, itself or inside a group."""
        key = alias_key(member)
        group = None if key in table else _parse_bus_group(unescape_string(member))
        return ({key, *group[1]} if group else {key}) & table.keys()

    links = {name: {n for m in members for n in named(m)} for name, members in table.items()}

    def leads_back(name):
        seen, todo = set(), [name]
        while todo:
            new = links[todo.pop()] - seen
            seen |= new
            todo.extend(new)
        return name in seen

    if any(map(leads_back, table)):
        return aliases

    def flat(members):
        out = []
        for member in members:
            key = alias_key(member)
            out.extend(flat(table[key]) if key in table else [member])
        return out

    return [dict(a, members=flat(a["members"])) for a in aliases]


def _local_member_names(name, members):
    """A group bus's members without the group prefix (KiCad LocalName)."""
    group = _parse_bus_group(unescape_string(name)) if isinstance(name, str) else None
    if not group or not group[0]:
        return list(members)
    pre = group[0] + "."
    return [m[len(pre):] if m.startswith(pre) else m for m in members]


def pair_bus_members(a_name, a_members, b_name, b_members):
    """Member pairs KiCad joins when bus ``a`` reaches bus ``b`` across a sheet pin.

    Two vectors pair by position up to the narrower one; two groups pair by
    member name without the group prefix; mixed kinds pair by position only at
    equal width. Returns ``(pairs, reason)``; ``reason`` is set only when
    nothing pairs.
    """
    ka, kb = bus_kind(a_name), bus_kind(b_name)
    if ka == kb == "group":
        local_a = _local_member_names(a_name, a_members)
        index_b = {m: i for i, m in enumerate(_local_member_names(b_name, b_members))}
        pairs = [(a_members[i], b_members[index_b[m]])
                 for i, m in enumerate(local_a) if m in index_b]
        return pairs, (None if pairs else "bus_member_mismatch")
    if ka == kb == "vector":
        width = min(len(a_members), len(b_members))
        return list(zip(a_members[:width], b_members[:width])), None
    if len(a_members) != len(b_members):
        return [], "bus_width_mismatch"
    return list(zip(a_members, b_members)), None


def pair_onto_driver(drv_name, drv_members, name, members):
    """``(driver member, member)`` pairs for bus ``name`` mapped onto the bus that drives it.

    KiCad matchBusMember: a vector member maps onto a group driver by its name, else by
    its position in the group's flat member list. Every other combination pairs as
    pair_bus_members does. Returns ``(pairs, reason)`` like pair_bus_members.
    """
    if bus_kind(drv_name) == "group" and bus_kind(name) == "vector":
        by_name = dict(zip(_local_member_names(drv_name, drv_members), drv_members))
        pairs = [(by_name[m] if m in by_name else drv_members[i], m)
                 for i, m in enumerate(members) if m in by_name or i < len(drv_members)]
        return pairs, (None if pairs else "bus_member_mismatch")
    return pair_bus_members(drv_name, drv_members, name, members)


_EPSILON = 0.01


def _point_on_segment(px, py, x1, y1, x2, y2, tol=0.05):
    """Point-on-segment test in mm with a 0.05 mm tolerance (bbox + distance to the line).

    Bus clusters and bus-entry taps keep this tolerance; build_net_map also uses it to
    report points that are near a wire without lying on it.
    """
    if px < min(x1, x2) - tol or px > max(x1, x2) + tol:
        return False
    if py < min(y1, y2) - tol or py > max(y1, y2) + tol:
        return False
    cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
    seg_len_sq = (x2 - x1) ** 2 + (y2 - y1) ** 2
    if seg_len_sq < tol * tol:
        return False
    if abs(cross) / (seg_len_sq ** 0.5) > tol:
        return False
    return True


class BusGraph:
    """Per-sheet bus connectivity graph.

    Clusters bus wire segments (sharing an endpoint, or joined on a mid-span
    by a junction, a label or a sheet pin) via union-find, attaches bus labels
    (local/global/hier/pin) to the cluster
    they touch, and resolves bus-entry taps to their wire-side endpoint.
    A bus-named item that lies on no bus wire can be attached as a cluster of
    its own point, and a plain-named sheet pin or hierarchical label on a bus
    wire as a port of that wire's cluster. A plain-named label that outranks
    every bus-named item of its cluster makes the cluster a net (net_driver).
    """

    def __init__(self, sheet, bus_wires, bus_entries, aliases, junctions=()):
        self.sheet = sheet
        self._bus_entries = bus_entries
        self._aliases = aliases or {}
        self._parent = {}
        self._segments = []  # (k1, k2, x1, y1, x2, y2)
        # insertion-ordered: {anchor, name, ns, role, expansion, ...}; finalize() adds cid
        self._attachments = []
        self._cluster_labels = {}  # cid -> list of attachments, insertion order
        self._cluster_members = {}  # cid -> set of member names
        self._net_labels = []  # plain-named local and global labels on a bus wire
        self._cluster_net_labels = {}  # cid -> list of them, insertion order

        self.taps = []
        self.ports = []
        self.unresolved = []
        self.last_label = None  # name of the label cluster_ordered() last used

        self._build_clusters(bus_wires)
        for j in junctions:
            self.join_at(j["x"], j["y"])

    # -- union-find over rounded endpoint coordinates --

    def _key(self, x, y):
        return (round(x / _EPSILON) * _EPSILON, round(y / _EPSILON) * _EPSILON)

    def _find(self, k):
        while self._parent.get(k, k) != k:
            self._parent[k] = self._parent.get(self._parent[k], self._parent[k])
            k = self._parent[k]
        return k

    def _union(self, a, b):
        ra, rb = self._find(a), self._find(b)
        if ra != rb:
            self._parent[ra] = rb

    def _build_clusters(self, bus_wires):
        for w in bus_wires:
            k1, k2 = self._key(w["x1"], w["y1"]), self._key(w["x2"], w["y2"])
            self._union(k1, k2)
            self._segments.append((k1, k2, w["x1"], w["y1"], w["x2"], w["y2"]))

        # An end joins another segment at that segment's end. On its mid-span the two are
        # joined only where a junction, a label or a sheet pin sits (join_at).
        at = self._at
        for i, (k1, k2, x1, y1, x2, y2) in enumerate(self._segments):
            for ex, ey, ek in ((x1, y1, k1), (x2, y2, k2)):
                for j, (ok1, _ok2, ox1, oy1, ox2, oy2) in enumerate(self._segments):
                    if j == i:
                        continue
                    if (_point_on_segment(ex, ey, ox1, oy1, ox2, oy2)
                            and (at(ex, ey, ox1, oy1) or at(ex, ey, ox2, oy2))):
                        self._union(ek, ok1)

    @staticmethod
    def _at(ax, ay, bx, by, tol=0.05):
        return abs(ax - bx) <= tol and abs(ay - by) <= tol

    def join_at(self, x, y, *, ends_only=False):
        """Join the bus wires that pass through a point, interiors included.

        Called for a junction, a label and a sheet pin. A sheet pin (``ends_only``) joins
        only the wires that end on it, to the first wire it lies on; KiCad picks that
        wire by its own ordering. The point has to be on the wire to 0.001 mm: KiCad does
        not join through a point that is only near, so the 0.05 mm of the cluster is not
        used here.
        """
        tol = 0.001
        hit = [(k1, self._at(x, y, x1, y1, tol) or self._at(x, y, x2, y2, tol))
               for k1, _k2, x1, y1, x2, y2 in self._segments
               if _point_on_segment(x, y, x1, y1, x2, y2, tol)]
        for k, is_end in hit[1:]:
            if is_end or not ends_only:
                self._union(hit[0][0], k)

    def _segment_touched(self, x, y):
        """Anchor key of the first bus segment (x,y) lies on, or None."""
        for k1, _k2, x1, y1, x2, y2 in self._segments:
            if _point_on_segment(x, y, x1, y1, x2, y2):
                return k1
        return None

    def cluster_at(self, x, y):
        anchor = self._segment_touched(x, y)
        if anchor is None:
            anchor = self._key(x, y)
        return self._find(anchor)

    def add_bus_label(self, name, x, y, *, ns="", role="local", point_ok=False, shape=""):
        """Attach a bus-named label to the bus wire it lies on; False when it lies on none.

        With ``point_ok`` a label off every bus wire becomes a bus of its own point: a KiCad
        bus subgraph needs no bus wire. ``shape`` is a sheet pin's shape.
        """
        anchor = self._segment_touched(x, y)
        if anchor is None:
            if not point_ok:
                return False
            anchor = self._key(x, y)
        expansion = expand_bus_name(name, self._aliases)
        if expansion is None:
            return False
        self.join_at(x, y, ends_only=role == "pin")
        self._attachments.append({
            "anchor": anchor, "name": name, "ns": ns,
            "role": role, "expansion": expansion, "shape": shape,
        })
        return True

    def join_points(self, x1, y1, x2, y2):
        """Make the bus-named items at two points one bus (a net wire joins them)."""
        self._union(self._key(x1, y1), self._key(x2, y2))

    def add_net_port(self, name, x, y, *, ns="", role="pin"):
        """Attach a plain-named sheet pin or hierarchical label that lies on a bus wire.

        KiCad links a sheet pin and a hierarchical label by name alone, so such an item
        is a port of the bus on its wire. False when it lies on no bus wire.
        """
        anchor = self._segment_touched(x, y)
        if anchor is None:
            return False
        self.join_at(x, y, ends_only=role == "pin")
        self._attachments.append({
            "anchor": anchor, "name": name, "ns": ns,
            "role": role, "expansion": [], "net_port": True, "at": (x, y),
        })
        return True

    def add_net_label(self, name, x, y, *, role):
        """Join the bus wires through the point of a label that is not bus-named, and keep
        a plain-named local or global label that lies on a bus wire: it can drive that
        wire (net_driver). KiCad takes a label for on a wire when it is within one of its
        internal units (0.0001 mm) of it, so the 0.001 mm of join_at is not used here. On a
        slanted wire KiCad takes a label up to nearly two units off; that is not followed.
        """
        self.join_at(x, y)
        if role not in self._DRIVER_RANK or not isinstance(name, str) or not name:
            return
        if bus_kind(name) is not None:
            return  # a bus name without members: not a net label in KiCad
        anchor = next((k1 for k1, _k2, x1, y1, x2, y2 in self._segments
                       if _point_on_segment(x, y, x1, y1, x2, y2, 0.00015)), None)
        if anchor is not None:
            self._net_labels.append({"anchor": anchor, "name": name, "role": role, "at": (x, y)})

    def finalize(self):
        for att in self._attachments:
            cid = att["cid"] = self._find(att["anchor"])
            self._cluster_labels.setdefault(cid, []).append(att)
            self._cluster_members.setdefault(cid, set()).update(att["expansion"])
            if att["role"] in ("pin", "hier"):
                self.ports.append({
                    "role": att["role"], "cluster": cid, "ns": att["ns"],
                    "name": att["name"], "members": list(att["expansion"]),
                    "net_port": bool(att.get("net_port")), "shape": att.get("shape", ""),
                })
        for lbl in self._net_labels:
            self._cluster_net_labels.setdefault(self._find(lbl["anchor"]), []).append(lbl)

        for entry in self._bus_entries:
            x, y = entry["x"], entry["y"]
            tx, ty = x + entry["dx"], y + entry["dy"]
            bus_anchor = self._segment_touched(x, y)
            tap_anchor = self._segment_touched(tx, ty)
            if bus_anchor is not None and tap_anchor is None:
                self.taps.append({"cluster": self._find(bus_anchor), "x": tx, "y": ty})
            elif tap_anchor is not None and bus_anchor is None:
                self.taps.append({"cluster": self._find(tap_anchor), "x": x, "y": y})
            elif bus_anchor is not None and tap_anchor is not None:
                self.note_unresolved("entry_both_ends_on_bus")
            else:
                self.note_unresolved("entry_off_bus")

    def cluster_member_set(self, cid):
        return self._cluster_members.get(cid)

    def net_port_wires(self):
        """The plain-named ports of each bus wire that carries two or more of them and no
        bus-named item."""
        return [self._cluster_labels[cid] for cid in sorted(self._cluster_labels)
                if len(self._cluster_labels[cid]) > 1 and self.net_named_only(cid)]

    def net_named_only(self, cid):
        """True when the cluster carries items and every one is a plain-named port."""
        atts = self._cluster_labels.get(cid, [])
        return bool(atts) and all(a.get("net_port") for a in atts)

    def net_driver(self, cid):
        """The plain-named label KiCad picks to drive the cluster, or None when a bus-named
        item drives it.

        ResolveDrivers types a subgraph by its strongest driver: a global label, a local
        label, a hierarchical label, then a sheet pin, and at equal rank the lower name.
        Sheet pins are not ranked here: a plain-named one never drives, where KiCad ranks
        it against a bus-named sheet pin (an output-shaped pin first, then the lower name).
        """
        def order(a):
            return (self._DRIVER_RANK[a["role"]], _driver_sort_name(a["name"]))

        atts = self._cluster_labels.get(cid, [])
        plain = self._cluster_net_labels.get(cid, []) + [
            a for a in atts
            if a.get("net_port") and a["role"] == "hier" and bus_kind(a["name"]) is None]
        if not plain:
            return None
        best = min(plain, key=order)
        buses = [a for a in atts if not a.get("net_port") and a["role"] in self._DRIVER_RANK]
        if buses and min(map(order, buses)) < order(best):
            return None
        return best

    def net_driven(self, cid):
        """True when a plain-named label outranks the bus-named items the cluster carries.

        The cluster is then a net: no member joins it on its sheet, by name or by bus entry.
        """
        return (any(not a.get("net_port") for a in self._cluster_labels.get(cid, []))
                and self.net_driver(cid) is not None)

    def net_wires(self):
        """``(cluster, driving label, points)`` of each bus wire a plain-named label drives,
        with the points of its plain-named labels, hierarchical labels and sheet pins.

        A wire that carries plain-named ports only is left to net_port_wires.
        """
        out = []
        for cid in sorted(set(self._cluster_labels) | set(self._cluster_net_labels)):
            drv = self.net_driver(cid)
            if drv is None or not (self._cluster_net_labels.get(cid) or self.net_driven(cid)):
                continue
            points = [a["at"] for a in self._cluster_net_labels.get(cid, [])]
            points += [a["at"] for a in self._cluster_labels.get(cid, []) if a.get("net_port")]
            out.append((cid, drv, points))
        return out

    def same_named_buses(self, cid):
        """``(cluster, first member)`` of each bus on the sheet that carries the name of a
        bus label on the net-driven cluster ``cid``.

        KiCad makes the net the first member of such a bus (processSubGraphs records the
        net under the whole bus, which matchBusMember resolves to member 0), unless a
        global label or a global power pin drives the net (build_net_map checks the power
        pin). A sheet pin's name does not count on the net's side.
        """
        drv = self.net_driver(cid)
        if drv is None or drv["role"] == "global" or not self.net_driven(cid):
            return []
        names = {a["name"] for a in self._cluster_labels[cid]
                 if not a.get("net_port") and a["role"] in self._DRIVER_RANK}
        out = []
        for other in self.labelled_clusters():
            if other == cid or self.net_driven(other):
                continue
            if not any(not a.get("net_port") and a["name"] in names
                       for a in self._cluster_labels[other]):
                continue
            bus = self.cluster_driver(other) or self.pin_driver(other)
            if bus is not None and bus["expansion"]:
                out.append((other, bus["expansion"][0]))
        return out

    def label_member_set(self, cid):
        """Members named by the cluster's bus labels; a sheet pin's names are the child's."""
        out = set()
        for a in self._cluster_labels.get(cid, []):
            if a["role"] in self._DRIVER_RANK:
                out.update(a["expansion"])
        return out

    def pin_driver(self, cid):
        """The sheet pin KiCad picks to drive a cluster that carries no bus label, or None.

        An output-shaped pin, then the alphabetically first name, as the exported
        netlists show; the members a pin names do not count.
        """
        atts = self._cluster_labels.get(cid, [])
        if any(a["role"] in self._DRIVER_RANK and not a.get("net_port") for a in atts):
            return None
        pins = [a for a in atts if a["role"] == "pin" and not a.get("net_port")]
        return min(pins, default=None, key=lambda a: (a.get("shape") != "output",
                                                      _driver_sort_name(a["name"])))

    # Bus label kinds that drive a bus subgraph, strongest first.  A sheet pin drives only a
    # cluster that carries no bus label (pin_driver).
    _DRIVER_RANK = {"global": 0, "local": 1, "hier": 2}

    def cluster_driver(self, cid):
        """The bus label KiCad picks to drive the cluster, or None.

        ResolveDrivers: the strongest kind, then a strict superset of members,
        then the alphabetically first name.
        """
        atts = [a for a in self._cluster_labels.get(cid, [])
                if a["role"] in self._DRIVER_RANK and not a.get("net_port")]
        if not atts:
            return None
        top = min(self._DRIVER_RANK[a["role"]] for a in atts)
        cands = sorted((a for a in atts if self._DRIVER_RANK[a["role"]] == top),
                       key=lambda a: _driver_sort_name(a["name"]))
        best = cands[0]
        for a in cands[1:]:
            if set(best["expansion"]) < set(a["expansion"]):
                best = a
        return best

    def member_aliases(self, cid):
        """``(member, driver member)`` pairs joining the cluster's other labels onto its driver.

        KiCad matchBusMember: a vector driver matches by position; a group driver
        matches by member name, and a vector member it cannot name by position;
        a group label on a vector driver matches nothing.
        """
        drv = self.cluster_driver(cid)
        if drv is None:
            return []
        dk = bus_kind(drv["name"])
        out, seen = [], {drv["name"]}
        for a in self._cluster_labels.get(cid, []):
            if a["role"] not in self._DRIVER_RANK or a["name"] in seen or a.get("net_port"):
                continue
            seen.add(a["name"])
            sk = bus_kind(a["name"])
            if dk == sk == "group":
                pairs, _reason = pair_bus_members(a["name"], a["expansion"],
                                                  drv["name"], drv["expansion"])
            elif dk == sk == "vector":
                pairs = list(zip(a["expansion"], drv["expansion"]))
            elif dk == "group" and sk == "vector":
                flat = drv["expansion"]
                by_name = dict(zip(_local_member_names(drv["name"], flat), flat))
                pairs = [(m, by_name[m] if m in by_name else flat[i])
                         for i, m in enumerate(a["expansion"]) if m in by_name or i < len(flat)]
            else:
                pairs = []
            out.extend((m, d) for m, d in pairs if m != d)
        return out

    def labelled_clusters(self):
        return sorted(self._cluster_labels)

    def cluster_ordered(self, cid, width):
        """The member list a co-clustered sheet pin maps from: the cluster driver's.

        KiCad clones the driver's connection onto the pin whatever its width;
        ``width`` is kept for callers. Sets ``last_label`` to the driver's name.
        """
        drv = self.cluster_driver(cid)
        self.last_label = drv["name"] if drv else None
        return list(drv["expansion"]) if drv else None

    def note_unresolved(self, reason, name=None):
        # One note per distinct (reason, name) pair.
        entry = {"reason": reason, "name": name}
        if entry not in self.unresolved:
            self.unresolved.append(entry)


def _parent_side(pin):
    """(members, bus name) a sheet pin maps from: its cluster's driver label, else the pin."""
    if pin.get("parent_ordered"):
        return pin["parent_ordered"], pin.get("parent_name") or pin["name"]
    return pin["members"], pin["name"]


def match_ports(pin_ports, hier_ports, unresolved):
    """Pair parent-side sheet-pin ports with child-side hier-label ports.

    Indexes hier_ports by (ns, name). Every hier port that carries a pin's key
    pairs with that pin: KiCad links each child bus that has the name
    (propagateToNeighbors). For each pin port, in list order, the member slots
    pair with pair_onto_driver: parent = port["parent_ordered"] (named
    port["parent_name"]) or port["members"] (an anonymous parent cluster falls
    back to the pin's own expansion); child = the hier port's "child_ordered"
    (named "child_name"), the bus that drives the child's cluster, or its own
    "members". The side with the stronger label drives the pair ("parent_rank"
    / "child_rank", the parent's on a tie). Vectors pair by position up to the
    narrower bus, groups by member name, a vector onto a group driver by member
    name and then by position; a port where nothing pairs appends a note to
    unresolved. A port with a plain net name ("net_port") pairs only when both
    sides carry a bus, and is never noted as missing its counterpart. Any other
    port with no counterpart (a pin port with no hier port at that key, or the
    reverse) appends a note; the hier-side pass runs after the pin-side pass,
    iterating hier_ports in list order. Returns
    [((pin_sheet, parent_cluster, parent_member),
      (hier_sheet, hier_cluster, child_member)), ...]. port["parent_slots"],
    when present, maps a parent member to the (cluster, member) slot that
    stands for it.

    "parent_ordered", "child_ordered" and the keys beside them are not computed
    here: the caller (build_net_map) computes them on the two graphs and
    stashes them on the port dicts before calling this function.
    """
    hier_by_key = {}
    for hier in hier_ports:
        hier_by_key.setdefault((hier["ns"], hier["name"]), []).append(hier)

    pin_keys = {(pin["ns"], pin["name"]) for pin in pin_ports}

    pairs = []
    for pin in pin_ports:
        hiers = hier_by_key.get((pin["ns"], pin["name"]))
        if hiers is None:
            if not pin.get("net_port"):
                unresolved.append({
                    "reason": "no_hier_counterpart_for_pin",
                    "name": pin["name"],
                })
            continue
        parent, parent_name = _parent_side(pin)
        slots = pin.get("parent_slots") or {}
        for hier in hiers:
            if ((pin.get("net_port") or hier.get("net_port"))
                    and not (pin.get("parent_ordered") and hier.get("child_ordered"))):
                continue
            # The child's bus is its driver's: a hierarchical label's members map onto the
            # label that drives the child's wire (a narrower local label drops the rest).
            child = hier.get("child_ordered") or hier["members"]
            child_name = hier.get("child_name") or hier["name"]
            if hier.get("child_rank", 9) < pin.get("parent_rank", 9):
                onto, reason = pair_onto_driver(child_name, child, parent_name, parent)
                member_pairs = [(pm, cm) for cm, pm in onto]
            else:
                member_pairs, reason = pair_onto_driver(parent_name, parent, child_name, child)
            if reason:
                unresolved.append({"reason": reason, "name": pin["name"]})
            for pm, cm in member_pairs:
                pc, pslot = slots.get(pm, (pin["cluster"], pm))
                pairs.append((
                    (pin["sheet"], pc, pslot),
                    (hier["sheet"], hier["cluster"], cm),
                ))

    for hier in hier_ports:
        if (hier["ns"], hier["name"]) not in pin_keys and not hier.get("net_port"):
            unresolved.append({
                "reason": "no_pin_counterpart_for_hier",
                "name": hier["name"],
            })

    return pairs


class CoordinateNearMiss(Exception):
    """A point within 0.01 mm of another point, or 0.05 mm of a wire, that KiCad does not join."""


# KiCad takes a point for one on a bus wire within half the wire's drawn width: 12 mil
# where the file sets none.
_BUS_HALF_WIDTH_IU = 1525
_NEAR_MISS_CAP = 20
_NEAR_MISS_IU = 100  # 0.01 mm
_NEAR_MISS_EFFECT = "not connected (KiCad joins exact coordinates)"


def _mm(v: float) -> str:
    text = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _describe_point(info: dict) -> str:
    src = info["source"]
    if src == "pin":
        return f"pin '{info['component']}.{info['pin_number']}'"
    if src == "pwr_flag":
        return f"PWR_FLAG pin '{info['component']}'"
    if src == "label":
        kind = (info.get("label_type") or "label").replace("_", " ")
        return f"{kind} '{info.get('name') or ''}'"
    if src == "power_symbol":
        return f"power symbol '{info['net_name']}'"
    return {"wire": "wire end", "junction": "junction", "no_connect": "no-connect marker",
            "bus_tap": "bus entry"}.get(src, src)


def _distance_to_segment_iu(p, a, b) -> float:
    abx, aby = b[0] - a[0], b[1] - a[1]
    apx, apy = p[0] - a[0], p[1] - a[1]
    f = abx * abx + aby * aby
    t = 0.0 if f == 0 else max(0.0, min(1.0, (apx * abx + apy * aby) / f))
    return ((apx - t * abx) ** 2 + (apy - t * aby) ** 2) ** 0.5


def build_net_map(components: list[dict], wires: list[dict], labels: list[dict],
                  power_symbols: list[dict], junctions: list[dict],
                  no_connects: list[dict] | None = None,
                  sheet_names: list[str] | None = None,
                  bus_elements: dict | None = None,
                  diagnostics: list | None = None,
                  sheet_paths: list[str] | None = None,
                  kicad5_names: bool = False,
                  label_ties: list[list] | None = None,
                  sheet_files: list[str] | None = None) -> dict[str, Net]:
    """Build a connectivity map using union-find on coordinates.

    Groups all electrically connected points into nets, then names them
    from labels and power symbols.

    Points join only at identical KiCad internal units (100 nm); a label joins
    a wire within 1 IU, a junction only exactly on it, a pin (power symbols
    included) only at a wire end. A point left unjoined within 0.01 mm of
    another point or 0.05 mm of a wire is recorded in ``diagnostics`` as a
    ``CoordinateNearMiss`` (at most 20, then one summary record).

    When ``bus_elements`` is given and the design carries a bus wire
    or a bus-named label, hierarchical label or sheet pin, a per-sheet bus pass
    resolves bus connectivity: a bus-name label on a bus wire is consumed out
    of the ordinary label handling, and bus members are joined by name and across
    sheet pins to the bus of the child sheet. On
    ``bus_elements=None`` (the KiCad 5 path passes none) or a design with
    neither, the pass is inert. A bus entry of ``bus_elements`` that touches no bus
    is a piece of wire, in any design.

    ``sheet_paths`` gives each sheet index its human sheet path ("/", "/Power/",
    sheet names net-name escaped); with it, equal-rank labels on different sheets
    tie-break as KiCad does (see the driver loop).  Without it the sheet index
    stands in for the path.

    ``kicad5_names`` names the nets in the order of KiCad 4.0.3 to 5.1 (see
    ``_kicad5_driver_rank``), for a schematic those versions wrote.  It needs
    ``sheet_paths``: without it every sheet ranks at the root's depth.

    ``label_ties`` lists labels that are one net although nothing drawn joins them (the
    members of KiCad 5 buses, ``legacy_reader.legacy_bus_ties``).  Each entry is a list of
    label keys: ``(name, sheet index)`` for what carries that name on one sheet (labels,
    power symbols, hidden power pins), or a net-wide name (a global label's or a power
    symbol's, a hierarchical label's or sheet pin's namespaced one).
    A key no label has is skipped.

    ``sheet_files`` gives each sheet index the path of its file: a sheet used several times
    has several indexes and one file.  Without it every index counts as a file of its own.
    """
    def is_root_sheet(sheet):
        """A top-level sheet: "/" in sheet_paths (a multi-root project has several), else index 0."""
        if sheet_paths and 0 <= sheet < len(sheet_paths):
            return sheet_paths[sheet] == "/"
        return sheet == 0

    # Collect all electrical points
    # Each point: (sheet, x, y, source_info)
    # The sheet index keeps each sheet's coordinate space separate so that
    # wires on different sheets at the same (x,y) don't falsely merge.
    parent = {}
    point_info = {}  # key -> list of info dicts
    # 0.01 mm buckets, used only to report points that are close but not equal:
    # (sheet, bx, by) -> {key: (x, y, info) of its first point}
    near_buckets: dict[tuple, dict] = {}
    near_wires: dict[tuple, tuple] = {}  # (key, wire index) -> (x, y, info)

    def key(x, y, sheet=0):
        return (sheet, to_iu(x), to_iu(y))

    def find(p):
        while parent.get(p, p) != p:
            parent[p] = parent.get(parent[p], parent[p])
            p = parent[p]
        return p

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def add_point(x, y, info, sheet=0):
        k = key(x, y, sheet)
        if k not in parent:
            parent[k] = k
        point_info.setdefault(k, []).append(info)
        near_buckets.setdefault((sheet, round(x / 0.01), round(y / 0.01)), {}).setdefault(
            k, (x, y, info))
        return k

    nc_pins: list[tuple] = []  # (own key, position key) of each NC-type pin
    # Add component pins. PWR_FLAG is an ERC marker, not a real connection —
    # still register its position so the net gets a has_pwr_flag annotation.
    for comp_index, comp in enumerate(components):
        pins = comp.get("pins") or []
        # a power symbol with only power-output pins is a PWR_FLAG whatever its Value
        is_pwr_flag = (comp.get("value") == "PWR_FLAG" or comp.get("type") == "power_flag"
                       or (comp.get("type") == "power_symbol" and pins
                           and all(p.get("type") == "power_out" for p in pins)))
        sheet = comp.get("_sheet", 0)
        number_keys: dict[str, list] = {}
        for pin_index, pin in enumerate(pins):
            # the placed symbol's pin; the contacts of a stacked pin share it
            symbol_pin = (comp_index, pin.get("_pin", pin_index))
            if not is_pwr_flag and pin["type"] in ("no_connect", "unconnected"):
                # KiCad never joins an NC-type pin to anything at its position
                # (SCH_PIN::ConnectionPropagatesTo): the pin is a net of its own.
                k = ("nc_pin", len(nc_pins))
                pos = key(pin["x"], pin["y"], sheet)
                parent.setdefault(pos, pos)  # what else lands here keeps its place in net order
                parent[k] = k
                point_info[k] = [{
                    "source": "pin",
                    "component": comp["reference"],
                    "pin_number": pin["number"],
                    "pin_name": pin["name"],
                    "pin_type": pin["type"],
                    "_pin": symbol_pin,
                }]
                nc_pins.append((k, pos))
                continue
            if is_pwr_flag:
                add_point(pin["x"], pin["y"], {
                    "source": "pwr_flag",
                    "component": comp["reference"],
                    "pin_number": pin["number"],
                }, sheet)
            else:
                k = add_point(pin["x"], pin["y"], {
                    "source": "pin",
                    "component": comp["reference"],
                    "pin_number": pin["number"],
                    "pin_name": pin["name"],
                    "pin_type": pin["type"],
                    "_pin": symbol_pin,
                }, sheet)
                number_keys.setdefault(pin["number"], []).append(k)
        # KiCad 10 jumper symbols join, inside the placed symbol, the pins of each jumper
        # pin group and (with duplicate_pin_numbers_are_jumpers) the pins sharing a number.
        if comp.get("_jumper_groups"):
            groups, dup_numbers = comp["_jumper_groups"]
            linked = [ks for ks in number_keys.values() if len(ks) > 1] if dup_numbers else []
            linked += [[k for n in sorted(g) for k in number_keys.get(n, [])] for g in groups]
            for ks in linked:
                for k in ks[1:]:
                    union(ks[0], k)

    # Add wire endpoints and union them.
    # Also build a list of wire segments so we can detect points that land
    # mid-wire (labels, junctions and bus-entry taps placed on a wire between
    # its endpoints).
    wire_segments = []  # list of (k1, k2, x1, y1, x2, y2, sheet)
    # Spatial grid index for fast wire segment lookup — avoids O(W*P) scans.
    # Grid cell size of 5mm captures typical KiCad schematic wire lengths.
    _WIRE_GRID_SIZE = 5.0
    wire_grid: dict[tuple, list[int]] = {}  # (sheet, gx, gy) -> [index into wire_segments]

    for wire in wires:
        sheet = wire.get("_sheet", 0)
        k1 = add_point(wire["x1"], wire["y1"], {"source": "wire"}, sheet)
        k2 = add_point(wire["x2"], wire["y2"], {"source": "wire"}, sheet)
        union(k1, k2)
        idx = len(wire_segments)
        wire_segments.append((k1, k2, wire["x1"], wire["y1"], wire["x2"], wire["y2"], sheet))
        # Index this segment in all grid cells its bounding box overlaps
        min_x, max_x = min(wire["x1"], wire["x2"]), max(wire["x1"], wire["x2"])
        min_y, max_y = min(wire["y1"], wire["y2"]), max(wire["y1"], wire["y2"])
        gx0 = int(min_x // _WIRE_GRID_SIZE)
        gx1 = int(max_x // _WIRE_GRID_SIZE)
        gy0 = int(min_y // _WIRE_GRID_SIZE)
        gy1 = int(max_y // _WIRE_GRID_SIZE)
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                wire_grid.setdefault((sheet, gx, gy), []).append(idx)

    def wires_near(px, py, sheet):
        return wire_grid.get((sheet, int(px // _WIRE_GRID_SIZE), int(py // _WIRE_GRID_SIZE)), ())

    def union_with_overlapping_wires(k, px, py, sheet, dist_iu, info):
        """Union point k with every same-sheet wire within dist_iu IU of it.

        dist_iu None joins no wire here (a pin meets a wire only at its end,
        which shares k). A wire within 0.05 mm that does not join is kept as a
        near-miss candidate.
        """
        for idx in wires_near(px, py, sheet):
            wk1, wk2, wx1, wy1, wx2, wy2, _ws = wire_segments[idx]
            if dist_iu is not None and segment_hit_iu(k[1:], wk1[1:], wk2[1:], dist_iu):
                union(k, wk1)
                # no early return — a junction/label at a crossing
                # must join every wire under it, matching KiCad's
                # connection_graph (all coincident lines are inserted).
            elif _point_on_segment(px, py, wx1, wy1, wx2, wy2):
                near_wires.setdefault((k, idx), (px, py, info))

    # Bus pass classification. Group bus wires/entries per sheet, build a
    # BusGraph for every sheet that carries bus wire, and attach each label on
    # a bus wire to its cluster. Only a bus-named label on a bus wire is removed
    # from ordinary label handling (it creates no coordinate point, no label_keys
    # entry, no net_labels): it would otherwise be a net of its own with no pins,
    # joined to the child's by name. Where a plain-named label outranks it, the
    # bus pass makes the wire a net and joins that net by the port's name.
    # Every other label stays an ordinary one: a plain-named label on a bus wire,
    # and a bus-named label on no bus wire, which the bus pass makes a bus as
    # well when it drives its net.
    bus_graphs: dict[int, BusGraph] = {}
    bus_aliases: dict = {}
    bus_label_idx: set[int] = set()
    bus_named_labels: list[tuple] = []  # (sheet, bare, x, y, role), local/global/hier
    off_wire_bus_items: list[tuple] = []  # (sheet, bare, role, label): bus-named, on no bus wire
    bus_wire_ports: list[tuple] = []  # (sheet, label): bus-named port that lies on a bus wire
    cluster_prio: dict[tuple, int] = {}  # (sheet, cluster) -> naming priority of its bus label
    member_slots: set = set()  # bus member slots whose net KiCad names after the member
    bus_active = False

    def label_bare_name(lbl):
        raw = lbl["name"]
        if isinstance(raw, list):
            raw = str(raw[0]) if raw else ""
        return lbl.get("_bare_name", raw)

    if bus_elements is not None:
        bus_aliases = {a["name"]: a["members"]
                       for a in bus_elements.get("bus_aliases", [])}
        # A bus needs no bus wire: a bus-named label, hierarchical label or sheet pin makes
        # one. A name that holds a text variable is not judged here (KiCad expands it first).
        bus_active = bool(bus_elements.get("bus_wires")) or any(
            "${" not in label_bare_name(lbl)
            and expand_bus_name(label_bare_name(lbl), bus_aliases) is not None
            for lbl in labels)
    if bus_active:
        wires_by_sheet: dict[int, list] = {}
        entries_by_sheet: dict[int, list] = {}
        for bw in bus_elements.get("bus_wires", []):
            wires_by_sheet.setdefault(bw.get("_sheet", 0), []).append(bw)
        for be_ in bus_elements.get("bus_entries", []):
            entries_by_sheet.setdefault(be_.get("_sheet", 0), []).append(be_)
        junctions_by_sheet: dict[int, list] = {}
        for j in junctions:
            junctions_by_sheet.setdefault(j.get("_sheet", 0), []).append(j)
        for s in wires_by_sheet:
            bus_graphs[s] = BusGraph(s, wires_by_sheet[s],
                                     entries_by_sheet.get(s, []), bus_aliases,
                                     junctions_by_sheet.get(s, ()))
        for idx, lbl in enumerate(labels):
            s = lbl.get("_sheet", 0)
            g = bus_graphs.get(s)
            bare = label_bare_name(lbl)
            if lbl.get("_is_sheet_pin"):
                role = "pin"
            elif lbl["type"] == "hierarchical_label":
                role = "hier"
            elif lbl["type"] == "global_label":
                role = "global"
            else:
                role = "local"
            if expand_bus_name(bare, bus_aliases) is None:
                # A plain-named sheet pin or hierarchical label on a bus wire is a port of
                # that bus; it stays an ordinary label as well.
                if g is not None and role in ("pin", "hier") and isinstance(bare, str) and bare:
                    g.add_net_port(bare, lbl["x"], lbl["y"],
                                   ns=lbl.get("_hier_ns", ""), role=role)
                elif g is not None:
                    # any other label still joins the bus wires through its point
                    g.add_net_label(bare, lbl["x"], lbl["y"], role=role)
                continue
            if g is not None and g.add_bus_label(bare, lbl["x"], lbl["y"],
                                                 ns=lbl.get("_hier_ns", ""), role=role,
                                                 shape=lbl.get("_pin_shape", "")):
                bus_label_idx.add(idx)
                if role != "pin":
                    bus_named_labels.append((s, bare, lbl["x"], lbl["y"], role))
                if role in ("pin", "hier"):
                    bus_wire_ports.append((s, lbl))
            elif "${" in bare:
                if g is not None:
                    g.note_unresolved("label_not_on_bus_wire", bare)
            else:
                # Judged in the bus pass, once the nets its point belongs to are known.
                off_wire_bus_items.append((s, bare, role, lbl))

    # Add labels — in KiCad, labels can be placed anywhere on a wire,
    # not just at endpoints, so we must check for mid-wire placement.
    label_keys: dict[str, list] = {}  # label_name -> list of coordinate keys
    for idx, lbl in enumerate(labels):
        if idx in bus_label_idx:
            continue
        sheet = lbl.get("_sheet", 0)
        # Defensive coercion — malformed labels can have list names
        lbl_name = lbl["name"]
        if isinstance(lbl_name, list):
            lbl_name = str(lbl_name[0]) if lbl_name else ""
        lbl_info = {
            "source": "label",
            "name": lbl_name,
            "label_type": lbl["type"],
            "bare_name": lbl.get("_bare_name"),
            "is_sheet_pin": bool(lbl.get("_is_sheet_pin")),
        }
        k = add_point(lbl["x"], lbl["y"], lbl_info, sheet)
        # Only global labels and power symbols connect across sheets.
        # Local labels only connect within the same sheet (handled by wire union).
        if lbl["type"] == "global_label":
            label_keys.setdefault(lbl_name, []).append(k)
            # KiCad also joins a global label to same-name local labels on its own sheet.
            label_keys.setdefault((lbl_name, sheet), []).append(k)
        elif lbl["type"] == "hierarchical_label":
            # Cross-sheet by (namespaced) name — the pre-existing hier union.
            # A hierarchical label on a top-level sheet has no parent sheet pin and keeps its
            # bare name; KiCad scopes it to that sheet, so it must not meet a global label
            # or power net of that name elsewhere (it still joins on its own sheet).
            if lbl.get("_is_sheet_pin") or not is_root_sheet(sheet):
                label_keys.setdefault(lbl_name, []).append(k)
            # AND same-name LOCAL labels on this sheet: KiCad joins a real
            # hierarchical label to same-name local labels within its own sheet
            # (openmd's root V_{ANA}, where a hier V_{ANA} and a local V_{ANA}
            # name one net). Sheet PINS are excluded: a sheet pin's bare name is
            # the child's, and several pins for different child instances share
            # one bare name on one parent sheet — they must stay per-instance
            # (mapped through the hierarchy), never merged by same-sheet name.
            if not lbl.get("_is_sheet_pin"):
                bare = lbl.get("_bare_name", lbl_name)
                label_keys.setdefault((bare, sheet), []).append(k)
        else:
            # Local labels: union same-name labels within this sheet only
            local_key = (lbl_name, sheet)
            label_keys.setdefault(local_key, []).append(k)
        # KiCad joins a label to a wire it hits within 1 IU.
        union_with_overlapping_wires(k, lbl["x"], lbl["y"], sheet, 1, lbl_info)

    # Add power symbols — compute actual pin position from lib symbol.
    # PWR_FLAG is a DRC-only marker (tells ERC a net has a power source).
    # It doesn't create real connectivity, so exclude it entirely.
    for ps in power_symbols:
        if ps["net_name"] == "PWR_FLAG" or ps.get("_drives") is False:
            continue
        sheet = ps.get("_sheet", 0)
        ps_info = {
            "source": "power_symbol",
            "net_name": ps["net_name"],
            "power_scope": ps.get("_power_scope", "global"),
        }
        k = add_point(ps["x"], ps["y"], ps_info, sheet)
        # Global power symbols connect across all sheets; local power symbols
        # only connect within the same sheet (isolated power domains).
        if ps.get("_power_scope") == "local":
            local_key = (ps["net_name"], sheet)
            label_keys.setdefault(local_key, []).append(k)
        else:
            label_keys.setdefault(ps["net_name"], []).append(k)
            # ... and a same-name local label on its sheet joins it, as for a global label.
            label_keys.setdefault((ps["net_name"], sheet), []).append(k)
        # A power symbol is a pin: KiCad joins it to a wire only at a wire end.
        union_with_overlapping_wires(k, ps["x"], ps["y"], sheet, None, ps_info)

    # Legacy hidden power-in pins: in KiCad 4/5, ICs could have invisible
    # power-in pins (VCC, GND) that create implicit global net connections
    # by pin name.  These pins have no wires attached — they connect solely
    # by their name matching other hidden power pins or power symbols.
    # A power-input pin of a power-flagged library symbol is global even when
    # visible (SCH_PIN::IsGlobalPower).
    global_power_pins: list[tuple] = []  # (point key, pin name)
    for comp in components:
        if comp.get("type") == "power_symbol":
            continue
        sheet = comp.get("_sheet", 0)
        for pin in comp.get("pins", []):
            if ((pin.get("hidden") or comp.get("_global_power_part"))
                    and pin["type"] == "power_in" and pin["name"]):
                k = key(pin["x"], pin["y"], sheet)
                global_power_pins.append((k, pin["name"]))
                label_keys.setdefault(pin["name"], []).append(k)
                label_keys.setdefault((pin["name"], sheet), []).append(k)

    # Union global/hierarchical labels and power symbols with the same name.
    # This is what connects nets across different parts of the schematic.
    for lbl_name, keys in label_keys.items():
        for j in range(1, len(keys)):
            union(keys[0], keys[j])
    for tie in label_ties or ():
        tied = [label_keys[name][0] for name in tie if name in label_keys]
        for k in tied[1:]:
            union(tied[0], k)

    # Add junctions — also check mid-wire placement
    for junc in junctions:
        sheet = junc.get("_sheet", 0)
        junc_info = {"source": "junction"}
        k = add_point(junc["x"], junc["y"], junc_info, sheet)
        # KiCad joins a junction to the wires it lies exactly on.
        union_with_overlapping_wires(k, junc["x"], junc["y"], sheet, 0, junc_info)

    # Add no-connect markers to the union-find so NC'd pins are absorbed into
    # the same group and the resulting net gets tagged as intentional NC.
    # Without this, NC'd pins that have no wire create isolated __unnamed_N nets
    # that look like unfinished connections to downstream analysis.
    if no_connects:
        for nc in no_connects:
            sheet = nc.get("_sheet", 0)
            # A no-connect marker is an ERC annotation, never a connection.
            # add_point() already shares the coordinate key with a pin or wire
            # endpoint on the same point, which is all the absorption and NC
            # tagging described above needs. Unioning the marker with every
            # *overlapping* wire also caught wires passing mid-span beneath it,
            # which KiCad does not connect, dragging the NC'd pin into that
            # wire's net — a false-positive connection.
            add_point(nc["x"], nc["y"], {"source": "no_connect"}, sheet)

    # A bus entry with neither end on a bus is a piece of wire: it joins what its two ends
    # touch (KiCad 10, updateItemConnectivity). A wire that only passes under an end is not
    # joined, and an end that meets nothing but another entry, a no-connect-type pin or a
    # bus-named local label joins nothing.
    if bus_elements is not None:
        bus_labels = Counter(key(lbl["x"], lbl["y"], s)
                             for s, _bare, role, lbl in off_wire_bus_items if role == "local")
        bus_ends: dict[int, list] = {}  # sheet -> the two ends of each bus wire
        for bw in bus_elements.get("bus_wires", []):
            bus_ends.setdefault(bw.get("_sheet", 0), []).append(
                (to_iu(bw["x1"]), to_iu(bw["y1"]), to_iu(bw["x2"]), to_iu(bw["y2"])))
        for be_ in bus_elements.get("bus_entries", []):
            sheet = be_.get("_sheet", 0)
            k1 = key(be_["x"], be_["y"], sheet)
            k2 = key(be_["x"] + be_["dx"], be_["y"] + be_["dy"], sheet)
            if all(len(point_info.get(k, ())) > bus_labels[k] for k in (k1, k2)) and not any(
                    segment_hit_iu(k[1:], b[:2], b[2:], _BUS_HALF_WIDTH_IU)
                    for b in bus_ends.get(sheet, ()) for k in (k1, k2)):
                union(k1, k2)

    # Bus pass unions. A bus member is joined into the coordinate
    # union-find through a synthetic slot key ("bus", sheet, cluster, member).
    # Two mechanisms feed the same slot:
    #   (A) by name — a wire labelled with a member name (Increment0) IS that
    #       member, bus entry or not (KiCad names bus members after labels);
    #   (C) across a sheet pin — the members of the parent's bus map onto the
    #       members of each child bus that carries the pin's name (vectors by
    #       position, groups by member name).
    # A bus entry on a bus feeds none: (B) only reports entries whose wire names no member.
    if bus_active and (bus_graphs or off_wire_bus_items):
        # A bus needs no bus wire. KiCad types a subgraph by its driver (ResolveDrivers), so
        # a bus-named label, hierarchical label or sheet pin on a net wire, or on nothing, is
        # a bus unless a plain-named driver of its net on the sheet outranks it: global
        # label, power symbol or global power pin, local power symbol, local label,
        # hierarchical label, sheet pin, and at equal rank the lower name.
        if off_wire_bus_items:
            rank_of = {"global": 0, "local": 3, "hier": 4, "pin": 5}
            off_wire_points = {
                (key(lbl["x"], lbl["y"], s), lbl["name"] if isinstance(lbl["name"], str) else "")
                for s, _bare, _role, lbl in off_wire_bus_items}
            # (sheet, net root) -> (rank, sort name) of the net's best plain-named driver there
            plain_best: dict = {}

            def offer(pk, r, nm):
                cand = (r, _driver_sort_name(nm))
                root = (pk[0], find(pk))
                if root not in plain_best or cand < plain_best[root]:
                    plain_best[root] = cand

            for pk, nm in global_power_pins:
                offer(pk, 1, nm)
            for pk, infos in point_info.items():
                for i in infos:
                    if i["source"] == "label":
                        if (pk, i.get("name")) in off_wire_points:
                            continue
                        lt = i.get("label_type") or "label"
                        if lt == "global_label":
                            r = 0
                        elif lt == "hierarchical_label":
                            r = 5 if i.get("is_sheet_pin") else 4
                        else:
                            r = 3
                        nm = i.get("bare_name") or i.get("name") or ""
                    elif i["source"] == "power_symbol":
                        r = 2 if i.get("power_scope") == "local" else 1
                        nm = i.get("net_name") or ""
                    else:
                        continue
                    offer(pk, r, nm)
            by_net: dict = {}
            for item in off_wire_bus_items:
                s, _bare, _role, lbl = item
                by_net.setdefault((s, find(key(lbl["x"], lbl["y"], s))), []).append(item)
            for root, items in by_net.items():
                s = root[0]
                g = bus_graphs.get(s)
                best = min((rank_of[role], _driver_sort_name(bare))
                           for _s, bare, role, _lbl in items)
                if root in plain_best and plain_best[root] < best:
                    if g is not None:
                        for _s, bare, _role, _lbl in items:
                            g.note_unresolved("label_not_on_bus_wire", bare)
                    continue
                if g is None:
                    g = bus_graphs[s] = BusGraph(s, [], entries_by_sheet.get(s, []), bus_aliases,
                                                 junctions_by_sheet.get(s, ()))
                first = items[0][3]
                for _s, bare, role, lbl in items:
                    g.add_bus_label(bare, lbl["x"], lbl["y"], ns=lbl.get("_hier_ns", ""),
                                    role=role, point_ok=True, shape=lbl.get("_pin_shape", ""))
                    g.join_points(first["x"], first["y"], lbl["x"], lbl["y"])
                    if role != "pin":
                        bus_named_labels.append((s, bare, lbl["x"], lbl["y"], role))
        for g in bus_graphs.values():
            g.finalize()

        # A bus wire that carries no bus-named item is a net: its plain-named sheet pins and
        # hierarchical labels are joined. It stays a bus when one of its sheet pins leads to
        # a child's bus (the port matching below gives it that bus).
        bus_children = {(p["ns"], p["name"]) for g in bus_graphs.values() for p in g.ports
                        if p["role"] == "hier" and g.cluster_driver(p["cluster"]) is not None}
        for s in sorted(bus_graphs):
            for atts in bus_graphs[s].net_port_wires():
                if any(a["role"] == "pin" and (a["ns"], a["name"]) in bus_children
                       for a in atts):
                    continue
                x0, y0 = atts[0]["at"]
                for a in atts[1:]:
                    union(key(x0, y0, s), key(a["at"][0], a["at"][1], s))

        # A bus wire that a plain-named label drives is a net too, whatever bus-named items it
        # carries: its plain-named labels, hierarchical labels and sheet pins are joined, and
        # a bus-named sheet pin or hierarchical label on it carries the net across the sheet
        # boundary by name, as it does on an ordinary wire.
        net_point: dict = {}  # (sheet, cluster) -> a point of the net
        for s in sorted(bus_graphs):
            for cid, drv, points in bus_graphs[s].net_wires():
                k0 = net_point[(s, cid)] = key(drv["at"][0], drv["at"][1], s)
                for x, y in points:
                    union(k0, key(x, y, s))
        carried: dict = {}  # port name -> a point of a net one of its ports carries
        for s, lbl in bus_wire_ports:
            k0 = net_point.get((s, bus_graphs[s].cluster_at(lbl["x"], lbl["y"])))
            name = lbl["name"]
            if (k0 is None or not isinstance(name, str)
                    or not (lbl.get("_is_sheet_pin") or not is_root_sheet(s))):
                continue
            union(k0, carried.setdefault(name, k0))
            if name in label_keys:
                union(k0, label_keys[name][0])

        def bus_slot(sheet, cid, member):
            sk = ("bus", sheet, cid, member)
            if sk not in parent:
                parent[sk] = sk
            return sk

        # A bus does not merge two nets that each have a global driver (a global label, a
        # global power symbol or a global power pin): KiCad 10 leaves such a net under its own
        # name and gives that name to the bus member (propagateToNeighbors). Where two of them
        # share a member, KiCad's processing order picks the one the member's other nets
        # follow; here it is the first one joined.
        global_roots = {find(pk) for pk, _nm in global_power_pins}
        global_roots.update(
            find(pk) for pk, infos in point_info.items()
            if any(i.get("label_type") == "global_label"
                   or (i["source"] == "power_symbol" and i.get("power_scope") != "local")
                   for i in infos))
        kept_apart: list[tuple] = []  # (point, point) of two global nets that share a member
        same_member: dict[tuple, tuple] = {}  # member slot -> a slot its bus links it to

        def bus_member(slot):
            """The slot that stands for all slots the buses link to ``slot``, whatever their nets."""
            while slot in same_member:
                slot = same_member[slot]
            return slot

        def bus_union(a, b):
            if a[0] == "bus" and b[0] == "bus" and bus_member(a) != bus_member(b):
                same_member[bus_member(a)] = bus_member(b)
            ra, rb = find(a), find(b)
            if ra == rb:
                return
            if ra in global_roots and rb in global_roots:
                kept_apart.append((a, b))
                return
            union(ra, rb)
            if ra in global_roots:
                global_roots.add(rb)  # union() keeps rb as the root

        # The members each net carries on a sheet, by the nets as drawn, before a bus joins any.
        drawn_net = {ks[0]: find(ks[0]) for ks in label_keys.values()}
        members_on: dict[tuple, dict] = {}  # (sheet, net) -> {(bus name or cluster, member): slot}

        # KiCad makes such a net the first member of a bus on its sheet that carries the name
        # of a bus label on the wire, and names it after that member, unless a global label
        # or a global power pin drives the net.
        for (s, cid), k0 in net_point.items():
            buses = bus_graphs[s].same_named_buses(cid)
            if not buses or find(k0) in global_roots:
                continue
            for other, member in buses:
                member_slots.add(bus_slot(s, other, member))
                bus_union(k0, bus_slot(s, other, member))

        # (A) Name-based member joining for local/global/hier bus labels. Sheet-pin
        # ("pin") labels are excluded: their members name the child's nets,
        # not the parent's local nets, so they map only positionally in (C);
        # the one pin that drives a bus with no bus label joins by name in (A3).
        # A local/hier bus label accepts only the same-sheet LOCAL key
        # `(member, s)` — its members are local-scoped, so they must not fuse
        # with a coincidentally same-named GLOBAL label (keyed bare) elsewhere;
        # KiCad keeps local/hier bus scope separate from the global net space.
        # A global bus label also takes the bare key (below).
        #
        # Same-sheet bus-name joining (member_rep): a local or hierarchical
        # bus label has sheet scope — KiCad connects same-name local/hier
        # labels within a sheet. Two physically-separate bus clusters on one
        # sheet that carry labels sharing a member name are therefore one net
        # for that member (the member-level analogue of the ordinary same-name
        # local-label union that the bus pass suppressed for bus labels). This
        # is what chains a pass-through sheet's parent-side cluster to its
        # child-side sheet-pin clusters (e.g. m68k's Memory routing D[0..31]
        # down to Cache/SIMM/CDC). Sheet pins are excluded (not in
        # bus_named_labels), so a pin without a co-located local label does not
        # name-join — it connects only by wire and the positional match (C).
        #
        # A GLOBAL bus label's members are global nets, as KiCad names them: the
        # same member under any global bus on any sheet is one net, and a global
        # net label or power symbol of the member's name (the bare label_keys
        # entry) joins it.
        member_rep: dict[tuple, tuple] = {}  # (sheet, member) -> a member slot
        global_rep: dict[str, tuple] = {}  # member -> a slot, across sheets
        for s, bare, lx, ly, role in bus_named_labels:
            g = bus_graphs[s]
            cid = g.cluster_at(lx, ly)
            expansion = expand_bus_name(bare, bus_aliases)
            if not expansion or g.net_driven(cid):
                continue
            if role in ("local", "global"):
                pr = 0 if role == "global" else 2  # global_label / label naming priority
                if pr < cluster_prio.get((s, cid), 9):
                    cluster_prio[(s, cid)] = pr
            for member in expansion:
                slot = bus_slot(s, cid, member)
                lk = label_keys.get((member, s))
                if lk:
                    members_on.setdefault((s, drawn_net[lk[0]]), {})[(bare, member)] = slot
                    bus_union(slot, lk[0])
                rep = member_rep.get((s, member))
                if rep is None:
                    member_rep[(s, member)] = slot
                else:
                    bus_union(rep, slot)
                if role == "global":
                    grep_ = global_rep.get(member)
                    if grep_ is None:
                        global_rep[member] = slot
                    else:
                        bus_union(grep_, slot)
                    gk = label_keys.get(member)
                    if gk:
                        bus_union(slot, gk[0])

        # (A2) Several bus labels on one bus wire: KiCad renames the other
        # labels' members onto the label that drives the bus (matchBusMember),
        # so D[4..7] on a D[0..7] wire joins D4 with D0.
        for s in sorted(bus_graphs):
            g = bus_graphs[s]
            for cid in g.labelled_clusters():
                for m, d in g.member_aliases(cid):
                    bus_union(bus_slot(s, cid, m), bus_slot(s, cid, d))

        # (A3) A bus with no bus label is driven by one of its sheet pins. KiCad promotes
        # that pin to a strong driver (processSubGraphs), so its members join the sheet's
        # nets of the same name as a local bus label's do. Two exceptions: a global bus
        # label of the pin's name on the sheet blocks the promotion, and a group bus whose
        # name another bus on the sheet also carries is renamed, members included, which
        # leaves it nothing to join by name. What its members can join are the sheet's
        # labelled nets and the members of the labels that drive the sheet's other buses
        # (a label that does not drive its bus contributes none).
        driver_names: dict[int, list] = {}  # sheet -> (name, role) of each bus's driver
        driver_member: dict[tuple, tuple] = {}  # (sheet, member) -> slot under a driving label
        pin_driven: list[tuple] = []  # (sheet, cluster, driving pin)
        for s in sorted(bus_graphs):
            g = bus_graphs[s]
            for cid in g.labelled_clusters():
                if g.net_driven(cid):
                    continue
                drv = g.cluster_driver(cid)
                if drv is not None:
                    for member in drv["expansion"]:
                        driver_member.setdefault((s, member), bus_slot(s, cid, member))
                else:
                    drv = g.pin_driver(cid)
                    if drv is None:
                        continue
                    pin_driven.append((s, cid, drv))
                driver_names.setdefault(s, []).append((drv["name"], drv["role"]))
        pin_joined: dict[tuple, set] = {}  # (sheet, cluster) -> members its driving pin joins
        for s, cid, drv in pin_driven:
            names = driver_names[s]
            if (drv["name"], "global") in names:
                continue
            if (bus_kind(drv["name"]) == "group"
                    and sum(1 for n, r in names if n == drv["name"] and r != "global") > 1):
                continue
            pin_joined[(s, cid)] = set(drv["expansion"])
            for member in drv["expansion"]:
                slot = bus_slot(s, cid, member)
                lk = label_keys.get((member, s))
                if lk:
                    members_on.setdefault((s, drawn_net[lk[0]]), {})[(cid, member)] = slot
                    bus_union(slot, lk[0])
                rep = driver_member.get((s, member))
                if rep is not None:
                    bus_union(rep, slot)

        # (B) A bus entry on a bus joins nothing by itself: the member labels on its wire do, in
        # (A). Two wires that only cross at an entry's tip are two nets in KiCad 10; wires that
        # end there, or that a junction or a label joins there, are one net by now. Read before
        # (C), which joins nets through their buses.
        tap_points = []  # (sheet, the tip and a point of each wire under it, tap)
        for s in sorted(bus_graphs):
            for tap in bus_graphs[s].taps:
                tk = key(tap["x"], tap["y"], s)
                is_new = tk not in parent
                add_point(tap["x"], tap["y"], {"source": "bus_tap"}, s)
                under = [wire_segments[idx][0] for idx in wires_near(tap["x"], tap["y"], s)
                         if _point_on_segment(tap["x"], tap["y"], *wire_segments[idx][2:6])]
                if is_new and under:
                    union(tk, under[0])  # a point of that wire's net, not a net of its own
                tap_points.append((s, [tk, *under], tap))

        # Local label names of each net on each sheet: a label on another sheet says nothing
        # about this sheet's bus.
        label_names: dict = {}  # (sheet, net root) -> names
        for pk, infos in point_info.items():
            for i in infos:
                if (i["source"] == "label"
                        and (i.get("label_type") or "label")
                        in ("label", "directive_label") and i.get("name")):
                    label_names.setdefault((pk[0], find(pk)), set()).add(i["name"])

        # A wire with no label is reported apart from one whose label is no member of the bus.
        for s, points, tap in tap_points:
            g = bus_graphs[s]
            if g.net_named_only(tap["cluster"]) or g.net_driven(tap["cluster"]):
                continue  # the wire is a net: it has no members for an entry to pick
            names = set().union(*(label_names.get((s, find(k)), ()) for k in points))
            if not names:
                g.note_unresolved("unlabeled_entry_tap", None)
            elif g.cluster_member_set(tap["cluster"]) is not None:
                # A sheet pin's member names are the child's: only a driving pin's count.
                members = (g.label_member_set(tap["cluster"])
                           | pin_joined.get((s, tap["cluster"]), set()))
                if not names & members:
                    g.note_unresolved("entry_tap_name_not_in_bus", sorted(names)[0])

        # (C) Sheet-pin port matching. Each port carries the bus that drives its cluster
        # (the members in the driver's order, its name, its rank among label kinds; rank 3
        # where no bus label drives).
        pin_ports, hier_ports = [], []
        for s in sorted(bus_graphs):
            g = bus_graphs[s]
            for p in g.ports:
                p = dict(p, sheet=s)
                side = "parent" if p["role"] == "pin" else "child"
                p[side + "_ordered"] = g.cluster_ordered(p["cluster"], len(p["members"]))
                p[side + "_name"] = g.last_label
                drv = g.cluster_driver(p["cluster"])
                p[side + "_rank"] = g._DRIVER_RANK[drv["role"]] if drv else 3
                (pin_ports if side == "parent" else hier_ports).append(p)

        # (C0) Sheet pins on a bus wire that carries no bus label. The wire takes the bus of
        # the best driver among the child buses its pins lead to (KiCad
        # propagateToNeighbors: the strongest label kind, then the name with its sheet
        # path), and every child pairs onto that driver in (C); plain-named pins take part.
        # The members the driving pin names keep their own slots, so what joined them by
        # name stays joined; a driver member no pin member stands for gets a slot of the
        # chain's own.
        # Where no pin leads to a child bus, KiCad picks one pin to drive the wire (an
        # output-shaped pin, then the name) and clones its bus onto the other pins, so
        # every child maps by position onto the driving pin's members in (C). The members a
        # pin names do not decide, and the pins' own member names stay apart: X[2..5]
        # beside X[0..5] maps its X2 onto X0, it does not join X2. Pins of mixed kinds (a
        # vector beside a group) keep their own members and join pin to pin with
        # pair_bus_members.
        pins_by_cluster: dict[tuple, list] = {}
        for p in pin_ports:
            pins_by_cluster.setdefault((p["sheet"], p["cluster"]), []).append(p)
        hier_by_key: dict[tuple, list] = {}
        for h in hier_ports:
            hier_by_key.setdefault((h["ns"], h["name"]), []).append(h)

        def chain_name(h):
            in_range = sheet_paths and 0 <= h["sheet"] < len(sheet_paths)
            return (sheet_paths[h["sheet"]] if in_range else "") + h["child_name"]

        for grp in pins_by_cluster.values():
            if any(q["parent_ordered"] for q in grp):
                continue
            kids = [h for q in grp for h in hier_by_key.get((q["ns"], q["name"]), ())
                    if h["child_ordered"]]
            if kids:
                best = min(kids, key=lambda h: (h["child_rank"], chain_name(h)))
                s, cid = grp[0]["sheet"], grp[0]["cluster"]
                pin_drv = bus_graphs[s].pin_driver(cid)
                to_pin: dict = {}  # chain driver member -> the driving pin's member for it
                if pin_drv is not None:
                    onto, _reason = pair_onto_driver(best["child_name"], best["child_ordered"],
                                                     pin_drv["name"], pin_drv["expansion"])
                    for dm, pm in onto:
                        to_pin.setdefault(dm, pm)
                slots = {dm: ((cid, to_pin[dm]) if dm in to_pin else (("chain", cid), dm))
                         for dm in best["child_ordered"]}
                for q in grp:
                    q["parent_ordered"] = list(best["child_ordered"])
                    q["parent_name"] = best["child_name"]
                    q["parent_rank"] = best["child_rank"]
                    q["parent_slots"] = slots
                continue
            grp = [q for q in grp if not q["net_port"]]
            if len(grp) < 2:
                continue
            if len({bus_kind(q["name"]) for q in grp}) == 1:
                drv = min(grp, key=lambda q: (q["shape"] != "output",
                                              _driver_sort_name(q["name"])))
                for q in grp:
                    q["parent_ordered"] = list(drv["members"])
                    q["parent_name"] = drv["name"]
                continue
            for other in grp[1:]:
                member_pairs, _reason = pair_bus_members(
                    grp[0]["name"], grp[0]["members"], other["name"], other["members"])
                for rm, em in member_pairs:
                    bus_union(bus_slot(grp[0]["sheet"], grp[0]["cluster"], rm),
                              bus_slot(other["sheet"], other["cluster"], em))

        all_unresolved: list = []
        for (ps, pc, pm), (cs, cc, cm) in match_ports(
                pin_ports, hier_ports, all_unresolved):
            bus_union(bus_slot(ps, pc, pm), bus_slot(cs, cc, cm))

        # The exception to bus_union's rule: a net that carries two bus members on one sheet
        # ties them together, and KiCad 10 gives its name to the nets of both, the globally
        # driven ones included (buildConnectionGraph, "buses that have been linked together").
        # On any other member that net stays apart from another global net.
        tied = {bus_member(slot) for on in members_on.values() if len(on) > 1
                for slot in on.values()}
        for a, b in kept_apart:
            if any(k[0] == "bus" and bus_member(k) in tied for k in (a, b)):
                union(a, b)

        bus_elements["_unresolved"] = all_unresolved + [
            u for s in sorted(bus_graphs) for u in bus_graphs[s].unresolved]

    _record_near_misses(near_buckets, near_wires, wire_segments, find, sheet_names, diagnostics)

    # An NC-type pin is touched when another pin or a connection point other than a
    # no-connect marker sits on it (ERC TestNoConnectPins); stacked NC pins report once.
    nc_keys = {k for k, _pos in nc_pins}
    net_groups: dict[tuple, list[tuple]] = {}
    for k in parent:
        if k not in nc_keys:
            net_groups.setdefault(find(k), []).append(k)
    named_roots = {r for r, ms in net_groups.items()
                   if any(i["source"] in ("pin", "label", "power_symbol")
                          for m in ms for i in point_info.get(m, ()))}
    nc_touched: set = set()
    nc_marked: set = set()
    nc_later: set = set()  # split off a net that still exists: numbered after the other nets
    seen_positions: set = set()
    for k, pos in nc_pins:
        here = point_info.get(pos, ())
        if any(i["source"] == "no_connect" for i in here):
            nc_marked.add(k)
        if any(i["source"] != "no_connect" for i in here) and pos not in seen_positions:
            nc_touched.add(k)
        if find(pos) in named_roots or pos in seen_positions:
            nc_later.add(k)
        seen_positions.add(pos)

    # Build net groups
    ordered: dict[tuple, list[tuple]] = {}
    for k in parent:
        if k in nc_keys:
            if k not in nc_later:
                ordered[k] = [k]
            continue
        r = find(k)
        if r not in ordered:
            ordered[r] = net_groups[r]
    for k, _pos in nc_pins:
        if k in nc_later:
            ordered[k] = [k]
    net_groups = ordered

    # Name the nets
    staged = []
    net_id = 0
    for root_k, members in net_groups.items():
        # Collect all info for this net
        all_info = []
        for m in members:
            all_info.extend(point_info.get(m, []))

        # Find net name using KiCad's driver priority (connection_graph.h PRIORITY):
        # global label > power symbol (global, then local) > local label >
        # hierarchical label > sheet pin
        _NET_NAME_PRIORITY = {
            "global_label": 0,
            "power_symbol": 1,
            "label": 2,
            "hierarchical_label": 3,
            "sheet_pin": 4,
            "directive_label": 5,
        }

        # Accumulate every global / hierarchical / local label attached to
        # this net (LB-001 reads this; also useful for report annotations).
        # Dedup by (name, label_type).
        # best = (priority, tiebreak_sheet, tiebreak_name, name, is_local, sheet)
        # At equal priority KiCad prefers the shallower sheet, then the lower
        # full net name, sheet path included ("/Amplifier/EN" before
        # "/Video/AMP_STB"; ResolveDrivers, propagateToNeighbors).
        # tiebreak_sheet is -1 for global-scope sources, else the sheet depth
        # and tiebreak_name the escaped name behind the sheet path (sheet names
        # escaped, separators plain, as KiCad's PathHumanReadable).  Without
        # sheet_paths it is the sheet index (breadth-first, never deeper for a
        # lower index) and the bare escaped name.
        best = None
        net_labels_seen: dict[tuple[str, str], dict] = {}
        labels_read: set[tuple[str, str]] = set()  # those a label carries, not only a sheet pin
        net_labels: list[dict] = []
        # A bus member names a net that has pins, and only from a sheet where no
        # label or power symbol on the net sits: there the wire's own label drives it.
        has_pins = any(i["source"] == "pin" for i in all_info)
        label_sheets = {m[0] for m in members if m[0] != "bus" and any(
            i["source"] in ("label", "power_symbol") for i in point_info.get(m, ()))}
        # A net that KiCad made a bus member takes the member's name: among sheet-scoped
        # names only that one counts, and the member's slot offers it on any sheet.
        forced = {m[3] for m in members if m in member_slots}
        rest = None
        for m in members:
            m_sheet = m[0]
            slot_info = ()
            if (has_pins and m[0] == "bus" and (m[1], m[2]) in cluster_prio
                    and (m[1] not in label_sheets or m in member_slots)):
                m_sheet = m[1]
                slot_info = ({"source": "bus_member", "name": m[3],
                              "prio": cluster_prio[(m[1], m[2])]},)
            for info in (*point_info.get(m, ()), *slot_info):
                src = info["source"]
                if src == "power_symbol":
                    p = _NET_NAME_PRIORITY["power_symbol"]
                    cand_name = info["net_name"]
                    is_local = info.get("power_scope") == "local"
                    sheet_scoped = is_local
                    tie_name = cand_name
                elif src == "bus_member":
                    p = info["prio"]
                    cand_name = info["name"]
                    is_local = sheet_scoped = p == _NET_NAME_PRIORITY["label"]
                    tie_name = cand_name
                elif src == "label":
                    lbl_name = info.get("name") or ""
                    lbl_type = info.get("label_type") or "label"
                    p = _NET_NAME_PRIORITY.get(
                        "sheet_pin" if info.get("is_sheet_pin") else lbl_type, 2)
                    cand_name = lbl_name
                    # a top-level sheet's own hierarchical label is local to that sheet
                    is_local = (lbl_type in ("label", "directive_label")
                                or (lbl_type == "hierarchical_label"
                                    and not info.get("is_sheet_pin")
                                    and is_root_sheet(m_sheet)))
                    sheet_scoped = lbl_type != "global_label"
                    tie_name = info.get("bare_name") or lbl_name
                    key_tuple = (lbl_name, lbl_type)
                    if lbl_name and key_tuple not in net_labels_seen:
                        entry = {"name": lbl_name, "type": lbl_type, "_sheet_name": set()}
                        if info.get("bare_name"):
                            entry["_bare_name"] = info["bare_name"]
                        net_labels_seen[key_tuple] = entry
                        net_labels.append(entry)
                    if lbl_name:
                        # the sheet files the label is drawn in (LB-001)
                        net_labels_seen[key_tuple]["_sheet_name"].add(
                            sheet_files[m_sheet] if sheet_files
                            and 0 <= m_sheet < len(sheet_files) else m_sheet)
                        if not info.get("is_sheet_pin"):
                            labels_read.add(key_tuple)
                else:
                    continue
                if cand_name:
                    if kicad5_names:
                        # the whole rank, the priority included, in KiCad 5's order
                        p, *tie = _kicad5_driver_rank(_NET_NAME_PRIORITY, p, sheet_scoped,
                                                      tie_name, sheet_paths, m_sheet)
                    elif not sheet_scoped:
                        tie = (-1, _driver_sort_name(tie_name))
                    elif sheet_paths and 0 <= m_sheet < len(sheet_paths):
                        sp = sheet_paths[m_sheet]
                        tie = (sp.count("/"), sp + _driver_sort_name(tie_name))
                    else:
                        tie = (m_sheet, _driver_sort_name(tie_name))
                    cand = (p, *tie, cand_name, is_local, m_sheet)
                    if forced and sheet_scoped and tie_name not in forced:
                        if rest is None or cand[:3] < rest[:3]:
                            rest = cand
                    elif best is None or cand[:3] < best[:3]:
                        best = cand
        # A sheet pin that no label answers (its file is missing, or has no such label) does not
        # show which file it leads to: its namespaced name keeps its sheet symbol apart.
        for key_tuple, entry in net_labels_seen.items():
            if key_tuple not in labels_read:
                entry["_sheet_name"].add(key_tuple[0])
        best = best or rest
        net_name = best[3] if best else None

        # Check if any member of this group is a no-connect marker OR a
        # library-defined NC pin (pin type "no_connect" in the symbol def).
        nc_marker = (any(i["source"] == "no_connect" for i in all_info)
                     or root_k in nc_marked)
        has_nc_marker = (
            nc_marker
            or any(i.get("pin_type") in ("no_connect", "unconnected")
                   for i in all_info if i["source"] == "pin")
        )

        has_pwr_flag = any(i["source"] == "pwr_flag" for i in all_info)
        # (reference, pin number, sheet, x, y) of every PWR_FLAG pin on the net
        pwr_flags = [(i["component"], i.get("pin_number", "1"), *m)
                     for m in members if m[0] != "bus" and m not in nc_keys
                     for i in point_info.get(m, ()) if i["source"] == "pwr_flag"]
        # KiCad reports no "no-connect connected" for a marker placed on a hierarchical
        # label or a sheet pin: it marks the port itself as unused.
        nc_points = [m for m in members
                     if any(i["source"] == "no_connect" for i in point_info.get(m, ()))]
        nc_on_port = bool(nc_points) and all(
            any(i["source"] == "label" and (i.get("label_type") == "hierarchical_label"
                                            or i.get("is_sheet_pin"))
                for i in point_info.get(m, ())) for m in nc_points)

        if net_name is None:
            # Only create unnamed nets if they have component pins
            if not has_pins:
                continue
            net_name = f"__unnamed_{net_id}"
            net_id += 1

        # Collect pin connections
        pin_connections = []
        symbol_pins = set()
        for info in all_info:
            if info["source"] == "pin":
                pin_connections.append({
                    "component": info["component"],
                    "pin_number": info["pin_number"],
                    "pin_name": info["pin_name"],
                    "pin_type": info["pin_type"],
                })
                symbol_pins.add(info["_pin"])

        # Keep nets that have pin connections, OR named nets (from labels/power symbols)
        # even without pins — this supports legacy files where pin positions aren't available
        if pin_connections or not net_name.startswith("__unnamed_"):
            staged.append({
                "bare": net_name,
                "is_local": bool(best) and best[4],
                "sheet": best[5] if best else 0,
                "pins": pin_connections,
                "symbol_pins": len(symbol_pins),
                "point_count": len([m for m in members if m[0] != "bus"]),
                "no_connect": has_nc_marker,
                "has_pwr_flag": has_pwr_flag,
                "pwr_flags": pwr_flags,
                "nc_marker": nc_marker,
                "nc_on_port": nc_on_port,
                "nc_touched": root_k in nc_touched,
                "labels": net_labels,
            })

    # one entry per union-find group. On bare-name collisions the
    # global-scope group keeps the bare key; local groups get KiCad-style
    # /<sheet>/<name> keys (sheet file stem, #N for repeated instance stems).
    n_sheets = 1 + max((e["sheet"] for e in staged), default=0)
    sheet_labels, _stem_counts = [], {}
    for i in range(n_sheets):
        stem = (sheet_names[i] if sheet_names and i < len(sheet_names)
                else f"sheet{i}")
        _stem_counts[stem] = _stem_counts.get(stem, 0) + 1
        n = _stem_counts[stem]
        sheet_labels.append(stem if n == 1 else f"{stem}#{n}")

    by_bare: dict[str, list[dict]] = {}
    for e in staged:
        by_bare.setdefault(e["bare"], []).append(e)

    nets = {}
    for bare, entries in by_bare.items():
        for e in entries:
            if len(entries) == 1 or not e["is_local"]:
                k = bare
            else:
                k = f"/{sheet_labels[e['sheet']]}/{bare}"
            n = 2
            while k in nets:
                k = f"/{sheet_labels[e['sheet']]}/{bare}#{n}"
                n += 1
            entry = {
                "name": k,
                "pins": e["pins"],
                "point_count": e["point_count"],
                "no_connect": e["no_connect"],
                "has_pwr_flag": e["has_pwr_flag"],
                "labels": e["labels"],
            }
            if e["pwr_flags"]:
                entry["_pwr_flags"] = e["pwr_flags"]
            if e["nc_marker"]:
                entry["_nc_marker"] = True  # a no-connect marker, not only an NC-type pin
            if e["nc_on_port"]:
                entry["_nc_on_port"] = True  # every no-connect marker sits on a port
            if e["nc_touched"]:
                entry["_nc_touched"] = True  # something else sits on this NC-type pin
            # The key keeps KiCad's escaped name; display_name is the name KiCad shows.
            shown = unescape_string(bare)
            if k != shown:
                entry["display_name"] = shown
            if e["symbol_pins"] != len(e["pins"]):
                entry["_symbol_pins"] = e["symbol_pins"]  # a stacked pin lists each contact
            nets[k] = entry
    return nets


def _driver_sort_name(name: str) -> str:
    """The text KiCad sorts equal-rank drivers by: the name escaped as a net name."""
    return name.replace("/", "{slash}").replace("\n", "").replace("\r", "")


def _kicad5_driver_rank(priority: dict, p: int, sheet_scoped: bool, name: str,
                        sheet_paths: list[str] | None, sheet: int) -> tuple:
    """The rank KiCad 4.0.3 to 5.1 gives a name on a net, lowest first, in the three places
    of the driver loop's ``(priority, tiebreak_sheet, tiebreak_name)``
    (netlist_object_list.cpp, evalLabelsPriority and findBestNetNameForEachNet).

    A global label is before a power symbol, and both are before every label of a sheet;
    among equals the lower text wins.  The labels of a sheet go by the sheet's depth, there
    a hierarchical label before a local one, then the lower text, then the lower readable
    sheet path.  Text is compared as the file has it, without the net-name escape.  KiCad 5
    takes no name from a sheet pin; here it ranks last, so that a net with no other name
    keeps the one it has.  KiCad 5 also offers the name of a part's hidden power-input pin,
    at a power symbol's rank; no such name is offered here.

    *p* is the source's value in *priority* (the driver loop's table); *name* and
    *sheet_paths* carry '/' as ``{slash}``.
    """
    text = name.replace("{slash}", "/")
    if not sheet_scoped:
        return (0, p, text)
    path = sheet_paths[sheet] if sheet_paths and 0 <= sheet < len(sheet_paths) else "/"
    kind = 0 if p == priority["hierarchical_label"] else 1
    return (2 if p == priority["sheet_pin"] else 1, (path.count("/"), kind, text),
            path.replace("{slash}", "/"))


def _record_near_misses(near_buckets, near_wires, wire_segments, find, sheet_names, diagnostics):
    """Record each near-miss candidate that ends up not connected."""
    def sheet_label(sheet):
        return sheet_names[sheet] if sheet_names and 0 <= sheet < len(sheet_names) else sheet

    events = []
    reported = set()
    for (sheet, bx, by), pts in sorted(near_buckets.items()):
        for k in sorted(pts):
            if k in reported:
                continue
            # Compare with the neighbouring buckets too, so a pair across a bucket edge is seen;
            # each point is reported against the first point near it that it does not join.
            k0 = None
            for nx in (bx - 1, bx, bx + 1):
                for ny in (by - 1, by, by + 1):
                    for kn in near_buckets.get((sheet, nx, ny), ()):
                        if (kn < k and (k0 is None or kn < k0)
                                and (kn[1] - k[1]) ** 2 + (kn[2] - k[2]) ** 2 <= _NEAR_MISS_IU ** 2
                                and find(kn) != find(k)):
                            k0, src0 = kn, near_buckets[(sheet, nx, ny)][kn]
            if k0 is None:
                continue
            reported.add(k)
            x, y, info = pts[k]
            x0, y0, info0 = src0
            d = ((k[1] - k0[1]) ** 2 + (k[2] - k0[2]) ** 2) ** 0.5 / 1e4
            events.append((k, f"sheet {sheet_label(k[0])}: {_describe_point(info)} at ({_mm(x)}, {_mm(y)}) mm"
                              f" is {_mm(d)} mm from {_describe_point(info0)} at ({_mm(x0)}, {_mm(y0)})"))
    for (k, idx), (x, y, info) in near_wires.items():
        wk1, wk2, wx1, wy1, wx2, wy2, _ws = wire_segments[idx]
        if find(k) == find(wk1):
            continue
        d = _distance_to_segment_iu(k[1:], wk1[1:], wk2[1:]) / 1e4
        where = (f"lies inside wire ({_mm(wx1)}, {_mm(wy1)})-({_mm(wx2)}, {_mm(wy2)})"
                 " (a pin joins a wire only at its ends)" if d == 0 else
                 f"is {_mm(d)} mm from wire ({_mm(wx1)}, {_mm(wy1)})-({_mm(wx2)}, {_mm(wy2)})")
        events.append((k, f"sheet {sheet_label(k[0])}: {_describe_point(info)} at ({_mm(x)}, {_mm(y)}) mm"
                          f" {where}"))
    events.sort()
    for _k, message in events[:_NEAR_MISS_CAP]:
        record(diagnostics, "schematic.connectivity.build_net_map",
               CoordinateNearMiss(message), _NEAR_MISS_EFFECT)
    if len(events) > _NEAR_MISS_CAP:
        record(diagnostics, "schematic.connectivity.build_net_map",
               CoordinateNearMiss(f"{len(events) - _NEAR_MISS_CAP} more near misses not listed"),
               _NEAR_MISS_EFFECT)


# Internal-only label fields, read by the bus pass and LB-001. They must never
# reach the user-facing `labels` output. `_sheet` is NOT one of these: it is
# part of that output on every label, so stripping it would change the output.
_INTERNAL_LABEL_KEYS = ("_bare_name", "_hier_ns", "_is_sheet_pin", "_pin_shape", "_sheet_name")


def _labels_for_output(labels: list[dict]) -> list[dict]:
    """Return a copy of `labels` with the bus-pass internal keys removed."""
    return [{k: v for k, v in lbl.items() if k not in _INTERNAL_LABEL_KEYS}
            for lbl in labels]


def strip_net_label_internals(nets: dict) -> None:
    """Drop the bus-pass/LB-001 internal keys from every net's ``labels``, in place."""
    for info in nets.values():
        if info.get("labels"):
            info["labels"] = _labels_for_output(info["labels"])


def get_net_neighbors(net_info: dict, exclude_ref: str) -> list[dict]:
    """Get all components on a net except the given reference, with their details."""
    neighbors = []
    for p in net_info["pins"]:
        if p["component"] != exclude_ref and not p["component"].startswith("#"):
            neighbors.append({
                "component": p["component"],
                "pin_number": p["pin_number"],
                "pin_name": p["pin_name"],
                "pin_type": p["pin_type"],
            })
    return neighbors
