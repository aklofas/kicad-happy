#!/usr/bin/env python3
"""Format kicad-happy analyzer JSON outputs into markdown reports.

Produces two outputs:
1. A PR comment (concise, human-readable, no JSON dumps)
2. A full step summary (detailed, follows report-generation.md structure)
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Add kicad scripts to path for project_config
_kicad_scripts = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              '..', 'skills', 'kicad', 'scripts')
if os.path.isdir(_kicad_scripts):
    sys.path.insert(0, os.path.abspath(_kicad_scripts))

from finding_schema import Det, group_findings
from kicad_core.fileio import atomic_write_text, json_load
from kicad_core.render import normalize_severity, summary_or_title


# Icon glyphs by normalized severity (v1.4 vocab). Used by raw-finding renderers
# that read a finding's severity directly. Use _sev_icon() rather than reading
# the dict to keep the mapping centralized.
_SEV_ICON = {
    "error":   "\U0001f534",  # 🔴
    "warning": "⚠️",  # ⚠️
    "info":    "\U0001f7e1",  # 🟡
}


def _sev_icon(raw_sev):
    """Return the display icon for a finding's severity, accepting both
    legacy uppercase (CRITICAL/HIGH/MEDIUM/LOW) and v1.4 (error/warning/info)."""
    return _SEV_ICON.get(normalize_severity(raw_sev), "\U0001f7e1")


def _routing_wording(pcb):
    """(verified line, one-liner value, table value) for a PCB whose connectivity says routing is complete.

    Only the --full analysis builds the connectivity graph that proves a net is joined end to end;
    the plain run reports that every multi-pad net has some copper, so it does not claim "complete".
    """
    if "connectivity_graph" in pcb:
        return "PCB routing 100% complete", "100%", "100% complete"
    text = "every multi-pad net has copper (`--full` proves routing)"
    return f"PCB: {text}", text, text


def _score_text(score):
    """A 0-100 score for display; a run that could not be scored reads "not scored"."""
    return "not scored" if score is None else f"{score}/100"


def _summary_counts(summary_block):
    """Extract (error_count, warning_count, total_count) from an analyzer's
    summary block, accepting both v1.4 and legacy shapes.

    v1.4: summary.by_severity = {"error": N, "warning": N, "info": N},
          summary.total_findings.
    Legacy (cached v1.3.1): summary.critical, summary.high, summary.total_checks.

    Returns (0, 0, 0) for empty/missing summary. Reading both shapes fixes the
    stale-key bug that dropped EMC and thermal counts when only one of the
    two summary shapes was read.
    """
    if not summary_block:
        return (0, 0, 0)
    by_sev = summary_block.get("by_severity") or {}
    err = by_sev.get("error", summary_block.get("critical", 0))
    warn = by_sev.get("warning", summary_block.get("high", 0))
    total = summary_block.get("total_findings", summary_block.get("total_checks", 0))
    return (err, warn, total)


def _active_counts(doc):
    """(error, warning, total, suppressed) for an EMC or thermal document.

    The summary's by_severity counts suppressed findings too, so the suppressed
    error/warning findings are subtracted from it. Subtracting rather than
    recounting keeps documents whose summary carries counts but whose findings
    list is empty working. The suppressed count is the findings list's own; the
    summary's figure stands in only when the list is empty.
    """
    summary = doc.get("summary", {})
    err, warn, total = _summary_counts(summary)
    findings = doc.get("findings") or []
    suppressed = sum(1 for f in findings if f.get("suppressed"))
    if not findings:
        suppressed = summary.get("suppressed", 0) or 0
    for f in findings:
        if not f.get("suppressed"):
            continue
        # The producers count only a literal "error" or "warning" in by_severity.
        sev = str(f.get("severity", "")).lower()
        if sev == "error":
            err = max(err - 1, 0)
        elif sev == "warning":
            warn = max(warn - 1, 0)
    return (err, warn, total, suppressed)


def _emc_one_liner(emc, *, include_suppressed: bool) -> str:
    """Return the EMC score/checks/severity one-liner used by both report
    paths. Compact PR comment includes the suppressed count inline; full
    step summary omits it. Caller picks via kwarg.

    Routing both paths through this helper keeps a fix to the one-liner from
    landing at only one site.
    """
    score = emc.get("summary", {}).get("emc_risk_score", 0)
    err, warn, total, suppressed = _active_counts(emc)
    sup_str = ""
    if include_suppressed:
        if suppressed:
            sup_str = f", {suppressed} suppressed"
    return (f"Risk score **{score}/100** — {total} checks: "
            f"{err} error, {warn} warning{sup_str}")


def _render_thermal_block(thermal, *, heading_level: int) -> list[str]:
    """Return the thermal section lines (heading + score + finding bullets)
    used by both report paths. `heading_level` is 2 (`##`) for the full
    step summary and 3 (`###`) for the compact PR comment.

    Returns `[]` when thermal is None/empty or total_findings is 0 — caller
    appends nothing in that case. Suppressed count is always included inline
    when present.

    Routing both paths through this helper keeps a fix to the thermal block
    from landing at only one site.
    """
    if not thermal:
        return []
    ts = thermal.get("summary", {})
    score = ts.get("thermal_score", 0)
    _, _, total = _summary_counts(ts)
    if total <= 0:
        return []
    pdiss = ts.get("total_board_dissipation_w", 0)
    suppressed = _active_counts(thermal)[3]
    heading = "#" * heading_level + " Thermal Analysis"
    sup_str = f", {suppressed} suppressed" if suppressed else ""
    score_str = _score_text(score)
    lines = [
        heading,
        "",
        (f"Score **{score_str}** — {total} checks, "
         f"total dissipation {pdiss:.2f}W{sup_str}"),
        "",
    ]
    for f in thermal.get("findings", []):
        if f.get("suppressed"):
            continue
        sev = f.get("severity", "")
        if normalize_severity(sev) in ("error", "warning"):
            rule = f.get("rule_id", "")
            title = summary_or_title(f)
            lines.append(f"- {_sev_icon(sev)} {_md(rule)}: {_md(title)}")
    lines.append("")
    return lines


_WARNED_PATHS = set()  # both reports load the same files


def _load_json(path):
    """The JSON object in *path*; None when there is no such file, or (with a warning) when
    it cannot be read or holds something else."""
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json_load(f)
        problem = "" if isinstance(data, dict) else "not a JSON object"
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        problem = str(exc)
    if not problem:
        return data
    if path not in _WARNED_PATHS:
        _WARNED_PATHS.add(path)
        print(f"Warning: skipping {path}: {problem}", file=sys.stderr)
    return None


def _group_findings(analysis):
    """Group findings by detector name, returning empty dict for falsy input."""
    if not analysis:
        return {}
    return group_findings(analysis)


def _derating_findings(sch):
    """(severity, summary) rows for the voltage-derating findings: error -> critical, warning -> warning, info -> none."""
    rows = []
    for f in (sch.get("findings", []) if sch else []):
        if f.get("detector") != "analyze_voltage_derating":
            continue
        sev = {"error": "critical", "warning": "warning"}.get(f.get("severity"))
        if sev:
            rows.append((sev, f.get("summary", "")))
    return rows


def _safe_float(val, fmt=".1f"):
    """Format a value as float, handling strings gracefully."""
    if isinstance(val, (int, float)):
        return f"{val:{fmt}}"
    return _md(val) if val else "—"

def _ref(comp):
    """The reference of a detector's component record ({"ref": ..., "value": ...})."""
    return comp.get("ref", "") if isinstance(comp, dict) else str(comp or "")


def _source_name(sch):
    """File name of the analysed schematic: inputs.source_files, else the top-level "file" field (older saved outputs carry only that)."""
    src_files = (sch.get("inputs") or {}).get("source_files") or []
    return Path(src_files[0]).name if src_files else Path(sch.get("file", "unknown")).name


def _protocol_issues(pc):
    """(protocol, issue) pairs of a protocol_compliance block, repeats dropped, first-seen order."""
    seen = set()
    pairs = []
    for finding in pc.get("findings", []):
        for issue_text in finding.get("issues", []) or []:
            key = f"{finding['protocol']}:{issue_text}"
            if key not in seen:
                seen.add(key)
                pairs.append((finding["protocol"], issue_text))
    return pairs


def _device_names(devices, limit=None):
    """Reference of each protocol device, first `limit` of them. Devices are dicts or plain strings (older saved outputs list plain strings)."""
    return [d.get('reference', d.get('ref', str(d))) if isinstance(d, dict) else str(d)
            for d in devices[:limit]]


def _single_pin_net_text(entry):
    """'<net> (<ref> pin <n>)' for a connectivity_issues.single_pin_nets entry."""
    if not isinstance(entry, dict):
        return str(entry)
    pin = entry.get("pin") or {}
    where = f"{pin.get('component', '')} pin {pin.get('pin_number', '')}".strip()
    return f"{entry.get('net', '')} ({where})" if pin else str(entry.get("net", ""))


def _extract_rail_names(rails):
    """Extract rail names from list that may contain strings or dicts."""
    names = []
    for rail in rails:
        if isinstance(rail, dict):
            names.append(rail.get('name', str(rail)))
        else:
            names.append(str(rail))
    return names

# ---------------------------------------------------------------------------
# Top-Risk Summary
# ---------------------------------------------------------------------------

def _render_top_risks(emc, thermal, severity="all"):
    """Render top-risk summary from EMC and thermal findings, narrowed by the severity filter."""
    try:
        from risk_summary import compute_top_risks
    except ImportError:
        return []

    all_findings = []
    if emc:
        for f in emc.get("findings", []):
            f.setdefault("source", "EMC")
            all_findings.append(f)
    if thermal:
        for f in thermal.get("findings", []):
            f.setdefault("source", "Thermal")
            all_findings.append(f)

    if severity == "critical":
        all_findings = [f for f in all_findings if normalize_severity(f.get("severity")) == "error"]
    elif severity == "warning":
        all_findings = [f for f in all_findings
                        if normalize_severity(f.get("severity")) in ("error", "warning")]

    if not all_findings:
        return []

    risks = compute_top_risks(all_findings)
    L = []

    bucket_labels = {
        "respin": ("PCB Respin Risks", "Issues that may require a board re-order"),
        "bringup": ("Bring-Up Blockers", "Issues that may cause failure on first power-up"),
        "manufacturing": ("Manufacturing Risks", "Issues that may delay production"),
    }

    has_content = False
    for bucket in ("respin", "bringup", "manufacturing"):
        items = risks.get(bucket, [])
        if not items:
            continue
        if not has_content:
            L.append("### Top Risks")
            L.append("")
            has_content = True
        label, desc = bucket_labels[bucket]
        L.append(f"**{label}** — {desc}")
        L.append("")
        for f in items:
            sev = f.get("severity", "?")
            icon = _sev_icon(sev)
            conf = f.get("confidence", "")
            conf_badge = f" `{_code(conf)}`" if conf else ""
            source = f.get("source", "")
            L.append(f"- {icon} **{_md(f.get('rule_id', ''))}**: "
                     f"{_md(summary_or_title(f))}{conf_badge} ({_md(source)})")
        L.append("")

    return L


# ---------------------------------------------------------------------------
# Missing Information Section
# ---------------------------------------------------------------------------

def _render_missing_info(sch, thermal):
    """Render missing information section from analyzer outputs."""
    items = []

    if sch:
        mi = sch.get("missing_info", {})
        mpn = mi.get("missing_mpn", [])
        if mpn:
            items.append(f"**Missing MPNs** ({len(mpn)}): {_md(', '.join(mpn[:8]))}"
                         + (f" +{len(mpn)-8} more" if len(mpn) > 8 else ""))
        ds = mi.get("missing_datasheet", [])
        if ds:
            items.append(f"**Missing datasheets** ({len(ds)}): {_md(', '.join(ds[:8]))}"
                         + (f" +{len(ds)-8} more" if len(ds) > 8 else ""))
        fp = mi.get("missing_footprint", [])
        if fp:
            items.append(f"**Missing footprints** ({len(fp)}): {_md(', '.join(fp[:8]))}"
                         + (f" +{len(fp)-8} more" if len(fp) > 8 else ""))
        vref = mi.get("heuristic_vref", [])
        if vref:
            items.append(f"**Heuristic Vref** ({len(vref)}): {_md(', '.join(vref))} "
                         "— output voltage estimated from part number, not datasheet")

    if thermal:
        mi = thermal.get("missing_info", {})
        rtheta = mi.get("default_rtheta_ja", [])
        if rtheta:
            items.append(f"**Default thermal resistance** ({len(rtheta)}): "
                         f"{_md(', '.join(rtheta[:6]))}"
                         + (f" +{len(rtheta)-6} more" if len(rtheta) > 6 else "")
                         + " — using conservative fallback, not datasheet value")

    if not items:
        return []

    L = []
    L.append(f"<details><summary>Missing Information ({len(items)} gaps)</summary>")
    L.append("")
    for item in items:
        L.append(f"- {item}")
    L.append("")
    L.append("</details>")
    L.append("")
    return L


# ---------------------------------------------------------------------------
# Trust / Evidence Section
# ---------------------------------------------------------------------------

def _render_trust_evidence(sch, pcb, emc, thermal):
    """Render trust/evidence summary from analyzer trust_summary blocks."""
    sections = []
    if sch:
        sections.append(('Schematic', sch.get('trust_summary')))
    if pcb:
        sections.append(('PCB', pcb.get('trust_summary')))
    if emc:
        sections.append(('EMC', emc.get('trust_summary')))
    if thermal:
        sections.append(('Thermal', thermal.get('trust_summary')))

    # Filter to sections that have trust_summary
    sections = [(name, ts) for name, ts in sections if ts]
    if not sections:
        return []

    L = []

    # Compute aggregate counts across all analyzers
    total_findings = 0
    total_deterministic = 0
    total_heuristic = 0
    total_datasheet = 0
    total_unknown = 0
    for _, ts in sections:
        total_findings += ts.get('total_findings', 0)
        bc = ts.get('by_confidence', {})
        total_deterministic += bc.get('deterministic', 0)
        total_heuristic += bc.get('heuristic', 0)
        total_datasheet += bc.get('datasheet_backed', 0)
        total_unknown += ts.get('unknown_confidence', 0)

    if total_findings == 0:
        return []

    # Determine overall trust level (worst of all analyzers)
    levels = [ts.get('trust_level', 'high') for _, ts in sections]
    if 'low' in levels:
        overall = 'low'
    elif 'mixed' in levels:
        overall = 'mixed'
    else:
        overall = 'high'

    trust_icon = {'high': '\u2705', 'mixed': '\u26a0\ufe0f', 'low': '\u274c'}
    level_icon = trust_icon.get(overall, '')

    det_pct = round(100 * total_deterministic / total_findings)
    heur_pct = round(100 * total_heuristic / total_findings)

    header = (f"Trust / Evidence {level_icon} — "
              f"{det_pct}% deterministic, {heur_pct}% heuristic"
              f" ({total_findings} findings)")

    L.append(f"<details><summary>{header}</summary>")
    L.append("")

    # Per-analyzer breakdown
    L.append("| Analyzer | Findings | Deterministic | Heuristic | Datasheet | Trust |")
    L.append("|----------|----------|---------------|-----------|-----------|-------|")
    for name, ts in sections:
        n = ts.get('total_findings', 0)
        if n == 0:
            continue
        bc = ts.get('by_confidence', {})
        d = bc.get('deterministic', 0)
        h = bc.get('heuristic', 0)
        ds = bc.get('datasheet_backed', 0)
        level = ts.get('trust_level', '?')
        icon = trust_icon.get(level, '')
        L.append(f"| {name} | {n} | {d} ({round(100*d/n)}%) | "
                 f"{h} ({round(100*h/n)}%) | {ds} | {icon} {level} |")
    L.append("")

    # BOM coverage (schematic only)
    if sch:
        ts = sch.get('trust_summary', {})
        bom_cov = ts.get('bom_coverage')
        if bom_cov:
            mpn_pct = bom_cov.get('mpn_pct', 0)
            ds_pct = bom_cov.get('datasheet_pct', 0)
            total_comp = bom_cov.get('total_components', 0)
            L.append(f"**BOM evidence** ({total_comp} components): "
                     f"{mpn_pct:.0f}% have MPNs, {ds_pct:.0f}% have datasheets")
            L.append("")

    # Provenance coverage
    prov_values = [ts.get('provenance_coverage_pct', 0) for _, ts in sections
                   if ts.get('total_findings', 0) > 0]
    if prov_values:
        avg_prov = round(sum(prov_values) / len(prov_values), 1)
        L.append(f"**Provenance coverage**: {avg_prov}% of findings carry detector provenance")
        L.append("")

    # Evidence blockers
    blockers = []
    if total_unknown > 0:
        blockers.append(f"{total_unknown} findings with unknown confidence")
    if sch:
        ts = sch.get('trust_summary', {})
        bom_cov = ts.get('bom_coverage')
        if bom_cov and bom_cov.get('mpn_pct', 100) < 50:
            blockers.append(f"Low MPN coverage ({bom_cov['mpn_pct']:.0f}%) "
                            "limits datasheet-backed verification")
    if blockers:
        L.append("**Evidence blockers:**")
        for b in blockers:
            L.append(f"- {b}")
        L.append("")

    L.append("</details>")
    L.append("")
    return L


_SEVERITY_ORDER = ("none", "minor", "major", "breaking")
_ROW_LIMIT = 10
_SOURCE_LABELS = {"schematic": "Schematic", "pcb": "PCB", "emc": "EMC", "thermal": "Thermal", "spice": "SPICE"}


def _md(text):
    """Inline markdown text from analyzer data: no links, emphasis, code spans or table cells,
    no line breaks, no raw HTML (`<`), no live @mentions. `_` and `~` stay as they are: GFM ignores
    intraword `_` and `~{NET}` is common net notation."""
    text = str(text)
    for ch in ("\\", "`", "*", "[", "]", "|"):
        text = text.replace(ch, "\\" + ch)
    return text.replace("\r", " ").replace("\n", " ").replace("<", "&lt;").replace("@", "@\u200b")


def _cell(text):
    """A diff-table cell: `_md`, and a literal `>` too."""
    return _md(text).replace(">", "&gt;")


def _code(text):
    """Text for a code span: a backslash prints literally there, so drop the backticks and
    line breaks that would end the span."""
    return str(text).replace("`", "").replace("\r", " ").replace("\n", " ")


def _lead(text):
    """A line that starts with analyzer text, with a heading, quote, rule or list marker made literal."""
    if text[:1] in ("#", ">", "-", "+", "="):
        return "\\" + text
    ordered = re.match(r"\d{1,9}(?=[.)](?:\s|$))", text)
    if ordered:
        return text[:ordered.end()] + "\\" + text[ordered.end():]
    return text


def _detection_text(item):
    """Detail cell for an added/removed detection or finding."""
    if item.get("rule_id") or item.get("summary"):
        comps = ",".join(str(c) for c in item.get("components") or [])
        head = " ".join(x for x in (item.get("rule_id", ""), item.get("severity", ""), comps) if x)
        return f"{head}: {item['summary']}" if item.get("summary") else head
    parts = []
    for k, v in item.items():
        if isinstance(v, list):
            v = ",".join(str(x) for x in v)
        parts.append(f"{k}: {v}")
    return "; ".join(parts)


def _diff_rows(diff_detail, source=""):
    """[(first_row_of_item, row)] for one diff; an item with several rows is counted once."""
    rows = []

    def add(row, first=True):
        rows.append((first, "| " + " | ".join(_cell(c) for c in row) + " |"))

    src = f" {source}" if source else ""
    comps = diff_detail.get("components", {})
    for c in comps.get("added", [])[:5]:
        add((f"+ {c.get('reference', '?')}", f"New: {c.get('value', '')} {c.get('footprint', '')}"))
    for c in comps.get("removed", [])[:5]:
        add((f"- {c.get('reference', '?')}", f"Removed: {c.get('value', '')}"))
    for c in comps.get("modified", [])[:5]:
        for i, ch in enumerate(c.get("changes", [])):
            add((f"~ {c.get('reference', '?')} {ch.get('field', '')}",
                 f"{ch.get('base', '?')} → {ch.get('head', '?')}"), first=i == 0)
    fps = diff_detail.get("footprints", {})
    for f in fps.get("added", [])[:5]:
        add((f"+{src} {f.get('reference', '?')}", f"New footprint: {f.get('value', '')} {f.get('footprint', '')}"))
    for f in fps.get("removed", [])[:5]:
        add((f"-{src} {f.get('reference', '?')}", f"Removed footprint: {f.get('value', '')}"))
    for f in fps.get("modified", [])[:5]:
        for i, ch in enumerate(f.get("changes", [])):
            add((f"~{src} {f.get('reference', '?')} {ch.get('field', '')}",
                 f"{ch.get('base', '?')} → {ch.get('head', '?')}"), first=i == 0)
    # Signal analysis changes (diff output may still use signal_analysis key)
    for det_type, det_diff in diff_detail.get("signal_analysis", {}).items():
        label = det_type.replace("_", " ").title()
        for d in det_diff.get("added", [])[:3]:
            add((f"+ {label}", _detection_text(d)))
        for d in det_diff.get("removed", [])[:3]:
            add((f"- {label}", _detection_text(d)))
        for m in det_diff.get("modified", [])[:3]:
            for i, ch in enumerate(m.get("changes", [])):
                pct = ch.get("delta_pct")
                pct_str = f" ({pct:+.1f}%)" if pct is not None else ""
                add((f"~ {label} {m.get('identity', '?')}",
                     f"{ch.get('field', '')}: {ch.get('base', '?')} → {ch.get('head', '?')}{pct_str}"),
                    first=i == 0)
    # Rich finding changes (EMC, thermal, PCB)
    fd = diff_detail.get("findings", {})
    for f in fd.get("new", [])[:3]:
        add((f"NEW{src} {f.get('severity', '?')}", f"{f.get('rule_id', '?')}: {summary_or_title(f)}"))
    for f in fd.get("resolved", [])[:3]:
        add((f"RESOLVED{src}", f"{f.get('rule_id', '?')}: {summary_or_title(f)}"))
    for f in fd.get("changed_severity", [])[:3]:
        add((f"~ SEVERITY{src}", f"{f.get('rule_id', '?')}: {f.get('base_severity', '?')} → "
                           f"{f.get('head_severity', '?')} {summary_or_title(f)}"))
    # SPICE status changes
    for sc in diff_detail.get("status_changes", [])[:3]:
        add((f"~ {sc.get('subcircuit_type', '?')} {', '.join(sc.get('components', []))}",
             f"{sc.get('base_status', '?')} → {sc.get('head_status', '?')}"))
    return rows


def _render_changes(diffs):
    """The "Changes from Base" section for every diff that recorded a change."""
    sums = [d.get("summary", {}) for d in diffs]
    total, metrics, rows = 0, [], []
    for d, s in zip(diffs, sums):
        total += s.get("total_changes", 0)
        metrics += s.get("metric_changes", [])
        rows += _diff_rows(d.get("diff", {}), _SOURCE_LABELS.get(d.get("analyzer_type"), ""))
    sev = max((s.get("severity", "none") for s in sums),
              key=lambda v: _SEVERITY_ORDER.index(v) if v in _SEVERITY_ORDER else -1)
    L = ["### Changes from Base", ""]
    if total:
        L.append(f"> {total} changes: "
                 f"+{sum(s.get('added', 0) for s in sums)} added, "
                 f"-{sum(s.get('removed', 0) for s in sums)} removed, "
                 f"~{sum(s.get('modified', 0) for s in sums)} modified ({sev})")
    else:
        L.append(f"> No added, removed or modified items ({sev})")
    L.append("")
    shown = rows[:_ROW_LIMIT]
    if shown or total:
        L.append("| Change | Detail |")
        L.append("|--------|--------|")
        L.extend(r for _, r in shown)
        remaining = total - sum(1 for first, _ in shown if first)
        if remaining > 0:
            L.append(f"| | *...and {remaining} more* |")
        L.append("")
    if metrics:
        names = sorted(set(metrics))
        more = f" and {len(names) - 8} more" if len(names) > 8 else ""
        L.append(f"Metric changes: {_md(', '.join(names[:8]))}{more}")
        L.append("")
    return L


# ---------------------------------------------------------------------------
# Tier 1: PR Comment
# ---------------------------------------------------------------------------

def _incomplete_banner(failed):
    names = ", ".join(_SOURCE_LABELS[n] for n in failed)
    return f"> **Incomplete review:** {names} analysis failed; its checks are missing from this report."


def format_report(schematic_path, pcb_path, spice_path, emc_path,
                  severity, derating_profile, run_url=None, diff_path=None,
                  thermal_path=None, failed=None):
    sch = _load_json(schematic_path)
    pcb = _load_json(pcb_path)
    spice = _load_json(spice_path)
    emc = _load_json(emc_path)
    diff_paths = [diff_path] if isinstance(diff_path, str) else (diff_path or [])
    diff_datas = [_load_json(p) for p in diff_paths]
    thermal = _load_json(thermal_path)

    L = []
    findings = []     # (severity, detail, source)
    verified = []     # things confirmed working

    # === Header ===
    L.append("## KiCad Design Review")
    L.append("")
    if failed:
        L.append(_incomplete_banner(failed))
        L.append("")

    if sch:
        stats = sch.get("statistics", {})
        filename = _source_name(sch)
        rails = stats.get("power_rails", [])
        rail_str = f", {len(rails)} power rails" if rails else ""
        L.append(f"**{_md(filename)}** — {stats.get('total_components', 0)} components, "
                 f"{stats.get('unique_parts', 0)} unique, "
                 f"{stats.get('total_nets', 0)} nets{rail_str}")
        L.append("")

    # === Changes from Base (diff section) ===
    diffs = [d for d in diff_datas if d and d.get("has_changes")]
    if diffs:
        L.extend(_render_changes(diffs))

    # === Top-Risk Summary ===
    risk_lines = _render_top_risks(emc, thermal, severity)
    if risk_lines:
        L.extend(risk_lines)

    # === Collect all findings ===
    sig = _group_findings(sch)
    pc = sch.get("protocol_compliance", {}) if sch else {}

    # Voltage derating findings
    for sev, summary in _derating_findings(sch):
        findings.append((sev, summary, "Derating"))

    # Protocol compliance issues (deduplicated)
    for protocol, issue_text in _protocol_issues(pc):
        findings.append(("warning", issue_text, protocol.upper()))

    # Connectivity issues
    conn = sch.get("connectivity_issues", {}) if sch else {}
    for net in conn.get("single_pin_nets", [])[:3]:
        findings.append(("warning", f"Single-pin net: {_single_pin_net_text(net)}", "Connectivity"))

    # === Collect verified items ===
    for reg in sig.get(Det.POWER_REGULATORS, []):
        vout = reg.get("estimated_vout")
        if vout and isinstance(vout, (int, float)):
            verified.append(f"{_lead(_md(reg['ref']))} → {_md(reg.get('output_rail',''))} at {vout:.2f}V")

    for finding in pc.get("findings", []):
        checks = finding.get("checks", {})
        if finding.get("protocol") == "i2c":
            pu = checks.get("pull_ups_present", {})
            if pu.get("status") == "pass":
                verified.append("I2C pull-ups present")
            rt = checks.get("rise_time", {})
            for ln in ("sda", "scl"):
                if ln in rt and rt[ln].get("valid_400khz"):
                    verified.append(f"I2C {ln.upper()} rise time {rt[ln]['rise_time_ns']}ns (fast mode OK)")

    if pcb:
        pcb_conn = pcb.get("connectivity", {})
        if pcb_conn.get("routing_complete"):
            verified.append(_routing_wording(pcb)[0])

    if spice:
        spice_pass = spice.get("summary", {}).get("pass", 0)
        if spice_pass > 0:
            verified.append(f"{spice_pass} SPICE subcircuit(s) confirmed")

    suppressed_total = 0
    if emc:
        emc_summary = emc.get("summary", {})
        emc_score = emc_summary.get("emc_risk_score", 0)
        # v1.4 EMC emits summary.by_severity (was critical/high legacy keys).
        # _summary_counts() handles both shapes for forward + backward compat.
        emc_err, emc_warn, emc_total, emc_sup = _active_counts(emc)
        suppressed_total += emc_sup
        if emc_err > 0:
            findings.append(("critical", f"EMC: {emc_err} error-severity finding(s) — score {emc_score}/100", "emc"))
        if emc_warn > 0:
            findings.append(("warning", f"EMC: {emc_warn} warning-severity finding(s)", "emc"))
        if emc_total > 0 and emc_err == 0 and emc_warn == 0:
            if emc_sup:
                verified.append(f"EMC risk score {emc_score}/100 — no unsuppressed error/warning findings ({emc_sup} suppressed)")
            else:
                verified.append(f"EMC risk score {emc_score}/100 — no error/warning findings")

    if thermal:
        # Mirror the EMC append above so thermal error/warning findings flow
        # into has-critical / findings-count. Without this, a thermal-only
        # error fixture rendered through the Action returns has_critical=False
        # because the rich-Markdown thermal section (_render_thermal_block)
        # runs AFTER counts are computed below.
        thermal_summary = thermal.get("summary", {})
        th_score_pre = thermal_summary.get("thermal_score", 0)
        th_err_pre, th_warn_pre, th_total_pre, th_sup = _active_counts(thermal)
        suppressed_total += th_sup
        if th_err_pre > 0:
            findings.append(("critical", f"Thermal: {th_err_pre} error-severity finding(s) — score {_score_text(th_score_pre)}", "thermal"))
        if th_warn_pre > 0:
            findings.append(("warning", f"Thermal: {th_warn_pre} warning-severity finding(s)", "thermal"))
        if (th_total_pre > 0 and th_err_pre == 0 and th_warn_pre == 0
                and th_score_pre is not None):
            if th_sup:
                verified.append(f"Thermal score {th_score_pre}/100 — no unsuppressed error/warning findings ({th_sup} suppressed)")
            else:
                verified.append(f"Thermal score {th_score_pre}/100 — no error/warning findings")

    # Filter after every analyzer has appended its rows, then count the filtered table.
    if severity == "critical":
        findings = [f for f in findings if f[0] == "critical"]
    elif severity == "warning":
        findings = [f for f in findings if f[0] in ("critical", "warning")]

    # Count findings AFTER all append paths so EMC/thermal/voltage-derating/
    # protocol entries flow into has-critical / findings-count.
    critical_count = sum(1 for s, _, _ in findings if s == "critical")
    warning_count = sum(1 for s, _, _ in findings if s == "warning")

    # === Summary bar ===
    parts = []
    if critical_count:
        parts.append(f"{critical_count} critical")
    if warning_count:
        parts.append(f"{warning_count} warning{'s' if warning_count != 1 else ''}")
    parts.append(f"{len(verified)} verified")
    if suppressed_total:
        parts.append(f"{suppressed_total} suppressed")
    if run_url:
        parts.append(f"[**Full report →**]({run_url})")
    L.append(f"> {' · '.join(parts)}")
    L.append("")

    # === Findings ===
    if findings:
        L.append("### Findings")
        L.append("")
        L.append("| | Issue | Source |")
        L.append("|---|---|---|")
        for sev, detail, source in sorted(findings, key=lambda x: (0 if x[0] == "critical" else 1)):
            icon = "🔴" if sev == "critical" else "⚠️"
            L.append(f"| {icon} | {_md(detail)} | {_md(source)} |")
        L.append("")

    # === Power ===
    regs = sig.get(Det.POWER_REGULATORS, [])
    sleep = sch.get("sleep_current_audit") if sch else None
    if regs:
        L.append("### Power")
        L.append("")
        for reg in regs:
            vout = reg.get("estimated_vout")
            vout_str = f"→ {vout:.2f}V" if isinstance(vout, (int, float)) else ""
            topo = reg.get("topology", "")
            L.append(f"- **{_md(reg['ref'])}** ({_md(reg.get('value',''))}) {_md(topo)} "
                     f"{_md(reg.get('input_rail',''))} {vout_str} on {_md(reg.get('output_rail',''))}")
            # Output caps
            out_caps = reg.get("output_capacitors", [])
            if out_caps:
                total_uf = sum(c.get("farads", 0) for c in out_caps) * 1e6
                L.append(f"  - Output caps: {total_uf:.1f}µF ({len(out_caps)} caps)")
        if sleep:
            total, always_on = sleep.get("realistic_total_uA"), sleep.get("total_estimated_sleep_uA")
            if isinstance(total, (int, float)) and isinstance(always_on, (int, float)):
                L.append(f"- Sleep current: {total:.0f}µA in sleep, {always_on:.0f}µA of it always on (estimated)")
        L.append("")

    # === Buses & Protocols ===
    buses = sch.get("design_analysis", {}).get("bus_analysis", {}) if sch else {}
    has_bus_content = any(buses.get(k) for k in ("i2c", "spi", "uart", "can")) or pc.get("findings")
    if has_bus_content:
        L.append("### Buses & Protocols")
        L.append("")
        seen_proto = set()
        for finding in pc.get("findings", []):
            proto = finding["protocol"].upper()
            issues = finding.get("issues", []) or []
            checks = finding.get("checks", {})
            devices = finding.get("devices", [])
            dev_names = _device_names(devices, 4)
            dev_str = f" ({_md(', '.join(dev_names))})" if dev_names else ""

            if proto == "I2C" and checks:
                detail_key = f"I2C:{finding.get('sda_net','')}"
                if detail_key in seen_proto:
                    continue
                seen_proto.add(detail_key)
                pu = checks.get("pull_ups_present", {})
                rt = checks.get("rise_time", {})
                parts = []
                if pu.get("status") == "fail":
                    parts.append("pull-ups missing")
                elif pu.get("status") == "pass":
                    # Show pull-up value if available
                    pv = checks.get("pull_up_value", {})
                    for ln in ("sda", "scl"):
                        if ln in pv:
                            parts.append(f"{_md(pv[ln].get('ref',''))}={_md(pv[ln].get('ohms',''))}Ω")
                for ln in ("sda", "scl"):
                    if ln in rt:
                        tr = rt[ln]
                        parts.append(f"{ln.upper()} t_r={tr['rise_time_ns']}ns")
                L.append(f"- **I2C**{dev_str}: {', '.join(parts)}")
            else:
                issue_key = f"{proto}:{';'.join(sorted(issues))}"
                if issue_key in seen_proto:
                    continue
                seen_proto.add(issue_key)
                if issues:
                    L.append(f"- **{_md(proto)}**{dev_str}: {_md(issues[0])}")
                else:
                    L.append(f"- **{_md(proto)}**{dev_str}: OK")

        # Add buses that had no protocol compliance findings
        for bus_type in ("spi", "can"):
            if buses.get(bus_type) and bus_type.upper() not in [f["protocol"].upper() for f in pc.get("findings", [])]:
                count = len(buses[bus_type])
                L.append(f"- **{bus_type.upper()}**: {count} signal(s) detected")
        L.append("")

    # === Component Health ===
    if sch and sch.get("statistics", {}).get("missing_mpn"):
        L.append("### Component Health")
        L.append("")
        if sch:
            stats = sch.get("statistics", {})
            missing = stats.get("missing_mpn", [])
            total = stats.get("total_components", 0)
            if total > 0:
                with_mpn = total - len(missing)
                pct = with_mpn / total * 100
                L.append(f"- MPN coverage: {with_mpn}/{total} ({pct:.0f}%)")
        L.append("")

    # === Signal Analysis (compact) ===
    sig_items = []
    for key, label in [(Det.VOLTAGE_DIVIDERS, "divider"), (Det.RC_FILTERS, "RC filter"),
                       (Det.LC_FILTERS, "LC filter"), (Det.OPAMP_CIRCUITS, "opamp"),
                       (Det.TRANSISTOR_CIRCUITS, "transistor"), (Det.PROTECTION_DEVICES, "protection"),
                       (Det.CRYSTAL_CIRCUITS, "crystal"), (Det.CURRENT_SENSE, "current sense")]:
        items = sig.get(key, [])
        if items:
            sig_items.append(f"{len(items)} {label}{'s' if len(items) > 1 else ''}")
    if sig_items and not regs:  # Don't repeat if power section already shown
        L.append("### Signal Analysis")
        L.append("")
        L.append(f"{', '.join(sig_items)}")
        L.append("")
    elif sig_items:
        # Add non-power detections as a compact line
        non_power = [s for s in sig_items]
        if non_power:
            L.append(f"**Detected:** {', '.join(non_power)}")
            L.append("")

    # === Opamp warnings (if any) ===
    opamps = sig.get(Det.OPAMP_CIRCUITS, [])
    opamp_warnings = [(oa["reference"], w) for oa in opamps for w in oa.get("warnings", [])]
    unused_channels = [(oa["reference"], oa["unused_channels"]) for oa in opamps if oa.get("unused_channels")]
    if opamp_warnings or unused_channels:
        L.append("### Op-Amp Checks")
        L.append("")
        for ref, warning in opamp_warnings:
            L.append(f"- {_lead(_md(ref))}: {_md(warning)}")
        for ref, channels in unused_channels:
            L.append(f"- {_lead(_md(ref))}: unused channel(s) {_md(channels)}")
        L.append("")

    # === PCB (dense one-liner) ===
    if pcb:
        dfm = pcb.get("dfm_summary", {})
        metrics = dfm.get("metrics", {})
        w = metrics.get("board_width_mm", "?")
        h = metrics.get("board_height_mm", "?")
        all_layers = pcb.get("layers", [])
        signal_layers = sum(1 for l in all_layers if l.get("type") == "signal")
        fp_count = len(pcb.get("footprints", []))
        track_count = pcb.get("tracks", {}).get("segment_count", 0)
        via_count = pcb.get("vias", {}).get("count", 0)
        tier = dfm.get("dfm_tier", "?")
        pcb_conn = pcb.get("connectivity", {})
        routing = _routing_wording(pcb)[1] if pcb_conn.get("routing_complete") else f"{pcb_conn.get('unrouted_count', '?')} unrouted"

        L.append("### PCB")
        L.append("")
        L.append(f"{w} × {h}mm · {signal_layers} layers · {fp_count} footprints · "
                 f"{track_count} tracks · {via_count} vias · DFM: {_md(tier)} · Routing: {routing}")
        L.append("")

        # Thermal pad warnings
        tpv = pcb.get("thermal_pad_vias", [])
        insufficient = [t for t in tpv if t.get("adequacy") == "insufficient"]
        if insufficient:
            for t in insufficient[:3]:
                L.append(f"- ⚠️ {_md(t.get('reference',''))} ({_md(t.get('value',''))}) thermal vias: "
                         f"{t.get('via_count',0)} — insufficient")
            L.append("")

    # === SPICE (one-liner unless failures) ===
    if spice:
        summary = spice.get("summary", {})
        total = summary.get("total", 0)
        passed = summary.get("pass", 0)
        warn = summary.get("warn", 0)
        fail = summary.get("fail", 0)
        skip = summary.get("skip", 0)
        info = summary.get("info", 0)

        L.append("### SPICE")
        L.append("")
        L.append(f"{total} subcircuits — **{passed} pass**, {warn} warn, {fail} fail, "
                 f"{skip} skip, {info} info")

        # Show failures and warnings
        for r in spice.get("simulation_results", []):
            if r.get("status") == "fail":
                comps = _md(", ".join(r.get("components", [])))
                L.append(f"- 🔴 FAIL: {_md(r.get('subcircuit_type',''))} ({comps})")
            elif r.get("status") == "warn":
                comps = _md(", ".join(r.get("components", [])))
                note = _md(r.get("note", ""))
                L.append(f"- ⚠️ {_md(r.get('subcircuit_type',''))} ({comps}): {note}")
        L.append("")

    # === EMC (one-liner summary + error-severity findings) ===
    if emc:

        L.append("### EMC")
        L.append("")
        # Shared one-liner — keeps compact + full report paths in lockstep.
        L.append(_emc_one_liner(emc, include_suppressed=True))

        for f in emc.get("findings", []):
            if f.get("suppressed"):
                continue
            sev = f.get("severity", "")
            # v1.4 collapsed CRITICAL+HIGH into "error". Surface error-severity
            # EMC findings in the rich report; legacy uppercase normalizes too.
            if normalize_severity(sev) == "error":
                rule = f.get("rule_id", "")
                title = summary_or_title(f)
                L.append(f"- {_sev_icon(sev)} {_md(rule)}: {_md(title)}")
        L.append("")

    # === Thermal Analysis ===
    # Shared helper — keeps compact + full report paths in lockstep.
    L.extend(_render_thermal_block(thermal, heading_level=3))

    # === Missing Information ===
    mi_lines = _render_missing_info(sch, thermal)
    if mi_lines:
        L.extend(mi_lines)

    # === Trust / Evidence ===
    trust_lines = _render_trust_evidence(sch, pcb, emc, thermal)
    if trust_lines:
        L.extend(trust_lines)

    # === Verified (collapsible, at bottom) ===
    if verified:
        L.append(f"<details><summary>Verified ({len(verified)} checks passed)</summary>")
        L.append("")
        for v in verified:
            L.append(f"- {v}")
        L.append("")
        L.append("</details>")
        L.append("")

    # === Footer ===
    L.append("---")
    if run_url:
        L.append(f"*[kicad-happy](https://github.com/aklofas/kicad-happy)* · **[Full report →]({run_url})**")
    else:
        L.append("*Generated by [kicad-happy](https://github.com/aklofas/kicad-happy)*")
    L.append("<!-- kicad-happy-review -->")

    report = "\n".join(L)
    summary_data = {
        "findings_count": critical_count + warning_count,
        "critical_count": critical_count,
        "warning_count": warning_count,
        "verified_count": len(verified),
        "has_critical": critical_count > 0,
        "has_schematic": sch is not None,
        "has_pcb": pcb is not None,
        "has_spice": spice is not None,
        "has_emc": emc is not None,
        "failed_analyzers": sorted(failed or []),
    }

    return report, summary_data


# ---------------------------------------------------------------------------
# Full Report (Step Summary)
# ---------------------------------------------------------------------------

def format_full_report(schematic_path, pcb_path, spice_path, emc_path,
                       derating_profile, thermal_path=None, failed=None):
    """Generate the full step summary — no JSON dumps, all human-readable."""
    sch = _load_json(schematic_path)
    pcb = _load_json(pcb_path)
    spice = _load_json(spice_path)
    emc = _load_json(emc_path)
    thermal = _load_json(thermal_path)

    L = []
    a = L.append

    stats = sch.get("statistics", {}) if sch else {}
    sig = _group_findings(sch)

    # === Header ===
    a("# Design Review — Full Report")
    a("")
    if failed:
        a(_incomplete_banner(failed))
        a("")
    if sch:
        filename = _source_name(sch)
        rails = stats.get("power_rails", [])
        a(f"**{_md(filename)}** — {stats.get('total_components', 0)} components "
          f"({stats.get('unique_parts', 0)} unique), {stats.get('total_nets', 0)} nets, "
          f"{stats.get('total_no_connects', 0)} no-connects")
        if rails:
            a(f"")
            a(f"Power rails: {_md(', '.join(_extract_rail_names(rails)))}")
        a("")

    # === Critical Findings ===
    all_issues = []
    pc = sch.get("protocol_compliance", {}) if sch else {}

    for sev, summary in _derating_findings(sch):
        all_issues.append((sev, summary, "Voltage Derating"))

    for _protocol, issue_text in _protocol_issues(pc):
        all_issues.append(("warning", issue_text, "Protocol Compliance"))

    a("## Critical Findings")
    a("")
    if all_issues:
        a("| Severity | Issue | Section |")
        a("|----------|-------|---------|")
        for sev, detail, section in sorted(all_issues, key=lambda x: (0 if x[0] == "critical" else 1)):
            a(f"| {sev.upper()} | {_md(detail)} | {section} |")
    else:
        a("No critical or warning-level issues found.")
    a("")

    # === Component Summary ===
    a("## Component Summary")
    a("")
    type_counts = stats.get("component_types", {})
    if type_counts:
        a("| Type | Count |")
        a("|------|-------|")
        for t, c in sorted(type_counts.items(), key=lambda x: -x[1]):
            a(f"| {_md(t)} | {c} |")
        a("")
    missing = stats.get("missing_mpn", [])
    total = stats.get("total_components", 0)
    if total > 0:
        with_mpn = total - len(missing)
        a(f"**Sourcing:** {with_mpn}/{total} components have MPNs ({with_mpn/total*100:.0f}%)")
        if missing:
            a("")
            a(f"<details><summary>Missing MPNs ({len(missing)})</summary>")
            a("")
            a(_lead(_md(", ".join(missing))))
            a("")
            a("</details>")
    a("")

    # === Signal Analysis Review ===
    if sig:
        a("## Signal Analysis Review")
        a("")

        # Power Regulators
        regs = sig.get(Det.POWER_REGULATORS, [])
        if regs:
            a("### Power Regulators")
            a("")
            a("| Ref | Value | Topology | Input | Output | Vout | Vref Source |")
            a("|-----|-------|----------|-------|--------|------|-------------|")
            for r in regs:
                vout = r.get("estimated_vout")
                vout_str = f"{float(vout):.2f}V" if isinstance(vout, (int, float)) else "—"
                a(f"| {_md(r.get('ref',''))} | {_md(r.get('value',''))} | {_md(r.get('topology',''))} "
                  f"| {_md(r.get('input_rail',''))} | {_md(r.get('output_rail',''))} "
                  f"| {vout_str} | {_md(r.get('vref_source',''))} |")
            a("")

        # Voltage Dividers
        dividers = sig.get(Det.VOLTAGE_DIVIDERS, [])
        if dividers:
            a("### Voltage Dividers")
            a("")
            for d in dividers:
                ratio = d.get('ratio')
                vout = d.get('vout_V')
                ratio_str = f"{float(ratio):.3f}" if isinstance(ratio, (int, float)) else str(ratio)
                vout_str = f", Vout={float(vout):.2f}V" if isinstance(vout, (int, float)) else ""
                a(f"- {_lead(_md(_ref(d.get('r_top'))))} / {_md(_ref(d.get('r_bottom')))}: "
                  f"ratio={ratio_str}{vout_str}")
            a("")

        # Filters
        for ftype, fname in [(Det.RC_FILTERS, "RC Filters"), (Det.LC_FILTERS, "LC Filters")]:
            filters = sig.get(ftype, [])
            if filters:
                a(f"### {fname}")
                a("")
                for f in filters:
                    first = f.get("resistor") if ftype == Det.RC_FILTERS else f.get("inductor")
                    cap = f.get("capacitor")
                    caps = (cap.get("parallel_caps") if isinstance(cap, dict) else None) or [_ref(cap)]
                    comps = _md(f"{_ref(first)} + {', '.join(caps)}")
                    fc = f.get("cutoff_hz") or f.get("resonant_hz")
                    if isinstance(fc, (int, float)) and fc:
                        fc_str = f"{fc:.0f} Hz" if fc < 1000 else f"{fc/1000:.1f} kHz"
                    else:
                        fc_str = "—"
                    kind = f" ({_md(f['type'])})" if f.get("type") else ""
                    a(f"- {_lead(comps)}: fc = {fc_str}{kind}")
                a("")

        # Opamps
        opamps = sig.get(Det.OPAMP_CIRCUITS, [])
        if opamps:
            a("### Op-Amp Circuits")
            a("")
            for oa in opamps:
                gain = oa.get("gain")
                gain_db = oa.get("gain_dB")
                if isinstance(gain, (int, float)) and isinstance(gain_db, (int, float)):
                    gain_str = f"gain={float(gain):.1f} ({float(gain_db):.1f}dB)"
                elif gain:
                    gain_str = f"gain={gain}"
                else:
                    gain_str = ""
                a(f"- **{_md(oa['reference'])}** ({_md(oa.get('value',''))}) — {_md(oa['configuration'])} {_md(gain_str)}")
                for w in oa.get("warnings", []):
                    a(f"  - {_lead(_md(w))}")
                if oa.get("unused_channels"):
                    a(f"  - Unused channels: {_md(oa['unused_channels'])} ({_md(oa.get('unused_channel_status',''))})")
            a("")

        # Protection
        protection = sig.get(Det.PROTECTION_DEVICES, [])
        if protection:
            a("### Protection Devices")
            a("")
            a("| Ref | Value | Type | Protected Net |")
            a("|-----|-------|------|---------------|")
            for p in protection:
                a(f"| {_md(p.get('ref',''))} | {_md(p.get('value',''))} | {_md(p.get('type',''))} | {_md(p.get('protected_net',''))} |")
            a("")

        # Transistors
        transistors = sig.get(Det.TRANSISTOR_CIRCUITS, [])
        if transistors:
            a("### Transistor Circuits")
            a("")
            for t in transistors:
                a(f"- **{_md(t.get('reference',''))}** ({_md(t.get('value',''))}) — {_md(t.get('type',''))}, "
                  f"load: {_md(t.get('load_classification', t.get('load_type', '')))}")
            a("")

        # Crystals
        crystals = sig.get(Det.CRYSTAL_CIRCUITS, [])
        if crystals:
            a("### Crystal Circuits")
            a("")
            for c in crystals:
                caps = c.get("load_caps", [])
                cap_str = ", ".join(f"{_md(lc.get('ref',''))}={_md(lc.get('value',''))}" for lc in caps) if caps else "none detected"
                a(f"- {_lead(_md(c.get('reference','')))} ({_md(c.get('value',''))}) — load caps: {cap_str}")
            a("")

        # Decoupling
        decoupling = sig.get(Det.DECOUPLING, [])
        if decoupling:
            a("### Decoupling Analysis")
            a("")
            a("| Rail | Caps | Total µF |")
            a("|------|------|----------|")
            for d in decoupling:
                total_uf = d.get('total_capacitance_uF', 0)
                uf_str = f"{float(total_uf):.1f}" if isinstance(total_uf, (int, float)) else _md(total_uf)
                a(f"| {_md(d.get('rail',''))} | {d.get('cap_count',0)} | {uf_str} |")
            a("")

        # SPICE
        if spice:
            a("### Simulation Verification")
            a("")
            summary = spice.get("summary", {})
            a(f"{summary.get('total',0)} subcircuits verified: "
              f"{summary.get('pass',0)} pass, {summary.get('warn',0)} warn, "
              f"{summary.get('fail',0)} fail, {summary.get('skip',0)} skip, "
              f"{summary.get('info',0)} info")
            a("")
            results = spice.get("simulation_results", [])
            if results:
                a("| Type | Components | Status |")
                a("|------|-----------|--------|")
                for r in results:
                    comps = _md(", ".join(r.get("components", [])))
                    a(f"| {_md(r.get('subcircuit_type',''))} | {comps} | {_md(r.get('status',''))} |")
                a("")

    # EMC Pre-Compliance — top-level section so it renders for emc-only
    # invocations too (sibling to Power Analysis / Thermal Analysis below,
    # not nested under "if sig:" Signal Analysis Review).
    if emc:
        a("## EMC Pre-Compliance")
        a("")
        # Shared one-liner — keeps compact + full report paths in lockstep.
        # The full report omits the suppressed count inline.
        a(_emc_one_liner(emc, include_suppressed=False))
        a("")
        emc_findings = emc.get("findings", [])
        actionable = [f for f in emc_findings
                      if normalize_severity(f.get("severity")) in ("error", "warning")
                      and not f.get("suppressed")]
        if actionable:
            a("| Severity | Rule | Finding |")
            a("|----------|------|---------|")
            for f in actionable[:15]:
                a(f"| {_md(f.get('severity',''))} | {_md(f.get('rule_id',''))} | {_md(summary_or_title(f))} |")
            a("")

        # Test plan highlights
        tp = emc.get("test_plan", {})
        bands = tp.get("frequency_bands", [])
        high_risk = [b for b in bands if b.get("risk_level") in ("high", "medium") and b.get("source_count", 0) > 0]
        if high_risk:
            a("**Pre-compliance focus bands:**")
            for b in high_risk[:3]:
                a(f"- {_lead(_md(b['band']))}: {b['source_count']} emission source(s) ({_md(b['risk_level'])} risk)")
            a("")

    # === Power Analysis ===
    has_power = False

    vd_all = [f for f in (sch.get("findings", []) if sch else [])
              if f.get("detector") == "analyze_voltage_derating"]
    if vd_all:
        a("## Power Analysis")
        a("")
        has_power = True
        a("### Voltage Derating")
        a("")
        a("| Rule | Severity | Finding |")
        a("|------|----------|---------|")
        for f in vd_all:
            a(f"| {_md(f.get('rule_id',''))} | {_md(f.get('severity',''))} | {_md(f.get('summary',''))} |")
        a("")

    # Sleep current
    sleep = sch.get("sleep_current_audit") if sch else None
    if sleep and sleep.get("rails"):
        if not has_power:
            a("## Power Analysis")
            a("")
            has_power = True
        a("### Sleep Current")
        a("")
        a("| Rail | Component | Type | If conducting (µA) | In sleep (µA) | State in sleep |")
        a("|------|-----------|------|--------------------|---------------|----------------|")
        for rail_name, rail_data in sleep.get("rails", {}).items():
            for path in rail_data.get("current_paths", []):
                a(f"| {_md(rail_name)} | {_md(path.get('ref',''))} ({_md(path.get('value',''))}) "
                  f"| {_md(path.get('type',''))} | {path.get('current_uA','')} | {path.get('realistic_uA','')} "
                  f"| {_md(path.get('likely_state',''))} |")
        # The "In sleep" column adds up to the realistic total; the always-on one leaves out the pull-ups
        total, always_on = sleep.get("realistic_total_uA"), sleep.get("total_estimated_sleep_uA")
        if isinstance(total, (int, float)) and isinstance(always_on, (int, float)):
            a("")
            a(f"**Total in sleep: {total:.0f}µA** (always on: {always_on:.0f}µA; "
              f"pull-ups, if their signals are driven low: {total - always_on:.0f}µA)")
        a("")

    # Inrush
    inrush = sch.get("inrush_analysis") if sch else None
    if inrush and inrush.get("rails"):
        if not has_power:
            a("## Power Analysis")
            a("")
            has_power = True
        a("### Inrush Analysis")
        a("")
        a("| Regulator | Output Rail | Output Caps (µF) | Est. Inrush (A) | Soft-start (ms) |")
        a("|-----------|------------|-------------------|-----------------|-----------------|")
        for rail in inrush["rails"]:
            total_uf = rail.get("total_output_capacitance_uF", 0)
            inrush_a = rail.get("estimated_inrush_A", 0)
            ss = rail.get("assumed_soft_start_ms", "")
            a(f"| {_md(rail.get('regulator',''))} | {_md(rail.get('output_rail',''))} "
              f"| {_safe_float(total_uf)} | {_safe_float(inrush_a, '.3f')} | {_md(ss)} |")
        a("")

    # === Design Analysis ===
    if sch:
        da = sch.get("design_analysis", {})
        has_da = False

        # Bus Topology
        buses = da.get("bus_analysis", {})
        if any(buses.get(k) for k in ("i2c", "spi", "uart", "can")):
            a("## Design Analysis")
            a("")
            has_da = True
            a("### Bus Topology")
            a("")
            for bus_type in ("i2c", "spi", "uart", "can"):
                entries = buses.get(bus_type, [])
                if entries:
                    a(f"- **{bus_type.upper()}**: {len(entries)} signal(s)")
            a("")

        # Protocol Compliance
        if pc.get("findings"):
            if not has_da:
                a("## Design Analysis")
                a("")
                has_da = True
            a("### Protocol Compliance")
            a("")
            for finding in pc["findings"]:
                proto = finding["protocol"].upper()
                issues = finding.get("issues", []) or []
                checks = finding.get("checks", {})
                devices = finding.get("devices", [])
                dev_names = _device_names(devices)
                dev_str = f" ({_md(', '.join(dev_names))})" if dev_names else ""
                a(f"**{_md(proto)}**{dev_str}")
                for check_name, check_data in checks.items():
                    if isinstance(check_data, dict) and "status" in check_data:
                        a(f"- {_lead(_md(check_name))}: **{_md(check_data['status'])}**")
                for issue in issues:
                    a(f"- {_lead(_md(issue))}")
                a("")

        # Cross-domain
        xd = da.get("cross_domain_signals", [])
        if xd:
            if not has_da:
                a("## Design Analysis")
                a("")
                has_da = True
            a("### Cross-Domain Signals")
            a("")
            for s in xd[:10]:
                a(f"- {_lead(_md(s.get('net','')))} crosses {_md(', '.join(s.get('power_domains', [])))}")
            if len(xd) > 10:
                a(f"- ... and {len(xd) - 10} more")
            a("")

    # === IC Pin Analysis ===
    if sch:
        ic_pins = sch.get("ic_pin_analysis", [])
        if ic_pins:
            a("## Analyzer Verification")
            a("")
            a("### IC Pin Analysis")
            a("")
            a("| Ref | Value | Pins | Unconnected | Decoupling |")
            a("|-----|-------|------|-------------|------------|")
            for ic in ic_pins:
                decaps = ic.get("decoupling_caps_by_rail", {})
                decap_str = ", ".join(f"{_md(rail)}: {len(caps)}" for rail, caps in decaps.items()) if decaps else "—"
                a(f"| {_md(ic.get('reference',''))} | {_md(ic.get('value',''))} "
                  f"| {ic.get('total_pins',0)} | {ic.get('unconnected_pins',0)} | {decap_str} |")
            a("")

    # === PCB Layout ===
    if pcb:
        a("## PCB Layout Analysis")
        a("")
        dfm = pcb.get("dfm_summary", {})
        metrics = dfm.get("metrics", {})
        all_layers = pcb.get("layers", [])
        signal_layers = sum(1 for l in all_layers if l.get("type") == "signal")
        pcb_conn = pcb.get("connectivity", {})

        a("### Board Overview")
        a("")
        a(f"| Metric | Value |")
        a(f"|--------|-------|")
        a(f"| Dimensions | {metrics.get('board_width_mm','?')} × {metrics.get('board_height_mm','?')} mm |")
        a(f"| Layers | {signal_layers} |")
        a(f"| Footprints | {len(pcb.get('footprints', []))} |")
        a(f"| Tracks | {pcb.get('tracks',{}).get('segment_count',0)} |")
        a(f"| Vias | {pcb.get('vias',{}).get('count',0)} |")
        a(f"| DFM tier | {_md(dfm.get('dfm_tier','?'))} |")
        if pcb_conn.get("routing_complete"):
            a(f"| Routing | {_routing_wording(pcb)[2]} |")
        elif pcb_conn.get("unrouted_count", 0) > 0:
            a(f"| Routing | **{pcb_conn['unrouted_count']} unrouted** |")
        a(f"| Min track | {metrics.get('min_track_width_mm','?')} mm |")
        a(f"| Min spacing | {metrics.get('approx_min_spacing_mm','?')} mm |")
        a(f"| Min drill | {metrics.get('min_drill_mm','?')} mm |")
        a(f"| Min annular ring | {metrics.get('min_annular_ring_mm','?')} mm |")
        a(f"| DFM violations | {dfm.get('violation_count',0)} |")
        a("")

        # Thermal pad vias
        tpv = pcb.get("thermal_pad_vias", [])
        if tpv:
            a("### Thermal Pad Vias")
            a("")
            a("| Component | Value | Via Count | Adequacy |")
            a("|-----------|-------|-----------|----------|")
            for t in tpv:
                a(f"| {_md(t.get('reference',''))} | {_md(t.get('value',''))} "
                  f"| {t.get('via_count',0)} | {_md(t.get('adequacy',''))} |")
            a("")

    # === Thermal Analysis ===
    # Shared helper — keeps compact + full report paths in lockstep.
    L.extend(_render_thermal_block(thermal, heading_level=2))

    a("---")
    a("*Generated by [kicad-happy](https://github.com/aklofas/kicad-happy)*")

    return "\n".join(L)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Format kicad-happy analysis as markdown")
    parser.add_argument("--schematic", help="Path to schematic analysis JSON")
    parser.add_argument("--pcb", help="Path to PCB analysis JSON")
    parser.add_argument("--spice", help="Path to SPICE simulation JSON")
    parser.add_argument("--emc", help="Path to EMC analysis JSON")
    parser.add_argument("--diff", action="append", help="Path to diff analysis JSON (from diff_analysis.py); repeat for each diff")
    parser.add_argument("--thermal", help="Path to thermal analysis JSON (from analyze_thermal.py)")
    parser.add_argument("--failed", action="append", choices=["schematic", "pcb"],
                        help="Primary analysis that failed; repeat per analyzer")
    parser.add_argument("--severity", default="all", help="Filter: all, warning, critical")
    parser.add_argument("--derating-profile", default="commercial")
    parser.add_argument("--run-url", help="GitHub Actions run URL for 'Full report' link")
    parser.add_argument("--output", required=True, help="Output markdown file path (PR comment)")
    parser.add_argument("--output-full", help="Output full report markdown (step summary)")
    parser.add_argument("--output-summary", help="Output summary JSON file path")
    args = parser.parse_args()
    severity = args.severity.strip().lower()
    if severity not in ("all", "warning", "critical"):
        print(f"Warning: unknown --severity {args.severity!r}; reporting all severities "
              "(expected all, warning or critical)", file=sys.stderr)
        severity = "all"

    report, summary = format_report(
        args.schematic, args.pcb, args.spice, args.emc,
        severity, args.derating_profile,
        run_url=args.run_url,
        diff_path=args.diff,
        thermal_path=args.thermal,
        failed=args.failed,
    )

    atomic_write_text(args.output, report, newline=None, follow_symlinks=False)

    if args.output_full:
        full = format_full_report(args.schematic, args.pcb, args.spice, args.emc,
                                   args.derating_profile, thermal_path=args.thermal, failed=args.failed)
        atomic_write_text(args.output_full, full, newline=None, follow_symlinks=False)
        print(f"Full report: {args.output_full} ({len(full)} chars)", file=sys.stderr)

    if args.output_summary:
        atomic_write_text(args.output_summary, json.dumps(summary, indent=2), newline=None,
                          follow_symlinks=False)

    print(f"Report: {args.output} ({len(report)} chars)", file=sys.stderr)
    print(f"Findings: {summary['critical_count']} critical, "
          f"{summary['warning_count']} warning, "
          f"{summary['verified_count']} verified", file=sys.stderr)


if __name__ == "__main__":
    main()
