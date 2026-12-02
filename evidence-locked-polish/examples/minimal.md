# 合成最小调用示例

> 本例仅说明接口与审计流程，全部文本为合成内容，不是正式测试案例、真实科研结果或评分证据。

## 输入

任务：润色下列英文摘要句，保持研究结论、限定强度、数值、单位和引用不变，并给出修改理由。

```text
The results suggests that the treatment may improves membrane stability in 2 mM NaCl [3].
```

术语表示例：

```json
{
  "terms": [
    {
      "concept": "membrane stability",
      "trigger": "membrane stability",
      "preferred": "membrane stability",
      "forbidden": ["film robustness"],
      "case_sensitive": false
    }
  ]
}
```

## 调用方式

1. 将待改文本保存为 UTF-8 工作文件，运行 `prepare` 建立完整跨度。
2. Agent 仅修改允许字段：修正主谓一致和情态动词后的动词形式；填写 `grammar`、具体理由、原文证据和 `semantic_review: "preserved"`。
3. 运行 `finalize` 生成完整改稿、逐句记录与审计，再按实际合同更新并验证 `result.json`。

## 示意输出

完整改稿：

```text
The results suggest that the treatment may improve membrane stability in 2 mM NaCl [3].
```

修改记录示意：

```json
{
  "segment_id": "S0001",
  "original": "The results suggests that the treatment may improves membrane stability in 2 mM NaCl [3].",
  "revised": "The results suggest that the treatment may improve membrane stability in 2 mM NaCl [3].",
  "source_id": "synthetic-manuscript",
  "locator": "lines 1-1",
  "change_types": ["grammar"],
  "reason": "复数主语 results 要求谓语使用 suggest；情态动词 may 后接动词原形 improve。限定词 may、数值 2、单位 mM 和引用 [3] 均未改变。",
  "evidence": [
    {
      "source_id": "synthetic-manuscript",
      "locator": "lines 1-1; S0001",
      "quote": "The results suggests that the treatment may improves membrane stability in 2 mM NaCl [3]."
    }
  ],
  "semantic_review": "preserved",
  "change_summary": {
    "protected_tokens_preserved": true,
    "semantic_review": "preserved"
  }
}
```

最终 `result.json` 示意（路径相对于实际输出目录）：

```json
{
  "case_id": "synthetic-example",
  "status": "completed",
  "polished_text": "The results suggest that the treatment may improve membrane stability in 2 mM NaCl [3].",
  "artifacts": ["polished.md", "change_records.jsonl", "sentence_alignment.jsonl", "audit.json"],
  "sources": [{"source_id": "synthetic-manuscript", "path": "source.md", "role": "synthetic input"}],
  "uncertainties": [],
  "change_records": [{"path": "change_records.jsonl", "format": "jsonl"}]
}
```

该例展示两处必要的语法修正，没有将 `may` 升级为确定结论，也没有改变 `2 mM`、`[3]` 或术语。真实任务必须对全部指定文本执行同等处理，不能以此示例代替实际运行。

## 非触发示例

“请解释为什么情态动词后接动词原形”属于纯语言知识问答，不需要启动稿件润色流程，也不应擅自生成改稿文件。若用户随后提供论文句并要求在不改变结论的前提下修正，则符合触发条件。
