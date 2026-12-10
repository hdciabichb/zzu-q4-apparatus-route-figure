#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the diagram intermediate representation without third-party packages.

The validator enforces structural invariants. It cannot determine whether a
source quotation genuinely supports a scientific statement; that remains a
source-review task.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any


def validate(payload: Any) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return {"status": "fail", "errors": [{"path": "$", "issue": "root must be an object"}], "warnings": []}

    diagram_type = payload.get("diagram_type")
    if diagram_type not in {"apparatus", "technical_route"}:
        errors.append({"path": "diagram_type", "issue": "must be apparatus or technical_route"})
    elements = payload.get("elements")
    connections = payload.get("connections")
    if not isinstance(elements, list):
        errors.append({"path": "elements", "issue": "must be an array"})
        elements = []
    if not isinstance(connections, list):
        errors.append({"path": "connections", "issue": "must be an array"})
        connections = []

    ids: dict[str, str] = {}
    for index, element in enumerate(elements):
        path = f"elements[{index}]"
        if not isinstance(element, dict):
            errors.append({"path": path, "issue": "must be an object"})
            continue
        element_id = str(element.get("element_id", "")).strip()
        if not element_id:
            errors.append({"path": path + ".element_id", "issue": "required"})
        elif element_id in ids:
            errors.append({"path": path + ".element_id", "issue": f"duplicate id; first used at {ids[element_id]}"})
        else:
            ids[element_id] = path
        if element.get("kind") not in {"part", "stage", "milestone", "decision", "material", "instrument", "other"}:
            errors.append({"path": path + ".kind", "issue": "unsupported or missing kind"})
        if not str(element.get("label", "")).strip():
            errors.append({"path": path + ".label", "issue": "required"})
        if "quantity" in element and (isinstance(element.get("quantity"), bool) or not isinstance(element.get("quantity"), (int, float, str, type(None)))):
            errors.append({"path": path + ".quantity", "issue": "must be a number, string, or null"})
        if "parameters" in element and not isinstance(element.get("parameters"), dict):
            errors.append({"path": path + ".parameters", "issue": "must be an object"})
        if "interfaces" in element and not isinstance(element.get("interfaces"), list):
            errors.append({"path": path + ".interfaces", "issue": "must be an array"})
        for field in ("source", "evidence"):
            value = str(element.get(field, "")).strip()
            if not value:
                errors.append({"path": path + "." + field, "issue": "required; do not draw unsupported elements"})
            elif field == "evidence" and len(value) > 30:
                errors.append({"path": path + ".evidence", "issue": "must be an exact source excerpt of at most 30 characters"})
        if diagram_type == "technical_route" and element.get("kind") == "stage":
            status = element.get("sequence_status")
            index_value = element.get("sequence_index")
            basis = str(element.get("sequence_basis") or "").strip()
            if status not in {"established", "undetermined"}:
                errors.append({"path": path + ".sequence_status", "issue": "stage requires established or undetermined"})
            elif status == "established":
                if isinstance(index_value, bool) or not isinstance(index_value, int) or index_value < 1 or not basis:
                    errors.append({"path": path, "issue": "established sequence requires positive sequence_index and source-backed sequence_basis"})
            elif index_value is not None:
                errors.append({"path": path + ".sequence_index", "issue": "must be null when order is undetermined"})
            for field in ("inputs", "outputs"):
                if not isinstance(element.get(field), list):
                    errors.append({"path": path + "." + field, "issue": "must be an array; use [] when source does not specify"})
        if diagram_type == "apparatus" and element.get("kind") == "part":
            if "quantity" not in element:
                warnings.append({"path": path + ".quantity", "issue": "quantity not recorded; use null when source is silent"})
            if "interfaces" not in element or not isinstance(element.get("interfaces"), list):
                warnings.append({"path": path + ".interfaces", "issue": "interface inventory not recorded"})

    if diagram_type == "technical_route":
        stages = [element for element in elements
                  if isinstance(element, dict) and element.get("kind") == "stage"]
        established_indexes = [element.get("sequence_index") for element in stages
                               if element.get("sequence_status") == "established"
                               and isinstance(element.get("sequence_index"), int)]
        if len(established_indexes) != len(set(established_indexes)):
            errors.append({"path": "elements[].sequence_index",
                           "issue": "duplicate sequence_index among established stages; numbering must match source steps"})
        all_established_numbered = (
            bool(stages)
            and all(element.get("sequence_status") == "established"
                    and isinstance(element.get("sequence_index"), int)
                    for element in stages)
        )
        if all_established_numbered and set(established_indexes) != set(range(1, len(stages) + 1)):
            warnings.append({"path": "elements[].sequence_index",
                             "issue": "established stage numbering is not contiguous 1..N; verify against the source step numbering"})

    connection_ids: set[str] = set(ids)
    for index, connection in enumerate(connections):
        path = f"connections[{index}]"
        if not isinstance(connection, dict):
            errors.append({"path": path, "issue": "must be an object"})
            continue
        connection_id = str(connection.get("element_id", "")).strip()
        if not connection_id:
            errors.append({"path": path + ".element_id", "issue": "required"})
        elif connection_id in connection_ids:
            errors.append({"path": path + ".element_id", "issue": "duplicate id across elements and connections"})
        else:
            connection_ids.add(connection_id)
        for field in ("source", "evidence", "connection_kind"):
            value = str(connection.get(field, "")).strip()
            if not value:
                errors.append({"path": path + "." + field, "issue": "required"})
            elif field == "evidence" and len(value) > 30:
                errors.append({"path": path + ".evidence", "issue": "must be an exact source excerpt of at most 30 characters"})
        if connection.get("flow_type") not in {"material", "energy", "information", "unknown"}:
            errors.append({"path": path + ".flow_type", "issue": "must be material, energy, information, or unknown"})
        direction = connection.get("direction_status")
        if direction == "explicit":
            start = connection.get("from_element_id")
            end = connection.get("to_element_id")
            if not isinstance(start, str) or not isinstance(end, str) or not start.strip() or not end.strip() or start == end:
                errors.append({"path": path, "issue": "explicit direction requires distinct string from_element_id and to_element_id"})
            else:
                for endpoint in (start, end):
                    if endpoint not in ids:
                        errors.append({"path": path, "issue": f"connection endpoint does not exist: {endpoint}"})
        elif direction == "undetermined":
            endpoints = connection.get("endpoints")
            endpoints_valid = (
                isinstance(endpoints, list) and len(endpoints) == 2
                and all(isinstance(item, str) and item.strip() for item in endpoints)
                and endpoints[0] != endpoints[1]
                and all(item in ids for item in endpoints)
            )
            if not endpoints_valid:
                errors.append({"path": path + ".endpoints", "issue": "undetermined direction requires exactly two distinct existing string endpoint ids"})
            if connection.get("from_element_id") or connection.get("to_element_id"):
                errors.append({"path": path, "issue": "do not assign from/to when source direction is undetermined"})
        else:
            errors.append({"path": path + ".direction_status", "issue": "must be explicit or undetermined"})

    return {
        "status": "pass" if not errors else "fail",
        "diagram_type": diagram_type,
        "element_count": len(elements),
        "connection_count": len(connections),
        "errors": errors,
        "warnings": warnings,
        "scope_note": "Structural validation only; verify every label, endpoint, direction, parameter, and sequence against the cited source.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir_json")
    parser.add_argument("--out", default="ir_validation.json")
    args = parser.parse_args()
    path = Path(args.ir_json)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        report = {"status": "fail", "errors": [{"path": "$", "issue": str(exc)}], "warnings": []}
    else:
        report = validate(payload)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(out, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "errors": len(report.get("errors", [])),
                      "warnings": len(report.get("warnings", [])), "report": str(out)}, ensure_ascii=False))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
