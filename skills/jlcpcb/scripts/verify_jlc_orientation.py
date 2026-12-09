#!/usr/bin/env python3
"""Verify JLCPCB Pick-and-Place (CPL) orientations against EasyEDA pad geometry.

Reads a KiCad ``.kicad_pcb`` file, a JLCPCB BOM CSV, and a JLCPCB CPL CSV, then
solves each polarized/keyed placement's expected CPL rotation directly from the
locked JLCEDA/EasyEDA Official Library (Pro + Standard) copper pad clouds and
symbol pin roles (e.g., diode/LED A/K polarity and TO-252 GND tabs).

Why per-LCSC pad-cloud verification?
  Static package-name offset tables fail when two LCSC SKUs share the same KiCad
  footprint but have opposite EasyEDA 0-degree orientations (for example,
  electrolytic capacitors or 0603 LEDs with ``-fd`` vs ``-rd`` library variants,
  or SOT-23 parts whose library origin rotates by 90 degrees).

Zero external dependencies — Python 3.10+ standard library only.
Library data attribution: JLCEDA/EasyEDA Official Library
(https://lceda.cn/, https://easyeda.com/).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import sys
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

ATTRIBUTION = {
    "library": "JLCEDA/EasyEDA Official Library",
    "urls": ["https://lceda.cn/", "https://easyeda.com/"],
}
DEFAULT_RMS_LIMIT_MM = 0.15
CANDIDATE_ANGLES = tuple(range(0, 360, 45))
PRO_URL = "https://pro.easyeda.com/api/eda/product/search?codes={lcsc}"
STD_URLS = (
    "https://easyeda.com/api/products/{lcsc}/components?version=6.4.19.5",
    "https://lceda.cn/api/products/{lcsc}/components?version=6.4.19.5",
)
HEADERS = {
    "User-Agent": "kicad-happy-jlc-orientation/1.0",
    "Accept": "application/json",
}

BOM_REF_COLS = ("designator", "reference", "references", "refdes", "ref")
BOM_LCSC_COLS = ("lcsc part #", "lcsc part number", "lcsc", "jlcpcb part #", "jlcpcb")
BOM_MPN_COLS = ("mpn", "manufacturer part number", "manufacturer pn", "mfg pn")
BOM_FP_COLS = ("footprint", "package", "pattern")
BOM_VAL_COLS = ("comment", "value", "val")

CPL_REF_COLS = ("designator", "reference", "refdes", "ref")
CPL_ROT_COLS = ("rotation", "rot", "angle")
CPL_LAYER_COLS = ("layer", "side")
CPL_PKG_COLS = ("package", "footprint")


class CacheError(RuntimeError):
    """Missing, corrupt, or hash-mismatched offline EasyEDA cache entry."""


@dataclass(frozen=True)
class PadPoint:
    number: str
    x: float
    y: float


@dataclass(frozen=True)
class PcbPad:
    number: str
    pad_type: str
    x: float
    y: float
    layers: tuple[str, ...]
    net: str
    sx: float = 0.0
    sy: float = 0.0


@dataclass(frozen=True)
class PcbFootprint:
    ref: str
    lib_id: str
    layer: str
    x: float
    y: float
    rot: float
    pads: tuple[PcbPad, ...]


@dataclass(frozen=True)
class ParsedPcb:
    width: float
    height: float
    min_x: float
    min_y: float
    footprints: dict[str, PcbFootprint]
    edge_segments: tuple[tuple[float, float, float, float], ...]


@dataclass(frozen=True)
class BomPart:
    ref: str
    lcsc: str
    mpn: str
    package: str
    value: str
    cpl_rotation: float
    side: str


# ---------------------------------------------------------------------------
# Minimal zero-dep KiCad S-expression parser (.kicad_pcb)
# ---------------------------------------------------------------------------

def _tokenize_sexp(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch in "()":
            tokens.append(ch)
            i += 1
        elif ch == '"':
            buf = ['"']
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                elif c == '"':
                    buf.append('"')
                    i += 1
                    break
                else:
                    buf.append(c)
                    i += 1
            tokens.append("".join(buf))
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in "()":
                i += 1
            tokens.append(text[start:i])
    return tokens


def _parse_sexp(text: str) -> list[Any]:
    tokens = _tokenize_sexp(text)
    stack: list[list[Any]] = [[]]
    for tok in tokens:
        if tok == "(":
            node: list[Any] = []
            stack[-1].append(node)
            stack.append(node)
        elif tok == ")":
            if len(stack) > 1:
                stack.pop()
        elif tok.startswith('"') and tok.endswith('"') and len(tok) >= 2:
            stack[-1].append(tok[1:-1])
        else:
            stack[-1].append(tok)
    return stack[0][0] if stack[0] else []


def _child(node: list[Any], tag: str) -> list[Any] | None:
    for item in node[1:]:
        if isinstance(item, list) and item and item[0] == tag:
            return item
    return None


def _children(node: list[Any], tag: str) -> list[list[Any]]:
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == tag]


def _extract_ref(fp_node: list[Any]) -> str:
    for prop in _children(fp_node, "property"):
        if len(prop) >= 3 and str(prop[1]) == "Reference":
            return str(prop[2]).strip()
    for fp_text in _children(fp_node, "fp_text"):
        if len(fp_text) >= 3 and str(fp_text[1]) == "reference":
            return str(fp_text[2]).strip()
    return ""


def _resolve_pad_net(net_node: list[Any] | None, nets_by_id: dict[str, str]) -> str:
    if not net_node or len(net_node) < 2:
        return ""
    if len(net_node) >= 3:
        return str(net_node[2])
    token = str(net_node[1])
    return nets_by_id.get(token, token)


def load_kicad_pcb(path: Path) -> ParsedPcb:
    """Parse copper pads, footprint placement, and Edge.Cuts from a .kicad_pcb."""
    root = _parse_sexp(path.read_text(encoding="utf-8"))
    nets_by_id: dict[str, str] = {"0": ""}
    for net in _children(root, "net"):
        if len(net) >= 3:
            nets_by_id[str(net[1])] = str(net[2])

    edge_segments: list[tuple[float, float, float, float]] = []
    xs: list[float] = []
    ys: list[float] = []
    for tag in ("gr_line", "gr_rect"):
        for gr in _children(root, tag):
            layer = _child(gr, "layer")
            if not layer or len(layer) < 2 or str(layer[1]) != "Edge.Cuts":
                continue
            start = _child(gr, "start")
            end = _child(gr, "end")
            if not start or not end or len(start) < 3 or len(end) < 3:
                continue
            x1, y1 = float(start[1]), float(start[2])
            x2, y2 = float(end[1]), float(end[2])
            xs.extend((x1, x2))
            ys.extend((y1, y2))
            if tag == "gr_line":
                edge_segments.append((x1, y1, x2, y2))
            else:
                edge_segments.extend([
                    (x1, y1, x2, y1), (x2, y1, x2, y2),
                    (x2, y2, x1, y2), (x1, y2, x1, y1),
                ])

    footprints: dict[str, PcbFootprint] = {}
    for fp_node in _children(root, "footprint") + _children(root, "module"):
        ref = _extract_ref(fp_node)
        if not ref:
            continue
        lib_id = str(fp_node[1]) if len(fp_node) >= 2 else ""
        layer_n = _child(fp_node, "layer")
        layer = str(layer_n[1]) if layer_n and len(layer_n) >= 2 else "F.Cu"
        at_n = _child(fp_node, "at")
        fx = float(at_n[1]) if at_n and len(at_n) >= 3 else 0.0
        fy = float(at_n[2]) if at_n and len(at_n) >= 3 else 0.0
        frot = float(at_n[3]) if at_n and len(at_n) >= 4 else 0.0
        rad = math.radians(-frot)
        c, s = math.cos(rad), math.sin(rad)

        pads: list[PcbPad] = []
        for pd in _children(fp_node, "pad"):
            if len(pd) < 4:
                continue
            pnum = str(pd[1]).strip().upper()
            ptype = str(pd[2])
            pat = _child(pd, "at")
            lx = float(pat[1]) if pat and len(pat) >= 3 else 0.0
            ly = float(pat[2]) if pat and len(pat) >= 3 else 0.0
            gx = fx + lx * c - ly * s
            gy = fy + lx * s + ly * c
            size_n = _child(pd, "size")
            sx = float(size_n[1]) if size_n and len(size_n) >= 3 else 0.0
            sy = float(size_n[2]) if size_n and len(size_n) >= 3 else 0.0
            layers_n = _child(pd, "layers")
            layers = tuple(str(v) for v in layers_n[1:]) if layers_n else ()
            net = _resolve_pad_net(_child(pd, "net"), nets_by_id)
            pads.append(PcbPad(pnum, ptype, gx, gy, layers, net, sx, sy))
            xs.append(gx)
            ys.append(gy)
        footprints[ref] = PcbFootprint(ref, lib_id, layer, fx, fy, frot, tuple(pads))

    min_x = min(xs) if xs else 0.0
    max_x = max(xs) if xs else 100.0
    min_y = min(ys) if ys else 0.0
    max_y = max(ys) if ys else 100.0
    return ParsedPcb(
        width=max(1.0, max_x - min_x),
        height=max(1.0, max_y - min_y),
        min_x=min_x,
        min_y=min_y,
        footprints=footprints,
        edge_segments=tuple(edge_segments),
    )


# ---------------------------------------------------------------------------
# BOM / CPL loading & passive classification
# ---------------------------------------------------------------------------

def _pick_col(fieldnames: Iterable[str] | None, candidates: tuple[str, ...]) -> str | None:
    if not fieldnames:
        return None
    by_lower = {name.strip().lower(): name for name in fieldnames if name}
    for cand in candidates:
        if cand in by_lower:
            return by_lower[cand]
    return None


def _normalize_side(raw: str) -> str:
    val = raw.strip().lower()
    if val in ("top", "t", "f", "f.cu", "front", "toplayer"):
        return "top"
    if val in ("bottom", "bot", "b", "b.cu", "back", "bottomlayer"):
        return "bottom"
    return val


def is_nonpolarized_passive(ref: str, package: str) -> bool:
    """Default exemption for ordinary two-terminal unpolarized R/C passives."""
    pkg = package.strip()
    if ref.startswith("R") and not ref.startswith("RV"):
        return True
    if ref.startswith("C") and not any(
        tok in pkg for tok in ("CP_", "C_Elec", "C_Polarized", "Tantalum", "Elec")
    ):
        return True
    return False


def load_bom_and_cpl(
    bom_path: Path,
    cpl_path: Path,
    board: ParsedPcb,
    include_passives: bool = False,
) -> tuple[list[BomPart], int]:
    """Read BOM and CPL CSVs, returning gated placements and skipped passive count."""
    bom_by_ref: dict[str, tuple[str, str, str, str]] = {}
    with bom_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        c_ref = _pick_col(reader.fieldnames, BOM_REF_COLS)
        c_lcsc = _pick_col(reader.fieldnames, BOM_LCSC_COLS)
        c_mpn = _pick_col(reader.fieldnames, BOM_MPN_COLS)
        c_fp = _pick_col(reader.fieldnames, BOM_FP_COLS)
        c_val = _pick_col(reader.fieldnames, BOM_VAL_COLS)
        if not c_ref or not c_lcsc:
            raise ValueError(f"BOM {bom_path} missing Designator or LCSC Part # column")
        for row in reader:
            lcsc = (row.get(c_lcsc) or "").strip()
            mpn = (row.get(c_mpn) or "").strip() if c_mpn else ""
            fp = (row.get(c_fp) or "").strip() if c_fp else ""
            val = (row.get(c_val) or "").strip() if c_val else ""
            for ref in (row.get(c_ref) or "").split(","):
                ref = ref.strip()
                if ref:
                    bom_by_ref[ref] = (lcsc, mpn, fp, val)

    gated: list[BomPart] = []
    skipped_passives = 0
    with cpl_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        c_ref = _pick_col(reader.fieldnames, CPL_REF_COLS)
        c_rot = _pick_col(reader.fieldnames, CPL_ROT_COLS)
        c_layer = _pick_col(reader.fieldnames, CPL_LAYER_COLS)
        c_pkg = _pick_col(reader.fieldnames, CPL_PKG_COLS)
        if not c_ref or not c_rot or not c_layer:
            raise ValueError(f"CPL {cpl_path} missing Designator, Rotation, or Layer column")
        for row in reader:
            ref = (row.get(c_ref) or "").strip()
            if ref not in bom_by_ref or ref not in board.footprints:
                continue
            lcsc, mpn, bom_fp, val = bom_by_ref[ref]
            pkg = (row.get(c_pkg) or "").strip() if c_pkg else ""
            package = pkg or bom_fp or board.footprints[ref].lib_id.split(":")[-1]
            side = _normalize_side(row.get(c_layer) or "")
            if side not in ("top", "bottom") or not lcsc:
                continue
            if not include_passives and is_nonpolarized_passive(ref, package):
                skipped_passives += 1
                continue
            rot = float((row.get(c_rot) or "0").strip().rstrip("°"))
            gated.append(BomPart(ref, lcsc, mpn, package, val, rot % 360.0, side))
    return gated, skipped_passives


# ---------------------------------------------------------------------------
# EasyEDA Pro + Standard cache & parsers
# ---------------------------------------------------------------------------

def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def cache_path(cache_dir: Path, lcsc: str, source: str) -> Path:
    return cache_dir / f"{lcsc}_{source}.json"


def _store_cache(path: Path, source: str, url: str, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "schema_version": 1,
        "source": source,
        "url": url,
        "attribution": ATTRIBUTION,
        "payload_sha256": hashlib.sha256(_canonical_json(payload)).hexdigest(),
        "payload": payload,
    }
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_cache(cache_dir: Path, lcsc: str, source: str) -> tuple[Any, str]:
    path = cache_path(cache_dir, lcsc, source)
    if not path.is_file():
        raise CacheError(f"Missing {source} cache for {lcsc}: {path} (run with --refresh)")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CacheError(f"Corrupt {source} cache for {lcsc}: {exc}") from exc
    if "payload" not in record or "payload_sha256" not in record:
        raise CacheError(f"Invalid cache envelope in {path}")
    actual = hashlib.sha256(_canonical_json(record["payload"])).hexdigest()
    if actual != record["payload_sha256"]:
        raise CacheError(f"SHA-256 payload mismatch in {path}")
    return record["payload"], hashlib.sha256(path.read_bytes()).hexdigest()


def _fetch_json(urls: Iterable[str], timeout_s: float = 20.0) -> tuple[Any, str]:
    last_exc: Exception | None = None
    for url in urls:
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8")), url
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
    raise CacheError(f"Unable to fetch EasyEDA payload: {last_exc}")


def refresh_cache(cache_dir: Path, lcscs: Iterable[str]) -> dict[str, dict[str, str]]:
    hashes: dict[str, dict[str, str]] = {}
    for lcsc in sorted(set(lcscs)):
        per_source: dict[str, str] = {}
        for source, urls in (
            ("pro", (PRO_URL.format(lcsc=lcsc),)),
            ("std", tuple(u.format(lcsc=lcsc) for u in STD_URLS)),
        ):
            payload, final_url = _fetch_json(urls)
            target = cache_path(cache_dir, lcsc, source)
            _store_cache(target, source, final_url, payload)
            per_source[source] = hashlib.sha256(target.read_bytes()).hexdigest()
        hashes[lcsc] = per_source
    return hashes


def parse_standard_pads(payload: dict[str, Any]) -> tuple[str, list[PadPoint]]:
    """Parse EasyEDA Standard copper pads into Y-up millimeter coordinates."""
    result = payload.get("result") or {}
    package = result.get("packageDetail") or {}
    data = package.get("dataStr") or {}
    head = data.get("head") or {}
    x0, y0 = float(head.get("x", 0)), float(head.get("y", 0))
    points: list[PadPoint] = []
    for shape in data.get("shape") or []:
        if not isinstance(shape, str) or not shape.startswith("PAD~"):
            continue
        fields = shape.split("~")
        if len(fields) < 9:
            continue
        try:
            layer = int(fields[6])
            if layer not in (1, 2, 11):
                continue
            points.append(PadPoint(
                fields[8].strip().upper(),
                (float(fields[2]) - x0) * 0.254,
                -(float(fields[3]) - y0) * 0.254,
            ))
        except (ValueError, IndexError):
            continue
    return str(package.get("title", "?")), points


def parse_pro_pads(payload: dict[str, Any], lcsc: str) -> tuple[str, list[PadPoint]]:
    """Parse EasyEDA Pro copper pads for the exact LCSC product number."""
    products = (payload.get("result") or {}).get("productList") or []
    product = next((p for p in products if str(p.get("number", "")) == lcsc), None)
    if not product:
        return "NOT_FOUND", []
    fp = (product.get("device_info") or {}).get("footprint_info") or {}
    raw = fp.get("dataStr") or ""
    points: list[PadPoint] = []
    for line in raw.splitlines():
        if not line.lstrip().startswith('["PAD"'):
            continue
        try:
            row = json.loads(line)
            if int(row[4]) not in (1, 2, 12):
                continue
            points.append(PadPoint(
                str(row[5]).strip().upper(),
                float(row[6]) * 0.0254,
                float(row[7]) * 0.0254,
            ))
        except (ValueError, IndexError, TypeError, json.JSONDecodeError):
            continue
    return str(fp.get("title", "?")), points


def parse_standard_pin_names(payload: dict[str, Any]) -> dict[str, str]:
    shapes = (((payload.get("result") or {}).get("dataStr") or {}).get("shape") or [])
    pins: dict[str, str] = {}
    for shape in shapes:
        if not isinstance(shape, str) or not shape.startswith("P~"):
            continue
        parts = shape.split("^^")
        head = parts[0].split("~")
        if len(head) <= 3:
            continue
        number = head[3].strip().upper()
        if not number:
            continue
        name = ""
        for segment in parts[1:]:
            fields = segment.split("~")
            if len(fields) > 4 and fields[4].strip() and fields[4].strip().upper() != number:
                name = fields[4].strip()
                break
        pins[number] = name
    return pins


def parse_pro_pin_names(payload: dict[str, Any], lcsc: str) -> dict[str, str]:
    products = (payload.get("result") or {}).get("productList") or []
    product = next((p for p in products if str(p.get("number", "")) == lcsc), None)
    if not product:
        return {}
    sym = ((product.get("device_info") or {}).get("symbol_info") or {}).get("dataStr") or ""
    numbers: dict[str, str] = {}
    names: dict[str, str] = {}
    for line in sym.splitlines():
        if not line.lstrip().startswith('["ATTR"'):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if len(row) < 5:
            continue
        pin_id, attr, value = str(row[2]), str(row[3]), str(row[4]).strip()
        if attr == "NUMBER":
            numbers[pin_id] = value.upper()
        elif attr == "NAME":
            names[pin_id] = value
    return {num: names.get(pin_id, "") for pin_id, num in numbers.items() if num}


# ---------------------------------------------------------------------------
# Electrical pin-role normalization & geometric pad-cloud solver
# ---------------------------------------------------------------------------

def is_copper_pad(pad: PcbPad) -> bool:
    """Exclude NPTH and non-copper stencil-paste helper pads (e.g., B.Paste only)."""
    if pad.pad_type == "np_thru_hole":
        return False
    return not pad.layers or any(layer.endswith(".Cu") for layer in pad.layers)


def normalize_library_pads(
    pads: list[PadPoint],
    pin_names: dict[str, str],
    package: str,
) -> tuple[list[PadPoint], dict[str, str], str]:
    """Remap library pad numbers ONLY when supplier symbol roles prove the mapping."""
    pad_numbers = {p.number for p in pads}
    pkg = package.strip()
    if pkg.startswith(("D_", "LED_")) and len(pad_numbers) == 2:
        cathodes = [num for num, name in pin_names.items()
                    if num in pad_numbers and name.strip().upper() in {"K", "C", "CATHODE", "-"}]
        anodes = [num for num, name in pin_names.items()
                  if num in pad_numbers and name.strip().upper() in {"A", "ANODE", "+"}]
        if len(cathodes) == 1 and len(anodes) == 1 and cathodes[0] != anodes[0]:
            mapping = {cathodes[0]: "1", anodes[0]: "2"}
            remapped = [PadPoint(mapping.get(p.number, p.number), p.x, p.y) for p in pads]
            return remapped, mapping, "symbol_diode_ka_polarity"
    if pkg.startswith("TO-252-2") and pad_numbers == {"1", "3", "4"}:
        roles = {num: pin_names.get(num, "").strip().upper() for num in pad_numbers}
        if (roles.get("1") in {"IN", "VI", "VIN"}
                and roles.get("3") in {"OUT", "VO", "VOUT"}
                and roles.get("4") in {"GND", "VSS", "COM"}):
            mapping = {"1": "1", "4": "2", "3": "3"}
            remapped = [PadPoint(mapping.get(p.number, p.number), p.x, p.y) for p in pads]
            return remapped, mapping, "symbol_to252_gnd_tab"
    return pads, {}, "pad_number_identity"


def _dedupe_shapes(points: list[PadPoint]) -> list[PadPoint]:
    groups: dict[tuple[str, int, int], PadPoint] = {}
    for pt in points:
        key = (pt.number, round(pt.x * 1e6), round(pt.y * 1e6))
        groups.setdefault(key, pt)
    return list(groups.values())


def collapse_segmented_pads(
    pcb_pads: list[PadPoint],
    library_pads: list[PadPoint],
) -> tuple[list[PadPoint], list[dict[str, Any]]]:
    """Collapse segmented same-number copper pads (e.g., QFN EP/thermal vias)
    ONLY when the library represents that exact pad number as a single copper pad."""
    lib_counts = Counter(p.number for p in library_pads)
    grouped: dict[str, list[PadPoint]] = {}
    for pt in pcb_pads:
        grouped.setdefault(pt.number, []).append(pt)
    output: list[PadPoint] = []
    audit: list[dict[str, Any]] = []
    for number, pts in grouped.items():
        if len(pts) > 1 and lib_counts.get(number) == 1:
            cx = sum(p.x for p in pts) / len(pts)
            cy = sum(p.y for p in pts) / len(pts)
            output.append(PadPoint(number, cx, cy))
            audit.append({"number": number, "shape_count": len(pts), "centroid_mm": [cx, cy]})
        else:
            output.extend(pts)
    return output, audit


def _center(points: list[PadPoint]) -> list[PadPoint]:
    if not points:
        return []
    mx = sum(p.x for p in points) / len(points)
    my = sum(p.y for p in points) / len(points)
    return [PadPoint(p.number, p.x - mx, p.y - my) for p in points]


def _transform(point: PadPoint, angle_deg: float, bottom: bool) -> PadPoint:
    rad = math.radians(angle_deg)
    x = point.x * math.cos(rad) - point.y * math.sin(rad)
    y = point.x * math.sin(rad) + point.y * math.cos(rad)
    return PadPoint(point.number, -x if bottom else x, y)


def _labelled_rms(source: list[PadPoint], target: list[PadPoint]) -> tuple[float, float]:
    src_counts = Counter(p.number for p in source)
    dst_counts = Counter(p.number for p in target)
    if not source or src_counts != dst_counts or "" in src_counts:
        return math.inf, 0.0
    squared = 0.0
    total_pts = 0
    for number in sorted(src_counts):
        src = [p for p in source if p.number == number]
        dst = [p for p in target if p.number == number]
        if len(src) > 6:
            return math.inf, 0.0
        best = math.inf
        for perm in itertools.permutations(dst):
            err = sum((a.x - b.x) ** 2 + (a.y - b.y) ** 2 for a, b in zip(src, perm))
            if err < best:
                best = err
        squared += best
        total_pts += len(src)
    return math.sqrt(squared / total_pts), 1.0


def solve_orientation(
    library_pads: list[PadPoint],
    board_pads: list[PadPoint],
    side: str,
    rms_limit_mm: float = DEFAULT_RMS_LIMIT_MM,
    angles: Iterable[float] = CANDIDATE_ANGLES,
) -> dict[str, Any]:
    """Solve CPL rotation by fitting EasyEDA pad geometry to KiCad copper pads."""
    lib = _dedupe_shapes(library_pads)
    pcb = _dedupe_shapes(board_pads)
    lib_c, pcb_c = _center(lib), _center(pcb)
    candidates: list[dict[str, Any]] = []
    for angle in angles:
        placed = [_transform(p, angle, side == "bottom") for p in lib_c]
        rms, agreement = _labelled_rms(placed, pcb_c)
        candidates.append({
            "target_rotation": angle,
            "cpl_rotation": round(angle % 360.0, 1),
            "rms_mm": rms,
            "pad_number_agreement": agreement,
        })
    candidates.sort(key=lambda item: (item["rms_mm"], item["target_rotation"]))
    best = candidates[0]
    tied = [c for c in candidates if math.isfinite(c["rms_mm"])
            and abs(c["rms_mm"] - best["rms_mm"]) <= 1e-6]
    blockers: list[str] = []
    if not math.isfinite(best["rms_mm"]):
        blockers.append("PAD_NUMBER_OR_COUNT_MISMATCH")
    elif best["rms_mm"] >= rms_limit_mm:
        blockers.append(f"RMS_AT_OR_ABOVE_{rms_limit_mm:.2f}_MM")
    if best["pad_number_agreement"] != 1.0:
        blockers.append("PAD_NUMBER_AGREEMENT_BELOW_100_PERCENT")
    if len(tied) != 1:
        blockers.append(f"SYMMETRY_UNRESOLVED_{len(tied)}_ANGLES")
    return {
        "ok": not blockers,
        "solved_cpl_rotation": best["cpl_rotation"] if math.isfinite(best["rms_mm"]) else None,
        "rms_mm": best["rms_mm"] if math.isfinite(best["rms_mm"]) else None,
        "pad_number_agreement": best["pad_number_agreement"],
        "tied_best_angles": [c["target_rotation"] for c in tied],
        "library_pad_count": len(lib),
        "pcb_pad_count": len(pcb),
        "blockers": blockers,
    }


def crosscheck_pro_vs_standard(
    pro_pads: list[PadPoint],
    std_pads: list[PadPoint],
    rms_limit_mm: float = DEFAULT_RMS_LIMIT_MM,
) -> dict[str, Any]:
    """Verify EasyEDA Pro and Standard agree at 0 degrees with zero ambiguity."""
    pro = _dedupe_shapes(pro_pads)
    std = _dedupe_shapes(std_pads)
    pc, sc = _center(pro), _center(std)
    choices: list[tuple[float, float, float]] = []
    for angle in CANDIDATE_ANGLES:
        moved = [_transform(p, angle, False) for p in pc]
        rms, agreement = _labelled_rms(moved, sc)
        choices.append((rms, angle, agreement))
    choices.sort()
    best_rms, best_angle, best_agree = choices[0]
    unique = sum(1 for r, _, _ in choices if math.isfinite(r) and abs(r - best_rms) <= 1e-6) == 1
    match = bool(
        math.isfinite(best_rms) and best_angle == 0 and best_rms < rms_limit_mm
        and best_agree == 1.0 and unique
    )
    return {
        "match": match,
        "rms_mm": best_rms if math.isfinite(best_rms) else None,
        "rotation_deg": best_angle,
        "pro_pad_count": len(pro),
        "standard_pad_count": len(std),
    }


# ---------------------------------------------------------------------------
# End-to-end board audit + Pin-1 Net Reference Card
# ---------------------------------------------------------------------------

def audit_board(
    pcb_path: Path,
    bom_path: Path,
    cpl_path: Path,
    cache_dir: Path,
    refresh: bool = False,
    rms_limit_mm: float = DEFAULT_RMS_LIMIT_MM,
    include_passives: bool = False,
) -> dict[str, Any]:
    board = load_kicad_pcb(pcb_path)
    parts, skipped_passives = load_bom_and_cpl(
        bom_path, cpl_path, board, include_passives=include_passives
    )
    if refresh:
        refresh_cache(cache_dir, (p.lcsc for p in parts))

    placements: list[dict[str, Any]] = []
    for part in parts:
        pro_raw, pro_hash = read_cache(cache_dir, part.lcsc, "pro")
        std_raw, std_hash = read_cache(cache_dir, part.lcsc, "std")
        pro_title, pro_pads = parse_pro_pads(pro_raw, part.lcsc)
        std_title, std_pads = parse_standard_pads(std_raw)
        pro_names = parse_pro_pin_names(pro_raw, part.lcsc)
        std_names = parse_standard_pin_names(std_raw)

        pro_norm, pro_role_map, pro_role_src = normalize_library_pads(
            pro_pads, pro_names, part.package
        )
        std_norm, std_role_map, std_role_src = normalize_library_pads(
            std_pads, std_names, part.package
        )

        fp = board.footprints[part.ref]
        pcb_raw = [
            PadPoint(p.number, p.x, board.height - (p.y - board.min_y))
            for p in fp.pads if is_copper_pad(p)
        ]
        pcb_pro, collapsed_pro = collapse_segmented_pads(pcb_raw, pro_norm)
        pcb_std, _ = collapse_segmented_pads(pcb_raw, std_norm)

        angles = sorted(set(CANDIDATE_ANGLES) | {round((180.0 - fp.rot) % 360.0, 1), round(fp.rot % 360.0, 1)})
        pro_solve = solve_orientation(pro_norm, pcb_pro, part.side, rms_limit_mm, angles=angles)
        std_solve = solve_orientation(std_norm, pcb_std, part.side, rms_limit_mm, angles=angles)
        cross = crosscheck_pro_vs_standard(pro_norm, std_norm, rms_limit_mm)

        blockers: list[str] = []
        if not pro_pads:
            blockers.append("MISSING_PRO_FOOTPRINT")
        if not std_pads:
            blockers.append("MISSING_STANDARD_FOOTPRINT")
        if pro_pads and not pro_solve["ok"]:
            blockers.extend(f"PRO_{b}" for b in pro_solve["blockers"])
        if std_pads and not std_solve["ok"]:
            blockers.extend(f"STANDARD_{b}" for b in std_solve["blockers"])
        if pro_pads and std_pads and not cross["match"]:
            blockers.append("STANDARD_PRO_DISAGREEMENT")
        if pro_role_map != std_role_map:
            blockers.append("STANDARD_PRO_PIN_ROLE_DISAGREEMENT")

        solved_rot = pro_solve.get("solved_cpl_rotation")
        if solved_rot is not None:
            delta = ((part.cpl_rotation - solved_rot + 180.0) % 360.0) - 180.0
            if abs(delta) > 0.5:
                blockers.append("CURRENT_CPL_DIFFERS_FROM_SOLVED")

        pad1 = next((p for p in fp.pads if p.number == "1"), None)
        pin1_net = pad1.net if pad1 and pad1.net else "UNCONNECTED"
        pin1_corner = _pin1_corner(fp, pad1, part.side)

        placements.append({
            "ref": part.ref,
            "lcsc": part.lcsc,
            "mpn": part.mpn,
            "package": part.package,
            "value": part.value,
            "side": part.side,
            "kicad_rotation": round(fp.rot % 360.0, 1),
            "current_cpl_rotation": round(part.cpl_rotation, 1),
            "solved_cpl_rotation": solved_rot,
            "rms_mm": pro_solve.get("rms_mm"),
            "pin1_net": pin1_net,
            "pin1_corner": pin1_corner,
            "pin_role_source": pro_role_src,
            "pin_role_map": pro_role_map,
            "collapsed_pads": collapsed_pro,
            "pro_title": pro_title,
            "standard_title": std_title,
            "standard_pro": cross,
            "cache_hashes": {"pro": pro_hash, "std": std_hash},
            "status": "BLOCK" if blockers else "PASS",
            "blockers": sorted(set(blockers)),
        })

    passed = sum(1 for p in placements if p["status"] == "PASS")
    blocked = sum(1 for p in placements if p["status"] == "BLOCK")
    return {
        "schema_version": 1,
        "source_attribution": ATTRIBUTION,
        "pcb": str(pcb_path),
        "bom": str(bom_path),
        "cpl": str(cpl_path),
        "rms_limit_mm": rms_limit_mm,
        "gated_placements": len(placements),
        "skipped_nonpolarized_passives": skipped_passives,
        "pass": passed,
        "block": blocked,
        "summary": "PASS" if blocked == 0 else "BLOCK",
        "placements": placements,
        "_board": board,
    }


def _pin1_corner(fp: PcbFootprint, pad1: PcbPad | None, side: str) -> str:
    if pad1 is None:
        return "UNKNOWN"
    dx = pad1.x - fp.x
    dy = -(pad1.y - fp.y)
    top = ("N" if dy >= 0 else "S") + ("E" if dx >= 0 else "W")
    if side == "bottom":
        bot = ("N" if dy >= 0 else "S") + ("W" if dx >= 0 else "E")
        return f"{top} -> bottom-view {bot}"
    return f"top-view {top}"


def write_reference_card(
    md_path: Path,
    svg_path: Path | None,
    report: dict[str, Any],
) -> None:
    lines = [
        "# JLCPCB Pin-1 / Polarity Net Reference Card",
        "",
        f"Source: {ATTRIBUTION['library']} ({'; '.join(ATTRIBUTION['urls'])}).",
        "Cross-check the 3D body mark (dimple, cathode band, electrolytic stripe = negative) against the PCB Pin-1 net below. Never rely on the 2D red dot alone.",
        "",
        "| Ref | LCSC | MPN | Package | Side | KiCad rot | CPL rot | Solved rot | RMS mm | Pin-1 Net | Pin-1 corner | Status / Blocker | Loupe |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|---|---|---|",
    ]
    for item in report["placements"]:
        solved = "-" if item["solved_cpl_rotation"] is None else f"{item['solved_cpl_rotation']:.1f}"
        rms = "-" if item["rms_mm"] is None else f"{item['rms_mm']:.3f}"
        detail = ", ".join(item["blockers"]) or "PASS"
        lines.append(
            f"| {item['ref']} | {item['lcsc']} | {item['mpn']} | {item['package']} | {item['side']} "
            f"| {item['kicad_rotation']:.1f} | {item['current_cpl_rotation']:.1f} | {solved} | {rms} "
            f"| {item['pin1_net']} | {item['pin1_corner']} | {item['status']}: {detail} | [ ] |"
        )
    lines.extend([
        "",
        f"**Gate summary: {report['pass']} PASS / {report['block']} BLOCK** "
        f"({report['skipped_nonpolarized_passives']} non-polarized passives skipped).",
        "",
    ])
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")

    if svg_path is not None and "_board" in report:
        board: ParsedPcb = report["_board"]
        scale, margin = 8.0, 36.0
        w = board.width * scale + margin * 2
        h = board.height * scale + margin * 2
        bottom_majority = sum(p["side"] == "bottom" for p in report["placements"]) >= (
            len(report["placements"]) / 2
        )

        def xy(px: float, py: float) -> tuple[float, float]:
            nx = px - board.min_x
            ny = py - board.min_y
            sx = margin + (board.width - nx if bottom_majority else nx) * scale
            sy = margin + ny * scale
            return sx, sy

        edges = []
        for x1, y1, x2, y2 in board.edge_segments:
            a, b = xy(x1, y1), xy(x2, y2)
            edges.append(f'<line x1="{a[0]:.2f}" y1="{a[1]:.2f}" x2="{b[0]:.2f}" y2="{b[1]:.2f}"/>')
        markers = []
        for item in report["placements"]:
            fp = board.footprints.get(item["ref"])
            if not fp:
                continue
            p1 = next((p for p in fp.pads if p.number == "1"), None)
            if p1:
                px, py = xy(p1.x, p1.y)
                markers.append(
                    f'<circle class="pin1" cx="{px:.2f}" cy="{py:.2f}" r="3.0"/>'
                    f'<text x="{px + 4:.2f}" y="{py - 4:.2f}">{item["ref"]} P1 {item["pin1_net"]}</text>'
                )
        view_label = "bottom view (mirrored)" if bottom_majority else "top view"
        svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}">',
            '<rect width="100%" height="100%" fill="#fff"/>',
            '<g fill="none" stroke="#25364a" stroke-width="1.2">', *edges, "</g>",
            "<g>", *markers, "</g>",
            f'<text x="20" y="22" font-family="sans-serif" font-size="14">Pin-1 net overlay ({view_label})</text>',
            "<style>text{font-family:sans-serif;font-size:8px;fill:#16212c}.pin1{fill:#e53935;stroke:#8e0000;stroke-width:1}</style>",
            "</svg>",
        ]
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text("\n".join(svg) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify JLCPCB CPL rotations against EasyEDA Pro + Standard pad geometry."
    )
    parser.add_argument("--pcb", type=Path, required=True, help="KiCad .kicad_pcb file")
    parser.add_argument("--bom", type=Path, required=True, help="JLCPCB BOM CSV (with LCSC Part #)")
    parser.add_argument("--cpl", type=Path, required=True, help="JLCPCB CPL CSV")
    parser.add_argument("--cache-dir", type=Path, required=True, help="Directory for SHA-256-verified EasyEDA JSON cache")
    parser.add_argument("--refresh", action="store_true", help="Fetch live EasyEDA Pro + Standard payloads into --cache-dir")
    parser.add_argument("--rms-limit", type=float, default=DEFAULT_RMS_LIMIT_MM, help="Strict upper RMS pad-error limit in mm (default: 0.15)")
    parser.add_argument("--include-passives", action="store_true", help="Also verify unpolarized R/C passives")
    parser.add_argument("--report", type=Path, help="Write JSON verification report")
    parser.add_argument("--reference-card", type=Path, help="Write Markdown Pin-1 Net Reference Card")
    parser.add_argument("--reference-svg", type=Path, help="Write SVG Pin-1 net overlay")
    args = parser.parse_args(argv)

    try:
        report = audit_board(
            args.pcb, args.bom, args.cpl, args.cache_dir,
            refresh=args.refresh,
            rms_limit_mm=args.rms_limit,
            include_passives=args.include_passives,
        )
    except (CacheError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    clean = {k: v for k, v in report.items() if not k.startswith("_")}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.reference_card:
        write_reference_card(args.reference_card, args.reference_svg, report)

    print(
        f"JLCPCB orientation audit: {report['pass']} PASS / {report['block']} BLOCK "
        f"({report['gated_placements']} gated, {report['skipped_nonpolarized_passives']} passives skipped)"
    )
    for item in report["placements"]:
        if item["status"] == "BLOCK":
            print(f"  BLOCK {item['ref']} ({item['lcsc']}): {', '.join(item['blockers'])}")
    return 0 if report["block"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
