import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ir_validate


class IRValidateTests(unittest.TestCase):
    def test_synthetic_technical_route_example_passes(self):
        import json
        example = ROOT / "examples" / "synthetic_technical_route" / "diagram_ir.json"
        payload = json.loads(example.read_text(encoding="utf-8"))
        report = ir_validate.validate(payload)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["element_count"], 5)
        self.assertEqual(report["connection_count"], 5)

    def test_valid_apparatus_ir(self):
        payload = {
            "diagram_type": "apparatus",
            "elements": [
                {"element_id": "part-01", "kind": "part", "label": "A", "quantity": 1, "interfaces": [], "source": "m.md p.1", "evidence": "A设备"},
                {"element_id": "part-02", "kind": "part", "label": "B", "quantity": None, "interfaces": [], "source": "m.md p.1", "evidence": "B设备"},
            ],
            "connections": [
                {"element_id": "edge-01", "direction_status": "explicit", "from_element_id": "part-01", "to_element_id": "part-02", "connection_kind": "pipe", "flow_type": "material", "source": "m.md p.1", "evidence": "A进入B"}
            ],
        }
        self.assertEqual(ir_validate.validate(payload)["status"], "pass")

    def test_undetermined_direction_must_not_have_from_to(self):
        payload = {
            "diagram_type": "apparatus",
            "elements": [
                {"element_id": "part-01", "kind": "part", "label": "A", "source": "m.md", "evidence": "A"},
                {"element_id": "part-02", "kind": "part", "label": "B", "source": "m.md", "evidence": "B"},
            ],
            "connections": [
                {"element_id": "edge-01", "direction_status": "undetermined", "endpoints": ["part-01", "part-02"], "from_element_id": "part-01", "connection_kind": "unknown", "flow_type": "unknown", "source": "m.md", "evidence": "A与B连接"}
            ],
        }
        report = ir_validate.validate(payload)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("do not assign from/to" in item["issue"] for item in report["errors"]))

    def test_malformed_endpoint_type_returns_validation_error_not_crash(self):
        payload = {
            "diagram_type": "apparatus",
            "elements": [
                {"element_id": "part-01", "kind": "part", "label": "A", "source": "m.md", "evidence": "A"},
                {"element_id": "part-02", "kind": "part", "label": "B", "source": "m.md", "evidence": "B"},
            ],
            "connections": [
                {"element_id": "edge-01", "direction_status": "explicit", "from_element_id": ["bad"], "to_element_id": "part-02", "connection_kind": "unknown", "flow_type": "unknown", "source": "m.md", "evidence": "A连接B"}
            ],
        }
        report = ir_validate.validate(payload)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(report["errors"])

    def test_route_requires_source_backed_order(self):
        payload = {
            "diagram_type": "technical_route",
            "elements": [
                {"element_id": "stage-01", "kind": "stage", "label": "检测", "source": "m.md", "evidence": "检测样本", "sequence_status": "established", "sequence_index": 1, "sequence_basis": "第一步检测", "inputs": [], "outputs": []}
            ],
            "connections": [],
        }
        self.assertEqual(ir_validate.validate(payload)["status"], "pass")
        payload["elements"][0]["sequence_basis"] = ""
        self.assertEqual(ir_validate.validate(payload)["status"], "fail")

    def test_duplicate_stage_sequence_index_fails(self):
        stage = {"kind": "stage", "label": "步骤",
                 "source": "m.md", "evidence": "步骤顺序", "sequence_status": "established",
                 "sequence_basis": "第一、第二", "inputs": [], "outputs": []}
        payload = {
            "diagram_type": "technical_route",
            "elements": [
                dict(stage, element_id="stage-01", sequence_index=1),
                dict(stage, element_id="stage-02", sequence_index=1),
            ],
            "connections": [],
        }
        report = ir_validate.validate(payload)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("duplicate sequence_index" in item["issue"] for item in report["errors"]))

    def test_noncontiguous_stage_numbering_warns(self):
        stage = {"kind": "stage", "label": "步骤",
                 "source": "m.md", "evidence": "步骤顺序", "sequence_status": "established",
                 "sequence_basis": "顺序依据", "inputs": [], "outputs": []}
        payload = {
            "diagram_type": "technical_route",
            "elements": [
                dict(stage, element_id="stage-01", sequence_index=1),
                dict(stage, element_id="stage-02", sequence_index=3),
            ],
            "connections": [],
        }
        report = ir_validate.validate(payload)
        self.assertEqual(report["status"], "pass")
        self.assertTrue(any("not contiguous" in item["issue"] for item in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
