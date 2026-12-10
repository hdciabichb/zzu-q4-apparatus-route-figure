#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate result.json against the output_contract in the original case.json.

Supported contract shapes:
- JSON Schema object (draft 2020-12 or common compatible subset)
- Plain object template: required keys, nested structure and exemplar types
- List of required top-level field names
- List of field descriptors with name/key, optional type and required flag

The validator never rewrites result.json. It emits a separate report so that
validation metadata cannot accidentally violate a strict output contract.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any


class ContractError(RuntimeError):
    pass


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_matches(value: Any, expected: str) -> bool:
    actual = _json_type(value)
    if expected == "number":
        return actual in {"integer", "number"}
    if expected == "integer":
        return actual == "integer"
    return actual == expected


def _is_json_schema(contract: Any) -> bool:
    if not isinstance(contract, dict):
        return False
    schema_markers = {"$schema", "$id", "properties", "required", "additionalProperties",
                      "oneOf", "anyOf", "allOf", "enum", "const", "items"}
    return bool(schema_markers.intersection(contract)) or contract.get("type") in {
        "object", "array", "string", "number", "integer", "boolean", "null"
    }


def _schema_fallback(instance: Any, schema: dict[str, Any], path: str = "$", errors: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    errors = errors if errors is not None else []
    supported = {"$schema", "$id", "$comment", "title", "description", "default", "examples",
                 "deprecated", "readOnly", "writeOnly", "type", "required", "properties",
                 "additionalProperties", "items", "enum", "const", "minItems", "maxItems",
                 "minLength", "maxLength", "pattern", "minimum", "maximum"}
    unsupported = sorted(set(schema) - supported)
    if unsupported:
        errors.append({"path": path, "issue": "unsupported JSON Schema keyword(s): " + ", ".join(unsupported)})
    schema_type = schema.get("type")
    allowed_types = schema_type if isinstance(schema_type, list) else ([schema_type] if schema_type else [])
    if allowed_types and not any(_type_matches(instance, item) for item in allowed_types):
        errors.append({"path": path, "issue": f"expected type {allowed_types}, got {_json_type(instance)}"})
        return errors
    if "enum" in schema and instance not in schema["enum"]:
        errors.append({"path": path, "issue": "value is not in enum"})
    if "const" in schema and instance != schema["const"]:
        errors.append({"path": path, "issue": "value does not equal const"})
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append({"path": f"{path}.{key}", "issue": "required property missing"})
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key in instance and isinstance(child_schema, dict):
                    _schema_fallback(instance[key], child_schema, f"{path}.{key}", errors)
        additional = schema.get("additionalProperties", True)
        if additional is False and isinstance(properties, dict):
            for key in instance:
                if key not in properties:
                    errors.append({"path": f"{path}.{key}", "issue": "additional property not allowed"})
        elif isinstance(additional, dict) and isinstance(properties, dict):
            for key in instance:
                if key not in properties:
                    _schema_fallback(instance[key], additional, f"{path}.{key}", errors)
    if isinstance(instance, list):
        if isinstance(schema.get("items"), dict):
            for index, item in enumerate(instance):
                _schema_fallback(item, schema["items"], f"{path}[{index}]", errors)
        if len(instance) < schema.get("minItems", 0):
            errors.append({"path": path, "issue": "array shorter than minItems"})
        if isinstance(schema.get("maxItems"), int) and len(instance) > schema["maxItems"]:
            errors.append({"path": path, "issue": "array longer than maxItems"})
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            errors.append({"path": path, "issue": "string shorter than minLength"})
        if isinstance(schema.get("maxLength"), int) and len(instance) > schema["maxLength"]:
            errors.append({"path": path, "issue": "string longer than maxLength"})
        if isinstance(schema.get("pattern"), str) and not re.search(schema["pattern"], instance):
            errors.append({"path": path, "issue": "string does not match pattern"})
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append({"path": path, "issue": "number below minimum"})
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append({"path": path, "issue": "number above maximum"})
    return errors


def _validate_template(template: Any, actual: Any, path: str, errors: list[dict[str, str]]) -> None:
    if isinstance(template, dict):
        if not isinstance(actual, dict):
            errors.append({"path": path, "issue": f"expected object, got {_json_type(actual)}"})
            return
        for key, expected in template.items():
            child_path = f"{path}.{key}"
            if key not in actual:
                errors.append({"path": child_path, "issue": "required contract field missing"})
            elif expected is None:
                continue
            else:
                _validate_template(expected, actual[key], child_path, errors)
        return
    if isinstance(template, list):
        if not isinstance(actual, list):
            errors.append({"path": path, "issue": f"expected array, got {_json_type(actual)}"})
            return
        if template and isinstance(template[0], (dict, list, str, int, float, bool)):
            exemplar = template[0]
            for index, item in enumerate(actual):
                _validate_template(exemplar, item, f"{path}[{index}]", errors)
        return
    if template is not None:
        expected_type = _json_type(template)
        if not _type_matches(actual, expected_type):
            errors.append({"path": path, "issue": f"expected {expected_type}, got {_json_type(actual)}"})


def _validate_contract(contract: Any, result: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    if isinstance(contract, dict) and "schema" in contract and isinstance(contract["schema"], dict):
        contract = contract["schema"]
    if _is_json_schema(contract):
        target = result
        mode_suffix = ""
        properties = contract.get("properties") if isinstance(contract, dict) else None
        required = contract.get("required", []) if isinstance(contract, dict) else []
        if (contract.get("type") == "object" and contract.get("additionalProperties") is False
                and isinstance(properties, dict) and "case_id" not in properties and "case_id" not in required):
            # Some case formats define output_contract for the result payload,
            # while case_id is a required envelope field outside that payload.
            target = {key: value for key, value in result.items() if key != "case_id"}
            mode_suffix = "_payload_excluding_case_id"
        try:
            import jsonschema  # type: ignore
            validator_cls = jsonschema.validators.validator_for(contract)
            validator_cls.check_schema(contract)
            validator = validator_cls(contract, format_checker=jsonschema.FormatChecker())
            for error in sorted(validator.iter_errors(target), key=lambda item: list(map(str, item.absolute_path))):
                path = "$" + "".join(f".{part}" if isinstance(part, str) else f"[{part}]" for part in error.absolute_path)
                errors.append({"path": path, "issue": error.message})
            return "json_schema" + mode_suffix, errors
        except ImportError:
            try:
                return "json_schema_fallback" + mode_suffix, _schema_fallback(target, contract)
            except Exception as exc:
                return "json_schema_invalid", [{"path": "$.output_contract", "issue": f"fallback schema validation failed: {type(exc).__name__}: {exc}"}]
        except Exception as exc:
            return "json_schema_invalid", [{"path": "$.output_contract", "issue": f"invalid JSON Schema: {type(exc).__name__}: {exc}"}]
    if isinstance(contract, dict):
        _validate_template(contract, result, "$", errors)
        return "object_template", errors
    if isinstance(contract, list):
        if all(isinstance(item, str) for item in contract):
            for key in contract:
                if key not in result:
                    errors.append({"path": f"$.{key}", "issue": "required contract field missing"})
            return "required_field_list", errors
        if all(isinstance(item, dict) for item in contract):
            for index, item in enumerate(contract):
                key = item.get("name", item.get("key", item.get("field")))
                if not isinstance(key, str) or not key:
                    errors.append({"path": f"$.output_contract[{index}]", "issue": "field descriptor needs name/key/field"})
                    continue
                required = item.get("required", True)
                if required and key not in result:
                    errors.append({"path": f"$.{key}", "issue": "required contract field missing"})
                if key in result and isinstance(item.get("type"), str) and not _type_matches(result[key], item["type"]):
                    errors.append({"path": f"$.{key}", "issue": f"expected {item['type']}, got {_json_type(result[key])}"})
            return "field_descriptor_list", errors
    return "unsupported", [{"path": "$.output_contract", "issue": f"unsupported contract shape: {_json_type(contract)}"}]


def validate(case: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(case, dict) or not isinstance(result, dict):
        return {"status": "fail", "mode": "invalid_input",
                "errors": [{"path": "$", "issue": "case and result must both be JSON objects"}]}
    errors: list[dict[str, str]] = []
    case_id = case.get("case_id")
    result_case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({"path": "$.case_id", "issue": "case.json must contain a non-empty case_id"})
    elif result_case_id != case_id:
        errors.append({"path": "$.case_id", "issue": f"result case_id {result_case_id!r} does not match input case_id {case_id!r}"})

    if "output_contract" not in case:
        errors.append({"path": "$.output_contract", "issue": "case.json has no output_contract"})
        mode = "missing_contract"
        contract_errors: list[dict[str, str]] = []
    else:
        mode, contract_errors = _validate_contract(case["output_contract"], result)
        errors.extend(contract_errors)
    return {
        "status": "pass" if not errors else "fail",
        "mode": mode,
        "case_id": case_id,
        "result_case_id": result_case_id,
        "contract_fields": sorted(case["output_contract"].get("properties", {}).keys())
                           if isinstance(case.get("output_contract"), dict)
                           and isinstance(case["output_contract"].get("properties"), dict)
                           else sorted(case["output_contract"].keys()) if isinstance(case.get("output_contract"), dict)
                           else case.get("output_contract") if isinstance(case.get("output_contract"), list) else [],
        "error_count": len(errors),
        "errors": errors,
        "scope_note": "Checks case_id and the declared output_contract shape/types. It does not alter result.json or infer undocumented fields.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_json")
    parser.add_argument("result_json")
    parser.add_argument("--out", default="contract_check.json")
    args = parser.parse_args(argv)
    try:
        case = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        result = json.loads(Path(args.result_json).read_text(encoding="utf-8"))
        report = validate(case, result)
    except (OSError, json.JSONDecodeError) as exc:
        report = {"status": "fail", "mode": "input_error", "error": f"{type(exc).__name__}: {exc}", "errors": []}
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(output, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report.get("status"), "mode": report.get("mode"),
                      "error_count": report.get("error_count"), "report": str(output)}, ensure_ascii=False))
    return 0 if report.get("status") == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
