# 合成技术路线示例（非正式案例）

本目录只用于说明 Skill 的输入、调用和输出形式，不是 Bohrium 正式案例、隐藏测试答案或成绩材料。

## 输入

- `source.txt`：合成研究计划，五个步骤都带明确编号（"第1步…第5步"），并写明"不达标则返回第2步优化"。
- `diagram_ir.json`：5 个节点（4 个阶段 + 1 个判断节点，末步为里程碑）与 5 条连接；`sequence_index` 与来源编号逐条对应，回环边 `stage-03 → stage-02` 有来源依据。
- `figure.svg`：由 `scripts/render_ir.py` 生成的上→下版式，判断节点画成菱形，回环连接走右侧槽道并键控为 `loop-back`。
- `content_map.json`：同一份 IR 生成，逐字对应图面文字。
- `case.json` / `result.json`：演示 `output_contract` 校验的合成契约与结果。

## 调用

```bash
python3 scripts/ir_validate.py examples/synthetic_technical_route/diagram_ir.json --out /tmp/q4-route-ir.json
python3 scripts/render_ir.py examples/synthetic_technical_route/diagram_ir.json \
  --outdir examples/synthetic_technical_route --name figure \
  --content-map examples/synthetic_technical_route/content_map.json
python3 scripts/svg_verify.py examples/synthetic_technical_route/figure.svg \
  --map examples/synthetic_technical_route/content_map.json \
  --ir examples/synthetic_technical_route/diagram_ir.json \
  --out /tmp/q4-route-verify.json
python3 scripts/render_svg.py examples/synthetic_technical_route/figure.svg \
  --outdir /tmp/q4-route-output --png --pdf --dpi 300 \
  --report /tmp/q4-route-render.json
```

## 本地实际运行摘要（2026-12-10，Windows，无 fontconfig）

- IR 校验：`pass`，5 个节点、5 条连接；1 条告警（编号连续性提示，需与来源核对）。
- 渲染：画布 760 × 1410 px；阶段编号徽标取自 `sequence_index`。
- SVG 校验（含 `--ir`）：`pass`，10 个语义元素，0 项失败。
- PNG：`pass`，2375 × 4407 px，300 DPI，321343 B（`resvg-py`）。
- PDF：`pass`，1 页，238 个字符可提取，文字全匹配，字体已嵌入，42290 B（`pymupdf-svg`）。
- 契约校验：`pass`（`json_schema`）。

这些结果只证明本地合成示例可运行，不代表正式案例结果、平台评测或得分。
