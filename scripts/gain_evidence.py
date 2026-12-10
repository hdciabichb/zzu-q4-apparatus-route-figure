#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compute source-verification metrics and compare only real paired evaluations.

Examples:
  python3 scripts/gain_evidence.py --result output/result.json --source input/materials
  python3 scripts/gain_evidence.py --result skill_run.json --baseline-result baseline_run.json --source input/materials --write

A baseline comparison is deliberately unavailable unless both run records carry
matching case_id, input_sha256, evaluation.protocol_id, and independently
recorded evaluation.manual_review_items. The script never simulates a baseline
from keywords, numbers, or missing content-map entries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any

TEXT_SUFFIXES = {".txt", ".md", ".json", ".jsonl", ".csv", ".tsv", ".xml", ".yaml", ".yml"}
RELATION_TERMS = ("relation", "connection", "direction", "连接", "方向", "关系")
ENTITY_TERMS = ("entity", "component", "part", "stage", "部件", "实体", "阶段")


def load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return payload


def _normalise_quote(value: str) -> str:
    return re.sub(r"\s+", "", value)


def read_sources(source: str | None) -> tuple[str, list[dict[str, Any]], str | None]:
    if not source:
        return "", [], None
    path = Path(source)
    if not path.exists():
        raise ValueError(f"source path does not exist: {path}")
    files = [path] if path.is_file() else sorted(
        candidate for candidate in path.rglob("*")
        if candidate.is_file() and candidate.suffix.lower() in TEXT_SUFFIXES
    )
    chunks: list[str] = []
    manifests: list[dict[str, Any]] = []
    digest = hashlib.sha256()
    for file_path in files:
        try:
            raw = file_path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            manifests.append({"path": str(file_path), "read_status": "failed", "error": str(exc)})
            continue
        chunks.append(text)
        file_hash = hashlib.sha256(raw).hexdigest()
        manifests.append({"path": str(file_path), "sha256": file_hash, "bytes": len(raw), "read_status": "ok"})
        digest.update(str(file_path.name).encode("utf-8"))
        digest.update(b"\0")
        digest.update(raw)
    corpus = "\n".join(chunks)
    return corpus, manifests, digest.hexdigest() if any(item.get("read_status") == "ok" for item in manifests) else None


def content_map_from(result: dict[str, Any]) -> list[dict[str, Any]]:
    value = result.get("content_map", [])
    if isinstance(value, dict):
        value = [dict(entry, element_id=key) if isinstance(entry, dict) else
                 {"element_id": key, "text": str(entry)} for key, entry in value.items()]
    if not isinstance(value, list):
        raise ValueError("result.content_map must be a list or object")
    if not all(isinstance(entry, dict) for entry in value):
        raise ValueError("each content_map entry must be an object")
    return value


def _flatten_check_items(checks: Any, terms: tuple[str, ...]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(checks, dict):
        for key, value in checks.items():
            if not any(term in str(key).lower() for term in terms):
                continue
            if isinstance(value, list):
                found.extend(item for item in value if isinstance(item, dict))
            elif isinstance(value, dict):
                items = value.get("items")
                if isinstance(items, list):
                    found.extend(item for item in items if isinstance(item, dict))
                elif "match" in value:
                    found.append(value)
    elif isinstance(checks, list):
        for record in checks:
            if not isinstance(record, dict):
                continue
            label = " ".join(str(record.get(key, "")) for key in ("check", "type", "category", "name")).lower()
            if any(term in label for term in terms):
                items = record.get("items") or record.get("records")
                if isinstance(items, list):
                    found.extend(item for item in items if isinstance(item, dict))
                elif "match" in record or "element_id" in record:
                    found.append(record)
    return found


def compute_skill_metrics(result: dict[str, Any], corpus: str, source_available: bool) -> dict[str, Any]:
    content_map = content_map_from(result)
    evidence_entries = 0
    source_entries = 0
    verified_quotes = 0
    quote_mismatches: list[str] = []
    incomplete_entries: list[str] = []
    for index, entry in enumerate(content_map):
        element_id = str(entry.get("element_id", "")).strip() or f"<entry-{index}>"
        source = str(entry.get("source", "")).strip()
        evidence = str(entry.get("evidence", "")).strip()
        if source:
            source_entries += 1
        if not source or not evidence:
            incomplete_entries.append(element_id)
        if evidence:
            evidence_entries += 1
            if source_available:
                if _normalise_quote(evidence) in _normalise_quote(corpus):
                    verified_quotes += 1
                else:
                    quote_mismatches.append(element_id)

    checks = result.get("compliance_checks", [])
    relation_items = _flatten_check_items(checks, RELATION_TERMS)
    entity_items = _flatten_check_items(checks, ENTITY_TERMS)

    def check_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        known = [item for item in items if isinstance(item.get("match"), bool)]
        passed = sum(1 for item in known if item["match"] is True)
        unresolved = [item for item in items if not isinstance(item.get("match"), bool) or item.get("match") is False]
        return {"total": len(items), "decided": len(known), "passed": passed,
                "pass_rate": round(passed / len(known), 4) if known else None,
                "unresolved_or_failed": len(unresolved)}

    relation_summary = check_summary(relation_items)
    entity_summary = check_summary(entity_items)
    machine_flags = len(incomplete_entries) + len(quote_mismatches) + relation_summary["unresolved_or_failed"] + entity_summary["unresolved_or_failed"]
    return {
        "content_map_entries": len(content_map),
        "entries_with_source": source_entries,
        "entries_with_evidence": evidence_entries,
        "source_evidence_completeness": round(source_entries / len(content_map), 4) if content_map else None,
        "quote_verification": {
            "status": "evaluated" if source_available else "not_run_no_text_source",
            "verified": verified_quotes if source_available else None,
            "with_evidence": evidence_entries,
            "verbatim_rate": round(verified_quotes / evidence_entries, 4) if source_available and evidence_entries else None,
            "mismatched_element_ids": quote_mismatches,
        },
        "relation_checks": relation_summary,
        "entity_checks": entity_summary,
        "machine_flagged_items_for_manual_review": machine_flags,
        "machine_flag_details": {
            "incomplete_source_or_evidence": incomplete_entries,
            "quote_mismatches": quote_mismatches,
        },
        "note": "Machine flags are not measured human labour. They must not be presented as actual review time or as a baseline comparison.",
    }


def _evaluation_record(result: dict[str, Any]) -> dict[str, Any] | None:
    evaluation = result.get("evaluation") or result.get("evaluation_metrics")
    return evaluation if isinstance(evaluation, dict) else None


def _run_metadata(result: dict[str, Any]) -> dict[str, Any] | None:
    metadata = result.get("run_metadata")
    return metadata if isinstance(metadata, dict) else None


def compare_real_evaluations(skill: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    skill_meta, base_meta = _run_metadata(skill), _run_metadata(baseline)
    skill_eval, base_eval = _evaluation_record(skill), _evaluation_record(baseline)
    reasons: list[str] = []
    if not skill_meta or not base_meta:
        reasons.append("both runs must include run_metadata")
    if not skill_eval or not base_eval:
        reasons.append("both runs must include evaluation records")
    if skill.get("case_id") != baseline.get("case_id") or not skill.get("case_id"):
        reasons.append("case_id differs or is missing")
    if skill_meta and base_meta:
        if not skill_meta.get("run_id") or not base_meta.get("run_id"):
            reasons.append("both run_metadata records must include distinct run_id values")
        elif skill_meta.get("run_id") == base_meta.get("run_id"):
            reasons.append("baseline and skill must be distinct runs")
    if skill_meta and base_meta and (not skill_meta.get("input_sha256") or skill_meta.get("input_sha256") != base_meta.get("input_sha256")):
        reasons.append("input_sha256 is missing or differs")
    if skill_meta and base_meta and skill_meta.get("agent_mode") not in {"skill", "skill_agent"}:
        reasons.append("skill run_metadata.agent_mode must be 'skill' or 'skill_agent'")
    if skill_meta and base_meta and base_meta.get("agent_mode") not in {"baseline", "base_agent"}:
        reasons.append("baseline run_metadata.agent_mode must be 'baseline' or 'base_agent'")
    if skill_eval and base_eval:
        if not skill_eval.get("protocol_id") or skill_eval.get("protocol_id") != base_eval.get("protocol_id"):
            reasons.append("evaluation.protocol_id is missing or differs")
        for label, evaluation in (("skill", skill_eval), ("baseline", base_eval)):
            value = evaluation.get("manual_review_items")
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                reasons.append(f"{label} evaluation.manual_review_items must be a non-negative integer")
            if not evaluation.get("reviewer_or_evaluator") or not evaluation.get("reviewed_at"):
                reasons.append(f"{label} evaluation must record reviewer_or_evaluator and reviewed_at")
    if reasons:
        return {"status": "not_comparable", "reasons": reasons,
                "note": "No reduction is calculated. Run both agents on the exact same case/input and evaluate with the same protocol."}

    def compare_numeric(metric: str, baseline_record: dict[str, Any], skill_record: dict[str, Any], lower_is_better: bool) -> dict[str, Any] | None:
        baseline_value = baseline_record.get(metric)
        skill_value = skill_record.get(metric)
        valid_types = (int, float)
        if (isinstance(baseline_value, bool) or not isinstance(baseline_value, valid_types)
                or isinstance(skill_value, bool) or not isinstance(skill_value, valid_types)):
            return None
        delta = skill_value - baseline_value
        improvement = -delta if lower_is_better else delta
        return {"baseline": baseline_value, "skill": skill_value, "delta_skill_minus_baseline": delta,
                "improvement": improvement, "lower_is_better": lower_is_better}

    metric_comparisons = {}
    for metric in ("manual_review_items", "scientific_error_count", "critical_error_count"):
        comparison = compare_numeric(metric, base_eval, skill_eval, lower_is_better=True)
        if comparison is not None:
            metric_comparisons[metric] = comparison
    for metric in ("quality_score", "completion_rate"):
        comparison = compare_numeric(metric, base_eval, skill_eval, lower_is_better=False)
        if comparison is not None:
            metric_comparisons[metric] = comparison
    for metric in ("elapsed_seconds", "model_requests", "tool_calls"):
        comparison = compare_numeric(metric, base_meta, skill_meta, lower_is_better=True)
        if comparison is not None:
            metric_comparisons[metric] = comparison

    baseline_count = base_eval["manual_review_items"]
    skill_count = skill_eval["manual_review_items"]
    reduction = baseline_count - skill_count
    return {
        "status": "comparable",
        "case_id": skill["case_id"],
        "input_sha256": skill_meta["input_sha256"],
        "protocol_id": skill_eval["protocol_id"],
        "baseline_manual_review_items": baseline_count,
        "skill_manual_review_items": skill_count,
        "reduction": reduction,
        "reduction_rate": round(reduction / baseline_count, 4) if baseline_count else None,
        "paired_metric_comparisons": metric_comparisons,
        "skill_reviewed_at": skill_eval.get("reviewed_at"),
        "baseline_reviewed_at": base_eval.get("reviewed_at"),
        "reviewer_or_evaluator": skill_eval.get("reviewer_or_evaluator"),
        "note": "Counts and scores must come from independent evaluations using the same documented protocol; run metrics must come from real harness metadata. This script only compares the supplied records.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", required=True, help="Skill run result.json")
    parser.add_argument("--source", help="source text file or directory for exact quote verification")
    parser.add_argument("--baseline-result", help="actual baseline run result with paired evaluation metadata")
    parser.add_argument("--write", action="store_true", help="write gain_evidence into the Skill result JSON")
    args = parser.parse_args(argv)

    result_path = Path(args.result)
    try:
        skill_result = load_json(result_path)
        corpus, source_manifest, source_hash = read_sources(args.source)
        metrics = compute_skill_metrics(skill_result, corpus, any(item.get("read_status") == "ok" for item in source_manifest))
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        return 2

    comparison: dict[str, Any]
    if args.baseline_result:
        try:
            baseline_result = load_json(Path(args.baseline_result))
            comparison = compare_real_evaluations(skill_result, baseline_result)
        except ValueError as exc:
            comparison = {"status": "invalid_baseline", "reasons": [str(exc)]}
    else:
        comparison = {
            "status": "not_provided",
            "note": "No baseline run was supplied. The script will not synthesize or estimate a baseline.",
        }

    run_meta = _run_metadata(skill_result) or {}
    evidence = {
        "status": "computed",
        "skill_metrics": metrics,
        "paired_comparison": comparison,
        "run_efficiency": {
            "elapsed_seconds": run_meta.get("elapsed_seconds"),
            "model_requests": run_meta.get("model_requests"),
            "tool_calls": run_meta.get("tool_calls"),
            "status": "reported_from_run_metadata_only",
        },
        "source_manifest": source_manifest,
        "source_corpus_sha256": source_hash,
        "script_version": "1.0.0",
    }

    if args.write:
        skill_result["gain_evidence"] = evidence
        try:
            write_text_lf(result_path, json.dumps(skill_result, ensure_ascii=False, indent=2) + "\n")
            evidence["written_to"] = str(result_path)
        except OSError as exc:
            print(json.dumps({"status": "write_failed", "error": str(exc)}, ensure_ascii=False))
            return 2

    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    return 0 if comparison.get("status") not in {"invalid_baseline"} else 2


if __name__ == "__main__":
    sys.exit(main())
