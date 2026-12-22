"""Trust-gating helpers — per-field tri-state filtering of SpecValue lists.

Provides module-level
functions that let detectors filter list[SpecValue] data by the evidence
confidence level declared at extraction time.

Main functions:

    has_data(specs) -> bool
        True when specs is a non-empty list. Distinguishes 'field not
        extracted' (None or []) from 'field populated with values'.

    best(specs, *, min_confidence) -> Optional[SpecValue]
        First SpecValue whose evidence.confidence meets min_confidence,
        or None. Returns None for missing (specs is None/[]) AND for
        below-gate (no value meets the gate) — pair with has_data() to
        get the tri-state signal.

    best_for_design(specs, *, min_confidence, worst) -> Optional[SpecValue]
        The entry a design check reads from a multi-condition limit: the
        25 C DC one, else the worst case.

    trusted(specs, *, min_confidence) -> list[SpecValue]
        All SpecValues whose evidence.confidence meets min_confidence,
        in input order. Returns [] for missing and below-gate.

Consumer pattern:

    from datasheet_types import best, trusted, has_data

    # Tri-state detector gating:
    specs = ds.regulator.vin_range
    if not has_data(specs):
        return                                # Field missing — skip.
    passing = trusted(specs, min_confidence="medium")
    if not passing:
        return emit(..., confidence="low")   # Below-gate — reduce finding confidence.
    use(passing[0])                          # Gate passed.

min_confidence is keyword-only and REQUIRED — detectors must declare
their trust level. Pass 'low' explicitly to accept any value.

No module-level state. Functions are pure. Thread-safe.
"""
from __future__ import annotations

import math
import re
from typing import Literal, Optional, TypeAlias

from .spec_value import SpecValue


ConfidenceLevel: TypeAlias = Literal["low", "medium", "high"]

# Internal order — consumers use the string literals, not these integers.
_CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}


def _check_min_confidence(min_confidence: str) -> int:
    """Validate + coerce min_confidence to its rank integer.

    Raises ValueError with a clear message on invalid input. Lets
    downstream callers skip isinstance/enum dance and just use the rank.
    """
    try:
        return _CONFIDENCE_ORDER[min_confidence]
    except KeyError:
        raise ValueError(
            f"min_confidence must be 'low', 'medium', or 'high'; got {min_confidence!r}"
        ) from None


def has_data(specs: Optional[list[SpecValue]]) -> bool:
    """True when specs is a non-empty list of SpecValues.

    False for None (field not extracted) AND for [] (extraction
    produced no values). Does not inspect evidence confidence — pair
    with trusted() or best() for trust-level gating.
    """
    return bool(specs)


def best(
    specs: Optional[list[SpecValue]],
    *,
    min_confidence: ConfidenceLevel,
) -> Optional[SpecValue]:
    """Return the first SpecValue meeting min_confidence, or None.

    First-match semantics preserve the extractor's intended ordering —
    the library does not re-rank by confidence, method, or any other
    field. Consumers that want custom ranking should call trusted()
    and sort the result themselves.

    Returns None when:
        - specs is None (field not extracted)
        - specs is [] (extraction produced no values)
        - no SpecValue in specs meets min_confidence

    Raises ValueError when min_confidence is not one of
    {'low', 'medium', 'high'}.
    """
    gate = _check_min_confidence(min_confidence)
    if not specs:
        return None
    for s in specs:
        if _CONFIDENCE_ORDER.get(s.evidence.confidence, -1) >= gate:
            return s
    return None


_TRANSIENT = re.compile(
    r"transient|pulse|surge|non-?repetitive|\bpeak\b|\bESD\b|\bHBM\b|\bCDM\b"
    r"|\bt[pw]?\s*[<\u2264]|\d\s*(?:ms|\u00b5s|\u03bcs|us|ns)\b", re.I)
_NUM = r"([-\u2212\u2013]?\+?\d+(?:\.\d+)?)"
# Degrees written as °C, ºC (ordinal sign) or ℃ (U+2103).
_TEMP = re.compile(
    _NUM + r"\s*(?:[\u00b0\u00ba]?\s*C|\u2103)?"
    r"(?:\s*(?:to|~|-|\u2013|\u2014)\s*" + _NUM + r")?\s*(?:[\u00b0\u00ba]?\s*C\b|\u2103)")


def condition_matches(condition) -> bool:
    """True when a SpecValue condition describes a DC limit at room temperature:
    it is empty or names no transient, and every temperature it gives is 25 C
    or a range containing it."""
    if not isinstance(condition, str) or not condition.strip():
        return True
    if _TRANSIENT.search(condition):
        return False
    temps = [float(t.replace("\u2212", "-").replace("\u2013", "-"))
             for pair in _TEMP.findall(condition) for t in pair if t]
    if not temps:
        return True
    if len(temps) == 1:
        return temps[0] == 25
    return min(temps) <= 25 <= max(temps)


def best_for_design(
    specs: Optional[list[SpecValue]],
    *,
    min_confidence: ConfidenceLevel,
    worst: Literal["max", "min"],
) -> Optional[SpecValue]:
    """The SpecValue a design check reads from a multi-condition limit.

    Among the entries meeting min_confidence that give the ``worst`` bound as a
    finite number: the first whose condition is a DC limit at 25 C
    (condition_matches), else the lowest ``max`` (worst="max") or the highest
    ``min`` (worst="min"), the first of equals. When no entry gives that bound,
    the first entry, as best().
    """
    passing = trusted(specs, min_confidence=min_confidence)
    bounded = [s for s in passing if finite_score(getattr(s, worst)) is not None]
    if not bounded:
        return passing[0] if passing else None
    for s in bounded:
        if condition_matches(s.condition):
            return s
    if worst == "max":
        return min(bounded, key=lambda s: s.max)
    return max(bounded, key=lambda s: s.min)


FACTS_MIN_SCORE = 60


def finite_score(value) -> Optional[float]:
    """Return ``value`` when it is a usable quality score, else None.

    A usable score is a finite int or float. A bool, NaN, an infinity, None or
    any other type is no score, so callers compare only real numbers against
    their threshold (``score is None or score < threshold`` means untrusted).
    The scale (0-10 or 0-100) is the caller's.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def facts_trusted(facts) -> bool:
    """True when a DatasheetFacts extraction is fit for detectors to use: quality
    score at least FACTS_MIN_SCORE (0-100) and the source PDF unchanged."""
    q = finite_score(facts.quality)
    return q is not None and q >= FACTS_MIN_SCORE and not getattr(facts, "stale", False)


def trusted(
    specs: Optional[list[SpecValue]],
    *,
    min_confidence: ConfidenceLevel,
) -> list[SpecValue]:
    """Return all SpecValues meeting min_confidence, in input order.

    Returns [] when:
        - specs is None
        - specs is []
        - no SpecValue in specs meets min_confidence

    Raises ValueError when min_confidence is not one of
    {'low', 'medium', 'high'}.
    """
    gate = _check_min_confidence(min_confidence)
    if not specs:
        return []
    return [s for s in specs if _CONFIDENCE_ORDER.get(s.evidence.confidence, -1) >= gate]
