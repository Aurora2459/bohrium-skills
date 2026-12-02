# 运行时合同、数据格式与自查

版本：`1.0.0`。脚本要求 Python 3.10 或更高版本，仅使用标准库，无需安装第三方包或访问网络。所有资源均按已加载 Skill 的目录解析。

## 输入优先级

1. `/input/task.md` 中的用户任务、范围、格式和禁止事项。
2. `/input/case.json` 中的 `case_id`、`output_contract`、材料路径和案例约束。
3. 实际科研材料、原稿、术语表和风格指南。
4. 本 Skill 的通用流程与推荐字段。

发生冲突时，不静默覆盖高优先级要求；确实无法兼容时保留部分结果并说明冲突。正式固定案例由平台提供，Skill 不包含其答案。

## `prepare` 生成的编辑文件

`prepare` 对 UTF-8 正文建立完整、连续且不重叠的字符跨度。输出 JSON 的主要结构为：

```json
{
  "schema_version": "1.0",
  "source_id": "manuscript",
  "source_sha256": "<由实际文件计算>",
  "segments": [
    {
      "segment_id": "S0001",
      "start": 0,
      "end": 24,
      "locator": "lines 1-1",
      "source_id": "manuscript",
      "original": "<原文>",
      "revised": "<原文，待 Agent 修改>",
      "change_types": [],
      "reason": "未修改。",
      "evidence": [],
      "semantic_review": null,
      "uncertainty": null
    }
  ]
}
```

上例仅说明字段。实际跨度、哈希、行号和文字由脚本生成。空白、换行和不宜拆分的块也作为片段保留，以确保完整覆盖。Agent 只编辑允许的字段，不应通过重新排版 JSON 改变受保护字段。

### 修改段的证据格式

```json
{
  "source_id": "manuscript",
  "locator": "lines 3-3; S0007",
  "quote": "原文中的连续短引"
}
```

`quote` 必须真实连续出现；至少一个证据锚点必须来自当前段的原文跨度，`lines N-M` 必须实际覆盖该短引，定位中的 `segment_id` 也必须与当前段一致。当前稿件之外的证据使用其实际 `source_id`，脚本无法核对其全文时会在审计边界中说明。事实底稿中的数字、术语和关键论断应另外添加对应证据项，而不是只引用语言修改后的句子或借用其他句子的锚点。

## 术语表格式

术语表为 JSON 对象，`terms` 是规则数组。所有字段均为 UTF-8 字符串或字符串数组：

```json
{
  "terms": [
    {
      "concept": "示例概念",
      "source": "中文术语",
      "target": "preferred English term",
      "forbidden": ["literal but undesired translation"],
      "case_sensitive": false
    },
    {
      "concept": "single-language consistency example",
      "trigger": "preferred term",
      "preferred": "preferred term",
      "forbidden": ["deprecated variant"],
      "case_sensitive": true
    }
  ]
}
```

- `source`/`target`：用于双语对齐。某段原文含 `source` 且确实被翻译时，改文应含 `target`；源文与改文使用同一语言时，可将该规则设为仅人工参考，避免把合理保留原文误作漏译。
- `trigger`/`preferred`：用于术语一致性记录；脚本主要检查 `forbidden` 是否仍出现，不自动进行全局替换。
- `forbidden` 可为空。不同上下文允许多种译法时，不应把合理变体笼统列为禁用；应先解决术语表内部冲突。
- 脚本采用字面匹配和可选大小写检查，不能理解所有领域语义。误报需在修改理由或不确定性中解释，不得删改术语表来隐藏真实漂移。

## `finalize` 的产物与状态

`finalize` 从编辑跨度重组完整改稿，写出：

- 完整改稿：由所有 `revised` 片段按原顺序连接；
- 修改记录：每个实际修改段一条 JSONL，含原文、改文、类型、理由、证据、定位和语义复核状态；
- 全量逐段对照：`sentence_alignment.jsonl` 包含所有文本、空白和保护块及其 `changed` 状态；可用 `--alignment` 指定其他路径；
- 审计报告：原文哈希、覆盖情况、修改数、错误、警告、检查范围与限制。

只要存在 `errors`，脚本以非零状态退出。部分语义类别变化会形成警告；Agent 必须回读并处理，不应忽略报告。即使脚本退出成功，也仍需核对科学语义和原任务合同。

## `result.json` 最低要求

原 `output_contract` 始终优先。若合同未指定字段，可采用：

```json
{
  "case_id": "<原始 case_id>",
  "status": "partial",
  "polished_text": "/app/output/polished.md",
  "artifacts": [
    "/app/output/polished.md",
    "/app/output/change_records.jsonl",
    "/app/output/sentence_alignment.jsonl",
    "/app/output/audit.json"
  ],
  "sources": [{"source_id": "manuscript", "path": "<实际输入路径>"}],
  "uncertainties": ["<真实限制；无则空数组>"],
  "change_records": [{"path": "change_records.jsonl", "format": "jsonl"}]
}
```

`scaffold` 只生成初始部分状态，此时 `change_records` 为空数组；Agent 必须在实际工作后更新为真实记录或记录路径。若合同使用内嵌完整文本、嵌套字段或其他产物键，按合同填入真实内容，不把路径字符串塞入要求正文的字段。`sources` 应指向实际输入，`change_records` 应能定位真实记录，`uncertainties` 不得用空泛免责声明代替具体问题。首次生成改稿后再回填结果时，应重新运行 `finalize`，不能用首次报告替代对更新后结果的检查。

合同字段检查支持常见 JSON Schema 风格的 `required`/`properties`、字段数组或以字段名为键的映射。对无法识别的合同表达，Agent 必须人工读取并逐项核对；脚本不能把“未识别”当作“全部通过”。

## 完整自查顺序

1. 对比任务范围与改稿，确认指定章节、双语、术语表、篇幅和格式均已处理。
2. 抽查每个高风险段落：数字/单位、引用/公式、限定强度、因果/相关、否定、条件和量词。
3. 逐条检查修改理由是否说明具体问题，证据短引是否支持对应原文或事实。
4. 检查 `audit.json` 的错误、警告和覆盖边界；修复后重新生成，而不是手工修改报告。
5. 检查 `result.json` 的原始 `case_id` 和全部合同字段，确认状态与真实完成度一致。
6. 复读最终产物，确保示例文字、预写答案、工具报错或未确认占位没有被冒充为科研结果。
