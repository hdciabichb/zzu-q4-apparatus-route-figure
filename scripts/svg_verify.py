#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strict structural verification for editable, source-mapped SVG diagrams.

Verify mode:
  python3 scripts/svg_verify.py figure.svg --map content_map.json --out verify.json

Source-preserving edit diff mode:
  python3 scripts/svg_verify.py edited.svg --diff original.svg --out edit_diff.json

A PASS means the SVG has unique semantic IDs, visible editable labels that
match the content map, and complete keyed legend entries for all semantic
connections. It does not prove scientific truth or detect text embedded in a
raster image; raster assets remain subject to visual review.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any
from xml.etree import ElementTree as ET

LAYER_PREFIX = "layer-"
REQUIRED_LAYERS = {"layer-parts", "layer-links", "layer-labels", "layer-legend"}
SEMANTIC_PREFIXES = (
    "part-", "component-", "edge-", "connection-", "stage-",
    "node-", "milestone-", "process-",
)
GRAPHIC_TAGS = {"path", "line", "rect", "circle", "ellipse", "polygon", "polyline", "use"}
TEXT_TAGS = {"text", "tspan"}
CONNECTION_PREFIXES = ("edge-", "connection-")

# An arrowhead may be a <marker> reference or an explicitly drawn filled head.
ARROW_RE = re.compile(
    r'marker-(?:end|start)\s*=|'
    r'<[a-zA-Z0-9:]+[^>]*fill="(?!none)[^"]+"[^>]*stroke="none"|'
    r'<[a-zA-Z0-9:]+[^>]*stroke="none"[^>]*fill="(?!none)[^"]+"'
)


class VerificationError(RuntimeError):
    pass


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def normalize_text(value: str) -> str:
    """Normalize Unicode and whitespace without changing punctuation/content."""
    value = unicodedata.normalize("NFC", value or "")
    return "".join(value.split())


def is_semantic_id(element: ET.Element) -> bool:
    element_id = element.get("id", "")
    return element.get("data-semantic", "").lower() in {"1", "true", "yes"} or element_id.startswith(SEMANTIC_PREFIXES)


def _text_value(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def _is_hidden(node: ET.Element, ancestors: dict[int, ET.Element]) -> bool:
    current: ET.Element | None = node
    while current is not None:
        style = current.get("style", "")
        declarations = {}
        for item in style.split(";"):
            if ":" in item:
                key, value = item.split(":", 1)
                declarations[key.strip().lower()] = value.strip().lower()
        display = current.get("display", declarations.get("display", "")).lower()
        visibility = current.get("visibility", declarations.get("visibility", "")).lower()
        opacity = current.get("opacity", declarations.get("opacity", "1")).lower()
        if display == "none" or visibility in {"hidden", "collapse"} or opacity in {"0", "0.0", "0%"}:
            return True
        current = ancestors.get(id(current))
    return False


def _semantic_visible_text(root: ET.Element, element: ET.Element, ancestors: dict[int, ET.Element]) -> str:
    """Return editable, non-hidden text attached to a semantic element.

    Labels may be nested inside the semantic group, or be external <text>
    nodes with data-label-for="<semantic-id>". Nested semantic children are
    excluded to prevent a parent group from stealing another element's label.
    """
    element_id = element.get("id", "")
    nested_semantic_roots = {
        id(child) for child in element.iter()
        if child is not element and is_semantic_id(child)
    }
    pieces: list[str] = []
    for node in element.iter():
        if id(node) in nested_semantic_roots or _is_hidden(node, ancestors):
            continue
        if local_name(node.tag) == "text":
            value = _text_value(node)
            if value:
                pieces.append(value)
    for node in root.iter():
        if local_name(node.tag) == "text" and node.get("data-label-for") == element_id and not _is_hidden(node, ancestors):
            value = _text_value(node)
            if value:
                pieces.append(value)
    # De-duplicate only exact repeated strings while preserving authored order.
    unique: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        normalized = normalize_text(piece)
        if normalized and normalized not in seen:
            unique.append(piece)
            seen.add(normalized)
    return " ".join(unique).strip()


def parse_svg(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise VerificationError(f"SVG not found: {path}")
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise VerificationError(f"SVG parse failed: {exc}") from exc
    if local_name(root.tag) != "svg":
        raise VerificationError("root element is not <svg>")

    layers: list[str] = []
    semantic_elements: dict[str, ET.Element] = {}
    all_ids: list[str] = []
    text_nodes = image_nodes = foreign_object_nodes = 0
    for element in root.iter():
        tag = local_name(element.tag)
        element_id = element.get("id", "")
        if element_id:
            all_ids.append(element_id)
        if tag == "g" and element_id.startswith(LAYER_PREFIX):
            layers.append(element_id)
        if is_semantic_id(element):
            if element_id:
                semantic_elements[element_id] = element
            else:
                raise VerificationError("data-semantic element has no id")
        if tag in TEXT_TAGS:
            text_nodes += 1
        elif tag == "image":
            image_nodes += 1
        elif tag == "foreignObject":
            foreign_object_nodes += 1
    duplicate_ids = sorted(k for k, count in Counter(all_ids).items() if count > 1)
    duplicate_semantic_ids = sorted(k for k, count in Counter(
        element.get("id", "") for element in root.iter() if is_semantic_id(element)
    ).items() if count > 1)
    ancestors: dict[int, ET.Element] = {}
    for parent in root.iter():
        for child in list(parent):
            ancestors[id(child)] = parent
    visible_text = {
        element_id: _semantic_visible_text(root, element, ancestors)
        for element_id, element in semantic_elements.items()
    }
    return {
        "root": root,
        "layers": layers,
        "semantic_elements": semantic_elements,
        "visible_text": visible_text,
        "all_ids": all_ids,
        "duplicate_ids": duplicate_ids,
        "duplicate_semantic_ids": duplicate_semantic_ids,
        "text_nodes": text_nodes,
        "image_nodes": image_nodes,
        "foreign_object_nodes": foreign_object_nodes,
        "ancestors": ancestors,
    }


def load_content_map(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerificationError(f"cannot read content map JSON: {exc}") from exc
    if isinstance(payload, dict):
        payload = payload.get("content_map")
    if not isinstance(payload, list):
        raise VerificationError("content map must be a list or an object containing a content_map list")
    if not all(isinstance(item, dict) for item in payload):
        raise VerificationError("every content_map entry must be an object")
    return payload


DIMENSION_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|mm|cm|in|pt|pc)?\s*$", re.I)
_UNIT_TO_PX = {"px": 1.0, "mm": 96.0 / 25.4, "cm": 96.0 / 2.54, "in": 96.0,
               "pt": 96.0 / 72.0, "pc": 96.0 / 6.0, None: 1.0}


def _canvas_size_px(root: ET.Element) -> tuple[float, float] | None:
    values: list[float] = []
    for attribute in ("width", "height"):
        match = DIMENSION_RE.match(root.get(attribute) or "")
        if not match:
            return None
        values.append(float(match.group(1)) * _UNIT_TO_PX[match.group(2)])
    if any(value <= 0 for value in values):
        return None
    return values[0], values[1]


def _canvas_overflow_flags(root: ET.Element, ancestors: dict[int, ET.Element],
                           width: float, height: float) -> list[dict[str, Any]]:
    """Flag plain-coordinate text and closed shapes that lie outside the canvas.

    Elements under a transform ancestor or inside <defs> are skipped because
    their final coordinates cannot be derived from the attributes alone.
    Paths and lines are not checked because partially clipped arrows and
    connectors are a layout-quality issue handled by visual review.
    """
    margin = max(2.0, 0.01 * max(width, height))
    flags: list[dict[str, Any]] = []

    def under_transform(node: ET.Element) -> bool:
        current = ancestors.get(id(node))
        while current is not None:
            if current.get("transform"):
                return True
            current = ancestors.get(id(current))
        return False

    def under_defs(node: ET.Element) -> bool:
        current = ancestors.get(id(node))
        while current is not None:
            if local_name(current.tag) == "defs":
                return True
            current = ancestors.get(id(current))
        return False

    def number(value: str | None) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    for node in root.iter():
        if under_defs(node) or under_transform(node) or _is_hidden(node, ancestors):
            continue
        tag = local_name(node.tag)
        if tag == "text":
            x, y = number(node.get("x")), number(node.get("y"))
            if x is not None and y is not None and (
                    x < -margin or x > width + margin or y < -margin or y > height + margin):
                flags.append({"id": node.get("id") or "<text>", "kind": "text", "x": x, "y": y})
        elif tag == "rect":
            values = [number(node.get(attribute)) for attribute in ("x", "y", "width", "height")]
            if all(value is not None for value in values):
                x, y, w, h = values
                if x < -margin or y < -margin or x + w > width + margin or y + h > height + margin:
                    flags.append({"id": node.get("id") or "<rect>", "kind": "rect",
                                  "x": x, "y": y, "width": w, "height": h})
        elif tag == "circle":
            values = [number(node.get(attribute)) for attribute in ("cx", "cy", "r")]
            if all(value is not None for value in values):
                cx, cy, r = values
                if cx - r < -margin or cy - r < -margin or cx + r > width + margin or cy + r > height + margin:
                    flags.append({"id": node.get("id") or "<circle>", "kind": "circle",
                                  "cx": cx, "cy": cy, "r": r})
        elif tag == "ellipse":
            values = [number(node.get(attribute)) for attribute in ("cx", "cy", "rx", "ry")]
            if all(value is not None for value in values):
                cx, cy, rx, ry = values
                if cx - rx < -margin or cy - ry < -margin or cx + rx > width + margin or cy + ry > height + margin:
                    flags.append({"id": node.get("id") or "<ellipse>", "kind": "ellipse",
                                  "cx": cx, "cy": cy, "rx": rx, "ry": ry})
    return flags


def _legend_metrics(root: ET.Element) -> dict[str, Any]:
    legend = next((element for element in root.iter()
                   if element.get("id") in {"layer-legend", "legend"}), None)
    if legend is None:
        return {"present": False, "entry_count": 0, "entries": [], "unkeyed_text_labels": 0}

    entries: list[dict[str, Any]] = []
    for entry in legend.iter():
        key = entry.get("data-legend-key", "").strip()
        if not key:
            continue
        text = " ".join(
            _text_value(node) for node in entry.iter()
            if local_name(node.tag) == "text" and _text_value(node)
        ).strip()
        graphics = [
            node for node in entry.iter()
            if local_name(node.tag) in GRAPHIC_TAGS
            and node.get("data-legend-background") != "true"
        ]
        # A nested keyed entry belongs to itself, not its parent entry.
        nested_keys = [node for node in entry.iter() if node is not entry and node.get("data-legend-key")]
        if nested_keys:
            continue
        entries.append({"key": key, "text": text, "graphic_count": len(graphics)})

    parent_by_child: dict[int, ET.Element] = {}
    for parent in legend.iter():
        for child in list(parent):
            parent_by_child[id(child)] = parent
    unkeyed_text_labels = 0
    total_text_labels = 0
    for node in legend.iter():
        if local_name(node.tag) != "text" or not _text_value(node):
            continue
        total_text_labels += 1
        current = node
        inside_keyed_entry = False
        while id(current) in parent_by_child:
            current = parent_by_child[id(current)]
            if current.get("data-legend-key"):
                inside_keyed_entry = True
                break
        if not inside_keyed_entry:
            unkeyed_text_labels += 1
    return {"present": True, "entry_count": len(entries), "entries": entries,
            "text_labels": total_text_labels, "unkeyed_text_labels": unkeyed_text_labels}


def load_ir(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise VerificationError("IR root must be a JSON object")
    return payload


def _ir_checks(data: dict[str, Any], ir: dict[str, Any]) -> dict[str, Any]:
    """Cross-check the drawn figure against the intermediate representation.

    Catches the classic failures the rubric names: a component present in the
    extraction but missing from the figure, an invented connection, and an
    arrow drawn for a link whose direction the source never states.
    """
    ir_elements = [str(item.get("element_id")) for item in ir.get("elements") or []
                   if isinstance(item, dict) and item.get("element_id")]
    ir_connections = [item for item in ir.get("connections") or [] if isinstance(item, dict)]
    ir_connection_ids = [str(item.get("element_id")) for item in ir_connections if item.get("element_id")]
    svg_ids = set(data["semantic_elements"])

    missing_in_svg = sorted(set(ir_elements) - svg_ids)
    extra_in_svg = sorted(svg_ids - set(ir_elements) - set(ir_connection_ids))
    missing_connections = sorted(set(ir_connection_ids) - svg_ids)

    direction_issues = []
    for connection in ir_connections:
        element_id = str(connection.get("element_id") or "")
        element = data["semantic_elements"].get(element_id)
        if element is None:
            continue
        markup = ET.tostring(element, encoding="unicode")
        has_arrow = bool(ARROW_RE.search(markup))
        status = connection.get("direction_status")
        if status == "explicit" and not has_arrow:
            direction_issues.append({"element_id": element_id, "expected": "arrow",
                                     "observed": "no arrowhead; source states the direction"})
        elif status == "undetermined" and has_arrow:
            direction_issues.append({"element_id": element_id, "expected": "no arrowhead",
                                     "observed": "arrowhead drawn although the source does not state a direction"})

    ok = not (missing_in_svg or extra_in_svg or missing_connections or direction_issues)
    return {
        "item": "ir_svg_consistency",
        "expected": "every IR element and connection is drawn once, no extra semantic element is invented, and arrowheads match direction_status",
        "observed": {"ir_element_count": len(ir_elements), "ir_connection_count": len(ir_connection_ids),
                     "ir_elements_missing_in_svg": missing_in_svg,
                     "svg_semantic_ids_absent_from_ir": extra_in_svg,
                     "ir_connections_missing_in_svg": missing_connections,
                     "direction_mismatches": direction_issues},
        "match": ok,
    }


def verify(svg_path: Path, map_path: Path, ir_path: Path | None = None) -> dict[str, Any]:
    data = parse_svg(svg_path)
    content_map = load_content_map(map_path)
    checks: list[dict[str, Any]] = []

    found_layers = sorted(set(data["layers"]))
    missing_layers = sorted(REQUIRED_LAYERS - set(found_layers))
    duplicate_layers = sorted(k for k, count in Counter(data["layers"]).items() if count > 1)
    checks.append({
        "item": "required_layers",
        "expected": sorted(REQUIRED_LAYERS),
        "observed": found_layers,
        "missing": missing_layers,
        "duplicate": duplicate_layers,
        "match": not missing_layers and not duplicate_layers,
    })

    duplicate_ids = data["duplicate_ids"]
    semantic_ids = sorted(data["semantic_elements"])
    checks.append({
        "item": "unique_ids_and_semantic_elements",
        "expected": "all SVG id attributes unique; at least one semantic id",
        "observed": {"semantic_element_count": len(semantic_ids), "duplicate_ids": duplicate_ids},
        "match": bool(semantic_ids) and not duplicate_ids,
    })

    image_elements = [element for element in data["root"].iter() if local_name(element.tag) == "image"]
    allowed_raster_purposes = {"photograph", "reference-image", "texture", "non-text-asset"}
    unclassified_images = [
        element.get("id") or f"<image-{index}>"
        for index, element in enumerate(image_elements)
        if element.get("data-raster-purpose") not in allowed_raster_purposes
        or not element.get("aria-label", "").strip()
    ]
    text_ok = data["text_nodes"] > 0 and data["foreign_object_nodes"] == 0 and not unclassified_images
    checks.append({
        "item": "editable_text_and_raster_asset_policy",
        "expected": "labels use SVG <text>; no <foreignObject>; raster assets are explicitly classified and labelled",
        "observed": {"text_nodes": data["text_nodes"], "image_nodes": data["image_nodes"],
                     "foreign_object_nodes": data["foreign_object_nodes"],
                     "unclassified_images": unclassified_images},
        "match": text_ok,
    })

    missing_visible_labels = sorted(
        element_id for element_id, value in data["visible_text"].items()
        if not normalize_text(value)
    )
    checks.append({
        "item": "semantic_elements_have_visible_editable_labels",
        "expected": "every semantic element has visible SVG text, nested or linked with data-label-for",
        "observed": {"missing_labels": missing_visible_labels,
                     "labelled_count": len(data["visible_text"]) - len(missing_visible_labels)},
        "match": bool(semantic_ids) and not missing_visible_labels,
    })

    legend = _legend_metrics(data["root"])
    legend_keys = [entry["key"] for entry in legend["entries"]]
    duplicate_legend_keys = sorted(k for k, count in Counter(legend_keys).items() if count > 1)
    malformed_legend_entries = [entry for entry in legend["entries"]
                                if not normalize_text(entry["text"]) or entry["graphic_count"] < 1]
    connection_keys: dict[str, str] = {}
    for element_id, element in data["semantic_elements"].items():
        if element_id.startswith(CONNECTION_PREFIXES):
            key = element.get("data-legend-key", "").strip()
            connection_keys[element_id] = key
    missing_connection_keys = sorted(element_id for element_id, key in connection_keys.items() if not key)
    unmatched_connection_keys = sorted({key for key in connection_keys.values() if key and key not in set(legend_keys)})
    used_legend_keys = {key for key in connection_keys.values() if key}
    unused_legend_keys = sorted(set(legend_keys) - used_legend_keys)
    legend_ok = (
        legend["present"] and legend["entry_count"] > 0
        and not duplicate_legend_keys and not malformed_legend_entries
        and not missing_connection_keys and not unmatched_connection_keys
        and not unused_legend_keys
    )
    checks.append({
        "item": "legend_content_and_connection_mapping",
        "expected": "each keyed legend entry has visible text and a graphic; every semantic connection references a matching legend key, and every legend key is actually drawn",
        "observed": {**legend, "duplicate_legend_keys": duplicate_legend_keys,
                     "malformed_entries": malformed_legend_entries,
                     "connections_without_legend_key": missing_connection_keys,
                     "connection_keys_missing_from_legend": unmatched_connection_keys,
                     "legend_keys_not_used_in_figure": unused_legend_keys},
        "match": legend_ok,
    })

    map_ids = [str(item.get("element_id", "")).strip() for item in content_map]
    duplicate_map_ids = sorted(k for k, count in Counter(map_ids).items() if k and count > 1)
    malformed_entries = []
    map_text_mismatches = []
    for index, item in enumerate(content_map):
        required = ("element_id", "text", "source", "evidence")
        missing = [key for key in required if not str(item.get(key, "")).strip()]
        evidence = str(item.get("evidence", ""))
        if len(evidence) > 30:
            missing.append("evidence_exceeds_30_chars")
        element_id = str(item.get("element_id", "")).strip()
        actual_text = data["visible_text"].get(element_id, "")
        if element_id in data["semantic_elements"] and normalize_text(str(item.get("text", ""))) != normalize_text(actual_text):
            map_text_mismatches.append({"element_id": element_id, "map_text": item.get("text"),
                                        "svg_visible_text": actual_text})
        if missing:
            malformed_entries.append({"index": index, "element_id": item.get("element_id"), "issues": missing})
    svg_set, map_set = set(semantic_ids), set(map_ids)
    svg_without_map = sorted(svg_set - map_set)
    map_without_svg = sorted(map_set - svg_set)
    map_ok = (bool(content_map) and not duplicate_map_ids and not malformed_entries
              and not svg_without_map and not map_without_svg and not map_text_mismatches)
    checks.append({
        "item": "content_map_bidirectional_consistency",
        "expected": "every semantic SVG id maps once; each map text equals the visible SVG label; each entry has source/evidence",
        "observed": {"content_map_count": len(content_map), "svg_semantic_count": len(semantic_ids),
                     "svg_without_map": svg_without_map, "map_without_svg": map_without_svg,
                     "duplicate_map_ids": duplicate_map_ids, "malformed_entries": malformed_entries,
                     "map_text_mismatches": map_text_mismatches},
        "match": map_ok,
    })

    canvas = _canvas_size_px(data["root"])
    overflow_flags = _canvas_overflow_flags(data["root"], data["ancestors"], *canvas) if canvas else []
    checks.append({
        "item": "canvas_bounds_heuristic",
        "expected": "plain-coordinate text and closed shapes stay inside the declared canvas",
        "observed": {"canvas_px": canvas, "overflow_count": len(overflow_flags),
                     "overflow": overflow_flags[:20]},
        "match": not overflow_flags,
    })

    if ir_path is not None:
        try:
            checks.append(_ir_checks(data, load_ir(ir_path)))
        except (OSError, json.JSONDecodeError, VerificationError) as exc:
            checks.append({"item": "ir_svg_consistency", "expected": "readable IR",
                           "observed": {"error": str(exc)}, "match": False})

    failures = [check["item"] for check in checks if not check["match"]]
    return {
        "svg": str(svg_path),
        "content_map": str(map_path),
        "ir": str(ir_path) if ir_path is not None else None,
        "checks": checks,
        "fail_count": len(failures),
        "failed_checks": failures,
        "semantic_element_count": len(semantic_ids),
        "status": "pass" if not failures else "fail",
        "scope_note": "Mechanical checks only. They do not prove scientific interpretation. Raster images may contain text that cannot be detected from SVG structure; visually inspect all raster assets and do not let them carry unique labels or connections.",
    }


def _snapshot(root: ET.Element, element_id: str) -> str | None:
    for element in root.iter():
        if element.get("id") == element_id and is_semantic_id(element):
            return ET.tostring(element, encoding="unicode")
    return None


def diff(original_path: Path, edited_path: Path) -> dict[str, Any]:
    original = parse_svg(original_path)
    edited = parse_svg(edited_path)
    invalid = {
        "original_duplicate_ids": original["duplicate_ids"],
        "edited_duplicate_ids": edited["duplicate_ids"],
    }
    original_ids = set(original["semantic_elements"])
    edited_ids = set(edited["semantic_elements"])
    records: list[dict[str, Any]] = []
    for element_id in sorted(original_ids | edited_ids):
        before = _snapshot(original["root"], element_id) if element_id in original_ids else None
        after = _snapshot(edited["root"], element_id) if element_id in edited_ids else None
        changed = before != after
        records.append({"element_id": element_id, "changed": changed,
                        "before": before if changed else None,
                        "after": after if changed else None})
    changed_count = sum(1 for record in records if record["changed"])
    valid = bool(records) and not invalid["original_duplicate_ids"] and not invalid["edited_duplicate_ids"]
    return {
        "original": str(original_path),
        "edited": str(edited_path),
        "total_semantic_elements": len(records),
        "changed_count": changed_count,
        "unchanged_count": len(records) - changed_count,
        "edit_diff": records,
        "id_integrity": invalid,
        "status": "ok" if valid else "fail",
        "scope_note": "Diff is a structural change record; it does not establish whether edits were authorized by the work order.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", help="SVG file to verify, or edited SVG in --diff mode")
    parser.add_argument("--map", help="content_map.json or result.json containing content_map")
    parser.add_argument("--ir", help="optional diagram_ir.json; cross-checks elements, connections and arrowheads")
    parser.add_argument("--diff", help="original SVG; enables source-preserving diff mode")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    output = Path(args.out or ("edit_diff.json" if args.diff else "verify_report.json"))
    try:
        if args.diff:
            report = diff(Path(args.diff), Path(args.svg))
        else:
            if not args.map:
                parser.error("--map is required in verification mode")
            report = verify(Path(args.svg), Path(args.map),
                            Path(args.ir) if args.ir else None)
    except VerificationError as exc:
        report = {"status": "fail", "error": str(exc), "fail_count": 1}
    output.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(output, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"report": str(output), "status": report.get("status"),
                      "fail_count": report.get("fail_count"),
                      "changed_count": report.get("changed_count")}, ensure_ascii=False))
    return 0 if report.get("status") in {"pass", "ok"} else 1


if __name__ == "__main__":
    sys.exit(main())
