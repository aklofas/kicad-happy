import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "datasheets"))


class Inputs(unittest.TestCase):
    def test_extract_parts_honours_id_keys_order_and_inclusion(self):
        from distributor_core.inputs import extract_parts
        bom = {"bom": [{"mpn": "", "element14": "94AK", "references": ["U1"], "value": "", "type": "ic"}]}
        self.assertEqual(extract_parts(bom, id_keys=("digikey", "mouser", "lcsc")), [])
        parts = extract_parts(bom, id_keys=("element14", "digikey", "mouser", "lcsc"))
        self.assertEqual(list(parts[0])[-4:], ["element14", "digikey", "mouser", "lcsc"])

    def test_is_real_mpn_truth_table(self):
        from distributor_core.inputs import is_real_mpn
        for s, ok in (("LM358DR", True), ("10k", False), ("1234", False), ("ABCD", False), ("", False), ("DNP", False), ("C14663", True),
                      ("X7R", False), ("C0G", False), ("50V", False), ("1kV", False),
                      ("X5R-0402", True), ("NP0402", True)):
            self.assertEqual(is_real_mpn(s), ok, s)

    def test_value_codes_and_value_combinations_are_not_mpns(self):
        from distributor_core.inputs import is_real_mpn
        for s in ("4k7", "4K7", "2u2", "4n7", "2R2", "1M5", "4K99", "100nF 50V", "4.7uF 0805",
                  "10K 1%", "1uF/16V", "10uF,25V", "100nF X7R", "3K3 0603", "7M8", "4M7", "4M7 1%"):
            self.assertFalse(is_real_mpn(s), s)

    def test_parts_shaped_like_value_codes_stay_mpns(self):
        from distributor_core.inputs import is_real_mpn
        for s in ("4N25", "4N35", "6N137", "1N4148", "1N914", "2N2222", "SOT-23", "MH1", "Conn_01x02",
                  "LM358 DR", "LM2596S-5.0/NOPB", "RC0603FR-0710KL", "BAT54S", "3V3", "1N 914", "2N 2222",
                  "78M05", "78M09", "79M12", "78M05CDT", "L78M05ABDT-TR", "78M05 5V"):
            self.assertTrue(is_real_mpn(s), s)

    def test_mpn_alternatives(self):
        from distributor_core.inputs import mpn_alternatives
        for field, want in (("1012, 1012C", ["1012", "1012C"]),
                            ("LM358 / LM2904; TL072", ["LM358", "LM2904", "TL072"]),
                            ("LM358, LM358", ["LM358, LM358"]), ("BAV99/215", ["BAV99/215"]),
                            ("1012, LM358", ["1012, LM358"]), ("LM358, 10k", ["LM358, 10k"]),
                            ("LM358, 4k7", ["LM358, 4k7"])):
            self.assertEqual(mpn_alternatives(field), want, field)

    def test_mpn_list_skips_value_codes(self):
        import contextlib, io
        from distributor_core.inputs import load_mpn_list
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "mpns.txt"
            p.write_text("4k7\n100nF 50V\nLM358DR\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                parts = load_mpn_list(p)
        self.assertEqual([x["mpn"] for x in parts], ["LM358DR"])
        self.assertIn("Skipping '4k7': doesn't look like a real MPN", err.getvalue())
        self.assertIn("Skipping '100nF 50V': doesn't look like a real MPN", err.getvalue())


class Download(unittest.TestCase):
    def test_normalize_url_redirect_flag(self):
        from distributor_core.download import normalize_url
        ti = "https://www.ti.com/general/docs/suppproductinfo.tsp?gotoUrl=https%3A%2F%2Fwww.ti.com%2Flit%2Fgpn%2Flm358"
        self.assertEqual(normalize_url(ti), "https://www.ti.com/lit/gpn/lm358")
        self.assertEqual(normalize_url(ti, resolve_redirects=False), ti)
        self.assertEqual(normalize_url("//mm.digikey.com/x.pdf", resolve_redirects=False), "https://mm.digikey.com/x.pdf")


class Manifest(unittest.TestCase):
    def test_missing_manifest_is_empty_and_a_bad_one_raises(self):
        from distributor_core.manifest import load_index, MANIFEST_FILENAME
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / MANIFEST_FILENAME
            self.assertEqual(load_index(p), {"schematic": "", "last_sync": "", "parts": {}})
            p.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "is not a readable manifest"):
                load_index(p)
            p.write_bytes(b'{"parts": ' + b"[" * 100000 + b"]" * 100000 + b"}")
            with self.assertRaisesRegex(ValueError, "is not a readable manifest"):
                load_index(p)

    def test_save_index_migrates_legacy_sibling(self):
        from distributor_core.manifest import load_index, save_index, MANIFEST_FILENAME
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.json").write_text('{"schematic": "s", "last_sync": "", "parts": {}}', encoding="utf-8")
            idx = load_index(Path(d) / MANIFEST_FILENAME)
            self.assertEqual(idx["schematic"], "s")
            save_index(Path(d) / MANIFEST_FILENAME, idx)
            self.assertTrue((Path(d) / "manifest.json").is_file())
            self.assertFalse((Path(d) / "index.json").exists())


class VerifyImportPath(unittest.TestCase):
    def test_extract_pdf_text_imports_without_kicad_scripts_on_path(self):
        import subprocess
        ds = Path(__file__).resolve().parents[2] / "skills" / "datasheets"
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "x.pdf"
            pdf.write_bytes(b"%PDF-1.4 Hello datasheet text")
            code = ("import sys; sys.path.insert(0, %r); from distributor_core import verify; "
                    "print('Hello' in verify._extract_pdf_text(%r))" % (str(ds), str(pdf)))
            r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "True"), r.stderr)

    def test_extract_pdf_text_reads_raw_pdf_text(self):
        from distributor_core import verify
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "x.pdf"
            pdf.write_bytes(b"%PDF-1.4 Hello datasheet text")
            self.assertIn("Hello", verify._extract_pdf_text(str(pdf)))


if __name__ == "__main__":
    unittest.main()
