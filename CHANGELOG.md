# Changelog

## 1.3.0 — 2026-12-10

- **图稿不再靠手写坐标**：新增 `render_ir.py`，从 `diagram_ir.json` 确定性生成分层 SVG（`layer-frame`/`layer-parts`/`layer-links`/`layer-labels`/`layer-legend`）和与之逐字一致的 `content_map.json`。版式、换行、节点尺寸、连线走线、标签避让、图例键集合全部由代码计算，消除重叠、裁切、标签漂移和单次响应截断风险。
- 布局能力：装置图左→右分层、技术路线按 `sequence_index` 上→下分层；同层共位节点自动堆叠（如"管式炉"与"石英管反应器"）；`undetermined` 连接把无向约束的一方拉至同层；回环连接走侧向预留槽道；连接标签按"最长线段优先 + 两侧备选 + 画布夹取"避让节点与其他标签。
- 箭头改为显式多边形、虚线改为显式线段，不再使用 `<marker>` / `stroke-dasharray`：修掉 marker 随 `stroke-width` 放大导致的巨型箭头，也让任何 SVG→PDF 转换都不丢箭头与虚线。
- 新增两个自包含渲染后端：`resvg-py`（PNG）与 PyMuPDF（PDF，矢量且文字可提取，页尺寸按 CSS px→pt 0.75 缩放，并做字体子集化，PDF 从 1.7 MB 降到约 32 KB）。容器缺 libcairo 时仍能交付 PNG/PDF；`--probe` 增加 `renderer_capabilities` 能力表。
- 新增 `font_probe.py`：无 fontconfig 时直接解析字体文件 name/cmap 表验证字符覆盖（支持 TTC），不再因为缺 `fc-match` 就整体失败关闭；PNG 仍在无法验证覆盖时失败关闭，PDF 则在渲染后逐字比对文本。
- `svg_verify.py` 增加两项判失败：图例中出现图面未使用的键（图例必须诚实）；`--ir` 三方一致性（IR 元素/连接是否都画了、是否多画、箭头与 `direction_status` 是否一致）。
- 两个合成示例重建为 5 部件 / 5 阶段（含判断节点与回环）的真实版式，`result.json` 按新 `content_map` 重生成并通过契约校验。
- 测试从 62 增至 70（新增 `test_render_ir.py` 8 项：结构校验通过、无箭头/箭头区分、无 marker 与 dasharray 依赖、图例仅含使用键、文本坐标不越界、阶段顺序与回环、CLI 落盘、图例多余键判失败）；符号链接测试在无权限平台改为 skip。

## 1.2.0 — 2026-12-10

- Added `svg_verify.py` canvas-bounds heuristic: plain-coordinate `<text>`/`<rect>`/`<circle>`/`<ellipse>` elements outside the declared canvas fail verification; elements under a transform ancestor or inside `<defs>` are excluded, paths and connectors remain visual-review items.
- Added `render_svg.py --probe` to report actual CairoSVG/rsvg-convert/Inkscape/Chromium, PyMuPDF/Poppler and fontconfig availability before export.
- PNG checks now compare exported pixel dimensions with the SVG canvas × target DPI (±3%) and report a `border_content_ratio`/`border_content_flag` for content touching canvas edges.
- Chromium fallback sizes its window from the SVG dimensions so wide figures are no longer clipped by a fixed 1600×1200 viewport.
- IR validation now fails on duplicate `sequence_index` among established stages and warns when fully established numbering is not contiguous 1..N.
- SKILL.md flow updates: explicit writes of `diagram_ir.json`, `content_map.json` and `figure.svg`; renderer probing before export; one-shot, time-limited `pip install cairosvg` as a documented last resort; PDF text-extraction commands; source-directory probing for `gain_evidence.py`; updated PNG/PDF check commands and overflow handling; layered incremental SVG writing to respect the 16384-token per-response cap.
- README.md adds a pre-submission checklist covering the 50-file/2MB/UTF-8 limits, credential ban, `GITHUB_URL.txt` anonymous-access requirement, real-trace validation and dry-run submission.
- Test suite extended to 62 tests covering canvas overflow, defs/transform exemptions, duplicate and non-contiguous stage numbering, PNG size-vs-SVG consistency, border content reporting, probe output and browser window sizing.

## 1.1.0 — 2026-12-09

- Fixed SVG semantic-label validation: every semantic element must have visible editable text, and `content_map.text` must match the actual rendered label.
- Added keyed legend integrity: every semantic connection must map to a unique legend key with both a visible label and a graphic symbol.
- Fixed CJK rendering by detecting CJK text, checking installed font glyph coverage through fontconfig, and applying the verified family to a temporary render copy without mutating the editable source SVG.
- Replaced PDF header/size checks with real parsing, every-page rendering, text extraction and SVG-label matching, and embedded-font inspection using PyMuPDF or Poppler.
- Added `result_contract_check.py` to validate `case_id` and the original case `output_contract` without rewriting the result file; unsupported schema keywords and invalid fallback patterns fail closed.
- Added fully runnable synthetic apparatus and technical-route examples with input text, IR, content map, editable SVG, invocation commands and clearly labelled local output summaries.
- Added regression tests for missing semantic labels, content-map text mismatch, missing/incomplete legend entries, CJK rendering, corrupt PDFs, PDF text mismatch, nested contract fields, type mismatches and case ID mismatch.

## 1.0.0 — 2026-12-09

- Reworked the Skill instructions around source-grounded entities, interfaces, connections, stage I/O, dependencies, and evidence-backed sequence.
- Removed inherited conversation trace and work log from the revised package; added transparent provenance and local development records.
- Rebuilt SVG verification with strict layer, unique-ID, content-map, evidence, and non-empty legend checks.
- Rebuilt SVG rendering/export with renderer fallbacks, real PNG pixel decoding/CRC checks, explicit canvas dimensions, 300-DPI raster scaling/metadata checks, PDF header/size checks, and non-zero failures.
- Replaced simulated baseline scoring with actual paired-evaluation comparison requirements.
- Added structured diagram IR validation and deterministic input fingerprinting.
- Added unit and integration coverage for positive and negative cases.
