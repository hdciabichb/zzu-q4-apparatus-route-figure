import binascii
import json
import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render_svg


def png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)


def make_png(path: Path, width=800, height=20):
    rows = []
    for y in range(height):
        row = bytearray([255, 255, 255] * width)
        if y == height // 2:
            for x in range(width // 2 - 20, width // 2 + 20):
                row[x * 3:x * 3 + 3] = b"\x00\x00\x00"
        rows.append(b"\x00" + bytes(row))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", zlib.compress(b"".join(rows))) + png_chunk(b"IEND", b"")
    path.write_bytes(data)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_fails_not_pass(self):
        report = render_svg.check_file(self.root / "missing.png")
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["error"], "file_not_found")

    def test_png_pixel_decode_and_minimum_width(self):
        png = self.root / "sample.png"
        make_png(png)
        report = render_svg.check_file(png, min_width=800)
        self.assertEqual(report["status"], "pass", report)
        self.assertGreater(report["stats"]["nonbg_ratio"], 0)
        too_wide = render_svg.check_file(png, min_width=801)
        self.assertEqual(too_wide["status"], "fail")

    def test_corrupt_png_crc_fails(self):
        png = self.root / "bad.png"
        make_png(png)
        data = bytearray(png.read_bytes())
        data[29] ^= 0x01
        png.write_bytes(data)
        report = render_svg.check_file(png)
        self.assertEqual(report["status"], "fail")

    def test_svg_without_absolute_canvas_dimensions_is_rejected(self):
        svg = self.root / "relative.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="100%" viewBox="0 0 100 100"/>', encoding="utf-8")
        with self.assertRaises(render_svg.RenderError):
            render_svg._validate_svg(svg)

    def test_cli_missing_check_returns_nonzero(self):
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "render_svg.py"),
                              str(self.root / "missing.png"), "--check"], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('"status": "fail"', proc.stdout)

    def test_poppler_fallback_renders_every_page(self):
        if not all(shutil.which(name) for name in ("pdfinfo", "pdftotext", "pdftoppm", "pdffonts")):
            self.skipTest("Poppler tools not installed")
        if not importlib.util.find_spec("fitz"):
            self.skipTest("PyMuPDF is required to construct the two-page fixture")
        import fitz
        svg = self.root / "source.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><rect width="800" height="300" fill="white"/><text x="40" y="120" font-size="42">实验装置</text></svg>', encoding="utf-8")
        one_page = self.root / "one.pdf"
        render_report = render_svg.render_one(svg, one_page, "pdf", 144)
        self.assertEqual(render_report["status"], "pass", render_report)
        source_doc = fitz.open(one_page)
        two_page_doc = fitz.open()
        two_page_doc.insert_pdf(source_doc)
        two_page_doc.insert_pdf(source_doc)
        two_page = self.root / "two.pdf"
        two_page_doc.save(two_page)
        two_page_doc.close()
        source_doc.close()
        report = render_svg._pdf_check_with_poppler(two_page, None)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["page_count"], 2)
        self.assertEqual(len(report["page_render"]), 2)
        self.assertTrue(all(page["rendered"] for page in report["page_render"]))

    def test_pdf_source_svg_path_must_exist(self):
        pdf = self.root / "sample.pdf"
        pdf.write_bytes(b"%PDF-1.7\n" + b"x" * 3000)
        report = render_svg.check_file(pdf, source_svg=self.root / "missing.svg")
        self.assertEqual(report["status"], "fail")
        self.assertIn("source SVG not found", report["error"])

    def test_pdf_header_only_garbage_is_rejected(self):
        pdf = self.root / "fake.pdf"
        pdf.write_bytes(b"%PDF-1.7\n" + b"x" * 3000)
        report = render_svg.check_file(pdf)
        self.assertEqual(report["status"], "fail", report)
        self.assertIn("error", report)

    def test_cjk_svg_uses_verified_font_and_renders(self):
        if not shutil.which("fc-match"):
            self.skipTest("fontconfig not installed")
        svg = self.root / "cjk.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><rect width="800" height="300" fill="white"/><text x="40" y="120" font-size="42">实验装置质量流量计</text></svg>', encoding="utf-8")
        report = render_svg.render_one(svg, self.root / "cjk.png", "png", 96)
        self.assertEqual(report["status"], "pass", report)
        self.assertTrue(report["font_check"]["coverage_verified"])
        self.assertIn("CJK", report["font_check"]["font_family"])
        self.assertNotIn("font-family", svg.read_text(encoding="utf-8"))

    def test_cjk_render_fails_closed_without_any_covering_font(self):
        svg = self.root / "cjk_no_fontconfig.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><text x="40" y="120">中文标签</text></svg>', encoding="utf-8")
        original_which = render_svg.shutil.which
        original_scan = render_svg._local_font_scan
        try:
            # Simulate a container with neither fontconfig nor any covering font file.
            render_svg.shutil.which = lambda name: None if name == "fc-match" else original_which(name)
            render_svg._local_font_scan = lambda required: None
            report = render_svg.render_one(svg, self.root / "no-font.png", "png", 96)
        finally:
            render_svg.shutil.which = original_which
            render_svg._local_font_scan = original_scan
        self.assertEqual(report["status"], "fail", report)
        self.assertIn("cannot verify a CJK font", report["attempts"][0]["error"])

    def test_japanese_and_korean_font_preferences(self):
        if not shutil.which("fc-match"):
            self.skipTest("fontconfig not installed")
        japanese = render_svg._fontconfig_cjk_family("実験装置を測定")
        korean = render_svg._fontconfig_cjk_family("실험장치")
        self.assertIn("CJK JP", japanese["family"])
        self.assertIn("CJK KR", korean["family"])

    def test_pdf_is_parsed_rendered_and_text_checked(self):
        has_fitz = importlib.util.find_spec("fitz") is not None
        has_poppler = all(shutil.which(name) for name in ("pdfinfo", "pdftotext", "pdftoppm", "pdffonts"))
        if not (has_fitz or has_poppler):
            self.skipTest("no PDF parser/renderer installed")
        svg = self.root / "diagram.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><rect width="800" height="300" fill="white"/><text x="40" y="120" font-size="42">实验装置质量流量计</text></svg>', encoding="utf-8")
        report = render_svg.render_one(svg, self.root / "diagram.pdf", "pdf", 144)
        self.assertEqual(report["status"], "pass", report)
        self.assertTrue(report["validation"]["checks"]["pdf_parseable"])
        self.assertTrue(report["validation"]["checks"]["all_pages_rendered_with_content"])
        self.assertTrue(report["validation"]["checks"]["expected_svg_text_present"])
        wrong_svg = self.root / "wrong.svg"
        wrong_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><text x="40" y="120">不存在的文字</text></svg>', encoding="utf-8")
        wrong_report = render_svg.check_file(self.root / "diagram.pdf", source_svg=wrong_svg)
        self.assertEqual(wrong_report["status"], "fail", wrong_report)

    def test_real_svg_render_when_renderer_available(self):
        svg = self.root / "simple.svg"
        svg.write_text('''<svg xmlns="http://www.w3.org/2000/svg" width="800" height="300"><rect width="800" height="300" fill="white"/><rect x="30" y="30" width="300" height="120" fill="#336699"/><text x="50" y="100" font-size="30" fill="white">Test</text></svg>''', encoding="utf-8")
        report = render_svg.render_one(svg, self.root / "simple.png", "png", 96)
        self.assertEqual(report["status"], "pass", report)
        self.assertTrue((self.root / "simple.png").is_file())
        stats = render_svg._decode_png(self.root / "simple.png")
        self.assertAlmostEqual(stats["dpi_x"], 96, delta=1)
        self.assertEqual(render_svg.check_file(self.root / "simple.png", expected_dpi=96)["status"], "pass")
        self.assertEqual(render_svg.check_file(self.root / "simple.png", expected_dpi=300)["status"], "fail")

    def test_png_dimensions_must_match_source_svg_at_dpi(self):
        svg = self.root / "sized.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200"><rect width="400" height="200" fill="white"/></svg>', encoding="utf-8")
        correct = self.root / "correct.png"
        make_png(correct, width=1250, height=625)
        render_svg.set_png_dpi(correct, 300)
        report = render_svg.check_file(correct, min_nonbg_ratio=0.0, source_svg=svg, expected_dpi=300)
        self.assertEqual(report["status"], "pass", report)
        wrong = self.root / "wrong.png"
        make_png(wrong, width=1000, height=500)
        render_svg.set_png_dpi(wrong, 300)
        wrong_report = render_svg.check_file(wrong, min_nonbg_ratio=0.0, source_svg=svg, expected_dpi=300)
        self.assertEqual(wrong_report["status"], "fail", wrong_report)
        self.assertIn("expected_dimensions_match_svg", wrong_report["checks"])
        self.assertFalse(wrong_report["checks"]["expected_dimensions_match_svg"])

    def test_png_source_svg_path_must_exist(self):
        png = self.root / "sample.png"
        make_png(png)
        report = render_svg.check_file(png, source_svg=self.root / "missing.svg", expected_dpi=300)
        self.assertEqual(report["status"], "fail")
        self.assertIn("source SVG not found", report["error"])

    def test_border_content_is_reported(self):
        png = self.root / "edge.png"
        rows = []
        for y in range(20):
            row = bytearray([255, 255, 255] * 200)
            if y == 0:
                for x in range(50, 60):
                    row[x * 3:x * 3 + 3] = b"\x00\x00\x00"
            rows.append(b"\x00" + bytes(row))
        ihdr = struct.pack(">IIBBBBB", 200, 20, 8, 2, 0, 0, 0)
        data = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", zlib.compress(b"".join(rows))) + png_chunk(b"IEND", b"")
        png.write_bytes(data)
        report = render_svg.check_file(png, min_width=100)
        self.assertEqual(report["status"], "pass", report)
        self.assertGreater(report["stats"]["border_content_ratio"], 0)
        self.assertTrue(report["stats"]["border_content_flag"])

    def test_probe_reports_renderers_and_checkers(self):
        report = render_svg.probe()
        self.assertIn("renderers", report)
        self.assertIn("cairosvg", report["renderers"])
        self.assertIn("pdf_checkers", report)
        self.assertIn("fontconfig", report)

    def test_browser_window_size_tracks_svg_dimensions(self):
        svg = self.root / "wide.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="520"><rect width="1200" height="520" fill="white"/></svg>', encoding="utf-8")
        width, height = render_svg._browser_window_size(svg, 3.125)
        self.assertEqual((width, height), (int(1200 * 3.125) + 32, int(520 * 3.125) + 32))


if __name__ == "__main__":
    unittest.main()
