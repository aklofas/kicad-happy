"""Unit tests for verify_jlc_orientation.py (zero external dependencies)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("verify_jlc_orientation.py")
_SPEC = importlib.util.spec_from_file_location("verify_jlc_orientation", SCRIPT)
assert _SPEC and _SPEC.loader
vo = importlib.util.module_from_spec(_SPEC)
sys.modules["verify_jlc_orientation"] = vo
_SPEC.loader.exec_module(vo)


def _write_cache(cache_dir: Path, lcsc: str, source: str, payload: dict) -> None:
    vo._store_cache(vo.cache_path(cache_dir, lcsc, source), source, f"https://example.test/{lcsc}", payload)


def _pro_payload(lcsc: str, title: str, pads: list[tuple[str, float, float]], pin_names: dict[str, str] | None = None) -> dict:
    pad_lines = [
        json.dumps(["PAD", "", "0", "0", 1, num, round(x / 0.0254, 4), round(y / 0.0254, 4)])
        for num, x, y in pads
    ]
    sym_lines = []
    for idx, (num, name) in enumerate((pin_names or {}).items(), start=1):
        pid = f"e{idx}"
        sym_lines.append(json.dumps(["ATTR", f"a{idx}n", pid, "NUMBER", num]))
        sym_lines.append(json.dumps(["ATTR", f"a{idx}m", pid, "NAME", name]))
    return {
        "result": {
            "productList": [{
                "number": lcsc,
                "device_info": {
                    "footprint_info": {"title": title, "dataStr": "\n".join(pad_lines)},
                    "symbol_info": {"dataStr": "\n".join(sym_lines)},
                },
            }]
        }
    }


def _std_payload(title: str, pads: list[tuple[str, float, float]], pin_names: dict[str, str] | None = None) -> dict:
    # Standard coordinates are 10-mil units with Y-down relative to head (x0, y0).
    shapes = [
        f"PAD~RECT~{100 + x / 0.254:.4f}~{100 - y / 0.254:.4f}~0~0~1~0~{num}"
        for num, x, y in pads
    ]
    sym_shapes = [
        f"P~show~0~{num}~0~0~0~p{idx}^^0~0~0~0~{name}"
        for idx, (num, name) in enumerate((pin_names or {}).items(), start=1)
    ]
    return {
        "result": {
            "packageDetail": {
                "title": title,
                "dataStr": {"head": {"x": 100, "y": 100}, "shape": shapes},
            },
            "dataStr": {"shape": sym_shapes},
        }
    }


class VerifyJlcOrientationTests(unittest.TestCase):
    def test_pro_and_standard_parsers_agree(self) -> None:
        pads = [("1", -0.95, -1.15), ("2", 0.0, -1.15), ("3", 0.95, -1.15),
                ("4", 0.95, 1.15), ("5", 0.0, 1.15), ("6", -0.95, 1.15)]
        pro_title, pro = vo.parse_pro_pads(_pro_payload("C990001", "sot-23-6", pads), "C990001")
        std_title, std = vo.parse_standard_pads(_std_payload("SOT-23-6", pads))
        self.assertEqual(pro_title, "sot-23-6")
        self.assertEqual(std_title, "SOT-23-6")
        cross = vo.crosscheck_pro_vs_standard(pro, std)
        self.assertTrue(cross["match"])
        self.assertAlmostEqual(cross["rms_mm"], 0.0, places=3)

    def test_top_and_bottom_mirror_transform(self) -> None:
        src = [vo.PadPoint("1", -1.2, 0.3), vo.PadPoint("2", 0.8, 1.1), vo.PadPoint("3", 0.4, -1.4)]
        for side in ("top", "bottom"):
            target = [vo._transform(p, 135, side == "bottom") for p in src]
            solved = vo.solve_orientation(src, target, side)
            self.assertTrue(solved["ok"], solved)
            self.assertEqual(solved["solved_cpl_rotation"], 135.0)
        # Bottom cloud solved as top must fail
        wrong_side = vo.solve_orientation(src, [vo._transform(p, 135, True) for p in src], "top")
        self.assertFalse(wrong_side["ok"])

    def test_led_symbol_ka_polarity_reverses_1a_2k_library_convention(self) -> None:
        # EasyEDA LED numbers 1=A (+0.75), 2=K (-0.75); KiCad LED is 1=K, 2=A.
        pro = _pro_payload("C990002", "led0603-r-rd", [("1", 0.75, 0.0), ("2", -0.75, 0.0)], {"1": "A", "2": "K"})
        _, pads = vo.parse_pro_pads(pro, "C990002")
        names = vo.parse_pro_pin_names(pro, "C990002")
        norm, role_map, src = vo.normalize_library_pads(pads, names, "LED_0603_1608Metric")
        self.assertEqual(src, "symbol_diode_ka_polarity")
        self.assertEqual(role_map, {"2": "1", "1": "2"})
        # KiCad bottom-side pad 1 (K) on left, pad 2 (A) on right -> bottom viewer K right, A left -> 180 deg
        pcb = [vo.PadPoint("1", -0.79, 0.0), vo.PadPoint("2", 0.79, 0.0)]
        solved = vo.solve_orientation(norm, pcb, "bottom")
        self.assertTrue(solved["ok"], solved)
        self.assertEqual(solved["solved_cpl_rotation"], 180.0)

    def test_to252_symbol_gnd_tab_maps_pad_4_to_2(self) -> None:
        pads = [vo.PadPoint("1", -3.48, 2.29), vo.PadPoint("3", -3.48, -2.29), vo.PadPoint("4", 3.48, 0.0)]
        norm, role_map, src = vo.normalize_library_pads(
            pads, {"1": "IN", "3": "OUT", "4": "GND"}, "TO-252-2"
        )
        self.assertEqual(src, "symbol_to252_gnd_tab")
        self.assertEqual(role_map, {"1": "1", "4": "2", "3": "3"})
        self.assertEqual({p.number for p in norm}, {"1", "2", "3"})

    def test_copper_filter_excludes_paste_only_helper_pads(self) -> None:
        copper = vo.PcbPad("61", "smd", 0.0, 0.0, ("B.Cu", "B.Mask"), "GND")
        paste = vo.PcbPad("", "smd", 0.5, 0.5, ("B.Paste",), "")
        npth = vo.PcbPad("", "np_thru_hole", 1.0, 1.0, ("*.Cu", "*.Mask"), "")
        self.assertTrue(vo.is_copper_pad(copper))
        self.assertFalse(vo.is_copper_pad(paste))
        self.assertFalse(vo.is_copper_pad(npth))

    def test_segmented_ep_collapses_only_when_library_has_single_pad(self) -> None:
        pcb = [vo.PadPoint("1", -2.0, 0.0), vo.PadPoint("61", -0.5, 0.0), vo.PadPoint("61", 0.5, 0.0)]
        lib = [vo.PadPoint("1", -2.0, 0.0), vo.PadPoint("61", 0.0, 0.0)]
        collapsed, audit = vo.collapse_segmented_pads(pcb, lib)
        self.assertEqual(len(collapsed), 2)
        self.assertEqual(audit[0]["number"], "61")
        self.assertEqual(audit[0]["shape_count"], 2)

    def test_strict_rms_limit_and_cache_tamper_detection(self) -> None:
        src = [vo.PadPoint("1", -0.5, 0.0), vo.PadPoint("2", 0.5, 0.0)]
        ok = vo.solve_orientation(src, [vo.PadPoint("1", -0.649, 0.0), vo.PadPoint("2", 0.649, 0.0)], "top")
        bad = vo.solve_orientation(src, [vo.PadPoint("1", -0.650, 0.0), vo.PadPoint("2", 0.650, 0.0)], "top")
        self.assertTrue(ok["ok"])
        self.assertFalse(bad["ok"])

        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            p = vo.cache_path(cache, "C123", "pro")
            p.write_text(json.dumps({
                "schema_version": 1, "source": "pro", "url": "https://example.test",
                "payload_sha256": "0" * 64, "payload": {},
            }), encoding="utf-8")
            with self.assertRaises(vo.CacheError):
                vo.read_cache(cache, "C123", "pro")

    def test_end_to_end_cli_pass_and_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            pcb = d / "board.kicad_pcb"
            # Minimal KiCad 9/10 PCB: bottom-side D1 (LED) at 0 deg + unpolarized R1
            pcb.write_text(
                '(kicad_pcb (version 20240108)\n'
                '  (net 0 "") (net 1 "/LED_K") (net 2 "/LED_A")\n'
                '  (gr_rect (start 0 0) (end 40 20) (layer "Edge.Cuts"))\n'
                '  (footprint "LED_SMD:LED_0603_1608Metric" (layer "B.Cu") (at 10 10 0)\n'
                '    (property "Reference" "D1")\n'
                '    (pad "1" smd roundrect (at -0.78 0) (size 0.8 0.8) (layers "B.Cu" "B.Mask" "B.Paste") (net 1 "/LED_K"))\n'
                '    (pad "2" smd roundrect (at 0.78 0) (size 0.8 0.8) (layers "B.Cu" "B.Mask" "B.Paste") (net 2 "/LED_A"))\n'
                '  )\n'
                '  (footprint "Resistor_SMD:R_0603_1608Metric" (layer "B.Cu") (at 20 10 0)\n'
                '    (property "Reference" "R1")\n'
                '    (pad "1" smd roundrect (at -0.78 0) (size 0.8 0.8) (layers "B.Cu") (net 1 "/LED_K"))\n'
                '    (pad "2" smd roundrect (at 0.78 0) (size 0.8 0.8) (layers "B.Cu") (net 2 "/LED_A"))\n'
                '  )\n'
                ')\n',
                encoding="utf-8",
            )
            bom = d / "bom.csv"
            bom.write_text(
                "Comment,Designator,Footprint,LCSC Part #,MPN\n"
                "LED,D1,LED_0603_1608Metric,C990002,LED_0603_TEST\n"
                "10k,R1,R_0603_1608Metric,C990003,RES_0603_10K\n",
                encoding="utf-8",
            )
            cpl_ok = d / "cpl_ok.csv"
            cpl_ok.write_text(
                "Designator,Val,Package,Mid X,Mid Y,Rotation,Layer\n"
                "D1,LED,LED_0603_1608Metric,10.0mm,10.0mm,180.0,bottom\n"
                "R1,10k,R_0603_1608Metric,20.0mm,10.0mm,180.0,bottom\n",
                encoding="utf-8",
            )
            cpl_bad = d / "cpl_bad.csv"
            cpl_bad.write_text(
                "Designator,Val,Package,Mid X,Mid Y,Rotation,Layer\n"
                "D1,LED,LED_0603_1608Metric,10.0mm,10.0mm,0.0,bottom\n",
                encoding="utf-8",
            )
            cache = d / "cache"
            _write_cache(cache, "C990002", "pro", _pro_payload(
                "C990002", "led0603-r-rd", [("1", 0.75, 0.0), ("2", -0.75, 0.0)], {"1": "A", "2": "K"}
            ))
            _write_cache(cache, "C990002", "std", _std_payload(
                "LED0603-R-RD", [("1", 0.75, 0.0), ("2", -0.75, 0.0)], {"1": "A", "2": "K"}
            ))

            report = d / "report.json"
            card = d / "card.md"
            svg = d / "card.svg"
            res_ok = subprocess.run(
                [sys.executable, str(SCRIPT), "--pcb", str(pcb), "--bom", str(bom),
                 "--cpl", str(cpl_ok), "--cache-dir", str(cache),
                 "--report", str(report), "--reference-card", str(card), "--reference-svg", str(svg)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["pass"], 1)
            self.assertEqual(data["block"], 0)
            self.assertEqual(data["skipped_nonpolarized_passives"], 1)
            self.assertIn("/LED_K", card.read_text(encoding="utf-8"))
            self.assertIn("<svg", svg.read_text(encoding="utf-8"))

            res_bad = subprocess.run(
                [sys.executable, str(SCRIPT), "--pcb", str(pcb), "--bom", str(bom),
                 "--cpl", str(cpl_bad), "--cache-dir", str(cache)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(res_bad.returncode, 1)
            self.assertIn("CURRENT_CPL_DIFFERS_FROM_SOLVED", res_bad.stdout)


if __name__ == "__main__":
    unittest.main()
