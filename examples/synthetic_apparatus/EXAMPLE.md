# 合成实验装置示例（非正式案例）

本目录只用于说明 Skill 的输入、调用和输出形式，不是 Bohrium 正式案例、隐藏测试答案或成绩材料。

## 输入

- `source.txt`：合成方法描述。来源明确"氮气经质量流量计进入石英管反应器""石英管反应器置于管式炉中""尾气连接冷阱""冷阱后接两个尾气吸收瓶"，但没有说明尾气流动方向和热流方向。
- `diagram_ir.json`：从来源抽取的 5 个部件和 4 条连接；其中两条连接的方向状态为 `undetermined`（尾气—冷阱、管式炉—反应器），只画无箭头虚线。
- `figure.svg`：由 `scripts/render_ir.py` 从 IR 生成的五层可编辑 SVG。
- `content_map.json`：同一份 IR 生成，逐字对应图面文字，附来源位置与原文摘录。
- `case.json` / `result.json`：仅用于演示 `output_contract` 校验的合成 JSON Schema 和示例结果，不代表平台实际契约。

## 调用

在项目根目录运行：

```bash
python3 scripts/ir_validate.py examples/synthetic_apparatus/diagram_ir.json --out /tmp/q4-apparatus-ir.json
python3 scripts/render_ir.py examples/synthetic_apparatus/diagram_ir.json \
  --outdir examples/synthetic_apparatus --name figure \
  --content-map examples/synthetic_apparatus/content_map.json
python3 scripts/svg_verify.py examples/synthetic_apparatus/figure.svg \
  --map examples/synthetic_apparatus/content_map.json \
  --ir examples/synthetic_apparatus/diagram_ir.json \
  --out /tmp/q4-apparatus-verify.json
python3 scripts/render_svg.py examples/synthetic_apparatus/figure.svg \
  --outdir /tmp/q4-apparatus-output --png --pdf --dpi 300 \
  --report /tmp/q4-apparatus-render.json
python3 scripts/render_svg.py /tmp/q4-apparatus-output/figure.png --check --min-width 400 \
  --expected-dpi 300 --source-svg examples/synthetic_apparatus/figure.svg
python3 scripts/render_svg.py /tmp/q4-apparatus-output/figure.pdf \
  --check --source-svg examples/synthetic_apparatus/figure.svg
python3 scripts/result_contract_check.py \
  examples/synthetic_apparatus/case.json examples/synthetic_apparatus/result.json \
  --out /tmp/q4-apparatus-contract-check.json
```

## 本地实际运行摘要（2026-12-10，Windows，无 fontconfig）

- IR 校验：`pass`，5 个部件、4 条连接。
- 渲染：画布 1474 × 594 px；5 个节点、4 条连线；图例 3 项（物料流有向/无向、能量流无向）。
- SVG 校验（含 `--ir` 三方核对）：`pass`，9 个语义元素，0 项失败。
- PNG：`pass`，4606 × 1857 px，pHYs 300 DPI，边缘内容占比 0.0，256878 B（`resvg-py`）。
- PDF：`pass`，1 页，196 个规范化字符可提取，图面文字全部匹配，字体已嵌入，32238 B（`pymupdf-svg`）。
- 契约校验：`pass`（`json_schema`）。
- 增益证据：`computed`，9/9 条含来源与证据，逐字回证率 1.0。

这些结果只证明本地合成示例可运行，不代表正式案例结果、平台评测或得分。
