# Development and local verification record

Date: 2026-12-10 (Asia/Shanghai)

This file records only checks executed locally for this revision. It is not a Bohrium/Harbor trace and does not claim an official challenge run or score.

## Environment (revision 1.3.0 record)

- Python: 3.13.14 on Windows (Git Bash).
- Available: PyMuPDF (`fitz`) for PDF parsing/rendering, `resvg-py` (self-contained Rust rasteriser) for PNG.
- Not available on this machine: `fc-match` (no fontconfig), Poppler utilities, Inkscape, rsvg-convert, Chromium.
- `cairosvg` imports but its native library is missing (`libcairo-2.dll` not found) — a realistic "pip installed but no system cairo" case.
- Because fontconfig is absent, font coverage was verified by `scripts/font_probe.py`, which parses the font's `name` and `cmap` tables directly (resolved `C:/Windows/Fonts/msyh.ttc`, family `Microsoft YaHei`, all required codepoints present).
- This run therefore exercised the *fallback* path end to end (resvg-py + PyMuPDF). The CairoSVG path was verified earlier in a Linux sandbox (revision 1.2.0 record) and is unchanged except for the extra backends.

## Automated tests

```bash
python3 -m compileall -q scripts tests
python3 -m json.tool schemas/diagram_ir.schema.json
python3 -m unittest discover -s tests -v
```

Result for revision 1.3.0:

- `Ran 70 tests` — 0 failures, 0 errors, 4 skipped.
- Skipped: 2 symlink tests (Windows without symlink privilege), 1 PyMuPDF-fixture test, 1 fontconfig-dependent test.
- New in this revision: `tests/test_render_ir.py` (8 tests) covering deterministic layout, arrowhead/dash explicitness, legend key honesty, canvas containment, stage ordering with loop-back, CLI output, and the `--ir` cross-check.

## End-to-end synthetic runs (this machine)

| Step | synthetic_apparatus | synthetic_technical_route |
| --- | --- | --- |
| `render_ir.py` canvas | 1474 × 594 px | 760 × 1410 px |
| IR validation | pass, 5 elements / 4 connections | pass, 5 elements / 5 connections (1 warning: contiguous numbering check) |
| `svg_verify.py --ir` | pass, 0 failed checks | pass, 0 failed checks |
| PNG | pass, 4606 × 1857 px, pHYs 300 DPI, border ratio 0.0, 256878 bytes, renderer `resvg-py` | pass, 2375 × 4407 px, pHYs 300 DPI, 321343 bytes, renderer `resvg-py` |
| PDF | pass, 1 page, 196 extractable chars, all SVG text matched, fonts embedded, 32238 bytes, renderer `pymupdf-svg` | pass, 1 page, 238 extractable chars, all SVG text matched, fonts embedded, 42290 bytes, renderer `pymupdf-svg` |
| `result_contract_check.py` | pass (json_schema) | pass (json_schema) |
| `gain_evidence.py --source` | computed, 9/9 entries with source+evidence, verbatim rate 1.0 | computed, 10/10 entries, verbatim rate 1.0 |

PNG pixel size equals canvas × 300/96 in both cases, and the checker confirms it rather than trusting the renderer.

## What this revision changed structurally

The figure is no longer authored as raw SVG coordinates by the model. `render_ir.py` derives node boxes, ranks, connector routing, arrowheads, dash segments, label placement, legend entries and the content map from the IR. Consequences worth recording:

- The classic failure modes (overlapping boxes, labels running into neighbours, clipped text, `content_map` drifting from the visible label, truncated SVG hitting the 16384-token cap) are removed by construction rather than by re-checking.
- Arrowheads used to be `<marker>` elements, whose rendered size scales with `stroke-width` (a 10-unit marker on a 5 px stroke drew a 50 px head). They are now explicit polygons sized in user units, which also survives SVG→PDF conversion.
- Dashes are explicit segments, so a converter that ignores `stroke-dasharray` cannot turn an "undetermined direction" link into a solid one.
- Two self-contained backends (resvg-py for PNG, PyMuPDF for PDF) mean a container without libcairo can still deliver both formats; PyMuPDF keeps real extractable text and subsets fonts (1.7 MB → 32 KB in this run).

## Not done / not claimed

- No Bohrium/Harbor case was run; no baseline Agent run exists, so `gain_evidence.py` correctly reports `not_provided` for paired comparison.
- No official platform score is claimed or predicted.
- Visual review was performed on the two synthetic examples only; hidden-case layouts still need a human look at the exported PNG.
