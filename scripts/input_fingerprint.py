#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create a deterministic SHA-256 fingerprint for a case input file/directory.

The digest includes each relative path and exact file bytes in sorted order.
Use the same input root/content for baseline and Skill runs. Symlinks are
rejected so the fingerprint cannot silently depend on external targets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any


def fingerprint(target: Path) -> dict[str, Any]:
    if not target.exists():
        raise ValueError(f"input path does not exist: {target}")
    if target.is_symlink():
        raise ValueError("input path must not be a symbolic link")
    if target.is_file():
        files = [target]
        base = target.parent
    elif target.is_dir():
        base = target
        files = sorted(path for path in target.rglob("*") if path.is_file() or path.is_symlink())
    else:
        raise ValueError("input path must be a regular file or directory")

    digest = hashlib.sha256()
    manifest = []
    total_bytes = 0
    for path in files:
        if path.is_symlink():
            raise ValueError(f"symbolic links are not allowed in the input set: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(base).as_posix()
        raw = path.read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
        total_bytes += len(raw)
        manifest.append({"path": relative, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    return {"input_sha256": digest.hexdigest(), "file_count": len(manifest),
            "total_bytes": total_bytes, "files": manifest,
            "hash_method": "sha256(relative_path + NUL + uint64_be(size) + exact_bytes), sorted by relative path"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_path")
    parser.add_argument("--out", default="input_fingerprint.json")
    args = parser.parse_args()
    try:
        report = fingerprint(Path(args.input_path))
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        return 1
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(output, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "pass", "input_sha256": report["input_sha256"],
                      "file_count": report["file_count"], "total_bytes": report["total_bytes"],
                      "report": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
