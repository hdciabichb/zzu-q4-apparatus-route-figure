#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Platform-neutral text output.

`Path.write_text()` opens in text mode with ``newline=None``, which translates
"\\n" to ``os.linesep``. On Windows that silently turns every generated SVG and
JSON file into CRLF, so the same inputs produce different bytes per platform and
any checksum manifest becomes wrong the moment the skill runs on another OS.

Everything this skill writes is a deliverable that other tools hash or diff, so
all writes go through here and always use LF.
"""
from __future__ import annotations

from pathlib import Path


def write_text_lf(path: str | Path, text: str) -> None:
    """Write UTF-8 text with LF endings, creating parent directories."""
    target = Path(path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
