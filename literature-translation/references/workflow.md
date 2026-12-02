# 方法、记录模式与复核口径

## 1. 方法分工

本 Skill 将文献翻译分为四层：

1. **证据层**：原始 PDF 或任务给定文本、实际页码、图表与公式位置。
2. **对齐层**：稳定段号 `Uxxxx`、句号 `Uxxxx-Sxx`、原译句组映射。
3. **不变量层**：数字、单位、公式、文献编号、URL/DOI 等由占位符保护并逐字复原；术语表按源段出现位置检查指定译名。
4. **语义层**：Agent 对指代、否定、限定、情态、因果、让步和领域表达进行实际复核。

`verified` 仅指第三层及记录结构通过检查，不证明第四层自动完成。来源不能辨认时，正确产物是带定位的部分结果，而非补全的科学内容。

## 2. 输入提取约定

`prepare` 接收 UTF-8 文本，以换页符 U+000C 分页，以空行划分候选单元。页码按文本中的换页顺序编号，因此若 PDF 有封面或罗马页码，最终报告应明确“PDF 页序”，不要把印刷页码与 PDF 页序混为一谈。

脚本会：

- 合并格式明显的跨行文本，并标记可能的行末断词；
- 在语法支持时接续相邻 PDF 页的段落，同时添加 `cross_page_join_review`；
- 标识标题、正文、题注、表格、公式、参考文献、页码和重复页眉页脚；
- 保护 DOI/URL、方括号数字引文、数字及范围、常见科学单位、TeX 数学片段、常见无标记比较式、希腊符号、部分化学式与大写缩写。

这些规则是候选整理机制，不是版式理解的替代品。双栏顺序、跨栏表格、图片公式和复杂上下标必须结合渲染页检查。若自动接续错误，修正文本后重新生成全部编号。

## 3. `units.jsonl` 关键字段

每行一个对象：

```json
{
  "id": "U0003",
  "kind": "paragraph",
  "section": "Results",
  "pages": [1, 2],
  "source": "原始规范化文本",
  "masked_source": "带保护标记的原文",
  "sentences": [
    {
      "id": "U0003-S01",
      "source": "原句",
      "masked_source": "带保护标记的原句",
      "protected": {"[[U0003:P001]]": "5 mM"}
    }
  ],
  "logic_markers": ["not", "although"],
  "flags": ["cross_page_join_review"],
  "translatable": true,
  "join_method": "cross_page_syntax",
  "document_sha256": "实际文本哈希"
}
```

`masked_source` 是给翻译模型的工作文本，`source` 是复核证据。不能删除任一字段或重新分配 ID。

## 4. 术语表模式

```json
{
  "schema_version": "1.0",
  "entries": [
    {
      "id": "G001",
      "source": "glucose uptake",
      "target": "葡萄糖摄取",
      "variants": ["cellular glucose uptake"],
      "forbidden": ["葡萄糖吸收"],
      "backfill_from": ["葡萄糖吸收"],
      "note": "依据 U0002、U0003；本例将 uptake 统一译为摄取。"
    }
  ]
}
```

- `source`、`target`、`id` 必填；`variants` 是共用同一目标译名的原文写法，不进行不受控的词形猜测。
- 若某段原文匹配 `source` 或 `variants`，其 `translated` 译文必须含 `target`，且不得含 `forbidden`；`basis` 应引用对应术语 ID。
- 参考文献等 `preserved` 单元不做中文术语替换，但必须与原文逐字相同。
- `backfill_from` 仅在编译时显式指定 `--backfill` 才生效。它应是不再需要的具体旧译，不是任意近似词。
- 多义词应按上下文拆分条目，或在术语表中不设置机械约束，转由语义复核。未在本文出现的术语会产生警告。

## 5. 译文批次模式

每个 `batch-NNN.jsonl` 文件可含多条记录，但同一目录中每个 `id` 只能出现一次。修改译文时编辑相应批次后重新编译，不能通过追加同名 ID 覆盖。

```json
{
  "id": "U0003",
  "status": "translated",
  "sentence_targets": [
    {
      "source_ids": ["U0003-S01"],
      "masked_translation": "尽管…… [[U0003:P001]]。"
    },
    {
      "source_ids": ["U0003-S02", "U0003-S03"],
      "masked_translation": "合句后的译文，两个原句的全部占位符均保留。"
    }
  ],
  "basis": "G001、G004；Although 译为尽管，保留 did not 的否定。",
  "logic_check": "checked",
  "uncertainty": []
}
```

规则如下：

- 源句可一译一，也可多译一或调整句组顺序；全部源句号必须无遗漏、无重复。
- 每个句组只能使用该组 `source_ids` 对应的占位符。不能将某句的数字或引文挪到无关句组。
- 原段落确为不可拆公式或表格时可使用 `masked_translation` 作为段落级回退，但程序会产生警告；普通正文不得以段落级文本逃避句级对齐。
- `basis` 是简洁、可检查的译法依据，不应重复整段译文。
- `uncertainty` 为字符串数组。`unreadable` 与 `untranslated` 必须给出具体原因，例如“PDF 页序 7，式（3）为模糊图片，需人工录入”。
- 参考文献、纯公式或任务明确要求原样保留的对象使用 `preserved`。若需改动，则使用 `translated`，不得混用状态。

## 6. 编译产物与退出码

`compile` 写出：

| 文件 | 内容 |
|---|---|
| `translation.json` | 结构化原译单元、句级对齐、术语表、不确定性及变更记录 |
| `bilingual.md` | 可阅读的逐段双语对照，含 PDF 页序、章节、段号、句级定位和译法依据 |
| `qa-report.json` | 覆盖率、错误、警告和未解决单元 |
| `run-record.json` | 输入哈希、批次哈希、自动跨页接续与回填记录、人工复核位置 |

退出码：

| 码 | 状态 | 含义与下一步 |
|---|---|---|
| 0 | `verified` | 覆盖、占位符、句级映射和术语等确定性检查通过；继续做语义复核 |
| 2 | `partial` | 无结构错误，但存在显式 `unreadable`/`untranslated`；保留产物并说明限制 |
| 1 | `invalid` 或运行错误 | 缺段、重复、非法 ID、占位符异常、术语冲突、JSON 错误等；修复后重跑 |

主要错误码包括 `translation_missing_unit`、`translation_duplicate_unit`、`sentence_coverage_missing`、`protected_token_missing`、`protected_token_unexpected`、`glossary_target_missing`、`logic_check_missing` 和 `preserved_text_changed`。程序在可行的结构错误下仍写出诊断产物，便于恢复，但不能把 `invalid` 当成成功。

## 7. 原译语义复核清单

逐批核对以下问题，而非仅检查译文是否流畅：

- 主语、比较对象和代词指向的是同一实体、分组和时间点；
- `not/no/without/only/unless` 等否定与限定的作用范围未改变；
- `although/however/despite` 的让步方向、`because/due to/therefore` 的因果方向正确；
- `may/might/could` 等没有被强化为确定结论，初步结果没有被提升为已证实事实；
- 数值、单位、正负号、范围、显著性、公式、图表号和引文均由标记原样复原，且语义位置正确；
- 同一术语在标题、摘要、正文、题注和结论中统一，但参考文献书目及专名按规则保留；
- 原文未报告的内容写为未报告，材料冲突和译名歧义保留在 `uncertainty`，没有删去不利结果或限定条件。

## 8. 异常处理

| 情况 | 处理 |
|---|---|
| 无文字层或提取为空 | 渲染并 OCR；仍不可读则标记具体页码和单元，不用领域知识补写 |
| 双栏串序、表格错序 | 对照 PDF 渲染页整理提取顺序，重新 `prepare`，废弃旧批次编号 |
| 图片公式或表格模糊 | 保留图表号与位置；能可靠判读才转写，否则 `unreadable` |
| 参考文献无法解析 | 保留可见原文及 DOI，不推测作者、期刊或年份 |
| 语言混杂 | 识别实际源语言；仅翻译任务要求的语言区间，专名和代码按上下文保留 |
| 原文残缺或内部冲突 | 标明具体段号和冲突，不调和成未经证实的结论 |
| 模型响应接近长度上限 | 缩小编译前的翻译批次，已完成批次立即保存；不删段凑长度 |
| 时间不足 | 保留已编译部分结果、未译段号、人工接管位置及真实 `partial` 状态 |

## 9. `result.json` 与可复用性

`validate-result` 支持常见 JSON Schema、字段列表和字段映射形式的 `output_contract`，检查 `case_id`、字段存在性、常见类型、枚举和数组约束。按本题“所有原合同字段”要求，JSON Schema 的顶层 `properties` 全部按交付字段检查，即使常规 JSON Schema 语义未将其列入 `required`；嵌套对象仍按各自的 `required` 检查。若合同采用更复杂结构，Agent 必须直接阅读并逐字段履行，不能为了适配脚本而简化合同。

公开复用时只需替换实际输入和自定义术语表；脚本不含学科预制答案。哈希用于确认某次译文对应哪一版提取文本及批次，不用于证明科学正确性。
