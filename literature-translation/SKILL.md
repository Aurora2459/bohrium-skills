---
name: literature-translation
description: >-
  将英文学术论文或其他科研文献翻译为可回溯的目标语言双语对照稿，并在全文或指定段落区间内统一术语、保留段句编号、数字单位、公式和引文。用户要求文献翻译、长文分段续译、中英段落对照、术语表驱动翻译、图表题注翻译或译文保真核验时使用；输入可为真实 PDF、TXT、Markdown 或任务指定期刊材料。不用于仅总结论文、审稿或与翻译无关的图表复现。
---

# 文献翻译：术语锁定、句级双语对照与保真核验

## 目标与边界

以实际输入论文、`task.md` 和 `case.json` 为事实依据，交付完整或按要求限定范围的双语译文，而非摘要、改写或领域常识扩写。程序负责可确定检查的完整性、占位符复原、术语约束和结果合同；Agent 负责阅读、遣词、逻辑关系与语义复核。结构核验通过不等于译文语义已经无误。

若只需单语摘要、论文评价或数据图复现，不启动本流程。若用户指定其他目标语言、参考文献翻译策略、术语表或输出格式，以用户要求为准。

## 必需资源与路径

- 先读 `references/workflow.md`，其中给出记录模式、退出码、异常处理和最终检查口径。
- 需要最小示例时读 `references/example.md`；该例为合成接口示例，不是任何正式案例答案。
- 脚本为已加载 Skill 目录下的 `scripts/translation_tool.py`，仅需 Python 3.9+ 标准库。将其实际绝对路径记为 `TOOL`，不要从当前工作目录猜测位置；Harbor 中通常为 `/skills/weekly-skill/scripts/translation_tool.py`。
- PDF 文本提取和页面渲染使用环境实际提供的 `pdftotext`、`pdftoppm` 与 OCR/图像读取工具。无需安装包。

## 执行流程

### 1. 固化任务合同并保存早期状态

读取 `/input/task.md`、`/input/case.json` 及实际输入材料，确认 `case_id`、原始 `output_contract`、目标语言、翻译范围、输入文件、既有术语表和指定产物。不得根据案例标签补造论文内容，也不得覆盖原合同的字段或类型。

在 `/app/work` 保存中间状态，在 `/app/output` 保存最终可编辑产物。尽早按原合同写出诚实的 `result.json` 部分状态，之后随批次更新；任何时候都只报告实际已完成范围。固定案例未提供的结果或白板不得预写。

### 2. 提取、渲染并检查阅读顺序

对真实 PDF 执行：

```bash
pdftotext -enc UTF-8 "/input/<paper>.pdf" "/app/work/source.txt"
```

文本文件直接作为输入，但需保留或补充换页符：每个 PDF 页以换页符（form feed，U+000C）结束。若默认提取出现双栏串行、表格错序或文字层缺失，使用 `pdftotext -layout` 对照，并用 `pdftoppm` 渲染相应页；不要把乱序文本直接翻译。扫描件可使用环境实际可用的 OCR，但必须标明 OCR 来源和不可辨认处。

至少核查首页、末页及所有含表格、跨页接续、行末断词或提取异常的页面。无文字层、模糊公式或图片表格无法可靠判读时，保留页码/图表号并标记 `unreadable`，不得猜测。

### 3. 建立稳定段句编号和保护标记

```bash
python "$TOOL" prepare \
  --source "/app/work/source.txt" \
  --out "/app/work/units.jsonl"
```

逐条检查 `units.jsonl`。每条 `Uxxxx` 记录含原文、页码、章节、句号 `Uxxxx-Sxx`、`masked_source`、保护映射和检查标记。`[[Uxxxx:Pxxx]]` 是数字、单位、公式、引文、URL 等原文字段的位置标记，不属于待译词汇。

重点复核 `cross_page_join_review`、`possible_line_end_hyphenation`、表格和重复页眉页脚标记。若栏序或分段错误，先修正提取文本并重新 `prepare`，再开始翻译；不要在译文批次中自行重编号。参考文献书目通常逐条以 `preserved` 原样保留，只有任务明确要求时才翻译。

### 4. 先锁定术语，再分批翻译

在 `/app/work/glossary.json` 建立本篇术语表。优先纳入用户指定术语，再依据标题、摘要、章节标题、图注和正文实际用法选取关键领域术语、缩写及易混词。每条包含 `id`、`source`、`target`、`variants`、`note`；歧义译名记录所依据的原文段号。不得为扩大术语表而加入与本文无关的固定学科词表。

每批处理少量单元，以模型单次响应完整写完为限，通常 4–8 段。携带当前章标题、已锁定术语和必要的上一段上下文，但每个源段只翻译一次。结果写为 `/app/work/translations/batch-NNN.jsonl`：

- 普通正文必须提供 `sentence_targets`。每个源句号恰好出现一次；因目标语句法需要合句或调序时，在一个句组的 `source_ids` 中按语义列出相关源句。
- 逐字保留每个占位符，且只出现一次。不得重排占位符内部、改写其中数值或另造同值数字；将其放在对应语义位置。
- `basis` 简明记录所用术语 ID、特殊句法或逻辑处理。含否定、限定、比较、因果、让步或情态标记的段落，只有实际核对这些关系后才写 `logic_check: "checked"`。
- `status` 仅取 `translated`、`preserved`、`unreadable`、`untranslated`。后两者必须在 `uncertainty` 中给出具体原因和人工接管位置；不得用原文冒充译文。`preserved` 必须与原文逐字一致。
- 译文只包含原文信息，不加入总结、解释性扩写或未证实结论。指代不清、原文自身冲突或译名无把握时，明确写入 `uncertainty`，不隐去问题。

完整字段模式见 `references/workflow.md`。

### 5. 编译并迭代修复

每完成一批或数批即运行：

```bash
python "$TOOL" compile \
  --units "/app/work/units.jsonl" \
  --translations-dir "/app/work/translations" \
  --glossary "/app/work/glossary.json" \
  --output-dir "/app/output" \
  --case-id "<实际case_id>" \
  --target-language zh
```

生成 `translation.json`、`bilingual.md`、`qa-report.json` 和 `run-record.json`，即使部分完成也保留真实状态。退出码 0 表示结构验证完成，2 表示明确部分完成，1 表示存在缺段、重复、保护标记、术语或记录错误。优先修复最早影响后续的错误并重新编译；逐条处理警告，不得只删除警告记录。

只有经语义审查确认的上下文无关译名才可使用 `--backfill`。该选项把术语条目的 `backfill_from` 精确回填为 `target`，并写入变更记录；不能像全局替换一样处理多义词。

### 6. 完成语义复核和最终合同

对照原文逐批复核：术语译名是否适用于本上下文，指代是否正确，否定与限定是否丢失，因果/让步方向是否改变，图表及公式位置是否对应，是否存在未报告的添译或漏译。特别复核所有跨页段、表格、逻辑标记段和自动警告段。自动检查不会判断科学论点是否译对。

最终 `result.json` 必须原样满足 `case.json` 的 `output_contract`，含完全匹配的 `case_id` 以及合同要求的主结果、来源/页码段号、状态、不确定性和变更记录；文件路径不能替代合同明确要求的正文结果。完成后运行：

```bash
python "$TOOL" validate-result \
  --case "/input/case.json" \
  --result "/app/output/result.json"
```

只有结构核验、合同核验和实际语义复核均完成且无未解决项时，才报告成功。否则报告部分完成及未解决段号。最终答复简要列出任务范围、实际覆盖、产物、验证结果与剩余限制，不声称不存在证据支持的“零错误”或评分提升。
