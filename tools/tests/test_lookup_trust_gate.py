"""The datasheet-backed lookup checks (AM-001, OV-001, TJ-001, FT-001, PM-001, EX-001) read
only a current extraction scored at least 60, and a named supply domain falls back to the
part's VDD/VCC rating, never to another named domain's."""
import math, sys, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "datasheets"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "datasheets" / "scripts"))

import datasheet_verify  # noqa: E402
import lookup_detectors  # noqa: E402
from datasheet_types import Evidence, SpecValue  # noqa: E402
from datasheet_types.trust_gating import best_for_design  # noqa: E402

MPN = "PART-1"
UNTRUSTED = (dict(quality=90, stale=True), dict(quality=59, stale=False),
             dict(quality=None, stale=False), dict(quality=math.nan, stale=False))


def _sv(unit="V", **values):
    return SpecValue(unit=unit, evidence=Evidence(page=1, confidence="high", method="table"),
                     **values)


def _pin(**kw):
    fields = dict(numbers=["1"], name="P1", power_domain=None, type="power_in",
                  absolute_max=None, is_5v_tolerant=None, alt_functions=[])
    fields.update(kw)
    return SimpleNamespace(**fields)


def _facts(quality=90, stale=False, absolute_max=None, recommended_operating=None,
           thermal=None, pinout=(), regulator=None):
    base = SimpleNamespace(absolute_max=absolute_max or {}, pinout=list(pinout),
                           recommended_operating=recommended_operating or {},
                           thermal=thermal or {})
    return SimpleNamespace(quality=quality, stale=stale, base=base, regulator=regulator)


def _ctx(net, volts):
    return SimpleNamespace(
        components=[{"reference": "U1", "mpn": MPN}], pin_net={("U1", "1"): (net, None)},
        nets={}, comp_lookup={}, cache_dir="cache", diagnostics=[], source="test",
        rail_source_fields=lambda n: {}, is_ground=lambda n: False,
        get_two_pin_nets=lambda r: []), {net: volts}


def _run(detector, facts, *args, **kwargs):
    with patch.object(lookup_detectors, "get_facts", lambda *a, **k: facts):
        return detector(*args, **kwargs)


class _Family:
    """One detector family: the trusted extraction gives one finding, an untrusted one none."""

    def fire(self, **trust):
        raise NotImplementedError

    def test_trusted_extraction_gives_the_finding(self):
        self.assertEqual(len(self.fire(quality=90, stale=False)), 1)
        self.assertEqual(len(self.fire(quality=60, stale=False)), 1)

    def test_skips_a_stale_extraction(self):
        self.assertEqual(self.fire(quality=90, stale=True), [])

    def test_skips_a_low_or_missing_score(self):
        for trust in UNTRUSTED[1:]:
            with self.subTest(**trust):
                self.assertEqual(self.fire(**trust), [])


class AbsoluteMaxTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        facts = _facts(absolute_max={"VDD": [_sv(max=3.6)]},
                       pinout=[_pin(power_domain="VDD")], **trust)
        ctx, rails = _ctx("+5V", 5.0)
        return _run(lookup_detectors.detect_absolute_max_violations, facts, ctx, rails)


class RecommendedOperatingTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        facts = _facts(recommended_operating={"VDD": [_sv(min=1.8, max=3.6)]},
                       pinout=[_pin(power_domain="VDD")], **trust)
        ctx, rails = _ctx("+5V", 5.0)
        return _run(lookup_detectors.detect_vcc_outside_recommended, facts, ctx, rails)


class JunctionTemperatureTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        facts = _facts(thermal={"theta_ja": [_sv(unit="°C/W", typ=50.0)]},
                       absolute_max={"TJ": [_sv(unit="°C", max=100.0)]}, **trust)
        assessments = [{"ref": "U1", "mpn": MPN, "ambient_c": 25.0, "pdiss_w": 2.0}]
        return _run(lookup_detectors.detect_tj_exceeds_max, facts, assessments,
                    source="test", cache_dir="cache")


class FiveVoltTolerantTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        facts = _facts(pinout=[_pin(type="input", is_5v_tolerant=False)], **trust)
        ctx, rails = _ctx("SIG", 5.0)
        return _run(lookup_detectors.detect_5v_on_non_tolerant_pin, facts, ctx, rails)


class SignalTypeTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        af = SimpleNamespace(peripheral="SPI1", name="SPI1_MOSI")
        facts = _facts(pinout=[_pin(type="bidirectional", alt_functions=[af])], **trust)
        ctx, _ = _ctx("UART_TX", 3.3)
        return _run(lookup_detectors.detect_wrong_signal_type, facts, ctx)


class RequiredComponentsTest(_Family, unittest.TestCase):
    def fire(self, **trust):
        regulator = SimpleNamespace(cin_min=[_sv(unit="F", min=1e-5)], cout_min=None,
                                    inductor_range=None)
        facts = _facts(regulator=regulator, **trust)
        ctx, _ = _ctx("VIN", 12.0)
        regs = [{"ref": "U1", "mpn": MPN, "input_rail": "VIN", "output_rail": None}]
        return _run(lookup_detectors.detect_missing_required_components, facts, ctx, regs)


class SupplyDomainTest(unittest.TestCase):
    def _am(self, domain, block):
        facts = _facts(absolute_max=block, pinout=[_pin(power_domain=domain)])
        ctx, rails = _ctx("+5V", 5.0)
        return [f["absolute_max_v"] for f in
                _run(lookup_detectors.detect_absolute_max_violations, facts, ctx, rails)]

    def _ov(self, domain, block):
        facts = _facts(recommended_operating=block, pinout=[_pin(power_domain=domain)])
        ctx, rails = _ctx("+5V", 5.0)
        return len(_run(lookup_detectors.detect_vcc_outside_recommended, facts, ctx, rails))

    def test_specific_domain_does_not_borrow_another(self):
        self.assertEqual(self._am("VDDA", {"VDDIO": [_sv(max=3.6)]}), [])
        self.assertEqual(self._ov("VDDA", {"VDDIO": [_sv(min=1.6, max=3.6)]}), 0)

    def test_specific_domain_falls_back_to_the_part_supply(self):
        self.assertEqual(self._am("VDDA", {"VDD": [_sv(max=4.0)]}), [4.0])
        self.assertEqual(self._am("VBAT", {"VDD": [_sv(max=4.0)]}), [4.0])
        self.assertEqual(self._ov("VDDA", {"VDD": [_sv(min=2.0, max=3.6)]}), 1)

    def test_generic_domains_share_a_limit(self):
        self.assertEqual(self._am("VCC", {"VDD": [_sv(max=3.6)]}), [3.6])
        self.assertEqual(self._am("VDD", {"VCC": [_sv(max=3.6)]}), [3.6])

    def test_spelling_variants_of_one_domain_share_a_limit(self):
        self.assertEqual(self._am("VDDA", {"AVDD": [_sv(max=3.6)]}), [3.6])
        self.assertEqual(self._am("DVDD", {"VDDD": [_sv(max=3.6)]}), [3.6])
        self.assertEqual(self._am("VCC_dual_supply", {"VCC_single_supply": [_sv(max=3.6)]}),
                         [3.6])

    def test_own_domain_wins_over_the_part_supply(self):
        self.assertEqual(self._am("VDDA", {"VDD": [_sv(max=4.0)], "VDDA": [_sv(max=3.6)]}),
                         [3.6])


class LimitRowTest(unittest.TestCase):
    """A limit listed under several conditions is read at 25 C DC, else at its worst case.

    Rows are format-derived: each is one line of a datasheet limits table as an extraction
    stores it. A blank max or min is a cell the datasheet leaves empty, not a limit."""

    def _am(self, rows, rail_v, pin_rows=None):
        facts = _facts(absolute_max={"VDD": rows},
                       pinout=[_pin(power_domain="VDD", absolute_max=pin_rows)])
        ctx, rails = _ctx("RAIL", rail_v)
        return [f["absolute_max_v"] for f in
                _run(lookup_detectors.detect_absolute_max_violations, facts, ctx, rails)]

    def _ov(self, rows, rail_v):
        facts = _facts(recommended_operating={"VDD": rows}, pinout=[_pin(power_domain="VDD")])
        ctx, rails = _ctx("RAIL", rail_v)
        return [(f.get("recommended_min"), f.get("recommended_max")) for f in
                _run(lookup_detectors.detect_vcc_outside_recommended, facts, ctx, rails)]

    def _tj(self, rows):
        facts = _facts(thermal={"theta_ja": [_sv(unit="°C/W", typ=50.0)]}, absolute_max={"TJ": rows})
        assessments = [{"ref": "U1", "mpn": MPN, "ambient_c": 25.0, "pdiss_w": 2.2}]
        return [f["tj_max_c"] for f in _run(lookup_detectors.detect_tj_exceeds_max, facts,
                                            assessments, source="test", cache_dir="cache")]

    def _ex(self, rows):
        regulator = SimpleNamespace(cin_min=rows, cout_min=rows, inductor_range=None)
        ctx, _ = _ctx("VIN", 12.0)
        regs = [{"ref": "U1", "mpn": MPN, "input_rail": "VIN", "output_rail": "VOUT"}]
        return [f["spec_min"] for f in _run(lookup_detectors.detect_missing_required_components,
                                            _facts(regulator=regulator), ctx, regs)]

    def test_absolute_max_skips_a_transient_row(self):
        """Datasheet reading: 7 V for under 10 ms, 6 V continuous at 25 C, 5.5 V at 125 C."""
        rows = [_sv(max=7.0, condition="t < 10 ms transient"), _sv(max=6.0, condition="TA = 25 °C"),
                _sv(max=5.5, condition="TA = 125 °C")]
        self.assertEqual(self._am(rows, 6.5), [6.0])
        self.assertEqual(self._am(rows, 5.8), [])
        self.assertEqual(self._am([_sv(max=20.0)], 6.5, pin_rows=rows), [6.0])

    def test_absolute_max_reads_the_lowest_row_when_none_is_at_25c(self):
        """Datasheet reading: a pulse rating and a 125 C rating; the lower one is safe."""
        rows = [_sv(max=7.0, condition="t < 10 ms"), _sv(max=6.5, condition="TA = 125 °C")]
        self.assertEqual(self._am(rows, 6.8), [6.5])

    def test_a_current_rating_among_the_pin_rows_is_no_voltage_limit(self):
        """Datasheet reading: a pin's table gives 4.0 V and 25 mA; 3.3 V is inside it, 5 V is not."""
        for rows in ([_sv(max=4.0, condition="TJ = 125°C"), _sv(unit="A", max=0.025)],
                     [_sv(max=4.0, condition="DC, or t < 1 s overshoot"),
                      _sv(unit="A", max=0.025, condition="peak")],
                     [_sv(unit="A", max=0.025), _sv(max=4.0)]):
            with self.subTest(rows=[(r.unit, r.condition) for r in rows]):
                self.assertEqual(self._am([], 3.3, pin_rows=rows), [])
                self.assertEqual(self._am([], 5.0, pin_rows=rows), [4.0])

    def test_a_pin_with_only_a_current_rating_has_no_voltage_limit(self):
        """Datasheet reading: 25 mA into the pin says nothing about its voltage; the part's
        supply rating still does."""
        rows = [_sv(unit="A", max=0.025)]
        self.assertEqual(self._am([], 3.3, pin_rows=rows), [])
        self.assertEqual(self._am([_sv(max=4.0)], 5.0, pin_rows=rows), [4.0])

    def test_a_pin_rating_without_a_unit_is_read_as_volts(self):
        """Oracle: datasheet_verify, which reads the same list in the same run."""
        for unit, expect in ((None, [3.0]), ("", [3.0]), ("V", [3.0]), ("A", []), ("v", []), ("Volts", [])):
            with self.subTest(unit=unit):
                self.assertEqual(self._am([], 3.3, pin_rows=[_sv(unit=unit, max=3.0)]), expect)
                picked = datasheet_verify._pick_spec_max([{"unit": unit, "max": 3.0}], voltage_only=True)
                self.assertEqual([] if picked is None else [picked], expect)

    def test_a_row_without_a_maximum_does_not_hide_the_limit(self):
        """Datasheet reading: 9 V is above the only maximum given; -0.3 V is the minimum."""
        rows = [_sv(max=7.0, condition="transient"), _sv(min=-0.3)]
        self.assertEqual(self._am(rows, 9.0), [7.0])
        self.assertEqual(self._am([_sv(min=-0.3), _sv(max=7.0)], 9.0), [7.0])

    def test_a_25c_row_that_gives_only_the_other_bound_is_passed_over(self):
        """Datasheet reading: at 25 C only a minimum; the maximum is on the 85 C line."""
        rows = [_sv(min=2.7, condition="TA = 25 °C"), _sv(min=3.0, max=5.0, condition="TA = 85 °C")]
        self.assertEqual(self._am(rows, 6.0), [5.0])
        self.assertEqual(self._ov(rows, 6.0), [(None, 5.0)])
        self.assertEqual(self._ov(rows, 2.8), [])

    def test_rows_below_medium_confidence_give_no_finding(self):
        """Datasheet reading: none trusted."""
        low = SpecValue(unit="V", evidence=Evidence(page=1, confidence="low", method="curve"),
                        min=2.7, max=5.0)
        self.assertEqual(self._am([low, low], 9.0), [])
        self.assertEqual(self._ov([low, low], 9.0), [])

    def test_a_limit_of_zero_is_a_limit(self):
        """Datasheet reading: no positive voltage allowed; a 0 V minimum allows a 0 V rail."""
        self.assertEqual(self._am([_sv(max=7.0, condition="pulse"), _sv(max=0)], 1.0), [0])
        self.assertEqual(self._ov([_sv(min=2.7, condition="pulse"), _sv(min=0, max=5.5)], 0.0), [])

    def test_unconditioned_rows_keep_the_datasheet_order(self):
        """Datasheet reading: with no condition to tell two rows apart, the table's first."""
        self.assertEqual(self._am([_sv(max=4.0), _sv(max=3.6)], 5.0), [4.0])

    def test_recommended_range_reads_the_25c_row(self):
        """Datasheet reading: a pulsed range, and the continuous range at 25 C."""
        rows = [_sv(min=2.0, max=6.0, condition="pulsed"), _sv(min=2.7, max=5.5, condition="TA = 25 °C")]
        self.assertEqual(self._ov(rows, 5.8), [(None, 5.5)])
        self.assertEqual(self._ov(rows, 2.4), [(2.7, None)])

    def test_recommended_range_without_a_25c_row_reads_each_worst_case(self):
        """Datasheet reading: 2.7-5.0 V hot and 3.0-5.5 V cold; 3.0-5.0 V holds at both."""
        rows = [_sv(min=2.7, max=5.0, condition="TA = 85 °C"), _sv(min=3.0, max=5.5, condition="TA = -40 °C")]
        self.assertEqual(self._ov(rows, 5.2), [(None, 5.0)])
        self.assertEqual(self._ov(rows, 2.8), [(3.0, None)])

    def test_recommended_minimum_and_maximum_in_separate_rows(self):
        """Datasheet reading: "supply, min 2.7 V" and "supply, max 5.5 V" on two lines."""
        rows = [_sv(min=2.7), _sv(max=5.5)]
        self.assertEqual(self._ov(rows, 2.4), [(2.7, None)])
        self.assertEqual(self._ov(rows, 6.0), [(None, 5.5)])

    def test_recommended_ranges_that_contradict_name_the_limit_judged_by(self):
        """Datasheet reading: 2.7-3.0 V hot and 3.3-5.5 V cold share no voltage, so any rail
        is outside one of them."""
        rows = [_sv(min=2.7, max=3.0, condition="TA = 85 °C"), _sv(min=3.3, max=5.5, condition="TA = -40 °C")]
        self.assertEqual(self._ov(rows, 3.1), [(3.3, None)])
        self.assertEqual(self._ov(rows, 5.0), [(None, 3.0)])

    def test_recommended_text_prints_the_limit_judged_by(self):
        """Datasheet reading: 2.7-5.0 V hot and 3.0-5.5 V cold."""
        rows = [_sv(min=2.7, max=5.0, condition="TA = 85 °C"), _sv(min=3.0, max=5.5, condition="TA = -40 °C")]
        for rail_v, summary, recommendation in (
                (2.8, "2.8V below recommended min 3.0V", "Raise RAIL to at least 3.0V"),
                (5.2, "5.2V above recommended max 5.0V", "Reduce RAIL below 5.0V")):
            facts = _facts(recommended_operating={"VDD": rows}, pinout=[_pin(power_domain="VDD")])
            ctx, rails = _ctx("RAIL", rail_v)
            found = _run(lookup_detectors.detect_vcc_outside_recommended, facts, ctx, rails)
            self.assertEqual(len(found), 1)
            self.assertIn(summary, found[0]["summary"])
            self.assertIn(recommendation, found[0]["recommendation"])

    def test_junction_limit_skips_a_transient_row(self):
        """Datasheet reading: 175 C for 10 ms, 125 C continuous."""
        rows = [_sv(unit="°C", max=175.0, condition="transient, 10 ms"), _sv(unit="°C", max=125.0)]
        self.assertEqual(self._tj(rows), [125.0])

    def test_required_capacitance_reads_the_25c_row_else_the_highest_minimum(self):
        """Datasheet reading: 1 uF cold, 2.2 uF hot, 0.47 uF at 25 C."""
        cold = _sv(unit="F", min=1e-6, condition="TA = -40 °C")
        hot = _sv(unit="F", min=2.2e-6, condition="TA = 125 °C")
        self.assertEqual(self._ex([cold, hot]), [2.2e-6, 2.2e-6])
        self.assertEqual(self._ex([cold, hot, _sv(unit="F", min=4.7e-7, condition="TA = 25 °C")]),
                         [4.7e-7, 4.7e-7])


class BestForDesignTest(unittest.TestCase):
    """Oracle: best_for_design's documented choice: the 25 C DC row, else the worst case, the
    first of equals, among trusted rows that give the bound as a finite number."""

    def _row(self, confidence, **values):
        return SpecValue(unit="V", evidence=Evidence(page=1, confidence=confidence, method="table"),
                         **values)

    def test_low_confidence_rows_are_not_read(self):
        rows = [self._row("low", max=5.0), self._row("high", max=6.0, condition="TA = 125 °C")]
        self.assertEqual(best_for_design(rows, min_confidence="medium", worst="max").max, 6.0)

    def test_nothing_to_read(self):
        for rows in (None, [], [self._row("low", max=5.0)]):
            self.assertIsNone(best_for_design(rows, min_confidence="medium", worst="max"))

    def test_no_row_gives_the_bound(self):
        rows = [self._row("high", typ=1e-5), self._row("high", typ=2e-5)]
        self.assertIs(best_for_design(rows, min_confidence="medium", worst="min"), rows[0])

    def test_a_bound_that_is_no_finite_number_is_passed_over(self):
        good = self._row("high", max=5.0, condition="TA = 125 °C")
        for bad in (None, "6.0", True, math.nan, math.inf):
            with self.subTest(bad=bad):
                rows = [self._row("high", max=bad), good]
                self.assertIs(best_for_design(rows, min_confidence="medium", worst="max"), good)

    def test_equal_bounds_keep_the_first(self):
        rows = [self._row("high", max=5.0, condition="TA = 85 °C"),
                self._row("high", max=5.0, condition="TA = 125 °C")]
        self.assertIs(best_for_design(rows, min_confidence="medium", worst="max"), rows[0])


if __name__ == "__main__":
    unittest.main()
