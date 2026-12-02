# 最小调用示例（合成，不是正式案例结果）

以下两单元输入只用于说明接口，不代表真实实验、平台固定案例或评测结论。

## 1. 输入

`/app/work/source.txt`（文件末尾为一个换页符）：

```text
Results

The control did not reduce glucose uptake at 5 mM [1].
```

`/app/work/glossary.json`：

```json
{
  "entries": [
    {
      "id": "G001",
      "source": "glucose uptake",
      "target": "葡萄糖摄取",
      "variants": [],
      "forbidden": ["葡萄糖吸收"],
      "backfill_from": [],
      "note": "合成示例术语。"
    }
  ]
}
```

`case_id` 使用 `synthetic-demo`。实际运行时，`case_id` 和结果字段必须取自真实 `case.json`。

## 2. 调用

```bash
TOOL="/skills/weekly-skill/scripts/translation_tool.py"
mkdir -p /app/work/translations /app/output
python "$TOOL" prepare --source /app/work/source.txt --out /app/work/units.jsonl
```

`U0002` 的工作文本应为：

```text
The control did not reduce glucose uptake at [[U0002:P001]] [[U0002:P002]].
```

其中 `P001` 对应 `5 mM`，`P002` 对应 `[1]`。将该记录写入 `/app/work/translations/batch-001.jsonl`：

```json
{"id":"U0002","status":"translated","sentence_targets":[{"source_ids":["U0002-S01"],"masked_translation":"对照在 [[U0002:P001]] 条件下未降低葡萄糖摄取 [[U0002:P002]]。"}],"basis":"G001；did not reduce 译为未降低，保留否定。","logic_check":"checked","uncertainty":[]}
```

标题 `U0001` 也需写入真实批次，此处省略是为聚焦接口，完整运行不能省略。随后执行：

```bash
python "$TOOL" compile \
  --units /app/work/units.jsonl \
  --translations-dir /app/work/translations \
  --glossary /app/work/glossary.json \
  --output-dir /app/output \
  --case-id synthetic-demo \
  --target-language zh
```

## 3. 示意输出

在 `U0001` 也已提供且全部检查通过的前提下，`translation.json` 中该段的示意记录为：

```json
{
  "id": "U0002",
  "pages": [1],
  "source": "The control did not reduce glucose uptake at 5 mM [1].",
  "translation": "对照在 5 mM 条件下未降低葡萄糖摄取 [1]。",
  "status": "translated",
  "sentence_alignment": [
    {
      "target_index": 1,
      "source_sentence_ids": ["U0002-S01"],
      "translation": "对照在 5 mM 条件下未降低葡萄糖摄取 [1]。"
    }
  ]
}
```

`bilingual.md` 同时保留原文、译文、PDF 页序、句号和译法依据。若只提供本例展示的 `U0002` 而漏掉 `U0001`，编译应返回缺段错误，而不是把示意片段报告为完整译文。
