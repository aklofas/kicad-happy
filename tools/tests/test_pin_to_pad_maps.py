"""KiCad 11 pin-to-pad maps: each symbol pin is reported on the footprint pad KiCad connects it to.

Expected values follow SCH_PIN::GetEffectivePadNumber (eeschema/sch_pin.cpp) and match
kicad-cli-nightly 10.99 `sch export netlist`, default and `--variant ALT`, on the same sheets:
the active variant's pin_map_override, else the symbol's (a variant without one keeps the
symbol's); a delegating unit takes unit 1's; identity keeps the pin numbers and ignores the
edits; a named map, else (also when the named map is missing) the map associated with the
symbol's footprint; the first instance edit for a pin beats the map.  The pad is the reported
pin number (nets, pin_nets); the pin name and pin_uuids stay the symbol's."""
import io, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))

from schematic.pipeline import analyze_schematic  # noqa: E402

ROOT_UUID = "6b2c0000-0000-4000-8000-000000000001"
FP1 = "Connector_PinHeader_1.00mm:PinHeader_1x03_P1.00mm_Horizontal"
FP2 = "Connector_Audio:Jack_3.5mm_CUI_SJ-3524-SMT_Horizontal"
FP3 = "Package_TO_SOT_SMD:SOT-89-3"
FPX = "Package_TO_SOT_SMD:SOT-23"
FPD = "Package_TO_SOT_SMD:SOT-363_SC-70-6"
FPJ = "Jumper:SolderJumper-3_P1.3mm_Open_RoundedPad1.0x1.5mm"

# Pin number -> (x, y, angle) in the symbol (math-up), as KiCad's Device:Q_NPN draws B, C and E
Q_PINS = {"B": (-5.08, 0, 0), "C": (2.54, 5.08, 270), "E": (2.54, -5.08, 90)}
DUAL_PINS = {1: {"B1": Q_PINS["B"], "C1": Q_PINS["C"], "E1": Q_PINS["E"]},
             2: {"B2": Q_PINS["B"], "C2": Q_PINS["C"], "E2": Q_PINS["E"]}}
JMP_PINS = {"1": (-5.08, 0, 0), "2": (0, 5.08, 270), "3": (5.08, 0, 180)}

# Device:Q_NPN's maps in KiCad's qa kitchen-sink schematic, plus map3 with a stacked pad
Q_MAPS = f'''(associated_footprints (footprint "{FP1}" (map "map1")) (footprint "{FP2}" (map "map2"))
   (footprint "{FP3}" (map "map3")))
  (pin_maps (pin_map "map1" (entry "B" "1") (entry "C" "2") (entry "E" "3"))
   (pin_map "map2" (entry "B" "R") (entry "C" "S") (entry "E" "Tprime"))
   (pin_map "map3" (entry "B" "1") (entry "C" "2") (entry "E" "[3,4]")))'''


def _pin(number, at, name=None, pin_type="passive"):
    x, y, a = at
    return (f'(pin {pin_type} line (at {x} {y} {a}) (length 2.54) (name "{number if name is None else name}")'
            f' (number "{number}"))')


def _lib(lib_id, units, extra="", value=None, footprint=""):
    """A library symbol; *units* maps unit -> pin texts."""
    short = lib_id.split(":")[1]
    subs = " ".join(f'(symbol "{short}_{u}_1" {" ".join(pins)})' for u, pins in units.items())
    return (f'(symbol "{lib_id}" (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes))'
            f' (exclude_from_sim no) (in_bom yes) (on_board yes)'
            f' (property "Reference" "Q" (at 0 0 0)) (property "Value" "{value or short}" (at 0 0 0))'
            f' (property "Footprint" "{footprint}" (at 0 0 0) (hide yes))'
            f' (property "Datasheet" "" (at 0 0 0) (hide yes)) {extra} {subs})')


def _q_npn(lib_id="Device:Q_NPN", maps=Q_MAPS, names=("B", "C", "E"), e_type="passive", footprint=""):
    pins = [_pin("B", Q_PINS["B"], names[0], "input"), _pin("C", Q_PINS["C"], names[1]),
            _pin("E", Q_PINS["E"], names[2], e_type)]
    return _lib(lib_id, {1: pins}, maps, footprint=footprint)


LIB_Q = _q_npn()
# The two alternate symbols the sheet's variant names (symbol_override): same pins, new pin
# names, no maps; Q_NPN_BAD types E power_in
LIB_Q_ALT = _q_npn("Test:Q_NPN_ALT", "", ("BASE", "COLL", "EMIT"), footprint=FPX)
LIB_Q_BAD = _q_npn("Test:Q_NPN_BAD", "", ("BASE", "COLL", "EMIT"), "power_in", FPX)
LIB_Q_PLAIN = _q_npn("Test:Q_PLAIN", "")
LIB_DUAL = _lib("Test:Q_DUAL", {u: [_pin(n, at) for n, at in pins.items()] for u, pins in DUAL_PINS.items()},
                f'(associated_footprints (footprint "{FPD}" (map "dual")))'
                ' (pin_maps (pin_map "dual" (entry "B1" "2") (entry "C1" "6") (entry "E1" "1")'
                ' (entry "B2" "5") (entry "C2" "3") (entry "E2" "4")))')
LIB_JMP = _lib("Test:JMP3", {1: [_pin(n, at) for n, at in JMP_PINS.items()]},
               f'(jumper_pin_groups ("1" "2")) (associated_footprints (footprint "{FPJ}" (map "j")))'
               ' (pin_maps (pin_map "j" (entry "1" "A") (entry "2" "B") (entry "3" "C")))')


class _Ids:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return "6b2c%04x-0000-4000-8000-%012x" % (self.n, self.n)


def _place(uid, lib_id, ref, x, y, footprint, pins, *, extra="", variant="", unit=1, labelled=None):
    """A placed symbol at (x, y) with a local label "<ref>_<pin>" on each of *pins* (number ->
    symbol offset), or on the *labelled* ones."""
    var = f' (variant (name "ALT") {variant})' if variant else ""
    pin_list = " ".join(f'(pin "{n}" (uuid "{uid()}"))' for n in pins)
    text = (f'(symbol (lib_id "{lib_id}") (at {x} {y} 0) (unit {unit}) (body_style 1)'
            f' (exclude_from_sim no) (in_bom yes) (on_board yes) (in_pos_files yes) (dnp no) {extra}'
            f' (uuid "{uid()}") (property "Reference" "{ref}" (at {x + 5} {y - 2} 0))'
            f' (property "Value" "{lib_id.split(":")[1]}" (at {x + 5} {y + 2} 0))'
            f' (property "Footprint" "{footprint}" (at {x} {y} 0) (hide yes))'
            f' (property "Datasheet" "" (at {x} {y} 0) (hide yes)) {pin_list}'
            f' (instances (project "pm" (path "/{ROOT_UUID}" (reference "{ref}") (unit {unit}){var}))))')
    labels = [f'(label "{ref}_{n}" (at {x + px:.2f} {y - py:.2f} 0) (effects (font (size 1.27 1.27)))'
              f' (uuid "{uid()}"))' for n, (px, py, _a) in pins.items() if labelled is None or n in labelled]
    return [text] + labels


def _doc(libs, items, version=20261025):
    return (f'(kicad_sch (version {version}) (generator "eeschema") (generator_version "10.99")'
            f' (uuid "{ROOT_UUID}") (paper "A3")\n(lib_symbols {" ".join(libs)})\n' + "\n".join(items)
            + '\n(sheet_instances (path "/" (page "1"))))\n')


# The pm sheet: one transistor per mode.  ref, footprint, placed-symbol tokens, ALT variant tokens, lib id
PM = [
    ("Q1", FP1, "", "", "Device:Q_NPN"),                                         # map1 by footprint
    ("Q2", FP2, "", "", "Device:Q_NPN"),                                         # map2 by footprint
    ("Q3", FPX, "", "", "Device:Q_NPN"),                                         # no association
    ("Q4", FP1, "(pin_map_override (mode identity))", "", "Device:Q_NPN"),
    ("Q5", FP1, '(pin_map_override (mode named_map) (map "map2"))', "", "Device:Q_NPN"),
    ("Q6", FP1, '(pin_map_override (mode library_default) (edit "B" "9"))', "", "Device:Q_NPN"),
    ("Q7", FP3, "", "", "Device:Q_NPN"),                                         # E on the stacked pad [3,4]
    ("Q8", FP1, "", '(pin_map_override (mode named_map) (map "map2"))', "Device:Q_NPN"),
    ("Q9", "", "", "", "Device:Q_NPN"),                                          # no footprint
    ("Q10", FPX, "", '(symbol_override "Test:Q_NPN_ALT")', "Device:Q_NPN"),
    ("Q11", FPX, "", '(symbol_override "Test:Q_NPN_BAD")', "Device:Q_NPN"),
    ("Q12", FP1, "(pin_map_override (mode delegate))", "", "Device:Q_NPN"),      # no unit-1 sibling
]
# Pads of B, C and E per reference in kicad-cli-nightly's netlist of the pm sheet
PM_PADS = {"Q1": "1 2 3", "Q2": "R S Tprime", "Q3": "B C E", "Q4": "B C E", "Q5": "R S Tprime",
           "Q6": "9 2 3", "Q7": "1 2 3,4", "Q8": "1 2 3", "Q9": "B C E", "Q10": "B C E", "Q11": "B C E",
           "Q12": "1 2 3"}
PM_PADS_ALT = dict(PM_PADS, Q8="R S Tprime")


def _expected(ref, pads, pins=("B", "C", "E")):
    return {(pad, f"{ref}_{pin}") for pin, group in zip(pins, pads.split()) for pad in group.split(",")}


class _Sheet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kh-pinmap-")
        self.uid = _Ids()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, libs, items, version=20261025):
        path = os.path.join(self.tmp, "pm.kicad_sch")
        with open(path, "w", encoding="utf-8") as f:
            f.write(_doc(libs, items, version))
        with open(os.path.join(self.tmp, "pm.kicad_pro"), "w", encoding="utf-8") as f:
            f.write('{"meta": {"filename": "pm.kicad_pro", "version": 3},'
                    ' "schematic": {"variants": [{"description": "alternate", "name": "ALT"}]},'
                    f' "sheets": [["{ROOT_UUID}", "Root"]]}}\n')
        return path

    def analyze(self, path, variant=None):
        with redirect_stderr(io.StringIO()):
            return analyze_schematic(path, variant=variant)

    @staticmethod
    def pins_by_ref(result):
        out = {}
        for name, net in result["nets"].items():
            for p in net.get("pins", []):
                out.setdefault(p["component"], set()).add((p["pin_number"], name.lstrip("/")))
        return out

    @staticmethod
    def component(result, ref, unit=None):
        return next(c for c in result["components"]
                    if c["reference"] == ref and (unit is None or c.get("unit") == unit))


class PinToPadMaps(_Sheet):
    def pm_sheet(self):
        items = []
        for i, (ref, fp, extra, var, lib_id) in enumerate(PM):
            items += _place(self.uid, lib_id, ref, 40 + 30 * (i % 4), 40 + 30 * (i // 4), fp, Q_PINS,
                            extra=extra, variant=var)
        return self.write((LIB_Q, LIB_Q_ALT, LIB_Q_BAD), items)

    def test_every_mode_matches_kicad(self):
        path = self.pm_sheet()
        for variant, table in ((None, PM_PADS), ("ALT", PM_PADS_ALT)):
            result = self.analyze(path, variant)
            got = self.pins_by_ref(result)
            for ref, pads in table.items():
                with self.subTest(variant=variant, ref=ref):
                    self.assertEqual(got.get(ref), _expected(ref, pads))
        result = self.analyze(path)
        q6 = self.component(result, "Q6")
        self.assertEqual(q6["pin_nets"], {"9": "Q6_B", "2": "Q6_C", "3": "Q6_E"})
        self.assertEqual(set(q6["pin_uuids"]), {"B", "C", "E"})
        names = {p["pin_number"]: p["pin_name"] for net in result["nets"].values()
                 for p in net.get("pins", []) if p["component"] == "Q6"}
        self.assertEqual(names, {"9": "B", "2": "C", "3": "E"})
        q7 = self.component(result, "Q7")
        self.assertEqual(q7["pin_nets"]["3"], "Q7_E")
        self.assertEqual(q7["pin_nets"]["4"], "Q7_E")
        self.assertTrue(all(not k.startswith("_pin") for c in result["components"] for k in c))
        # The stacked pad is one symbol pin, so its net is a single-pin net like the others
        # (kicad-cli 11.0.0-rc1 ERC reports the label of each)
        lone = {f["nets"][0]: f["pins"] for f in result["findings"] if f["rule_id"] == "NT-001"}
        self.assertEqual(lone["Q7_E"], ["Q7.3"])
        self.assertEqual(len(lone), 3 * len(PM))

    def test_symbol_without_maps_keeps_its_numbers(self):
        path = self.write((LIB_Q_PLAIN,), _place(self.uid, "Test:Q_PLAIN", "Q1", 40, 40, FP1, Q_PINS))
        for variant in (None, "ALT"):
            result = self.analyze(path, variant)
            self.assertEqual(self.pins_by_ref(result)["Q1"], _expected("Q1", "B C E"))
            self.assertEqual(self.component(result, "Q1")["pin_nets"], {"B": "Q1_B", "C": "Q1_C", "E": "Q1_E"})

    def test_identity_ignores_edits_and_a_missing_map_follows_the_footprint(self):
        cases = [
            ("Q1", "Device:Q_NPN", FP1, '(pin_map_override (mode identity) (edit "B" "9"))', "B C E"),
            ("Q2", "Device:Q_NPN", FP1, '(pin_map_override (mode named_map) (map "gone"))', "1 2 3"),
            ("Q3", "Device:Q_NPN", FP2, '(pin_map_override (mode named_map) (map "gone") (edit "C" "7")'
                                        ' (edit "C" "8"))', "R 7 Tprime"),
            ("Q4", "Device:Q_NPN", FPX, '(pin_map_override (mode library_default) (edit "E" "5"))', "B C 5"),
            ("Q5", "Test:Q_PLAIN", FP1, '(pin_map_override (mode library_default) (edit "B" "1"))', "1 C E"),
        ]
        items = []
        for i, (ref, lib_id, fp, extra, _pads) in enumerate(cases):
            items += _place(self.uid, lib_id, ref, 40 + 30 * i, 40, fp, Q_PINS, extra=extra)
        got = self.pins_by_ref(self.analyze(self.write((LIB_Q, LIB_Q_PLAIN), items)))
        for ref, _lib_id, _fp, _extra, pads in cases:
            with self.subTest(ref=ref):
                self.assertEqual(got.get(ref), _expected(ref, pads))

    def test_mapped_multi_unit_symbol_has_no_missing_unit_record(self):
        # Unit 2 delegates, so unit 1's edit sets its B2 pad
        items = (_place(self.uid, "Test:Q_DUAL", "Q1", 40, 40, FPD, DUAL_PINS[1], unit=1,
                        extra='(pin_map_override (mode library_default) (edit "B2" "9"))')
                 + _place(self.uid, "Test:Q_DUAL", "Q1", 80, 40, FPD, DUAL_PINS[2], unit=2,
                          extra="(pin_map_override (mode delegate))"))
        result = self.analyze(self.write((LIB_DUAL,), items))
        self.assertEqual(self.pins_by_ref(result)["Q1"],
                         _expected("Q1", "2 6 1", ("B1", "C1", "E1")) | _expected("Q1", "9 3 4", ("B2", "C2", "E2")))
        self.assertEqual(self.component(result, "Q1", 2)["pin_nets"], {"9": "Q1_B2", "3": "Q1_C2", "4": "Q1_E2"})
        self.assertFalse([w for w in result.get("pin_coverage_warnings", []) if w["component"] == "Q1"])
        self.assertFalse([w for w in result.get("instance_consistency_warnings", [])
                          if w.get("component") == "Q1"])

    def test_jumper_group_on_mapped_pins_still_joins(self):
        items = _place(self.uid, "Test:JMP3", "JP1", 40, 40, FPJ, JMP_PINS, labelled=("1", "3"))
        result = self.analyze(self.write((LIB_JMP,), items))
        self.assertEqual(self.pins_by_ref(result)["JP1"], {("A", "JP1_1"), ("B", "JP1_1"), ("C", "JP1_3")})

    def test_escaped_stacked_pad_text_splits_as_kicad_11(self):
        # Pad text "[3\,4,5]" is the pads 3,4 and 5, "[B\,C]" the one pad B,C, which the jumper group joins
        q = _lib("Test:Q_ESC", {1: [_pin("B", Q_PINS["B"], pin_type="input"), _pin("C", Q_PINS["C"]),
                                    _pin("E", Q_PINS["E"])]},
                 f'(associated_footprints (footprint "{FP3}" (map "m")))'
                 ' (pin_maps (pin_map "m" (entry "B" "1") (entry "C" "2") (entry "E" "[3\\\\,4,5]")))')
        jmp = _lib("Test:JMP_ESC", {1: [_pin(n, at) for n, at in JMP_PINS.items()]},
                   f'(jumper_pin_groups ("1" "2")) (associated_footprints (footprint "{FPJ}" (map "j")))'
                   ' (pin_maps (pin_map "j" (entry "1" "A") (entry "2" "[B\\\\,C]") (entry "3" "E")))')
        items = (_place(self.uid, "Test:Q_ESC", "Q1", 40, 40, FP3, Q_PINS)
                 + _place(self.uid, "Test:JMP_ESC", "JP1", 80, 40, FPJ, JMP_PINS, labelled=("1", "3")))
        result = self.analyze(self.write((q, jmp), items))
        got = self.pins_by_ref(result)
        self.assertEqual(got["Q1"], {("1", "Q1_B"), ("2", "Q1_C"), ("3,4", "Q1_E"), ("5", "Q1_E")})
        self.assertEqual(got["JP1"], {("A", "JP1_1"), ("B,C", "JP1_1"), ("E", "JP1_3")})
        self.assertFalse([w for w in result.get("pin_coverage_warnings", []) if w["component"] == "Q1"])

    def wide_diode(self, version):
        """VD1: three pins, E mapped onto the four pads 3 to 6."""
        lib = _lib("Test:VDX", {1: [_pin("B", Q_PINS["B"], pin_type="input"), _pin("C", Q_PINS["C"]),
                                    _pin("E", Q_PINS["E"])]},
                   f'(associated_footprints (footprint "{FP3}" (map "m")))'
                   ' (pin_maps (pin_map "m" (entry "B" "1") (entry "C" "2") (entry "E" "[3-6]")))')
        result = self.analyze(self.write((lib,), _place(self.uid, "Test:VDX", "VD1", 40, 40, FP3, Q_PINS),
                                         version))
        return self.component(result, "VD1"), self.pins_by_ref(result)["VD1"]

    def test_part_is_classified_by_its_pads(self):
        # kicad-cli 11.0.0-rc1 lists six nodes for VD1: more contacts than a diode on a VD
        # reference has
        vd1, pins = self.wide_diode(20261025)
        self.assertEqual(len(pins), 6)
        self.assertEqual(vd1["type"], "other")

    def test_kicad_10_format_part_is_classified_by_its_symbol_pins(self):
        vd1, pins = self.wide_diode(20260306)
        self.assertEqual(len(pins), 6)
        self.assertEqual(vd1["type"], "diode")

    def test_variant_without_an_override_keeps_the_symbols(self):
        items = _place(self.uid, "Device:Q_NPN", "Q1", 40, 40, FP1, Q_PINS,
                       extra='(pin_map_override (mode named_map) (map "map2"))', variant="(dnp yes)")
        path = self.write((LIB_Q,), items)
        for variant in (None, "ALT"):
            result = self.analyze(path, variant)
            self.assertEqual(self.pins_by_ref(result)["Q1"], _expected("Q1", "R S Tprime"))
        self.assertTrue(self.component(result, "Q1")["dnp"])


class OpAmpUnitsUnderAPinMap(_Sheet):
    """A dual op-amp whose map moves its pins is still read per unit (pins are numbered by pad)."""
    FP = "Package_SO:SOIC-8_SWAP"
    SWAP = ' (pin_maps (pin_map "m" (entry "1" "7") (entry "2" "6") (entry "3" "5") (entry "5" "3") (entry "6" "2") (entry "7" "1")))'

    def sheet(self, mapped, named):
        def pins(side):
            return {n: (at, nm if named else "", t) for n, (at, nm, t) in side.items()}
        a = pins({"3": ((-5.08, 2.54, 0), "+", "input"), "2": ((-5.08, -2.54, 0), "-", "input"),
                  "1": ((5.08, 0, 180), "OUT", "output")})
        b = pins({"5": ((-5.08, 2.54, 0), "+", "input"), "6": ((-5.08, -2.54, 0), "-", "input"),
                  "7": ((5.08, 0, 180), "OUT", "output")})
        pw = pins({"8": ((0, 5.08, 270), "V+", "power_in"), "4": ((0, -5.08, 90), "V-", "power_in")})
        units = {u: [_pin(n, at, nm, t) for n, (at, nm, t) in d.items()] for u, d in ((1, a), (2, b), (3, pw))}
        maps = f'(associated_footprints (footprint "{self.FP}" (map "m")))' + self.SWAP if mapped else ""
        passive = {"1": (0, 3.81, 270), "2": (0, -3.81, 90)}
        lib_r = _lib("Device:R", {1: [_pin(n, at) for n, at in passive.items()]}, value="R")
        lib_c = _lib("Device:C", {1: [_pin(n, at) for n, at in passive.items()]}, value="C")

        def put(lib_id, ref, x, y, fp, pin_at, value, nets, unit=1):
            text, *labels = _place(self.uid, lib_id, ref, x, y, fp, pin_at, unit=unit)
            text = text.replace(f'(property "Value" "{lib_id.split(":")[1]}"', f'(property "Value" "{value}"', 1)
            for n, net in nets.items():
                labels = [lb.replace(f'(label "{ref}_{n}"', f'(label "{net}"', 1) for lb in labels]
            return [text] + labels
        op = {n: at for n, (at, _nm, _t) in a.items()}
        items = (put("Test:LM358", "U1", 100, 100, self.FP, op, "LM358", {"3": "GND", "2": "INV", "1": "OUT"})
                 + put("Test:LM358", "U1", 100, 150, self.FP, {n: at for n, (at, _nm, _t) in pw.items()}, "LM358",
                       {"8": "+5V", "4": "GND"}, unit=3)
                 + put("Device:R", "R1", 150, 100, "Resistor_SMD:R_0603", passive, "100k", {"1": "OUT", "2": "INV"})
                 + put("Device:R", "R2", 180, 100, "Resistor_SMD:R_0603", passive, "10k", {"1": "INV", "2": "SIG"})
                 + put("Device:C", "C1", 210, 100, "Capacitor_SMD:C_0603", passive, "100n", {"1": "OUT", "2": "INV"}))
        lib_op = _lib("Test:LM358", units, maps, value="LM358")
        return self.write((lib_op, lib_r, lib_c), items)

    def test_inverting_stage_reads_the_same_with_and_without_the_map(self):
        for named in (True, False):
            for mapped in (False, True):
                with self.subTest(named=named, mapped=mapped):
                    result = self.analyze(self.sheet(mapped, named))
                    oa = [f for f in result["findings"] if f["rule_id"] == "OA-DET"]
                    self.assertTrue(any("inverting" in f["summary"] and "non" not in f["summary"] for f in oa),
                                    [f["summary"] for f in oa])
                    self.assertEqual([f["summary"] for f in result["findings"] if f["rule_id"] == "RC-DET"], [])


if __name__ == "__main__":
    unittest.main()
