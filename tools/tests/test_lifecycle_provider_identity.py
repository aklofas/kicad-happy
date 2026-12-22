"""A distributor's lifecycle answer counts only when the result is the requested
part (a sibling or family member is no answer), and LCSC rows are read in the
current jlcsearch shape (top-level ``mfr``, no ``extra`` block).

Canned bodies follow the distributor SKILL.md response shapes and go through
the real query parsers; urlopen is replaced and sockets are refused."""
import io, json, os, socket, sys, threading, unittest, urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "kicad" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import lifecycle_engine  # noqa: E402


class _Clock:
    """Stands in for the time module: a sleep only moves the clock and is recorded."""

    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _no_net(*a, **k):
    raise AssertionError("network access in an offline test")


class _Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def dk(*mpns, status="Active"):
    return {"Products": [{"ManufacturerProductNumber": m, "ProductStatus": {"Status": status},
                          "Discontinued": False, "Parameters": []} for m in mpns]}


def mo(*mpns, status="End of Life"):
    return {"SearchResults": {"Parts": [{"ManufacturerPartNumber": m, "LifecycleStatus": status,
                                         "IsDiscontinued": "false", "ProductAttributes": []}
                                        for m in mpns]}}


def e14(*mpns, status="Obsolete"):
    return {"manufacturerPartNumberSearchReturn": {"products": [
        {"translatedManufacturerPartNumber": m,
         "attributes": [{"attributeLabel": "Lifecycle Status", "attributeValue": status}]}
        for m in mpns]}}


def lcsc(*mpns, stock=500):
    return {"components": [{"lcsc": 7950 + i, "mfr": m, "package": "SOIC-8", "is_basic": False,
                            "is_preferred": False, "description": "", "stock": stock,
                            "price": 0.1} for i, m in enumerate(mpns)]}


class ProviderIdentityBase(unittest.TestCase):
    def setUp(self):
        self.bodies = {}
        self.requests = []
        self.sent_at = []
        self.clock = _Clock()
        env = {k: v for k, v in os.environ.items()
               if k not in ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET",
                            "MOUSER_SEARCH_API_KEY", "MOUSER_PART_API_KEY", "ELEMENT14_API_KEY")}
        env.update(MOUSER_SEARCH_API_KEY="offline", ELEMENT14_API_KEY="offline")
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(lifecycle_engine, "time", self.clock),
                  mock.patch.object(lifecycle_engine, "_mouser_ready_at", 0.0),
                  mock.patch.object(socket, "create_connection", _no_net),
                  mock.patch.object(socket.socket, "connect", _no_net),
                  mock.patch.object(lifecycle_engine, "_get_digikey_token",
                                    lambda: ("tok", "cid")),
                  mock.patch.object(lifecycle_engine.urllib.request, "urlopen", self._urlopen)):
            p.start()
            self.addCleanup(p.stop)

    def _urlopen(self, req, timeout=None):
        self.requests.append(req)
        self.sent_at.append((urllib.parse.urlsplit(req.full_url).hostname, self.clock.now))
        for key in ("digikey", "mouser", "element14", "jlcsearch"):
            if key in req.full_url:
                if key not in self.bodies:
                    raise lifecycle_engine.urllib.error.URLError("no canned body")
                return _Body(json.dumps(self.bodies[key]).encode())
        raise AssertionError("unexpected url " + req.full_url)

    def audit(self, mpn, sources):
        out = lifecycle_engine.audit_bom(
            {"bom": [{"references": ["U1"], "mpn": mpn, "type": "ic"}]},
            sources=sources, delay=0)
        main = [f for f in out["findings"]
                if f["rule_id"] not in ("LC-005", "LC-006", "LT-001")]
        return out, main[0]


class SiblingIsNoAnswerTest(ProviderIdentityBase):
    def test_digikey_six_char_prefix_sibling(self):
        self.bodies["digikey"] = dk("TPS54332DR")
        self.assertIsNone(lifecycle_engine.query_lifecycle_digikey("TPS54331DR"))
        out, f = self.audit("TPS54331DR", ["digikey"])
        self.assertEqual((f["status"], f["rule_id"]), ("unknown", "LC-004"))
        self.assertEqual(out["sources_available"], [])

    def test_mouser_non_exact_first_result(self):
        self.bodies["mouser"] = mo("LM358DR2G")
        self.assertIsNone(lifecycle_engine.query_lifecycle_mouser("LM358DR"))
        out, f = self.audit("LM358DR", ["mouser"])
        self.assertEqual((f["status"], f["rule_id"]), ("unknown", "LC-004"))

    def test_element14_non_exact_first_result(self):
        self.bodies["element14"] = e14("LM358DT")
        self.assertIsNone(lifecycle_engine.query_lifecycle_element14("LM358DR"))

    def test_ordering_variant_is_another_part_number(self):
        # TI obsoletes a G4 green variant on its own; LM358DR can stay active.
        self.bodies["element14"] = e14("LM358DRG4")
        self.assertIsNone(lifecycle_engine.query_lifecycle_element14("LM358DR"))
        out, f = self.audit("LM358DR", ["element14"])
        self.assertEqual((f["status"], f["rule_id"]), ("unknown", "LC-004"))
        self.bodies["digikey"] = dk("LM2596S-ADJ/NOPB")
        self.assertIsNone(lifecycle_engine.query_lifecycle_digikey("LM2596S-ADJ"))

    def test_ordering_marks_stay_significant(self):
        # Maxim/ADI "+" and LT "#PBF" name the lead-free orderable number; the leaded
        # one is obsoleted separately. AP2112K-3.3 is the 3.3 V part, not AP2112K-33.
        for requested, variant in (("MAX3232ECUE", "MAX3232ECUE+"),
                                   ("MAX3232ECUE+", "MAX3232ECUE"),
                                   ("LT1763CS8", "LT1763CS8#PBF"),
                                   ("AP2112K-3.3", "AP2112K-33")):
            self.bodies["digikey"] = dk(variant)
            self.assertIsNone(lifecycle_engine.query_lifecycle_digikey(requested),
                              (requested, variant))

    def test_lcsc_sibling(self):
        self.bodies["jlcsearch"] = lcsc("LM358DT")
        self.assertIsNone(lifecycle_engine.query_lifecycle_lcsc("LM358DR"))

    def test_near_miss_pair_stays_distinct_on_every_provider(self):
        self.bodies.update(digikey=dk("2N7002V"), mouser=mo("2N7002V"),
                           element14=e14("2N7002V"), jlcsearch=lcsc("2N7002V"))
        for q in (lifecycle_engine.query_lifecycle_digikey, lifecycle_engine.query_lifecycle_mouser,
                  lifecycle_engine.query_lifecycle_element14, lifecycle_engine.query_lifecycle_lcsc):
            self.assertIsNone(q("2N7002"), q.__name__)

    def test_sibling_never_makes_a_single_source(self):
        # A sibling's unmapped label would otherwise count as the second answer.
        self.bodies.update(digikey=dk("LM358DR"),
                           mouser=mo("LM358DR2G", status="Restricted Availability"))
        out, f = self.audit("LM358DR", ["digikey", "mouser"])
        self.assertEqual([x for x in out["findings"] if x["rule_id"] == "LC-005"], [])
        self.assertEqual(out["sources_available"], ["digikey"])


class RequestedPartIsReadTest(ProviderIdentityBase):
    def test_exact_result_after_a_sibling_is_used(self):
        self.bodies.update(digikey=dk("TPS54332DR", "TPS54331DR", status="Obsolete"),
                           mouser=mo("LM358DR2G", "LM358DR"),
                           element14=e14("LM358DT", "LM358DR"))
        self.assertEqual(lifecycle_engine.query_lifecycle_digikey("TPS54331DR")["status"],
                         "Obsolete")
        self.assertEqual(lifecycle_engine.query_lifecycle_mouser("LM358DR")["status"],
                         "End of Life")
        self.assertEqual(lifecycle_engine.query_lifecycle_element14("LM358DR")["status"],
                         "Obsolete")

    def test_listing_with_both_variants_uses_the_requested_row(self):
        self.bodies["mouser"] = {"SearchResults": {"Parts": [
            mo("MAX3232ECUE", status="Obsolete")["SearchResults"]["Parts"][0],
            mo("MAX3232ECUE+", status="New Product")["SearchResults"]["Parts"][0]]}}
        self.assertEqual(lifecycle_engine.query_lifecycle_mouser("MAX3232ECUE+")["status"],
                         "New Product")

    def test_literal_match_beats_a_normalised_one(self):
        self.bodies["digikey"] = {"Products": dk("LM358-DR", status="Obsolete")["Products"]
                                  + dk("LM358DR", status="Active")["Products"]}
        self.assertEqual(lifecycle_engine.query_lifecycle_digikey("LM358DR")["status"], "Active")

    def test_case_and_whitespace_ignored(self):
        self.bodies["digikey"] = dk("LM358DR")
        for req in ("lm358dr ", "lm358dr", "LM358 DR"):
            self.assertEqual(lifecycle_engine.query_lifecycle_digikey(req)["status"], "Active", req)

    def test_mouser_searches_exact(self):
        self.bodies["mouser"] = mo("LM358DR")
        lifecycle_engine.query_lifecycle_mouser("LM358DR")
        body = json.loads(self.requests[-1].data)
        self.assertEqual(body["SearchByPartRequest"],
                         {"mouserPartNumber": "LM358DR", "partSearchOptions": "Exact"})


class DistributorPartNumberTest(ProviderIdentityBase):
    """A DigiKey or Mouser part number on the BOM line is asked first; a hit that is
    another part is not an answer."""

    def setUp(self):
        super().setUp()
        self.by_keyword = {}

    def _urlopen(self, req, timeout=None):
        if "digikey" in req.full_url and self.by_keyword:
            self.requests.append(req)
            key = json.loads(req.data)["Keywords"]
            return _Body(json.dumps(self.by_keyword.get(key, {"Products": []})).encode())
        return super()._urlopen(req, timeout)

    def bom(self, **extra):
        return {"bom": [dict({"references": ["Q1"], "mpn": "BSS138", "type": "transistor"},
                             **extra)]}

    @staticmethod
    def dk_pn_product(mpn, pn, status="Active"):
        return {"Products": [{"ManufacturerProductNumber": mpn, "DigiKeyProductNumber": pn,
                              "ProductStatus": {"Status": status}, "Discontinued": False,
                              "Parameters": []}]}

    def test_digikey_pn_resolves_when_keyword_results_are_other_parts(self):
        self.by_keyword = {"BSS138": dk("BSS138BK", "BSS138W", "BSS138PS"),
                           "BSS138CT-ND": self.dk_pn_product("BSS138", "BSS138CT-ND")}
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            out = lifecycle_engine.audit_bom(self.bom(digikey="BSS138CT-ND"),
                                             sources=["digikey"], delay=0)
        f = out["findings"][0]
        self.assertEqual((f["status"], f["rule_id"]), ("active", "LC-ACT"))
        self.assertEqual(len(self.requests), 1)
        self.assertIn("digikey: matched by DigiKey PN BSS138CT-ND", err.getvalue())

    def test_part_without_a_pn_makes_the_same_requests_as_before(self):
        self.by_keyword = {"BSS138": dk("BSS138BK")}
        lifecycle_engine.audit_bom(self.bom(), sources=["digikey"], delay=0)
        self.assertEqual([json.loads(r.data) for r in self.requests],
                         [{"Keywords": "BSS138", "Limit": 3}])

    def test_stale_pn_naming_another_part_is_ignored(self):
        self.by_keyword = {"BSS138CT-ND": self.dk_pn_product("2N7002", "BSS138CT-ND")}
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            out = lifecycle_engine.audit_bom(self.bom(digikey="BSS138CT-ND"),
                                             sources=["digikey"], delay=0)
        self.assertEqual(out["findings"][0]["rule_id"], "LC-004")
        self.assertIn("digikey: search hit 2N7002 for PN BSS138CT-ND is not BSS138; skipped",
                      err.getvalue())

    def test_pn_miss_falls_back_to_the_mpn_search(self):
        self.by_keyword = {"BSS138": dk("BSS138", status="Obsolete")}
        out = lifecycle_engine.audit_bom(self.bom(digikey="BSS138CT-ND"),
                                         sources=["digikey"], delay=0)
        self.assertEqual(out["findings"][0]["rule_id"], "LC-001")
        self.assertEqual([json.loads(r.data)["Keywords"] for r in self.requests],
                         ["BSS138CT-ND", "BSS138"])

    def test_pn_reaches_the_alternative_it_names(self):
        self.by_keyword = {"BSS138CT-ND": self.dk_pn_product("BSS138", "BSS138CT-ND")}
        out = lifecycle_engine.audit_bom(self.bom(mpn="BSS138, BSS84", digikey="BSS138CT-ND"),
                                         sources=["digikey"], delay=0)
        self.assertEqual([json.loads(r.data)["Keywords"] for r in self.requests],
                         ["BSS138CT-ND", "BSS138CT-ND", "BSS84"])
        self.assertEqual(out["findings"][0]["rule_id"], "LC-ACT")

    def test_pn_answer_is_not_credited_to_the_other_alternative(self):
        # BSS84 would read active through BSS138's part number and hide its end of life.
        self.by_keyword = {"BSS138CT-ND": self.dk_pn_product("BSS138", "BSS138CT-ND"),
                           "BSS84": dk("BSS84", status="Obsolete")}
        out = lifecycle_engine.audit_bom(self.bom(mpn="BSS138, BSS84", digikey="BSS138CT-ND"),
                                         sources=["digikey"], delay=0)
        f = out["findings"][0]
        self.assertEqual((f["rule_id"], f["status"]), ("LC-001", "obsolete"))

    def test_pn_hit_without_an_mpn_is_no_answer(self):
        no_mpn = {"Products": [{"DigiKeyProductNumber": "BSS138CT-ND",
                                "ProductStatus": {"Status": "Active"}, "Discontinued": False,
                                "Parameters": []}]}
        self.by_keyword = {"BSS138CT-ND": no_mpn, "BSS84": dk("BSS84", status="Obsolete")}
        out = lifecycle_engine.audit_bom(self.bom(mpn="BSS138, BSS84", digikey="BSS138CT-ND"),
                                         sources=["digikey"], delay=0)
        f = out["findings"][0]
        self.assertEqual((f["rule_id"], f["status"]), ("LC-001", "obsolete"))

    def _resistor_pn_search(self, *items):
        self.by_keyword = {"311-820KCRCT-ND": {"Products": [
            dict(self.dk_pn_product(m, pn)["Products"][0]) for m, pn in items]}}
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            lifecycle_engine.audit_bom(
                {"bom": [{"references": ["R1"], "mpn": "RC0805FR-07820KL", "type": "resistor",
                          "digikey": "311-820KCRCT-ND"}]}, sources=["digikey"], delay=0)
        return err.getvalue()

    def test_rejected_hit_before_the_match_prints_nothing(self):
        err = self._resistor_pn_search(("RC0805FR-078R2L", "311-8.20KCRTR-ND"),
                                       ("RC0805FR-07820KL", "311-820KCRCT-ND"))
        self.assertNotIn("search hit", err)
        self.assertNotIn("PN ignored", err)
        self.assertIn("matched by DigiKey PN 311-820KCRCT-ND", err)

    def test_no_match_names_the_search_hit(self):
        err = self._resistor_pn_search(("RC0805FR-078R2L", "311-8.20KCRTR-ND"))
        self.assertIn("digikey: search hit 311-8.20KCRTR-ND for PN 311-820KCRCT-ND is not "
                      "RC0805FR-07820KL; skipped", err)
        self.assertNotIn("PN ignored", err)

    def test_mouser_pn_search_and_identity(self):
        self.bodies["mouser"] = {"SearchResults": {"Parts": [
            {"ManufacturerPartNumber": "BSS138", "MouserPartNumber": "512-BSS138",
             "LifecycleStatus": "End of Life", "IsDiscontinued": "false",
             "ProductAttributes": []}]}}
        got = lifecycle_engine.query_lifecycle_mouser_pn("512-BSS138", "BSS138")
        self.assertEqual(got["status"], "End of Life")
        self.assertEqual(json.loads(self.requests[-1].data)["SearchByPartRequest"],
                         {"mouserPartNumber": "512-BSS138", "partSearchOptions": "Exact"})
        self.assertIsNone(lifecycle_engine.query_lifecycle_mouser_pn("512-BSS138", "2N7002"))


class LcscCurrentShapeTest(ProviderIdentityBase):
    def test_row_without_extra_is_read(self):
        self.bodies["jlcsearch"] = lcsc("LM358DR")
        self.assertEqual(lifecycle_engine.query_lifecycle_lcsc("LM358DR"),
                         {"in_stock": True, "stock_qty": 500})
        out, f = self.audit("LM358DR", ["lcsc"])
        self.assertEqual(out["sources_available"], ["lcsc"])

    def test_lcsc_listed_beside_digikey_without_counting_for_single_source(self):
        self.bodies.update(digikey=dk("LM358DR"), jlcsearch=lcsc("LM358DR"))
        out, f = self.audit("LM358DR", ["digikey", "lcsc"])
        self.assertEqual(out["sources_available"], ["digikey", "lcsc"])
        self.assertEqual([x for x in out["findings"] if x["rule_id"] == "LC-005"], [])

    def test_older_extra_shape_still_read(self):
        self.bodies["jlcsearch"] = {"components": [
            {"stock": 3, "extra": {"mpn": "LM358DR", "attributes": {
                "Operating Temperature": "-40°C~+85°C"}}}]}
        r = lifecycle_engine.query_lifecycle_lcsc("LM358DR")
        self.assertEqual((r["stock_qty"], r["temp_min_c"], r["temp_max_c"]), (3, -40.0, 85.0))


MOUSER_ERROR = {"Errors": [{"Id": 0, "Code": "Invalid", "Message": "Invalid unique identifier.",
                            "PropertyName": "API Key"}], "SearchResults": None}


class NoAnswerTest(ProviderIdentityBase):
    """A distributor that replied without a match is an answer; one that never replied
    (offline, no credentials, rejected key) is not, and its rows rest on no data."""

    def run_bom(self, mpns, sources, **kw):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            out = lifecycle_engine.audit_bom(
                {"bom": [{"references": [f"U{i}"], "mpn": m, "type": "ic"}
                         for i, m in enumerate(mpns, 1)]},
                sources=sources, delay=0, **kw)
        return out, err.getvalue()

    def test_offline_row_is_heuristic(self):
        out, _ = self.run_bom(["LM358DR"], ["digikey"])
        f = out["findings"][0]
        self.assertEqual(f["rule_id"], "LC-004")
        self.assertEqual((f["confidence"], f["evidence_source"]), ("heuristic", "heuristic_rule"))
        self.assertIn("no distributor answered", f["description"])
        self.assertIn("credentials", f["recommendation"])
        self.assertEqual(out["trust_summary"]["trust_level"], "low")
        self.assertEqual(out["summary"]["lifecycle_issues"], 0)

    def test_lcsc_only_offline_says_lcsc_did_not_answer(self):
        out, _ = self.run_bom(["LM358DR"], ["lcsc"])
        f = out["findings"][0]
        self.assertTrue(f["summary"].endswith("— LCSC did not answer"), f["summary"])
        self.assertEqual(f["confidence"], "heuristic")
        self.assertEqual(out["summary"]["lifecycle_issues"], 0)

    def test_never_answered_source_is_named_on_stderr(self):
        self.bodies["mouser"] = mo("LM358DR")
        _, err = self.run_bom(["LM358DR"], ["mouser", "element14"])
        self.assertIn("Note: element14 never answered: every request failed", err)
        self.assertNotIn("Note: mouser", err)
        with mock.patch.dict(os.environ):
            del os.environ["ELEMENT14_API_KEY"]
            _, err = self.run_bom(["LM358DR"], ["mouser", "element14"])
        self.assertIn("Note: element14 never answered: ELEMENT14_API_KEY not set", err)

    def test_lcsc_no_answer_reason_names_no_credentials(self):
        _, err = self.run_bom(["LM358DR"], ["lcsc"])
        self.assertIn("Note: lcsc never answered: every request failed (network error)", err)
        self.assertNotIn("credentials", err)

    def test_mouser_error_reply_is_no_answer(self):
        self.bodies["mouser"] = MOUSER_ERROR
        out, err = self.run_bom(["LM358DR"], ["mouser"])
        f = out["findings"][0]
        self.assertEqual((f["rule_id"], f["confidence"]), ("LC-004", "heuristic"))
        self.assertIn("Note: mouser never answered", err)
        self.assertIsNone(lifecycle_engine.query_lifecycle_mouser("LM358DR"))
        self.assertIsNone(lifecycle_engine.query_lifecycle_mouser_pn("595-LM358DR", "LM358DR"))

    def test_mouser_error_reply_does_not_stop_the_alternatives_search(self):
        self.bodies.update(digikey=dk("LM358DR", status="Obsolete"), mouser=MOUSER_ERROR)
        self.assertEqual(lifecycle_engine.find_alternatives("LM358DR", ["mouser"], delay=0), [])
        out, err = self.run_bom(["LM358DR"], ["digikey", "mouser"], suggest_alternatives=True)
        f = out["findings"][0]
        self.assertEqual((f["rule_id"], f["confidence"]), ("LC-001", "deterministic"))
        self.assertIn("Note: mouser never answered", err)

    def test_issue_count_leaves_out_active_rows(self):
        self.bodies["digikey"] = dk("LM358DR", "TPS54332DR")
        out, _ = self.run_bom(["LM358DR", "TPS54331DR"], ["digikey"])
        self.assertEqual(sorted(f["rule_id"] for f in out["findings"]), ["LC-004", "LC-ACT"])
        self.assertEqual(out["summary"]["lifecycle_issues"], 1)

    def test_answered_no_match_stays_deterministic(self):
        self.bodies["digikey"] = dk("TPS54332DR")
        out, err = self.run_bom(["TPS54331DR"], ["digikey"])
        f = out["findings"][0]
        self.assertEqual(f["rule_id"], "LC-004")
        self.assertEqual((f["confidence"], f["evidence_source"]), ("deterministic", "api_lookup"))
        self.assertIn("no distributor matched", f["description"])
        self.assertNotIn("credentials", f["recommendation"])
        self.assertNotEqual(out["trust_summary"]["trust_level"], "low")
        self.assertEqual(out["summary"]["lifecycle_issues"], 1)
        self.assertNotIn("never answered", err)

    def test_no_match_keeps_the_credentials_hint_when_a_source_was_not_heard(self):
        # The default setup: no keys, every source asked, only LCSC replies (no match).
        for k in ("MOUSER_SEARCH_API_KEY", "ELEMENT14_API_KEY"):
            os.environ.pop(k, None)
        self.bodies["jlcsearch"] = lcsc("LM358DT")
        out, _ = self.run_bom(["LM358DR"], [])
        f = out["findings"][0]
        self.assertEqual(f["rule_id"], "LC-004")
        self.assertIn("no distributor matched", f["description"])
        self.assertIn("check the part number and the distributor credentials",
                      f["recommendation"])

    def test_lcsc_only_answered_keeps_wording(self):
        self.bodies["jlcsearch"] = lcsc("LM358DT")
        out, _ = self.run_bom(["LM358DR"], ["lcsc"])
        f = out["findings"][0]
        self.assertIn("LCSC returns no lifecycle status", f["summary"])
        self.assertEqual(f["confidence"], "deterministic")



class MouserIntervalTest(ProviderIdentityBase):
    """Mouser allows 30 requests a minute, whatever delay the caller asked for."""

    def setUp(self):
        super().setUp()
        lifecycle_engine._mouser_wait()  # an earlier request, just now
        self.clock.slept.clear()

    def gaps(self, host):
        at = [t for h, t in self.sent_at if h == host]
        return [b - a for a, b in zip(at, at[1:])]

    def test_every_request_path_waits(self):
        self.bodies["mouser"] = mo("LM358DR")
        lifecycle_engine.query_lifecycle_mouser("LM358DR")
        lifecycle_engine.query_lifecycle_mouser_pn("595-LM358DR", "LM358DR")
        lifecycle_engine.find_alternatives("LM358DR", ["mouser"], delay=0)
        self.assertEqual([s for s in self.clock.slept if s], [2.0, 2.0, 2.0])
        self.assertEqual(self.gaps("api.mouser.com"), [2.0, 2.0])

    def test_time_already_passed_counts(self):
        self.clock.now += 1.5
        lifecycle_engine.query_lifecycle_mouser("LM358DR")
        self.clock.now += 5
        lifecycle_engine.query_lifecycle_mouser("LM358DR")
        self.assertEqual(self.clock.slept, [0.5])

    def test_a_longer_delay_is_kept_and_adds_no_wait(self):
        lifecycle_engine.audit_component("LM358DR", ["mouser"], delay=3.0)
        self.assertEqual(self.clock.slept, [3.0])

    def test_other_distributors_are_not_slowed(self):
        self.bodies.update(digikey=dk("LM358DR"), element14=e14("LM358DR"),
                           jlcsearch=lcsc("LM358DR"))
        for _ in range(3):
            lifecycle_engine.audit_component("LM358DR", ["digikey", "element14", "lcsc"], delay=0)
        self.assertEqual(len(self.sent_at), 9)
        self.assertEqual(sum(self.clock.slept), 0)

    def test_no_key_means_no_wait(self):
        os.environ.pop("MOUSER_SEARCH_API_KEY")
        lifecycle_engine.query_lifecycle_mouser("LM358DR")
        lifecycle_engine.find_alternatives("LM358DR", ["mouser"], delay=0)
        self.assertEqual((self.clock.slept, self.sent_at), ([], []))

    def test_two_threads_do_not_share_one_interval(self):
        # The first thread is held inside its sleep until the second has reached the lock,
        # or, were there no lock, its own sleep. A sleeper wakes at its own start + seconds.
        clock, real_lock = self.clock, lifecycle_engine._mouser_lock
        sleeping, second_arrived = threading.Event(), threading.Event()

        class Lock:
            def __enter__(self):
                if sleeping.is_set():
                    second_arrived.set()
                real_lock.acquire()

            def __exit__(self, *a):
                real_lock.release()

        def sleep(seconds):
            wake = clock.now + seconds
            if sleeping.is_set():
                second_arrived.set()
            else:
                sleeping.set()
                self.assertTrue(second_arrived.wait(10))
            clock.now = max(clock.now, wake)

        start = clock.now
        with mock.patch.object(lifecycle_engine, "_mouser_lock", Lock()), \
                mock.patch.object(clock, "sleep", sleep):
            first = threading.Thread(target=lifecycle_engine._mouser_wait, daemon=True)
            second = threading.Thread(target=lifecycle_engine._mouser_wait, daemon=True)
            first.start()
            self.assertTrue(sleeping.wait(10))
            second.start()
            first.join(10)
            second.join(10)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(clock.now - start, 4.0)


class SuggestedAlternativesTest(ProviderIdentityBase):
    """--suggest-alternatives adds its suggestions to an end-of-life row without
    replacing the alternatives the MPN field lists."""

    SUGGESTED = [{"mpn": "BSS138K", "manufacturer": "onsemi", "source": "digikey",
                  "status": "active"},
                 {"mpn": "BSS138W", "manufacturer": "Diodes", "source": "digikey",
                  "status": "active"}]

    def run_field(self, mpn, suggested):
        self.bodies["digikey"] = dk("BSS138", "BSS84", "LM358DR", status="Obsolete")
        with mock.patch.object(lifecycle_engine, "find_alternatives",
                               lambda *a, **k: list(suggested)), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            out = lifecycle_engine.audit_bom(
                {"bom": [{"references": ["Q1"], "mpn": mpn, "type": "transistor"}]},
                sources=["digikey"], delay=0, suggest_alternatives=True)
        return out["findings"][0]

    def test_several_suggestions_keep_the_field_alternatives(self):
        f = self.run_field("BSS138, BSS84", self.SUGGESTED)
        self.assertEqual(f["rule_id"], "LC-001")
        self.assertIn("(checked as BSS138, BSS84)", f["description"])
        self.assertEqual(f["alternatives"], self.SUGGESTED)

    def test_single_part_with_several_suggestions(self):
        f = self.run_field("LM358DR", self.SUGGESTED)
        self.assertEqual(f["rule_id"], "LC-001")
        self.assertNotIn("checked as", f["description"])
        self.assertEqual(f["alternatives"], self.SUGGESTED)

    def test_one_or_no_suggestion_keeps_the_field_alternatives(self):
        for suggested in ([], self.SUGGESTED[:1]):
            f = self.run_field("BSS138, BSS84", suggested)
            self.assertIn("(checked as BSS138, BSS84)", f["description"], suggested)
            self.assertEqual(f.get("alternatives", []), suggested)

if __name__ == "__main__":
    unittest.main()
