#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Minimal TrueType/OpenType reader used for font coverage verification.

Only what the renderer needs: the `name` table (family name) and the `cmap`
table (which codepoints the font actually has). Used when fontconfig is not
installed but real font files exist on disk, so CJK export does not fail
closed for the wrong reason.

Supported cmap subtable formats: 0, 4, 6, 12. Anything else is skipped, and a
font that cannot be parsed is treated as unusable rather than assumed good.
"""
from __future__ import annotations

import struct
from pathlib import Path

FONT_SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}

# Ordered by likelihood on research/CI containers and desktop systems.
NAME_HINTS = (
    "NotoSansCJK", "NotoSansSC", "NotoSansJP", "NotoSansKR", "SourceHanSans",
    "SourceHanSerif", "NotoSerifCJK", "wqy", "WenQuanYi", "DroidSansFallback",
    "msyh", "simhei", "simsun", "PingFang", "Hiragino", "STHeiti", "Songti",
    "Arial Unicode", "DejaVuSans",
)

FONT_DIRS = (
    "/usr/share/fonts", "/usr/local/share/fonts", "/usr/share/fonts/truetype",
    "/usr/share/fonts/opentype", "/usr/share/fonts/truetype/noto",
    "/System/Library/Fonts", "/Library/Fonts", "~/Library/Fonts",
    "C:/Windows/Fonts", "C:/Users/Public/Documents/Fonts",
)


def _read_u16(data: bytes, offset: int) -> int:
    return struct.unpack(">H", data[offset:offset + 2])[0]


def _read_u32(data: bytes, offset: int) -> int:
    return struct.unpack(">I", data[offset:offset + 4])[0]


def _table_offset(data: bytes, tag: bytes) -> int | None:
    if len(data) < 12:
        return None
    if data[:4] == b"ttcf":  # font collection: use the first face
        if len(data) < 16:
            return None
        face_offset = _read_u32(data, 12)
        return _table_offset_from(data, face_offset, tag)
    return _table_offset_from(data, 0, tag)


def _table_offset_from(data: bytes, base: int, tag: bytes) -> int | None:
    count = _read_u16(data, base + 4)
    for index in range(count):
        entry = base + 12 + index * 16
        if entry + 16 > len(data):
            return None
        if data[entry:entry + 4] == tag:
            return _read_u32(data, entry + 8)
    return None


def family_name(path: Path) -> str | None:
    """Return the font's typographic family name (name table ID 1/16)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    offset = _table_offset(data, b"name")
    if offset is None:
        return None
    try:
        count = _read_u16(data, offset + 2)
        strings = offset + _read_u16(data, offset + 4)
        best: dict[int, str] = {}
        for index in range(count):
            record = offset + 6 + index * 12
            if record + 12 > len(data):
                break
            platform, encoding, _language, name_id, length, start = struct.unpack(
                ">HHHHHH", data[record:record + 12])
            if name_id not in (1, 16):
                continue
            raw = data[strings + start:strings + start + length]
            if platform == 3 or platform == 0:
                try:
                    value = raw.decode("utf-16-be", errors="ignore")
                except Exception:
                    continue
            else:
                value = raw.decode("latin-1", errors="ignore")
            value = value.strip("\x00").strip()
            if value:
                best.setdefault(name_id, value)
        return best.get(16) or best.get(1)
    except (struct.error, IndexError):
        return None


def codepoints(path: Path) -> set[int]:
    """Codepoints covered by the font's Unicode cmap."""
    try:
        data = path.read_bytes()
    except OSError:
        return set()
    offset = _table_offset(data, b"cmap")
    if offset is None:
        return set()
    try:
        count = _read_u16(data, offset + 2)
        subtables = []
        for index in range(count):
            record = offset + 4 + index * 8
            platform, encoding, sub = struct.unpack(">HHI", data[record:record + 8])
            subtables.append((platform, encoding, offset + sub))
        # Prefer full-repertoire subtables, then BMP.
        subtables.sort(key=lambda item: (item[0] != 3, item[1] not in (10, 1), item[2]))
        covered: set[int] = set()
        for _platform, _encoding, sub_offset in subtables:
            if sub_offset + 2 > len(data):
                continue
            fmt = _read_u16(data, sub_offset)
            covered = _parse_subtable(data, sub_offset, fmt)
            if covered:
                break
        return covered
    except (struct.error, IndexError):
        return set()


def _parse_subtable(data: bytes, offset: int, fmt: int) -> set[int]:
    result: set[int] = set()
    if fmt == 4:
        seg_count = _read_u16(data, offset + 6) // 2
        end_base = offset + 14
        start_base = end_base + seg_count * 2 + 2
        delta_base = start_base + seg_count * 2
        range_base = delta_base + seg_count * 2
        for index in range(seg_count):
            end = _read_u16(data, end_base + index * 2)
            start = _read_u16(data, start_base + index * 2)
            delta = _read_u16(data, delta_base + index * 2)
            range_offset = _read_u16(data, range_base + index * 2)
            if start == 0xFFFF:
                continue
            for cp in range(start, min(end, 0xFFFE) + 1):
                if range_offset == 0:
                    result.add((cp + delta) & 0xFFFF)
                else:
                    glyph_pos = range_base + index * 2 + range_offset + (cp - start) * 2
                    if glyph_pos + 2 <= len(data):
                        glyph = _read_u16(data, glyph_pos)
                        if glyph:
                            result.add((cp + delta) & 0xFFFF)
        return result
    if fmt == 12:
        groups = _read_u32(data, offset + 12)
        for index in range(min(groups, 20000)):
            group = offset + 16 + index * 12
            start = _read_u32(data, group)
            end = _read_u32(data, group + 4)
            if end - start > 0x20000:
                end = start + 0x20000
            result.update(range(start, end + 1))
        return result
    if fmt == 6:
        first = _read_u16(data, offset + 6)
        count = _read_u16(data, offset + 8)
        for index in range(count):
            if _read_u16(data, offset + 10 + index * 2):
                result.add(first + index)
        return result
    if fmt == 0:
        for index in range(256):
            if data[offset + 6 + index]:
                result.add(index)
        return result
    return result


def find_font(required: set[int], limit: int = 400) -> dict | None:
    """Locate an installed font whose cmap covers every required codepoint."""
    candidates: list[Path] = []
    for directory in FONT_DIRS:
        root = Path(directory).expanduser()
        if not root.is_dir():
            continue
        try:
            for path in root.rglob("*"):
                if len(candidates) >= limit:
                    break
                if path.suffix.lower() in FONT_SUFFIXES and path.is_file():
                    candidates.append(path)
        except (OSError, PermissionError):
            continue
    candidates.sort(key=lambda path: (
        next((index for index, hint in enumerate(NAME_HINTS)
              if hint.lower() in path.name.lower()), len(NAME_HINTS)),
        len(path.name)))
    for path in candidates[:limit]:
        covered = codepoints(path)
        if covered and required.issubset(covered):
            family = family_name(path) or path.stem
            return {"family": family, "file": str(path),
                    "coverage_verified": True, "source": "font-file-scan",
                    "cjk_codepoints_checked": len(required)}
    return None
