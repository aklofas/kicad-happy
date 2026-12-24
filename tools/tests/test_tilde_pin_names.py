"""A library pin named "~" has no name in a file older than format 20250318 and in a KiCad 5
schematic; from 20250318 on the "~" is the name.
Expected values are KiCad 10.0.8 source (sch_io_kicad_sexpr_parser.cpp parseSymbolPin), where
kicad-cli 10.0.8 netlists of such files give those pins no pinfunction, unless a test says otherwise."""
import json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "kicad" / "scripts"))
sys.path.insert(0, str(ROOT))

from schematic import legacy_reader  # noqa: E402
from schematic.pipeline import analyze_legacy_schematic, analyze_schematic  # noqa: E402
from tools.tests._fixtures import fixture  # noqa: E402

UUID = "00000000-0000-4000-8000-0000000000e0"
OLD = (20211123, 20231120, 20250114, 20250317)


def u(n):
    return f"00000000-0000-4000-8000-{n:012d}"


def lib(name, pins, flags=""):
    """A library symbol; *pins* are (number, name, type, x, y, extra)."""
    body = " ".join(f'(pin {kind} line (at {x} {y} 0) (length 1.27) {extra} (name "{pname}") (number "{num}"))'
                    for num, pname, kind, x, y, extra in pins)
    short = name.split(":")[1]
    return (f'(symbol "{name}" {flags} (in_bom yes) (on_board yes) (property "Reference" "U" (at 0 0 0))'
            f' (property "Value" "{short}" (at 0 0 0)) (symbol "{short}_1_1" {body}))')


R_LIB = lib("Device:R", [("1", "~", "passive", 0, 3.81, ""), ("2", "~", "passive", 0, -3.81, "")])


def placed(uuid, lib_id, ref, value, x, y):
    return (f'(symbol (lib_id "{lib_id}") (at {x} {y} 0) (unit 1) (in_bom yes) (on_board yes)'
            f' (uuid "{uuid}") (property "Reference" "{ref}" (at {x} {y} 0))'
            f' (property "Value" "{value}" (at {x} {y} 0))'
            f' (instances (project "t" (path "/{UUID}" (reference "{ref}") (unit 1)))))')


def sch(version, libs, body, uuid=UUID):
    return (f'(kicad_sch (version {version}) (generator "eeschema") (uuid "{uuid}") (paper "A4")'
            f' (lib_symbols {" ".join(libs)}) {body} (sheet_instances (path "/" (page "1"))))\n')


def analyze(text, name="t.kicad_sch", files=None):
    with tempfile.TemporaryDirectory() as tmp:
        for fname, content in {name: text, **(files or {})}.items():
            with open(os.path.join(tmp, fname), "w", encoding="utf-8") as f:
                f.write(content)
        run = analyze_schematic if name.endswith(".kicad_sch") else analyze_legacy_schematic
        with redirect_stderr(StringIO()):
            return run(os.path.join(tmp, name))


def pin_names(result):
    return {f"{p['component']}.{p['pin_number']}": p["pin_name"]
            for net in result["nets"].values() for p in net["pins"]}


def one_resistor(version):
    return sch(version, [R_LIB], placed(u(1), "Device:R", "R3", "1k", 50, 50))


class KiCadFileTest(unittest.TestCase):
    def test_tilde_is_no_name_before_20250318(self):
        for version in OLD:
            with self.subTest(version=version):
                self.assertEqual(pin_names(analyze(one_resistor(version))), {"R3.1": "", "R3.2": ""})

    def test_tilde_is_the_name_from_20250318(self):
        for version in (20250318, 20260306):
            with self.subTest(version=version):
                self.assertEqual(pin_names(analyze(one_resistor(version))), {"R3.1": "~", "R3.2": "~"})

    def test_overbar_names_do_not_change(self):
        names = ("~{RESET}", "~RESET~", "~CS", "D~", "~~")
        ic = lib("t:IC", [(str(i), n, "input", -10, 5 * i, "") for i, n in enumerate(names)])
        got = pin_names(analyze(sch(20231120, [ic], placed(u(1), "t:IC", "U1", "IC", 50, 50))))
        self.assertEqual(got, {f"U1.{i}": n for i, n in enumerate(names)})

    def test_each_sheet_file_follows_its_own_format(self):
        child = (f'(sheet (at 100 80) (size 20 10) (uuid "{u(9)}") (property "Sheetname" "s" (at 0 0 0))'
                 ' (property "Sheetfile" "c.kicad_sch" (at 0 0 0)))')
        for root, sub in ((20250318, 20231120), (20231120, 20250318)):
            with self.subTest(root=root, sub=sub):
                got = pin_names(analyze(
                    sch(root, [R_LIB], placed(u(1), "Device:R", "R3", "1k", 50, 50) + child),
                    files={"c.kicad_sch": sch(sub, [R_LIB], placed(u(2), "Device:R", "R4", "1k", 50, 50)
                                              .replace(f'"/{UUID}"', f'"/{UUID}/{u(9)}"'), u(8))}))
                self.assertEqual(got, {f"R{n}.{p}": "" if v < 20250318 else "~"
                                       for n, v in ((3, root), (4, sub)) for p in (1, 2)})

    def test_single_pin_finding_does_not_print_the_tilde(self):
        found = [f for f in analyze(one_resistor(20231120))["findings"] if f["rule_id"] == "NT-001"]
        self.assertEqual(sorted(f["pins"][0] for f in found), ["R3.1", "R3.2"])
        for f in found:
            self.assertIn(f"only connects to {f['pins'][0]} (passive)", f["summary"])
            self.assertEqual((f["pin_name"], f["net_display_name"]), ("", f["nets"][0]))

    def test_power_symbol_with_an_unnamed_hidden_pin_keeps_its_value(self):
        # KiCad leaves this net without a name; the analyzer names it by the Value, not "~"
        pwr = lib("t:HV", [("1", "~", "power_in", 0, 0, "hide")], "(power)")
        text = sch(20230121, [R_LIB, pwr], placed(u(1), "Device:R", "R3", "1k", 50, 50)
                   + placed(u(2), "t:HV", "#PWR01", "HV_Range", 50, 46.19))
        nets = analyze(text)["nets"]
        self.assertIn("R3", {p["component"] for p in nets["HV_Range"]["pins"]})
        self.assertNotIn("~", nets)


class SameReadingTest(unittest.TestCase):
    """A file older than 20250318 gives one output whether its unnamed pins are written "~" or ""."""

    def output(self, text):
        result = analyze(text)
        for key in ("inputs", "capability_mode_ref", "file"):
            result.pop(key, None)
        return json.dumps(result, sort_keys=True)

    def test_fixtures(self):
        for name in ("determinism/usb_dual_esd.kicad_sch", "kh414/mpn_pn_fields.kicad_sch",
                     "multi-unit/dual_opamp.kicad_sch", "net_tie/net_tie.kicad_sch",
                     "simple-project/simple.kicad_sch", "topology_rail/can_vcc_rail.kicad_sch"):
            with self.subTest(name=name):
                text = fixture(*name.split("/")).read_text(encoding="utf-8")
                self.assertIn('(name "~"', text)
                self.assertEqual(self.output(text), self.output(text.replace('(name "~"', '(name ""')))


class LegacyTest(unittest.TestCase):
    """KiCad 5 schematics. Expected names are KiCad 5.1 library files, where "~" stands for no name."""

    def test_no_built_in_pin_is_named_tilde(self):
        from schematic.legacy_stock_symbols import STOCK_REGULATOR_PINS
        named = [(k, p["number"]) for k, pins in legacy_reader._STANDARD_LIB_PINS.items()
                 for p in pins if p["name"] == "~"]
        named += [(k, p[0]) for k, pins in STOCK_REGULATOR_PINS.items() for p in pins if p[1] == "~"]
        self.assertEqual(named, [])

    def test_built_in_resistor_pins_have_no_name(self):
        result = analyze(
            "EESchema Schematic File Version 4\nEELAYER 30 0\nEELAYER END\n$Descr A4 11693 8268\n$EndDescr\n"
            "$Comp\nL Device:R R3\nU 1 1 5F000001\nP 1000 1000\n"
            'F 0 "R3" H 0 0 50  0000 C CNN\nF 1 "1k" H 0 0 50  0000 C CNN\n'
            "\t1    1000 1000\n\t1    0    0    -1  \n$EndComp\n$EndSCHEMATC\n", "t.sch")
        self.assertEqual(pin_names(result), {"R3.1": "", "R3.2": ""})
        (comp,) = [c for c in result["components"] if c["reference"] == "R3"]
        self.assertEqual([p["name"] for p in comp["pins"]], ["", ""])


if __name__ == "__main__":
    unittest.main()
