import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import svg_verify

GOOD_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" width="800" height="400" viewBox="0 0 800 400">
<g id="layer-parts"><g id="part-01" data-semantic="true"><rect x="20" y="20" width="120" height="50"/><text x="30" y="50">反应器</text></g></g>
<g id="layer-links"><g id="edge-01" data-semantic="true" data-legend-key="directed"><path d="M140 45 L220 45" stroke="black"/><text x="170" y="35">A→B</text></g></g>
<g id="layer-labels"><text x="20" y="120">装置示意</text></g>
<g id="layer-legend"><g data-legend-key="directed"><line x1="20" y1="160" x2="80" y2="160"/><text x="90" y="165">来源明确的连接</text></g></g>
<g id="layer-frame"><rect x="5" y="5" width="790" height="390" fill="none"/></g>
</svg>'''

CONTENT_MAP = [
    {"element_id": "part-01", "text": "反应器", "source": "method.md 第1段", "evidence": "反应器"},
    {"element_id": "edge-01", "text": "A→B", "source": "method.md 第1段", "evidence": "反应器连接"},
]


class SvgVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.svg = self.root / "figure.svg"
        self.map = self.root / "content_map.json"
        self.svg.write_text(GOOD_SVG, encoding="utf-8")
        self.map.write_text(json.dumps(CONTENT_MAP, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_synthetic_technical_route_example_passes(self):
        example = ROOT / "examples" / "synthetic_technical_route"
        report = svg_verify.verify(example / "figure.svg", example / "content_map.json")
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["semantic_element_count"], 10)  # 5 nodes + 5 connections

    def test_valid_svg_and_map_pass(self):
        report = svg_verify.verify(self.svg, self.map)
        self.assertEqual(report["status"], "pass", report)

    def test_empty_legend_fails(self):
        bad = GOOD_SVG.replace('<line x1="20" y1="160" x2="80" y2="160"/><text x="90" y="165">来源明确的连接</text>', '')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("legend_content_and_connection_mapping", report["failed_checks"])

    def test_unclassified_image_fails(self):
        bad = GOOD_SVG.replace('<g id="layer-labels">', '<g id="layer-labels"><image id="raster" href="data:image/png;base64,AAAA"/>')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("editable_text_and_raster_asset_policy", report["failed_checks"])

    def test_declared_non_text_photo_is_reported_and_allowed(self):
        good = GOOD_SVG.replace('<g id="layer-labels">', '<g id="layer-labels"><image id="photo" data-raster-purpose="photograph" aria-label="设备外观照片" href="photo.png"/>')
        self.svg.write_text(good, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertEqual(report["status"], "pass", report)

    def test_semantic_part_without_visible_label_fails(self):
        bad = GOOD_SVG.replace('<text x="30" y="50">反应器</text>', '')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("semantic_elements_have_visible_editable_labels", report["failed_checks"])

    def test_hidden_semantic_label_fails(self):
        bad = GOOD_SVG.replace('<text x="30" y="50">反应器</text>', '<text x="30" y="50" style="display:none">反应器</text>')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("semantic_elements_have_visible_editable_labels", report["failed_checks"])

    def test_external_data_label_for_semantic_element_passes(self):
        good = GOOD_SVG.replace('<text x="30" y="50">反应器</text>', '')
        good = good.replace('<g id="layer-labels">', '<g id="layer-labels"><text data-label-for="part-01" x="30" y="50">反应器</text>')
        self.svg.write_text(good, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertEqual(report["status"], "pass", report)

    def test_content_map_text_must_match_rendered_label(self):
        payload = [dict(CONTENT_MAP[0], text="完全不匹配的设备名"), CONTENT_MAP[1]]
        self.map.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("content_map_bidirectional_consistency", report["failed_checks"])

    def test_connection_without_legend_key_fails(self):
        bad = GOOD_SVG.replace('data-legend-key="directed"', '')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("legend_content_and_connection_mapping", report["failed_checks"])

    def test_legend_key_without_graphic_fails(self):
        bad = GOOD_SVG.replace('<line x1="20" y1="160" x2="80" y2="160"/>', '')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("legend_content_and_connection_mapping", report["failed_checks"])

    def test_duplicate_ids_fail(self):
        bad = GOOD_SVG.replace('<text x="20" y="120">', '<text id="part-01" x="20" y="120">')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("unique_ids_and_semantic_elements", report["failed_checks"])

    def test_missing_map_entry_fails(self):
        self.map.write_text(json.dumps(CONTENT_MAP[:1], ensure_ascii=False), encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("content_map_bidirectional_consistency", report["failed_checks"])

    def test_long_evidence_fails(self):
        payload = [dict(CONTENT_MAP[0], evidence="这是一个明确超过三十个字符的非常非常非常长的来源原文摘录用于测试"), CONTENT_MAP[1]]
        self.map.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("content_map_bidirectional_consistency", report["failed_checks"])

    def test_diff_only_tracks_semantic_elements(self):
        edited = self.root / "edited.svg"
        edited.write_text(GOOD_SVG.replace("反应器", "反应器A"), encoding="utf-8")
        report = svg_verify.diff(self.svg, edited)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["changed_count"], 1)
        self.assertEqual(report["unchanged_count"], 1)

    def test_text_outside_canvas_fails(self):
        bad = GOOD_SVG.replace('<g id="layer-labels">',
                               '<g id="layer-labels"><text x="900" y="50">越界文字</text>')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("canvas_bounds_heuristic", report["failed_checks"])

    def test_rect_overflowing_canvas_fails(self):
        bad = GOOD_SVG.replace('<g id="layer-frame">',
                               '<g id="layer-frame"><rect x="820" y="10" width="60" height="40" fill="none"/>')
        self.svg.write_text(bad, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertIn("canvas_bounds_heuristic", report["failed_checks"])

    def test_defs_content_is_not_flagged_as_overflow(self):
        good = GOOD_SVG.replace('<g id="layer-parts">',
                                '<defs><text x="5000" y="5000">模板文字</text></defs><g id="layer-parts">')
        self.svg.write_text(good, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertEqual(report["status"], "pass", report)

    def test_transformed_text_is_not_flagged_as_overflow(self):
        good = GOOD_SVG.replace('<g id="layer-labels">',
                                '<g id="layer-labels"><g transform="translate(600 0)"><text x="100" y="50">平移文字</text></g>')
        self.svg.write_text(good, encoding="utf-8")
        report = svg_verify.verify(self.svg, self.map)
        self.assertEqual(report["status"], "pass", report)


if __name__ == "__main__":
    unittest.main()
