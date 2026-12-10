import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import gain_evidence


class GainEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.skill = {
            "case_id": "case-01",
            "run_metadata": {"agent_mode": "skill", "run_id": "skill-run-01", "input_sha256": "abc123", "elapsed_seconds": 100, "model_requests": 5, "tool_calls": 3},
            "evaluation": {"protocol_id": "q4-review-v1", "manual_review_items": 2, "scientific_error_count": 0, "quality_score": 92, "reviewed_at": "2026-12-09T10:00:00Z", "reviewer_or_evaluator": "independent-reviewer"},
            "content_map": [
                {"element_id": "part-01", "text": "反应器", "source": "method.md p.1", "evidence": "反应器连接"},
                {"element_id": "edge-01", "text": "A到B", "source": "method.md p.1", "evidence": "A进入B"},
            ],
            "compliance_checks": [
                {"check": "connection_direction", "items": [{"element_id": "edge-01", "match": True}]},
                {"check": "entity_match", "items": [{"element_id": "part-01", "match": True}]},
            ],
        }
        self.baseline = {
            "case_id": "case-01",
            "run_metadata": {"agent_mode": "baseline", "run_id": "baseline-run-01", "input_sha256": "abc123", "elapsed_seconds": 150},
            "evaluation": {"protocol_id": "q4-review-v1", "manual_review_items": 8, "scientific_error_count": 3, "quality_score": 70, "reviewed_at": "2026-12-09T09:00:00Z", "reviewer_or_evaluator": "independent-reviewer"},
        }

    def test_exact_quote_and_check_metrics(self):
        metrics = gain_evidence.compute_skill_metrics(self.skill, "方法：反应器连接，A进入B。", True)
        self.assertEqual(metrics["quote_verification"]["verified"], 2)
        self.assertEqual(metrics["relation_checks"]["pass_rate"], 1.0)
        self.assertEqual(metrics["entity_checks"]["pass_rate"], 1.0)

    def test_missing_source_quote_flagged(self):
        metrics = gain_evidence.compute_skill_metrics(self.skill, "方法：没有对应引文。", True)
        self.assertEqual(len(metrics["quote_verification"]["mismatched_element_ids"]), 2)

    def test_actual_paired_comparison_only(self):
        result = gain_evidence.compare_real_evaluations(self.skill, self.baseline)
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["reduction"], 6)
        self.assertEqual(result["paired_metric_comparisons"]["scientific_error_count"]["improvement"], 3)
        self.assertEqual(result["paired_metric_comparisons"]["quality_score"]["improvement"], 22)

    def test_different_input_hash_is_not_comparable(self):
        baseline = dict(self.baseline)
        baseline["run_metadata"] = dict(self.baseline["run_metadata"], input_sha256="different")
        result = gain_evidence.compare_real_evaluations(self.skill, baseline)
        self.assertEqual(result["status"], "not_comparable")
        self.assertNotIn("reduction", result)

    def test_missing_evaluation_is_not_comparable(self):
        baseline = dict(self.baseline)
        baseline.pop("evaluation")
        result = gain_evidence.compare_real_evaluations(self.skill, baseline)
        self.assertEqual(result["status"], "not_comparable")


if __name__ == "__main__":
    unittest.main()
