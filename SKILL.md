---
name: apparatus-route-figure
description: >
  Builds source-grounded, editable SVG diagrams for experimental apparatus and
  technical research routes. Extracts components, interfaces, connections,
  stages, inputs/outputs, dependencies, branches, cycles and milestones into a
  validated intermediate representation, then renders that IR into a layered
  SVG with deterministic layout (no hand-written coordinates, no overlaps or
  truncation) plus a matching content map; preserves uncertainty; cross-checks
  figure, content map and IR in both directions; checks CJK font coverage;
  exports checked PNG/PDF with self-contained fallback renderers; validates the
  final result against the original output_contract; and retains every required
  field and case_id.
---

# 实验装置图与技术路线图 Skill

## 1. 目标与边界

把实验装置清单、装配说明、工艺材料、论文方法段落或研究计划，转化为**有来源依据、可编辑、可检查、可导出**的科研图稿。

支持两类任务：

- **实验装置图**：设备/部件、数量、参数、接口、端点、空间关系、介质及有来源依据的流向。
- **技术路线图**：阶段目标、方法、输入、输出、依赖、先后关系、并行分支、循环条件、判断条件、里程碑及结束条件。

本 Skill 负责图形表达和来源核验，不替代领域专家判断实验方案是否科学合理，不补造缺失数据，不推断材料未说明的部件、管路、接口或方向，也不负责完整期刊排版。

## 2. 不可违反的科学表达规则

1. **来源优先**：图中每个科学实体、连接和阶段都必须能定位到输入材料。不得因为“常见装置通常如此”而补画部件、管线、端口、数值或实验步骤。
2. **连接存在与方向分开判断**：
   - 来源明确说明 A 到 B：允许画 A→B，并记录支持方向的原文。
   - 来源明确说明 A、B 相连，但没有说明方向：可以画无箭头连接，并标记“方向未说明”；不得自行指定 from/to。
   - 来源没有说明 A、B 相连：不画连接；只在 unresolved_items/exceptions 中记录缺失信息（如该信息对任务重要）。
3. **不确定性不能伪装成确定性**：不得把推断关系画成虚线后就当作已证实连接。虚线只能表达来源明确支持的特定语义（例如来源明确标注的回流/辅助关系），并必须在图例中解释。
4. **原文证据**：名称、参数、方向和阶段顺序尽量沿用来源原文。每个元素记录 `source`（文件及页码/段落/行号）和不超过 30 个字符的精确 `evidence` 摘录。不得把模型概括语句伪装成原文引文。
5. **顺序须有依据**：正文出现顺序不自动等于实验执行顺序。只有编号、时间词、明确先后关系或明确依赖关系能支持排序。无法确定时标记 `sequence_status=undetermined`，不要强行编号。
6. **区分流的类型**：物料流、能量流、信息流及具体介质/信号类型只在来源有依据时标注；否则使用 `unknown` 或留空。
7. **图例必须诚实**：图面每一种箭头、线型、颜色和节点形状都必须有图例解释；图例不得出现图面没有使用的编码，反之亦然。
8. **失败如实报告**：缺材料、无法解析、渲染失败、字体缺失、结构冲突均写入 exceptions/unresolved_items。不得编造运行状态、检查通过、评测得分或模型调用次数。

## 3. 输入与运行约定

首先读取并检查：

- `/input/case.json`：读取 `case_id`、`output_contract` 及其全部字段/类型/约束。
- `/input/task.md`：读取本案例的具体任务和限制。
- 若存在 `/input/artifacts/figure-workorder.json`：确认是新建图还是编辑既有图，并记录指定修改范围。
- 所有实际来源文件：清单、方法段落、论文、PDF、装配说明、研究计划及已有图稿。
- `environment/resources.yaml`：确认容器内真实可用的解析器、渲染器和字体，不假设本机工具一定存在于评测容器。
- 若工单/案例材料指定 `figure03`，必须使用该案例提供的**原始生物学来源**作为图面事实依据；保留来源文件、页码/图号/数据位置及必要的原始映射，不得用模型生成的替代数据或二手概述替换。

工作目录为 `/app/work`，最终成果写入 `/app/output`。Skill 入口为 `/app/submission/SKILL.md`。

### 3.0 预算护栏

- 总预算为 64 次模型请求、900 秒；达到 48 次请求或 700 秒时停止扩展，转入校验和收尾。
- 先形成完整的最小可用图和结构化结果，再优化布局与视觉细节。
- 定期写盘，避免长流程中断后丢失成果。

## 4. 执行流程

### Step 1 — 解析任务与来源

1. 解析 `case.json`，逐项复制 `output_contract` 的全部字段名，保留原有类型、嵌套结构和必填要求。
2. 判断任务属于 apparatus、technical_route 或混合任务。
3. 对每个来源文件记录文件名、版本/页码/段落/行号；PDF 必须读取真实 PDF 内容或页面，不得假设文件已有可用答案层。可用工具提取：

```bash
pdfinfo file.pdf
pdftotext -layout file.pdf - | head -200
```

   扫描件或无法提取文本的 PDF 逐页渲染后核对，不能把无法读取的内容当作已解析。
4. 区分来源明示事实、来源冲突、缺失信息和无法读取内容。
5. 如果工单要求编辑既有图，保留原图并记录允许修改的元素 ID。

### Step 2 — 建立 result.json 骨架

在 `/app/output/result.json` 中立即创建骨架：

- `case_id` 必须与 `case.json` 完全一致。
- `output_contract` 声明的全部字段必须保留；不得删减、改名或用自拟字段替代。
- 未完成字段使用与原契约兼容的空值/占位值，并在 exceptions 说明；不得填造结果。
- 初始状态标为 `partial`（若案例契约规定了状态枚举，则遵循该枚举）。

每次更新前重新解析 JSON，检查 `case_id` 和全部契约字段仍然存在。不要只在最后一次性写入结果。

### Step 3 — 抽取结构化中间表示（IR）

先完成结构抽取，再绘图。把 IR 完整写入 `/app/work/diagram_ir.json`（写盘后再执行校验），IR 结构见 `schemas/diagram_ir.schema.json`，使用 `scripts/ir_validate.py` 检查结构。

#### 3.1 装置图实体

每个部件至少记录：

- `element_id`：稳定且唯一，例如 `part-01`。
- `kind`、`label`：部件类别和来源原文名称。
- `quantity`：来源明确给出的数量；未说明时填 `null`，不可猜测。
- `parameters`：只记录来源明确给出的规格、型号、尺寸、流量、压力等。
- `interfaces`：来源明确提到的接口/端口名称、类型、所属部件及连接对象；未知字段留空。
- `source`、`evidence`：精确来源位置和不超过 30 字符的原文摘录。

同型号/同名称的部件若数量大于 1，按来源中的位置、编号或功能区分；无法区分时保留数量，不要虚构实例编号或空间位置。

#### 3.2 装置图连接

每条连接使用唯一 `element_id`（例如 `edge-01`），并记录：

- `direction_status`：`explicit` 或 `undetermined`。
- 方向明确时填写 `from_element_id`、`to_element_id`；方向不明时只填写两个 `endpoints`，不得填写 from/to。
- `connection_kind`：来源明确的管路/电路/光路/机械/数据等连接类型；未知则写 `unknown`。
- `flow_type`：`material`、`energy`、`information` 或 `unknown`。
- `label`、`source`、`evidence`。

**禁止规则**：不能因部件在图中相邻、常见设备布局、流程常识或模型知识而添加连接。只有来源明确说明连接存在，才建立连接记录。

#### 3.3 技术路线阶段

每个阶段记录：

- `element_id`、`kind=stage`、`label`、`source`、`evidence`。
- `inputs`、`outputs`：来源明确的输入/输出；未提及填空数组。
- `sequence_status`：`established` 或 `undetermined`。
- `sequence_index`：仅在顺序有明确来源依据时填写正整数。
- `sequence_basis`：支持该顺序的来源原文/位置；顺序不明时为 `null`。
- `parameters`、`milestones`、`decision_criteria`：只记录来源明确内容。

并行、分支、循环、回流、判断菱形及终止条件必须有对应来源证据。不要因为流程图“看起来更完整”而添加未给出的判断节点或终点。

#### 3.4 阶段依赖与连接

阶段间依赖也作为连接记录，但必须有明确的“先后/输入输出/依赖”证据。只有出现明确时间或因果关系才画有向箭头；仅说明相关但不说明方向时，保留无向关联或 unresolved 状态，不能自行设定顺序。

#### 3.5 content_map

`content_map` 每个图面语义元素一条记录：

```json
{
  "element_id": "part-01",
  "text": "石英管反应器",
  "source": "method.pdf，第 3 页，方法段第 2 段",
  "evidence": "气体进入石英管反应器"
}
```

`element_id` 必须与 SVG 中的语义 ID 一一对应。`text` 必须与 SVG 中该语义元素实际显示的文字完全一致（忽略空白差异）；更完整的语义说明可另放在 `meaning`。每条 `evidence` 必须是来源中的精确连续摘录，最多 30 个字符。不能找到来源证据的元素不得绘制。

抽取完成后把完整 `content_map` 写入 `/app/output/content_map.json`，供 Step 5 的 SVG 校验脚本读取；该文件同时作为 `result.json` 的 `content_map` 字段来源。

### Step 4 — 生成图稿（交给渲染器，不手写坐标）

把 IR 交给渲染器生成分层 SVG，并用同一份 IR 生成 content_map：

```bash
RENDER_IR="$(find /skills /app/submission -type f -name render_ir.py -print -quit)"
if [ -z "$RENDER_IR" ]; then echo "render_ir.py not found" >&2; exit 1; fi
python3 "$RENDER_IR" /app/work/diagram_ir.json \
  --outdir /app/output --name figure \
  --title "<图题，优先取来源/工单原话>" \
  --subtitle "<可选：一句来源边界说明>" \
  --content-map /app/output/content_map.json
```

渲染器已保证下列各项，不需要再靠人工逐条对齐：

- 画布按内容自动定尺寸，所有坐标落在画布内（`canvas_bounds_heuristic` 不会误报）。
- 图层各出现一次：`layer-parts`、`layer-links`、`layer-labels`、`layer-legend`，另有 `layer-frame` 承载图题与页脚说明。
- 每个语义元素有稳定 id（`part-`/`stage-`/`edge-`…）和真实可编辑 `<text>`；长标签自动换行，不删术语。
- 连线标签自动避让节点、其他标签与画布边界；箭头是显式多边形、虚线是显式线段，不依赖 `<marker>`/`stroke-dasharray`，任何后端（含 SVG→PDF 转换）都不会丢。
- 图例按键控生成，只包含图面真正使用的键；`direction_status=undetermined` 的连线自动画成无箭头虚线并在图例解释。
- `content_map` 与图面文字由同一份数据生成，逐字一致，不会出现映射漂移。

版式方向：装置图默认从左到右分层，技术路线默认从上到下按 `sequence_index` 分层；需要时用 `--direction horizontal|vertical` 覆盖。同层节点自动堆叠（例如"管式炉"与"石英管反应器"这类共位关系），回环连接走右侧空槽道。

只有在下列情况才手写 SVG，且必须照样执行 Step 5 的全部校验：

- 工单要求编辑既有图（见 Step 6）。
- 来源要求渲染器表达不了的版式（剖面示意、多面板拼图等）。

手写时仍需遵守：每个语义元素一个稳定 id 且与 `content_map.element_id` 对应；标签用 `<text>`；有向连接才加箭头；每条语义连接设 `data-legend-key`，图例项同时含文字和实际线型/符号；图例不得出现图面未使用的编码；画布用正数绝对宽高。

无论哪条路径，完成后都要把可编辑 SVG 写到 `/app/output/figure.svg`（编辑既有图写 `figure_edited.svg`），再进入结构检查。


### Step 5 — 结构检查、渲染与导出

最短路径（预算紧张时按此顺序，不要跳步）：`--probe` → `ir_validate` → `svg_verify --ir` → 导出 PNG/PDF → 逐文件 `--check` → 写 `result.json` → `result_contract_check`。任何一步非零退出都必须修复或如实降级。

0. 先探测容器内实际可用的渲染器与检查器，结果写入 `/app/output/renderer_probe.json`（Step 5 第 5 项汇总进 `render_evidence`）：

```bash
SVG_RENDERER="$(find /skills /app/submission -type f -name render_svg.py -print -quit 2>/dev/null)"
if [ -z "$SVG_RENDERER" ]; then echo "render_svg.py not found" >&2; exit 1; fi
python3 "$SVG_RENDERER" --probe --report /app/output/renderer_probe.json
```

   渲染器按能力分工，`renderer_probe.json` 里的 `renderer_capabilities` 直接给出每个后端能产出哪些格式：

   | 后端 | PNG | PDF | 依赖 |
   | --- | --- | --- | --- |
   | CairoSVG | ✓ | ✓ | 系统 libcairo |
   | rsvg-convert | ✓ | ✓ | librsvg |
   | Inkscape | ✓ | ✓ | Inkscape |
   | resvg-py | ✓ | — | 纯 wheel，无系统库 |
   | Chromium/Chrome | ✓ | ✓ | 浏览器 |
   | PyMuPDF | — | ✓ | `pip install pymupdf`，无系统库 |

   `resvg-py` 与 PyMuPDF 两条后端自带渲染库，容器缺 libcairo 时仍能出图（PNG 走 resvg，PDF 走 PyMuPDF，PDF 内文字仍是可真提取的矢量文本）。因此"四种渲染器全缺"通常等价于"只剩这两条自包含后端"，优先用它们，不要急着联网。

   若 PNG 与 PDF 都无可用后端：先核对 `environment/resources.yaml` 是否有其他 SVG/PNG/PDF 工具；仍无时允许作一次最后尝试（单次、60 秒超时，失败立即停止），优先装自带库的包：

```bash
timeout 60 python3 -m pip install --quiet --disable-pip-version-check --no-input resvg-py 2>&1 | tail -5
timeout 60 python3 -m pip install --quiet --disable-pip-version-check --no-input cairosvg 2>&1 | tail -5
```

   再次 `--probe`。安装失败或容器无网络时不得重复尝试，如实把导出能力缺失写入 exceptions，标记部分完成，绝不谎报导出成功。

   字体方面：有 `fc-match` 时按 fontconfig 解析并逐字校验覆盖；没有 `fc-match` 时脚本会用 `font_probe.py` 直接解析字体文件的 name/cmap 表来验证覆盖（不依赖 fontconfig）。两种方式都失败时，PNG 导出会失败关闭（避免方框字），PDF 仍可尝试——因为 PDF 的文字会被重新提取并与 SVG 逐字比对，能证明确实写进了文本。

1. 校验 IR：

```bash
IR_VALIDATOR="$(find /skills /app/submission -type f -name ir_validate.py -print -quit 2>/dev/null)"
if [ -z "$IR_VALIDATOR" ]; then echo "ir_validate.py not found" >&2; exit 1; fi
python3 "$IR_VALIDATOR" /app/work/diagram_ir.json --out /app/output/ir_validation.json
```

2. 生成 SVG 后，执行结构检查：

```bash
SVG_VERIFIER="$(find /skills /app/submission -type f -name svg_verify.py -print -quit 2>/dev/null)"
if [ -z "$SVG_VERIFIER" ]; then echo "svg_verify.py not found" >&2; exit 1; fi
python3 "$SVG_VERIFIER" /app/output/figure.svg \
  --map /app/output/content_map.json \
  --ir /app/work/diagram_ir.json \
  --out /app/output/verify_report.json
```

检查要求：必需图层各出现一次、全局 ID 唯一、每个语义元素有可见可编辑标签、`content_map.text` 与实际 SVG 标签匹配、每条映射包含来源和证据；每条语义连接必须有 `data-legend-key`，图例中存在同键且同时含文字与图形符号的唯一图例项，并且图例不得出现图面未使用的键。`--ir` 追加三方核对：IR 的元素/连接是否都画了、图面是否多画了 IR 里没有的语义元素、箭头与 `direction_status` 是否一致（方向未说明却画箭头即失败）。`canvas_bounds_heuristic` 会把坐标明显超出画布的文字和封闭形状报为失败；被 transform 包裹或位于 `<defs>` 内的元素不参与该启发式检查，路径和连线由视觉复核负责。检查器不能识别位图内部文字，所有位图仍须人工检查。退出码非零时必须修复或如实降级，不能写“通过”。

3. 定位可用渲染器并导出（`SVG_RENDERER` 已在 Step 5.0 解析）：

```bash
python3 "$SVG_RENDERER" /app/output/figure.svg \
  --outdir /app/output --png --pdf --dpi 300 \
  --report /app/output/render_report.json
```

4. 对 PNG 和 PDF 分别进行实际文件检查：

```bash
python3 "$SVG_RENDERER" /app/output/figure.png --check --min-width 400 \
  --expected-dpi 300 --source-svg /app/output/figure.svg
python3 "$SVG_RENDERER" /app/output/figure.pdf --check --source-svg /app/output/figure.svg
```

PNG 检查除校验文件结构、CRC、像素解码、非背景内容和 DPI 元数据外，还核对导出像素尺寸与「SVG 画布 × 目标 DPI」的一致性（±3%），并报告 `border_content_ratio`：边缘条带内容占比 ≥1% 时置 `border_content_flag`，说明图面可能贴边或被裁切，必须查看渲染 PNG 并修正布局。有视觉能力时直接查看 PNG 预览核对版面、遮挡与中文显示；无视觉工具时至少依据上述指标如实记录。

渲染器回退顺序为 CairoSVG、rsvg-convert、Inkscape、resvg-py、Chromium/Chrome、PyMuPDF；每个后端按自身能力表处理格式，某个后端失败自动换下一个，脚本对每个后端的产出都做格式校验（PNG 还核对像素尺寸与 DPI 元数据）后才采纳。检测到中日韩文字时，先用 `fc-match`（无 fontconfig 时改用 `font_probe.py` 解析字体文件）查找并验证覆盖所有实际字符的字体，再在临时 SVG 副本中显式指定该字体；原始 SVG 不会被改写。两种方式都找不到可验证字体时，PNG 失败关闭，不得静默输出方框字。PDF 检查必须真实解析页面、渲染页面、提取并核对 SVG 文字，并检查字体嵌入；优先使用 PyMuPDF，否则探测 Poppler 工具。脚本捕获导入、原生库和子进程错误；每个目标格式独立尝试。任何请求的导出未成功，脚本返回非零退出码。不得把失败当作成功；可以保留 SVG 并将案例状态标为部分完成。

5. 把真实报告写入 `result.json`：
   - `verify_report`：完整结构检查报告（含 `canvas_bounds_heuristic` 结果）。
   - `render_evidence`：真实 PNG 宽高、非背景像素比例、边缘内容占比与 `border_content_flag`、文件字节数、PDF 字节数、实际渲染器和检查状态，以及 `renderer_probe.json` 的环境探测结果。
   - `exceptions`：失败格式、渲染器尝试及错误摘要。

6. 完成最终 `result.json` 后，按原始案例契约进行独立校验：

```bash
CONTRACT_CHECKER="$(find /skills /app/submission -type f -name result_contract_check.py -print -quit 2>/dev/null)"
if [ -z "$CONTRACT_CHECKER" ]; then echo "result_contract_check.py not found" >&2; exit 1; fi
python3 "$CONTRACT_CHECKER" /input/case.json /app/output/result.json \
  --out /app/output/contract_check.json
```

该检查器核对 `case_id`，并按原始 `output_contract` 的 JSON Schema、对象模板或字段清单检查必需字段与类型。报告单独保存，不要擅自把 `contract_check` 写回 `result.json`，以免违反严格输出契约。若报告失败，先确认官方契约的真实结构并修正结果；若契约结构不受当前检查器支持，应先扩展检查器，不得忽略或猜测。

`compliance_checks` 使用可机读结构，例如：

```json
[
  {
    "check": "connection_direction",
    "items": [
      {
        "element_id": "edge-01",
        "source_statement": "气体由 A 进入 B",
        "expected_direction": "A→B",
        "rendered_direction": "A→B",
        "match": true
      }
    ]
  },
  {
    "check": "entity_match",
    "items": [
      {"element_id": "part-01", "source_statement": "A 部件", "match": true}
    ]
  }
]
```

`match` 必须基于实际逐项核对；未知时不填 `true`，而应记录为 `null` 或单独标注待确认。不要只写“已核对”。

不要只写“渲染通过”或手工编造尺寸、分辨率和文件大小。

### Step 6 — 编辑既有图（仅在工单要求时）

- 先复制原 SVG，记录原始文件哈希和工单指定的修改范围。
- 只修改工单允许的元素；不要为了美观重排或重绘未指定部分。
- 运行：

```bash
python3 "$SVG_VERIFIER" /app/output/figure_edited.svg \
  --diff /app/work/figure_original.svg --out /app/output/edit_diff.json
```

- 将完整 `edit_diff` 和修改理由写入 `result.json`。
- 新增/删除/修改的语义元素必须有工单依据或来源证据；diff 本身不等于修改已获授权。

### Step 7 — 增益证据（只接受真实配对运行）

可先计算本次 Skill 运行的来源映射和机械核验指标：

```bash
GAIN_TOOL="$(find /skills /app/submission -type f -name gain_evidence.py -print -quit 2>/dev/null)"
if [ -z "$GAIN_TOOL" ]; then echo "gain_evidence.py not found" >&2; exit 1; fi
SOURCE_DIR=""
for candidate in /input/materials /input/artifacts /input; do
  [ -d "$candidate" ] && SOURCE_DIR="$candidate" && break
done
python3 "$GAIN_TOOL" --result /app/output/result.json --source "$SOURCE_DIR" --write
```

`--source` 必须指向真实存在的来源材料目录，以上命令按 `/input/materials`、`/input/artifacts`、`/input` 的顺序探测。来源目录不存在时脚本报错属如实行为，不要用不存在的路径伪造回证。

若要计算基础 Agent 与 Skill Agent 的增益，必须另行提供**真实基础 Agent 运行记录**和**真实 Skill 运行记录**，且两者满足：

- `case_id` 相同；
- `run_metadata.input_sha256` 相同；
- `run_metadata.agent_mode` 分别为 `baseline`/`base_agent` 和 `skill`/`skill_agent`；
- `run_metadata.run_id` 各自存在且不同；
- `evaluation.protocol_id` 相同；
- 两边都包含按同一独立评估协议实际记录的非负整数 `evaluation.manual_review_items`、`evaluation.reviewer_or_evaluator` 和 `evaluation.reviewed_at`。
- 若评估协议记录了 `scientific_error_count`、`critical_error_count`、`quality_score` 或 `completion_rate`，应在两份记录中使用同一口径；脚本只在两边都存在时比较。

为确保输入指纹可复现，先对同一份原始输入目录运行：

```bash
FINGERPRINTER="$(find /skills /app/submission -type f -name input_fingerprint.py -print -quit 2>/dev/null)"
if [ -z "$FINGERPRINTER" ]; then echo "input_fingerprint.py not found" >&2; exit 1; fi
python3 "$FINGERPRINTER" /input --out /app/work/input_fingerprint.json
```

将报告中的 `input_sha256` 原样写入两次运行的 `run_metadata.input_sha256`；`run_id`、运行时间、模型请求数和工具调用数必须来自真实运行记录。

配对比较命令：

```bash
python3 "$GAIN_TOOL" --result /app/output/skill_result.json \
  --baseline-result /app/work/baseline_result.json --source /input/materials --write
```

没有真实基础运行或评估记录时，脚本必须报告 `not_provided`/`not_comparable`，不得通过词频、数字扫描、缺失登记项或模拟结果构造基线。机器标记的待人工复核条目不等于实际人工耗时，也不得包装成效率提升。`gain_evidence.py --source` 的逐字回证仅读取 UTF-8 文本；若来源只有 PDF/扫描图，应先用实际可用解析器提取并人工核对文本，未得到文本时必须保持 `not_run_no_text_source`，不得把未核验引文标成通过。

## 5. result.json 与完成状态

- 必须保留 `case.json` 中 `output_contract` 的全部字段和 `case_id`。
- 不能用本 Skill 自拟结构替换原契约；允许在不破坏契约的前提下添加 `content_map`、`compliance_checks`、`exceptions`、`verify_report`、`render_evidence`、`gain_evidence` 等证据字段。
- **先看契约是否允许额外字段**：若 `output_contract` 声明 `additionalProperties: false`（或等价的严格枚举），就一个自研字段都不要加——把证据写到独立文件（`content_map.json`、`verify_report.json`、`render_evidence.json`），只在 `exceptions` 允许时说明位置。宁可少写字段，也不要因为多写一个键让整份结果判为不合契约。
- `status` 依据真实完成情况填写。所有要求的图稿、导出件和检查均成功且没有影响结论的未解决项时才标记完成；缺少导出或关键来源信息时应标记部分完成/失败，并说明原因。
- `exceptions` 至少记录：缺失参数、来源冲突、方向不明、顺序不明、接口不明、字体问题、导出失败、结构检查失败及人工确认项。
- 每次写入前用 `python3 -m json.tool result.json` 或等效方式验证 JSON 可解析，并核对契约字段仍齐全。

## 6. 最小调用示例（仅为合成示例，不是平台正式案例）

来源文本：

> 氮气经质量流量计进入石英管反应器。尾气连接冷阱；材料未说明尾气流动方向。

可记录的结构事实：

- 部件：氮气、质量流量计、石英管反应器、冷阱（是否把氮气作为独立图元，按案例图面语义决定）。
- 明确有向连接：质量流量计 → 石英管反应器（来源有“经……进入”）。
- 明确存在但方向未说明的连接：尾气与冷阱的连接；如果原文仅写“尾气连接冷阱”，可画无箭头连接，不得擅自加方向箭头。
- 未出现于来源的气源接口、阀门、压力表和排气管不得补画。

完整的可运行合成示例（原始文本、IR、content_map、可编辑 SVG、调用命令和本地输出摘要）见：

- `examples/synthetic_apparatus/`
- `examples/synthetic_technical_route/`

以上均明确标记为合成示例，不代表正式测试输入、平台输出或成绩。正式案例仍必须从 `/input` 读取，不得将示例当作案例答案。

## 7. 限制

- 自动检查只能验证结构、ID、图面标签映射、图例键、画布坐标越界、导出像素尺寸、文件格式、PDF 文本/字体和证据字符串；不能独立证明原文语义解释正确，也不能识别嵌入位图中的文字。
- PDF 扫描件、图片内文字、模糊图示和冲突描述需要人工/模型逐页核查；无法读取时必须标记不确定。
- PNG/PDF 字体覆盖会先进行机械检查，但版面是否拥挤、标签是否遮挡、视觉层级是否合理、箭头方向是否科学正确、部件是否漏画仍需检查实际渲染图；`border_content_flag` 和画布溢出启发式只覆盖部分越界情形。
- 不保证评测容器存在任一特定渲染器或网络；以运行时 `--probe` 探测结果为准。`resvg-py`（PNG）与 PyMuPDF（PDF）两条后端自带渲染库，通常能在缺 libcairo 的容器里出图；pip 安装仍是单次、限时的最后手段，失败后不得反复尝试或谎报导出成功。
- 渲染器负责版式，不负责语义：自动布局能保证不重叠、不越界、标签与图例自洽，但"这个部件该不该画、这条箭头方向对不对"仍必须由 Agent 对照来源判断。
- 本 Skill 不生成平台正式案例答案、不伪造基础 Agent 对照、不伪造 Harbor 轨迹或得分。
