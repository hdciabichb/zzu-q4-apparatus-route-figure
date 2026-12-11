# apparatus-route-figure

目标赛题：郑州大学第二期第 4 题（`challenge-9034312d`）。

用于科研实验装置图与技术路线图的 source-grounded Skill。核心流程是：读取来源 → 建立 IR → 验证实体/接口/连接/阶段 → 生成分层 SVG → 导出并检查 PNG/PDF → 保留 `result.json` 的原始输出契约。

## 目录

```text
.
├── SKILL.md
├── README.md
├── DEVELOPMENT.md
├── LOCAL_TEST_RESULTS.txt
├── PROVENANCE.md
├── CHANGELOG.md
├── VERSION.txt
├── MANIFEST.txt
├── schemas/
│   └── diagram_ir.schema.json
├── examples/
│   ├── synthetic_apparatus/
│   └── synthetic_technical_route/
├── scripts/
│   ├── input_fingerprint.py
│   ├── ir_validate.py
│   ├── render_ir.py          # IR → 分层 SVG + content_map（确定性布局）
│   ├── svg_verify.py
│   ├── render_svg.py         # PNG/PDF 导出与文件级检查
│   ├── font_probe.py         # 无 fontconfig 时的字体 cmap 覆盖校验
│   ├── result_contract_check.py
│   └── gain_evidence.py
└── tests/
    ├── test_render_ir.py
    ├── test_gain_evidence.py
    ├── test_input_fingerprint.py
    ├── test_ir_validate.py
    ├── test_render_svg.py
    ├── test_result_contract_check.py
    └── test_svg_verify.py
```

核心结构检查脚本使用 Python 标准库；`result_contract_check.py` 优先使用 `jsonschema`，不可用时回退到内置子集校验。图稿由 `render_ir.py` 从 IR 确定性生成：版式、换行、箭头、图例和 `content_map` 都由同一份数据算出，不依赖模型手写坐标，因此不会出现重叠、截断或标签与映射不一致。SVG 渲染器按顺序尝试 CairoSVG、rsvg-convert、Inkscape、resvg-py、Chromium/Chrome、PyMuPDF；其中 resvg-py（PNG）与 PyMuPDF（PDF）自带渲染库，容器缺 libcairo 时仍能导出。中文/日文/韩文文本会先通过 `fc-match` 检查字体字符覆盖，并在临时 SVG 副本中显式指定字体；没有可验证字体时会失败关闭，不会静默导出方框字。PDF 检查优先使用 PyMuPDF，否则使用 Poppler 的 `pdfinfo`、`pdftotext`、`pdftoppm` 和 `pdffonts`。这些属于可选运行时依赖，必须在实际环境中探测。

## 快速使用

### 0. 从 IR 生成图稿（推荐主路径）

```bash
python3 scripts/render_ir.py /path/to/diagram_ir.json \
  --outdir /path/to/output --name figure \
  --title "图题" --subtitle "可选副标题" \
  --content-map /path/to/output/content_map.json
```

产出 `figure.svg`（`layer-frame` / `layer-parts` / `layer-links` / `layer-labels` / `layer-legend`）和与之逐字一致的 `content_map.json`。装置图默认左→右分层，技术路线默认上→下按 `sequence_index` 分层；同层共位节点自动堆叠，回环连接走侧向空槽道，连线标签自动避让。箭头是显式多边形、虚线是显式线段，不依赖 `<marker>`/`stroke-dasharray`，SVG→PDF 转换不会丢。

### 1. 验证中间表示

```bash
python3 scripts/ir_validate.py /path/to/diagram_ir.json --out /path/to/ir_validation.json
```

IR 结构和连接方向规则见 `schemas/diagram_ir.schema.json`。方向明确的连接必须有 `from_element_id`/`to_element_id`；连接存在但方向未说明时，只能提供两个 `endpoints`，不能填写 from/to。技术路线中重复的阶段 `sequence_index` 直接校验失败；全部阶段均已编号但编号不连续（如 1、3）时给出警告，须回到来源核对步骤编号。

### 2. 检查 SVG 可编辑结构和来源映射

```bash
python3 scripts/svg_verify.py /path/to/figure.svg \
  --map /path/to/content_map.json \
  --ir /path/to/diagram_ir.json \
  --out /path/to/verify_report.json
```

检查项包括必需图层、全局 ID 唯一性、每个语义元素均有可见 SVG 文本、`content_map.text` 与图面实际标签逐字对应、来源/证据字段，以及连接与图例的键控对应关系。每条语义连接必须设置 `data-legend-key`，图例中必须存在同键的图例项，且每项同时有文字和图形符号；图例里出现图面没用到的键同样判失败（图例必须诚实）。传 `--ir` 时额外做三方核对：IR 的元素与连接是否都画了、图面是否多画了 IR 里没有的语义元素、箭头与 `direction_status` 是否一致。`canvas_bounds_heuristic` 把坐标明显超出声明画布的文字和封闭形状（rect/circle/ellipse）报为失败；被 transform 包裹或位于 `<defs>` 内的元素不参与该启发式，路径与连线的部分越界由视觉复核处理。`content_map.text` 存放实际显示标签；若需记录更完整的语义说明，可另加 `meaning` 字段。

### 3. 导出并检查

```bash
python3 scripts/render_svg.py --probe
python3 scripts/render_svg.py /path/to/figure.svg \
  --outdir /path/to/output --png --pdf --dpi 300 \
  --report /path/to/output/render_report.json

python3 scripts/render_svg.py /path/to/output/figure.png --check --min-width 400 \
  --expected-dpi 300 --source-svg /path/to/figure.svg
python3 scripts/render_svg.py /path/to/output/figure.pdf --check --source-svg /path/to/figure.svg
```

导出失败会返回非零退出码。PNG 检查会校验文件结构、CRC、解压后的像素数据、尺寸、非背景像素比例、pHYs DPI 元数据，并核对导出像素尺寸与「SVG 画布 × 目标 DPI」的一致性；边缘条带内容占比 ≥1% 时置 `border_content_flag`，提示图面可能贴边或被裁切，需要视觉复核。仅能读取 PNG 头部但不能解码像素时不会报告通过。当前检查器支持常见的 8-bit、非隔行 PNG；其他编码会明确失败，而不是跳过像素检查。PDF 检查不再只看文件头：必须能解析 PDF、读取至少一页、实际渲染页面、提取文本、匹配 SVG 中的文字，并检查字体嵌入。中文字体会先检查字符覆盖，再对临时 SVG 副本指定字体，原始可编辑 SVG 不会被改写。

`--probe` 报告当前容器内 CairoSVG、rsvg-convert、Inkscape、resvg-py、Chromium、PyMuPDF、Poppler 与 fontconfig 的实际可用性，并用 `renderer_capabilities` 标明每个后端能产出哪些格式。resvg-py 与 PyMuPDF 自带渲染库：前者出 PNG，后者出矢量 PDF（文字仍可提取），因此容器缺 libcairo 时仍能交付。所有后端都不可用时，可在容器内作一次限时（60 秒）的 `pip install resvg-py` / `pip install cairosvg` 最后尝试；无网络或安装失败则如实标记部分完成，不得谎报导出成功。字体覆盖优先用 `fc-match` 校验，无 fontconfig 时由 `font_probe.py` 直接解析字体文件 name/cmap 表验证。

### 4. 既有图逐元素差异

```bash
python3 scripts/svg_verify.py /path/to/figure_edited.svg \
  --diff /path/to/figure_original.svg \
  --out /path/to/edit_diff.json
```

### 5. 配对运行输入指纹

```bash
python3 scripts/input_fingerprint.py /path/to/case_input --out /path/to/input_fingerprint.json
```

该脚本按相对路径排序，对相对路径、文件大小和原始字节计算 SHA-256，并拒绝符号链接。基础 Agent 与 Skill Agent 必须使用同一输入集合及相同的 `input_sha256`。

### 6. 输出契约校验

正式案例运行时，使用原始 `/input/case.json` 中的 `output_contract` 校验最终结果。校验器支持 JSON Schema、普通对象模板、必需字段列表和字段描述列表；未知结构会失败关闭，不会猜测契约。

```bash
python3 scripts/result_contract_check.py \
  /input/case.json /app/output/result.json \
  --out /app/output/contract_check.json
```

校验器同时核对 `case_id`，报告写到独立文件，不修改 `result.json`，避免将校验元数据意外写入严格契约并导致违规。若官方契约使用本工具尚未支持的结构，应先检查原始契约并扩展适配，不可忽略失败。

### 7. 增益证据

只计算本次 Skill 结果的证据完整性和机械检查指标：

```bash
python3 scripts/gain_evidence.py \
  --result /path/to/result.json \
  --source /path/to/source_materials \
  --write
```

真实配对比较必须额外提供基础 Agent 运行记录：

```bash
python3 scripts/gain_evidence.py \
  --result /path/to/skill_result.json \
  --baseline-result /path/to/baseline_result.json \
  --source /path/to/source_materials --write
```

脚本只有在两份记录的 `case_id`、`input_sha256`、评估 `protocol_id` 一致，`run_id` 不同，并且分别提供真实 `evaluation.manual_review_items`、`reviewer_or_evaluator`、`reviewed_at` 时才计算差值。`run_metadata` 至少包含 `agent_mode`、`run_id` 和 `input_sha256`。如果两边同时提供，还会比较 `scientific_error_count`、`critical_error_count`、`quality_score`、`completion_rate`、耗时、模型请求数和工具调用数。缺少真实基线时明确报告不可比较，不会通过关键词/数字扫描模拟基础 Agent。

## 结果与限制

- 必须保留案例 `output_contract` 的所有字段和原始 `case_id`；若契约声明 `additionalProperties: false`，不得添加任何自研字段，证据改写独立文件。
- `content_map` 每个图面语义元素一条，至少含 `element_id`、`text`、`source`、`evidence`；`evidence` 是来源中的精确连续摘录，最多 30 字符。
- SVG 画布需使用正数绝对宽高；PNG 导出时写入目标 DPI 的 pHYs 元数据，检查器核对元数据与「SVG 画布 × DPI」的像素尺寸一致性，并报告边缘内容占比。
- 来源未说明的部件、连接、方向、参数、顺序和判断条件不得补造。
- 工单指定 `figure03` 时，必须回到案例提供的原始生物学来源，不能以二手摘要或模型补造内容替代。
- SVG 自动检查只证明结构规则满足，不证明科学解释正确；必须对照原文和最终渲染图人工复核。
- 没有真实配对运行和独立评估数据时，不得声称质量/效率增益已经被验证。
- `gain_evidence.py --source` 只对 UTF-8 文本做逐字回证；PDF/扫描件需要先由实际解析器提取并核对文本，否则该项会标记为未执行。
- 技术路线 IR 的阶段 `sequence_index` 重复会校验失败；全部阶段均编号但编号不连续时给出警告，须与来源步骤编号核对。

## 提交前检查清单

提交包（本目录内容）须满足以下全部条件：

- 根目录存在 `SKILL.md`，YAML frontmatter 含合法 `name` 与 `description`；脚本路径与本目录一致，可被 `/skills/weekly-skill` 加载。
- 最多 50 个 UTF-8 文本文件，每个 ≤500KB、总量 ≤2MB，不含符号链接、不含运行二进制成品（正式运行产生的 SVG/PNG/PDF 在 `/app/output`，不放进提交包）。
- 不包含账号凭证、API Key、伪造的评测分数或轨迹。
- 申请 GitHub 附加 5 分时，根目录添加 `GITHUB_URL.txt`：第一行填写可匿名访问的仓库/目录/文件链接，第二行（可选）填写提交包内本题作品的相对路径；提交前用未登录 GitHub 的浏览器窗口核验可访问性。本题不强制 `SUBMISSION.md`。
- 正式提交必须携带本次真实运行轨迹，按平台文档用 Playground CLI `trace validate` 与 `submit --dry-run` 检查后再提交；轨迹不得伪造。

上述清单来自公开题面与共通规则，具体以提交时的官方页面和接口返回为准。

## 本地测试

```bash
python3 -m unittest discover -s tests -v
```

本地测试结果见 `DEVELOPMENT.md`。本地单元测试不等于 Bohrium/Harbor 正式案例运行，也不等于平台得分。当前测试命令必须显式指定 `-s tests`，以确保标准 `unittest` 发现测试目录。
