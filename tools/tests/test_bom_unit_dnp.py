"""bom[] marks a multi-unit part DNP when any unit it lists is, as KiCad's BOM does.  A reference
that two parts share keeps its first symbol's flag."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.bom_stats import compute_statistics, generate_bom  # noqa: E402


def unit(ref, n, dnp, in_bom=True, lib_id="t:D2"):
    fields = dict.fromkeys(("footprint", "datasheet", "description", "mpn", "manufacturer",
                            "digikey", "mouser", "lcsc", "element14"), "")
    return dict(fields, reference=ref, value="D2", type="ic", unit=n, _unit_count=2, dnp=dnp,
                in_bom=in_bom, lib_id=lib_id)


def bom_of(*units):
    return [(line["references"], line["dnp"]) for line in generate_bom(list(units))]


class UnitDnpTest(unittest.TestCase):
    def test_any_unit_marks_the_part(self):
        for flags in ((False, True), (True, False), (True, True)):
            with self.subTest(flags=flags):
                parts = [unit("U1", n, dnp) for n, dnp in enumerate(flags, 1)]
                bom = generate_bom(parts)
                self.assertEqual([(b["references"], b["dnp"]) for b in bom], [(["U1"], True)])
                stats = compute_statistics(parts, {}, bom, [], [])
                self.assertEqual(stats["dnp_parts"], 1)
                self.assertEqual(stats["unique_parts"], 0)
                self.assertEqual(stats["missing_mpn"], [])
                self.assertEqual(stats["missing_footprint"], [])

    def test_the_part_leaves_the_fitted_line(self):
        parts = [unit("U1", 1, False), unit("U1", 2, True),
                 unit("U2", 1, False), unit("U2", 2, False)]
        self.assertEqual(bom_of(*parts), [(["U1"], True), (["U2"], False)])

    def test_a_unit_left_out_of_the_bom_does_not_count(self):
        self.assertEqual(bom_of(unit("U1", 1, False), unit("U1", 2, True, in_bom=False)),
                         [(["U1"], False)])

    def test_a_shared_reference_keeps_the_first_symbols_flag(self):
        for name, parts in (
                ("unannotated", (unit("U?", 1, False), unit("U?", 2, True))),
                ("unit placed twice", (unit("U1", 1, False), unit("U1", 1, True))),
                ("two symbols", (unit("U1", 1, False), unit("U1", 2, True, lib_id="t:X")))):
            with self.subTest(name):
                self.assertEqual(bom_of(*parts), [([parts[0]["reference"]], False)])


if __name__ == "__main__":
    unittest.main()
