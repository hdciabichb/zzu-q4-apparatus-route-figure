#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for the deterministic IR -> SVG renderer."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import render_ir  # noqa: E402
import svg_verify  # noqa: E402


def apparatus_ir() -> dict:
    return {
        "diagram_type": "apparatus",
        "elements": [
            {"element_id": "part-01", "kind": "instrument", "label": "质量流量计",
             "quantity": 1, "parameters": {}, "interfaces": [],
             "source": "s.txt 第1行", "evidence": "氮气经质量流量计进入"},
            {"element_id": "part-02", "kind": "part", "label": "石英管反应器",
             "quantity": 1, "parameters": {"内径": "40 mm"}, "interfaces": [],
             "source": "s.txt 第1行", "evidence": "进入石英管反应器"},
            {"element_id": "part-03", "kind": "part", "label": "冷阱",
             "quantity": 1, "parameters": {}, "interfaces": [],
             "source": "s.txt 第2行", "evidence": "尾气连接冷阱"},
        ],
        "connections": [
            {"element_id": "edge-01", "direction_status": "explicit",
             "from_element_id": "part-01", "to_element_id": "part-02",
             "connection_kind": "气路", "flow_type": "material", "label": "氮气",
             "source": "s.txt 第1行", "evidence": "氮气经质量流量计进入"},
            {"element_id": "edge-02", "direction_status": "undetermined",
             "endpoints": ["part-02", "part-03"], "connection_kind": "气路",
             "flow_type": "material", "label": "方向未说明",
             "source": "s.txt 第2行", "evidence": "尾气连接冷阱"},
        ],
    }


class RenderIrTests(unittest.TestCase):
    def render(self, ir: dict, direction: str = "auto") -> tuple[str, list[dict]]:
        resolved = direction if direction != "auto" else (
            "horizontal" if ir["diagram_type"] == "apparatus" else "vertical")
        return render_ir.render(ir, "测试图题", "副标题", resolved)

    def test_output_passes_structural_verification(self):
        svg, content_map = self.render(apparatus_ir())
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "figure.svg"
            map_path = Path(tmp) / "map.json"
            ir_path = Path(tmp) / "ir.json"
            svg_path.write_text(svg, encoding="utf-8")
            map_path.write_text(json.dumps(content_map, ensure_ascii=False), encoding="utf-8")
            ir_path.write_text(json.dumps(apparatus_ir(), ensure_ascii=False), encoding="utf-8")
            report = svg_verify.verify(svg_path, map_path, ir_path)
            self.assertEqual(report["status"], "pass", report["failed_checks"])
            items = {check["item"]: check["match"] for check in report["checks"]}
            self.assertTrue(items["ir_svg_consistency"])

    def test_undetermined_link_has_no_arrowhead(self):
        svg, _ = self.render(apparatus_ir())
        self.assertIn('id="edge-02"', svg)
        segment = svg.split('id="edge-02"', 1)[1].split("</g>", 1)[0]
        self.assertNotIn("stroke=\"none\"", segment)
        directed = svg.split('id="edge-01"', 1)[1].split("</g>", 1)[0]
        self.assertIn("stroke=\"none\"", directed)  # explicit filled arrowhead

    def test_no_marker_or_dasharray_dependency(self):
        svg, _ = self.render(apparatus_ir())
        self.assertNotIn("<marker", svg)
        self.assertNotIn("stroke-dasharray", svg)

    def test_legend_contains_only_used_keys(self):
        svg, _ = self.render(apparatus_ir())
        legend = svg.split('id="layer-legend"', 1)[1]
        self.assertIn('data-legend-key="material-directed"', legend)
        self.assertIn('data-legend-key="material-undetermined"', legend)
        self.assertNotIn("energy", legend)
        self.assertNotIn("loop-back", legend)

    def test_canvas_contains_every_text_coordinate(self):
        svg, _ = self.render(apparatus_ir())
        width = float(svg.split('width="')[1].split('px"')[0])
        height = float(svg.split('height="')[1].split('px"')[0])
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        import re
        for x, y in re.findall(r'<text x="([-\d.]+)" y="([-\d.]+)"', svg):
            self.assertGreaterEqual(float(x), 0)
            self.assertGreaterEqual(float(y), 0)
            self.assertLessEqual(float(x), width)
            self.assertLessEqual(float(y), height)

    def test_route_uses_step_order_and_routes_loop_inside_canvas(self):
        ir = {
            "diagram_type": "technical_route",
            "elements": [
                {"element_id": "stage-01", "kind": "stage", "label": "第一步",
                 "sequence_status": "established", "sequence_index": 1,
                 "sequence_basis": "第1步", "inputs": [], "outputs": [],
                 "source": "p.md", "evidence": "第一步"},
                {"element_id": "stage-02", "kind": "stage", "label": "第二步",
                 "sequence_status": "established", "sequence_index": 2,
                 "sequence_basis": "第2步", "inputs": [], "outputs": [],
                 "source": "p.md", "evidence": "第二步"},
            ],
            "connections": [
                {"element_id": "edge-01", "direction_status": "explicit",
                 "from_element_id": "stage-01", "to_element_id": "stage-02",
                 "connection_kind": "依赖", "flow_type": "information",
                 "label": "进入", "source": "p.md", "evidence": "进入第二步"},
                {"element_id": "edge-02", "direction_status": "explicit",
                 "from_element_id": "stage-02", "to_element_id": "stage-01",
                 "connection_kind": "回环", "flow_type": "information",
                 "label": "返回", "source": "p.md", "evidence": "不达标返回"},
            ],
        }
        svg, content_map = self.render(ir)
        self.assertIn('data-legend-key="loop-back"', svg)
        nodes = render_ir.build_nodes(ir)
        render_ir.assign_ranks(ir, nodes, "vertical")
        self.assertEqual(nodes["stage-01"].rank, 0)
        self.assertEqual(nodes["stage-02"].rank, 1)
        ids = {entry["element_id"] for entry in content_map}
        self.assertEqual(ids, {"stage-01", "stage-02", "edge-01", "edge-02"})

    def test_cli_writes_svg_and_content_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            ir_path = Path(tmp) / "ir.json"
            ir_path.write_text(json.dumps(apparatus_ir(), ensure_ascii=False), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(SCRIPTS / "render_ir.py"), str(ir_path),
                 "--outdir", tmp, "--name", "figure", "--title", "T"],
                capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertTrue((Path(tmp) / "figure.svg").is_file())
            self.assertTrue((Path(tmp) / "figure.content_map.json").is_file())
            payload = json.loads((Path(tmp) / "figure.content_map.json").read_text(encoding="utf-8"))
            self.assertTrue(all(entry["text"] for entry in payload))


class LegendHonestyTests(unittest.TestCase):
    def test_unused_legend_key_fails_verification(self):
        ir = apparatus_ir()
        svg, content_map = render_ir.render(ir, "T", "", "horizontal")
        svg = svg.replace('<g data-legend-key="material-undetermined">',
                          '<g data-legend-key="ghost-key"><path d="M10 10 L40 10" stroke="#000"/>'
                          '<text x="50" y="14">多余图例</text></g>'
                          '<g data-legend-key="material-undetermined">')
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "figure.svg"
            map_path = Path(tmp) / "map.json"
            svg_path.write_text(svg, encoding="utf-8")
            map_path.write_text(json.dumps(content_map, ensure_ascii=False), encoding="utf-8")
            report = svg_verify.verify(svg_path, map_path)
            self.assertEqual(report["status"], "fail")
            legend = next(check for check in report["checks"]
                          if check["item"] == "legend_content_and_connection_mapping")
            self.assertIn("ghost-key", legend["observed"]["legend_keys_not_used_in_figure"])


if __name__ == "__main__":
    unittest.main()
