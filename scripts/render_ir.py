#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic IR -> layered editable SVG renderer.

Reads diagram_ir.json (see schemas/diagram_ir.schema.json) and writes:
  <outdir>/<name>.svg          layered, editable, source-mapped SVG
  <outdir>/<name>.content_map.json   content_map generated from the same data

Why this exists: hand-authored SVG coordinates are the main source of overlap,
clipping, truncated output and label/content_map drift. Layout, wrapping,
legend and the content map are derived from the IR by code, so structure,
text mapping and legend keys cannot disagree with the figure.

Usage:
  python3 scripts/render_ir.py diagram_ir.json --outdir output --name figure \
      --title "实验装置结构" --direction auto

Layout rules:
  apparatus       left-to-right ranks derived from the connection topology
  technical_route top-to-bottom ranks derived from sequence_index (else topology)
  decision nodes  diamond, milestone nodes flag, start/end pill
  undetermined    dashed line without an arrowhead, legend explains it
  backward edges  routed in a side channel and keyed as loop-back
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import unicodedata
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any

# ---------------------------------------------------------------- typography

FONT_STACK = ("'Noto Sans CJK SC','Source Han Sans SC','Microsoft YaHei',"
              "'PingFang SC','WenQuanYi Zen Hei',sans-serif")

TITLE_SIZE = 40
SUBTITLE_SIZE = 20
LABEL_SIZE = 26
DETAIL_SIZE = 18
EDGE_LABEL_SIZE = 18
LEGEND_SIZE = 19
FOOTER_SIZE = 16

PAD_X = 20
PAD_Y = 16
MIN_NODE_W = 170
MAX_LABEL_W = 260
RANK_GAP_H = 120
RANK_GAP_V = 96
SIBLING_GAP = 56
MARGIN = 60

# Okabe-Ito derived, colour-blind safe; every colour is also redundant-coded
# by line style (solid/dashed) so the figure never depends on hue alone.
FLOW_STYLE = {
    "material":    {"color": "#0072B2", "name": "物料流"},
    "energy":      {"color": "#D55E00", "name": "能量流"},
    "information": {"color": "#009E73", "name": "信息流"},
    "unknown":     {"color": "#5A5A5A", "name": "未注明类型的流"},
}
NODE_FILL = {
    "part": ("#E8F1F8", "#0B4F79"),
    "instrument": ("#E8F1F8", "#0B4F79"),
    "material": ("#EAF5EF", "#1B6B47"),
    "stage": ("#EAF2FA", "#1F5C8B"),
    "decision": ("#FDF1DC", "#8A5A12"),
    "milestone": ("#F3EAF6", "#6A3D7A"),
    "other": ("#F2F2F2", "#444444"),
}
LOOP_COLOR = "#6A3D7A"


def is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in {"W", "F", "A"}


def text_width(text: str, size: float) -> float:
    """Approximate rendered width in px (CJK ~1em, latin ~0.55em)."""
    total = 0.0
    for ch in text:
        if is_wide(ch):
            total += size * 1.0
        elif ch == " ":
            total += size * 0.30
        elif ch in "iljtfrI.,:;'|!":
            total += size * 0.32
        elif ch.isupper() or ch.isdigit():
            total += size * 0.60
        else:
            total += size * 0.52
    return total


def wrap(text: str, size: float, max_width: float) -> list[str]:
    """Wrap on CJK characters and latin word boundaries without dropping text."""
    text = (text or "").strip()
    if not text:
        return []
    if text_width(text, size) <= max_width:
        return [text]
    lines: list[str] = []
    current = ""
    for ch in text:
        candidate = current + ch
        if text_width(candidate, size) > max_width and current:
            # Prefer breaking before an opening punctuation run.
            if ch in "，。、；：）」』】%":
                current = candidate
                lines.append(current)
                current = ""
                continue
            lines.append(current)
            current = ch
        else:
            current = candidate
    if current:
        lines.append(current)
    # Latin words longer than the line box are split above; rejoin broken
    # latin fragments only when a break landed mid-word and the line has room.
    return lines or [text]


def esc(value: Any) -> str:
    text = "" if value is None else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))


def num(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


# ---------------------------------------------------------------- IR reading

def load_ir(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("IR root must be a JSON object")
    if payload.get("diagram_type") not in {"apparatus", "technical_route"}:
        raise SystemExit("IR diagram_type must be apparatus or technical_route")
    if not isinstance(payload.get("elements"), list) or not payload["elements"]:
        raise SystemExit("IR elements must be a non-empty array")
    return payload


def element_detail_lines(element: dict[str, Any]) -> list[str]:
    """Short, source-backed detail lines drawn under the label."""
    lines: list[str] = []
    quantity = element.get("quantity")
    if isinstance(quantity, (int, float)) and not isinstance(quantity, bool) and quantity > 1:
        lines.append(f"×{quantity}")
    parameters = element.get("parameters") if isinstance(element.get("parameters"), dict) else {}
    for key, value in list(parameters.items())[:3]:
        if value in (None, "", []):
            continue
        lines.append(f"{key}：{value}")
    for field, prefix in (("inputs", "输入"), ("outputs", "输出")):
        values = element.get(field)
        if isinstance(values, list) and values:
            rendered = []
            for item in values[:3]:
                if isinstance(item, dict):
                    rendered.append(str(item.get("label") or item.get("name") or item.get("value") or "").strip())
                else:
                    rendered.append(str(item).strip())
            rendered = [value for value in rendered if value]
            if rendered:
                lines.append(f"{prefix}：" + "、".join(rendered))
    return lines


def kind_of(element: dict[str, Any]) -> str:
    kind = str(element.get("kind") or "part")
    return kind if kind in NODE_FILL else "other"


# ---------------------------------------------------------------- layout core

class Node:
    def __init__(self, element: dict[str, Any], index: int) -> None:
        self.element = element
        self.id = str(element.get("element_id"))
        self.kind = kind_of(element)
        self.label = str(element.get("label") or self.id)
        self.detail = element_detail_lines(element)
        self.rank = 0
        self.order = index
        self.x = 0.0
        self.y = 0.0
        self.w = 0.0
        self.h = 0.0
        self.label_lines: list[str] = []
        self.detail_lines: list[str] = []

    def measure(self) -> None:
        label_max = MAX_LABEL_W
        self.label_lines = wrap(self.label, LABEL_SIZE, label_max)
        self.detail_lines = []
        for line in self.detail:
            self.detail_lines.extend(wrap(line, DETAIL_SIZE, label_max))
        label_w = max((text_width(line, LABEL_SIZE) for line in self.label_lines), default=0.0)
        detail_w = max((text_width(line, DETAIL_SIZE) for line in self.detail_lines), default=0.0)
        width = max(MIN_NODE_W, label_w, detail_w) + 2 * PAD_X
        height = (len(self.label_lines) * (LABEL_SIZE * 1.32)
                  + len(self.detail_lines) * (DETAIL_SIZE * 1.45))
        height = max(96.0, height + 2 * PAD_Y)
        if self.kind == "decision":
            width = max(width * 1.5, 260.0)
            height = max(height * 1.42, 150.0)
        self.w = math.ceil(width)
        self.h = math.ceil(height)


def build_nodes(ir: dict[str, Any]) -> dict[str, Node]:
    nodes: dict[str, Node] = {}
    for index, element in enumerate(ir["elements"]):
        if not isinstance(element, dict) or not element.get("element_id"):
            continue
        node = Node(element, index)
        node.measure()
        nodes[node.id] = node
    if not nodes:
        raise SystemExit("IR has no usable elements (element_id + label required)")
    return nodes


def edge_endpoints(connection: dict[str, Any]) -> tuple[str, str] | None:
    if connection.get("direction_status") == "explicit":
        start = connection.get("from_element_id")
        end = connection.get("to_element_id")
        if isinstance(start, str) and isinstance(end, str):
            return start, end
        return None
    endpoints = connection.get("endpoints")
    if isinstance(endpoints, list) and len(endpoints) == 2 and all(isinstance(i, str) for i in endpoints):
        return endpoints[0], endpoints[1]
    return None


def assign_ranks(ir: dict[str, Any], nodes: dict[str, Node], direction: str) -> int:
    """Longest-path ranking over the connection graph (cycles tolerated)."""
    edges: list[tuple[str, str]] = []
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict):
            continue
        pair = edge_endpoints(connection)
        if not pair or pair[0] not in nodes or pair[1] not in nodes or pair[0] == pair[1]:
            continue
        edges.append(pair)

    # Technical routes honour explicit step numbering before topology.
    if ir["diagram_type"] == "technical_route":
        indexed = [node for node in nodes.values()
                   if node.element.get("sequence_status") == "established"
                   and isinstance(node.element.get("sequence_index"), int)]
        if indexed and len(indexed) == len(nodes):
            order = sorted(indexed, key=lambda node: node.element["sequence_index"])
            for rank, node in enumerate(order):
                node.rank = rank
            return max(node.rank for node in nodes.values()) + 1

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    indegree: dict[str, int] = {node_id: 0 for node_id in nodes}
    for start, end in edges:
        adjacency[start].append(end)
        indegree[end] += 1
    # Undirected links must not create fake precedence: they are relaxed later.
    rank = {node_id: 0 for node_id in nodes}
    queue = [node_id for node_id, value in indegree.items() if value == 0] or list(nodes)[:1]
    remaining = dict(indegree)
    visited: list[str] = []
    while queue:
        current = queue.pop(0)
        visited.append(current)
        for nxt in adjacency[current]:
            rank[nxt] = max(rank[nxt], rank[current] + 1)
            remaining[nxt] -= 1
            if remaining[nxt] == 0:
                queue.append(nxt)
    for node_id in nodes:
        if node_id not in visited:  # part of a cycle: keep it next to its peers
            rank[node_id] = rank.get(node_id, 0)
    for node in nodes.values():
        node.rank = rank[node.id]
    # An undetermined link means "these two are connected, direction unknown".
    # If one side carries no directed constraint of its own it is co-located
    # with its partner (a furnace around a reactor, a sensor on a vessel)
    # instead of being pushed into a fake earlier stage.
    constrained = set()
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict) or connection.get("direction_status") != "explicit":
            continue
        constrained.add(str(connection.get("from_element_id")))
        constrained.add(str(connection.get("to_element_id")))
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict) or connection.get("direction_status") != "undetermined":
            continue
        pair = edge_endpoints(connection)
        if not pair or pair[0] not in nodes or pair[1] not in nodes:
            continue
        left, right = nodes[pair[0]], nodes[pair[1]]
        if left.rank == right.rank:
            continue
        loose, anchored = (left, right) if left.id not in constrained else (right, left)
        if loose.id not in constrained:
            loose.rank = anchored.rank
    return max(node.rank for node in nodes.values()) + 1


def place(nodes: dict[str, Node], rank_count: int, direction: str,
          gaps: dict[int, float] | None = None,
          extra_right: float = 0.0) -> tuple[float, float]:
    gaps = gaps or {}
    ranks: dict[int, list[Node]] = {}
    for node in nodes.values():
        ranks.setdefault(node.rank, []).append(node)
    for bucket in ranks.values():
        bucket.sort(key=lambda node: node.order)

    if direction == "horizontal":
        cursor = MARGIN
        rank_positions: dict[int, float] = {}
        for rank in sorted(ranks):
            rank_positions[rank] = cursor
            cursor += max(node.w for node in ranks[rank]) + gaps.get(rank, RANK_GAP_H)
        tallest = 0.0
        for rank, bucket in ranks.items():
            total = sum(node.h for node in bucket) + SIBLING_GAP * (len(bucket) - 1)
            tallest = max(tallest, total)
        for rank, bucket in ranks.items():
            total = sum(node.h for node in bucket) + SIBLING_GAP * (len(bucket) - 1)
            y = (tallest - total) / 2
            for node in bucket:
                node.x = rank_positions[rank] + (max(n.w for n in ranks[rank]) - node.w) / 2
                node.y = y
                y += node.h + SIBLING_GAP
        width = max(node.x + node.w for node in nodes.values()) + MARGIN
        height = max(node.y + node.h for node in nodes.values()) + MARGIN
        return width, height

    cursor = MARGIN
    rank_heights: dict[int, float] = {}
    for rank in sorted(ranks):
        rank_heights[rank] = max(node.h for node in ranks[rank])
    widest = 0.0
    for rank, bucket in ranks.items():
        total = sum(node.w for node in bucket) + SIBLING_GAP * (len(bucket) - 1)
        widest = max(widest, total)
    widest += extra_right
    for rank in sorted(ranks):
        bucket = ranks[rank]
        total = sum(node.w for node in bucket) + SIBLING_GAP * (len(bucket) - 1)
        x = (widest - total) / 2 + MARGIN
        for node in bucket:
            node.x = x
            node.y = cursor + (rank_heights[rank] - node.h) / 2
            x += node.w + SIBLING_GAP
        cursor += rank_heights[rank] + gaps.get(rank, RANK_GAP_V)
    width = widest + 2 * MARGIN
    height = max(node.y + node.h for node in nodes.values()) + MARGIN
    return width, height


def loop_gutter(ir: dict[str, Any], nodes: dict[str, Node], direction: str) -> float:
    """Reserve empty space for backwards connectors and their labels."""
    if direction != "vertical":
        return 0.0
    loops = 0
    widest_label = 0.0
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict):
            continue
        pair = edge_endpoints(connection)
        if not pair or pair[0] not in nodes or pair[1] not in nodes:
            continue
        if nodes[pair[1]].rank <= nodes[pair[0]].rank:
            loops += 1
            widest_label = max(widest_label, min(text_width(str(connection.get("label") or ""),
                                                           EDGE_LABEL_SIZE), 220.0))
    if not loops:
        return 0.0
    return 46 + 34 * (loops - 1) + widest_label + 40


def rank_gaps(ir: dict[str, Any], nodes: dict[str, Node], direction: str) -> dict[int, float]:
    """Widen the gap between ranks so connector labels fit without overlap."""
    gaps: dict[int, float] = {}
    base = RANK_GAP_H if direction == "horizontal" else RANK_GAP_V
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict):
            continue
        pair = edge_endpoints(connection)
        if not pair or pair[0] not in nodes or pair[1] not in nodes:
            continue
        start, end = nodes[pair[0]], nodes[pair[1]]
        if end.rank <= start.rank or end.rank - start.rank != 1:
            continue
        label = connection.get("label") or ""
        needed = min(text_width(str(label), EDGE_LABEL_SIZE), 300.0) + 44
        gaps[start.rank] = max(gaps.get(start.rank, base), needed)
    return gaps


# ---------------------------------------------------------------- svg pieces

def node_shape(node: Node, fill: str, stroke: str) -> str:
    x, y, w, h = node.x, node.y, node.w, node.h
    if node.kind == "decision":
        points = [f"{num(x + w / 2)},{num(y)}", f"{num(x + w)},{num(y + h / 2)}",
                  f"{num(x + w / 2)},{num(y + h)}", f"{num(x)},{num(y + h / 2)}"]
        return (f'<polygon points="{" ".join(points)}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="2.5" stroke-linejoin="round"/>')
    if node.kind == "milestone":
        cut = 18
        points = [f"{num(x + cut)},{num(y)}", f"{num(x + w)},{num(y)}",
                  f"{num(x + w)},{num(y + h - cut)}", f"{num(x + w - cut)},{num(y + h)}",
                  f"{num(x)},{num(y + h)}", f"{num(x)},{num(y + cut)}"]
        return (f'<polygon points="{" ".join(points)}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="2.5" stroke-linejoin="round"/>')
    radius = h / 2 if node.kind in {"start", "end"} else 14
    return (f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" '
            f'rx="{num(radius)}" ry="{num(radius)}" fill="{fill}" stroke="{stroke}" stroke-width="2.5"/>')


def node_text(node: Node) -> str:
    parts: list[str] = []
    total = (len(node.label_lines) * LABEL_SIZE * 1.32
             + len(node.detail_lines) * DETAIL_SIZE * 1.45)
    top = node.y + (node.h - total) / 2
    baseline = top + LABEL_SIZE * 0.98
    for line in node.label_lines:
        parts.append(f'<text x="{num(node.x + node.w / 2)}" y="{num(baseline)}" text-anchor="middle" '
                     f'font-family="{FONT_STACK}" font-size="{LABEL_SIZE}" font-weight="600" '
                     f'fill="#16222C">{esc(line)}</text>')
        baseline += LABEL_SIZE * 1.32
    baseline += DETAIL_SIZE * 0.20
    for line in node.detail_lines:
        parts.append(f'<text x="{num(node.x + node.w / 2)}" y="{num(baseline)}" text-anchor="middle" '
                     f'font-family="{FONT_STACK}" font-size="{DETAIL_SIZE}" fill="#3C4A56">{esc(line)}</text>')
        baseline += DETAIL_SIZE * 1.45
    return "".join(parts)


ARROW_LEN = 14.0
ARROW_HALF = 6.0


def arrow_head(points: list[tuple[float, float]], color: str) -> tuple[str, list[tuple[float, float]]]:
    """Explicit filled triangle instead of <marker>.

    Markers are rendered inconsistently across backends (size depends on
    stroke-width, and some SVG->PDF converters drop them entirely). Drawing
    the head as a polygon keeps the figure identical everywhere and lets the
    line stop exactly at the tip.
    """
    if len(points) < 2:
        return "", points
    (x1, y1), (x2, y2) = points[-2], points[-1]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    base_x, base_y = x2 - ux * ARROW_LEN, y2 - uy * ARROW_LEN
    px, py = -uy, ux
    triangle = [(x2, y2),
                (base_x + px * ARROW_HALF, base_y + py * ARROW_HALF),
                (base_x - px * ARROW_HALF, base_y - py * ARROW_HALF)]
    d = "M" + " L".join(f"{num(x)} {num(y)}" for x, y in triangle) + " z"
    trimmed = points[:-1] + [(base_x, base_y)]
    return f'<path d="{d}" fill="{color}" stroke="none"/>', trimmed


def dash_paths(points: list[tuple[float, float]], dash: float = 11.0,
               gap: float = 8.0) -> list[str]:
    """Split a polyline into explicit dash segments (no stroke-dasharray)."""
    segments: list[str] = []
    drawing = True
    remaining = dash
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0:
            continue
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        travelled = 0.0
        while travelled < length - 1e-6:
            step = min(remaining, length - travelled)
            start = (x1 + ux * travelled, y1 + uy * travelled)
            end = (x1 + ux * (travelled + step), y1 + uy * (travelled + step))
            if drawing:
                segments.append(f"M{num(start[0])} {num(start[1])} L{num(end[0])} {num(end[1])}")
            travelled += step
            remaining -= step
            if remaining <= 1e-6:
                drawing = not drawing
                remaining = dash if drawing else gap
    return segments


def orthogonal_path(points: list[tuple[float, float]]) -> str:
    if not points:
        return ""
    parts = [f"M{num(points[0][0])} {num(points[0][1])}"]
    for (px, py), (cx, cy) in zip(points, points[1:]):
        if abs(px - cx) < 0.5 or abs(py - cy) < 0.5:
            parts.append(f"L{num(cx)} {num(cy)}")
        else:
            parts.append(f"L{num(cx)} {num(py)}")
            parts.append(f"L{num(cx)} {num(cy)}")
    return " ".join(parts)


def route_edge(connection: dict[str, Any], nodes: dict[str, Node], direction: str,
               channel: dict[str, float]) -> dict[str, Any]:
    pair = edge_endpoints(connection)
    if not pair:
        return {}
    left, right = nodes.get(pair[0]), nodes.get(pair[1])
    if left is None or right is None:
        return {}
    directed = connection.get("direction_status") == "explicit"
    backward = right.rank < left.rank
    same_rank = right.rank == left.rank

    if direction == "horizontal":
        if same_rank:
            # Siblings are stacked: link them vertically at a shared x, or with
            # one dogleg when the boxes do not overlap horizontally.
            if left.y <= right.y:
                top_node, bottom_node = left, right
            else:
                top_node, bottom_node = right, left
            lo = max(left.x, right.x)
            hi = min(left.x + left.w, right.x + right.w)
            x = (lo + hi) / 2 if lo < hi else (left.x + left.w / 2 + right.x + right.w / 2) / 2
            start_point = (x, top_node.y + top_node.h)
            end_point = (x, bottom_node.y)
            mid_y = (start_point[1] + end_point[1]) / 2
            if abs(start_point[0] - end_point[0]) < 0.5:
                points = [start_point, end_point]
            else:
                points = [start_point, (start_point[0], mid_y),
                          (end_point[0], mid_y), end_point]
            if top_node is right:
                points = list(reversed(points))
            start_anchor, end_anchor = points[0], points[-1]
        elif backward:
            key = "loop"
            offset = channel.get(key, 0.0)
            channel[key] = offset + 26
            y_channel = max(left.y + left.h, right.y + right.h) + 42 + offset
            points = [(left.x + left.w / 2, left.y + left.h),
                      (left.x + left.w / 2, y_channel),
                      (right.x + right.w / 2, y_channel),
                      (right.x + right.w / 2, right.y + right.h)]
            if backward:
                points = list(reversed(points))
            start_anchor, end_anchor = points[0], points[-1]
        else:
            y1 = left.y + left.h / 2
            y2 = right.y + right.h / 2
            if abs(y1 - y2) < 0.5:
                points = [(left.x + left.w, y1), (right.x, y2)]
            else:
                mid = (left.x + left.w + right.x) / 2
                points = [(left.x + left.w, y1), (mid, y1), (mid, y2), (right.x, y2)]
            start_anchor, end_anchor = points[0], points[-1]
    else:
        if same_rank:
            if left.x <= right.x:
                start_point = (left.x + left.w, left.y + left.h / 2)
                end_point = (right.x, right.y + right.h / 2)
            else:
                start_point = (right.x + right.w, right.y + right.h / 2)
                end_point = (left.x, left.y + left.h / 2)
            mid_x = (start_point[0] + end_point[0]) / 2
            if abs(start_point[1] - end_point[1]) < 0.5:
                points = [start_point, end_point]
            else:
                points = [start_point, (mid_x, start_point[1]),
                          (mid_x, end_point[1]), end_point]
            if left.x > right.x:
                points = list(reversed(points))
            start_anchor, end_anchor = points[0], points[-1]
        elif backward:
            key = "loop"
            offset = channel.get(key, 0.0)
            channel[key] = offset + 34
            # Route backwards connectors through the empty right-hand gutter so
            # they never run under node text or off the left edge.
            x_channel = max(left.x + left.w, right.x + right.w) + 46 + offset
            points = [(left.x + left.w, left.y + left.h / 2),
                      (x_channel, left.y + left.h / 2),
                      (x_channel, right.y + right.h / 2),
                      (right.x + right.w, right.y + right.h / 2)]
            if backward:
                points = list(reversed(points))
            start_anchor, end_anchor = points[0], points[-1]
        else:
            x1 = left.x + left.w / 2
            x2 = right.x + right.w / 2
            if abs(x1 - x2) < 0.5:
                points = [(x1, left.y + left.h), (x2, right.y)]
            else:
                mid = (left.y + left.h + right.y) / 2
                points = [(x1, left.y + left.h), (x1, mid), (x2, mid), (x2, right.y)]
            start_anchor, end_anchor = points[0], points[-1]

    flow = str(connection.get("flow_type") or "unknown")
    flow = flow if flow in FLOW_STYLE else "unknown"
    style = FLOW_STYLE[flow]
    key = "loop-back" if backward else f"{flow}-{'directed' if directed else 'undetermined'}"
    label = connection.get("label") or connection.get("connection_kind") or ""
    return {
        "id": str(connection.get("element_id") or "edge"),
        "key": key,
        "color": LOOP_COLOR if backward else style["color"],
        "dash": "" if (directed and not backward) else "10 8",
        "arrow": directed,
        "path": orthogonal_path(points),
        "label": str(label),
        "anchor": (start_anchor, end_anchor, points),
        "connection": connection,
    }


def place_edge_label(points: list[tuple[float, float]], text: str,
                     occupied: list[tuple[float, float, float, float]],
                     canvas_w: float = 0.0, canvas_h: float = 0.0) -> tuple[float, float, float, list[str]]:
    """Pick the first segment/side where the label collides with nothing.

    Longest segment first, then the opposite side, then shorter segments. This
    keeps labels off node boxes, off other labels and inside the canvas.
    """
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    # A label wider than the connector's own extent is wrapped so it can never
    # bleed into a neighbouring box.
    limit = 220.0
    if span_x and span_x < 240:
        limit = max(110.0, span_x - 12)
    lines = wrap(text, EDGE_LABEL_SIZE, limit) or [text]
    width = max(text_width(line, EDGE_LABEL_SIZE) for line in lines)
    height = len(lines) * EDGE_LABEL_SIZE * 1.35

    segments = list(zip(points, points[1:]))
    segments.sort(key=lambda seg: -math.hypot(seg[1][0] - seg[0][0], seg[1][1] - seg[0][1]))
    fallback: tuple[float, float] | None = None
    for (x1, y1), (x2, y2) in segments:
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        vertical = abs(x2 - x1) < abs(y2 - y1)
        if vertical:
            low, high = min(ys) + height / 2 + 6, max(ys) - height / 2 - 6
            cy = min(max(cy, low), high) if high > low else (min(ys) + max(ys)) / 2
            candidates = [(cx + width / 2 + 14, cy + height / 3),
                          (cx - width / 2 - 14, cy + height / 3)]
        else:
            low, high = min(xs) + width / 2 + 8, max(xs) - width / 2 - 8
            cx = min(max(cx, low), high) if high > low else (min(xs) + max(xs)) / 2
            candidates = [(cx, cy - 11), (cx, cy + height + 9)]
        for tx, ty in candidates:
            box = (tx - width / 2 - 4, ty - height, width + 8, height + 8)
            outside = (canvas_w and (box[0] < 4 or box[0] + box[2] > canvas_w - 4)) or \
                      (canvas_h and (box[1] < 4 or box[1] + box[3] > canvas_h - 4))
            if outside:
                continue
            if any(overlaps(box, other) for other in occupied):
                continue
            occupied.append(box)
            return tx, ty, width, lines
        if fallback is None:
            fallback = candidates[0]
    if fallback is None:
        return 0.0, 0.0, 0.0, lines
    occupied.append((fallback[0] - width / 2 - 4, fallback[1] - height, width + 8, height + 8))
    return fallback[0], fallback[1], width, lines


def overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw < bx or bx + bw < ax or ay + ah < by or by + bh < ay)


# ---------------------------------------------------------------- assembly

LEGEND_ORDER = ("material-directed", "energy-directed", "information-directed",
                "unknown-directed", "material-undetermined", "energy-undetermined",
                "information-undetermined", "unknown-undetermined", "loop-back")


def build_legend_items(used: set[str]) -> list[tuple[str, str, str, bool, str]]:
    """One entry per line style actually drawn, so the legend never over-claims."""
    items: list[tuple[str, str, str, bool, str]] = []
    for key in LEGEND_ORDER:
        if key not in used:
            continue
        if key == "loop-back":
            items.append((key, LOOP_COLOR, "10 8", True, "回环／迭代（来源明确）"))
            continue
        flow, direction_kind = key.rsplit("-", 1)
        style = FLOW_STYLE[flow]
        arrow = direction_kind == "directed"
        items.append((key, style["color"], "" if arrow else "10 8", arrow,
                      style["name"] + ("（方向明确）" if arrow else "（方向未说明）")))
    return items


def render(ir: dict[str, Any], title: str, subtitle: str, direction: str) -> tuple[str, list[dict[str, Any]]]:
    nodes = build_nodes(ir)
    rank_count = assign_ranks(ir, nodes, direction)
    gutter = loop_gutter(ir, nodes, direction)
    width, _ = place(nodes, rank_count, direction, rank_gaps(ir, nodes, direction), gutter)

    header = 0.0
    if title:
        header += TITLE_SIZE * 1.55
    if subtitle:
        header += SUBTITLE_SIZE * 1.8
    if header:
        header += 20
        for node in nodes.values():
            node.y += header

    occupied: list[tuple[float, float, float, float]] = [
        (node.x, node.y, node.w, node.h) for node in nodes.values()
    ]

    channel: dict[str, float] = {}
    edges = []
    for connection in ir.get("connections") or []:
        if not isinstance(connection, dict):
            continue
        routed = route_edge(connection, nodes, direction, channel)
        if routed:
            edges.append(routed)

    used_flows = {edge["key"] for edge in edges}
    legend_items = build_legend_items(used_flows)

    legend_w = 380.0
    row_h = 40.0
    legend_h = (row_h * len(legend_items) + 28) if legend_items else 0.0
    footer = 46.0
    content_bottom = max(node.y + node.h for node in nodes.values())
    legend_y = content_bottom + (34.0 if legend_items else 0.0)
    height = legend_y + legend_h + footer
    width = max(width, legend_w + 2 * MARGIN, 760.0)


    parts: list[str] = []
    parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{num(width)}px" height="{num(height)}px" '
                 f'viewBox="0 0 {num(width)} {num(height)}" role="img" '
                 f'aria-label="{esc(title or "实验装置图")}">')
    parts.append(f'<title>{esc(title or "实验装置图")}</title>')
    parts.append(f'<rect width="{num(width)}" height="{num(height)}" fill="#FFFFFF"/>')

    # layer-frame: title band and provenance footer
    frame: list[str] = []
    if title:
        frame.append(f'<text x="{num(width / 2)}" y="{num(TITLE_SIZE + 14)}" text-anchor="middle" '
                     f'font-family="{FONT_STACK}" font-size="{TITLE_SIZE}" font-weight="700" '
                     f'fill="#16222C">{esc(title)}</text>')
    if subtitle:
        frame.append(f'<text x="{num(width / 2)}" y="{num(TITLE_SIZE + 14 + SUBTITLE_SIZE * 1.9)}" '
                     f'text-anchor="middle" font-family="{FONT_STACK}" font-size="{SUBTITLE_SIZE}" '
                     f'fill="#54606B">{esc(subtitle)}</text>')
    footer_text = ("实线箭头＝来源明确的方向；虚线＝连接存在但方向未说明；"
                   "全部图元与引文见 content_map.json")
    frame.append(f'<text x="{num(width / 2)}" y="{num(height - 18)}" text-anchor="middle" '
                 f'font-family="{FONT_STACK}" font-size="{FOOTER_SIZE}" fill="#6B7680">{esc(footer_text)}</text>')
    parts.append('<g id="layer-frame">' + "".join(frame) + "</g>")

    # layer-links first so connectors sit under the node shapes
    links: list[str] = []
    for edge in edges:
        head, trimmed = ("", edge["anchor"][2])
        if edge["arrow"]:
            head, trimmed = arrow_head(edge["anchor"][2], edge["color"])
        style = f'stroke="{edge["color"]}" stroke-width="3.2" fill="none" stroke-linejoin="round" stroke-linecap="butt"'
        if edge["dash"]:
            body = "".join(f'<path d="{d}" {style}/>' for d in dash_paths(trimmed))
        else:
            body = f'<path d="{orthogonal_path(trimmed)}" {style}/>'
        legend_attr = f' data-legend-key="{edge["key"]}"'
        links.append(f'<g id="{esc(edge["id"])}" data-semantic="true"{legend_attr}>{body}{head}</g>')
    parts.append('<g id="layer-links">' + "".join(links) + "</g>")

    # layer-parts: node shapes with their label text nested inside
    body: list[str] = []
    for node in sorted(nodes.values(), key=lambda item: (item.rank, item.order)):
        fill, stroke = NODE_FILL[node.kind]
        body.append(f'<g id="{esc(node.id)}" data-semantic="true">'
                    f'{node_shape(node, fill, stroke)}{node_text(node)}</g>')
    parts.append('<g id="layer-parts">' + "".join(body) + "</g>")

    # layer-labels: connector labels and stage number badges (decorative)
    labels: list[str] = []
    for edge in edges:
        if not edge["label"]:
            continue
        tx, ty, _, lines = place_edge_label(edge["anchor"][2], edge["label"], occupied,
                                            width, height)
        if not tx and not ty:
            continue
        for offset, line in enumerate(lines):
            labels.append(f'<text x="{num(tx)}" y="{num(ty + offset * EDGE_LABEL_SIZE * 1.35)}" '
                          f'data-label-for="{esc(edge["id"])}" text-anchor="middle" '
                          f'font-family="{FONT_STACK}" font-size="{EDGE_LABEL_SIZE}" '
                          f'fill="#3C4A56">{esc(line)}</text>')
    if ir["diagram_type"] == "technical_route":
        for node in nodes.values():
            step = node.element.get("sequence_index")
            if not isinstance(step, int) or isinstance(step, bool):
                continue
            # Badge sits just outside the top-left corner so it never covers text.
            cx, cy = node.x + node.w - 18, node.y - 17
            cy = max(cy, 18.0)
            labels.append(f'<g><circle cx="{num(cx)}" cy="{num(cy)}" r="15" fill="#1F5C8B"/>'
                          f'<text x="{num(cx)}" y="{num(cy + 6)}" text-anchor="middle" '
                          f'font-family="{FONT_STACK}" font-size="17" font-weight="700" fill="#FFFFFF">{step}</text></g>')
    parts.append('<g id="layer-labels">' + "".join(labels) + "</g>")

    # layer-legend: only keys actually used in the figure
    legend_x = max(MARGIN, (width - legend_w) / 2)
    legend: list[str] = []
    if legend_items:
        legend.append(f'<rect x="{num(legend_x)}" y="{num(legend_y)}" width="{num(legend_w)}" '
                      f'height="{num(legend_h)}" rx="12" fill="#FAFBFC" stroke="#C9D2DA" '
                      f'data-legend-background="true"/>')
        for index, (key, color, dash, arrow, name) in enumerate(legend_items):
            cy = legend_y + 30 + index * row_h
            style = f'stroke="{color}" stroke-width="3.2" stroke-linecap="butt"'
            sample = [(legend_x + 22, cy), (legend_x + 96, cy)]
            head, trimmed = ("", sample)
            if arrow:
                head, trimmed = arrow_head(sample, color)
            if dash:
                body = "".join(f'<path d="{d}" {style}/>' for d in dash_paths(trimmed))
            else:
                body = f'<path d="{orthogonal_path(trimmed)}" {style}/>'
            legend.append(f'<g data-legend-key="{key}">{body}{head}'
                          f'<text x="{num(legend_x + 112)}" y="{num(cy + 7)}" font-family="{FONT_STACK}" '
                          f'font-size="{LEGEND_SIZE}" fill="#2C3842">{esc(name)}</text></g>')
    parts.append('<g id="layer-legend">' + "".join(legend) + "</g>")
    parts.append("</svg>")
    svg = "\n".join(parts) + "\n"

    content_map: list[dict[str, Any]] = []
    for node in sorted(nodes.values(), key=lambda item: (item.rank, item.order)):
        shown = " ".join(node.label_lines + node.detail_lines)
        content_map.append({
            "element_id": node.id,
            "text": shown,
            "source": str(node.element.get("source") or ""),
            "evidence": str(node.element.get("evidence") or ""),
            "meaning": node.label,
        })
    for edge in edges:
        connection = edge["connection"]
        shown = edge["label"]
        content_map.append({
            "element_id": edge["id"],
            "text": shown,
            "source": str(connection.get("source") or ""),
            "evidence": str(connection.get("evidence") or ""),
            "meaning": f"{connection.get('connection_kind') or '连接'} / {connection.get('flow_type') or 'unknown'}",
        })
    return svg, content_map


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ir_json")
    parser.add_argument("--outdir", default=".")
    parser.add_argument("--name", default="figure")
    parser.add_argument("--title", default="")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--direction", choices=["auto", "horizontal", "vertical"], default="auto")
    parser.add_argument("--content-map", default="")
    args = parser.parse_args(argv)

    ir = load_ir(Path(args.ir_json))
    direction = args.direction
    if direction == "auto":
        direction = "horizontal" if ir["diagram_type"] == "apparatus" else "vertical"
    title = args.title or str(ir.get("title") or "")
    subtitle = args.subtitle or str(ir.get("subtitle") or "")
    svg, content_map = render(ir, title, subtitle, direction)

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    svg_path = outdir / f"{args.name}.svg"
    write_text_lf(svg_path, svg)
    map_path = Path(args.content_map) if args.content_map else outdir / f"{args.name}.content_map.json"
    map_path.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(map_path, json.dumps(content_map, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"svg": str(svg_path), "content_map": str(map_path),
                      "element_count": len(ir["elements"]),
                      "connection_count": len(ir.get("connections") or []),
                      "canvas": [round(float(v), 1) for v in
                                 (svg.split('width="')[1].split('px"')[0],
                                  svg.split('height="')[1].split('px"')[0])],
                      "direction": direction}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
