"""KiCad 10 schematic rule areas: the dnp / in_bom / on_board / exclude_from_sim flags an area
sets on the symbols of its sheet whose bounding box touches it.

KiCad (SCH_RULE_AREA::RefreshContainedItemsAndDirectives, SCH_ITEM::ResolveDNP and its
siblings) ORs an area's flags onto a symbol when the area's polygon collides with the symbol's
GetBoundingBox(): body graphics grown by half their stroke, visible pins with the end marker of
a library pin, and the visible fields.  An area never clears a flag the symbol sets.  In KiCad 10
a sheet symbol inside an area passes nothing to the sheet's children (SCH_SHEET_PATH::GetDNP
reads the sheet's own flag); KiCad 11 passes the area's flags down (sheet_box).

The box here is the body and pins part plus the visible fields: a field of plain ASCII text in
KiCad's stroke font gets KiCad's text box, any other visible field its anchor point only (an
outline font's extents need the font file).  The text box is KiCad's while the user's default
font for schematic text is "KiCad Font", the setting KiCad ships.  Every box here then lies
inside KiCad's.

KiCad collides a box with the triangles it cuts an area into.  It cuts none from an area whose
points lie on one line, or come as at most two runs of neighbouring points with every two
points of a run closer than 0.00316 mm (a rectangle narrower than that, a triangle with a side
shorter than that, a speck): flagged_areas leaves such an area out.  Past that, 10.0.8, 10.0.9
and 11.0.0-rc1 each ignore some areas, and parts of areas, that are thinner than 0.0051 mm, by
their direction and the order of their points, and they do not agree on which.  The polygon
test here counts them all, so a symbol that only such a thin part reaches can be marked here
where a KiCad build leaves it alone.  With that exception an area never reaches a symbol KiCad
leaves alone.
"""
import math

from kicad_core.coords import IU_PER_MM
from kicad_core.instances import (alternate_symbol, instance_variants, library_unit_count,
                                  newer_than_kicad_10, tilde_is_empty, variant_overrides)
from kicad_core.sexp import find_all, find_first, get_at, get_value, has_flag, is_keyword, raw_text

# TARGET_PIN_RADIUS (15 mil): a library pin's box covers the end marker around its connection point
PIN_END_RADIUS = 0.381
# KiCad's triangulation drops a triangle with a side shorter than this, squared, in its 100 nm
# units (ADVANCED_CFG m_TriangulateMinimumArea, POLYGON_TRIANGULATION::isTooSmall)
_MIN_SIDE_SQ = 1000
_EPS = 1e-6
# KiCad's Y-down TRANSFORM (x1, y1, x2, y2) per placement angle, as schematic.reader uses it
# (sch_io_kicad_sexpr_parser.cpp parseSchematicSymbol)
_ANGLE_TRANSFORM = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}


def _points(node) -> list[tuple[float, float]]:
    pts = find_first(node or [], "pts")
    return [(float(p[1]), float(p[2])) for p in (pts or [])[1:]
            if isinstance(p, list) and len(p) >= 3 and p[0] == "xy"]


def _has_triangles(poly: list) -> bool:
    """False for an area KiCad 10.0.8, 10.0.9 and 11.0.0-rc1 cut no triangle from, so that
    nothing collides with it: its points lie on one line, or they come as at most two runs of
    neighbouring points with every two points of a run closer than the shortest side KiCad
    keeps.  KiCad merges such a run into one point (VERTEX_SET::createList) or drops the
    triangle that is left (isTooSmall)."""
    pts = [(_kiround(x * IU_PER_MM), _kiround(y * IU_PER_MM)) for x, y in poly]
    n = len(pts)

    def near(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 < _MIN_SIDE_SQ
    (ax, ay) = pts[0]
    bx, by = max(pts, key=lambda p: (p[0] - ax) ** 2 + (p[1] - ay) ** 2)
    if all((bx - ax) * (py - ay) == (by - ay) * (px - ax) for px, py in pts):
        return False
    # A run ends where two neighbours are far apart; without such a pair it may start anywhere
    ends = [i for i in range(n) if not near(pts[i], pts[(i + 1) % n])]
    if len(ends) > 2:
        return True
    for start in [i + 1 for i in ends] or range(n):
        seq = pts[start:] + pts[:start]
        k = 1
        while k < n and all(near(seq[k], p) for p in seq[:k]):
            k += 1
        if all(near(a, b) for i, a in enumerate(seq[k:], k) for b in seq[k:i]):
            return False
    return True


def flagged_areas(root: list, instance_path: str | None = None,
                  variant: str | None = None) -> list[tuple[list[tuple[float, float]], dict]]:
    """(polygon, flags) of every rule area on the sheet that sets a flag and that KiCad can
    collide a symbol with (see _has_triangles).  In a file newer than KiCad 10 writes, design
    variant *variant* sets an area's dnp / in_bom / exclude_from_sim on the sheet instance
    *instance_path* (SCH_RULE_AREA::getVariantAttribute; on_board has no per-variant value)."""
    areas = []
    file_version = get_value(root, "version")
    by_variant = (variant is not None and instance_path is not None
                  and newer_than_kicad_10(file_version))
    for node in find_all(root, "rule_area"):
        own = {"dnp": get_value(node, "dnp") == "yes", "in_bom": get_value(node, "in_bom") != "no",
               "on_board": get_value(node, "on_board") != "no",
               "exclude_from_sim": get_value(node, "exclude_from_sim") == "yes"}
        if by_variant:
            overrides = variant_overrides(instance_variants(node, instance_path), variant, file_version)
            own.update((k, overrides[k]) for k in ("dnp", "in_bom", "exclude_from_sim") if k in overrides)
        # Only the flags an area sets: dnp and exclude_from_sim when true, the other two when false
        flags = {k: v for k, v in own.items() if v != (k in ("in_bom", "on_board"))}
        # parseSchRuleArea keeps the last polyline it reads
        polylines = find_all(node, "polyline")
        poly = _points(polylines[-1]) if polylines else []
        if flags and len(poly) >= 3 and _has_triangles(poly):
            areas.append((poly, flags))
    return areas


def _arc_box(s, m, e):
    """Box of the circular arc start -> mid -> end."""
    (ax, ay), (bx, by), (cx, cy) = s, m, e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        xs, ys = (ax, bx, cx), (ay, by, cy)
        return min(xs), min(ys), max(xs), max(ys)
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)

    def ang(px, py):
        return math.atan2(py - uy, px - ux) % (2 * math.pi)
    a0, am, a1 = ang(ax, ay), ang(bx, by), ang(cx, cy)
    ccw = (am - a0) % (2 * math.pi) <= (a1 - a0) % (2 * math.pi)
    lo, sweep = (a0, (a1 - a0) % (2 * math.pi)) if ccw else (a1, (a0 - a1) % (2 * math.pi))
    xs, ys = [ax, cx], [ay, cy]
    for k in range(4):
        t = k * math.pi / 2
        if (t - lo) % (2 * math.pi) <= sweep:
            xs.append(ux + r * math.cos(t))
            ys.append(uy + r * math.sin(t))
    return min(xs), min(ys), max(xs), max(ys)


def _bezier_box(pts):
    """Box of points along the cubic curve (KiCad boxes the curve's points, not its controls)."""
    xs, ys = [], []
    for k in range(33):
        t = k / 32
        c = ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3)
        xs.append(sum(w * p[0] for w, p in zip(c, pts)))
        ys.append(sum(w * p[1] for w, p in zip(c, pts)))
    return min(xs), min(ys), max(xs), max(ys)


def _xy(node, key):
    n = find_first(node, key)
    return (float(n[1]), float(n[2])) if n and len(n) >= 3 else None


def _item_box(item):
    """Library-frame box of one body graphic grown by half its stroke (EDA_SHAPE::getBoundingBox);
    None for text and other items."""
    kind = item[0]
    stroke = find_first(item, "stroke")
    width = get_value(stroke, "width") if stroke else None
    half = max(0.0, float(width)) / 2 if width else 0.0
    box = None
    if kind == "rectangle":
        s, e = _xy(item, "start"), _xy(item, "end")
        if s and e:
            box = min(s[0], e[0]), min(s[1], e[1]), max(s[0], e[0]), max(s[1], e[1])
    elif kind in ("polyline", "bezier"):
        pts = _points(item)
        if kind == "bezier" and len(pts) == 4:
            box = _bezier_box(pts)
        elif pts:
            box = (min(p[0] for p in pts), min(p[1] for p in pts),
                   max(p[0] for p in pts), max(p[1] for p in pts))
    elif kind == "circle":
        c, r = _xy(item, "center"), get_value(item, "radius")
        if c and r is not None:
            r = float(r)
            box = c[0] - r, c[1] - r, c[0] + r, c[1] + r
    elif kind == "arc":
        s, m, e = _xy(item, "start"), _xy(item, "mid"), _xy(item, "end")
        if s and m and e:
            box = _arc_box(s, m, e)
    if box is None:
        return None
    return box[0] - half, box[1] - half, box[2] + half, box[3] + half


def _pin_box(pin):
    """Library-frame box of a visible pin (PIN_LAYOUT_CACHE::GetPinBoundingBox without its
    texts): the pin line, the end marker around the connection point of a pin that can connect
    (SCH_PIN::IsDangling is false for no_connect and free pins), grown by 1 IU."""
    if has_flag(pin, "hide"):
        return None
    at = get_at(pin)
    if not at:
        return None
    length = float(get_value(pin, "length") or 0)
    a = math.radians(at[2])
    ex, ey = at[0] + length * math.cos(a), at[1] + length * math.sin(a)
    r = 0.0 if len(pin) > 1 and pin[1] in ("no_connect", "free") else PIN_END_RADIUS
    grow = 1 / IU_PER_MM
    return (min(at[0] - r, ex) - grow, min(at[1] - r, ey) - grow,
            max(at[0] + r, ex) + grow, max(at[1] + r, ey) + grow)


def _merge(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def body_box(lib_sym: list, unit: int, body_style: int):
    """Library-frame (Y up) box of the unit's body graphics and visible pins for the placed body
    style (LIB_SYMBOL::GetBodyBoundingBox with pins, private items left out); None when the unit
    draws nothing."""
    box = None
    parts = [(0, 0, lib_sym)]
    for child in lib_sym:
        if isinstance(child, list) and len(child) >= 2 and child[0] == "symbol" and isinstance(child[1], str):
            bits = child[1].rsplit("_", 2)
            if len(bits) == 3 and bits[1].isdigit() and bits[2].isdigit():
                parts.append((int(bits[1]), int(bits[2]), child))
    for u, b, node in parts:
        if (u and unit and u != unit) or (b and body_style and b != body_style):
            continue
        for item in node:
            if not isinstance(item, list) or not item or "private" in item[1:2]:
                continue
            if item[0] == "pin":
                box = _merge(box, _pin_box(item))
            elif item[0] in ("rectangle", "polyline", "bezier", "circle", "arc"):
                box = _merge(box, _item_box(item))
    return box


def sheet_box(sheet: list):
    """Sheet-frame box of a sheet symbol's rectangle, its border width and fields left out (so
    inside SCH_SHEET::GetBoundingBox: KiCad also counts a sheet that only its border's pen or
    its name or file text brings into an area); None without a position or size."""
    at, size = get_at(sheet), find_first(sheet, "size")
    if not at or not size or len(size) < 3:
        return None
    xs, ys = (at[0], at[0] + float(size[1])), (at[1], at[1] + float(size[2]))
    return min(xs), min(ys), max(xs), max(ys)


# Advance of each printable ASCII glyph (space first) of KiCad's stroke font in 1/21 of the text
# width (newstroke_font.cpp: the second minus the first character of a glyph's string)
_STROKE_ADVANCE = (
    16, 10, 16, 21, 20, 24, 26, 10, 14, 14, 16, 26, 10, 26, 10, 22, 20, 20, 20, 20, 20, 20, 20, 20,
    20, 20, 10, 10, 26, 26, 26, 18, 27, 18, 21, 21, 21, 19, 18, 21, 22, 10, 16, 21, 17, 24, 22, 22,
    21, 22, 21, 20, 16, 22, 18, 24, 20, 18, 20, 14, 14, 14, 12, 16, 8, 19, 19, 18, 19, 18, 12, 19,
    19, 10, 10, 17, 11, 28, 19, 19, 19, 19, 13, 17, 12, 19, 16, 22, 17, 16, 17, 14, 20, 14, 15)
# EDA_TEXT::SetTextSize keeps a text size inside TEXT_MIN_SIZE_MM .. TEXT_MAX_SIZE_MM
_TEXT_SIZE_MM = (0.001, 250.0)


def _kiround(v: float) -> int:
    """KiROUND: half away from zero."""
    return int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))


def _stroke_text_size(text: str, width: int, height: int, pen: int):
    """(width, height) in IU of one line of plain stroke-font text
    (STROKE_FONT::GetTextAsGlyphs, FONT::StringBoundaryLimits); None for an empty text, one that
    starts or ends with a space (KiCad's box is narrower), one with a brace (KiCad's escapes,
    text variables and markup) or a character outside printable ASCII."""
    if not text or text != text.strip() or "{" in text or "}" in text:
        return None
    cursor = 0
    for ch in text:
        i = ord(ch) - 32
        if not 0 <= i < len(_STROKE_ADVANCE):
            return None
        cursor += _kiround(width * _STROKE_ADVANCE[i] / 21)
    grow = 2 * _kiround(pen * 1.5)
    return cursor - _kiround(width * 0.2) + grow, height + grow


def field_box(prop: list, text: str | None, transform: tuple):
    """Sheet-frame box of one field of a placed symbol (SCH_FIELD::GetBoundingBox over
    EDA_TEXT::GetTextBox), None for a hidden one.  *text* is the text KiCad shows, None when it
    is not known; *transform* is the symbol's (x1, y1, x2, y2).  A field KiCad would not lay
    out as one line of plain ASCII in its stroke font at the size the file gives it yields its
    anchor point alone, which lies in KiCad's box whatever the font."""
    effects = find_first(prop, "effects") or []
    if has_flag(prop, "hide") or has_flag(effects, "hide"):
        return None
    at = get_at(prop)
    if not at:
        return None
    anchor = (at[0], at[1], at[0], at[1])
    font = find_first(effects, "font") or []
    size = find_first(font, "size")
    # The last token of each direction counts; the file's default is centred both ways
    h_just = v_just = "center"
    for token in (find_first(effects, "justify") or [])[1:]:
        if token in ("left", "right"):
            h_just = token
        elif token in ("top", "bottom"):
            v_just = token
        else:
            h_just = None
    try:
        sizes = [float(v) for v in size[1:3]] if size and len(size) >= 3 else []
        thickness = float(get_value(font, "thickness") or 0)
    except (TypeError, ValueError):
        return anchor
    if (text is None or len(sizes) != 2 or not all(_TEXT_SIZE_MM[0] <= v <= _TEXT_SIZE_MM[1] for v in sizes)
            or find_first(font, "face") or h_just is None or has_flag(prop, "show_name")
            or has_flag(font, "bold") or has_flag(font, "italic")):
        return anchor
    height, width = (_kiround(v * IU_PER_MM) for v in sizes)
    # EDA_TEXT::GetEffectiveTextPenWidth
    pen = _kiround(thickness * IU_PER_MM)
    if pen <= 1:
        pen = _kiround(width / 8)
    pen = min(pen, _kiround(min(width, height) * 0.25))
    extent = _stroke_text_size(text, width, height, pen)
    if extent is None:
        return anchor
    w, h = extent
    fudge = _kiround(h * 0.17)
    h += fudge
    x0 = 0 if h_just == "left" else -w if h_just == "right" else -(w // 2)
    y0 = -fudge if v_just == "top" else -h + fudge if v_just == "bottom" else -(h // 2)
    a = math.radians(at[2])
    x1, y1, x2, y2 = transform
    xs, ys = [], []
    for px, py in ((x0, y0), (x0 + w, y0 + h)):
        # RotatePoint about the anchor, then the symbol's transform
        rx, ry = px * math.cos(a) + py * math.sin(a), py * math.cos(a) - px * math.sin(a)
        xs.append(at[0] + (x1 * rx + y1 * ry) / IU_PER_MM)
        ys.append(at[1] + (x2 * rx + y2 * ry) / IU_PER_MM)
    return min(xs), min(ys), max(xs), max(ys)


def symbol_transform(angle, mirror_x, mirror_y) -> tuple:
    """KiCad's TRANSFORM (x1, y1, x2, y2) of a placed symbol."""
    x1, y1, x2, y2 = _ANGLE_TRANSFORM.get(int(angle) % 360, (1, 0, 0, 1))
    if mirror_x:
        x1, y1, x2, y2 = x1, y1, -x2, -y2
    if mirror_y:
        x1, y1, x2, y2 = -x1, -y1, x2, y2
    return x1, y1, x2, y2


def merge_boxes(a, b):
    """The box around two boxes; either may be None."""
    return _merge(a, b)


def placed_box(box, x, y, angle, mirror_x, mirror_y):
    """Sheet-frame box of a library box under the symbol's placement (the pin transform of
    schematic.reader.compute_pin_positions applied to the four corners)."""
    x1, y1, x2, y2 = symbol_transform(angle, mirror_x, mirror_y)
    xs, ys = [], []
    for px, py in ((box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3])):
        xs.append(x + (x1 * px - y1 * py))
        ys.append(y - (-x2 * px + y2 * py))
    return min(xs), min(ys), max(xs), max(ys)


def _on_segment(ax, ay, bx, by, px, py):
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    return (abs(cross) <= _EPS * max(1.0, math.hypot(bx - ax, by - ay))
            and min(ax, bx) - _EPS <= px <= max(ax, bx) + _EPS
            and min(ay, by) - _EPS <= py <= max(ay, by) + _EPS)


def _inside(poly, px, py):
    """Point in polygon (even-odd), the boundary counting as inside."""
    n, hit = len(poly), False
    for i in range(n):
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
        if _on_segment(ax, ay, bx, by, px, py):
            return True
        if (ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _seg_hits_box(ax, ay, bx, by, box):
    """Segment touches the closed box (Liang-Barsky clip)."""
    x0, y0, x1, y1 = box
    t0, t1, dx, dy = 0.0, 1.0, bx - ax, by - ay
    for p, q in ((-dx, ax - x0 + _EPS), (dx, x1 - ax + _EPS), (-dy, ay - y0 + _EPS), (dy, y1 - ay + _EPS)):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def touches(poly, box) -> bool:
    """The closed polygon and the closed box share a point (KiCad counts touching)."""
    n = len(poly)
    if any(_seg_hits_box(*poly[i], *poly[(i + 1) % n], box) for i in range(n)):
        return True
    # No edge meets the box, so the box lies wholly inside or wholly outside
    return _inside(poly, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def symbol_flags(areas, *boxes) -> dict:
    """The flags set by the areas that touch every one of the placed *boxes*:
    {"dnp": True, "in_bom": False, ...}."""
    out = {}
    if not boxes or None in boxes:
        return out
    for poly, flags in areas:
        if all(touches(poly, box) for box in boxes):
            out.update(flags)
    return out


def _fields_box(sym: list, shown: dict | None, tilde_empty: bool, transform: tuple):
    """Box of a placed symbol's visible fields as KiCad has them when it tests the rule areas.
    *shown* maps a case-folded field name to the text KiCad shows there, None when that is not
    known; every other field shows its own text (*shown* None: no text is known).  Left out
    entirely, anchor included: a name the symbol carries twice (which of the two KiCad keeps
    depends on its version) and the simulation fields KiCad rewrites when it loads the file
    (names starting ``Sim.``, ``Sim_`` or ``Spice_``, in any case)."""
    props = []
    for child in sym:
        if isinstance(child, list) and len(child) >= 3 and child[0] == "property":
            off = 1 if is_keyword(child[1], "private") else 0
            if len(child) >= 3 + off:
                props.append((str(child[1 + off]).casefold(), child[2 + off], child))
    names = [name for name, _token, _node in props]
    box = None
    for name, token, node in props:
        if names.count(name) > 1 or name.startswith(("sim.", "sim_", "spice_")):
            continue
        if shown is None:
            text = None
        elif name in shown:
            text = shown[name]
        elif "{" in raw_text(token):
            # KiCad shows a brace escape as its character: the text is laid out only as written
            text = None
        else:
            text = "" if tilde_empty and str(token) == "~" else str(token)
        box = merge_boxes(box, field_box(node, text, transform))
    return box


def placed_symbol_flags(areas: list, sym: list, lib_nodes: dict, file_version, *, unit: int,
                        reference: str | None, unit_suffix: str = "", instance_refs=(),
                        replaced=(), overrides: dict | None = None) -> dict:
    """The flags *areas* (flagged_areas) set on unit *unit* of the placed symbol *sym*, whose
    sheet has the library symbols *lib_nodes* (name -> node).

    KiCad's box of a symbol covers its body, its pins and its visible fields, with the texts
    they have when it tests the areas: while the file loads, with no variant
    (EESCHEMA_HELPERS::LoadSchematic).  *reference* is the symbol's reference on the top sheet,
    None on a sub-sheet and in a file KiCad opens only as one (instances.opens_only_below_a_root).
    On the top sheet KiCad 11 shows it with *unit_suffix*, the unit as the project writes it,
    when the library symbol has more than one unit.  On a sub-sheet KiCad shows the reference
    of the symbol's first (KiCad 10) or last (KiCad 11) instance, without the unit, known when
    the references of all its instances (*instance_refs*) are one.  KiCad 10 has renumbered the
    power symbols by then.  *replaced* holds the case-folded names of the fields an instance
    replaces.

    Under a variant (*overrides*, as variant_overrides gives them) KiCad 10 still goes by that
    box alone, and so does KiCad 11 on a sub-sheet.  On the top sheet KiCad 11 marks the symbol
    only where an area touches that box and the box the variant gives: with the variant's field
    texts, in a file newer than KiCad 10 writes, or with the body of the alternate symbol the
    variant names when KiCad takes it (instances.alternate_symbol; its field texts are not
    known here), in any file, as KiCad 10 loads none that names one."""
    lib_id, lib_name = get_value(sym, "lib_id"), get_value(sym, "lib_name")
    lib = (lib_nodes.get(lib_name) if lib_name else None) or lib_nodes.get(lib_id)
    body = find_first(sym, "body_style") or find_first(sym, "convert")
    try:
        body_style = int(body[1]) if body and len(body) > 1 else 1
    except (ValueError, TypeError):
        body_style = 1
    mirror = find_first(sym, "mirror") or ()
    place = (*(get_at(sym) or (0, 0, 0)), "x" in mirror, "y" in mirror)
    box = body_box(lib, unit, body_style) if lib else None
    boxes = [box and placed_box(box, *place)]
    if boxes[0]:
        newer = newer_than_kicad_10(file_version)
        tilde_empty = tilde_is_empty(file_version)
        transform = symbol_transform(*place[2:])
        shown = dict.fromkeys(replaced)
        if any(isinstance(child, list) and child and child[0] == "power" for child in lib):
            shown["reference"] = None
        elif reference is not None:
            shown["reference"] = reference + (unit_suffix if newer and library_unit_count(lib) > 1 else "")
        else:
            refs = set(instance_refs)
            shown["reference"] = refs.pop() if len(refs) == 1 else None
        if overrides and reference is not None:
            alt_id = overrides.get("symbol_override")
            alt = alt_id and alternate_symbol(lib_nodes, lib_id or "", alt_id, lib_name=lib_name or "")
            if alt:
                var_box = body_box(alt, unit, body_style)
                boxes.append(var_box and merge_boxes(
                    placed_box(var_box, *place), _fields_box(sym, None, tilde_empty, transform)))
            elif newer and overrides.get("fields"):
                var_shown = {**shown, **{name.casefold(): text
                                         for name, text in overrides["fields"].items()}}
                boxes.append(merge_boxes(boxes[0], _fields_box(sym, var_shown, tilde_empty, transform)))
        boxes[0] = merge_boxes(boxes[0], _fields_box(sym, shown, tilde_empty, transform))
    return symbol_flags(areas, *boxes)
