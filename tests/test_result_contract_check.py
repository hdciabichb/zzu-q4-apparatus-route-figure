import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import result_contract_check as checker


class ResultContractTests(unittest.TestCase):
    def test_json_schema_valid_result_passes(self):
        case = {"case_id": "case-01", "output_contract": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object", "required": ["case_id", "figure", "metadata"],
            "properties": {
                "case_id": {"type": "string"},
                "figure": {"type": "string", "minLength": 1},
                "metadata": {"type": "object", "required": ["version"],
                              "properties": {"version": {"type": "integer"}}}
            }
        }}
        result = {"case_id": "case-01", "figure": "figure.svg", "metadata": {"version": 1}}
        self.assertEqual(checker.validate(case, result)["status"], "pass")

    def test_builtin_schema_fallback_checks_nested_required(self):
        schema = {"type": "object", "required": ["meta"],
                  "properties": {"meta": {"type": "object", "required": ["source"]}}}
        errors = checker._schema_fallback({"meta": {}}, schema)
        self.assertTrue(any("source" in error["path"] for error in errors))

    def test_invalid_fallback_pattern_is_reported_not_raised(self):
        case = {"case_id": "x", "output_contract": {"type": "object", "properties": {"label": {"type": "string", "pattern": "["}}}}
        result = {"case_id": "x", "label": "value"}
        original_import = __import__
        def no_jsonschema(name, *args, **kwargs):
            if name == "jsonschema":
                raise ImportError("simulated missing optional dependency")
            return original_import(name, *args, **kwargs)
        import builtins
        builtins_import = builtins.__import__
        try:
            builtins.__import__ = no_jsonschema
            report = checker.validate(case, result)
        finally:
            builtins.__import__ = builtins_import
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["mode"], "json_schema_invalid")

    def test_builtin_schema_fallback_fails_closed_on_unsupported_keyword(self):
        schema = {"type": "object", "properties": {}, "unevaluatedProperties": False}
        errors = checker._schema_fallback({}, schema)
        self.assertTrue(any("unsupported JSON Schema keyword" in error["issue"] for error in errors))

    def test_payload_schema_allows_case_id_envelope_field(self):
        case = {"case_id": "case-01", "output_contract": {
            "type": "object", "required": ["figure"],
            "properties": {"figure": {"type": "string"}},
            "additionalProperties": False
        }}
        result = {"case_id": "case-01", "figure": "figure.svg"}
        report = checker.validate(case, result)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["mode"], "json_schema_payload_excluding_case_id")

    def test_missing_nested_schema_field_fails(self):
        case = {"case_id": "case-01", "output_contract": {
            "type": "object", "required": ["metadata"],
            "properties": {"metadata": {"type": "object", "required": ["source_hash"]}}
        }}
        result = {"case_id": "case-01", "metadata": {}}
        report = checker.validate(case, result)
        self.assertEqual(report["status"], "fail")
        self.assertTrue(any("source_hash" in error["issue"] for error in report["errors"]))

    def test_case_id_mismatch_fails(self):
        case = {"case_id": "case-01", "output_contract": {"status": "complete"}}
        result = {"case_id": "case-02", "status": "complete"}
        self.assertEqual(checker.validate(case, result)["status"], "fail")

    def test_plain_template_checks_nested_keys_and_types(self):
        case = {"case_id": "case-01", "output_contract": {
            "artifact": {"svg": "", "png": ""}, "summary": {"complete": True, "count": 2}
        }}
        result = {"case_id": "case-01", "artifact": {"svg": "a.svg"},
                  "summary": {"complete": "yes", "count": "2"}}
        report = checker.validate(case, result)
        self.assertEqual(report["status"], "fail")
        paths = {item["path"] for item in report["errors"]}
        self.assertIn("$.artifact.png", paths)
        self.assertIn("$.summary.complete", paths)
        self.assertIn("$.summary.count", paths)

    def test_required_field_list(self):
        case = {"case_id": "case-01", "output_contract": ["figure", "result"]}
        result = {"case_id": "case-01", "figure": "figure.svg"}
        self.assertEqual(checker.validate(case, result)["status"], "fail")

    def test_unsupported_contract_fails_closed(self):
        case = {"case_id": "case-01", "output_contract": "not-a-contract"}
        result = {"case_id": "case-01"}
        report = checker.validate(case, result)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["mode"], "unsupported")

    def test_cli_writes_report_and_returns_nonzero_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case_file = root / "case.json"
            result_file = root / "result.json"
            report_file = root / "report.json"
            case_file.write_text('{"case_id":"x","output_contract":{"type":"object","required":["a"]}}', encoding="utf-8")
            result_file.write_text('{"case_id":"x"}', encoding="utf-8")
            code = checker.main([str(case_file), str(result_file), "--out", str(report_file)])
            self.assertEqual(code, 1)
            self.assertTrue(report_file.is_file())


if __name__ == "__main__":
    unittest.main()
