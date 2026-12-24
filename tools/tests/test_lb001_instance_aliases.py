"""LB-001 counts one alias per drawn label name: a net reaching the same child label through
several sheet instances (`/A/SIG`, `/B/SIG`) carries one alias, not one per instance.  A sheet
used several times puts the same drawn labels on several nets, which are one finding."""
import json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from tools.tests.test_legacy_hierarchy import analyze, hlabel, sheet, wire  # noqa: E402
from finding_schema import assign_finding_ids  # noqa: E402
from schematic.connectivity import build_net_map, strip_net_label_internals  # noqa: E402
from schematic.pipeline import analyze_schematic  # noqa: E402


def lb001(result):
    return [f for f in result["findings"] if f.get("rule_id") == "LB-001"]


def child(name):
    return hlabel(1000, 500, name)


def legacy(extra_sheet=None):
    pins = [("SIG", 3000, 2000), ("SIG", 5000, 2000)]
    root = (wire(3000, 2000, 6000, 2000)
            + sheet("5A000001", "a", "child.sch", [pins[0]])
            + sheet("5A000002", "b", "child.sch", [pins[1]]))
    files = {"root.sch": root, "child.sch": child("SIG")}
    if extra_sheet:
        files["root.sch"] += sheet("5A000003", "c", "other.sch", [("DATA", 6000, 2000)])
        files["other.sch"] = child("DATA")
    return analyze(files)


class LegacyTest(unittest.TestCase):
    def test_same_label_through_two_instances_is_not_an_alias(self):
        self.assertEqual(lb001(legacy()), [])

    def test_two_drawn_names_are_an_alias_listed_once_each(self):
        found = lb001(legacy(extra_sheet=True))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["aliases"], ["DATA", "SIG"])

    def test_net_labels_do_not_leak_internal_keys(self):
        for net in legacy(extra_sheet=True)["nets"].values():
            for lbl in net["labels"]:
                self.assertFalse([k for k in lbl if k.startswith("_bare")])


def sheet_block(uuid, name, fname, pin, x, y):
    return (f'(sheet (at {x} 50) (size 20 20) (uuid "{uuid}")\n'
            f'  (property "Sheetname" "{name}" (at {x} 48 0))\n'
            f'  (property "Sheetfile" "{fname}" (at {x} 72 0))\n'
            f'  (pin "{pin}" input (at {x} {y} 180) (uuid "{uuid[:-1]}9")))\n')


MODERN_HEAD = '(kicad_sch (version 20231120) (generator "eeschema") (uuid "00000000-0000-0000-0000-000000000000") (paper "A4")\n'


def modern(extra_sheet=False):
    root = (MODERN_HEAD + '(wire (pts (xy 100 60) (xy 160 60)) (uuid "00000000-0000-0000-0000-0000000000a1"))\n'
            + sheet_block("11111111-1111-1111-1111-111111111111", "a", "child.kicad_sch", "SIG", 100, 60)
            + sheet_block("22222222-2222-2222-2222-222222222222", "b", "child.kicad_sch", "SIG", 130, 60))
    files = {"root.kicad_sch": root + ")\n",
             "child.kicad_sch": MODERN_HEAD + '(hierarchical_label "SIG" (shape input) (at 10 10 0) (uuid "33333333-3333-3333-3333-333333333331"))\n)\n'}
    if extra_sheet:
        files["root.kicad_sch"] = root + sheet_block("44444444-4444-4444-4444-444444444444", "c", "other.kicad_sch", "DATA", 160, 60) + ")\n"
        files["other.kicad_sch"] = MODERN_HEAD + '(hierarchical_label "DATA" (shape input) (at 10 10 0) (uuid "33333333-3333-3333-3333-333333333332"))\n)\n'
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            Path(tmp, name).write_text(body, encoding="utf-8")
        with redirect_stderr(StringIO()):
            return analyze_schematic(os.path.join(tmp, "root.kicad_sch"))


class ModernTest(unittest.TestCase):
    def test_same_label_through_two_instances_is_not_an_alias(self):
        self.assertEqual(lb001(modern()), [])

    def test_two_drawn_names_are_an_alias_listed_once_each(self):
        found = lb001(modern(extra_sheet=True))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["aliases"], ["DATA", "SIG"])


# Sheet symbol uuids, not in sorted order.
INSTANCES = ("99999999-9999-9999-9999-999999999991", "55555555-5555-5555-5555-555555555552",
             "77777777-7777-7777-7777-777777777773")


def analyze_modern(files):
    """files: {path below the project folder: text}; the first entry is the root."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            target = Path(tmp, *name.split("/"))
            target.parent.mkdir(exist_ok=True)
            target.write_text(body, encoding="utf-8")
        with redirect_stderr(StringIO()):
            return analyze_schematic(os.path.join(tmp, next(iter(files))))


def two_labels(first="OUT", second="SIG", local=""):
    """A sheet with one wire that carries two hierarchical labels, and a local one if named."""
    own = (f'(label "{local}" (at 20 10 0) (uuid "33333333-3333-3333-3333-333333333334"))\n'
           if local else "")
    return (MODERN_HEAD + '(wire (pts (xy 10 10) (xy 30 10)) (uuid "00000000-0000-0000-0000-0000000000b1"))\n'
            f'(hierarchical_label "{first}" (shape input) (at 10 10 0) (uuid "33333333-3333-3333-3333-333333333331"))\n'
            f'(hierarchical_label "{second}" (shape input) (at 30 10 0) (uuid "33333333-3333-3333-3333-333333333332"))\n'
            + own + ")\n")


def used(*sheets, pin="OUT"):
    """A root whose sheet symbols, unwired, use *sheets*: (uuid, file name)."""
    return (MODERN_HEAD + "".join(sheet_block(uuid, f"s{i}", fname, pin, 60 + 40 * i, 60)
                                  for i, (uuid, fname) in enumerate(sheets)) + ")\n")


class RepeatedSheetTest(unittest.TestCase):
    def three(self, order=INSTANCES, **labels):
        return analyze_modern({"root.kicad_sch": used(*((u, "child.kicad_sch") for u in order)),
                               "child.kicad_sch": two_labels(**labels)})

    def test_a_sheet_used_three_times_is_one_finding_with_three_nets(self):
        result = self.three()
        (found,) = lb001(result)
        self.assertEqual(found["nets"], [f"/{u}/OUT" for u in sorted(INSTANCES)])
        self.assertLessEqual(set(found["nets"]), set(result["nets"]))
        self.assertEqual(found["aliases"], ["OUT", "SIG"])
        self.assertEqual(found["label_count"], 2)

    def test_the_finding_is_the_same_in_every_run_and_instance_order(self):
        found = lb001(self.three())
        self.assertEqual(lb001(self.three()), found)
        self.assertEqual(lb001(self.three(INSTANCES[::-1])), found)

    def test_text_and_id_name_the_first_listed_net(self):
        (found,) = assign_finding_ids(lb001(self.three()), "schematic")
        self.assertIn(min(INSTANCES), found["finding_id"])
        self.assertIn(f"Net /{min(INSTANCES)}/OUT and", found["summary"])

    def test_text_names_the_first_listed_net_when_another_is_met_first(self):
        result = self.three(local="OWN")
        (found,) = assign_finding_ids(lb001(result), "schematic")
        self.assertEqual([n for n in result["nets"] if n in found["nets"]][0], "/child/OWN")
        self.assertEqual(found["nets"], ["/child#2/OWN", "/child#3/OWN", "/child/OWN"])
        self.assertIn("Net /child#2/OWN and", found["summary"])
        self.assertIn("Net '/child#2/OWN' and", found["description"])
        self.assertEqual(found["finding_id"], "schematic:LB-001:/child-2/own")

    def test_text_says_how_many_nets_the_finding_covers(self):
        texts = []
        for count in (1, 2, 3):
            (found,) = lb001(self.three(INSTANCES[:count], local="OWN"))
            texts.append((found["summary"], found["description"].split(" but ")[0]))
        self.assertEqual(texts, [
            ("Net OWN has multiple global/hierarchical labels: OUT, SIG",
             "Net 'OWN' is labelled with multiple names: OUT, SIG."
             " KiCad treats this as one electrical net,"),
            ("Net /child#2/OWN and 1 more net have multiple global/hierarchical labels: OUT, SIG",
             "Net '/child#2/OWN' and 1 more net are each labelled with multiple names: OUT, SIG."
             " KiCad treats each as one electrical net,"),
            ("Net /child#2/OWN and 2 more nets have multiple global/hierarchical labels: OUT, SIG",
             "Net '/child#2/OWN' and 2 more nets are each labelled with multiple names: OUT, SIG."
             " KiCad treats each as one electrical net,")])

    def crossed_pins(self, children):
        """Two sheet symbols of two files, D+ of each wired to D- of the other."""
        def pin(uuid, name, x, y):
            return f'  (pin "{name}" input (at {x} {y} 180) (uuid "{uuid[:-1]}{y % 10}"))\n'
        root = MODERN_HEAD
        for uuid, fname, x, (top, low) in ((INSTANCES[0], "a.kicad_sch", 100, ("D+", "D-")),
                                           (INSTANCES[1], "b.kicad_sch", 160, ("D-", "D+"))):
            block = sheet_block(uuid, fname[0], fname, top, x, 55)
            root += block.rstrip()[:-1] + "\n" + pin(uuid, low, x, 63) + ")\n"
        for y in (55, 63):
            root += (f'(wire (pts (xy 100 {y}) (xy 160 {y}))'
                     f' (uuid "00000000-0000-0000-0000-0000000000c{y % 10}"))\n')
        return lb001(analyze_modern({"root.kicad_sch": root + ")\n", **children}))

    def test_pins_of_missing_sheets_are_told_apart_by_their_sheet_symbol(self):
        found = self.crossed_pins({})
        self.assertEqual([(f["aliases"], len(f["nets"])) for f in found], [(["D+", "D-"], 1)] * 2)

    def test_pins_without_a_label_in_their_sheet_are_told_apart_too(self):
        found = self.crossed_pins({"a.kicad_sch": MODERN_HEAD + ")\n",
                                   "b.kicad_sch": MODERN_HEAD + ")\n"})
        self.assertEqual([(f["aliases"], len(f["nets"])) for f in found], [(["D+", "D-"], 1)] * 2)

    def test_a_legacy_sheet_used_three_times_is_one_finding(self):
        stamps = ("5A000009", "5A000005", "5A000007")
        root = "".join(sheet(ts, f"s{i}", "child.sch", [("OUT", 3000 + 1000 * i, 2000)])
                       for i, ts in enumerate(stamps))
        body = wire(1000, 500, 2000, 500) + hlabel(1000, 500, "OUT") + hlabel(2000, 500, "SIG")
        (found,) = lb001(analyze({"root.sch": root, "child.sch": body}))
        self.assertEqual(len(found["nets"]), 3)
        self.assertEqual(found["label_count"], 2)

    def test_two_sheets_with_the_same_labels_are_two_findings(self):
        found = lb001(analyze_modern({
            "root.kicad_sch": used((INSTANCES[0], "one.kicad_sch"), (INSTANCES[1], "two.kicad_sch")),
            "one.kicad_sch": two_labels(), "two.kicad_sch": two_labels()}))
        self.assertEqual([len(f["nets"]) for f in found], [1, 1])

    def test_one_file_name_in_two_folders_is_two_findings(self):
        found = lb001(analyze_modern({
            "root.kicad_sch": used((INSTANCES[0], "a/x.kicad_sch"), (INSTANCES[1], "b/x.kicad_sch")),
            "a/x.kicad_sch": two_labels(), "b/x.kicad_sch": two_labels()}))
        self.assertEqual([len(f["nets"]) for f in found], [1, 1])

    def test_labels_that_resolve_to_another_name_per_instance_stay_apart(self):
        found = lb001(analyze_modern({
            "root.kicad_sch": used(*((u, "child.kicad_sch") for u in INSTANCES)),
            "child.kicad_sch": two_labels(second="${SHEETNAME}_SIG")}))
        self.assertEqual(sorted(f["aliases"] for f in found),
                         [["OUT", f"s{i}_SIG"] for i in range(3)])
        self.assertEqual([len(f["nets"]) for f in found], [1, 1, 1])

    def test_an_instance_wired_to_one_more_label_stays_apart(self):
        root = used(*((u, "child.kicad_sch") for u in INSTANCES)).rstrip()[:-1]
        root += ('(global_label "EXTRA" (shape input) (at 60 60 0)'
                 ' (uuid "33333333-3333-3333-3333-333333333339"))\n)\n')
        found = lb001(analyze_modern({"root.kicad_sch": root, "child.kicad_sch": two_labels()}))
        self.assertEqual(sorted((f["aliases"], len(f["nets"]), f["label_count"]) for f in found),
                         [(["EXTRA", "OUT", "SIG"], 1, 3), (["OUT", "SIG"], 2, 2)])

    def test_legacy_pins_of_missing_sheets_are_told_apart_by_their_sheet_symbol(self):
        found = lb001(analyze({"root.sch": (
            sheet("5A000001", "a", "a.sch", [("D+", 3000, 2000), ("D-", 3000, 2200)])
            + sheet("5A000002", "b", "b.sch", [("D-", 5000, 2000), ("D+", 5000, 2200)])
            + wire(3000, 2000, 5000, 2000) + wire(3000, 2200, 5000, 2200))}))
        self.assertEqual([(f["aliases"], len(f["nets"])) for f in found], [(["D+", "D-"], 1)] * 2)

    def test_label_count_counts_a_repeated_label_once(self):
        # SIG reaches the net through two instances and DATA through one
        for result in (legacy(extra_sheet=True), modern(extra_sheet=True)):
            self.assertEqual([f["label_count"] for f in lb001(result)], [2])

    def test_no_output_holds_the_sheet_files_of_a_label(self):
        for result in (self.three(), legacy(extra_sheet=True)):
            self.assertNotIn("_sheet_name", json.dumps(result))


class NetLabelSheetsTest(unittest.TestCase):
    LABELS = [{"name": n, "type": t, "x": x, "y": 0.0, "_sheet": s}
              for s in (0, 1, 2) for n, t, x in (("A", "global_label", 0.0), (f"/{s}/B", "hierarchical_label", 5.0))]
    WIRES = [{"x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "_sheet": s} for s in (0, 1, 2)]

    def nets(self, files):
        return build_net_map([], self.WIRES, self.LABELS, [], [], sheet_names=["x"] * 3,
                             sheet_files=files)

    def test_a_label_lists_each_file_it_is_drawn_in_once(self):
        (net,) = self.nets(["/p/a/x", "/p/b/x", "/p/b/x"]).values()
        drawn = {lbl["name"]: lbl["_sheet_name"] for lbl in net["labels"]}
        self.assertEqual(drawn, {"A": {"/p/a/x", "/p/b/x"}, "/0/B": {"/p/a/x"},
                                 "/1/B": {"/p/b/x"}, "/2/B": {"/p/b/x"}})

    def test_the_files_are_stripped_from_the_output_labels(self):
        nets = self.nets(["/p/a/x", "/p/b/x", "/p/b/x"])
        strip_net_label_internals(nets)
        self.assertEqual({k for net in nets.values() for lbl in net["labels"] for k in lbl},
                         {"name", "type"})


if __name__ == "__main__":
    unittest.main()
