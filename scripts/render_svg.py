#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render SVG to PNG/PDF and validate exported files with checked optional tools.

Examples:
  python3 scripts/render_svg.py figure.svg --outdir output --png --pdf --dpi 300
  python3 scripts/render_svg.py output/figure.png --check --min-width 800
  python3 scripts/render_svg.py output/figure.pdf --check

Renderer order: CairoSVG -> rsvg-convert -> Inkscape -> Chromium/Chrome.
A renderer is considered successful only when the output exists and passes
format-specific validation. A failed export returns a non-zero exit status.
"""
from __future__ import annotations

import argparse
import binascii
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zlib
from pathlib import Path
try:
    from textio import write_text_lf
except ImportError:  # invoked from another working directory
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from textio import write_text_lf
from typing import Any
from xml.etree import ElementTree as ET

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class RenderError(RuntimeError):
    pass


def _run(command: list[str], timeout: int = 180) -> None:
    completed = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=timeout
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "no diagnostic output").strip()
        raise RenderError(f"command exited {completed.returncode}: {detail[-1200:]}")


DIMENSION_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|mm|cm|in|pt|pc)?\s*$", re.I)

# CSS pixels per unit at 96 dpi; physical units are then rescaled by dpi/96.
_UNIT_FACTORS = {"px": 1.0, "mm": 96.0 / 25.4, "cm": 96.0 / 2.54,
                 "in": 96.0, "pt": 96.0 / 72.0, "pc": 96.0 / 6.0, None: 1.0}


def _canvas_dims_px(root: ET.Element, dpi: int) -> tuple[float, float] | None:
    """Convert the SVG width/height attributes to pixels at the given dpi."""
    values: list[float] = []
    for attribute in ("width", "height"):
        match = DIMENSION_RE.match(root.get(attribute) or "")
        if not match:
            return None
        number = float(match.group(1))
        unit = match.group(2)
        values.append(number * _UNIT_FACTORS[unit] * (dpi / 96.0))
    if any(value <= 0 for value in values):
        return None
    return values[0], values[1]


def _validate_svg(path: Path) -> None:
    if not path.is_file():
        raise RenderError(f"SVG input does not exist: {path}")
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise RenderError(f"cannot parse SVG: {exc}") from exc
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise RenderError("input root element is not <svg>")
    for dimension in ("width", "height"):
        value = root.get(dimension)
        if not DIMENSION_RE.match(value or "") or float(DIMENSION_RE.match(value).group(1)) <= 0:
            raise RenderError(f"SVG must declare a positive absolute {dimension} (px/mm/cm/in/pt/pc); got {value!r}")


CJK_RE = re.compile(r"[\u2e80-\u2eff\u3000-\u303f\u3040-\u30ff\u3100-\u312f\u3130-\u318f\u31a0-\u31bf\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af\U00020000-\U0002ebef]")


def _contains_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def _local_font_scan(required: set[int]) -> dict[str, Any] | None:
    """Fallback when fontconfig is absent: parse font files directly."""
    try:
        import font_probe  # type: ignore
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import font_probe  # type: ignore
        except ImportError:
            return None
    try:
        return font_probe.find_font(required)
    except Exception:
        return None


def _fontconfig_cjk_family(text: str) -> dict[str, Any]:
    """Find an installed font that covers every CJK codepoint in the figure.

    fontconfig is preferred because it resolves the same family name the
    renderer will use. When fontconfig is missing, font files are parsed
    directly (name + cmap tables) instead of failing closed for the wrong
    reason; coverage is still verified glyph-by-glyph.
    """
    required = {ord(char) for char in text if _contains_cjk(char)}
    binary = shutil.which("fc-match")
    if not binary:
        local = _local_font_scan(required)
        if local:
            return local
        raise RenderError("CJK text detected but neither fc-match nor a covering font file "
                          "was found; cannot verify a CJK font")
    has_hangul = bool(re.search(r"[\uac00-\ud7af]", text))
    has_kana = bool(re.search(r"[\u3040-\u30ff]", text))
    if has_hangul:
        candidates = (
            "Noto Sans CJK KR:lang=ko", "Source Han Sans K:lang=ko",
            "Noto Sans CJK SC:lang=zh-cn", "WenQuanYi Zen Hei:lang=zh-cn",
        )
    elif has_kana:
        candidates = (
            "Noto Sans CJK JP:lang=ja", "Source Han Sans JP:lang=ja",
            "Noto Sans CJK SC:lang=zh-cn", "WenQuanYi Zen Hei:lang=zh-cn",
        )
    else:
        candidates = (
            "Noto Sans CJK SC:lang=zh-cn", "Source Han Sans SC:lang=zh-cn",
            "WenQuanYi Zen Hei:lang=zh-cn", "AR PL UMing CN:lang=zh-cn",
            "Microsoft YaHei:lang=zh-cn", "SimHei:lang=zh-cn",
        )
    attempts: list[dict[str, str]] = []
    for candidate in candidates:
        proc = subprocess.run([binary, "-f", "%{family}|%{file}|%{charset}", candidate],
                              check=False, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0 or not proc.stdout.strip():
            attempts.append({"candidate": candidate, "error": (proc.stderr or "no match").strip()})
            continue
        parts = proc.stdout.strip().split("|", 2)
        if len(parts) != 3:
            attempts.append({"candidate": candidate, "error": "unexpected fc-match output"})
            continue
        family, font_file, charset = parts
        ranges: list[tuple[int, int]] = []
        for token in charset.split():
            try:
                if "-" in token:
                    low, high = token.split("-", 1)
                    ranges.append((int(low, 16), int(high, 16)))
                else:
                    value = int(token, 16)
                    ranges.append((value, value))
            except ValueError:
                continue
        missing = sorted(cp for cp in required if not any(low <= cp <= high for low, high in ranges))
        if Path(font_file).is_file() and not missing:
            return {"family": family.split(",", 1)[0].strip(), "file": font_file,
                    "coverage_verified": True, "candidate": candidate,
                    "cjk_codepoints_checked": len(required)}
        attempts.append({"candidate": candidate,
                         "error": "font file missing" if not Path(font_file).is_file() else
                                  "missing glyphs: " + ",".join(f"U+{cp:04X}" for cp in missing[:12])})
    local = _local_font_scan(required)
    if local:
        local["fc_match_attempts"] = attempts[:4]
        return local
    raise RenderError(f"no installed CJK font covers all text; attempts={attempts}")


def _prepare_svg_for_rendering(svg: Path, allow_unverified_font: bool = False
                               ) -> tuple[Path, dict[str, Any], Path | None, bool]:
    """Create a temporary render copy with an explicit, glyph-checked CJK font.

    The user's editable SVG is never modified. The temporary file is placed
    beside it so relative image references keep their original base directory.
    """
    try:
        tree = ET.parse(svg)
    except (ET.ParseError, OSError) as exc:
        raise RenderError(f"cannot parse SVG before font preparation: {exc}") from exc
    root = tree.getroot()
    texts = ["".join(node.itertext()) for node in root.iter()
             if node.tag.rsplit("}", 1)[-1] == "text"]
    combined = "\n".join(texts)
    if not _contains_cjk(combined):
        return svg, {"cjk_detected": False, "font_family": None,
                     "coverage_verified": None, "text_nodes": len(texts)}, None, True

    try:
        font = _fontconfig_cjk_family(combined)
    except RenderError as exc:
        if not allow_unverified_font:
            raise
        # Vector PDF still carries real, extractable text; the PDF checker
        # compares it against the SVG afterwards. Raster export stays blocked
        # because a missing glyph cannot be detected from pixels.
        return svg, {"cjk_detected": True, "font_family": None, "coverage_verified": False,
                     "text_nodes": len(texts), "source_svg_unchanged": True,
                     "warning": f"{exc}; PDF text is verified after rendering"}, None, False
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] in {"text", "tspan"}:
            node.set("font-family", font["family"])
            declarations = [item.strip() for item in node.get("style", "").split(";") if item.strip()]
            declarations = [item for item in declarations if not item.lower().startswith("font-family:")]
            declarations.append(f"font-family: {font['family']} !important")
            node.set("style", "; ".join(declarations))
    # Keep the default SVG namespace unprefixed in the temporary source.
    if root.tag.startswith("{"):
        namespace = root.tag[1:].split("}", 1)[0]
        ET.register_namespace("", namespace)
    fd, temp_name = tempfile.mkstemp(prefix=f".{svg.stem}.fontcheck-", suffix=".svg", dir=str(svg.parent))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        tree.write(temp_path, encoding="utf-8", xml_declaration=True)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return temp_path, {"cjk_detected": True, "font_family": font["family"],
                       "font_file": font["file"], "coverage_verified": font["coverage_verified"],
                       "cjk_codepoints_checked": font["cjk_codepoints_checked"],
                       "text_nodes": len(texts), "source_svg_unchanged": True}, temp_path, True


def _normalise_pdf_text(value: str) -> str:
    value = unicodedata.normalize("NFC", value or "")
    return "".join(value.split())


def _svg_expected_text(svg: Path | None) -> list[str]:
    if svg is None:
        return []
    try:
        root = ET.parse(svg).getroot()
    except (ET.ParseError, OSError):
        return []
    values = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "text":
            value = "".join(node.itertext()).strip()
            if value:
                values.append(value)
    return values


def _pdf_check_with_fitz(path: Path, source_svg: Path | None) -> dict[str, Any]:
    import fitz  # type: ignore
    doc = fitz.open(path)
    try:
        if doc.is_encrypted:
            raise ValueError("PDF is encrypted and cannot be inspected")
        page_count = doc.page_count
        if page_count < 1:
            raise ValueError("PDF contains no pages")
        extracted_parts: list[str] = []
        rendered_pages: list[dict[str, Any]] = []
        font_records: list[dict[str, Any]] = []
        for index, page in enumerate(doc):
            rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                raise ValueError(f"page {index + 1} has invalid dimensions")
            extracted_parts.append(page.get_text("text") or "")
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
            if pix.width <= 0 or pix.height <= 0 or not pix.samples:
                raise ValueError(f"page {index + 1} did not render")
            channels = pix.n
            sample = pix.samples
            total = pix.width * pix.height
            step = max(1, total // 40000)
            nonwhite = 0
            sampled = 0
            for pixel_index in range(0, total, step):
                offset = pixel_index * channels
                r, g, b = sample[offset], sample[offset + 1], sample[offset + 2]
                sampled += 1
                if min(r, g, b) < 245:
                    nonwhite += 1
            ratio = nonwhite / sampled if sampled else 0.0
            rendered_pages.append({"page": index + 1, "width_px": pix.width,
                                   "height_px": pix.height, "nonwhite_ratio": round(ratio, 6),
                                   "rendered": ratio >= 0.0005})
            for font in page.get_fonts(full=True):
                xref = font[0]
                embedded = False
                embedded_bytes = 0
                try:
                    extracted = doc.extract_font(xref)
                    embedded_bytes = len(extracted[3]) if extracted and extracted[3] else 0
                    embedded = embedded_bytes > 0
                except Exception:
                    pass
                font_records.append({"xref": xref, "name": font[3], "embedded": embedded,
                                     "embedded_bytes": embedded_bytes})
        pdf_text = "\n".join(extracted_parts)
        normalized_pdf_text = _normalise_pdf_text(pdf_text)
        expected = _svg_expected_text(source_svg)
        missing_text = [value for value in expected
                        if _normalise_pdf_text(value) and _normalise_pdf_text(value) not in normalized_pdf_text]
        checks = {
            "pdf_parseable": True,
            "page_count_positive": page_count > 0,
            "all_pages_rendered_with_content": bool(rendered_pages) and all(p["rendered"] for p in rendered_pages),
            "text_extractable": bool(normalized_pdf_text),
            "expected_svg_text_present": not missing_text if expected else None,
            "embedded_fonts_present": bool(font_records) and all(f["embedded"] for f in font_records) if normalized_pdf_text else None,
            "minimum_size": path.stat().st_size > 100,
        }
        if checks["expected_svg_text_present"] is False:
            checks["expected_svg_text_present"] = False
        return {"path": str(path), "format": "pdf", "bytes": path.stat().st_size,
                "page_count": page_count, "page_render": rendered_pages,
                "text_chars": len(normalized_pdf_text), "missing_svg_text": missing_text,
                "fonts": font_records, "checks": checks,
                "status": "pass" if all(value is not False for value in checks.values()) and
                          checks["all_pages_rendered_with_content"] and checks["text_extractable"] else "fail",
                "validator": "PyMuPDF"}
    finally:
        doc.close()


def _pdf_check_with_poppler(path: Path, source_svg: Path | None) -> dict[str, Any]:
    pdfinfo = shutil.which("pdfinfo")
    pdftotext = shutil.which("pdftotext")
    pdftoppm = shutil.which("pdftoppm")
    pdffonts = shutil.which("pdffonts")
    if not (pdfinfo and pdftotext and pdftoppm and pdffonts):
        raise RuntimeError("PDF validation unavailable: install PyMuPDF or Poppler (pdfinfo, pdftotext, pdftoppm, pdffonts)")
    info = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True, timeout=30)
    if info.returncode != 0:
        raise ValueError("pdfinfo could not parse PDF: " + (info.stderr or info.stdout)[-500:])
    match = re.search(r"^Pages:\s+(\d+)", info.stdout, re.M)
    page_count = int(match.group(1)) if match else 0
    if page_count < 1:
        raise ValueError("PDF contains no pages")
    text_proc = subprocess.run([pdftotext, str(path), "-"], capture_output=True, text=True, timeout=30)
    if text_proc.returncode != 0:
        raise ValueError("pdftotext failed: " + (text_proc.stderr or "")[-500:])
    pdf_text = _normalise_pdf_text(text_proc.stdout)
    expected = _svg_expected_text(source_svg)
    missing = [value for value in expected if _normalise_pdf_text(value) and _normalise_pdf_text(value) not in pdf_text]
    with tempfile.TemporaryDirectory(prefix="q4-pdf-check-") as tmp:
        prefix = Path(tmp) / "page"
        render_proc = subprocess.run([pdftoppm, "-png", "-r", "96", str(path), str(prefix)],
                                     capture_output=True, text=True, timeout=120)
        pngs = sorted(Path(tmp).glob("page-*.png"))
        if render_proc.returncode != 0 or len(pngs) != page_count:
            raise ValueError("pdftoppm could not render every PDF page: " + (render_proc.stderr or "")[-500:])
        page_renders = []
        for index, png in enumerate(pngs, start=1):
            stats = _decode_png(png)
            page_renders.append({"page": index, "width": stats["width"], "height": stats["height"],
                                 "nonbg_ratio": stats["nonbg_ratio"],
                                 "rendered": stats["nonbg_ratio"] >= 0.0005})
    fonts_proc = subprocess.run([pdffonts, str(path)], capture_output=True, text=True, timeout=30)
    if fonts_proc.returncode != 0:
        raise ValueError("pdffonts failed")
    font_lines = [line for line in fonts_proc.stdout.splitlines()[2:] if line.strip()]
    embedded_ok = bool(font_lines) and all(re.search(r"\byes\s+yes\s+yes\b", line) for line in font_lines)
    checks = {"pdf_parseable": True, "page_count_positive": page_count > 0,
              "all_pages_rendered_with_content": bool(page_renders) and all(page["rendered"] for page in page_renders),
              "text_extractable": bool(pdf_text),
              "expected_svg_text_present": not missing if expected else None,
              "embedded_fonts_present": embedded_ok if pdf_text else None,
              "minimum_size": path.stat().st_size > 100}
    ok = all(value is not False for value in checks.values()) and checks["all_pages_rendered_with_content"] and checks["text_extractable"]
    return {"path": str(path), "format": "pdf", "bytes": path.stat().st_size,
            "page_count": page_count, "page_render": page_renders,
            "text_chars": len(pdf_text), "missing_svg_text": missing,
            "font_table": font_lines, "checks": checks,
            "status": "pass" if ok else "fail", "validator": "Poppler"}


def _check_pdf(path: Path, source_svg: Path | None = None) -> dict[str, Any]:
    if source_svg is not None and not source_svg.is_file():
        return {"path": str(path), "format": "pdf", "status": "fail",
                "error": f"source SVG not found for text comparison: {source_svg}"}
    fitz_error: Exception | None = None
    try:
        return _pdf_check_with_fitz(path, source_svg)
    except ImportError:
        pass
    except Exception as exc:
        fitz_error = exc
    try:
        return _pdf_check_with_poppler(path, source_svg)
    except Exception as poppler_error:
        detail = []
        if fitz_error is not None:
            detail.append(f"PyMuPDF: {type(fitz_error).__name__}: {fitz_error}")
        detail.append(f"Poppler: {type(poppler_error).__name__}: {poppler_error}")
        return {"path": str(path), "format": "pdf", "status": "fail",
                "error": "PDF parse/render/font validation failed; " + " | ".join(detail)}


def _cairosvg_pixel_scale(svg: Path, dpi: int) -> float:
    """Scale CSS-pixel SVG dimensions to the requested raster DPI.

    Physical units (mm/cm/in/pt/pc) are already resolved by CairoSVG's dpi
    setting, so they must not receive a second scale factor.
    """
    root = ET.parse(svg).getroot()
    width = root.get("width")
    height = root.get("height")
    px_pattern = re.compile(r"^\s*[0-9]+(?:\.[0-9]+)?\s*(?:px)?\s*$", re.I)
    css_pixel_dimensions = (width is None and height is None and bool(root.get("viewBox"))) or (
        bool(width and height) and bool(px_pattern.match(width)) and bool(px_pattern.match(height))
    )
    return dpi / 96.0 if css_pixel_dimensions else 1.0


def _render_cairosvg(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    try:
        import cairosvg  # type: ignore
    except Exception as exc:  # catches missing modules and broken native libraries
        raise RenderError(f"CairoSVG unavailable: {type(exc).__name__}: {exc}") from exc
    try:
        if fmt == "png":
            cairosvg.svg2png(url=str(svg), write_to=str(output), dpi=dpi,
                             scale=_cairosvg_pixel_scale(svg, dpi))
        else:
            cairosvg.svg2pdf(url=str(svg), write_to=str(output), dpi=dpi)
    except Exception as exc:
        raise RenderError(f"CairoSVG render failed: {type(exc).__name__}: {exc}") from exc


def _render_rsvg(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    binary = shutil.which("rsvg-convert")
    if not binary:
        raise RenderError("rsvg-convert not installed")
    command = [binary, "--format", fmt, "--output", str(output)]
    if fmt == "png":
        command += ["--dpi-x", str(dpi), "--dpi-y", str(dpi)]
    command.append(str(svg))
    _run(command)


def _render_inkscape(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    binary = shutil.which("inkscape")
    if not binary:
        raise RenderError("Inkscape not installed")
    command = [binary, str(svg), f"--export-filename={output}", f"--export-type={fmt}"]
    if fmt == "png":
        command.append(f"--export-dpi={dpi}")
    _run(command)


def _render_resvg(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    """resvg-py ships a self-contained Rust binary: no system cairo needed.

    PNG only; resvg has no PDF writer.
    """
    if fmt != "png":
        raise RenderError("resvg-py cannot write PDF")
    try:
        import resvg_py  # type: ignore
    except Exception as exc:
        raise RenderError(f"resvg-py unavailable: {type(exc).__name__}: {exc}") from exc
    dims = _canvas_dims_px(ET.parse(svg).getroot(), dpi)
    if not dims:
        raise RenderError("cannot derive pixel dimensions from the SVG canvas")
    width, height = int(round(dims[0])), int(round(dims[1]))
    try:
        data = resvg_py.svg_to_bytes(svg_path=str(svg), width=width, height=height)
    except Exception as exc:
        raise RenderError(f"resvg render failed: {type(exc).__name__}: {exc}") from exc
    payload = bytes(data)
    if len(payload) <= 100:
        raise RenderError("resvg returned an empty image")
    output.write_bytes(payload)


def _render_fitz_pdf(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    """Vector PDF through PyMuPDF's SVG parser (no system cairo, no Poppler).

    Text stays real text, so the PDF check can still extract and compare it.
    The page is rescaled from CSS pixels to points so the physical size matches
    a 96 dpi CSS pixel canvas, as CairoSVG does.
    """
    if fmt != "pdf":
        raise RenderError("PyMuPDF backend only writes PDF")
    try:
        import fitz  # type: ignore
    except Exception as exc:
        raise RenderError(f"PyMuPDF unavailable: {type(exc).__name__}: {exc}") from exc
    try:
        source = fitz.open(str(svg))
        intermediate = fitz.open("pdf", source.convert_to_pdf())
        if intermediate.page_count < 1:
            raise RenderError("PyMuPDF produced no page")
        document = fitz.open()
        for page_index in range(intermediate.page_count):
            rect = intermediate[page_index].rect
            target = document.new_page(width=rect.width * 0.75, height=rect.height * 0.75)
            target.show_pdf_page(target.rect, intermediate, page_index)
        try:  # keep the PDF small: embed only the glyphs actually used
            document.subset_fonts()
        except Exception:
            pass
        document.save(str(output), garbage=3, deflate=True)
        document.close()
        intermediate.close()
        source.close()
    except RenderError:
        raise
    except Exception as exc:
        raise RenderError(f"PyMuPDF SVG->PDF failed: {type(exc).__name__}: {exc}") from exc


def _browser_binary() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _browser_window_size(svg: Path, scale: float) -> tuple[int, int]:
    """Fit the screenshot/print viewport to the SVG so wide figures are not clipped."""
    try:
        dims = _canvas_dims_px(ET.parse(svg).getroot(), 96)
    except (ET.ParseError, OSError):
        dims = None
    if not dims:
        return 1600, 1200
    width = max(800, min(8192, int(dims[0] * scale) + 32))
    height = max(600, min(8192, int(dims[1] * scale) + 32))
    return width, height


def _render_browser(svg: Path, output: Path, fmt: str, dpi: int) -> None:
    binary = _browser_binary()
    if not binary:
        raise RenderError("Chromium/Chrome not installed")
    url = svg.resolve().as_uri()
    scale = max(1, dpi / 96) if fmt == "png" else 1.0
    window_width, window_height = _browser_window_size(svg, scale)
    common = [binary, "--headless", "--disable-gpu", "--no-sandbox",
              "--disable-dev-shm-usage", "--hide-scrollbars", "--no-first-run",
              f"--window-size={window_width},{window_height}"]
    if fmt == "png":
        command = common + [f"--force-device-scale-factor={scale:g}",
                            f"--screenshot={output}", url]
    else:
        command = common + ["--no-pdf-header-footer", f"--print-to-pdf={output}", url]
    _run(command, timeout=180)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png(path: Path) -> dict[str, Any]:
    """Decode 8-bit, non-interlaced PNG rows (all common colour types).

    Unsupported bit depths/interlacing fail closed; the checker never reports
    a successful pixel check based only on PNG dimensions.
    """
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("invalid PNG signature")
    pos = 8
    width = height = bit_depth = colour_type = interlace = None
    idat_parts: list[bytes] = []
    palette: bytes | None = None
    transparency: bytes | None = None
    dpi_x = dpi_y = None
    seen_iend = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError("truncated PNG chunk header")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        end = pos + 8 + length
        if end + 4 > len(data):
            raise ValueError("truncated PNG chunk")
        chunk = data[pos + 8:end]
        expected_crc = struct.unpack(">I", data[end:end + 4])[0]
        actual_crc = binascii.crc32(kind + chunk) & 0xFFFFFFFF
        if expected_crc != actual_crc:
            raise ValueError(f"CRC mismatch in {kind.decode('ascii', 'replace')} chunk")
        if kind == b"IHDR":
            if length != 13:
                raise ValueError("invalid IHDR length")
            width, height, bit_depth, colour_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", chunk)
            if compression != 0 or filtering != 0:
                raise ValueError("unsupported PNG compression/filter method")
        elif kind == b"PLTE":
            palette = chunk
        elif kind == b"tRNS":
            transparency = chunk
        elif kind == b"pHYs" and length == 9:
            ppm_x, ppm_y, unit = struct.unpack(">IIB", chunk)
            if unit == 1:
                dpi_x, dpi_y = ppm_x * 0.0254, ppm_y * 0.0254
        elif kind == b"IDAT":
            idat_parts.append(chunk)
        elif kind == b"IEND":
            seen_iend = True
            break
        pos = end + 4
    if not seen_iend or width is None or height is None:
        raise ValueError("PNG is missing IHDR or IEND")
    if width <= 0 or height <= 0:
        raise ValueError("PNG has invalid dimensions")
    if bit_depth != 8 or interlace != 0:
        raise ValueError(f"unsupported PNG bit depth/interlace: {bit_depth}/{interlace}")
    channels = CHANNELS.get(colour_type)
    if channels is None:
        raise ValueError(f"unsupported PNG colour type: {colour_type}")
    if colour_type == 3 and (not palette or len(palette) % 3):
        raise ValueError("indexed PNG has no valid palette")
    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error as exc:
        raise ValueError(f"invalid PNG image stream: {exc}") from exc
    stride = width * channels
    expected_size = height * (stride + 1)
    if len(raw) != expected_size:
        raise ValueError(f"unexpected decoded PNG size: {len(raw)} != {expected_size}")

    rows: list[bytes] = []
    offset = 0
    previous = bytearray(stride)
    for _y in range(height):
        filter_type = raw[offset]
        scan = raw[offset + 1:offset + 1 + stride]
        offset += stride + 1
        recon = bytearray(stride)
        if filter_type not in (0, 1, 2, 3, 4):
            raise ValueError(f"unknown PNG row filter: {filter_type}")
        for i, value in enumerate(scan):
            left = recon[i - channels] if i >= channels else 0
            up = previous[i]
            upper_left = previous[i - channels] if i >= channels else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = up
            elif filter_type == 3:
                predictor = (left + up) // 2
            else:
                predictor = _paeth(left, up, upper_left)
            recon[i] = (value + predictor) & 0xFF
        rows.append(bytes(recon))
        previous = recon

    def rgba_at(x: int, y: int) -> tuple[int, int, int, int]:
        row = rows[y]
        i = x * channels
        if colour_type == 0:
            g = row[i]
            return g, g, g, 255
        if colour_type == 2:
            return row[i], row[i + 1], row[i + 2], 255
        if colour_type == 3:
            index = row[i]
            pi = index * 3
            if pi + 2 >= len(palette or b""):
                raise ValueError("palette index outside PLTE")
            alpha = transparency[index] if transparency and index < len(transparency) else 255
            return palette[pi], palette[pi + 1], palette[pi + 2], alpha
        if colour_type == 4:
            g, a = row[i], row[i + 1]
            return g, g, g, a
        return row[i], row[i + 1], row[i + 2], row[i + 3]

    background = rgba_at(0, 0)
    step_x = max(1, width // 200)
    step_y = max(1, height // 200)
    sampled = non_background = 0
    for y in range(0, height, step_y):
        for x in range(0, width, step_x):
            px = rgba_at(x, y)
            sampled += 1
            if px[3] <= 8:
                continue
            if background[3] <= 8:
                non_background += 1
                continue
            delta = max(abs(px[i] - background[i]) for i in range(3))
            if delta > 16 or abs(px[3] - background[3]) > 16:
                non_background += 1
    border_sampled = border_content = 0
    for x in range(0, width, step_x):
        for y in (0, height - 1):
            border_sampled += 1
            px = rgba_at(x, y)
            if px[3] <= 8:
                continue
            if background[3] <= 8:
                border_content += 1
                continue
            delta = max(abs(px[i] - background[i]) for i in range(3))
            if delta > 16 or abs(px[3] - background[3]) > 16:
                border_content += 1
    for y in range(1, height - 1, step_y):
        for x in (0, width - 1):
            border_sampled += 1
            px = rgba_at(x, y)
            if px[3] <= 8:
                continue
            if background[3] <= 8:
                border_content += 1
                continue
            delta = max(abs(px[i] - background[i]) for i in range(3))
            if delta > 16 or abs(px[3] - background[3]) > 16:
                border_content += 1
    border_ratio = border_content / border_sampled if border_sampled else 0.0
    return {
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "colour_type": colour_type,
        "dpi_x": round(dpi_x, 2) if dpi_x is not None else None,
        "dpi_y": round(dpi_y, 2) if dpi_y is not None else None,
        "sampled_pixels": sampled,
        "non_background_pixels": non_background,
        "nonbg_ratio": round(non_background / sampled, 6) if sampled else 0.0,
        "border_sampled_pixels": border_sampled,
        "border_content_pixels": border_content,
        "border_content_ratio": round(border_ratio, 6),
        "border_content_flag": border_ratio >= 0.01,
    }


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)


def set_png_dpi(path: Path, dpi: int) -> None:
    """Embed standard PNG pHYs metadata for the requested dots per inch."""
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("cannot set DPI metadata on a non-PNG file")
    pixels_per_metre = int(round(dpi / 0.0254))
    phys = _png_chunk(b"pHYs", struct.pack(">IIB", pixels_per_metre, pixels_per_metre, 1))
    output = bytearray(PNG_SIGNATURE)
    pos = 8
    inserted = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError("truncated PNG while updating DPI metadata")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        end = pos + 12 + length
        if end > len(data):
            raise ValueError("truncated PNG chunk while updating DPI metadata")
        kind = data[pos + 4:pos + 8]
        if kind != b"pHYs":
            output.extend(data[pos:end])
        if kind == b"IHDR" and not inserted:
            output.extend(phys)
            inserted = True
        if kind == b"IEND":
            break
        pos = end
    if not inserted:
        raise ValueError("PNG has no IHDR chunk")
    path.write_bytes(bytes(output))


def check_file(path: Path, min_width: int = 800, min_height: int = 1,
               min_nonbg_ratio: float = 0.001, expected_dpi: int | None = None,
               source_svg: Path | None = None) -> dict[str, Any]:
    if not path.is_file():
        return {"path": str(path), "status": "fail", "error": "file_not_found"}
    size = path.stat().st_size
    if path.suffix.lower() == ".png":
        if source_svg is not None and not source_svg.is_file():
            return {"path": str(path), "format": "png", "status": "fail",
                    "error": f"source SVG not found for size comparison: {source_svg}"}
        try:
            stats = _decode_png(path)
        except (OSError, ValueError) as exc:
            return {"path": str(path), "status": "fail", "error": str(exc), "bytes": size}
        checks = {
            "minimum_width": stats["width"] >= min_width,
            "minimum_height": stats["height"] >= min_height,
            "non_background_content": stats["nonbg_ratio"] >= min_nonbg_ratio,
            "nonempty_file": size > 100,
        }
        if expected_dpi is not None:
            checks["expected_dpi_metadata"] = (
                stats.get("dpi_x") is not None and stats.get("dpi_y") is not None
                and abs(stats["dpi_x"] - expected_dpi) <= 1.0
                and abs(stats["dpi_y"] - expected_dpi) <= 1.0
            )
        if source_svg is not None and expected_dpi is not None:
            try:
                expected = _canvas_dims_px(ET.parse(source_svg).getroot(), expected_dpi)
            except (ET.ParseError, OSError):
                expected = None
            if expected is None:
                checks["expected_dimensions_match_svg"] = False
            else:
                expected_w, expected_h = expected
                checks["expected_dimensions_match_svg"] = (
                    abs(stats["width"] - expected_w) <= max(48.0, expected_w * 0.03)
                    and abs(stats["height"] - expected_h) <= max(48.0, expected_h * 0.03)
                )
        return {"path": str(path), "format": "png", "bytes": size,
                "stats": stats, "checks": checks,
                "status": "pass" if all(checks.values()) else "fail"}
    if path.suffix.lower() == ".pdf":
        return _check_pdf(path, source_svg)
    return {"path": str(path), "status": "fail", "error": "unsupported_check_format"}


def render_one(svg: Path, output: Path, fmt: str, dpi: int) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    prepared_svg: Path | None = None
    temp_svg: Path | None = None
    font_info: dict[str, Any] = {}
    try:
        prepared_svg, font_info, temp_svg, font_verified = _prepare_svg_for_rendering(
            svg, allow_unverified_font=(fmt == "pdf"))
        # CairoSVG is reliable for simple vector output once a verified CJK
        # family is explicitly assigned. Self-contained backends follow so a
        # container without system cairo can still export.
        renderers = (
            ("cairosvg", _render_cairosvg),
            ("rsvg-convert", _render_rsvg),
            ("inkscape", _render_inkscape),
            ("resvg-py", _render_resvg),
            ("chromium", _render_browser),
            ("pymupdf-svg", _render_fitz_pdf),
        )
        if fmt == "png" and not font_verified:
            raise RenderError("CJK text detected but no font coverage could be verified; "
                              "PNG export blocked instead of risking blank glyphs")
        for name, renderer in renderers:
            try:
                output.unlink(missing_ok=True)
                renderer(prepared_svg, output, fmt, dpi)
                if not output.is_file() or output.stat().st_size <= 100:
                    raise RenderError("renderer returned without creating a non-empty output")
                if fmt == "png":
                    set_png_dpi(output, dpi)
                validation = check_file(output, min_width=1, min_height=1, min_nonbg_ratio=0.001,
                                        expected_dpi=dpi if fmt == "png" else None,
                                        source_svg=prepared_svg if fmt == "pdf" else None)
                if validation.get("status") != "pass":
                    raise RenderError(f"rendered output failed validation: {validation}")
                if fmt == "png":
                    stats = validation.get("stats", {})
                    if stats.get("dpi_x") is None or abs(stats["dpi_x"] - dpi) > 1.0 or abs(stats["dpi_y"] - dpi) > 1.0:
                        raise RenderError(f"PNG DPI metadata does not match requested {dpi} DPI: {stats}")
                return {"format": fmt, "path": str(output), "renderer": name,
                        "bytes": output.stat().st_size, "validation": validation,
                        "font_check": font_info, "status": "pass"}
            except Exception as exc:
                errors.append({"renderer": name, "error": f"{type(exc).__name__}: {exc}"})
        return {"format": fmt, "path": str(output), "status": "fail",
                "font_check": font_info, "attempts": errors}
    except Exception as exc:
        return {"format": fmt, "path": str(output), "status": "fail",
                "font_check": font_info,
                "attempts": errors + [{"renderer": "font-preparation", "error": f"{type(exc).__name__}: {exc}"}]}
    finally:
        if temp_svg is not None:
            temp_svg.unlink(missing_ok=True)


def probe() -> dict[str, Any]:
    """Report which optional renderers and PDF checkers exist in this environment."""

    def module_available(name: str) -> bool:
        try:
            __import__(name)
            return True
        except Exception:
            return False

    return {
        "renderers": {
            "cairosvg": module_available("cairosvg"),
            "rsvg-convert": shutil.which("rsvg-convert") is not None,
            "inkscape": shutil.which("inkscape") is not None,
            "resvg-py": module_available("resvg_py"),
            "chromium": _browser_binary() is not None,
            "pymupdf-svg": module_available("fitz"),
        },
        "renderer_capabilities": {
            "cairosvg": ["png", "pdf"],
            "rsvg-convert": ["png", "pdf"],
            "inkscape": ["png", "pdf"],
            "resvg-py": ["png"],
            "chromium": ["png", "pdf"],
            "pymupdf-svg": ["pdf"],
        },
        "pdf_checkers": {
            "pymupdf": module_available("fitz"),
            "poppler": {name: shutil.which(name) is not None
                        for name in ("pdfinfo", "pdftotext", "pdftoppm", "pdffonts")},
        },
        "fontconfig": shutil.which("fc-match") is not None,
        "python": sys.version.split()[0],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", help="SVG source for rendering, or PNG/PDF for --check")
    parser.add_argument("--outdir", default=".")
    parser.add_argument("--png", action="store_true", help="export PNG")
    parser.add_argument("--pdf", action="store_true", help="export PDF")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--check", action="store_true", help="validate an existing PNG/PDF")
    parser.add_argument("--probe", action="store_true", help="report available renderers/checkers without exporting")
    parser.add_argument("--min-width", type=int, default=800)
    parser.add_argument("--min-height", type=int, default=1)
    parser.add_argument("--min-nonbg-ratio", type=float, default=0.001)
    parser.add_argument("--expected-dpi", type=int, help="require matching PNG pHYs metadata")
    parser.add_argument("--source-svg", help="compare PNG size or PDF text against this SVG")
    parser.add_argument("--report", help="optional JSON report path")
    args = parser.parse_args(argv)

    if (args.dpi <= 0 or args.min_width < 0 or args.min_height < 0
            or not 0 <= args.min_nonbg_ratio <= 1
            or (args.expected_dpi is not None and args.expected_dpi <= 0)):
        parser.error("dpi values must be > 0; dimensions must be non-negative; min-nonbg-ratio must be between 0 and 1")

    if args.probe:
        report = probe()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            write_text_lf(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0

    if not args.input:
        parser.error("an input SVG/PNG/PDF is required unless --probe is used")

    if args.check:
        report = check_file(Path(args.input), args.min_width, args.min_height,
                            args.min_nonbg_ratio, args.expected_dpi,
                            Path(args.source_svg) if args.source_svg else None)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            write_text_lf(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0 if report.get("status") == "pass" else 1

    if not (args.png or args.pdf):
        parser.error("choose at least one export format: --png and/or --pdf")
    svg = Path(args.input)
    try:
        _validate_svg(svg)
    except RenderError as exc:
        print(f"INPUT FAIL: {exc}", file=sys.stderr)
        return 2
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    base = svg.stem
    results: dict[str, Any] = {}
    for fmt, enabled in (("png", args.png), ("pdf", args.pdf)):
        if enabled:
            results[fmt] = render_one(svg, outdir / f"{base}.{fmt}", fmt, args.dpi)
    report = {"input": str(svg), "dpi": args.dpi, "exports": results,
              "status": "pass" if all(r.get("status") == "pass" for r in results.values()) else "fail"}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
